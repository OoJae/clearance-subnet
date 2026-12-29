"""Hostile miners. Whatever one of them puts in its file, at its address or on chain, it loses its own items and nobody
else does. And trouble on the validator's side (its chain node, its own line) is never held against a miner."""
import argparse
import contextlib
import copy
import gzip
import http.server
import json
import os
import random
import shutil
import socket
import threading
import time
import tracemalloc
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from clearance import archive, bundle, download, report, verify
from clearance.chain import Chain, TableCommitment, channel_for, decode_payload, encode_payload
from clearance.miner.table import Table, reveals_for_issue
from clearance.protocol.leaf import Leaf
from clearance.protocol.score import E_MISSING
from clearance.rpi.queue import QueueIndex, load_items, scored_items
from clearance.validator import run
from clearance.validator.scoring import ItemScore, MinerInputs, miner_result, score_issue
from clearance.validator.state import CrownState

RND, G, N = "ab" * 32, 110, 113                 # randomness, genesis week, the issue scored
WEEKS, ITEMS = range(G, N), 800
WORST = {"G1_late", "no_commitment", "missing_reveal", "G3_proof", "G4_leaf"}


# ---------------------------------------------------------------- servers
@contextlib.contextmanager
def _serve(routes):
    """A throwaway local HTTP server: routes maps path -> (status, body) or (status, body, headers). It counts requests."""
    asked = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            code, body, *head = routes.get(self.path, (404, b""))
            self.send_response(code)
            for k, v in {"Content-Length": str(len(body)), **(head[0] if head else {})}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, args=(.01,), daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}", asked
    finally:
        srv.shutdown()
        srv.server_close()


@contextlib.contextmanager
def _raw(first, forever=b"", pause=0.0, most=200):
    """A server that answers anything with `first`, then sends `forever` up to `most` times. It lists the bytes sent."""
    s, sent = socket.socket(), []
    s.bind(("127.0.0.1", 0))
    s.listen(8)

    def one(c):
        n = 0
        try:
            c.recv(4096)
            c.sendall(first)
            for _ in range(most):
                c.sendall(forever)
                n += len(forever)
                threading.Event().wait(pause)          # some tests do away with time.sleep
        except OSError:
            pass
        sent.append(n)
        c.close()

    def accept():
        with contextlib.suppress(OSError):
            while True:
                threading.Thread(target=one, args=(s.accept()[0],), daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{s.getsockname()[1]}", sent
    finally:
        s.close()


# ---------------------------------------------------------------- reveal files
def _gz(*lines):
    return gzip.compress(b"".join((x if isinstance(x, bytes) else json.dumps(x).encode()) + b"\n" for x in lines), 1)


GOOD = {"p": "900000001", "w": 110, "i": 0, "leaf": "00" * 10, "path": ["11" * 32]}
UNREADABLE = {
    "empty": b"", "not gzip": b"<html>not here</html>", "cut off": _gz(GOOD, GOOD)[:-9], "cut in the header": _gz(GOOD)[:5],
    "corrupt": gzip.compress(b"")[:10] + b"\xff" * 40, "wrong checksum": _gz(GOOD)[:-8] + b"\0" * 8, "junk behind it": _gz(GOOD) + b"junk",
    "infinite application": _gz(b'{"p":Infinity,"w":110}'), "nested": _gz(b"[" * 200_000), "nested, short": _gz(b'{"p":' * 3000)}


@pytest.mark.parametrize("raw", UNREADABLE.values(), ids=UNREADABLE)
def test_a_file_that_cannot_be_read_reveals_nothing(raw):
    assert run.parse_reveals(raw) == {}


def test_a_bomb_is_never_unpacked_whole(monkeypatch):
    zeros, blank = gzip.compress(b"0" * (30 << 20), 1), gzip.compress(b"\n" * 6000, 1)
    monkeypatch.setattr(run, "MAX_UNPACKED", 20 << 20)
    monkeypatch.setattr(run, "MAX_LINES", 5000)
    tracemalloc.start()
    assert run.parse_reveals(_gz(GOOD) + zeros) == {} and run.parse_reveals(_gz(GOOD) + blank) == {}
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 2 << 20


def test_odd_lines_do_not_spoil_the_good_ones(monkeypatch):
    monkeypatch.setattr(run, "MAX_LINE", 2000)
    odd = [b"", b"null", b"7", b'"p"', b"[1,2]", b"{}", b"{", b"\xff\xfe\x00", b'{"p":NaN,"w":110}', b'{"p":1e999,"w":110}', b'{"p":[],"w":{}}',
           b'{"p":"9' + b"0" * 1900 + b'x","w":110}', b'{"p":' + b"9" * 1900 + b',"w":-1}', b"x" * 7000, b" " * 1999 + b'{"p":"900000001","w":110,"i":9}']
    late = {**GOOD, "p": 900000002, "extra": "x" * 500}
    got = run.parse_reveals(_gz(*odd, {**GOOD, "i": 5}, *odd, GOOD, late, *odd))
    assert got[(900000001, 110)] == {k: GOOD[k] for k in ("i", "leaf", "path")}            # the last of several counts
    assert got[(900000002, 110)] == got[(900000001, 110)]                                  # and only what scoring reads is kept
    assert run.parse_reveals(gzip.compress(json.dumps(GOOD).encode()))                     # no newline at the end


def test_only_the_scored_applications_are_kept():
    many = [{**GOOD, "p": 900000001 + i} for i in range(50)]
    want = {(900000003, 110), (900000004, 111), (1, 1)}
    assert set(run.parse_reveals(_gz(*many), want)) == {(900000003, 110)}


ODD_FIELDS = [{"i": float("inf")}, {"i": float("nan")}, {"i": -1}, {"i": 10 ** 400}, {"i": None}, {"i": [0]}, {"i": "x"}, {"leaf": None}, {"leaf": 5},
              {"leaf": "zz"}, {"leaf": "\u0661" * 20}, {"leaf": "00" * 5000}, {"path": None}, {"path": "11" * 32}, {"path": {"a": 1}}, {"path": [1, 2]},
              {"path": [None]}, {"path": ["11"]}, {"path": [["11" * 32]]}, {"path": ["11" * 32] * 5000}, {"path": []}]


def test_a_hostile_record_costs_only_its_own_item():
    it = pd.DataFrame({"pid": np.arange(900000001, 900000101), "pub_n": 100, "merit_n": N, "arch_n": np.nan, "madri": None, "ap": "Mista"})
    qi = QueueIndex(it)
    scored = pd.DataFrame({"pid": it.pid, "pub_n": 100, "y": it.pid % 2, "cited": [frozenset()] * 100})
    t = {w: Table.build(w, qi.queue(w), lambda p: Leaf(p, 400)) for w in WEEKS}
    good = {(int(r["p"]), r["w"]): r for r in reveals_for_issue(N, zip(it.pid.tolist(), it.pub_n), RND, t, genesis=G)}
    bad = {k: {**r, **change} for (k, r), change in zip(good.items(), ODD_FIELDS + [{"i": True}, {"i": "0"}])}
    seals = {hk: ({w: x.commitment("https://m", hk) for w, x in t.items()}, dict.fromkeys(t, True)) for hk in ("good", "bad", "file")}
    file = run.parse_reveals(_gz(*(({"p": k[0], "w": k[1], **r}) for k, r in {**good, **bad}.items())))
    res = score_issue(N, scored, qi, RND, [MinerInputs("good", *seals["good"], good), MinerInputs("bad", *seals["bad"], {**good, **bad}),
                                           MinerInputs("file", *seals["file"], file)], genesis=G)
    assert len(res) == 100 and not any("good" in s.gate_fail for s in res)
    assert {s.pid for s in res if "bad" in s.gate_fail} == {s.pid for s in res if "file" in s.gate_fail} == {p for p, _ in bad}
    assert {s.gate_fail["bad"] for s in res if "bad" in s.gate_fail} == {"G3_proof", "G4_leaf"}
    assert all(s.errors["bad"] == s.errors["file"] == (E_MISSING[s.pid % 2] if s.gate_fail else s.errors["good"]) for s in res)


# ---------------------------------------------------------------- addresses and servers
OK = b"HTTP/1.1 200 OK\r\n"
CHUNKED = OK + b"Transfer-Encoding: chunked\r\n\r\n"


@pytest.mark.parametrize("first, forever", [
    (b"", b"H"), (OK + b"X: ", b"a"), (b"", b"HTTP/1.1 100 Continue\r\n\r\n"), (OK + b"Content-Length: 99999\r\n\r\n", b"a"),
    (OK + b"\r\n", b"a"), (CHUNKED, b"1\r\na\r\n"), (CHUNKED + b"0\r\n", b"A: b\r\n"), (b"", b"")],
    ids=["status line", "header", "100 continue", "body", "body without length", "chunks", "trailers", "silence"])
def test_a_mirror_that_dribbles_is_cut_off(first, forever):
    with _raw(first, forever, .02) as (base, _):
        t = time.monotonic()
        assert archive.http_fetch(base, 1 << 20, total=.2) == ("unreachable", None)
        assert time.monotonic() - t < 2


@pytest.mark.parametrize("first", [CHUNKED + b"-1\r\n", OK + b"\r\n", b"HTTP/1.1 302 Found\r\nLocation: /\r\n\r\n", b"HTTP/1.1 404 No\r\n\r\n"],
                         ids=["chunk size -1", "no length", "redirect", "error page"])
def test_an_endless_answer_never_gets_past_the_size_limit(first):
    with _raw(first, b"\0" * (1 << 20), most=100) as (base, sent):
        assert archive.http_fetch(base, 1 << 20, total=20)[1] is None
        for _ in range(100):
            if sent:
                break
            time.sleep(.02)
        assert sent and max(sent) < 40 << 20                      # what the sockets hold, not the 100 MB on offer


def test_where_a_mirror_may_point(tmp_path):
    os.makedirs(tmp_path / "reveals")
    (tmp_path / "reveals" / f"{N}.jsonl.gz").write_bytes(_gz(GOOD))
    file = tmp_path.as_uri()
    with _serve({f"/ok/reveals/{N}.jsonl.gz": (200, _gz(GOOD)), f"/moved/reveals/{N}.jsonl.gz": (302, b"", {"Location": f"/ok/reveals/{N}.jsonl.gz"}),
                 f"/file/reveals/{N}.jsonl.gz": (302, b"", {"Location": f"{file}/reveals/{N}.jsonl.gz"}),
                 f"/loop/reveals/{N}.jsonl.gz": (302, b"", {"Location": f"/loop/reveals/{N}.jsonl.gz"}),
                 f"/short/reveals/{N}.jsonl.gz": (200, b"x", {"Content-Length": "5"}), f"/busy/reveals/{N}.jsonl.gz": (429, b"")}) as (base, _):
        def status(mirror, **kw):
            m = MinerInputs("hk", {110: SimpleNamespace(mirror=mirror)}, {110: True})
            got, seen = run.read_miner(m, N, **{"public": False, **kw})
            assert bool(got) == (seen[mirror][0] == "ok") == (seen[mirror][1] is not None)
            return seen[mirror][0]
        never = ["", " ", "hello", "//x", "http://", "http:///x", "http://[::1", "http://h:x", "https://a b", "http://\0", "http://x/\r\nHost: y", "ftp://127.0.0.1",
                 "data:,hi", file, file.upper(), "URL:" + file, "<" + file + ">", f"{base}/file", f"{base}/loop", f"{base}/none"]
        assert {a: status(a) for a in never} == dict.fromkeys(never, "absent")
        assert status(f"{base}/ok") == status(f"{base}/ok//") == status(f"{base}/moved") == "ok"
        assert status(f"{base}/ok", public=True) == "absent"      # nobody points a live validator at its own network
        assert status("https://m.example/a", copies={"https://m.example/a": file}, public=True) == "ok"      # a publisher's own copy
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(run.time, "sleep", lambda s: None)
            assert status(f"{base}/short") == status(f"{base}/busy") == "unreachable"


def test_a_private_address_in_another_notation_stays_private():
    private = ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "fd00::1", "fe80::1%en0", "::ffff:10.0.0.1", "64:ff9b::7f00:1", "64:ff9b::10.0.0.1", "2002:7f00:1::"]
    public = ["8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8", "64:ff9b::8.8.8.8", "198.18.0.7"]
    assert [x for x in private if not download.internal(x)] == [x for x in public if download.internal(x)] == []


