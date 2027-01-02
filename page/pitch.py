"""Build the pitch deck: one HTML file, 16:9, arrow keys to move, prints to PDF one slide per page.

    python page/pitch.py --out OUT

Fonts and pictures come from OUT/static, which page/build.py writes. Dyed cloth stands only behind what is really on
chain; numbers of a replay stand on raw cloth or on paper.
"""
import argparse
import json
import os

from build import FIRST_ISSUE, REPO, WORDS, bars, e, load, p0, results_due, scored, table
from clearance import theme
from clearance.weave import swatch

CSS = """
@page{size:1280px 720px;margin:0}*{-webkit-print-color-adjust:exact;print-color-adjust:exact}html{scroll-snap-type:y mandatory;scroll-padding:0;background:var(--rest)}body{background:none;font-size:24px;line-height:1.42}
section{width:1280px;height:720px;margin:0 auto 24px;padding:62px 72px 64px;background:var(--paper);position:relative;isolation:isolate;display:flex;flex-direction:column;scroll-snap-align:center;overflow:hidden;break-after:page;break-inside:avoid}section:last-of-type{break-after:auto;margin-bottom:0}
section>img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;z-index:-1}.onred{color:var(--paper);background:var(--deep)}
h1{font-size:67px;line-height:1;max-width:9.4em;margin:0 0 26px}h2{font-size:50px;line-height:1.02;max-width:16.4em;margin:0 0 auto}p{margin:0 0 14px;max-width:54ch;text-wrap:pretty}a{color:inherit}.tag{position:absolute;right:72px;top:68px;font-size:17px;padding:7px 13px 7px 10px;margin:0}small,.small{font-size:19px;line-height:1.35}
.n{position:absolute;right:30px;bottom:22px;font:500 15px/1 var(--data);color:var(--soft)}.onred .n{color:inherit}.right~.n{color:var(--iron)}.right.onred~.n{color:var(--paper)}.first h1{margin-top:auto}ul{list-style:none;margin:0;padding:0}
.name{position:absolute;left:72px;top:52px;display:flex;align-items:center;gap:14px;font:640 34px/1 var(--display);letter-spacing:-.026em}.name svg{width:40px;height:40px}
.facts li{display:grid;grid-template-columns:var(--c,350px) minmax(0,1fr);gap:0 36px;align-items:center;border-top:2px solid var(--iron);padding:17px 0 19px}.facts b{font:640 84px/.95 var(--display);letter-spacing:-.045em}.facts.words b{font-size:30px;line-height:1.08;letter-spacing:-.018em}.facts.words li{align-items:baseline}
.half{width:500px;height:100%;display:flex;flex-direction:column}.half p:last-child{margin:0}.right{position:absolute;top:0;bottom:0;right:0;overflow:hidden;display:grid;align-content:center}.right>img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.slip{background:var(--paper);padding:26px 30px 28px;position:relative}.slip.raw{background:#d8d5d0}.slip p{margin:0;font-size:20px;line-height:1.35}.slip b{display:block;text-wrap:balance;font:640 38px/1.03 var(--display);letter-spacing:-.022em;margin:5px 0 9px}
.two{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:64px}.two>div>p:first-child{min-height:2.84em}.hung{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:22px;border-top:8px solid var(--iron);height:348px}.hung i{display:block;height:calc(var(--v)/50*212px);background:#A19D96 url("static/raw.svg") 50% 0/156px}.hung b{display:block;font:640 66px/.9 var(--display);letter-spacing:-.045em;margin-top:14px}.hung span{display:block;font-size:19px;line-height:1.25;margin-top:9px}
.bars{gap:20px;margin:0}.bars div{grid-template-columns:minmax(0,1fr) 84px;gap:5px 18px}.bars span{grid-column:1/-1}.bars i{height:40px}.bars b{font-size:44px;letter-spacing:-.03em}
.steps{--c:88px}.steps li:last-child{padding-bottom:0}.steps li{padding:11px 0 13px;font-size:20.5px;line-height:1.34;align-items:baseline;gap:0 18px}.steps b,.facts.steps b{font-size:24px;line-height:1.1;letter-spacing:-.012em}.eye{position:absolute;left:45.2%;top:50%;width:300px;transform:translate(-50%,-50%);text-align:center;font:640 31px/1.06 var(--display);letter-spacing:-.018em;margin:0;color:var(--iron);text-wrap:balance}
.wrap{margin:0;overflow:visible}table{font-size:23px;line-height:1.32}th{font-size:18px;padding:0 24px 10px 0}td{padding:13px 24px 14px 0}td:first-child{font:600 23px/1.25 var(--display);letter-spacing:-.008em;text-wrap:balance}td{text-wrap:pretty}.big table,.big td:first-child{font-size:27px}.big td{padding-block:17px 18px}.after{margin-top:28px;gap:48px}.after p{margin:0}
.cloths{display:grid;grid-template-columns:repeat(3,var(--w)) minmax(0,1fr);gap:22px}.cloths b{display:block;font:640 22px/1.12 var(--display);letter-spacing:-.012em;margin:14px 0 6px}.cloths small{display:block;font:500 15.5px/1.45 var(--data)}.due{margin-left:14px;display:grid;gap:10px;align-self:start;min-height:var(--w)}.due li{padding:10px 0 4px;font-size:19px;line-height:1.3;border-top:2px solid var(--iron)}.due li.raw{background:var(--raw);border:0;padding:14px 18px;display:grid;align-content:center}.due b{margin:2px 0 4px}
.back h2{font-size:76px}.back ul{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:26px 48px}.back li{border-top:2px solid;padding-top:14px;font:600 27px/1.16 var(--display);letter-spacing:-.014em;text-wrap:pretty}
.if .half{width:704px}.if li{border-top:2px solid;padding:15px 0 17px;font:600 29px/1.12 var(--display);letter-spacing:-.016em;text-wrap:balance}.if .tag{right:auto;left:52px;top:62px;background:var(--paper)}
@media print{html{background:none}body{zoom:1!important}main{padding:0!important}section{margin:0}}
"""
# On a screen the slide fills the window; on paper it keeps its own size.
JS = """(function(){var r=document.documentElement,s=[].slice.call(document.querySelectorAll('section'));function fit(){var z=Math.min(r.clientWidth/1280,innerHeight/720);document.body.style.zoom=z;document.querySelector('main').style.padding=(innerHeight>r.clientWidth?0:Math.max(0,(innerHeight/z-720)/2))+'px 0'}fit();addEventListener('resize',fit);
addEventListener('keydown',function(k){var d={ArrowRight:1,ArrowDown:1,' ':1,PageDown:1,ArrowLeft:-1,ArrowUp:-1,PageUp:-1}[k.key];if(!d||k.metaKey||k.ctrlKey||k.altKey)return;k.preventDefault();
var far=s.map(function(x){var q=x.getBoundingClientRect();return Math.abs(q.top+q.bottom-innerHeight)}),i=far.indexOf(Math.min.apply(null,far));s[Math.max(0,Math.min(s.length-1,i+d))].scrollIntoView({behavior:matchMedia('(prefers-reduced-motion:reduce)').matches?'auto':'smooth',block:'center'})})})();"""


