"""Build the project page: plain static files, no outside fonts, scripts or trackers.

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
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
REPO = "https://github.com/OoJae/clearance-subnet"
MIRROR = "https://github.com/OoJae/clearance-reveals"
RAW = "https://raw.githubusercontent.com/OoJae/clearance-reveals/main"
FIRST_TUESDAY, FIRST_ISSUE, LAST_SHOWN = datetime(2026, 12, 29, tzinfo=timezone.utc), 2921, 2924
PERSON = {"939884518"}      # examples whose mark is a person's name: the name is left out
WORDS = {3: "Three", 4: "Four", 5: "Five", 6: "Six", 7: "Seven", 8: "Eight"}
ICON = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='6' fill='%230d6b4a'/%3E%3Cpath d='M8 17l6 6 11-13' fill='none' stroke='%23fff' stroke-width='4'/%3E%3C/svg%3E"
e = html.escape

CSS = """
:root{color-scheme:light dark;--bg:#f7f8f5;--card:#fff;--ink:#14211b;--soft:#56645c;--line:#d5dbd3;--green:#0d6b4a;--bar:#1f8a62;--rest:#e3e8e1;--amber:#7a4e00;--amberbg:#fdf0cf;--livebg:#d9f0e4;--code:#eef1ec}
@media(prefers-color-scheme:dark){:root{--bg:#101613;--card:#18211c;--ink:#e9efea;--soft:#a3b0a8;--line:#2d3932;--green:#6fd0a6;--bar:#3fa67c;--rest:#26302a;--amber:#f2cf86;--amberbg:#3a2d10;--livebg:#16382a;--code:#1b2520}}
*{box-sizing:border-box}html{scroll-behavior:smooth}@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;-webkit-text-size-adjust:100%}
.in{max-width:1040px;margin:0 auto;padding:0 22px}a{color:var(--green);text-underline-offset:3px}a:focus-visible,summary:focus-visible{outline:3px solid var(--bar);outline-offset:3px;border-radius:3px}
header{border-bottom:1px solid var(--line)}header .in{display:flex;flex-wrap:wrap;gap:6px 22px;align-items:baseline;padding-top:16px;padding-bottom:16px;font-size:15px}
header strong{font-size:18px;letter-spacing:-.01em;margin-right:auto}header a{text-decoration:none}header a:hover{text-decoration:underline}
h1{font-size:clamp(31px,5.2vw,52px);line-height:1.06;letter-spacing:-.028em;font-weight:750;margin:0 0 20px;text-wrap:balance;max-width:19ch}
h2{font-size:clamp(23px,3vw,31px);line-height:1.15;letter-spacing:-.018em;margin:0 0 12px;text-wrap:balance}h3{font-size:18px;margin:0 0 6px}
p{margin:0 0 14px;max-width:66ch}.lede{font-size:19px;line-height:1.5}.soft{color:var(--soft)}section{padding:52px 0;border-top:1px solid var(--line)}.hero{padding:58px 0 50px;border:0}
.two{display:grid;grid-template-columns:minmax(0,1.12fr) minmax(0,.88fr);gap:46px;align-items:center}@media(max-width:820px){.two{grid-template-columns:minmax(0,1fr);gap:30px}}
.tag{display:inline-block;font-size:13px;font-weight:650;padding:2px 9px;border-radius:4px;margin:0 0 12px}.replay{background:var(--amberbg);color:var(--amber)}.live{background:var(--livebg);color:var(--green)}
.row{background:var(--card);border:1px solid var(--line);border-radius:8px;overflow:hidden}.row div{padding:15px 20px}.row div+div{border-top:1px dashed var(--line)}
.row small{display:block;color:var(--soft);font-size:13.5px}.row b{font-size:20px;letter-spacing:-.01em}.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.86em;overflow-wrap:anywhere}
.next{background:var(--card);border:1px solid var(--line);border-left:5px solid var(--bar);border-radius:6px;padding:16px 20px;margin-top:26px}.next p{margin:0;max-width:none}.next p+p{margin-top:4px}
.bars{display:grid;gap:12px;margin:18px 0 10px}.bars div{display:grid;grid-template-columns:minmax(0,230px) minmax(0,1fr) 62px;gap:14px;align-items:center}.bars i{display:block;height:20px;background:var(--rest);border-radius:0 4px 4px 0}
.bars i u{display:block;height:100%;background:var(--bar);border-radius:0 4px 4px 0}.bars b{font-variant-numeric:tabular-nums}@media(max-width:560px){.bars div{grid-template-columns:minmax(0,1fr) 56px}.bars span{grid-column:1/-1;margin-bottom:-8px}}
.wrap{overflow-x:auto;margin:14px 0 8px}table{border-collapse:collapse;width:100%;font-size:16px}th{text-align:left;font-size:14px;font-weight:650;color:var(--soft);border-bottom:1.5px solid var(--ink);padding:7px 16px 7px 0;vertical-align:bottom}
td{border-bottom:1px solid var(--line);padding:10px 16px 10px 0;vertical-align:top}td.n{font-variant-numeric:tabular-nums;white-space:nowrap}td small{display:block;color:var(--soft);font-size:14px}
ol.steps{list-style:none;margin:20px 0 0;padding:0;display:grid;gap:0}ol.steps li{display:grid;grid-template-columns:118px minmax(0,1fr);gap:20px;padding:14px 0;border-top:1px solid var(--line)}ol.steps li p{margin:0}ol.steps b{font-size:18px}
@media(max-width:560px){ol.steps li{grid-template-columns:minmax(0,1fr);gap:2px}}.doubts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:22px 40px;margin-top:20px}@media(max-width:760px){.doubts{grid-template-columns:minmax(0,1fr)}}.doubts p{margin:0}
pre{background:var(--code);border-radius:6px;padding:15px 17px;overflow-x:auto;font:14px/1.5 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;margin:14px 0}
footer{border-top:1px solid var(--line);padding:30px 0 60px;font-size:15px;color:var(--soft)}footer p{max-width:78ch}
"""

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


def shell(lang: str, title: str, desc: str, nav: list[tuple[str, str]], body: str, foot: str) -> str:
    return (f'<!DOCTYPE html>\n<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(title)}</title><meta name="description" content="{e(desc)}"><link rel="icon" href="{ICON}"><style>{CSS}</style></head><body>'
            f'<header><div class="in"><strong>Clearance</strong>{"".join(f"<a href={chr(34)}{u}{chr(34)}>{t}</a>" for t, u in nav)}</div></header>'
            f'<main class="in">{body}</main><footer><div class="in">{foot}</div></footer><script>{JS}</script></body></html>\n')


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


def en(N: dict, L: dict, S: dict | None, F: list[dict]) -> str:
    t, shown = N["blocked_by_tenth"], F[-1]["n"] if F else 2920
    ex = next(r for r in N["examples"]["rows"] if r["rank"])
    look = [("Exact name search", N["r0"]["any_of_ten"], p0(N["r0"]["any_of_ten"]))]
    if S:
        look.append(("Ordinary similarity search", S["value"], p0(S["value"])))
    look.append(("Our open model", N["r1"]["any_of_ten"], p0(N["r1"]["any_of_ten"])))
    outside = sum(s["kind"] == "miner" for s in L["seals"])
    body = f"""
