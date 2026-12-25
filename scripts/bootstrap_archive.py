"""Set up a live data directory (clearance.archive layout) from an archive built by the audit scripts.

    python -I scripts/bootstrap_archive.py SRC DEST

SRC holds zip/, parsed/, parsed_txt/ and a tables dir (tables_full/ or tables/) built by
audit/fetch_rpi.sh, audit/rpi_parse.py, audit/rpi_parse_txt.py and clearance.rpi.tables + .items.
DEST gets symlinks to zip/, parsed/ and parsed_txt/ (new issues are appended there), hard links to the
table files (a rebuild replaces them in DEST without touching SRC), and manifest.json with every
issue's pinned zip SHA-256 taken from issues.parquet. open_register.parquet may be missing: only the R1
forecaster reads it, and works without it.
"""
from __future__ import annotations

import json
import os
import sys

import pandas as pd


def main():
    src, dest = (os.path.abspath(p) for p in sys.argv[1:3])
    os.makedirs(dest, exist_ok=True)
    for d in ("zip", "parsed", "parsed_txt"):
        s, t = os.path.join(src, d), os.path.join(dest, d)
        if os.path.isdir(s) and not os.path.exists(t):
            os.symlink(s, t)
    tsrc = next(p for p in (os.path.join(src, "tables_full"), os.path.join(src, "tables")) if os.path.isdir(p))
    tdst = os.path.join(dest, "tables")
    os.makedirs(tdst, exist_ok=True)
    for fn in ("issues.parquet", "events.parquet", "marks.parquet", "items.parquet", "open_register.parquet"):
        s, t = os.path.join(tsrc, fn), os.path.join(tdst, fn)
        if not os.path.exists(t) and (os.path.exists(s) or fn != "open_register.parquet"):
            os.link(s, t)
    iss = pd.read_parquet(os.path.join(tdst, "issues.parquet"), columns=["n", "zip_sha256"])
    man = {str(int(n)): s for n, s in zip(iss.n, iss.zip_sha256) if isinstance(s, str) and s}
    with open(os.path.join(dest, "manifest.json"), "w") as f:
        json.dump(man, f, indent=0, sort_keys=True)
    print(json.dumps({"dest": dest, "issues": len(man), "last_issue": max(int(k) for k in man)}))


if __name__ == "__main__":
    main()
