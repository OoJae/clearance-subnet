"""The Portuguese page, for trademark professionals. Built by page/build.py."""


def page(N: dict, L: dict, S: dict | None, F: list[dict], M: dict, B) -> str:
    e, json, results_due, REPO, bars, examples, live_block, shell = B.e, B.json, B.results_due, B.REPO, B.bars, B.examples, B.live_block, B.shell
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
