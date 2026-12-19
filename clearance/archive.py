"""The local gazette archive both neurons read: fetch each new RPI issue, parse it, rebuild the tables.

Layout of a data directory:
    zip/            RM<n>.zip as first fetched (the SHA-256 is pinned in manifest.json on first fetch)
    parsed/         XML-era parser output, one RM<n>.jsonl.gz per issue
    parsed_txt/     text-era parser output (bootstrap only: audit/rpi_parse_txt.py); never changes
    tables/         issues, events, marks and items parquet files rebuilt from parsed/ + parsed_txt/
    manifest.json   {issue: zip sha256}

Miners and validators must derive the same canonical queue Q_w, so both rebuild from the same inputs
with the same pinned code. update() holds a file lock, so a miner and a validator sharing one data
directory never rebuild at the same time.

Weekly clock (UTC), for the issue published on Tuesday D:
    D             INPI uploads RM<n>.zip
    D+1 12:00     the drand quicknet round for the issue (clearance.protocol.horizon.beacon_time_for_issue)
    D+4 03:00     deadline: tables for week n sealed on chain, reveals for issue n published
    after that    validators score issue n and set weights
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import io
import json
import os
import subprocess
import sys
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone

import pandas as pd

RPI_URL = "https://revistas.inpi.gov.br/txt/RM{n}.zip"
UA = "Mozilla/5.0 (research-client)"
MAX_ZIP = 64 << 20


def http_get(url: str, limit: int, timeout: float = 60.0) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status != 200:
                return None
            data = r.read(limit + 1)
            return data if len(data) <= limit else None
    except Exception:
        return None


def http_fetch(url: str, limit: int, timeout: float = 60.0) -> tuple[str, bytes | None]:
    """("ok", body); ("absent", None) for an HTTP 4xx or a body over `limit` (the publisher's doing);
    ("unreachable", None) for network errors, timeouts and HTTP 5xx (either side's doing)."""
    import urllib.error
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(limit + 1)
            return ("ok", data) if len(data) <= limit else ("absent", None)
    except urllib.error.HTTPError as e:
        return ("absent", None) if 400 <= e.code < 500 else ("unreachable", None)
    except Exception:
        return ("unreachable", None)


def deadline_ts(issue_date: str) -> int:
    """Sealing and reveal deadline for the issue of Tuesday `issue_date`: Saturday 03:00 UTC."""
    d = datetime.strptime(issue_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return int((d + timedelta(days=4, hours=3)).timestamp())


def load_manifest(data: str) -> dict:
    p = os.path.join(data, "manifest.json")
    return json.load(open(p)) if os.path.exists(p) else {}


def save_manifest(data: str, manifest: dict) -> None:
    p = os.path.join(data, "manifest.json")
    with open(p + ".tmp", "w") as f:
        json.dump(manifest, f, indent=0, sort_keys=True)
    os.replace(p + ".tmp", p)


def fetch_issue(n: int, data: str, manifest: dict) -> str | None:
    """Download RM<n>.zip if it is published, test it, pin its SHA-256 on first fetch."""
    zipdir = os.path.join(data, "zip")
    path = os.path.join(zipdir, f"RM{n}.zip")
    if os.path.exists(path):
        return path
    raw = http_get(RPI_URL.format(n=n), MAX_ZIP)
    if not raw:
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if z.testzip() is not None:
                return None
    except zipfile.BadZipFile:
        return None
    sha = hashlib.sha256(raw).hexdigest()
    pinned = manifest.get(str(n))
    if pinned and pinned != sha:
        print(f"RM{n}: re-uploaded zip differs from the pinned first fetch; keeping the pinned bytes", flush=True)
        return None
    os.makedirs(zipdir, exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(raw)
    os.replace(path + ".tmp", path)
    manifest[str(n)] = sha
    return path


def rebuild(data: str) -> None:
    py = sys.executable
    parsed, txt, tables = (os.path.join(data, d) for d in ("parsed", "parsed_txt", "tables"))
    dirs = [parsed] + ([txt] if os.path.isdir(txt) else [])
    subprocess.run([py, "-I", "-m", "clearance.rpi.tables", *dirs, tables], check=True)
    subprocess.run([py, "-I", "-m", "clearance.rpi.items", tables], check=True)


@contextlib.contextmanager
def locked(data: str):
    os.makedirs(data, exist_ok=True)
    with open(os.path.join(data, ".archive.lock"), "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def last_issue(data: str) -> int | None:
    man = load_manifest(data)
    return max((int(k) for k in man), default=None)


def update(data: str, start_issue: int | None = None) -> list[int]:
    """Fetch, parse and add every newly published issue; rebuild the tables once if any arrived.
    Returns the new issue numbers (empty when nothing new is out yet)."""
    from .rpi.parse import parse_zip
    with locked(data):
        manifest = load_manifest(data)
        n = (max(int(k) for k in manifest) + 1) if manifest else start_issue
        if n is None:
            raise SystemExit("new archive: bootstrap it (see scripts/bootstrap_archive.py) or pass a start issue")
        new = []
        while True:
            z = fetch_issue(n, data, manifest)
            if z is None:
                break
            save_manifest(data, manifest)
            parse_zip((z, os.path.join(data, "parsed"), False))
            new.append(n)
            n += 1
        if new:
            rebuild(data)
        return new


def issue_dates(data: str) -> pd.Series:
    """issue number -> 'YYYY-MM-DD' from the rebuilt tables."""
    iss = pd.read_parquet(os.path.join(data, "tables", "issues.parquet"), columns=["n", "date"])
    return iss.set_index("n").date.astype(str).str[:10]
