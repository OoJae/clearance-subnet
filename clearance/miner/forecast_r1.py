"""R1: the audit's retrieval plus learned ranker (audit/replay.py), as a weekly forecaster.

    f = R1Forecaster(); f.fit(tables_dir, week)
    default_p, overrides = f.forecast(queue)       # Table.build_fast(week, queue, default_p, overrides)

The table of week w is built from what was public through gazette issue w:

  register    every named process first visible in an issue <= w: R.build_register over the archive, plus
              INPI's open-data register when TABLES_DIR/open_register.parquet exists (as in the audit).
              An entry's name, Nice classes and filing date are used only if the record they come from is
              public by w (see build_register_full: build_register can lower an entry's visibility through a
              citation or an open-data date while its name text comes from a later record).
  retrieval   replay.candidates: character-trigram Dice inside the item's Nice-class partitions plus the
              national/unknown partition (top 200), then exact-name, token and BuscaBR phonetic matches in
              shared classes; candidates must have been filed before the item when both dates are known.
  ranker      replay.pair_features (12 features) into a gradient-boosted pair model, two-fold cross-fitted;
              the forecast score is the mean of the two fold models.
  conflict p  replay.item_feats on out-of-fold pair scores into a gradient-boosted item model.
  training    eligible items decided in issues (w-52, w], 250 per issue. Each one is featurised as of a
              table week drawn the way the protocol draws the scored table, uniform on [max(pub, d-12), d-1]
              (the audit used d-1), so training sees the same staleness the scored tables have.
  head        full R1 leaves only for queue items likely to be decided within the 12-week horizon (head_rule);
              every other position gets the default probability (recent base rate) and no ranked marks.

Leakage discipline (tests/test_forecast_r1.py checks it by fitting on a full archive and on the same archive
cut at w, and requiring identical leaves):
  * register entries, their names, classes, filing dates and citation counts: only records in issues <= w
    (a training item featurised as of a < w uses only records in issues <= a);
  * training labels, the class-pair prior, the base rate and the head rule: only items decided in issues <= w;
  * queue items: only their publication record (name, classes, presentation, agent, filing date) and
    opposition notices published by w; merit_n, arch_n and opp_n after w are treated as unknown;
  * an item's own decision text is never read (labels are used as training targets only).
"""
from __future__ import annotations

import gc
import hashlib
import os
import pickle
import time
from array import array
from collections import Counter, defaultdict
from functools import lru_cache

import numpy as np
import pandas as pd
import pyarrow.compute as pc
import pyarrow.parquet as pq

from ..protocol.leaf import MAX_PROCESS, MAX_RANK, P_SCALE, Leaf
from . import register as R
from .forecast import CONFLICT, FIT_WEEKS, _p_thousandths

BIG = 10**6
H_WEEKS = 12
NATUNK = (1 << R.NAT_BIT) | (1 << R.UNK_BIT)
FEATS = ["exact", "dice3", "tokjac", "maxidf", "phonjac", "contain", "samecls", "clsprior", "prevcited",
         "lenratio", "ntok_c", "ntok_i"]
ITEM_CAT = [16]  # Nice class of the item, categorical
_EMPTY = np.empty(0, dtype=np.int64)


def _footprint() -> str:
    """Current and lifetime-peak physical footprint on macOS (includes compressed pages), else ''."""
    import sys
    if sys.platform != "darwin":
        return ""
    try:
        import ctypes
        buf = (ctypes.c_uint64 * 40)()          # rusage_info_v4: 16-byte uuid, then uint64 fields
        if ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(os.getpid(), 4, ctypes.byref(buf)) != 0:
            return ""
        return f" [mem {buf[2 + 7] / 1e9:.1f} GB, peak {buf[2 + 28] / 1e9:.1f} GB]"
    except Exception:
        return ""


def _log(msg: str, verbose: bool) -> None:
    if verbose:
        print(f"[r1] {msg}{_footprint()}", flush=True)


# ----------------------------------------------------------------------------------------------
# name keys (memoised; values identical to register.py)
# ----------------------------------------------------------------------------------------------
@lru_cache(maxsize=1 << 21)
def _phon(w: str) -> str:
    return R.phon(w)


@lru_cache(maxsize=1 << 17)
def _keys(nm: str):
    t = frozenset(R.toks(nm))
    return t, frozenset(_phon(w) for w in t), frozenset(R.trigrams(nm))


def _objarr(vals: list) -> np.ndarray:
    a = np.empty(len(vals), dtype=object)
    a[:] = vals
    return a


def _item_cls(nice, nac) -> tuple:
    return tuple(R._aslist(nice) + ["N" + x for x in R._aslist(nac)])


