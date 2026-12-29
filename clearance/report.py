"""The public results page (Portuguese and English) and the attack ledger, from a validator's archive.

    python -I -m clearance.report --bundle BUNDLE_DIR --miners miners.json --out SITE_DIR
                                  [--data FULL_ARCHIVE] [--verify-url URL] [--netuid N]

BUNDLE_DIR is written by clearance.bundle --archive. miners.json says who is who:
    {"<hotkey ss58>": {"name": "R1", "kind": "r1"}}     kinds: owner, r1, copy, late, none, idle, miner
A name may differ by language: {"name": {"pt": "Copiador", "en": "Copier"}, "kind": "copy"}.
Every number is recomputed from the archive, the gazette labels and the head's published reveals; nothing is
typed in by hand. The ten riskiest forecasts are always shown, right or wrong. --data adds the marks' names to
them. A rehearsal (shifted deadlines) labels itself as one.

The look comes from clearance/theme.py. Its fonts and cloth lie in ../static/ on the project's site; anywhere else the
page falls back to system fonts and plain colours. Links to the rest of the site appear only when ../index.html is there
and links to those pages too, so results that are built on their own lead nowhere that does not exist.

The head's forecasts come from the bundle's copy, or from its mirror if that still serves the very file that was
scored. Otherwise the page leaves them out and says so: a head could choose what we show by thinning its file.

A miner's error is its average from its first on-time week on. Archives without that number show the average over
every decision, which counts the weeks before a miner joined as the worst case.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import theme
from .archive import deadline_ts
from .protocol.horizon import beacon_time_for_issue
from .rpi.queue import QueueIndex, load_items, scored_items
from .validator.run import read_miner
from .validator.scoring import miner_result, score_issue
from .verify import archived_miner, changed, kept_copy, load_archive, missed, rehearsal_shift
from .weave import swatch

BANDS = [(0, 100), (100, 200), (200, 300), (300, 400), (400, 1001)]
ATTACKS = ("copy", "late", "none")
REPO = "https://github.com/OoJae/clearance-subnet"
# The site's bar, seen from results/: name, address, and the page that the site's front page must link to.
NAV = {"en": [("How it works", "../how.html", "how.html"), ("Evidence", "../evidence.html", "evidence.html"), ("Doubts", "../index.html#doubts", "evidence.html"), ("Results", "en.html", ""),
              ("Look up", "../lookup.html", "lookup.html"), ("For judges", f"{REPO}/blob/main/docs/JUDGES.md", "evidence.html"), ("Português", "index.html", "")],
       "pt": [("Início", "../pt/index.html", "evidence.html"), ("Consultar um pedido", "../pt/consulta.html", "lookup.html"), ("Resultados", "index.html", ""), ("Evidências (inglês)", "../evidence.html", "evidence.html"),
              ("Código", REPO, "evidence.html"), ("English", "en.html", "")]}
T = {
    "pt": {
        "lang": "pt-BR", "home": ("../pt/index.html", "Página principal"), "hold": "Sem movimento", "skip": "Ir para o texto", "h1": ("Todas as semanas,", "com acertos e erros."), "title": "Clearance: estimativas lacradas de decisões de marcas",
        "lede": "Toda semana, modelos concorrentes estimam quais pedidos de marca o INPI vai indeferir ou sobrestar por causa de uma marca anterior. As estimativas são lacradas antes das decisões. Depois, a própria Revista da Propriedade Industrial (RPI) dá a nota.",
        "rehearsal": "Ensaio. Estes números vêm de uma rede de teste privada, com prazos deslocados e decisões já publicadas. Eles mostram como a página funciona, não um resultado ao vivo.",
        "tag": "Ao vivo na rede de testes Bittensor, NetUID {n}", "tag0": "Ensaio em uma rede privada",
        "weeks": "Um tecido para cada semana avaliada",
        "weeks_p": "Cada tecido é a tabela lacrada mais recente do líder que valeu para aquela semana. O líder continua líder até que outro participante prove um erro claramente menor. O desenho vem da impressão digital da tabela: outra tabela dá outro tecido.",
        "red": "O tecido vermelho foi mesmo lacrado em uma rede pública.", "grey": "O tecido cinza é de um ensaio.", "plain": "O tecido liso é uma semana que ainda vem.",
        "head": "{items} decisões conferidas", "err": "As barras mostram o erro médio por decisão: quanto menor, melhor.", "exact": "Comparação por nome idêntico",
        "cloth": "Tecido feito com a impressão digital {r}", "cap": "Tabela da semana {w}, lacrada no bloco {b}", "print": "Impressão digital {r}…",
        "todo": "Ainda por vir", "todo_p": "Esta RPI já saiu. As notas saem a partir de {d} UTC.", "newest": "Daqui em diante, só a semana mais recente: RPI\u00a0{n}.",
        "sub": "O líder errou {gain} menos que a comparação por nome idêntico.",
        "sub0": "{conf} desses pedidos foram indeferidos ou sobrestados por causa de uma marca anterior.",
        "cal": "O risco estimado se confirma?", "cal_p": "Pedidos agrupados pelo risco que o líder estimou para cada um. Se o modelo é honesto, as duas porcentagens ficam próximas.",
        "cal_h": ["Risco lacrado", "Pedidos", "Estimativa média", "Indeferidos ou sobrestados"], "cal_k": "A barra é o que aconteceu. O traço é o que foi estimado.", "to": "{a} a {b}%", "over": "{a}% ou mais",
        "gone": "O arquivo com as estimativas do líder não está mais disponível como foi avaliado. Por isso esta página não mostra essas estimativas.",
        "top": "Os dez pedidos de maior risco", "top_p": "Sempre os dez maiores riscos da semana, acertando ou errando.", "top_k": "Indeferidos ou sobrestados por marca anterior: {k}\u00a0de\u00a0{n}.",
        "top_h": ["Pedido", "Risco lacrado", "Decisão", "Marca citada estava na lista?"],
        "dec": {"xix": "Indeferido por marca anterior", "sob": "Sobrestado por marca anterior", "other": "Deferido"},
        "rank": "Sim, em {r}º lugar", "norank": "Não", "na": "Não se aplica", "class": "classe",
        "min": "Quem participou", "min_p": "Erro médio por decisão: quanto menor, melhor. Estimativa inválida recebe o pior erro possível.",
        "min_h": ["Participante", "Erro médio", "Situação", "Peso"], "since": "{n} decisões, desde a semana {w}",
        "since_p": "As semanas antes do primeiro lacre no prazo não contam. Quem perde uma semana recomeça no lacre seguinte, exceto o líder.",
        "att": "Tentativas de fraude", "att_p": "Estes participantes são nossos. Eles atacam de propósito, para mostrar em público o que as regras barram.",
        "att_h": ["Ataque", "O que barrou", "Peso recebido"],
        "kind": {"owner": "Referência do dono: nome idêntico na mesma classe. Não recebe peso de mineração.", "r1": "Modelo de referência: busca por semelhança e classificação treinada.",
                 "copy": "Copia o lacre do líder minutos depois de ele aparecer.", "late": "Espera a RPI e só então lacra a resposta perfeita.",
                 "none": "Diz sempre “sem conflito”.", "idle": "Inscrito, mas não lacrou nada.", "miner": "Participante independente."},
        "gate": {"ok": "Estimativas válidas", "G1_late": "Lacrado depois do prazo", "G2_queue": "Lista de pedidos errada", "G3_proof": "A prova não confere para esta chave",
                 "G3_copy": "Lacre repetido de outro participante", "G3_unbound": "Lacre sem vínculo com a chave", "G4_leaf": "Estimativa malformada", "missing_reveal": "Não abriu a estimativa",
                 "no_commitment": "Nada lacrado", "no_week": "Fora do prazo do sorteio"},
        "beaten": "Válido, mas não supera o líder", "head_tag": "líder", "tests": "Uma das nossas chaves de teste.", "burned": "nenhum participante recebe: a rede passa esta parte ao validador, que é nosso", "ours": "chave nossa: a rede queima este pagamento", "won": "Este ataque recebeu peso nesta semana",
        "when": "Linha do tempo", "when_h": ["Etapa", "Quando (UTC)"], "seal": "Estimativas da semana {w} lacradas pelo líder, no bloco {b}", "dl": "Prazo final para lacrar a semana {w}",
        "pub": "RPI {n} publicada com as decisões", "beacon": "Sorteio público (drand, rodada {r}) escolhe a semana avaliada", "score": "Fim do prazo para abrir as linhas; cálculo das notas",
        "shifted": "prazo deslocado no ensaio",
        "check": "Confira você mesmo", "check_p": "Em um Mac ou Linux com git e uv (docs.astral.sh/uv), estes comandos baixam os arquivos públicos, refazem todas as notas e os pesos e comparam com os resultados que o validador publicou. A última linha precisa mostrar \"problems\": 0.",
        "chain": "Para comparar também com a rede, instale antes o projeto e acrescente:",
        "foot": "Feito somente com dados públicos do INPI, sem vínculo com o INPI. As estimativas são estatísticas e não substituem a análise de um profissional.",
        "links": [("Código", REPO), ("Evidências (em inglês)", "../evidence.html"), ("Testar a prova (em inglês)", "../check.html")],
        "num": lambda x, k=0: f"{x:,.{k}f}".replace(",", "\0").replace(".", ",").replace("\0", "."), "date": lambda d: d.strftime("%d/%m/%Y"),
    },
    "en": {
        "lang": "en", "home": ("../index.html", "Main page"), "hold": "Hold still", "skip": "Skip to the text", "h1": ("Every week,", "right or wrong."), "title": "Clearance: sealed forecasts of trademark decisions",
        "lede": "Every week, competing models forecast which trademark applications Brazil's INPI will refuse for conflict with an earlier mark. The forecasts are sealed before the decisions. The official gazette (RPI) then grades them.",
        "rehearsal": "Rehearsal. These numbers come from a private test chain, with shifted deadlines and decisions that were already published. They show how the page works, not a live result.",
        "tag": "Live on Bittensor testnet, NetUID {n}", "tag0": "Rehearsal on a private chain",
        "weeks": "One cloth for each scored week",
        "weeks_p": "Each cloth is the leader's newest sealed table that counted for that week. The leader stays the leader until another miner proves a clearly smaller error. The pattern is drawn from the table's fingerprint: another table gives another cloth.",
        "red": "Red cloth was really sealed on a public chain.", "grey": "Grey cloth is from a rehearsal.", "plain": "Plain cloth is a week still to come.",
        "head": "{items} decisions checked", "err": "The bars show the average error per decision: lower is better.", "exact": "Exact name matching",
        "cloth": "Cloth drawn from the fingerprint {r}", "cap": "Table of week {w}, sealed in block {b}", "print": "Fingerprint {r}…",
        "todo": "Still to come", "todo_p": "This gazette is out. Its scores are due from {d} UTC.", "newest": "From here on, only the newest week: RPI\u00a0{n}.",
        "sub": "The leader made {gain} less error than exact name matching.",
        "sub0": "{conf} of these applications were refused or suspended over an earlier mark.",
        "cal": "Does the forecast risk come true?", "cal_p": "Applications grouped by the risk that the leader sealed for each. If the model is honest, the two percentages stay close.",
        "cal_h": ["Sealed risk", "Applications", "Average forecast", "Refused or suspended"], "cal_k": "The bar is what happened. The line is what was forecast.", "to": "{a} to {b}%", "over": "{a}% or more",
        "gone": "The file with the leader's forecasts is no longer available as it was scored, so this page does not show those forecasts.",
        "top": "The ten riskiest applications", "top_p": "Always the ten highest risks of the week, right or wrong.", "top_k": "Refused or suspended over an earlier mark: {k}\u00a0of\u00a0{n}.",
        "top_h": ["Application", "Sealed risk", "Decision", "Was the cited mark on the list?"],
        "dec": {"xix": "Refused over an earlier mark", "sob": "Suspended over an earlier mark", "other": "Approved"},
        "rank": "Yes, ranked {r}", "norank": "No", "na": "Does not apply", "class": "class",
        "min": "Who took part", "min_p": "Average error per decision: lower is better. An invalid forecast gets the worst possible error.",
        "min_h": ["Miner", "Average error", "Status", "Weight"], "since": "{n} decisions, since week {w}",
        "since_p": "Weeks before a miner's first on-time seal do not count. A miner that misses a week starts again at its next seal, except the leader.",
        "att": "Attacks", "att_p": "These miners are ours. They attack on purpose, to show in public what the rules stop.",
        "att_h": ["Attack", "What stopped it", "Weight received"],
        "kind": {"owner": "The owner's baseline: exact name in the same class. It gets no miner weight.", "r1": "Reference model: similarity search and a trained ranker.",
                 "copy": "Copies the leader's seal minutes after it appears.", "late": "Waits for the gazette, then seals the perfect answer.",
                 "none": "Always says “no conflict”.", "idle": "Registered, but sealed nothing.", "miner": "Independent miner."},
        "gate": {"ok": "Valid forecasts", "G1_late": "Sealed after the deadline", "G2_queue": "Wrong list of applications", "G3_proof": "The proof does not match this key",
                 "G3_copy": "Seal repeated from another miner", "G3_unbound": "Seal not bound to a key", "G4_leaf": "Malformed forecast", "missing_reveal": "Forecast not revealed",
                 "no_commitment": "Nothing sealed", "no_week": "No table could cover it"},
        "beaten": "Valid, but does not beat the leader", "head_tag": "leader", "tests": "One of our own test keys.", "burned": "no miner is paid: the chain gives this share to the validator, which is ours", "ours": "our own key: the chain burns this pay", "won": "This attack received weight this week",
        "when": "Timeline", "when_h": ["Step", "When (UTC)"], "seal": "Week {w} forecasts sealed by the leader, in block {b}", "dl": "Deadline for sealing week {w}",
        "pub": "RPI {n} published with the decisions", "beacon": "Public draw (drand, round {r}) picks the week that is scored", "score": "Reveals due; scores computed",
        "shifted": "deadline shifted in the rehearsal",
        "check": "Check it yourself", "check_p": "On a Mac or Linux computer with git and uv (docs.astral.sh/uv), these commands download the public files, recompute every score and weight, and compare them with the results that the validator published. The last line must say \"problems\": 0.",
        "chain": "To compare them with the chain as well, install the project first and add:",
        "foot": "Built only from INPI's public data, with no link to INPI. Forecasts are statistical and do not replace professional advice.",
        "links": [("Code", REPO), ("Miner guide", f"{REPO}/blob/main/docs/MINER.md"), ("Pitch", "../pitch.html"), ("Try the proof", "../check.html")],
        "num": lambda x, k=0: f"{x:,.{k}f}", "date": lambda d: d.strftime("%-d %B %Y"),
    },
}
CSS = """
.rail .home{position:relative}.rail .home>a{padding:0}.rail .home>a,.rail .home strong a{position:static}.rail .home a::after{content:"";position:absolute;inset:-10px 0}
.sheet .in>.rec{grid-column:1/-1;list-style:none;margin:clamp(34px,4vw,64px) 0 0;padding:0}.rec>li{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));grid-template-rows:auto 1fr;column-gap:24px;border-top:2px solid var(--iron);padding-bottom:14px}
.rec .drop{grid-column:1/5;grid-row:1/3;transform-origin:top;align-self:start}.rec .say{grid-column:6/13;padding-top:20px}.rec .num{grid-column:6/13;align-self:end;padding-top:20px}
.rec h3{font-size:clamp(2rem,3.7vw,3.9rem);letter-spacing:-.03em;line-height:1}.rec h3 small{display:block;margin:.35em 0 0}.rec h3 small,.rec .say p{font:560 clamp(1.1rem,1.5vw,1.5rem)/1.2 var(--display);letter-spacing:-.01em}.rec .say p{margin:0}
.rec .num p{margin:0;text-wrap:pretty}.rec .gain{font:600 clamp(1.3rem,1.75vw,1.8rem)/1.15 var(--display);letter-spacing:-.014em}.rec .bars{margin:20px 0 18px;gap:10px}.rec .red u{background:var(--brazil)}.rec .num .seal{font:500 .78rem/1.5 var(--data);color:var(--soft);max-width:none;margin-top:12px}.rec .seal span{white-space:nowrap}.rec .come .drop{aspect-ratio:2;overflow:hidden}.rec .come .num{align-self:start}
html.js .rec .drop[data-rise]{opacity:1;transform:scaleY(.04);transition:transform 1.1s var(--out)}html.js .rec .drop.seen{transform:none}
.b{display:grid;grid-template-columns:4rem minmax(80px,1fr);gap:12px;align-items:center;min-height:1.58em}.b b{font:640 1.06rem/1 var(--display);white-space:nowrap}.b i{display:block;position:relative;height:18px;background:var(--rest)}.b i::before{content:"";position:absolute;inset:0 auto 0 0;width:var(--v);background:var(--bar)}
.b i.p::after{content:"";position:absolute;top:-5px;bottom:-5px;left:var(--p);width:3px;margin-left:-1px;background:var(--iron)}td.n small{white-space:normal;font-family:var(--text);line-height:1.3}td strong{font:640 1.06rem/1.2 var(--display)}.sheet .wrap{margin-top:0}.sheet pre{padding:18px 16px}
@media(max-width:860px){.rec .drop{grid-column:1/6;grid-row:1}.rec .say{padding-top:12px}.rec .num{grid-column:1/-1}.rec>li{padding-bottom:28px}}
@media(max-width:600px){th,td{padding-right:12px}td.n{font-size:.86em}.b{grid-template-columns:minmax(64px,1fr);gap:6px}.b i{height:12px}
.rows thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}.rows tr{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:10px 24px;border-bottom:1px solid var(--line);padding:16px 0}.rows tbody tr:first-child{border-top:2px solid var(--ink)}.rows td{border:0;padding:0}.rows td:first-child,.rows td.w{grid-column:1/-1}
.rows td:not(:first-child)::before{content:attr(data-h);display:block;font:600 .8rem/1.3 var(--display);color:var(--soft)}.rows td.w .b{grid-template-columns:4rem minmax(80px,1fr)}}
@media print{body{-webkit-print-color-adjust:exact;print-color-adjust:exact}html.js .rec .drop[data-rise]{transform:none}.rec>li,tr{break-inside:avoid}}
"""


class Num(str):
    """A table cell holding only a number or a time: aligned digits, never wrapped."""


def when(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M")


def facts(rec: dict, dates, items: pd.DataFrame, qi: QueueIndex, miners: dict, copies: dict[str, str], names: dict[str, str],
          url: str | None = None) -> dict:
    """Everything one issue's page says, language-free. `url` is the bundle's address, for the reveals kept in it."""
    n, head, of = int(rec["issue"]), rec["head"], rec["miners"].get(rec["head"], {})
    s = scored_items(items, n)
    base = next((hk for hk in rec["miners"] if miners.get(hk, {}).get("kind") == "owner"), None)
    # The head and the baseline are compared on the same decisions. When the head joined late, that takes both files.
    first = of.get("first_week") if of.get("items_since_first_week") != of.get("items") else None
    read = {head, base} if first is not None else {head}
    leaves = {}

    def fetch(m, wanted: set) -> dict:
        if m.hotkey not in read:
            return {}
        if records := kept_copy(url, m.hotkey, n, wanted)[1] if url else {}:
            return records
        shift = rehearsal_shift(rec)
        records, now = read_miner(m, n, wanted, missed(rec, m.hotkey), public=not shift, copies=copies if shift else None, attempts=2)
        return {} if changed(rec, m.hotkey, now) else records
    res = score_issue(n, s, qi, rec["randomness"], [archived_miner(rec, hk) for hk in rec["commitments"]], genesis=int(rec["genesis_week"]),
                      fetch=fetch, leaves=leaves)

    def error(hk: str | None) -> float | None:
        if hk is None or first is None:
            return rec["miners"].get(hk, {}).get("mean_error")
        r = miner_result(res, hk, first)          # only if its file is still the one that was scored
        return r["mean_error_since_first_week"] if r["mean_error"] == rec["miners"][hk]["mean_error"] else None
    rows = []
    for r in s.itertuples():
        lf = leaves.get((head, int(r.pid)))
        if lf is None:
            continue
        ranks = [i + 1 for i, e in enumerate(lf.earlier) if e in r.cited]
        rows.append({"pid": int(r.pid), "p": lf.p_conflict, "y": int(r.y), "kind": r.label_kind if r.y else "other",
                     "rank": ranks[0] if ranks else None, "nice": r.nice1, "name": names.get(r.p)})
    d = pd.DataFrame(rows, columns=["pid", "p", "y", "kind", "rank", "nice", "name"])
    bands = []
    for a, b in BANDS:
        g = d[(d.p >= a) & (d.p < b)]
        if len(g):
            bands.append({"a": a // 10, "b": b // 10, "n": len(g), "p": g.p.mean() / 1000, "y": g.y.mean()})
    weight = {hk: 0.0 for hk in rec["miners"]}
    uid = {int(u): hk for hk, u in rec["uid_of"].items()}
    for u, w in zip(rec["uids"], rec["weights"]):
        if uid.get(int(u)) in weight:
            weight[uid[int(u)]] = w / max(1, sum(rec["weights"]))
    ms = []
    for hk, m in rec["miners"].items():
        who, joined = miners.get(hk, {}), m.get("mean_error_since_first_week") is not None
        gates = Counter({k: v for k, v in m["gates_since_first_week" if joined else "gates"].items() if k != "no_week"})
        ms.append({"hotkey": hk, "name": who.get("name", hk[:8]), "kind": who.get("kind", "miner"),
                   "error": m["mean_error_since_first_week" if joined else "mean_error"],
                   "since": (m["items_since_first_week"], m["first_week"]) if joined and m["items_since_first_week"] != m["items"] else None,
                   "gate": gates.most_common(1)[0][0] if gates else "no_week", "weight": weight[hk], "head": hk == head,
                   "burned": rec["uid_of"].get(hk) is not None and rec["uid_of"][hk] == rec.get("burn_uid")})
    ms.sort(key=lambda m: (m["error"] is None, m["error"], m["hotkey"]))
    m = archived_miner(rec, head)
    w = max((w for w in m.commitments if m.on_time.get(w)), default=None)
    block = m.commitments[w].block if w is not None else None
    return {"n": n, "date": datetime.strptime(dates[n], "%Y-%m-%d"), "items": sum(x.gate_fail.get(head) != "no_week" for x in res),
            "conflicts": float(s.y.mean()), "bands": bands, "gone": not bands and (of.get("gates") or {}).get("ok", 0) > 0, "top": d.sort_values(["p", "pid"], ascending=[False, True]).head(10).to_dict("records"),
            "miners": ms, "head_error": error(head), "base_error": error(base), "rehearsal": bool(rehearsal_shift(rec)),
            "week": w, "block": block, "root": m.commitments[w].root.hex() if w is not None else None, "block_time": (rec.get("block_times") or {}).get(str(block)), "drand_round": rec["drand_round"],
            "deadline_w": deadline_ts(dates[w]) if w is not None else None, "beacon": beacon_time_for_issue(dates[n]), "due": deadline_ts(dates[n])}


def table(head: list[str], rows: list[list[str]], blocks: bool = False) -> str:
    """`blocks`: a phone shows every row as a block, with each cell under the name of its column."""
    def cell(h: str, c: str) -> str:
        kind = " class=n" if isinstance(c, Num) else " class=w" if c.startswith("<div class=b>") else ""
        name = f' data-h="{said(h)}"' if blocks else ""
        return f"<td{kind}{name}>{c}</td>"
    return (f'<div class=wrap><table{" class=rows" if blocks else ""}><thead><tr>' + "".join(f"<th scope=col>{said(h)}</th>" for h in head) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(cell(h, c) for h, c in zip(head, r)) + "</tr>" for r in rows) + "</tbody></table></div>")


def bar(share: float, text: str, line: float | None = None) -> str:
    """A number and its bar. `line` marks a second share on the same scale."""
    pc = lambda x: f"{100 * max(0.0, min(1.0, x)):.1f}%"      # noqa: E731
    return f'<div class=b><b>{text}</b><i aria-hidden=true{"" if line is None else " class=p"} style="--v:{pc(share)}{"" if line is None else ";--p:" + pc(line)}"></i></div>'


def called(m: dict, lang: str) -> str:
    return m["name"][lang] if isinstance(m["name"], dict) else m["name"]


def since(m: dict, t: dict) -> str:
    """How many decisions a late starter's error covers, and from which week."""
    return t["since"].format(n=t["num"](m["since"][0]), w=m["since"][1])


