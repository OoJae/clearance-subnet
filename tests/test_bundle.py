"""The small archive must give the same queues, the same crown decisions and a stable content hash."""
import json
import os
import random

import numpy as np
import pandas as pd
import pytest

from clearance import bundle, verify
from clearance.protocol import crown as C
from clearance.rpi.queue import QueueIndex, load_items, scored_items


def table(n=400, seed=0):
    rng = random.Random(seed)
    agents = ["ZETA MARCAS LTDA", "Ávila & Cia", "abc marcas", "_x agente", "1º Ofício", "", None, "ANA", "ana", "Ç"]
    rows = []
    for i in range(n):
        merit = rng.choice([None, None, 98, 99, 101, 102, 103])
        rows.append({"p": f"{900000000 + i * 7:09d}", "pub_n": rng.choice([90, 95, 99, 101, None]), "merit_n": merit,
                     "arch_n": rng.choice([None, None, None, 97, 102]), "madri": rng.choice([None, None, None, "123"]),
                     "ap": rng.choice(["Nominativa", "Mista", "Figurativa"]), "label_kind": rng.choice(["xix", "sob", "def"]) if merit else None,
                     "label": ["900000000"] if merit else None, "eligible": bool(merit) and rng.random() < .8,
                     "proc_dec": rng.choice(agents) if merit else None, "tit_dec": rng.choice(agents) if merit else None,
                     "nice": [str(rng.randint(1, 45)), "35"], "name": f"NOME {i}"})
    d = pd.DataFrame(rows)
    for c in ("pub_n", "merit_n", "arch_n"):
        d[c] = d[c].astype("Int32")
    return d


@pytest.fixture
def archive_dir(tmp_path):
    t = tmp_path / "data" / "tables"
    t.mkdir(parents=True)
    table().to_parquet(t / "items.parquet", index=False)
    pd.DataFrame({"n": range(95, 104), "date": [f"2026-01-{d:02d}" for d in range(1, 10)],
                  "zip_sha256": ["ab" * 32] * 9}).to_parquet(t / "issues.parquet", index=False)
    return tmp_path


def test_same_queues_and_scored_items_without_names(archive_dir):
    m = bundle.build(str(archive_dir / "data"), str(archive_dir / "out"), 100)
    full = load_items(str(archive_dir / "data" / "tables"))
    small = load_items(str(archive_dir / "out" / "tables"))
    assert small.name.isna().all() and set(m["queues"]) == {"100", "101", "102", "103"}
    for w in (100, 101, 102, 103):
        assert np.array_equal(QueueIndex(full).queue(w), QueueIndex(small).queue(w))
    for n in (101, 102, 103):
        a, b = scored_items(full, n), scored_items(small, n)
        assert a.pid.tolist() == b.pid.tolist() and a.y.tolist() == b.y.tolist() and a.cited.tolist() == b.cited.tolist()
        assert a.nice1.tolist() == b.nice1.tolist() and [bool(x) for x in a.agent] == [bool(x) for x in b.agent]
    raw = "".join(map(str, small.proc_dec.dropna().tolist() + small.tit_dec.dropna().tolist()))
    assert "MARCAS" not in raw and "ANA" not in raw


def test_crown_looks_are_identical_with_codes(archive_dir):
    bundle.build(str(archive_dir / "data"), str(archive_dir / "out"), 100)
    rng = random.Random(1)
    e = {}
    looks = []
    for t in ("data", "out"):
        s = scored_items(load_items(str(archive_dir / t / "tables")), 101)
        its = [C.Item(int(r.pid), r.agent, r.applicant, r.nice1,
                      *e.setdefault(int(r.pid), (rng.randint(300_000, 600_000), rng.randint(200_000, 400_000)))) for r in s.itertuples()]
        looks.append((len(its), C.look(its, 12, 12, "ab" * 32, "x")))
    (n0, a), (n1, b) = looks
    assert n0 == n1 > 20
    assert (a.passed, a.worst_below, a.d_lcb, a.worst_group[0]) == (b.passed, b.worst_below, b.d_lcb, b.worst_group[0])


def test_codes_keep_the_place_of_items_without_an_agent():
    names = ["ZETA", "ana", "_x", "Ávila", "1", "_a"]
    codes = bundle.order_codes(pd.Series(names))
    keys = names + ["_item900000001", "_item900000002"]
    assert [codes.get(k, k) for k in sorted(keys)] == sorted(codes.get(k, k) for k in keys)
    with pytest.raises(ValueError):
        bundle.order_codes(pd.Series(["_item1"]))


def test_content_hash_is_about_values(archive_dir):
    a = bundle.build(str(archive_dir / "data"), str(archive_dir / "a"), 100)
    b = bundle.build(str(archive_dir / "data"), str(archive_dir / "b"), 100)
    assert a["content_sha256"] == b["content_sha256"] and verify.bundle_matches(str(archive_dir / "a"), a)
    p = archive_dir / "a" / "tables" / "items.parquet"
    d = pd.read_parquet(p)
    d.to_parquet(p, index=False, compression="gzip")
    assert verify.bundle_matches(str(archive_dir / "a"), a)
    i = d.index[d.merit_n.notna()][0]
    d.loc[i, "label_kind"] = "def" if d.loc[i, "label_kind"] != "def" else "xix"
    d.to_parquet(p, index=False)
    assert not verify.bundle_matches(str(archive_dir / "a"), a)


def test_fetch_published(archive_dir, tmp_path):
    arch = tmp_path / "arch"
    arch.mkdir()
    (arch / "issue101.json").write_text(json.dumps({"issue": 101}))
    m = bundle.build(str(archive_dir / "data"), str(archive_dir / "out"), 100, str(arch))
    dest = tmp_path / "dest"
    dest.mkdir()
    got = verify.fetch_published((archive_dir / "out").as_uri(), str(dest))
    assert got == json.loads(json.dumps(m)) and got["archived_issues"] == [101]
    assert verify.load_archive(os.path.join(dest, "archive")) == [{"issue": 101}]