# ----------------------------------------------------------------------------------------------
# head rule
# ----------------------------------------------------------------------------------------------
def head_rule(week: int, dec_lag: np.ndarray, dec_issue: np.ndarray, queue_pub_open: np.ndarray,
              h: int = H_WEEKS, back: int = 26, q: float = 0.02, margin: int = 2, factor: float = 1.6) -> dict:
    """Smallest age (week - pub_n) a non-opposed queue item needs to get a full R1 leaf.

    dec_lag, dec_issue: lag (merit_n - pub_n) and merit_n of the national word/mixed items whose first merit
    decision is public by `week` and that had no opposition before it. queue_pub_open: pub_n of the queue
    items not opposed by `week`. Two estimates, the more inclusive one wins:
      lag quantile  an item decided k issues after the table (k = 1..h) is (lag - k) old at sealing time; take
                    the q-quantile of lag - k over decisions in the last `back` issues, minus `margin`
      throughput    the oldest factor x (decisions in the last h issues) open queue items (the queue is
                    close to first-in first-out, so this follows INPI speeding up or slowing down)
    Measured on RM2830-2905 (scripts/backtest_forecaster.py --head-coverage): mean 99.6%, min 97.8% of the
    eligible items decided in w+1..w+12 fall in the head, which holds about 145k of ~690k queue items.
    """
    s = (dec_issue > week - back) & (dec_issue <= week)
    lags = dec_lag[s].astype(np.int64)
    if len(lags):
        ages = (lags[:, None] - np.arange(1, h + 1)[None, :]).ravel()
        lo_q = int(np.floor(np.quantile(ages, q))) - margin
    else:
        lo_q = 0
    thr = int(((dec_issue > week - h) & (dec_issue <= week)).sum())
    srt = np.sort(np.asarray(queue_pub_open, dtype=np.int64))
    if len(srt) and thr:
        k = min(int(factor * thr), len(srt))
        lo_t = int(week - srt[k - 1])
    else:
        lo_t = lo_q
    return {"min_age": int(max(0, min(lo_q, lo_t))), "lo_quantile": lo_q, "lo_throughput": lo_t,
            "decisions_last_h": thr}


def decided_lags(dec: pd.DataFrame, week: int) -> tuple[np.ndarray, np.ndarray]:
    """(merit_n - pub_n, merit_n) of the national word/mixed items first decided in an issue <= week with no
    opposition before the decision (dec needs p, pub_n, merit_n, opp_n, madri, ap). Input of head_rule."""
    m = dec.merit_n.astype("float64").to_numpy()
    pub = dec.pub_n.astype("float64").to_numpy()
    opp = dec.opp_n.astype("float64").fillna(1e9).to_numpy()
    ok = ((m <= week) & ~np.isnan(pub) & dec.madri.isna().to_numpy()
          & dec.ap.isin(["Nominativa", "Mista"]).to_numpy() & ~(opp <= m))
    return (m - pub)[ok].astype(np.int64), m[ok].astype(np.int64)


def head_select(week: int, pub: np.ndarray, opposed: np.ndarray, dec_lag: np.ndarray, dec_issue: np.ndarray,
                head: str | int = "auto", max_head: int = 300_000) -> tuple[np.ndarray, dict]:
    """Mask over queue items (publication issue `pub`, opposition notice by `week`) that get full R1 leaves."""
    age = week - np.asarray(pub, dtype=np.int64)
    open_ = ~np.asarray(opposed, dtype=bool)
    if head == "all":
        info = {"min_age": 0}
    elif isinstance(head, (int, np.integer)) and not isinstance(head, bool):
        info = {"min_age": int(head)}
    else:
        info = head_rule(week, dec_lag, dec_issue, (week - age[open_]).astype(np.int64))
    m = open_ & (age >= info["min_age"])
    if m.sum() > max_head:      # keep the oldest max_head items
        order = np.argsort(-age[m], kind="stable")[:max_head]
        keep = np.zeros(len(m), bool)
        keep[np.flatnonzero(m)[order]] = True
        m = keep
        info["capped_at"] = max_head
    info["head_items"] = int(m.sum())
    return m, info


# ----------------------------------------------------------------------------------------------
# register with provenance
# ----------------------------------------------------------------------------------------------
def _fingerprint(tables_dir: str, open_path: str | None) -> str:
    h = hashlib.sha256()
    for f in ["marks.parquet", "events.parquet", "issues.parquet"]:
        st = os.stat(os.path.join(tables_dir, f))
        h.update(f"{f}:{st.st_size}:{st.st_mtime_ns};".encode())
    if open_path:
        st = os.stat(open_path)
        h.update(f"open:{st.st_size}:{st.st_mtime_ns};".encode())
    return h.hexdigest()[:16]


def _open_vis(T: str, od: pd.DataFrame) -> np.ndarray:
    """Issue at which an open-data entry becomes visible (same rule as register.build_register)."""
    iss = pd.read_parquet(os.path.join(T, "issues.parquet"))
    iss = iss[iss.date.notna()].sort_values("date")
    dates, nums = iss.date.values.astype(str), iss.n.values
    vis = od.pub_date.where(od.pub_date.notna(), od.grant_date)
    vis = vis.where(vis.notna() | od.grant_date.isna(), od.grant_date)
    pos = np.searchsorted(dates, vis.fillna("9999-12-31").values.astype(str), side="left")
    vis_n = np.where(vis.isna(), BIG, np.where(pos >= len(nums), BIG, nums[np.minimum(pos, len(nums) - 1)]))
    vis_n = np.where((vis.notna()) & (vis.values.astype(str) < dates[0]), 0, vis_n)
    return vis_n.astype(np.int64)


