"""The look keeps its promises: text can be read, every page finds its files, nothing loads from outside, and a replay
never stands on red. Builds the site as it is without a scored week, and the results page from a small world."""
import html
import json
import os
import re
import subprocess
import sys
from html.parser import HTMLParser

import pytest
from test_report import world

from clearance import report, theme, weave

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "page")
NEEDS = ("replay_numbers.json", "live.json", "miners.json", "static/stills/0-wide.webp", "static/fonts/gabarito.woff2")
ELSEWHERE = {"check.html": "proof.py", "pitch.html": "pitch.py", "lookup.html": "lookup.py", "pt/consulta.html": "lookup.py"}      # written by other scripts
CARD, CODE, SLIP = "#FFFFFF", "#DFE2E7", "#D8D5D0"      # --card and --code of the theme, and the forecast's slip on the landing page
# text, background, and where the two meet
PAIRS = [(theme.IRON, theme.PAPER, "body text"), (theme.WEAK, theme.PAPER, "quiet text"), (theme.BRAZIL, theme.PAPER, "links"), (theme.IRON, theme.RAW, "replay tag, raw band"),
         (theme.IRON, weave.UNDYED_GROUND, "raw band, on the darker threads"), (theme.PAPER, theme.BRAZIL, "buttons, live tag, dyed cloth"), (theme.PAPER, theme.DEEP, "bar, footer, dyed cloth"),
         (theme.ROSE, theme.DEEP, "marks on the bar"), (theme.IRON, theme.ROSE, "a button on red, pointed at"), (theme.PAPER, theme.IRON, "text on iron"), (theme.IRON, CARD, "fields"),
         (theme.WEAK, CARD, "quiet text in fields"), (theme.BRAZIL, CARD, "links in fields"), (theme.IRON, CODE, "commands"), (theme.IRON, SLIP, "the forecast's slip")]
TOO_WEAK = [(theme.BRAZIL, theme.RAW), (theme.WEAK, theme.RAW)]      # so neither links nor quiet text may stand on raw cloth
VOID = {"meta", "link", "img", "br", "source", "input", "hr"}


def contrast(a: str, b: str) -> float:
    def light(c: str) -> float:
        v = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        return sum(k * (x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4) for k, x in zip((.2126, .7152, .0722), v))
    hi, lo = sorted((light(a), light(b)), reverse=True)
    return (hi + .05) / (lo + .05)


class Page(HTMLParser):
    """What a page refers to and what it would load, its anchors, its words, and what stands inside what."""

    def __init__(self, text: str):
        super().__init__()
        self.stack, self.ids, self.links, self.loads, self.wrong, self.words, self.cloths = [], set(), [], [], [], [], []
        self.feed(text)

    def handle_starttag(self, tag, attrs, closed=False):
        a = {k: v or "" for k, v in attrs}
        cls, around = set(a.get("class", "").split()), set().union(*(c for _, c in self.stack))
        self.ids |= {a["id"]} if "id" in a else set()
        if tag == "a":
            self.links.append(a.get("href", ""))
        self.loads += [a[k] for k in ("src", "poster") if k in a] + ([a["href"]] if tag == "link" else []) + [x.split()[0] for x in a.get("srcset", "").split(",") if x.strip()]
        self.loads += re.findall(r"url\(\s*[\"']?([^\"')]+)", a.get("style", ""))
        if "replay" in cls and "onred" in around:
            self.wrong.append("a replay on red")
        if tag == "a" and any(t == "a" for t, _ in self.stack):
            self.wrong.append("a link inside a link")
        if around & {"raw", "replay"} and (tag == "a" and not cls & {"btn", "go"} or "soft" in cls):
            self.wrong.append(f"text too weak for raw cloth: {tag} {a}")
        if tag == "path" and "swatch" in around:
            self.cloths.append((a["fill"], a["d"]))
        if not closed and tag not in VOID:
            self.stack.append((tag, cls))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs, closed=True)

    def handle_endtag(self, tag):
        if any(t == tag for t, _ in self.stack):
            while self.stack.pop()[0] != tag:
                pass

    def handle_data(self, data):
        inside = self.stack[-1][0] if self.stack else ""
        if inside == "style":
            self.loads += re.findall(r"url\(\s*[\"']?([^\"')]+)", data)
        elif inside == "script":
            self.loads += re.findall(r"import\(\s*[\"']([^\"']+)", data)
        else:
            self.words.append(data)


