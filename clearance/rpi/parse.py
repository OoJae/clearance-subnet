"""Parse INPI RPI trademark issues (RM{n}.zip, XML era) into compact JSONL.gz files.

Usage:
    python -I rpi_parse.py ZIPDIR OUTDIR [--jobs 8] [--force] [--min N] [--max N]

For every RM{n}.zip in ZIPDIR this writes OUTDIR/RM{n}.jsonl.gz. The first line is an
issue header:
    {"_issue": n, "date": "YYYY-MM-DD", "member": "...", "format": "xml"|"txt",
     "zip_sha256": "...", "xml_sha256": "...", "n_proc": int, "unknown_tags": {...}}
Text-era issues (member *.txt) get a header with format "txt" and no records; a
separate parser handles them.

Every following line is one <processo> element:
    p      process number (9 digits, string)
    dep    filing date (data-deposito) as ISO date, or null
    acts   [{"c": code, "nm": despacho name, "t": texto-complementar or null,
             "pr": {"n": protocol number, "d": ISO date, "s": service code} or null}]
    mk     {"nm": mark name or null, "ap": apresentacao, "nat": natureza} or null
    nice   [{"c": Nice class, "sp": especificacao, "st": status or null}]
    nac    [{"c": national class, "sp": especificacao, "sub": [subclass codes]}]
    vie    [Vienna codes]
    tit    [{"n": holder name, "pa": country, "uf": state}]
    proc   procurador (agent) text or null
    sob    [{"p": blocking process, "m": its mark name}]
    madri  international registration number or null
    prio   [{"d": ISO date, "n": number, "pa": country}]
    apo    apostila text or null
Nothing is interpreted here; labels and citations are derived in rpi_labels.py.
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from multiprocessing import Pool

try:  # lxml is about 3x faster on 50 MB issues; output is identical (checked on RM2900)
    from lxml import etree as _LXML
except ImportError:
    _LXML = None

KNOWN = {
    "despachos", "titulares", "lista-classe-nice", "classe-nice", "classe-nacional",
    "procurador", "marca", "classes-vienna", "dados-de-madri", "prioridade-unionista",
    "sobrestadores", "apostila",
}


def iso(d):
    if not d:
        return None
    m = re.fullmatch(r"\s*(\d{2})/(\d{2})/(\d{4})\s*", d)
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else d.strip()


def txt(e):
    if e is None or e.text is None:
        return None
    s = e.text.strip()
    return s or None


def parse_processo(p, unknown):
    r = {"p": p.get("numero"), "dep": iso(p.get("data-deposito"))}
    acts = []
    for d in p.iter("despacho"):
        a = {"c": d.get("codigo"), "nm": d.get("nome"), "t": txt(d.find("texto-complementar")), "pr": None}
        pr = d.find("protocolo")
        if pr is not None:
            a["pr"] = {"n": pr.get("numero"), "d": iso(pr.get("data")), "s": pr.get("codigoServico")}
        acts.append(a)
    r["acts"] = acts
    m = p.find("marca")
    r["mk"] = None if m is None else {"nm": txt(m.find("nome")), "ap": m.get("apresentacao"), "nat": m.get("natureza")}
    nice = []
    for c in p.iter("classe-nice"):
        nice.append({"c": c.get("codigo"), "sp": txt(c.find("especificacao")), "st": txt(c.find("status"))})
    r["nice"] = nice
    nac = []
    for c in p.iter("classe-nacional"):
        nac.append({"c": c.get("codigo"), "sp": txt(c.find("especificacao")),
                    "sub": [s.get("codigo") for s in c.iter("sub-classe-nacional")]})
    r["nac"] = nac
    r["vie"] = [v.get("codigo") for v in p.iter("classe-vienna")]
    r["tit"] = [{"n": t.get("nome-razao-social"), "pa": t.get("pais"), "uf": t.get("uf")}
                for t in p.findall("titulares/titular")]
    r["proc"] = txt(p.find("procurador"))
    r["sob"] = [{"p": s.get("processo"), "m": s.get("marca")} for s in p.iter("sobrestador")]
    md = p.find("dados-de-madri")
    r["madri"] = None if md is None else (md.get("numero-inscricao-internacional") or "")
    r["prio"] = [{"d": iso(x.get("data")), "n": x.get("numero"), "pa": x.get("pais")} for x in p.iter("prioridade")]
    r["apo"] = txt(p.find("apostila"))
    for ch in p:
        if isinstance(ch.tag, str) and ch.tag not in KNOWN:
            unknown[ch.tag] += 1
    return r


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def parse_zip(args):
    zpath, outdir, force = args
    n = int(re.search(r"RM(\d+)\.zip$", zpath).group(1))
    out = os.path.join(outdir, f"RM{n}.jsonl.gz")
    if not force and os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(zpath):
        return n, "skip", 0
    zsha = sha256_file(zpath)
    with zipfile.ZipFile(zpath) as z:
        members = [i for i in z.infolist() if not i.is_dir()]
        if len(members) != 1:
            return n, f"error: {len(members)} members", 0
        mi = members[0]
        header = {"_issue": n, "member": mi.filename, "zip_sha256": zsha, "date": None,
                  "format": "txt" if mi.filename.lower().endswith(".txt") else "xml"}
        tmp = out + ".tmp"
        if header["format"] == "txt":
            header.update({"xml_sha256": None, "n_proc": 0, "unknown_tags": {}})
            with gzip.open(tmp, "wt", encoding="utf-8") as f:
                f.write(json.dumps(header, ensure_ascii=False) + "\n")
            os.replace(tmp, out)
            return n, "txt", 0
        h = hashlib.sha256()
        with z.open(mi) as raw:
            data = raw.read()
        h.update(data)
        header["xml_sha256"] = h.hexdigest()
    if _LXML is not None:
        root = _LXML.fromstring(data, _LXML.XMLParser(resolve_entities=False, no_network=True, huge_tree=True))
    else:
        root = ET.fromstring(data)
    del data
    header["date"] = iso(root.get("data"))
    if root.get("numero") and int(root.get("numero")) != n:
        header["numero_mismatch"] = root.get("numero")
    unknown = Counter()
    recs = []
    for p in root:
        if not isinstance(p.tag, str):  # comments / processing instructions (lxml)
            continue
        if p.tag != "processo":
            unknown["<root>/" + p.tag] += 1
            continue
        recs.append(parse_processo(p, unknown))
    header["n_proc"] = len(recs)
    header["unknown_tags"] = dict(unknown)
    body = "\n".join([json.dumps(header, ensure_ascii=False)] +
                     [json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in recs]) + "\n"
    with gzip.open(tmp, "wb", compresslevel=1) as f:
        f.write(body.encode("utf-8"))
    os.replace(tmp, out)
    return n, "ok", len(recs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("zipdir")
    ap.add_argument("outdir")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--min", type=int, default=0)
    ap.add_argument("--max", type=int, default=10**9)
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    zips = []
    for fn in os.listdir(a.zipdir):
        m = re.fullmatch(r"RM(\d+)\.zip", fn)
        if m and a.min <= int(m.group(1)) <= a.max:
            zips.append(os.path.join(a.zipdir, fn))
    zips.sort(reverse=True)
    stats = Counter()
    with Pool(a.jobs) as pool:
        for n, st, k in pool.imap_unordered(parse_zip, [(z, a.outdir, a.force) for z in zips]):
            stats[st.split(":")[0]] += 1
            if st not in ("ok", "skip", "txt"):
                print(f"RM{n}: {st}", file=sys.stderr)
    print(dict(stats))


if __name__ == "__main__":
    main()