def test_our_own_network_stays_closed_beside_a_proxy(monkeypatch):
    with _serve({"/x": (200, b"in")}) as (base, _), _serve({"http://m.example/x": (200, b"out")}) as (proxy, _):
        monkeypatch.setenv("no_proxy", "127.0.0.1")
        assert archive.http_fetch(f"{base}/x", 99, public=True) == ("absent", None)
        monkeypatch.setenv("http_proxy", proxy)
        assert archive.http_fetch(f"{base}/x", 99, public=True) == ("absent", None) and archive.http_fetch(f"{base}/x", 99) == ("ok", b"in")
        assert archive.http_fetch("http://m.example/x", 99, public=True) == ("ok", b"out")       # the proxy itself may be anywhere


# ---------------------------------------------------------------- on-chain data
PAYLOAD = f"CLR2|110|{'ab' * 32}|5|{'cd' * 32}|https://m.example/a"


def test_only_the_exact_payload_is_a_seal():
    c = decode_payload(PAYLOAD, 7)
    assert (c.week, c.n, c.mirror, c.block, c.bound) == (110, 5, "https://m.example/a", 7, True) and encode_payload(c) == PAYLOAD
    assert decode_payload(PAYLOAD[:-19] + "a|b\n\0").mirror == "a|b\n\0"
    f = PAYLOAD.split("|")
    odd = [None, 5, b"CLR2", "", "|||||", "0x" + PAYLOAD.encode().hex(), PAYLOAD.replace("CLR2", "CLR3"), "x" + PAYLOAD, "|".join(f[:5])]
    odd += ["|".join([*f[:k], v, *f[k + 1:]]) for k in (1, 3) for v in ("", "-5", "+5", " 5", "1_0", "5.0", "1e3", "\u0665", "9" * 11, "9" * 5000, "NaN")]
    odd += ["|".join([*f[:k], v, *f[k + 1:]]) for k in (2, 4) for v in ("", "ab" * 31, "ab" * 33, "ab " * 32, "zz" * 32, "\uff11" * 64)]
    assert [x for x in odd if decode_payload(x) is not None] == []


def test_the_sdk_hands_over_odd_on_chain_data_as_text():
    identity = pytest.importorskip("bittensor.reads.identity")
    from clearance.chain import _patch_sdk_commitment_decoder
    _patch_sdk_commitment_decoder()
    for fields in ([], [None], ["None"], [{"None": None}], [{"Raw0": ""}], [{"Raw3": "0xfffe00"}], [{"BigRaw": "0x"}], [{"Sha256": "0x" + "01" * 32}],
                   [{"TimelockEncrypted": {"encrypted": "0xff", "reveal_round": 7}}], ["ResetBondsFlag"], [{"Raw5": "0xzz"}, {"Raw2": "hi"}]):
        text = identity._decode_commitment_data(fields)
        assert isinstance(text, str) and decode_payload(text, 1) is None


class Node:
    """The chain as the SDK serves it. Reads named in `down` fail, and so do the times of blocks before `keeps`."""

    def __init__(self, *hotkeys):
        self.hotkeys, self.seals, self.times, self.down, self.keeps, self.now = list(hotkeys), {}, {}, set(), 0, None
        self.members = {}                     # block -> the hotkeys registered then
        self.past = []                        # (hotkey, channel, since which block, its seal or None)
        self.weights = {}                     # validator uid -> {miner uid: weight}

    def at(self, block):
        view = copy.copy(self)
        view.now = block
        return view

    def read(self, what, **kw):
        if what in self.down or what == "timestamp" and self.now < self.keeps:
            raise ConnectionError(f"{what}: the node does not answer")
        if what == "metagraph":
            at = self.now
            if at is None:                    # the head of the chain: a new block at every look, long after the deadlines
                at = max(self.members, default=10 ** 6) + 1
                self.members[at], self.times[at] = list(self.hotkeys), 4 * 10 ** 9
            return {"block": at, "hotkeys": self.members[at], "coldkeys": [f"cold {hk}" for hk in self.members[at]],
                    "owner_hotkey": "owner", "owner_coldkey": "cold owner"}
        if what == "timestamp":
            return {"block": self.now, "unix": self.times.get(self.now) or max(t for b, t in self.times.items() if b < self.now)}
        if what in ("weights", "timelocked_weight_commits"):
            return self.weights if what == "weights" else {}
        k = (kw["hotkey_ss58"], kw["channel"])
        got = self.seals.get(k) if self.now is None else next((s for *who, since, s in reversed(self.past) if tuple(who) == k and since <= self.now), None)
        return got and SimpleNamespace(data=got[0], block=got[1])

    def seal(self, hk, week, payload, block, when):
        self.seals[(hk, channel_for(week))], self.times[block] = (payload, block), when
        self.past.append((hk, channel_for(week), block, (payload, block)))

    def swap(self, old, new, block, when):
        """A swapped hotkey takes its seals along, and the chain keeps the blocks in which they were made."""
        self.hotkeys[self.hotkeys.index(old)], self.times[block] = new, when
        for (hk, ch), s in list(self.seals.items()):
            if hk == old:
                self.seals[new, ch] = self.seals.pop((hk, ch))
                self.past += [(old, ch, block, None), (new, ch, block, s)]


def test_chain_trouble_is_never_a_missing_seal(monkeypatch):
    node = Node("a", "b")
    monkeypatch.setattr(Chain, "sub", property(lambda self: node))
    node.seal("a", 110, PAYLOAD, 5, 1000)
    node.seal("b", 110, "CLR2|110|junk", 6, 1001)
    c = Chain("test", 1)
    assert c.read_table_commitment("a", 110).block == 5 and c.hotkeys() == {"a": 0, "b": 1}
    assert c.read_table_commitment("b", 110) is c.read_table_commitment("a", 111) is c.read_table_commitment("a", 126) is None
    node.down = {"channel_commitment"}
    with pytest.raises(ConnectionError):
        c.read_table_commitment("b", 110)
    node.hotkeys = []
    with pytest.raises(RuntimeError):
        c.hotkeys()


