"""Build the project page: plain static files, no outside fonts, scripts or trackers. The look is in clearance/theme.py.

    python page/build.py --out OUT [--bundle BUNDLE_DIR --results-url results/]

Reads page/replay_numbers.json (page/replay_numbers.py), page/live.json (page/live.py), page/miners.json and, if
present, page/similarity.json. With --bundle, a directory written by clearance.bundle --archive, the page also shows
the scored weeks. No number is typed into the text when a file has it.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, ".."), HERE]
from clearance import theme, weave  # noqa: E402
REPO = "https://github.com/OoJae/clearance-subnet"
MIRROR = "https://github.com/OoJae/clearance-reveals"
RAW = "https://raw.githubusercontent.com/OoJae/clearance-reveals/main"
FIRST_TUESDAY, FIRST_ISSUE, LAST_SHOWN = datetime(2026, 12, 29, tzinfo=timezone.utc), 2921, 2924
PERSON = {"939884518"}      # examples whose mark is a person's name: the name is left out
WORDS = {3: "Three", 4: "Four", 5: "Five", 6: "Six", 7: "Seven", 8: "Eight"}
e = html.escape

JS = """
(function(){var b=document.getElementById('next');if(!b)return;var due=JSON.parse(b.dataset.due),now=Date.now(),i=0;while(i<due.length&&Date.parse(due[i].t)<now)i++;
var late=i>0&&due[i-1].n>+b.dataset.shown&&now-Date.parse(due[i-1].t)>43200000;if(late){document.getElementById('late').hidden=false}
if(i<due.length){document.getElementById('nextwhen').textContent=due[i].text}else{document.getElementById('nextline').hidden=true}})();
"""


def load(name: str, default=None):
    p = os.path.join(HERE, name)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else default


def table(head: list[str], rows: list[list[str]], num: tuple[int, ...] = ()) -> str:
    return ('<div class="wrap"><table><thead><tr>' + "".join(f'<th scope="col">{h}</th>' for h in head) + "</tr></thead><tbody>" + "".join(
        "<tr>" + "".join(f'<td{" class=n" if i in num else ""}>{c}</td>' for i, c in enumerate(r)) + "</tr>" for r in rows) + "</tbody></table></div>")


def bars(rows: list[tuple[str, float, str]], full: float) -> str:
    return '<div class="bars">' + "".join(
        f'<div><span>{t}</span><i aria-hidden="true"><u style="width:{100 * v / full:.1f}%"></u></i><b>{s}</b></div>' for t, v, s in rows) + "</div>"


def results_due(lang: str) -> list[dict]:
    out, days = [], {"en": "%A %-d %B %Y, 03:00 UTC", "pt": "%d/%m/%Y"}
    for k in range(LAST_SHOWN - FIRST_ISSUE + 1):
        t = FIRST_TUESDAY + timedelta(days=7 * k + 4, hours=3)
        out.append({"n": FIRST_ISSUE + k, "t": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "text": t.strftime(days[lang])})
    return out


def nav_en(scored: bool) -> list[tuple[str, str]]:
    return [("How it works", "how.html"), ("Evidence", "evidence.html"), ("Doubts", "index.html#doubts"), ("Results", "results/en.html" if scored else "index.html#live"),
            ("Look up", "lookup.html"), ("For judges", f"{REPO}/blob/main/docs/JUDGES.md"), ("Português", "pt/")]


FOOT = f"""<p>Built from public data of Brazil’s INPI, with no link to INPI. The forecasts are statistics, not legal advice. This site names no applicant and shows no risk for an application that is still waiting. We never contact trademark owners and never charge them.</p>
<p>Is something here wrong, or about you? <a href="{REPO}/issues">Open an issue</a> and we will correct it or take it down.</p>
<p class="links"><a href="{REPO}">Code</a> <a href="{MIRROR}">Published reveals</a> <a href="{REPO}/blob/main/docs/MINER.md">Miner guide</a> <a href="pitch.html">Pitch</a> <a href="check.html">Try the proof</a></p>"""


def shell(lang: str, title: str, desc: str, nav: list[tuple[str, str]], body: str, foot: str, head: str = "", full: bool = False, here: str = "") -> str:
    """The skeleton of every page. The Portuguese pages lie one folder down, so their files are one step up."""
    up, pt_ = ("", False) if lang == "en" else ("../", True)
    bar = theme.rail("index.html" if not pt_ else "../pt/", nav, *(("Menu", "Hold still") if not pt_ else ("Menu", "Sem movimento")), here=here)
    return (f'<!DOCTYPE html>\n<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(title)}</title><meta name="description" content="{e(desc)}"><meta name="theme-color" content="{theme.DEEP}"><link rel="icon" href="{theme.ICON}">'
            f'<link rel="preload" href="{up}static/fonts/gabarito.woff2" as="font" type="font/woff2" crossorigin><style>{theme.css(up + "static/")}</style><script>{theme.HEAD_JS}</script>{head}</head><body>'
            f'<a class="skip" href="#main">{"Skip to the text" if not pt_ else "Ir para o texto"}</a>{bar}'
            f'<main id="main"{"" if full else " class=in"}>{body}</main><footer class="foot onred"><div class="in">{theme.symbol(theme.PAPER, theme.ROSE)}{foot}</div></footer><script>{JS}</script><script>{theme.RISE_JS}</script></body></html>\n')


def static(out: str):
    """The files that the pages load: fonts, the scene, its stills, and one repeat of a real cloth, dyed and raw."""
    to = os.path.join(out, "static")
    shutil.copytree(os.path.join(HERE, "static"), to, dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.mjs", ".*"))
    root = next(s["root"] for s in load("live.json")["seals"] if s["week"] == 2921 and s["kind"] == "r1")
    for name, dyed in (("cloth", True), ("raw", False)):
        art = weave.swatch(root, dyed=dyed).replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" width="208" height="208" ', 1)
        with open(os.path.join(to, name + ".svg"), "w", encoding="utf-8") as fh:
            fh.write(art)


def examples(N: dict, lang: str) -> str:
    word = {"en": {"none": "Not blocked", "xix": "Refused over an earlier mark", "sob": "Suspended over an earlier mark", "yes": "Yes, ranked {r}", "no": "No", "na": "Does not apply", "person": "(a person’s name)", "cls": "class"},
            "pt": {"none": "Sem conflito", "xix": "Indeferido por marca anterior", "sob": "Sobrestado por marca anterior", "yes": "Sim, em {r}º lugar", "no": "Não", "na": "Não se aplica", "person": "(nome de pessoa)", "cls": "classe"}}[lang]
    head = {"en": ["Application", "Forecast risk", "Decision", "Cited mark on our list?"], "pt": ["Pedido", "Risco previsto", "Decisão", "A marca citada estava na lista?"]}[lang]
    rows = []
    for r in N["examples"]["rows"]:
        name = word["person"] if r["p"] in PERSON or not r["name"] else e(r["name"])
        hit = word["na"] if r["kind"] == "none" else word["yes"].format(r=r["rank"]) if r["rank"] else word["no"]
        rows.append([f'{name}<small>{r["p"]}, {word["cls"]} {r["cls"]}</small>', f'{100 * r["risk"]:.0f}%', word[r["kind"]], hit])
    return table(head, rows, (1,))


def p0(x: float) -> str:
    return f"{100 * x:.0f}%"


def scored(bundle: str | None) -> list[dict]:
    """The scored issues of a published bundle, in the results page's own words (clearance.report.facts)."""
    if not bundle or not os.path.exists(os.path.join(bundle, "bundle.json")):
        return []
    import pandas as pd
    from clearance.report import facts
    from clearance.rpi.queue import QueueIndex, load_items
    from clearance.verify import load_archive
    url, meta = Path(os.path.abspath(bundle)).as_uri(), json.load(open(os.path.join(bundle, "bundle.json")))
    copies = {k: f"{url}/{v}" for k, v in meta.get("mirror_copies", {}).items()}
    tables = os.path.join(bundle, "tables")
    dates = pd.read_parquet(os.path.join(tables, "issues.parquet")).set_index("n").date.astype(str).str[:10]
    items = load_items(tables)
    return [facts(r, dates, items, QueueIndex(items), load("miners.json"), copies, {}, url) for r in load_archive(os.path.join(bundle, "archive"))]