def md(text: str) -> str:
    """Any text as one Markdown table cell: whatever could be markup becomes a character reference."""
    return "".join(c if c.isalnum() or c in " .,()-" or c > "\x7f" and c.isprintable() else f"&#{ord(c)};" for c in text)


def status(m: dict, t: dict) -> str:
    if m["gate"] == "ok" and m["kind"] in ATTACKS and not m["weight"]:
        return t["beaten"]
    return t["gate"].get(m["gate"], m["gate"])


def said(text: str) -> str:
    """Our own words, ready for HTML. Mark names go through html.escape alone: they stay as the gazette spells them."""
    return html.escape(text).replace("&#x27;", "’")


def nav(lang: str, front: str) -> list[tuple[str, str]]:
    """`front` is the site's front page, or "" when results stand alone: then only the two languages are left."""
    has = {re.split("[#?]", u)[0] for u in re.findall(r'href="([^"]+)"', front)}
    return [(name, url) for name, url, needs in NAV[lang] if not needs or needs in has]


def week(f: dict, t: dict, lang: str, full: float) -> str:
    """One scored week: the cloth of the leader's newest table in the draw, and how it did against exact names."""
    num, pct = t["num"], lambda x, k=0: t["num"](100 * x, k) + "%"
    lead = next((m for m in f["miners"] if m["head"]), None)
    own = lead and lead["kind"] == "owner"      # the baseline itself leads: there is nothing to compare it with
    errs = [((t["exact"] if own else said(called(lead, lang)) if lead else "") + f' ({t["head_tag"]})', f["head_error"])] + ([] if own else [(t["exact"], f["base_error"])])
    rows = "".join(f'<div{"" if i or f["rehearsal"] else " class=red"}><span>{n}</span><i aria-hidden=true><u style="width:{100 * x / full:.1f}%"></u></i><b>{num(x, 3)}</b></div>' for i, (n, x) in enumerate(errs) if x is not None)
    gain = 1 - f["head_error"] / f["base_error"] if f["base_error"] and f["head_error"] is not None else 0
    seal = "" if f["week"] is None else (said(t["cap"].format(w=f["week"], b=num(f["block"]))) + (f', <span>{when(f["block_time"])} UTC</span>' if f["block_time"] else "") + "<br>" + t["print"].format(r=f["root"][:16]))
    return (f'<li><div class=drop data-rise>{swatch(f["root"], t["cloth"].format(r=f["root"][:16]) if f["root"] else "", not f["rehearsal"])}</div>'
            f'<div class=say><h3>RPI {f["n"]} <small>{t["date"](f["date"])}</small></h3><p>{t["head"].format(items=num(f["items"]))}</p></div>'
            "<div class=num>" + (f'<p class=gain>{said(t["sub"].format(gain=pct(gain)))}</p>' if gain > 0 else "") + (f"<div class=bars>{rows}</div>" if rows else "")
            + f'<p>{said(t["sub0"].format(conf=pct(f["conflicts"], 1)))}</p><p class=seal>{seal}</p></div></li>')


