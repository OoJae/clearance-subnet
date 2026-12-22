"""Seal a weekly table, keep it private, and reveal only decided items with Merkle proofs.

    table = Table.build(week, queue, forecast)       # forecast(pid) -> Leaf, for every pid in Q_w
    commitment = table.commitment(mirror_url, hotkey)        # goes on chain (clearance.chain.commit_table)
    table.save(path)                                 # keep it: needed for reveals for 16 weeks

After issue N is published and its drand beacon is out, the miner reveals, for each item first decided
in N, the leaf of the table whose week the beacon drew (clearance.protocol.horizon.scored_week), with
its proof. Nothing about undecided items is ever revealed, so a revealed leaf is worthless to copiers.
"""
from __future__ import annotations

import gzip
import json
import os
from typing import Callable, Iterable

import numpy as np

from ..chain import TableCommitment
from ..protocol import merkle
from ..protocol.horizon import scored_week
from ..protocol.leaf import Leaf
from ..rpi.queue import queue_hash


class Table:
    def __init__(self, week: int, queue: np.ndarray, leaf_bytes: list[bytes]):
        if len(queue) != len(leaf_bytes):
            raise ValueError("one leaf per queue position")
        self.week, self.queue, self.leaf_bytes = week, np.asarray(queue, dtype=np.int64), leaf_bytes
        self.tree = merkle.Tree([merkle.leaf_hash(b) for b in leaf_bytes])

    @classmethod
    def build(cls, week: int, queue: np.ndarray, forecast: Callable[[int], Leaf]) -> "Table":
        out = []
        for pid in queue.tolist():
            lf = forecast(pid)
            if lf.process != pid:
                raise ValueError(f"leaf for {pid} names process {lf.process}")
            out.append(lf.to_bytes())
        return cls(week, queue, out)

    @classmethod
    def build_fast(cls, week: int, queue: np.ndarray, default_p: int, overrides: dict[int, Leaf]) -> "Table":
        """Same table as build(), faster: every position gets Leaf(pid, default_p) except `overrides`."""
        q = np.asarray(queue, dtype=np.int64)
        arr = np.zeros((len(q), 10), dtype=np.uint8)
        arr[:, 0:3] = np.frombuffer(b"CL1", dtype=np.uint8)
        arr[:, 3:7] = q.astype(">u4").view(np.uint8).reshape(-1, 4)
        arr[:, 7:9] = np.frombuffer(int(default_p).to_bytes(2, "big"), dtype=np.uint8)
        raw = arr.tobytes()
        leaves = [raw[i * 10:(i + 1) * 10] for i in range(len(q))]
        if overrides:
            pos = np.searchsorted(q, np.fromiter(overrides.keys(), dtype=np.int64))
            for (pid, lf), i in zip(overrides.items(), pos.tolist()):
                if i < len(q) and q[i] == pid:
                    if lf.process != pid:
                        raise ValueError(f"leaf for {pid} names process {lf.process}")
                    leaves[i] = lf.to_bytes()
        return cls(week, q, leaves)

    @property
    def root(self) -> bytes:
        return self.tree.root

    def commitment(self, mirror: str, hotkey: str) -> TableCommitment:
        """The commitment of this table for one miner: its root bound to that miner's hotkey (ss58)."""
        return TableCommitment(self.week, merkle.bind_root(self.root, hotkey), len(self.queue), queue_hash(self.queue),
                               mirror, bound=True)

    def index(self, pid: int) -> int | None:
        i = int(np.searchsorted(self.queue, pid))
        return i if i < len(self.queue) and self.queue[i] == pid else None

    def reveal(self, pid: int) -> dict | None:
        i = self.index(pid)
        if i is None:
            return None
        return {"p": f"{pid:09d}", "w": self.week, "i": i, "leaf": self.leaf_bytes[i].hex(),
                "path": [h.hex() for h in self.tree.path(i)]}

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with gzip.open(path, "wt", compresslevel=3) as f:
            f.write(json.dumps({"week": self.week, "n": len(self.queue), "root": self.root.hex()}) + "\n")
            for b in self.leaf_bytes:
                f.write(b.hex() + "\n")

    @classmethod
    def load(cls, path: str) -> "Table":
        with gzip.open(path, "rt") as f:
            head = json.loads(f.readline())
            leaves = [bytes.fromhex(line.strip()) for line in f]
        queue = np.array([Leaf.from_bytes(b).process for b in leaves], dtype=np.int64)
        t = cls(head["week"], queue, leaves)
        if t.root.hex() != head["root"]:
            raise ValueError("stored table does not match its root")
        return t


def reveals_for_issue(issue: int, decided: Iterable[tuple[int, int]], randomness_hex: str,
                      tables: dict[int, Table], genesis: int = 0) -> list[dict]:
    """decided: (pid, pub_issue) for every item first decided in `issue` (a superset of the scored
    items is fine). Returns the reveal records to publish at <mirror>/reveals/<issue>.jsonl.gz."""
    out = []
    for pid, pub in decided:
        w = scored_week(pid, issue, pub, randomness_hex, genesis=genesis)
        if w is None or w not in tables:
            continue
        r = tables[w].reveal(pid)
        if r is not None:
            out.append(r)
    return out


def write_reveals(path: str, records: list[dict]) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with gzip.open(path, "wt", compresslevel=6) as f:
        for r in records:
            f.write(json.dumps(r, separators=(",", ":")) + "\n")
