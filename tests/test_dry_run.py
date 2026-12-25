"""The miner's command line against a pretend chain: a dry run leaves nothing behind, a real run keeps the table whose
root is on chain whatever the chain calls say, and --once exits with 1 when something due did not go through."""
import datetime as dt
import glob
import gzip
import json
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from clearance import archive
from clearance.chain import decode_payload, encode_payload
from clearance.miner import publish, run
from clearance.miner.table import Table, write_reveals
from clearance.protocol.merkle import bind_root

ROOT = os.path.join(os.path.dirname(__file__), "..")
RANDOM = '''
import os
from clearance.protocol.leaf import Leaf
class Random:
    name = "random"
    def fit(self, tables, week): pass
    def forecast(self, queue):
        return 200, {int(p): Leaf(int(p), os.urandom(1)[0]) for p in queue}
class Broken(Random):
    def fit(self, tables, week): raise ValueError("no such column")
class Facts(Random):
    def fit(self, tables, week): self.stats = {("35", True): .2}
'''


def at(text: str) -> float:
    return dt.datetime.fromisoformat(text).replace(tzinfo=dt.timezone.utc).timestamp()


W110, W111, CLOSED = at("2024-03-14T12:00"), at("2024-03-21T12:00"), at("2024-03-24T12:00")     # 111 closes on Saturday 23 March, 03:00


class Lab:
    """One miner (genesis week 110) in a tiny world: 400 applications, a third of them decided in issue 111."""

    def __init__(self, tmp_path, monkeypatch):
        self.dir, self.mp = tmp_path, monkeypatch
        self.data, self.mirror, self.published = (str(tmp_path / x) for x in ("data", "mirror", "PUBLISHED"))
        self.now, self.held, self.answers, self.sent, self.last, self.down, self.times = W111, {}, [], 0, None, False, {}
        self.cmd = f"echo pushed >> {self.published}"
        (tmp_path / "f.py").write_text(RANDOM)
        self.random, self.broken = f"{tmp_path}/f.py:Random", f"{tmp_path}/f.py:Broken"
        os.makedirs(f"{self.data}/tables")
        rng = np.random.default_rng(1)
        dec = rng.random(400) < 0.33
        pd.DataFrame({"p": [str(900_000_001 + i) for i in range(400)], "pub_n": rng.integers(100, 110, 400), "merit_n": np.where(dec, 111, np.nan),
                      "arch_n": np.nan, "madri": None, "ap": "Nominativa", "eligible": dec,
                      "label_kind": ["none" if d else None for d in dec], "name": "X", "nice": [["35"]] * 400,
                      "nac": [[]] * 400}).to_parquet(f"{self.data}/tables/items.parquet")
        self.arrive(111, W111)
        lab = self

        class PretendChain:
            def __init__(self, network, netuid, dry_run=True):
                self.dry_run = dry_run

            def commit_table(self, wallet, c, max_burn_tao=0.0):
                if self.dry_run:
                    return {"dry_run": True, "intent": encode_payload(c)}
                lab.sent, lab.last = lab.sent + 1, (encode_payload(c), 1000 + lab.sent)
                how = lab.answers.pop(0) if lab.answers else "confirmed"
                if how.startswith("slow, "):
                    lab.now, how = CLOSED, how.removeprefix("slow, ")
                lab.times[lab.last[1]] = lab.now
                if how in ("confirmed", "killed") or "landed" in how:
                    lab.held[f"ss58 of {wallet}", c.week] = lab.last
                if how == "killed":
                    raise KeyboardInterrupt
                if how.startswith("raises"):
                    raise ConnectionError("websocket closed")
                return SimpleNamespace(success=how == "confirmed", message=how)

            def read_table_commitment(self, hotkey, w):
                if lab.down:
                    raise ConnectionError("no route to the chain")
                got = lab.held.get((hotkey, w))
                return decode_payload(*got) if got else None

            def block_timestamp(self, block):
                return lab.times[block]
        monkeypatch.setattr(run, "Chain", PretendChain)
        monkeypatch.setattr(run, "hotkey_address", lambda wallet, required, path=None: f"ss58 of {wallet}")
        monkeypatch.setattr(run, "drand_randomness", lambda r: "ab" * 32)
        monkeypatch.setattr(run, "in_child", lambda fn, *a: fn(*a))
        monkeypatch.setattr(run, "time", SimpleNamespace(time=lambda: self.now))
        monkeypatch.setattr(archive, "update", lambda data: [])

    def arrive(self, last: int, now: float) -> None:
        """Issue `last` is the newest one; the time is `now`."""
        days = [dt.date(2024, 3, 19) + dt.timedelta(weeks=n - 111) for n in range(100, last + 1)]
        pd.DataFrame({"n": range(100, last + 1), "date": [str(d) for d in days]}).to_parquet(f"{self.data}/tables/issues.parquet")
        self.now = now

    def args(self, *flags, forecaster="base", url="https://m/x"):
        self.mp.setattr(sys, "argv", ["run", "--data", self.data, "--netuid", "1", "--genesis-week", "110", "--wallet", "w", "--hotkey", "hk",
                                      "--forecaster", forecaster, "--mirror-url", url, "--mirror-dir", self.mirror, "--publish-cmd", self.cmd, *flags])

    def once(self, *flags, **kw) -> str:
        """What a run with --once says when it exits with status 1; "" for status 0."""
        self.args("--once", *flags, **kw)
        try:
            run.main()
        except SystemExit as e:
            assert isinstance(e.code, str) and e.code.startswith("Not done.\n- ")
            return e.code
        return ""

    def files(self) -> dict:
        return {p: open(p, "rb").read() for d in (f"{self.data}/miner", self.mirror) for p in glob.glob(f"{d}/**", recursive=True) if os.path.isfile(p)}

    def kept(self, w: int) -> str | None:
        p = f"{self.data}/miner/hk/tables/{w}.jsonl.gz"
        return bind_root(Table.load(p).root, "ss58 of w/hk").hex() if os.path.exists(p) else None

    def on_chain(self, w: int) -> str | None:
        got = self.held.get(("ss58 of w/hk", w))
        return decode_payload(*got).root.hex() if got else None

    def state(self) -> dict:
        return json.load(open(f"{self.data}/miner/hk/state.json"))


