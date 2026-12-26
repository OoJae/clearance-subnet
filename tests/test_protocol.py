import hashlib
import math
import random
from dataclasses import replace
from decimal import Decimal

import pytest

from clearance.protocol import crown, horizon, merkle, score, weights
from clearance.protocol.leaf import Leaf, LeafError


# ---------------------------------------------------------------- leaf
def test_leaf_roundtrip_and_limits():
    lf = Leaf(940020777, 732, (900556463, 915267144))
    b = lf.to_bytes()
    assert len(b) == 10 + 8
    assert Leaf.from_bytes(b) == lf
    assert Leaf.from_bytes(Leaf(940020777, 0).to_bytes()).earlier == ()
    for bad in [Leaf(940020777, 1001), Leaf(0, 5), Leaf(940020777, 5, (940020777,)),
                Leaf(940020777, 5, (1, 1)), Leaf(940020777, 5, tuple(range(1, 12)))]:
        with pytest.raises(LeafError):
            bad.to_bytes()
    with pytest.raises(LeafError):
        Leaf.from_bytes(b + b"\x00")          # trailing bytes
    with pytest.raises(LeafError):
        Leaf.from_bytes(b"XX1" + b[3:])       # wrong tag


# ---------------------------------------------------------------- merkle
def test_merkle_matches_rfc6962_and_proofs_verify():
    rng = random.Random(1)
    for n in range(1, 41):
        leaves = [merkle.leaf_hash(rng.randbytes(20)) for _ in range(n)]
        t = merkle.Tree(leaves)
        assert t.root == merkle.mth(leaves)
        for i in range(n):
            p = t.path(i)
            assert merkle.verify(leaves[i], i, n, p, t.root)
            assert not merkle.verify(leaves[i], (i + 1) % n, n, p, t.root) or n == 1
            assert not merkle.verify(leaves[i], i, n, p, bytes(32))
            if p:
                bad = list(p)
                bad[0] = bytes(32)
                assert not merkle.verify(leaves[i], i, n, bad, t.root)


def test_interior_node_cannot_pose_as_leaf():
    data = [bytes([i]) * 12 for i in range(4)]
    t = merkle.Tree([merkle.leaf_hash(d) for d in data])
    assert merkle.verify_leaf(data[2], 2, 4, t.path(2), t.root)
    # claiming the left interior node as a leaf of a 2-leaf tree: rejected at the committed size 4,
    # and leaf bytes are always re-hashed with the 0x00 prefix, so no bytes map to an interior node
    inner_bytes = t.levels[0][0] + t.levels[0][1]
    assert not merkle.verify_leaf(inner_bytes, 0, 4, [t.levels[1][1]], t.root)
    assert not merkle.verify(t.levels[1][0], 0, 4, [t.levels[1][1]], t.root)


# ---------------------------------------------------------------- score
def test_ap_micro_exact_and_matches_float():
    rng = random.Random(2)
    for _ in range(3000):
        L = set(rng.sample(range(1, 40), rng.randint(1, 12)))
        pred = rng.sample(range(1, 40), rng.randint(0, 10))
        exact = score.ap_micro(pred, L)
        fl = score.ap10_legacy(pred, L)
        assert abs(exact / 1e6 - fl) < 2e-6
        assert 0 <= exact <= 1_000_000
    assert score.ap_micro([5, 6], {5, 6}) == 1_000_000
    assert score.ap_micro([7, 5], {5}) == 500_000


def test_two_part_error():
    L = {900556463}
    perfect = Leaf(940020777, 1000, (900556463,))
    assert score.e_micro(perfect, 1, L) == 0
    assert score.e_micro(Leaf(940020777, 0), 0, set()) == 0
    assert score.e_micro(Leaf(940020777, 250), 0, set()) == 62_500        # 0.25^2
    assert score.e_micro(Leaf(940020777, 500, (1, 900556463)), 1, L) == 250_000 + 500_000
    assert score.e_micro(None, 0, set()) == score.E_MISSING[0]
    assert score.e_micro(None, 1, L) == score.E_MAX
    # the worst real answer is never better than missing
    assert score.e_micro(Leaf(940020777, 0), 1, L) == score.E_MISSING[1]


def test_brier_part_is_proper():
    # expected error over y ~ Bernoulli(q) is minimised at p = q
    for q in [0.1, 0.23, 0.5, 0.8]:
        best = min(range(0, 1001), key=lambda p: q * (p - 1000) ** 2 + (1 - q) * p ** 2)
        assert abs(best - 1000 * q) <= 1


# ---------------------------------------------------------------- crown
def test_pinned_boundary_matches_formula():
    for k in range(1, 13):
        assert crown.ALLOWED_BELOW[12][k] == crown.allowed_below(12, k)


def test_bootstrap_is_deterministic():
    s = crown.seed_from("ab" * 32, "issue2919/look3")
    W1 = crown.bootstrap_weights(37, s)
    W2 = crown.bootstrap_weights(37, s)
    assert (W1 == W2).all()
    assert (W1.sum(axis=1) == 37).all()
    # bincount construction equals the naive one
    raw = __import__("numpy").random.PCG64(s).random_raw(2000 * 37).astype("uint64")
    idx = (raw % 37).astype("int64").reshape(2000, 37)
    naive = __import__("numpy").zeros((2000, 37), dtype="int64")
    for b in range(2000):
        for j in idx[b]:
            naive[b, j] += 1
    assert (naive == W1).all()
    assert hashlib.sha256(W1.tobytes()).hexdigest() == hashlib.sha256(W2.tobytes()).hexdigest()


