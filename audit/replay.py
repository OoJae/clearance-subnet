"""Headroom replay for the Clearance INPI lane: R0 (exact match) vs R1 (CPU retrieval + learned ranker).

Usage:
    python -I replay.py TABLES_DIR OUTDIR [--test-from 2815] [--test-to 2918] [--train-weeks 52]
                        [--per-week 250] [--seed 7] [--topk 200] [--open-register PARQUET] [--from-cache]

Two stages: the feature stage (register, candidate retrieval, pair features, R0 lists) writes
OUTDIR/cache.pkl; the model stage fits cross-fitted models on it (--from-cache reruns only this).

Leakage discipline (checked by tests in the report):
  * An item decided in issue d is forecast using only register entries first published in issues < d
    (names from earlier publications, grants, refusal texts and suspension notices).
  * Candidates must be filed before the item when both filing dates are known.
  * Models, the class-pair prior and the NONE policy are fitted only on items decided before the test
    period; the test period is never used for fitting or tuning.
  * Stacking is cross-fitted: the item-level conflict model sees only out-of-fold pair scores.
  * The item's own decision text is never read; labels are used only for scoring.

Scoring, two rules:
  ap10      AP@10 with a NONE token, as in the original design:
            AP@10 = (1/min(|L|,10)) * sum_{k<=10} P@k * 1[entry_k in L], with L = {NONE} for approvals.
  two_part  e = (p - y)^2 + y * (1 - AP@10 of the ranked earlier marks), y = 1 for a conflict outcome.
Outputs OUTDIR/predictions.parquet (one row per test item, all models) and OUTDIR/summary.json.
"""
import argparse
import json
import os
import pickle
import re
import sys
import time
import unicodedata
from collections import Counter, defaultdict

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import scipy.sparse as sp

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import phonetic_pt as PH  # written alongside; falls back to a simple key if absent
except Exception:  # pragma: no cover
    PH = None

STOP = {"de", "da", "do", "das", "dos", "e", "the", "of", "and", "ltda", "me", "eireli", "sa", "epp", "inc", "llc"}


