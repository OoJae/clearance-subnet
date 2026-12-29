"""Check a validator: recompute every scored issue and the weights from public inputs only.

    python -m clearance.verify --url PUBLISHED_URL                              [--network test --netuid N]
    python -I -m clearance.verify --data DIR --archive VALIDATOR_ARCHIVE_DIR    [--network test --netuid N]

The first form downloads what a validator published with clearance.bundle (a few megabytes: the validator's
archive and a small gazette archive without names) and checks that. It needs only numpy, pandas and pyarrow,
and trusts the publisher for all that comes from the gazette: the decisions, the waiting applications and the dates
of the issues, on which the deadlines rest. The second form uses your own archive, built from INPI's
files; `clearance.bundle` on that archive prints the content hash the published one must have.

A validator writes <data>/validator/archive/issue<N>.json for every issue it scores: the drand round and
randomness, every miner's commitments (week, root, size, queue hash, mirror, block) and the weights it
set. This command shows the settings the validator chose, which must be the same for every issue. Then it
replays those files in issue order through a fresh crown state and checks, per issue:
  complete     every registered miner is scored, every seal is for a week that can be drawn, and no issue is left out
  randomness   the archived randomness is the public drand quicknet value for the issue's round
  hotkeys      (with --netuid) the miners are all those registered at the block where the validator looked,
               and that block came after the deadline
  commitment   (with --netuid) each archived commitment is what the chain holds now, or held at that block, in every
               field. Its on_time flag follows from the time of the block in which it was made, and the deadline
  left_out     (with --netuid) the chain held no other seal at that block that one of these miners had made in time
  score        re-fetching each miner's reveals from its mirror and re-scoring gives the same per-miner
               errors and gate outcomes
  weights      the crown test replayed from the genesis issue gives the same head and the same weights
  on_chain     (with --netuid) the chain holds these weights for the validator. Only the newest issue can be compared,
               because the chain keeps no older weights
It needs nothing from the validator beyond those files: the gazette archive, drand, the chain and the
miners' mirrors are all public.

"ok": null marks what cannot be checked any more. It is counted as unchecked, not as a problem. A miner may take
its reveals down, or change them, after they were scored. The validator keeps the proved forecasts that a crown rested
on (bundle.deciding), and that copy serves as well as the mirror, because every forecast in it must open the miner's own
seal. A miner with neither counts in the head and the weights as one that revealed nothing. So nobody wins a crown by
showing later what it held back, but when the forecasts that did win a crown are nowhere to be found, that is a problem.

Three things rest on the validator's word: that a forecast it scored as missing really was missing on the day, that one
it counted was there in time, and when it looked, because any block after the deadline will do. Where a mirror proves
more now, its line says so.

Exit status 0: nothing contradicts the archive. 1: something does. 2: no result, because your own connection, drand
or the chain does not answer, because the published files do not belong together, or because the gazette archive that
you gave with --data lacks an issue. --minutes is the longest wait for the chain and the mirrors together, and no miner
gets more than a fifteenth of it per issue; what does not fit in is unchecked.
"""
from __future__ import annotations

import argparse
import functools
import glob
import json
import os
import re
import sys
import tempfile
import time
import urllib.parse
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pandas as pd

from . import archive
from .bundle import deciding
from .chain import Chain, TableCommitment, drand_randomness
from .protocol.horizon import H_WEEKS, beacon_time_for_issue, quicknet_round_at
from .rpi.queue import QueueIndex, load_items, scored_items
from .validator.run import DAY, ValidatorOffline, internet_ok, mirrors, read_miner, read_mirror
from .validator.scoring import MinerInputs, miner_result, score_issue
from .validator.state import CrownState

MAX_FILE = 64 << 20
LOCAL = ("local", "ws://127.0.0.1", "ws://localhost")      # networks where a rehearsal may move its deadlines
QUICK = 10.0                                               # seconds for one miner while everybody gets a first turn
CLOCKS = 600                                               # seconds by which a validator's clock may differ from the chain's


class Stopped(Exception):
    """The check cannot go on, for a reason that says nothing about the validator."""


# ---------------------------------------------------------------- what a validator published
def load_archive(path: str) -> list[dict]:
    files = sorted(glob.glob(os.path.join(path, "issue*.json")),
                   key=lambda p: int(re.search(r"issue(\d+)\.json$", p).group(1)))
    return [json.load(open(p)) for p in files]


