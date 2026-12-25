"""The results page says what the archive says: calibration, the ten riskiest, attackers and who got weight."""
import json

import pandas as pd

from clearance import report
from clearance.miner.table import Table, reveals_for_issue, write_reveals
from clearance.protocol.leaf import Leaf
from clearance.rpi.queue import QueueIndex, scored_items

N, G, RND = 2921, 2920, "ab" * 32
LEAF = lambda p: Leaf(p, 650 if (p - 900000001) % 4 == 0 else 50 if p % 2 else 610, (900000999,))


def seal(t, hk, mirror, block=777):
    c = t.commitment(mirror, hk)
    return {str(t.week): [t.week, c.root.hex(), c.n, c.queue_hash.hex(), mirror, block, True]}


def world(tmp_path, attack_weight=0, change=None, records=None, first=G):
    """One issue's page. `change` edits the archived issue, `records` the head's reveals."""
    it = pd.DataFrame([{"p": f"{900000001 + i:09d}", "pid": 900000001 + i, "pub_n": 2900, "merit_n": N, "arch_n": None, "madri": None, "ap": "Nominativa",
                        "label_kind": "xix" if i % 4 == 0 else "def", "label": ["900000999"] if i % 4 == 0 else None, "eligible": True, "proc_dec": "A", "tit_dec": "B",
                        "nice": ["25"], "name": None} for i in range(40)])
    qi, dec = QueueIndex(it), [(int(p), 2900) for p in it.pid]
    tabs = {hk: Table.build(G, qi.queue(G), f) for hk, f in (("HEAD", LEAF), ("OWN", lambda p: Leaf(p, 300)))}
    for hk, t in tabs.items():
        rec = reveals_for_issue(N, dec, RND, {G: t}, genesis=G)
        write_reveals(str(tmp_path / "kept" / hk / "reveals" / f"{N}.jsonl.gz"), records(rec) if records and hk == "HEAD" else rec)
    s = len(scored_items(it, N))
    ok = lambda e: {"items": s, "mean_error": e, "gates": {"ok": s}}
    rec = {"issue": N, "head": "HEAD", "genesis_week": first, "deadline_shift_days": 0.0, "randomness": RND, "drand_round": 12345678, "uid_of": {"OWN": 0, "HEAD": 1, "COPY": 2},
           "uids": [1, 2] if attack_weight else [1], "weights": [100 - attack_weight, attack_weight] if attack_weight else [65535],
           "miners": {"OWN": ok(.40), "HEAD": ok(.30), "COPY": {"items": s, "mean_error": 1.2, "gates": {"G3_proof": s, "no_week": 3}}},
           "commitments": {**{hk: seal(t, hk, f"https://m.example/{hk}") for hk, t in tabs.items()}, "COPY": {}},
           "on_time": {"HEAD": {str(G): True}, "OWN": {str(G): True}, "COPY": {}}, "block_times": {"777": 1798200000}}
    if change:
        change(rec)
    dates = pd.Series({G: "2026-12-22", N: "2026-12-29"})
    who = {"OWN": {"name": "R0", "kind": "owner"}, "HEAD": {"name": "R1", "kind": "r1"}, "COPY": {"name": {"pt": "Copiador", "en": "Copier"}, "kind": "copy"}}
    return report.facts(rec, dates, it, qi, who, {}, {f"{900000001:09d}": "<b>MARCA</b> # 1"}, tmp_path.as_uri())


def test_facts(tmp_path):
    f = world(tmp_path)
    assert f["items"] == 40 and not f["rehearsal"] and f["conflicts"] == .25 and f["block_time"] == 1798200000
    assert sum(b["n"] for b in f["bands"]) == 40
    assert [b["y"] for b in f["bands"] if b["a"] == 0] == [0] and len(f["top"]) == 10 and all(r["p"] == 650 and r["rank"] == 1 for r in f["top"])
    assert [m["hotkey"] for m in f["miners"]] == ["HEAD", "OWN", "COPY"] and f["miners"][2]["gate"] == "G3_proof"


def test_pages(tmp_path):
    f = world(tmp_path)
    pt, en = report.page("pt", [f], "https://x/y", 756), report.page("en", [f], "https://x/y", 756)
    assert "&lt;b&gt;MARCA&lt;/b&gt; # 1" in pt and "<b>MARCA" not in pt
    assert "Copiador" in pt and "Copier" in en and "Ensaio." not in pt and "25% menos" in pt and "0,300" in pt and "0.300" in en
    assert "12345678" in pt and "--netuid 756" in en
    assert "Não recebe peso de mineração." in pt and "It gets no miner weight." in en and "ever paid" not in en and "unca é paga" not in pt
    assert report.T["en"]["won"] not in en and "(`G3_proof`) | 0% |" in report.ledger([f])


def test_page_says_so_when_an_attack_wins(tmp_path):
    f = world(tmp_path, attack_weight=40)
    assert report.T["en"]["won"] in report.page("en", [f], "", None) and "| 40% |" in report.ledger([f])
    json.dumps(report.T["en"]["dec"])
