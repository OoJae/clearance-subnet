"""Backtest weekly forecasters on past gazette weeks with the protocol's two-part error.

For each week w: fit each forecaster on the archive as of w, forecast the canonical queue Q_w, then score the
leaves of every eligible item in Q_w whose first merit decision is in issues w+1..w+H (H = 12, the scoring
horizon) with clearance.protocol.score.e_micro. Each forecaster runs in its own fresh process, so its time
and peak memory are measured alone and nothing leaks between forecasters.

    python -I scripts/backtest_forecaster.py --tables DATA/tables_full --week 2900 [--week 2890]
           [--forecasters base,r0,r1,my_file.py:MyClass] [--out DIR] [--r1-train-asof draw|prev] [--r1-no-open-register]
    python -I scripts/backtest_forecaster.py --tables DATA/tables_full --head-coverage 2830:2906:3

The tables of a starter pack do as well (docs/MINER.md), except for r1: it reads two columns that a pack leaves out,
the agent and the filing date. The default is base,r0.

--head-coverage only measures the R1 head rule (share of the eligible items decided in w+1..w+12 that fall in
the head) over a range of weeks, without fitting anything.

Note: the archive in --tables extends past w. Every forecaster must use only what was public through w; for
R1 this is enforced in clearance.miner.forecast_r1 and tested in tests/test_forecast_r1.py.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import resource
import sys
import time

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from clearance.miner.run import R1_NEEDS, fit_facts, in_child, make_forecaster
from clearance.miner.table import fast_leaves
from clearance.protocol.leaf import Leaf
from clearance.protocol.score import MICRO, ap_micro, e_micro
from clearance.rpi.queue import QueueIndex, load_items

H = 12


def make(name: str, opts: dict):
    if name == "base":
        from clearance.miner.forecast import BaseRateForecaster
        return BaseRateForecaster()
    if name == "r0":
        from clearance.miner.forecast import R0Forecaster
        return R0Forecaster()
    if name == "r1":
        from clearance.miner.forecast_r1 import R1Forecaster
        return R1Forecaster(open_register=None if opts.get("no_open") else "auto",
                            train_asof=opts.get("train_asof", "draw"), cache_dir=opts.get("cache_dir"),
                            verbose=True)
    return make_forecaster(name)          # "path/to/file.py:ClassName"


def _peak_rss_bytes() -> int:
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(r if sys.platform == "darwin" else r * 1024)      # bytes on macOS, KiB on Linux


def _peak_footprint_bytes() -> int | None:
    """macOS lifetime peak physical footprint (counts compressed and swapped dirty pages, unlike RSS)."""
    if sys.platform != "darwin":
        return None
    try:
        import ctypes
        lib = ctypes.CDLL("/usr/lib/libproc.dylib")
        buf = (ctypes.c_uint64 * 40)()                # rusage_info_v4: 16-byte uuid, then uint64 fields
        if lib.proc_pid_rusage(os.getpid(), 4, ctypes.byref(buf)) != 0:
            return None
        return int(buf[2 + 28])                       # ri_lifetime_max_phys_footprint
    except Exception:
        return None


def run_one(args):
    """In a fresh process: fit at week, forecast the queue, return the leaves of the scored items."""
    name, tables, week, queue, scored, opts = args
    f = make(name, opts)
    t0 = time.time()
    f.fit(tables, week)
    t_fit = time.time() - t0
    t0 = time.time()
    default_p, ov = f.forecast(queue)
    t_fc = time.time() - t0
    fast_leaves(queue, default_p, ov)                 # stops here, with the reason, if the miner could not seal this
    leaves = {int(pid): (ov[pid].p_conflict, ov[pid].earlier) for pid in scored if pid in ov}
    return {"name": getattr(f, "name", name), "default_p": int(default_p), "n_overrides": len(ov),
            "leaves": leaves, "fit_s": round(t_fit, 1), "forecast_s": round(t_fc, 1),
            "peak_rss_gb": round(_peak_rss_bytes() / 1e9, 2),
            "peak_footprint_gb": round((_peak_footprint_bytes() or 0) / 1e9, 2), "stats": fit_facts(f)}


def scored_set(items: pd.DataFrame, q: np.ndarray, week: int) -> pd.DataFrame:
    m = items.merit_n.astype("float64")
    d = items[items.eligible.fillna(False) & (m > week) & (m <= week + H)].copy()
    d = d[d.pid.isin(q)]
    d["y"] = d.label_kind.isin(["xix", "sob"]).astype(int)
    d["cited"] = [frozenset(int(x) for x in (lab if lab is not None else []) if str(x).isdigit()) for lab in d.label]
    return d.sort_values("pid").reset_index(drop=True)


def score(d: pd.DataFrame, res: dict) -> pd.DataFrame:
    rows = []
    for pid, y, cited, n in zip(d.pid.tolist(), d.y.tolist(), d.cited.tolist(), d.merit_n.tolist()):
        p, earlier = res["leaves"].get(pid, (res["default_p"], ()))
        lf = Leaf(pid, p, tuple(earlier))
        rows.append((pid, int(n), y, e_micro(lf, y, cited) / MICRO, ((p - 1000 * y) ** 2) / MICRO,
                     ap_micro(lf.earlier, cited) / MICRO if y else np.nan, pid in res["leaves"], p))
    return pd.DataFrame(rows, columns=["pid", "merit_n", "y", "e", "brier", "ap", "override", "p"])


def summarise(S: pd.DataFrame) -> dict:
    y = S.y.to_numpy()
    out = {"n": int(len(S)), "conflict_rate": float(y.mean()), "e_mean": float(S.e.mean()),
           "brier": float(S.brier.mean()), "ap10_on_conflicts": float(S.ap[S.y == 1].mean()),
           "coverage": float(S.override.mean())}
    try:
        from sklearn.metrics import roc_auc_score
        out["auc_p"] = float(roc_auc_score(y, S.p)) if 0 < y.sum() < len(y) else None
    except Exception:
        pass
    return out


def paired_diff(a: pd.DataFrame, b: pd.DataFrame, seed: int = 0, B: int = 2000) -> dict:
    """mean(e_a - e_b) over the same items, with an item-level bootstrap CI (items of one week are not
    independent, so read the CI as indicative)."""
    diff = a.e.to_numpy() - b.e.to_numpy()
    rng = np.random.default_rng(seed)
    n = len(diff)
    bs = [diff[rng.integers(0, n, n)].mean() for _ in range(B)]
    return {"mean": float(diff.mean()), "ci95_item_bootstrap": [float(np.quantile(bs, 0.025)), float(np.quantile(bs, 0.975))]}


def head_coverage(tables: str, spec: str) -> None:
    from clearance.miner.forecast_r1 import decided_lags, head_select
    a, b, c = (int(x) for x in spec.split(":"))
    it = load_items(tables, ["p", "pub_n", "merit_n", "arch_n", "opp_n", "madri", "ap", "label_kind", "label", "eligible"])
    qi = QueueIndex(it)
    itp = it.set_index("pid")
    rows = []
    for w in range(a, b, c):
        q = qi.queue(w)
        sub = itp.loc[q]
        pub = sub.pub_n.astype("float64").to_numpy()
        opposed = sub.opp_n.astype("float64").fillna(1e9).to_numpy() <= w
        m_all = it.merit_n.astype("float64")
        dec = it[(m_all > w - 26) & (m_all <= w)]          # decisions public by w only
        lag, iss = decided_lags(dec, w)
        hm, info = head_select(w, pub, opposed, lag, iss)
        m = sub.merit_n.astype("float64").to_numpy()
        target = sub.eligible.fillna(False).to_numpy() & (m > w) & (m <= w + H)
        rows.append({"week": w, "queue": len(q), "head": int(hm.sum()), "min_age": info["min_age"],
                     "lo_quantile": info["lo_quantile"], "lo_throughput": info["lo_throughput"],
                     "decided_next_12": int(target.sum()), "coverage": float((hm & target).sum() / max(1, target.sum()))})
    df = pd.DataFrame(rows)
    print(df.to_string(index=False))
    print(f"coverage mean {df.coverage.mean():.4f} min {df.coverage.min():.4f}; head size mean {df['head'].mean():,.0f} "
          f"max {df['head'].max():,}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tables", required=True)
    ap.add_argument("--week", type=int, action="append")
    ap.add_argument("--forecasters", default="base,r0", help='any of base, r0, none, r1 (full archive only) and '
                    '"path/to/file.py:ClassName", separated by commas')
    ap.add_argument("--out", default=None, help="write summary.json and per-item scores here")
    ap.add_argument("--r1-train-asof", default="draw", choices=["draw", "prev"])
    ap.add_argument("--r1-no-open-register", action="store_true")
    ap.add_argument("--cache-dir", default=None, help="R1 register cache directory")
    ap.add_argument("--head-coverage", default=None, metavar="FROM:TO:STEP")
    a = ap.parse_args()
    if a.head_coverage:
        head_coverage(a.tables, a.head_coverage)
        return
    if not a.week:
        ap.error("--week is required")
    names = [x.strip() for x in a.forecasters.split(",") if x.strip()]
    if "r1" in names:
        from clearance.miner.forecast_r1 import _ITEM_COLS
        if not set(_ITEM_COLS) <= set(pq.read_schema(os.path.join(a.tables, "items.parquet")).names):
            sys.exit(f"{R1_NEEDS}. Take r1 out of --forecasters to run the others.")
    opts = {"no_open": a.r1_no_open_register, "train_asof": a.r1_train_asof, "cache_dir": a.cache_dir}
    items = load_items(a.tables, ["p", "pub_n", "merit_n", "arch_n", "madri", "ap", "label_kind", "label", "eligible"])
    qi = QueueIndex(items)
    summary = {}
    for w in a.week:
        q = qi.queue(w)
        d = scored_set(items, q, w)
        print(f"week {w}: |Q_w| = {len(q):,}; eligible items decided in {w+1}..{w+H} and in Q_w: {len(d):,} "
              f"(conflict rate {d.y.mean():.3f})", flush=True)
        if d.empty:
            print(f"these tables hold no decision after week {w}: choose an earlier week", flush=True)
            continue
        per = {}
        for name in names:
            res = in_child(run_one, (name, a.tables, w, q, d.pid.tolist(), opts))
            S = score(d, res)
            per[name] = S
            s = summarise(S)
            s.update({k: res[k] for k in ["name", "default_p", "n_overrides", "fit_s", "forecast_s", "peak_rss_gb",
                                          "peak_footprint_gb"]})
            s["stats"] = res["stats"]
            summary.setdefault(str(w), {})[name] = s
            print(json.dumps({"week": w, "forecaster": name, **{k: v for k, v in s.items() if k != "stats"}}), flush=True)
            if a.out:
                os.makedirs(a.out, exist_ok=True)
                S.to_parquet(os.path.join(a.out, f"scores_{w}_{re.sub(r'[^A-Za-z0-9_-]+', '-', name)}.parquet"), index=False)
        if "r1" in per:
            for other in [n for n in per if n != "r1"]:
                summary[str(w)][f"r1_minus_{other}"] = paired_diff(per["r1"], per[other])
        tab = pd.DataFrame({n: {k: v for k, v in summary[str(w)][n].items() if k not in ("stats",)} for n in per}).T
        cols = [c for c in ["name", "n", "e_mean", "brier", "ap10_on_conflicts", "auc_p", "coverage", "default_p",
                            "n_overrides", "fit_s", "forecast_s", "peak_rss_gb", "peak_footprint_gb"] if c in tab]
        print(tab[cols].to_string(), flush=True)
        by = pd.DataFrame({n: per[n].groupby("merit_n").e.mean() for n in per}).rename_axis("issue")
        by.insert(0, "n", S.groupby("merit_n").size())
        print("e_mean by issue of the decision:\n" + by.round(4).to_string(), flush=True)
        for k, v in summary[str(w)].items():
            if k.startswith("r1_minus_"):
                print(f"{k}: {v}", flush=True)
        if a.out:
            with open(os.path.join(a.out, "summary.json"), "w") as f:
                json.dump(summary, f, indent=1, default=str)


if __name__ == "__main__":
    main()
