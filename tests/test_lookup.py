"""The lookup page: what its data files hold, what they must never hold, and that its own proof check agrees with ours."""
import base64
import gzip
import json
import os
import random
import shutil
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "page")
sys.path.insert(0, PAGE)
import lookup  # noqa: E402
import proof  # noqa: E402

from clearance.miner.table import Table, write_reveals  # noqa: E402
from clearance.protocol.leaf import Leaf  # noqa: E402
from clearance.protocol.merkle import bind_root, verify_leaf  # noqa: E402
from clearance.rpi.queue import QueueIndex, queue_hash  # noqa: E402

HK, N, G = "5DDNVKYKCDHczfwMGi9b3ChXPcxe3ub3H6R5Nxr9VtQwBs6r", 111, 110


@pytest.fixture(params=[int, str], ids=["kept by the validator", "a miner's file"])
def world(tmp_path, request):
    """600 applications: a third decided in gazette 111, one closed, one opposed, one with a question, the rest waiting."""
    p = [f"{930000001 + i}" for i in range(600)]
    items = pd.DataFrame({"p": p, "pub_n": [100] * 599 + [111], "merit_n": [N if i % 3 == 0 else None for i in range(600)], "arch_n": [N if i == 1 else None for i in range(600)],
                          "madri": None, "ap": ["Mista"] * 600, "opp_n": [102 if i in (3, 4) else None for i in range(600)], "n136": [109 if i == 5 else None for i in range(600)],
                          "label_kind": [(["xix", "none"][i % 2]) if i % 3 == 0 else None for i in range(600)], "label": [["900000001", "x"] if i % 6 == 0 else None for i in range(600)]})
    t, b = tmp_path / "data" / "tables", tmp_path / "bundle"
    t.mkdir(parents=True)
    (b / "archive").mkdir(parents=True)
    items.to_parquet(t / "items.parquet")
    pd.DataFrame({"n": range(100, N + 1), "date": pd.date_range("2024-01-02", periods=12, freq="7D").strftime("%Y-%m-%d")}).to_parquet(t / "issues.parquet")
    pd.DataFrame([{"p": x, "n": 100, "name": name, "nice": ["35"], "tit": "THE OWNER LTDA"} for x, name in [(p[0], "First <b>mark</b>"), (p[2], "Waiting mark"), ("900000001", "Cited mark"), ("900000002", "Other mark")]]).to_parquet(t / "marks.parquet")
    pd.DataFrame([{"p": "900000001", "name": "Cited mark", "nice": ["35"], "sit_desc": "Registro de marca em vigor"}]).to_parquet(t / "open_register.parquet")
    q = QueueIndex(items.assign(pid=items.p.astype(np.int64))).queue(G)
    table = Table.build(G, q, lambda pid: Leaf(pid, 100 + pid % 800, (900000001, 900000002) if pid % 2 else (900000002,)))
    reveals = [table.reveal(int(x)) for x in items.p[items.merit_n == N]]
    write_reveals(str(b / "kept" / HK / "reveals" / f"{N}.jsonl.gz"), [{**r, "p": request.param(r["p"])} for r in reveals])
    rec = {"issue": N, "head": HK, "genesis_week": G, "randomness": "cd" * 32, "drand_round": 5,
           "commitments": {HK: {str(G): [G, bind_root(table.root, HK).hex(), len(q), queue_hash(q).hex(), "https://m", 77, True]}}}
    (b / "archive" / f"issue{N}.json").write_text(json.dumps(rec))
    (b / "bundle.json").write_text("{}")
    return SimpleNamespace(items=items, table=table, bundle=str(b), out=str(tmp_path / "out"), rec=rec,
                           args=SimpleNamespace(out=str(tmp_path / "out"), bundle=str(b), data=str(tmp_path / "data"), reveals=None, hotkey=None, network="test", netuid=None))


def files(out):
    return {os.path.relpath(os.path.join(d, f), out): open(os.path.join(d, f), "rb").read() for d, _, fs in os.walk(out) for f in fs}


def test_every_application_is_found_with_its_state(world):
    M = lookup.data(world.args)
    got = {}
    for x in range(256):
        rec = np.fromfile(os.path.join(world.out, "lookup", "i", f"{x:02x}.bin"), lookup.RECORD)
        assert (rec["p"] % 256 == x).all() and (np.diff(rec["p"].astype(int)) > 0).all()
        got.update({f"{r['p']:09d}": r for r in rec})
    assert lookup.RECORD.itemsize == 15 and set(got) == set(world.items.p)
    flags = lambda i: int(got[f"{930000001 + i}"]["flags"])      # noqa: E731
    assert flags(0) == 4 + 16 * 2 and flags(9) == 4 + 16 and flags(1) == 2 and flags(3) == 1 + 4 + 16 and flags(4) == 1 and flags(2) == 0
    assert got["930000006"]["asked"] == 109 and got["930000001"]["end"] == N and got["930000003"]["end"] == 0
    assert got["930000003"]["pos"] == 2 == world.table.index(930000003) and got["930000600"]["pos"] == lookup.NOWHERE              # published after the table
    assert M["table"] == {"week": G, "n": 599, "block": 77} and M["counts"] == {"waiting": 399, "opened": 200} and len(M["examples"]) == 4


