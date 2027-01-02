"""Build the pitch deck: one HTML file, 16:9, arrow keys to move, prints to PDF one slide per page.

    python page/pitch.py --out OUT
"""
import argparse
import json
import os

from build import FIRST_ISSUE, REPO, bars, e, load, p0, results_due, scored, table

CSS = """
@page{size:1280px 720px;margin:0}*{box-sizing:border-box}html{scroll-snap-type:y mandatory;background:#dfe4dd}body{margin:0;color:#14211b;font:25px/1.42 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
section{width:1280px;height:720px;margin:0 auto 24px;padding:58px 78px 50px;background:#f7f8f5;position:relative;display:flex;flex-direction:column;justify-content:center;scroll-snap-align:center;overflow:hidden;break-after:page}
section.dark{background:#10251c;color:#eef5f0}h1,h2{text-wrap:balance}h1{font-size:74px;line-height:1.02;letter-spacing:-.032em;font-weight:750;margin:0 0 26px;max-width:17ch}h2{font-size:45px;line-height:1.1;letter-spacing:-.024em;margin:0 0 24px;max-width:26ch}
p{margin:0 0 16px;max-width:52ch}a{color:inherit}.soft{color:#56645c}.dark .soft{color:#a9bdb1}.tag{display:inline-block;align-self:flex-start;font-size:18px;font-weight:650;padding:3px 12px;border-radius:5px;margin:0 0 16px}.replay{background:#fdf0cf;color:#7a4e00}.live{background:#d9f0e4;color:#0d6b4a}
.n{position:absolute;right:34px;bottom:24px;font-size:17px;color:#7b877f}ul{margin:0;padding:0;list-style:none}li{padding:11px 0;border-top:1px solid #d5dbd3;max-width:64ch}li.k{display:grid;grid-template-columns:104px 1fr;max-width:72ch}
.two{display:grid;grid-template-columns:1fr 1fr;gap:58px;align-items:center}.row{background:#fff;border:1px solid #d5dbd3;border-radius:10px}.row div{padding:20px 26px}.row div+div{border-top:2px dashed #d5dbd3}.row small{display:block;color:#56645c;font-size:19px}.row b{font-size:29px;letter-spacing:-.01em}
.bars{display:grid;gap:14px;margin:12px 0 22px}.bars div{display:grid;grid-template-columns:330px 1fr 76px;gap:18px;align-items:center}.bars i{display:block;height:28px;background:#e3e8e1;border-radius:0 5px 5px 0}.bars i u{display:block;height:100%;background:#1f8a62;border-radius:0 5px 5px 0}.bars b{font-size:28px}
table{border-collapse:collapse;width:100%;font-size:22px}th{text-align:left;font-size:18px;color:#56645c;border-bottom:2px solid #14211b;padding:6px 20px 8px 0}td{border-bottom:1px solid #d5dbd3;padding:10px 20px 10px 0;vertical-align:top}td.n{position:static;font-size:22px;color:inherit;white-space:nowrap;font-variant-numeric:tabular-nums}
@media print{html{background:none}section{margin:0}}
"""
JS = """addEventListener('keydown',function(k){var d={ArrowRight:1,ArrowDown:1,' ':1,PageDown:1,ArrowLeft:-1,ArrowUp:-1,PageUp:-1}[k.key];if(!d)return;k.preventDefault();
var s=[].slice.call(document.querySelectorAll('section')),m=innerHeight/2,i=s.findIndex(function(x){var r=x.getBoundingClientRect();return r.top<=m&&r.bottom>=m});s[Math.max(0,Math.min(s.length-1,i+d))].scrollIntoView({behavior:'smooth',block:'center'})})"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--bundle", default=None, help="the public verify/ directory: its scored weeks replace \"to come\"")
    a = ap.parse_args()
    N, L, S = load("replay_numbers.json"), load("live.json"), load("similarity.json")
    t, ex = N["blocked_by_tenth"], next(r for r in N["examples"]["rows"] if r["rank"])
    seal = {(s["uid"], s["week"]): s for s in L["seals"]}
    F = [f for f in scored(a.bundle) if not f["rehearsal"] and f["head_error"] is not None and f["base_error"] is not None]
    due = {d["n"]: d["t"][:16].replace("T", " ") for d in results_due("en")}
    live = [[due.get(f["n"], ""), f'{"First live score" if f["n"] == FIRST_ISSUE else "Live score"}, gazette {f["n"]}: the leader’s error is {f["head_error"]:.3f}, exact name search {f["base_error"]:.3f}', "scored"] for f in F[-3:]]
    if not F:
        live = [["2027-01-02 03:00", f"First live score, gazette {FIRST_ISSUE}", "to come"], ["2027-01-09 and 16", "Second and third live scores", "to come"]]
    elif F[-1]["n"] + 1 in due:
        live.append([due[F[-1]["n"] + 1], f'Next live score, gazette {F[-1]["n"] + 1}', "to come"])
    look = [("Exact name search", N["r0"]["any_of_ten"], p0(N["r0"]["any_of_ten"]))]
    if S:
        look.append(("Ordinary similarity search", S["value"], p0(S["value"])))
    look.append(("Our open model", N["r1"]["any_of_ten"], p0(N["r1"]["any_of_ten"])))
    slides = [
        ("dark", """<h1>Trademark refusals, forecast before the decision and graded after it</h1><p>Clearance is a Bittensor subnet whose answer key is written by a government office.</p>
