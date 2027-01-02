"""The landing page: one story that scrolls, then the evidence on paper. Built by page/build.py.

Before a decision it is cloth, after it it is paper. The cloth is woven from real seals (clearance/weave.py): the left
one is our model's table of one week, the right one is the owner's baseline of the same week. Replay numbers stand on raw,
undyed cloth, because a replay was never sealed on chain. Without scripts, without WebGL or with reduced motion, every
chapter is a still picture with the same words.
"""
from __future__ import annotations

import html
import json
from datetime import datetime

import evidence
from clearance import theme
from clearance.theme import lines
from clearance.weave import swatch, threads

e = html.escape
STORY_WEEK, LEFT, RIGHT = 2921, "r1", "owner"      # the two seals of the scene, and of the stills made from it

CSS = """
.story{position:relative;margin-top:calc(var(--rail)*-1);color:var(--paper);background:var(--paper)}
.stage{display:none}.ch{position:relative;min-height:100svh;display:grid;isolation:isolate;overflow:clip}
.ch>picture{position:absolute;inset:0;z-index:-1}.ch>picture img{width:100%;height:100%;object-fit:cover;display:block}
.words{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));column-gap:24px;align-content:end;padding:calc(var(--rail) + 28px) var(--m) clamp(26px,5.5svh,64px);width:100%;max-width:1600px;margin:0 auto}
.words>*{grid-column:1/8}.words .lede{max-width:33em}.words h2{margin-bottom:.45em}.ink{color:var(--iron)}
.first h1{font-size:clamp(2.6rem,5.4vw,5.7rem);margin-bottom:.42em}.words{--off:max(0px,(100vw - 1600px)/2)}#nextwhen{display:inline-block}.one{white-space:nowrap}.first .slip{grid-column:auto;position:absolute;left:calc(67vw - var(--off));right:var(--m);bottom:clamp(26px,5.5svh,64px)}
.slip{background:var(--paper);color:var(--iron);padding:clamp(18px,1.9vw,30px);font-size:1rem}.slip p{margin:0 0 .6em}.slip p:last-child{margin:0}.slip b,.slip h3{font-family:var(--display)}.slip .big{font:640 clamp(1.5rem,2.1vw,2.3rem)/1.03 var(--display);letter-spacing:-.02em;margin:0 0 .5em;text-wrap:balance}
.space{align-content:center;justify-items:center;text-align:center}.space>*{grid-column:4/10}.space h2{max-width:9.5em}
.whole{align-content:center}.whole>*{grid-column:1/6}.seals{display:grid;grid-template-columns:repeat(var(--n,4),minmax(0,1fr));gap:12px;margin:18px 0 10px;padding:0;list-style:none}.seals small{display:block;font:500 .78rem/1.25 var(--data);margin-top:7px;letter-spacing:0}
.row1{align-content:center}.row1>*{grid-column:1/6}.words>.eye{grid-column:auto;position:absolute;left:calc(70.5vw - var(--off));top:50%;width:min(25vw,24rem);transform:translate(-50%,-50%);color:var(--iron);text-align:center}.eye p{font:640 clamp(1.25rem,1.9vw,2.1rem)/1.08 var(--display);letter-spacing:-.018em;margin:0 auto;max-width:11em;text-wrap:balance}
.pair{align-content:center;align-items:start;row-gap:20px}.pair>.slip{grid-column:1/7;padding:clamp(20px,2.6vw,42px)}.pair .big{font-size:clamp(1.7rem,3vw,3.1rem);max-width:12em}.pair>.slip+.slip{grid-column:7/13;margin-top:clamp(20px,14svh,150px)}.pair>.tag{grid-column:1/9;justify-self:start;margin:0}.pair .raw{background:#d8d5d0}.pair>.tag.replay{background:var(--paper)}
.crown>*{grid-column:1/7}.words>.strip{grid-column:auto;position:absolute;left:calc(62vw - var(--off));top:calc(var(--rail) + 22px);width:auto;color:var(--paper);padding-left:3.2vw;max-width:19em}.strip p{margin:0;font:500 .95rem/1.3 var(--display)}
.back{align-content:center}.back>*{grid-column:1/13}.back h2{font-size:clamp(2.5rem,5.4vw,6rem);margin-bottom:.55em}.back ul{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:24px clamp(24px,3.4vw,64px)}.back li{border-top:2px solid currentColor;padding-top:16px;font:620 clamp(1.45rem,2.1vw,2.3rem)/1.06 var(--display);letter-spacing:-.022em;text-wrap:balance}.back li small{display:block;font:400 clamp(1rem,1.1vw,1.16rem)/1.4 var(--text);letter-spacing:0;margin-top:.6em}
.end{min-height:40svh}
html.live .stage{display:block;position:sticky;top:0;height:100lvh;overflow:clip;z-index:0}html.live .stage picture,html.live .stage canvas{position:absolute;inset:0;width:100%;height:100%}html.live .stage img{width:100%;height:100%;object-fit:cover;display:block}
html.live .stage canvas{opacity:0;transition:opacity .7s linear}html.live .stage canvas.ready{opacity:1}
html.live .chapters{margin-top:-100lvh;position:relative;z-index:1}html.live .ch{height:78svh;min-height:0;overflow:visible;display:block;isolation:auto}html.live .ch.end{height:100svh}html.live .ch>picture{display:none}
html.live .words{position:fixed;inset:0;height:100svh;pointer-events:none}html.live .on .words a{pointer-events:auto}
html.live .words>*,html.live .eye,html.live .strip{opacity:0;transform:translateY(-14px);transition:opacity .26s linear,transform .3s var(--out)}
html.live .on .words>*{opacity:1;transform:none;transition:opacity .8s var(--out),transform .9s var(--out);transition-delay:calc(.12s + var(--i,0)*.08s)}
html.live .on .words>.eye{transform:translate(-50%,-50%);transition-delay:.5s}html.live .words>.eye{transform:translate(-50%,-40%)}
html.live .words>h1,html.live .words>h2{transform:none}html.live .ln>span{transform:translateY(108%);transition:transform .3s var(--out)}html.live .on .ln>span{transform:none;transition:transform 1.05s var(--out);transition-delay:calc(var(--l,0)*.09s)}
html.live .words{z-index:2}html.live .on .words{z-index:3}html:not(.live) .strip{display:none}html.live .story+.sheet{position:relative;z-index:4;margin-top:-34svh;padding-top:0}
@media(max-width:1020px){.whole>*,.row1>*{grid-column:1/7}}
@media(max-width:760px),(max-aspect-ratio:4/5){.words>*,.first .slip,.space>*,.whole>*,.row1>*,.pair>.slip,.pair>.slip+.slip,.crown>*,.back>*,.pair>.tag{grid-column:1/-1}.back ul{grid-template-columns:minmax(0,1fr);gap:16px}.back li{padding-top:12px}
.first .slip{position:static;margin:20px calc(var(--m)*-1) calc(clamp(26px,5.5svh,64px)*-1);padding:14px var(--m) 18px;font-size:.92rem}.first .slip .big{font-size:1.2rem;margin-bottom:.25em}.first .slip .soft{display:none}.words .lede{font-size:1.06rem}.first h1,.first .lede,.crown .lede,.crown h2,.crown .acts{max-width:74vw}.words .btn>span{padding:0 17px}.first .acts{margin-top:1rem;gap:8px 24px}
.first h1{font-size:clamp(2.6rem,1.8rem + 3.4vw,5.7rem)}.space>*{padding:0 17px 0 52px}.whole,.row1{align-content:end}.whole h2,.row1 h2{font-size:1.85rem}.whole p,.row1 p{font-size:1rem;line-height:1.42;margin-bottom:.6em}.whole .label{display:none}.seals{margin:8px 0 6px;gap:8px}.seals small{font-size:.68rem}
.words>.eye{left:50%;top:max(27.5%,calc(13.1% + 30vw));width:48vw}.eye p{font-size:1.14rem}.pair>.slip+.slip{margin-top:0}.pair{row-gap:12px}.words>.strip{left:auto;right:19vw;max-width:58vw;padding:0;text-align:right}}
@media(max-width:760px) and (max-height:830px){.whole p:not(:first-of-type),.whole .seals{display:none}.whole h2{padding-top:14px}}
@media(max-width:760px) and (max-height:760px){.first h1{font-size:2.05rem}.first .lede{font-size:1rem;line-height:1.38}.first .slip p:nth-of-type(2){display:none}.space>*{padding:0 22px 0 56px}}
@media(max-height:640px) and (min-width:761px){h1{font-size:clamp(2rem,9.5svh,4rem)}.words h2{font-size:clamp(1.7rem,8svh,3rem)}.words .lede{font-size:1.05rem}}
@media(max-height:560px),(max-width:760px) and (min-aspect-ratio:4/5){.ch{min-height:0;background:var(--paper)}.ch.onred{background:var(--deep)}.ch>picture,.ch.end,.words>.strip{display:none}.words{padding-top:44px;padding-bottom:44px}.words.first{padding-top:calc(var(--rail) + 28px)}.words>*,.words>.eye,.first .slip,.pair>.slip,.pair>.slip+.slip,.pair>.tag,.space>*{grid-column:1/-1;position:static;transform:none;width:auto;max-width:none;text-align:left;color:inherit;margin-right:0}.space{text-align:left;justify-items:start}.words .slip{color:var(--iron);padding:18px 20px;margin:18px 0 0}.whole .seals{max-width:480px}}
@media print{html.live .story+.sheet{margin-top:0;padding-top:clamp(30px,6vw,80px)}html .stage,.ch.end,.ch>picture,.words .acts{display:none!important}.story,html .chapters{margin:0!important}html .ch,html.live .ch{height:auto!important;min-height:0!important;color:var(--iron);break-inside:avoid;display:block!important}html .words,html.live .words{position:static!important;height:auto!important;display:block;padding:0 var(--m) 28px!important}html .words>*,html.live .words>*{position:static!important;opacity:1!important;transform:none!important;width:auto!important;max-width:none!important;margin:0 0 12px!important;color:var(--iron);text-align:left!important}html .ln>span{transform:none!important}.words .seals{max-width:420px!important}}
.hung{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:clamp(12px,3vw,48px);border-top:10px solid var(--iron);height:clamp(330px,46vw,640px)}.hung>div{position:relative}.hung i{display:block;height:calc(var(--v)/50*82%);background:#A19D96 url("static/raw.svg") 50% 0/clamp(150px,15vw,230px);box-shadow:0 14px 22px -14px rgb(42 19 32/.55);transform-origin:top}
.hung b{display:block;font:640 clamp(2.2rem,5.6vw,5.6rem)/.9 var(--display);letter-spacing:-.045em;margin-top:.22em}.hung span{display:block;font-size:.98rem;line-height:1.3;margin-top:.35em}
html.js .hung i[data-rise]{opacity:1;transform:scaleY(.04);transition:transform 1.1s var(--out);transition-delay:calc(var(--i)*.1s)}html.js .hung i.seen{transform:none}
.ways{display:grid;gap:0}.ways>div{border-top:2px solid var(--iron);padding:20px 0 30px;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:10px 28px;align-items:center}.ways p{margin:.3em 0 0}
.why{font:560 clamp(1.4rem,2.35vw,2.5rem)/1.2 var(--display);letter-spacing:-.018em;max-width:27em;text-wrap:pretty}.why+p{margin-top:1.2em}
@media(max-width:860px){.ways>div{grid-template-columns:minmax(0,1fr)}}
"""

