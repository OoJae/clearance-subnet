import random

import pytest

from clearance.protocol.score import E_MISSING
from clearance.validator.scoring import ItemScore
from clearance.validator.state import CrownState

RND = "5a" * 32


def _issue(n, rng, err):
    items, meta = [], {}
    for j in range(300):
        pid = 900_000_000 + n * 1000 + j
        items.append(ItemScore(pid, n - 1, {hk: f(rng) for hk, f in err.items()}, {}))
        meta[pid] = (f"AG{rng.randrange(80)}", f"AP{rng.randrange(500)}", str(rng.randrange(1, 46)))
    return items, meta


def test_better_challenger_is_crowned_and_equal_one_is_not():
    rng = random.Random(7)
    err = {"owner": lambda r: r.randrange(0, 500_000),
           "good": lambda r: r.randrange(0, 380_000),
           "same": lambda r: r.randrange(0, 500_000)}
    st = CrownState(head="owner", owner_hotkeys={"owner"})
    for hk in err:
        st.register_commit(hk, 99)
    crowned_at = None
    for n in range(100, 112):
        items, meta = _issue(n, rng, err)
        st.on_issue(n, items, meta, RND, list(err))
        if st.head == "good" and crowned_at is None:
            crowned_at = n
    assert st.head == "good" and crowned_at is not None
    assert [c.hotkey for c in st.crowns] == ["good"]
    uids, w, sh = st.weights({"owner": 0, "good": 1, "same": 2}, burn_uid=0)
    assert uids == [1] and w == [65535]


def test_no_crown_means_burn_uid_gets_everything():
    rng = random.Random(8)
    err = {"owner": lambda r: r.randrange(0, 500_000), "same": lambda r: r.randrange(0, 500_000)}
    st = CrownState(head="owner", owner_hotkeys={"owner"})
    for hk in err:
        st.register_commit(hk, 99)
    for n in range(100, 106):
        items, meta = _issue(n, rng, err)
        st.on_issue(n, items, meta, RND, list(err))
    assert st.head == "owner" and not st.crowns
    assert st.weights({"owner": 0, "same": 1}, burn_uid=0)[:2] == ([0], [65535])


# ---------------------------------------------------------------- who gets the crown, week after week
def _play(top, sealed, issues, hide=lambda n, hk, i, st: False, seed=3, per=700, registered=lambda hk, n: True):
    """The state after every issue from 101 on. Each miner's errors are uniform up to top[hk]. It seals the weeks for which
    sealed[hk](week) is true, and hides the rows that hide() names."""
    rng, st = random.Random(seed), CrownState(head="owner", owner_hotkeys={"owner"})
    for n in range(101, 101 + issues):
        weeks = range(max(100, n - 12), n)
        hks = [hk for hk in top if registered(hk, n)]
        on_time = {hk: [w for w in weeks if hk in hks and sealed[hk](w)] for hk in top}
        for hk in hks:
            st.register_seals(hk, on_time[hk], weeks)
        items = [ItemScore(n * 1000 + i, rng.choice(weeks), {}, {}) for i in range(per)]
        for i, s in enumerate(items):
            for hk in dict.fromkeys([*hks, st.head]):              # in a fixed order: each one draws from the same luck
                e = rng.randrange(top[hk])                         # drawn for a missing row too, so that nothing else changes
                gate = "no_commitment" if s.week not in on_time[hk] else "missing_reveal" if hide(n, hk, i, st) else None
                s.errors[hk] = E_MISSING[0] if gate else e
                if gate:
                    s.gate_fail[hk] = gate
        st.on_issue(n, items, {s.pid: (f"AG{rng.randrange(90)}", f"T{rng.randrange(300)}", str(rng.randrange(1, 46))) for s in items}, RND, hks)
        yield n, st


since = lambda first: lambda w: w >= first
always = since(0)


@pytest.mark.parametrize("swap", ("when it must", "every week"))
def test_a_leader_gains_nothing_by_handing_the_crown_to_its_own_second_hotkey(swap):
    """The leader hides rows, so that its twin passes too. That neither shuts out a better miner nor sets back its test."""
    top = {"owner": 900_000, "a": 500_000, "twin": 500_000, "better": 440_000}
    sealed = {"owner": always, "a": always, "twin": always, "better": since(103)}

    def hide(n, hk, i, st):
        return hk in ("a", "twin") and hk == st.head and i % 2 == 0 and (swap == "every week" or n >= 105)
    alone, team = ([st.head for _, st in _play(top, sealed, 9, h, per=1500)] for h in (lambda *_: False, hide))
    assert len(set(alone) - {"better"}) == 1 and (swap != "every week" or {"a", "twin"} < set(team)), (alone, team)
    assert team.index("better") <= alone.index("better") + 1 and set(team[team.index("better"):]) == {"better"}, (alone, team)


def test_a_leader_that_lost_the_crown_earns_nothing_even_if_it_won_it_many_times():
    """The leader and its twin pass the crown between them every week, until a better miner takes it. Then they come within
    2% of that one. Under an earlier rule, which paid past winners for some weeks more, they kept about 40% of the pay."""
    top, uid = {"owner": 900_000, "a": 500_000, "twin": 500_000, "better": 440_000}, {"owner": 0, "a": 1, "twin": 2, "better": 3}
    sealed, paid = {"owner": always, "a": always, "twin": always, "better": since(103)}, []
    for n, st in _play(top, sealed, 14, lambda n, hk, i, st: hk in ("a", "twin") and hk == st.head and n < 105, per=1500):
        paid.append((st.head, dict(zip(*st.weights(uid, burn_uid=0)[:2]))))
        if st.head == "better":
            top["a"] = top["twin"] = 448_000
    assert all(w == {uid[head]: 65535} for head, w in paid), paid
    won = [c.hotkey for c in st.crowns]
    assert won.count("a") + won.count("twin") >= 3 and won[-1] == "better" and [h for h, _ in paid[-5:]] == ["better"] * 5, won


