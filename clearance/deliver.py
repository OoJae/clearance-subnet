"""Hand a customer the sealed forecasts of its own applications, each with its proof, and check such a file.

    python -m clearance.deliver make --table TABLE.jsonl.gz --hotkey SS58 --numbers FILE --out list.json
                                     [--data DIR] [--network test --netuid N]
    python -m clearance.deliver check list.json [--network test --netuid N]

`make` is for the miner whose table it is. TABLE is a stored weekly table (<data>/miner/<name>/tables/<week>.jsonl.gz),
FILE any text that holds the 9-digit application numbers. --data, a gazette archive, adds names, classes, INPI's status
and the decisions made since. With --netuid, the list carries the seal as the chain holds it, and a table that is not
the sealed one is refused.

`check` is for the customer: every row must lead to the seal in the file, and with --netuid that seal must be on chain
for that miner and week. So the forecasts are the ones that can be drawn for grading, not others made for the customer.
The lookup page of the project site opens the same file and does the first half in the browser.

The rows of waiting applications are private. Send a list only to the firm that looks after these applications: a table
of weak applications helps fraudsters, and a rival miner could copy the rows.

Exit status of `check`: 0 all good, 1 something is wrong, 2 the chain does not answer.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timezone

from .chain import LEGACY_SEALS, Chain, TableCommitment
from .miner.table import Table
from .protocol.leaf import Leaf
from .protocol.merkle import bind_root, verify_leaf

FORMAT = "clearance-list/1"
NUMBER = re.compile(r"(?<![\d.])(\d{3})\.?(\d{3})\.?(\d{3})(?![\d])")
COMPANY = re.compile(r"\b(ltda|me|epp|eireli|s a|sa|sociedade|unipessoal|limitada|slu|mei|cia|companhia)\b")


def numbers(text: str) -> list[int]:
    """The application numbers in a text, 9 digits each, with or without dots: ascending, each once."""
    return sorted({int("".join(g)) for g in NUMBER.findall(text)} - {0})


def owner_key(name) -> str:
    """An owner's name without accents, case and company form, to tell whether two marks have the same owner."""
    s = unicodedata.normalize("NFKD", re.sub(r"\[.*?\]", "", name) if isinstance(name, str) else "").encode("ascii", "ignore").decode().lower()
    return " ".join(COMPANY.sub(" ", " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())).split())


def describe(data: str, pids: set[int]) -> tuple[dict[str, dict], dict[str, str], dict[str, dict]]:
    """From a gazette archive: {number: {"name", "nice", "status"}}, {number: owner key} and {number: first decision}."""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    want = pc.is_in(pc.field("p"), pa.array([f"{p:09d}" for p in sorted(pids)], pa.string()))

    def read(name: str, columns: list[str]) -> list[dict]:
        path = os.path.join(data, "tables", name)
        return pq.read_table(path, columns=columns, filters=want).to_pylist() if os.path.exists(path) else []
    marks, owners, decided = {}, {}, {}
    for r in sorted(read("marks.parquet", ["p", "n", "name", "nice", "tit"]), key=lambda r: r["n"] or 0):
        m = marks.setdefault(r["p"], {"name": "", "nice": [], "status": ""})
        m["name"], m["nice"] = r["name"] or m["name"], list(r["nice"]) if r["nice"] else m["nice"]
        owners[r["p"]] = owner_key(r["tit"]) or owners.get(r["p"], "")
    for r in read("open_register.parquet", ["p", "name", "nice", "sit_desc"]):
        m = marks.setdefault(r["p"], {"name": "", "nice": [], "status": ""})
        m["name"], m["nice"], m["status"] = r["name"] or m["name"], list(r["nice"]) if r["nice"] else m["nice"], r["sit_desc"] or ""
    for r in read("items.parquet", ["p", "merit_n", "label_kind", "label"]):
        if r["merit_n"] is not None and r["merit_n"] == r["merit_n"] and r["label_kind"]:
            decided[r["p"]] = {"issue": int(r["merit_n"]), "kind": r["label_kind"], "cited": [x for x in r["label"] or [] if str(x).isdigit()]}
    return marks, owners, decided


def make_list(table: Table, hotkey: str, pids: list[int], seal: TableCommitment | None = None, sealed_at: int | None = None,
              data: str | None = None, network: str | None = None, netuid: int | None = None) -> dict:
    """The list for one customer. `seal` is the miner's commitment as the chain holds it, `sealed_at` the time of its block."""
    bound = seal.bound if seal else True
    root = bind_root(table.root, hotkey) if bound else table.root
    if seal and (seal.week, seal.root, seal.n) != (table.week, root, len(table.queue)):
        raise ValueError(f"this table is not the one that {hotkey} sealed for week {table.week}")
    found = [r for r in map(table.reveal, pids) if r]
    out = {"format": FORMAT, "network": network, "netuid": netuid, "hotkey": hotkey, "week": table.week, "n": len(table.queue), "root": root.hex(),
           "bound": bound, "block": seal.block if seal else None,
           "sealed_at": datetime.fromtimestamp(sealed_at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if sealed_at else None,
           "rows": [{k: r[k] for k in ("p", "i", "leaf", "path")} for r in found], "not_in_table": sorted({f"{p:09d}" for p in pids} - {r["p"] for r in found})}
    if data:
        listed = {r["p"]: [f"{x:09d}" for x in Leaf.from_bytes(bytes.fromhex(r["leaf"])).earlier] for r in found}
        marks, owners, decided = describe(data, {int(x) for p, xs in listed.items() for x in [p, *xs]})
        for r in out["rows"]:
            own = [x for x in listed[r["p"]] if owners.get(r["p"]) and owners.get(x) == owners[r["p"]]]
            r.update({**({"own": own} if own else {}), **({"decided": decided[r["p"]]} if r["p"] in decided and decided[r["p"]]["issue"] > table.week else {})})
        cited = {x for r in out["rows"] for x in r.get("decided", {}).get("cited", [])} - marks.keys()
        out["marks"] = dict(sorted({**marks, **(describe(data, set(map(int, cited)))[0] if cited else {})}.items()))
    return out


def check_list(d: dict, chain: Chain | None = None) -> list[dict]:
    """What a list proves: [{"check", "ok", ...}]. The file may come from anybody, so nothing in it is taken for granted."""
    try:
        hotkey, week, n, root, bound = d["hotkey"], d["week"], d["n"], bytes.fromhex(d["root"]), d["bound"]
        good = d["format"] == FORMAT and isinstance(hotkey, str) and type(week) is int and type(n) is int and len(root) == 32 and type(bound) is bool
        rows = [(r["p"], r["i"], bytes.fromhex(r["leaf"]), [bytes.fromhex(h) for h in r["path"]]) for r in d["rows"]] if good else []
        good = good and all(type(i) is int and all(len(h) == 32 for h in path) for _, i, _, path in rows) and len({r[0] for r in rows}) == len(rows)
    except (KeyError, TypeError, ValueError, AttributeError):
        good = False
    out = [{"check": "format", "ok": good}]
    if not good:
        return out
    # a bare root says nothing about whose it is, so only the two bare seals of the genesis week count (chain.LEGACY_SEALS)
    out.append({"check": "seal_belongs_to_miner", "ok": bound or LEGACY_SEALS.get((week, root)) == hotkey})
    bad = []
    for p, i, leaf, path in rows:
        try:
            ok = f"{Leaf.from_bytes(leaf).process:09d}" == p and verify_leaf(leaf, i, n, path, root, hotkey if bound else None)
        except ValueError:
            ok = False
        bad += [] if ok else [str(p)[:20]]
    out.append({"check": "proofs", "ok": not bad, "rows": len(rows), **({"wrong": bad[:20]} if bad else {})})
    if chain is not None:
        seal = chain.read_table_commitment(hotkey, week)
        if seal is None and type(d.get("block")) is int:                # the channel has moved on to a later week
            seal = chain.read_table_commitment(hotkey, week, d["block"])
        same = seal is not None and (seal.root, seal.n, seal.bound) == (root, n, bound)
        at = datetime.fromtimestamp(chain.block_timestamp(seal.block), timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if same else None
        out.append({"check": "sealed_on_chain", "ok": same, "week": week, **({"block": seal.block, "time": at} if same else {})})
    return out


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="do", required=True)
    mk, ck = sub.add_parser("make"), sub.add_parser("check")
    for k in ("table", "hotkey", "numbers", "out"):
        mk.add_argument(f"--{k}", required=True)
    mk.add_argument("--data", default=None, help="a gazette archive dir, for names, classes, status and later decisions")
    ck.add_argument("file")
    for p in (mk, ck):
        p.add_argument("--network", default="test")
        p.add_argument("--netuid", type=int, default=None)
    a = ap.parse_args()
    chain = Chain(a.network, a.netuid, dry_run=True) if a.netuid is not None else None
    if a.do == "check":
        try:
            d = json.load(open(a.file, encoding="utf-8"))
        except ValueError:
            d = {}
        try:
            res = check_list(d, chain)
        except Exception as e:          # the SDK's own errors: the chain did not answer
            print(json.dumps({"stopped": f"the chain does not answer: {type(e).__name__}: {e}"[:400]}))
            sys.exit(2)
        for r in res:
            print(json.dumps(r))
        sys.exit(0 if all(r["ok"] for r in res) else 1)
    table = Table.load(a.table)
    seal = chain.read_table_commitment(a.hotkey, table.week) if chain else None
    if chain and seal is None:
        sys.exit(f"the chain holds no seal of {a.hotkey} for week {table.week}")
    try:
        d = make_list(table, a.hotkey, numbers(open(a.numbers, encoding="utf-8").read()), seal, chain.block_timestamp(seal.block) if seal else None,
                      a.data, a.network if chain else None, a.netuid)
    except ValueError as e:
        sys.exit(str(e))
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
    print(json.dumps({"out": a.out, "week": d["week"], "rows": len(d["rows"]), "not_in_table": len(d["not_in_table"]), "sealed_in_block": d["block"]}))


if __name__ == "__main__":
    main()