GATE = """(function(d){var n=navigator,c=n.connection||{};if(matchMedia('(prefers-reduced-motion:reduce)').matches||innerHeight<(innerWidth<761?640:620)||c.saveData||(n.deviceMemory&&n.deviceMemory<3)||!window.ResizeObserver)return;
try{var g=document.createElement('canvas').getContext('webgl2',{failIfMajorPerformanceCaveat:true});if(!g)return;var x=g.getExtension('WEBGL_debug_renderer_info'),r=x?String(g.getParameter(x.UNMASKED_RENDERER_WEBGL)):'';if(/swiftshader|llvmpipe|basic render/i.test(r))return;d.classList.add('live');var l=g.getExtension('WEBGL_lose_context');if(l)l.loseContext()}catch(e){}})(document.documentElement)"""


def still(i: int, first: bool = False) -> str:
    """The chapter as a picture, made from the same scene by page/stills.mjs."""
    how = 'fetchpriority="high"' if first else 'loading="lazy"'
    return (f'<picture><source media="(max-aspect-ratio:4/5)" srcset="static/stills/{i}-tall.webp" width="780" height="1688">'
            f'<img src="static/stills/{i}-wide.webp" width="1600" height="1000" alt="" {how} decoding="async"></picture>')


def chapter(i: int, cls: str, body: str, ident: str = "", red: bool = True) -> str:
    return f'<section class="ch{" onred" if red else ""}"{f" id={ident}" if ident else ""}>{still(i, i == 0)}<div class="words {cls}">{body}</div></section>'


