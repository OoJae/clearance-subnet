"""Who sealed what on NetUID 756, read from the chain. Read-only.

    python page/live.py --weeks 2920 2921 > page/live.json

page/miners.json says who is who. A new hotkey appears as an independent miner.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from clearance.chain import Chain  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--weeks", type=int, nargs="+", required=True)
    ap.add_argument("--netuid", type=int, default=756)
    a = ap.parse_args()
    who = json.load(open(os.path.join(HERE, "miners.json"), encoding="utf-8"))
    ch = Chain("test", a.netuid)
    head = ch.metagraph()["block"]
    out = {"netuid": a.netuid, "read_at_block": head, "read_at": utc(ch.block_timestamp(head)), "seals": []}
    for hk, uid in sorted(ch.hotkeys().items(), key=lambda x: x[1]):
        for w in a.weeks:
            t = ch.read_table_commitment(hk, w)
            if t is not None:
                out["seals"].append({"week": w, "uid": uid, "hotkey": hk, "kind": who.get(hk, {}).get("kind", "miner"), "block": t.block,
                                     "time": utc(ch.block_timestamp(t.block)), "root": t.root.hex(), "rows": t.n})
    print(json.dumps(out, indent=1))


def utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M")


if __name__ == "__main__":
    main()