# ---------------------------------------------------------------- the whole weekly cycle
class World:
    """A tiny gazette archive, a chain and a web server with everybody's reveals, and the validator that scores them."""

    def __init__(self, tmp_path, monkeypatch, base, routes):
        self.D, self.base, self.routes, self.mp, self.block = str(tmp_path / "data"), base, routes, monkeypatch, 1000
        rng = random.Random(5)
        rows = [{"p": f"{900000001 + i}", "pub_n": 100, "merit_n": [N, N, N + 1, None][i % 4], "arch_n": None, "madri": None, "ap": "Mista",
                 "label_kind": ["xix", "def"][i % 3 > 0], "label": [str(800000001 + i % 9)] if i % 3 == 0 else None, "eligible": i % 4 < 3,
                 "proc_dec": f"AG{rng.randrange(12)}", "tit_dec": f"T{rng.randrange(4)}", "nice": [str(1 + i % 3)], "name": "X"} for i in range(ITEMS)]
        os.makedirs(os.path.join(self.D, "tables"))
        pd.DataFrame(rows).to_parquet(os.path.join(self.D, "tables", "items.parquet"))
        pd.DataFrame({"n": range(100, 115), "date": [f"2024-01-{d:02d}" for d in range(1, 16)], "zip_sha256": "00"}).to_parquet(
            os.path.join(self.D, "tables", "issues.parquet"))
        self.items, self.dates = load_items(os.path.join(self.D, "tables")), archive.issue_dates(self.D)
        self.qi, self.node = QueueIndex(self.items), Node()
        self.truth = {int(r.pid): (int(r.y), tuple(sorted(r.cited))) for n in (N, N + 1) for r in scored_items(self.items, n).itertuples()}
        self.shift = .001                     # a rehearsal: only there may mirrors be on this machine
        self.weights = []
        monkeypatch.setattr(archive, "update", lambda data: [])
        monkeypatch.setattr(run, "drand_randomness", lambda r: RND)
        monkeypatch.setattr(verify, "drand_randomness", lambda r: RND)
        monkeypatch.setattr(run, "our_line_works", lambda took: True)
        monkeypatch.setattr(verify, "internet_ok", lambda: True)
        monkeypatch.setattr(run.time, "sleep", lambda s: None)
        monkeypatch.setattr(Chain, "sub", property(lambda _: self.node))
        monkeypatch.setattr(Chain, "set_weights", lambda _, wallet, uids, wts: self.weights.append(dict(zip(uids, wts)))
                            or self.node.weights.update({0: self.weights[-1]}) or {"dry_run": True})

    def leaf(self, skill):
        """A forecast that is right about a conflict with probability `skill`."""
        rng = random.Random(skill)
        p = {pid: 850 * y + 50 if rng.random() < skill else 300 for pid, (y, _) in self.truth.items()}
        return lambda pid: Leaf(pid, p.get(pid, 300), self.truth.get(pid, (0, ()))[1] if p.get(pid) == 900 else ())

    def miner(self, hk, skill=0.0, weeks=WEEKS, mirror=None, body=None, when=-3600, seal=lambda payload: payload):
        """Register a miner that seals `weeks` and publishes its reveals, or `body(its file)` instead."""
        if hk not in self.node.hotkeys:
            self.node.hotkeys.append(hk)
        mirror = f"{self.base}/{hk}" if mirror is None else mirror
        tabs = {w: Table.build(w, self.qi.queue(w), self.leaf(skill)) for w in weeks}
        for w, t in tabs.items():
            self.block += 1
            self.node.seal(hk, w, seal(encode_payload(t.commitment(mirror, hk))), self.block, archive.deadline_ts(self.dates[w]) + 86 + when)
        for n in (N, N + 1):
            dec = [(int(r.pid), int(r.pub_n)) for r in scored_items(self.items, n).itertuples()]
            file = _gz(*reveals_for_issue(n, dec, RND, tabs, genesis=G))
            self.routes[f"/{hk}/reveals/{n}.jsonl.gz"] = (200, body(file) if body else file)

    def validator(self, start=N, **kw):
        return run.Validator(argparse.Namespace(**{**dict(
            data=self.D, netuid=1, network="test", wallet="w", hotkey="h", owner_hotkeys="owner", burn_uid=0, genesis_week=G, start_issue=start,
            apply=False, once=True, poll_seconds=0, deadline_shift_days=self.shift, resend_minutes=60.0), **kw}))

    def archived(self, n=N):
        return json.load(open(os.path.join(self.D, "validator", "archive", f"issue{n}.json")))

    def publish(self):
        """What the validator archived, as clearance.bundle publishes it."""
        out = os.path.join(self.D, "bundle")
        shutil.rmtree(out, ignore_errors=True)
        bundle.build(self.D, out, G, os.path.join(self.D, "validator", "archive"))
        return Path(out).as_uri()

    def verify(self, capsys, *more, url=None):
        """clearance.verify on what the validator archived or published: its exit status, what is not ok, and its last line."""
        src = ["--url", url] if url else ["--data", self.D, "--archive", os.path.join(self.D, "validator", "archive")]
        self.mp.setattr("sys.argv", ["verify", *src, "--network", "local", "--netuid", "1", *more])
        capsys.readouterr()
        with pytest.raises(SystemExit) as e:
            verify.main()
        lines = self.lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
        return e.value.code, {x["check"]: x["ok"] for x in lines[:-1] if not x["ok"]}, lines[-1]


@pytest.fixture()
def world(tmp_path, monkeypatch):
    routes = {}
    with _serve(routes) as (base, asked):
        w = World(tmp_path, monkeypatch, base, routes)
        w.asked = asked
        yield w


