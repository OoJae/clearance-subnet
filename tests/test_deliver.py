"""The list a customer gets: what it holds, and that a changed one is caught."""
import copy
import json

import numpy as np
import pandas as pd
import pytest

from clearance import deliver
from clearance.chain import LEGACY_SEALS, TableCommitment
from clearance.miner.table import Table
from clearance.protocol.leaf import Leaf
from clearance.protocol.merkle import bind_root

HK, OTHER = "5DDNVKYKCDHczfwMGi9b3ChXPcxe3ub3H6R5Nxr9VtQwBs6r", "5DnnzjstBnfBDfKXS1sgohsyqWyRM5KqHbCVY7cKx25FGEsc"
QUEUE = np.arange(930_000_001, 930_000_012, dtype=np.int64)
TABLE = Table.build_fast(2921, QUEUE, 237, {930_000_003: Leaf(930_000_003, 512, (900_000_001, 900_000_002)), 930_000_007: Leaf(930_000_007, 80, (900_000_003,))})


class FakeChain:
    def __init__(self, seal, later=None):
        self.seal, self.later = seal, later

    def read_table_commitment(self, hotkey, week, block=None):
        s = self.seal if block is None or self.later is None else self.later
        return s if s is not None and hotkey == HK and s.week == week else None

    def block_timestamp(self, block):
        return 1_798_000_000


def seal(root=None, **kw):
    return TableCommitment(**{"week": 2921, "root": root or bind_root(TABLE.root, HK), "n": len(QUEUE), "queue_hash": bytes(32), "mirror": "https://m", "block": 9, "bound": True, **kw})


def oks(res):
    return {r["check"]: r["ok"] for r in res}


def test_numbers_come_from_any_text():
    assert deliver.numbers("a 930000003; 930.000.007\n930000003, 12345678 1234567890 000000000") == [930_000_003, 930_000_007]


def test_a_list_holds_what_was_sealed_and_a_changed_one_is_caught():
    d = json.loads(json.dumps(deliver.make_list(TABLE, HK, [930_000_003, 930_000_007, 930_000_011, 940_000_000], seal(), 1_798_000_000, network="test", netuid=756)))
    assert [r["p"] for r in d["rows"]] == ["930000003", "930000007", "930000011"] and d["not_in_table"] == ["940000000"] and d["block"] == 9
    good = {"format": True, "seal_belongs_to_miner": True, "proofs": True}
    assert oks(deliver.check_list(d)) == good and oks(deliver.check_list(d, FakeChain(seal()))) == {**good, "sealed_on_chain": True}

    bad = copy.deepcopy(d)
    bad["rows"][0]["leaf"] = Leaf(930_000_003, 100, (900_000_001, 900_000_002)).to_bytes().hex()             # a lower risk than the sealed one
    assert deliver.check_list(bad)[-1] == {"check": "proofs", "ok": False, "rows": 3, "wrong": ["930000003"]}
    bad = copy.deepcopy(d)
    bad["rows"][0]["p"] = "930000004"                                                                       # the forecast of another application
    assert not oks(deliver.check_list(bad))["proofs"]
    assert not oks(deliver.check_list({**d, "hotkey": OTHER}))["proofs"]                                    # another miner's table
    assert not oks(deliver.check_list(d, FakeChain(seal(bytes(32)))))["sealed_on_chain"]                    # not the table that was sealed
    assert not oks(deliver.check_list(d, FakeChain(None)))["sealed_on_chain"]
    assert oks(deliver.check_list(d, FakeChain(None, later=seal())))["sealed_on_chain"]                     # read at its block, 16 weeks later


def test_a_table_that_was_not_sealed_is_never_handed_over():
    for s in (seal(bytes(32)), seal(n=5), seal(week=2920)):
        with pytest.raises(ValueError, match="not the one"):
            deliver.make_list(TABLE, HK, [930_000_003], s)


def test_a_bare_seal_counts_only_for_the_miner_that_made_it(monkeypatch):
    d = deliver.make_list(TABLE, HK, [930_000_003], seal(TABLE.root, bound=False))
    assert oks(deliver.check_list(d)) == {"format": True, "seal_belongs_to_miner": False, "proofs": True}
    monkeypatch.setitem(LEGACY_SEALS, (2921, TABLE.root), HK)
    assert oks(deliver.check_list(d))["seal_belongs_to_miner"] and not oks(deliver.check_list({**d, "hotkey": OTHER}))["seal_belongs_to_miner"]


