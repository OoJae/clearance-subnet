"""Parse INPI RPI trademark issues of the TEXT era (RM{n}.zip holding one rm{n}.txt,
roughly RM1800-RM22xx, 2005-2014) into JSONL.gz files with the XML-era schema of
rpi_parse.py, so downstream code can treat both eras alike.

Usage:
    python -I rpi_parse_txt.py ZIPDIR OUTDIR [--jobs 8] [--min N] [--max N] [--force]

For every RM{n}.zip in ZIPDIR whose single member is a .txt file this writes
OUTDIR/RM{n}.jsonl.gz (XML-era zips are skipped; rpi_parse.py handles them).
Output is rewritten when the zip or this script is newer than it, or with --force.

Line 1 is an issue header:
    {"_issue": n, "date": "YYYY-MM-DD", "date_src": "computed", "member": "rm{n}.txt",
     "format": "txt", "zip_sha256": ..., "txt_sha256": ..., "n_proc": records,
     "n_blocks": entries in the file, "unparsed_lines": lines not captured in any field,
     "unparsed_examples": [first few], "malformed": {field: lines kept raw because the
     value did not parse}, "cont_lines": {field: wrapped lines appended to it},
     "merge_conflicts": {field: n}, "c1_chars": {...}, "eof_markers": n,
     "date_check": {...}}
  eof_markers  literal "endoffile" strings (concatenation leftovers, seen glued to a
            Procurador line and to a spec that then lost its Procurador) removed.
  malformed keys: no_line (No. line without a 3-digit code), no_date, p_len (process
            number not 9 digits), tit_country (no "(CC)"/"(CC/UF)" suffix), apres, cfe,
            cfe_code, ncl, clas, prior, doc_without_tit, esp_multi_nac, proc_repeat,
            star_repeat, orphan_entry (a Tit. line after other fields, i.e. an entry
            whose No. line is missing; its lines are counted as unparsed, not merged).
  Entries are split on "No." lines, not blank lines: one RM2100 entry has no blank
  line before the next No. line.

  date      The text files carry no issue date. It is computed as RPI 1829 = 2006-01-24
            plus one week per issue, +1 day when that Tuesday is a national holiday
            (1 Jan, Carnival Tuesday, 21 Apr, 1 May, 7 Sep, 12 Oct, 2 Nov, 15 Nov, 25 Dec).
            Checked against 168 "RPI nnnn, DE dd/mm/yyyy" citations found in RM1800,
            RM2000, RM2100 and RM2200 (RPI 1779-2199): all agree except obvious typos;
            the holiday shift was observed for Carnival, 1 Jan, 21 Apr, 12 Oct, 2 Nov and
            25 Dec and is assumed for the others. The same formula also gives the XML
            header date of RM2900 (2026-08-04). date_check counts, for this issue's
            own text, how many such citations agree with the formula.
            The zip member timestamp is NOT the issue date (RM1800's is a week early).

Every following line is one process (all entries for the same process number in the
issue are merged in file order, like one <processo> with several <despacho>):
    p      process number (9 digits, string)
    dep    filing date (ISO) or null. The No. line date is the FILING date only for
           application-stage codes (< 500); for registration codes (>= 500) it is the
           start of the current registration term (grant date, or a 10-year renewal
           anniversary), so dep is left null for those and the date goes to dtv.
           Evidence: on processes also present in parsed XML issues, the TXT date
           equals XML data-deposito in every comparable case for codes < 500 and never
           for codes >= 500; against a process-number -> filing-date model, 99-100% of
           codes < 500 fall within 120 days, 0% of codes >= 500 do (795 is mixed: 1/6).
    dtv    (txt only) date shown with a registration code (>= 500): start of the
           current registration term as inferred above, or null
    acts   [{"c": "TXT" + 3-digit code, "nm": null, "t": complement text (the '*' line,
             leading '*' removed) or null, "pr": {"n","d","s": null} when the complement
             starts with a single petition reference, else null,
             "d": ISO date printed on that entry's No. line (txt only)}]
           The text files contain no legend of the numeric codes, so nm is always null;
           see txt_despacho_codes.json for meanings inferred from entry text.
    mk     {"nm": mark name or null, "ap": apresentacao, "nat": natureza} or null when
           the entry has neither an Apres. nor a Marca line
    nice   [{"c": Nice class "01".."45", "ed": NCL edition ("7".."10"), "sp": spec,
             "st": null}]   (from "NCL(ed) cc spec", wrapped spec lines joined by " ")
    nac    [{"c": national class "25", "sp": spec from "Especific.:" or null,
             "sub": ["10", "20"]}]   (from "Clas.Prod/Serv: 25.10 ; 25.20")
    esp    (txt only) "Especific.:" text on an entry with no class line, else null
    vie    [Vienna codes "26.3.1"; two-level codes such as "28.19" kept, as in XML];
           shorthand "26.7.1,25" -> 26.7.1, 26.7.25 and "27.5.8-10" -> 27.5.8, 27.5.9,
           27.5.10
    vie_ed (txt only) CFE edition, e.g. "4", or null
    tit    [{"n": holder name, "pa": country, "uf": state ("" for foreign, as in XML),
             "doc": CNPJ/CPF/INPI number from the C.N.P.J. line (txt only)}]
    proc   procurador text or null ("O PRÓPRIO." kept verbatim)
    sob    always [] (the text era has no structured blocking-process field; blocking
           processes appear only inside acts[].t)
    madri  always null (Brazil was not in the Madrid system in this era)
    prio   [{"d": ISO date, "n": number, "pa": country}]
    apo    apostila text or null
When two merged entries disagree on a register field, the first entry's value is
kept and the header counts the conflict.
Encoding: bytes are decoded as Latin-1; the three C1 bytes seen in samples are mapped
(0x80 -> 'Ç', 0x90 -> 'É' (cp850 leftovers in names), 0x95 -> '•' (cp1252 bullet));
any other C1 character is kept and counted in c1_chars. Tabs become spaces.
Nothing is interpreted beyond this; labels and citations are derived downstream.
"""
import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import sys
import zipfile
from collections import Counter
from multiprocessing import Pool

