"""Build check.html: anyone can open one revealed forecast, change a digit and watch the proof fail, in the browser.

    python page/proof.py --out OUT --bundle BUNDLE_DIR [--issue N] [--hotkey SS58]

BUNDLE_DIR is a directory written by clearance.bundle --archive (the public verify/ or rehearsal-2919/). The page holds
six revealed rows with their proofs and the fingerprint the miner sealed, and recomputes the proof itself: nothing is
sent. A public random number draws the rows, so they are not our choice. Both fingerprints are drawn as cloth, edge to
edge. The drawing is mirrored, so two equal cloths meet without a seam, and any other fingerprint breaks the pattern.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, ".."), HERE]
from build import FOOT, RAW, REPO, nav_en, shell  # noqa: E402
from clearance import theme, weave  # noqa: E402
from clearance.protocol.leaf import Leaf  # noqa: E402
from clearance.protocol.merkle import verify_leaf  # noqa: E402

# SHA-256 and the RFC 9162 proof check in plain JavaScript, shared with lookup.py. The page around it declares K and H0.
HASH = r"""(function(){var n=2,c=0;function f(x){return(x-Math.floor(x))*4294967296|0}while(c<64){var p=true;for(var i=2;i*i<=n;i++)if(n%i===0){p=false;break}if(p){if(c<8)H0[c]=f(Math.pow(n,1/2));K[c++]=f(Math.pow(n,1/3))}n++}})();
function sha(b){var l=b.length,m=b.slice();m.push(128);while(m.length%64!==56)m.push(0);var L=l*8;for(var i=7;i>=0;i--)m.push(Math.floor(L/Math.pow(256,i))&255);var h=H0.slice(),w=new Array(64);
for(var o=0;o<m.length;o+=64){for(var t=0;t<64;t++){if(t<16)w[t]=(m[o+4*t]<<24)|(m[o+4*t+1]<<16)|(m[o+4*t+2]<<8)|m[o+4*t+3];else{var a=w[t-15],c=w[t-2];w[t]=(w[t-16]+((a>>>7|a<<25)^(a>>>18|a<<14)^(a>>>3))+w[t-7]+((c>>>17|c<<15)^(c>>>19|c<<13)^(c>>>10)))|0}}
var s=h.slice();for(t=0;t<64;t++){var e=s[4],x=s[0],T=(s[7]+((e>>>6|e<<26)^(e>>>11|e<<21)^(e>>>25|e<<7))+((e&s[5])^(~e&s[6]))+K[t]+w[t])|0,U=(((x>>>2|x<<30)^(x>>>13|x<<19)^(x>>>22|x<<10))+((x&s[1])^(x&s[2])^(s[1]&s[2])))|0;s=[(T+U)|0,s[0],s[1],s[2],(s[3]+T)|0,s[4],s[5],s[6]]}
for(t=0;t<8;t++)h[t]=(h[t]+s[t])|0}var r=[];h.forEach(function(v){r.push(v>>>24&255,v>>>16&255,v>>>8&255,v&255)});return r}
function hex(b){return b.map(function(x){return(x<16?'0':'')+x.toString(16)}).join('')}function un(s){var r=[];for(var i=0;i<s.length;i+=2)r.push(parseInt(s.substr(i,2),16));return r}
function txt(s){return s.split('').map(function(c){return c.charCodeAt(0)})}function u32(n){return[n>>>24&255,n>>>16&255,n>>>8&255,n&255]}
function leaf(p,prob,marks){return txt('CL1').concat(u32(p),[prob>>8&255,prob&255,marks.length],[].concat.apply([],marks.map(u32)))}
function climb(h,i,size,path){var f=i,s=size-1;for(var k=0;k<path.length;k++){var q=un(path[k]);if(s===0)return null;if((f&1)||f===s){h=sha([1].concat(q,h));if(!(f&1))while(!(f&1)&&f!==0){f>>=1;s>>=1}}else h=sha([1].concat(h,q));f>>=1;s>>=1}return s===0?h:null}
"""
# The same functions as the module on the landing page, written into the page: a module does not load from file://.
WEAVE = open(os.path.join(HERE, "static", "weave.js"), encoding="utf-8").read().replace("export function", "function")
JS = r"""
(function(){
var K=[],H0=[],D=JSON.parse(document.getElementById('data').textContent),$=function(i){return document.getElementById(i)};
""" + HASH + WEAVE + r"""function seal(p,prob,marks,r){var h=climb(sha([0].concat(leaf(p,prob,marks))),r.i,D.size,r.path);return h&&hex(D.bound?sha(txt('clearance/bind/v1').concat(h,txt(D.hotkey))):h)}
window.clearanceSeal=seal;var cur=0,turn=0;
function read(){var v=$('risk').value.trim().replace(',','.'),prob=Math.round(parseFloat(v)*10),bad=!/^\d+(\.\d)?$/.test(v)||prob>1000,m=[];document.querySelectorAll('#marks input').forEach(function(x){var s=x.value.trim();if(!/^\d{1,9}$/.test(s)||+s===0)bad=true;else m.push(+s)});
if(new Set(m).size!==m.length)bad=true;return{prob:prob,marks:m,bad:bad}}
// A new cloth is laid over the old one, row by row. Without a fingerprint nothing is woven. Only what was really sealed is dyed.
function lay(o,root,dyed){var k=D.ink[root&&dyed?0:1],key=root+k[0];if(o.dataset.key===key)return;o.dataset.key=key;while(o.children.length>1)o.firstChild.remove();
var i=document.createElement('i'),b=document.createElement('b');b.style.backgroundImage='url("data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="640" height="640" viewBox="0 0 64 64"><path fill="'+k[1]+'" d="M0 0h64v64H0z"/>'+(root?'<path fill="'+k[0]+'" d="'+outline(root)+'"/>':'')+'</svg>')+'")';
if(o.firstChild){o.firstChild.className='';i.className='new'}i.append(b);o.append(i)}
function show(){var r=D.rows[cur],v=read(),out=v.bad?null:seal(+r.p,v.prob,v.marks,r),ok=out===D.root,off=0;$('got').textContent='';if(out)out.split('').forEach(function(c,i){if(c===D.root[i])$('got').append(c);else{var u=document.createElement('mark');u.textContent=c;$('got').append(u);off++}});else $('got').textContent='none: this is not a valid row';
var b=$('verdict');b.className=ok?'ok':'no';b.textContent=ok?'Match. This row was in the sealed table.':'No match. This row was not in the sealed table.';$('count').textContent=ok?'All 64 characters of the fingerprint are the same.':out?off+' of the 64 characters of the fingerprint changed.':'This is not a valid row, so there is nothing to weave.';
lay($('now'),out,ok&&D.dyed);$('pair').className=ok?'pair':'pair off';$('back').disabled=ok;document.querySelectorAll('#marks input,#risk').forEach(function(x){x.parentNode.classList.toggle('moved',x.value!==x.dataset.was)})}
function fill(){var r=D.rows[cur];$('risk').dataset.was=$('risk').value=(r.prob/10).toFixed(1);var o=$('marks');o.textContent='';r.marks.forEach(function(m,i){var l=document.createElement('label'),t=document.createElement('span'),n=document.createElement('input'),hit=r.cited.indexOf(m)>=0;t.textContent='No. '+(i+1)+(hit?', cited':'');n.dataset.was=n.value=('00000000'+m).slice(-9);n.type='text';n.inputMode='numeric';n.maxLength=9;l.className=hit?'cell hit':'cell';l.append(t,n);o.append(l)});$('what').textContent=r.what;show()}
D.rows.forEach(function(r,i){var o=document.createElement('option');o.value=i;o.textContent='Application '+r.p+', '+r.short;$('pick').append(o)});lay($('was'),D.root,D.dyed);
$('pick').onchange=function(){cur=+this.value;fill()};$('form').addEventListener('input',function(x){if(x.target.id!=='pick')show()});$('form').addEventListener('submit',function(x){x.preventDefault()});$('back').onclick=fill;
$('change').onclick=function(){fill();var n=document.querySelector('#marks input'),w=n.dataset.was;do{turn=turn%9+1;n.value=w.slice(0,8)+(+w[8]+turn)%10}while(read().bad);show();
// On a low screen the two cloths lie below the fold: bring them in, but no further than needed.
var q=$('pair'),still=document.documentElement.classList.contains('held')||matchMedia('(prefers-reduced-motion:reduce)').matches;if(q.getBoundingClientRect().bottom>innerHeight)q.scrollIntoView({block:'nearest',behavior:still?'auto':'smooth'})};fill();$('app').hidden=false})();
"""
CSS = """
.top{min-height:clamp(340px,42svh,480px);padding:calc(var(--rail) + 40px) 0 40px}.top .lede{text-wrap:pretty}.top .tag{margin:1.5rem 0 0}.top .tag.live{background:var(--paper);color:var(--brazil)}
@media(min-width:761px){.top.raw,.top.onred{background:none;color:var(--iron);min-height:0;padding:calc(var(--rail) + 26px) 0 0}.top .leaf{margin:0;padding:0;width:auto}.top h1{max-width:none;font-size:clamp(2.6rem,4.6vw,4.8rem);margin-bottom:.2em}.top .ln{display:inline-block;vertical-align:top}.top.raw .leaf,.top.onred>.in{display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:24px;align-items:end}.top h1{grid-column:1/-1}.top .tag{margin:0 0 .4em}.top .tag.live{background:var(--brazil);color:var(--paper)}.top .tag.replay{background:var(--raw)}.loom .ask{padding-top:26px!important}}
.loom{display:grid;grid-template-columns:minmax(0,1fr)}.loom>.in{width:100%}.loom p{margin:0}
.ask{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:12px 24px;padding-top:clamp(26px,2.9vw,46px)!important;align-items:end}.pick{grid-column:1/5}.ask .acts{grid-column:5/9;margin:0;flex-wrap:nowrap}.note{grid-column:9/13;grid-row:1/3;align-self:start}#what{grid-column:1/9;max-width:none}
.pick label,.cell span{font:600 .92rem/1.2 var(--display)}.pick select{display:block;width:100%;min-height:56px;margin-top:8px;padding:0 44px 0 16px;font:500 1.02rem/1.2 var(--display);color:var(--ink);-webkit-appearance:none;appearance:none;background:linear-gradient(45deg,transparent 50%,var(--iron) 0) right 24px center/8px 8px no-repeat,linear-gradient(-45deg,transparent 50%,var(--iron) 0) right 16px center/8px 8px no-repeat,var(--paper);border:2px solid var(--iron);border-radius:0}
button.go{border:0;border-radius:0;min-height:44px;cursor:pointer;white-space:nowrap}button.go:disabled{opacity:.5;cursor:default;animation:none}
.row{grid-column:1/-1;border:0;margin:14px 0 0;padding:0;min-width:0}.row legend{padding:0 0 10px;font-size:.95em}.cells{display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,10fr);padding:2px 0 0 2px}#marks{display:grid;grid-template-columns:repeat(10,minmax(0,1fr))}
.cell{display:block;border:2px solid var(--iron);margin:-2px 0 0 -2px;padding:9px 0 0 11px;cursor:text;position:relative}.cell span{display:block;color:var(--soft);white-space:nowrap}.cell input{display:block;width:100%;min-height:44px;padding:0;border:0;border-radius:0;background:none;color:var(--ink);font:500 1rem/1 var(--data)}.cell input:focus{outline:0}.cell:focus-within{outline:3px solid var(--brazil);outline-offset:0;z-index:1}
.cell.hit span{color:var(--ink)}.cell.moved{background:var(--iron);color:var(--paper)}.cell.moved span,.cell.moved input{color:inherit}
.said{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:4px 40px;padding-top:26px!important;padding-bottom:18px!important}#verdict{font:640 clamp(1.7rem,2.7vw,2.9rem)/1.04 var(--display);letter-spacing:-.022em;max-width:none}
.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));height:clamp(280px,41svh,600px);margin-bottom:var(--drop);--drop:clamp(16px,2.4vw,40px)}.pair>div{position:relative;transition:transform .72s var(--out)}.pair.off>div+div{transform:translateY(var(--drop))}
.pair>div>b{position:absolute;top:0;left:max(var(--m),calc(50vw - 800px + var(--m)));padding:9px 14px 10px;background:var(--paper);font:600 1rem/1.1 var(--display)}.pair>div+div>b{left:auto;right:max(var(--m),calc(50vw - 800px + var(--m)))}
.cloth{position:absolute;inset:0;overflow:hidden}.cloth i,.cloth b{position:absolute;inset:0;overflow:hidden}.cloth b{background:0 0/auto 100% repeat-x;-webkit-print-color-adjust:exact;print-color-adjust:exact}#was b{background-position:100% 0}
.new{animation:pick .72s steps(32) both}.new b{animation:stay .72s steps(32) both}@keyframes pick{from{transform:translateY(-100%)}}@keyframes stay{from{transform:translateY(100%)}}
.prints{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));padding-top:16px!important}.prints>*+*{padding-left:0}.prints .mono{display:block;font-size:.92rem;line-height:1.5;margin-top:4px;min-height:3em;max-width:100%}.prints mark{background:var(--iron);color:var(--paper)}
.did{list-style:none;margin:0 0 1.4em;padding:0}.did li{border-top:2px solid var(--iron);padding:18px 0 22px;display:grid;grid-template-columns:minmax(0,2fr) minmax(0,5fr);gap:6px 24px}.did p{margin:0}
@media(max-width:1320px){.prints .mono{width:32.6ch;word-break:break-all}}
@media(max-width:1240px){.cells{grid-template-columns:minmax(0,1fr) minmax(0,5fr)}#marks{grid-template-columns:repeat(5,minmax(0,1fr))}.pick,#what{grid-column:1/7}.ask .acts{grid-column:7/13}#what,.note{grid-column:1/-1;grid-row:auto}.note{order:1;max-width:none}}
@media(max-width:760px){.ask{gap:14px}.pick,.ask .acts{grid-column:1/-1}.ask .acts{gap:26px}.cells{grid-template-columns:minmax(0,1fr)}#marks{grid-template-columns:repeat(2,minmax(0,1fr))}.cell input{font-size:1.06rem;min-height:44px}
.out{order:-1;margin-top:26px;background:var(--paper);display:flex;flex-direction:column-reverse;box-shadow:0 2px var(--iron)}.said{display:block;width:100%;padding-top:10px!important;padding-bottom:12px!important}#verdict{font-size:1.22rem;line-height:1.1}#count{font-size:.95rem;line-height:1.3;margin-top:3px}.pair{height:148px;--drop:12px}.cloth b{background-size:100% auto}.pair>div>b{font-size:.86rem;padding:6px 9px 7px}
.prints,.did li{grid-template-columns:minmax(0,1fr)}.prints{row-gap:18px;padding-top:30px!important}.prints .mono{min-height:0}}
@media(max-width:760px) and (min-height:620px){.out{position:sticky;top:var(--rail);z-index:5}.cell,.pick select,.ask button{scroll-margin-top:330px;scroll-margin-bottom:20px}}
@media print{.pair{break-inside:avoid}}
"""
RAW_LIGHT = "#d8d5d0"      # the light raw cloth of the landing page: at this size the pattern must be readable from a distance
KIND = {"none": ("approved", "Decision in the gazette: approved."),
        "xix": ("refused", "Decision in the gazette: refused over an earlier mark. {}"),
        "sob": ("suspended", "Decision in the gazette: suspended over an earlier mark. {}")}


def rows(bundle: str, issue: int, hotkey: str, arch: dict) -> tuple[list[dict], list]:
    """Six revealed rows that list marks: the first three blocked and the first three others in the beacon's order."""
    c = arch["commitments"][hotkey]
    meta = json.load(open(os.path.join(bundle, "bundle.json"), encoding="utf-8")).get("mirror_copies", {})
    weeks = {int(k): v for k, v in c.items()}
    week = max(weeks)
    _, root, size, _, mirror, block, *b = weeks[week]
    bound = bool(b and b[0])                  # the first two live tables were sealed without the miner's key
    base = os.path.join("kept", hotkey)       # live weeks: what the validator kept; rehearsals: the copied mirror
    if not os.path.exists(os.path.join(bundle, base, "reveals", f"{issue}.jsonl.gz")):
        base = next(v + mirror[len(k):] for k, v in meta.items() if mirror.startswith(k))
    with gzip.open(os.path.join(bundle, base, "reveals", f"{issue}.jsonl.gz"), "rt") as f:
        rev = {f"{int(r['p']):09d}": r for r in map(json.loads, f) if r["w"] == week}     # text in a miner's file, a number in what the validator kept
    it = pd.read_parquet(os.path.join(bundle, "tables", "items.parquet"), columns=["p", "merit_n", "eligible", "label_kind", "label", "nice"])
    it = it[(it.merit_n == issue) & it.eligible.fillna(False).astype(bool) & it.p.isin(rev)]
    out = []
    for r in it.itertuples():
        x = rev[r.p]
        lf = Leaf.from_bytes(bytes.fromhex(x["leaf"]))
        assert verify_leaf(bytes.fromhex(x["leaf"]), x["i"], size, [bytes.fromhex(h) for h in x["path"]], bytes.fromhex(root), hotkey if bound else None), r.p
        if r.label_kind in KIND and lf.earlier:
            hit = [f"No.\u00a0{k}" for k, m in enumerate(lf.earlier, 1) if str(m) in {m.lstrip("0") for m in r.label if m.isdigit()}]
            found = ("The mark that the examiner cited is not in the row." if not hit else f"The mark that the examiner cited is {hit[0]} in the row." if len(hit) == 1
                     else f"Marks that the examiner cited are {' and '.join(hit)} in the row.")
            out.append((hashlib.sha256((arch["randomness"] + r.p).encode()).hexdigest(), {
                "p": r.p, "i": x["i"], "path": x["path"], "prob": lf.p_conflict, "marks": list(lf.earlier), "short": KIND[r.label_kind][0],
                "what": KIND[r.label_kind][1].format(found), "cited": [int(m) for m in r.label if m.isdigit()] if r.label_kind != "none" else []}))
    out = [r for _, r in sorted(out, key=lambda x: x[0])]
    return [r for r in out if r["short"] != "approved"][:3] + [r for r in out if r["short"] == "approved"][:3], [week, root, size, block, bound]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--issue", type=int)
    ap.add_argument("--hotkey")
    a = ap.parse_args()
    adir = os.path.join(a.bundle, "archive")
    issue = a.issue or max(int(f[5:-5]) for f in os.listdir(adir) if f.startswith("issue"))
    arch = json.load(open(os.path.join(adir, f"issue{issue}.json"), encoding="utf-8"))
    rehearsal, hotkey = bool(arch.get("deadline_shift_days")), a.hotkey or arch["head"]
    R, (week, root, size, block, bound) = rows(a.bundle, issue, hotkey, arch)
    data = {"root": root, "size": size, "hotkey": hotkey, "bound": bound, "rows": R, "dyed": not rehearsal,
            "ink": [[weave.FIGURE, weave.GROUND], [weave.UNDYED_GROUND, RAW_LIGHT]]}
    last_step = ("<h3>Bind</h3><p>It hashes the top together with the miner’s public key. A copier who seals the same fingerprint under another key fails here.</p>" if bound else
                 "<h3>Compare</h3><p>The top of the tree is the sealed fingerprint. This is one of our first two tables, sealed on 22 December, before the miner’s public key became part of every seal. "
                 "A copier repeated this seal and got nothing: it counts only for the miner who sealed it first. In later tables the key is hashed in too.</p>")
    where = (f"on our private rehearsal chain, block {block:,}" if rehearsal else
             f'on Bittensor testnet, <a href="https://polkadot.js.org/apps/?rpc=wss%3A%2F%2Ftest.finney.opentensor.ai#/explorer/query/{block}">block {block:,}</a>')
    tag = ('<span class="tag replay">Rehearsal on a private chain, public files</span>' if rehearsal else '<span class="tag live">Live on Bittensor testnet, NetUID 756</span>')
    note = (f"This row comes from our last rehearsal, on real gazette data. We sealed it after the decision was already published, with the calendar moved by {round(arch['deadline_shift_days'])} days. It shows how the seal works and says nothing about accuracy." if rehearsal else
            f"This is a real row from the table for gazette issue {week}, sealed before issue {issue} was published. The office decided the application in issue {issue}, so the row is now open.")
    folder = "rehearsal-2919" if rehearsal else "verify"
    first = theme.top(("Try to change", "a sealed forecast."), "A miner seals one fingerprint for its whole table, drawn here as cloth. Change any number in the row: your browser weaves it again, and the pattern no longer fits.", tag, raw=rehearsal)
    body = f"""{first}
<noscript><div class="in"><p style="margin:2em 0 0">This page computes in your browser and needs JavaScript. The command below does the same check without it.</p></div></noscript>
<div id="app" hidden><form id="form" class="loom" autocomplete="off"><div class="in ask"><div class="pick"><label for="pick">Which row</label><select id="pick"></select></div>
<div class="acts"><button type="button" id="change" class="btn"><span>Change one digit</span></button><button type="button" id="back" class="go">Put it back</button></div><p id="what"></p><p class="note small soft">{note}</p>
<fieldset class="row"><legend>One row of the table: the forecast risk of a conflict, then the earlier marks it named, most likely first.</legend><div class="cells"><label class="cell"><span>Risk, in %</span><input type="text" id="risk" inputmode="decimal" maxlength="5"></label><div id="marks"></div></div></fieldset></div>
<div class="out"><div class="in said" role="status"><p id="verdict"></p><p id="count"></p></div>
<div class="pair" id="pair"><div><div class="cloth" id="was" role="img" aria-label="The cloth of the sealed fingerprint"></div><b>{"Sealed in rehearsal" if rehearsal else "Sealed on chain"}</b></div><div><div class="cloth" id="now" role="img" aria-label="The cloth of the fingerprint computed from the row as shown"></div><b>Computed now</b></div></div></div>
<div class="in prints"><div><p class="small">Sealed {where}</p><span class="mono">{root}</span></div><div><p class="small">Computed now from the row as shown</p><span class="mono" id="got"></span></div></div></form></div>
<section class="sheet"><div class="in"><div class="side"><h2 data-rise>What your browser just did</h2></div><ol class="did">
<li><h3>Hash the row</h3><p>The application number, the risk and the marks become a few bytes, and SHA-256 turns them into one hash.</p></li>
<li><h3>Climb</h3><p>It joins that hash with {len(R[0]["path"])} others from the proof, one level at a time, up to the top of the tree over all {size:,} rows.</p></li>
<li>{last_step}</li></ol>
<p class="soft">Six rows are on this page: the first three blocked and the first three approved, in an order set by a public random number (drand round {arch["drand_round"]}), among the rows that name marks. It runs in your browser and sends nothing.</p></div></section>
<section class="sheet"><div class="in"><div class="side"><h2 data-rise>You do not have to trust this page</h2></div><p class="lede">The same check on every row, every miner and every score, from the public files. You need git and <a href="https://docs.astral.sh/uv/getting-started/installation/">uv</a>:</p>
<pre>git clone {REPO} &amp;&amp; cd clearance-subnet
uv run --isolated --no-project --python 3.12 --with numpy --with pandas --with pyarrow \\
    python -m clearance.verify --url {RAW}/{folder}</pre>
<p>The rules are in <a href="{REPO}/blob/main/clearance/protocol/merkle.py">merkle.py</a> and <a href="{REPO}/blob/main/clearance/protocol/leaf.py">leaf.py</a>.</p></div></section>
<script type="application/json" id="data">{json.dumps(data, separators=(",", ":")).replace("<", chr(92) + "u003c")}</script><script>{JS}</script>"""
    page = shell("en", "Clearance: try to change a sealed forecast", "Open one sealed trademark forecast, change a digit, and see the proof fail in your browser.",
                 nav_en(not rehearsal), body, FOOT, head=f"<style>{CSS}</style>", full=True)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "check.html"), "w", encoding="utf-8") as f:
        f.write(page)
    print(json.dumps({"issue": issue, "week": week, "rehearsal": rehearsal, "rows": [(r["p"], r["short"], r["prob"], len(r["marks"]), len(set(r["cited"]) & set(r["marks"]))) for r in R]}))


if __name__ == "__main__":
    main()