<section class="hero"><div class="two"><div>
<h1>Trademark refusals, forecast before the decision and graded after it</h1>
<p class="lede">About 650,000 applications are waiting at Brazil’s trademark office. Every week, miners on this Bittensor subnet forecast which ones will clash with an earlier mark, and which marks the examiner will cite. They seal the forecasts on chain. Weeks later the official gazette publishes the decisions, and anyone can recompute the scores.</p>
<div class="next" id="next" data-shown="{shown}" data-due="{e(json.dumps(results_due("en")))}">
<p id="nextline"><strong>{"Next live result" if F else "First live result"}:</strong> <span id="nextwhen">{results_due("en")[0]["text"]}</span></p>
<p class="soft">{"No live week has been scored yet. Every accuracy number below is a replay of past decisions." if not F else "Live weeks and replayed weeks are labelled everywhere on this page."}</p>
<p id="late" hidden><strong>A result was due and is not here yet.</strong> The numbers below are the last good ones.</p></div>
</div><div class="row" role="img" aria-label="One forecast row, sealed and then opened">
<div><small>One row of the weekly table (replay, issue {N["examples"]["issue"]})</small><b>{e(ex["name"])}</b><small>Application {ex["p"]}, class {ex["cls"]}</small></div>
<div><small>Sealed before the decision</small><b>{100 * ex["risk"]:.0f}% risk of a conflict</b><small>and ten earlier marks, ranked</small></div>
<div><small>Published in the gazette</small><b>Refused over an earlier mark</b><small>The examiner cited a mark that was number {ex["rank"]} on our list</small></div></div></div></section>

