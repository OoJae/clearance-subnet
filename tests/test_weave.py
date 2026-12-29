"""A seal drawn as cloth: Python and the browser draw the same outline, and another seal gives another cloth."""
import json
import os
import random
import shutil
import subprocess

import pytest

from clearance import weave

JS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "page", "static", "weave.js")
REAL = ["792a923742f649265dbf52a0c8af65a1f854ff6cff3592a985b5dcb1aecb89df",      # our model's table of week 2921, on NetUID 756
        "3a4dc71675efdb059d3ac8858b4ec346d261b32d857958f9fee865e3da74a5d2"]      # the owner's baseline of the same week
CHANCE = [f"{random.Random(k).getrandbits(256):064x}" for k in range(24)]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_browser_draws_the_same_cloth(tmp_path):
    roots = [*REAL, "0" * 64, "f" * 64, *CHANCE]
    shutil.copy(JS, tmp_path / "weave.mjs")          # .mjs: then every version of node reads it as a module
    (tmp_path / "run.mjs").write_text("import{cells,outline}from'./weave.mjs';let bad=0;try{outline('12')}catch{bad=1}\n"
                                      "console.log(JSON.stringify([bad,JSON.parse(process.argv[2]).map(r=>[cells(r),outline(r)])]))")
    out = subprocess.run(["node", str(tmp_path / "run.mjs"), json.dumps(roots)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    refused, drawn = json.loads(out.stdout)
    assert refused and drawn == [[weave.cells(r), weave.outline(r)] for r in roots]


def test_plain_and_full_cloth():
    assert weave.outline("0" * 64) == "" and weave.outline("f" * 64).count("M") == 1
    with pytest.raises(ValueError):
        weave.outline("12")


def test_every_bit_of_the_seal_shows():
    root = int(REAL[0], 16)
    cloths = {weave.outline(f"{root ^ (1 << bit):064x}") for bit in range(256)}
    assert len(cloths) == 256 and weave.outline(REAL[0]) not in cloths


def test_only_sealed_tables_are_dyed():
    dyed, raw, plain = weave.swatch(REAL[0]), weave.swatch(REAL[0], dyed=False), weave.swatch(None)
    assert weave.FIGURE in dyed and weave.outline(REAL[0]) in dyed and weave.outline(REAL[0]) in raw
    assert not any(red in art for red in (weave.FIGURE, weave.GROUND) for art in (raw, plain)) and plain.count("<path") == 1


def test_the_table_of_the_landing_page_fills_its_cloth():
    assert weave.threads(650076) == (852, 763, 0) and weave.threads(650077) == (852, 763, 1)