def norm(s):
    s = unicodedata.normalize("NFKD", (s or "").casefold())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[&'’`´.]+", "", s)          # B&M == BM, M'EAT == MEAT, S.A. == SA
    s = re.sub(r"[^0-9a-z ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def toks(s):
    t = [w for w in norm(s).split() if w not in STOP]
    return t or norm(s).split()


def compact(s):
    return norm(s).replace(" ", "")


def trigrams(s):
    c = "#" + compact(s) + "#"
    return [c[i:i + 3] for i in range(len(c) - 2)] if len(c) >= 3 else []


def phon(w):
    if PH is not None and hasattr(PH, "buscabr"):
        try:
            return PH.buscabr(w)
        except Exception:
            pass
    w = norm(w)
    for a, b in [("ph", "f"), ("th", "t"), ("ch", "x"), ("sh", "x"), ("lh", "li"), ("nh", "ni"), ("ck", "k"),
                 ("qu", "k"), ("y", "i"), ("w", "v"), ("z", "s"), ("c", "k"), ("ss", "s"), ("h", "")]:
        w = w.replace(a, b)
    w = re.sub(r"(.)\1+", r"\1", w)
    return w


def ap10(pred, lab):
    L = set(lab)
    if not L:
        return None
    hits, s = 0, 0.0
    for k, e in enumerate(pred[:10], 1):
        if e in L:
            hits += 1
            s += hits / k
    return s / min(len(L), 10)


# ----------------------------------------------------------------------------------------------
# Register
# ----------------------------------------------------------------------------------------------
def build_register(T, open_path=None, dead_before=None):
    t0 = time.time()
    import pyarrow.compute as pc
    # Arrow-side filtering keeps peak memory low on the full archive (12.6M marks rows).
    mk = pq.read_table(os.path.join(T, "marks.parquet"), columns=["p", "n", "name", "nice", "nac", "dep"])
    mk = mk.take(pc.sort_indices(mk, sort_keys=[("n", "ascending")]))  # Arrow sort is stable

    def first_per_p(tb, cols):
        df = tb.select(["p"]).to_pandas()
        keep = np.flatnonzero(~df.p.duplicated().values)
        return tb.take(keep).select(cols).to_pandas()
    named = mk.filter(pc.and_(pc.is_valid(mk["name"]), pc.greater(pc.utf8_length(mk["name"]), 0)))
    first_name = first_per_p(named, ["p", "n", "name"]).rename(columns={"n": "name_n"})
    del named
    lc = pc.or_(pc.greater(pc.fill_null(pc.list_value_length(mk["nice"]), 0), 0),
                pc.greater(pc.fill_null(pc.list_value_length(mk["nac"]), 0), 0))
    first_cls = first_per_p(mk.filter(lc), ["p", "n", "nice", "nac"]).rename(columns={"n": "cls_n"})
    deps = first_per_p(mk.filter(pc.is_valid(mk["dep"])), ["p", "dep"])
    del mk
    ev = pq.read_table(os.path.join(T, "events.parquet"), columns=["p", "n", "c", "cited", "cited_nm", "sob", "sob_nm"],
                       filters=[("c", "in", ["IPAS024", "IPAS142"])]).to_pandas()
    rows = []
    for r in ev[ev.c == "IPAS024"].itertuples():
        if r.cited is not None and len(r.cited):
            for c, nm in zip(r.cited, r.cited_nm if r.cited_nm is not None else [""] * len(r.cited)):
                if nm:
                    rows.append((c, r.n, nm))
    for r in ev[ev.c == "IPAS142"].itertuples():
        if r.sob is not None and len(r.sob):
            for c, nm in zip(r.sob, r.sob_nm if r.sob_nm is not None else [""] * len(r.sob)):
                if nm:
                    rows.append((c, r.n, nm))
    cit = pd.DataFrame(rows, columns=["p", "name_n", "name"]).sort_values("name_n", kind="stable").drop_duplicates("p")
    # citation counts as-of: every (cited process, issue) pair, for the 'previously cited' feature
    cpairs = []
    for r in ev[ev.c == "IPAS024"].itertuples():
        if r.cited is not None:
            for c in r.cited:
                cpairs.append((c, r.n))
    cited_hist = pd.DataFrame(cpairs, columns=["p", "n"])
    if open_path:
        od = pd.read_parquet(open_path)
        od = od[od.name.notna() & (od.name.str.len() > 0)]
        if dead_before:
            od = od[~(od.vig_date.notna() & (od.vig_date < dead_before))]
        iss = pd.read_parquet(os.path.join(T, "issues.parquet"))
        iss = iss[iss.date.notna()].sort_values("date")
        dates, nums = iss.date.values.astype(str), iss.n.values
        vis = od.pub_date.where(od.pub_date.notna(), od.grant_date)
        vis = vis.where(vis.notna() | od.grant_date.isna(), od.grant_date)
        pos = np.searchsorted(dates, vis.fillna("9999-12-31").values.astype(str), side="left")
        vis_n = np.where(vis.isna(), 10**6, np.where(pos >= len(nums), 10**6, nums[np.minimum(pos, len(nums) - 1)]))
        vis_n = np.where((vis.notna()) & (vis.values.astype(str) < dates[0]), 0, vis_n)
        odr = pd.DataFrame({"p": od.p.values, "name_n": vis_n.astype(np.int64), "name": od.name.values})
        odr = odr[odr.name_n < 10**6]
        odc = pd.DataFrame({"p": od.p.values, "od_nice": od.nice.values, "od_nac": od.nac.values,
                            "od_n": vis_n.astype(np.int64), "od_dep": od.dep.values})
        first_name = pd.concat([first_name, odr[~odr.p.isin(first_name.p)]], ignore_index=True)
        # an RPI-named process that open data shows earlier keeps the earlier visibility
        e2 = odr.set_index("p").name_n
        first_name["name_n"] = np.minimum(first_name.name_n.values, first_name.p.map(e2).fillna(10**6).values)
        print(f"open register: {len(od):,} named processes after dead prune; {len(odr):,} with a visibility date", flush=True)
    reg = pd.concat([first_name, cit[~cit.p.isin(first_name.p)]], ignore_index=True)
    # when a citation-derived name is earlier than the first publication record, keep the earlier time
    early = cit.set_index("p").name_n
    reg["name_n"] = np.minimum(reg.name_n.values, reg.p.map(early).fillna(10**6).values).astype(np.int32)
    reg = reg.merge(first_cls, on="p", how="left").merge(deps, on="p", how="left")
    if open_path:
        reg = reg.merge(odc, on="p", how="left")
        use = reg.nice.isna() & reg.nac.isna() & reg.od_n.notna()
        reg.loc[use, "nice"] = reg.loc[use, "od_nice"]
        reg.loc[use, "nac"] = reg.loc[use, "od_nac"]
        reg.loc[use, "cls_n"] = reg.loc[use, "od_n"]
        reg["dep"] = reg.dep.where(reg.dep.notna(), reg.od_dep)
        reg = reg.drop(columns=["od_nice", "od_nac", "od_n", "od_dep"])
    def _lst(v):
        return list(v) if isinstance(v, (list, tuple, np.ndarray)) else []
    reg["cls"] = [tuple(_lst(a) + ["N" + x for x in _lst(b)]) for a, b in zip(reg.nice, reg.nac)]
    reg["cls_n"] = reg.cls_n.fillna(10**6).astype(np.int32)
    reg = reg.drop(columns=["nice", "nac"]).reset_index(drop=True)
    reg["compact"] = reg.name.map(compact)
    reg = reg[reg.compact.str.len() > 0].reset_index(drop=True)
    print(f"register: {len(reg):,} processes with names ({time.time()-t0:.0f}s)", flush=True)
    return reg, cited_hist


class ClassTrigramIndex:
    """Character-trigram postings partitioned by Nice class (bits 1-45) plus one shared partition
    for national-class and unknown-class entries. Pruning of very common trigrams happens inside
    each partition, where e.g. 'ele' or 'ena' are still informative."""

    def __init__(self, names, regmask, max_df_frac=0.03, min_cap=3000):
        from array import array
        vocab = {}
        indptr, indices = array("q", [0]), array("i")
        for nm in names:
            for g in set(trigrams(nm)):
                indices.append(vocab.setdefault(g, len(vocab)))
            indptr.append(len(indices))
        self.vocab = vocab
        X = sp.csr_matrix((np.ones(len(indices), dtype=np.float32), np.frombuffer(indices, dtype=np.int32),
                           np.frombuffer(indptr, dtype=np.int64)), shape=(len(names), len(vocab)))
        self.size = np.diff(X.indptr).astype(np.float32)
        self.parts = {}
        base_bits = (1 << NAT_BIT) | (1 << UNK_BIT)
        for bit in list(range(1, 46)) + ["base"]:
            if bit == "base":
                ids = np.where((regmask & base_bits) != 0)[0]
            else:
                ids = np.where(((regmask >> bit) & 1) == 1)[0]
            if not len(ids):
                continue
            Xg = X[ids]
            df = Xg.getnnz(axis=0)
            keep = (df <= max(min_cap, int(max_df_frac * len(ids)))).astype(np.float32)
            Xg = Xg @ sp.diags(keep)
            Xg.eliminate_zeros()
            self.parts[bit] = (ids, Xg.T.tocsr())
        del X

    def query(self, names):
        rows, cols, sizes = [], [], []
        for i, nm in enumerate(names):
            tg = set(trigrams(nm))
            sizes.append(len(tg))
            for g in tg:
                j = self.vocab.get(g)
                if j is not None:
                    rows.append(i)
                    cols.append(j)
        Q = sp.csr_matrix((np.ones(len(rows), dtype=np.float32), (rows, cols)), shape=(len(names), len(self.vocab)))
        return Q, np.array(sizes, dtype=np.float32)


# ----------------------------------------------------------------------------------------------
# Candidates and features
# ----------------------------------------------------------------------------------------------
def _aslist(v):
    return list(v) if isinstance(v, (list, tuple, np.ndarray)) else []


def item_classes(r):
    nice = r["nice"] if isinstance(r, pd.Series) else r.nice
    nac = r["nac"] if isinstance(r, pd.Series) else r.nac
    return tuple(_aslist(nice) + ["N" + x for x in _aslist(nac)])


NAT_BIT, UNK_BIT = 46, 47


def class_mask(cls):
    """Bitmask of Nice classes 1-45; bit 46 = any national (pre-Nice) class; bit 47 = class unknown."""
    m = 0
    for c in cls:
        if c.startswith("N"):
            m |= 1 << NAT_BIT
        elif c.isdigit() and 1 <= int(c) <= 45:
            m |= 1 << int(c)
    return m or (1 << UNK_BIT)


def candidates(items, regmask, tix, tok_index, phon_index, comp_index, topk):
    """Return dict item_idx -> np.array of register ids (before as-of filtering by the caller).

    99% of INPI XIX citations share a Nice class with the refused application, so each item is
    matched only against the partitions of its own Nice classes plus the national/unknown-class
    partition; the top-k by trigram Dice is kept, then exact-name, token and phonetic matches in
    the same classes are added.
    """
    names = items.name.fillna("").tolist()
    imasks = np.array([class_mask(item_classes(r)) | (1 << NAT_BIT) | (1 << UNK_BIT)
                       for _, r in items.iterrows()], dtype=np.int64)
    Q, qs = tix.query(names)
    best = defaultdict(list)  # item -> list of (ids, dice)
    for bit, (ids_g, XgT) in tix.parts.items():
        if bit == "base":
            rows = np.arange(len(names))
        else:
            rows = np.where(((imasks >> bit) & 1) == 1)[0]
        B = 64
        for s0 in range(0, len(rows), B):
            rr = rows[s0:s0 + B]
            S = (Q[rr] @ XgT).tocsr()
            for k_, i in enumerate(rr):
                a, b = S.indptr[k_], S.indptr[k_ + 1]
                if a == b:
                    continue
                loc = S.indices[a:b]
                gid = ids_g[loc]
                dice = 2 * S.data[a:b] / (qs[i] + tix.size[gid])
                if len(gid) > topk:
                    sel = np.argpartition(-dice, topk - 1)[:topk]
                    gid, dice = gid[sel], dice[sel]
                best[i].append((gid, dice))
    out = {}
    for i in range(len(names)):
        if best.get(i):
            gid = np.concatenate([g for g, _ in best[i]])
            dice = np.concatenate([d for _, d in best[i]])
            gid, first = np.unique(gid, return_index=True)
            dice = dice[first]
            if len(gid) > topk:
                sel = np.argpartition(-dice, topk - 1)[:topk]
                gid = gid[sel]
            out[i] = gid
    for i, nm in enumerate(names):
        extra = set()
        for w in toks(nm):
            extra.update(tok_index.get(w, ()))
            extra.update(phon_index.get(phon(w), ()))
        extra.update(comp_index.get(compact(nm), ()))
        if extra:
            e = np.fromiter(extra, dtype=np.int64)
            e = e[(regmask[e] & imasks[i]) != 0]
            out[i] = np.union1d(out.get(i, np.empty(0, dtype=np.int64)), e)
    return out


def pair_features(nm_item, cls_item, cand_ids, reg, tix, df_tok, n_reg, class_prior, cite_issues, d):
    ci = compact(nm_item)
    ti = set(toks(nm_item))
    pi = {phon(w) for w in ti}
    gi = set(trigrams(nm_item))
    feats = []
    for j in cand_ids:
        nm = reg.name.iat[j]
        cj = reg.compact.iat[j]
        tj = set(toks(nm))
        pj = {phon(w) for w in tj}
        gj = set(trigrams(nm))
        inter = ti & tj
        idf = max([np.log(n_reg / (1 + df_tok.get(w, 0))) for w in inter], default=0.0)
        cls_j = reg.cls.iat[j]
        if cls_item and cls_j:
            same = float(bool(set(cls_item) & set(cls_j)))
            prior = max(class_prior.get((a, b), -12.0) for a in cls_item for b in cls_j)
        else:
            same, prior = -1.0, -6.0
        feats.append([
            float(ci == cj),
            2 * len(gi & gj) / max(1, len(gi) + len(gj)),
            len(inter) / max(1, len(ti | tj)),
            idf,
            len(pi & pj) / max(1, len(pi | pj)),
            float(len(ci) >= 3 and len(cj) >= 3 and (ci in cj or cj in ci)),
            same, prior,
            np.log1p(np.searchsorted(cite_issues[j], d) if j in cite_issues else 0),
            min(len(ci), len(cj)) / max(1, max(len(ci), len(cj))),
            float(len(tj)), float(len(ti)),
        ])
    return np.array(feats, dtype=np.float32)


FEATS = ["exact", "dice3", "tokjac", "maxidf", "phonjac", "contain", "samecls", "clsprior", "prevcited",
         "lenratio", "ntok_c", "ntok_i"]


# ----------------------------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------------------------
def feature_stage(a):
    os.makedirs(a.outdir, exist_ok=True)
    rng = np.random.default_rng(a.seed)
    T = a.tables

    dead_before = None
    if a.open_register:
        iss0 = pd.read_parquet(os.path.join(T, "issues.parquet")).set_index("n").date
        d0 = pd.Timestamp(iss0.get(a.test_from - a.train_weeks)) - pd.Timedelta(days=183)
        dead_before = d0.strftime("%Y-%m-%d")
    reg, cited_hist = build_register(T, a.open_register, dead_before)
    pid = {p: i for i, p in enumerate(reg.p)}
    n_reg = len(reg)
    ch = cited_hist[cited_hist.p.isin(pid)].sort_values("n")
    cite_issues = {pid[p]: g.n.values.astype(np.int32) for p, g in ch.groupby("p", sort=False)}
    print(f"citation history for {len(cite_issues):,} register entries", flush=True)
    t0 = time.time()
    regmask = np.array([class_mask(c) for c in reg.cls], dtype=np.int64)
    tix = ClassTrigramIndex(reg.name.tolist(), regmask)
    from array import array
    df_tok = Counter()
    # compact int32 posting arrays (python lists of ints cost ~10x more on a 7M-name register)
    tok_index, phon_index, comp_index = defaultdict(lambda: array("i")), defaultdict(lambda: array("i")), \
        defaultdict(lambda: array("i"))
    for j, (nm, cj) in enumerate(zip(reg.name, reg.compact)):
        tj = set(toks(nm))
        for w in tj:
            df_tok[w] += 1
            tok_index[w].append(j)
        for ph in {phon(w) for w in tj}:
            phon_index[ph].append(j)
        comp_index[cj].append(j)
    # posting lists for very common tokens are useless for recall; cap them
    cap = 2000
    tok_index = {w: v for w, v in tok_index.items() if len(v) <= cap}
    phon_index = {w: v for w, v in phon_index.items() if len(v) <= cap}
    comp_index = dict(comp_index)
    print(f"indexes built ({time.time()-t0:.0f}s): vocab {len(tix.vocab):,} trigrams", flush=True)

    train_from = a.test_from - a.train_weeks
    it = pd.read_parquet(os.path.join(T, "items.parquet"),
                         filters=[("merit_n", ">=", train_from), ("merit_n", "<=", a.test_to), ("eligible", "==", True)])
    el = it[it.eligible & it.name.notna()].copy()
    tr = el[(el.merit_n >= train_from) & (el.merit_n < a.test_from)]
    te = el[(el.merit_n >= a.test_from) & (el.merit_n <= a.test_to)]
    def per_week(df, k):
        idx = []
        for _, g in df.groupby("merit_n", sort=True):
            idx.extend(g.sample(n=min(len(g), k), random_state=int(rng.integers(1 << 31))).index)
        return df.loc[idx]
    tr = per_week(tr, a.per_week)
    te = per_week(te, a.per_week)
    print(f"train items {len(tr):,} (issues {train_from}-{a.test_from-1}); test items {len(te):,} "
          f"(issues {a.test_from}-{a.test_to})", flush=True)

    # class-pair prior from training-period citations only (all eligible items decided then)
    trall = el[(el.merit_n >= train_from) & (el.merit_n < a.test_from) & (el.label_kind.isin(["xix", "sob"]))]
    pair, base = Counter(), Counter()
    for r in trall.itertuples():
        ci = item_classes(r)
        for c in r.label:
            j = pid.get(c)
            if j is None:
                continue
            for x in ci:
                base[x] += 1
                for y in reg.cls.iat[j]:
                    pair[(x, y)] += 1
    class_prior = {k: float(np.log(v / base[k[0]])) for k, v in pair.items()}

    def run(items, name):
        items = items.reset_index(drop=True)
        t1 = time.time()
        cands = candidates(items, regmask, tix, tok_index, phon_index, comp_index, a.topk)
        rows = []
        for i, r in enumerate(items.itertuples()):
            d = int(r.merit_n)
            ids = cands.get(i, np.empty(0, dtype=np.int64))
            if len(ids):
                ids = ids[(reg.name_n.values[ids] < d) & (reg.p.values[ids] != r.p)]
                if r.dep is not None and len(ids):
                    dj = reg.dep.values[ids]
                    ok = np.array([(x is None) or (x != x) or (x < r.dep) for x in dj])
                    ids = ids[ok]
            rows.append((i, ids, d))
        X, meta = [], []
        for i, ids, d in rows:
            r = items.iloc[i]
            cls_i = item_classes(r)
            if len(ids) == 0:
                meta.append((i, np.empty(0, dtype=np.int64)))
                X.append(np.zeros((0, len(FEATS)), dtype=np.float32))
                continue
            F = pair_features(r["name"], cls_i, ids, reg, tix, df_tok, n_reg, class_prior, cite_issues, d)
            # keep the top-k by a cheap score to bound work
            cheap = F[:, 1] + F[:, 2] + F[:, 4] + 0.2 * F[:, 7]
            if len(ids) > a.topk:
                keep = np.argpartition(-cheap, a.topk - 1)[:a.topk]
                ids, F = ids[keep], F[keep]
            X.append(F)
            meta.append((i, ids))
        print(f"{name}: candidates+features for {len(items):,} items in {time.time()-t1:.0f}s", flush=True)
        return items, X, meta

    tr_items, tr_X, tr_meta = run(tr, "train")
    te_items, te_X, te_meta = run(te, "test")

    def labels_of(items, meta):
        ys = []
        for (i, ids) in meta:
            L = set(items.label.iat[i])
            ys.append(np.array([reg.p.iat[j] in L for j in ids], dtype=bool))
        return ys

    tr_y = labels_of(tr_items, tr_meta)
    te_y = labels_of(te_items, te_meta)

    # candidate recall: share of label processes (refusals/suspensions) present among candidates
    def cand_recall(items, meta, ys):
        tot = hit = inreg = 0
        for (i, ids), y in zip(meta, ys):
            if items.label_kind.iat[i] == "none":
                continue
            L = items.label.iat[i]
            tot += len(L)
            hit += int(y.sum())
            d = items.merit_n.iat[i]
            inreg += sum(1 for c in L if c in pid and reg.name_n.iat[pid[c]] < d)
        return {"label_marks": tot, "in_register_asof": inreg, "in_candidates": hit,
                "register_coverage": inreg / max(1, tot), "candidate_recall": hit / max(1, tot)}

    def r0_list(r, d):
        ci = set(item_classes(r))
        c = compact(r["name"])
        ids = [j for j in comp_index.get(c, []) if reg.name_n.iat[j] < d and reg.p.iat[j] != r["p"]
               and ci & set(reg.cls.iat[j]) and reg.cls_n.iat[j] < d]
        ids = sorted(ids, key=lambda j: reg.name_n.iat[j])
        return ([reg.p.iat[j] for j in ids][:9] + ["NONE"]) if ids else ["NONE"]

    P_ = reg.p.values.astype("U9")
    cache = {
        "tr_items": tr_items, "te_items": te_items, "tr_X": tr_X, "te_X": te_X, "tr_y": tr_y, "te_y": te_y,
        "tr_pids": [P_[ids] for _, ids in tr_meta], "te_pids": [P_[ids] for _, ids in te_meta],
        "tr_r0": [r0_list(tr_items.iloc[i], int(tr_items.merit_n.iat[i])) for i in range(len(tr_items))],
        "te_r0": [r0_list(te_items.iloc[i], int(te_items.merit_n.iat[i])) for i in range(len(te_items))],
        "cand_test": cand_recall(te_items, te_meta, te_y), "cand_train": cand_recall(tr_items, tr_meta, tr_y),
        "info": {"test_issues": [a.test_from, a.test_to], "train_issues": [train_from, a.test_from - 1],
                 "register_size": int(n_reg), "open_register": a.open_register, "dead_before": dead_before,
                 "phonetic": "phonetic_pt.buscabr" if (PH is not None and hasattr(PH, "buscabr")) else "fallback key"},
    }
    with open(os.path.join(a.outdir, "cache.pkl"), "wb") as f:
        pickle.dump(cache, f, protocol=pickle.HIGHEST_PROTOCOL)
    print("feature cache written", flush=True)
    return cache


def ap_list(pred, lab):
    """AP@10 of a ranked list of earlier processes against the cited set (no NONE token)."""
    L = set(lab)
    if not L:
        return 0.0
    hits = s = 0.0
    for k, e in enumerate(pred[:10], 1):
        if e in L:
            hits += 1
            s += hits / k
    return s / min(len(L), 10)


def item_feats(items, X, scores):
    """Item-level features for the conflict (refusal or suspension) probability."""
    out = []
    for i, (x, s) in enumerate(zip(X, scores)):
        ss = np.sort(s)[::-1] if len(s) else np.zeros(1)
        nice = _aslist(items.nice.iat[i])
        cls0 = int(nice[0]) if nice and str(nice[0]).isdigit() else 0
        if len(x):
            same = x[:, 6] > 0
            strong = same & (x[:, 1] >= 0.6)
        out.append([
            ss[0], ss[1] if len(ss) > 1 else 0, ss[:5].sum(), float((s > 0.2).sum()) if len(s) else 0,
            float((s > 0.05).sum()) if len(s) else 0, float(len(s)),
            float(x[:, 0].max()) if len(x) else 0, float(x[:, 1].max()) if len(x) else 0,
            float(x[same, 1].max()) if len(x) and same.any() else 0, float(strong.sum()) if len(x) else 0,
            float(x[:, 5].max()) if len(x) else 0, float(x[:, 8].max()) if len(x) else 0,
            float(x[:, 3].max()) if len(x) else 0,
            float(items.ap.iat[i] == "Mista"), float(len(compact(items.name.iat[i]))), float(len(toks(items.name.iat[i]))),
            float(cls0), float(len(nice)), float(pd.notna(items.proc_pub.iat[i]) and items.proc_pub.iat[i] != ""),
        ])
    return np.array(out, dtype=np.float32)


ITEM_CAT = [16]  # Nice class of the item, as a categorical feature


def model_stage(C, a):
    """Cross-fitted models on cached features. Two scoring rules are reported:
    ap10      AP@10 with a NONE token (the original design);
    two_part  e = (p - y)^2 + y * (1 - AP@10 of the ranked earlier marks), y = 1 for a conflict outcome
              (XIX refusal or suspension), p = forecast conflict probability. Both parts are proper:
              truthful p and the best ranking minimise expected e, and no NONE token is needed.
    """
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.metrics import roc_auc_score
    rng = np.random.default_rng(a.seed + 1)
    tr_items, te_items = C["tr_items"].reset_index(drop=True), C["te_items"].reset_index(drop=True)
    tr_X, te_X, tr_y, te_y, tr_P, te_P = C["tr_X"], C["te_X"], C["tr_y"], C["te_y"], C["tr_pids"], C["te_pids"]
    n_tr = len(tr_items)
    perm = rng.permutation(n_tr)
    A_idx, B_idx = np.sort(perm[: n_tr // 2]), np.sort(perm[n_tr // 2:])
    inA = np.zeros(n_tr, bool)
    inA[A_idx] = True

    def HGBp():
        return HistGradientBoostingClassifier(max_iter=300, learning_rate=0.08, max_leaf_nodes=31,
                                              l2_regularization=1.0, random_state=a.seed)

    def HGBi():
        return HistGradientBoostingClassifier(max_iter=250, learning_rate=0.05, max_leaf_nodes=15,
                                              l2_regularization=1.0, categorical_features=ITEM_CAT,
                                              random_state=a.seed)

    def fit_pair(idx):
        Xh = np.vstack([tr_X[i] for i in idx if len(tr_X[i])])
        yh = np.concatenate([tr_y[i] for i in idx if len(tr_X[i])])
        return HGBp().fit(Xh, yh)

    def score(m, Xs):
        return [m.predict_proba(x)[:, 1] if len(x) else np.zeros(0) for x in Xs]
    t0 = time.time()
    pairA, pairB = fit_pair(A_idx), fit_pair(B_idx)
    trA, trB, teA, teB = score(pairA, tr_X), score(pairB, tr_X), score(pairA, te_X), score(pairB, te_X)
    tr_oof = [trB[i] if inA[i] else trA[i] for i in range(n_tr)]
    te_avg = [(x + y) / 2 for x, y in zip(teA, teB)]
    print(f"pair models fitted ({time.time()-t0:.0f}s)", flush=True)

    y_tr = (tr_items.label_kind != "none").to_numpy()
    y_te = (te_items.label_kind != "none").to_numpy()
    tr_if, te_if = item_feats(tr_items, tr_X, tr_oof), item_feats(te_items, te_X, te_avg)
    # out-of-fold item probabilities on training items (for tuning the legacy NONE policy)
    tr_pref = np.zeros(n_tr)
    for f_idx, o_idx in ((A_idx, B_idx), (B_idx, A_idx)):
        tr_pref[o_idx] = HGBi().fit(tr_if[f_idx], y_tr[f_idx]).predict_proba(tr_if[o_idx])[:, 1]
    iclf = HGBi().fit(tr_if, y_tr)
    te_pref = iclf.predict_proba(te_if)[:, 1]

    def ranked(pids, s, k=10):
        order = np.argsort(-s, kind="stable")[:k]
        return [str(pids[j]) for j in order]

    def r1_list(pids, s, pref, a_thr, b_thr):
        rk = ranked(pids, s)
        if pref < a_thr:
            return (["NONE"] + rk)[:10]
        nb = min(int((np.sort(s)[::-1] >= b_thr).sum()) if len(s) else 0, 9)
        return (rk[:nb] + ["NONE"] + rk[nb:])[:10]
    best = None
    for a_thr in [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]:
        for b_thr in [0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 0.9, 1.01]:
            v = float(np.mean([ap10(r1_list(tr_P[i], tr_oof[i], tr_pref[i], a_thr, b_thr), tr_items.label.iat[i])
                               for i in range(n_tr)]))
            if best is None or v > best[0]:
                best = (v, a_thr, b_thr)
    _, A_THR, B_THR = best

    # equal-design variants on disjoint data: pair model on one half, item model on the other half
    # (scored by that pair model, so its inputs are out-of-sample). Used for the false-crown null.
    var = {}
    for tag, pm, f_idx, tr_s, te_s in (("r1a", pairA, B_idx, trA, teA), ("r1b", pairB, A_idx, trB, teB)):
        ic = HGBi().fit(item_feats(tr_items.iloc[f_idx].reset_index(drop=True), [tr_X[i] for i in f_idx],
                                   [tr_s[i] for i in f_idx]), y_tr[f_idx])
        var[tag] = (te_s, ic.predict_proba(item_feats(te_items, te_X, te_s))[:, 1])

    # R0's conflict probability: training conflict rate given whether an exact same-class match exists
    ex_tr = np.array([r[0] != "NONE" for r in C["tr_r0"]])
    ex_te = np.array([r[0] != "NONE" for r in C["te_r0"]])
    p0_ex, p0_no = float(y_tr[ex_tr].mean()) if ex_tr.any() else float(y_tr.mean()), float(y_tr[~ex_tr].mean())
    clim = float(y_tr.mean())

    recs = []
    for i in range(len(te_items)):
        r = te_items.iloc[i]
        lab = list(r.label)
        yi = float(y_te[i])
        r0 = C["te_r0"][i]
        rec = {"p": r.p, "d": int(r.merit_n), "kind": r.label_kind, "proc": r.proc_dec, "tit": r.tit_dec,
               "cls": (item_classes(r) or ("?",))[0], "label": lab, "y": yi,
               "r0": r0, "r1": r1_list(te_P[i], te_avg[i], te_pref[i], A_THR, B_THR),
               "ap_none": ap10(["NONE"], lab), "ap_r0": ap10(r0, lab),
               "p_none": clim, "p_r0": p0_ex if ex_te[i] else p0_no, "p_r1": float(te_pref[i]),
               "apx_none": 0.0, "apx_r0": ap_list([x for x in r0 if x != "NONE"], lab) if yi else 0.0,
               "apx_r1": ap_list(ranked(te_P[i], te_avg[i]), lab) if yi else 0.0}
        rec["ap_r1"] = ap10(rec["r1"], lab)
        for t, (s_, pr_) in var.items():
            rec[f"ap_{t}"] = ap10(r1_list(te_P[i], s_[i], pr_[i], A_THR, B_THR), lab)
            rec[f"p_{t}"] = float(pr_[i])
            rec[f"apx_{t}"] = ap_list(ranked(te_P[i], s_[i]), lab) if yi else 0.0
        recs.append(rec)
    P = pd.DataFrame(recs)
    models = ["none", "r0", "r1", "r1a", "r1b"]
    for m in models:
        P[f"e2_{m}"] = (P[f"p_{m}"] - P.y) ** 2 + P.y * (1 - P[f"apx_{m}"])
    P.to_parquet(os.path.join(a.outdir, "predictions.parquet"), index=False)

    def strat(df):
        return {m: float(df[f"ap_{m}"].mean()) for m in ["none", "r0", "r1"]} | {"n": int(len(df))}
    weeks = sorted(P.d.unique())
    wk = {w: P[P.d == w] for w in weeks}
    boot = []
    for b in range(2000):
        df = pd.concat([wk[w] for w in rng.choice(weeks, size=len(weeks), replace=True)])
        ref = df[df.kind != "none"]
        boot.append([df.ap_r1.mean() - df.ap_r0.mean(), ref.ap_r1.mean() - ref.ap_r0.mean(),
                     df.ap_r0.mean(), df.ap_r1.mean(), ref.ap_r1.mean(),
                     df.e2_r0.mean() - df.e2_r1.mean(), 1 - df.e2_r1.mean() / df.e2_none.mean(),
                     ref.apx_r1.mean() - ref.apx_r0.mean()])
    boot = np.array(boot)
    ci = lambda col: [float(np.quantile(boot[:, col], 0.025)), float(np.quantile(boot[:, col], 0.975))]
    conf = P[P.y == 1]
    two = {m: {"brier": float(((P[f"p_{m}"] - P.y) ** 2).mean()),
               "ranking_ap_on_conflicts": float(conf[f"apx_{m}"].mean()),
               "e_mean": float(P[f"e2_{m}"].mean()),
               "skill_vs_climatology": float(1 - P[f"e2_{m}"].mean() / P.e2_none.mean())} for m in models}
    summ = dict(C["info"])
    summ.update({
        "n_test": int(len(P)), "n_train": int(n_tr), "cross_fit": "2-fold pair models; item model on out-of-fold pair scores",
        "policy": {"a_thr": A_THR, "b_thr": B_THR, "tune_ap_oof": best[0]},
        "ap10": {"overall": strat(P), "refusal_xix": strat(P[P.kind == "xix"]), "suspension": strat(P[P.kind == "sob"]),
                 "approval": strat(P[P.kind == "none"]),
                 "skill_vs_none": {m: float(1 - (1 - P[f"ap_{m}"].mean()) / (1 - P.ap_none.mean())) for m in ["r0", "r1"]},
                 "variants_overall": {t: float(P[f"ap_{t}"].mean()) for t in var},
                 "diff_r1_r0_overall_ci95": ci(0), "diff_r1_r0_refusal_ci95": ci(1),
                 "r0_overall_ci95": ci(2), "r1_overall_ci95": ci(3), "r1_refusal_ci95": ci(4),
                 "share_r1_none_first": float(np.mean([l[0] == "NONE" for l in P.r1]))},
        "two_part": {"models": two, "conflict_rate_train": clim, "conflict_rate_test": float(y_te.mean()),
                     "auc_p_r1": float(roc_auc_score(y_te, P.p_r1)), "auc_p_r0": float(roc_auc_score(y_te, P.p_r0)),
                     "diff_e_r0_minus_r1_ci95": ci(5), "r1_skill_ci95": ci(6), "diff_rank_r1_r0_ci95": ci(7)},
        "candidates_test": C["cand_test"], "candidates_train": C["cand_train"], "feature_names": FEATS,
    })
    with open(os.path.join(a.outdir, "summary.json"), "w") as f:
        json.dump(summ, f, indent=1)
    print(json.dumps(summ, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tables")
    ap.add_argument("outdir")
    ap.add_argument("--test-from", type=int, default=2815)
    ap.add_argument("--test-to", type=int, default=2918)
    ap.add_argument("--train-weeks", type=int, default=52)
    ap.add_argument("--per-week", type=int, default=250)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--topk", type=int, default=200)
    ap.add_argument("--open-register", default=None, help="parquet from build_open_register.py")
    ap.add_argument("--from-cache", action="store_true", help="reuse OUTDIR/cache.pkl and refit models only")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    if a.from_cache:
        with open(os.path.join(a.outdir, "cache.pkl"), "rb") as f:
            C = pickle.load(f)
    else:
        C = feature_stage(a)
    model_stage(C, a)


if __name__ == "__main__":
    main()
