"""Snapshot the public pePI status of trademark processes (anonymous access, low rate).

Usage:
    python -I pepi_snapshot.py SAMPLE_CSV OUTDIR [--delay 2.5] [--detail-first K]

SAMPLE_CSV has a header with at least a column `p` (9-digit process number).
For each process this fetches the anonymous pePI search result
    https://busca.inpi.gov.br/pePI/servlet/MarcasServletController?Action=searchMarca&tipoPesquisa=BY_NUM_PROC&NumPedido=<p>
and, for the first K processes, the detail page linked from it. Raw HTML is kept gzipped as
evidence. One JSON line per process goes to OUTDIR/results.jsonl:
    {"p", "fetched_utc", "page_stamp", "situacao", "marca", "detail": {"updated_until",
     "rpi_list": [[rpi, date, despacho], ...]} or null, "error"}
"""
import argparse
import csv
import gzip
import html
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone

BASE = "https://busca.inpi.gov.br/pePI/"
UA = "Mozilla/5.0 (research-client)"


def opener():
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    op.addheaders = [("User-Agent", UA)]
    op.open(BASE + "servlet/LoginController?action=login", timeout=30).read()
    return op


def get(op, url, tries=4):
    last = None
    for i in range(tries):
        try:
            with op.open(url, timeout=40) as r:
                return r.read().decode("latin-1", "replace")
        except Exception as e:  # network errors: back off and retry
            last = e
            time.sleep(5 * (i + 1))
    raise last


def strip(s):
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def parse_search(h):
    out = {"page_stamp": None, "situacao": None, "marca": None, "cod": None, "found": None}
    m = re.search(r"\((\d{2}/\d{2}/\d{4}) às (\d{2}:\d{2}:\d{2})\)", h)
    if m:
        out["page_stamp"] = f"{m.group(1)} {m.group(2)}"
    m = re.search(r"Foram encontrados\s*(\d+)\s*processos", h)
    out["found"] = int(m.group(1)) if m else 0
    m = re.search(r"Action=detail&(?:amp;)?CodPedido=(\d+)", h)
    out["cod"] = m.group(1) if m else None
    # result row cells: number, priority date, mark, situation, holder, class
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S | re.I)
    for row in rows:
        if "CodPedido=" in row:
            cells = [strip(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
            cells = [c for c in cells if c]
            out["cells"] = cells
            if len(cells) >= 4:
                out["marca"] = cells[2] if len(cells) >= 5 else None
                for c in cells:
                    if re.search(r"Aguardando|Registro|Pedido|Arquivad|Indeferid|Deferid|Sobrest|Extint|Recurso|Exig", c, re.I):
                        out["situacao"] = c
                        break
            break
    return out


def parse_detail(h):
    t = strip(h)
    m = re.search(r"Dados atualizados até\s*(\d{2}/\d{2}/\d{4})\s*-\s*Nº da Revista:\s*(\d+)", t)
    rpis = re.findall(r"\b(2\d{3})\s+(\d{2}/\d{2}/\d{4})\s+([A-ZÁÉÍÓÚÂÊÔÃÕÇa-záéíóúâêôãõç][^0-9]{3,120}?)(?=\s+-|\s+Detalhes|\s+\d{4}\s+\d{2}/)", t)
    return {"updated_until": (m.group(1), m.group(2)) if m else None,
            "rpi_list": [[a, b, c.strip()] for a, b, c in rpis]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sample_csv")
    ap.add_argument("outdir")
    ap.add_argument("--delay", type=float, default=2.5)
    ap.add_argument("--detail-first", type=int, default=0)
    a = ap.parse_args()
    os.makedirs(os.path.join(a.outdir, "html"), exist_ok=True)
    with open(a.sample_csv, newline="") as f:
        procs = [r["p"] for r in csv.DictReader(f)]
    done = set()
    res_path = os.path.join(a.outdir, "results.jsonl")
    if os.path.exists(res_path):
        with open(res_path) as f:
            done = {json.loads(l)["p"] for l in f if l.strip()}
    op = opener()
    fails = 0
    with open(res_path, "a") as out:
        for i, p in enumerate(procs):
            if p in done:
                continue
            rec = {"p": p, "fetched_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "detail": None, "error": None}
            try:
                h = get(op, BASE + "servlet/MarcasServletController?Action=searchMarca"
                                   f"&tipoPesquisa=BY_NUM_PROC&NumPedido={p}")
                if "Foram encontrados" not in h and "LoginController" in h:
                    op = opener()
                    h = get(op, BASE + "servlet/MarcasServletController?Action=searchMarca"
                                       f"&tipoPesquisa=BY_NUM_PROC&NumPedido={p}")
                with gzip.open(os.path.join(a.outdir, "html", f"{p}_search.html.gz"), "wt") as g:
                    g.write(h)
                rec.update(parse_search(h))
                if i < a.detail_first and rec.get("cod"):
                    time.sleep(a.delay)
                    d = get(op, BASE + f"servlet/MarcasServletController?Action=detail&CodPedido={rec['cod']}")
                    with gzip.open(os.path.join(a.outdir, "html", f"{p}_detail.html.gz"), "wt") as g:
                        g.write(d)
                    rec["detail"] = parse_detail(d)
                fails = 0
            except Exception as e:
                rec["error"] = repr(e)[:300]
                fails += 1
                if fails >= 15:
                    out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    print("stopping: 15 consecutive failures", file=sys.stderr)
                    break
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()
            time.sleep(a.delay)
    print("done")


if __name__ == "__main__":
    main()
