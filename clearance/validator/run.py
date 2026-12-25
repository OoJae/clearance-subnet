"""Weekly validator cycle against the live gazette and chain.

    python -I -m clearance.validator.run --data DIR --netuid N --genesis-week W --start-issue W+1
                                         [--network test] [--wallet NAME --hotkey NAME] [--apply] [--once]

Every poll: fetch any newly published gazette issues into the shared archive (clearance.archive). Then,
for each issue N not yet scored whose deadline passed ten minutes ago (Saturday 03:00 UTC after N, by when every
table for week N is sealed and every reveal for issue N is published):
  1. take the scored items: eligible applications whose first merit decision is in N
  2. fetch the drand quicknet beacon for N and draw each item's scored week (never before genesis)
  3. for every miner hotkey, read its channel commitments for the drawn weeks and check each was made
     before its sealing deadline (block timestamp). Who is registered and what they had sealed is read as of one
     block, that of the first look, however long the rest takes
  4. one miner at a time, fetch <mirror>/reveals/<N>.jsonl.gz and score it with the gates
     (clearance.validator.scoring); then update the crown state and compute the weights
  5. archive every input for `verify`, and set the weights (only with --apply; dry run otherwise)

A reveal file is written by a stranger. Whatever is wrong with it, or with the address it is at, costs that miner
its own items and nobody else's: see read_miner. Trouble on our side is never a miner's fault: when the chain or
our own line fails, the whole issue waits for a later poll. It also waits, but not for ever, when a mirror does not
answer: many miners keep their files with the same host, and that host can be down for a while. Meanwhile everybody
else's file is read and scored once, and nobody who has been read is asked again.

What the miners revealed and proved is kept in <data>/validator/kept/<hotkey>/reveals/<N>.jsonl.gz: a miner may take
its files down later, and anybody who checks the weights needs the leader's.

--deadline-shift-days moves every deadline later, so a rehearsal on a local chain can replay past weeks
with commitments made today. Never use it on testnet or mainnet.
"""
from __future__ import annotations

import argparse
import contextlib
import functools
import glob
import gzip
import hashlib
import io
import json
import os
import pickle
import sys
import time
from collections import Counter
from collections.abc import Callable

from .. import archive
from ..bundle import deciding
from ..chain import DRAND_ENDPOINTS, Chain, TableCommitment, drand_randomness
from ..protocol.horizon import H_WEEKS, QUICKNET_CHAIN, beacon_time_for_issue, quicknet_round_at
from ..rpi.queue import QueueIndex, load_items, scored_items
from .scoring import MinerInputs, miner_result, score_issue
from .state import K_LOOKS, CrownState

# What a reveal file may cost us. With twelve weekly tables in play, an honest one has about 10,000 lines of up to 1,500
# characters: 4 MB packed, 14 MB unpacked, and three times that in a very busy week.
MAX_PACKED, MAX_UNPACKED, MAX_LINES, MAX_LINE = 32 << 20, 128 << 20, 500_000, 16 << 10
DOWNLOAD_SECONDS = 600.0               # one attempt at one file
MINER_SECONDS = 900.0                  # everything we wait for one miner: all its mirrors, attempts and pauses
QUICK_SECONDS = 120.0                  # the same when we go round for the first time, with one attempt at each file
PATIENCE = 6 * 3600                    # after the deadline: until then a mirror that does not answer is asked again at every poll
SETTLE = 600                           # after the deadline: GitHub can say for five minutes that a file just pushed is not there
# Two public files of a known size, on two networks, to measure our own line with (see line_ok).
LINE_TEST = (("https://speed.cloudflare.com/__down?bytes=500000", 500_000),
             ("https://files.pythonhosted.org/packages/55/3a/5121b58b578a598b269537e09a316ad2a94fdd561a2c6eb75cd68578cc6b/"
              "setuptools-69.0.3-py3-none-any.whl", 819_530))
DAY = 86400