<p class="soft">Testnet NetUID 756. 2026 Bittensor Global Hackathon, Track 1. OoJae</p>"""),
        ("", """<h2>A trademark firm learns about a refusal when it is too late to prepare</h2><ul>
<li>Brazil refused 132,455 trademark applications in January to November 2026, 22% of its decisions.</li>
<li>An application waits about 17 months from filing to its first decision.</li>
<li>489 representatives file 100 or more applications a year. They find out which of their files were refused when the gazette comes out.</li></ul>"""),
        ("", f"""<div class="two"><div><h2>Which files to check first, and which mark will block them</h2><p>Each week, for the applications closest to a decision: the risk of a conflict, and the ten earlier marks the examiner is most likely to cite.</p>
<p class="soft">This row is from a replay of past decisions. A public random number picked the ten examples it comes from.</p></div><div class="row">
<div><small>One row of the weekly table</small><b>{e(ex["name"])}</b><small>Application {ex["p"]}, class {ex["cls"]}</small></div><div><small>Sealed before the decision</small><b>{100 * ex["risk"]:.0f}% risk of a conflict</b></div>
<div><small>Published in the gazette</small><b>Refused over an earlier mark</b><small>The cited mark was number {ex["rank"]} on our list</small></div></div></div>"""),
        ("", f"""<span class="tag replay">Replay of {N["decisions"]:,} decisions over two years</span><h2>It sorts the risk, and it names the marks</h2><p>How often applications were blocked by an earlier mark:</p>
{bars([("The 10% rated riskiest", t[0], p0(t[0])), ("All applications", N["conflict_rate"], p0(N["conflict_rate"])), ("The 10% rated safest", t[-1], p0(t[-1]))], 0.6)}
<p>When one was blocked, how often a cited mark was among the ten listed:</p>{bars(look, 0.6)}"""),
        ("", """<h2>Nobody in the subnet writes the answer key</h2><ul>