def test_no_forecast_of_a_waiting_application_gets_out(world):
    M = lookup.data(world.args)
    pages = "".join(lookup.page(M, lang) for lang in ("en", "pt"))
    everything = files(world.out)
    rows = {p: (n, r) for n, x in everything.items() if n.endswith(".json") for p, r in json.loads(x)["r"].items()}
    assert set(rows) == set(world.items.p[world.items.merit_n == N])
    for p in world.items.p[world.items.merit_n.isna()]:
        leaf = world.table.reveal(int(p))
        assert leaf is None or not any(leaf["leaf"].encode() in x for x in everything.values()) and leaf["leaf"] not in pages
    text = b"".join(everything.values()).decode("latin1") + pages
    assert "OWNER" not in text and "Waiting mark" not in text and "Cited mark" in text                                             # and no applicant either
    p, (_, (i, w, leaf, path, cited)) = next(iter(rows.items()))
    raw = base64.b64decode(path)
    assert verify_leaf(bytes.fromhex(leaf), i, 599, [raw[k:k + 32] for k in range(0, len(raw), 32)], bytes.fromhex(M["seals"][HK][w][0]), HK)


@pytest.mark.parametrize("bound", [True, False])
def test_the_proof_page_finds_its_rows_in_what_the_validator_kept(world, bound):
    os.makedirs(os.path.join(world.bundle, "tables"))
    world.items.assign(eligible=True, nice=[["35"]] * 600, label=[x or [] for x in world.items.label]).to_parquet(os.path.join(world.bundle, "tables", "items.parquet"))
    seal = world.rec["commitments"][HK][str(G)]
    seal[1], seal[6] = (bind_root(world.table.root, HK) if bound else world.table.root).hex(), bound
    rows, got = proof.rows(world.bundle, N, HK, world.rec)
    assert [r["short"] for r in rows] == ["refused"] * 3 + ["approved"] * 3 and got == [G, seal[1], 599, 77, bound]
    assert all(r["marks"] and type(r["p"]) is str and len(r["p"]) == 9 for r in rows)


def test_a_row_that_does_not_open_the_seal_stops_the_build(world):
    path = os.path.join(world.bundle, "kept", HK, "reveals", f"{N}.jsonl.gz")
    rows = [json.loads(x) for x in gzip.open(path, "rt")]
    rows[0]["leaf"] = Leaf(int(rows[0]["p"]), 5).to_bytes().hex()
    write_reveals(path, rows)
    with pytest.raises(SystemExit, match="does not lead"):
        lookup.data(world.args)


def test_a_name_is_left_out_on_request(world, monkeypatch):
    real = lookup.load
    monkeypatch.setattr(lookup, "load", lambda name, default=None: ["900000001"] if name == "hide.json" else real(name, default))
    lookup.data(world.args)
    text = b"".join(files(world.out).values())
    assert b"Cited mark" not in text and b"Other mark" in text


def test_the_page_says_we_so_it_shows_our_model_whoever_leads(world):
    with open(os.path.join(world.bundle, "archive", f"issue{N}.json"), "w", encoding="utf-8") as f:
        json.dump({**world.rec, "head": "SOMEBODY"}, f)
    assert set(lookup.data(world.args)["issues"].values()) == {HK}


def test_the_page_is_safe_and_hidden_from_search_engines(world):
    M = lookup.data(world.args)
    for lang in ("en", "pt"):
        s = lookup.page({**M, "examples": ["</script><script>alert(1)</script>"]}, lang).split('id="meta">')[1]
        assert "</script><script>alert" not in s.split("</script>")[0]
        assert '<meta name="robots" content="noindex">' in lookup.page(M, lang) and "innerHTML" not in lookup.page(M, lang)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_browser_check_agrees_with_ours():
    js = open(os.path.join(PAGE, "lookup.js"), encoding="utf-8").read()
    part = js[js.index("function unleaf"):js.index("function known")]
    rng, cases = random.Random(3), []
    for n in (1, 2, 3, 7, 64, 100, 257):
        q = np.array(sorted(rng.sample(range(900000000, 999999999), n)))
        t = Table.build(9, q, lambda pid: Leaf(pid, rng.randrange(1001), tuple(rng.sample(range(1, 900000000), rng.randrange(11)))))
        for i in {0, n // 2, n - 1}:
            r = t.reveal(int(q[i]))
            lf = Leaf.from_bytes(bytes.fromhex(r["leaf"]))
            cases += [[r["leaf"], r["i"], n, r["path"], HK, True, bind_root(t.root, HK).hex(), lf.p_conflict, [f"{e:09d}" for e in lf.earlier]],
                      [r["leaf"], r["i"], n, r["path"], HK, False, t.root.hex(), lf.p_conflict, [f"{e:09d}" for e in lf.earlier]],
                      [r["leaf"], r["i"], n + 200, r["path"], HK, True, None, lf.p_conflict, [f"{e:09d}" for e in lf.earlier]]]
    code = ("var K=[],H0=[];function p9(n){return ('00000000'+n).slice(-9)}" + lookup.HASH + part + "var C=" + json.dumps(cases) + """;
      C.forEach(function(c,k){var got=sealOf(c[0],c[1],c[2],c[3],c[4],c[5]),lf=unleaf(c[0]);if(c[6]?got!==c[6]:false)throw new Error('seal '+k);
        if(Math.round(lf.risk*1000)!==c[7]||JSON.stringify(lf.marks)!==JSON.stringify(c[8]))throw new Error('leaf '+k)});
      [null,5,'','zz','00000000000000000000','434c3137000001000b',C[0][0]+'00',C[0][0].toUpperCase()+'G'].forEach(function(x){if(unleaf(x)!==null)throw new Error('odd '+x)});console.log('ok '+C.length)""")
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.stdout.startswith("ok"), r.stderr[-800:]
