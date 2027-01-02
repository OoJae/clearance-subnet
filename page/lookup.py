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
from build import LINKS, LINKS_PT, REPO, load, nav_en, shell  # noqa: E402
from clearance.chain import Chain  # noqa: E402
from clearance.deliver import describe  # noqa: E402
from clearance.protocol.leaf import Leaf  # noqa: E402
from clearance.protocol.merkle import verify_leaf  # noqa: E402
from clearance.rpi.queue import QueueIndex, queue_hash  # noqa: E402
from clearance.theme import lines  # noqa: E402
from clearance.weave import UNDYED_GROUND  # noqa: E402
from proof import HASH  # noqa: E402
from pt import SHARED, nav as nav_pt  # noqa: E402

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
    rehearsal, first = bool(newest.get("deadline_shift_days")), int(newest["genesis_week"])
    # the page says "we", so on chain it shows our own model, whoever leads
    hotkey = a.hotkey or (newest["head"] if rehearsal else next(k for k, m in load("miners.json").items() if m["kind"] == "r1"))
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


CSS = SHARED + """
.hero .top{min-height:min(100svh,860px);--d:clamp(3rem,7.2vw,8rem)}.hero h1{max-width:none;margin-bottom:.36em}.hero .top>.in{min-width:0}.hero .top .tag{margin:0 0 16px}
.try{margin:16px 0 0;max-width:none}.try span{margin-right:12px}.try button{font:500 1.02rem/1 var(--data);color:var(--paper);background:var(--deep);border:0;padding:0 12px;margin:0 6px 6px 0;min-height:44px;cursor:pointer}.try button:hover,.try button[aria-current]{background:var(--paper);color:var(--iron)}
.under{margin-top:clamp(18px,2.4vw,38px)}.under p{max-width:36em;margin:0 0 .6em}.under p:last-child{margin:0}
.asked .top{min-height:0;padding:calc(var(--rail) + 20px) 0 24px;--d:clamp(3rem,5.8vw,6.4rem)}.asked h1{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}.asked .under,.asked .try span{display:none}.heard{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);margin:0}.asked #app:not([hidden]){display:flex;flex-wrap:wrap;align-items:end;gap:10px 48px}.asked .nine{row-gap:9px}.asked .try{margin:0 0 -6px;width:17.5rem}
#out{--edge:max(var(--m),calc(50vw - 800px + var(--m)));max-width:1600px;margin:0 auto;padding:0 var(--m);scroll-margin-top:-24px}#out:not(:empty){min-height:64svh;padding-top:clamp(30px,3.6vw,58px)}#out h2{overflow-wrap:anywhere}#out .who{margin:0}.head{display:flex;flex-wrap:wrap;align-items:baseline;gap:.3em 1.6em}.side .who{margin-top:.9em!important}
#out ul:not(.marks){margin:0;padding-left:1.1em;max-width:62ch}#out ul:not(.marks) li{margin:.5em 0}
.deal,.state{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));column-gap:24px}
.deal{grid-template-rows:auto 1fr;margin-top:clamp(22px,2.6vw,40px)}.fall{grid-column:1/7;grid-row:1;overflow:hidden;margin-left:calc(var(--edge)*-1)}
.cloth{--on:var(--paper);--ground:var(--deep);--figure:var(--brazil);background:var(--ground);color:var(--on);print-color-adjust:exact;-webkit-print-color-adjust:exact}.cloth.raw{--on:var(--iron);--ground:var(--raw);--figure:UNDYED}
.cloth a{color:inherit}.cloth:not(.raw) :focus-visible{outline-color:var(--rose)}.cloth>div{padding:clamp(18px,2vw,32px) clamp(18px,2.4vw,40px) clamp(18px,2vw,32px) var(--edge)}.weft{position:relative;isolation:isolate;display:grid;align-content:space-between;min-height:clamp(210px,23vw,430px)}.weft svg{position:absolute;inset:0;width:100%;height:100%;z-index:-1}.cloth path{fill:var(--figure)}
.weft p{margin:0;font:700 clamp(5.4rem,13.4vw,14rem)/.8 var(--display);letter-spacing:-.015em;margin-left:-.03em}.hem p{margin:0 0 .5em;max-width:36em}.hem p:last-child{margin:0}
.paper{grid-column:8/13;grid-row:1/3;position:sticky;top:var(--rail);align-self:start;padding-top:clamp(18px,2vw,32px)}.big{font:640 clamp(2.1rem,4.1vw,4.5rem)/1 var(--display);letter-spacing:-.028em;margin:0 0 .45em;text-wrap:balance;max-width:none}.paper .big{margin-top:.62em}.paper .marks{margin-top:26px}.ours{grid-column:1/7;grid-row:2;padding-top:20px}
.marks{list-style:none;margin:10px 0 0;padding:0;counter-reset:n}.marks li{padding:11px 0 12px;border-top:1px solid var(--line);position:relative}.marks small{display:block;color:var(--soft)}.marks b{font-family:var(--display);font-weight:620;font-size:1.06em}ol.marks li{padding-left:2.6em}ol.marks li::before{counter-increment:n;content:counter(n);position:absolute;left:0;font:500 .92rem/1.75 var(--data);color:var(--soft)}
.ours .hit{background:var(--brazil);color:var(--paper);margin:0 0 0 calc(var(--edge)*-1);padding-left:calc(var(--edge) + 2.6em);border-color:transparent}.ours .hit::before{left:var(--edge);color:inherit}.ours .hit small{color:inherit}.ours.raw .hit{background:var(--raw);color:var(--iron)}
#out summary{cursor:pointer;font:600 1.06rem/1.25 var(--display);min-height:44px;display:flex;align-items:center;gap:12px;list-style:none}#out summary::-webkit-details-marker{display:none}#out summary::before{content:"+";font:500 1.5rem/1 var(--data);width:.8em}#out details[open]>summary::before{content:"\\2212"}
.proof{grid-column:1/-1;background:var(--paper);border-top:2px solid var(--iron);margin-top:clamp(40px,5vw,84px);padding-top:22px;display:grid;grid-template-columns:repeat(12,minmax(0,1fr));column-gap:24px}.proof>h3{grid-column:1/6;max-width:14em}.proof>div{grid-column:8/13}
.state>*{grid-column:6/13}.state>.side{grid-column:1/6;grid-row:1/20;padding-right:8%}.state .swatch{width:min(200px,44%);margin-top:28px;print-color-adjust:exact;-webkit-print-color-adjust:exact}
.fact{border-top:2px solid var(--iron);padding:18px 0 30px}.fact h3{margin-bottom:.5em}.fact p:last-child{margin-bottom:0}
.pace{position:relative;height:14px;margin:52px 0 46px;border-bottom:2px solid var(--iron);font:600 .92rem/1 var(--display);print-color-adjust:exact;-webkit-print-color-adjust:exact}.pace i,.pace u{position:absolute;left:0;top:0;height:14px}.pace i{background:var(--iron)}.pace u{border:2px solid var(--iron);border-bottom:0;height:24px;top:-10px}.pace b,.pace span{position:absolute;white-space:nowrap;font-weight:inherit}.pace b{top:-34px}.pace span{top:24px}
button.go{border:0;cursor:pointer;min-height:44px;padding:0}.list{margin-top:clamp(28px,3vw,48px)}.list td b{font-family:var(--display);font-weight:620}.list td:first-child b{font:640 1.7rem/1 var(--display);letter-spacing:-.03em}.list .marks{margin:0}.list .marks li{border:0;padding-top:0;padding-bottom:9px}
.file{display:inline-block;position:relative}.file input{position:absolute;opacity:0;width:1px;height:1px}.file input:focus-visible+.btn{outline:3px solid var(--brazil);outline-offset:3px}
html.js .fall>.cloth{animation:drop 1.05s var(--out) both}html.js .paper,html.js .state>*{animation:up .8s var(--out) both}html.js .paper{animation-delay:.42s}
@media(max-width:860px){.fall,.paper,.ours,.state>*,.state>.side{grid-column:1/-1;grid-row:auto}.fall,.ours .hit{margin-right:calc(var(--m)*-1)}.state>.side{padding:0;margin-bottom:26px}.paper{position:static;padding-top:26px}.proof{display:block}.proof h3{margin-bottom:.6em}
.try span{display:block}.asked .top{padding:calc(var(--rail) + 16px) 0 12px}.asked .nine{--d:min(var(--full),5.6rem)!important}.big{font-size:clamp(2.1rem,6vw,3.6rem)}.asked .try{width:auto;max-width:100%;white-space:nowrap;overflow-x:auto;scrollbar-width:none}}
@media(max-width:640px){#out thead{display:none}#out tr{display:grid;grid-template-columns:76px minmax(0,1fr);border-top:1px solid var(--line);padding:14px 0}#out td{border:0;padding:0 0 6px}#out td:nth-child(n+3){grid-column:2}}
@page{margin:14mm}@media print{.hero>:not(#out),section:not(.hero),#out button,.list details:not([open]){display:none!important}#out,.hero{padding:0!important;margin:0!important;max-width:none;min-height:0!important;--edge:0px}html.js .hero *{animation:none!important}body{font-size:10pt;line-height:1.4;color:#000}tr,.fact,.marks li{break-inside:avoid}
#out h2{font-size:19pt}.big{font-size:21pt}.fact{padding:10px 0 12px}.state .swatch{width:80px;margin-top:12px}.fall{margin:0}.cloth>div{padding-left:18px}.weft p{font-size:60pt}.ours .hit,.ours.raw .hit{background:none;color:inherit;padding-left:2.6em}
.list{margin-top:14px;overflow:visible}.list table{font-size:9pt}.list td:nth-child(2){width:26%}.list td{padding:7px 14px 5px 0}.list td:first-child b{font-size:13pt}.list .marks li{padding:0 0 3px 1.9em}.list .marks small{display:inline;margin-left:.5em}}
""".replace("UNDYED", UNDYED_GROUND)