@pytest.fixture
def lab(tmp_path, monkeypatch):
    return Lab(tmp_path, monkeypatch)


def events(capsys) -> tuple[list[dict], str]:
    """The JSON lines printed since the last call, and everything else."""
    lines = capsys.readouterr().out.splitlines()
    return [json.loads(x) for x in lines if x.startswith("{")], " ".join(x for x in lines if not x.startswith("{"))


# ------------------------------------------------------------------ a dry run
def test_dry_run_publishes_writes_and_records_nothing(lab, capsys):
    lab.arrive(110, W110)
    assert not lab.once("--apply")
    lab.arrive(111, W111)
    before = lab.files()
    events(capsys)
    assert not lab.once()
    assert lab.files() == before and not os.path.exists(lab.published) and lab.sent == 1
    (seal, reveal), text = events(capsys)
    assert (seal["event"], seal["week"], seal["committed"], seal["dry_run"]) == ("seal", 111, False, True)
    assert f"CLR2|111|{seal['root']}|" in seal["tx"]
    assert (reveal["event"], reveal["issue"], reveal["publish"], reveal["dry_run"]) == ("reveal", 111, None, True) and reveal["revealed"] > 100
    assert "Nothing was sent, and the table was not kept. With --apply the commitment would be signed and sent" in text
    assert f"--apply would write {reveal['revealed']} reveals for issue 111 to {reveal['file']} and then run: {lab.cmd}" in text
    # the real run then does all of it, with the same table
    assert not lab.once("--apply")
    assert lab.on_chain(111) == lab.kept(111) == seal["root"] and open(lab.published).read() == "pushed\n"
    assert os.path.exists(reveal["file"]) and set(lab.state()["sealed"]) == {"110", "111"} and set(lab.state()["revealed"]) == {"111"}


def test_dry_run_after_the_deadline_still_builds_and_names_the_next_week(lab, capsys):
    lab.now = CLOSED
    assert not lab.once()
    (seal, _), text = events(capsys)
    assert seal["event"] == "seal" and len(seal["root"]) == 64 and lab.files() == {}
    assert "The deadline for week 111 passed on Saturday 23 March 2024, 03:00 UTC, so --apply can no longer seal it." in text
    assert "Week 112 opens on Tuesday 26 March 2024, when gazette issue 112 is published. It closes on Saturday 30 March 2024, 03:00 UTC." in text


def test_dry_run_with_another_forecaster_leaves_the_sealed_table_alone(lab, capsys):
    assert not lab.once("--apply", forecaster=lab.random)
    before, root = lab.files(), lab.on_chain(111)
    events(capsys)
    assert not lab.once(forecaster="none")
    (seal,), text = events(capsys)                                # issue 111 is revealed already
    assert seal["forecaster"] == "always-no-conflict" and seal["root"] != root and "Week 111 is already sealed" in text
    assert lab.files() == before and lab.kept(111) == root


def test_dry_run_in_a_loop_shows_each_step_once(lab, capsys):
    lab.args()
    m = run.Miner(run.parser().parse_args())
    for _ in range(3):
        m.poll()
    assert [e["event"] for e in events(capsys)[0]] == ["seal", "reveal"] and lab.files() == {} and not m.failed


# ------------------------------------------------------------------ the table on disk and the root on chain
@pytest.mark.parametrize("answers", [["refused"], ["unclear"], ["unclear, landed"], ["raises"], ["raises, landed"], ["killed"],
                                     ["unclear, landed", "refused"], ["unclear", "unclear, landed", "refused"], ["raises", "refused", "killed"]])
def test_the_kept_table_is_the_one_on_chain_whatever_the_chain_calls_say(lab, answers):
    """The forecaster never gives the same table twice, so a second fit replaces nothing it should not."""
    lab.answers = list(answers)
    for how in answers:
        landed = lab.on_chain(111)                                # in an earlier run: this one finds it, and keeps it
        if how == "killed" and not landed:
            with pytest.raises(KeyboardInterrupt):
                lab.once("--apply", forecaster=lab.random)
        else:
            assert bool(lab.once("--apply", forecaster=lab.random)) == (not landed)
        assert lab.kept(111) in (None, lab.on_chain(111)) and landed in (None, lab.on_chain(111))
    landed = lab.on_chain(111)
    assert not lab.once("--apply", forecaster=lab.random)
    assert lab.kept(111) == lab.on_chain(111) == lab.state()["sealed"]["111"]["root"] and landed in (None, lab.on_chain(111))


