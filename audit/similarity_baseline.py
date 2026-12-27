"""How often does an ordinary similarity search list the mark that the examiner cited?

    python audit/similarity_baseline.py --tables DATA/tables [--n 2000] [--seed 7]

A fairer yardstick for the open model than exact name matching. No training: names are compared by the three-letter
pieces they share (Dice), inside the same goods class, among marks filed before the application. The list holds the ten
most similar marks. Tested on conflicts drawn from the two-year replay (docs/audit_results/predictions_public.parquet).

Two versions: every mark, and only marks that INPI's open-data file does not call ended. The second uses the status of
the day the file was made, which nobody had at the time, so it flatters the simple search. It is the one we quote.
"""
import argparse
import json
import os
import re
import unicodedata

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from sklearn.feature_extraction.text import HashingVectorizer

PRED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "audit_results", "predictions_public.parquet")
ENDED = ("extint", "arquivad", "nul", "indeferid")
K = 10


def norm(s) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper()
    return " " + re.sub(r"[^A-Z0-9]+", " ", s).strip() + " "


def classes(nice) -> int:
    return sum({1 << int(x) for x in (nice if nice is not None else ()) if str(x).isdigit() and int(x) < 60})


def quality(lists: list[list[str]], cited: list[set]) -> dict:
    hit = [[p in c for p in x[:K]] for x, c in zip(lists, cited)]
    return {"any_of_ten": round(float(np.mean([any(h) for h in hit])), 4), "first": round(float(np.mean([bool(h and h[0]) for h in hit])), 4)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tables", required=True, help="items.parquet and open_register.parquet")
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    d = pd.read_parquet(PRED, columns=["p", "y", "label", "r1", "r0"])
    c = d[d.y == 1].sample(a.n, random_state=a.seed)
    it = pq.read_table(os.path.join(a.tables, "items.parquet"), columns=["p", "name", "nice", "dep"],
                       filters=[("p", "in", sorted(set(c.p)))]).to_pandas().drop_duplicates("p").set_index("p")
    c = c[c.p.map(it.name).notna()].reset_index(drop=True)
    hv = HashingVectorizer(analyzer="char", ngram_range=(3, 3), n_features=2**20, norm=None, alternate_sign=False, binary=True,
                           lowercase=False, dtype=np.float32)
    q = hv.transform([norm(it.name[p]) for p in c.p])
    qn, qm = np.diff(q.indptr), np.array([classes(it.nice[p]) for p in c.p], np.int64)
    qd = np.array([str(it.dep[p] or "") for p in c.p])
    best = {k: [[] for _ in range(len(c))] for k in ("every_mark", "not_ended")}
    for b in pq.ParquetFile(os.path.join(a.tables, "open_register.parquet")).iter_batches(100_000, columns=["p", "name", "nice", "dep", "sit_desc"]):
        t = b.to_pandas()
        t = t[t.name.notna()]
        m = hv.transform([norm(x) for x in t.name])
        mn, mm = np.diff(m.indptr), np.array([classes(x) for x in t.nice], np.int64)
        md, mp = t.dep.fillna("").astype(str).values, t.p.values
        alive = np.array([not any(w in x for w in ENDED) for x in t.sit_desc.fillna("").str.lower()])
        s = (q @ m.T).tocsr()
        for i in range(len(c)):
            j = s.indices[s.indptr[i]:s.indptr[i + 1]]
            v = 2 * s.data[s.indptr[i]:s.indptr[i + 1]] / (qn[i] + mn[j])
            ok = v > 0.3
            j, v = j[ok], v[ok]
            ok = (((mm[j] & qm[i]) != 0) | (mm[j] == 0)) & (md[j] < qd[i]) & (mp[j] != c.p[i])
            j, v = j[ok], v[ok]
            for key, keep in (("every_mark", slice(None)), ("not_ended", alive[j])):
                jj, vv = j[keep], v[keep]
                if len(jj) > K:
                    top = np.argpartition(-vv, K)[:K]
                    jj, vv = jj[top], vv[top]
                best[key][i] = sorted(best[key][i] + [(-float(x), y) for x, y in zip(vv, mp[jj])])[:K]
    cited = [set(x) for x in c.label]
    out = {"n": len(c), "seed": a.seed, **{k: quality([[p for _, p in x] for x in v], cited) for k, v in best.items()},
           "open_model": quality([[p for p in x if p != "NONE"] for x in c.r1], cited),
           "exact_name": quality([[p for p in x if p != "NONE"] for x in c.r0], cited)}
    out["value"] = out["not_ended"]["any_of_ten"]
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
