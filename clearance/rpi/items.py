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
"""
import os
import sys

import numpy as np
import pandas as pd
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


def main():
    T = sys.argv[1]
    ev = pq.read_table(os.path.join(T, "events.parquet"),
                       columns=["p", "n", "c", "proc", "tit", "tit_pa", "xix", "method", "cited",
                                "pending", "grounds", "art125", "sob", "sob_pet", "svc"]).to_pandas()
    ev["ord"] = np.arange(len(ev))
    ev = ev.sort_values(["n", "ord"], kind="stable")
    mk = pq.read_table(os.path.join(T, "marks.parquet"),
                       columns=["p", "n", "src", "name", "ap", "nat", "dep", "nice", "nac", "spec",
                                "tit", "tit_pa", "proc", "madri"]).to_pandas()

    pub = ev[ev.c == "IPAS009"].groupby("p", sort=False).n.min().rename("pub_n")
    items = pub.reset_index()
    items["pub_code"] = "IPAS009"
    m_pub = mk.merge(items[["p", "pub_n"]], left_on=["p", "n"], right_on=["p", "pub_n"], how="inner")
    m_pub = m_pub[m_pub.src.str.contains("IPAS009", regex=False)].drop_duplicates("p")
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

    def first(codes, name):
        sel = after.c.isin(codes)
        if codes is NONMERIT_TERMINAL:
            sel = sel | ((after.c == "IPAS270") & after.svc.isin(WITHDRAWAL_SVC))
        s = after[sel].groupby("p", sort=False).n.min().rename(name)
        return s
    for codes, name in [(OPPOSITION, "opp_n"), (ANNUL, "annul_n"), (NONMERIT_TERMINAL, "arch_n"), ({"IPAS136"}, "n136")]:
        items = items.merge(first(codes, name).reset_index(), on="p", how="left")

    def lab(r):
        k = r.kind
        if k == "approve":
            return "none", ["NONE"], ["NONE"]
        if k == "refuse":
            cited = list(r.cited) if r.cited is not None else []
            ext = cited + [x for x in list(r.pending if r.pending is not None else []) + list(r.art125 if r.art125 is not None else []) if x not in cited]
            if r.xix and cited:
                return "xix", cited, ext
            if r.xix and ext:
                return "xix_pending_only", [], ext
            return "other_refusal", [], ext
        if k == "suspend":
            sob = list(r.sob) if r.sob is not None else []
            sob += [x for x in (list(r.sob_pet) if r.sob_pet is not None else []) if x not in sob]
            return ("sob", sob, sob) if sob else ("suspend_noblock", [], [])
        return None, [], []
    out = items.apply(lab, axis=1, result_type="expand")
    items["label_kind"], items["label"], items["label_ext"] = out[0], out[1], out[2]
    opposed = items.opp_n.notna() & (items.opp_n <= items.merit_n.fillna(10**6))
    items["opposed_before"] = opposed
    items["eligible"] = (items.ap.isin(["Nominativa", "Mista"]) & items.madri.isna()
                         & items.label_kind.isin(["none", "xix", "sob"]) & ~opposed)
    items = items.sort_values("p").reset_index(drop=True)
    for c in ["merit_n", "opp_n", "annul_n", "arch_n", "n136"]:
        items[c] = items[c].astype("Int32")
    # temp file + rename: a live archive may hard-link items.parquet to another archive
    items.to_parquet(os.path.join(T, "items.parquet.tmp"), index=False)
    os.replace(os.path.join(T, "items.parquet.tmp"), os.path.join(T, "items.parquet"))
    print(items.label_kind.value_counts(dropna=False).to_string())
    print("eligible decided:", int(items.eligible.sum()), "of", len(items), "published")


if __name__ == "__main__":
    main()