def test_reveals_come_from_the_table_that_landed(lab):
    lab.arrive(110, W110)
    lab.answers = ["unclear, landed"]
    assert "The seal of week 110 was not confirmed: unclear, landed" in lab.once("--apply", forecaster=lab.random)
    assert lab.kept(110) is None
    lab.arrive(111, W111)                                         # nobody retried week 110 before its deadline
    assert not lab.once("--apply", forecaster=lab.random)
    assert lab.kept(110) == lab.on_chain(110) and lab.state()["revealed"]["111"]["revealed"] > 100
    leaves = set(Table.load(f"{lab.data}/miner/hk/tables/110.jsonl.gz").leaf_bytes)
    with gzip.open(f"{lab.mirror}/reveals/111.jsonl.gz", "rt") as f:
        assert all(bytes.fromhex(json.loads(line)["leaf"]) in leaves for line in f)


def test_a_commitment_that_lands_after_a_later_one_was_found(lab):
    lab.arrive(110, W110)
    lab.answers = ["unclear, landed", "unclear"]
    assert lab.once("--apply", forecaster=lab.random)
    lab.down = True                                               # the chain cannot be asked: seal again
    assert lab.once("--apply", forecaster=lab.random)
    first, second, lab.down = lab.on_chain(110), lab.last, False
    assert not lab.once("--apply", forecaster=lab.random) and lab.kept(110) == first
    lab.held["ss58 of w/hk", 110] = second                        # the second one was still on its way
    lab.arrive(111, W111)
    assert not lab.once("--apply", forecaster=lab.random)
    assert first != lab.on_chain(110) == lab.kept(110)


def test_unconfirmed_tables_go_once_they_can_no_longer_land(lab):
    lab.arrive(110, W110)
    lab.answers = ["refused"]
    lab.once("--apply", forecaster=lab.random)
    lost, = glob.glob(f"{lab.data}/miner/hk/tables/*")
    os.utime(lost, (W110, W110))
    assert not lab.once("--apply", forecaster=lab.random)
    assert os.path.exists(lost)
    lab.arrive(111, W111)
    lab.once("--apply")
    assert sorted(os.listdir(f"{lab.data}/miner/hk/tables")) == ["110.jsonl.gz", "111.jsonl.gz"]


def test_a_new_mirror_address_gets_a_new_commitment(lab):
    lab.answers = ["unclear, landed"]
    lab.once("--apply")
    assert not lab.once("--apply", url="https://m/new") and lab.held["ss58 of w/hk", 111][0].endswith("|https://m/new")
    assert lab.sent == 2 and lab.kept(111) == lab.on_chain(111)


# ------------------------------------------------------------------ --once and its exit status
def test_once_reports_a_seal_that_did_not_go_through(lab):
    lab.answers = ["refused", "raises"]
    assert lab.once("--apply") == "Not done.\n- The seal of week 111 was not confirmed: refused"
    assert "The seal of week 111 was not confirmed: ConnectionError: websocket closed" in lab.once("--apply")
    assert not lab.once("--apply") and not lab.once("--apply") and lab.sent == 3


def test_once_reports_a_broken_forecaster_in_a_dry_run_too(lab):
    for flags in ([], ["--apply"]):
        assert lab.once(*flags, forecaster=lab.broken) == ("Not done.\n- The table for week 111 was not built, and nothing was sent: "
                                                           "ValueError: no such column")


def test_a_seal_whose_record_could_not_be_saved_is_found_again(lab, monkeypatch):
    save = run.Miner.save
    monkeypatch.setattr(run.Miner, "save", lambda m: (_ for _ in ()).throw(OSError("disk full")))
    assert "The seal of week 111 was not confirmed: OSError: disk full" in lab.once("--apply", forecaster=lab.random)
    monkeypatch.setattr(run.Miner, "save", save)
    assert not lab.once("--apply", forecaster=lab.random) and lab.sent == 1
    assert lab.kept(111) == lab.on_chain(111) == lab.state()["sealed"]["111"]["root"]


MISSED = "Week 111 was not sealed, and its deadline passed on Saturday 23 March 2024, 03:00 UTC. Week 112 opens on"


def test_once_reports_a_missed_week_and_a_late_seal(lab):
    lab.now = CLOSED
    assert MISSED in lab.once("--apply") and lab.sent == 0
    lab.now, lab.answers = W111, ["slow, confirmed"]
    late = "Not done.\n- Week 111 is sealed, but its deadline passed before the chain confirmed it: it may not count."
    assert lab.once("--apply") == late
    for how, said in (("slow, raises, landed", late), ("raises, landed", "")):      # what a later run says when it finds the seal
        lab.now, lab.answers = W111, [how]
        os.remove(f"{lab.data}/miner/hk/state.json")
        os.remove(f"{lab.data}/miner/hk/tables/111.jsonl.gz")
        assert "The seal of week 111 was not confirmed: ConnectionError" in lab.once("--apply")
        lab.now = CLOSED
        assert lab.once("--apply") == said and not lab.once("--apply")
    assert lab.sent == 3


def test_a_table_that_is_ready_too_late_replaces_no_seal(lab, monkeypatch):
    def slow(fn, *a):
        got = fn(*a)
        lab.now = CLOSED
        return got
    quick, due = run.in_child, run.Miner.due
    monkeypatch.setattr(run, "in_child", slow)
    assert MISSED in lab.once("--apply") and lab.sent == 0 and os.listdir(f"{lab.data}/miner/hk/tables") == []

    def meanwhile(m, w):                                          # after this run has looked, another one seals the week in time
        got = due(m, w)
        monkeypatch.setattr(run.Miner, "due", due)
        monkeypatch.setattr(run, "in_child", quick)
        assert not lab.once("--apply", forecaster=lab.random)
        monkeypatch.setattr(run, "in_child", slow)
        return got
    lab.now = W111
    monkeypatch.setattr(run.Miner, "due", meanwhile)
    assert not lab.once("--apply", forecaster=lab.random) and lab.now == CLOSED and lab.sent == 1
    assert lab.kept(111) == lab.on_chain(111) == lab.state()["sealed"]["111"]["root"]


