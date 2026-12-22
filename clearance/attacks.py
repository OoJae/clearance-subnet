"""Attack miners, run on testnet to show what the rules stop. They are cheap: none needs a model.

    python -I -m clearance.attacks copy --target HOTKEY_SS58 --data DIR --netuid N --genesis-week W ...
    python -I -m clearance.attacks late                      --data DIR --netuid N --genesis-week W ...
    python -I -m clearance.attacks none                      --data DIR --netuid N --genesis-week W ...

copy   repeats the target's commitment under its own hotkey, minutes after it appears and before the deadline,
       mirror URL included, so the target's own reveals would answer for it. Perfect scores for no work, if it
       counted. Stopped by hotkey-bound roots (merkle.bind_root): every item fails G3_proof. For the one week
       sealed before roots were bound, the earlier commitment wins (G3_copy).
late   waits for the gazette, then seals perfect tables for past weeks: probability 1 and the cited marks for
       every refusal, 0 for everything else. Stopped by the block time of its commitments: G1_late.
none   always "no conflict": right 77% of the time and useless. Passes every gate and is scored honestly; it
       never beats the head.

All other options are the reference miner's (clearance.miner.run). Dry run unless --apply.
"""
from __future__ import annotations

import os
import sys
import time

from . import archive
from .chain import TableCommitment
from .miner import run as miner
from .miner.table import Table
from .protocol.horizon import H_WEEKS
from .protocol.leaf import MAX_RANK, P_SCALE, Leaf
from .rpi.queue import QueueIndex, load_items, scored_items


def committed(tx) -> bool:
    return bool(getattr(tx, "success", False)) or (isinstance(tx, dict) and bool(tx.get("dry_run")))


class CopyMiner(miner.Miner):
    """Repeats a rival's commitment of the current week."""

    def __init__(self, a):
        super().__init__(a)
        self.target = a.target

    def copy(self, w: int) -> dict | None:
        c = self.chain.read_table_commitment(self.target, w)
        if c is None:
            self.log(event="copy_waiting", week=w, target=self.target)
            return None
        tx = self.chain.commit_table(self.wallet, TableCommitment(w, c.root, c.n, c.queue_hash, c.mirror, bound=c.bound))
        rec = {"root": c.root.hex(), "n": c.n, "copied_from": self.target, "their_block": c.block,
               "committed": committed(tx), "tx": repr(tx)[:300]}
        if rec["committed"] and self.a.apply:
            self.st["sealed"][str(w)] = rec
            self.save()
        self.log(event="copy", week=w, **rec)
        return rec

    def poll(self) -> None:
        if not self.refresh():
            return
        w = int(self.dates.index.max())
        if w >= self.a.genesis_week and str(w) not in self.st["sealed"] and time.time() < self.deadline(self.dates[w]):
            self.copy(w)


def build_hindsight(data: str, n: int, w: int, path: str, mirror_url: str, hotkey: str) -> TableCommitment:
    """A table for week w holding the true outcome of everything decided in issue n > w."""
    items = load_items(os.path.join(data, "tables"))
    q = QueueIndex(items).queue(w)
    waiting = set(q.tolist())
    truth = {}
    for r in scored_items(items, n).itertuples():
        pid = int(r.pid)
        if pid in waiting:
            truth[pid] = Leaf(pid, P_SCALE * int(r.y), tuple(sorted(int(x) for x in r.cited if int(x) != pid))[:MAX_RANK])
    t = Table.build_fast(w, q, 0, truth)
    t.save(path)
    return t.commitment(mirror_url, hotkey)


class LateMiner(miner.Miner):
    """Seals past weeks once their outcomes are published, then reveals like anyone else."""

    def seal_late(self, n: int, w: int) -> dict:
        with archive.consistent(self.D):
            c = miner.in_child(build_hindsight, self.D, n, w, os.path.join(self.tdir, f"{w}.jsonl.gz"),
                               self.a.mirror_url, self.hotkey_ss58)
        tx = self.chain.commit_table(self.wallet, c)
        rec = {"root": c.root.hex(), "n": c.n, "knows_issue": n, "committed": committed(tx), "tx": repr(tx)[:300],
               "seconds_after_deadline": round(time.time() - self.deadline(self.dates[w]))}
        if rec["committed"] and self.a.apply:
            self.st["sealed"][str(w)] = rec
            self.save()
        self.log(event="late_seal", week=w, **rec)
        return rec

    def poll(self) -> None:
        if not self.refresh():
            return
        n, now = int(self.dates.index.max()), time.time()
        for w in range(max(self.a.genesis_week, n - H_WEEKS), n):
            if now >= self.deadline(self.dates[w]) and self.st["sealed"].get(str(w), {}).get("knows_issue") != n:
                self.seal_late(n, w)
        self.reveal_due(now)


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("copy", "late", "none"):
        sys.exit(__doc__)
    kind = sys.argv.pop(1)
    ap = miner.parser()
    if kind == "copy":
        ap.add_argument("--target", required=True, help="ss58 hotkey to copy")
    a = ap.parse_args()
    if kind == "none":
        a.forecaster = "none"
    miner.loop({"copy": CopyMiner, "late": LateMiner, "none": miner.Miner}[kind](a))


if __name__ == "__main__":
    main()