def test_odd_files_are_refused_without_an_error():
    d = deliver.make_list(TABLE, HK, [930_000_003])
    row = d["rows"][0]
    for odd in ([], None, 5, {}, {**d, "format": "x"}, {**d, "n": "11"}, {**d, "root": "zz"}, {**d, "root": "00"}, {**d, "rows": 3}, {**d, "bound": 1}, {**d, "rows": [row, row]},
                {**d, "rows": [{**row, "i": "2"}]}, {**d, "rows": [{**row, "path": ["00"]}]}, {**d, "rows": [{**row, "path": 7}]}, {**d, "rows": [{"p": "930000003"}]}):
        assert deliver.check_list(odd) == [{"check": "format", "ok": False}], odd
    for odd in ({**row, "leaf": ""}, {**row, "leaf": "00" * 10}, {**row, "i": -1}, {**row, "i": 99}, {**row, "path": []}, {**row, "p": 930_000_003}, {**row, "p": "x" * 99}):
        assert not oks(deliver.check_list({**d, "rows": [odd]}))["proofs"], odd


def test_names_status_own_marks_and_later_decisions(tmp_path):
    t = tmp_path / "tables"
    t.mkdir()
    row = lambda p, name, tit: {"p": p, "n": 2800, "name": name, "nice": ["35"], "tit": tit}      # noqa: E731
    pd.DataFrame([row("930000003", "AÇAÍ BOM", "Açaí Bom Ltda"), row("900000001", "ACAI BOM", "ACAI BOM LTDA - ME [BR]"), row("900000002", "AÇAÍ BOM DEMAIS", "Outra S.A."),
                  row("900000009", "BOM AÇAÍ", "Mais Uma")]).to_parquet(t / "marks.parquet")
    pd.DataFrame([{"p": "900000001", "name": "ACAI BOM", "nice": ["35"], "sit_desc": "Registro de marca em vigor"}]).to_parquet(t / "open_register.parquet")
    pd.DataFrame({"p": ["930000003", "930000007"], "merit_n": [2922.0, None], "label_kind": ["xix", None], "label": [["900000009", "x"], None]}).to_parquet(t / "items.parquet")
    d = deliver.make_list(TABLE, HK, [930_000_003, 930_000_007], data=str(tmp_path))
    first, second = d["rows"]
    assert first["own"] == ["900000001"] and first["decided"] == {"issue": 2922, "kind": "xix", "cited": ["900000009"]}
    assert "own" not in second and "decided" not in second
    assert d["marks"]["900000001"] == {"name": "ACAI BOM", "nice": ["35"], "status": "Registro de marca em vigor"} and d["marks"]["900000009"]["name"] == "BOM AÇAÍ"
    assert "tit" not in json.dumps(d) and "Outra" not in json.dumps(d)                                       # no owner's name leaves the house


def test_the_command_line(tmp_path, monkeypatch, capsys):
    TABLE.save(str(tmp_path / "2921.jsonl.gz"))
    (tmp_path / "n.txt").write_text("930000003\n")
    monkeypatch.setattr(deliver, "Chain", lambda *a, **k: FakeChain(seal()))
    out = str(tmp_path / "list.json")

    def run(*argv):
        monkeypatch.setattr("sys.argv", ["deliver", *argv])
        try:
            deliver.main()
        except SystemExit as e:
            return e.code
        return 0
    make = ["make", "--table", str(tmp_path / "2921.jsonl.gz"), "--numbers", str(tmp_path / "n.txt"), "--out", out, "--netuid", "756", "--hotkey"]
    assert run(*make, HK) == 0 and run("check", out) == 0 and run("check", out, "--netuid", "756") == 0
    assert "holds no seal" in run(*make, OTHER)
    (tmp_path / "bad.json").write_text("{")
    assert run("check", str(tmp_path / "bad.json")) == 1

    class Down(FakeChain):
        def read_table_commitment(self, *a):
            raise ConnectionError("down")
    monkeypatch.setattr(deliver, "Chain", lambda *a, **k: Down(None))
    assert run("check", out, "--netuid", "756") == 2 and '"stopped"' in capsys.readouterr().out
