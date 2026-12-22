"""Build the exam items (one per published national application) from events/marks tables.

Usage:
    python -I build_items.py TABLES_DIR

Reads TABLES_DIR/{events,marks,issues}.parquet, writes TABLES_DIR/items.parquet with:
    p, pub_n, pub_code, dep, name, ap, nat, nice, spec, tit, tit_pa, proc_pub, madri
    merit_n, kind ('approve'|'refuse'|'suspend'|None), xix, method, cited, pending, art125,
    grounds, sob, proc_dec, tit_dec
    opp_n (first IPAS423 issue), annul_n (first IPAS402/403 issue), arch_n (first non-merit
    terminal act issue), n136 (first IPAS136 issue before the merit act)
    label_kind: 'none' (approval), 'xix' (refusal with >=1 XIX citation), 'sob' (suspension
        with structured blockers), 'xix_pending_only', 'other_refusal', 'suspend_noblock', None
    label: list of processes, ['NONE'] for approvals
    label_ext: label plus anterioridades (pending) and Art. 125 marks, for refusals
    eligible: word or mixed national mark, published by IPAS009, decided, label usable,
        no opposition notice in or before the decision issue
Item ordering is deterministic (sorted by p).

Memory: loading both tables whole into pandas took over 25 GB on the full archive. Rows that cannot matter
are dropped while streaming, and the items are built and written in slices of the process-number range.
"""
import os
import sys
from collections import Counter

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .labels import APPROVE, MERIT, REFUSE, SUSPEND, OPPOSITION, ANNUL  # noqa: E402

# Acts that end an application's wait for first merit examination without a merit decision.
# Provisional list from the code names in the RPI; checked against INPI's table in the report.
NONMERIT_TERMINAL = {
    "IPAS139", "IPAS106", "IPAS289", "IPAS291",   # arquivamento definitivo
    "IPAS047", "IPAS112", "IPAS033",               # pedido inexistente
    "IPAS404",                                     # arquivamento de ofício
}
WITHDRAWAL_SVC = {"3831"}  # IPAS270 'Deferimento da petição' on fee code 3831 = total withdrawal (desistência)


EV_COLS = ["p", "n", "c", "proc", "tit", "xix", "method", "cited", "pending", "grounds", "art125", "sob", "sob_pet"]
MK_COLS = ["p", "n", "name", "ap", "nat", "dep", "nice", "nac", "spec", "tit", "tit_pa", "proc", "madri"]
SLICE_ITEMS = 160_000

_S, _I, _L, _B = pa.large_string(), pa.int32(), pa.list_(pa.string()), pa.bool_()
ITEM_SCHEMA = pa.schema([
    ("p", _S), ("pub_n", _I), ("pub_code", _S), ("name", _S), ("ap", _S), ("nat", _S), ("dep", _S),
    ("nice", _L), ("nac", _L), ("spec", _S), ("tit", _S), ("tit_pa", _S), ("proc_pub", _S), ("madri", _S),
    ("merit_n", _I), ("kind", _S), ("xix", _B), ("method", _S), ("cited", _L), ("pending", _L), ("art125", _L),
    ("grounds", _L), ("sob", _L), ("sob_pet", _L), ("proc_dec", _S), ("tit_dec", _S),
    ("opp_n", _I), ("annul_n", _I), ("arch_n", _I), ("n136", _I),
    ("label_kind", pa.string()), ("label", _L), ("label_ext", _L), ("opposed_before", _B), ("eligible", _B),
])


def _stream(path, columns, keep):
    """Rows of a parquet file passing keep(table) -> mask, one row group at a time, in file order."""
    pf = pq.ParquetFile(path)
    parts = []
    for g in range(pf.num_row_groups):
        t = pf.read_row_group(g, columns=columns)
        parts.append(t.filter(keep(t)))
    return pa.concat_tables(parts)


def _label(kind, xix, cited, pending, art125, sob, sob_pet):
    def lst(v):
        return list(v) if v is not None else []
    if kind == "approve":
        return "none", ["NONE"], ["NONE"]
    if kind == "refuse":
        cited = lst(cited)
        ext = cited + [x for x in lst(pending) + lst(art125) if x not in cited]
        if xix and cited:
            return "xix", cited, ext
        if xix and ext:
            return "xix_pending_only", [], ext
        return "other_refusal", [], ext
    if kind == "suspend":
        s = lst(sob)
        s += [x for x in lst(sob_pet) if x not in s]
        return ("sob", s, s) if s else ("suspend_noblock", [], [])
    return None, [], []


