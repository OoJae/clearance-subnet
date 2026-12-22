import numpy as np
import pandas as pd

from clearance.miner.table import Table, reveals_for_issue
from clearance.protocol.horizon import scored_week
from clearance.protocol.leaf import Leaf
from clearance.protocol.score import E_MISSING
from clearance.rpi.queue import QueueIndex, queue_hash
from clearance.validator.scoring import MinerInputs, score_issue

RND = "ab" * 32
N = 120   # decision issue


def _items():
    rng = np.random.default_rng(0)
    pids = np.arange(900_000_001, 900_000_401, dtype=np.int64)
    pub = rng.integers(90, 115, size=len(pids))
    merit = np.where(rng.random(len(pids)) < 0.3, N, np.nan)
    return pd.DataFrame({"pid": pids, "pub_n": pub, "merit_n": merit, "arch_n": np.nan,
                         "madri": None, "ap": "Nominativa"})


def _setup(miner_leaf):
    it = _items()
    qi = QueueIndex(it)
    dec = it[it.merit_n == N]
    scored = pd.DataFrame({"pid": dec.pid, "pub_n": dec.pub_n,
                           "y": [int(p % 3 == 0) for p in dec.pid],
                           "cited": [frozenset({900_000_001}) if p % 3 == 0 else frozenset() for p in dec.pid]})
    weeks = sorted({scored_week(int(p), N, int(u), RND) for p, u in zip(scored.pid, scored.pub_n)} - {None})
    tables = {w: Table.build(w, qi.queue(w), miner_leaf) for w in weeks}
    recs = reveals_for_issue(N, zip(scored.pid.tolist(), scored.pub_n.tolist()), RND, tables)
    return qi, scored, tables, recs


def _inputs(hk, tables, recs, on_time=True, mutate=None):
    commits = {w: t.commitment("https://m/", hk) for w, t in tables.items()}
    rv = {}
    for r in recs:
        r = dict(r)
        if mutate:
            r = mutate(r)
        rv[(int(r["p"]), int(r["w"]))] = r
    return MinerInputs(hk, commits, {w: on_time for w in tables}, rv)


def test_honest_miner_scores_and_gates_catch_tampering():
    good = lambda pid: Leaf(pid, 900 if pid % 3 == 0 else 100, (900_000_001,) if pid != 900_000_001 else ())
    qi, scored, tables, recs = _setup(good)
    assert len(recs) == len(scored)

    def flip_p(r):          # change the leaf after sealing
        lf = Leaf.from_bytes(bytes.fromhex(r["leaf"]))
        r["leaf"] = Leaf(lf.process, 1000 - lf.p_conflict, lf.earlier).to_bytes().hex()
        return r

    def wrong_index(r):     # claim another position
        r["i"] = (int(r["i"]) + 1)
        return r

    miners = [_inputs("honest", tables, recs), _inputs("tamper", tables, recs, mutate=flip_p),
              _inputs("shift", tables, recs, mutate=wrong_index), _inputs("late", tables, recs, on_time=False)]
    res = score_issue(N, scored, qi, RND, miners)
    assert res and all("honest" not in s.gate_fail for s in res)
    assert all(s.gate_fail.get("tamper") == "G3_proof" for s in res)
    assert all(s.gate_fail.get("shift") == "G3_proof" for s in res)
    assert all(s.gate_fail.get("late") == "G1_late" for s in res)
    y = dict(zip(scored.pid, scored.y))
    for s in res:
        assert s.errors["tamper"] == E_MISSING[y[s.pid]]
        assert s.errors["honest"] < s.errors["tamper"]


def test_wrong_queue_and_foreign_leaf_fail():
    good = lambda pid: Leaf(pid, 300)
    qi, scored, tables, recs = _setup(good)
    # a table over a queue missing its last item: committed n and queue hash disagree with Q_w
    short = {w: Table.build(w, t.queue[:-1], good) for w, t in tables.items()}
    m_short = MinerInputs("short", {w: t.commitment("x", "short") for w, t in short.items()}, {w: True for w in short},
                          {(int(r["p"]), int(r["w"])): r for r in recs})
    # a table whose leaf for an item names a different process
    evil = {w: Table(w, t.queue, [Leaf(int(p) + 1 if int(p) < 900_000_400 else int(p) - 1, 300).to_bytes()
                                  for p in t.queue]) for w, t in tables.items()}
    recs_evil = reveals_for_issue(N, zip(scored.pid.tolist(), scored.pub_n.tolist()), RND, evil)
    m_evil = _inputs("evil", evil, recs_evil)
    res = score_issue(N, scored, qi, RND, [m_short, m_evil])
    assert all(s.gate_fail.get("short") == "G2_queue" for s in res)
    assert all(s.gate_fail.get("evil") == "G4_leaf" for s in res)


def test_queue_hash_binds_order_and_content():
    q = np.array([900_000_001, 900_000_005, 900_000_009], dtype=np.int64)
    assert queue_hash(q) != queue_hash(q[:-1])
    assert queue_hash(q) != queue_hash(np.array([900_000_001, 900_000_006, 900_000_009]))
