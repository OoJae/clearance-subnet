"""Writes brand/logo/*.svg and the brand sheet, brand/sheet.html. The shapes and colours come from clearance/theme.py, so the site and the files never differ.

    python brand/make.py          then: node brand/render.mjs http://127.0.0.1:PORT/      (pictures; PORT serves the repository)

brand/wordmark.txt is the word "Clearance" in Gabarito, weight 640, tracking -0.026em, as outlines (1000 units per em).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from clearance.theme import BRAZIL, DEEP, ICON, INNER, INNER16, IRON, OUTER, OUTER16, PAPER, RAW, ROSE, WEAK, button, css  # noqa: E402
from clearance.weave import swatch  # noqa: E402

WORD = open(os.path.join(HERE, "wordmark.txt")).read().strip()
WIDTH, CAP = 4200.4, 681
SIZE, SPACE = 1172, 477                # the symbol beside the word, and the space between them: the same proportions as in the bar of the site


def svg(w: float, h: float, body: str) -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:g} {h:g}" role="img"><title>Clearance</title>{body}</svg>\n'


def symbol(outer: str, inner: str) -> str:
    return f'<path fill="{outer}" d="{OUTER}"/><path fill="{inner}" d="{INNER}"/>'


def lockup(outer: str, inner: str, word: str) -> str:
    mid = SIZE / 2
    return svg(SIZE + SPACE + WIDTH, SIZE, f'<g transform="scale({SIZE / 32:g})">{symbol(outer, inner)}</g><path fill="{word}" transform="translate({SIZE + SPACE:g} {mid + CAP / 2:g})" d="{WORD}"/>')


def app(size: int, share: float, back: str, outer: str, inner: str) -> str:
    """The symbol on a filled square, for avatars and app icons. The C is moved a little to the right: its open side weighs less."""
    s = size * share
    return svg(size, size, f'<rect width="{size}" height="{size}" fill="{back}"/><g transform="translate({(size - s) / 2 - s * .02:g} {(size - s) / 2:g}) scale({s / 32:g})">{symbol(outer, inner)}</g>')


FILES = {
    "symbol.svg": svg(32, 32, symbol(BRAZIL, IRON)), "symbol-on-red.svg": svg(32, 32, symbol(PAPER, ROSE)),
    "symbol-one-colour.svg": svg(32, 32, symbol(IRON, IRON)), "symbol-white.svg": svg(32, 32, symbol(PAPER, PAPER)),
    "symbol-16.svg": svg(16, 16, f'<path fill="{BRAZIL}" d="{OUTER16}"/><path fill="{IRON}" d="{INNER16}"/>'),
    "logo.svg": lockup(BRAZIL, IRON, IRON), "logo-on-red.svg": lockup(PAPER, ROSE, PAPER),
    "logo-one-colour.svg": lockup(IRON, IRON, IRON), "logo-white.svg": lockup(PAPER, PAPER, PAPER),
    "avatar.svg": app(512, .5, DEEP, PAPER, ROSE), "avatar-paper.svg": app(512, .5, PAPER, BRAZIL, IRON),
}

SHEET = """
.sheet .in>.side{grid-column:1/5}.sheet .in>*{grid-column:5/13}
.name{min-height:88svh}.name img{width:min(100%,1180px);height:auto;display:block}.name .lede{margin-top:1.6em}
.big{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px}.big>div{display:grid;place-items:center;min-height:clamp(230px,30vw,460px);padding:24px}.big img{width:min(64%,420px);height:auto}
.plan{position:relative;background:var(--paper);border:2px solid var(--iron)}.plan svg{width:min(74%,330px);height:auto;overflow:visible}
.sizes{display:flex;flex-wrap:wrap;gap:34px;align-items:flex-end;margin:30px 0 0}.sizes figure{margin:0;font:500 .8rem/1 var(--data)}.sizes img{display:block;margin-bottom:12px}
.sheet .in>.wideart{grid-column:1/-1}.dye{display:grid;grid-template-columns:4fr 2.4fr 3fr 2fr 1.7fr 2.2fr;gap:4px;min-height:clamp(340px,42vw,620px)}.dye div{padding:18px 16px;display:flex;flex-direction:column;justify-content:flex-end;font:500 .84rem/1.4 var(--data);min-width:0}.dye b{font:640 clamp(1.1rem,1.6vw,1.6rem)/1.1 var(--display);margin-bottom:6px}
.cloths{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:20px;list-style:none;margin:0;padding:0}.cloths b{display:block;font:640 1.1rem/1.15 var(--display);margin:12px 0 4px}.cloths span{font-size:.95rem;line-height:1.4;display:block}
.face{border-top:2px solid var(--iron);padding:22px 0 40px}.face p{max-width:none;margin:0}.face .show{line-height:1;margin:14px 0 18px;overflow-wrap:anywhere}
.rules{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 clamp(24px,4vw,64px)}.rules ul{list-style:none;margin:16px 0 0;padding:0}.rules li{border-top:2px solid var(--iron);padding:14px 0 18px}
.pics{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}.pics figure{margin:0;font:500 .84rem/1.4 var(--data)}.pics img,.pics video{width:100%;height:auto;display:block;margin-bottom:10px}
@media(max-width:860px){.sheet .in>*,.sheet .in>.side{grid-column:1/-1}.cloths,.pics,.rules{grid-template-columns:repeat(2,minmax(0,1fr))}.rules,.pics{grid-template-columns:minmax(0,1fr)}.dye{grid-template-columns:minmax(0,1fr);min-height:0}.dye div{min-height:92px}.dye div:first-child{min-height:220px}.big{grid-template-columns:minmax(0,1fr)}}
"""


def light(h: str) -> float:
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in c)
    return .2126 * r + .7152 * g + .0722 * b


def contrast(a: str, b: str) -> float:
    x, y = sorted((light(a), light(b)), reverse=True)
    return (x + .05) / (y + .05)


def plan() -> str:
    """The symbol with its rule: the space round the logo is as wide as the inner cloth."""
    line = f'fill="none" stroke="{IRON}" stroke-width=".18"'
    return (f'<svg viewBox="-14 -14 60 60" aria-hidden="true">{symbol(BRAZIL, IRON)}<rect x="-14" y="-14" width="60" height="60" {line} stroke-dasharray=".8 .8"/><rect width="32" height="32" {line}/>'
            f'<path {line} d="M32 9H46M32 23H46M39 9V23"/><path {line} d="M9 -14V0M23 -14V0"/></svg>')


def sheet() -> str:
    live = json.load(open(os.path.join(HERE, "..", "page", "live.json"), encoding="utf-8"))["seals"]
    root = {s["kind"]: s["root"] for s in live if s["week"] == 2921}
    dyes = [(BRAZIL, PAPER, "Brazilwood", "The cloth, and the main button on paper"), (DEEP, PAPER, "Deep dye", "The second thread, the bar on top"), (PAPER, IRON, "Gazette white", "Paper, and words on cloth"),
            (IRON, PAPER, "Iron", "Words on paper"), (ROSE, IRON, "Pale rose", "Light"), (RAW, IRON, "Undyed", "Replays, and weeks to come")]
    fields = "".join(f'<div style="background:{b};color:{t}"><b>{n}</b>{b}<br>{contrast(b, t):.1f} to 1<br>{r}</div>' for b, t, n, r in dyes)
    faces = [("--display", "640", "clamp(3rem,9vw,8.5rem)", "Answer key", "Gabarito, for headlines and buttons. Made in Brazil. Its name is the word for an answer key."),
             ("--text", "400", "clamp(1.9rem,4.4vw,4rem)", "Indeferido por marca anterior", "STIX Two Text, for reading: the voice of the gazette."),
             ("--data", "500", "clamp(1.2rem,2.7vw,2.4rem)", root["r1"][:32], "Atkinson Hyperlegible Mono, for seals and numbers in tables. No two characters look alike.")]
    cloth = [(swatch(root["r1"], ""), "Dyed", "This table is sealed on chain."), (swatch(root["r1"], "", dyed=False), "Undyed", "A replay, a rehearsal or a week to come."),
             (swatch(root["owner"], ""), "Another table", "Another seal, so another cloth."), (swatch(root["copy"], ""), "The copier", "The same seal as the first. Anyone can see it.")]
    pic = lambda n, t: f'<figure><img src="pictures/{n}" alt="">{t}</figure>'      # noqa: E731
    body = f"""<section class="top onred name"><div class="in"><h1><img src="logo/logo-on-red.svg" alt="Clearance"></h1><p class="lede">Before the decision it is cloth. After the decision it is paper. The space between two cloths is the name: the distance that a new trademark must keep from every earlier one.</p></div></section>