def archived_miner(r: dict, hk: str) -> MinerInputs:
    """A miner's commitments and on-time flags, as the validator archived them for one issue."""
    commits = {int(w): TableCommitment(int(week), bytes.fromhex(root), int(size), bytes.fromhex(qh), mirror,
                                       int(block) if block is not None else None, bool(bound and bound[0]))
               for w, (week, root, size, qh, mirror, block, *bound) in r["commitments"].get(hk, {}).items()}
    return MinerInputs(hk, commits, {int(w): bool(ok) for w, ok in r["on_time"].get(hk, {}).items()})


def rehearsal_shift(r: dict) -> int:
    return int(float(r.get("deadline_shift_days", 0)) * DAY)


def missed(r: dict, hk: str) -> dict[str, tuple[str, None]]:
    """The mirrors the validator could not read. It scored what they held as missing, whatever they serve now."""
    return {a: (st, None) for a, st in (r.get("mirror_status") or {}).get(hk, {}).items() if st != "ok"}


def changed(r: dict, hk: str, now: dict) -> dict[str, str]:
    """The mirrors that no longer serve the file the validator read, with their status now. `now` is what read_miner said."""
    then, sums = missed(r, hk), (r.get("mirror_sha256") or {}).get(hk, {})
    return {a: st for a, (st, sha) in now.items() if a not in then and (st != "ok" or sha != sums.get(a, sha))}


def kept_copy(base: str, hk: str, n: int, wanted: set) -> tuple[str, dict]:
    """("ok" | "absent" | "unreachable", what the validator kept of a miner's reveals), laid out like a mirror. A wrong
    copy fails its Merkle proof."""
    local = base.startswith("file:")
    status, records, _ = read_mirror(f"{base}/kept/{urllib.parse.quote(hk)}", n, wanted, attempts=1 if local else 3, wait=5,
                                     end=time.monotonic() + 120)
    return "absent" if local and status != "ok" else status, records


