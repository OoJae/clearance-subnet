"""Pick pending exam items most likely to be decided in the next two RPI issues.

Usage:
    python -I pepi_sample.py TABLES_DIR LAST_ISSUE OUT_CSV [--n 450] [--controls 50] [--seed 2919]

An item is pending as of LAST_ISSUE if it was published by IPAS009 within the 104 issues up to
LAST_ISSUE, is a word or mixed national mark, and has no merit act, non-merit terminal act or
opposition notice through LAST_ISSUE. The weekly decision hazard by lag L = decision issue -
publication issue is estimated from the last 4 issues; expected decisions in LAST_ISSUE+1 and
LAST_ISSUE+2 are allocated across publication cohorts and the sample is drawn proportionally.
Columns: p, pub_n, stratum ('likely' or 'control'), exp_next1, exp_next2 (per-item hazards).
"""
import argparse
import os

import numpy as np
import pandas as pd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tables")
    ap.add_argument("last", type=int)
    ap.add_argument("out")
    ap.add_argument("--n", type=int, default=450)
    ap.add_argument("--controls", type=int, default=50)
    ap.add_argument("--seed", type=int, default=2919)
    a = ap.parse_args()
    it = pd.read_parquet(os.path.join(a.tables, "items.parquet"))
    L = a.last
    base = it[(it.pub_n >= L - 103) & (it.pub_n <= L) & it.ap.isin(["Nominativa", "Mista"]) & it.madri.isna()].copy()

    def pending_at(df, s):
        return df[(df.pub_n <= s) & (df.merit_n.isna() | (df.merit_n > s)) & (df.arch_n.isna() | (df.arch_n > s))
                  & (df.opp_n.isna() | (df.opp_n > s))]
    rows = []
    for s in range(L - 3, L + 1):  # decisions in issue s, at risk as of s-1
        risk = pending_at(base, s - 1)
        dec = risk[risk.merit_n == s]
        r = risk.assign(lag=s - risk.pub_n).groupby("lag").size().rename("risk")
        d = dec.assign(lag=s - dec.pub_n).groupby("lag").size().rename("dec")
        rows.append(pd.concat([r, d], axis=1).fillna(0))
    hz = sum(rows)
    hz["h"] = hz.dec / hz.risk.clip(lower=1)
    pend = pending_at(base, L).copy()
    pend["h1"] = (L + 1 - pend.pub_n).map(hz.h).fillna(0)
    pend["h2"] = (L + 2 - pend.pub_n).map(hz.h).fillna(0)
    pend["w"] = 1 - (1 - pend.h1) * (1 - pend.h2)
    rng = np.random.default_rng(a.seed)
    likely = pend[pend.w > 0].sample(n=min(a.n, int((pend.w > 0).sum())), weights="w", random_state=rng)
    rest = pend.drop(likely.index)
    ctrl = rest.sample(n=min(a.controls, len(rest)), random_state=rng)
    out = pd.concat([likely.assign(stratum="likely"), ctrl.assign(stratum="control")])
    out = out.sample(frac=1, random_state=rng)  # interleave strata so time-of-day is balanced
    out[["p", "pub_n", "stratum", "h1", "h2"]].to_csv(a.out, index=False)
    top = hz[hz.h > 0].sort_values("h", ascending=False).head(12)
    print("pending now:", len(pend), "| hazard by lag (top):")
    print(top.to_string())
    print(f"expected decisions in sample: next1={likely.h1.sum():.1f} next2={likely.h2.sum():.1f} "
          f"(controls {ctrl.h1.sum():.1f}/{ctrl.h2.sum():.1f})")


if __name__ == "__main__":
    main()