def live_block(F: list[dict], L: dict, lang: str, results: str) -> str:
    M = load("miners.json")
    who = lambda hk: e(M.get(hk, {}).get("name", {}).get(lang, hk[:8]))      # noqa: E731
    if F:
        head = {"en": ["Gazette issue", "Decisions", "Leader", "Leader’s error", "Exact-name error"], "pt": ["RPI", "Decisões", "Melhor modelo", "Erro do melhor modelo", "Erro do nome idêntico"]}[lang]
        num = lambda x, k=0: (f"{x:,.{k}f}" if lang == "en" else f"{x:,.{k}f}".replace(",", "_").replace(".", ",").replace("_", "."))      # noqa: E731
        rows = [[str(f["n"]) + (" (rehearsal)" if f["rehearsal"] else ""), num(f["items"]), e(next((m["name"][lang] if isinstance(m["name"], dict) else m["name"] for m in f["miners"] if m["head"]), "")),
                 num(f["head_error"], 3) if f["head_error"] is not None else "", num(f["base_error"], 3) if f["base_error"] is not None else ""] for f in reversed(F)]
        more = {"en": "Every miner, every attack and the calibration of each week", "pt": "Todos os participantes e o acerto por faixa de risco"}[lang]
        return table(head, rows, (0, 1, 3, 4)) + f'<p><a href="{results}">{more}</a></p>'
    if lang == "pt":
        return ""
    rows = [[str(s["uid"]), who(s["hotkey"]) + f'<small class="mono">{s["hotkey"][:10]}…{s["hotkey"][-4:]}</small>', f'{s["block"]:,}', s["time"], f'<span class="mono">{s["root"][:16]}…</span>'] for s in L["seals"]]
    return table(["UID", "Who", "Block", "Sealed (UTC)", "Fingerprint on chain"], rows, (0, 2, 3))


