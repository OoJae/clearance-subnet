"""Evidence, for a reader who doubts us. Built by page/build.py.

Almost everything here is a replay, so it stands on raw cloth. The strong thing is one long seam through ten decisions
that nobody picked: what we forecast lies on the undyed cloth, what the gazette printed stands on the paper beside it.
Scored live weeks come first, and the page says by itself when they are weak.
"""
from __future__ import annotations

import html

from clearance import theme

e = html.escape
DRAND = "https://api.drand.sh/52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971/public/"
KIND = {"none": "Approved", "xix": "Refused over an earlier mark", "sob": "Suspended over an earlier mark"}
COUNT = ("None", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten")

# From docs/audit_results/protocol_replay_ledger.md and the README's table of the replay.
ATTACKS = [
    ["Copy the leader’s table on a second key", "Never beats the leader: 0 of 99 weekly tests"],
    ["Know every outcome of one large trademark firm in advance", "0 of 99"],
    ["Know every outcome in the largest goods class in advance", "0 of 99. Without the rule that leaves classes out, it would have passed 96"],
    ["Hide the rows it got wrong", "4,994 hidden rows got the worst score"],
    ["Seal after the decisions are out", "Every row rejected"],
    ["Use a different list of applications", "Every row rejected"],
    ["Always say “no conflict”", "Never beats the leader"],
    ["Enter late with equal skill", "0 of 99"]]

FOUND = [
    ('<a href="https://github.com/mryavascann/loophole">Loophole</a>', "Another subnet in this hackathon. It found that a leader could lose the crown to its own second key, again and again, and keep being paid. Since 25 December only the current leader is paid."),
    ("Swift Bot Labs", "They checked our scoring and found two holes. A leader that stopped sealing could keep the crown: since 26 December the owner’s baseline stays in the test. Knowing two goods classes in advance could win: since the same day the challenger’s two best classes are left out together.")]

CSS = """
.drawn{padding-top:0}.drawn .in{position:relative;padding-top:clamp(56px,7vw,112px);padding-bottom:clamp(30px,4vw,60px)}
.sheet .in>.hang{position:absolute;grid-column:1/6;grid-row:auto;inset:0 0 0 -60vw;border-top:10px solid var(--iron);background:var(--raw) url("static/raw.svg") 100% 0/clamp(420px,46vw,760px)}
.drawn .in>:not(.hang){position:relative}.sheet .in>.ten{grid-column:1/-1;margin-top:clamp(30px,4vw,60px)}
.ten,.ten thead,.ten tbody{display:block}.ten tr{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));column-gap:24px;align-items:center;border-top:2px solid var(--iron)}
.ten th,.ten td{border:0;padding:0;font-size:inherit;color:inherit}.ten thead th{padding:10px 0 12px;font:600 .92rem/1.25 var(--display);align-self:start}.ten tbody tr{min-height:clamp(84px,7.4vw,118px)}
.ten tr>:nth-child(1){grid-column:1/4}.ten tr>:nth-child(2){grid-column:4/6;text-align:right;padding-right:20px}.ten tr>:nth-child(3){grid-column:6/10}.ten tr>:nth-child(4){grid-column:10/13}
.ten tbody th{font:620 clamp(1.1rem,1.35vw,1.4rem)/1.12 var(--display);letter-spacing:-.012em}.ten tbody th small{display:block;font:500 .82rem/1.35 var(--data);letter-spacing:0;margin-top:6px}.ten small span{display:inline-block}
.ten .risk{font:640 clamp(2.5rem,4.5vw,4.7rem)/.9 var(--display);letter-spacing:-.045em}
.ten .said{font:400 clamp(1.2rem,1.75vw,1.8rem)/1.08 var(--display);letter-spacing:-.016em}.ten .hit .said{font-weight:700}
.ten .list{display:grid;grid-template-columns:repeat(10,1fr);gap:3px;max-width:200px;margin-top:9px}.ten .list i{height:10px;background:var(--rest)}.ten .list .at{background:var(--iron)}
.tenths{margin:30px 0 34px;position:relative}.tenths ol{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(10,minmax(0,1fr));gap:clamp(4px,.8vw,12px);border-top:6px solid var(--iron);height:clamp(250px,25vw,380px)}
.tenths i{display:block;height:calc(var(--v)/50*88%);background:var(--raw) url("static/raw.svg") calc(var(--i)/9*100%) 0/1000% auto}.tenths li b{display:block;font:640 clamp(1.05rem,1.7vw,1.7rem)/1 var(--display);letter-spacing:-.03em;margin-top:.35em}
.tenths p{display:flex;justify-content:space-between;gap:20px;max-width:none;margin:10px 0 0;font:500 .95rem/1.3 var(--display)}
.list-of{border-bottom:2px solid var(--iron)}.list-of>div{border-top:2px solid var(--iron);padding:20px 0 24px;display:grid;grid-template-columns:minmax(0,4fr) minmax(0,7fr);gap:8px 24px}.list-of p{margin:0}.list-of+p{margin-top:1.5em}
.sheet h3.on{margin:clamp(30px,3.4vw,52px) 0 .6em}
@media screen and (prefers-reduced-motion:no-preference){html.js .ten [data-rise]{transform:translateX(-30px)}html.js .ten [data-rise].seen{transform:none}}
@media(max-width:860px){.sheet .in>.hang{display:none}.ten{isolation:isolate}.ten::before{content:"";position:absolute;z-index:-1;inset:0 50% -30px -60vw;border-top:10px solid var(--iron);background:var(--raw) url("static/raw.svg") 100% 0/420px}.ten thead tr{border-top-width:10px}.ten thead th{padding:8px 0}.ten thead th:nth-child(n+2){padding-top:0}.ten thead th:nth-child(3){padding-top:8px}
.ten tr{grid-template-columns:repeat(2,minmax(0,1fr));column-gap:28px}.ten tbody tr{padding:14px 0 16px;align-items:start;row-gap:10px}
.ten tr>:nth-child(1),.ten tr>:nth-child(2){grid-column:1;text-align:left;padding-right:0}.ten tr>:nth-child(3),.ten tr>:nth-child(4){grid-column:2}.ten tr>:nth-child(3){grid-row:1}.ten tr>:nth-child(4){grid-row:2}
.list-of>div{grid-template-columns:minmax(0,1fr)}}
"""


def ten(N: dict, B) -> str:
    """The ten drawn decisions: the facts of build.examples(), with the seam between forecast and decision."""
    rows = []
    for i, r in enumerate(N["examples"]["rows"]):
        name = "(a person’s name)" if r["p"] in B.PERSON or not r["name"] else e(r["name"])
        blocked = r["kind"] != "none"
        where = "".join(f'<i{" class=at" if k == r["rank"] else ""}></i>' for k in range(1, 11))
        listed = (f'Yes, ranked {r["rank"]}' if r["rank"] else "No") + f'<span class="list" aria-hidden="true">{where}</span>' if blocked else '<span class="soft">Does not apply</span>'
        rows.append(f'<tr role="row"{" class=hit" if blocked else ""}><th scope="row" role="rowheader">{name}<small>{r["p"]}, <span>class {r["cls"]}</span></small></th><td role="cell" class="risk">{100 * r["risk"]:.0f}%</td>'
                    f'<td role="cell" class="said"><div data-rise>{KIND[r["kind"]]}</div></td><td role="cell"><div data-rise style="--i:1">{listed}</div></td></tr>')
    head = "".join(f'<th scope="col" role="columnheader">{h}</th>' for h in ("Application", "Forecast risk", "Decision", "Cited mark on our list?"))
    return f'<table class="ten" role="table" aria-label="Ten decisions drawn at random"><thead role="rowgroup"><tr role="row">{head}</tr></thead><tbody role="rowgroup">{"".join(rows)}</tbody></table>'


def luck(N: dict, B) -> str:
    """What the ten rows show, said against ourselves."""
    rows, mean = N["examples"]["rows"], B.p0(N["r1"]["any_of_ten"])
    hit = [r for r in rows if r["kind"] != "none"]
    found = sum(bool(r["rank"]) for r in hit)
    if not hit:
        return "None of the ten was blocked."
    said = (f"{COUNT[len(hit)]} of the ten were blocked, and a cited mark was on our list every time. That is luck: the average is {mean}." if found == len(hit) > 1 else
            f"{COUNT[len(hit)]} of the ten {'was' if len(hit) == 1 else 'were'} blocked, and a cited mark was on our list {found} times. The average is {mean}.")
    return said + (" The one that we rated riskiest was approved." if rows[0]["kind"] == "none" else "")


def verdict(W: list[dict]) -> str:
    """The latest live week in one paragraph, computed, so that a weak week is called weak without anybody's help."""
    lead, base = W[-1]["head_error"], W[-1]["base_error"]
    if lead is None or not base:
        return "The latest week has no error that can be compared."
    boss, less = next((m["kind"] for m in W[-1]["miners"] if m["head"]), ""), 1 - lead / base
    if boss == "owner":
        said = f"No miner has beaten a plain search for identical names yet. That search still leads, with an error of {lead:.3f}, and no miner is paid."
    else:
        said = f"In the latest week the leader{', our own model,' if boss == 'r1' else ''} had an average error of {lead:.3f}. Zero is perfect. A plain search for identical names had {base:.3f}. " + (
            "The leader was no better than that search. This is a weak result." if less <= 0 else
            f"The leader had only {100 * less:.1f}% less error. This is a weak result." if less < .03 else f"The leader had {100 * less:.0f}% less error.")
    few = {1: " One week is little evidence.", 2: " Two weeks are little evidence.", 3: " Three weeks are little evidence."}
    return said + few.get(len(W), "")


def body(N: dict, L: dict, S: dict | None, W: list[dict], M: dict, B) -> str:
    """W holds the live weeks only: a rehearsal is no evidence."""
    t, ex, blob = N["blocked_by_tenth"], N["examples"], f"{B.REPO}/blob/main"
    kinds = [m["kind"] for m in M.values()]
    ours, bad = sum(k != "miner" for k in kinds), sum(k in ("copy", "late", "none") for k in kinds)
    leads = bool(W) and any(m["head"] and m["kind"] == "r1" for m in W[-1]["miners"])
    p0, weeks = B.p0, N["issues"][1] - N["issues"][0] + 1

    live = f"""<section class="sheet" id="live"><div class="in"><div class="side"><span class="tag live">Live on Bittensor testnet, NetUID 756</span><h2 data-rise>Scored live</h2></div>
<p class="lede" data-rise>{verdict(W)}</p>{B.live_block(W, L, "en", "results/en.html")}<p class="soft">Lower is better. Every accuracy number below this line is a replay of past decisions.</p></div></section>""" if W else ""

    drawn = f"""<section class="sheet drawn" id="ten"{' style="margin-top:clamp(64px,9vw,150px)"' if W else ""}><div class="in"><i class="hang" aria-hidden="true"></i><div class="side"><h2 data-rise>Ten decisions, drawn at random</h2></div>
<p class="lede" data-rise>A public random number picked these from the last week of the replay, gazette issue {ex["issue"]}. What we forecast is on the cloth. What the government decided is on the paper.</p>
<p>{luck(N, B)}</p><p><a class="go" href="{DRAND}{ex["drand_round"]}">See the random number, drand round {ex["drand_round"]}</a></p>{ten(N, B)}</div></section>"""

    first = f"""<section class="sheet" id="accuracy"><div class="in"><div class="side"><span class="tag replay">Replay, not live results</span><h2 data-rise>Risk and outcome, tenth by tenth</h2></div>
<p class="lede" data-rise>We replayed {N["decisions"]:,} real decisions, {N["decisions"] // weeks} drawn at random from each of {weeks} weekly gazettes. The model saw only what was public before each decision. Then we sorted them by our risk, and cut them into ten equal parts.</p>
<div class="tenths" data-rise><ol aria-label="Refused or suspended over an earlier mark, of every 100, from the riskiest tenth to the safest">{"".join(f'<li><i style="--v:{100 * v:.1f};--i:{i}"></i><b>{100 * v:.0f}</b></li>' for i, v in enumerate(t))}</ol><p><span>Rated riskiest</span><span>Rated safest</span></p></div>
<p>The numbers say how many of every 100 were refused or suspended over an earlier mark: {100 * t[0]:.0f} in the riskiest tenth, {100 * t[-1]:.0f} in the safest, {100 * N["conflict_rate"]:.0f} among all {N["decisions"]:,}.</p>
<p>We counted approvals, and refusals and suspensions over an earlier mark. Opposed applications and refusals for other reasons are left out.</p>
<p>It rarely says “this will be refused”: only {100 * N["above_half"]:.1f}% of its forecasts are above 50%. Checking the riskiest fifth finds {p0(N["riskiest_fifth_finds"])} of all conflicts, so {p0(1 - N["riskiest_fifth_finds"])} are outside it.</p></div></section>"""

    look = [("Exact name search", N["r0"]["any_of_ten"], p0(N["r0"]["any_of_ten"]))] + ([("Ordinary similarity search", S["value"], p0(S["value"]))] if S else []) + [
        ("Our open model", N["r1"]["any_of_ten"], p0(N["r1"]["any_of_ten"]))]
    fair = f"""<h3 class="on">How we tested the similarity search</h3>
<p>It is our own test of a plain letter comparison: names that share the most three-letter pieces, inside the same goods class, among marks filed earlier. We ran it on {S["n"]:,} of these conflicts. On the same ones, our open model had {p0(S["open_model"]["any_of_ten"])} and exact names {p0(S["exact_name"]["any_of_ten"])}.</p>
<p>The {p0(S["value"])} flatters it: it left out ended marks with a status list that was made later. Without that help it had {p0(S["every_mark"]["any_of_ten"])}. <a href="{blob}/audit/similarity_baseline.py">Read the script</a></p>""" if S else ""
    names = f"""<section class="sheet" id="marks"><div class="in"><div class="side"><h2 data-rise>How often the cited mark was on our list</h2></div>
<p class="lede" data-rise>When an application was blocked, how often was a mark that the examiner cited among the ten we listed?</p>{B.bars(look, 1)}
<p>The cited mark was in first place in {p0(N["r1"]["first"])} of cases. The open model is in <a href="{blob}/clearance/miner/forecast_r1.py">our repository</a>, as a starting point for miners.</p>{fair}</div></section>"""

    D = [("Most rows carry a default", "In the table our model sealed for week 2920, 30% of the rows hold a forecast of their own. The other 70% carry one default probability and no marks, because they are opposed (19%, never scored) or were too far from a decision (51%). When the office decides one of those early, the default is graded, and that costs us."),
         ("Some listed marks are dead", "In that same table, 28% of the marks in first place had already lapsed or been refused for good. Examiners do not cite those. Leaving them out lowers the open model’s error by almost 3% in the replay, so it is a good first step for a new miner."),
         ("January tests short forecasts", "A decision can be graded on any of the last 12 weekly tables, but the first table is from 22 December. The January results test forecasts made one to three weeks ahead. They say nothing about accuracy at the time of filing."),
         ("Somebody could know early", "A person inside the trademark office could mine. The draw is our defence: early knowledge only improves the newest table, and once 12 tables exist, the draw picks that one for about 8% of the decisions. In January there are only one to three tables to draw from, so this defence is weak until March."),
         ("We run most of it", f'We own the only validator, and {COUNT[ours].lower()} of the {COUNT[len(kinds)].lower()} registered keys are ours. {COUNT[bad]} of those attack the subnet on purpose. You do not have to believe our scores: <a href="index.html#check">recompute them</a>. <a href="{blob}/docs/OWNER.md">What the owner can and cannot do</a>'),
         ("Our own model leads" if leads else "Our own model may lead", ("It leads today, so the weight goes to it." if leads else "If it wins the crown, the weight goes to it.") + " The chain burns miner pay for keys under the owner’s wallet" + (": after the first live score our model was credited, and its balance stayed at zero." if leads else ".") + " Any outsider with at least 3% less error takes the crown."),
         ("No firm uses it yet", f'We have not found anyone who has asked for a refusal forecast, and nobody has told us they would pay. We are offering free reports to Brazilian trademark firms to find out. We launch on mainnet only if firms use it: <a href="{blob}/docs/GO_TO_MARKET.md">our launch conditions</a>.')]
    doubts = f"""<section class="sheet" id="doubts"><div class="in"><div class="side"><h2 data-rise>What you should doubt</h2><p>These are the weak points we know of.</p></div>
<div class="list-of">{"".join(f"<div data-rise><h3>{h}</h3><p>{x}</p></div>" for h, x in D)}</div></div></section>"""

    seen = 'and the <a href="results/en.html">results page</a> shows how they did' if W else "and their results will appear with the first scored week"
    attacks = f"""<section class="sheet" id="attacks"><div class="in"><div class="side"><span class="tag replay">Replay of the full protocol, {weeks} weeks</span><h2 data-rise>What each attack achieved</h2></div>
{B.table(["Attack", "What happened"], ATTACKS)}<p>{COUNT[bad]} attackers also run live on testnet, {seen}.</p>
<h3 class="on">One attack still works</h3><p>A miner who knew three large classes in advance did win in our tests, in 5 of 8.</p>
<p>Two smaller limits: a newcomer can drop a bad first week by sealing it again after the deadline. And in our simulations, a leader’s second key kept out a miner who was only 3.5% better. All three are in <a href="{B.REPO}#design-decisions">the design notes</a>.</p></div></section>
<section class="sheet" id="credits"><div class="in"><div class="side"><h2 data-rise>Found by others, fixed before the first live score</h2></div>
<div class="list-of">{"".join(f"<div data-rise><h3>{who}</h3><p>{found}</p></div>" for who, found in FOUND)}</div>
<p>From the first live score on, the scoring rules stay as they are. If one ever has to change, we will first announce the gazette issue that it starts from.</p></div></section>"""
    return live + drawn + first + names + doubts + attacks


def page(N: dict, L: dict, S: dict | None, F: list[dict], M: dict, B) -> str:
    W = [f for f in F if not f["rehearsal"]]
    lede = "The live weeks come first. Every accuracy number after them is a replay of past decisions." if W else "No live week has been scored yet. Every accuracy number on this page is a replay of past decisions."
    return B.shell("en", "Clearance: evidence, and every doubt we have", "How often the forecasts were right in a replay of real decisions, ten of them drawn at random, and every weak point we know of.", B.nav_en(bool(F)),
                   theme.top(("Evidence,", "and every doubt we have."), lede, raw=True) + body(N, L, S, W, M, B), B.FOOT, head=f"<style>{CSS}</style>", full=True, here="evidence.html")
