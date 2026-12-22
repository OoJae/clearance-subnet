"""R1Forecaster on a tiny synthetic gazette archive (a few seconds).

The central check is leakage: the forecaster fitted at week w on the full archive must produce exactly the
same table as when fitted on the same archive cut at w (every mark record, event and outcome after w
removed). The synthetic archive is built so that each leak path would change the answer: names first
visible through a citation whose own record (with a different name) comes later, classes and filing
dates published after the name, items decided or opposed after w, and later earlier-marks that would be
perfect matches.
"""
import importlib.util
import os
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("sklearn")
pytest.importorskip("scipy")

from clearance.miner.forecast import BaseRateForecaster  # noqa: E402
from clearance.miner.forecast_r1 import R1Forecaster, _AsOf, build_register_full, head_rule  # noqa: E402
from clearance.miner.table import Table  # noqa: E402
from clearance.protocol.leaf import Leaf  # noqa: E402
from clearance.protocol.score import e_micro  # noqa: E402
from clearance.rpi.queue import QueueIndex, load_items  # noqa: E402

FIRST, LAST, W = 100, 200, 165
SYL = ["lu", "mo", "ra", "be", "xi", "ta", "no", "vi", "ka", "pe", "dro", "sol", "mar", "zen", "fa", "gor",
       "til", "qua", "ner", "os", "ul", "bri", "cam", "dex"]


def _word(rng):
    return "".join(rng.choice(SYL, size=int(rng.integers(2, 4))))


def _date(n):
    return (date(2020, 1, 7) + timedelta(weeks=n - FIRST)).isoformat()


def make_archive(seed=3):
    """Return dict of DataFrames: issues, marks, events, items (full history through LAST)."""
    rng = np.random.default_rng(seed)
    marks, events, items = [], [], []
    # earlier marks: some old (visible from the start), some published during the period
    reg = []
    for k in range(500):
        p = f"{800_000_000 + k:09d}"
        n = int(rng.integers(FIRST - 10, LAST)) if k >= 150 else FIRST
        nm = " ".join(_word(rng) for _ in range(int(rng.integers(1, 3)))).upper()
        cl = f"{int(rng.integers(1, 7)):02d}"
        dep = _date(n - int(rng.integers(30, 60)))
        kind = k % 10
        if kind == 1 and n < W - 20:
            # name first visible through a citation; its own record (different name) only after W
            reg.append((p, n, nm, cl, "cit"))
            marks.append((p, int(rng.integers(W + 1, LAST)), nm + " BRASIL", [cl], [], dep))
        elif kind == 2:
            # class and filing date published only after W (name visible at n)
            marks.append((p, n, nm, [], [], None))
            marks.append((p, max(n, W) + 3, nm, [cl], [], dep))
            reg.append((p, n, nm, cl, "late"))
        else:
            marks.append((p, n, nm, [cl], [], dep))
            reg.append((p, n, nm, cl, "ok"))
    cit_pending = [r for r in reg if r[4] == "cit"]
    # applications
    for k in range(1400):
        p = f"{900_000_000 + k:09d}"
        pub = int(rng.integers(FIRST, LAST - 2))
        cl = f"{int(rng.integers(1, 7)):02d}"
        older = [r for r in reg if r[1] < pub - 2 and r[3] == cl]
        conflict_src = None
        if older and rng.random() < 0.35:
            conflict_src = older[int(rng.integers(len(older)))]
            base = conflict_src[2].split()[0]
            nm = (base + " " + _word(rng).upper()) if rng.random() < 0.6 else base + "S"
        else:
            nm = " ".join(_word(rng) for _ in range(int(rng.integers(1, 3)))).upper()
        dep = _date(pub - int(rng.integers(20, 40)))
        ap = "Mista" if rng.random() < 0.4 else "Nominativa"
        agent = f"AG{int(rng.integers(30))}" if rng.random() < 0.7 else None
        marks.append((p, pub, nm, [cl], [], dep))
        lag = int(rng.integers(16, 24))
        merit = pub + lag if pub + lag <= LAST else None
        opp = pub + 6 if rng.random() < 0.05 else None
        arch = pub + 9 if (merit is not None and rng.random() < 0.02) else None
        if arch is not None:
            merit = None
        label_kind, label = None, []
        if merit is not None:
            if conflict_src is not None and rng.random() < 0.85:
                label_kind, label = ("sob" if rng.random() < 0.1 else "xix"), [conflict_src[0]]
                c = "IPAS142" if label_kind == "sob" else "IPAS024"
                cols = {"cited": label, "cited_nm": [conflict_src[2]]} if c == "IPAS024" else \
                    {"sob": label, "sob_nm": [conflict_src[2]]}
                events.append(dict(p=p, n=merit, c=c, **cols))
            else:
                label_kind, label = "none", ["NONE"]
                events.append(dict(p=p, n=merit, c="IPAS158"))
        eligible = (merit is not None) and label_kind in ("none", "xix", "sob") and not (opp is not None and opp <= merit)
        items.append(dict(p=p, pub_n=pub, name=nm, nice=[cl], nac=[], ap=ap, proc_pub=agent, dep=dep, madri=None,
                          merit_n=merit, arch_n=arch, opp_n=opp, label_kind=label_kind, label=label,
                          eligible=bool(eligible), proc_dec=agent, tit_dec="T"))
    # citations that make the 'cit' entries visible (in refusals of unrelated items, before W)
    for i, (p, n, nm, cl, _) in enumerate(cit_pending):
        events.append(dict(p=f"{700_000_000 + i:09d}", n=n, c="IPAS024", cited=[p], cited_nm=[nm]))
    issues = pd.DataFrame({"n": np.arange(FIRST - 20, LAST + 1)})
    issues["date"] = [_date(n) for n in issues.n]
    mk = pd.DataFrame(marks, columns=["p", "n", "name", "nice", "nac", "dep"])
    ev = pd.DataFrame(events)
    for c in ["cited", "cited_nm", "sob", "sob_nm"]:
        if c not in ev:
            ev[c] = None
        ev[c] = [v if isinstance(v, list) else None for v in ev[c]]
    it = pd.DataFrame(items)
    for c in ["merit_n", "arch_n", "opp_n"]:
        it[c] = it[c].astype("Int32")
    return {"issues": issues, "marks": mk, "events": ev[["p", "n", "c", "cited", "cited_nm", "sob", "sob_nm"]],
            "items": it.sort_values("p").reset_index(drop=True)}


