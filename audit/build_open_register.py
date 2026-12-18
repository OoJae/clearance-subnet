"""Build a register table from INPI's open trademark data bundle (dadosabertos.inpi.gov.br/index/marcas).

Usage:
    python -I build_open_register.py MARCAS_ZIP OUT_PARQUET

Reads MARCAS_DADOS_BIBLIOGRAFICOS.csv, MARCAS_CLASSIFICACOES_NICE.csv (class codes only; the
specification text is skipped) and MARCAS_CLASSIFICACOES_NACIONAIS.csv straight from the zip and
writes one row per process number:
    p, name (elemento_nominativo), dep, pub_date, grant_date, vig_date, ap, nat, sit_code, sit_desc,
    nice (list of 2-digit class codes), nac (list of national class codes)
The bundle is a snapshot (the dump date is in the file name). Visibility in time is decided by the
caller from pub_date / grant_date, never from the snapshot itself.
"""
import csv
import io
import sys
import zipfile
from collections import defaultdict

import pandas as pd

csv.field_size_limit(1 << 30)


def rows(z, name):
    with z.open(name) as f:
        t = io.TextIOWrapper(f, encoding="utf-8", errors="replace", newline="")
        rd = csv.reader(t)
        hdr = next(rd)
        for r in rd:
            if len(r) == len(hdr):
                yield dict(zip(hdr, r))


def main():
    zp, out = sys.argv[1], sys.argv[2]
    z = zipfile.ZipFile(zp)
    nice, nac = defaultdict(set), defaultdict(set)
    bad = 0
    for r in rows(z, "MARCAS_CLASSIFICACOES_NICE.csv"):
        c = r["classe_nice"].strip()
        if c.isdigit():
            nice[r["numero_inpi"]].add(f"{int(c):02d}")
        else:
            bad += 1
    for r in rows(z, "MARCAS_CLASSIFICACOES_NACIONAIS.csv"):
        c = r["classe"].strip()
        if c:
            nac[r["numero_inpi"]].add(c)
    recs = []
    for r in rows(z, "MARCAS_DADOS_BIBLIOGRAFICOS.csv"):
        p = r["numero_inpi"]
        recs.append({
            "p": p, "name": r["elemento_nominativo"].strip() or None,
            "dep": r["data_deposito"] or None, "pub_date": r["data_publicacao"] or None,
            "grant_date": r["data_concessao"] or None, "vig_date": r["data_vigencia"] or None,
            "ap": r["descricao_apresentacao"] or None, "nat": r["descricao_natureza"] or None,
            "sit_code": r["codigo_situacao"] or None, "sit_desc": r["descricao_situacao"] or None,
            "nice": sorted(nice.get(p, ())), "nac": sorted(nac.get(p, ())),
        })
    df = pd.DataFrame(recs).drop_duplicates("p")
    df.to_parquet(out, index=False)
    print(f"{len(df):,} processes; with name {df.name.notna().sum():,}; with Nice {(df.nice.map(len) > 0).sum():,}; "
          f"with national {(df.nac.map(len) > 0).sum():,}; unparseable Nice codes {bad}")


if __name__ == "__main__":
    main()
