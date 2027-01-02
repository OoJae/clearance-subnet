"""How it works, for a reader who does not know Bittensor. Built by page/build.py.

The strong thing is the way from a seal to its cloth, drawn from a real one: 64 digits, 256 cells, two mirrors. The cells
have the same size in every drawing, so that one can be followed from the digits to the cloth. The rest is on paper.
"""
from __future__ import annotations

import html
from datetime import datetime

from clearance import theme
from clearance.weave import FIGURE, GROUND, N as SIDE, cells, swatch

e = html.escape
LEAD = .97      # a challenger needs at least 3% less error than the leader (clearance/protocol/crown.py)

CSS = """
.thread{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));column-gap:24px;align-items:start;background:var(--raw);padding:22px clamp(18px,2vw,32px);border-top:10px solid var(--iron)}.thread>*{grid-column:span 3}.thread>.ranks{grid-column:span 7}.thread>.risk{grid-column:span 2}
.thread p{margin:0}.thread b{display:block;font:640 clamp(1.3rem,1.9vw,2rem)/1.1 var(--display);letter-spacing:-.02em}.thread small{display:block;font:500 .84rem/1.35 var(--data);margin-bottom:6px}
.ranks ol{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(10,minmax(0,1fr));gap:4px}.ranks li{border:2px solid var(--iron);font:600 .95rem/1 var(--display);padding:9px 0;text-align:center}
.root{font:400 min(2.22vw,2.2rem)/1.35 var(--data);overflow-wrap:anywhere;max-width:none;color:var(--soft);margin:clamp(20px,2.4vw,36px) 0 0;padding-top:16px;border-top:2px solid var(--iron)}
.root b{color:var(--iron)}.weave{display:grid;grid-template-columns:200fr 320fr 320fr;gap:26px clamp(20px,3.2vw,52px);margin-top:clamp(30px,3.6vw,56px)}.weave figure{margin:0}.weave svg{display:block;width:100%;height:auto}.weave figcaption{margin-top:18px;font-size:1rem;line-height:1.45;max-width:27em}.weave figcaption b{display:block;font:640 clamp(1.25rem,1.6vw,1.6rem)/1.1 var(--display);letter-spacing:-.014em;margin-bottom:.4em}
.weave text{font-family:var(--data)}
.steps{list-style:none;margin:0;padding:0;border-bottom:2px solid var(--iron)}.steps>li{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));column-gap:24px;border-top:2px solid var(--iron);padding:clamp(20px,2.2vw,34px) 0 clamp(16px,2vw,30px)}
.steps>li>h3{grid-column:1/6;font-size:clamp(1.7rem,2.7vw,2.9rem);letter-spacing:-.022em;line-height:1}.steps h3 small{display:block;font:500 .98rem/1.4 var(--data);letter-spacing:0;margin-top:.8em}.steps>li>div{grid-column:6/13}
.gap3{margin:28px 0 32px;font:600 1rem/1.3 var(--display)}.gap3 i{display:block;height:38px;background:var(--iron);margin-top:9px}.gap3 i+i{background:var(--weak);margin:0 0 9px;width:calc(var(--v)*1%)}
.outs{list-style:none;margin:20px 0 24px;padding:0;border-bottom:1px solid var(--line)}.outs li{border-top:1px solid var(--line);padding:11px 0}
@media(max-width:860px){.root{font-size:4.3vw}.thread{row-gap:16px}.thread>*{grid-column:1/8}.thread>.risk{grid-column:8/-1}.thread>.ranks{grid-column:1/-1}.steps>li>h3,.steps>li>div{grid-column:1/-1}.steps>li>h3{margin-bottom:14px}
.weave{grid-template-columns:repeat(2,minmax(0,1fr))}.weave figure:first-child{grid-column:1/-1}.weave figure:first-child svg{max-width:460px}}
"""


def squares(q: list[list[int]], c: int = 10) -> str:
    return "".join(f"M{c * x} {c * y}h{c}v{c}h-{c}z" for y, row in enumerate(q) for x, bit in enumerate(row) if bit)


def digits(root: str) -> str:
    """The 64 digits as sixteen lines of four, and beside each line its sixteen bits."""
    q, w = [row[:SIDE] for row in cells(root)[:SIDE]], 40
    text = "".join(f'<text x="0" y="{10 * y + 8.2}" font-size="9.6" font-weight="{700 if not y else 400}" fill="{theme.IRON if not y else theme.WEAK}">{root[4 * y:4 * y + 4]}</text>' for y in range(SIDE))
    first = "".join(f'<text x="{10 * x + 5}" y="7.9" font-size="8" text-anchor="middle" fill="{theme.PAPER}">{bit}</text>' for x, bit in enumerate(q[0]))
    return (f'<svg viewBox="0 0 {w + 160} 160" role="img" aria-label="The fingerprint as sixteen lines of four digits, next to a square of 16 by 16 cells">{text}'
            f'<g transform="translate({w} 0)"><path fill="{GROUND}" d="M0 0h160v160H0z"/><path fill="{FIGURE}" d="{squares(q)}"/>{first}</g></svg>')