<section id="accuracy"><span class="tag replay">Replay of two years, not live results</span><h2>It shows which applications to check first</h2>
<p>We replayed {N["decisions"]:,} real decisions from {N["issues"][1] - N["issues"][0] + 1} weekly gazettes. The model saw only what was public before each decision. This is how often applications were refused or suspended over an earlier mark:</p>
{bars([("The 10% rated riskiest", t[0], p0(t[0])), ("All applications", N["conflict_rate"], p0(N["conflict_rate"])), ("The 10% rated safest", t[-1], p0(t[-1]))], 0.6)}
<p>It rarely says “this will be refused”: only {100 * N["above_half"]:.1f}% of its forecasts are above 50%. Checking the riskiest fifth finds {p0(N["riskiest_fifth_finds"])} of all conflicts, so {p0(1 - N["riskiest_fifth_finds"])} are outside it.</p>
<h2 style="margin-top:42px">It names the marks that block them</h2>
<p>When an application was blocked, how often was a mark the examiner cited among the ten we listed?</p>
{bars(look, 0.75)}
<p>The cited mark was in first place in {p0(N["r1"]["first"])} of cases.{(" The similarity search is our own test of a plain letter comparison inside the same class, on " + format(S["n"], ",") + " of these conflicts.") if S else ""} The open model is in <a href="{REPO}/blob/main/clearance/miner/forecast_r1.py">our repository</a> as a starting point for miners.</p>
<h2 style="margin-top:42px">Ten decisions, drawn at random</h2>
<p>A public random number picked these from the last week of the replay (issue {N["examples"]["issue"]}, <a href="https://api.drand.sh/52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971/public/{N["examples"]["drand_round"]}">drand round {N["examples"]["drand_round"]}</a>). Three refusals with the cited mark on the list all three times is luck: the average is {p0(N["r1"]["any_of_ten"])}.</p>
{examples(N, "en")}</section>

<section id="doubts"><h2>What you should doubt</h2><p>These are the weak points we know of.</p><div class="doubts">
<div><h3>Most rows carry a default</h3><p>In the table our model sealed for week 2920, 30% of the rows hold a forecast of their own. The other 70% carry one default probability and no marks, because they are opposed (19%, never scored) or were too far from a decision (51%). When the office decides one of those early, the default is graded, and that costs us.</p></div>
<div><h3>Some listed marks are dead</h3><p>In that same table, 28% of the marks in first place had already lapsed or been refused for good. Examiners do not cite those. Leaving them out lowers the open model’s error by almost 3% in the replay, so it is a good first step for a new miner.</p></div>
<div><h3>January tests short forecasts</h3><p>A decision can be graded on any of the last 12 weekly tables, but the first table is from 22 December. The January results test forecasts made one to three weeks ahead. They say nothing about accuracy at the time of filing.</p></div>
<div><h3>We run most of it</h3><p>We own the only validator, and five of the eight registered keys are ours. Three of those attack the subnet on purpose. You do not have to believe our scores: <a href="#check">recompute them</a>. <a href="{REPO}/blob/main/docs/OWNER.md">What the owner can and cannot do</a></p></div>
<div><h3>Our own model may lead</h3><p>If it wins the crown, the weight goes to it. The chain burns miner pay for keys under the owner’s wallet, and we will publish what we see on chain. Any outsider with at least 3% less error takes the crown.</p></div>
<div><h3>No firm uses it yet</h3><p>We have not found anyone who has asked for a refusal forecast, and nobody has told us they would pay. We are offering free reports to Brazilian trademark firms to find out. We launch on mainnet only if firms use it: <a href="{REPO}/blob/main/docs/GO_TO_MARKET.md">our launch conditions</a>.</p></div></div></section>

<section id="how"><h2>Nobody in the subnet writes the answer key</h2><p>Government examiners decide. The gazette publishes. The forecasts are sealed first.</p><ol class="steps">
<li><b>Seal</b><p>Each miner builds a table with one row per waiting application. Only a fingerprint of the table (a Merkle root bound to the miner’s own key) goes on chain, by Saturday 03:00 UTC.</p></li>
<li><b>Draw</b><p>When the office decides an application, a public random beacon picks which of the last 12 weekly tables is graded for it. A miner has to keep every table good.</p></li>
<li><b>Reveal</b><p>The miner opens that one row and proves it was in the sealed table. A missing row gets the worst score, so hiding never helps.</p></li>
<li><b>Score</b><p>The error has two parts: how far off the probability was, and how high the cited marks were ranked. Honest numbers give the lowest expected error.</p></li>
<li><b>Crown</b><p>A challenger needs at least 3% less error than the leader. The lead must survive leaving out any large agent, any large applicant, or the challenger’s two best classes. The leader gets all the weight.</p></li></ol></section>

<section id="live"><span class="tag live">{"Live on Bittensor testnet, NetUID 756" if not (F and F[-1]["rehearsal"]) else "Rehearsal on a private chain"}</span><h2>{"Scored weeks" if F else "Week 2920 is sealed and waiting for its decisions"}</h2>
{"" if F else f'<p>{WORDS.get(len(L["seals"]), len(L["seals"]))} tables were sealed before the deadline of 26 December, 03:00 UTC. {"One comes" if outside == 1 else f"{outside} come"} from an outside miner, run by another hackathon team; we agreed to mine on each other’s subnets. The copier’s fingerprint is the same as our model’s, because it copied it: that seal fails.</p>'}
{live_block(F, L, "en", "results/en.html")}
<p class="soft">{f"Read from the chain at block {L['read_at_block']:,} ({L['read_at']} UTC). The late sealer waits for the gazette on purpose, so it is not in this list." if not F else ""}</p></section>