def test_a_run_that_was_overtaken_replaces_no_seal(lab, monkeypatch):
    due = run.Miner.due

    def meanwhile(m, w):                                          # after this run has looked, another one in its folder seals the week
        got = due(m, w)
        monkeypatch.setattr(run.Miner, "due", due)
        assert not lab.once("--apply", forecaster=lab.random)
        return got
    monkeypatch.setattr(run.Miner, "due", meanwhile)
    assert not lab.once("--apply", forecaster=lab.random) and lab.sent == 1
    assert lab.kept(111) == lab.on_chain(111) == lab.state()["sealed"]["111"]["root"]


def test_a_run_from_a_new_folder_leaves_the_published_reveals_alone(lab):
    for n, now in ((110, W110), (111, W111)):
        lab.arrive(n, now)
        assert not lab.once("--apply")
    file, old = f"{lab.mirror}/reveals/111.jsonl.gz", lab.data
    before = open(file, "rb").read()
    lab.data = str(lab.dir / "new_clone")
    shutil.copytree(f"{old}/tables", f"{lab.data}/tables")
    assert not lab.once("--apply") and gzip.decompress(before) and open(file, "rb").read() == before
    os.remove(file)                                               # another computer, whose copy of the repository is older
    lab.data = str(lab.dir / "elsewhere")
    shutil.copytree(f"{old}/tables", f"{lab.data}/tables")
    for _ in range(2):                                            # it says so until the tables are here, or the deadline has passed
        assert "Nothing was revealed for issue 111: your seals of weeks [110] were made from another folder. Copy the tables of those weeks" in lab.once("--apply")
        assert not os.path.exists(file)                           # an empty file would replace the good one there
    shutil.copy(f"{old}/miner/hk/tables/110.jsonl.gz", f"{lab.data}/miner/hk/tables/")            # as it says
    assert not lab.once("--apply") and open(file, "rb").read() == before


def test_a_folder_that_has_only_some_of_the_tables_says_so_and_keeps_the_rows_it_cannot_make(lab):
    items = pd.read_parquet(f"{lab.data}/tables/items.parquet")
    items.assign(merit_n=items.merit_n + 1).to_parquet(f"{lab.data}/tables/items.parquet")        # all decided in 112
    old, new, file = lab.data, str(lab.dir / "new_clone"), f"{lab.mirror}/reveals/112.jsonl.gz"
    lab.arrive(110, W110)
    assert not lab.once("--apply", forecaster=lab.random)
    shutil.copytree(f"{old}/tables", f"{new}/tables")
    lab.data = new
    lab.arrive(111, W111)
    assert not lab.once("--apply", forecaster=lab.random)
    lab.arrive(112, W112 := at("2024-03-28T12:00"))
    assert "Only a part was revealed for issue 112: your seals of weeks [110] were made from another folder." in lab.once("--apply", forecaster=lab.random)
    rows = lambda: {(r["p"], r["w"]): r["leaf"] for r in map(json.loads, gzip.open(file, "rt"))}
    part = rows()
    assert {w for _, w in part} == {111} and lab.state()["revealed"]["112"]["sealed_elsewhere"] == [110]
    os.rename(f"{new}/miner/hk/tables/111.jsonl.gz", f"{new}/111")                                # now the other half: 110 without 111
    shutil.copy(f"{old}/miner/hk/tables/110.jsonl.gz", f"{new}/miner/hk/tables/")
    assert not lab.once("--apply", forecaster=lab.random)
    assert {w for _, w in rows()} == {110, 111} and part.items() < rows().items() and len(rows()) == lab.state()["revealed"]["112"]["revealed"]
    open(file, "wb").write(b"not a gzip file")
    os.rename(f"{new}/111", f"{new}/miner/hk/tables/111.jsonl.gz")
    os.remove(f"{new}/miner/hk/state.json")
    lab.now = W112
    assert not lab.once("--apply", forecaster=lab.random) and part.items() < rows().items()


def test_a_move_to_a_new_folder_in_the_middle_of_a_week_loses_no_table(lab, capsys):
    """Both folders have sealed week 111, and the forecaster never gives the same table twice: the chain holds the second one."""
    for n, now in ((110, W110), (111, at("2024-03-19T21:00"))):
        lab.arrive(n, now)
        assert not lab.once("--apply", forecaster=lab.random)
    old, lab.data = lab.data, str(lab.dir / "new_clone")
    shutil.copytree(f"{old}/tables", f"{lab.data}/tables")
    events(capsys)
    assert not lab.once("--apply", forecaster=lab.random)          # before the draw: it says already then what is missing
    assert "The reveals for issue 111 are still to come" in (text := events(capsys)[1]) and "Copy the tables of those weeks from there" in text
    lab.now = W111
    assert "your seals of weeks [110] were made from another folder" in lab.once("--apply", forecaster=lab.random)
    shutil.copy(f"{old}/miner/hk/tables/110.jsonl.gz", f"{lab.data}/miner/hk/tables/")            # as it says
    assert not lab.once("--apply", forecaster=lab.random) and lab.state()["revealed"]["111"]["revealed"] > 100
    assert lab.kept(110) == lab.on_chain(110) and lab.kept(111) == lab.on_chain(111)


