"""The look of every Clearance page: colours, type, the symbol, and the parts that all pages share.

Before a decision it is cloth, after it it is paper. Dyed cloth means a table that was really sealed on chain; raw
cloth means a replay, or a week that has not come yet. White is kept for what the government has published, so there is
no dark version. page/build.py and clearance/report.py both read this file; report.py must run on its own, so everything
is a string and a missing fonts folder only means system fonts.
"""
from __future__ import annotations

from urllib.parse import quote

BRAZIL, DEEP, PAPER, IRON, ROSE, RAW, WEAK = "#A3183A", "#6E0F27", "#EDF0F3", "#2A1320", "#FFC9BE", "#B4B1AB", "#5E4753"

# Two pieces of cloth that never touch. The clear space between them is the letter C.
OUTER = "M32 0H16A16 16 0 0 0 16 32H32V26H16A10 10 0 0 1 16 6H32Z"
INNER = "M32 9H16A7 7 0 0 0 16 23H32Z"
OUTER16 = "M16 0H8A8 8 0 0 0 8 16H16V13H8A5 5 0 0 1 8 3H16Z"      # drawn for 16 pixels: every straight edge is on a pixel
INNER16 = "M16 5H8A3 3 0 0 0 8 11H16Z"


def symbol(outer: str = BRAZIL, inner: str = IRON, size: str = "", cls: str = "sym") -> str:
    at = f' width="{size}" height="{size}"' if size else ""
    return f'<svg class="{cls}" viewBox="0 0 32 32"{at} aria-hidden="true"><path fill="{outer}" d="{OUTER}"/><path fill="{inner}" d="{INNER}"/></svg>'


ICON = "data:image/svg+xml," + quote(
    f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'><rect width='16' height='16' fill='{PAPER}'/><path fill='{BRAZIL}' d='{OUTER16}'/><path fill='{IRON}' d='{INNER16}'/></svg>",
    safe=" ='/:")


def fonts(static: str) -> str:
    """The three type families, from the site's own folder (open licences beside the files)."""
    return "".join(f'@font-face{{font-family:"{n}";src:url("{static}fonts/{f}.woff2") format("woff2");font-weight:{w};font-display:swap}}' for n, f, w in (
        ("Gabarito", "gabarito", "400 800"), ("STIX Two Text", "stix-two-text", "400 700"), ("Atkinson Hyperlegible Mono", "atkinson-mono", "400 700")))


TOKENS = f""":root{{color-scheme:light;--brazil:{BRAZIL};--deep:{DEEP};--paper:{PAPER};--iron:{IRON};--rose:{ROSE};--raw:{RAW};--weak:{WEAK};
--bg:var(--paper);--ink:var(--iron);--soft:var(--weak);--line:#cbc5c9;--bar:var(--weak);--rest:#dcdadb;--code:#dfe2e7;
--display:"Gabarito",ui-rounded,"Avenir Next","Segoe UI",system-ui,sans-serif;--text:"STIX Two Text","Times New Roman",Times,serif;--data:"Atkinson Hyperlegible Mono",ui-monospace,Menlo,Consolas,monospace;
--out:cubic-bezier(.16,1,.3,1);--m:clamp(20px,5vw,84px);--rail:64px}}"""

