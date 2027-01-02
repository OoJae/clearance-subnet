"""Build the lookup page: one application by its number, or the private list that a firm got from us.

    python page/lookup.py --out OUT --bundle BUNDLE_DIR --data ARCHIVE_DIR [--reveals MIRROR_DIR] [--hotkey SS58]
                          [--network test --netuid 756]

BUNDLE_DIR is a directory written by clearance.bundle --archive (the public verify/ or rehearsal-2919/), ARCHIVE_DIR a
full gazette archive (clearance.archive), which has the names. Writes OUT/lookup.html, OUT/pt/consulta.html and, for both:

  OUT/lookup/i/<xx>.bin       every application that was waiting in or after our first sealed week, 15 bytes each: number,
                              row in the newest sealed table, gazettes of publication, examiner's question and end, flags
  OUT/lookup/d/<N>/<xx>.json  the rows of --hotkey that were opened after gazette N, with proofs and the names of the marks

<xx> is the number modulo 256, so the server never learns which application a visitor asked for. An open row comes only
from the public reveals and must lead to the archived seal. The risk of a waiting application appears nowhere: its table
is not even read here. No applicant or agent is named. page/hide.json lists numbers whose names are left out on request.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, ".."), HERE]
from build import REPO, load, shell  # noqa: E402
from clearance.chain import Chain  # noqa: E402
from clearance.deliver import describe  # noqa: E402
from clearance.protocol.leaf import Leaf  # noqa: E402
from clearance.protocol.merkle import verify_leaf  # noqa: E402
from clearance.rpi.queue import QueueIndex, queue_hash  # noqa: E402
from proof import HASH  # noqa: E402

KIND = {"none": 1, "xix": 2, "sob": 3, "other_refusal": 4, "suspend_noblock": 5, "xix_pending_only": 6}
RECORD = np.dtype([("p", "<u4"), ("pos", "<u4"), ("pub", "<u2"), ("asked", "<u2"), ("end", "<u2"), ("flags", "u1")])
RECENT, NOWHERE = 8, 0xFFFFFFFF


def band(x: pd.Series) -> list[int]:
    return [int(round(v)) for v in x.quantile([.1, .9])] if len(x) else [0, 0]


def pace(q: pd.DataFrame, last: int) -> tuple[dict, dict]:
    """How long decided applications had waited, and what became of those whose applicant got a question (IPAS136)."""
    d = q[(q.merit_n > last - RECENT) & (q.merit_n <= last)]
    plain, opposed = d[d.opp_n.isna() & d.n136.isna()], d[d.opp_n.notna()]
    timing = {"issues": RECENT, "plain": band(plain.merit_n - plain.pub_n), "opposed": band(opposed.merit_n - opposed.pub_n)}
    a = q[(q.n136 > last - 160) & (q.n136 <= last - 60)]                  # old enough that nearly all have ended
    archived = a.arch_n.notna() & ~(a.merit_n <= a.arch_n)
    lasted = a[["merit_n", "arch_n"]].min(axis=1).fillna(1e6) - a.n136
    share = [float(archived[lasted > k].mean()) for k in range(41) if (lasted > k).sum() >= 200]
    return timing, {"archived": [round(x, 3) for x in share] or [0.0], "weeks": band(lasted[~archived & a.merit_n.notna()]), "of": len(a)}


def opened(bundle: str, reveals: str | None, r: dict, hotkey: str) -> dict[str, tuple]:
    """The rows that the miner opened after one issue: {number: (reveal, Leaf)}, each checked against its archived seal."""
    n, seals = int(r["issue"]), {int(w): c for w, c in r["commitments"].get(hotkey, {}).items()}
    copies = json.load(open(os.path.join(bundle, "bundle.json"), encoding="utf-8")).get("mirror_copies", {})
    places = [os.path.join(bundle, "kept", hotkey), *([os.path.join(reveals, hotkey)] if reveals else []),
              *(os.path.join(bundle, v + c[4][len(k):]) for c in seals.values() for k, v in copies.items() if c[4].startswith(k))]
    path = next((f for f in (os.path.join(x, "reveals", f"{n}.jsonl.gz") for x in places) if os.path.exists(f)), None)
    out = {}
    if path:
        with gzip.open(path, "rt") as f:
            for x in map(json.loads, f):
                x["p"] = f"{int(x['p']):09d}"         # text in a miner's file, a number in what the validator kept
                c = seals.get(x["w"])
                lf = Leaf.from_bytes(bytes.fromhex(x["leaf"]))
                if c is None or f"{lf.process:09d}" != x["p"] or not verify_leaf(bytes.fromhex(x["leaf"]), x["i"], int(c[2]), [bytes.fromhex(s) for s in x["path"]],
                                                                                 bytes.fromhex(c[1]), hotkey if c[6:] and c[6] else None):
                    raise SystemExit(f"{path}: the row of {x['p']} does not lead to an archived seal")
                out[x["p"]] = (x, lf)
    return out


def data(a: argparse.Namespace) -> dict:
    """Writes the data files. Returns what the page itself holds."""
    adir = os.path.join(a.bundle, "archive")
    recs = [json.load(open(os.path.join(adir, f), encoding="utf-8")) for f in sorted(os.listdir(adir)) if f.startswith("issue")]
    newest = recs[-1]
    hotkey, rehearsal, first = a.hotkey or newest["head"], bool(newest.get("deadline_shift_days")), int(newest["genesis_week"])
    tables = os.path.join(a.data, "tables")
    dates = pd.read_parquet(os.path.join(tables, "issues.parquet")).set_index("n").date.astype(str).str[:10]
    last, scored = int(dates.index.max()), int(newest["issue"])
    it = pd.read_parquet(os.path.join(tables, "items.parquet"), columns=["p", "pub_n", "merit_n", "arch_n", "madri", "ap", "opp_n", "n136", "label_kind", "label"])
    it = it[it.p.str.fullmatch(r"\d{9}") & it.madri.isna() & it.ap.isin(["Nominativa", "Mista"]) & it.pub_n.notna()].copy()
    it["pid"] = it.p.astype(np.int64)
    it = it.astype({c: "float64" for c in ("pub_n", "merit_n", "arch_n", "opp_n", "n136")})
    timing, question = pace(it, last)

    # the newest sealed table: from the chain, or in a rehearsal from the archive
    seals = {hotkey: {int(w): [c[1], int(c[2]), bool(c[6:] and c[6]), c[5]] for r in recs for w, c in r["commitments"].get(hotkey, {}).items()}}
    qi = QueueIndex(it)
    if a.netuid is not None:
        chain = Chain(a.network, a.netuid, dry_run=True)
        s = chain.read_table_commitment(hotkey, last)
        if s is not None and (s.n, s.queue_hash) == (len(qi.queue(last)), queue_hash(qi.queue(last))):
            seals[hotkey][last] = [s.root.hex(), s.n, s.bound, s.block]
    week = max(seals[hotkey])
    table = qi.queue(week)
    if len(table) != seals[hotkey][week][1]:
        raise SystemExit(f"the sealed table of week {week} has {seals[hotkey][week][1]} rows and this archive gives {len(table)}")

    w = it[it.pub_n.le(last) & ~(it[["merit_n", "arch_n"]].min(axis=1) <= first)].sort_values("pid")
    end = w[["merit_n", "arch_n"]].min(axis=1)
    closed = end.notna() & ~(w.merit_n <= end)
    kind = w.label_kind.map(KIND).fillna(0).astype(int).where(end.notna() & ~closed, 0)
    rows = {int(r["issue"]): opened(a.bundle, a.reveals, r, hotkey) for r in recs}
    rec = np.zeros(len(w), RECORD)
    rec["p"], rec["pub"], rec["asked"], rec["end"] = w.pid, w.pub_n, w.n136.fillna(0), end.fillna(0)
    at = np.searchsorted(table, w.pid.to_numpy())
    rec["pos"] = np.where((at < len(table)) & (table[np.minimum(at, len(table) - 1)] == w.pid.to_numpy()), at, NOWHERE)
    has = np.array([p in rows.get(int(e), ()) if e == e else False for p, e in zip(w.p, end)], bool)
    rec["flags"] = (w.opp_n <= last).to_numpy() * 1 + closed.to_numpy() * 2 + has * 4 + kind.to_numpy() * 16
    os.makedirs(os.path.join(a.out, "lookup", "i"), exist_ok=True)
    for x in range(256):
        rec[rec["p"] % 256 == x].tofile(os.path.join(a.out, "lookup", "i", f"{x:02x}.bin"))

    hide = set(load("hide.json", []))
    cited = {p: [c for c in (lab if lab is not None else []) if str(c).isdigit()] for p, lab, h in zip(w.p, w.label, has) if h}
    marks, _, _ = describe(a.data, {int(q) for r in rows.values() for p, (_, lf) in r.items() for q in [p, *lf.earlier, *cited.get(p, [])]})
    for n, r in rows.items():
        os.makedirs(os.path.join(a.out, "lookup", "d", str(n)), exist_ok=True)
        parts = [{"r": {}, "m": {}} for _ in range(256)]
        for p, (x, lf) in sorted(r.items()):
            if p not in cited:
                continue
            part = parts[int(p) % 256]
            part["r"][p] = [x["i"], x["w"], x["leaf"], base64.b64encode(bytes.fromhex("".join(x["path"]))).decode(), cited[p]]
            for q in [p, *(f"{e:09d}" for e in lf.earlier), *cited[p]]:
                m = marks.get(q, {"name": "", "nice": [], "status": ""})
                part["m"][q] = ["" if q in hide else m["name"], m["nice"], m["status"]]
        for x, part in enumerate(parts):
            with open(os.path.join(a.out, "lookup", "d", str(n), f"{x:02x}.json"), "w", encoding="utf-8") as f:
                json.dump(part, f, ensure_ascii=False, separators=(",", ":"))

    # a public random number draws the examples, among the newest rows with a forecast of their own
    rnd, new = newest["randomness"], rows[scored]
    order = sorted((p for p, (_, lf) in new.items() if lf.earlier and p in cited), key=lambda p: hashlib.sha256((rnd + p).encode()).hexdigest())
    of = dict(zip(w.p, kind))
    still = w.pid[end.isna()].to_numpy()
    examples = [*[p for p in order if of[p] in (2, 3)][:2], *[p for p in order if of[p] == 1][:1], f"{still[int(rnd[:16], 16) % len(still)]:09d}"]
    lo = int(w.pub_n.min())
    every = dates.reindex(range(lo, last + 1)).ffill()
    return {"rehearsal": rehearsal, "version": last, "first": first, "last": last, "scored": scored, "average": load("replay_numbers.json")["conflict_rate"], "seals": seals,
            "issues": {n: hotkey for n in rows}, "table": {"week": week, "n": len(table), "block": seals[hotkey][week][3]}, "timing": timing, "question": question,
            "examples": examples, "round": newest["drand_round"], "dates": {"from": lo, "all": every.tolist()}, "counts": {"waiting": len(still), "opened": int(has.sum())}}


CSS = """<style>
#ask{display:flex;flex-wrap:wrap;gap:10px;margin:22px 0 14px}#ask label{flex-basis:100%;color:var(--soft);font-size:15px;margin-bottom:-4px}
input[type=text]{font:inherit;font-size:22px;letter-spacing:.04em;width:min(290px,100%);padding:10px 14px;color:var(--ink);background:var(--card);border:1px solid var(--soft);border-radius:6px;font-variant-numeric:tabular-nums}
button,.file span{font:inherit;font-weight:650;font-size:16px;padding:10px 18px;border-radius:6px;border:1px solid var(--green);background:none;color:var(--green);cursor:pointer;margin:0 8px 8px 0;display:inline-block}#ask button{background:var(--green);color:var(--bg);margin:0}
.try button{font-size:15px;padding:4px 10px;margin:0 4px 6px 0;font-weight:500;border-color:var(--line)}:focus-visible,.file input:focus-visible+span{outline:3px solid var(--bar);outline-offset:2px}.file input{position:absolute;opacity:0;width:1px;height:1px}
#out{scroll-margin-top:12px}#out:not(:empty){border-top:1px solid var(--line);padding-top:34px;margin-top:30px}#out h3{margin-top:22px}#out ul:not(.marks){margin:0;padding-left:20px;max-width:66ch}#out li{margin:4px 0}
.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 18px}@media(max-width:720px){.pair{grid-template-columns:minmax(0,1fr)}}
.box{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:16px 20px;margin:16px 0}#out .box h3{margin:0 0 6px}.box p{margin:0 0 8px}.box p:last-child{margin-bottom:0}.box .big{font-size:27px;line-height:1.2;font-weight:700;letter-spacing:-.015em}
.yes{background:var(--livebg);border-color:transparent}.yes h3{color:var(--green)}.no{background:var(--amberbg);border-color:transparent}.no h3{color:var(--amber)}.box button{margin-top:6px}
.marks{list-style:none;margin:8px 0;padding:0;max-width:760px}.marks li{padding:9px 0;border-top:1px solid var(--line)}.marks li:first-child{border-top:0}.marks small{display:block;color:var(--soft);font-size:14px}.marks .hit>b{color:var(--green)}.marks .hit>b::after{content:"\\2002\\2713"}
td .marks{margin:0}td .marks li{padding:0 0 8px;border:0;margin:0}td .marks li:last-child{padding:0}details summary{cursor:pointer;color:var(--green);font-weight:650;margin:14px 0 4px}td details summary{margin:2px 0;font-weight:500;font-size:15px}
@media(max-width:640px){#out thead{display:none}#out tr{display:grid;grid-template-columns:58px minmax(0,1fr);border-top:1px solid var(--line);padding:12px 0}#out td{border:0;padding:0 0 6px}#out td:nth-child(n+3){grid-column:2}}
@media print{header,footer,.hero>:not(#out),.noprint,section:not(.hero){display:none!important}#out,.hero{padding:0!important;border:0!important;margin:0!important}tr{break-inside:avoid}body{background:#fff;color:#000}}
</style>"""


def page(M: dict, lang: str) -> str:
    en = lang == "en"
    t = lambda a, b: a if en else b      # noqa: E731
    tag = (f'<span class="tag replay">{t("Rehearsal on a private chain, public files", "Ensaio em uma rede privada, com arquivos públicos")}</span>' if M["rehearsal"] else
           f'<span class="tag live">{t("Live on Bittensor testnet, NetUID 756", "Ao vivo na rede de testes Bittensor, NetUID 756")}</span>')
    buttons = "".join(f'<button type="button" data-try="{p}">{p}</button>' for p in M["examples"])
    note = t("We moved the calendar for this rehearsal, so it shows how the seal works and says nothing about accuracy.",
             "Neste ensaio, deslocamos o calendário. Ele mostra como o registro funciona e não diz nada sobre o acerto.") if M["rehearsal"] else ""
    body = f"""{CSS}<section class="hero">{tag}<h1>{t("Look up an application", "Consulte um pedido de marca")}</h1>
<p class="lede">{t("Type the number of a Brazilian trademark application. If INPI has decided it, you see the forecast we had sealed before the decision. If it is still waiting, you see when a decision is likely.",
                   "Digite o número do pedido no INPI. Se já houve decisão, você vê a estimativa que tínhamos registrado antes dela. Se o pedido ainda aguarda, você vê quando a decisão deve sair.")}</p>
{f"<p>{note}</p>" if note else ""}<noscript><p>{t("This page needs JavaScript.", "Esta página precisa de JavaScript.")}</p></noscript>
<div id="app" hidden><form id="ask" autocomplete="off"><label for="number">{t("Application number, 9 digits", "Número do pedido, com 9 dígitos")}</label><input type="text" id="number" inputmode="numeric" maxlength="13"><button>{t("Look up", "Consultar")}</button></form>
<p class="try soft">{t("Or try one of these, drawn by a public random number:", "Ou veja um destes, sorteados por um número aleatório público:")} {buttons}</p></div>
<div id="out" role="status"></div></section>
<section><h2>{t("Did you get a list from us?", "Recebeu uma lista nossa?")}</h2>
<p>{t("A firm can get the forecasts for its own applications as a file. Open it here: your browser checks every row against the seal and shows the list by risk. The file does not leave your computer.",
      "Um escritório pode receber as estimativas dos seus próprios pedidos em um arquivo. Abra-o aqui: seu navegador confere cada linha com o registro e mostra a lista por risco. O arquivo não sai do seu computador.")}</p>
<label class="file"><input type="file" id="file" accept=".json,application/json"><span>{t("Open a list", "Abrir uma lista")}</span></label></section>
<section><h2>{t("What this page does not tell you", "O que esta página não mostra")}</h2><div class="doubts">
<div><h3>{t("The risk of a waiting application", "O risco de um pedido em andamento")}</h3><p>{t("A public list of weak applications would help fraudsters, who already write to applicants in Brazil.", "Uma lista pública de pedidos frágeis ajudaria golpistas, que já escrevem a titulares no Brasil.")}</p></div>
<div><h3>{t("Who applied", "Quem é o titular")}</h3><p>{t("We show no applicant and no agent. INPI’s own search has them.", "Não mostramos titulares nem procuradores. A busca do próprio INPI mostra.")}</p></div>
<div><h3>{t("Which number you typed", "Qual número você digitou")}</h3><p>{t("The page downloads one of 256 parts of the data and searches in your browser. We never learn the number.", "A página baixa uma de 256 partes dos dados e procura no seu navegador. Nós não ficamos sabendo o número.")}</p></div>
<div><h3>{t("Legal advice", "Um parecer jurídico")}</h3><p>{t("The forecasts are statistics. The gazette and INPI’s own system are what counts.", "As estimativas são estatísticas. O que vale é a RPI e o sistema do INPI.")}</p></div></div></section>
<script type="application/json" id="meta">{json.dumps(M, ensure_ascii=False, separators=(",", ":")).replace("<", chr(92) + "u003c")}</script>
<script>(function(){{var K=[],H0=[];{HASH}
{open(os.path.join(HERE, "lookup.js"), encoding="utf-8").read()}}})();</script>"""
    foot = t(f"""<p>Built from public data of Brazil’s INPI, with no link to INPI. We never contact trademark owners and never charge them.</p>
<p>Is something here wrong, or about you? <a href="{REPO}/issues">Open an issue</a>: we correct it, and we remove a name within seven days if you ask.</p>""",
             f"""<p>Feito com dados públicos do INPI e sem vínculo com o INPI. Nunca cobramos nem procuramos titulares de marcas.</p>
<p>Encontrou um erro, ou algo sobre você? <a href="{REPO}/issues">Avise-nos</a>: nós corrigimos, e retiramos um nome em até sete dias se você pedir.</p>""")
    nav = [("Home", "index.html"), ("Try the proof", "check.html"), ("Code", REPO), ("Português", "pt/consulta.html")] if en else [("Início", "./"), ("Código", REPO), ("English", "../lookup.html")]
    out = shell("en" if en else "pt-BR", t("Clearance: look up a trademark application", "Clearance: consulte um pedido de marca"),
                t("What we had sealed about a Brazilian trademark application before INPI decided it, with the proof.", "O que tínhamos registrado sobre um pedido de marca antes da decisão do INPI, com a prova."), nav, body, foot)
    return out.replace('<link rel="icon"', '<meta name="robots" content="noindex"><link rel="icon"', 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--reveals", default=None, help="a copy of the public reveals repository, for a miner whose files the bundle does not keep")
    ap.add_argument("--hotkey", default=None, help="whose forecasts to show (default: the leader's)")
    ap.add_argument("--network", default="test")
    ap.add_argument("--netuid", type=int, default=None, help="read the seal of the newest table from the chain")
    a = ap.parse_args()
    M = data(a)
    os.makedirs(os.path.join(a.out, "pt"), exist_ok=True)
    for name, lang in (("lookup.html", "en"), (os.path.join("pt", "consulta.html"), "pt")):
        with open(os.path.join(a.out, name), "w", encoding="utf-8") as f:
            f.write(page(M, lang))
    print(json.dumps({"last": M["last"], "scored": M["scored"], "table_week": M["table"]["week"], **M["counts"], "examples": M["examples"], "timing": M["timing"], "question": M["question"]["weeks"]}))


if __name__ == "__main__":
    main()