def test_when_several_pass_at_once_the_first_to_join_wins_unless_a_later_one_is_clearly_better():
    """The leader reveals nothing for issue 105, and everybody else would beat it."""
    def heads(late, seed):
        top = {"owner": 900_000, "leader": 480_000, "early": 500_000, "late": late}
        sealed = {"owner": always, "leader": always, "early": since(101), "late": since(102)}
        return [st.head for _, st in _play(top, sealed, 5, lambda n, hk, i, st: hk == "leader" and n == 105, seed=seed, per=900)]
    for seed in range(4):
        assert heads(500_000, seed) == ["leader"] * 4 + ["early"], seed
    assert heads(380_000, 0)[-1] == "late"


@pytest.mark.parametrize("trivial", (560_000, 700_000))
def test_a_week_that_the_leader_missed_costs_it_the_crown_only_for_a_while(trivial):
    """A new hotkey that first seals in just that week takes the crown, and must give it back when the next week is scored."""
    top = {"owner": 900_000, "good": 400_000, "new": trivial}
    heads = [st.head for _, st in _play(top, {"owner": always, "good": lambda w: w != 104, "new": since(104)}, 12, per=2500)]
    assert heads == ["good"] * 4 + ["new"] + ["good"] * 7, heads


def test_a_challenger_that_missed_a_week_starts_again_and_the_leader_does_not():
    top = {"owner": 900_000, "good": 400_000, "gap": 450_000}
    seen = {}
    for n, st in _play(top, {"owner": always, "good": lambda w: w != 106, "gap": lambda w: w not in (103, 107, 108)}, 12, per=100):
        seen[n] = st.first_week["gap"], n - st.challengers["gap"].entry_issue + 1, st.first_week["good"]
    assert [seen[n][:2] for n in range(103, 113)] == [
        (100, 3), (100, 4),                                        # 104: week 103 is missing, and nothing was sealed since
        (104, 1), (104, 2), (104, 3), (104, 4), (104, 5),          # 105 to 109: it starts again with week 104
        (109, 1), (109, 2), (109, 3)]                              # 110: two more weeks were missed, and week 109 is a new start
    assert st.head == "good" and {x[2] for x in seen.values()} == {100}


def test_registration_of_seals():
    st = CrownState(head="head", owner_hotkeys=set())
    st.register_seals("idle", [], range(100, 105))
    assert st.first_week == {}
    for hk in ("head", "x"):
        st.register_seals(hk, [104, 101], range(100, 105))         # nothing before the first seal is missing
    assert st.first_week == {"head": 101, "x": 104}
    st.register_seals("x", [104, 105, 107, 108], [104, 105, 107, 108])       # there was no issue 106
    st.register_seals("head", [103, 108], range(97, 109))
    assert st.first_week == {"head": 101, "x": 104}
    st.register_seals("x", [120], range(109, 121))                 # away for a long time
    assert st.first_week["x"] == 120


def test_a_late_seal_over_a_good_one_is_no_gap():
    """Nobody may take a table back once its outcomes are known, and so choose the week that it starts from."""
    st = CrownState(head="head", owner_hotkeys=set())
    st.register_seals("x", [101, 102, 103], range(100, 104))
    old = st.copy()
    st.register_seals("x", [103, 104], range(100, 105))            # 101 and 102 were sealed again, after their deadlines
    assert st.first_week["x"] == 101 and old.sealed["x"] == {101, 102, 103} and st.sealed["x"] == {101, 102, 103, 104}
    st.on_issue(105, [], {}, "ab" * 32, ["head"])                  # x is no longer registered, and the chain has deleted its seals
    st.register_seals("x", [105], range(100, 106))
    assert st.first_week["x"] == 105


def test_a_leader_that_stops_sealing_loses_the_crown_even_if_nobody_better_than_the_baseline_mines():
    """The owner's baseline stays in the test, and once it leads nobody is paid. A leader that goes on sealing never loses to it."""
    top, uid = {"owner": 500_000, "best": 400_000, "weak": 520_000}, {"owner": 0, "best": 1, "weak": 2}
    for miners, stops, end in ((("best",), 104, ("owner", [0])), (("best", "weak"), 104, ("owner", [0])), (("best",), 999, ("best", [1]))):
        sealed = {"owner": always, **dict.fromkeys(miners, always), "best": lambda w: w < stops}
        got = [(st.head, st.weights(uid, burn_uid=0)[0]) for _, st in _play({hk: top[hk] for hk in sealed}, sealed, 9)]
        assert got[3] == ("best", [1]) and got[-2:] == [end] * 2, (miners, stops, got)


def test_when_the_leader_leaves_the_owners_baseline_takes_its_place():
    """So whoever comes next must at least beat the baseline."""
    top = {"owner": 500_000, "best": 200_000, "same": 500_000, "second": 330_000}
    here = lambda hk, n: hk != "best" or n < 104
    got = [(st.head, sorted(st.challengers)) for _, st in _play(top, dict.fromkeys(top, always), 6, registered=here)]
    assert got == [("best", ["owner", "same", "second"])] * 3 + [("second", ["owner", "same"])] * 3
    del top["second"]
    got = [(st.head, len(st.crowns)) for _, st in _play(top, dict.fromkeys(top, always), 8, registered=here)]
    *_, (_, st) = _play(top, dict.fromkeys(top, always), 8, registered=here)
    assert got == [("best", 1)] * 3 + [("owner", 1)] * 5 and st.weights({"owner": 0, "same": 1}, burn_uid=0)[:2] == ([0], [65535])