BASE = """
*{box-sizing:border-box}[hidden]{display:none!important}html{scroll-behavior:smooth;scroll-padding-top:calc(var(--rail) + 24px);-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:400 clamp(1.0625rem,1.05vw + .2rem,1.2rem)/1.58 var(--text);font-variant-numeric:lining-nums;overflow-x:clip}
h1,h2,h3{font-family:var(--display);font-weight:640;letter-spacing:-.022em;line-height:1;margin:0;text-wrap:balance}
h1{font-size:clamp(2.6rem,1.8rem + 3.4vw,6rem);line-height:.98}h2{font-size:clamp(2rem,1.53rem + 2vw,3.9rem)}h3{font-size:clamp(1.25rem,1.6vw,1.6rem);letter-spacing:-.012em;line-height:1.12}
p{margin:0 0 .9em;max-width:62ch}a{color:var(--brazil);text-decoration-thickness:1.5px;text-underline-offset:.2em}a:hover{text-decoration-thickness:3px}
:focus-visible{outline:3px solid var(--brazil);outline-offset:3px}.onred :focus-visible,.rail :focus-visible{outline-color:var(--rose)}
small,.small{font-size:.86em}.soft{color:var(--soft)}.lede{font-size:clamp(1.13rem,1.35vw,1.5rem);line-height:1.42;text-wrap:pretty}
.mono,.data{font-family:var(--data);font-size:.84em;overflow-wrap:anywhere}.label{font:500 .8rem/1.3 var(--data);letter-spacing:.06em}
.in{max-width:1600px;margin:0 auto;padding:0 var(--m)}.skip{position:absolute;left:var(--m);top:-60px;z-index:60;background:var(--paper);color:var(--iron);padding:13px 16px;font:600 1rem var(--display)}.skip:focus{top:8px}
.rail{position:sticky;top:0;z-index:50;background:var(--deep);color:var(--paper);view-transition-name:rail;font:500 1rem/1 var(--display)}
.rail .in{display:flex;align-items:center;gap:clamp(14px,1.9vw,30px);min-height:var(--rail)}.rail a{color:inherit;text-decoration:none;padding:14px 0;position:relative;white-space:nowrap}
.rail .home{display:flex;align-items:center;gap:11px;margin-right:auto;font-size:1.44rem;font-weight:640;letter-spacing:-.026em}.rail .home strong{font-weight:inherit}.rail .sym{width:27px;height:27px;display:block}
.rail nav{display:flex;gap:clamp(14px,1.9vw,30px);align-items:center}.rail nav a::after{content:"";position:absolute;left:0;right:0;bottom:8px;height:2px;background:var(--rose);transform:scaleX(0);transform-origin:right;transition:transform .32s var(--out)}
.rail nav a:hover::after,.rail nav a:focus-visible::after,.rail nav a[aria-current]::after{transform:none;transform-origin:left}
.rail details{display:none}.still{font:inherit;color:inherit;background:none;border:0;min-height:44px;padding:0 0 0 clamp(14px,1.9vw,30px);box-shadow:inset 1px 0 rgb(237 240 243/.3);cursor:pointer;white-space:nowrap}.still[aria-pressed=true]{color:var(--rose)}
@media(max-width:1020px){.rail nav.wide{display:none}.rail details{display:block}.rail summary{list-style:none;cursor:pointer;min-height:44px;display:flex;align-items:center;font-size:1.06rem}.rail summary::-webkit-details-marker{display:none}
.rail details nav{position:absolute;left:0;right:0;top:100%;background:var(--deep);flex-direction:column;align-items:stretch;gap:0;padding:4px var(--m) 28px;max-height:calc(100svh - var(--rail));overflow:auto}
.rail details nav a{font-size:1.55rem;font-weight:600;letter-spacing:-.02em;padding:15px 0;border-top:1px solid rgb(237 240 243/.24)}.rail details nav a::after{display:none}.rail details[open] nav a{animation:up .6s var(--out) both;animation-delay:calc(var(--i)*.045s)}}
@keyframes up{from{transform:translateY(24px);opacity:0}}
.btn{display:inline-flex;gap:4px;font:620 1.06rem/1 var(--display);letter-spacing:-.005em;text-decoration:none;color:var(--paper);background:none;border:0;padding:0;cursor:pointer;vertical-align:middle;transition:transform .09s linear}
.btn>span{position:relative;display:flex;align-items:center;min-height:56px;padding:0 24px;background:var(--brazil);overflow:hidden;isolation:isolate;transition:background-color .3s}
.btn>span::before{content:"";position:absolute;inset:0;z-index:-1;background:var(--cloth,var(--deep)) center/208px;transform:scaleX(0);transform-origin:left;transition:transform .34s steps(13)}
.btn::after{content:"";width:14px;background:var(--iron);border-radius:0;transition:transform .34s var(--out)}
.btn:hover>span::before,.btn:focus-visible>span::before{transform:none}.btn:hover::after{transform:translateX(7px)}.btn:active{transform:scaleY(.93)}
.onred .btn{color:var(--iron)}.onred .btn>span{background:var(--paper)}.onred .btn::after{background:var(--rose)}.onred .btn>span::before{background:var(--rose)}
.go{display:inline-block;font:600 1.06rem/1.2 var(--display);color:inherit;text-decoration:none;text-wrap:balance;padding:12px 0 10px;background:linear-gradient(currentColor,currentColor) 0 100%/100% 2px no-repeat;transition:background-size .5s var(--out)}
.go:hover{animation:redraw .6s var(--out)}@keyframes redraw{0%{background-size:100% 2px;background-position:100% 100%}45%{background-size:0 2px;background-position:100% 100%}46%{background-size:0 2px;background-position:0 100%}100%{background-size:100% 2px;background-position:0 100%}}
.acts{display:flex;flex-wrap:wrap;gap:16px 30px;align-items:center;margin-top:1.5rem}
.tag{display:inline-flex;align-items:center;gap:8px;font:600 .84rem/1.2 var(--display);padding:6px 11px 6px 9px;margin:0 0 18px}.tag::before{content:"";width:10px;height:10px;flex:none;border:2px solid currentColor}
.tag.live{background:var(--brazil);color:var(--paper)}.tag.live::before{background:currentColor}.tag.replay{background:var(--raw);color:var(--iron)}
.wrap{overflow-x:auto;margin:16px 0 10px}table{border-collapse:collapse;width:100%;font-size:1rem}th{text-align:left;font:600 .86rem/1.25 var(--display);color:var(--soft);border-bottom:2px solid var(--ink);padding:8px 18px 9px 0;vertical-align:bottom}
td{border-bottom:1px solid var(--line);padding:12px 18px 12px 0;vertical-align:top}td.n{font-family:var(--data);font-size:.92em;white-space:nowrap}td small{display:block;color:var(--soft)}
.bars{display:grid;gap:14px;margin:26px 0 30px}.bars div{display:grid;grid-template-columns:minmax(0,15rem) minmax(0,1fr) 4rem;gap:16px;align-items:center}.bars i{display:block;height:30px;background:var(--rest)}.bars i u{display:block;height:100%;background:#a19d96 var(--undyed) 0 50%/150px}
.bars b{font:640 1.3rem/1 var(--display)}@media(max-width:600px){.bars div{grid-template-columns:minmax(0,1fr) 3.4rem}.bars span{grid-column:1/-1;margin-bottom:-9px}}
pre{background:var(--code);padding:18px 20px;white-space:pre-wrap;overflow-wrap:anywhere;font:.86rem/1.6 var(--data);margin:16px 0}code{font-family:var(--data);font-size:.88em}
.swatch{display:block;width:100%;height:auto}
.top{position:relative;isolation:isolate;margin-top:calc(var(--rail)*-1);display:grid;align-content:end;min-height:clamp(400px,62svh,680px);padding:calc(var(--rail) + 54px) 0 clamp(34px,5vw,72px);color:var(--paper);background:var(--deep) var(--band) center/cover no-repeat}
.top.raw{color:var(--iron);background-color:var(--raw);padding-bottom:0}.top.raw .tag.replay{background:var(--raw)}.leaf{background:var(--paper);width:fit-content;max-width:100%;margin-left:calc(clamp(20px,3vw,48px)*-1);padding:clamp(22px,2.6vw,42px) clamp(20px,3vw,48px) clamp(26px,3vw,48px)}.top>.in{width:100%}.top h1{margin-bottom:.34em;max-width:13em}.top .lede{max-width:36em;margin:0}.top .acts{margin-top:1.7rem}
html.js .top .ln>span{animation:unroll 1.05s var(--out) both;animation-delay:calc(.12s + var(--l,0)*.09s)}html.js .top .lede,html.js .top .acts,html.js .top form{animation:up .9s var(--out) both;animation-delay:.34s}@keyframes unroll{from{transform:translateY(108%)}}
.ln{display:block;overflow:hidden;padding-bottom:.11em;margin-bottom:-.11em}.ln>span{display:block}
.sheet{padding:clamp(64px,9vw,150px) 0 0}.sheet .in{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));column-gap:24px}.sheet .in>*{grid-column:6/13}.sheet .in>.side{grid-column:1/6;grid-row:1/9;padding-right:8%}.sheet .side h2{margin-bottom:.4em}
.sheet .wideart{grid-column:1/-1;margin-top:clamp(34px,4vw,64px)}@media(max-width:860px){.sheet .in>*,.sheet .in>.side{grid-column:1/-1;grid-row:auto;padding-right:0}.sheet .side{margin-bottom:20px}}
.weeks{list-style:none;margin:26px 0 0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(max(150px,22%),1fr));gap:26px 20px}.weeks b{display:block;font:640 1.06rem/1.15 var(--display);margin:10px 0 3px}.weeks small{display:block;font:500 .78rem/1.45 var(--data);color:var(--soft)}
.foot{background:var(--deep);color:var(--paper);padding:clamp(44px,6vw,90px) 0 40px;margin-top:clamp(60px,9vw,140px)}.foot a{color:inherit}.foot p{max-width:70ch}.foot .in{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));column-gap:24px}.foot .in>*{grid-column:6/13}.foot .sym{grid-column:1/5;grid-row:1/4;width:clamp(54px,7vw,104px);height:auto;margin-bottom:26px}
.foot .links{display:flex;flex-wrap:wrap;gap:0 28px;margin-top:1em;max-width:none;font:600 1.06rem/1.2 var(--display)}.foot .links a{padding:12px 0;white-space:nowrap;text-decoration:none}.foot .links a:hover{text-decoration:underline}@media(max-width:860px){.foot .in>*,.foot .sym{grid-column:1/-1;grid-row:auto}}
@view-transition{navigation:auto}
::view-transition-group(rail){animation:none;z-index:2}::view-transition-old(rail){display:none}::view-transition-new(rail){animation:none}
::view-transition-old(root){animation:leave .9s var(--out) both}::view-transition-new(root){animation:arrive .9s var(--out) both}
@keyframes leave{to{transform:translateY(-14%);opacity:.35}}@keyframes arrive{from{transform:translateY(100%)}}
html.js [data-rise]{opacity:0;transform:translateY(34px);transition:opacity .8s var(--out),transform .8s var(--out);transition-delay:calc(var(--i,0)*.08s)}html.js [data-rise].seen{opacity:1;transform:none}html.js [data-rise]:focus-within{opacity:1;transform:none;transition:none}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}@view-transition{navigation:none}*,*::before,*::after{animation:none!important;transition:none!important}html.js [data-rise]{opacity:1;transform:none}}
html.held *,html.held *::before,html.held *::after{animation:none!important;transition:none!important}html.held [data-rise]{opacity:1!important;transform:none!important}html.held{scroll-behavior:auto}html.held::view-transition-group(*),html.held::view-transition-old(*),html.held::view-transition-new(*){animation:none!important}
@media(min-width:861px){.sheet .side{position:sticky;top:calc(var(--rail) + 40px);align-self:start}}@media(max-width:360px){.rail .in{gap:10px}.rail .home{font-size:1.2rem}.still{padding-left:10px;font-size:.88rem}}
@media print{.rail,.foot,.noprint,.skip{display:none!important}*,*::before,*::after{-webkit-print-color-adjust:exact;print-color-adjust:exact}body{background:#fff}.sheet .side{position:static}html.js [data-rise]{opacity:1;transform:none}}
"""

