"""The Portuguese page, for trademark professionals: white paper, the look-up first, one cloth. Built by page/build.py.

page/lookup.py takes from here what its pages share with this one: the number field, the list of limits, the menu.
"""
from __future__ import annotations

# Nine places for nine digits: every place is as wide as a digit of the data font. Then the list of limits, and how a cloth comes down.
SHARED = """
.nine{--pad:.2em;display:grid;grid-template-columns:auto auto;justify-content:start;gap:14px}.nine label{grid-column:1/-1;font:600 1.06rem/1.2 var(--display)}
.nine input{font:600 var(--d)/1 var(--data);width:calc(9ch + 2*var(--pad));max-width:100%;padding:.14em var(--pad) .17em;color:var(--iron);caret-color:var(--brazil);border:0;border-radius:0;background:linear-gradient(90deg,transparent 11%,var(--iron) 0 89%,transparent 0) 0 100%/1ch max(3px,.024em) repeat-x content-box,var(--paper)}
.nine .btn{align-items:stretch}.nine .btn>span{font-size:clamp(1.06rem,1.9vw,1.9rem);padding:0 clamp(24px,2.6vw,46px)}
.nots>div{border-top:2px solid var(--iron);padding:18px 0 26px;display:grid;grid-template-columns:minmax(0,2fr) minmax(0,3fr);gap:6px 24px}.nots p{margin:0}.foot a{white-space:nowrap}@keyframes drop{from{transform:translateY(-101%)}}
@media(max-width:860px){.nine{grid-template-columns:auto;justify-items:start;--d:var(--full)!important;--full:calc((100vw - 2*var(--m))/6.1)}.nots>div{grid-template-columns:minmax(0,1fr)}}
"""

CSS = SHARED + """
.open{position:relative;padding:clamp(40px,6vw,96px) 0 0}.open .in{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));column-gap:24px}.open .in>*{grid-column:1/10}.open h1{font-size:clamp(2.35rem,4.9vw,5.3rem);margin-bottom:.45em}.open .lede{margin-bottom:1.5em}
.open .nine{--d:clamp(2.6rem,5.6vw,6rem)}.open .nine input{box-shadow:inset 0 0 0 2px var(--iron)}.said{margin:1em 0 0}
.hang{position:absolute;top:0;right:var(--edge);--edge:max(var(--m),calc(50vw - 800px + var(--m)));width:clamp(150px,16vw,270px)}.hang i{display:block;aspect-ratio:1/2;background:var(--deep) var(--cloth) 50% 100%/100%}.hang small{display:block;margin-top:14px;font-size:.84rem;line-height:1.35;color:var(--soft)}
.next{border-top:2px solid var(--iron);margin-top:clamp(36px,4.4vw,68px);padding-top:20px;display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:4px 24px}.next p{margin:0 0 .5em}.next .due{font:600 1.06rem/1.35 var(--display)}
html.js .hang i{animation:drop 1.2s var(--out) both}.hang{overflow:hidden}
@media(max-width:860px){.open .in>*{grid-column:1/-1}.open{padding-top:0}.hang{position:static;width:auto}.hang i{aspect-ratio:auto;height:44px;background-size:88px}.hang small{display:none}.open h1{margin-top:32px}.semanas table{min-width:540px}.next{grid-template-columns:minmax(0,1fr)}
.dez table,.dez thead,.dez tbody{display:block}.dez tr{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 20px;border-bottom:1px solid var(--line);padding:12px 0}.dez thead tr{border-bottom:2px solid var(--ink)}.dez th,.dez td{border:0;padding:0;text-align:left}.dez tr>:nth-child(2){grid-row:2}.dez tr>:nth-child(3){grid-area:1/2}.dez tr>:nth-child(4){grid-area:2/2}}
"""

GO = """(function(){var f=document.getElementById('ask'),n=document.getElementById('number'),no=document.getElementById('nine-no'),c=function(){return n.value.replace(/[\\s.\\-]/g,'')};
n.addEventListener('input',function(){if(c()!==n.value)n.value=c();no.hidden=true});f.addEventListener('submit',function(x){x.preventDefault();if(/^\\d{9}$/.test(c()))location.href='consulta.html#'+c();else{no.hidden=false;n.focus()}})})();"""


