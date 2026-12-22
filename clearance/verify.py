"""Check a validator: recompute every scored issue and the weights from public inputs only.

    python -I -m clearance.verify --data DIR --archive VALIDATOR_ARCHIVE_DIR [--network test --netuid N]

A validator writes <data>/validator/archive/issue<N>.json for every issue it scores: the drand round and
randomness, every miner's commitments (week, root, size, queue hash, mirror, block) and the weights it
set. This command replays those files in issue order through a fresh crown state and checks, per issue:
  randomness   the archived randomness is the public drand quicknet value for the issue's round
  commitments  (with --netuid) each archived commitment is what the chain holds, and its on-time flag
               follows from the block's timestamp and the deadline
  scores       re-fetching each miner's reveals from its mirror and re-scoring gives the same per-miner
               errors and gate outcomes
  weights      the crown test replayed from the genesis issue gives the same head and the same weights
It needs nothing from the validator beyond those files: the gazette archive, drand, the chain and the
miners' mirrors are all public. Exit status 0 when everything matches.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from collections import Counter

from . import archive
from .chain import Chain, TableCommitment, drand_randomness
from .protocol.horizon import beacon_time_for_issue, quicknet_round_at
from .rpi.queue import QueueIndex, load_items, scored_items
from .validator.run import DAY, fetch_reveals_status
from .validator.scoring import MinerInputs, score_issue
from .validator.state import CrownState


def load_archive(path: str) -> list[dict]:
    files = sorted(glob.glob(os.path.join(path, "issue*.json")),
                   key=lambda p: int(re.search(r"issue(\d+)\.json$", p).group(1)))
    return [json.load(open(p)) for p in files]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="a gazette archive dir (clearance.archive layout)")
    ap.add_argument("--archive", required=True, help="the validator's archive dir of issue<N>.json files")
    ap.add_argument("--network", default="test")
    ap.add_argument("--netuid", type=int, default=None, help="also check commitments against the chain")
    a = ap.parse_args()

    recs = load_archive(a.archive)
    if not recs:
        sys.exit("no issue<N>.json files found")
    dates = archive.issue_dates(a.data)
    items = load_items(os.path.join(a.data, "tables"))
    qi = QueueIndex(items)
    chain = Chain(a.network, a.netuid, dry_run=True) if a.netuid is not None else None
    state = None          # created from the first archived issue's owner hotkeys
    problems = 0

    def check(issue, what, good, detail=None):
        nonlocal problems
        problems += 0 if good else 1
        print(json.dumps({"issue": issue, "check": what, "ok": bool(good), **({"detail": detail} if detail else {})},
                         default=str), flush=True)

    for r in recs:
        n, genesis = int(r["issue"]), int(r["genesis_week"])
        if state is None:
            owners = set(r.get("owner_hotkeys", []))
            state = CrownState(head=next(iter(owners), "owner"), owner_hotkeys=owners)
        shift = int(float(r.get("deadline_shift_days", 0)) * DAY)
        rnd_round = quicknet_round_at(beacon_time_for_issue(dates[n]))
        check(n, "drand_round", rnd_round == int(r["drand_round"]), {"expected": rnd_round, "archived": r["drand_round"]})
        rnd = drand_randomness(rnd_round)
        check(n, "randomness", rnd == r["randomness"])
        miners = []
        for hk, cm in r["commitments"].items():
            commits, on_time = {}, {}
            for w_s, (week, root, size, qh, mirror, block, *bound) in cm.items():
                w = int(w_s)
                c = TableCommitment(int(week), bytes.fromhex(root), int(size), bytes.fromhex(qh), mirror,
                                    int(block) if block is not None else None, bool(bound and bound[0]))
                commits[w] = c
                on_time[w] = bool(r["on_time"][hk].get(w_s, r["on_time"][hk].get(w)))
                if on_time[w]:
                    state.register_commit(hk, w)
                if chain is not None and c.block is not None:
                    live = chain.read_table_commitment(hk, w, block=c.block)
                    check(n, f"commitment {hk[:8]} week {w}", live is not None and (live.root, live.n, live.bound) == (c.root, c.n, c.bound))
                    t_ok = chain.block_timestamp(c.block) < archive.deadline_ts(dates[w]) + shift
                    check(n, f"on_time {hk[:8]} week {w}", t_ok == on_time[w])
            reveals = {}
            archived_status = (r.get("mirror_status") or {}).get(hk, {})
            for m in sorted({c.mirror for c in commits.values()}):
                if archived_status.get(m) in ("absent", "unreachable"):
                    continue                # the validator scored this mirror's items as missing
                st, got = fetch_reveals_status(m, n)
                if st != "ok":
                    check(n, f"mirror {hk[:8]} available", False,
                          {"mirror": m, "status": st, "archived": archived_status.get(m),
                           "note": "the reveals the validator scored cannot be re-fetched now, so its score "
                                   "check below cannot match; this is the mirror, not the validator"})
                reveals.update(got)
            miners.append(MinerInputs(hk, commits, on_time, reveals))
        scored = scored_items(items, n)
        res = score_issue(n, scored, qi, rnd, miners, genesis=genesis)
        for m in miners:
            errs = [s.errors[m.hotkey] for s in res if m.hotkey in s.errors]
            gates = dict(Counter(s.gate_fail.get(m.hotkey, "ok") for s in res if m.hotkey in s.errors))
            mean = (sum(errs) / len(errs) / 1e6) if errs else None
            arch = r["miners"].get(m.hotkey, {})
            check(n, f"score {m.hotkey[:8]}", mean == arch.get("mean_error") and gates == arch.get("gates"),
                  {"recomputed": [mean, gates], "archived": [arch.get("mean_error"), arch.get("gates")]})
        meta = {int(x.pid): (x.agent, x.applicant, x.nice1) for x in scored.itertuples()}
        uid_of = {hk: int(u) for hk, u in r["uid_of"].items()}
        state.on_issue(n, res, meta, rnd, list(uid_of))
        uids, wts, _ = state.weights(n, uid_of, int(r["burn_uid"]))
        check(n, "head", state.head == r["head"], {"recomputed": state.head, "archived": r["head"]})
        check(n, "weights", (uids, wts) == (r["uids"], r["weights"]),
              {"recomputed": [uids, wts], "archived": [r["uids"], r["weights"]]})
    print(json.dumps({"issues": len(recs), "problems": problems}), flush=True)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
