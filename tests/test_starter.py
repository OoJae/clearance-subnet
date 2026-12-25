"""The starter pack: same queue, same earlier marks for the simple miners, safe weekly swaps, custom forecasters."""
import importlib.util
import json
import os

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from clearance import archive, starter
from clearance.miner import register as R
from clearance.miner.forecast import R0Forecaster
from clearance.miner.run import build_table, in_child, make_forecaster
from clearance.rpi.queue import QueueIndex, load_items


LISTS = {c: pa.list_(pa.string()) for c in ("nice", "nac", "label", "cited", "cited_nm", "sob", "sob_nm")}


def save(df: pd.DataFrame, path) -> None:
    """Typed columns even when every value is missing, as the real tables have."""
    auto = pa.Schema.from_pandas(df, preserve_index=False)
    text = {"arch_n": pa.int32(), "opp_n": pa.int32()}
    schema = pa.schema([(f.name, LISTS.get(f.name) or (text.get(f.name, pa.string()) if f.type == pa.null() else f.type)) for f in auto])
    df.to_parquet(path, index=False, schema=schema)


@pytest.fixture
def full(tmp_path):
    t = tmp_path / "full" / "tables"
    t.mkdir(parents=True)
    rng = np.random.default_rng(3)
    names = ["SOL", "Sol", "LUA", "MAR AZUL", "ETTA", "CASA", None]
    ids = [f"{900000000 + i * 3:09d}" for i in range(300)]
    save(pd.DataFrame([{"p": p, "pub_n": int(rng.integers(150, 200)), "merit_n": int(rng.integers(170, 201)) if rng.random() < .5 else None,
                   "arch_n": None, "opp_n": None, "madri": None, "ap": "Nominativa", "name": names[i % 6], "nice": [str(1 + i % 3)], "nac": None,
                   "label_kind": ["xix", "def"][i % 2], "label": [ids[0]], "eligible": True, "tit": "FULANO"} for i, p in enumerate(ids)])
         .astype({c: "Int32" for c in ("pub_n", "merit_n", "arch_n", "opp_n")}), t / "items.parquet")
    marks = []       # several rows per process, in no order: a name or a class may come later, or twice in one issue
    for i, p in enumerate(ids):
        for k in range(int(rng.integers(1, 5))):
            marks.append({"p": p, "n": int(rng.integers(100, 200)), "name": names[int(rng.integers(0, 7))], "nice": [None, [str(1 + (i + k) % 3)]][k % 2],
                          "nac": None, "dep": [None, "2020-01-01", "2021-01-01"][int(rng.integers(0, 3))], "tit": "FULANO"})
    rng.shuffle(marks)
    save(pd.DataFrame(marks).astype({"n": "int32"}), t / "marks.parquet")
    save(pd.DataFrame([{"p": ids[5], "n": 180, "c": "IPAS024", "cited": ["800000001"], "cited_nm": ["ANTIGA"], "sob": None, "sob_nm": None},
                  {"p": ids[6], "n": 181, "c": "IPAS142", "cited": None, "cited_nm": None, "sob": ["800000002"], "sob_nm": ["VELHA"]},
                  {"p": ids[7], "n": 181, "c": "IPAS158", "cited": None, "cited_nm": None, "sob": None, "sob_nm": None}]), t / "events.parquet")
    pd.DataFrame({"n": range(100, 201), "date": ["2026-01-06"] * 101}).to_parquet(t / "issues.parquet", index=False)
    return tmp_path


def test_pack_gives_the_same_register_and_forecast(full):
    m = starter.build(str(full / "full"), str(full / "pack"), weeks=20)
    a, ha = R.build_register(str(full / "full" / "tables"))
    b, hb = R.build_register(str(full / "pack"))
    key = lambda d: d.sort_values("p").reset_index(drop=True).astype(str)
    pd.testing.assert_frame_equal(key(a), key(b))
    assert len(ha) == len(hb) and m["queue"]["n"] == len(QueueIndex(load_items(str(full / "pack"), ["p", "pub_n", "merit_n", "arch_n", "madri", "ap"])).queue(200))
    out = []
    for t in (full / "full" / "tables", full / "pack"):
        f = R0Forecaster()
        f.fit(str(t), 200)
        q = QueueIndex(load_items(str(t), ["p", "pub_n", "merit_n", "arch_n", "madri", "ap"])).queue(200)
        out.append(f.forecast(q))
    assert out[0] == out[1] and out[0][1]
    for f in starter.FILES:
        assert "FULANO" not in pd.read_parquet(full / "pack" / f).to_string()


def test_fetch_swaps_in_only_a_whole_newer_pack(full):
    starter.build(str(full / "full"), str(full / "pack"), weeks=20)
    url, d = (full / "pack").as_uri(), str(full / "mine")
    assert starter.fetch(url, d) == [200] and starter.fetch(url, d) == []
    assert archive.issue_dates(d).index.max() == 200 and archive.pending(d) == []
    before = {f: starter.sha256(os.path.join(d, "tables", f)) for f in starter.FILES}
    p = full / "pack" / "pack.json"
    meta = json.loads(p.read_text())
    meta["last_issue"] = 201
    meta["files"]["events.parquet"]["sha256"] = "00" * 32
    p.write_text(json.dumps(meta))
    with pytest.raises(RuntimeError, match="does not match"):
        starter.fetch(url, d)
    assert before == {f: starter.sha256(os.path.join(d, "tables", f)) for f in starter.FILES} and archive.pending(d) == []