def test_a_run_that_lacks_tables_first_gets_what_another_computer_has_published(lab):
    for n, now in ((110, W110), (111, W111)):
        lab.arrive(n, now)
        assert not lab.once("--apply")
    file, old = f"{lab.mirror}/reveals/111.jsonl.gz", lab.data
    before = open(file, "rb").read()
    os.rename(file, f"{lab.dir}/remote")                          # another computer, whose copy of the repository is older
    lab.cmd = f"[ -e {file} ] || cp {lab.dir}/remote {file}"      # a push that is refused brings the newer one
    lab.data = str(lab.dir / "elsewhere")
    shutil.copytree(f"{old}/tables", f"{lab.data}/tables")
    assert not lab.once("--apply") and open(file, "rb").read() == before


def test_reveals_that_were_in_time_are_not_called_late_by_a_new_folder(lab, capsys):
    for n, now in ((110, W110), (111, W111)):
        lab.arrive(n, now)
        assert not lab.once("--apply")
    old, lab.data = lab.data, str(lab.dir / "new_clone")
    shutil.copytree(f"{old}/tables", f"{lab.data}/tables")
    lab.arrive(112, at("2024-03-26T21:00"))
    events(capsys)
    assert not lab.once("--apply")
    assert "The reveals for issue 112 are still to come" in (text := events(capsys)[1]) and "Before that: your seals of weeks [110, 111] were made" in text


def test_a_chain_that_does_not_answer_closes_no_issue(lab):
    for n, now in ((110, W110), (111, at("2024-03-19T21:00"))):
        lab.arrive(n, now)
        assert not lab.once("--apply")
    old, lab.data = lab.data, str(lab.dir / "new_clone")
    shutil.copytree(f"{old}/tables", f"{lab.data}/tables")
    assert not lab.once("--apply")                                # week 111 is sealed from here now
    lab.now, lab.down = W111, True
    lab.once("--apply")
    lab.down = False
    shutil.copy(f"{old}/miner/hk/tables/110.jsonl.gz", f"{lab.data}/miner/hk/tables/")
    assert not lab.once("--apply") and lab.state()["revealed"]["111"]["revealed"] > 100


@pytest.mark.parametrize("again, known", [("2024-03-29T12:00", True), ("2024-03-31T12:00", False)])
def test_reveals_made_while_the_chain_does_not_answer_are_not_called_late_afterwards(lab, capsys, again, known):
    items = pd.read_parquet(f"{lab.data}/tables/items.parquet")
    items.assign(merit_n=items.merit_n + 1).to_parquet(f"{lab.data}/tables/items.parquet")        # all decided in 112
    lab.arrive(111, W111)                                         # a new miner: it cannot tell whether week 110 was sealed elsewhere
    assert not lab.once("--apply")
    lab.arrive(112, at("2024-03-28T12:00"))
    lab.down = True
    events(capsys)
    assert not lab.once("--apply")
    (*_, made), text = events(capsys)
    assert made["revealed"] > 0 and made["sealed_elsewhere"] == lab.state()["revealed"]["112"]["sealed_elsewhere"] == "unknown"
    assert "the reveals for issue 112 may lack some rows: run this again before Saturday 30 March 2024, 03:00 UTC." in text
    lab.now, lab.down = at(again), False
    assert not lab.once("--apply") and "There is nothing else to do now." in events(capsys)[1]
    assert ("sealed_elsewhere" not in lab.state()["revealed"]["112"]) == known


def test_a_table_whose_seal_was_replaced_takes_the_place_of_no_good_row(lab):
    old, new, file = lab.data, str(lab.dir / "new_clone"), f"{lab.mirror}/reveals/111.jsonl.gz"
    lab.arrive(110, W110)
    assert not lab.once("--apply", forecaster=lab.random)
    shutil.copytree(f"{old}/tables", f"{new}/tables")
    lab.data = new
    assert not lab.once("--apply", forecaster=lab.random)         # the chain holds this table of week 110 now
    lab.arrive(111, W111)
    assert not lab.once("--apply", forecaster=lab.random)
    before, lab.data = open(file, "rb").read(), old
    lab.arrive(111, W111)
    assert not lab.once("--apply", forecaster=lab.random) and open(file, "rb").read() == before


def test_a_damaged_table_is_named(lab):
    for n, now in ((110, W110), (111, W111)):
        lab.arrive(n, now)
        if n == 111:
            open(f"{lab.data}/miner/hk/tables/110.jsonl.gz", "r+b").truncate(60)
        said = lab.once("--apply")
    assert f"the table {lab.data}/miner/hk/tables/110.jsonl.gz is damaged" in said


def test_the_publish_command_runs_twice_only_when_another_folder_has_sealed(lab):
    lab.arrive(111, W111)                                         # a new miner: week 110 has no table, here or on chain
    assert not lab.once("--apply") and open(lab.published).read() == "pushed\n"
    old, lab.data = lab.data, str(lab.dir / "elsewhere")
    shutil.copytree(f"{old}/tables", f"{lab.data}/tables")
    lab.arrive(112, at("2024-03-28T12:00"))
    items = pd.read_parquet(f"{lab.data}/tables/items.parquet")
    items.assign(merit_n=items.merit_n + 1).to_parquet(f"{lab.data}/tables/items.parquet")        # all decided in 112
    os.remove(lab.published)
    assert "your seals of weeks [111] were made from another folder" in lab.once("--apply")
    assert open(lab.published).read() == "pushed\n" * 3            # once for issue 111, for which nothing was ever sealed, and twice for 112