def _first_issue(T: str) -> tuple[pd.Series, pd.Series]:
    """First issue with a named record, and with a filing date, per process (streamed over marks.parquet)."""
    import pyarrow as pa
    pf = pq.ParquetFile(os.path.join(T, "marks.parquet"))
    a, b = [], []
    for batch in pf.iter_batches(batch_size=1 << 20, columns=["p", "n", "name", "dep"]):
        t = pa.Table.from_batches([batch])
        a.append(t.filter(pc.and_(pc.is_valid(t["name"]), pc.greater(pc.utf8_length(t["name"]), 0))).select(["p", "n"]))
        b.append(t.filter(pc.is_valid(t["dep"])).select(["p", "n"]))
    out = []
    for parts in (a, b):
        g = pa.concat_tables(parts).group_by("p").aggregate([("n", "min")]).to_pandas()
        out.append(g.set_index("p")["n_min"])
    return out[0], out[1]


def build_register_full(T: str, open_path: str | None = None, dead_before: str | None = None,
                        verbose: bool = False) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """R.build_register plus the provenance needed to view it strictly as of any week.

    Added columns:
      dep_n   first issue the filing date is public (RPI record, else the open-data entry; BIG if never)
      src_n   first issue of the record that reg.name comes from. build_register takes the name from the
              first RPI mark record, else the open-data entry, else a citation, but lowers name_n to the
              earliest of the three, so for name_n <= w < src_n the name text is from a later record.
    Returns (reg, cited_hist, alt): alt is indexed by register row (only rows with src_n > name_n) and
    holds the other sources: od_n, od_name (open data) and cit_n, cit_name (citation).
    """
    t0 = time.time()
    reg, cited_hist = R.build_register(T, open_path, dead_before)
    _log("build_register done", verbose)
    nm, dp = _first_issue(T)
    rpi_n = reg.p.map(nm).fillna(BIG).to_numpy(np.int64)
    rpi_dep_n = reg.p.map(dp).fillna(BIG).to_numpy(np.int64)
    del nm, dp
    # citation-derived names, exactly as build_register forms them
    ev = pq.read_table(os.path.join(T, "events.parquet"), columns=["p", "n", "c", "cited", "cited_nm", "sob", "sob_nm"],
                       filters=[("c", "in", ["IPAS024", "IPAS142"])]).to_pandas()
    rows = []
    for c_, col, ncol in (("IPAS024", "cited", "cited_nm"), ("IPAS142", "sob", "sob_nm")):
        for r in ev[ev.c == c_].itertuples():
            ps, ns = getattr(r, col), getattr(r, ncol)
            if ps is not None and len(ps):
                for c, nmv in zip(ps, ns if ns is not None else [""] * len(ps)):
                    if nmv:
                        rows.append((c, r.n, nmv))
    del ev
    cit = pd.DataFrame(rows, columns=["p", "cit_n", "cit_name"]).sort_values("cit_n", kind="stable") \
        .drop_duplicates("p").set_index("p")
    del rows
    cit_n = reg.p.map(cit.cit_n).fillna(BIG).to_numpy(np.int64)
    od_n = np.full(len(reg), BIG, dtype=np.int64)
    od_dep_n = np.full(len(reg), BIG, dtype=np.int64)
    od = None
    if open_path:
        t = pq.read_table(open_path, columns=["p", "name", "dep", "pub_date", "grant_date", "vig_date"])
        t = t.filter(pc.and_(pc.is_valid(t["name"]), pc.greater(pc.utf8_length(t["name"]), 0)))
        if dead_before:
            dead = pc.and_(pc.is_valid(t["vig_date"]), pc.less(t["vig_date"], dead_before))
            t = t.filter(pc.invert(pc.fill_null(dead, False)))
        od = t.select(["p", "name", "dep", "pub_date", "grant_date"]).to_pandas()
        del t
        od["vis_n"] = _open_vis(T, od)
        od = od.drop(columns=["pub_date", "grant_date"]).set_index("p")
        od_n = reg.p.map(od.vis_n).fillna(BIG).to_numpy(np.int64)
        od_dep_n = reg.p.map(od.vis_n.where(od.dep.notna(), BIG)).fillna(BIG).to_numpy(np.int64)
    # the source of reg.name follows build_register's precedence: RPI record, then open data, then citation
    src_n = np.where(rpi_n < BIG, rpi_n, np.where(od_n < BIG, od_n, cit_n))
    risky = np.flatnonzero(src_n > reg.name_n.to_numpy(np.int64))
    rp = reg.p.to_numpy(object)[risky]
    o_ok = (od_n[risky] < BIG) & (src_n[risky] != od_n[risky])
    alt = pd.DataFrame({
        "od_n": np.where(o_ok, od_n[risky], BIG),
        "od_name": od.name.reindex(rp).to_numpy(object) if od is not None else np.full(len(rp), None, object),
        "cit_n": cit_n[risky],
        "cit_name": cit.cit_name.reindex(rp).to_numpy(object)}, index=risky)
    del od, cit
    reg["dep_n"] = np.where(rpi_dep_n < BIG, rpi_dep_n, od_dep_n).astype(np.int32)
    reg["src_n"] = src_n.astype(np.int32)
    _log(f"register with provenance: {len(reg):,} entries, {len(alt):,} whose name text is from a record later "
         f"than their visibility ({time.time()-t0:.0f}s)", verbose)
    return reg, cited_hist, alt