class ValidatorOffline(Exception):
    """The validator's own line is down or too slow: scoring now would punish miners for our outage."""


def internet_ok() -> bool:
    """Can this machine reach the public internet right now? (drand's info page, any mirror)"""
    return any(archive.http_fetch(f"{b}/{QUICKNET_CHAIN}/info", 1 << 16, timeout=30, total=30)[0] == "ok"
               for b in DRAND_ENDPOINTS)


def line_ok() -> bool:
    """Does a public file come in at the pace at which the largest reveal file fits DOWNLOAD_SECONDS (56 KB/s)?
    Then a download that ran out of time did so because of the mirror, not because of us."""
    for url, size in LINE_TEST:
        raw = archive.http_fetch(url, 2 * size, total=size * DOWNLOAD_SECONDS / MAX_PACKED)[1]
        if raw is not None and len(raw) >= size:
            return True
    return False


def our_line_works(took: float) -> bool:
    """Is a download that failed after `took` seconds the mirror's doing? Our own line is asked anew every time."""
    return internet_ok() and (took < 10 or line_ok())


def parse_record(line: bytes, wanted: set | None) -> tuple[tuple[int, int], dict] | None:
    """(process, week) and the three fields scoring reads. A line that names no application and week is None. One that
    names them but holds no proof of a sane size comes back empty, and that item fails its leaf gate."""
    odd = (ValueError, TypeError, LookupError, ArithmeticError, RecursionError)
    try:
        r = json.loads(line.decode("utf-8", "replace"))
        key = (int(r["p"]), int(r["w"]))
    except odd:
        return None
    if wanted is not None and key not in wanted:
        return None
    try:
        i, leaf, path = int(r["i"]), r["leaf"], r["path"]
        if isinstance(path, list) and len(path) <= 40 and all(isinstance(h, str) and len(h) <= 200 for h in (leaf, *path)):
            # spelled our way: blanks and capitals in the hex would let a stranger write into what we keep and publish
            return key, {"i": i, "leaf": bytes.fromhex(leaf).hex(), "path": [bytes.fromhex(h).hex() for h in path]}
    except odd:
        pass
    return key, {}


def parse_reveals(raw: bytes, wanted: set | None = None) -> dict:
    """The records of a reveal file, (process, week) -> record, and of several with one key the last. A file that cannot
    be unpacked to its end within our limits reveals nothing. `wanted` names the only keys worth keeping."""
    out, size, lines, cut = {}, 0, 0, False
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
            while line := f.readline(MAX_LINE):        # unpacks a little at a time, however much there is
                size, lines = size + len(line), lines + 1
                if size > MAX_UNPACKED or lines > MAX_LINES:
                    return {}
                rest, cut = cut, not line.endswith(b"\n")
                if rest or (cut and len(line) == MAX_LINE):
                    continue                           # a piece of a line that is too long
                if got := parse_record(line, wanted):
                    out[got[0]] = got[1]
    except MemoryError:                                # our own trouble, not the file's
        raise
    except Exception:                                  # cut off, corrupt, or no gzip file at all
        return {}
    return out


def read_mirror(mirror: str, n: int, wanted: set | None = None, attempts: int = 5, wait: float = 20.0,
                end: float = float("inf"), ours: Callable[[float], bool] | None = None, **kw) -> tuple[str, dict, str | None]:
    """("ok" | "absent" | "unreachable", reveals, SHA-256 of the file). Only "unreachable" is tried again, and only
    until `end` (time.monotonic()): "absent" is the miner's doing. With `ours`, every failed attempt must be followed by
    proof that our own line works, or the validator counts as offline."""
    url = f"{mirror.rstrip('/')}/reveals/{n}.jsonl.gz"
    for i in range(attempts):
        start = time.monotonic()
        if start >= end:
            break
        status, raw = archive.http_fetch(url, MAX_PACKED, total=min(DOWNLOAD_SECONDS, end - start), **kw)
        if status == "ok":
            return status, parse_reveals(raw, wanted), hashlib.sha256(raw).hexdigest()
        if status == "absent":
            return status, {}, None
        if ours is not None and not ours(time.monotonic() - start):
            raise ValidatorOffline(f"cannot read {url}, and our own line is down or slow; issue {n} waits for the next poll")
        if i < attempts - 1:
            time.sleep(max(0.0, min(wait, end - time.monotonic())))
    return "unreachable", {}, None


