"""The replay numbers on the project page, computed from docs/audit_results/predictions_public.parquet.

    python page/replay_numbers.py [--items TABLES_DIR/items.parquet] > page/replay_numbers.json

The replay holds 26,000 past decisions, 250 drawn from each of 104 gazette issues, with the forecasts of the open
model (R1) and of exact name matching (R0). --items adds mark names to the ten examples. The examples are drawn with
the public drand value of the last replay issue as the seed, so that nobody picks them.
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from clearance.chain import drand_randomness  # noqa: E402
from clearance.protocol.horizon import beacon_time_for_issue, quicknet_round_at  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PRED = os.path.join(HERE, "..", "docs", "audit_results", "predictions_public.parquet")
LAST_DAY = "2026-12-08"        # publication day of issue 2918, the last in the replay


def ranked(labels) -> list[str]:
    return [x for x in labels if x != "NONE"][:10]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", default=None)
    a = ap.parse_args()
    d = pd.read_parquet(PRED, columns=["p", "d", "kind", "cls", "label", "y", "r0", "r1", "p_r1", "e2_none", "e2_r0", "e2_r1"])
    out = {"decisions": len(d), "issues": [int(d.d.min()), int(d.d.max())], "conflict_rate": round(float(d.y.mean()), 4)}
    order = np.argsort(-d.p_r1.values, kind="stable")
    tenths = np.array_split(d.y.values[order], 10)
    out["blocked_by_tenth"] = [round(float(t.mean()), 4) for t in tenths]        # riskiest first
    out["riskiest_fifth_finds"] = round(float(d.y.values[order][:len(d) // 5].sum() / d.y.sum()), 4)
    out["above_half"] = round(float((d.p_r1 > 0.5).mean()), 4)
    c = d[d.y == 1]
    for k in ("r1", "r0"):
        hit = [[x in set(lab) for x in ranked(r)] for r, lab in zip(c[k], c.label)]
        out[k] = {"any_of_ten": round(float(np.mean([any(h) for h in hit])), 4), "first": round(float(np.mean([bool(h and h[0]) for h in hit])), 4)}
    base = d.e2_none.mean()
    out["error_removed"] = {k: round(float(1 - d[f"e2_{k}"].mean() / base), 4) for k in ("r1", "r0")}
    round_ = quicknet_round_at(beacon_time_for_issue(LAST_DAY))
    rand = drand_randomness(round_)
    last = d[d.d == d.d.max()].sort_values("p").reset_index(drop=True)
    pick = np.random.default_rng(int(rand[:16], 16)).choice(len(last), 10, replace=False)
    names = {}
    if a.items:
        t = pd.read_parquet(a.items, columns=["p", "name"], filters=[("p", "in", last.p[pick].tolist())])
        names = dict(zip(t.p, t.name))
    ex = []
    for i in pick:
        r = last.iloc[i]
        lab = set(r.label)
        rank = next((k + 1 for k, x in enumerate(ranked(r.r1)) if x in lab), None)
        ex.append({"p": r.p, "name": names.get(r.p), "cls": r.cls, "risk": round(float(r.p_r1), 3), "kind": r.kind, "rank": rank if r.y else None})
    out["examples"] = {"issue": int(d.d.max()), "drand_round": round_, "rows": sorted(ex, key=lambda x: -x["risk"])}
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