<section class="sheet"><div class="in"><div class="side"><h2>The logo</h2><p>Two pieces of cloth that never touch. The space between them is the C.</p><p>Keep a space round it as wide as the inner cloth. At 16 pixels, use the small drawing.</p></div>
<div><div class="big"><div class="plan">{plan()}</div><div style="background:var(--brazil)"><img src="logo/logo-on-red.svg" alt=""></div><div style="background:var(--raw)"><img src="logo/logo-one-colour.svg" alt=""></div><div style="background:var(--deep)"><img src="logo/symbol-on-red.svg" alt="" style="width:34%"></div></div>
<div class="sizes">{"".join(f'<figure><img src="logo/symbol{"-16" if s == 16 else ""}.svg" width="{s}" height="{s}" alt="">{s}</figure>' for s in (16, 24, 32, 48, 96))}<figure><img src="logo/logo.svg" width="190" alt="">Smallest with the word: 90 px</figure></div></div></div></section>
<section class="sheet"><div class="in"><div class="side"><h2>The colours</h2><p>The number is the contrast of the words on each field.</p></div><div class="wideart"><div class="dye">{fields}</div><p class="soft" style="margin-top:14px">Quiet text on paper is {WEAK}, {contrast(WEAK, PAPER):.1f} to 1. Red words never stand on undyed cloth: {contrast(BRAZIL, RAW):.1f} to 1 is too little.</p></div></div></section>
<section class="sheet"><div class="in"><div class="side"><h2>The cloth</h2><p>The pattern is data. A seal has 256 bits: they fill 16 by 16 squares, mirrored to the right and down.</p></div><ul class="cloths">{"".join(f"<li>{a}<b>{t}</b><span>{x}</span></li>" for a, t, x in cloth)}</ul></div></section>
<section class="sheet"><div class="in"><div class="side"><h2>The letters</h2></div><div>{"".join(f'<div class="face"><p class="show" style="font-family:var({v});font-weight:{w};font-size:{z};letter-spacing:{"-.03em" if v == "--display" else "0"}">{t}</p><p>{x}</p></div>' for v, w, z, t, x in faces)}</div></div></section>
<section class="sheet"><div class="in"><div class="side"><h2>The parts</h2><p>A button is built like the logo: two pieces and a space. When you point at it, the pattern is laid across thread by thread.</p></div><div>
<div class="acts" style="margin-top:0">{button("#", "Look up an application")}<a class="go" href="#">See the evidence</a></div><div class="onred" style="background:var(--brazil);padding:34px;margin:26px 0;color:var(--paper)"><div class="acts" style="margin:0">{button("#", "Try to change a sealed forecast")}<a class="go" href="#">Skip to the evidence</a></div></div>
<p><span class="tag live">Live on Bittensor testnet, NetUID 756</span> <span class="tag replay">Replay, not live results</span></p><p>Things move for 0.2 to 0.4 seconds under the pointer and for 0.6 to 1 second when they arrive. A visitor can hold everything still.</p></div></div></section>
<section class="sheet"><div class="in"><div class="side"><h2>Do and don’t</h2></div><div class="rules"><div><h3>Do</h3><ul><li>Weave every pattern from a real seal, and say whose.</li><li>Put replay numbers on paper or undyed cloth.</li><li>Leave white for what the government published.</li><li>Say what is unproven, in the same size as the rest.</li></ul></div>
<div><h3>Don’t</h3><ul><li>Draw a pattern that only looks like a seal.</li><li>Close, fill or outline the space in the logo.</li><li>Add card shadows, gradients, a dark mode or a fourth typeface.</li><li>Use the cloth to mean “safe” or “approved”. We have no link to the office.</li></ul></div></div></div></section>
<section class="sheet"><div class="in"><div class="side"><h2>The pictures</h2><p>All of them are drawn by the renderer of the site.</p></div><div class="pics">{pic("cover.jpg", "Cover, 1600 by 900")}{pic("seal.jpg", "One seal, 1600 by 900")}{pic("share.jpg", "Link preview, 1200 by 630")}{pic("header.jpg", "X header, 1500 by 500")}<figure><video src="pictures/clip.mp4" controls muted playsinline preload="metadata" poster="pictures/cover.jpg"></video>Film, 18 seconds, no sound</figure>{pic("avatar-512.png", "Avatar, 512 by 512")}</div></div></section>"""
    return (f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Clearance brand sheet</title><link rel="icon" href="{ICON}">'
            f'<style>{css("../page/static/")}{SHEET}</style></head><body><main>{body}</main></body></html>\n').replace("url(\"../page/static/cloth.svg\")", "none")


if __name__ == "__main__":
    os.makedirs(os.path.join(HERE, "logo"), exist_ok=True)
    for name, art in FILES.items():
        with open(os.path.join(HERE, "logo", name), "w", encoding="utf-8") as fh:
            fh.write(art)
    with open(os.path.join(HERE, "sheet.html"), "w", encoding="utf-8") as fh:
        fh.write(sheet())
    print(len(FILES), "logo files and the sheet")