# Runs in <head>, before the first paint: says that scripts work, and remembers the visitor's wish to hold still.
HEAD_JS = "(function(d){d.className+=' js';try{if(localStorage.getItem('held')==='1')d.className+=' held'}catch(e){}})(document.documentElement)"

# Things that rise into place once, when they come into view.
RISE_JS = """(function(){var r=[].slice.call(document.querySelectorAll('[data-rise]'));function all(){r.forEach(function(x){x.classList.add('seen')})}
if(!('IntersectionObserver'in window)){all();return}var o=new IntersectionObserver(function(l){l.forEach(function(x){if(x.isIntersecting){x.target.classList.add('seen');o.unobserve(x.target)}})},{rootMargin:'0px 0px -14% 0px'});r.forEach(function(x){o.observe(x)});addEventListener('beforeprint',all);
var d=document.querySelector('.rail details');if(d){d.addEventListener('click',function(k){if(k.target.closest('nav a'))d.open=false});d.addEventListener('focusout',function(k){if(k.relatedTarget&&!d.contains(k.relatedTarget))d.open=false});
addEventListener('keydown',function(k){if(k.key==='Escape'&&d.open){d.open=false;d.querySelector('summary').focus()}});addEventListener('pointerdown',function(k){if(d.open&&!d.contains(k.target))d.open=false})}
var h=document.querySelector('.still');if(h){var c=document.documentElement.classList,s=function(){h.setAttribute('aria-pressed',c.contains('held'))};h.hidden=matchMedia('(prefers-reduced-motion:reduce)').matches;s();h.addEventListener('click',function(){c.toggle('held');try{localStorage.setItem('held',c.contains('held')?'1':'0')}catch(e){}s();dispatchEvent(new Event('held'))})}})();"""