def test_odd_facts_about_a_fit_do_not_spoil_the_record(lab):
    assert not lab.once("--apply", forecaster=f"{lab.dir}/f.py:Facts")
    assert lab.on_chain(111) == lab.kept(111) == lab.state()["sealed"]["111"]["root"] and "0.2" in lab.state()["sealed"]["111"]["fit"]


def test_after_a_holiday_the_next_issue_comes_on_a_tuesday_again(lab, capsys):
    days = pd.DataFrame({"n": [110, 111], "date": ["2024-03-12", "2024-03-20"]})                  # 111 came on a Wednesday
    days.to_parquet(f"{lab.data}/tables/issues.parquet")
    lab.now = at("2024-03-20T21:00")
    assert not lab.once("--apply")
    assert "Week 112 opens on Tuesday 26 March 2024, when gazette issue 112 is published. It closes on Saturday 30 March 2024, 03:00 UTC." in events(capsys)[1]


def test_a_forecaster_may_have_files_beside_it_dataclasses_and_processes(tmp_path):
    (tmp_path / "beside_it.py").write_text("TWEAK = 7\n")
    for name in ("my_own.py", "json.py", "colorsys.py"):          # names that are taken, too: by a module that is loaded, or will be
        (tmp_path / name).write_text("""from __future__ import annotations
import multiprocessing
from dataclasses import dataclass
@dataclass
class Mine:
    p: int = 0
    def fit(self, tables, week):
        from beside_it import TWEAK
        self.p = TWEAK
    def forecast(self, queue): return self.p, {}
def double(x): return 2 * x
class Parallel(Mine):
    def fit(self, tables, week):
        with multiprocessing.get_context("spawn").Pool(1) as pool:
            self.p = pool.map(double, [21])[0]
class Wrong(Exception): pass
class Fails(Mine):
    def fit(self, tables, week): raise Wrong("no such column")      # <- here
class Odd(Mine):
    def fit(self, tables, week): return {}[Wrong("a key")]          # <- here
class Ends(Mine):
    def fit(self, tables, week): raise SystemExit("no GPU")
""")
        f = run.in_child(fitted, f"{tmp_path / name}:Mine")
        assert f == 7, name
    assert run.in_child(fitted, f"{tmp_path / 'my_own.py'}:Parallel") == 42
    for cls, said in (("Fails", "Wrong: no such column"), ("Odd", "KeyError: Wrong")):       # its own words, though nobody here knows that class
        with pytest.raises(RuntimeError, match=said) as e:
            run.in_child(fitted, f"{tmp_path / 'my_own.py'}:{cls}")
        assert "my_own.py" in str(e.value.__cause__) and "<- here" in str(e.value.__cause__)      # and the line it comes from
    with pytest.raises(RuntimeError, match="sys.exit"):
        run.in_child(fitted, f"{tmp_path / 'my_own.py'}:Ends")


def fitted(name):
    f = run.make_forecaster(name)
    f.fit("", 0)
    import colorsys
    assert json.loads("[1]") == [1] and colorsys.rgb_to_hsv       # what everybody else calls json is still json
    return f.forecast([])[0]


def test_once_reports_reveals_that_were_not_published_and_the_next_run_retries(lab, monkeypatch):
    good, lab.cmd = lab.cmd, "echo no route; exit 3"
    assert lab.once("--apply") == "Not done.\n- The reveals for issue 111 were not published: the publish command ended with code 3. no route"
    assert "111" in lab.state()["sealed"] and not lab.state()["revealed"]
    lab.cmd = good
    monkeypatch.setattr(run, "drand_randomness", lambda r: 1 / 0)
    assert "The reveals for issue 111 did not go through: ZeroDivisionError" in lab.once("--apply")
    monkeypatch.setattr(run, "drand_randomness", lambda r: "ab" * 32)
    assert not lab.once("--apply") and "111" in lab.state()["revealed"]


def test_once_reports_an_issue_that_should_be_here_by_now(lab, monkeypatch):
    assert not lab.once("--apply")
    lab.now = at("2024-03-26T09:00")                              # Tuesday: issue 112 may still come
    assert not lab.once("--apply")
    late = "Week 112 is open until Saturday 30 March 2024, 03:00 UTC, but gazette issue 112 is not in the data here yet. Run this again later."
    monkeypatch.setattr(archive, "update", lambda data: 1 / 0)
    assert lab.once("--apply") == f"Not done.\n- {late} The download failed: ZeroDivisionError: division by zero"
    monkeypatch.setattr(archive, "update", lambda data: [])
    lab.now = at("2024-03-27T12:00")                              # Wednesday, when the beacon for issue 112 is out
    assert lab.once("--apply") == f"Not done.\n- {late}" and not lab.once()
    archive._set_pending(lab.data, [112])
    assert "Nothing could be sealed or revealed: tables not rebuilt yet for issues [112]" in lab.once("--apply")


