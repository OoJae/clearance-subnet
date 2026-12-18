"""The canonical weekly queue Q_w and the scored items of a decision issue, from items.parquet
(built by clearance.rpi.tables and clearance.rpi.items from the hash-pinned gazette archive).

Q_w: ascending process numbers of every national (non-Madrid) word or mixed mark application that, as of
gazette issue w, has been published for opposition (IPAS009) and has neither a first merit decision nor a
terminal act (archiving, withdrawal). There is no age cap: the audit measured 99.97% coverage of later
decisions this way (research/audit/AUDIT.md).

Every validator derives Q_w from the same public archive with the same pinned code, and miners must
commit |Q_w| and the queue hash with their root. A table built on any other queue is invalid.
"""
from __future__ import annotations

import hashlib
import os

import numpy as np
import pandas as pd

QUEUE_TAG = b"CLRQ1"
ITEM_COLS = ["p", "pub_n", "merit_n", "arch_n", "madri", "ap", "label_kind", "label", "eligible",
             "proc_dec", "tit_dec", "nice", "name"]


def load_items(tables_dir: str, columns: list[str] | None = None) -> pd.DataFrame:
    it = pd.read_parquet(os.path.join(tables_dir, "items.parquet"), columns=columns or ITEM_COLS)
    it = it[it.p.str.fullmatch(r"\d{9}")].copy()
    it["pid"] = it.p.astype(np.int64)
    return it


class QueueIndex:
    """Fast Q_w for any week from one pass over the items table."""

    def __init__(self, items: pd.DataFrame):
        ok = items.madri.isna() & items.ap.isin(["Nominativa", "Mista"]) & items.pub_n.notna()
        df = items.loc[ok, ["pid", "pub_n", "merit_n", "arch_n"]]
        self.pid = df.pid.to_numpy(np.int64)
        self.pub = df.pub_n.to_numpy(np.int64)
        big = np.int64(10**6)
        m = df.merit_n.astype("float64").fillna(1e6).to_numpy().astype(np.int64)
        a = df.arch_n.astype("float64").fillna(1e6).to_numpy().astype(np.int64)
        self.end = np.minimum(np.minimum(m, a), big)   # first issue at which the item leaves the queue
        order = np.argsort(self.pid, kind="stable")
        self.pid, self.pub, self.end = self.pid[order], self.pub[order], self.end[order]
        self._cache: dict[int, np.ndarray] = {}

    def queue(self, w: int) -> np.ndarray:
        q = self._cache.get(w)
        if q is None:
            q = self.pid[(self.pub <= w) & (self.end > w)]
            if len(self._cache) > 40:
                self._cache.pop(next(iter(self._cache)))
            self._cache[w] = q
        return q

    def position(self, w: int, pid: int) -> int | None:
        q = self.queue(w)
        i = int(np.searchsorted(q, pid))
        return i if i < len(q) and q[i] == pid else None


def queue_hash(q: np.ndarray) -> bytes:
    return hashlib.sha256(QUEUE_TAG + np.asarray(q, dtype=">u4").tobytes()).digest()


def scored_items(items: pd.DataFrame, issue: int) -> pd.DataFrame:
    """Eligible items whose first merit decision is in `issue`, with outcome y, the cited set and the
    removal-group keys used by the crown test."""
    d = items[(items.merit_n == issue) & items.eligible.fillna(False)].copy()
    d["y"] = d.label_kind.isin(["xix", "sob"]).astype(int)
    d["cited"] = [frozenset(int(x) for x in (lab if lab is not None else []) if str(x).isdigit()) for lab in d.label]
    d["agent"] = d.proc_dec.fillna("").astype(str)
    d["applicant"] = d.tit_dec.fillna("").astype(str)
    d["nice1"] = [(list(n)[0] if n is not None and len(n) else "") for n in d.nice]
    return d.sort_values("pid").reset_index(drop=True)