MAX_MEMBER = 400 << 20          # refuse absurdly large members (untrusted input)
C1_MAP = {0x80: "Ç", 0x90: "É", 0x95: "•"}
ANCHOR_N, ANCHOR_D = 1829, dt.date(2006, 1, 24)
FIXED_HOLIDAYS = {(1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (12, 25)}

RX_NO = re.compile(r"^No\.\s*(\d+)\s*(.*)$")
RX_NO_REST = re.compile(r"^(?:(\d{2}/\d{2}/\d{4})\s+)?(\d{3})\s*$")
FIELDS = [  # (name, regex); first match wins
    ("tit", re.compile(r"^Tit\.\s*(.*)$")),
    ("doc", re.compile(r"^C\.N\.P\.J\.[^:]*:\s*(.*)$")),
    ("apres", re.compile(r"^Apres\.\s*:\s*(.*)$")),
    ("marca", re.compile(r"^Marca\s*:\s?(.*)$")),
    ("cfe", re.compile(r"^CFE\s*\((.*)$")),
    ("ncl", re.compile(r"^NCL\s*\((.*)$")),
    ("clas", re.compile(r"^Clas\.\s*Prod\s*/\s*Serv\s*:\s*(.*)$")),
    ("esp", re.compile(r"^Especific\.\s*:\s*(.*)$")),
    ("prior", re.compile(r"^Prior\.\s*:\s*(.*)$")),
    ("apo", re.compile(r"^Apostila\s*:\s*(.*)$")),
    ("proc", re.compile(r"^Procurador\s*:\s*(.*)$")),
    ("star", re.compile(r"^\*(.*)$")),
]
WRAPPABLE = {"ncl", "esp", "apo", "star"}   # fields whose text may continue on next lines
RX_TIT = re.compile(r"^(.*?)\s*\(([^()]*)\)\s*$")
RX_APRES = re.compile(r"^(.*?)\s*;\s*Nat\.\s*:\s*(.*)$")
RX_NCL = re.compile(r"^\s*(\d+)\s*\)\s*(\d{1,2})(?!\d)\s*(.*)$")
RX_CFE = re.compile(r"^\s*(\d+)\s*\)\s*(.*)$")
RX_PRIOR = re.compile(r"^(.*?)\s*(\d{2}/\d{2}/\d{4})\s*([A-Z]{2})?\s*$")
RX_VIE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{1,2})$")
RX_PET = re.compile(   # one leading petition reference; "PET ... E PET ..." deliberately not matched
    r"^\s*PET(?:I[ÇC][ÃA]O|\.)?\s*(?:ELETR[ÔO]NICA|DE\s+TRANSFER[ÊE]NCIA)?\s*[:.]?\s*(?:INPI\s*)?"
    r"(?:N[º°O]\.?\s*:?\s*)?"
    r"(?:\(?(?:[A-Z]{2}(?:/[A-Z]{2})?|WE?B|NP[A-Z]{2})\)?\.?\s*,?\s*)?(?:N[º°O]\.?\s*:?\s*)?"
    r"(\d{6,12})(?:\s*/\s*(?:WE?B|[A-Z]{2}))?(?:\s+WE?B)?\s*(?:\([^)]*\))?\s*,?\s*"
    r"DE\s+(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})\b")