def fetch_reveals_status(mirror: str, n: int, attempts: int = 5, wait: float = 20.0) -> tuple[str, dict]:
    """One file from any address, with nothing left out: for tests and for looking at a mirror by hand."""
    return read_mirror(mirror, n, None, attempts, wait)[:2]


def mirrors(m: MinerInputs) -> list[str]:
    """The addresses in a miner's on-time seals, the newest seal's first."""
    return list(dict.fromkeys(m.commitments[w].mirror for w in sorted(m.commitments, reverse=True) if m.on_time.get(w)))


def read_miner(m: MinerInputs, n: int, wanted: set | None = None, known: dict | None = None, public: bool = True,
               copies: dict[str, str] | None = None, ours: Callable[[float], bool] | None = None,
               seconds: float | None = None, attempts: int = 5) -> tuple[dict, dict]:
    """A miner's reveals for issue n, and {mirror: (status, SHA-256 of its file)} for the mirrors of its on-time seals.
    The validator, clearance.verify and clearance.report all read miners with this, so they see the same thing.
      known    mirrors whose result is already known, which are not asked again
      public   refuse mirrors on this machine or in its network; only rehearsals have any
      copies   address prefix -> where the publisher of a rehearsal keeps copies of what was there
    Mirrors are http or https. The newest seal's has the last word, and all of them together get `seconds`
    (MINER_SECONDS): a miner that keeps us waiting loses its own items."""
    end, records, seen = time.monotonic() + (MINER_SECONDS if seconds is None else seconds), {}, {}
    for a in mirrors(m):
        if known and a in known:
            seen[a] = known[a]
            continue
        src = next((v + a[len(k):] for k, v in (copies or {}).items() if a.startswith(k)), None)
        kw = {"schemes": ("http", "https"), "public": public} if src is None else {}
        try:
            status, got, sha = read_mirror(a if src is None else src, n, wanted, attempts, end=end, ours=ours, **kw)
        except (ValidatorOffline, MemoryError):
            raise
        except Exception as e:                         # nothing should get here; if it does, it stops at this miner
            print(json.dumps({"unreadable": m.hotkey, "error": f"{type(e).__name__}: {e}"[:400]}), file=sys.stderr, flush=True)
            status, got, sha = "absent", {}, None
        seen[a] = (status, sha)
        records = {**got, **records}
    return records, seen


