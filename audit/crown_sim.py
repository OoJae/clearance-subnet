"""Crown-test simulation on replay predictions: false-crown rate and power.

Usage:
    python -I crown_sim.py PREDICTIONS_PARQUET OUT_JSON [--looks 12] [--boot 200] [--null-reps 40]
                           [--margin 0.03] [--obf-c 2.05] [--stride 4] [--seed 11]

Rule (as in the design, INPI lane):
    e = 1 - AP@10 per item.
    D = min over g in G of LCB[ ln( sum_{S minus g} e_H / sum_{S minus g} e_c ) ],
    G = {nothing removed} + each of the 20 most frequent agents (procurador) + each of the 20 most
        frequent applicants + each Nice class present.
    LCB is a bootstrap lower quantile, resampling clusters (agent; items without an agent are their
    own cluster). Weekly looks k = 1..K use an O'Brien-Fleming-shaped boundary: the quantile is
    Phi(-c * sqrt(K / k)). The challenger is crowned at the first look with D >= margin.
Windows: a challenger enters at week w0 and is evaluated on the K weeks that follow; w0 steps by
--stride through the test period.
Trials:
    null:  head and challenger are the two equal-design R1 variants (r1a, r1b); for each replicate the
           per-item roles are swapped at random, so the two are exchangeable and no crown is deserved.
    power: (head, challenger) = (r0, r1), (none, r1), (r1a, r1) and (r1b, r1).
"""
import argparse
import json
from statistics import NormalDist

import numpy as np
import pandas as pd

ND = NormalDist()


def groups_for(df):
    G = [("all", None, None)]
    for col in ("proc", "tit"):
        top = df[col].dropna().value_counts().head(20).index
        G += [(col, col, v) for v in top]
    for v in sorted(df.cls.dropna().unique()):
        G.append(("cls", "cls", v))
    return G


def crown_stat(eH, eC, clus, G_masks, W, q):
    """Return D (min over groups of the bootstrap q-quantile of the log ratio)."""
    C = W.shape[1]
    out = np.inf
    for m in G_masks:  # m: boolean mask of items KEPT
        sH = np.bincount(clus[m], weights=eH[m], minlength=C)
        sC = np.bincount(clus[m], weights=eC[m], minlength=C)
        bh, bc = W @ sH, W @ sC
        ok = (bh > 0) & (bc > 0)
        if not ok.any():
            continue
        r = np.log(bh[ok] / bc[ok])
        out = min(out, float(np.quantile(r, q)))
    return out


def err(df, m, score):
    if score == "ap10":
        return 1 - df[f"ap_{m}"].to_numpy(float)
    return df[f"e2_{m}"].to_numpy(float)