def mirrored(root: str) -> str:
    """The square and its three reflections, with the two folds, and a frame around the first."""
    return (f'<svg viewBox="0 0 320 320" role="img" aria-label="The same square with its three mirror images"><path fill="{GROUND}" d="M0 0h320v320H0z"/><path fill="{FIGURE}" d="{squares(cells(root))}"/>'
            f'<path fill="{theme.PAPER}" d="M159 0h2v320h-2zM0 159h320v2H0z"/><path fill="none" stroke="{theme.IRON}" stroke-width="6" d="M3 3h154v154H3z"/></svg>')


def body(N: dict, L: dict, M: dict, B) -> str:
    seal = max((s for s in L["seals"] if s["kind"] == "r1"), key=lambda s: s["week"])
    root, ex, blob = seal["root"], next(r for r in N["examples"]["rows"] if r["rank"]), f"{B.REPO}/blob/main"
    when = f'{datetime.strptime(seal["time"], "%Y-%m-%d %H:%M"):%-d %B %Y, %H:%M}'
    line = "".join(map(str, cells(root)[0][:SIDE]))

    new = f"""<section class="sheet"><div class="in"><div class="side"><h2 data-rise>If Bittensor is new to you</h2></div>
<p class="lede" data-rise>Bittensor is a network of contests, called subnets. In each one, miners do a job, a validator scores them, and the chain pays by the scores.</p>
<p>The job here: forecast which trademark applications in Brazil will be blocked by an earlier mark, and by which one. We are subnet {L["netuid"]} on Bittensor’s test network, where the coin has no money value.</p></div></section>"""

    cloth = f"""<section class="sheet" id="cloth"><div class="in"><div class="side"><h2 data-rise>How a seal becomes a cloth</h2></div>
<p class="lede" data-rise>The pattern on a red cloth is a real seal, put on chain before the decisions. Undyed cloth marks everything else: a replay, a rehearsal on our private chain, or a week to come.</p>
<p>It starts with one row, like this one. It is from our replay, so it lies on undyed cloth.</p>
<div class="wideart"><div class="thread" data-rise><p><small>Application</small><b>{ex["p"]}</b></p><p class="risk"><small>Risk</small><b>{100 * ex["risk"]:.0f}%</b></p>
<div class="ranks"><small>Ten earlier marks, the most likely one first</small><ol aria-hidden="true">{"".join(f"<li>{k}</li>" for k in range(1, 11))}</ol></div></div></div>
<div style="margin-top:clamp(26px,3vw,46px)"><p>A table has one row for every waiting application: {seal["rows"]:,} in week {seal["week"]}. A hash function turns the whole table and the miner’s key into 64 digits, from 0 to f. That is the table’s fingerprint. Change one number in one row, and you get another fingerprint.</p>
<p>Only the fingerprint goes on chain. Our model’s table for week {seal["week"]} was sealed in block {seal["block"]:,}, on {when} UTC. Its rows stay closed until the office decides.</p></div>
<div class="wideart" style="margin-top:0"><p class="root"><b>{root[:4]}</b>{root[4:]}</p><div class="weave">
<figure data-rise>{digits(root)}<figcaption><b>Turn digits into cells</b>The first four digits, {root[:4]}, are {line} in bits. A 1 is a light cell, a 0 is a dark one. Sixteen lines fill the square.</figcaption></figure>
<figure data-rise style="--i:1">{mirrored(root)}<figcaption><b>Mirror the square</b>Once to the right, once down. Weavers call this a point repeat.</figcaption></figure>
<figure data-rise style="--i:2">{swatch(root, f"The finished cloth of our model’s table for week {seal['week']}")}<figcaption><b>Round the corners</b>We choose nothing. Another table gives another cloth, and two equal fingerprints give the same one.</figcaption></figure></div>
<div class="acts" style="margin-top:2.4rem">{theme.button("check.html", "Try to change a sealed forecast")}</div></div></div></section>"""

    S = [("Seal", "Every week, by Saturday 03:00 UTC", "<p>Each miner builds a table with one row per waiting application. Only its fingerprint, a Merkle root, goes on chain, so nobody can read the forecasts. The fingerprint is bound to the miner’s own key, so a copied seal fails.</p>"),
         ("Draw", "In a later week, Wednesday 12:00 UTC", "<p>The gazette comes out on Tuesday. The day after, a public random number, from the drand network, picks which of the last 12 weekly tables is graded for each decided application. Nobody knows it in advance, so a miner has to keep every table good. The first table is from 22 December, so the full draw of 12 starts in March.</p>"),
         ("Reveal", "By that Saturday, 03:00 UTC", "<p>The miner opens that one row and proves that it was in the sealed table. A missing row gets the worst score, so hiding never helps. Rows of undecided applications stay closed.</p>"),
         ("Score", "The same Saturday, after 03:00 UTC", "<p>The error has two parts: how far off the probability was, and how high the cited marks were ranked. Lower is better. If a miner’s address does not answer, the validator waits up to six hours for it.</p>"),
         ("Crown", "With the scores", "<p>A challenger needs at least 3% less error than the leader. The lead must survive leaving out any large trademark firm, any large applicant, or the challenger’s two best classes. The leader gets all the weight.</p>")]
    steps = f"""<section class="sheet" id="steps"><div class="in"><div class="side"><h2 data-rise>Five steps, every week</h2></div>
<p class="lede" data-rise>The table that is sealed this week is first graded on next week’s decisions.</p><p>When Tuesday is a holiday in Brazil, the gazette comes a day or two later, and all the times move with it.</p>
<div class="wideart"><ol class="steps">{"".join(f"<li data-rise><h3>{h}<small>{w}</small></h3><div>{x}</div></li>" for h, w, x in S)}</ol></div></div></section>"""

    three = f"""<section class="sheet" id="crown"><div class="in"><div class="side"><h2 data-rise>Win by 3%, or nothing changes</h2></div>
<p class="lede" data-rise>Between two good models, luck alone can decide a week. So a challenger must beat the leader clearly, and in more than one corner of the data.</p>
<div class="gap3" data-rise>The leader’s error<i aria-hidden="true"></i><i aria-hidden="true" style="--v:{100 * LEAD:.0f}"></i>The most that a challenger may have, drawn to scale</div>
<p>The lead must still be 3% after we leave out, one after the other:</p>
<ul class="outs"><li>each of the 20 largest trademark firms</li><li>each of the 20 largest applicants</li><li>each class of goods</li><li>the two classes in which the challenger gains most, together</li></ul>
<p>Somebody might know one firm’s or one class’s results early. That alone should not win the crown. Three large classes known in advance still can: <a href="evidence.html#attacks">see every attack</a>.</p>
<p>The test must also be sure that the lead is not luck, so a small lead can take several weeks to win. In 960 simulated tests between equally good miners, luck never won.</p></div></section>"""

    q, square = .3, lambda p: .3 * (1 - p) ** 2 + .7 * p ** 2
    says = [(f"Say {100 * p:.0f}%: {why}", square(p), f"{square(p):.2f}") for p, why in ((0, "“no conflict”"), (q, "the honest number"), (.6, "too worried"))]
    honest = f"""<section class="sheet" id="honest"><div class="in"><div class="side"><h2 data-rise>The honest number scores best</h2></div>
<p class="lede" data-rise>Imagine applications of which {100 * q:.0f} in every 100 get blocked. This is the average error for the probability, for three answers:</p>
{B.bars(says, .4)}<p>Lying in either direction costs more. The same is true for the order of the marks: the most likely one belongs first.</p>
<pre>error = (p − y)² + y × (1 − AP@10)</pre>
<p><code>p</code> is the risk that the miner gave, from 0 to 1. <code>y</code> is 1 for a conflict and 0 otherwise. <code>AP@10</code> is 1 when the cited marks head the list, and 0 when none of them is on it.</p></div></section>"""

    pay = f"""<section class="sheet" id="pay"><div class="in"><div class="side"><h2 data-rise>The leader gets everything</h2></div>
<p class="lede" data-rise>Weight decides who is paid. The leader has all of it until somebody beats it. Everyone else has none.</p>
<p>The race starts with our baseline, a plain search for identical names. While it leads, no miner is paid, and the chain gives the miners’ share to the validator, which is ours. The chain also burns miner pay for keys under the owner’s wallet: we read that in its code, and after the first live score our own model was credited while its balance stayed at zero.</p>
<p>On the test network none of this has money value. We launch on mainnet only if firms use it.</p></div></section>
<section class="sheet" id="start"><div class="in"><div class="side"><h2 data-rise>Start on a normal laptop</h2></div>
<p class="lede" data-rise>The miner guide goes from a 112 MB download to a tested forecaster in about half an hour. You need a Mac or a Linux computer with 16 GB of memory, and no GPU.</p>
<p>The data, the code and a working forecaster are public. A way to trick the scoring is as welcome as a better forecast.</p>
<div class="acts">{theme.button(f"{blob}/docs/MINER.md", "Start mining")}<a class="go" href="{B.REPO}#design-decisions">Why each rule is there</a></div></div></section>"""
    return new + cloth + steps + three + honest + pay


def page(N: dict, L: dict, S: dict | None, F: list[dict], M: dict, B) -> str:
    return B.shell("en", "Clearance: how it works", "How a forecast is sealed on chain, drawn, opened, scored against the government gazette and crowned, in plain words.", B.nav_en(bool(F)),
                   theme.top(("Nobody in the subnet", "writes the answer key."), "Government examiners decide. The gazette publishes. The forecasts are sealed first.") + body(N, L, M, B),
                   B.FOOT, head=f"<style>{CSS}</style>", full=True, here="how.html")