def page(lang: str, F: list[dict], verify_url: str, netuid: int | None, front: str = "", todo: tuple = ()) -> str:
    """`todo` lists the gazettes that are out and not scored yet, as (number, date)."""
    t, f, e = T[lang], F[-1], html.escape
    num, pct = (lambda x, k=0: Num(t["num"](x, k))), (lambda x, k=0: Num(t["num"](100 * x, k) + "%"))
    out, old = [], [x["rehearsal"] for x in F]

    def sec(ident: str, title: str, about: str, body: str):
        out.append(f'<section class=sheet id={ident}><div class=in><div class=side><h2 data-rise>{said(title)}</h2>{about}</div><div>{body}</div></div></section>')
    soft = lambda *x: "".join(f"<p class=soft>{said(p)}</p>" for p in x if p)      # noqa: E731
    full = max([x[k] or 0 for x in F for k in ("head_error", "base_error")]) or 1
    tag = f'<span class="tag replay">{t["tag0"]}</span>' if f["rehearsal"] else f'<span class="tag live">{t["tag"].format(n=netuid)}</span>' if netuid is not None else ""
    key = " ".join(t[k] for k, on in (("red", not all(old)), ("grey", any(old)), ("plain", todo)) if on)
    rows = "".join(week(x, t, lang, full) for x in F) + "".join(
        f'<li class=come><div class=drop data-rise>{swatch(None)}</div><div class=say><h3>RPI {n} <small>{t["date"](datetime.strptime(d, "%Y-%m-%d"))}</small></h3><p>{t["todo"]}</p></div>'
        f'<div class=num><p>{t["todo_p"].format(d=when(deadline_ts(d)))}</p></div></li>' for n, d in todo)
    out.append(f'<section class=sheet id=weeks><div class=in><div class=side>{tag}<h2 data-rise>{t["weeks"]}</h2></div>' + (f'<p class=lede>{said(t["rehearsal"])}</p>' if f["rehearsal"] else "")
               + f'<p>{said(t["weeks_p"])} {key}</p><p>{t["err"]}</p><ol class=rec>{rows}</ol></div></section>')
    if f["gone"]:
        out.append(f'<section class=sheet><div class=in><p class=lede>{said(t["gone"])}</p></div></section>')
    newest = f'<p><strong>{t["newest"].format(n=f["n"])}</strong></p>' if len(F) > 1 else ""
    if f["bands"]:
        scale = 1.08 * max(max(b["p"], b["y"]) for b in f["bands"]) or 1
        sec("risk", t["cal"], newest + soft(t["cal_p"], t["cal_k"]), table(t["cal_h"], [
            [Num(t["over"].format(a=b["a"]) if b["b"] >= 100 else t["to"].format(a=b["a"], b=b["b"])), num(b["n"]), pct(b["p"]),
             bar(b["y"] / scale, pct(b["y"]), b["p"] / scale)] for b in f["bands"]]))
        sec("riskiest", t["top"], soft(t["top_p"], t["top_k"].format(k=sum(r["y"] for r in f["top"]), n=len(f["top"]))), table(t["top_h"], [
            [f'{e(str(r["name"]))}<small>{r["pid"]:09d}, {t["class"]} {e(str(r["nice"]))}</small>' if isinstance(r["name"], str) and r["name"] else f'<span class=data style="overflow-wrap:normal">{r["pid"]:09d}</span><small>{t["class"]} {e(str(r["nice"]))}</small>',
             pct(r["p"] / 1000), said(t["dec"][r["kind"]]) if r["y"] else f'<span class=soft>{said(t["dec"][r["kind"]])}</span>',
             f'<span class=soft>{t["na"]}</span>' if not r["y"] else t["norank"] if not r["rank"] or r["rank"] != r["rank"] else said(t["rank"].format(r=int(r["rank"])))] for r in f["top"]]))
    worst = max((m["error"] or 0 for m in f["miners"]), default=1) or 1
    what = lambda m: "" if (k := (t["tests"] if f["rehearsal"] and m["kind"] == "miner" else t["kind"].get(m["kind"], ""))).rstrip(".") == called(m, lang) else k      # noqa: E731    not the same words twice
    sec("miners", t["min"], ("" if f["bands"] else newest) + soft(t["min_p"], t["since_p"] if any(m["since"] for m in f["miners"]) else ""), table(t["min_h"], [
        [f'<strong>{said(called(m, lang))}</strong>{" (" + t["head_tag"] + ")" if m["head"] else ""}<small>{said(what(m))}</small>',
         (bar(m["error"] / worst, num(m["error"], 3)) if m["error"] is not None else "") + (f'<small>{said(since(m, t))}</small>' if m["since"] else ""), said(status(m, t)), Num(pct(m["weight"]) + (f'<small>{t[paid]}</small>' if m["weight"] and (paid := "burned" if m["burned"] else "ours" if m["kind"] in ("r1", *ATTACKS) and not f["rehearsal"] else "") else ""))] for m in f["miners"]], True))
    att = [m for m in f["miners"] if m["kind"] in ATTACKS]
    if att:
        sec("attacks", t["att"], soft(t["att_p"]), table(t["att_h"], [
            [f'<strong>{said(called(m, lang))}</strong><small>{said(t["kind"][m["kind"]])}</small>', said(t["won"] if m["weight"] else status(m, t)), pct(m["weight"])] for m in att], True))
    if f["week"] is not None:
        sh = f' <small>{t["shifted"]}</small>' if f["rehearsal"] else ""
        steps = [(t["seal"].format(w=f["week"], b=num(f["block"])), when(f["block_time"]) if f["block_time"] else ""),
                 (t["dl"].format(w=f["week"]), when(f["deadline_w"]) + sh), (t["pub"].format(n=f["n"]), f["date"].strftime("%Y-%m-%d")),
                 (t["beacon"].format(r=f["drand_round"]), when(f["beacon"])), (t["score"], when(f["due"]) + sh)]
        sec("when", t["when"], "", table(t["when_h"], [[said(a), Num(b)] for a, b in steps]))
    if verify_url:
        more = f'<p>{said(t["chain"])} <code>--network test --netuid {netuid}</code></p>' if netuid is not None and not f["rehearsal"] else ""
        sec("check", t["check"], "", f'<p class=lede>{said(t["check_p"])}</p><pre>git clone {REPO} &amp;&amp; cd clearance-subnet\n'
            f'uv run --isolated --no-project --python 3.12 --with numpy --with pandas --with pyarrow \\\n    python -m clearance.verify --url {e(verify_url)}</pre>{more}')
    # The name is no link here: whoever puts these pages on a site makes it one, and looks for <strong>Clearance</strong>.
    links = nav(lang, front)
    bar_ = theme.rail(t["home"][0], links, hold=t["hold"], here={"en": "en.html", "pt": "index.html"}[lang])
    sym = f'<a href="{t["home"][0]}" aria-label="{t["home"][1]}">{theme.symbol(theme.PAPER, theme.ROSE)}</a>' if len(links) > 2 else theme.symbol(theme.PAPER, theme.ROSE)
    bar_ = re.sub(r'<a class="home".*?<strong>Clearance</strong></a>', lambda _: f'<span class="home">{sym}<strong>Clearance</strong></span>', bar_, count=1)
    more = "".join(f'<a href="{u}">{name}</a> ' for name, u in t["links"] if u.removeprefix("../") in front or u.startswith("https:")) if front else ""
    more = f'<p class="links">{more}</p>' if more else ""
    return (f'<!DOCTYPE html>\n<html lang="{t["lang"]}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(t["title"])}</title><meta name="description" content="{said(t["lede"])}"><meta name="theme-color" content="{theme.DEEP}"><link rel="icon" href="{theme.ICON}">'
            f'<style>{theme.css("../static/")}{CSS}</style><script>{theme.HEAD_JS}</script></head><body><a class="skip" href="#main">{t["skip"]}</a>{bar_}'
            f'<main id="main">{theme.top(t["h1"], said(t["lede"]), raw=f["rehearsal"])}{"".join(out)}</main>'
            f'<footer class="foot onred"><div class="in">{theme.symbol(theme.PAPER, theme.ROSE)}<p>{said(t["foot"])}</p>{more}</div></footer><script>{theme.RISE_JS}</script></body></html>\n')