def css(static: str) -> str:
    band = lambda size: f':root{{--band:url("{static}stills/red-{size}.webp")}}.raw{{--band:url("{static}stills/raw-{size}.webp")}}'      # noqa: E731
    return fonts(static) + TOKENS + f':root{{--cloth:url("{static}cloth.svg");--undyed:url("{static}raw.svg")}}' + BASE + band("wide") + "@media(max-aspect-ratio:4/5){" + band("tall") + "}"


def lines(*parts: str) -> str:
    """A headline that rises line by line. Every part is one line on a wide screen."""
    return " ".join(f'<span class="ln"><span style="--l:{i}">{p}</span></span>' for i, p in enumerate(parts))


def top(title: tuple[str, ...], lede: str = "", more: str = "", raw: bool = False) -> str:
    """How every page but the first opens: one band of the cloth, dyed for sealed tables, raw for the replay."""
    said = f'<p class="lede">{lede}</p>' if lede else ""
    text = f'<h1>{lines(*title)}</h1>{said}{more}'
    text = f'<div class="leaf">{text}</div>' if raw else text      # raw cloth is light and busy: the words lie on a sheet of paper
    return f'<section class="top {"raw" if raw else "onred"}"><div class="in">{text}</div></section>'


def button(href: str, label: str) -> str:
    return f'<a class="btn" href="{href}"><span>{label}</span></a>'


def rail(home: str, nav: list[tuple[str, str]], menu: str = "Menu", hold: str = "Hold still", here: str = "") -> str:
    """The bar that the cloth hangs from. The name stays inside <strong>: the publisher looks for it."""
    links = lambda: "".join(f'<a href="{u}" style="--i:{i}"{" aria-current=page" if u == here else ""}>{t}</a>' for i, (t, u) in enumerate(nav))      # noqa: E731
    still = f'<button class="still" type="button" aria-pressed="false" hidden>{hold}</button>' if hold else ""
    return (f'<header class="rail"><div class="in"><a class="home" href="{home}">{symbol(PAPER, ROSE)}<strong>Clearance</strong></a>'
            f'<nav class="wide" aria-label="{menu}">{links()}</nav>{still}<details><summary>{menu}</summary><nav aria-label="{menu}">{links()}</nav></details></div></header>')
