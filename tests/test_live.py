"""Pure pieces of the live cycle: deadlines, genesis handling in reveals and scoring, payload limits."""
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from clearance import archive
from clearance.chain import Chain, TableCommitment, decode_payload, encode_payload, keychain_wallet
from clearance.miner.table import Table, reveals_for_issue
from clearance.protocol.leaf import Leaf
from clearance.rpi.queue import QueueIndex
from clearance.validator.scoring import MinerInputs, score_issue

RND = "cd" * 32


def test_deadline_is_saturday_0300_utc():
    ts = archive.deadline_ts("2026-12-22")        # RPI 2920, a Tuesday
    d = datetime.fromtimestamp(ts, tz=timezone.utc)
    assert (d.year, d.month, d.day, d.hour, d.minute, d.weekday()) == (2026, 12, 26, 3, 0, 5)


def test_payload_roundtrip_and_limits():
    c = TableCommitment(2920, bytes(range(32)), 649590, bytes(32), "https://example.org/clearance")
    s = encode_payload(c)
    assert decode_payload(s, 7) == TableCommitment(2920, bytes(range(32)), 649590, bytes(32),
                                                   "https://example.org/clearance", 7)
    with pytest.raises(ValueError):
        encode_payload(TableCommitment(1, bytes(32), 1, bytes(32), "https://x/" + "a" * 600))
    assert decode_payload("CLR2|1|00|1|00|x") is None
    b = TableCommitment(2921, bytes(range(32)), 5, bytes(32), "https://m", bound=True)
    assert encode_payload(b).startswith("CLR2|2921|") and decode_payload(encode_payload(b)) == b


def test_keychain_wallet_passes_objects_through():
    w = object()
    assert keychain_wallet(w) is w


