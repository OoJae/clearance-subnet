"""Weekly validator cycle against the live gazette and chain.

    python -I -m clearance.validator.run --data DIR --netuid N --genesis-week W --start-issue W+1
                                         [--network test] [--wallet NAME --hotkey NAME] [--apply] [--once]

Every poll: fetch any newly published gazette issues into the shared archive (clearance.archive). Then,
for each issue N not yet scored whose deadline has passed (Saturday 03:00 UTC after N, by when every
table for week N is sealed and every reveal for issue N is published):
  1. take the scored items: eligible applications whose first merit decision is in N
  2. fetch the drand quicknet beacon for N and draw each item's scored week (never before genesis)
  3. for every miner hotkey, read its channel commitments for the drawn weeks, check each was made
     before its sealing deadline (block timestamp), fetch <mirror>/reveals/<N>.jsonl.gz
  4. score with the gates (clearance.validator.scoring), update the crown state, compute weights
  5. set weights (only with --apply; dry run otherwise), and archive every input for `verify`

--deadline-shift-days moves every deadline later, so a rehearsal on a local chain can replay past weeks
with commitments made today. Never use it on testnet or mainnet.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import pickle
import sys
import time
from collections import Counter

from .. import archive
from ..chain import DRAND_ENDPOINTS, Chain, drand_randomness
from ..protocol.horizon import H_WEEKS, QUICKNET_CHAIN, beacon_time_for_issue, quicknet_round_at
from ..rpi.queue import QueueIndex, load_items, scored_items
from .scoring import MinerInputs, score_issue
from .state import CrownState

MAX_REVEALS = 64 << 20
DAY = 86400


class ValidatorOffline(Exception):
    """The validator cannot reach the internet itself: scoring now would punish miners for our outage."""


def internet_ok() -> bool:
    """Can this machine reach the public internet right now? (drand's info page, any mirror)"""
    return any(archive.http_fetch(f"{b}/{QUICKNET_CHAIN}/info", 1 << 16, timeout=30)[0] == "ok"
               for b in DRAND_ENDPOINTS)


def fetch_reveals_status(mirror: str, n: int, attempts: int = 3, wait: float = 20.0) -> tuple[str, dict]:
    """("ok" | "absent" | "unreachable", reveals). Only "unreachable" is retried: a 4xx is the miner's."""
    url = f"{mirror.rstrip('/')}/reveals/{n}.jsonl.gz"
    status, raw = "unreachable", None
    for i in range(attempts):
        status, raw = archive.http_fetch(url, MAX_REVEALS)
        if status != "unreachable":
            break
        if i < attempts - 1:
            time.sleep(wait)
    return status, (parse_reveals(raw) if status == "ok" else {})


def fetch_reveals(mirror: str, n: int) -> dict:
    return fetch_reveals_status(mirror, n)[1]


def parse_reveals(raw: bytes) -> dict:
    out = {}
    if not raw:
        return out
    try:
        text = gzip.decompress(raw)[: 4 * MAX_REVEALS].decode("utf-8", "replace")
    except OSError:
        return out
    for line in text.splitlines():
        try:
            r = json.loads(line)
            out[(int(r["p"]), int(r["w"]))] = r
        except (ValueError, KeyError, TypeError):
            continue
    return out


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
            self.state = CrownState(head=next(iter(self.owners), "owner"), owner_hotkeys=self.owners)
        pp = os.path.join(self.vdir, "progress.json")
        prog = json.load(open(pp)) if os.path.exists(pp) else {}
        self.next_issue = prog.get("next_issue", a.start_issue)
        self.last_weights = prog.get("weights")          # [uids, weights] from the latest scored issue
        self.last_set_ts = prog.get("last_set_ts", 0)
        if self.next_issue is None:
            sys.exit("pass --start-issue (the first decision issue to score, usually genesis week + 1)")
        self.shift = int(a.deadline_shift_days * DAY)
        bp = os.path.join(self.vdir, "block_times.json")
        self.block_times = {int(k): v for k, v in json.load(open(bp)).items()} if os.path.exists(bp) else {}

    def block_time(self, block: int) -> int:
        """Unix time of a block, cached on disk: a block's time never changes, and the first lookup
        (about a week after a seal) is well inside a public node's state window, later ones may not be."""
        if block not in self.block_times:
            self.block_times[block] = self.chain.block_timestamp(block)
        return self.block_times[block]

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
        return n in dates.index and time.time() >= self.deadline(dates[n])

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
        uid_of = self.chain.hotkeys()
        mirror_status, online = {}, None
        lo = max(a.genesis_week, n - H_WEEKS)
        weeks = [w for w in range(lo, n) if w in dates.index]
        miners = []
        for hk in uid_of:            # owners too: the owner's baseline is the starting head, scored but never paid
            commits, on_time, reveals = {}, {}, {}
            for w in weeks:
                c = self.chain.read_table_commitment(hk, w)
                if c is None:
                    continue
                commits[w] = c
                on_time[w] = c.block is not None and self.block_time(c.block) < self.deadline(dates[w])
                if on_time[w]:
                    self.state.register_commit(hk, w)
            ms = {}
            for m in sorted({c.mirror for c in commits.values()}):
                st, got = fetch_reveals_status(m, n)
                if st == "unreachable":
                    # an unreachable mirror is the miner's problem only if we can reach the internet
                    online = internet_ok() if online is None else online
                    if not online:
                        raise ValidatorOffline(f"cannot reach {m} nor drand; issue {n} waits for the next poll")
                ms[m] = st
                reveals.update(got)
            mirror_status[hk] = ms
            miners.append(MinerInputs(hk, commits, on_time, reveals))
        res = score_issue(n, scored, qi, rnd, miners, genesis=a.genesis_week)
        meta = {int(r.pid): (r.agent, r.applicant, r.nice1) for r in scored.itertuples()}
        looks = self.state.on_issue(n, res, meta, rnd, list(uid_of))
        uids, wts, shares = self.state.weights(n, uid_of, a.burn_uid)
        per_miner = {}
        for m in miners:
            errs = [s.errors[m.hotkey] for s in res if m.hotkey in s.errors]
            fails = Counter(s.gate_fail.get(m.hotkey, "ok") for s in res if m.hotkey in s.errors)
            per_miner[m.hotkey] = {"uid": uid_of[m.hotkey], "items": len(errs),
                                   "mean_error": (sum(errs) / len(errs) / 1e6) if errs else None,
                                   "gates": dict(fails), "weeks_committed": sorted(m.commitments),
                                   "weeks_on_time": sorted(w for w, ok in m.on_time.items() if ok)}
        summary = {"issue": n, "drand_round": rnd_round, "scored_items": len(scored),
                   "items_with_week": len(res), "head": self.state.head, "uids": uids, "weights": wts,
                   "shares": shares, "miners": per_miner, "looks": looks}
        print(json.dumps(summary, default=str), flush=True)
        self.last_weights = [uids, wts]
        self.set_weights(uids, wts)
        os.makedirs(os.path.join(self.vdir, "archive"), exist_ok=True)
        with open(os.path.join(self.vdir, "archive", f"issue{n}.json"), "w") as f:
            json.dump({**summary, "randomness": rnd, "genesis_week": a.genesis_week,
                       "deadline_shift_days": a.deadline_shift_days, "uid_of": uid_of, "burn_uid": a.burn_uid,
                       "owner_hotkeys": sorted(self.owners),
                       "commitments": {m.hotkey: {w: [c.week, c.root.hex(), c.n, c.queue_hash.hex(), c.mirror, c.block, c.bound]
                                                  for w, c in m.commitments.items()} for m in miners},
                       "on_time": {m.hotkey: m.on_time for m in miners},
                       "block_times": {c.block: self.block_times[c.block] for m in miners
                                       for c in m.commitments.values() if c.block in self.block_times},
                       "mirror_status": mirror_status}, f, default=str)
        return summary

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
        while dates is not None and self.due(dates):
            try:
                done.append(self.score(self.next_issue, dates))
            except ValidatorOffline as e:
                print(json.dumps({"issue": self.next_issue, "deferred": str(e)[:400]}), flush=True)
                break
            self.next_issue += 1
            self.save()
        # Weights older than the subnet's activity cutoff stop counting: re-send the latest ones regularly.
        if self.last_weights and time.time() - self.last_set_ts >= self.a.resend_minutes * 60:
            if self.set_weights(*self.last_weights):
                self.save()
        return done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--netuid", type=int, required=True)
    ap.add_argument("--network", default="test")
    ap.add_argument("--wallet", default="default")
    ap.add_argument("--hotkey", default="default")
    ap.add_argument("--owner-hotkeys", default="", help="comma-separated hotkeys that never receive weight")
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