def cut_at(A, w):
    """The archive as it stood after issue w was published."""
    it = A["items"][A["items"].pub_n <= w].copy()
    later = it.merit_n.astype("float64").fillna(1e9) > w
    it.loc[later, "merit_n"] = pd.NA
    it.loc[later, "label_kind"] = None
    it["label"] = [lab if not lt else [] for lab, lt in zip(it.label, later)]
    it.loc[later, "eligible"] = False
    it.loc[later, ["proc_dec", "tit_dec"]] = None
    for c in ["arch_n", "opp_n"]:
        it.loc[it[c].astype("float64").fillna(1e9) > w, c] = pd.NA
    return {"issues": A["issues"][A["issues"].n <= w], "marks": A["marks"][A["marks"].n <= w],
            "events": A["events"][A["events"].n <= w], "items": it}


def write(A, d):
    os.makedirs(d, exist_ok=True)
    for k, df in A.items():
        df.to_parquet(os.path.join(d, f"{k}.parquet"), index=False)
    return str(d)


def small_r1(**kw):
    kw.setdefault("per_week", 40)
    kw.setdefault("open_register", None)
    return R1Forecaster(**kw)


@pytest.fixture(scope="module")
def archive(tmp_path_factory):
    A = make_archive()
    full = write(A, tmp_path_factory.mktemp("full"))
    cut = write(cut_at(A, W), tmp_path_factory.mktemp("cut"))
    return A, full, cut


@pytest.fixture(scope="module")
def fitted(archive):
    _, full, _ = archive
    f = small_r1()
    f.fit(full, W)
    q = QueueIndex(load_items(full, ["p", "pub_n", "merit_n", "arch_n", "madri", "ap"])).queue(W)
    dp, ov = f.forecast(q)
    return f, q, dp, ov