class Validator:
    def __init__(self, a):
        self.a = a
        self.D = a.data
        self.vdir = os.path.join(self.D, "validator")
        os.makedirs(self.vdir, exist_ok=True)
        self.chain = Chain(a.network, a.netuid, dry_run=not a.apply)
        self.wallet = f"{a.wallet}/{a.hotkey}"      # hotkey-signed weights; a rehearsal may swap in dev keys
        self.owners = {h for h in a.owner_hotkeys.split(",") if h}
        sp = os.path.join(self.vdir, "state.pkl")
        if os.path.exists(sp):
            self.state = pickle.load(open(sp, "rb"))
        else:
            self.state = CrownState(head=min(self.owners, default="owner"), owner_hotkeys=self.owners)
        pp = os.path.join(self.vdir, "progress.json")
        prog = json.load(open(pp)) if os.path.exists(pp) else {}
        self.next_issue = prog.get("next_issue", a.start_issue)
        self.last_weights = prog.get("weights")          # [uids, weights, their hotkeys] from the latest scored issue
        self.last_set_ts = prog.get("last_set_ts", 0)
        if self.next_issue is None:
            sys.exit("pass --start-issue (the first decision issue to score, usually genesis week + 1)")
        self.shift = int(a.deadline_shift_days * DAY)
        bp = os.path.join(self.vdir, "block_times.json")
        self.block_times = {int(k): v for k, v in json.load(open(bp)).items()} if os.path.exists(bp) else {}
        # What a pass that was cut short had found out already, so that the next one gets further:
        self.look = {}             # issue -> who was registered, and at which block: the issue is scored as the chain was there
        self.seals = {}            # (issue, hotkey, week) -> the commitment, or None
        self.kept = {}             # the results of the miners that are done: see score_issue
        self.seen = {}             # hotkey -> what read_miner said about its mirrors
        self.silent = {}           # hotkey -> a mirror that did not answer at its first turn: it gets no second one

    def block_time(self, block: int) -> int:
        """Unix time of a block, cached on disk: a block's time never changes, and the first lookup
        (about a week after a seal) is well inside a public node's state window, later ones may not be."""
        if block not in self.block_times:
            self.block_times[block] = self.chain.block_timestamp(block)
        return self.block_times[block]

    def seal(self, n: int, hotkey: str, week: int) -> TableCommitment | None:
        """A miner's commitment for a week before n, read from the chain once per issue. A full subnet needs thousands of
        these reads, and the node may refuse one of them. The week's deadline is over: a later seal would not count."""
        k, look = (n, hotkey, week), self.look[n]["block"]
        if k not in self.seals:
            try:
                self.seals[k] = self.chain.read_table_commitment(hotkey, week, look)
            except Exception:              # refused this once, or the node keeps only the newest blocks
                try:
                    self.chain.block_timestamp(look)
                except Exception:
                    look = None
                self.seals[k] = self.chain.read_table_commitment(hotkey, week, look)
        return self.seals[k]

    def made_before(self, block: int | None, end: int) -> bool:
        """Was this block made before `end`? A miner can seal a week long ahead, in a block whose time the node may no
        longer know. Later blocks have later times, so the other blocks looked up then tell, if they can."""
        if block is None:
            return False
        try:
            return self.block_time(block) < end
        except Exception:
            if any(b > block and t < end for b, t in self.block_times.items()):
                return True
            if any(b < block and t >= end for b, t in self.block_times.items()):
                return False
            raise

    def deadline(self, date: str) -> int:
        return archive.deadline_ts(date) + self.shift

    def save(self) -> None:
        sp = os.path.join(self.vdir, "state.pkl")
        with open(sp + ".tmp", "wb") as f:
            pickle.dump(self.state, f)
        os.replace(sp + ".tmp", sp)
        pp = os.path.join(self.vdir, "progress.json")
        with open(pp + ".tmp", "w") as f:
            json.dump({"next_issue": self.next_issue, "weights": self.last_weights,
                       "last_set_ts": self.last_set_ts}, f)
        os.replace(pp + ".tmp", pp)
        bp = os.path.join(self.vdir, "block_times.json")
        with open(bp + ".tmp", "w") as f:
            json.dump({str(k): v for k, v in sorted(self.block_times.items())}, f)
        os.replace(bp + ".tmp", bp)

    def due(self, dates) -> bool:
        n = self.next_issue
        return n in dates.index and time.time() >= self.deadline(dates[n]) + SETTLE

    def score(self, n: int, dates) -> dict:
        a = self.a
        with archive.consistent(self.D):
            items = load_items(os.path.join(self.D, "tables"))
        qi = QueueIndex(items)
        scored = scored_items(items, n)
        rnd_round = quicknet_round_at(beacon_time_for_issue(dates[n]))
        try:
            rnd = drand_randomness(rnd_round)
        except RuntimeError as e:
            raise ValidatorOffline(str(e)) from e
        state = self.state.copy()       # a pass that is cut short leaves no trace
        if n not in self.look:          # one look for all passes; clearance.verify looks at the same block
            mg = self.chain.metagraph()
            if not self.shift and self.chain.block_timestamp(mg["block"]) < self.deadline(dates[n]):
                self.chain._sub = None      # the next poll connects anew, perhaps to another node
                raise ValidatorOffline("the chain, or the node that we ask, stands still at a block from before the deadline")
            self.look[n] = mg
        mg = self.look[n]
        uid_of = {hk: uid for uid, hk in enumerate(mg["hotkeys"])}
        weeks = [w for w in range(max(a.genesis_week, n - H_WEEKS), n) if w in dates.index]
        # owners too: the owner's baseline is the starting head, scored, but it gets no miner weight
        miners = [MinerInputs(hk, {w: c for w in weeks if (c := self.seal(n, hk, w)) is not None}, {}) for hk in uid_of]
        if state.head not in uid_of:    # no longer registered: unless it is scored, nobody can ever beat it
            miners.append(MinerInputs(state.head, {}, {}))
        seals = [(m, w, c.block) for m in miners for w, c in m.commitments.items()]
        for m, w, block in sorted(seals, key=lambda s: -(s[2] or 0)):          # newest first: see made_before
            m.on_time[w] = self.made_before(block, self.deadline(dates[w]))
        for m in miners:
            state.register_seals(m.hotkey, [w for w, ok in m.on_time.items() if ok], weeks)
        waiting = {}                    # hotkey -> a mirror of it that does not answer

        def fetch(m: MinerInputs, wanted: set, first: bool, seconds: float) -> dict | None:
            self.resend(late=2)         # many slow mirrors in a row can take hours
            if first and m.hotkey in self.silent:      # asked at an earlier poll: hundreds of first turns take longer than our line may hold
                waiting[m.hotkey] = self.silent[m.hotkey]
                return None
            records, seen = read_miner(m, n, wanted, public=not self.shift, ours=our_line_works, seconds=seconds, attempts=1 if first else 5)
            silent = [x for x, (status, _) in seen.items() if status == "unreachable"]
            if silent and (first or time.time() < self.deadline(dates[n]) + PATIENCE):
                waiting[m.hotkey] = self.silent[m.hotkey] = min(silent)
                return None
            waiting.pop(m.hotkey, None)
            self.seen[m.hotkey] = seen
            return records

        def go_round(**kw) -> list:     # those with the fewest addresses first: they wait for nobody who hands us a dozen
            return score_issue(n, scored, qi, rnd, sorted(miners, key=lambda m: len(mirrors(m))), genesis=a.genesis_week,
                               fetch=functools.partial(fetch, **kw), kept=self.kept, proven=functools.partial(self.keep_reveals, n))
        res = go_round(first=True, seconds=QUICK_SECONDS)
        if waiting:                     # only now the ones that need patience, and not more of it than one poll can have
            res = go_round(first=False, seconds=max(QUICK_SECONDS, min(MINER_SECONDS, PATIENCE / len(waiting))))
        if waiting:
            more = f" (and {len(waiting) - 1} more like it)" if len(waiting) > 1 else ""
            raise ValidatorOffline(f"{min(waiting.values())} does not answer{more}; issue {n} waits for it until {PATIENCE // 3600} "
                                   "hours after the deadline")
        meta = {int(r.pid): (r.agent, r.applicant, r.nice1) for r in scored.itertuples()}
        looks = state.on_issue(n, res, meta, rnd, list(uid_of))
        uids, wts, shares = state.weights(n, uid_of, a.burn_uid)
        per_miner = {m.hotkey: {"uid": uid_of.get(m.hotkey), **miner_result(res, m.hotkey, state.first_week.get(m.hotkey)),
                                "weeks_committed": sorted(m.commitments),
                                "weeks_on_time": sorted(w for w, ok in m.on_time.items() if ok)} for m in miners}
        summary = {"issue": n, "drand_round": rnd_round, "scored_items": len(scored),
                   "items_with_week": len(res), "head": state.head, "uids": uids, "weights": wts,
                   "shares": shares, "miners": per_miner, "looks": looks}
        print(json.dumps(summary, default=str), flush=True)
        path = os.path.join(self.vdir, "archive", f"issue{n}.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w") as f:
            json.dump({**summary, "randomness": rnd, "genesis_week": a.genesis_week,
                       "deadline_shift_days": a.deadline_shift_days, "block": mg["block"], "uid_of": uid_of,
                       "burn_uid": a.burn_uid, "owner_hotkeys": sorted(self.owners),
                       "commitments": {m.hotkey: {w: [c.week, c.root.hex(), c.n, c.queue_hash.hex(), c.mirror, c.block, c.bound]
                                                  for w, c in m.commitments.items()} for m in miners},
                       "on_time": {m.hotkey: {w: m.on_time[w] for w in m.commitments} for m in miners},
                       "block_times": {c.block: self.block_times[c.block] for m in miners
                                       for c in m.commitments.values() if c.block in self.block_times},
                       "mirror_status": {m.hotkey: {x: st for x, (st, _) in self.seen[m.hotkey].items()} for m in miners},
                       "mirror_sha256": {m.hotkey: {x: sha for x, (_, sha) in self.seen[m.hotkey].items() if sha} for m in miners}},
                      f, default=str)
        os.replace(path + ".tmp", path)
        for x in (self.look, self.seals, self.kept, self.seen, self.silent):
            x.clear()
        self.state, self.last_weights, self.last_set_ts = state, [uids, wts, [mg["hotkeys"][u] for u in uids]], 0      # due until the chain takes them
        self.drop_reveals(n)
        self.send()
        return summary

    def keep_reveals(self, n: int, m: MinerInputs, records: list[dict]) -> None:
        """Write down what a miner proved, laid out like a mirror. No other word of its file gets in, so a stranger cannot
        make us keep, or publish, anything but forecasts."""
        path = os.path.join(self.vdir, "kept", m.hotkey, "reveals", f"{n}.jsonl.gz")
        try:
            if not records:
                with contextlib.suppress(FileNotFoundError):       # left by a pass that found some
                    os.remove(path)
                return
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with gzip.open(path + ".tmp", "wt", 6, encoding="utf-8") as f:
                f.writelines(json.dumps(r, separators=(",", ":")) + "\n" for r in records)
            os.replace(path + ".tmp", path)
        except OSError as e:               # a full disk is no reason not to score
            print(json.dumps({"reveals_not_kept": m.hotkey, "error": f"{type(e).__name__}: {e}"[:400]}), flush=True)

    def drop_reveals(self, n: int) -> None:
        """The reveals that a crown rested on stay: see bundle.deciding. A challenger's are needed for as long as its test can
        use them."""
        led = {*self.owners, self.state.head, *(c.hotkey for c in self.state.crowns)}
        try:
            for p in glob.glob(os.path.join(glob.escape(self.vdir), "archive", "issue*.json")):
                with open(p) as f:
                    led |= deciding(json.load(f))
        except Exception as e:             # an archive that cannot be read: until it is known whose are needed, all stay
            print(json.dumps({"reveals_not_dropped": f"{type(e).__name__}: {e}"[:400]}), flush=True)
            return
        for path in glob.glob(os.path.join(glob.escape(self.vdir), "kept", "*", "reveals", "*.jsonl.gz")):
            hotkey, _, name = path.split(os.sep)[-3:]
            with contextlib.suppress(OSError, ValueError):
                if hotkey not in led and int(name.split(".")[0]) <= n - K_LOOKS:
                    os.remove(path)

    def set_weights(self, uids: list[int], wts: list[int]) -> bool:
        """Send weights; a failure (rate limit, connection) is logged and retried at a later poll."""
        try:
            tx = self.chain.set_weights(self.wallet, uids, wts)
        except Exception as e:
            print(json.dumps({"set_weights": "failed", "error": f"{type(e).__name__}: {e}"[:400]}), flush=True)
            return False
        ok = isinstance(tx, dict) or bool(getattr(tx, "success", False))
        print(json.dumps({"set_weights": "ok" if ok else "failed", "tx": repr(tx)[:300]}), flush=True)
        if ok:
            self.last_set_ts = time.time()
        return ok

    def poll(self) -> list[dict]:
        try:
            new = archive.update(self.D)
        except Exception as e:             # INPI unreachable: score what the archive already holds
            new = []
            print(json.dumps({"archive_update_failed": f"{type(e).__name__}: {e}"[:400]}), flush=True)
        if new:
            print(json.dumps({"archive": "updated", "new_issues": new}), flush=True)
        try:
            with archive.consistent(self.D):
                dates = archive.issue_dates(self.D)
        except archive.ArchiveIncomplete as e:      # an interrupted rebuild: the next poll finishes it
            print(json.dumps({"archive": "incomplete", "error": str(e)}), flush=True)
            dates = None
        done = []
        try:
            while dates is not None and self.due(dates):
                done.append(self.score(self.next_issue, dates))
                self.next_issue += 1
                self.save()
        except ValidatorOffline as e:
            print(json.dumps({"issue": self.next_issue, "deferred": str(e)[:400]}), flush=True)
        finally:
            self.resend()
        return done

    def resend(self, late: float = 1.0) -> None:
        """Weights older than the subnet's activity cutoff stop counting: re-send the latest ones regularly."""
        if self.last_weights and time.time() - self.last_set_ts >= late * self.a.resend_minutes * 60:
            if self.send():
                self.save()

    def send(self) -> bool:
        """The latest weights, to the chain. A uid that has changed hands since the look at the chain is a stranger's now, and its
        share goes to the burn uid."""
        uids, wts, *who = self.last_weights
        if who:
            try:
                now, share = self.chain.metagraph()["hotkeys"], Counter()
            except Exception as e:                 # asked again at the next poll
                print(json.dumps({"set_weights": "failed", "error": f"{type(e).__name__}: {e}"[:400]}), flush=True)
                return False
            for u, w, hk in zip(uids, wts, who[0]):
                share[u if now[u:u + 1] == [hk] else self.a.burn_uid] += w
            uids, wts = sorted(share), [share[u] for u in sorted(share)]
        return self.set_weights(uids, wts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--netuid", type=int, required=True)
    ap.add_argument("--network", default="test")
    ap.add_argument("--wallet", default="default")
    ap.add_argument("--hotkey", default="default")
    ap.add_argument("--owner-hotkeys", default="", help="comma-separated hotkeys that never earn crown credit")
    ap.add_argument("--burn-uid", type=int, default=0)
    ap.add_argument("--genesis-week", type=int, required=True, help="first week any table could be sealed")
    ap.add_argument("--start-issue", type=int, default=None, help="first decision issue to score")
    ap.add_argument("--apply", action="store_true", help="actually set weights (default: dry run)")
    ap.add_argument("--once", action="store_true", help="one poll, then exit")
    ap.add_argument("--poll-seconds", type=int, default=900)
    ap.add_argument("--resend-minutes", type=float, default=60.0, help="re-send the latest weights this often")
    ap.add_argument("--deadline-shift-days", type=float, default=0.0, help="local rehearsals only")
    a = ap.parse_args()
    v = Validator(a)
    while True:
        try:
            v.poll()
        except Exception as e:             # chain or network trouble: log it and try again next poll
            if a.once:
                raise
            print(json.dumps({"poll": "failed", "error": f"{type(e).__name__}: {e}"[:600]}), flush=True)
        if a.once:
            break
        time.sleep(a.poll_seconds)


if __name__ == "__main__":
    main()
