"""The starter pack: everything a new miner needs, in about 112 MB instead of a 14 GB archive.

    python -I -m clearance.starter build --data FULL_ARCHIVE --out PACK_DIR [--weeks 40]
    python -I -m clearance.starter fetch --url PACK_URL --data DIR

It holds the canonical queue with every waiting application's name and classes, the decisions of the last
21 months with their cited marks, and the register of 5.5 million earlier marks (number, name, classes, first
gazette issue). It holds no applicants, agents or goods descriptions. The files are cut-down copies of the full
archive's tables, so the same code reads both: scripts/backtest_forecaster.py, the base-rate and R0 forecasters
and your own. R0 built from a pack gives the same Merkle root as R0 built from the full archive. R1 needs the full
archive: it also reads the agent and the filing date in items.parquet.

A miner started with --pack-url fetches each week's new pack instead of building the archive itself. That trusts
the publisher for the week's data; a wrong queue would only fail your own table. The full archive
(docs/AUDIT.md, "Reproduce") removes that trust.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from . import archive
from .miner.forecast import FIT_WEEKS
from .rpi.queue import QueueIndex, load_items, queue_hash

FILES = ("items.parquet", "marks.parquet", "events.parquet", "issues.parquet")
ITEM_COLS = ["p", "pub_n", "merit_n", "arch_n", "opp_n", "madri", "ap", "name", "nice", "nac", "label_kind", "label", "eligible"]
MARK_COLS = ["p", "n", "name", "nice", "nac", "dep"]
EVENT_COLS = ["p", "n", "c", "cited", "cited_nm", "sob", "sob_nm"]
MAX_FILE = 512 << 20


def first_marks(path: str) -> pa.Table:
    """marks.parquet cut to the rows miner.register reads: each process's first name, first classes, first filing date."""
    mk = pq.read_table(path, columns=MARK_COLS)
    mk = mk.take(pc.sort_indices(mk.select(["n"]), sort_keys=[("n", "ascending")]))      # stable, as in build_register
    some = lambda c: pc.greater(pc.fill_null(pc.list_value_length(mk[c]), 0), 0)
    p = mk["p"].combine_chunks().dictionary_encode().indices.to_numpy(zero_copy_only=False)
    keep = []
    for mask in (pc.greater(pc.fill_null(pc.utf8_length(mk["name"]), 0), 0), pc.or_(some("nice"), some("nac")), pc.is_valid(mk["dep"])):
        idx = np.flatnonzero(mask.to_numpy(zero_copy_only=False))
        keep.append(idx[np.unique(p[idx], return_index=True)[1]])
    return mk.take(np.unique(np.concatenate(keep)))        # still in issue order


def build(data: str, out: str, weeks: int = 40) -> dict:
    src = os.path.join(data, "tables")
    os.makedirs(out, exist_ok=True)
    with archive.consistent(data):
        iss = pd.read_parquet(os.path.join(src, "issues.parquet"), columns=["n", "date"])
        last = int(iss.n.max())
        start = last - weeks
        it = pd.read_parquet(os.path.join(src, "items.parquet"), columns=ITEM_COLS)
        m, a = (it[c].astype("float64").fillna(1e6) for c in ("merit_n", "arch_n"))
        waiting = it.madri.isna() & it.ap.isin(["Nominativa", "Mista"]) & it.pub_n.notna() & (np.minimum(m, a) > start)
        it = it[waiting | (m.lt(1e6) & m.gt(start - FIT_WEEKS))].sort_values("p", kind="stable")
        qi = QueueIndex(load_items(src, ["p", "pub_n", "merit_n", "arch_n", "madri", "ap"]))
        zstd = {"compression": "zstd", "compression_level": 12}
        it.to_parquet(os.path.join(out, "items.parquet"), index=False, **zstd)
        iss.to_parquet(os.path.join(out, "issues.parquet"), index=False)
        pq.write_table(first_marks(os.path.join(src, "marks.parquet")), os.path.join(out, "marks.parquet"), **zstd)
        pq.write_table(pq.read_table(os.path.join(src, "events.parquet"), columns=EVENT_COLS, filters=[("c", "in", ["IPAS024", "IPAS142"])]),
                       os.path.join(out, "events.parquet"), **zstd)
    small = QueueIndex(load_items(out, ["p", "pub_n", "merit_n", "arch_n", "madri", "ap"]))
    for w in range(start, last + 1):
        if not np.array_equal(qi.queue(w), small.queue(w)):
            raise RuntimeError(f"week {w}: the pack does not give the canonical queue")
    q = qi.queue(last)
    meta = {"last_issue": last, "first_backtest_week": start, "queue": {"n": int(len(q)), "queue_hash": queue_hash(q).hex()},
            "files": {f: {"sha256": sha256(os.path.join(out, f)), "bytes": os.path.getsize(os.path.join(out, f))} for f in FILES}}
    with open(os.path.join(out, "pack.json"), "w") as f:
        json.dump(meta, f, indent=1)
    return meta


def sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(f.read()).hexdigest()


def fetch(url: str, data: str) -> list[int]:
    """Bring DIR/tables up to the pack at `url`. Returns the issues it added ([] when DIR is current). Files are
    checked against pack.json and swapped in together, so a broken download changes nothing; files already
    downloaded are kept for the next try."""
    url = url.rstrip("/")
    tables = os.path.join(data, "tables")
    here = os.path.join(data, "pack.json")
    with archive.locked(data):
        st, raw = archive.http_fetch(f"{url}/pack.json", 1 << 20)
        if st != "ok":
            raise RuntimeError(f"pack.json: {st}")
        new, old = json.loads(raw), json.load(open(here)) if os.path.exists(here) else {}
        if new["last_issue"] <= old.get("last_issue", -1):
            return []
        os.makedirs(tables, exist_ok=True)
        for f in FILES:
            part = os.path.join(tables, f + ".new")
            if os.path.exists(part) and sha256(part) == new["files"][f]["sha256"]:
                continue                                         # finished by an earlier, interrupted fetch
            print(json.dumps({"downloading": f, "mb": round(new["files"][f]["bytes"] / 1e6, 1)}), flush=True)
            st, body = archive.http_fetch(f"{url}/{f}", MAX_FILE, timeout=600)
            if st != "ok" or hashlib.sha256(body).hexdigest() != new["files"][f]["sha256"]:
                raise RuntimeError(f"{f}: {st if st != 'ok' else 'does not match pack.json'}")
            with open(part, "wb") as fh:
                fh.write(body)
            del body
        archive._set_pending(data, [new["last_issue"]])          # a stop during the swap blocks sealing until redone
        for f in FILES:
            os.replace(os.path.join(tables, f + ".new"), os.path.join(tables, f))
        with open(here, "wb") as fh:
            fh.write(raw)
        os.remove(archive._pending_path(data))
        return list(range(old.get("last_issue", new["last_issue"] - 1) + 1, new["last_issue"] + 1))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--data", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--weeks", type=int, default=40, help="how many past weeks can be backtested")
    f = sub.add_parser("fetch")
    f.add_argument("--url", required=True)
    f.add_argument("--data", required=True)
    a = ap.parse_args()
    if a.cmd == "build":
        m = build(a.data, a.out, a.weeks)
        print(json.dumps({**m, "total_mb": round(sum(x["bytes"] for x in m["files"].values()) / 1e6, 1)}), flush=True)
    else:
        print(json.dumps({"added_issues": fetch(a.url, a.data)}), flush=True)


if __name__ == "__main__":
    main()