def nav(english: str, scored: bool, repo: str) -> list[tuple[str, str]]:
    return [("Início", "./"), ("Consultar um pedido", "consulta.html"), *([("Resultados", "../results/index.html")] if scored else []), ("Código", repo), ("English", english)]


def page(N: dict, L: dict, S: dict | None, F: list[dict], M: dict, B) -> str:
    """B is page/build.py: its helpers, dates and links are used here."""
    t, shown, due = N["blocked_by_tenth"], F[-1]["n"] if F else 2920, B.results_due("pt")
    live, soon = bool(F) and not F[-1]["rehearsal"], next((d for d in due if d["n"] > shown), due[-1])
    pc = lambda x, k=0: f"{100 * x:.{k}f}%".replace(".", ",")      # noqa: E731
    many = lambda x: f"{x:,}".replace(",", ".")      # noqa: E731
    look = [("Busca por nome idêntico", N["r0"]["any_of_ten"], pc(N["r0"]["any_of_ten"]))]
    if S:
        look.append(("Busca comum por semelhança", S["value"], pc(S["value"])))
    look.append(("Nosso modelo aberto", N["r1"]["any_of_ten"], pc(N["r1"]["any_of_ten"])))
    risk = [(x, v, f"{100 * v:.0f}") for x, v in (("Entre os 10% de maior risco", t[0]), (f"Em todas as {many(N['decisions'])} decisões", N["conflict_rate"]), ("Entre os 10% de menor risco", t[-1]))]
    seal = next(s for s in L["seals"] if s["week"] == B.FIRST_ISSUE and s["kind"] == "r1")      # the seal that static/cloth.svg draws
    y, m, d = seal["time"][:10].split("-")
    sheet = lambda title, text, tag="": f'<section class="sheet"><div class="in"><div class="side">{tag}<h2 data-rise>{title}</h2></div>{text}</div></section>'      # noqa: E731
    test = '<span class="tag replay">Teste com decisões passadas</span>'
    body = f"""<section class="open"><div class="hang"><i aria-hidden="true"></i><small>Cada tabela de estimativas gera um desenho único. Este é o da tabela que lacramos em {d}/{m}/{y}.</small></div><div class="in">
<h1>Quais pedidos de marca correm mais risco no INPI?</h1>
<p class="lede">Toda semana, estimamos o risco de que cada pedido próximo do exame seja indeferido ou sobrestado por causa de uma marca anterior. Também listamos as marcas com mais chance de serem citadas.</p>
<form class="nine" id="ask" action="consulta.html" autocomplete="off"><label for="number">Número do pedido, com 9 dígitos</label><input type="text" id="number" inputmode="numeric" maxlength="13"><button class="btn"><span>Consultar</span></button></form>
<div role="status"><p class="said" id="nine-no" hidden><strong>O número do pedido tem 9 dígitos.</strong></p></div>
<p class="said">Se já houve decisão, você vê a estimativa que tínhamos lacrado antes dela. Se o pedido ainda aguarda, você vê quando a decisão deve sair.</p>
<div class="next" id="next" data-shown="{shown}" data-due="{B.e(B.json.dumps(due))}">
<p>As estimativas são lacradas antes da decisão. Depois, a Revista da Propriedade Industrial (RPI) mostra se acertamos.</p>
<div><p class="due" id="nextline">{"Próximo resultado ao vivo" if live else "Primeiro resultado ao vivo"}: <span id="nextwhen">{soon["text"]}</span></p>
<p class="soft">{"Os números abaixo vêm de um teste com decisões passadas. Ainda não há resultado ao vivo." if not live else "Resultados ao vivo e testes com decisões passadas estão sempre identificados."}</p>
<p id="late" hidden><strong>Um resultado já deveria estar aqui e ainda não saiu.</strong> Os números abaixo são os últimos corretos.</p></div></div></div></section>
""" + sheet("O que conferir primeiro", f"""<p class="lede" data-rise>De cada 100 pedidos, quantos foram indeferidos ou sobrestados por causa de uma marca anterior?</p>
{B.bars(risk, 0.75)}<p>O teste usa {many(N["decisions"])} decisões sorteadas em dois anos. Ficaram de fora os pedidos com oposição e os indeferidos por outros motivos. O modelo só viu o que era público antes de cada decisão.</p>""", test) + sheet(
        "Quais marcas podem barrar o pedido?", f"""<p class="lede" data-rise>Quando o pedido foi barrado por uma marca anterior, com que frequência a marca citada pelo examinador estava entre as dez da nossa lista?</p>
{B.bars(look, 0.75)}<p>Em {pc(N["r1"]["first"])} dos casos, a marca citada estava em primeiro lugar. O modelo está no <a href="{B.REPO}">repositório</a> e serve de ponto de partida para quem quiser participar.</p>""", test) + sheet(
        "Dez decisões sorteadas", f"""<p>Um número aleatório público escolheu estes pedidos na RPI {N["examples"]["issue"]}. Nós não escolhemos os exemplos. Os três indeferidos tinham a marca citada na lista, mas isso foi sorte: a média é de {pc(N["r1"]["any_of_ten"])}.</p>
<div class="dez">{B.examples(N, "pt")}</div><p><a class="go" href="consulta.html">Consulte outro pedido pelo número</a></p>""", test) + (sheet(
        "Resultados semana a semana", f'<div class="semanas">{B.live_block(F, L, "pt", "../results/index.html")}</div>', '<span class="tag live">Ao vivo na rede de testes Bittensor</span>' if live else '<span class="tag replay">Ensaio em uma rede privada</span>') if F else "") + sheet(
        "Para que serve, e para que não serve", f"""<div class="nots">
<div><h3>Serve para ordenar o trabalho</h3><p>Conferir primeiro os 20% de maior risco encontra {pc(N["riskiest_fifth_finds"])} dos conflitos. Os outros {pc(1 - N["riskiest_fifth_finds"])} estão fora desse grupo.</p></div>
<div><h3>Não diz que a marca será indeferida</h3><p>Só {pc(N["above_half"], 1)} das estimativas passam de 50%. É estatística e não substitui a análise de um profissional.</p></div>
<div><h3>Não avalia marcas antes do depósito</h3><p>O teste mede pedidos já publicados e perto da decisão. Não sabemos o acerto no dia do depósito.</p></div>
<div><h3>Não cobre todos os pedidos</h3><p>Pedidos com oposição e pedidos ainda longe do exame não recebem estimativa própria.</p></div></div>""") + sheet(
        "Como garantimos que a estimativa veio antes", f"""<p>A cada semana, lacramos o arquivo com todas as estimativas: publicamos a sua impressão digital, um código de 64 caracteres. Se uma única linha mudasse depois, a impressão digital mudaria também. O tecido no alto desta página é o desenho de uma delas.</p>
<p>Quando a RPI publica as decisões, abrimos as linhas dos pedidos decididos, e qualquer pessoa pode conferir. As outras linhas continuam fechadas.</p>
<p>O programa e os resultados são públicos. <a href="../">Detalhes técnicos, em inglês</a></p>""") + f"<script>{GO}</script>"
    foot = f"""<p>Projeto de código aberto, feito com dados públicos do INPI e sem vínculo com o INPI. Mostramos os nomes das marcas, como saem na RPI, mas não quem são os titulares, nem o risco de pedidos ainda em andamento. Nunca cobramos nem procuramos titulares de marcas.</p>
<p>Encontrou um erro, ou algo sobre você? <a href="{B.REPO}/issues">Avise-nos</a>, e nós corrigimos ou retiramos.</p>
{B.LINKS_PT}"""
    return B.shell("pt-BR", "Clearance: estimativa de risco para pedidos de marca", "Estimativas de risco de indeferimento por marca anterior, lacradas antes da decisão e conferidas na RPI.",
                   nav("../", bool(F), B.REPO), body, foot, head=f"<style>{CSS}</style>", full=True, here="./")