RX_EOF = re.compile(r"(?:endoffile)+", re.I)
RX_CITE = re.compile(r"RPI\s*(?:N[º°O]\.?\s*)?(\d{4})\s*,?\s*DE\s*(\d{1,2})[/.](\d{1,2})[/.](\d{4})")


def easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    j, k = c // 4, c % 4
    m = (a + 11 * h) // 319
    r = (2 * e + 2 * j - k - h + m + 32) % 7
    month = (h - m + r + 90) // 25
    day = (h - m + r + month + 19) % 32
    return dt.date(y, month, day)


def issue_date(n):
    d = ANCHOR_D + dt.timedelta(weeks=n - ANCHOR_N)
    if (d.month, d.day) in FIXED_HOLIDAYS or d == easter(d.year) - dt.timedelta(days=47):
        d += dt.timedelta(days=1)
    return d


def iso(s):
    m = re.fullmatch(r"\s*(\d{2})/(\d{2})/(\d{4})\s*", s or "")
    if not m:
        return None
    try:
        return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
    except ValueError:
        return None


def clean(s):
    s = (s or "").replace("\t", " ").strip()
    return s or None


def mostly_lower(s):
    lo = sum(ch.islower() for ch in s)
    up = sum(ch.isupper() for ch in s)
    return lo > up


def parse_vie(body, malformed):
    out = []
    for tok in body.split(";"):
        prefix = None
        for part in tok.split(","):
            part = part.strip()
            if not part:
                continue
            m = RX_VIE.match(part)
            r = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{1,2})-(\d{1,2})", part)
            if m:
                prefix = f"{m.group(1)}.{m.group(2)}."
                out.append(f"{int(m.group(1))}.{int(m.group(2))}.{int(m.group(3))}")
            elif r and 0 < int(r.group(4)) - int(r.group(3)) <= 30:
                prefix = f"{r.group(1)}.{r.group(2)}."
                out += [f"{int(r.group(1))}.{int(r.group(2))}.{k}"
                        for k in range(int(r.group(3)), int(r.group(4)) + 1)]
            elif re.fullmatch(r"\d{1,2}\.\d{1,2}", part):   # two-level codes (28.19, 3.15) occur in XML too
                prefix = None
                a, b = part.split(".")
                out.append(f"{int(a)}.{int(b)}")
            elif prefix and re.fullmatch(r"\d{1,2}", part):
                out.append(prefix + str(int(part)))
            elif prefix and re.fullmatch(r"\d{1,2}-\d{1,2}", part):
                a, b = map(int, part.split("-"))
                out += [prefix + str(k) for k in range(a, b + 1)] if 0 < b - a <= 30 else [prefix + part]
            else:
                out.append(part)
                malformed["cfe_code"] += 1
    return out


def new_block(p, rest, malformed):
    m = RX_NO_REST.match(rest)
    if m:
        date, code = iso(m.group(1)), m.group(2)
        if m.group(1) and date is None:
            malformed["no_date"] += 1
    else:
        malformed["no_line"] += 1
        date, code = None, None
    return {"p": p, "d": date, "code": code, "tit": [], "mk": None, "nice": [], "nac": [],
            "esp": None, "vie": [], "vie_ed": None, "proc": None, "prio": [], "apo": None,
            "star": []}