def seals(L: dict, week: int) -> list[dict]:
    return [s for s in L["seals"] if s["week"] == week]


def story_roots(L: dict) -> tuple[dict, dict]:
    by = {s["kind"]: s for s in seals(L, STORY_WEEK)}
    return by[LEFT], by[RIGHT]


def body(N: dict, L: dict, S: dict | None, F: list[dict], M: dict, B) -> str:
    """B is page/build.py: its helpers, dates and links are used here."""
    left, right = story_roots(L)
    shown, week = F[-1]["n"] if F else 2920, seals(L, STORY_WEEK)
    ex = next(r for r in N["examples"]["rows"] if r["rank"])
    warp, picks, rest = threads(left["rows"])
    if rest:
        raise SystemExit(f"the cloth of the story is {warp} x {picks} threads: a table of {left['rows']:,} rows does not fill it")
    name = lambda s: M.get(s["hotkey"], {}).get("name", {}).get("en", "Independent miner")      # noqa: E731
    same = [name(s) for s in week if s["root"] == left["root"] and s is not left]
    own = [s for s in week if s["kind"] != "miner"]      # the row has place for these; the others are counted in words
    theirs = len(week) - len(own)
    ours, keys = sum(m["kind"] != "miner" for m in M.values()), len(M)
    due = B.results_due("en")
    soon = next((d for d in due if d["n"] > shown), due[-1])      # a script picks by the clock; without one this stands
    live = bool(F) and not F[-1]["rehearsal"]
    gaz = "https://www.gov.br/inpi/pt-br/servicos/revista-da-propriedade-industrial"

    head = f"""<section class="ch onred" id="top">{still(0, True)}<div class="words first">
<h1>{lines("Sealed before", "the decision.", "Graded by the", "government gazette.")}</h1>
<p class="lede" style="--i:3">Every week, miners on this Bittensor subnet forecast which of about 650,000 trademark applications in Brazil will be blocked by an earlier mark. A fingerprint of the forecasts goes on chain first. Then the government decides.</p>
<div class="acts" style="--i:4">{theme.button("check.html", "Try to change a sealed forecast")}<a class="go" href="#accuracy">Skip to the evidence</a></div>
<div class="slip next" id="next" style="--i:6" data-shown="{shown}" data-due="{e(json.dumps(due))}"><p class="big">The answer key is printed every Tuesday.</p>
<p>By the trademark office itself, in Brazil’s <span lang="pt">Revista da Propriedade Industrial</span>. We have no link to the office and no say in its decisions.</p>
<p id="nextline"><b>{"Next live result" if live else "First live result"}:</b> <span id="nextwhen">{soon["text"]}</span></p>
<p class="soft">{"No live week has been scored yet. Every accuracy number on this site is a replay of past decisions." if not live else "Live weeks and replayed weeks are labelled everywhere on this site."}</p>
<p id="late" hidden><b>A result was due and is not here yet.</b> The numbers below are the last good ones.</p></div></div></section>"""

    ch = [
        chapter(1, "space ink", f"""<h2>{lines("This space is", "called clearance.")}</h2>
<p class="lede" style="--i:2">A new trademark must keep this distance from every earlier one. When it comes too close, the office refuses or suspends it. That happened in {B.p0(N["conflict_rate"])} of the decisions that we replayed.</p>""", red=False),
        chapter(2, "whole ink", f"""<h2>{lines("One cloth is one", "sealed table.")}</h2>
<p style="--i:2">Each miner fills one row for every waiting application: a risk, and up to ten earlier marks that the examiner may cite. In our table for week 2920, 70% of the rows hold one default risk. By Saturday 03:00 UTC, its fingerprint goes on chain. The pattern is that fingerprint: change one forecast and the cloth changes.</p>
<ul class="seals" style="--i:3;--n:{len(own)}">{"".join(f'<li>{swatch(s["root"], e(name(s)))}<small>{e(name(s))}</small></li>' for s in own)}</ul>
<p style="--i:4">{f"Two are the same: the copier copied our model. A seal is tied to its owner’s key, so the copy fails." if same else "Every one is different, because every table is."}{f" {B.WORDS[theirs]} more came from miners we do not run." if theirs > 1 else ""}</p>
<p class="label" style="--i:5">Week {STORY_WEEK}, our model. {left["rows"]:,} rows = {warp} × {picks} threads. Seal {left["root"][:12]}…</p>""", ident="how", red=False),
        chapter(3, "row1", f"""<h2>{lines("One crossing is", "one application.")}</h2>
<p class="lede" style="--i:2">When the office decides it, a public random number picks which of the last twelve tables is graded. The miner opens that one row and proves that it was in the sealed table.</p>
<p class="lede" style="--i:3">The rows of applications that are still waiting stay closed.</p><div class="eye" style="--i:5"><p>What was decided is printed in the gazette. Nobody in the subnet writes the answer key.</p></div>"""),
        chapter(4, "pair ink", f"""<span class="tag replay">Replay of a past decision. This cloth is not dyed, because it was never sealed.</span>
<div class="slip raw" style="--i:1"><p class="label">Our forecast</p><p class="big">{100 * ex["risk"]:.0f}% risk of a conflict, and ten earlier marks</p><p>{e(ex["name"])}, application {ex["p"]}, class {ex["cls"]}</p></div>
<div class="slip" style="--i:4"><p class="label">The gazette, issue {N["examples"]["issue"]}</p><p class="big">Refused over an earlier mark</p><p>The examiner cited a mark that was number {ex["rank"]} on our list. In the replay, one of the cited marks was among our ten in {B.p0(N["r1"]["any_of_ten"])} of conflicts.</p></div>""", red=False),
        chapter(5, "crown", f"""<h2>{lines("A challenger has to", "clear the leader", "by 3%.")}</h2>
<p class="lede" style="--i:3">With that much less error, a miner takes the crown and all the miners’ pay. With less, nothing changes hands. On testnet the coin has no money value. The data, the code and a working forecaster are public.</p>
<div class="acts" style="--i:4">{theme.button(f"{B.REPO}/blob/main/docs/MINER.md", "Start mining")}<a class="go" href="how.html">How the scoring works</a></div>
<div class="strip" style="--i:5"><p>The white strip is exactly 3% of your screen.</p></div>"""),
        chapter(6, "back", f"""<h2>{lines("Now look at the back.")}</h2>
<ul style="--i:2"><li>No firm uses it yet. <small>Nobody has told us that they would pay. We launch on mainnet only if firms use it.</small></li>
<li>We run the only validator, and {B.WORDS[ours].lower()} of the {B.WORDS[keys].lower()} registered keys. <small>Three of those attack the subnet on purpose. You can recompute every score yourself.</small></li>
<li>{"Every accuracy number so far is a replay." if not live else "Most accuracy numbers are a replay."} <small>{"The first live week has not been scored yet." if not live else ("Only one live week has been scored" if len(F) == 1 else "Live weeks are few so far") + ", and January only tests forecasts made one to three weeks ahead."}</small></li></ul>
<div class="acts" style="--i:4">{theme.button("evidence.html#doubts", "Everything you should doubt")}</div>""", ident="doubts"),
        f'<section class="ch end">{still(7)}</section>',
    ]
    data = json.dumps({"left": left["root"], "right": right["root"]})
    story = f'<div class="story"><div class="stage" aria-hidden="true">{still(0, True)}<canvas></canvas></div><div class="chapters">{head}{"".join(ch)}</div></div>'
    boot = (f"<script type=\"module\">const h=document.documentElement;if(h.classList.contains('live'))import('./static/story.js').then(m=>m.start(document.querySelector('.story'),{data}))"
            ".catch(()=>h.classList.remove('live'))</script>")

    t = N["blocked_by_tenth"]
    look = [("Exact name search", N["r0"]["any_of_ten"], B.p0(N["r0"]["any_of_ten"]))] + ([("Ordinary similarity search", S["value"], B.p0(S["value"]))] if S else []) + [
        ("Our open model", N["r1"]["any_of_ten"], B.p0(N["r1"]["any_of_ten"]))]
    accuracy = f"""<section class="sheet" id="accuracy"><div class="in"><div class="side"><span class="tag replay">Replay, not live results</span><h2 data-rise>It shows what to check first</h2></div>
<p class="lede" data-rise>We replayed {N["decisions"]:,} real decisions from {N["issues"][1] - N["issues"][0] + 1} weekly gazettes. The model saw only what was public before each decision. Of every 100 applications, this many were blocked by an earlier mark, which means refused or suspended:</p>
<div class="wideart"><div class="hung">{"".join(f'<div><i style="--v:{100 * v:.1f};--i:{i}" data-rise></i><b>{100 * v:.0f}</b><span>{x}</span></div>' for i, (x, v) in enumerate((("in the tenth that we rated riskiest", t[0]), (f"of all {N['decisions']:,}", N["conflict_rate"]), ("in the tenth that we rated safest", t[-1]))))}</div></div></div></section>
<section class="sheet"><div class="in"><div class="side"><span class="tag replay">The same replay</span><h2 data-rise>It lists the marks that may block them</h2></div>
<p data-rise>When an application was blocked, how often was a mark that the examiner cited among the ten we listed?</p>{B.bars(look, 1)}
<p>It rarely says “this will be refused”: only {100 * N["above_half"]:.1f}% of its forecasts are above 50%. Checking the riskiest fifth finds {B.p0(N["riskiest_fifth_finds"])} of all conflicts, so {B.p0(1 - N["riskiest_fifth_finds"])} are outside it.</p>
<p><a class="go" href="evidence.html">Ten random decisions, and every limit</a></p></div></section>"""

    if F:
        rows = B.live_block(F, L, "en", "results/en.html")
        said = f'<p class="lede" data-rise>{evidence.verdict([x for x in F if not x["rehearsal"]])}</p>' if live else ""
        livesec = f"""<section class="sheet" id="live"><div class="in"><div class="side"><span class="tag {"live" if live else "replay"}">{"Live on Bittensor testnet, NetUID 756" if live else "Rehearsal on a private chain"}</span><h2 data-rise>Scored weeks</h2></div>{said}{rows}</div></section>"""
    else:
        clock = lambda x: f'{datetime.strptime(x, "%Y-%m-%d %H:%M"):%-d %b, %H:%M} UTC'      # noqa: E731
        n, out = len(week), sum(s["kind"] == "miner" for s in seals(L, 2920))
        cards = "".join(f'<li data-rise style="--i:{i}">{swatch(s["root"], "")}<b>{e(name(s))}</b><small>UID {s["uid"]}<br>block {s["block"]:,}<br><span class="one">{clock(s["time"])}</span><br>{s["root"][:12]}…</small></li>' for i, s in enumerate(week))
        livesec = f"""<section class="sheet" id="live"><div class="in"><div class="side"><span class="tag live">Live on Bittensor testnet, NetUID 756</span><h2 data-rise>Sealed, and waiting for the gazette</h2></div>
<p class="lede" data-rise>Week {STORY_WEEK} is the second week on chain, after 2920. {B.WORDS[n]} tables are sealed for it so far. {"An outside miner also sealed" if out == 1 else f"{out} outside miners also sealed"} week 2920: another hackathon team. We agreed to mine on each other’s subnets.</p>
<div class="wideart"><ul class="weeks">{cards}</ul><p class="soft" style="margin-top:22px">Read from the chain at block {L["read_at_block"]:,} ({L["read_at"]} UTC). One of our test miners seals only after the gazette is out, to show that this fails. It is not here yet.</p></div></div></section>"""

    attacks = f"""<section class="sheet" id="attacks"><div class="in"><div class="side"><h2 data-rise>Eight attacks failed. One still works.</h2></div>
<p class="lede" data-rise>We attacked our own rules for 104 replayed weeks: copying, hiding wrong rows, sealing late, knowing one trademark firm’s results in advance. Three attackers also run live on testnet.</p>
<p>Two other teams found holes that we had missed, and we fixed them before the first live score: <a href="https://github.com/mryavascann/loophole">Loophole</a> and Swift Bot Labs. One attack still works: a miner who knew every result in three large classes of goods in advance won 5 of our 8 tests. Two smaller limits remain too.</p>
<p><a class="go" href="evidence.html#attacks">Every attack and what happened</a></p></div></section>"""

    url = f"{B.RAW}/{'verify' if live else 'rehearsal-2919'}"
    check = f"""<section class="sheet" id="check"><div class="in"><div class="side"><h2 data-rise>Do not take our word for it</h2></div><div class="ways">
<div data-rise><div><h3>Change one digit</h3><p>{"Open a real sealed row" if live else "Open a row from our last rehearsal"} in your browser and try to change it. The cloth no longer matches.</p></div>{theme.button("check.html", "Try the proof")}</div>
<div data-rise><div><h3>Look up an application</h3><p>{"What we had sealed" if live else "See it on a rehearsal: our row"}, next to what the office decided. For a waiting application we show no risk in public. A firm gets the list of its own applications in private, and we are offering the first reports free.</p></div>{theme.button("lookup.html", "Look up")}</div>
<div data-rise><div><h3>Recompute everything</h3><p>On a Mac or Linux computer with git and <a href="https://docs.astral.sh/uv/getting-started/installation/">uv</a>, this downloads the public files, recomputes every score, the crown and the weights, and compares them with what the validator published. {"" if live else "Until the first live week is scored, it checks our last rehearsal, on a private chain. "}The last line must say <code>&quot;problems&quot;: 0</code>.</p></div></div>
<pre style="margin-top:-14px">git clone {B.REPO} &amp;&amp; cd clearance-subnet
uv run --isolated --no-project --python 3.12 --with numpy --with pandas --with pyarrow \\
    python -m clearance.verify --url {url}</pre></div></div></section>
<section class="sheet"><div class="in"><div class="side"><h2 data-rise>Why cloth?</h2></div><p class="why" data-rise>The oldest English trademark case that we know of, from 1584, was about a cloth maker’s mark. Brazil is named after a wood that dyes cloth red. And for centuries, English cloth had to be inspected and sealed before it could be sold.</p></div></section>"""
    return story + accuracy + livesec + attacks + check + boot


def page(N: dict, L: dict, S: dict | None, F: list[dict], M: dict, B) -> str:
    return B.shell("en", "Clearance: sealed forecasts of trademark refusals", "A Bittensor subnet that forecasts Brazilian trademark refusals before the decision and is graded by the government gazette.",
                   B.nav_en(bool(F)), body(N, L, S, F, M, B), B.FOOT, head=f"<style>{CSS}</style><script>{GATE}</script>", full=True)