def test_once_says_what_is_still_to_come(lab, capsys):
    """Run only on Tuesday evenings, every seal is on time and every reveal four days late."""
    said = lambda: events(capsys)[1]
    lab.arrive(110, W110)
    assert not lab.once("--apply")
    first = ("Week 110 is sealed. There is nothing else to do now. Week 111 opens on Tuesday 19 March 2024, when gazette issue 111 is published. "
             "It closes on Saturday 23 March 2024, 03:00 UTC.")
    assert said() == first
    assert not lab.once("--apply") and events(capsys) == ([], first)                             # nothing was due: it says so
    lab.arrive(111, at("2024-03-19T21:00"))
    assert not lab.once("--apply")
    again = ("Week 111 is sealed. The reveals for issue 111 are still to come: run this again between Wednesday 20 March 2024, 12:02 UTC and "
             "Saturday 23 March 2024, 03:00 UTC, or they count as missing.")
    assert said() == again and not lab.once("--apply") and said() == again
    lab.now = W111
    assert not lab.once("--apply")
    assert "The reveals" not in said() and "111" in lab.state()["revealed"]
    lab.now, late = CLOSED, "Not done.\n- The reveals for issue 111 were published after its deadline, Saturday 23 March 2024, 03:00 UTC: they may count as missing."
    st = lab.state()
    del st["revealed"]["111"]                                     # as if nobody had run it between Wednesday and Saturday
    json.dump(st, open(f"{lab.data}/miner/hk/state.json", "w"))
    assert lab.once("--apply") == late and not lab.once("--apply") and open(lab.published).read() == "pushed\npushed\n"


def test_a_new_miner_owes_no_reveals_for_the_weeks_before_it_started(lab, capsys):
    lab.arrive(111, at("2024-03-19T21:00"))
    assert not lab.once("--apply") and "Week 111 is sealed. There is nothing else to do now." in events(capsys)[1]
    lab.now = CLOSED                                              # an empty reveal file is never late
    assert not lab.once("--apply") and lab.state()["revealed"]["111"]["revealed"] == 0


def test_the_endless_loop_never_exits_and_logs_what_it_always_did(lab, capsys):
    polls = [W111, W111 + 900, W111 + 1800, W111 + 2700, CLOSED]
    lab.answers = ["refused", "raises"]

    def sleep(seconds):
        assert seconds == 900
        polls.pop(0)
        if not polls:
            raise KeyboardInterrupt
        lab.now = polls[0]
    run.time.sleep = sleep
    lab.args("--apply")
    with pytest.raises(KeyboardInterrupt):
        run.main()
    got, text = events(capsys)
    assert [(e["event"], e.get("committed")) for e in got] == [("seal", False), ("reveal", None), ("seal_failed", None), ("seal", True)] and not text
    assert set(got[1]) == {"event", "issue", "drand_round", "decided", "revealed", "weeks_held", "file", "publish"}
    os.remove(f"{lab.data}/miner/hk/state.json")                  # as if week 111 had never been sealed
    os.remove(f"{lab.data}/miner/hk/tables/111.jsonl.gz")
    polls[:] = [CLOSED, CLOSED]
    with pytest.raises(KeyboardInterrupt):
        run.main()
    assert [e["event"] for e in events(capsys)[0]] == ["missed", "reveal", "missed"]


def test_r1_on_a_starter_pack_is_refused_at_once(lab):
    lab.args("--pack-url", "https://p", forecaster="r1")
    with pytest.raises(SystemExit, match="r1 does not run on a starter pack"):
        run.main()


# ------------------------------------------------------------------ sealed tables stay secret
def test_git_ignores_the_data_folder_of_the_guide_and_any_sealed_table():
    def ignored(path):
        p = subprocess.run(["git", "-C", ROOT, "check-ignore", "-q", "--no-index", path], capture_output=True)
        return p.returncode if p.returncode < 2 else pytest.skip("not a git checkout")
    assert ignored("mydata/pack.json") == ignored("other/miner/hk/tables/2920.jsonl.gz") == 0
    assert ignored("clearance/miner/table.py") == 1


def test_publish_pushes_reveals_but_never_a_sealed_table(tmp_path, monkeypatch):
    for k, v in (("GIT_CONFIG_GLOBAL", os.devnull), ("GIT_CONFIG_SYSTEM", os.devnull), ("LC_ALL", "C")):
        monkeypatch.setenv(k, v)
    remote, repo = str(tmp_path / "remote.git"), str(tmp_path / "repo")
    git = lambda *a: subprocess.run(["git", *a], capture_output=True, text=True, check=True).stdout
    git("init", "-q", "--bare", "-b", "main", remote)
    git("clone", "-q", remote, repo)
    git("-C", repo, "checkout", "-q", "-B", "main")
    git("-C", repo, "config", "user.useConfigOnly", "true")
    os.makedirs(f"{repo}/hk/reveals")
    open(f"{repo}/hk/reveals/111.jsonl.gz", "w").close()
    with pytest.raises(RuntimeError, match="git commit failed: .*identity unknown"):
        publish.publish(repo, attempts=1)
    git("-C", repo, "config", "user.name", "miner")
    git("-C", repo, "config", "user.email", "miner@example.com")
    assert publish.publish(repo, attempts=1) == 0
    os.makedirs(f"{repo}/d/miner/hk/tables")
    open(f"{repo}/d/miner/hk/tables/111.jsonl.gz", "w").close()
    open(f"{repo}/hk/reveals/112.jsonl.gz", "w").close()
    with pytest.raises(RuntimeError, match="is a sealed table and must stay secret"):
        publish.publish(repo, attempts=1)
    assert git("-C", remote, "ls-tree", "-r", "--name-only", "main").split() == ["hk/reveals/111.jsonl.gz"]