def build_slice(ev: pd.DataFrame, mk: pd.DataFrame) -> pd.DataFrame:
    """Items for one range of process numbers, from that range's relevant events and publication records
    (both in table order)."""
    ev = ev.sort_values("n", kind="stable")
    items = ev[ev.c == "IPAS009"].groupby("p", sort=False).n.min().rename("pub_n").reset_index()
    items["pub_code"] = "IPAS009"
    m_pub = mk.merge(items[["p", "pub_n"]], left_on=["p", "n"], right_on=["p", "pub_n"], how="inner").drop_duplicates("p")
    items = items.merge(m_pub[["p", "name", "ap", "nat", "dep", "nice", "nac", "spec", "tit", "tit_pa", "proc", "madri"]]
                        .rename(columns={"proc": "proc_pub"}), on="p", how="left")

    after = ev.merge(items[["p", "pub_n"]], on="p", how="inner")
    after = after[after.n > after.pub_n]
    merit = after[after.c.isin(MERIT)].groupby("p", sort=False).head(1)
    merit = merit.assign(kind=np.select([merit.c.isin(APPROVE), merit.c.isin(REFUSE), merit.c.isin(SUSPEND)],
                                        ["approve", "refuse", "suspend"], None))
    merit = merit[["p", "n", "kind", "xix", "method", "cited", "pending", "art125", "grounds", "sob", "sob_pet", "proc", "tit"]] \
        .rename(columns={"n": "merit_n", "proc": "proc_dec", "tit": "tit_dec"})
    items = items.merge(merit, on="p", how="left")

    # IPAS270 rows are total withdrawals only: main() already dropped every other fee code
    for codes, name in [(OPPOSITION, "opp_n"), (ANNUL, "annul_n"), (NONMERIT_TERMINAL | {"IPAS270"}, "arch_n"),
                        ({"IPAS136"}, "n136")]:
        first = after[after.c.isin(codes)].groupby("p", sort=False).n.min().rename(name)
        items = items.merge(first.reset_index(), on="p", how="left")

    lab = [_label(*r) for r in zip(items.kind, items.xix, items.cited, items.pending, items.art125, items.sob, items.sob_pet)]
    items["label_kind"] = pd.Series([x[0] for x in lab], index=items.index, dtype=object)
    items["label"] = pd.Series([x[1] for x in lab], index=items.index, dtype=object)
    items["label_ext"] = pd.Series([x[2] for x in lab], index=items.index, dtype=object)
    opposed = items.opp_n.notna() & (items.opp_n <= items.merit_n.fillna(10**6))
    items["opposed_before"] = opposed
    items["eligible"] = (items.ap.isin(["Nominativa", "Mista"]) & items.madri.isna()
                         & items.label_kind.isin(["none", "xix", "sob"]) & ~opposed)
    for c in ["merit_n", "opp_n", "annul_n", "arch_n", "n136"]:
        items[c] = items[c].astype("Int32")
    return items.sort_values("p").reset_index(drop=True)


def main():
    T = sys.argv[1]
    codes = pa.array(sorted({"IPAS009", "IPAS136"} | MERIT | OPPOSITION | ANNUL | NONMERIT_TERMINAL))
    svc = pa.array(sorted(WITHDRAWAL_SVC))
    ev = _stream(os.path.join(T, "events.parquet"), EV_COLS + ["svc"],
                 lambda t: pc.or_(pc.is_in(t["c"], codes),
                                  pc.and_(pc.equal(t["c"], "IPAS270"), pc.is_in(t["svc"], svc)))).drop_columns(["svc"])
    mk = _stream(os.path.join(T, "marks.parquet"), MK_COLS + ["src"],
                 lambda t: pc.match_substring(t["src"], "IPAS009")).drop_columns(["src"])
    ps = np.sort(pc.unique(ev.filter(pc.equal(ev["c"], "IPAS009"))["p"]).to_numpy(zero_copy_only=False).astype(str))
    starts = ps[::SLICE_ITEMS].tolist()

    def part(t, lo, hi):
        m = pc.greater_equal(t["p"], lo)
        return t.filter(m if hi is None else pc.and_(m, pc.less(t["p"], hi))).to_pandas()
    # temp file + rename: a live archive may hard-link items.parquet to another archive
    tmp = os.path.join(T, "items.parquet.tmp")
    kinds, eligible, total = Counter(), 0, 0
    schema = pa.Table.from_pandas(ITEM_SCHEMA.empty_table().to_pandas(), schema=ITEM_SCHEMA, preserve_index=False).schema
    with pq.ParquetWriter(tmp, schema) as out:
        for lo, hi in zip(starts, starts[1:] + [None]):
            it = build_slice(part(ev, lo, hi), part(mk, lo, hi))
            out.write_table(pa.Table.from_pandas(it, schema=ITEM_SCHEMA, preserve_index=False).cast(schema))
            kinds.update(it.label_kind.fillna("undecided").tolist())
            eligible += int(it.eligible.sum())
            total += len(it)
    if total != len(ps):
        raise SystemExit(f"items: built {total}, expected {len(ps)}")
    os.replace(tmp, os.path.join(T, "items.parquet"))
    for k, v in kinds.most_common():
        print(f"{k:20s}{v}")
    print("eligible decided:", eligible, "of", total, "published")


if __name__ == "__main__":
    main()