def test_a_wallet_in_another_folder_is_found_and_signs(tmp_path, monkeypatch):
    import bittensor as bt

    from clearance import chain
    from clearance.miner import run
    w = bt.Wallet("test-only", "miner", path=str(tmp_path / "keys"))
    w.create_new_hotkey(use_password=False, overwrite=True, suppress=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    args = ["--data", str(tmp_path / "d"), "--netuid", "756", "--wallet", "test-only", "--hotkey", "miner", "--genesis-week", "2920",
            "--mirror-url", "https://m", "--mirror-dir", str(tmp_path / "m"), "--wallet-path", "~/keys"]
    m = run.Miner(run.parser().parse_args(args))
    assert m.hotkey_ss58 == w.hotkey.ss58_address
    assert run.Miner(run.parser().parse_args(args[:-2])).hotkey_ss58 == "test-only/miner"     # not in the usual folder

    used = []
    monkeypatch.setattr(chain, "keychain_wallet", lambda spec, path=None: used.append((spec, path)))
    m.chain.dry_run, m.chain._sub = False, type("Sub", (), {"execute": lambda self, intent, wallet: None})()
    m.chain.commit_table(m.wallet, TableCommitment(2921, bytes(32), 5, bytes(32), "https://m", bound=True))
    assert used == [("test-only/miner", str(tmp_path / "keys"))]


def test_genesis_limits_reveals_and_scoring():
    pids = np.arange(900_000_001, 900_000_201, dtype=np.int64)
    it = pd.DataFrame({"pid": pids, "pub_n": 100, "merit_n": np.where(pids % 2 == 0, 130, np.nan),
                       "arch_n": np.nan, "madri": None, "ap": "Nominativa"})
    qi = QueueIndex(it)
    genesis = 127
    tables = {w: Table.build(w, qi.queue(w), lambda p: Leaf(p, 500)) for w in range(genesis, 130)}
    dec = it[it.merit_n == 130]
    recs = reveals_for_issue(130, zip(dec.pid.tolist(), dec.pub_n.tolist()), RND, tables, genesis=genesis)
    assert len(recs) == len(dec) and {r["w"] for r in recs} <= {127, 128, 129}
    scored = pd.DataFrame({"pid": dec.pid, "pub_n": dec.pub_n, "y": 0, "cited": [frozenset()] * len(dec)})
    m = MinerInputs("hk", {w: t.commitment("https://m/", "hk") for w, t in tables.items()},
                    {w: True for w in tables}, {(int(r["p"]), int(r["w"])): r for r in recs})
    res = score_issue(130, scored, qi, RND, [m], genesis=genesis)
    assert len(res) == len(dec) and all(not s.gate_fail for s in res)
    assert all(s.errors["hk"] == 250_000 for s in res)   # p = 0.5, y = 0: (0.5)^2 in micro-units


def test_raw_field_bytes_accepts_text_and_hex():
    from clearance.chain import raw_field_bytes
    assert raw_field_bytes("CLR1|2915|ab") == b"CLR1|2915|ab"
    assert raw_field_bytes("0x434c5231") == b"CLR1"
    assert raw_field_bytes("0xnot-hex") == b"0xnot-hex"


def test_sdk_commitment_decoder_patch_reads_text_payload():
    from clearance.chain import TableCommitment, _patch_sdk_commitment_decoder, decode_payload, encode_payload
    from bittensor.reads import identity
    _patch_sdk_commitment_decoder()
    c = TableCommitment(2915, bytes(range(32)), 661743, bytes(32), "http://127.0.0.1:8765/miner1")
    s = encode_payload(c)
    fields = [{"Raw64": s[:64]}, {"Raw128": s[64:]}]
    text = identity._decode_commitment_data(fields)
    assert text == s
    got = decode_payload(text, 7)
    assert got.root == c.root and got.n == c.n and got.week == 2915
    assert identity._decode_commitment_data([{"Raw4": "0x434c5231"}]) == "CLR1"


def test_check_drand_beacon():
    import hashlib
    import pytest
    from clearance.chain import check_drand_beacon
    sig = "ab" * 48
    good = {"round": 7, "signature": sig, "randomness": hashlib.sha256(bytes.fromhex(sig)).hexdigest()}
    assert check_drand_beacon(7, good) == good["randomness"]
    with pytest.raises(ValueError):
        check_drand_beacon(8, good)
    with pytest.raises(ValueError):
        check_drand_beacon(7, {**good, "randomness": "00" * 32})


def test_owner_head_is_scored_dethroned_and_stays_in_the_test():
    from clearance.validator.scoring import ItemScore
    from clearance.validator.state import CrownState
    owner, ch = "owner", "miner"
    st = CrownState(head=owner, owner_hotkeys={owner})
    st.register_commit(owner, 100)
    st.register_commit(ch, 100)
    n = 3000
    meta = {i: (f"agent{i % 50}", f"appl{i % 70}", str(i % 45 + 1)) for i in range(n)}
    items = [ItemScore(i, 100, {owner: 400_000, ch: 100_000}, {}) for i in range(n)]
    looks = st.on_issue(101, items, meta, "ab" * 32, [owner, ch])
    assert looks[ch]["items"] == n and looks[ch]["passed"]
    assert st.head == ch and [c.hotkey for c in st.crowns] == [ch]
    st.on_issue(102, items, meta, "cd" * 32, [owner, ch])
    assert st.head == ch and st.challengers[owner].entry_issue == 102


def _serve(routes):
    """A throwaway local HTTP server: routes maps path -> (status, body)."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            code, body = routes.get(self.path, (404, b""))
            self.send_response(code)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_http_fetch_says_why():
    import socket
    from clearance.archive import http_fetch
    srv, base = _serve({"/ok": (200, b"hi"), "/boom": (500, b""), "/big": (200, b"x" * 100)})
    try:
        assert http_fetch(f"{base}/ok", 10) == ("ok", b"hi")
        assert http_fetch(f"{base}/missing", 10) == ("absent", None)
        assert http_fetch(f"{base}/boom", 10) == ("unreachable", None)
        assert http_fetch(f"{base}/big", 10) == ("absent", None)
    finally:
        srv.shutdown()
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()                                   # nothing listens here now
    assert http_fetch(f"http://127.0.0.1:{port}/x", 10, timeout=2)[0] == "unreachable"


def test_fetch_reveals_status_retries_only_unreachable():
    import gzip
    import json
    from clearance.validator.run import fetch_reveals_status
    body = gzip.compress((json.dumps({"p": 5, "w": 2915, "x": 1}) + "\n").encode())
    srv, base = _serve({"/reveals/2916.jsonl.gz": (200, body), "/bad/reveals/2916.jsonl.gz": (503, b"")})
    try:
        st, got = fetch_reveals_status(base, 2916, attempts=2, wait=0)
        assert st == "ok" and (5, 2915) in got
        assert fetch_reveals_status(base, 2917, attempts=2, wait=0) == ("absent", {})
        assert fetch_reveals_status(f"{base}/bad", 2916, attempts=2, wait=0) == ("unreachable", {})
    finally:
        srv.shutdown()


def test_miner_state_saves_numpy_forecaster_stats(tmp_path):
    import json
    import numpy as np
    from clearance.miner.run import Miner
    m = Miner.__new__(Miner)
    m.chain = Chain(dry_run=False)
    m.sp = str(tmp_path / "state.json")
    m.st = {"sealed": {"2920": {"fit": {"n": np.int64(7), "rate": np.float32(0.5), "by_class": np.array([1, 2]),
                                        "seen": {3}}}}, "revealed": {}}
    m.save()
    assert json.load(open(m.sp))["sealed"]["2920"]["fit"] == {"n": 7, "rate": 0.5, "by_class": [1, 2], "seen": "{3}"}


def test_a_seal_does_not_use_the_connection_of_the_week_before(tmp_path, monkeypatch):
    """The SDK's client gives up for good after a long time offline; the miner idles for a week between seals."""
    from types import SimpleNamespace

    import bittensor as bt

    from clearance.miner import run

    class GaveUp:
        def execute(self, intent, wallet):
            raise ConnectionError("exhausted endpoint retries")

    class Fresh:
        def __init__(self, network):
            self.network = network

        def execute(self, intent, wallet):
            return SimpleNamespace(success=True)

    c = TableCommitment(2921, bytes(range(32)), 5, bytes(32), "https://m.example", bound=True)

    def build(fn, data, arg, week, path, *rest):
        open(path, "w").close()
        return c, {}

    monkeypatch.setattr(bt, "Subtensor", Fresh)
    monkeypatch.setattr(run, "in_child", build)
    monkeypatch.setattr(run, "hotkey_address", lambda *a: "5Test")
    monkeypatch.setattr("clearance.chain.keychain_wallet", lambda spec, *a: spec)
    m = run.Miner(run.parser().parse_args(["--data", str(tmp_path), "--netuid", "756", "--wallet", "w", "--hotkey", "h",
                                           "--genesis-week", "2920", "--mirror-url", "https://m.example",
                                           "--mirror-dir", str(tmp_path / "mirror"), "--deadline-shift-days", "100000", "--apply"]))
    m.dates = {2921: "2026-12-29"}
    m.chain._sub = GaveUp()
    assert m.seal(2921)["committed"] and "2921" in m.st["sealed"] and isinstance(m.chain._sub, Fresh)