def finish_block(b):
    t = " ".join(b["star"]).strip() or None
    pr = None
    if t:
        m = RX_PET.match(t)
        if m:
            y = m.group(4)
            if len(y) == 2:
                y = ("20" if int(y) <= 30 else "19") + y
            try:
                d = dt.date(int(y), int(m.group(3)), int(m.group(2))).isoformat()
            except ValueError:
                d = None
            pr = {"n": m.group(1), "d": d, "s": None}
    b["act"] = {"c": f"TXT{b['code']}" if b["code"] else None, "nm": None, "t": t, "pr": pr, "d": b["d"]}
    return b


def parse_text(text):
    """Return (blocks, stats) for one decoded issue text."""
    unparsed, examples = 0, []
    malformed, cont = Counter(), Counter()
    blocks, b, last = [], None, None

    def bad(line):
        nonlocal unparsed
        unparsed += 1
        if len(examples) < 10:
            examples.append(line[:200])

    for raw in text.split("\n"):
        line = raw.rstrip("\r").replace("\t", " ")
        if not line.strip():
            continue
        m = RX_NO.match(line)
        if m:
            if b:
                blocks.append(finish_block(b))
            b, last = new_block(m.group(1), m.group(2), malformed), "no"
            if len(m.group(1)) != 9:
                malformed["p_len"] += 1
            continue
        if b is None:              # before the first entry, or inside a quarantined orphan
            bad(line)
            continue
        field, val = None, None
        for name, rx in FIELDS:
            fm = rx.match(line)
            if fm:
                field, val = name, fm.group(1)
                break
        # a holder line after other fields means an entry whose No. line is missing:
        # quarantine it (lines counted as unparsed) rather than merge it into this process
        if field == "tit" and b["tit"] and last not in ("tit", "doc"):
            blocks.append(finish_block(b))
            b, last = None, None
            malformed["orphan_entry"] += 1
            bad(line)
            continue
        # a '*' line that reads like lower-case spec text continues the spec
        if field == "star" and last in ("ncl", "esp") and (mostly_lower(val) or val.lstrip().startswith(";")):
            field = None
        if field is None:
            if last in WRAPPABLE:
                cont[last] += 1
                s = line.strip()
                if last == "ncl" and b["nice"]:
                    e = b["nice"][-1]
                    e["sp"] = f"{e['sp']} {s}" if e["sp"] else s
                elif last == "esp":
                    if b["nac"]:
                        e = b["nac"][-1]
                        e["sp"] = f"{e['sp']} {s}" if e["sp"] else s
                    else:
                        b["esp"] = f"{b['esp']} {s}" if b["esp"] else s
                elif last == "apo":
                    b["apo"] = f"{b['apo']} {s}" if b["apo"] else s
                elif last == "star":
                    b["star"].append(s)
                else:
                    bad(line)
            else:
                bad(line)
            continue
        last = field
        val = val.strip()
        if field == "tit":
            tm = RX_TIT.match(val)
            if tm and (tm.group(2) == "" or re.fullmatch(r"[A-Z]{2}(/[A-Z]{2})?", tm.group(2).strip())):
                name, cc = tm.group(1), tm.group(2).strip()
                if name.endswith(f"({cc})") and cc:       # "X (BR/AL) (BR/AL)"
                    name = name[: -len(cc) - 2].rstrip()
                pa, _, uf = cc.partition("/")
                b["tit"].append({"n": clean(name), "pa": pa or None, "uf": uf if pa else None, "doc": None})
                if not cc:
                    malformed["tit_country"] += 1
            else:
                b["tit"].append({"n": clean(val), "pa": None, "uf": None, "doc": None})
                malformed["tit_country"] += 1
        elif field == "doc":
            if b["tit"] and b["tit"][-1]["doc"] is None:
                b["tit"][-1]["doc"] = clean(val)
            else:
                b["tit"].append({"n": None, "pa": None, "uf": None, "doc": clean(val)})
                malformed["doc_without_tit"] += 1
        elif field == "apres":
            am = RX_APRES.match(val)
            mk = b["mk"] or {"nm": None, "ap": None, "nat": None}
            if am:
                mk["ap"], mk["nat"] = clean(am.group(1)), clean(am.group(2))
            else:
                mk["ap"] = clean(val)
                malformed["apres"] += 1
            b["mk"] = mk
        elif field == "marca":
            mk = b["mk"] or {"nm": None, "ap": None, "nat": None}
            mk["nm"] = clean(val)
            b["mk"] = mk
        elif field == "cfe":
            cm = RX_CFE.match(val)
            if cm:
                b["vie_ed"] = cm.group(1)
                b["vie"] += parse_vie(cm.group(2), malformed)
            else:
                malformed["cfe"] += 1
                b["vie"].append(val)
        elif field == "ncl":
            nm_ = RX_NCL.match(val)
            if nm_:
                b["nice"].append({"c": nm_.group(2).zfill(2), "ed": nm_.group(1),
                                  "sp": clean(nm_.group(3)), "st": None})
            else:
                em = re.match(r"^\s*(\d+)\s*\)\s*(.*)$", val)
                b["nice"].append({"c": None, "ed": em.group(1) if em else None,
                                  "sp": clean(em.group(2) if em else val), "st": None})
                malformed["ncl"] += 1
        elif field == "clas":
            for tok in val.split(";"):
                tok = tok.strip()
                if not tok:
                    continue
                cm = re.fullmatch(r"(\d{1,2})(?:\.(\d{1,2}))?", tok)
                if not cm:
                    malformed["clas"] += 1
                    b["nac"].append({"c": tok, "sp": None, "sub": []})
                    continue
                c = cm.group(1).zfill(2)
                e = next((x for x in b["nac"] if x["c"] == c), None)
                if e is None:
                    e = {"c": c, "sp": None, "sub": []}
                    b["nac"].append(e)
                if cm.group(2):
                    e["sub"].append(cm.group(2).zfill(2))
        elif field == "esp":
            if b["nac"]:
                targets = [x for x in b["nac"] if x["sp"] is None] or b["nac"][-1:]
                if len(targets) > 1:
                    malformed["esp_multi_nac"] += 1
                for x in targets:
                    x["sp"] = clean(val)
            else:
                b["esp"] = clean(val)
        elif field == "prior":
            pm = RX_PRIOR.match(val)
            if pm:
                b["prio"].append({"d": iso(pm.group(2)), "n": clean(pm.group(1)), "pa": pm.group(3)})
            else:
                b["prio"].append({"d": None, "n": clean(val), "pa": None})
                malformed["prior"] += 1
        elif field == "apo":
            b["apo"] = clean(val)
        elif field == "proc":
            if b["proc"] is not None:
                malformed["proc_repeat"] += 1
                b["proc"] = f"{b['proc']} | {clean(val)}"
            else:
                b["proc"] = clean(val)
        elif field == "star":
            if b["star"]:
                malformed["star_repeat"] += 1
            b["star"].append(val.strip())
    if b:
        blocks.append(finish_block(b))
    return blocks, {"unparsed_lines": unparsed, "unparsed_examples": examples,
                    "malformed": dict(malformed), "cont_lines": dict(cont)}


