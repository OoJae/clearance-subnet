"""Score pePI snapshots against what the RPI later published: does pePI leak next week's decisions?

Usage: python -I audit/pepi_score.py TABLES_DIR ISSUE OUT_JSON SNAPDIR [SNAPDIR ...]

For each snapshot of the sampled processes, and each process, the outcome in RPI ISSUE (first act of
interest whose issue number is ISSUE: approval IPAS029, refusal IPAS024, suspension IPAS142, else
'undecided') is joined to the pePI 'situação' shown at fetch time and to the detail page's
'updated until' stamp. A snapshot taken before ISSUE was published is a LEAK TEST: decided cases must
look the same as undecided ones. A snapshot taken after publication is a POSITIVE CONTROL: decided
cases should show outcome-specific statuses, proving the scraper would see a leak if there were one.
"""
import json
import os
import sys
from collections import Counter, defaultdict

import pyarrow.parquet as pq

OUT = {"IPAS029": "approve", "IPAS024": "refuse", "IPAS142": "suspend"}


def main():
    T, issue, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    snaps = sys.argv[4:]
    ev = pq.read_table(os.path.join(T, "events.parquet"), columns=["p", "n", "c"],
                       filters=[("n", "==", issue)]).to_pandas()
    outcome = {}
    other = defaultdict(list)
    for r in ev.itertuples():
        if r.c in OUT and r.p not in outcome:
            outcome[r.p] = OUT[r.c]
        other[r.p].append(r.c)
    res = {"issue": issue, "snapshots": []}
    for sd in snaps:
        rows = [json.loads(line) for line in open(os.path.join(sd, "results.jsonl"))]
        rows = [r for r in rows if not r.get("error")]
        by = defaultdict(Counter)
        stamps = Counter()
        detail_has_issue = 0
        changed_undecided = Counter()
        for r in rows:
            k = outcome.get(r["p"], "undecided")
            by[k][r.get("situacao") or "<none>"] += 1
            d = r.get("detail") or {}
            if d.get("updated_until"):
                stamps[tuple(d["updated_until"])] += 1
                if any(int(x[0]) == issue for x in d.get("rpi_list") or [] if str(x[0]).isdigit()):
                    detail_has_issue += 1
            if k == "undecided" and other.get(r["p"]):
                changed_undecided[",".join(sorted(set(other[r["p"]])))] += 1
        fetched = sorted(r["fetched_utc"] for r in rows)
        snap = {"dir": sd, "rows": len(rows), "fetched_utc": [fetched[0], fetched[-1]] if fetched else None,
                "page_stamps": [min(s), max(s)] if (s := [r["page_stamp"] for r in rows if r.get("page_stamp")]) else None,
                "detail_updated_until": {" ".join(k): v for k, v in stamps.items()},
                "detail_pages_listing_issue": detail_has_issue,
                "situacao_by_outcome": {k: dict(v.most_common()) for k, v in by.items()},
                "undecided_with_other_acts_in_issue": dict(changed_undecided)}
        res["snapshots"].append(snap)
        print(f"== {sd}: {len(rows)} rows, fetched {snap['fetched_utc']}, detail stamps {snap['detail_updated_until']}, "
              f"detail pages listing RPI {issue}: {detail_has_issue}")
        for k, v in by.items():
            print(f"   {k:10} n={sum(v.values()):4}  {dict(v.most_common(4))}")
    with open(out, "w") as f:
        json.dump(res, f, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