def still(name: str, at: str = "50% 50%", cut: str = "wide") -> str:
    return f'<img src="static/stills/{name}-{cut}.webp" alt="" style="object-position:{at}">'


def facts(rows: list[tuple[str, str]], cls: str = "") -> str:
    return f'<ul class="facts {cls}">' + "".join(f"<li><b>{b}</b><span>{x}</span></li>" for b, x in rows) + "</ul>"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--bundle", default=None, help="the public verify/ directory: its scored weeks replace \"to come\"")
    a = ap.parse_args()
    N, L, S = load("replay_numbers.json"), load("live.json"), load("similarity.json")
    t, ex = N["blocked_by_tenth"], next(r for r in N["examples"]["rows"] if r["rank"])
    seal = {(s["uid"], s["week"]): s for s in L["seals"]}
    cloth = lambda uid, who: (lambda s: f'<div>{swatch(s["root"])}<b>{who}</b><small>{s["time"]} UTC<br>block {s["block"]:,}</small></div>')(seal[(uid, 2920)])      # noqa: E731
    F = [f for f in scored(a.bundle) if not f["rehearsal"] and f["head_error"] is not None and f["base_error"] is not None]
    due = {d["n"]: d["t"][:16].replace("T", " ") + " UTC" for d in results_due("en")}
    live = [[due.get(f["n"], ""), f'{"First live score" if f["n"] == FIRST_ISSUE else "Live score"}, gazette {f["n"]}', f'The leader’s error is {f["head_error"]:.3f}, exact name search {f["base_error"]:.3f}'] for f in F[-3:]]
    if not F:
        live = [["2027-01-02 03:00 UTC", f"First live score, gazette {FIRST_ISSUE}", ""], ["2027-01-09 and 16", "Second and third live scores", ""]]
    elif F[-1]["n"] + 1 in due:
        live.append([due[F[-1]["n"] + 1], f'Next live score, gazette {F[-1]["n"] + 1}', ""])
    w21 = [s["kind"] for s in L["seals"] if s["week"] == 2921]
    n21, out21 = (WORDS.get(n, str(n)) for n in (len(w21), w21.count("miner")))
    look = [("Exact name search", N["r0"]["any_of_ten"], p0(N["r0"]["any_of_ten"]))]
    if S:
        look.append(("Ordinary similarity search", S["value"], p0(S["value"])))
    look.append(("Our open model", N["r1"]["any_of_ten"], p0(N["r1"]["any_of_ten"])))
    slides = [
        ("onred first", f"""{still("0", "0 100%")}<div class="name">{theme.symbol(theme.PAPER, theme.ROSE)}Clearance</div><h1>Trademark refusals, forecast before the decision and graded after it</h1><p style="max-width:25em">A Bittensor subnet whose answer key is written by a government office.</p>
<p class="small" style="margin:0;max-width:none">Testnet NetUID 756. 2026 Bittensor Global Hackathon, Track 1. OoJae</p>"""),
        ("", "<h2>A trademark firm learns about a refusal when it is too late to prepare</h2>" + facts([
            ("132,455", "trademark applications were refused in Brazil in January to November 2026. That is 22% of all its decisions, for any reason."),
            ("17 months", "is about how long an application waits from filing to its first decision."),
            ("489", "representatives file 100 or more applications a year. They find out which of their files were refused when the gazette comes out.")])),
        ("", f"""<div class="half"><h2>Which files to check first, and which marks may block them</h2><p>Each week, for the applications closest to a decision: the risk of a conflict, and the ten earlier marks the examiner is most likely to cite.</p>
<p class="soft small">This row is from a replay of past decisions, so its cloth is not dyed. A public random number picked the ten examples it comes from.</p></div>
<div class="right" style="width:620px">{still("raw", cut="tall")}<div class="slip raw" style="margin:0 96px 0 48px"><p>Our forecast, one row of the weekly table</p><b>{100 * ex["risk"]:.0f}% risk of a conflict</b><p>{e(ex["name"])}<br>Application {ex["p"]}, class {ex["cls"]}</p></div>
<div class="slip" style="margin:28px 48px 0 96px"><p>Published in the gazette</p><b>Refused over an earlier mark</b><p>The cited mark was number {ex["rank"]} on our list</p></div></div>"""),
        ("", f"""<span class="tag replay">Replay of {N["decisions"]:,} decisions over two years</span><h2>It sorts the risk, and<br>it lists the marks</h2><div class="two"><div><p>Of every 100 applications, this many were blocked by an earlier mark, which means refused or suspended:</p>
<div class="hung">{"".join(f'<div><i style="--v:{100 * v:.1f}"></i><b>{100 * v:.0f}</b><span>{x}</span></div>' for x, v in (("in the 10% rated riskiest", t[0]), (f"of all {N['decisions']:,}", N["conflict_rate"]), ("in the 10% rated safest", t[-1])))}</div></div>
<div><p>When one was blocked, how often a cited mark was among the ten listed:</p>{bars(look, 1)}</div></div>"""),
        ("", """<div class="half" style="width:560px"><h2 style="font-size:46px">Nobody in the subnet writes the answer key</h2>""" + facts([
            ("Seal", "Every miner’s weekly table is fingerprinted on chain by Saturday 03:00 UTC."), ("Draw", "When the office decides a case, a public random beacon picks which of the last 12 tables is graded."),
            ("Reveal", "The miner opens that one row and proves it was in the table. Hiding it gets the worst score."), ("Score", "Honest probabilities and the best ranking give the lowest expected error."),
            ("Crown", "A challenger needs 3% less error, and the lead must survive leaving out any large trademark firm, any large applicant or its two best classes.")], "steps")
         + f"""</div><div class="right onred" style="width:600px">{still("3", "98% 50%")}<p class="eye">What was decided is printed in the gazette</p></div>"""),
        ("", f"""<span class="tag replay">Replay of the full protocol, 104 weeks</span><h2>Eight attacks failed. One still works.</h2>{table(["Attack", "Result"], [
["Copy the leader on a second key", "0 of 99 weekly tests won"], ["Know every outcome in the largest goods class in advance", "0 of 99. It would have passed 96 without our class rule"],
["Hide the rows it got wrong", "4,994 hidden rows got the worst score"], ["Seal after the decisions are out", "Every row rejected"]])}
<div class="two after"><p>Two outside teams then found three holes that we had missed. All three were fixed before the first live score.</p><p><b>What still works:</b> a miner who knew every result in three large classes in advance won 5 of our 8 tests.</p></div>"""),
        ("", "<h2>Why this belongs on Bittensor</h2>" + facts([
            ("Outsiders can beat us.", "The best model takes all the weight, whoever wrote it, and ours is only the first to beat. The open model in our repository is a starting point for miners."),
            ("Nobody has to trust us.", "The seals, the draw and the scores are public, and one command recomputes every weight."),
            ("The answer key is free and never ends.", "Thousands of newly graded cases come out every Tuesday."), ("It runs on laptops.", "No GPU, for miners or for validators.")], "words")),
        ("", f"""<span class="tag live">Live on testnet, NetUID 756</span><h2>The first seals on chain</h2><div class="cloths" style="--w:{236 if len(live) < 3 else 196}px">{cloth(0, "The baseline seals week 2920")}{cloth(1, "Our model seals week 2920")}{cloth(5, "The first outside miner seals week 2920")}
<ul class="due">{"".join(f'<li{"" if x else " class=raw"}><small>{w}</small><b>{what}</b>{x or "to come"}</li>' for w, what, x in live)}</ul></div>
<p class="small soft" style="margin:22px 0 0;max-width:none">{n21} tables were sealed for week 2921, {out21.lower()} of them by miners that we do not run. Two of those are swaps with other hackathon teams. January tests forecasts made one to three weeks ahead. The full 12-week draw starts in March.</p>"""),
        ("big", f"""<h2>First buyers: the 489 heavy filers</h2>{table(["", "What it does", "What it does not show"], [
["INPI’s own form", "Shows similar marks at filing, free", "A probability or a track record"], ["TrademarkIQ Signal", "Sells a risk score for Brazil, and says that it was tested on past decisions", "We found no published result"],
["Monitoring tools", "Send alerts from the gazette", "A forecast"]])}<div class="two after"><p>We test R$ 500 a month per firm. That price is our assumption. About 50 firms would cover the costs without emissions.</p>
<p>Five firms get an offer of a free report on 7 January. <b>Nobody has told us yet that they would pay.</b></p></div>"""),
        ("onred back", f"""{still("6")}<h2>What you should doubt</h2><ul><li>70% of the rows our model sealed for week 2920 carry a default, not a forecast of their own.</li><li>28% of its first-ranked marks had already lapsed or been refused for good.</li>
<li>We run the only validator and five of the eight registered keys.</li><li>We tested files close to a decision. We do not know how well this works on the day of filing.</li><li>One country, one office, one founder.</li></ul>"""),
        ("if", f"""<div class="half"><h2>We launch on mainnet only if</h2><ul><li>three firms sign a letter of interest, and one pays for a pilot</li><li>two miners we do not control beat the baseline</li>
<li>eight weeks of live scores are public</li><li>an outside reviewer has tried to break the final scoring rules</li></ul><p style="margin:20px 0 8px">Until then we are looking for an outside validator, better miners and five pilot firms.</p><p style="margin:0"><a href="{REPO}">{REPO.removeprefix("https://")}</a></p></div>
<div class="right" style="width:432px">{still("raw", cut="tall")}<span class="tag replay">Still to come</span></div>"""),
    ]
    body = "".join(f'<section class="{c}">{h}<span class="n">{i} / {len(slides)}</span></section>' for i, (c, h) in enumerate(slides, 1))
    with open(os.path.join(a.out, "pitch.html"), "w", encoding="utf-8") as fh:
        fh.write(f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=1280"><title>Clearance: pitch</title><link rel="icon" href="{theme.ICON}"><style>{theme.css("static/")}{CSS}</style></head><body><main>{body}</main><script>{JS}</script></body></html>\n')
    print(json.dumps({"slides": len(slides), "similarity": bool(S)}))


if __name__ == "__main__":
    main()