def fetch_published(url: str, dest: str) -> dict:
    """Download a directory written by clearance.bundle --archive into dest; its bundle.json."""
    url = url.rstrip("/")

    def get(name: str) -> bytes:
        st, raw = archive.http_fetch(f"{url}/{name}", MAX_FILE)
        if st != "ok":
            raise Stopped(f"cannot fetch {url}/{name}: {st}")
        path = os.path.join(dest, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(raw)
        return raw
    raw = get("bundle.json")
    try:
        meta = json.loads(raw)
        issues = [int(n) for n in meta["archived_issues"]]
    except (ValueError, TypeError, LookupError) as e:
        raise Stopped(f"{url}/bundle.json was not written by clearance.bundle --archive: check the address") from e
    for name in ("tables/items.parquet", "tables/issues.parquet", *(f"archive/issue{n}.json" for n in issues)):
        get(name)
    return meta


def bundle_matches(data: str, meta: dict) -> bool:
    """The downloaded tables are the ones bundle.json describes."""
    from .bundle import content_hash
    t = os.path.join(data, "tables")
    return content_hash(pd.read_parquet(os.path.join(t, "items.parquet")),
                        pd.read_parquet(os.path.join(t, "issues.parquet"))) == meta["content_sha256"]


# ---------------------------------------------------------------- the checks
class Checks:
    """Prints one line per check, and counts."""

    def __init__(self):
        self.problems = self.unchecked = 0

    def __call__(self, issue: int | None, what: str, good: bool | None, detail: dict | None = None) -> None:
        """good is None for what cannot be checked any more."""
        self.problems += good is not None and not good
        self.unchecked += good is None
        print(json.dumps({"issue": issue, "check": what, "ok": None if good is None else bool(good),
                          **({"detail": detail} if detail else {})}, default=str), flush=True)


class Node:
    """The chain. Each thing is asked once, however many issues need the answer, and nothing new after `until`."""

    def __init__(self, chain: Chain):
        self.chain, self.known, self.up, self.until = chain, {}, float("-inf"), float("inf")

    def ask(self, what: str, *args) -> tuple[object, str | None]:
        """(answer, None), or (None, why not): a node that keeps only recent blocks cannot tell about an old one. A node
        that does not answer at all ends the run."""
        key = (what, *args)
        if key not in self.known:
            if time.monotonic() > self.until:
                return None, "no time left; --minutes gives more"
            try:
                self.known[key] = getattr(self.chain, what)(*args), None
            except Exception as e:
                self.known[key] = None, f"{type(e).__name__}: {e}"[:300]
                if time.monotonic() - self.up > 60:
                    try:
                        self.chain.metagraph()
                    except Exception as e2:
                        raise Stopped(f"the chain does not answer, run this again: {type(e2).__name__}: {e2}") from e2
                    self.up = time.monotonic()
        return self.known[key]


def settings(r: dict) -> dict:
    return {"genesis_week": r["genesis_week"], "deadline_shift_days": float(r.get("deadline_shift_days", 0)),
            "owner_hotkeys": sorted(r.get("owner_hotkeys", [])), "burn_uid": r["burn_uid"]}


def check_settings(recs: list[dict], node: Node | None, check: Checks) -> None:
    """What the validator chose for itself. It is shown, because no other line would give it away."""
    r, first, good, note = recs[0], settings(recs[0]), True, None
    other = next((x["issue"] for x in recs if settings(x) != first), None)
    if other is not None:
        good, note = False, f"issue {other} was scored with other settings than issue {r['issue']}"
    elif first["deadline_shift_days"] and node is not None and not node.chain.network.startswith(LOCAL):
        good, note = False, "deadlines may be moved only in a rehearsal on a local chain"
    elif first["deadline_shift_days"]:
        note = "a rehearsal: its deadlines were moved, and its mirrors are read from the publisher's copies"
    elif node is not None:
        mg, error = node.ask("metagraph", *([int(r["block"])] if r.get("block") else []))
        if not error:
            coldkey = dict(zip(mg["hotkeys"], mg["coldkeys"] or []))
            burn = next((hk for hk, u in r["uid_of"].items() if int(u) == int(first["burn_uid"])), "nobody")
            strangers = sorted(hk for hk in {*first["owner_hotkeys"], burn}
                               if hk != mg["owner_hotkey"] and coldkey.get(hk, "") != mg["owner_coldkey"])
            if strangers:
                good, note = False, f"these do not belong to the subnet's owner: {', '.join(strangers)}"
        else:
            good, note = None, error
    check(None, "settings", good, {**first, **({"note": note} if note else {})})


def check_complete(r: dict, before: dict | None, check: Checks) -> None:
    """Nobody who was registered may lack scores, no seal may be for a week that cannot be drawn, no issue may be left out."""
    n, genesis, seals = int(r["issue"]), int(r["genesis_week"]), r["commitments"]
    odd = [f"{hk} was registered and is not scored" for hk in r["uid_of"] if hk not in seals]
    odd += [f"{hk} has scores or seals, not both" for hk in r["miners"].keys() ^ seals.keys()]
    odd += [f"{hk} cannot have a seal for week {w}" for hk, ws in seals.items() for w in ws if not max(genesis, n - H_WEEKS) <= int(w) < n]
    if before and n != int(before["issue"]) + 1:
        odd.append(f"there is no issue {int(before['issue']) + 1}")
    check(n, "complete", not odd, {"note": odd[:10]} if odd else None)


def check_seals(r: dict, miners: list[MinerInputs], node: Node, dates: pd.Series, check: Checks) -> None:
    """One issue's registrations and commitments, as the validator archived them, against the chain."""
    n, uid_of = int(r["issue"]), {hk: int(u) for hk, u in r["uid_of"].items()}

    def due(w: int) -> int:
        return archive.deadline_ts(dates[w]) + rehearsal_shift(r)

    def why(error: str | None) -> dict | None:
        return {"error": error} if error else None
    if r.get("block") is None:
        check(n, "hotkeys", None if rehearsal_shift(r) else False, {"note": "the archive does not say at which block they were read"})
    else:
        look = int(r["block"])
        (mg, e1), (at, e2), (now, _) = node.ask("metagraph", look), node.ask("block_timestamp", look), node.ask("metagraph")
        never = look < 1 or not e2 and at < due(n) - CLOCKS          # nobody can have looked at such a block,
        if now and look > now["block"]:                              # or at one that cannot be made yet, at 12 seconds for each
            head, error = node.ask("block_timestamp", now["block"])
            never = not error and head + 12 * (look - now["block"]) > time.time() + CLOCKS
        check(n, "hotkeys", False if never else None if e1 or e2 else uid_of == {hk: u for u, hk in enumerate(mg["hotkeys"])}, why(e1 or e2))

    left_out, unknown = [], None
    for m in miners:
        for w in (w for w in range(max(int(r["genesis_week"]), n - H_WEEKS), n) if w in dates.index):
            c = m.commitments.get(w)
            if c is None and m.hotkey not in uid_of:
                continue                             # a head that has left is scored as a miner that sealed nothing
            held, error = node.ask("read_table_commitment", m.hotkey, w)
            if (c is None or held != c) and r.get("block") is not None:     # gone, sealed again or swapped since: what was there at the look?
                held, error = node.ask("read_table_commitment", m.hotkey, w, int(r["block"]))
            if c is None:
                made, error = node.ask("block_timestamp", held.block) if held else (float("inf"), error)
                unknown = unknown or error
                if not error and made < due(w):
                    left_out.append({"hotkey": m.hotkey, "week": w, "block": held.block})
                continue
            check(n, f"commitment {m.hotkey[:8]} week {w}", None if error else held == c, why(error))
            made, error = node.ask("block_timestamp", c.block) if c.block is not None else (float("inf"), None)
            check(n, f"on_time {m.hotkey[:8]} week {w}", None if error else (made < due(w)) == bool(m.on_time.get(w)), why(error))
    check(n, "left_out", False if left_out else None if unknown else True, {"seals": left_out} if left_out else why(unknown))


def check_on_chain(recs: list[dict], validator: str, node: Node, dates: pd.Series, check: Checks) -> None:
    """The newest archived weights against those the chain holds for the validator now. New weights are committed first and
    opened by the chain later, and for that long the last issue's are still there: that is unchecked, not a problem. A day
    after the deadline with nothing on the way, it is one."""
    n = int(recs[-1]["issue"])
    (mg, e1), (held, e2) = node.ask("metagraph"), node.ask("validator_weights", validator)
    if e1 or e2:
        return check(n, "on_chain", None, {"validator": validator, "error": e1 or e2})

    def expected(r: dict) -> dict[str, float]:
        """What the validator sends for an issue: a uid that has changed hands since is a stranger's, and its share is burned."""
        now, was, total, out = mg["hotkeys"], {int(u): hk for hk, u in r["uid_of"].items()}, sum(r["weights"]) or 1, Counter()
        for u, w in zip(r["uids"], r["weights"]):
            u = u if now[u:u + 1] == [was.get(u)] else int(r["burn_uid"])
            out[now[u] if u < len(now) else "nobody"] += w / total
        return {hk: w for hk, w in out.items() if w}

    def same(a: dict, b: dict) -> bool:
        return all(abs(a.get(k, 0) - b.get(k, 0)) < 1e-4 for k in a.keys() | b.keys())         # the chain rounds to 1/65535
    want, has, about = expected(recs[-1]), held["shares"], {"validator": validator}
    if same(want, has):
        return check(n, "on_chain", True, about)
    older = next((int(r["issue"]) for r in reversed(recs[:-1]) if has and same(expected(r), has)), None)
    note = f"the chain still holds the weights of issue {older}" if older else "the chain holds other weights" if has else "the chain holds no weights of this validator"
    waits = held["pending"] or time.time() < archive.deadline_ts(dates[n]) + DAY
    note += ". Newer ones are committed, and the chain has not opened them yet" if held["pending"] else ""
    check(n, "on_chain", None if waits and (older or not has) else False, {**about, "recomputed": want, "on_chain": has, "note": note})


class Mirrors:
    """Reads the miners' files again, in a limited time that no miner can use up alone."""

    def __init__(self, base: str, copies: dict[str, str], total: float, leaders: set[str]):
        self.base, self.copies, self.total, self.leaders = base, copies, total, leaders
        self.spent = Counter()                       # hotkey -> seconds it has cost us
        self.dead: dict[str, dict] = {}              # hotkey -> its mirrors that did not answer, which are not asked again

    def rescore(self, r: dict, miners: list[MinerInputs], score: Callable, until: float) -> tuple[list, dict[str, dict]]:
        """One issue scored again, and notes on the miners whose files are not the ones the validator read: a mirror and
        its "status" now, is its file "changed", did the "copy" serve instead, are we "unsure" because our time ran out or
        the publisher does not answer, and how many forecasts the mirrors prove now ("valid_now")."""
        n, shift, notes, done = int(r["issue"]), rehearsal_shift(r), {}, {}

        def fetch(m: MinerInputs, wanted: set, first: bool) -> dict | None:
            t, then, dead = time.monotonic(), missed(r, m.hotkey), self.dead.setdefault(m.hotkey, {})
            most = QUICK if first else self.total / 15
            seconds = min(most, until - t)
            read = functools.partial(read_miner, m, n, wanted, public=not shift, copies=self.copies if shift else None)
            records, now = read({**dead, **then}, ours=lambda took: internet_ok(), seconds=seconds, attempts=1 if first else 2)
            took = time.monotonic() - t
            self.spent[m.hotkey] += took
            silent = {a: v for a, v in now.items() if v[0] == "unreachable" and a not in then and a not in dead}
            if first and silent:
                return None                          # again, once everybody has had a turn
            if took < seconds or seconds == most:    # it had its chance, and did not just meet the end of our time
                dead.update(silent)
            other = changed(r, m.hotkey, now)
            has_copy = m.hotkey in self.leaders or self.base.startswith("file:")          # a published bundle holds only the leaders'
            found, copy = kept_copy(self.base, m.hotkey, n, wanted) if other and has_copy else ("absent", {})
            if other or then:
                late = read({a: ("ok", None) for a in mirrors(m) if a not in then}, seconds=min(QUICK, until - time.monotonic()), attempts=1)[0] if then else {}
                a = min(other or then)
                notes[m.hotkey] = {"mirror": a, "status": "not asked" if other and seconds <= 0 else now[a][0], "changed": bool(other), "copy": bool(copy),
                                   "unsure": not copy and (found == "unreachable" or bool(other) and seconds <= 0 or bool(shift) and "unreachable" in other.values()),
                                   "valid_now": sum(m.hotkey not in s.gate_fail for s in score([replace(m, reveals={**late, **records})]))}
            return copy or records
        for first in (True, False):
            order = sorted(miners, key=lambda m: (m.hotkey not in self.leaders, self.spent[m.hotkey]))
            res = score(order, fetch=functools.partial(fetch, first=first), kept=done)
        return res, notes


def proved(result: dict) -> dict:
    """A miner's result without the names of the gates that failed: a copy holds only forecasts that passed them all."""
    return {k: v.get("ok", 0) if isinstance(v, dict) else v for k, v in result.items()}


def explain(note: dict, counted: int) -> dict:
    """What to know about a miner's line when its files are not the ones the validator read."""
    about = {"mirror": note["mirror"], "status": note["status"]}
    if note["valid_now"] > counted:
        return {**about, "valid_now": note["valid_now"], "note": f"the validator counted {counted} forecasts, and the mirror proves more now. "
                "Nobody can tell from here which of the two was late"}
    if note["copy"]:
        return {**about, "note": "the mirror no longer serves the file that was scored. These are the forecasts that the validator kept, and "
                "each of them opens the miner's seal"}
    if note["unsure"]:
        return {**about, "note": "no time was left for this mirror; --minutes gives more" if note["status"] == "not asked" else
                "neither this mirror nor the publisher of the validator's copy answers; run this again"}
    return {**about, "note": "this is the mirror, not the validator: it no longer serves the file that was scored, so this miner's score "
            "cannot be recomputed"} if note["changed"] else {}


def replay(a: argparse.Namespace, tmp: str, check: Checks) -> int:
    """Every check. Returns the number of issues."""
    copies = {}
    if a.url:
        pub, base = fetch_published(a.url, tmp), a.url.rstrip("/")
        a.data, a.archive = tmp, os.path.join(tmp, "archive")
        # a rehearsal's mirrors were on localhost: read its copies instead. A wrong copy fails its Merkle proof.
        copies = {k: f"{base}/{v}" for k, v in pub.get("mirror_copies", {}).items()}
        if not bundle_matches(a.data, pub):
            raise Stopped("the published files do not belong together. If a new issue has just come out, run this again in ten minutes")
        check(None, "bundle_content", True, {"content_sha256": pub["content_sha256"]})
    else:
        base = Path(os.path.abspath(a.archive)).parent.as_uri()
    recs = load_archive(a.archive)
    if not recs:
        raise Stopped("no issue<N>.json files found")
    dates = archive.issue_dates(a.data)
    items = load_items(os.path.join(a.data, "tables"))
    qi = QueueIndex(items)
    node = Node(Chain(a.network, a.netuid, dry_run=True)) if a.netuid is not None else None
    check_settings(recs, node, check)
    owners = set(recs[0].get("owner_hotkeys", []))
    state = CrownState(head=min(owners, default="owner"), owner_hotkeys=owners)
    start, total = time.monotonic(), a.minutes * 60
    files = Mirrors(base, copies, total, owners.union(*map(deciding, recs)))
    unread = False                                   # is there a file we never got, and that the crown may rest on?
    for i, r in enumerate(recs):
        n, until = int(r["issue"]), start + total * (i + 1) / len(recs)          # every issue gets its share of the time
        if n not in dates.index:
            raise Stopped(f"issue {n} is not in the gazette archive that you gave: bring it up to date, then run this again")
        rnd_round = quicknet_round_at(beacon_time_for_issue(dates[n]))
        check(n, "drand_round", rnd_round == int(r["drand_round"]), {"expected": rnd_round, "archived": r["drand_round"], "gazette_date": dates[n]})
        try:
            rnd = drand_randomness(rnd_round)
        except RuntimeError as e:
            raise Stopped(f"drand does not answer, run this again: {e}") from e
        check(n, "randomness", rnd == r["randomness"])
        miners = [archived_miner(r, hk) for hk in r["commitments"]]
        check_complete(r, recs[i - 1] if i else None, check)
        weeks = [w for w in range(max(int(r["genesis_week"]), n - H_WEEKS), n) if w in dates.index]
        for m in miners:
            state.register_seals(m.hotkey, [w for w, ok in m.on_time.items() if ok], weeks)
        if node is not None:
            node.until = until - total / len(recs) / 2
            check_seals(r, miners, node, dates, check)
        scored = scored_items(items, n)
        score = functools.partial(score_issue, n, scored, qi, rnd, genesis=int(r["genesis_week"]))
        res, notes = files.rescore(r, miners, score, until)
        for m in miners:
            arch, note = r["miners"].get(m.hotkey, {}), notes.get(m.hotkey)
            # mean_error and gates are in every archive, the other fields only in newer ones
            new = {k: v for k, v in miner_result(res, m.hotkey, state.first_week.get(m.hotkey)).items() if k in arch or k in ("mean_error", "gates")}
            old, counted = {k: arch.get(k) for k in new}, (arch.get("gates") or {}).get("ok", 0)
            good = proved(new) == proved(old) if note and note["copy"] else new == old
            if note and note["changed"] and not note["copy"] and not good:
                good, unread = None, unread or note["unsure"]
                for s, x in zip(res, score([m])):    # for the head and the weights, as if nothing had been revealed
                    s.errors.update(x.errors)
                    s.gate_fail.update(x.gate_fail)
            if note and good and note["valid_now"] > counted:
                good = None
            check(n, f"score {m.hotkey[:8]}", good, {"recomputed": new, "archived": old, **(explain(note, counted) if note else {})})
        meta = {int(x.pid): (x.agent, x.applicant, x.nice1) for x in scored.itertuples()}
        uid_of = {hk: int(u) for hk, u in r["uid_of"].items()}
        state.on_issue(n, res, meta, rnd, list(uid_of))
        uids, wts, _ = state.weights(uid_of, int(r["burn_uid"]))
        wrong = None if unread else False
        check(n, "head", state.head == r["head"] or wrong, {"recomputed": state.head, "archived": r["head"]})
        check(n, "weights", (uids, wts) == (r["uids"], r["weights"]) or wrong,
              {"recomputed": [uids, wts], "archived": [r["uids"], r["weights"]]})
    if node is not None and not rehearsal_shift(recs[-1]):
        node.until = start + total
        check_on_chain(recs, a.validator or min(owners, default=""), node, dates, check)
    return len(recs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None, help="a directory published by clearance.bundle --archive (http, https or file)")
    ap.add_argument("--data", default=None, help="a gazette archive dir (clearance.archive layout)")
    ap.add_argument("--archive", default=None, help="the validator's archive dir of issue<N>.json files")
    ap.add_argument("--network", default="test")
    ap.add_argument("--netuid", type=int, default=None, help="also check registrations and commitments against the chain")
    ap.add_argument("--validator", default=None, help="whose weights on chain to compare: a hotkey (default: the subnet owner's in the archive)")
    ap.add_argument("--minutes", type=float, default=30.0, help="the longest wait for the chain and the miners' mirrors")
    a = ap.parse_args()
    if bool(a.url) == bool(a.data and a.archive):
        ap.error("pass either --url, or both --data and --archive")
    check = Checks()
    try:
        with tempfile.TemporaryDirectory(prefix="clearance-verify-") as tmp:
            issues = replay(a, tmp, check)
    except (Stopped, ValidatorOffline) as e:
        reason = "your own connection does not work, run this again" if isinstance(e, ValidatorOffline) else str(e)[:600]
        print(json.dumps({"stopped": reason, "problems": check.problems}), flush=True)
        sys.exit(1 if check.problems else 2)
    print(json.dumps({"issues": issues, "problems": check.problems, **({"unchecked": check.unchecked} if check.unchecked else {})}), flush=True)
    sys.exit(1 if check.problems else 0)


if __name__ == "__main__":
    main()