def outside(loads: list[str]) -> list[str]:
    return [u for u in loads if re.match(r"(https?:)?//", u)]


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    if gone := [f for f in NEEDS if not os.path.exists(os.path.join(PAGE, f))]:
        pytest.skip(f"page/ lacks {', '.join(gone)}")
    out = tmp_path_factory.mktemp("site")
    done = subprocess.run([sys.executable, os.path.join(PAGE, "build.py"), "--out", str(out)], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    return out, {p.relative_to(out).as_posix(): p.read_text(encoding="utf-8") for p in sorted(out.rglob("*.html"))}


def test_text_can_be_read():
    bad = [f"{where}: {contrast(a, b):.2f}" for a, b, where in PAIRS if contrast(a, b) < 4.5]
    assert not bad
    assert all(contrast(a, b) < 4.5 for a, b in TOO_WEAK)      # when this fails, the rule against them can go
    root = dict(re.findall(r"--(\w+):(#\w+)", theme.TOKENS))
    assert root["card"].upper() == "#FFF" and root["code"].upper() == CODE and not re.search(r"#[0-9a-fA-F]{3,8}\b", report.CSS)


def test_every_page_finds_its_files(site):
    out, pages = site
    known = {n: Page(s) for n, s in pages.items()}
    missing = []
    for name, p in known.items():
        for u in {*p.links, *p.loads}:
            if re.match(r"(https?|data|mailto):", u):
                continue
            path, _, anchor = u.partition("#")
            to = os.path.normpath(os.path.join(os.path.dirname(name), path)) if path else name
            to = os.path.normpath(os.path.join(to, "index.html")) if (out / to).is_dir() else to
            if to in ELSEWHERE:
                with open(os.path.join(PAGE, ELSEWHERE[to]), encoding="utf-8") as f:
                    if os.path.basename(to) not in f.read():
                        missing.append(f"{name}: {ELSEWHERE[to]} no longer writes {to}")
            elif not (out / to).is_file() or anchor and to in known and anchor not in known[to].ids:
                missing.append(f"{name}: {u}")
    for f in (out / "static").glob("*.js"):
        s = f.read_text(encoding="utf-8")
        missing += [f"{f.name}: {u}" for u in re.findall(r"from\s*[\"'](\.[^\"']+)", s) if not (f.parent / u).is_file()]
        missing += [f"{f.name}: {u}" for u in re.findall(r"https?://[^\"'\s]+", s) if "www.w3.org" not in u]
    assert not missing, "\n".join(missing)
    assert not {n: outside(p.loads) for n, p in known.items() if outside(p.loads)}


def test_replays_stay_off_red_and_cloth_is_real(site):
    _, pages = site
    with open(os.path.join(PAGE, "live.json"), encoding="utf-8") as f:
        real = {weave.outline(s["root"]) for s in json.load(f)["seals"]} | {"M0 0h64v64H0z"}
    for name, s in pages.items():
        p = Page(s)
        assert not p.wrong, name
        assert {d for _, d in p.cloths} <= real, f"{name}: a pattern that nobody sealed"
    assert {"accuracy", "doubts", "live", "check", "how", "attacks"} <= Page(pages["index.html"]).ids


def test_the_landing_page_says_what_the_replay_says(site):
    s = site[1]["index.html"]
    with open(os.path.join(PAGE, "replay_numbers.json"), encoding="utf-8") as f:
        N = json.load(f)
    S = json.load(open(os.path.join(PAGE, "similarity.json"), encoding="utf-8")) if os.path.exists(os.path.join(PAGE, "similarity.json")) else None
    text = re.sub(r"\s+", " ", " ".join(Page(s).words))
    p0, ex = (lambda x: f"{100 * x:.0f}%"), next(r for r in N["examples"]["rows"] if r["rank"])
    r0, r1, fifth, rate, tenth = N["r0"]["any_of_ten"], N["r1"]["any_of_ten"], N["riskiest_fifth_finds"], N["conflict_rate"], N["blocked_by_tenth"]
    look = [p0(r0), *([p0(S["value"])] if S else []), p0(r1)]
    sourced = {*look, p0(rate), p0(ex["risk"]), p0(fifth), p0(1 - fifth), f"{100 * N['above_half']:.1f}%"}
    assert set(re.findall(r"\d+(?:\.\d+)?%", text)) == sourced | {"3%", "50%"}      # those two are the crown margin and the word "above"
    assert re.findall(r"<i style=\"--v:([\d.]+)", s) == [f"{100 * v:.1f}" for v in (tenth[0], rate, tenth[-1])]
    assert re.findall(r"<b>(\d+)</b><span>", s) == [f"{100 * v:.0f}" for v in (tenth[0], rate, tenth[-1])]
    assert re.findall(r"</i><b>(\d+%)</b>", s) == look
    weeks = N["issues"][1] - N["issues"][0] + 1
    for pattern, value in ((r"([\d,]+) real decisions", f"{N['decisions']:,}"), (r"(\d+) weekly gazettes", str(weeks)), (r"(\d+) replayed weeks", str(weeks)), (r"application (\d{9})", ex["p"]),
                           (r"number (\d+) on our list", str(ex["rank"])), (r"The gazette, issue (\d+)", str(N["examples"]["issue"]))):
        assert set(re.findall(pattern, text)) == {value}, pattern


def test_results_alone_and_on_the_site(tmp_path):
    live = world(tmp_path)
    old, front = {**live, "rehearsal": True}, '<a href="how.html"></a><a href="evidence.html#doubts"></a><a href="lookup.html"></a>'
    for lang, other, home in (("en", "index.html", "../index.html"), ("pt", "en.html", "../pt/index.html")):
        alone, there = report.page(lang, [live], "https://x/y", 756), report.page(lang, [live], "https://x/y", 756, front)
        assert set(Page(alone).links) == {"#main", "index.html", "en.html"} and {home, "../lookup.html" if lang == "en" else "../pt/consulta.html", "../evidence.html", other} <= set(Page(there).links)
        assert "../how.html" not in report.page(lang, [live], "", 756, '<a href="evidence.html"></a>')
        for s in (alone, there, report.page(lang, [old], "", None)):
            assert s.count("<strong>Clearance</strong>") == 1 and "<img" not in s and not outside(Page(s).loads)
            put = s.replace("<strong>Clearance</strong>", f'<strong><a href="{home}">Clearance</a></strong>')      # what the publisher does
            assert not Page(put).wrong and home in Page(put).links


def test_results_dye_only_what_was_sealed(tmp_path):
    live = world(tmp_path)
    old, dyed = {**live, "rehearsal": True}, weave.outline(live["root"])
    s = report.page("en", [old, live], "", 756, todo=((2922, "2027-01-05"),))
    assert Page(s).cloths == [(weave.UNDYED, "M0 0h64v64H0z"), (weave.UNDYED_GROUND, dyed), (weave.GROUND, "M0 0h64v64H0z"), (weave.FIGURE, dyed), (weave.UNDYED, "M0 0h64v64H0z")]
    assert "RPI 2922" in s and "2027-01-09 03:00 UTC" in s and "RPI 2922" not in report.page("en", [live], "", 756)
    s = report.page("en", [old], "", 756)
    assert html.escape(report.T["en"]["rehearsal"]) in s and 'class="top raw"' in s and "tag live" not in s and weave.FIGURE not in "".join(f for f, _ in Page(s).cloths)
