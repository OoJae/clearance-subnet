"""Adding a gazette issue: crash safety of archive.update, and nothing sealed from half-built tables."""
import importlib.util
import io
import json
import os
import subprocess
import sys
import types
import zipfile

import numpy as np
import pandas as pd
import pytest

from clearance import archive
from clearance.miner import run as miner_run
from clearance.miner.forecast import R0Forecaster
from clearance.rpi import items as items_mod

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _zip_bytes(n):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"RM{n}.xml", f'<revista numero="{n}" data="22/12/2026"></revista>')
    return buf.getvalue()


@pytest.fixture
def arch(tmp_path, monkeypatch):
    """An archive holding issue 100, with issue 101 published."""
    d = str(tmp_path)
    os.makedirs(os.path.join(d, "parsed"))
    archive.save_manifest(d, {"100": "x"})
    monkeypatch.setattr(archive, "http_get", lambda url, *a, **k: _zip_bytes(101) if "RM101" in url else None)
    return d


def test_interrupted_rebuild_is_finished_by_the_next_update(arch, monkeypatch):
    def killed(data):
        raise KeyboardInterrupt
    monkeypatch.setattr(archive, "rebuild", killed)
    with pytest.raises(KeyboardInterrupt):
        archive.update(arch)
    assert "101" in archive.load_manifest(arch) and archive.pending(arch) == [101]
    with pytest.raises(archive.ArchiveIncomplete):
        with archive.consistent(arch):
            pass
    built = []
    monkeypatch.setattr(archive, "rebuild", built.append)
    assert archive.update(arch) == [101]
    assert built == [arch] and archive.pending(arch) == []
    with archive.consistent(arch):
        pass
    assert archive.update(arch) == [] and len(built) == 1


def test_zip_saved_without_its_manifest_entry_is_pinned_once(arch, monkeypatch):
    os.makedirs(os.path.join(arch, "zip"))
    with open(os.path.join(arch, "zip", "RM101.zip"), "wb") as f:
        f.write(_zip_bytes(101))
    monkeypatch.setattr(archive, "rebuild", lambda data: None)
    assert archive.update(arch) == [101]
    assert len(archive.load_manifest(arch)["101"]) == 64
    assert archive.update(arch) == []


def test_miner_does_not_seal_while_a_rebuild_is_pending(arch, monkeypatch):
    def fail(data):
        raise RuntimeError("out of memory")
    monkeypatch.setattr(archive, "rebuild", fail)
    m = miner_run.Miner.__new__(miner_run.Miner)
    m.D, m.a = arch, types.SimpleNamespace(genesis_week=100)
    m.st = {"sealed": {}, "revealed": {}}
    log = []
    m.log = lambda **kw: log.append(kw["event"])
    m.seal = lambda w: pytest.fail("sealed from incomplete tables")
    m.poll()
    assert log == ["archive_update_failed", "archive_incomplete"]