def _slim_open(T: str, open_path: str, dead_before: str | None, out_dir: str) -> str:
    """The open-data register reduced to what build_register reads. build_register's result is unchanged
    (identical digest on the full archive), but its peak memory drops from 10.3 GB to about 8.5 GB, because it
    loads the open register with pandas, every column included and each class list as a numpy object:
      * only the columns build_register uses; its own name filter and dead prune applied first;
      * class lists nulled for processes with an RPI class record (build_register takes open-data classes
        only for processes without one)."""
    import pyarrow as pa
    t = pq.read_table(open_path, columns=["p", "name", "dep", "pub_date", "grant_date", "vig_date", "nice", "nac"])
    t = t.filter(pc.and_(pc.is_valid(t["name"]), pc.greater(pc.utf8_length(t["name"]), 0)))
    if dead_before:
        dead = pc.fill_null(pc.and_(pc.is_valid(t["vig_date"]), pc.less(t["vig_date"], dead_before)), False)
        t = t.filter(pc.invert(dead))
    mk = pq.read_table(os.path.join(T, "marks.parquet"), columns=["p", "nice", "nac"])
    lc = pc.or_(pc.greater(pc.fill_null(pc.list_value_length(mk["nice"]), 0), 0),
                pc.greater(pc.fill_null(pc.list_value_length(mk["nac"]), 0), 0))
    has_cls = pc.unique(mk.filter(lc)["p"])
    del mk, lc
    rpi = pc.is_in(t["p"], value_set=pa.array(has_cls.to_pylist(), type=t.schema.field("p").type))
    for c in ["nice", "nac"]:
        col = t[c].combine_chunks()
        t = t.set_column(t.schema.get_field_index(c), c,
                         pc.if_else(rpi, pa.nulls(len(col), type=col.type), col))
    path = os.path.join(out_dir, f"open_slim_{os.getpid()}.parquet")
    pq.write_table(t, path)
    return path


