"""The two rehearsal scripts from end to end: real tables, reveals, web server, validator and crown test. Only the chain,
the drand value, the clock and the dev keys are pretended."""
import importlib.util
import json
import os
import socket
import sys
import time
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from clearance.chain import decode_payload, encode_payload
from clearance.miner import run as miner
from clearance.validator import run as validator

SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "scripts")
ROLES = ["validator", "miner1", "miner2", "copy", "late", "none"]
KNOWS = '''
import pandas as pd
from clearance.protocol.leaf import Leaf
class Knows:
    """Reads the outcomes that the tables of a rehearsal hold already."""
    def fit(self, tables, week): self.d = pd.read_parquet(tables + "/items.parquet")
    def forecast(self, queue):
        return 100, {int(r.p): Leaf(int(r.p), 900, (int(r.label[0]),)) for r in self.d.itertuples() if r.label_kind == "xix"}
'''


class PretendChain:
    """What every hotkey put on chain, each payload in a block of its own whose time is the time of the call."""
    held, blocks, weights = {}, [], []

    def __init__(self, network, netuid, dry_run=True):
        assert network == "local" and netuid == 2
        self.dry_run = dry_run

    def commit_table(self, wallet, c, max_burn_tao=0.0):
        assert not self.dry_run and c.bound
        self.blocks.append(time.time())
        self.held[wallet.hotkey.ss58_address, c.week] = (encode_payload(c), len(self.blocks) - 1)
        return SimpleNamespace(success=True)

    def read_table_commitment(self, hotkey, week, block=None):
        return decode_payload(*self.held[hotkey, week]) if (hotkey, week) in self.held else None

    def block_timestamp(self, block):
        return int(self.blocks[block])

    def metagraph(self, block=None):
        return {"block": len(self.blocks), "hotkeys": [f"5{r}" for r in ROLES], "coldkeys": ["5Alice"] * 6, "owner_hotkey": "5validator", "owner_coldkey": "5Alice"}

    def hotkeys(self):
        return {f"5{r}": i for i, r in enumerate(ROLES)}

    def set_weights(self, wallet, uids, weights):
        assert wallet.hotkey.ss58_address == "5validator" and not self.dry_run
        self.weights.append(dict(zip(uids, weights)))
        return SimpleNamespace(success=True)


@pytest.fixture
def rehearse(tmp_path, monkeypatch, capsys):
    """Runs one of the scripts on 900 applications, a third of them decided in issue 110 and a third in 111."""
    t, rng, n = tmp_path / "live" / "tables", np.random.default_rng(4), 900
    t.mkdir(parents=True)
    p, end, y = [str(900_000_001 + i) for i in range(n)], rng.integers(0, 3, n), rng.random(n) < .3
    pd.DataFrame({"p": p, "pub_n": rng.integers(100, 109, n), "merit_n": np.where(end < 2, 110 + end, np.nan), "arch_n": np.nan, "opp_n": np.nan,
                  "madri": None, "ap": "Nominativa", "eligible": end < 2, "name": [f"MARCA {i}" for i in range(n)], "nice": [[str(i % 45 + 1)] for i in range(n)],
                  "nac": [[""]] * n, "label_kind": [("xix" if k else "none") if e < 2 else None for e, k in zip(end, y)],
                  "label": [[str(800_000_001 + i % 7)] for i in range(n)], "proc_dec": [f"AGENT {i % 50}" for i in range(n)],
                  "tit_dec": [f"FIRM {i % 90}" for i in range(n)]}).to_parquet(t / "items.parquet")
    pd.DataFrame({"p": p, "n": 100, "name": [f"MARCA {i}" for i in range(n)], "nice": [["1"]] * n, "nac": [[""]] * n, "dep": "2020-01-01"}).to_parquet(t / "marks.parquet")
    pd.DataFrame({"p": p[:1], "n": 105, "c": "IPAS024", "cited": [["800000001"]], "cited_nm": [["ANTIGA"]], "sob": [[""]], "sob_nm": [[""]]}).to_parquet(t / "events.parquet")
    pd.DataFrame({"n": range(100, 112), "date": [str(d.date()) for d in pd.date_range("2024-01-02", periods=12, freq="7D")]}).to_parquet(t / "issues.parquet")
    (tmp_path / "live" / "manifest.json").write_text("{}")
    (tmp_path / "f.py").write_text(KNOWS)
    PretendChain.held, PretendChain.blocks, PretendChain.weights = {}, [], []
    clock, real_time, real_sleep = [0.0], time.time, time.sleep
    monkeypatch.setattr(time, "time", lambda: real_time() + clock[0])
    monkeypatch.setattr(time, "sleep", lambda s: (clock.__setitem__(0, clock[0] + s), real_sleep(.05)))
    for mod in (miner, validator):
        monkeypatch.setattr(mod, "Chain", PretendChain)
        monkeypatch.setattr(mod, "drand_randomness", lambda r: "ab" * 32)
    monkeypatch.setattr(miner, "in_child", lambda fn, *a: fn(*a))
    monkeypatch.setattr(validator, "our_line_works", lambda took: True)
    monkeypatch.setattr(sys, "path", list(sys.path))              # the second script adds its own folder
    monkeypatch.delitem(sys.modules, "localnet_rehearsal", raising=False)

    def go(script, *flags):
        spec = importlib.util.spec_from_file_location(script, os.path.join(SCRIPTS, f"{script}.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        uids = PretendChain("local", 2).hotkeys()
        monkeypatch.setattr(mod, "setup_chain", lambda *a: (2, uids))
        monkeypatch.setattr(mod, "Chain", PretendChain)
        monkeypatch.setattr(mod, "Keypair", SimpleNamespace(create_from_uri=lambda u: SimpleNamespace(ss58_address="5" + u.rsplit("/", 1)[1])))
        monkeypatch.setattr(mod, "bt", SimpleNamespace(Subtensor=lambda network: SimpleNamespace(block=1, read=lambda what, **k: what)))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        monkeypatch.setattr(sys, "argv", [script, "--data", str(tmp_path / "live"), "--port", str(port), *flags])
        code = 0
        try:
            mod.main()
        except SystemExit as e:
            code = e.code
        return code, [json.loads(x) for x in capsys.readouterr().out.splitlines() if x.startswith("{")]
    return go


def test_both_rehearsals_run_to_the_end(rehearse, tmp_path):
    code, said = rehearse("localnet_rehearsal", "--work", f"{tmp_path}/work", "--genesis", "109", "--last", "111", "--challenger", f"{tmp_path}/f.py:Knows")
    assert code == 0 and all(x["ok"] for x in said if "step" in x)
    assert said[-1]["rehearsal"] == "complete" and said[-1]["head_role"] == "miner1"
    per = {x["issue"]: x["miners"] for x in said if "looks" in x and "head" in x and "drand_round" not in x}
    assert set(per) == {110, 111} and all(set(per[n][r]["gates"]) == {"ok"} for n in per for r in ("validator", "miner1", "miner2"))
    assert PretendChain.weights[-1] == {1: 65535}
    # the attackers then meet the tables that this run sealed, on a subnet of their own
    PretendChain.held.clear()
    code, said = rehearse("attack_rehearsal", "--work", f"{tmp_path}/work2", "--tables", f"{tmp_path}/work/data/miner", "--week", "110", "--deadline-minutes", "1")
    gates = {x["miner"]: list(x["gates"]) for x in said if "miner" in x}
    assert code == 0 and said[-1]["ok"] and gates == {"validator": ["ok"], "miner1": ["ok"], "miner2": ["no_commitment"], "copy": ["G3_proof"], "late": ["G1_late"], "none": ["ok"]}
