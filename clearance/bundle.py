"""A small archive that is enough to check a validator, or to rebuild the canonical queue.

    python -I -m clearance.bundle --data DIR --out BUNDLE_DIR --from-week W [--archive VALIDATOR_ARCHIVE_DIR]

The full gazette archive is several gigabytes. `clearance.verify` needs only a few columns of it: which
applications were waiting in each week since W, and the outcome, cited marks, goods class, agent and applicant of
those decided since. This writes exactly that, as BUNDLE_DIR/tables/{items,issues}.parquet. With --archive it
also copies the validator's issue<N>.json files and, in BUNDLE_DIR/kept, the proved forecasts that a crown rested on
(see deciding). Once BUNDLE_DIR is published anywhere,

    python -m clearance.verify --url PUBLISHED_URL --network test --netuid N

checks the validator on any machine after a download of a few megabytes.

  * No names. The crown test groups decisions by agent and by applicant, and only compares and sorts those
    strings, so each is replaced by a code that keeps its place in the order. The results are identical.
  * Checkable. bundle.json holds a SHA-256 of the content (not of the parquet bytes) and the SHA-256 of every
    gazette zip since W. Anyone who builds the archive from INPI's own files gets the same content hash.
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import shutil

import numpy as np
import pandas as pd

from . import archive
from .rpi.queue import QueueIndex, load_items, queue_hash

ITEM_MARK = "_item"        # crown._cluster_keys names items without an agent "_item<process>"


def order_codes(values: pd.Series) -> dict[str, str]:
    """string -> code with the same sort order among themselves and against "_item<process>" keys."""
    names = sorted({v for v in values if isinstance(v, str) and v})
    if any(v.startswith(ITEM_MARK) for v in names):
        raise ValueError(f"a name starts with {ITEM_MARK!r}: codes could not keep its place")
    return {v: f"{'A' if v < ITEM_MARK else 'b'}{i:06d}" for i, v in enumerate(names)}


def compact(items: pd.DataFrame, from_week: int) -> pd.DataFrame:
    """The rows and columns of items.parquet that matter from week `from_week` on, without any name."""
    m = items.merit_n.astype("float64").fillna(1e6)
    a = items.arch_n.astype("float64").fillna(1e6)
    queued = items.madri.isna() & items.ap.isin(["Nominativa", "Mista"]) & items.pub_n.notna()
    decided = m.lt(1e6) & m.gt(from_week)
    d = items[(queued & (np.minimum(m, a) > from_week)) | decided].copy()
    dec = d.merit_n.notna()
    for col in ("proc_dec", "tit_dec"):
        codes = order_codes(d.loc[dec, col])
        d[col] = [codes.get(v) if k else None for v, k in zip(d[col], dec)]
    d["nice"] = [[str(list(v)[0])] if k and v is not None and len(v) else None for v, k in zip(d.nice, dec)]
    d["label"] = [[str(x) for x in v] if k and v is not None else None for v, k in zip(d.label, dec)]
    d["label_kind"] = d.label_kind.where(dec, None)
    d["eligible"] = d.eligible.where(dec, None)
    d["madri"] = d.madri.where(d.madri.isna(), "x")
    d["name"] = None
    for col in ("pub_n", "merit_n", "arch_n"):
        d[col] = d[col].astype("Int32")
    return d.drop(columns=["pid"]).sort_values("p", kind="stable").reset_index(drop=True)


def content_hash(items: pd.DataFrame, issues: pd.DataFrame) -> str:
    """SHA-256 over the values, the same however and wherever the parquet files were written."""
    h = hashlib.sha256(b"clearance/bundle/v1")
    none = lambda v: None if v is None or v is pd.NA or (isinstance(v, float) and v != v) else v
    for r in issues.itertuples(index=False):
        h.update(json.dumps([int(r.n), str(r.date)[:10], none(r.zip_sha256)]).encode())
    cols = ["p", "pub_n", "merit_n", "arch_n", "madri", "ap", "label_kind", "label", "eligible", "proc_dec", "tit_dec", "nice"]
    for row in zip(*(items[c] for c in cols)):
        out = [(list(v) if isinstance(v, (list, np.ndarray)) else
                bool(v) if isinstance(v, (bool, np.bool_)) else
                int(v) if isinstance(v, (int, np.integer)) else none(v)) for v in row]
        h.update(json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode())
    return h.hexdigest()


def deciding(r: dict) -> set[str]:
    """Whose reveals an archived issue's head rests on: the owner's, the head's and, when more than two passed at once, those
    of all who did, because one that lost can have beaten the one that joined first."""
    passed = [hk for hk, x in (r.get("looks") or {}).items() if x.get("passed")]
    return {r.get("head", ""), *r.get("owner_hotkeys", []), *(passed if len(passed) > 2 else [])}


def build(data: str, out: str, from_week: int, archive_dir: str | None = None,
          mirror_copies: dict[str, str] | None = None) -> dict:
    with archive.consistent(data):
        items = load_items(os.path.join(data, "tables"))
        issues = pd.read_parquet(os.path.join(data, "tables", "issues.parquet"), columns=["n", "date", "zip_sha256"])
    last = int(issues.n.max())
    issues = issues[issues.n >= from_week].sort_values("n").reset_index(drop=True)
    small = compact(items, from_week)
    full, light = QueueIndex(items), QueueIndex(small.assign(pid=small.p.astype(np.int64)))
    queues = {}
    for w in issues.n.astype(int):
        q = full.queue(w)
        if not np.array_equal(q, light.queue(w)):
            raise RuntimeError(f"week {w}: the small archive does not give the same queue")
        queues[str(w)] = {"n": int(len(q)), "queue_hash": queue_hash(q).hex()}
    tdir = os.path.join(out, "tables")
    os.makedirs(tdir, exist_ok=True)
    small.to_parquet(os.path.join(tdir, "items.parquet"), index=False, compression="zstd", compression_level=19)
    issues.to_parquet(os.path.join(tdir, "issues.parquet"), index=False)
    done, leaders = [], set()
    for p in glob.glob(os.path.join(archive_dir, "issue*.json")) if archive_dir else []:
        os.makedirs(os.path.join(out, "archive"), exist_ok=True)
        shutil.copyfile(p, os.path.join(out, "archive", os.path.basename(p)))
        done.append(int(re.search(r"issue(\d+)\.json$", p).group(1)))
        with open(p) as f:
            r = json.load(f)
        leaders |= deciding(r)
    for hk in leaders - {""}:
        for n in done:
            name = os.path.join("kept", hk, "reveals", f"{n}.jsonl.gz")
            if os.path.exists(p := os.path.join(os.path.dirname(os.path.abspath(archive_dir)), name)):
                os.makedirs(os.path.join(out, "kept", hk, "reveals"), exist_ok=True)
                shutil.copyfile(p, os.path.join(out, name))
    meta = {"from_week": from_week, "last_issue": last, "rows": int(len(small)), "content_sha256": content_hash(small, issues),
            "archived_issues": sorted(done), "mirror_copies": mirror_copies or {}, "queues": queues, "gazette_zip_sha256": {str(int(n)): s for n, s in zip(issues.n, issues.zip_sha256)}}
    with open(os.path.join(out, "bundle.json"), "w") as f:
        json.dump(meta, f, indent=1)
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="a full gazette archive (clearance.archive layout)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--from-week", type=int, required=True, help="the subnet's genesis week")
    ap.add_argument("--archive", default=None, help="the validator's archive dir, to publish with the bundle")
    ap.add_argument("--mirror-copy", action="append", default=[], metavar="URL=PATH",
                    help="rehearsals only: reveals committed at URL are kept at PATH inside the bundle")
    a = ap.parse_args()
    m = build(a.data, a.out, a.from_week, a.archive, dict(x.split("=", 1) for x in a.mirror_copy))
    print(json.dumps({k: v for k, v in m.items() if k not in ("queues", "gazette_zip_sha256")}), flush=True)


if __name__ == "__main__":
    main()