def ledger(F: list[dict]) -> str:
    t = T["en"]
    out = ["# Attack ledger", "", "Written by `clearance.report` from the validator's archive. The attackers are ours and run on purpose.", ""]
    for f in reversed(F):
        out += [f"## RPI {f['n']}, {f['date']:%Y-%m-%d}{' (rehearsal on a private chain, shifted deadlines)' if f['rehearsal'] else ''}", "",
                f"{f['items']:,} decisions scored. Error is the mean per decision; lower is better.", "",
                "| Miner | What it does | Error | Outcome | Weight |", "|---|---|---|---|---|"]
        out += [f"| {md(called(m, 'en'))}{' (leader)' if m['head'] else ''} | {t['kind'].get(m['kind'], '')} | {m['error']:.3f}{f' ({since(m, t)})' if m['since'] else ''} "
                f"| {status(m, t)} (`{m['gate']}`) | {100 * m['weight']:.0f}% |" for m in f["miners"] if m["error"] is not None] + [""]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, help="directory written by clearance.bundle --archive")
    ap.add_argument("--miners", required=True, help="JSON: hotkey -> {name, kind}")
    ap.add_argument("--out", required=True)
    ap.add_argument("--data", default=None, help="a full gazette archive, for the names of the ten riskiest marks")
    ap.add_argument("--verify-url", default="")
    ap.add_argument("--netuid", type=int, default=None)
    a = ap.parse_args()
    meta = json.load(open(os.path.join(a.bundle, "bundle.json")))
    url = Path(os.path.abspath(a.bundle)).as_uri()
    copies = {k: f"{url}/{v}" for k, v in meta.get("mirror_copies", {}).items()}
    tables = os.path.join(a.bundle, "tables")
    dates = pd.read_parquet(os.path.join(tables, "issues.parquet")).set_index("n").date.astype(str).str[:10]
    recs, items, miners = load_archive(os.path.join(a.bundle, "archive")), load_items(tables), json.load(open(a.miners))
    if not recs:
        raise SystemExit("the bundle holds no scored issue yet")
    names = {}
    if a.data:
        last = int(recs[-1]["issue"])
        nm = pd.read_parquet(os.path.join(a.data, "tables", "items.parquet"), columns=["p", "name", "merit_n"], filters=[("merit_n", "==", last)])
        names = dict(zip(nm.p, nm.name))
    qi = QueueIndex(items)
    F = [facts(r, dates, items, qi, miners, copies, names if r is recs[-1] else {}, url) for r in recs]
    todo = () if F[-1]["rehearsal"] else tuple((int(n), d) for n, d in sorted(dates.items()) if n > F[-1]["n"])
    os.makedirs(a.out, exist_ok=True)      # first, or OUT/.. leads nowhere
    site = os.path.join(a.out, "..", "index.html")
    front = open(site, encoding="utf-8").read() if os.path.exists(site) else ""
    for fn, body in (("index.html", page("pt", F, a.verify_url, a.netuid, front, todo)), ("en.html", page("en", F, a.verify_url, a.netuid, front, todo)), ("LEDGER.md", ledger(F))):
        with open(os.path.join(a.out, fn), "w", encoding="utf-8") as fh:
            fh.write(body)
    print(json.dumps({"issues": [f["n"] for f in F], "out": a.out, "rehearsal": F[-1]["rehearsal"]}), flush=True)


if __name__ == "__main__":
    main()