def load_register(T: str, open_path: str | None, dead_before: str | None, cache_dir: str | None = None,
                  verbose: bool = False) -> list:
    """[reg, cited_hist, alt] from build_register_full, through an optional disk cache keyed by the archive
    files' size and mtime. Returned as a list so _AsOf can consume it and free the full register."""
    key = (os.path.abspath(T), open_path, dead_before, _fingerprint(T, open_path))
    path = None
    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)
        path = os.path.join(cache_dir, f"r1_register_{hashlib.sha256(repr(key).encode()).hexdigest()[:16]}.pkl")
        if os.path.exists(path):
            t0 = time.time()
            with open(path, "rb") as f:
                val = pickle.load(f)
            _log(f"register loaded from cache {path} ({time.time()-t0:.0f}s)", verbose)
            return list(val)
    import tempfile
    tmp = tempfile.mkdtemp(prefix="r1_") if open_path else None
    try:
        slim = _slim_open(T, open_path, dead_before, tmp) if open_path else None
        _log("slim open register written", verbose and bool(open_path))
        val = build_register_full(T, slim, dead_before, verbose)
    finally:
        if tmp:
            for fn in os.listdir(tmp):
                os.remove(os.path.join(tmp, fn))
            os.rmdir(tmp)
    if path:
        with open(path + ".tmp", "wb") as f:
            pickle.dump(val, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(path + ".tmp", path)
    return list(val)


class _AsOf:
    """The register as of week w, with retrieval indexes (replay.feature_stage) and as-of attributes."""

    def __init__(self, data: list, w: int, verbose: bool = False):
        """data = [reg, cited_hist, alt] from load_register; it is emptied here so that the full register
        can be freed as soon as the as-of arrays are extracted."""
        t0 = time.time()
        reg_full, cited_hist, alt = data
        data.clear()
        sel = np.flatnonzero(reg_full.name_n.to_numpy() <= w)
        # canonical order (by process number): build_register's row order depends on records after w, and
        # row order breaks ties in the top-k selections
        sel = sel[np.argsort(reg_full.p.to_numpy(object)[sel], kind="stable")]
        names = reg_full.name.to_numpy(object)[sel].copy()
        comp = reg_full.compact.to_numpy(object)[sel].copy()
        # name text from a source public by w (see build_register_full); an entry with none is dropped
        src_n = reg_full.src_n.to_numpy()[sel]
        fixed = dropped = 0
        for k in np.flatnonzero(src_n > w).tolist():
            j = int(sel[k])
            nm = None
            if j in alt.index:
                r = alt.loc[j]
                if r.od_n <= w and isinstance(r.od_name, str) and r.od_name:
                    nm = r.od_name
                elif r.cit_n <= w and isinstance(r.cit_name, str) and r.cit_name:
                    nm = r.cit_name
            if nm:
                names[k], comp[k] = nm, R.compact(nm)
                fixed += 1
            else:
                comp[k] = ""
                dropped += 1
        ok = np.array([len(c) > 0 for c in comp], dtype=bool)
        sel, names, comp = sel[ok], names[ok], comp[ok]
        self.p = reg_full.p.to_numpy(object)[sel]
        self.name, self.compact = names, comp
        self.name_n = reg_full.name_n.to_numpy(np.int32)[sel]
        self.cls_n = reg_full.cls_n.to_numpy(np.int32)[sel]
        self.dep_n = reg_full.dep_n.to_numpy(np.int32)[sel]
        cls = reg_full.cls.to_numpy(object)[sel]
        dep = reg_full.dep.to_numpy(object)[sel]
        self.cls = _objarr([c if n <= w else () for c, n in zip(cls, self.cls_n)])
        self.classes_masked = int(sum(1 for c, n in zip(cls, self.cls_n) if n > w and len(c)))
        self.dep = _objarr([d if (n <= w and isinstance(d, str)) else None for d, n in zip(dep, self.dep_n)])
        ch = cited_hist[cited_hist.n <= w]
        del reg_full, cited_hist, alt, cls, dep
        gc.collect()
        _log("as-of arrays extracted, full register freed", verbose)
        self.pnum = np.array([int(x) if (isinstance(x, str) and x.isdigit() and len(x) <= 9) else 0 for x in self.p],
                             dtype=np.int64)
        self.pidx = pd.Index(self.p)
        self.n_reg = len(self.p)
        self.w = w
        self.names_fixed, self.names_dropped = fixed, dropped
        self.regmask = np.array([R.class_mask(c) for c in self.cls], dtype=np.int64)
        self.tix = R.ClassTrigramIndex(list(self.name), self.regmask)
        _log("trigram index built", verbose)
        df_tok = Counter()
        tok_index, phon_index, comp_index = defaultdict(lambda: array("i")), defaultdict(lambda: array("i")), \
            defaultdict(lambda: array("i"))
        for j, (nm, cj) in enumerate(zip(self.name, self.compact)):
            tj = set(R.toks(nm))
            for t in tj:
                df_tok[t] += 1
                tok_index[t].append(j)
            for ph in {_phon(t) for t in tj}:
                phon_index[ph].append(j)
            comp_index[cj].append(j)
        cap = 2000
        self.tok_index = {t: v for t, v in tok_index.items() if len(v) <= cap}
        self.phon_index = {t: v for t, v in phon_index.items() if len(v) <= cap}
        self.comp_index = dict(comp_index)
        self.df_tok = df_tok
        del tok_index, phon_index, comp_index
        loc = self.pidx.get_indexer(ch.p)
        ch = pd.DataFrame({"j": loc, "n": ch.n.to_numpy(np.int32)})
        ch = ch[ch.j >= 0].sort_values(["j", "n"])
        jj, nn = ch.j.to_numpy(), ch.n.to_numpy(np.int32)
        bounds = np.flatnonzero(np.diff(jj)) + 1
        self.cite_issues = {int(g[0]): n for g, n in zip(np.split(jj, bounds), np.split(nn, bounds)) if len(g)}
        _log(f"register as of {w}: {self.n_reg:,} entries ({fixed:,} names from an earlier source, {dropped} "
             f"dropped), "
             f"{len(self.tix.vocab):,} trigrams, {len(self.cite_issues):,} cited before ({time.time()-t0:.0f}s)", verbose)

    # -- replay.candidates, on precomputed item class masks
    def candidates(self, names: list[str], imasks: np.ndarray, topk: int) -> dict[int, np.ndarray]:
        tix = self.tix
        Q, qs = tix.query(names)
        best = defaultdict(list)
        for bit, (ids_g, XgT) in tix.parts.items():
            rows = np.arange(len(names)) if bit == "base" else np.flatnonzero(((imasks >> bit) & 1) == 1)
            B = 64
            for s0 in range(0, len(rows), B):
                rr = rows[s0:s0 + B]
                S = (Q[rr] @ XgT).tocsr()
                for k_, i in enumerate(rr):
                    a, b = S.indptr[k_], S.indptr[k_ + 1]
                    if a == b:
                        continue
                    gid = ids_g[S.indices[a:b]]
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
                    gid = gid[np.argpartition(-dice, topk - 1)[:topk]]
                out[i] = gid
        for i, nm in enumerate(names):
            extra = set()
            for t in R.toks(nm):
                extra.update(self.tok_index.get(t, ()))
                extra.update(self.phon_index.get(_phon(t), ()))
            extra.update(self.comp_index.get(R.compact(nm), ()))
            if extra:
                e = np.fromiter(extra, dtype=np.int64)
                e = e[(self.regmask[e] & imasks[i]) != 0]
                out[i] = np.union1d(out.get(i, _EMPTY), e)
        return out

    # -- replay.pair_features, as of issue `a` (classes, citations counted only if public by a)
    def pair_features(self, nm_item: str, cls_item: tuple, ids: np.ndarray, class_prior: dict, a: int) -> np.ndarray:
        ci = R.compact(nm_item)
        ti, pi, gi = (set(x) for x in _keys(nm_item))
        sci = set(cls_item)
        n_reg, df_tok, cite = self.n_reg, self.df_tok, self.cite_issues
        names, comps, clss, cls_n = self.name, self.compact, self.cls, self.cls_n
        F = np.empty((len(ids), len(FEATS)), dtype=np.float32)
        lci = len(ci)
        for r, j in enumerate(ids.tolist()):
            cj = comps[j]
            tj, pj, gj = _keys(names[j])
            inter = ti & tj
            idf = max([np.log(n_reg / (1 + df_tok.get(t, 0))) for t in inter], default=0.0)
            cls_j = clss[j] if cls_n[j] <= a else ()
            if cls_item and cls_j:
                same = float(bool(sci & set(cls_j)))
                prior = max(class_prior.get((x, y), -12.0) for x in cls_item for y in cls_j)
            else:
                same, prior = -1.0, -6.0
            c = cite.get(j)
            lcj = len(cj)
            F[r] = (float(ci == cj),
                    2 * len(gi & gj) / max(1, len(gi) + len(gj)),
                    len(inter) / max(1, len(ti | tj)),
                    idf,
                    len(pi & pj) / max(1, len(pi | pj)),
                    float(lci >= 3 and lcj >= 3 and (ci in cj or cj in ci)),
                    same, prior,
                    np.log1p(np.searchsorted(c, a, side="right") if c is not None else 0),
                    min(lci, lcj) / max(1, max(lci, lcj)),
                    float(len(tj)), float(len(ti)))
        return F


def item_feats(items: pd.DataFrame, X: list, scores: list) -> np.ndarray:
    """replay.item_feats: item-level features for the conflict probability."""
    out = []
    nice_v, ap_v, name_v, proc_v = items.nice.values, items.ap.values, items.name.values, items.proc_pub.values
    for i, (x, s) in enumerate(zip(X, scores)):
        ss = np.sort(s)[::-1] if len(s) else np.zeros(1)
        nice = R._aslist(nice_v[i])
        cls0 = int(nice[0]) if nice and str(nice[0]).isdigit() else 0
        nm = name_v[i] if isinstance(name_v[i], str) else ""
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
            float(ap_v[i] == "Mista"), float(len(R.compact(nm))), float(len(R.toks(nm))),
            float(cls0), float(len(nice)), float(pd.notna(proc_v[i]) and proc_v[i] != ""),
        ])
    return np.array(out, dtype=np.float32).reshape(-1, 19)