<li class="k"><b>Seal</b><span>Every miner’s weekly table is fingerprinted on chain by Saturday 03:00 UTC.</span></li><li class="k"><b>Draw</b><span>When the office decides a case, a public random beacon picks which of the last 12 tables is graded.</span></li>
<li class="k"><b>Reveal</b><span>The miner opens that one row and proves it was in the table. Hiding it gets the worst score.</span></li><li class="k"><b>Score</b><span>Honest probabilities and the best ranking give the lowest expected error.</span></li>
<li class="k"><b>Crown</b><span>A challenger needs 3% less error, and the lead must survive leaving out any large agent, any large applicant or its two best classes.</span></li></ul>"""),
        ("", f"""<span class="tag replay">Replay of the full protocol, 104 weeks</span><h2>Eight attacks, none crowned</h2>{table(["Attack", "Result"], [
["Copy the leader on a second key", "0 of 99 weekly tests won"], ["Know every outcome in the largest goods class in advance", "0 of 99. It would have passed 96 without our class rule"],
["Hide the rows it got wrong", "4,994 hidden rows got the worst score"], ["Seal after the decisions are out", "Every row rejected"]])}
<p style="margin-top:22px">Two outside teams then found three holes that we had missed. All three were fixed before the first live score.</p><p class="soft">Known limit: a miner who knows three large classes in advance won 5 of 8 tests.</p>"""),
        ("", """<h2>Why this belongs on Bittensor</h2><ul><li>Outsiders can beat us. The best model takes all the weight, whoever wrote it, and ours is only the first to beat. The open model in our repository is a starting point for miners.</li>
<li>Nobody has to trust us. The seals, the draw and the scores are public, and one command recomputes every weight.</li><li>The answer key is free and never ends: thousands of newly graded cases every Tuesday.</li>
<li>It runs on laptops. No GPU, for miners or for validators.</li></ul>"""),
        ("", f"""<span class="tag live">Live on testnet, NetUID 756</span><h2>What is on chain today</h2>{table(["When (UTC)", "What", "Block"], [
[seal[(0, 2920)]["time"], "The baseline seals week 2920", f'{seal[(0, 2920)]["block"]:,}'], [seal[(1, 2920)]["time"], "Our model seals week 2920", f'{seal[(1, 2920)]["block"]:,}'],
[seal[(5, 2920)]["time"], "The first outside miner seals (a swap with another hackathon team)", f'{seal[(5, 2920)]["block"]:,}'],
*live], (0, 2))}
<p class="soft" style="margin-top:22px">January tests forecasts made one to three weeks ahead. The full 12-week draw starts in March.</p>"""),
        ("", f"""<h2>First buyers: the 489 heavy filers</h2>{table(["", "What it does", "What it does not show"], [
["INPI’s own form", "Shows similar marks at filing, free", "A probability or a track record"], ["TrademarkIQ Signal", "Sells a risk score for Brazil", "We found no published test result"],
["Monitoring tools", "Send alerts from the gazette", "A forecast"]])}<p style="margin-top:26px">We test R$ 500 a month per firm. That price is our assumption. About 50 firms would cover the costs without emissions.</p>
<p>Five firms get an offer of a free report on 7 January. Nobody has told us yet that they would pay.</p>"""),
        ("", """<h2>What you should doubt</h2><ul><li>70% of the rows our model sealed for week 2920 carry a default, not a forecast of their own.</li><li>28% of its first-ranked marks had already lapsed or been refused for good.</li>
<li>We run the only validator and five of the eight registered keys.</li><li>We tested files close to a decision. We do not know how well this works on the day of filing.</li><li>One country, one office, one founder.</li></ul>"""),
        ("dark", f"""<h2>We launch on mainnet only if</h2><ul style="font-size:27px"><li style="border-color:#35503f">three firms sign a letter of interest, and one pays for a pilot</li><li style="border-color:#35503f">two miners we do not control beat the baseline</li>
<li style="border-color:#35503f">eight weeks of live scores are public</li><li style="border-color:#35503f">an outsider has tried to break the scoring rules</li></ul><p style="margin-top:34px">Until then we are looking for an outside validator, better miners and five pilot firms.</p><p class="soft"><a href="{REPO}">{REPO.removeprefix("https://")}</a></p>"""),
    ]
    body = "".join(f'<section class="{c}">{h}<span class="n">{i} / {len(slides)}</span></section>' for i, (c, h) in enumerate(slides, 1))
    with open(os.path.join(a.out, "pitch.html"), "w", encoding="utf-8") as fh:
        fh.write(f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=1280"><title>Clearance: pitch</title><style>{CSS}</style></head><body>{body}<script>{JS}</script></body></html>\n')
    print(json.dumps({"slides": len(slides), "similarity": bool(S)}))


if __name__ == "__main__":
    main()
