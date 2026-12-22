"""The register of earlier marks and the name keys used to find citation candidates.

Copied unchanged from audit/replay.py (the code the audit's R0/R1 numbers came from), so a live miner
computes exactly what the audit measured. Two things differ: the import of the phonetic module, and the order in
which ClassTrigramIndex numbers trigrams, which is fixed here so that a sealed week can be recomputed.

    reg, cited_hist = build_register(tables_dir)       # every named process with its first-visible issue
    reg_asof = reg[reg.name_n <= week]                 # what a miner may use for the table of `week`
"""
import os
import re
import time
import unicodedata
import zlib

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import scipy.sparse as sp

try:
    from .. import phonetic_pt as PH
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
            # Trigram numbers decide which of many equally similar names survive a top-k cut. A set iterates in
            # a different order in every Python process, so new trigrams are numbered in a fixed scrambled
            # order: one draw of the arbitrary order used before, favouring neither old nor new marks.
            tg = set(trigrams(nm))
            for g in sorted((g for g in tg if g not in vocab), key=lambda g: (zlib.crc32(g.encode()), g)):
                vocab[g] = len(vocab)
            indices.extend(sorted(vocab[g] for g in tg))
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
            for j in sorted(self.vocab[g] for g in tg if g in self.vocab):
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
