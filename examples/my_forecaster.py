"""A forecaster to copy and improve. It keeps R0's exact name matches and learns one more thing: some goods
classes are refused far more often than others. docs/MINER.md goes through every step; in short:

    cp examples/my_forecaster.py mydata/my_forecaster.py
    .venv/bin/python scripts/backtest_forecaster.py --tables mydata/tables --week 2908 --forecasters r0,mydata/my_forecaster.py:MyForecaster
    .venv/bin/python -m clearance.miner.run --forecaster mydata/my_forecaster.py:MyForecaster ...

A forecaster has two methods. fit(tables_dir, week) may read anything that was public in gazette issue `week` or
earlier: the tables hold later issues too, so filter by issue number or your backtest will lie to you.
forecast(queue) returns a default probability in thousandths and a Leaf for every application you know more about.
"""
import numpy as np
import pandas as pd

from clearance.miner import register as R
from clearance.miner.forecast import R0Forecaster, _recent_decided
from clearance.protocol.leaf import Leaf

SHRINK = 200      # a class needs a few hundred decisions before its own rate counts for much


def first_class(nice) -> str:
    return str(nice[0]) if nice is not None and len(nice) else ""


class MyForecaster(R0Forecaster):
    name = "my-forecaster"

    def fit(self, tables_dir: str, week: int) -> None:
        super().fit(tables_dir, week)                       # the register of earlier marks, and R0's two rates
        d = _recent_decided(tables_dir, week)               # the last year's decisions, none later than `week`
        d["match"] = [bool(self._matches(r.p, r.name, R.item_classes(r), int(r.merit_n) - 1)) for r in d.itertuples()]
        d["cls"] = [first_class(x) for x in d.nice]
        g = d.groupby(["cls", "match"]).y.agg(["sum", "size"])
        prior = np.where(g.index.get_level_values("match"), self.p_match, self.p_none) / 1000
        self.rate = (1000 * (g["sum"] + SHRINK * prior) / (g["size"] + SHRINK)).round().astype(int).to_dict()

    def forecast(self, queue: np.ndarray) -> tuple[int, dict[int, Leaf]]:
        default_p, out = super().forecast(queue)            # R0's ranked marks for exact matches
        items = self.items.loc[self.items.index.intersection(pd.Index([f"{p:09d}" for p in queue.tolist()]))]
        for p, nice in zip(items.index, items.nice):
            pid = int(p)
            earlier = out[pid].earlier if pid in out else ()
            fallback = self.p_match if earlier else default_p
            out[pid] = Leaf(pid, self.rate.get((first_class(nice), bool(earlier)), fallback), earlier)
        return default_p, out