def test_hostile_miners_cost_the_others_nothing(world, tmp_path, capsys):
    world.miner("owner")
    world.miner("honest", .8)
    alone = world.validator().score(N, world.dates)["miners"]["honest"]
    assert set(alone["gates"]) == {"ok"} and alone["mean_error"] < .3

    def each(change):
        """The honest file with every record changed."""
        return lambda raw: _gz(*({**json.loads(x), **change} for x in gzip.decompress(raw).splitlines()))
    bodies = {**{k: (lambda raw, v=v: v) for k, v in UNREADABLE.items()}, "half": lambda raw: raw[: len(raw) // 2], "i": each({"i": float("inf")}),
              "leaf": each({"leaf": ["x"]}), "path": each({"path": [["x"] * 9]}), "p": each({"p": -1}), "w": each({"w": 1e300}),
              "bomb": lambda raw: raw + gzip.compress(b"0" * (3 << 20), 1)}
    world.mp.setattr(run, "MAX_UNPACKED", 3 << 20)
    for k, body in bodies.items():
        world.miner(f"file: {k}", .9, body=body)
    os.makedirs(tmp_path / "m" / "reveals")
    for k, mirror in {"no address": "", "words": "see my site", "file": (tmp_path / "m").as_uri(), "bars": "|||", "nul": "http://\0", "nobody": "http://127.0.0.1:9"}.items():
        world.miner(f"mirror: {k}", .9, seal=lambda payload, m=mirror: payload[: payload.rindex("|") + 1] + m)
    (tmp_path / "m" / "reveals" / f"{N}.jsonl.gz").write_bytes(world.routes[f"/mirror: file/reveals/{N}.jsonl.gz"][1])       # a file that would score
    for k, seal in {"none": lambda p: "", "words": lambda p: "hello", "week": lambda p: p.replace("|11", "|\u0661\u0661"), "n": lambda p: p.replace(f"|{ITEMS}|", "|1e999|"),
                    "hex": lambda p: "0x" + p.encode().hex(), "long": lambda p: p + "x" * 400}.items():
        world.miner(f"chain: {k}", .9, seal=seal)
    world.miner("late", .95, when=1)
    v = world.validator()
    assert len(v.poll()) == 2 and v.next_issue == N + 2
    got = world.archived()["miners"]
    bad = set(got) - {"owner", "honest"}
    assert len(bad) == len(world.node.hotkeys) - 2 > 25 and {k: got["honest"][k] for k in alone if k != "uid"} == {k: alone[k] for k in alone if k != "uid"}
    worst = got["late"]["mean_error"]
    assert worst > 1 and all(got[hk]["mean_error"] == worst and set(got[hk]["gates"]) <= WORST for hk in bad), {hk: got[hk]["gates"] for hk in bad}
    assert v.state.head == "honest" and world.weights[-1] == {1: 65535}
    assert world.verify(capsys) == (0, {}, {"issues": 2, "problems": 0})

    # the results page, with a hostile leader and hostile names
    out, bad_leaf = str(tmp_path / "bundle"), f"/honest/reveals/{N}.jsonl.gz"
    bundle.build(world.D, out, G, os.path.join(world.D, "validator", "archive"))
    world.routes[bad_leaf] = (200, _gz(*(json.loads(x) if k else {**json.loads(x), "leaf": "00"} for k, x in enumerate(gzip.decompress(world.routes[bad_leaf][1]).splitlines()))))
    name = "<img src=x>|`a`\n[b](https://x)"
    (tmp_path / "miners.json").write_text(json.dumps({"honest": {"name": name}, "owner": {"name": "R0", "kind": "owner"}}))
    world.mp.setattr("sys.argv", ["report", "--bundle", out, "--miners", str(tmp_path / "miners.json"), "--out", str(tmp_path / "site")])
    report.main()
    page, ledger = (open(tmp_path / "site" / f).read() for f in ("en.html", "LEDGER.md"))
    assert "<img" not in page + ledger and "&lt;img src=x&gt;" in page and "](https" not in ledger
    assert sum(x.startswith("|") for x in ledger.splitlines()) == 2 * (2 + len(got)) and all(x.count("|") == 6 for x in ledger.splitlines() if x.startswith("|"))


def test_one_miner_has_a_limited_time_in_all(world, monkeypatch):
    monkeypatch.setattr(run, "MINER_SECONDS", .5)
    monkeypatch.setattr(run, "QUICK_SECONDS", .5)
    world.miner("owner")
    with _raw(OK + b"X: ", b"a", .02) as (slow, _):
        for k, w in enumerate(WEEKS):                      # another address that dribbles for every week
            world.miner("slow", .9, weeks=[w], mirror=f"{slow}/{k}")
        t = time.monotonic()
        got = world.validator().score(N, world.dates)["miners"]["slow"]
        assert got["gates"] == {"missing_reveal": got["items"]} and time.monotonic() - t < 4
    assert set(world.archived()["mirror_status"]["slow"].values()) == {"unreachable"}


def test_our_own_outage_is_not_held_against_a_miner(world, monkeypatch, capsys):
    world.miner("owner")
    world.miner("gone", .5, mirror="http://127.0.0.1:9")
    world.miner("honest", .8)
    v, up = world.validator(), []
    v.last_weights = [[0], [65535]]
    before = copy.deepcopy(v.state.__dict__)
    monkeypatch.setattr(run, "our_line_works", lambda took: "honest" not in str(world.asked[-1:]) if not up else True)
    file = world.routes.pop(f"/honest/reveals/{N}.jsonl.gz")
    world.routes[f"/honest/reveals/{N}.jsonl.gz"] = (503, b"")        # our line fails while the honest miner is read
    assert v.poll() == [] and "deferred" in capsys.readouterr().out
    assert v.next_issue == N and v.state.__dict__ == before and not os.path.exists(os.path.join(world.D, "validator", "archive"))
    assert world.weights == [{0: 65535}]                              # the last weights are still sent
    up.append(True)
    world.routes[f"/honest/reveals/{N}.jsonl.gz"] = file
    tried, fetch = [], archive.http_fetch
    monkeypatch.setattr(archive, "http_fetch", lambda url, *a, **k: tried.append(url) or fetch(url, *a, **k))
    assert len(v.poll()) == 2 and v.state.head == "honest"
    assert f"{world.base}/owner/reveals/{N}.jsonl.gz" not in tried    # what was read before the outage is not read again
    assert world.archived()["mirror_status"] == {"owner": {f"{world.base}/owner": "ok"}, "gone": {"http://127.0.0.1:9": "unreachable"},
                                                 "honest": {f"{world.base}/honest": "ok"}}


def test_a_host_that_is_down_for_a_while_costs_nobody_a_week(world, monkeypatch, capsys):
    for hk, skill in (("owner", 0), ("honest", .8), ("other", .5)):
        world.miner(hk, skill)
    f = f"/honest/reveals/{N}.jsonl.gz"
    file, world.routes[f] = world.routes[f], (503, b"")
    v = world.validator()
    before = copy.deepcopy(v.state.__dict__)
    monkeypatch.setattr(run, "PATIENCE", 10 ** 12)                    # these deadlines passed long ago
    assert v.poll() == [] and f"{world.base}/honest does not answer" in capsys.readouterr().out
    world.asked.clear()
    assert v.poll() == [] and set(world.asked) == {f}                 # the next polls ask only the one we wait for
    assert v.next_issue == N and v.state.__dict__ == before
    world.routes[f] = file
    assert len(v.poll()) == 2 and v.state.head == "honest" and {} == v.kept == v.seen == v.seals
    assert world.archived()["mirror_status"]["honest"] == {f"{world.base}/honest": "ok"} and world.verify(capsys)[0] == 0


def test_a_host_that_stays_down_does_not_hold_up_the_others(world, monkeypatch):
    world.miner("owner")
    world.miner("gone", .9, mirror="http://127.0.0.1:9")
    world.miner("honest", .8)
    v, now = world.validator(), time.time()
    monkeypatch.setattr(run, "PATIENCE", now - archive.deadline_ts(world.dates[N]) - 86 + 60)        # it ends in a minute
    assert v.poll() == [] and v.seen.keys() == {"owner", "honest"}
    world.routes.pop(f"/honest/reveals/{N}.jsonl.gz")                 # whose file has been read, and is not needed again
    monkeypatch.setattr(run.time, "time", lambda: now + 61)
    assert len(v.poll()) == 1 and v.state.head == "honest" and v.next_issue == N + 1                 # the next issue is younger
    assert world.archived()["mirror_status"]["gone"] == {"http://127.0.0.1:9": "unreachable"}


def test_when_our_own_line_counts_as_working(monkeypatch):
    pace, asked = run.MAX_PACKED / run.DOWNLOAD_SECONDS, []

    def fetch(url, limit, *a, total=None, **k):
        asked.append((url, limit, total))
        return ("ok", b"x" * answers.get(url, 0)) if url in answers else ("unreachable", None)
    monkeypatch.setattr(archive, "http_fetch", fetch)
    drand = {f"{run.DRAND_ENDPOINTS[1]}/{run.QUICKNET_CHAIN}/info": 400}
    (a, size), (b, _) = run.LINE_TEST
    for answers, quick, slow in (({}, False, False), (drand, True, False), ({a: size}, False, False), ({**drand, b: 900_000}, True, True),
                                 ({**drand, a: size, b: 9}, True, True), ({**drand, a: size - 1, b: 9}, True, False)):
        assert (run.our_line_works(1), run.our_line_works(60)) == (quick, slow)
    assert all(total <= 30 for *_, total in asked) and {t for u, _, t in asked if u == a} == {size / pace}


def test_a_failing_chain_defers_the_issue_and_leaves_no_trace(world, monkeypatch):
    world.miner("owner")
    world.miner("honest", .8)
    v = world.validator()
    v.last_weights, before = [[0], [65535]], copy.deepcopy(v.state.__dict__)
    for down in ("metagraph", "channel_commitment", "timestamp"):
        world.node.down = {down}
        with pytest.raises(ConnectionError):
            v.poll()
        assert v.next_issue == N and v.state.__dict__ == before
    assert len(world.weights) == 1                                    # sent once, then not due for an hour
    world.node.down = set()
    monkeypatch.setattr(v.state.__class__, "weights", lambda *a: 1 / 0)      # even a fault of our own half-way through
    with pytest.raises(ZeroDivisionError):
        v.poll()
    assert v.next_issue == N and v.state.__dict__ == before
    monkeypatch.undo()


def test_a_crowd_of_miners_cannot_wear_out_a_node_that_refuses_now_and_then(world, monkeypatch):
    world.miner("owner")
    world.miner("honest", .8)
    for i in range(6):
        world.miner(f"idle {i}", weeks=[])
    read, count = Node.read, []

    def refusing(self, what, **kw):
        count.append(what)
        if what == "channel_commitment" and count.count(what) % 7 in (0, 1) and count.count(what) > 1:      # and one pass takes 24 of these reads
            raise ConnectionError("429 Too Many Requests")
        return read(self, what, **kw)
    monkeypatch.setattr(Node, "read", refusing)
    v = world.validator()
    for _ in range(4):                                                # each pass gets five or six reads further
        with pytest.raises(ConnectionError):
            v.poll()
    got = v.score(N, world.dates)["miners"]
    assert got["honest"]["gates"] == {"ok": got["honest"]["items"]} and v.seals == {} == v.kept


def test_a_block_the_node_has_forgotten(world):
    world.miner("ahead", .5, when=-90 * 86400)                       # sealed three months early, in blocks 1001 to 1003
    world.miner("owner")
    world.miner("late", .9, when=60)
    world.node.keeps = 1004
    got = world.validator().score(N, world.dates)["miners"]
    assert got["ahead"]["weeks_on_time"] == got["owner"]["weeks_on_time"] == list(WEEKS) and got["late"]["weeks_on_time"] == []
    v = world.validator()
    v.block_times = {5: 100, 9: 200}
    assert v.made_before(None, 1) is False and v.made_before(7, 300) is True and v.made_before(7, 100) is False
    with pytest.raises(ConnectionError):
        v.made_before(7, 150)                                         # the other blocks cannot tell


def test_a_leader_that_is_no_longer_registered_can_be_beaten(world, capsys):
    world.miner("owner")
    world.miner("best", .9)
    world.miner("second", .6)
    v = world.validator()
    v.score(N, world.dates)
    assert v.state.head == "best"
    world.node.hotkeys = ["owner", "second"]
    got = v.score(N + 1, world.dates)
    assert got["miners"]["best"]["uid"] is None and got["miners"]["best"]["gates"] == {"no_commitment": got["scored_items"]}
    assert v.state.head == "second" and got["weights"] == [65535] and got["uids"] == [1]
    assert world.verify(capsys)[0] == 0


def test_a_challenger_that_is_no_longer_registered_leaves_the_test():
    st, items = CrownState(head="owner", owner_hotkeys={"owner"}), [ItemScore(i, 100, {"owner": 400_000, "a": 390_000, "idle": 1}, {"idle": "no_commitment"}) for i in range(50)]
    st.register_commit("a", 100)
    meta = {i: ("AG", "T", "1") for i in range(50)}
    assert set(st.on_issue(101, items, meta, RND, ["owner", "a", "idle"])) == {"a"}
    assert st.records[-1].items[0].errors == {"owner": 400_000, "a": 390_000} and items[0].errors["idle"] == 1       # idle miners cost no memory
    twin = st.copy()
    assert st.on_issue(102, items, meta, RND, ["owner"]) == {} == st.challengers
    assert st.on_issue(103, items, meta, RND, ["owner", "a"])["a"]["look"] == 1
    assert twin.challengers["a"].entry_issue == 101 and len(twin.records) == 1


# ---------------------------------------------------------------- late starters
def test_a_late_starter_is_measured_from_its_first_week(world, tmp_path, capsys):
    world.miner("owner")
    world.miner("early", .8)
    world.miner("starter", .8, weeks=[N - 1])
    world.miner("never", .9, when=60)
    world.miner("idle", weeks=[])
    got = world.validator().score(N, world.dates)["miners"]
    new = ("first_week", "items_since_first_week", "mean_error_since_first_week", "gates_since_first_week")
    s, e = got["starter"], got["early"]
    assert s["mean_error"] > .8 and s["first_week"] == N - 1 and s["gates"]["no_commitment"] + s["items_since_first_week"] == s["items"]
    assert s["mean_error_since_first_week"] < .35 and s["gates_since_first_week"] == {"ok": s["items_since_first_week"]}
    assert (e["first_week"], e["items_since_first_week"], e["mean_error_since_first_week"], e["gates_since_first_week"]) == (G, e["items"], e["mean_error"], e["gates"])
    for hk in ("never", "idle"):
        assert [got[hk][k] for k in new] == [None, 0, None, {}] and got[hk]["mean_error"] > 1
    assert world.verify(capsys) == (0, {}, {"issues": 1, "problems": 0})

    # clearance.verify checks the new fields when they are there, and takes an archive without them
    path = os.path.join(world.D, "validator", "archive", f"issue{N}.json")
    rec = world.archived()
    for change, code in (({"mean_error_since_first_week": .1}, 1), ({"items_since_first_week": 5}, 1), (None, 0)):
        r = copy.deepcopy(rec)
        r["miners"]["starter"] = {k: v for k, v in s.items() if k not in new} if change is None else {**s, **change}
        json.dump(r, open(path, "w"))
        assert world.verify(capsys)[0] == code

    # the results page shows them, says so, and falls back to mean_error
    facts = lambda r: report.facts(r, world.dates, world.items, world.qi, {"owner": {"name": "R0", "kind": "owner"}}, {}, {})
    f = facts(rec)
    by = {m["hotkey"]: m for m in f["miners"]}
    assert by["starter"]["error"] == s["mean_error_since_first_week"] and by["starter"]["since"] == (s["items_since_first_week"], N - 1)
    assert by["starter"]["gate"] == "ok" and by["never"]["error"] == got["never"]["mean_error"] and by["never"]["gate"] == "G1_late" and by["early"]["since"] is None
    assert [m["hotkey"] for m in f["miners"]][-2:] == ["idle", "never"]
    note = f"{s['items_since_first_week']} decisions, since week {N - 1}"
    assert note in report.page("en", [f, f], "", None) and note in report.ledger([f]) and f"desde a semana {N - 1}" in report.page("pt", [f], "", None)
    old = json.loads(json.dumps(rec))
    for m in old["miners"].values():
        for k in new:
            del m[k]
    f = facts(old)
    assert {m["hotkey"]: m["error"] for m in f["miners"]} == {hk: m["mean_error"] for hk, m in got.items()} and "since week" not in report.page("en", [f], "", None)


def test_a_better_miner_that_started_late_keeps_the_crown():
    """It could not seal the weeks before it joined. They count neither when it attacks the crown nor when it defends it."""
    rng, st = random.Random(3), CrownState(head="owner", owner_hotkeys={"owner"})
    uid, heads, paid = {"owner": 0, "early": 1, "late": 2}, [], []
    for hk in ("owner", "early"):
        st.register_commit(hk, 100)
    for n in range(101, 108):
        if n > 101:
            st.register_commit("late", 101)
        items = [ItemScore(n * 1000 + i, rng.randrange(100, n), {}, {}) for i in range(700)]
        for s in items:
            s.errors = {hk: rng.randrange(0, top) for hk, top in (("owner", 900_000), ("early", 700_000), ("late", 400_000))}
            if s.week < 101:
                s.errors["late"] = E_MISSING[0]
        st.on_issue(n, items, {s.pid: (f"AG{rng.randrange(90)}", f"T{rng.randrange(300)}", str(rng.randrange(1, 46))) for s in items}, RND, list(uid))
        heads.append(st.head)
        paid.append(dict(zip(*st.weights(uid, 0)[:2])))
    assert heads == ["early"] + ["late"] * 6 and paid == [{1: 65535}] + [{2: 65535}] * 6


def test_a_leader_that_started_late_is_compared_on_the_same_decisions(world):
    world.miner("owner")
    world.miner("starter", .9, weeks=[N - 1])
    got = world.validator().score(N, world.dates)
    rec, who = world.archived(), {"owner": {"name": "R0", "kind": "owner"}}
    assert got["head"] == "starter"
    f = report.facts(rec, world.dates, world.items, world.qi, who, {}, {})
    tab = Table.build(N - 1, world.qi.queue(N - 1), world.leaf(0.0))
    same = [s for s in score_issue(N, scored_items(world.items, N), world.qi, RND, [MinerInputs("x", {N - 1: tab.commitment("m", "x")}, {N - 1: True}, {
        (int(r["p"]), r["w"]): r for r in map(tab.reveal, map(int, scored_items(world.items, N).pid))})], genesis=G) if s.week == N - 1]
    assert f["head_error"] == got["miners"]["starter"]["mean_error_since_first_week"] and f["base_error"] == miner_result(same, "x", G)["mean_error"]
    assert f["base_error"] != got["miners"]["owner"]["mean_error"] and "less error than" in report.page("en", [f], "", None)
    world.routes[f"/owner/reveals/{N}.jsonl.gz"] = (404, b"")
    f = report.facts(rec, world.dates, world.items, world.qi, who, {}, {})
    assert f["base_error"] is None and "less error than" not in report.page("en", [f, f], "", None)       # no comparison without its file


# ---------------------------------------------------------------- after the scoring
def test_the_validator_keeps_what_was_proved(world):
    world.miner("owner")
    world.miner("best", .9, body=lambda raw: _gz({"p": 5, "w": 110, "note": "not a forecast"}, b"nor this", *(
        {**json.loads(x), "note": "x", **({"leaf": "00"} if k == 0 else {})} for k, x in enumerate(gzip.decompress(raw).splitlines()))))
    world.miner("other", .5)
    world.miner("late", .9, when=60)
    v = world.validator()
    assert len(v.poll()) == 2 and v.state.head == "best"
    kept = lambda hk, n=N: os.path.join(world.D, "validator", "kept", hk, "reveals", f"{n}.jsonl.gz")
    rows = [json.loads(x) for x in gzip.open(kept("best"), "rt")]
    assert world.archived()["miners"]["best"]["gates"] == {"G3_proof": 1, "ok": len(rows)} and len(rows) == 399
    assert all(r.keys() == {"p", "w", "i", "leaf", "path"} for r in rows) and not os.path.exists(kept("late"))
    url = Path(world.publish().removeprefix("file://"))
    assert {p.parts[-3] for p in url.glob("kept/*/reveals/*")} == {"owner", "best"}                   # the leaders' are published
    v.keep_reveals(N, MinerInputs("best", {}, {}), [])                                                # a later pass that finds nothing
    assert not os.path.exists(kept("best"))
    world.mp.setattr(run.gzip, "open", lambda *a, **k: (_ for _ in ()).throw(OSError("No space left on device")))
    v.keep_reveals(N, MinerInputs("best", {}, {}), rows)                                              # says so, and goes on


def test_old_reveals_of_challengers_are_dropped(world):
    v = world.validator()
    v.state.head, v.state.crowns = "head", [SimpleNamespace(hotkey="past")]
    for hk in ("owner", "head", "past", "other"):
        for n in (100, 101, 112):
            v.keep_reveals(n, MinerInputs(hk, {}, {}), [GOOD])
    open(os.path.join(v.vdir, "kept", "other", "reveals", "notes.jsonl.gz"), "w").close()
    v.drop_reveals(112)                                                                               # K = 12 looks: 101 to 112
    left = {hk: sorted(os.listdir(os.path.join(v.vdir, "kept", hk, "reveals"))) for hk in ("owner", "head", "past", "other")}
    assert left.pop("other") == ["101.jsonl.gz", "112.jsonl.gz", "notes.jsonl.gz"] and all(len(x) == 3 for x in left.values())


def test_verify_when_a_reveal_file_is_gone_or_changed(world, capsys):
    world.miner("owner")
    world.miner("best", .9)
    world.miner("other", .2)
    v = world.validator()
    assert len(v.poll()) == 2 and v.state.head == "best"
    url, files = world.publish(), dict(world.routes)
    clean = (0, {}, {"issues": 2, "problems": 0})
    other, best = (f"/{hk}/reveals/{N}.jsonl.gz" for hk in ("other", "best"))
    assert world.verify(capsys, url=url) == world.verify(capsys) == clean
    for answer in ((404, b""), (200, _gz()), (503, b"")):
        world.routes[other] = answer
        unchecked = {"score other": None}
        code, failed, last = world.verify(capsys, url=url)
        assert (code, failed, last["problems"]) == (0, unchecked, 0) and world.verify(capsys) == clean          # the validator has its copy
    world.routes[other] = (200, gzip.compress(gzip.decompress(files[other][1]), 9))       # packed anew: it still says the same
    assert world.verify(capsys, url=url) == clean
    thin = _gz(*map(json.loads, gzip.decompress(files[best][1]).splitlines()[::2]))
    for answer in ((404, b""), (200, thin)):                          # the file that won the crown: its proofs are published
        world.routes[best] = answer
        assert world.verify(capsys, url=url) == clean
        assert "each of them opens the miner's seal" in next(x for x in world.lines if x["check"] == "score best")["detail"]["note"]
    folder = Path(world.D, "bundle")                                  # the same files on a web server that is having a bad day
    world.routes.update({f"/pub/{p.relative_to(folder)}": (503, b"") if "kept" in p.parts else (200, p.read_bytes()) for p in folder.rglob("*") if p.is_file()})
    code, failed, last = world.verify(capsys, url=f"{world.base}/pub")
    assert code == 0 and failed == dict.fromkeys(("score best", "head", "weights"), None) and "run this again" in str(world.lines)
    shutil.rmtree(folder / "kept")                                    # without them, nobody can tell why it leads
    code, failed, last = world.verify(capsys, url=url)
    assert code == 1 and failed["score best"] is None and failed["head"] is False and failed["weights"] is False and last["problems"] >= 2
    world.routes[best] = (503, b"")                                   # a rehearsal has no other copies: here a slow line may be the reason
    code, failed, last = world.verify(capsys, url=url)
    assert code == 0 and failed == dict.fromkeys(("score best", "head", "weights"), None)


def test_one_that_passed_and_did_not_win_cannot_spoil_the_public_check(world, capsys):
    """Three pass at once. The second beats the first, and the third only the second: without the second, the first would lead."""
    world.miner("owner")
    for k, (hk, skill) in enumerate((("p1", .35), ("p2", .46), ("p3", .76))):
        world.miner(hk, skill, weeks=list(WEEKS)[k:])
    v = world.validator()
    v.score(N, world.dates)
    assert {hk for hk, x in world.archived()["looks"].items() if x["passed"]} == {"p1", "p2", "p3"}
    url = world.publish()
    assert {p.parts[-3] for p in Path(url.removeprefix("file://")).glob("kept/*/reveals/*")} == {"owner", "p1", "p2", "p3"}
    for hk in ("p1", "p2", "p3"):
        world.routes[f"/{hk}/reveals/{N}.jsonl.gz"] = (404, b"")
    assert world.verify(capsys, url=url) == (0, {}, {"issues": 1, "problems": 0})
    v.drop_reveals(N + 50)                                            # and so they stay
    assert sorted(os.listdir(os.path.join(v.vdir, "kept"))) == ["owner", "p1", "p2", "p3"] and world.verify(capsys, url=world.publish())[0] == 0


def test_a_checker_whose_own_archive_is_an_issue_behind(world, capsys):
    world.miner("owner")
    assert len(world.validator().poll()) == 2
    f = os.path.join(world.D, "tables", "issues.parquet")
    pd.read_parquet(f).query("n <= @N").to_parquet(f)
    code, failed, last = world.verify(capsys)
    assert (code, failed) == (2, {}) and f"issue {N + 1} is not in the gazette archive that you gave" in last["stopped"]


def test_reveals_held_back_until_after_the_scoring_win_nothing(world, capsys):
    world.miner("owner")
    world.miner("best", .8)
    world.miner("cunning", .99, body=lambda raw: _gz())
    world.miner("absent", .9)
    file = world.routes.pop(f"/absent/reveals/{N}.jsonl.gz")
    v = world.validator()
    v.score(N, world.dates)
    assert v.state.head == "best" and world.archived()["miners"]["cunning"]["gates"].keys() == {"missing_reveal"}
    tabs = {w: Table.build(w, world.qi.queue(w), world.leaf(.99)) for w in WEEKS}
    dec = [(int(r.pid), int(r.pub_n)) for r in scored_items(world.items, N).itertuples()]
    world.routes[f"/cunning/reveals/{N}.jsonl.gz"] = (200, _gz(*reveals_for_issue(N, dec, RND, tabs, genesis=G)))
    assert world.verify(capsys) == (0, {"score cunning": None}, {"issues": 1, "problems": 0, "unchecked": 1})
    # nor can the validator say that a file was not there without anybody noticing
    world.routes[f"/absent/reveals/{N}.jsonl.gz"] = file
    assert world.verify(capsys) == (0, {"score cunning": None, "score absent": None}, {"issues": 1, "problems": 0, "unchecked": 2})
    line = next(x for x in world.lines if x["check"] == "score absent")["detail"]
    assert line["valid_now"] == line["archived"]["items"] and "the validator counted 0 forecasts" in line["note"]


def test_weights_that_are_sent_again_follow_the_miner_and_not_its_uid(world, monkeypatch):
    world.miner("owner")
    world.miner("best", .9)
    v = world.validator()
    v.score(N, world.dates)
    v.next_issue, now, clock = 999, run.time.time(), [0]              # nothing else to score for a while
    monkeypatch.setattr(run.time, "time", lambda: now + clock[0])

    def an_hour_later(*hotkeys, down=()):
        world.node.hotkeys, world.node.down = list(hotkeys), set(down)
        clock[0] += 3700
        v.poll()
        return world.weights[1:]
    assert world.weights == [{1: 65535}] and an_hour_later("owner", "best") == [{1: 65535}]
    assert an_hour_later("owner", "thief")[1:] == [{0: 65535}]        # best was pushed out, and a stranger has its uid
    assert len(an_hour_later("owner", "best", down=["metagraph"])) == 2                               # who has it now? The next poll asks again
    assert an_hour_later("owner")[2:] == [{0: 65535}] and an_hour_later("owner", "best", "thief")[3:] == [{1: 65535}]


# ---------------------------------------------------------------- what the public check catches, and what it survives
def test_verify_catches_a_validator_that_cheats(world, capsys):
    for hk, skill in (("owner", 0), ("best", .9), ("rival", .5), ("friend", .2)):
        world.miner(hk, skill)
    world.validator().score(N, world.dates)
    path = os.path.join(world.D, "validator", "archive", f"issue{N}.json")
    honest = world.archived()
    assert world.verify(capsys) == (0, {}, {"issues": 1, "problems": 0})

    def change(r, what):
        seal = r["commitments"]["rival"]["112"]
        if what == "a seal left out":
            del r["commitments"]["rival"]["112"], r["on_time"]["rival"]["112"]
        elif what == "a miner left out":
            for k in ("commitments", "on_time", "miners", "uid_of"):
                del r[k]["rival"]
        elif what == "a miner not scored":
            for k in ("commitments", "on_time", "miners"):
                del r[k]["rival"]
        elif what == "an invented week":
            r["commitments"]["rival"]["50"], r["on_time"]["rival"]["50"] = [50, *seal[1:]], True
        elif what == "a replaced seal":              # the chain holds a newer one, which was made in time as well
            world.node.seal("rival", 112, encode_payload(TableCommitment(112, b"n" * 32, ITEMS, bytes(32), "https://m.example", bound=True)), 1500,
                            archive.deadline_ts(world.dates[112]) + 86 - 60)
        elif what == "a seal taken back too late":   # at the validator's look, the chain held no seal that was made in time any more
            world.node.seal("rival", 112, world.node.seals["rival", channel_for(112)][0], 1600, archive.deadline_ts(world.dates[112]) + 86 + 60)
        elif what == "a miner left out, and a look at a block that is not made yet":
            change(r, "a miner left out")
            r["block"] = 10 ** 9
        elif what == "a seal left out, and its miner has gone since":
            change(r, "a seal left out")
            world.node.swap("rival", "rival2", 3 * 10 ** 6, 4 * 10 ** 9 + 1)
        elif what == "a uid changed":
            r["uid_of"].update(best=3, friend=1)
        elif what == "looked before the deadline":
            world.node.times[r["block"]] = 0
        elif what == "on time":
            r["on_time"]["rival"]["112"] = False
        else:
            k, v = {"root": (1, "ab" * 32), "size": (2, 5), "queue": (3, "cd" * 32), "mirror": (4, "https://m.example"), "block": (5, seal[5] - 1),
                    "no block": (5, None), "format": (6, False)}[what]
            seal[k] = v
    for what, check in {"a seal left out": "left_out", "a miner left out": "hotkeys", "a uid changed": "hotkeys", "on time": "on_time rival week 112",
                        "a miner left out, and a look at a block that is not made yet": "hotkeys", "a seal left out, and its miner has gone since": "left_out",
                        **dict.fromkeys(("root", "size", "queue", "mirror", "block", "no block", "format"), "commitment rival week 112"),
                        "a miner not scored": "complete", "an invented week": "complete", "a replaced seal": "commitment rival week 112",
                        "a seal taken back too late": "commitment rival week 112", "looked before the deadline": "hotkeys"}.items():
        r = copy.deepcopy(honest)
        change(r, what)
        json.dump(r, open(path, "w"))
        code, failed, _ = world.verify(capsys)
        assert code == 1 and failed[check] is False, what
    json.dump(honest, open(path, "w"))


def test_an_issue_that_was_left_out_is_noticed(world, capsys):
    world.miner("owner")
    world.validator().score(N, world.dates)
    r, c = world.archived(), verify.Checks()
    verify.check_complete(r, {"issue": N - 1}, c)
    assert (c.problems, c.unchecked) == (0, 0)
    verify.check_complete(r, {"issue": N - 2}, c)
    assert (c.problems, c.unchecked) == (1, 0) and "there is no issue" in capsys.readouterr().out


def test_verify_shows_the_settings(world, capsys):
    world.shift = 0.0
    monkey = world.mp
    monkey.setattr(run, "read_miner", lambda m, *a, **k: REAL_READ(m, *a, **{**k, "public": False}))        # the mirrors are on this machine
    monkey.setattr(verify, "read_miner", run.read_miner)
    world.miner("owner")
    world.miner("best", .9)
    v = world.validator()
    assert len(v.poll()) == 2
    url, path = world.publish(), os.path.join(world.D, "validator", "archive", f"issue{N + 1}.json")
    assert world.verify(capsys, "--network", "test") == (0, {}, {"issues": 2, "problems": 0})
    assert next(x["ok"] for x in world.lines if x["check"] == "on_chain") is True
    honest, world.node.weights = world.node.weights, {0: {0: 1, 1: 1}}                                # the validator told the chain something else
    assert world.verify(capsys, "--network", "test")[:2] == (1, {"on_chain": False})
    world.node.weights = honest
    line = next(x for x in world.lines if x["check"] == "settings")["detail"]
    assert line == {"genesis_week": G, "deadline_shift_days": 0.0, "owner_hotkeys": ["owner"], "burn_uid": 0}
    honest = world.archived(N + 1)
    for k, x in {"genesis_week": 111, "deadline_shift_days": 1.0, "owner_hotkeys": ["owner", "best"], "burn_uid": 1}.items():      # changed half-way
        json.dump({**honest, k: x}, open(path, "w"))
        code, failed, _ = world.verify(capsys, "--network", "test")
        assert code == 1 and failed["settings"] is False, k
    for n in (N, N + 1):                                                                              # or odd from the start
        r = json.load(open(os.path.join(world.D, "validator", "archive", f"issue{n}.json"))) if n == N else honest
        json.dump({**r, "deadline_shift_days": 1.0}, open(os.path.join(world.D, "validator", "archive", f"issue{n}.json"), "w"))
    assert world.verify(capsys, "--network", "test")[1]["settings"] is False and "settings" not in world.verify(capsys)[1]
    for k, x in {"owner_hotkeys": ["owner", "best"], "burn_uid": 1}.items():                          # the chain tells whose they are
        for n in (N, N + 1):
            json.dump({**(honest if n == N + 1 else r), "issue": n, k: x}, open(os.path.join(world.D, "validator", "archive", f"issue{n}.json"), "w"))
        code, failed, _ = world.verify(capsys, "--network", "test")
        assert code == 1 and failed["settings"] is False
    # a publisher's own copies are for rehearsals: a live archive is checked against the miners' mirrors
    asked = []
    monkey.setattr(verify, "read_miner", lambda *a, copies=None, **k: asked.append(copies) or run.read_miner(*a, copies=copies, **k))
    meta = json.load(open(os.path.join(world.D, "bundle", "bundle.json")))
    json.dump({**meta, "mirror_copies": {world.base: "elsewhere"}}, open(os.path.join(world.D, "bundle", "bundle.json"), "w"))
    assert world.verify(capsys, url=url)[0] == 0 and set(asked) == {None}


REAL_READ = run.read_miner


def test_trouble_with_the_chain_is_not_the_validators_fault(world, capsys, monkeypatch):
    world.miner("owner")
    world.miner("best", .9)
    world.validator().score(N, world.dates)
    for down, unchecked in (({"channel_commitment"}, "commitment"), ({"timestamp"}, "on_time")):
        world.node.down = down
        code, failed, last = world.verify(capsys)
        assert code == 0 and last["problems"] == 0 and last["unchecked"] == len(failed) >= 6 and any(k.startswith(unchecked) for k in failed)
        assert set(failed.values()) == {None} and not any(k.startswith("score") for k in failed)
    world.node.down = {"metagraph", "channel_commitment", "timestamp"}                                # the node has gone altogether
    code, _, last = world.verify(capsys)
    assert code == 2 and "the chain does not answer" in last["stopped"]
    world.node.down = set()

    # a miner that seals again after the scoring changes what the chain says now, not what it said then
    world.node.seal("best", 112, world.node.seals[("best", channel_for(112))][0].replace("CLR2", "CLR1"), 2 * 10 ** 6, 4 * 10 ** 9)
    assert world.verify(capsys) == (0, {}, {"issues": 1, "problems": 0})


def test_a_swapped_hotkey_cannot_turn_the_public_check_against_the_validator(world, capsys, monkeypatch):
    for hk, skill in (("owner", 0), ("best", .9), ("x", .5), ("y", .6)):
        world.miner(hk, skill)
    world.node.hotkeys.append("idle")
    monkeypatch.setattr(run, "PATIENCE", 10 ** 12)                    # these deadlines passed long ago
    world.node.swap("x", "x2", 5000, max(world.node.times.values()) + 7200)
    f = f"/y/reveals/{N}.jsonl.gz"
    file, world.routes[f] = world.routes[f], (503, b"")
    v = world.validator()
    assert v.poll() == []                                             # the first look. While the issue waits for y ...
    late = lambda hk, block: world.node.seal(hk, 112, world.node.seals[hk, channel_for(112)][0], block, 4 * 10 ** 9 + 1)
    late("x2", 10 ** 6 + 2)
    world.node.swap("y", "y2", 10 ** 6 + 3, 4 * 10 ** 9 + 2)
    world.routes[f] = file
    v.score(N, world.dates)
    seen = world.archived()["miners"]
    assert seen.keys() == {"owner", "best", "x2", "y", "idle"} and set(seen["x2"]["gates"]) == {"G3_proof"} and set(seen["y"]["gates"]) == {"ok"}
    assert world.verify(capsys) == (0, {}, {"issues": 1, "problems": 0})
    late("best", 2 * 10 ** 6)                                         # after the scoring
    world.node.swap("idle", "idle2", 2 * 10 ** 6 + 1, 4 * 10 ** 9 + 3)
    world.node.swap("y2", "idle", 2 * 10 ** 6 + 2, 4 * 10 ** 9 + 4)      # it never sealed anything, and holds good seals now
    assert world.verify(capsys) == (0, {}, {"issues": 1, "problems": 0})


def test_every_seal_and_the_weights_belong_to_the_first_look(world, capsys):
    """The chain fails in the middle of the first look. Before the next one the best miner swaps its hotkey, and another one seals again."""
    for hk, skill in (("owner", 0), ("best", .9), ("x", .5)):
        world.miner(hk, skill)
    v = world.validator()
    world.node.down = {"channel_commitment"}
    with pytest.raises(ConnectionError):
        v.poll()
    world.node.down = set()
    world.node.swap("best", "best2", 10 ** 6 + 2, 4 * 10 ** 9 + 1)
    world.node.seal("x", 112, world.node.seals["x", channel_for(112)][0], 10 ** 6 + 3, 4 * 10 ** 9 + 2)
    v.score(N, world.dates)
    seen = world.archived()["miners"]
    assert seen.keys() == {"owner", "best", "x"} and set(seen["best"]["gates"]) == set(seen["x"]["gates"]) == {"ok"}
    assert v.state.head == "best" and world.weights == [{0: 65535}]          # the crown is best's, and its uid has another hotkey now
    assert world.verify(capsys) == (0, {}, {"issues": 1, "problems": 0})


def test_a_refused_read_is_asked_again_at_the_same_look(world, monkeypatch, capsys):
    """The node refuses one read, and that miner swaps its hotkey before the next one."""
    world.miner("owner")
    world.miner("best", .9)
    read, left = Node.read, ["best"]

    def refusing(self, what, **kw):
        if what == "channel_commitment" and kw["hotkey_ss58"] in left:
            world.node.swap(left.pop(), "best2", 10 ** 6 + 2, 4 * 10 ** 9 + 1)
            raise ConnectionError("429 Too Many Requests")
        return read(self, what, **kw)
    monkeypatch.setattr(Node, "read", refusing)
    world.validator().score(N, world.dates)
    assert left == [] and set(world.archived()["miners"]["best"]["gates"]) == {"ok"}
    assert world.verify(capsys) == (0, {}, {"issues": 1, "problems": 0})


def test_a_chain_that_stands_still_is_waited_for(world, capsys):
    """A look at a block from before the deadline would miss the last seals, and the public check would never forgive it."""
    world.miner("owner")
    v, late = world.validator(deadline_shift_days=0.0), [-1]
    v.chain.block_timestamp = lambda block: v.deadline(world.dates[N]) + late[0] if block > 10 ** 6 else 0
    v.chain._sub = "a connection to a node that hangs"
    assert v.poll() == [] and "stands still" in capsys.readouterr().out and v.look == {} and v.next_issue == N and v.chain._sub is None
    late[0] = 0
    v.score(N, world.dates)
    assert world.archived()["miners"]["owner"]["weeks_on_time"] == list(WEEKS)


def test_an_archive_that_cannot_be_read_does_not_stop_the_validator(world, capsys):
    world.miner("owner")
    world.miner("best", .9)
    v = world.validator()
    v.score(N, world.dates)
    v.next_issue = N + 1
    v.keep_reveals(N - run.K_LOOKS, MinerInputs("other", {}, {}), [GOOD])
    open(os.path.join(v.vdir, "archive", f"issue{N}.json"), "w").close()
    assert [x["issue"] for x in v.poll()] == [N + 1] and v.next_issue == N + 2 and "reveals_not_dropped" in capsys.readouterr().out
    assert [x.issue for x in v.state.records] == [N, N + 1]
    assert os.path.exists(os.path.join(v.vdir, "kept", "other", "reveals", f"{N - run.K_LOOKS}.jsonl.gz"))


def test_our_own_outage_is_not_the_validators_fault(world, capsys, monkeypatch):
    world.miner("owner")
    world.miner("best", .9)
    world.validator().score(N, world.dates)
    world.routes[f"/best/reveals/{N}.jsonl.gz"] = (503, b"")
    monkeypatch.setattr(verify, "internet_ok", lambda: False)
    code, _, last = world.verify(capsys)
    assert code == 2 and "your own connection" in last["stopped"] and last["problems"] == 0
    monkeypatch.setattr(verify, "drand_randomness", lambda r: (_ for _ in ()).throw(RuntimeError("down")))
    code, _, last = world.verify(capsys)
    assert code == 2 and "drand does not answer" in last["stopped"]
    assert world.verify(capsys, url="http://127.0.0.1:9/verify")[0] == 2
    for page in (b"<html>a folder on a website</html>", b"[]", b'{"content_sha256": "00"}'):       # not the address of a bundle
        world.routes["/page/bundle.json"] = (200, page)
        code, _, last = world.verify(capsys, url=f"{world.base}/page")
        assert code == 2 and "check the address" in last["stopped"]


def test_the_first_look_comes_ten_minutes_after_the_deadline(world, monkeypatch):
    v = world.validator()
    end = v.deadline(world.dates[N])
    for wait, due in ((-1, False), (0, False), (599, False), (600, True), (10 ** 6, True)):       # GitHub can show an old answer for five minutes
        monkeypatch.setattr(run.time, "time", lambda: end + wait)
        assert v.due(world.dates) is due


def test_a_hostile_miner_cannot_spoil_or_stall_the_public_check(world, capsys, monkeypatch):
    world.miner("owner")
    world.miner("best", .9)
    monkeypatch.setattr(verify, "QUICK", .4)
    with _raw(OK + b"X: ", b"a", .02) as (slow, _):
        for hk in ("a", "b", "c"):               # they name the leader's mirror behind one that never finishes
            world.miner(hk, .5, weeks=[110, 111], mirror=f"{world.base}/best")
            world.miner(hk, .5, weeks=[112], mirror=f"{slow}/{hk}")
        monkeypatch.setattr(run, "QUICK_SECONDS", .4)
        monkeypatch.setattr(run, "MINER_SECONDS", .4)
        v = world.validator()
        assert len(v.poll()) == 2 and v.state.head == "best"
        assert world.verify(capsys) == (0, {}, {"issues": 2, "problems": 0})                          # they were silent then too
        for n in (N, N + 1):                                                                          # but now say they were not
            p = os.path.join(world.D, "validator", "archive", f"issue{n}.json")
            r = json.load(open(p))
            for hk in "abc":
                r["mirror_status"][hk] = dict.fromkeys(r["mirror_status"][hk], "ok")
            json.dump(r, open(p, "w"))
        shutil.rmtree(os.path.join(world.D, "validator", "kept"))
        t = time.monotonic()
        code, failed, _ = world.verify(capsys, "--minutes", ".2")
        assert time.monotonic() - t < 12 + 5 and code == 0 and failed.keys() <= {"score a", "score b", "score c"}
        code, failed, last = world.verify(capsys, "--minutes", "0")                                   # no time at all: nothing is held against anybody
        assert code == 0 and set(failed.values()) == {None} and {"score best", "head", "left_out"} <= failed.keys() and "--minutes gives more" in str(world.lines)


def test_the_page_never_shows_a_file_that_was_not_scored(world, tmp_path):
    world.miner("owner")
    world.miner("best", .9)
    world.validator().score(N, world.dates)
    who, url = {"owner": {"name": "R0", "kind": "owner"}}, world.publish()
    facts = lambda url=None: report.facts(world.archived(), world.dates, world.items, world.qi, who, {}, {}, url)
    whole = facts()
    assert sum(b["n"] for b in whole["bands"]) == whole["items"] and not whole["gone"] and facts(url) == whole
    f = f"/best/reveals/{N}.jsonl.gz"
    rows = [json.loads(x) for x in gzip.decompress(world.routes[f][1]).splitlines()]
    world.routes[f] = (200, _gz(*(r for r in rows if world.truth[int(r["p"])][0] == (Leaf.from_bytes(bytes.fromhex(r["leaf"])).p_conflict > 500))))
    assert facts(url) == whole                                        # the leader has dropped its mistakes: the bundle has them all
    alone = facts()
    assert alone["bands"] == alone["top"] == [] and alone["gone"]
    en, pt = report.page("en", [alone], "", None), report.page("pt", [alone], "", None)
    assert "no longer available as it was scored" in en and "do líder não está mais" in pt and report.T["en"]["cal"] not in en
    assert report.T["en"]["cal"] in report.page("en", [whole], "", None) and "no longer available" not in report.page("en", [whole], "", None)


# ---------------------------------------------------------------- the weights on chain
def test_the_weights_on_chain_are_compared_with_the_newest_issue(monkeypatch, capsys):
    rec = lambda n, best: {"issue": n, "uid_of": {"owner": 0, "a": 1, "b": 2}, "uids": [0, best], "weights": [6554, 58981], "burn_uid": 0}      # noqa: E731
    recs, dates = [rec(110, 1), rec(111, 2)], pd.Series({110: "2024-01-11", 111: "2024-01-18"})
    a, b, day = {0: 6554, 1: 58981}, {0: .1000076, 2: .8999924}, archive.deadline_ts("2024-01-18") + 86400
    chain = {"metagraph": {"block": 9, "hotkeys": ["owner", "a", "b"], "coldkeys": [], "owner_hotkey": "owner", "owner_coldkey": "c"}}
    monkeypatch.setattr(Chain, "sub", property(lambda _: SimpleNamespace(read=lambda what, **kw: chain[what])))

    def told(weights, commits=(), now=day + 1):
        chain.update(weights=weights, timelocked_weight_commits={7: [{"hotkey": hk} for hk in commits]})
        monkeypatch.setattr(verify.time, "time", lambda: now)
        verify.check_on_chain(recs, "owner", verify.Node(Chain("test", 1)), dates, verify.Checks())
        line = json.loads(capsys.readouterr().out)
        return line["ok"], line.get("detail", {}).get("note", "")
    assert told({0: b}) == told({0: {"0": 6554, "2": 58981}}) == (True, "")
    assert told({0: a}, commits=["owner"])[0] is None and "issue 110" in told({0: a}, commits=["owner"])[1]          # the new ones are on their way
    assert told({0: a}, commits=["b"])[0] is False                                                                    # somebody else's are, not ours
    assert told({0: a}, now=day - 1)[0] is None and told({0: a})[0] is False
    assert told({}, commits=["owner"])[0] is None and told({}, now=day - 1)[0] is None and told({1: b})[0] is False    # none of ours
    assert told({0: {0: 1, 1: 1}}, commits=["owner"])[0] is False                                                     # weights of no issue at all
    chain["metagraph"]["hotkeys"] = ["owner", "a", "stranger"]
    assert told({0: {0: 1.0}})[0] is True and told({0: b})[0] is False                                                # its share is burned


def test_a_chain_that_does_not_show_weights_is_no_problem(world, capsys):
    node = verify.Node(Chain("test", 1))
    world.node.hotkeys = ["owner"]
    world.node.down = {"weights"}
    verify.check_on_chain([{"issue": N, "uid_of": {"owner": 0}, "uids": [0], "weights": [65535], "burn_uid": 0}], "owner", node, world.dates, verify.Checks())
    assert json.loads(capsys.readouterr().out)["ok"] is None