def test_two_computers_that_publish_the_same_file_do_not_block_each_other(tmp_path, monkeypatch):
    for k, v in (("GIT_CONFIG_GLOBAL", os.devnull), ("GIT_CONFIG_SYSTEM", os.devnull), ("LC_ALL", "C"), *(
            (f"GIT_{who}_{what}", x) for who in ("AUTHOR", "COMMITTER") for what, x in (("NAME", "miner"), ("EMAIL", "miner@example.com")))):
        monkeypatch.setenv(k, v)
    remote, a, b = (str(tmp_path / x) for x in ("remote.git", "a", "b"))
    git = lambda *x: subprocess.run(["git", *x], capture_output=True, text=True, check=True).stdout
    git("init", "-q", "--bare", "-b", "main", remote)
    for repo in (a, b):
        git("clone", "-q", remote, repo)
        git("-C", repo, "checkout", "-q", "-B", "main")
        write_reveals(f"{repo}/hk/reveals/110.jsonl.gz", [{"p": 1, "of": "both"}])
        write_reveals(f"{repo}/hk/reveals/111.jsonl.gz", [{"p": k, "of": repo} for k in range(50)])
    assert publish.publish(a, attempts=1) == 0 and publish.publish(b, attempts=2, wait=0) == 0
    write_reveals(f"{b}/hk/reveals/112.jsonl.gz", [{"p": 3}])
    assert publish.publish(b, attempts=1) == 0 and not os.path.exists(f"{b}/.git/rebase-merge")
    assert git("-C", remote, "ls-tree", "-r", "--name-only", "main").split() == [f"hk/reveals/{n}.jsonl.gz" for n in (110, 111, 112)]
    assert git("-C", b, "status", "--porcelain") == "" and git("-C", remote, "log", "--format=%s", "main").count("\n") == 3
    for repo in (a, b):
        write_reveals(f"{repo}/hk/reveals/113.jsonl.gz", [{"p": k, "of": repo} for k in range(50)])
    assert publish.publish(a, attempts=2, wait=0) == 0
    git("-C", b, "add", "-A")
    git("-C", b, "commit", "-q", "-m", "113")                     # an earlier version left its rebase half-way here
    assert subprocess.run(["git", "-C", b, "pull", "-q", "--rebase", "origin", "main"], capture_output=True).returncode
    write_reveals(f"{b}/hk/reveals/114.jsonl.gz", [{"p": 4}])
    assert os.path.exists(f"{b}/.git/rebase-merge") and publish.publish(b, attempts=2, wait=0) == 0
    assert git("-C", remote, "ls-tree", "-r", "--name-only", "main").split() == [f"hk/reveals/{n}.jsonl.gz" for n in (110, 111, 112, 113, 114)]
    assert git("-C", b, "status", "--porcelain", "--branch").strip().startswith("## main") and os.path.exists(f"{b}/hk/reveals/114.jsonl.gz")
    for repo in (a, b):
        write_reveals(f"{repo}/hk/reveals/115.jsonl.gz", [{"p": k, "of": repo} for k in range(50)])
    assert publish.publish(a, attempts=2, wait=0) == 0
    git("-C", b, "add", "-A")
    git("-C", b, "commit", "-q", "-m", "115")
    assert subprocess.run(["git", "-C", b, "pull", "-q", "--rebase", "origin", "main"], capture_output=True).returncode
    git("-C", b, "add", "-A")
    git("-C", b, "checkout", "-q", "-B", "main")                  # half-way again, and somebody has put the folder back on main by hand
    write_reveals(f"{a}/hk/reveals/116.jsonl.gz", [{"p": 6}])
    write_reveals(f"{b}/hk/reveals/117.jsonl.gz", [{"p": 7}])
    assert publish.publish(a, attempts=2, wait=0) == publish.publish(b, attempts=3, wait=0) == 0
    assert git("-C", remote, "ls-tree", "-r", "--name-only", "main").split()[-3:] == [f"hk/reveals/{n}.jsonl.gz" for n in (115, 116, 117)]


def test_a_merge_that_was_left_half_way_and_changes_nothing_is_concluded(tmp_path, monkeypatch):
    for k, v in (("GIT_CONFIG_GLOBAL", os.devnull), ("GIT_CONFIG_SYSTEM", os.devnull), ("LC_ALL", "C"), *(
            (f"GIT_{who}_{what}", x) for who in ("AUTHOR", "COMMITTER") for what, x in (("NAME", "miner"), ("EMAIL", "miner@example.com")))):
        monkeypatch.setenv(k, v)
    remote, a, b = (str(tmp_path / x) for x in ("remote.git", "a", "b"))
    git = lambda *x, check=True: subprocess.run(["git", *x], capture_output=True, text=True, check=check).stdout
    git("init", "-q", "--bare", "-b", "main", remote)
    for repo in (a, b):
        git("clone", "-q", remote, repo)
        git("-C", repo, "checkout", "-q", "-B", "main")
        write_reveals(f"{repo}/hk/reveals/111.jsonl.gz", [{"p": k, "of": repo} for k in range(50)])
    assert publish.publish(a, attempts=1) == 0
    git("-C", b, "add", "-A")
    git("-C", b, "commit", "-q", "-m", "111")
    git("-C", b, "pull", "-q", "--no-rebase", "--allow-unrelated-histories", "origin", "main", check=False)
    assert os.path.exists(f"{b}/.git/MERGE_HEAD") and publish.publish(b, attempts=2, wait=0) == 0
