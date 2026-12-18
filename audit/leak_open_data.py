"""Does the weekly INPI open-data dump reveal next Tuesday's merit decisions before the RPI does?

Usage: python -I audit/leak_open_data.py TABLES_DIR OPEN_REGISTER_PARQUET DUMP_DATE ISSUE OUT_JSON

DUMP_DATE is the Saturday the dump was published (e.g. 2026-12-12); ISSUE is the first RPI issue
published after it (e.g. 2919, Tue 2026-12-15). For processes whose first merit act appears in ISSUE,
the dump's status code is cross-tabulated by outcome. An outcome leak shows up as status codes whose
mix of approve/refuse/suspend differs from the week's base rate; a timing leak shows up as statuses
(e.g. "Em exame de mérito") that are much more common among next-week decisions than among the
rest of the FIFO queue.
"""
import json
import sys

import pandas as pd


def main():
    T, odp, dump_date, issue, out = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]
    it = pd.read_parquet(f"{T}/items.parquet", columns=["p", "pub_n", "merit_n", "kind"],
                         filters=[("pub_n", ">=", issue - 120)])
    od = pd.read_parquet(odp, columns=["p", "sit_code", "sit_desc"])
    m = it.merge(od, on="p", how="left")
    dec = m[m.merit_n == issue]
    lo, hi = dec.pub_n.quantile(0.25), dec.pub_n.quantile(0.75)
    queue = m[m.merit_n.isna() & m.pub_n.between(lo, hi + 3)]
    base = dec.kind.value_counts(normalize=True).to_dict()
    tab = pd.crosstab(dec.sit_code.fillna("missing"), dec.kind)
    rows = []
    for code, r in tab.iterrows():
        n = int(r.sum())
        desc = od.loc[od.sit_code == code, "sit_desc"].iloc[0] if (od.sit_code == code).any() else ""
        q = int((queue.sit_code == code).sum())
        rows.append({"code": code, "desc": desc, "n_decided": n, **{f"n_{k}": int(r.get(k, 0)) for k in tab.columns},
                     "approve_share": float(r.get("approve", 0) / n) if n else None,
                     "n_queue_undecided": q,
                     "lift_vs_queue": float((n / len(dec)) / (q / len(queue))) if q else None})
    rows.sort(key=lambda x: -x["n_decided"])
    res = {"dump_date": dump_date, "issue": issue, "decided": len(dec), "queue_undecided": len(queue),
           "queue_pub_range": [int(lo), int(hi + 3)], "base_rate": base, "by_status": rows}
    with open(out, "w") as f:
        json.dump(res, f, indent=1, ensure_ascii=False)
    print(json.dumps({k: v for k, v in res.items() if k != "by_status"}, ensure_ascii=False))
    for r in rows[:12]:
        print(f"{r['code']:8} n={r['n_decided']:5}  approve={r['approve_share']:.2f}  "
              f"queue={r['n_queue_undecided']:6}  lift={r['lift_vs_queue']}  {r['desc'][:60]}")


if __name__ == "__main__":
    main()
