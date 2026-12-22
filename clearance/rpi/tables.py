"""Build analysis tables from parsed RPI issues.

Usage:
    python -I build_tables.py PARSED_DIR [PARSED_TXT_DIR] OUTDIR [--jobs 8]

Writes to OUTDIR:
    issues.parquet  n, date, format, member, zip_sha256, content_sha256, n_proc, unknown_tags
    events.parquet  one row per despacho: p, n, c (code), proc (agent), tit (first holder),
                    tit_pa, label fields for IPAS024 (xix, method, cited, pending, grounds,
                    art125), sob (IPAS142 structured blockers), opp_pet (IPAS423 petition no.), svc (protocol service/fee code, e.g. 3831 = total withdrawal)
    marks.parquet   one row per record that carries a mark name or classes: p, n, src (codes
                    of the record joined by '|'), name, ap, nat, dep, nice (list), nac (list),
                    spec (classes' specification text, truncated to 600 chars), vie (list),
                    tit, tit_pa, proc, madri
Text-era records (TXT parser output) are added to marks with src prefixed 'TXT'.
"""
import argparse
import gzip
import json
import os
import re
import sys
from multiprocessing import Pool

import pyarrow as pa
import pyarrow.parquet as pq

from .labels import refusal_parse  # noqa: E402

_ART125 = re.compile(r"alto\s+renome[^.]*?(?:n[º°o.]*\s*)?(?<!\d)(\d{9})(?!\d)", re.I)
_FREE_BLOCKER = re.compile(r"(?:processo|marca|anterioridade)\s+(?:n[º°o.]*\s*)?(?<!\d)(\d{9})(?!\d)|\((\d{9})\)", re.I)


def free_text_blockers(t, own):
    """Blocker process numbers written only in free text: 'Processo 936600381 (NAME)', 'a marca 928525120',
    '"BMA SCHOOL ..." (934709920)'. Used only when neither the structured list nor a petition names one."""
    out = []
    for a, b in _FREE_BLOCKER.findall(t or ""):
        x = a or b
        if x != own and x not in out:
            out.append(x)
    return out


def one_issue(path):
    ev, mk = [], []
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        hdr = json.loads(fh.readline())
        n = hdr["_issue"]
        for line in fh:
            r = json.loads(line)
            p = r["p"]
            tit = r["tit"][0]["n"] if r.get("tit") else None
            tit_pa = r["tit"][0]["pa"] if r.get("tit") else None
            proc = r.get("proc")
            codes = []
            for a in r["acts"]:
                c = a["c"]
                codes.append(c)
                row = {"p": p, "n": n, "c": c, "proc": proc, "tit": tit, "tit_pa": tit_pa,
                       "xix": None, "method": None, "cited": None, "pending": None,
                       "grounds": None, "art125": None, "sob": None, "opp_pet": None, "t": None,
                       "cited_nm": None, "sob_nm": None, "sob_pet": None, "svc": (a.get("pr") or {}).get("s")}
                if c == "IPAS024":
                    x = refusal_parse(a.get("t"))
                    row.update({"xix": x["xix"], "method": x["method"], "cited": x["cited"],
                                "cited_nm": [x["cited_names"].get(c, "") for c in x["cited"]],
                                "pending": x["pending"], "grounds": x["grounds"],
                                "art125": _ART125.findall(a.get("t") or ""), "t": a.get("t")})
                elif c == "IPAS142":
                    row["sob"] = [s["p"] for s in r.get("sob", []) if s.get("p")]
                    row["sob_nm"] = [s.get("m") or "" for s in r.get("sob", []) if s.get("p")]
                    # blockers named only through a petition ('Petição ... Referente ao processo N'):
                    # cancellation/nullity actions against the earlier, conflicting mark (hand audit:
                    # 30% of suspensions, absent from the structured <sobrestador> list)
                    row["sob_pet"] = [x for x in dict.fromkeys(re.findall(r"Referente\s+ao\s+processo\s+(\d{9})", a.get("t") or "", re.I))
                                      if x not in row["sob"]]
                    if not row["sob"] and not row["sob_pet"]:
                        # last 0.4%: blocker only in free text, "Processo 936600381 (NAME)" or "(934709920)"
                        row["sob_pet"] = free_text_blockers(a.get("t"), p)
                    row["t"] = a.get("t")
                elif c == "IPAS423":
                    t = a.get("t") or ""
                    m = re.search(r"(\d{12})", t)
                    row["opp_pet"] = m.group(1) if m else None
                ev.append(row)
            m = r.get("mk") or {}
            if m or r.get("nice") or r.get("nac"):
                spec = " ; ".join(x["sp"] for x in (r.get("nice") or []) + (r.get("nac") or []) if x.get("sp"))
                mk.append({"p": p, "n": n, "src": "|".join(codes), "name": m.get("nm"), "ap": m.get("ap"),
                           "nat": m.get("nat"), "dep": r.get("dep"),
                           "nice": [x["c"] for x in r.get("nice") or [] if x.get("c")],
                           "nac": [x["c"] for x in r.get("nac") or [] if x.get("c")],
                           "spec": spec[:600] if spec else None, "vie": r.get("vie") or [],
                           "tit": tit, "tit_pa": tit_pa, "proc": proc,
                           "madri": r.get("madri")})
    issue = {"n": n, "date": hdr.get("date"), "format": hdr.get("format"), "member": hdr.get("member"),
             "zip_sha256": hdr.get("zip_sha256"),
             "content_sha256": hdr.get("xml_sha256") or hdr.get("txt_sha256"),
             "n_proc": hdr.get("n_proc"), "unknown_tags": json.dumps(hdr.get("unknown_tags") or {})}
    return issue, ev, mk


