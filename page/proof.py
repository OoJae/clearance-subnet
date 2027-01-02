"""Build check.html: anyone can open one revealed forecast, change a digit and watch the proof fail, in the browser.

    python page/proof.py --out OUT --bundle BUNDLE_DIR [--issue N] [--hotkey SS58]

BUNDLE_DIR is a directory written by clearance.bundle --archive (the public verify/ or rehearsal-2919/). The page holds
six revealed rows with their proofs and the fingerprint the miner sealed, and recomputes the proof itself: nothing is
fetched. A public random number draws the rows, so they are not our choice.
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
from build import RAW, REPO, shell  # noqa: E402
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
JS = r"""
(function(){
var K=[],H0=[],D=JSON.parse(document.getElementById('data').textContent),$=function(i){return document.getElementById(i)};
""" + HASH + r"""function seal(p,prob,marks,r){var h=climb(sha([0].concat(leaf(p,prob,marks))),r.i,D.size,r.path);return h&&hex(D.bound?sha(txt('clearance/bind/v1').concat(h,txt(D.hotkey))):h)}
window.clearanceSeal=seal;var cur=0;
function read(){var v=$('risk').value.trim().replace(',','.'),prob=Math.round(parseFloat(v)*10),bad=!/^\d+(\.\d)?$/.test(v)||prob>1000,m=[];document.querySelectorAll('#marks input').forEach(function(x){var s=x.value.trim();if(!/^\d{1,9}$/.test(s)||+s===0)bad=true;else m.push(+s)});
if(new Set(m).size!==m.length)bad=true;return{prob:prob,marks:m,bad:bad}}
function show(){var r=D.rows[cur],v=read(),out=v.bad?null:seal(+r.p,v.prob,v.marks,r),ok=out===D.root;$('got').textContent='';if(out)out.split('').forEach(function(c,i){if(c===D.root[i])$('got').append(c);else{var u=document.createElement('mark');u.textContent=c;$('got').append(u)}});else $('got').textContent='none: this is not a valid row';
var b=$('verdict');b.className=ok?'ok':'no';b.textContent=ok?'Match. This row was in the sealed table.':'No match. This row was not in the sealed table.';$('back').disabled=ok;document.querySelectorAll('#marks input,#risk').forEach(function(x){x.classList.toggle('moved',x.value!==x.dataset.was)})}
function fill(){var r=D.rows[cur];$('risk').dataset.was=$('risk').value=(r.prob/10).toFixed(1);var o=$('marks');o.textContent='';r.marks.forEach(function(m,i){var l=document.createElement('label'),n=document.createElement('input');l.append('No. '+(i+1)+(r.cited.indexOf(m)>=0?', cited ':' '));n.dataset.was=n.value=('00000000'+m).slice(-9);n.inputMode='numeric';n.maxLength=9;n.className='mono';if(r.cited.indexOf(m)>=0)l.className='hit';l.append(n);o.append(l)});$('what').textContent=r.what;show()}
D.rows.forEach(function(r,i){var o=document.createElement('option');o.value=i;o.textContent='Application '+r.p+', '+r.short;$('pick').append(o)});
$('pick').onchange=function(){cur=+this.value;fill()};$('form').addEventListener('input',function(x){if(x.target.id!=='pick')show()});$('form').addEventListener('submit',function(x){x.preventDefault()});$('back').onclick=fill;
$('change').onclick=function(){fill();var n=document.querySelector('#marks input'),d=(+n.value[8]+1)%10;n.value=n.value.slice(0,8)+d;show()};fill();$('app').hidden=false})();
"""
CSS = """<style>.lab{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:26px 40px;align-items:start;margin:26px 0}@media(max-width:820px){.lab{grid-template-columns:minmax(0,1fr)}}
.lab label{display:block;font-size:15px;color:var(--soft)}.lab input,.lab select{font:inherit;color:var(--ink);background:var(--card);border:1px solid var(--soft);border-radius:5px;padding:7px 9px;width:100%;font-size:16px}.lab #risk{width:110px}
.lab :focus-visible{outline:3px solid var(--bar);outline-offset:2px}#marks{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:9px 14px;margin:6px 0 16px}#marks .hit{color:var(--green);font-weight:650}.lab input.moved{border-color:var(--amber);background:var(--amberbg)}
.lab p{margin:12px 0}.lab button{font:inherit;font-weight:650;font-size:16px;padding:9px 16px;border-radius:6px;border:1px solid var(--green);background:none;color:var(--green);cursor:pointer;margin:0 8px 8px 0}.lab #change{background:var(--green);color:var(--bg)}.lab button:disabled{opacity:.45;cursor:default}
.seal{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:16px 20px}@media(min-width:821px){.seal{position:sticky;top:16px}}.seal small{display:block;color:var(--soft);font-size:14px}.seal .mono{display:block;font-size:15px;line-height:1.6;margin:2px 0 16px;min-height:3.2em}.seal mark{background:var(--amberbg);color:var(--amber)}
#verdict{font-size:20px;font-weight:700;line-height:1.3;padding:14px 20px;margin:0 -20px -16px;border-radius:0 0 8px 8px}.ok{background:var(--livebg);color:var(--green)}.no{background:var(--amberbg);color:var(--amber)}</style>"""
KIND = {"none": ("not blocked", "Decision in the gazette: not blocked by an earlier mark."),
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
            hit = {int(m) for m in r.label if m.isdigit()} & set(lf.earlier)
            found = "The mark the examiner cited is on the list, in green." if hit else "The mark the examiner cited is not on the list."
            out.append((hashlib.sha256((arch["randomness"] + r.p).encode()).hexdigest(), {
                "p": r.p, "i": x["i"], "path": x["path"], "prob": lf.p_conflict, "marks": list(lf.earlier), "short": KIND[r.label_kind][0],
                "what": KIND[r.label_kind][1].format(found), "cited": [int(m) for m in r.label if m.isdigit()] if r.label_kind != "none" else []}))
    out = [r for _, r in sorted(out, key=lambda x: x[0])]
    return [r for r in out if r["short"] != "not blocked"][:3] + [r for r in out if r["short"] == "not blocked"][:3], [week, root, size, block, bound]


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
    data = {"root": root, "size": size, "hotkey": hotkey, "bound": bound, "rows": R}
    last_step = ("<b>Bind</b><p>It hashes the top together with the miner’s public key. A copier who seals the same fingerprint under another key fails here.</p>" if bound else
                 "<b>Compare</b><p>The top of the tree is the sealed fingerprint. This is one of our first two tables, sealed on 22 December, before the miner’s public key became part of every seal. "
                 "A copier repeated this seal and got nothing: it counts only for the miner who sealed it first. In later tables the key is hashed in too.</p>")
    where = (f"on our private rehearsal chain, block {block:,}" if rehearsal else
             f'on Bittensor testnet, <a href="https://polkadot.js.org/apps/?rpc=wss%3A%2F%2Ftest.finney.opentensor.ai#/explorer/query/{block}">block {block:,}</a>')
    tag = ('<span class="tag replay">Rehearsal on a private chain, public files</span>' if rehearsal else '<span class="tag live">Live on Bittensor testnet, NetUID 756</span>')
    lede = (f"This row comes from our last rehearsal, on real gazette data. We moved the calendar by {round(arch['deadline_shift_days'])} days for it, so it shows how the seal works and says nothing about accuracy." if rehearsal else
            f"This is a real row from the table for gazette issue {week}, sealed before issue {issue} was published. The office decided the application in issue {issue}, so the row is now open.")
    folder = "rehearsal-2919" if rehearsal else "verify"
    body = f"""{CSS}<section class="hero">{tag}<h1>Try to change a sealed forecast</h1>
<p class="lede">{lede} Change any number: your browser recomputes the fingerprint, and it no longer matches the one that was sealed.</p>
<noscript><p>This page computes in your browser and needs JavaScript. The command below does the same check without it.</p></noscript>
<div id="app" hidden><form id="form" class="lab" autocomplete="off"><div><label>Which row <select id="pick"></select></label><p id="what"></p>
<label>Forecast risk of a conflict, in % <br><input id="risk" inputmode="decimal" maxlength="5"></label><p style="margin-bottom:0">Earlier marks it named, most likely first</p><div id="marks"></div>
<button type="button" id="change">Change one digit</button><button type="button" id="back">Put it back</button></div>
<div class="seal"><small>Sealed {where}</small><span class="mono">{root}</span><small>Computed now from the row as shown</small><span class="mono" id="got"></span><div id="verdict" role="status"></div></div></form></div></section>
<section><h2>What your browser just did</h2><ol class="steps">
<li><b>Hash the row</b><p>The application number, the risk and the marks become a few bytes, and SHA-256 turns them into one hash.</p></li>
<li><b>Climb</b><p>It joins that hash with {len(R[0]["path"])} others from the proof, one level at a time, up to the top of the tree over all {size:,} rows.</p></li>
<li>{last_step}</li></ol>
<p class="soft" style="margin-top:18px">Six rows are on this page: the first three blocked and the first three not blocked, in an order set by a public random number (drand round {arch["drand_round"]}), among the rows that name marks. The page fetches nothing.</p></section>
<section><h2>You do not have to trust this page</h2><p>The same check on every row, every miner and every score, from the public files:</p>
<pre>git clone {REPO} &amp;&amp; cd clearance-subnet
uv run --isolated --no-project --python 3.12 --with numpy --with pandas --with pyarrow \\
    python -m clearance.verify --url {RAW}/{folder}</pre>
<p>The rules are in <a href="{REPO}/blob/main/clearance/protocol/merkle.py">merkle.py</a> and <a href="{REPO}/blob/main/clearance/protocol/leaf.py">leaf.py</a>.</p></section>
<script type="application/json" id="data">{json.dumps(data, separators=(",", ":")).replace("<", chr(92) + "u003c")}</script><script>{JS}</script>"""
    page = shell("en", "Clearance: try to change a sealed forecast", "Open one sealed trademark forecast, change a digit, and see the proof fail in your browser.",
                 [("Home", "index.html"), ("Accuracy", "index.html#accuracy"), ("Doubts", "index.html#doubts"), ("Pitch", "pitch.html"), ("Code", REPO)], body,
                 "<p>Built from public data of Brazil’s INPI, with no link to INPI. The forecasts are statistics, not legal advice.</p>")
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "check.html"), "w", encoding="utf-8") as f:
        f.write(page)
    print(json.dumps({"issue": issue, "week": week, "rehearsal": rehearsal, "rows": [(r["p"], r["short"], r["prob"], len(r["marks"]), len(set(r["cited"]) & set(r["marks"]))) for r in R]}))


if __name__ == "__main__":
    main()