REG_FIELDS = ("mk", "nice", "nac", "esp", "vie", "vie_ed", "tit", "proc", "prio", "apo")


def merge(blocks):
    recs, idx, conflicts = [], {}, Counter()
    for b in blocks:
        code = b["code"]
        dep = b["d"] if code is not None and int(code) < 500 else None
        dtv = b["d"] if code is not None and int(code) >= 500 else None
        r = idx.get(b["p"])
        if r is None:
            r = {"p": b["p"], "dep": dep, "dtv": dtv, "acts": [b["act"]]}
            for f in REG_FIELDS:
                r[f] = b[f]
            idx[b["p"]] = r
            recs.append(r)
            continue
        r["acts"].append(b["act"])
        for f, v in (("dep", dep), ("dtv", dtv)):
            if r[f] is None:
                r[f] = v
            elif v is not None and v != r[f]:
                conflicts[f] += 1
        for f in REG_FIELDS:
            v = b[f]
            if not v:
                continue
            if not r[f]:
                r[f] = v
            elif v != r[f]:
                conflicts[f] += 1
    out = []
    for r in recs:
        out.append({"p": r["p"], "dep": r["dep"], "acts": r["acts"], "mk": r["mk"],
                    "nice": r["nice"], "nac": r["nac"], "vie": r["vie"], "tit": r["tit"],
                    "proc": r["proc"], "sob": [], "madri": None, "prio": r["prio"], "apo": r["apo"],
                    "dtv": r["dtv"], "esp": r["esp"], "vie_ed": r["vie_ed"]})
    return out, dict(conflicts)


