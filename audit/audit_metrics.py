"""Data-audit metrics for the Clearance INPI lane.

Usage:
    python -I audit_metrics.py TABLES_DIR OUT_JSON [--from-issue N] [--window 104]

Computes, over decision issues >= --from-issue (default: last 104 issues available):
  parse:      per year and overall, share of XIX refusals (IPAS024 invoking Art. 124 XIX) with >= 1
              cited process; method counts; IPAS024 texts mentioning 'XIX' that were not classed XIX;
              share of IPAS142 suspensions with structured <sobrestador> entries.
  queue:      for each decision issue d, share of items whose first merit act is in d that were in the
              reconstructed queue as of the last issue dated >= 30 days before d (published by IPAS009
              within the --window issues up to that issue and not yet terminal). Reported for all
              decided national items and for eligible items.
  opposition: share of XIX refusals / approvals / suspensions with an opposition notice (IPAS423)
              in or before the decision issue, and the gap in issues between notice and decision.
  labels:     counts by label kind among eligible items per decision issue; NONE share.
  lag:        quantiles of decision issue - publication issue for eligible items.
"""
import argparse
import json
import os
from datetime import date

import numpy as np
import pandas as pd
import pyarrow.parquet as pq


def qd(s):
    s = pd.Series(s).dropna()
    if not len(s):
        return {}
    return {f"p{int(q*100)}": float(s.quantile(q)) for q in (0.05, 0.25, 0.5, 0.75, 0.95)} | {"n": int(len(s))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tables")
    ap.add_argument("out")
    ap.add_argument("--from-issue", type=int, default=None)
    ap.add_argument("--window", type=int, default=104)
    a = ap.parse_args()
    T = a.tables
    iss = pd.read_parquet(os.path.join(T, "issues.parquet"))
    iss = iss[iss.format == "xml"].sort_values("n")
    idate = dict(zip(iss.n, pd.to_datetime(iss.date)))
    last = int(iss.n.max())
    first_dec = a.from_issue or (last - 103)
    ev = pq.read_table(os.path.join(T, "events.parquet"),
                       columns=["p", "n", "c", "xix", "method", "cited", "pending", "grounds", "sob", "t"]).to_pandas()
    it = pd.read_parquet(os.path.join(T, "items.parquet"))
    out = {"tables": T, "issues_xml": [int(iss.n.min()), last], "n_issues_xml": int(len(iss)),
           "decision_issues": [first_dec, last]}

    # ---------- parse rate ----------
    r = ev[(ev.c == "IPAS024")].copy()
    r["year"] = r.n.map(lambda n: idate[n].year if n in idate else None)
    r["has_cited"] = r.cited.map(lambda x: x is not None and len(x) > 0)
    r["mentions_xix"] = r.t.fillna("").str.contains(r"\bXIX\b", regex=True)
    by = {}
    for y, g in r.groupby("year"):
        x = g[g.xix == True]  # noqa: E712
        by[int(y)] = {"refusals": int(len(g)), "xix": int(len(x)), "xix_with_cited": int(x.has_cited.sum()),
                      "rate": float(x.has_cited.mean()) if len(x) else None,
                      "methods": x.method.value_counts().to_dict(),
                      "mentions_xix_not_classed": int((g.mentions_xix & (g.xix != True)).sum())}  # noqa: E712
    w = r[r.n >= first_dec]
    x = w[w.xix == True]  # noqa: E712
    s142 = ev[(ev.c == "IPAS142") & (ev.n >= first_dec)]
    out["parse"] = {
        "by_year": by,
        "window": {"refusals": int(len(w)), "xix": int(len(x)), "xix_with_cited": int(x.has_cited.sum()),
                   "rate": float(x.has_cited.mean()) if len(x) else None,
                   "xix_with_pending": int(x.pending.map(lambda v: v is not None and len(v) > 0).sum()),
                   "citations": int(x.cited.map(len).sum()),
                   "mentions_xix_not_classed": int((w.mentions_xix & (w.xix != True)).sum()),  # noqa: E712
                   "suspensions": int(len(s142)),
                   "suspensions_structured": int(s142.sob.map(lambda v: v is not None and len(v) > 0).sum())},
    }

    # ---------- queue recall ----------
    nums = list(iss.n)
    dates = [idate[n] for n in nums]
    pub = it[["p", "pub_n", "merit_n", "arch_n", "eligible", "ap", "madri"]].copy()
    # terminal acts of any kind before the reference issue (merit or archive)
    rec = []
    merit_ev = ev[ev.c.isin(["IPAS029", "IPAS024", "IPAS142"])][["p", "n"]]
    first_merit_n = merit_ev.groupby("p").n.min()
    first_pub_any = ev[ev.c == "IPAS009"].groupby("p").n.min()
    arch_any = it.set_index("p").arch_n
    for d in [n for n in nums if n >= first_dec]:
        ref_date = idate[d] - pd.Timedelta(days=30)
        cands = [n for n, dt in zip(nums, dates) if dt <= ref_date]
        if not cands:
            continue
        s = max(cands)
        # Denominator: national processes (not Madrid 5xxxxxxxx) whose FIRST merit act in the whole
        # archive is in issue d. A process with no IPAS009 anywhere in the archive counts as a miss.
        ps = merit_ev[merit_ev.n == d].p.unique()
        ps = [p for p in ps if not p.startswith("5") and first_merit_n.get(p) == d]
        dec = pd.DataFrame({"p": ps})
        dec["pub_n"] = dec.p.map(first_pub_any)
        dec["arch_n"] = dec.p.map(arch_any)
        in_window = dec.pub_n.notna() & (dec.pub_n <= s) & (dec.pub_n >= s - a.window + 1)
        not_term = dec.arch_n.isna() | (dec.arch_n > s)
        inq = in_window & not_term
        el = it[(it.merit_n == d) & it.eligible]
        inq_el = (el.pub_n <= s) & (el.pub_n >= s - a.window + 1) & (el.arch_n.isna() | (el.arch_n > s))
        rec.append({"d": int(d), "ref_issue": int(s), "first_merit_national": int(len(dec)),
                    "recall": float(inq.mean()) if len(dec) else None,
                    "miss_no_pub_in_archive": int(dec.pub_n.isna().sum()),
                    "miss_pub_after_ref": int((dec.pub_n > s).sum()),
                    "miss_pub_before_window": int((dec.pub_n < s - a.window + 1).sum()),
                    "miss_terminal_before": int((in_window & ~not_term).sum()),
                    "eligible": int(len(el)), "recall_eligible": float(inq_el.mean()) if len(el) else None})
    q = pd.DataFrame(rec)
    if len(q):
        q["recall_w"] = q.recall * q.first_merit_national
    out["queue"] = {"window_issues": a.window, "per_issue": rec,
                    "min_recall_eligible": float(q.recall_eligible.min()) if len(q) else None,
                    "median_recall_eligible": float(q.recall_eligible.median()) if len(q) else None,
                    "pooled_recall_eligible": float((q.recall_eligible * q.eligible).sum() / q.eligible.sum()) if len(q) else None,
                    "min_recall_national": float(q.recall.min()) if len(q) else None,
                    "pooled_recall_national": float(q.recall_w.sum() / q.first_merit_national.sum()) if len(q) else None,
                    "misses": {k: int(q[k].sum()) for k in ["miss_no_pub_in_archive", "miss_pub_after_ref",
                                                            "miss_pub_before_window", "miss_terminal_before"]} if len(q) else None}

    # ---------- opposition ----------
    dec = it[it.merit_n.notna() & (it.merit_n >= first_dec) & it.ap.isin(["Nominativa", "Mista"]) & it.madri.isna()]
    opp = {}
    for k, g in dec.groupby("label_kind"):
        o = g.opposed_before
        gap = (g.merit_n - g.opp_n)[o]
        opp[k] = {"n": int(len(g)), "opposed_before": int(o.sum()), "share": float(o.mean()),
                  "gap_issues": qd(gap), "same_issue": int((gap == 0).sum())}
    out["opposition"] = opp

    # ---------- labels and lag ----------
    el = it[it.eligible & (it.merit_n >= first_dec)]
    lab = el.groupby("merit_n").label_kind.value_counts().unstack(fill_value=0)
    out["labels"] = {"eligible_total": int(len(el)), "by_kind": el.label_kind.value_counts().to_dict(),
                     "none_share": float((el.label_kind == "none").mean()) if len(el) else None,
                     "per_issue_mean": lab.mean().to_dict(), "per_issue_min_xix": int(lab.get("xix", pd.Series([0])).min())}
    out["lag_issues"] = qd(el.merit_n - el.pub_n)
    out["lag_by_kind"] = {k: qd(g.merit_n - g.pub_n) for k, g in el.groupby("label_kind")}
    out["cited_per_xix"] = qd(el[el.label_kind == "xix"].label.map(len))
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1, default=str)
    print(json.dumps({k: out[k] for k in ["issues_xml", "decision_issues"]}))
    print("parse window:", out["parse"]["window"])
    print("queue:", {k: v for k, v in out["queue"].items() if k != "per_issue"})
    print("opposition:", {k: (v["n"], v["share"]) for k, v in opp.items()})
    print("labels:", out["labels"]["by_kind"], "none_share", out["labels"]["none_share"])
    print("lag:", out["lag_issues"])


if __name__ == "__main__":
    main()
