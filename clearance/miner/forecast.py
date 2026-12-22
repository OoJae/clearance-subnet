"""Forecasters: turn the public archive as of week w into the leaves of the table sealed for week w.

A forecaster is fitted on what was public when the table is built (gazette issues <= w) and then
fills every position of the canonical queue Q_w:

    f = R0Forecaster(); f.fit(tables_dir, week)
    default_p, overrides = f.forecast(queue)        # Table.build_fast(week, queue, default_p, overrides)

`default_p` is the conflict probability (thousandths) given to every queue item without an override;
`overrides` maps a process number to its full Leaf (probability plus up to 10 ranked earlier marks).

Shipped here:
  BaseRateForecaster  every item gets the recent conflict base rate, no ranked marks
  R0Forecaster        the audit's R0: exact match of the compact name against earlier marks that share
                      a class, oldest first; p from the observed conflict rate with and without a match
The audit's R1 (retrieval plus learned ranker) lives in clearance.miner.forecast_r1 once ported.
"""
from __future__ import annotations

import os
from collections import defaultdict
from typing import Protocol

import numpy as np
import pandas as pd

from ..protocol.leaf import MAX_RANK, P_SCALE, Leaf
from . import register as R

FIT_WEEKS = 52
CONFLICT = ("xix", "sob")


class Forecaster(Protocol):
    name: str

    def fit(self, tables_dir: str, week: int) -> None: ...

    def forecast(self, queue: np.ndarray) -> tuple[int, dict[int, Leaf]]: ...


def _p_thousandths(y_sum: float, n: float, prior: float = 0.23, k: float = 20.0) -> int:
    """Smoothed rate in thousandths: (y + k*prior) / (n + k)."""
    return int(round(P_SCALE * (y_sum + k * prior) / (n + k)))


def _recent_decided(tables_dir: str, week: int, weeks: int = FIT_WEEKS) -> pd.DataFrame:
    it = pd.read_parquet(os.path.join(tables_dir, "items.parquet"),
                         columns=["p", "name", "nice", "nac", "merit_n", "label_kind", "eligible"],
                         filters=[("merit_n", ">", week - weeks), ("merit_n", "<=", week)])
    it = it[it.eligible.fillna(False) & it.p.str.fullmatch(r"\d{9}")].copy()
    it["y"] = it.label_kind.isin(CONFLICT).astype(int)
    return it


class BaseRateForecaster:
    name = "base-rate"

    def __init__(self):
        self.p = 230

    def fit(self, tables_dir: str, week: int) -> None:
        d = _recent_decided(tables_dir, week)
        self.p = _p_thousandths(d.y.sum(), len(d))

    def forecast(self, queue: np.ndarray) -> tuple[int, dict[int, Leaf]]:
        return self.p, {}


class NoConflictForecaster:
    """Always "no conflict": zero probability and no earlier marks. Right on the 77% of applications that are
    not refused for an earlier mark, and useless. Run live as a lazy attacker (clearance.attacks)."""
    name = "always-no-conflict"

    def fit(self, tables_dir: str, week: int) -> None:
        pass

    def forecast(self, queue: np.ndarray) -> tuple[int, dict[int, Leaf]]:
        return 0, {}


class R0Forecaster:
    """Exact compact-name match within a shared class (audit/replay.py r0_list, as of the sealing week)."""
    name = "r0-exact-match"

    _reg_cache: dict[tuple, pd.DataFrame] = {}     # one register, for backtests over many weeks

    def __init__(self):
        self.week = None
        self.p_match, self.p_none = 600, 200

    def _register(self, tables_dir: str) -> pd.DataFrame:
        # keyed by the files' state: each new gazette issue rewrites them and must give a new register
        key = (tables_dir,)
        for f in ("marks.parquet", "events.parquet"):
            st = os.stat(os.path.join(tables_dir, f))
            key += (st.st_size, st.st_mtime_ns)
        reg = self._reg_cache.get(key)
        if reg is None:
            reg, _ = R.build_register(tables_dir)
            reg = reg[["p", "name_n", "cls_n", "cls", "compact"]]
            self._reg_cache.clear()
            self._reg_cache[key] = reg
        return reg

    def fit(self, tables_dir: str, week: int) -> None:
        self.week, self.tables_dir = week, tables_dir
        reg = self._register(tables_dir)
        self.reg = reg[reg.name_n <= week].reset_index(drop=True)
        idx = defaultdict(list)
        for j, c in enumerate(self.reg.compact.values):
            idx[c].append(j)
        self.comp_index = idx
        self.r_p = self.reg.p.values
        self.r_name_n = self.reg.name_n.values
        self.r_cls_n = self.reg.cls_n.values
        self.r_cls = self.reg.cls.values
        # conflict rate with and without an exact match, each item judged as of its own decision issue
        d = _recent_decided(tables_dir, week)
        has = np.array([bool(self._matches(r.p, r.name, R.item_classes(r), int(r.merit_n) - 1))
                        for r in d.itertuples()], dtype=bool)
        y = d.y.to_numpy()
        prior = float(y.mean()) if len(y) else 0.23
        self.p_match = _p_thousandths(y[has].sum(), has.sum(), prior)
        self.p_none = _p_thousandths(y[~has].sum(), (~has).sum(), prior)
        self.fit_stats = {"items": int(len(d)), "with_match": int(has.sum()), "p_match": self.p_match,
                          "p_none": self.p_none, "register_asof": int(len(self.reg))}
        # queue item attributes as of the week
        it = pd.read_parquet(os.path.join(tables_dir, "items.parquet"), columns=["p", "name", "nice", "nac", "pub_n"],
                             filters=[("pub_n", "<=", week)])
        it = it[it.p.str.fullmatch(r"\d{9}") & it.name.notna()]
        self.items = it.drop_duplicates("p").set_index("p")

    def _matches(self, p: str, name: str, cls_item, asof: int) -> list[int]:
        ci = set(cls_item)
        if not name or not ci:
            return []
        ids = [j for j in self.comp_index.get(R.compact(name), ())
               if self.r_name_n[j] <= asof and self.r_p[j] != p and self.r_cls_n[j] <= asof
               and ci & set(self.r_cls[j])]
        ids.sort(key=lambda j: self.r_name_n[j])
        return [int(self.r_p[j]) for j in ids]

    def forecast(self, queue: np.ndarray) -> tuple[int, dict[int, Leaf]]:
        out: dict[int, Leaf] = {}
        keys = pd.Index([f"{pid:09d}" for pid in np.asarray(queue).tolist()])
        sub = self.items.loc[self.items.index.intersection(keys)]
        for key, name, nice, nac in zip(sub.index, sub["name"].values, sub["nice"].values, sub["nac"].values):
            pid = int(key)
            m = self._matches(key, name, tuple(R._aslist(nice) + ["N" + x for x in R._aslist(nac)]), self.week)
            m = [e for e in dict.fromkeys(m) if 0 < e <= 999_999_999 and e != pid][:MAX_RANK]
            if m:
                out[pid] = Leaf(pid, self.p_match, tuple(m))
        return self.p_none, out