def run_window(P, weeks, w0, K, head, chal, args, rng, swap=None, mix=None):
    """Evaluate looks k=1..K for challenger entering at week index w0. Returns first crown look or 0.
    mix=(better_model, mask): the challenger answers like better_model on items where mask is True and
    like the head elsewhere, which grades the size of a real improvement."""
    ws = weeks[w0:w0 + K]
    if len(ws) < K:
        return None
    df = P[P.d.isin(ws)]
    eH = err(df, head, args.score)
    eC = err(df, chal, args.score)
    if mix is not None:
        better, mask = mix
        eC = np.where(mask[df.index.to_numpy()], err(df, better, args.score), eH)
    if swap is not None:
        s = swap[df.index.to_numpy()]
        eH, eC = np.where(s, eC, eH), np.where(s, eH, eC)
    proc = df.proc.fillna("").to_numpy()
    codes, clus = np.unique(np.where(proc == "", np.char.add("_item", df.p.to_numpy().astype(str)), proc),
                            return_inverse=True)
    C = len(codes)
    W = rng.multinomial(C, np.ones(C) / C, size=args.boot).astype(float)
    wk = df.d.to_numpy()
    for k in range(1, K + 1):
        sel = np.isin(wk, ws[:k])
        sub = df[sel]
        G = groups_for(sub)
        masks = []
        for name, col, v in G:
            if col is None:
                masks.append(sel)
            else:
                masks.append(sel & ~(df[col].to_numpy() == v))
        q = ND.cdf(-args.obf_c * np.sqrt(K / k))
        D = crown_stat(eH, eC, clus, masks, W, q)
        if D >= args.margin:
            return k
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pred")
    ap.add_argument("out")
    ap.add_argument("--looks", type=int, default=12)
    ap.add_argument("--boot", type=int, default=200)
    ap.add_argument("--null-reps", type=int, default=40)
    ap.add_argument("--margin", type=float, default=0.03)
    ap.add_argument("--obf-c", type=float, default=2.05)
    ap.add_argument("--stride", type=int, default=4)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--score", choices=["ap10", "two_part"], default="ap10")
    ap.add_argument("--mde-reps", type=int, default=5)
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)
    P = pd.read_parquet(args.pred).reset_index(drop=True)
    weeks = sorted(P.d.unique())
    starts = list(range(0, len(weeks) - args.looks + 1, args.stride))
    res = {"rule": {"score": args.score, "looks": args.looks, "boot": args.boot, "margin": args.margin, "obf_c": args.obf_c,
                    "stride": args.stride, "n_windows": len(starts), "items_per_week": float(P.groupby("d").size().mean())}}
    # null
    crowns, trials = 0, 0
    looks_hit = []
    for rep in range(args.null_reps):
        swap = rng.random(len(P)) < 0.5
        for w0 in starts:
            k = run_window(P, weeks, w0, args.looks, "r1a", "r1b", args, rng, swap)
            if k is None:
                continue
            trials += 1
            if k:
                crowns += 1
                looks_hit.append(k)
    lo, hi = wilson(crowns, trials)
    res["null"] = {"trials": trials, "false_crowns": crowns, "rate": crowns / max(1, trials),
                   "rate_ci95": [lo, hi], "looks_when_crowned": looks_hit}
    print("null:", res["null"]["false_crowns"], "/", trials, flush=True)
    # power
    res["power"] = {}
    for head, chal in [("r0", "r1"), ("none", "r1"), ("r1a", "r1"), ("r1b", "r1")]:
        ks = [run_window(P, weeks, w0, args.looks, head, chal, args, rng) for w0 in starts]
        ks = [k for k in ks if k is not None]
        hit = [k for k in ks if k]
        res["power"][f"{chal}_over_{head}"] = {
            "windows": len(ks), "crowned": len(hit), "rate": len(hit) / max(1, len(ks)),
            "median_look": float(np.median(hit)) if hit else None,
            "mean_err_head": float(err(P, head, args.score).mean()), "mean_err_chal": float(err(P, chal, args.score).mean())}
        print(head, chal, res["power"][f"{chal}_over_{head}"], flush=True)
    # minimum detectable improvement: head r0; challenger copies r1 on a random fraction f of items
    res["mde"] = []
    eH_all, eB_all = err(P, "r0", args.score), err(P, "r1", args.score)
    for f in [0.05, 0.1, 0.15, 0.2, 0.3, 0.5]:
        ks, red = [], []
        for rep in range(args.mde_reps):
            mask = rng.random(len(P)) < f
            red.append(1 - np.where(mask, eB_all, eH_all).sum() / eH_all.sum())
            ks += [run_window(P, weeks, w0, args.looks, "r0", "r1", args, rng, mix=("r1", mask)) for w0 in starts]
        ks = [k for k in ks if k is not None]
        hit = [k for k in ks if k]
        row = {"fraction_from_r1": f, "error_reduction": float(np.mean(red)), "windows": len(ks),
               "crown_rate": len(hit) / max(1, len(ks)), "median_look": float(np.median(hit)) if hit else None}
        res["mde"].append(row)
        print("mde", row, flush=True)
    with open(args.out, "w") as f:
        json.dump(res, f, indent=1)


def wilson(k, n, z=1.96):
    if n == 0:
        return [None, None]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [max(0.0, c - h), min(1.0, c + h)]


if __name__ == "__main__":
    main()