# ----------------------------------------------------------------------------------------------
# the forecaster
# ----------------------------------------------------------------------------------------------
_ITEM_COLS = ["p", "pub_n", "name", "nice", "nac", "ap", "proc_pub", "dep", "madri"]


class R1Forecaster:
    """Retrieval plus learned ranker (audit R1), fitted on the public archive as of the sealing week."""
    name = "r1-retrieval-ranker"

    def __init__(self, open_register: str | None = "auto", train_weeks: int = FIT_WEEKS, per_week: int = 250,
                 topk: int = 200, seed: int = 7, train_asof: str = "draw", head: str | int = "auto",
                 max_head: int = 300_000, cache_dir: str | None = None, chunk: int = 2048, verbose: bool = False):
        """open_register: "auto" uses TABLES_DIR/open_register.parquet if present; None disables it.
        train_asof: "draw" featurises a training item decided in d as of a week drawn on [max(pub, d-12), d-1];
        "prev" uses d-1 as the audit did. head: "auto" (head_rule), "all", or a fixed minimum age."""
        self.open_register, self.train_weeks, self.per_week, self.topk = open_register, train_weeks, per_week, topk
        self.seed, self.train_asof, self.head, self.max_head = seed, train_asof, head, max_head
        self.cache_dir, self.chunk, self.verbose = cache_dir, chunk, verbose
        self.week = None
        self.default_p = 230
        self.stats: dict = {}

    # ------------------------------------------------------------------ fit
    def fit(self, tables_dir: str, week: int) -> None:
        t_all = time.time()
        self.week, self.tables_dir = int(week), tables_dir
        w = self.week
        open_path = self.open_register
        if open_path == "auto":
            cand = os.path.join(tables_dir, "open_register.parquet")
            open_path = cand if os.path.exists(cand) else None
        dead_before = None
        if open_path:
            iss = pd.read_parquet(os.path.join(tables_dir, "issues.parquet")).set_index("n").date
            ref = iss.get(w - self.train_weeks)
            if ref is not None and isinstance(ref, str):
                dead_before = (pd.Timestamp(ref) - pd.Timedelta(days=183)).strftime("%Y-%m-%d")
        self.open_path, self.dead_before = open_path, dead_before
        t0 = time.time()
        self.reg = None
        gc.collect()
        data = load_register(tables_dir, open_path, dead_before, self.cache_dir, self.verbose)
        t_reg = time.time() - t0
        t0 = time.time()
        self.reg = _AsOf(data, w, self.verbose)
        t_idx = time.time() - t0

        # ---- items decided in (w - train_weeks, w]: labels, class prior, base rate, head-rule lags
        cols = _ITEM_COLS + ["merit_n", "label_kind", "label", "eligible", "opp_n", "ap"]
        dec = pd.read_parquet(os.path.join(tables_dir, "items.parquet"), columns=list(dict.fromkeys(cols)),
                              filters=[("merit_n", ">", w - max(self.train_weeks, 26)), ("merit_n", "<=", w)])
        dec = dec[dec.p.str.fullmatch(r"\d{9}")].sort_values("p", kind="stable").reset_index(drop=True)
        dec["merit_n"] = dec.merit_n.astype(np.int64)
        self._dec_lag, self._dec_issue = decided_lags(dec, w)
        el = dec[dec.eligible.fillna(False) & (dec.merit_n > w - self.train_weeks)].copy()
        el["y"] = el.label_kind.isin(CONFLICT).astype(int)
        self.default_p = _p_thousandths(el.y.sum(), len(el))
        del dec

        # class-pair prior from every eligible conflict decided in the training window (replay.feature_stage)
        reg = self.reg
        pair, base = Counter(), Counter()
        conf = el[el.label_kind.isin(CONFLICT)]
        for nice, nac, lab in zip(conf.nice.values, conf.nac.values, conf.label.values):
            ci = _item_cls(nice, nac)
            locs = reg.pidx.get_indexer([str(c) for c in lab])
            for j in locs[locs >= 0].tolist():
                for x in ci:
                    base[x] += 1
                    for y in reg.cls[j]:
                        pair[(x, y)] += 1
        self.class_prior = {k: float(np.log(v / base[k[0]])) for k, v in pair.items()}
        reg.pidx = None        # the process-number index is needed only for labels and the prior

        # ---- training sample: per decision issue, then the as-of week of each item
        rng = np.random.default_rng([self.seed, w])
        tr = el[el.name.notna()]
        idx = []
        for _, g in tr.groupby("merit_n", sort=True):
            idx.extend(g.sample(n=min(len(g), self.per_week), random_state=int(rng.integers(1 << 31))).index)
        tr = tr.loc[idx].reset_index(drop=True)
        d = tr.merit_n.to_numpy(np.int64)
        pub = tr.pub_n.astype("float64").to_numpy().astype(np.int64)
        if self.train_asof == "draw":
            lo = np.maximum(pub, d - H_WEEKS)
            asof = lo + (rng.random(len(tr)) * (d - lo)).astype(np.int64)     # uniform on [lo, d-1]
            asof = np.minimum(asof, d - 1)
        else:
            asof = d - 1
        t0 = time.time()
        X, P = self._featurize(tr, asof)
        ys = []
        for i, ids in enumerate(P):
            L = {str(x) for x in tr.label.iat[i]}
            ys.append(np.array([reg.p[j] in L for j in ids], dtype=bool))
        t_feat = time.time() - t0
        _log(f"training features for {len(tr):,} items ({time.time()-t0:.0f}s)", self.verbose)
        t0 = time.time()
        self._fit_models(tr, X, ys)
        t_fit = time.time() - t0
        lab_marks = sum(len([x for x in l if x != "NONE"]) for l in tr.label.values)
        self.stats = {
            "week": w, "open_register": open_path, "dead_before": dead_before, "register_asof": int(reg.n_reg),
            "names_from_earlier_source": int(reg.names_fixed), "names_dropped": int(reg.names_dropped),
            "classes_masked": reg.classes_masked,
            "train_items": int(len(tr)),
            "train_conflict_rate": float(tr.y.mean()) if len(tr) else None,
            "train_candidate_recall": float(sum(int(y.sum()) for y in ys) / max(1, lab_marks)),
            "default_p": int(self.default_p), "class_pairs": len(self.class_prior),
            "seconds": {"register": round(t_reg, 1), "index": round(t_idx, 1), "train_features": round(t_feat, 1),
                        "models": round(t_fit, 1)},
        }
        del X, P, ys

        # ---- queue item attributes as of w (publication record; later merit/archive/opposition unknown)
        # filtered in Arrow first: converting every published item to pandas costs ~3 GB at peak
        tb = pq.read_table(os.path.join(tables_dir, "items.parquet"),
                           columns=_ITEM_COLS + ["merit_n", "arch_n", "opp_n"], filters=[("pub_n", "<=", w)])
        open_by_w = pc.and_(pc.fill_null(pc.greater(tb["merit_n"], w), True),
                            pc.fill_null(pc.greater(tb["arch_n"], w), True))
        it = tb.filter(open_by_w).drop_columns(["merit_n", "arch_n"]).to_pandas()
        del tb, open_by_w
        it = it[it.p.str.fullmatch(r"\d{9}")].drop_duplicates("p")
        it["opposed"] = it.opp_n.astype("float64").fillna(1e9).to_numpy() <= w
        it = it.drop(columns=["opp_n"])
        it.index = it.p.astype(np.int64).to_numpy()
        self.items = it
        self.stats["seconds"]["fit_total"] = round(time.time() - t_all, 1)
        _log(f"fit done: {self.stats}", self.verbose)

    def _fit_models(self, tr: pd.DataFrame, X: list, ys: list) -> None:
        from sklearn.ensemble import HistGradientBoostingClassifier
        seed = self.seed

        def HGBp():
            return HistGradientBoostingClassifier(max_iter=300, learning_rate=0.08, max_leaf_nodes=31,
                                                  l2_regularization=1.0, random_state=seed)

        def HGBi():
            return HistGradientBoostingClassifier(max_iter=250, learning_rate=0.05, max_leaf_nodes=15,
                                                  l2_regularization=1.0, categorical_features=ITEM_CAT,
                                                  random_state=seed)
        rng = np.random.default_rng(seed + 1)
        n = len(tr)
        perm = rng.permutation(n)
        inA = np.zeros(n, bool)
        inA[perm[: n // 2]] = True
        y_item = tr.y.to_numpy()

        def fit_pair(mask):
            ii = [i for i in np.flatnonzero(mask) if len(X[i])]
            Xh = np.vstack([X[i] for i in ii]) if ii else np.zeros((0, len(FEATS)), np.float32)
            yh = np.concatenate([ys[i] for i in ii]) if ii else np.zeros(0, bool)
            if len(yh) == 0 or yh.min() == yh.max():
                return _Const(float(yh.mean()) if len(yh) else 0.0)
            return HGBp().fit(Xh, yh)
        self.pairA, self.pairB = fit_pair(inA), fit_pair(~inA)
        sA, sB = _score_lists(self.pairA, X), _score_lists(self.pairB, X)
        oof = [sB[i] if inA[i] else sA[i] for i in range(n)]
        F = item_feats(tr, X, oof)
        if y_item.min() == y_item.max():
            self.iclf = _Const(float(y_item.mean()))
        else:
            self.iclf = HGBi().fit(F, y_item)

    # ------------------------------------------------------------------ features
    def _featurize(self, df: pd.DataFrame, asof: np.ndarray, sink=None):
        """Candidates and pair features for each row of df (needs p, name, nice, nac, dep), each as of
        issue asof[i]. Returns (X, ids) lists, or streams (chunk_df, X, ids) to sink(...) per chunk."""
        reg = self.reg
        X_all, P_all = [], []
        names_all = df.name.fillna("").astype(str).tolist()
        cls_all = [_item_cls(a, b) for a, b in zip(df.nice.values, df.nac.values)]
        imask_all = np.array([R.class_mask(c) | NATUNK for c in cls_all], dtype=np.int64)
        p_all = df.p.astype(str).tolist()
        dep_all = df.dep.tolist()
        for c0 in range(0, len(df), self.chunk):
            c1 = min(len(df), c0 + self.chunk)
            cands = reg.candidates(names_all[c0:c1], imask_all[c0:c1], self.topk)
            Xc, Pc = [], []
            for i in range(c0, c1):
                a = int(asof[i])
                ids = cands.get(i - c0, _EMPTY)
                if len(ids):
                    ids = ids[(reg.name_n[ids] <= a) & (reg.p[ids] != p_all[i])]
                    di = dep_all[i]
                    if isinstance(di, str) and len(ids):
                        dj = reg.dep[ids]
                        dn = reg.dep_n[ids]
                        ok = np.array([(x is None) or (n > a) or (x < di) for x, n in zip(dj, dn)], dtype=bool)
                        ids = ids[ok]
                if len(ids) == 0:
                    Xc.append(np.zeros((0, len(FEATS)), dtype=np.float32))
                    Pc.append(_EMPTY)
                    continue
                F = reg.pair_features(names_all[i], cls_all[i], ids, self.class_prior, a)
                if len(ids) > self.topk:
                    cheap = F[:, 1] + F[:, 2] + F[:, 4] + 0.2 * F[:, 7]
                    keep = np.argpartition(-cheap, self.topk - 1)[:self.topk]
                    ids, F = ids[keep], F[keep]
                Xc.append(F)
                Pc.append(ids)
            if sink is not None:
                sink(df.iloc[c0:c1], Xc, Pc)
            else:
                X_all.extend(Xc)
                P_all.extend(Pc)
        return X_all, P_all

    # ------------------------------------------------------------------ forecast
    def head_mask(self, sub: pd.DataFrame) -> tuple[np.ndarray, dict]:
        return head_select(self.week, sub.pub_n.astype("float64").to_numpy(), sub.opposed.to_numpy(),
                           self._dec_lag, self._dec_issue, self.head, self.max_head)

    def forecast(self, queue: np.ndarray) -> tuple[int, dict[int, Leaf]]:
        if self.week is None:
            raise RuntimeError("fit() first")
        t0 = time.time()
        q = np.asarray(queue, dtype=np.int64)
        sub = self.items.loc[self.items.index.intersection(pd.Index(q))].sort_index()
        hm, info = self.head_mask(sub)
        head = sub[hm]
        out: dict[int, Leaf] = {}
        reg = self.reg
        done = [0]

        def sink(chunk_df, Xc, Pc):
            sA, sB = _score_lists(self.pairA, Xc), _score_lists(self.pairB, Xc)
            s = [(x + y) / 2 for x, y in zip(sA, sB)]
            pr = _predict(self.iclf, item_feats(chunk_df, Xc, s))
            for pid, ids, si, pi in zip(chunk_df.index.tolist(), Pc, s, pr.tolist()):
                ranked = []
                if len(ids):
                    for e in reg.pnum[ids[np.argsort(-si, kind="stable")]].tolist():
                        if 0 < e <= MAX_PROCESS and e != pid and e not in ranked:
                            ranked.append(e)
                            if len(ranked) == MAX_RANK:
                                break
                out[pid] = Leaf(pid, int(min(P_SCALE, max(0, round(P_SCALE * pi)))), tuple(ranked))
            done[0] += len(chunk_df)
            if self.verbose and (done[0] // self.chunk) % 10 == 0:
                _log(f"forecast {done[0]:,}/{len(head):,} head items ({time.time()-t0:.0f}s)", True)
        self._featurize(head, np.full(len(head), self.week, dtype=np.int64), sink=sink)
        info.update({"queue": int(len(q)), "with_attributes": int(len(sub)), "overrides": len(out),
                     "seconds": round(time.time() - t0, 1)})
        self.stats["forecast"] = info
        _log(f"forecast done: {info}", self.verbose)
        return int(self.default_p), out


class _Const:
    """Stand-in model when a training fold has a single class (tiny archives only)."""

    def __init__(self, p: float):
        self.p = p

    def predict_proba(self, X):
        n = len(X)
        return np.column_stack([np.full(n, 1 - self.p), np.full(n, self.p)])


def _predict(m, X: np.ndarray) -> np.ndarray:
    if len(X) == 0:
        return np.zeros(0)
    return m.predict_proba(X)[:, 1]


def _score_lists(m, Xs: list) -> list:
    """predict_proba over a list of per-item matrices in one call."""
    lens = [len(x) for x in Xs]
    if sum(lens) == 0:
        return [np.zeros(0) for _ in Xs]
    s = _predict(m, np.vstack([x for x in Xs if len(x)]))
    out, k = [], 0
    for n in lens:
        out.append(s[k:k + n])
        k += n
    return out
