"""The live attack miners (clearance.attacks) against the validator's own scoring code."""
import argparse
import os
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from clearance import archive
from clearance.attacks import CopyMiner, LateMiner
from clearance.chain import LEGACY_WEEKS, TableCommitment, decode_payload, encode_payload
from clearance.miner.run import Miner
from clearance.miner.table import Table, reveals_for_issue
from clearance.protocol.leaf import Leaf
from clearance.protocol.merkle import bind_root
from clearance.rpi.queue import QueueIndex, load_items, queue_hash, scored_items
from clearance.validator.run import parse_reveals
from clearance.validator.scoring import MinerInputs, score_issue

RND = "ab" * 32


class FakeChain:
    """Channel commitments of every hotkey, stored as the payload text the real chain would hold."""
    store: dict = {}
    clock = 100

    def __init__(self, me):
        self.me = me

    def commit_table(self, wallet, c, max_burn_tao=0.0):
        FakeChain.clock += 1
        self.store[(self.me, c.week)] = (encode_payload(c), FakeChain.clock)
        return argparse.Namespace(success=True)

    def read_table_commitment(self, hk, w):
        got = self.store.get((hk, w))
        return decode_payload(*got) if got else None


@pytest.fixture()
def world(tmp_path):
    """A tiny archive: 600 applications published in issues 100-109, 150 of them decided in issue 111."""
    rng = np.random.default_rng(1)
    pid = np.arange(900_000_001, 900_000_601)
    decided = rng.random(600) < 0.25
    y = rng.random(600) < 0.3
    d = tmp_path / "data"
    os.makedirs(d / "tables")
    pd.DataFrame({
        "p": [str(p) for p in pid], "pub_n": rng.integers(100, 110, 600), "merit_n": np.where(decided, 111, np.nan),
        "arch_n": np.nan, "opp_n": np.nan, "madri": None, "ap": "Nominativa", "eligible": decided,
        "label_kind": [("xix" if k else "none") if e else None for e, k in zip(decided, y)],
        "label": [([str(800_000_000 + i % 7)] if k else ["NONE"]) if e else [] for i, (e, k) in enumerate(zip(decided, y))],
        "nice": [["35"]] * 600, "nac": [[]] * 600, "name": "X", "proc_pub": "AG", "proc_dec": "AG", "tit_dec": "T",
        "dep": "2024-01-01"}).to_parquet(d / "tables" / "items.parquet")
    pd.DataFrame({"n": range(100, 112), "date": [f"2024-01-{k:02d}" for k in range(1, 13)]}).to_parquet(d / "tables" / "issues.parquet")
    (d / "manifest.json").write_text("{}")
    FakeChain.store = {}
    return str(d)


def _miner(cls, world, name, tmp_path, **kw):
    ns = argparse.Namespace(data=world, netuid=1, network="local", wallet="w", hotkey=name, genesis_week=110,
                            forecaster="base", mirror_url=f"https://m/{name}", mirror_dir=str(tmp_path / "mirror" / name),
                            publish_cmd="", max_burn_tao=0.0, apply=False, once=True, poll_seconds=0,
                            deadline_shift_days=0.0, **kw)
    m = cls(ns)
    m.chain, m.hotkey_ss58, m.dates = FakeChain(name), name, archive.issue_dates(world)
    return m


def _reveals(path):
    return parse_reveals(open(path, "rb").read())


def test_copy_late_and_none_earn_nothing(world, tmp_path, monkeypatch):
    items = load_items(os.path.join(world, "tables"))
    qi, sc = QueueIndex(items), scored_items(items, 111)
    assert len(sc) > 100
    q = qi.queue(110)
    # an honest miner that knows a little, sealed on time
    truth = dict(zip(sc.pid.astype(int), sc.y))
    t = Table.build(110, q, lambda p: Leaf(p, 600 if truth.get(p) else 150))
    honest = FakeChain("honest")
    honest.commit_table(None, t.commitment("https://m/honest", "honest"))
    recs = {(int(r["p"]), int(r["w"])): r for r in
            reveals_for_issue(111, zip(sc.pid.tolist(), sc.pub_n.tolist()), RND, {110: t}, genesis=110)}

    copy = _miner(CopyMiner, world, "copy", tmp_path, target="honest")
    assert copy.copy(110)["committed"]
    monkeypatch.setattr("clearance.miner.run.drand_randomness", lambda r: RND)
    late = _miner(LateMiner, world, "late", tmp_path)
    rec = late.seal_late(111, 110)
    assert rec["committed"] and rec["seconds_after_deadline"] > 0
    late.reveal(111)
    lazy = _miner(Miner, world, "none", tmp_path)
    lazy.a.forecaster = "none"
    lazy.seal(110)
    lazy.reveal(111)

    def inputs(hk, rv, on_time=True):
        c = honest.read_table_commitment(hk, 110)
        return MinerInputs(hk, {110: c}, {110: on_time}, rv)
    late_rv = _reveals(tmp_path / "mirror" / "late" / "reveals" / "111.jsonl.gz")
    none_rv = _reveals(tmp_path / "mirror" / "none" / "reveals" / "111.jsonl.gz")
    res = score_issue(111, sc, qi, RND, [
        inputs("honest", recs), inputs("copy", recs), inputs("late", late_rv, on_time=False), inputs("none", none_rv)],
        genesis=110)
    gate = {hk: {s.gate_fail.get(hk, "ok") for s in res} for hk in ("honest", "copy", "late", "none")}
    assert gate == {"honest": {"ok"}, "copy": {"G3_proof"}, "late": {"G1_late"}, "none": {"ok"}}
    err = {hk: sum(s.errors[hk] for s in res) for hk in gate}
    assert err["honest"] < err["none"] < err["copy"] == err["late"]
    # the late table really is perfect: only the clock stops it
    ontime = score_issue(111, sc, qi, RND, [inputs("late", late_rv)], genesis=110)
    assert sum(s.errors["late"] for s in ontime) == 0


def test_a_copied_commitment_only_opens_for_its_owner():
    root = bytes(range(32))
    assert bind_root(root, "a") != bind_root(root, "b") != root


def test_bare_roots_count_only_in_the_legacy_week_and_only_for_the_first(world):
    items = load_items(os.path.join(world, "tables"))
    qi, sc = QueueIndex(items), scored_items(items, 111)
    t = Table.build(110, qi.queue(110), lambda p: Leaf(p, 200))
    recs = {(int(r["p"]), int(r["w"])): r for r in
            reveals_for_issue(111, zip(sc.pid.tolist(), sc.pub_n.tolist()), RND, {110: t}, genesis=110)}
    bare = TableCommitment(110, t.root, len(t.queue), queue_hash(t.queue), "https://m", 7)
    miners = [MinerInputs("a_copier", {110: replace(bare, block=8)}, {110: True}, recs),
              MinerInputs("z_first", {110: bare}, {110: True}, recs)]
    res = score_issue(111, sc, qi, RND, miners, genesis=110)
    assert {s.gate_fail[hk] for s in res for hk in ("a_copier", "z_first")} == {"G3_unbound"}
    assert LEGACY_WEEKS == {2920}
    import clearance.validator.scoring as S
    old, S.LEGACY_WEEKS = S.LEGACY_WEEKS, {110}
    try:
        res = score_issue(111, sc, qi, RND, miners, genesis=110)
    finally:
        S.LEGACY_WEEKS = old
    assert all("z_first" not in s.gate_fail and s.gate_fail["a_copier"] == "G3_copy" for s in res)