def test_the_open_register_is_optional_in_a_new_archive(tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("bootstrap", os.path.join(ROOT, "scripts", "bootstrap_archive.py"))
    boot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(boot)
    src, dest = tmp_path / "rpi", tmp_path / "live"
    for d in ("zip", "parsed", "tables_full"):
        (src / d).mkdir(parents=True)
    pd.DataFrame({"n": [100, 101], "zip_sha256": ["a" * 64, "b" * 64]}).to_parquet(src / "tables_full" / "issues.parquet")
    for f in ("events", "marks", "items"):
        (src / "tables_full" / f"{f}.parquet").write_text(f)
    monkeypatch.setattr(sys, "argv", ["bootstrap", str(src), str(dest)])
    boot.main()
    assert json.loads(capsys.readouterr().out)["last_issue"] == 101
    assert sorted(os.listdir(dest / "tables")) == ["events.parquet", "issues.parquet", "items.parquet", "marks.parquet"]
    (src / "tables_full" / "open_register.parquet").write_text("open")
    boot.main()                                               # it is linked in once it is there
    assert (dest / "tables" / "open_register.parquet").read_text() == "open"
    os.remove(src / "tables_full" / "marks.parquet")
    os.remove(dest / "tables" / "marks.parquet")
    with pytest.raises(FileNotFoundError):                    # the others are needed
        boot.main()


def test_checking_a_validator_needs_no_file_locks():
    """Windows has no fcntl, and clearance.verify writes to nobody's archive."""
    code = "import sys; sys.modules['fcntl'] = None; import clearance.report, clearance.verify"
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


def test_r0_register_follows_the_archive_files(tmp_path, monkeypatch):
    from clearance.miner import register as R
    for f in ("marks.parquet", "events.parquet"):
        (tmp_path / f).write_bytes(b"1")
    calls = []

    def build(T):
        calls.append(T)
        return pd.DataFrame({c: [len(calls)] for c in ["p", "name_n", "cls_n", "cls", "compact"]}), None
    monkeypatch.setattr(R, "build_register", build)
    monkeypatch.setattr(R0Forecaster, "_reg_cache", {})
    T = str(tmp_path)
    assert R0Forecaster()._register(T).p[0] == 1
    assert R0Forecaster()._register(T).p[0] == 1       # same files: reused
    (tmp_path / "marks.parquet").write_bytes(b"12")
    assert R0Forecaster()._register(T).p[0] == 2       # a new issue rewrote the tables


def test_in_child_runs_in_another_process():
    assert miner_run.in_child(os.getpid) != os.getpid()


def test_items_do_not_depend_on_the_slice_size(tmp_path, monkeypatch):
    from clearance.rpi.tables import EV_SCHEMA, MK_SCHEMA
    import pyarrow as pa
    import pyarrow.parquet as pq
    rng = np.random.default_rng(1)
    ev, mk = {1: [], 2: [], 3: []}, {1: [], 2: [], 3: []}
    for k in range(60):
        p = f"{900_000_000 + int(rng.integers(10**6)) * 60 + k:09d}"
        ev[1].append({"p": p, "n": 1, "c": "IPAS009"})
        mk[1].append({"p": p, "n": 1, "src": "IPAS009", "name": f"M{k}", "ap": "Nominativa", "nice": ["09"], "nac": []})
        c = ["IPAS029", "IPAS024", "IPAS142", "IPAS423", "IPAS270", None][k % 6]
        if c:
            ev[2].append({"p": p, "n": 2, "c": c, "xix": c == "IPAS024", "cited": ["800000001"], "pending": [],
                          "art125": [], "sob": ["800000002"], "sob_pet": [], "svc": "3831" if k % 12 == 4 else "1"})
        ev[3].append({"p": p, "n": 3, "c": "IPAS029"})
    for name, rows, schema in (("events", ev, EV_SCHEMA), ("marks", mk, MK_SCHEMA)):
        with pq.ParquetWriter(tmp_path / f"{name}.parquet", schema) as w:
            for n in (1, 2, 3):
                if rows[n]:
                    w.write_table(pa.Table.from_pylist(rows[n], schema=schema))
    monkeypatch.setattr("sys.argv", ["items", str(tmp_path)])
    out = []
    for size in (1000, 7):
        monkeypatch.setattr(items_mod, "SLICE_ITEMS", size)
        items_mod.main()
        out.append(pq.read_table(tmp_path / "items.parquet"))
    assert out[0].equals(out[1])
    it = out[0].to_pandas()
    assert it.p.is_monotonic_increasing and len(it) == 60
    assert it.label_kind.value_counts().to_dict() == {"none": 40, "xix": 10, "sob": 10}
    assert it.arch_n.notna().sum() == 5                 # only fee code 3831 is a withdrawal
    assert (it.opp_n == 2).sum() == 10 and not it.eligible[it.opp_n == 2].any()
    assert json.dumps(sorted(set(it.merit_n.tolist()))) == "[2, 3]"