EV_SCHEMA = pa.schema([
    ("p", pa.string()), ("n", pa.int32()), ("c", pa.string()), ("proc", pa.string()), ("tit", pa.string()),
    ("tit_pa", pa.string()), ("xix", pa.bool_()), ("method", pa.string()), ("cited", pa.list_(pa.string())),
    ("pending", pa.list_(pa.string())), ("grounds", pa.list_(pa.string())), ("art125", pa.list_(pa.string())),
    ("sob", pa.list_(pa.string())), ("opp_pet", pa.string()), ("t", pa.string()),
    ("cited_nm", pa.list_(pa.string())), ("sob_nm", pa.list_(pa.string())), ("sob_pet", pa.list_(pa.string())), ("svc", pa.string()),
])
MK_SCHEMA = pa.schema([
    ("p", pa.string()), ("n", pa.int32()), ("src", pa.string()), ("name", pa.string()), ("ap", pa.string()),
    ("nat", pa.string()), ("dep", pa.string()), ("nice", pa.list_(pa.string())), ("nac", pa.list_(pa.string())),
    ("spec", pa.string()), ("vie", pa.list_(pa.string())), ("tit", pa.string()), ("tit_pa", pa.string()),
    ("proc", pa.string()), ("madri", pa.string()),
])


def issue_tables(path):
    """one_issue as Arrow tables, converted in the worker: the parent only writes, so finished issues do not
    pile up in its memory as Python objects."""
    issue, ev, mk = one_issue(path)
    return (issue, pa.Table.from_pylist(ev, schema=EV_SCHEMA) if ev else None,
            pa.Table.from_pylist(mk, schema=MK_SCHEMA) if mk else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+", help="PARSED_DIR [PARSED_TXT_DIR] OUTDIR")
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    *indirs, outdir = a.dirs
    os.makedirs(outdir, exist_ok=True)
    paths = []
    for d in indirs:
        for fn in sorted(os.listdir(d)):
            if re.fullmatch(r"RM\d+\.jsonl\.gz", fn):
                paths.append(os.path.join(d, fn))
    # an issue parsed in both dirs: keep the one with records
    issues = []
    evw = pq.ParquetWriter(os.path.join(outdir, "events.parquet.tmp"), EV_SCHEMA)
    mkw = pq.ParquetWriter(os.path.join(outdir, "marks.parquet.tmp"), MK_SCHEMA)
    seen = {}
    with Pool(a.jobs) as pool:
        for issue, ev, mk in pool.imap(issue_tables, paths, chunksize=1):
            if ev is None and mk is None:
                if issue["n"] not in seen:
                    seen[issue["n"]] = issue
                continue
            seen[issue["n"]] = issue
            if ev is not None:
                evw.write_table(ev)
            if mk is not None:
                mkw.write_table(mk)
    evw.close()
    mkw.close()
    issues = sorted(seen.values(), key=lambda x: x["n"])
    # temp file + rename everywhere: a live archive may hard-link these files to another archive
    pq.write_table(pa.Table.from_pylist(issues), os.path.join(outdir, "issues.parquet.tmp"))
    os.replace(os.path.join(outdir, "issues.parquet.tmp"), os.path.join(outdir, "issues.parquet"))
    os.replace(os.path.join(outdir, "events.parquet.tmp"), os.path.join(outdir, "events.parquet"))
    os.replace(os.path.join(outdir, "marks.parquet.tmp"), os.path.join(outdir, "marks.parquet"))
    print(f"issues={len(issues)} written to {outdir}")


if __name__ == "__main__":
    main()