def decode(data):
    """Latin-1 decode, map known C1 bytes, strip 'endoffile' concatenation markers."""
    text = data.decode("latin-1")
    c1 = Counter(ch for ch in text if "\x80" <= ch <= "\x9f")
    if c1:
        text = text.translate({k: v for k, v in C1_MAP.items()})
    text, n_eof = RX_EOF.subn("", text)
    return text, {f"U+{ord(k):04X}": v for k, v in c1.items()}, n_eof


def date_check(text, n):
    agree = disagree = 0
    latest = None
    for m in RX_CITE.finditer(text):
        k = int(m.group(1))
        try:
            d = dt.date(int(m.group(4)), int(m.group(3)), int(m.group(2)))
        except ValueError:
            continue
        if abs(k - n) > 600:
            continue
        latest = max(latest or k, k)
        if d == issue_date(k):
            agree += 1
        else:
            disagree += 1
    return {"citations": agree + disagree, "agree": agree, "latest_cited_rpi": latest}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_zip(args):
    zpath, outdir, force = args
    n = int(re.search(r"RM(\d+)\.zip$", zpath).group(1))
    out = os.path.join(outdir, f"RM{n}.jsonl.gz")
    try:
        with zipfile.ZipFile(zpath) as z:
            members = [i for i in z.infolist() if not i.is_dir()]
            if len(members) != 1:
                return n, f"error: {len(members)} members", 0
            mi = members[0]
            if not mi.filename.lower().endswith(".txt"):
                return n, "not-txt", 0
            newest_input = max(os.path.getmtime(zpath), os.path.getmtime(os.path.abspath(__file__)))
            if not force and os.path.exists(out) and os.path.getmtime(out) >= newest_input:
                return n, "skip", 0
            if mi.file_size > MAX_MEMBER:
                return n, f"error: member too large ({mi.file_size})", 0
            with z.open(mi) as raw:
                data = raw.read(MAX_MEMBER + 1)
            if len(data) > MAX_MEMBER:
                return n, "error: member too large", 0
    except zipfile.BadZipFile as e:
        return n, f"error: bad zip ({e})", 0
    header = {"_issue": n, "date": issue_date(n).isoformat(), "date_src": "computed",
              "member": mi.filename, "format": "txt", "zip_sha256": sha256_file(zpath),
              "txt_sha256": hashlib.sha256(data).hexdigest()}
    mm = re.search(r"(\d+)\.txt$", mi.filename, re.I)
    if mm and int(mm.group(1)) != n:
        header["member_mismatch"] = mi.filename
    text, c1, n_eof = decode(data)
    del data
    blocks, st = parse_text(text)
    recs, conflicts = merge(blocks)
    header.update({"n_proc": len(recs), "n_blocks": len(blocks), **st,
                   "merge_conflicts": conflicts, "c1_chars": c1, "eof_markers": n_eof,
                   "date_check": date_check(text, n)})
    tmp = f"{out}.{os.getpid()}.tmp"
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as f:
        f.write(json.dumps(header, ensure_ascii=False) + "\n")
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
    os.replace(tmp, out)
    return n, "ok", len(recs)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("zipdir")
    ap.add_argument("outdir")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--min", type=int, default=0)
    ap.add_argument("--max", type=int, default=10**9)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    zips = []
    for fn in os.listdir(a.zipdir):
        m = re.fullmatch(r"RM(\d+)\.zip", fn)
        if m and a.min <= int(m.group(1)) <= a.max:
            zips.append(os.path.join(a.zipdir, fn))
    zips.sort(reverse=True)
    stats = Counter()
    with Pool(max(1, a.jobs)) as pool:
        for n, st, k in pool.imap_unordered(parse_zip, [(z, a.outdir, a.force) for z in zips]):
            stats[st.split(":")[0]] += 1
            if st not in ("ok", "skip", "not-txt"):
                print(f"RM{n}: {st}", file=sys.stderr)
    print(dict(stats))


if __name__ == "__main__":
    main()
