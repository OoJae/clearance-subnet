import random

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
    uids, w, sh = st.weights(111, {"owner": 0, "good": 1, "same": 2}, burn_uid=0)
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
    assert st.weights(105, {"owner": 0, "same": 1}, burn_uid=0)[:2] == ([0], [65535])