<section id="attacks"><span class="tag replay">Replay of the full protocol, 104 weeks</span><h2>Eight ways to cheat, none crowned</h2>{table(["Attack", "What happened"], [
["Copy the leader’s table on a second key", "Never beats the leader: 0 of 99 weekly tests"],
["Know one large agent’s outcomes in advance", "0 of 99"],
["Know every outcome in the largest goods class in advance", "0 of 99. Without the rule that leaves classes out, it would have passed 96"],
["Hide the rows it got wrong", "4,994 hidden rows got the worst score"],
["Seal after the decisions are out", "Every row rejected"],
["Use a different list of applications", "Every row rejected"],
["Always say “no conflict”", "Never beats the leader"],
["Enter late with equal skill", "0 of 99"]])}
<p>A miner who knew three large classes in advance did win in our tests, in 5 of 8. That limit is in <a href="{REPO}#design-decisions">the design notes</a>. Three attackers also run live on testnet{", and the <a href=" + chr(34) + "results/en.html" + chr(34) + ">results page</a> shows how they did" if F else ", and their live results will appear here"}.</p>
<h2 style="margin-top:42px">Found by other people, fixed before the first live score</h2>{table(["Who", "What they found", "What changed"], [
[f'<a href="https://github.com/mryavascann/loophole">Loophole</a>, another subnet in this hackathon', "A leader could lose the crown to its own second key, again and again, and keep being paid", "Only the current leader is paid (25 December)"],
["Swift Bot Labs", "A leader that stopped sealing could keep the crown", "The owner’s baseline stays in the test (26 December)"],
["Swift Bot Labs", "Knowing two goods classes in advance could win", "The challenger’s two best classes are left out together (26 December)"]])}
<p>From the first live score on, the scoring rules stay as they are. If one ever has to change, we will announce the gazette issue it starts from first.</p></section>

<section id="check"><h2>Check it yourself</h2><p><a href="lookup.html"><strong>Look up an application</strong></a> by its number: what we had sealed, next to what INPI decided. If it is still waiting, you see when a decision is likely.</p><p><a href="check.html"><strong>Try to change a sealed forecast</strong></a> in your browser: one digit is enough to break the proof.</p><p>For everything at once, on a Mac or Linux computer with git and <a href="https://docs.astral.sh/uv/getting-started/installation/">uv</a>, this downloads the public files, recomputes every score, the crown and the weights, and compares them with what the validator published.</p>
<pre>git clone {REPO} &amp;&amp; cd clearance-subnet
uv run --isolated --no-project --python 3.12 --with numpy --with pandas --with pyarrow \\
    python -m clearance.verify --url {RAW}/{"verify" if F and not F[-1]["rehearsal"] else "rehearsal-2919"}</pre>
<p>{"The last line must say <code>&quot;problems&quot;: 0</code>." if F and not F[-1]["rehearsal"] else "Until the first live issue is scored, this checks our last rehearsal, on a private chain. The last line must say <code>&quot;problems&quot;: 0</code>."}</p>
<p>Want to mine? The <a href="{REPO}/blob/main/docs/MINER.md">miner guide</a> goes from a 112 MB download to a tested forecaster in about half an hour, on a normal laptop.</p></section>"""
    foot = """<p>Built from public data of Brazil’s INPI, with no link to INPI. The forecasts are statistics, not legal advice. This site names no applicant and shows no risk for an application that is still waiting. We never contact trademark owners and never charge them.</p>
<p>Is something here wrong, or about you? <a href=""" + f'"{REPO}/issues">Open an issue</a> and we will correct it or take it down.</p>'
    return shell("en", "Clearance: sealed forecasts of trademark refusals", "A Bittensor subnet that forecasts Brazilian trademark refusals before the decision and is graded by the official gazette.",
                 [("Accuracy", "#accuracy"), ("Doubts", "#doubts"), ("Live", "#live"), ("Look up", "lookup.html"), ("Try the proof", "check.html"), ("Pitch", "pitch.html"), ("For judges", f"{REPO}/blob/main/docs/JUDGES.md"), ("Code", REPO), ("Português", "pt/")], body, foot)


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
    for fn, body in (("index.html", en(N, L, S, F)), ("pt/index.html", pt(N, L, S, F))):
        with open(os.path.join(a.out, fn), "w", encoding="utf-8") as fh:
            fh.write(body)
    print(json.dumps({"out": a.out, "scored": [f["n"] for f in F], "similarity": bool(S)}))


if __name__ == "__main__":
    main()