def test_head_rule_quantile_and_throughput():
    # constant lag 20: an item decided k = 1..12 issues after the table is 8..19 old -> 8 - margin 2
    lag = np.full(400, 20)
    issue = np.repeat(np.arange(75, 101), 400 // 26 + 1)[:400]
    r = head_rule(100, lag, issue, queue_pub_open=np.arange(50, 101).repeat(3), q=0.0)
    assert r["lo_quantile"] == 6
    # throughput: decisions in the last 12 issues x 1.6, counted from the oldest queue items
    thr = int(((issue > 88) & (issue <= 100)).sum())
    srt = np.sort(np.arange(50, 101).repeat(3))
    assert r["lo_throughput"] == 100 - srt[min(int(1.6 * thr), len(srt)) - 1]
    assert r["min_age"] == min(r["lo_quantile"], r["lo_throughput"])
    # INPI speeds up (lags fall): the throughput estimate keeps the head inclusive
    r2 = head_rule(100, np.full(400, 40), issue, queue_pub_open=np.arange(0, 101).repeat(50), q=0.0)
    assert r2["min_age"] <= r2["lo_quantile"]


def test_leaves_are_valid_and_use_only_visible_marks(archive, fitted):
    A, full, _ = archive
    f, q, dp, ov = fitted
    assert 0 <= dp <= 1000
    assert ov and set(ov) <= set(q.tolist())
    first_vis = {}
    for p, n in zip(A["marks"].p, A["marks"].n):
        first_vis[int(p)] = min(first_vis.get(int(p), 10**9), int(n))
    ev = A["events"]
    for cited, n in zip(ev.cited, ev.n):
        for c in (cited if cited is not None else []):
            first_vis[int(c)] = min(first_vis.get(int(c), 10**9), int(n))
    for pid, lf in ov.items():
        lf.validate()
        assert lf.process == pid and len(lf.earlier) <= 10
        assert all(first_vis[e] <= W for e in lf.earlier), "an earlier mark not yet visible at W was ranked"
    t = Table.build_fast(W, q, dp, ov)
    assert len(t.leaf_bytes) == len(q)
    # the head excludes items opposed by W and holds the oldest open items
    it = A["items"].set_index(A["items"].p.astype(np.int64))
    opp = it.opp_n.astype("float64").fillna(1e9)
    assert not any(opp.loc[pid] <= W for pid in ov)
    st = f.stats["forecast"]
    assert st["head_items"] == len(ov) and st["min_age"] >= 0


def test_no_leakage_full_archive_equals_archive_cut_at_w(archive, fitted):
    A, full, cut = archive
    f_full, q, dp_full, ov_full = fitted
    q_cut = QueueIndex(load_items(cut, ["p", "pub_n", "merit_n", "arch_n", "madri", "ap"])).queue(W)
    assert np.array_equal(q, q_cut)
    f_cut = small_r1()
    f_cut.fit(cut, W)
    dp_cut, ov_cut = f_cut.forecast(q_cut)
    assert f_full.stats["names_from_earlier_source"] > 0      # the citation-name path was exercised
    assert dp_full == dp_cut
    assert ov_full == ov_cut


def test_r1_beats_base_rate_on_the_next_twelve_issues(archive, fitted):
    A, full, _ = archive
    f, q, dp, ov = fitted
    b = BaseRateForecaster()
    b.fit(full, W)
    bp, _ = b.forecast(q)
    it = A["items"]
    dec = it[it.eligible & (it.merit_n.astype("float64") > W) & (it.merit_n.astype("float64") <= W + 12)]
    dec = dec[dec.p.astype(np.int64).isin(q)]
    assert len(dec) > 50
    e_r1, e_b, ap = [], [], []
    for p, kind, lab in zip(dec.p, dec.label_kind, dec.label):
        pid = int(p)
        y = int(kind in ("xix", "sob"))
        cited = {int(x) for x in lab if str(x).isdigit()}
        lf = ov.get(pid, Leaf(pid, dp))
        e_r1.append(e_micro(lf, y, cited))
        e_b.append(e_micro(Leaf(pid, bp), y, cited))
        if y:
            ap.append(1.0 if lf.earlier and lf.earlier[0] in cited else 0.0)
    assert np.mean(e_r1) < 0.8 * np.mean(e_b)
    assert np.mean(ap) > 0.5        # the cited mark is usually ranked first on this easy archive


def _load_replay():
    path = os.path.join(os.path.dirname(__file__), "..", "audit", "replay.py")
    if not os.path.exists(path):
        pytest.skip("audit/replay.py not present")
    import sys
    saved = list(sys.path)
    try:
        spec = importlib.util.spec_from_file_location("audit_replay", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)      # replay.py puts audit/ on sys.path for its phonetic module
    finally:
        sys.path[:] = saved
    return mod


def test_port_matches_audit_candidates_and_pair_features(archive):
    """Same register and indexes: the ported retrieval and pair features equal audit/replay.py's."""
    rp = _load_replay()
    _, full, _ = archive
    reg_full, cited_hist, alt = build_register_full(full)
    w = LAST          # every record public: the as-of masks are no-ops, as in the audit's view
    V = _AsOf([reg_full, cited_hist, alt], w)
    reg = pd.DataFrame({"name": V.name, "compact": V.compact, "cls": list(V.cls), "p": V.p})
    it = pd.read_parquet(os.path.join(full, "items.parquet")).sample(60, random_state=1).reset_index(drop=True)
    ref = rp.candidates(it, V.regmask, V.tix, V.tok_index, V.phon_index, V.comp_index, 200)
    from clearance.miner.forecast_r1 import NATUNK, _item_cls
    from clearance.miner import register as R
    cls = [_item_cls(a, b) for a, b in zip(it.nice, it.nac)]
    mine = V.candidates(it.name.tolist(), np.array([R.class_mask(c) | NATUNK for c in cls], dtype=np.int64), 200)
    assert set(ref) == set(mine)
    prior = {("01", "01"): -0.5, ("02", "03"): -2.0}
    for i in ref:
        assert np.array_equal(np.sort(ref[i]), np.sort(mine[i]))
        ids = mine[i]
        Fr = rp.pair_features(it.name[i], cls[i], ids, reg, V.tix, V.df_tok, V.n_reg, prior, V.cite_issues, w + 1)
        Fm = V.pair_features(it.name[i], cls[i], ids, prior, w)
        np.testing.assert_allclose(Fr, Fm, rtol=1e-6, atol=1e-6)


def make_open(A, seed=5):
    """A synthetic open-data snapshot: most earlier marks (some dead, some nameless, some with only a grant
    date), applications, and marks the gazette archive never published."""
    rng = np.random.default_rng(seed)
    rows = []
    mk = A["marks"].drop_duplicates("p")
    for p, n, nm, nice in zip(mk.p, mk.n, mk.name, mk.nice):
        if rng.random() < 0.3:
            continue
        pub = _date(int(n) - int(rng.integers(0, 30)))
        dead = rng.random() < 0.15
        rows.append(dict(p=p, name=(None if rng.random() < 0.05 else nm), dep=_date(int(n) - 40),
                         pub_date=(None if rng.random() < 0.1 else pub), grant_date=_date(int(n) + 20),
                         vig_date=("2019-01-01" if dead else "2035-01-01"), ap="Nominativa", nat="Produto",
                         sit_code="X", sit_desc="Registro em vigor", nice=list(nice) or ["09"], nac=[]))
    for k in range(80):
        rows.append(dict(p=f"{600_000_000 + k:09d}", name=_word(rng).upper(), dep=_date(FIRST - 60),
                         pub_date=_date(int(rng.integers(FIRST - 20, LAST))), grant_date=None, vig_date=None,
                         ap="Mista", nat="Serviço", sit_code="Y", sit_desc="Pedido", nice=[f"{int(rng.integers(1, 7)):02d}"],
                         nac=(["25.10"] if k % 7 == 0 else [])))
    return pd.DataFrame(rows)


def test_slim_open_register_keeps_build_register_output(archive, tmp_path):
    from clearance.miner import register as R
    from clearance.miner.forecast_r1 import _slim_open
    A, full, _ = archive
    op = os.path.join(tmp_path, "open_register.parquet")
    make_open(A).to_parquet(op, index=False)
    db = _date(W - 52 - 26)
    slim = _slim_open(full, op, db, str(tmp_path))
    a, ca = R.build_register(full, op, db)
    b, cb = R.build_register(full, slim, db)
    pd.testing.assert_frame_equal(a, b)
    pd.testing.assert_frame_equal(ca, cb)
    # R1's open-register path end to end: leaves still valid
    f = small_r1(open_register=op, per_week=10)
    f.fit(full, W)
    q = QueueIndex(load_items(full, ["p", "pub_n", "merit_n", "arch_n", "madri", "ap"])).queue(W)
    dp, ov = f.forecast(q)
    assert f.stats["open_register"] == op and ov
    for lf in ov.values():
        lf.validate()


_ROOT_SCRIPT = """
import sys
sys.path.insert(0, sys.argv[1])
from clearance.miner.forecast_r1 import R1Forecaster
from clearance.miner.table import Table
from clearance.rpi.queue import QueueIndex, load_items
f = R1Forecaster(open_register=None, train_weeks=40, per_week=60, topk=4, head="all")
f.fit(sys.argv[2], int(sys.argv[3]))
q = QueueIndex(load_items(sys.argv[2])).queue(int(sys.argv[3]))
print("ROOT", Table.build_fast(int(sys.argv[3]), q, *f.forecast(q)).root.hex())
"""


def test_same_root_whatever_the_string_hash_seed(archive):
    """A sealed week can be recomputed: text sets iterate in a different order in every Python process, and
    with a small top-k many candidates tie at the cut."""
    import subprocess
    import sys
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    d = archive[1] if isinstance(archive, tuple) else archive
    roots = set()
    for seed in ("1", "2", "3"):
        r = subprocess.run([sys.executable, "-c", _ROOT_SCRIPT, repo, str(d), str(W)], capture_output=True, text=True,
                           env={**os.environ, "PYTHONHASHSEED": seed})
        assert r.returncode == 0, r.stderr[-2000:]
        roots.add(r.stdout.split("ROOT ")[1].split()[0])
    assert len(roots) == 1
