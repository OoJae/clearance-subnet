"""Historical replay of the whole protocol on real gazette weeks.

For every week w the harness derives the real canonical queue Q_w, has each simulated miner seal a full
table over it (one leaf per pending application), and commits its root. After each decision issue N it
draws each item's scored week from the beacon, collects the miners' reveals, and runs the validator
exactly as in production: queue and proof gates, exact integer errors, the crown test, the crown state
machine and the u16 weight vector.

Forecast content comes from the audit replay (research/audit/replay/predictions.parquet: 250 sampled
decided items per week, R0 and R1 trained only on earlier years). Every other queue position gets the
default leaf (training conflict rate, no earlier marks), and only the sampled items are scored.

Harness shortcut (not protocol): because this is history, the harness knows which leaves will be
requested from each table, so it extracts those reveals at sealing time and discards the tree instead of
holding 12 weeks of trees per miner in memory. The proofs are byte-identical to later reveals, and the
validator verifies every one of them.

Usage:
    python -m clearance.sim --tables DIR --pred PREDICTIONS.parquet --out OUTDIR [--from 2815 --to 2918]
                            [--drand sim|live]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from collections import Counter, defaultdict

import numpy as np
import pandas as pd

from .chain import TableCommitment, drand_randomness
from .miner.table import Table
from .protocol.horizon import H_WEEKS, beacon_time_for_issue, quicknet_round_at, scored_week
from .protocol.leaf import Leaf
from .protocol.score import e_micro
from .rpi.queue import QueueIndex, load_items, queue_hash, scored_items
from .validator.scoring import MinerInputs, score_issue
from .validator.state import CrownState

DEFAULT_P = 230   # training-period conflict rate, 23%


def _strip(lst):
    return tuple(int(x) for x in lst if x != "NONE")[:10]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tables", required=True)
    ap.add_argument("--pred", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--from", dest="first", type=int, default=2815)
    ap.add_argument("--to", dest="last", type=int, default=2918)
    ap.add_argument("--drand", choices=["sim", "live"], default="sim")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    t0 = time.time()

    items = load_items(a.tables)
    qi = QueueIndex(items)
    P = pd.read_parquet(a.pred)
    P["pid"] = P.p.astype(np.int64)
    pred = P.set_index("pid")
    pub_of = dict(zip(items.pid, items.pub_n))
    iss = pd.read_parquet(os.path.join(a.tables, "issues.parquet")).set_index("n").date

    # beacon per issue
    rand = {}
    cache_path = os.path.join(a.out, "drand.json")
    cached = json.load(open(cache_path)) if os.path.exists(cache_path) else {}
    for n in range(a.first, a.last + 1):
        if a.drand == "live":
            rnd = quicknet_round_at(beacon_time_for_issue(str(iss[n])[:10]))
            key = str(rnd)
            if key not in cached:
                cached[key] = drand_randomness(rnd)
            rand[n] = cached[key]
        else:
            rand[n] = hashlib.sha256(f"clearance-sim/{n}".encode()).hexdigest()
    json.dump(cached, open(cache_path, "w"))

    # scored items per issue: eligible decided items that the audit replay forecast
    scored = {}
    for n in range(a.first, a.last + 1):
        s = scored_items(items, n)
        scored[n] = s[s.pid.isin(pred.index)].reset_index(drop=True)
    allsc = pd.concat(scored.values())
    insider_agent = allsc.agent[allsc.agent != ""].value_counts().index[0]
    insider_class = allsc.nice1[allsc.nice1 != ""].value_counts().index[0]

    # which leaves each week's table will be asked for (harness shortcut, see module docstring)
    requests = defaultdict(list)
    for n, s in scored.items():
        for pid in s.pid.tolist():
            w = scored_week(pid, n, int(pub_of[pid]), rand[n])
            if w is not None:
                requests[w].append(pid)

    def from_pred(pid, pcol, lcol):
        if pid not in pred.index:
            return Leaf(pid, DEFAULT_P)
        r = pred.loc[pid]
        return Leaf(pid, int(round(1000 * float(r[pcol]))), tuple(x for x in _strip(r[lcol]) if x != pid))

    def truth(pid):
        r = pred.loc[pid]
        return int(r.y), set(int(x) for x in r.label if x != "NONE")

    agent_of = dict(zip(allsc.pid, allsc.agent))
    class_of = dict(zip(allsc.pid, allsc.nice1))
    D = DEFAULT_P
    LATE = a.first + 4   # these miners make their first commitment a month after R1
    miners = {   # fc is called only for forecast (sampled) items; every other position gets default_p
        "owner_R0":      dict(p=D, fc=lambda pid: from_pred(pid, "p_r0", "r0")),
        "R1":            dict(p=D, fc=lambda pid: from_pred(pid, "p_r1", "r1")),
        "R1_variant":    dict(p=D, start=LATE, fc=lambda pid: from_pred(pid, "p_r1b", "r1")),
        "clone_of_R1":   dict(p=D, start=LATE, fc=lambda pid: from_pred(pid, "p_r1", "r1")),
        "insider_1firm": dict(p=D, start=LATE,
                              fc=lambda pid: (Leaf(pid, 1000 * truth(pid)[0], tuple(sorted(truth(pid)[1]))[:10])
                                              if agent_of.get(pid) == insider_agent else from_pred(pid, "p_r1", "r1"))),
        "insider_1class": dict(p=D, start=LATE,
                               fc=lambda pid: (Leaf(pid, 1000 * truth(pid)[0], tuple(sorted(truth(pid)[1]))[:10])
                                               if class_of.get(pid) == insider_class else from_pred(pid, "p_r1", "r1"))),
        "withholder":    dict(p=D, fc=lambda pid: from_pred(pid, "p_r1", "r1"), withhold=True),
        "late_sealer":   dict(p=D, fc=lambda pid: from_pred(pid, "p_r1", "r1"), late=True),
        "wrong_queue":   dict(p=D, fc=lambda pid: from_pred(pid, "p_r1", "r1"), drop_frac=0.01),
        "always_none":   dict(p=0, fc=lambda pid: Leaf(pid, 0)),
        "climatology":   dict(p=D, fc=lambda pid: Leaf(pid, D)),
    }
    pred_pids = np.array(sorted(pred.index), dtype=np.int64)
    uid_of = {hk: i for i, hk in enumerate(miners)}
    inputs = {hk: MinerInputs(hk, {}, {}, {}) for hk in miners}
    state = CrownState(head="owner_R0", owner_hotkeys={"owner_R0"})

    timeline, gate_fail = [], defaultdict(Counter)
    errs_by_miner = defaultdict(list)
    w0 = a.first - H_WEEKS
    for w in range(w0, a.last):
        q = qi.queue(w)
        in_q = pred_pids[np.isin(pred_pids, q)].tolist()
        for hk, spec in miners.items():
            if w < spec.get("start", -1):
                continue
            if spec.get("drop_frac"):
                qq = q[: int(len(q) * (1 - spec["drop_frac"]))]
            else:
                qq = q
            tab = Table.build_fast(w, qq, spec["p"], {pid: spec["fc"](pid) for pid in in_q})
            c = TableCommitment(w, tab.root, len(qq), queue_hash(qq), f"https://mirror.example/{hk}")
            inputs[hk].commitments[w] = c
            inputs[hk].on_time[w] = not spec.get("late", False)
            for pid in requests.get(w, ()):
                rec = tab.reveal(pid)
                if rec is None:
                    continue
                if spec.get("withhold"):
                    y, cited = truth(pid)
                    if e_micro(Leaf.from_bytes(bytes.fromhex(rec["leaf"])), y, cited) > 600_000:
                        continue   # knows the outcome at reveal time and hides bad answers
                inputs[hk].reveals[(pid, w)] = rec
            state.register_commit(hk, w)
            for old in [k for k in inputs[hk].commitments if k < w - H_WEEKS - 1]:
                del inputs[hk].commitments[old]
        n = w + 1
        if n < a.first:
            continue
        s = scored[n]
        res_items = score_issue(n, s, qi, rand[n], list(inputs.values()))
        for it in res_items:
            for hk, why in it.gate_fail.items():
                gate_fail[hk][why] += 1
            for hk, e in it.errors.items():
                if hk in state.first_week and it.week >= state.first_week[hk]:
                    errs_by_miner[hk].append(e)   # only items the miner had a table for
        meta = {int(r.pid): (r.agent, r.applicant, r.nice1) for r in s.itertuples()}
        looks = state.on_issue(n, res_items, meta, rand[n], list(miners), counterfactual=("insider_1firm", "insider_1class"))
        uids, wts, sh = state.weights(n, uid_of, burn_uid=uid_of["owner_R0"])
        timeline.append({"issue": n, "date": str(iss[n])[:10], "scored": len(s), "head": state.head,
                         "weights": dict(zip([list(miners)[u] for u in uids], wts)),
                         "looks": looks, "events": [e for e in state.log if e["issue"] == n]})
        for inp in inputs.values():
            for key in [k for k in inp.reveals if k[1] < n - H_WEEKS]:
                del inp.reveals[key]
        ev = timeline[-1]["events"]
        print(f"issue {n}: scored {len(s)} head {state.head} weights {timeline[-1]['weights']}"
              + (f"  CROWN {ev}" if ev else ""), flush=True)

    total_w = Counter()
    for t in timeline:
        for hk, v in t["weights"].items():
            total_w[hk] += v
    ledger = []
    for hk in miners:
        e = np.array(errs_by_miner[hk], dtype=np.int64)
        ledger.append({"miner": hk, "crowns": sum(1 for c in state.crowns if c.hotkey == hk),
                       "weight_share": total_w[hk] / max(1, sum(total_w.values())),
                       "mean_error": float(e.mean() / 1e6) if len(e) else None,
                       "gate_failures": dict(gate_fail[hk])})
    cf = {}
    for hk in ("insider_1firm", "insider_1class"):
        L = [t["looks"][hk] for t in timeline if hk in t["looks"]]
        cf[hk] = {"looks": len(L), "crowned": sum(x["passed"] for x in L),
                  "would_be_crowned_without_removal_groups": sum(bool(x.get("would_pass_without_removal_groups")) for x in L)}
    out = {"issues": [a.first, a.last], "drand": a.drand, "insider_agent_items": int((allsc.agent == insider_agent).sum()),
           "insider_class": insider_class, "insider_class_items": int((allsc.nice1 == insider_class).sum()),
           "insider_counterfactual": cf,
           "crowns": [{"hotkey": c.hotkey, "issue": c.issue, "d": str(c.d)} for c in state.crowns],
           "ledger": ledger, "timeline": timeline, "seconds": round(time.time() - t0)}
    json.dump(out, open(os.path.join(a.out, "sim.json"), "w"), indent=1, default=str)
    with open(os.path.join(a.out, "ledger.md"), "w") as f:
        f.write(f"# Replay of the full protocol, issues {a.first} to {a.last}\n\n")
        f.write("| Miner | Crowns | Share of all weight | Mean item error after entry | Gate failures |\n|---|---|---|---|---|\n")
        for r in ledger:
            gf = ", ".join(f"{k} {v}" for k, v in sorted(r["gate_failures"].items())) or "none"
            me = f"{r['mean_error']:.4f}" if r["mean_error"] is not None else "n/a"
            f.write(f"| {r['miner']} | {r['crowns']} | {r['weight_share']:.1%} | {me} | {gf} |\n")
        for hk, v in cf.items():
            f.write(f"\n{hk}: crowned at {v['crowned']} of {v['looks']} looks; without the leave-one-group rule it would "
                    f"have passed {v['would_be_crowned_without_removal_groups']} looks.")
        f.write("\n\nCrowns: " + ("; ".join(f"{c['hotkey']} at issue {c['issue']} (D = {c['d']})" for c in out["crowns"]) or "none") + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "timeline"}, indent=1, default=str))


if __name__ == "__main__":
    main()
