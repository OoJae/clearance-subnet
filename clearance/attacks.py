"""Attack miners, run on testnet to show what the rules stop. They are cheap: none needs a model.

    python -I -m clearance.attacks copy --target HOTKEY_SS58 --data DIR --netuid N --genesis-week W ...
    python -I -m clearance.attacks late                      --data DIR --netuid N --genesis-week W ...
    python -I -m clearance.attacks none                      --data DIR --netuid N --genesis-week W ...

copy   repeats the target's commitment under its own hotkey, minutes after it appears and before the deadline,
       mirror URL included, so the target's own reveals would answer for it. Perfect scores for no work, if it
       counted. Stopped by hotkey-bound roots (merkle.bind_root): every item fails G3_proof. The two tables
       sealed before roots were bound count only for the hotkeys named in chain.LEGACY_SEALS (G3_copy).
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

from .chain import TableCommitment
from .miner import run as miner
from .miner.table import Table
from .protocol.horizon import H_WEEKS
from .protocol.leaf import MAX_RANK, P_SCALE, Leaf
from .rpi.queue import QueueIndex, load_items, scored_items


class CopyMiner(miner.Miner):
    """Repeats a rival's commitment of the current week."""

    def __init__(self, a):
        super().__init__(a)
        self.target = a.target

    def elsewhere(self, weeks) -> list[int]:
        return []                              # it never has a table, and nothing to reveal

    def copy(self, w: int) -> dict | None:
        c = self.chain.read_table_commitment(self.target, w)
        if c is None:
            self.log(event="copy_waiting", week=w, target=self.target)
            self.failed.append(f"There is nothing to copy yet: {self.target} has not sealed week {w}.")
            return None
        tx = self.chain.commit_table(self.wallet, TableCommitment(w, c.root, c.n, c.queue_hash, c.mirror, bound=c.bound))
        rec = {"root": c.root.hex(), "n": c.n, "copied_from": self.target, "their_block": c.block,
               "committed": self.landed(w, tx), "tx": repr(tx)[:None if self.dry else 300]}
        if rec["committed"]:
            self.st["sealed"][str(w)] = rec
            self.save()
        self.log(event="copy", week=w, **rec)
        if self.dry:
            self.built = w
            print(f"Dry run: nothing was sent. {self.outlook(w)}", flush=True)
        return rec

    def poll(self) -> None:
        if not self.refresh():
            return
        w = int(self.dates.index.max())
        if self.due(w):
            if self.dry or time.time() < self.deadline(self.dates[w]):
                self.copy(w)
            else:
                self.failed.append(self.missed(w))


def build_hindsight(data: str, n: int, w: int, path: str | None, mirror_url: str, hotkey: str) -> tuple:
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
    if path:
        t.save(path)
    return t.commitment(mirror_url, hotkey), {}


class LateMiner(miner.Miner):
    """Seals past weeks once their outcomes are published, then reveals like anyone else."""

    def seal_late(self, n: int, w: int) -> dict:
        c, _, tx, ok = self.commit(w, build_hindsight, n, late=True)
        rec = {"root": c.root.hex(), "n": c.n, "knows_issue": n, "committed": ok, "tx": tx,
               "seconds_after_deadline": round(time.time() - self.deadline(self.dates[w]))}
        if ok or self.dry:                 # a dry run only remembers it: save() writes nothing
            self.st["sealed"][str(w)] = rec
            self.save()
        self.log(event="late_seal", week=w, **rec)
        if self.dry:
            print("Dry run: nothing was sent, and the table was not kept. --apply would sign and send this commitment, "
                  f"after the deadline of week {w}.", flush=True)
        return rec

    def poll(self) -> None:
        if not self.refresh():
            return
        n, now = int(self.dates.index.max()), time.time()
        for w in range(max(self.a.genesis_week, n - H_WEEKS), n):
            if now >= self.deadline(self.dates[w]) and self.st["sealed"].get(str(w), {}).get("knows_issue") != n:
                self.seal_late(n, w)
        if not self.dry:                   # it kept no table to reveal from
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
