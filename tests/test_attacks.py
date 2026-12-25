"""The live attack miners (clearance.attacks) against the validator's own scoring code."""
import argparse
import os
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from clearance import archive
from clearance.attacks import CopyMiner, LateMiner
from clearance.chain import LEGACY_SEALS, TableCommitment, decode_payload, encode_payload
from clearance.miner.run import Miner, TooLate, loop
from clearance.miner.table import Table, reveals_for_issue
from clearance.protocol.leaf import Leaf
from clearance.protocol.merkle import bind_root
from clearance.rpi.queue import QueueIndex, load_items, queue_hash, scored_items
from clearance.validator.run import parse_reveals
from clearance.validator.scoring import MinerInputs, score_issue
from clearance.validator.state import CrownState

RND = "ab" * 32


class FakeChain:
    """Channel commitments of every hotkey, stored as the payload text the real chain would hold."""
    store: dict = {}
    clock = 100
    dry_run = False

    def __init__(self, me):
        self.me = me

    def commit_table(self, wallet, c, max_burn_tao=0.0):
        if self.dry_run:
            return {"dry_run": True, "intent": encode_payload(c)}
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
    with pytest.raises(TooLate):
        lazy.seal(110)                              # only the late attacker sends anything after a deadline
    lazy.shift = 10 ** 9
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


def test_attackers_leave_nothing_behind_in_a_dry_run(world, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(archive, "update", lambda data: [])
    monkeypatch.setattr("clearance.miner.run.drand_randomness", lambda r: RND)
    FakeChain("honest").commit_table(None, TableCommitment(111, bytes(32), 5, bytes(32), "https://m/honest", bound=True))
    monkeypatch.setattr(FakeChain, "dry_run", True)
    for cls, event, kw in ((CopyMiner, "copy", {"target": "honest"}), (LateMiner, "late_seal", {})):
        m = _miner(cls, world, event, tmp_path, **kw)
        m.poll()
        m.poll()                                    # a loop shows it once
        out = capsys.readouterr().out
        assert out.count('"event"') == out.count(f'"event": "{event}"') == 1 and '"committed": false' in out and "Dry run: nothing was sent" in out
        assert not os.path.exists(m.sp) and os.listdir(m.tdir) == [] and not m.failed
    assert list(FakeChain.store) == [("honest", 111)] and not os.path.exists(tmp_path / "mirror")


def test_a_copier_is_not_asked_for_tables_that_it_never_had(world, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(archive, "update", lambda data: [])
    for hk, w in (("honest", 111), ("copy", 110)):
        FakeChain(hk).commit_table(None, TableCommitment(w, bytes(32), 5, bytes(32), "https://m/honest", bound=True))
    m = _miner(CopyMiner, world, "copy", tmp_path, target="honest")
    m.shift = 10 ** 9
    loop(m)
    assert "Week 111 is sealed." in (out := capsys.readouterr().out) and "another folder" not in out


def test_late_attacker_keeps_the_table_the_chain_holds_when_the_next_one_is_refused(world, tmp_path, monkeypatch):
    late = _miner(LateMiner, world, "late", tmp_path)
    first = late.seal_late(111, 110)["root"]
    p = os.path.join(world, "tables", "items.parquet")
    pd.read_parquet(p).assign(eligible=False).to_parquet(p)
    monkeypatch.setattr(FakeChain, "commit_table", lambda *a, **k: argparse.Namespace(success=False, message="refused"))
    rec = late.seal_late(111, 110)
    assert rec["root"] != first and not rec["committed"] and late.failed == ["The seal of week 110 was not confirmed: refused"]
    assert bind_root(Table.load(late.table(110)).root, "late").hex() == first == late.st["sealed"]["110"]["root"]


def test_a_copied_commitment_only_opens_for_its_owner():
    root = bytes(range(32))
    assert bind_root(root, "a") != bind_root(root, "b") != root


def test_bare_roots_count_only_in_the_legacy_week_and_only_for_the_first(world, monkeypatch):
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
    assert {w for w, _ in LEGACY_SEALS} == {2920} and len(LEGACY_SEALS) == 2
    # binding somebody's bare root to a hotkey of one's own is no way round it, and neither is one's own earlier address
    thief = MinerInputs("thief", {110: replace(t.commitment("https://m", "thief"), block=8)}, {110: True}, recs)
    own = Table.build(110, qi.queue(110), lambda p: Leaf(p, 300))
    honest = MinerInputs("honest", {110: replace(own.commitment("https://h", "honest"), block=9)}, {110: True}, {
        (int(r["p"]), int(r["w"])): r for r in reveals_for_issue(111, zip(sc.pid.tolist(), sc.pub_n.tolist()), RND, {110: own}, genesis=110)})
    # a bare seal hurts nobody who sealed the same table before it, and nobody at all in any other week
    after = MinerInputs("after", {110: replace(bare, root=own.root, block=10)}, {110: True}, {})
    late = MinerInputs("late", {110: replace(bare, root=own.root, block=1)}, {110: False}, {})
    everybody = [*miners, thief, honest, after, late]
    assert {s.gate_fail.get(hk) for s in score_issue(111, sc, qi, RND, everybody, genesis=110) for hk in ("thief", "honest")} == {None}
    monkeypatch.setattr("clearance.validator.scoring.LEGACY_SEALS", {(110, t.root): "z_first"})
    res = score_issue(111, sc, qi, RND, everybody, genesis=110)
    assert all("z_first" not in s.gate_fail and s.gate_fail["a_copier"] == s.gate_fail["thief"] == "G3_copy" for s in res)
    assert all("honest" not in s.gate_fail and s.gate_fail["late"] == "G1_late" for s in res)
    # not even when the first has lost its registration, and its seals with it: the chain deletes them
    left = score_issue(111, sc, qi, RND, [m for m in everybody if m.hotkey != "z_first"], genesis=110)
    assert {s.gate_fail[hk] for s in left for hk in ("a_copier", "thief")} == {"G3_copy"}
    # and nobody can void an honest table by sealing it bare first
    early = MinerInputs("early", {110: replace(bare, root=own.root, block=1)}, {110: True}, {})
    assert not any("honest" in s.gate_fail for s in score_issue(111, sc, qi, RND, [*everybody, early], genesis=110))
    # the copied week is void: it neither wins nor loses anything for the one who copied, who may well be a newcomer
    # that sealed the owner's example table as it is
    st = CrownState(head="z_first", owner_hotkeys={"z_first"})
    for m in everybody:
        st.register_commit(m.hotkey, 110)
    looks = st.on_issue(111, res, {s.pid: ("AG", "T", "35") for s in res}, RND, [m.hotkey for m in everybody])
    assert looks["thief"]["items"] == looks["a_copier"]["items"] == 0 and looks["honest"]["items"] == len(res) and st.head == "z_first"