def test_the_crown_test_does_not_depend_on_how_many_rows_are_in_memory(monkeypatch):
    its = _items(400, lambda r: r.randrange(0, 400_000), lambda r: r.randrange(0, 250_000), seed=6)
    res = [(monkeypatch.setattr(crown, "ROWS", rows), crown.look(its, 12, 12, "ab" * 32, "t/0"))[1] for rows in (2000, 100, 77)]
    assert res[0] == res[1] == res[2] and res[0].passed and res[0].d_lcb is not None


def _items(n, eh, ec, seed=0, agents=60):
    rng = random.Random(seed)
    return [crown.Item(940000000 + i, f"AG{rng.randrange(agents)}", f"AP{rng.randrange(400)}",
                       str(rng.randrange(1, 46)), eh(rng), ec(rng)) for i in range(n)]


def test_crown_detects_real_gain_and_not_noise():
    rnd = "cd" * 32
    good = _items(3000, lambda r: r.randrange(0, 400_000), lambda r: r.randrange(0, 300_000), seed=3)
    res = crown.look(good, 12, 12, rnd, "t/1")
    assert res.passed and res.d_lcb > Decimal("0.03")
    same = _items(3000, lambda r: r.randrange(0, 400_000), lambda r: r.randrange(0, 400_000), seed=4)
    assert not crown.look(same, 12, 12, rnd, "t/2").passed


def test_crown_resists_single_agent_insider():
    rnd = "ef" * 32
    items = _items(3000, lambda r: r.randrange(0, 400_000), lambda r: r.randrange(0, 400_000), seed=5)
    # challenger is perfect only on one agent's items (an insider for one law firm)
    big = max({i.agent for i in items}, key=lambda a: sum(1 for i in items if i.agent == a))
    rigged = [crown.Item(i.process, i.agent, i.applicant, i.nice, i.e_head, 0 if i.agent == big else i.e_chal)
              for i in items]
    assert not crown.look(rigged, 12, 12, rnd, "t/3").passed


def test_crown_resists_an_insider_of_two_classes():
    """Somebody who knows every outcome of two goods classes, and otherwise forecasts as well as the head. Leaving out one class
    at a time would not stop it: each of the two is enough without the other."""
    items = _items(4000, lambda r: r.randrange(0, 400_000), lambda r: r.randrange(0, 400_000), seed=8)
    items = [replace(i, nice=("35", "41", "44", "9", "25")[i.process % 10 // 2], e_chal=0 if i.process % 10 < 4 else i.e_chal) for i in items]
    res = crown.look(items, 12, 12, "ef" * 32, "t/4")
    assert not res.passed and res.worst_group == ("nice", ("35", "41")) and crown.groups(items)[-1] == res.worst_group
    alone = [crown.look([i for i in items if i.nice != c], 12, 12, "ef" * 32, "t/5", robust=False).passed for c in ("35", "41")]
    assert alone == [True, True]
    assert crown.groups([i for i in items if i.nice == "9"])[-1] == ("nice", "9")                      # one class only: no pair


# ---------------------------------------------------------------- horizon and weights
def test_scored_week_range_and_determinism():
    r = "12" * 32
    ws = [horizon.scored_week(940000000 + i, 2919, 2840, r) for i in range(2000)]
    assert min(ws) == 2919 - horizon.H_WEEKS and max(ws) == 2918
    assert ws == [horizon.scored_week(940000000 + i, 2919, 2840, r) for i in range(2000)]
    assert horizon.scored_week(1, 2919, 2915, r) in range(2915, 2919)
    assert horizon.scored_week(1, 2919, 2919, r) is None


def test_quicknet_round():
    g = horizon.QUICKNET_GENESIS
    assert horizon.quicknet_round_at(g) == 1
    assert horizon.quicknet_round_at(g + 1) == 2
    assert horizon.quicknet_round_at(g + 3) == 2
    assert horizon.quicknet_round_at(g + 4) == 3


def test_the_leader_gets_all_the_weight_and_the_owner_none():
    assert weights.to_u16(weights.shares("hkA", {"owner"}), {"hkA": 3, "hkB": 7, "owner": 0}, fallback_uid=0) == ([3], [weights.U16])
    assert weights.shares("owner", {"owner"}) == {}
    assert weights.to_u16({}, {}, fallback_uid=0) == ([0], [weights.U16])
    assert weights.to_u16(weights.shares("gone", {"owner"}), {"hkA": 3}, fallback_uid=0) == ([0], [weights.U16])      # not registered
    third = {hk: Decimal(1) / 3 for hk in "abc"}
    assert weights.to_u16(third, {"a": 5, "b": 1, "c": 2}, 0) == ([1, 2, 5], [21845] * 3)
    assert weights.to_u16({"a": Decimal("0.5"), "b": Decimal("0.5")}, {"a": 5, "b": 1}, 0) == ([1, 5], [32768, 32767])     # the lower uid first


def test_scored_week_respects_genesis():
    r = "ab" * 32
    ws = {horizon.scored_week(940000000 + i, 2925, 2840, r, genesis=2920) for i in range(500)}
    assert ws <= set(range(2920, 2925)) and len(ws) == 5
    assert horizon.scored_week(1, 2920, 2840, r, genesis=2920) is None
    assert horizon.scored_week(1, 2921, 2840, r, genesis=2920) == 2920
    # genesis 0 keeps the original draw
    assert [horizon.scored_week(940000000 + i, 2919, 2840, r) for i in range(50)] == \
           [horizon.scored_week(940000000 + i, 2919, 2840, r, genesis=0) for i in range(50)]