def page(M: dict, lang: str) -> str:
    en = lang == "en"
    t = lambda a, b: a if en else b      # noqa: E731
    tag = (f'<span class="tag replay">{t("Rehearsal on a private chain, public files", "Ensaio em uma rede privada, com arquivos públicos")}</span>' if M["rehearsal"] else
           f'<span class="tag live">{t("Live on Bittensor testnet, NetUID 756", "Ao vivo na rede de testes Bittensor, NetUID 756")}</span>')
    buttons = " ".join(f'<button type="button" data-try="{p}">{p}</button>' for p in M["examples"])
    note = t("In this rehearsal we sealed after the decisions were already published, so it shows how the seal works and says nothing about accuracy.",
             "Neste ensaio, a tabela foi lacrada depois de as decisões já terem saído. Ele mostra como a conferência funciona e não diz nada sobre o acerto.") if M["rehearsal"] else ""
    first = "" if M["rehearsal"] else t(" before the decision", " antes da decisão")
    not_here = [
        (t("The risk of a waiting application", "O risco de um pedido em andamento"),
         t("A public list of weak applications would help fraudsters, who already write to applicants in Brazil.", "Uma lista pública de pedidos frágeis ajudaria golpistas, que já escrevem a titulares no Brasil.")),
        (t("Who applied", "Quem é o titular"),
         t("We show no applicant and no agent. INPI’s own search has them.", "Não mostramos titulares nem procuradores. A busca do próprio INPI mostra.")),
        (t("Which number you typed", "Qual número você digitou"),
         t("The page downloads one of 256 parts of the data and searches in your browser. We never learn the number.", "A página baixa uma de 256 partes dos dados e procura no seu navegador. Nós não ficamos sabendo o número.")),
        (t("Legal advice", "Um parecer jurídico"),
         t("The forecasts are statistics. The gazette and INPI’s own system are what counts.", "As estimativas são estatísticas. O que vale é a RPI e o sistema do INPI."))]
    body = f"""<section class="hero"><div class="top onred"><div class="in"><h1>{lines(t("Look up an application", "Consulte um pedido de marca"))}</h1>
<noscript><p class="lede">{t("This page needs JavaScript.", "Esta página precisa de JavaScript.")}</p></noscript>
<div id="app" hidden><form class="nine" id="ask" autocomplete="off"><label for="number">{t("Application number, 9 digits", "Número do pedido, com 9 dígitos")}</label><input type="text" id="number" inputmode="numeric" maxlength="13"><button class="btn"><span>{t("Look up", "Consultar")}</span></button></form>
<p class="try"><span>{t("Or try one of these, drawn by a public random number:", "Ou veja um destes, sorteados por um número aleatório público:")}</span> {buttons}</p></div>
<div class="under">{tag}<p class="lede">{t(f"If Brazil’s trademark office, INPI, has decided it, you see the forecast we had sealed{first}. If it is still waiting, you see when a decision is likely.",
                   f"Se o INPI já decidiu, você vê a estimativa que tínhamos lacrado{first}. Se o pedido ainda aguarda, você vê quando a decisão deve sair.")}</p>{f"<p>{note}</p>" if note else ""}</div></div></div>
<div id="out"></div><p id="heard" role="status" class="heard"></p></section>
<section class="sheet"><div class="in"><div class="side"><h2 data-rise>{t("Did you get a list from us?", "Recebeu uma lista nossa?")}</h2></div>
<p class="lede" data-rise>{t("We are offering this to a few trademark firms first. A firm gets only its own applications, after we confirm that the person who asks works there. If you have such a file, open it here: your browser checks every row against the seal and shows the list by risk. The file does not leave your computer.",
      "Por enquanto, oferecemos isso a poucos escritórios. Cada um recebe só os seus próprios pedidos, depois de confirmarmos que a pessoa trabalha ali. Se você tem esse arquivo, abra-o aqui: seu navegador confere cada linha com o lacre e mostra a lista por risco. O arquivo não sai do seu computador.")}</p>
<p><label class="file"><input type="file" id="file" accept=".json,application/json"><span class="btn"><span>{t("Open a list", "Abrir uma lista")}</span></span></label></p></div></section>
<section class="sheet"><div class="in"><div class="side"><h2 data-rise>{t("What this page does not tell you", "O que esta página não mostra")}</h2></div>
<div class="nots">{"".join(f"<div><h3>{a}</h3><p>{b}</p></div>" for a, b in not_here)}</div></div></section>
<script type="application/json" id="meta">{json.dumps(M, ensure_ascii=False, separators=(",", ":")).replace("<", chr(92) + "u003c")}</script>
<script>(function(){{var K=[],H0=[];{HASH}
{open(os.path.join(HERE, "lookup.js"), encoding="utf-8").read()}}})();</script>"""
    foot = t(f"""<p>Built from public data of Brazil’s INPI, with no link to INPI. We never contact trademark owners and never charge them.</p>
<p>Is something here wrong, or about you? <a href="{REPO}/issues">Open an issue</a>: we correct it, and we remove a name within seven days if you ask.</p>
{LINKS}""",
             f"""<p>Feito com dados públicos do INPI e sem vínculo com o INPI. Nunca cobramos nem procuramos titulares de marcas.</p>
<p>Encontrou um erro, ou algo sobre você? <a href="{REPO}/issues">Avise-nos</a>: nós corrigimos, e retiramos um nome em até sete dias se você pedir.</p>
{LINKS_PT}""")
    nav, here = ([*nav_en(True)[:-1], ("Português", "pt/consulta.html")], "lookup.html") if en else (nav_pt("../lookup.html", True, REPO), "consulta.html")
    out = shell("en" if en else "pt-BR", t("Clearance: look up a trademark application", "Clearance: consulte um pedido de marca"),
                t("What we had sealed about a Brazilian trademark application before INPI decided it, with the proof.", "O que tínhamos lacrado sobre um pedido de marca antes da decisão do INPI, com a prova."), nav, body, foot,
                head=f"<style>{CSS}</style>", full=True, here=here)
    return out.replace('<link rel="icon"', '<meta name="robots" content="noindex"><link rel="icon"', 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--reveals", default=None, help="a copy of the public reveals repository, for a miner whose files the bundle does not keep")
    ap.add_argument("--hotkey", default=None, help="whose forecasts to show (default: our own model's, in a rehearsal the leader's)")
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