def test_fetch_resumes_after_an_interruption(full, monkeypatch):
    starter.build(str(full / "full"), str(full / "pack"), weeks=20)
    url, d, real, asked = (full / "pack").as_uri(), str(full / "mine"), archive.http_fetch, []

    def flaky(u, *a, **k):
        asked.append(u.rsplit("/", 1)[1])
        return ("unreachable", None) if asked.count("events.parquet") == 1 and asked[-1] == "events.parquet" else real(u, *a, **k)
    monkeypatch.setattr(archive, "http_fetch", flaky)
    with pytest.raises(RuntimeError, match="unreachable"):
        starter.fetch(url, d)
    assert not os.path.exists(os.path.join(d, "tables", "items.parquet")) and archive.pending(d) == []
    assert starter.fetch(url, d) == [200]
    assert asked.count("items.parquet") == asked.count("marks.parquet") == 1 and asked.count("events.parquet") == 2
    assert sorted(os.listdir(os.path.join(d, "tables"))) == sorted(starter.FILES)


def test_custom_forecaster_by_path(full):
    f = make_forecaster(os.path.join(os.path.dirname(__file__), "..", "examples", "my_forecaster.py") + ":MyForecaster")
    t = str(full / "full" / "tables")
    q = QueueIndex(load_items(t, ["p", "pub_n", "merit_n", "arch_n", "madri", "ap"])).queue(200)
    f.fit(t, 200)
    default_p, out = f.forecast(q)
    assert set(out) == set(q.tolist()) and all(0 <= v.p_conflict <= 1000 for v in out.values()) and 0 < default_p < 1000
    with pytest.raises(SystemExit, match="unknown forecaster 'nothing'"):
        in_child(make_forecaster, "nothing")            # the process that fits must report it, not hang


@pytest.fixture
def backtest(full, monkeypatch):
    """scripts/backtest_forecaster.py on a starter pack, in this process."""
    starter.build(str(full / "full"), str(full / "pack"), weeks=20)
    spec = importlib.util.spec_from_file_location("backtest", os.path.join(os.path.dirname(__file__), "..", "scripts", "backtest_forecaster.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "in_child", lambda fn, *a: fn(*a))

    def run(*flags, week="188"):
        monkeypatch.setattr("sys.argv", ["backtest", "--tables", str(full / "pack"), "--week", week, *flags])
        mod.main()
    return run


def test_backtest_default_runs_on_a_pack_and_r1_says_what_it_needs(full, backtest, capsys):
    backtest("--out", str(full / "scores"))
    out = capsys.readouterr().out
    assert [json.loads(x)["forecaster"] for x in out.splitlines() if x.startswith("{")] == ["base", "r0"]
    head, *rows = [x.split() for x in out.split("e_mean by issue of the decision:")[1].strip().splitlines()]
    r0 = pd.read_parquet(full / "scores" / "scores_188_r0.parquet").groupby("merit_n").e.agg(["size", "mean"])
    assert head == ["n", "base", "r0"] and rows[0] == ["issue"]
    assert [(int(r[0]), int(r[1])) for r in rows[1:]] == list(r0["size"].items())
    assert np.allclose([float(r[3]) for r in rows[1:]], r0["mean"], atol=1e-4)
    with pytest.raises(SystemExit, match="r1 does not run on a starter pack: .*needs the full gazette archive"):
        backtest("--forecasters", "base,r1")
    backtest(week="200")
    assert "these tables hold no decision after week 200: choose an earlier week" in capsys.readouterr().out


FORECASTS = '''
import numpy as np
from clearance.protocol.leaf import Leaf
class Two:
    """Only the two methods of the guide, and numpy's numbers."""
    default, key, leaf = np.int64(235), np.int64, lambda s, p: Leaf(np.int64(p), np.int64(300), (np.int64(1), 2))
    def fit(self, tables, week): pass
    def forecast(self, queue): return self.default, {self.key(p): self.leaf(p) for p in queue.tolist()}
class TextKeys(Two): key = str
class Decimals(Two): leaf = lambda s, p: Leaf(p, 300.0)
class TextMarks(Two): leaf = lambda s, p: Leaf(p, 300, ("800000001",))
class Twelve(Two): leaf = lambda s, p: Leaf(p, 300, tuple(range(1, 13)))
class Twice(Two): leaf = lambda s, p: Leaf(p, 300, (1, 2, 1))
class High(Two): default = 2300
class Low(Two): default = 0.235
'''


@pytest.mark.parametrize("name, reason", [
    ("Two", ""), ("TextKeys", "under process numbers such as 900123456, not under text such as '9000"),
    ("Decimals", r"the forecast for 9000\d+ cannot be sealed: .* must be whole numbers: Leaf\(process=9000\d+, p_conflict=300.0"),
    ("TextMarks", r"the forecast for 9000\d+ cannot be sealed: .* must be whole numbers: .*'800000001'"),
    ("Twelve", r"the forecast for 9000\d+ cannot be sealed: more than 10 earlier marks"),
    ("Twice", r"the forecast for 9000\d+ cannot be sealed: duplicate earlier marks"),
    ("High", "the default probability must be a whole number from 0 to 1000, not 2300"),
    ("Low", "the default probability must be a whole number from 0 to 1000, not 0.235")])
def test_the_backtest_refuses_what_the_miner_cannot_seal(full, backtest, name, reason):
    (full / "f.py").write_text(FORECASTS)
    f = f"{full}/f.py:{name}"
    seal = lambda: build_table(str(full / "full"), f, 188, None, "https://m", "hk")
    if reason:
        for go in (lambda: backtest("--forecasters", f), seal):
            with pytest.raises(ValueError, match=reason):
                go()
    else:
        backtest("--forecasters", f)
        c, facts = seal()
        assert facts["forecaster"] == "Two" and facts["default_p"] == 235 and c.n == facts["overrides"] > 0