def pt(N: dict, L: dict, S: dict | None, F: list[dict]) -> str:
    t, shown = N["blocked_by_tenth"], F[-1]["n"] if F else 2920
    pc = lambda x, k=0: f"{100 * x:.{k}f}%".replace(".", ",")      # noqa: E731
    look = [("Busca por nome idêntico", N["r0"]["any_of_ten"], pc(N["r0"]["any_of_ten"]))]
    if S:
        look.append(("Busca comum por semelhança", S["value"], pc(S["value"])))
    look.append(("Nosso modelo", N["r1"]["any_of_ten"], pc(N["r1"]["any_of_ten"])))
    body = f"""
<section class="hero"><div class="two"><div>
<h1>Quais pedidos de marca correm mais risco no INPI?</h1>
<p class="lede">Toda semana, estimamos o risco de cada pedido próximo do exame ser indeferido ou sobrestado por causa de uma marca anterior, e listamos as marcas com mais chance de serem citadas. As estimativas são registradas antes da decisão. Depois, a Revista da Propriedade Industrial (RPI) mostra se acertamos.</p>
<div class="next" id="next" data-shown="{shown}" data-due="{e(json.dumps(results_due("pt")))}">
<p id="nextline"><strong>{"Próximo resultado" if F else "Primeiro resultado ao vivo"}:</strong> <span id="nextwhen">{results_due("pt")[0]["text"]}</span></p>
<p class="soft">{"Os números abaixo vêm de um teste com decisões passadas. Ainda não há resultado ao vivo." if not F else "Resultados ao vivo e testes com decisões passadas estão sempre identificados."}</p>
<p id="late" hidden><strong>Um resultado já deveria estar aqui e ainda não saiu.</strong> Os números abaixo são os últimos corretos.</p></div>
</div><div class="row"><div><small>De cada 100 pedidos entre os 10% de maior risco</small><b>{100 * t[0]:.0f} foram indeferidos ou sobrestados</b></div>
<div><small>De cada 100 pedidos em geral</small><b>{100 * N["conflict_rate"]:.0f}</b></div><div><small>De cada 100 pedidos entre os 10% de menor risco</small><b>{100 * t[-1]:.0f}</b></div></div></div></section>

<section><span class="tag replay">Teste com {f'{N["decisions"]:,}'.replace(",", ".")} decisões de dois anos</span><h2>Quais marcas podem barrar o pedido?</h2>
<p>Quando o pedido foi barrado por uma marca anterior, com que frequência a marca citada pelo examinador estava entre as dez da nossa lista?</p>
{bars(look, 0.75)}
<p>Em {pc(N["r1"]["first"])} dos casos, a marca citada estava em primeiro lugar. O modelo público, no <a href="{REPO}">repositório</a>, é um ponto de partida para quem quiser participar.</p></section>

<section><h2>Dez decisões sorteadas</h2><p>Um número aleatório público escolheu estes pedidos na RPI {N["examples"]["issue"]}. Nós não escolhemos os exemplos. Os três indeferidos tinham a marca citada na lista, mas isso foi sorte: a média é de {pc(N["r1"]["any_of_ten"])}.</p>
<p><a href="consulta.html"><strong>Consulte outro pedido pelo número</strong></a>. Se ele ainda aguarda, você vê quando a decisão deve sair.</p>
{examples(N, "pt")}</section>
{f'<section><h2>Resultados semana a semana</h2>{live_block(F, L, "pt", "../results/index.html")}</section>' if F else ""}
<section><h2>Para que serve, e para que não serve</h2><div class="doubts">
<div><h3>Serve para ordenar o trabalho</h3><p>Conferir primeiro os 20% de maior risco encontra {pc(N["riskiest_fifth_finds"])} dos conflitos. Os outros {pc(1 - N["riskiest_fifth_finds"])} estão fora desse grupo.</p></div>
<div><h3>Não diz que a marca será indeferida</h3><p>Só {pc(N["above_half"], 1)} das estimativas passam de 50%. É estatística e não substitui a análise de um profissional.</p></div>
<div><h3>Não avalia marcas antes do depósito</h3><p>O teste mede pedidos já publicados e perto da decisão. Não sabemos o acerto no dia do depósito.</p></div>
<div><h3>Não cobre todos os pedidos</h3><p>Pedidos com oposição e pedidos ainda longe do exame não recebem estimativa própria.</p></div></div></section>

<section><h2>Como garantimos que a estimativa veio antes</h2><p>A cada semana, publicamos um código que identifica o arquivo com todas as estimativas. Se uma única linha mudasse depois, o código mudaria também. Quando a RPI publica as decisões, abrimos as linhas dos pedidos decididos, e qualquer pessoa pode conferir. As outras linhas continuam fechadas.</p>
<p>O programa e os resultados são públicos. <a href="../">Detalhes técnicos, em inglês</a></p></section>"""
    foot = f"""<p>Projeto de código aberto, feito com dados públicos do INPI e sem vínculo com o INPI. Não mostramos nomes de titulares nem o risco de pedidos ainda em andamento. Nunca cobramos nem procuramos titulares de marcas.</p>
<p>Encontrou um erro, ou algo sobre você? <a href="{REPO}/issues">Avise-nos</a>, e nós corrigimos ou retiramos.</p>"""
    return shell("pt-BR", "Clearance: estimativa de risco para pedidos de marca", "Estimativas de risco de indeferimento por marca anterior, registradas antes da decisão e conferidas na RPI.",
                 [("Consultar um pedido", "consulta.html"), ("English", "../"), ("Código", REPO)], body, foot)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--bundle", default=None)
    a = ap.parse_args()
    N, L, S = load("replay_numbers.json"), load("live.json"), load("similarity.json")
    F = scored(a.bundle)
    os.makedirs(os.path.join(a.out, "pt"), exist_ok=True)
    static(a.out)
    import home
    for fn, body in (("index.html", home.page(N, L, S, F, load("miners.json"), sys.modules[__name__])), ("pt/index.html", pt(N, L, S, F))):
        with open(os.path.join(a.out, fn), "w", encoding="utf-8") as fh:
            fh.write(body)
    print(json.dumps({"out": a.out, "scored": [f["n"] for f in F], "similarity": bool(S)}))


if __name__ == "__main__":
    main()
