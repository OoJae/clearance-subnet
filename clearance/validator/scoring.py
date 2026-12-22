"""Score one decision issue: verify every revealed leaf against the miner's committed root, then compute
each miner's exact integer error on every scored item.

Gates, per miner and item (a failed gate scores the item as missing, the worst value):
  G1 precedence  the table for the drawn week w was committed before its sealing deadline (Saturday
                 03:00 UTC after issue w, before INPI's open-data dump; checked by the caller, which
                 knows block times, and passed in as `on_time`)
  G2 queue       the commitment's leaf count and queue hash equal |Q_w| and hash(Q_w) as derived by
                 this validator from the public archive
  G3 proof       the reveal sits at the item's canonical position in Q_w and its RFC 9162 proof verifies
                 against the committed root at the committed size
  G4 leaf        the leaf parses strictly and names the item's own process
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from ..chain import LEGACY_WEEKS, TableCommitment
from ..protocol import merkle
from ..protocol.horizon import scored_week
from ..protocol.leaf import Leaf, LeafError
from ..protocol.score import e_micro
from ..rpi.queue import QueueIndex, queue_hash


@dataclass
class MinerInputs:
    hotkey: str
    commitments: dict[int, TableCommitment]          # week -> commitment
    on_time: dict[int, bool]                         # week -> G1 result
    reveals: dict[tuple[int, int], dict] = field(default_factory=dict)   # (pid, week) -> record


@dataclass
class ItemScore:
    pid: int
    week: int | None
    errors: dict[str, int]          # hotkey -> e_micro
    gate_fail: dict[str, str]       # hotkey -> first failed gate


def first_bare_roots(miners: list[MinerInputs]) -> dict[tuple[int, bytes], str]:
    """(week, root) -> the hotkey that committed it first, for on-time commitments of a bare root (CLR1). A
    bare root can be repeated by anyone, so only the earliest block counts. Bound roots need no such rule."""
    seen: dict[tuple[int, bytes], tuple] = {}
    for m in miners:
        for w, c in m.commitments.items():
            if not c.bound and m.on_time.get(w, False):
                k, v = (w, c.root), (c.block if c.block is not None else 0, m.hotkey)
                seen[k] = min(seen.get(k, v), v)
    return {k: v[1] for k, v in seen.items()}


def score_issue(issue: int, scored: pd.DataFrame, qi: QueueIndex, randomness_hex: str,
                miners: list[MinerInputs], genesis: int = 0) -> list[ItemScore]:
    qmeta: dict[int, tuple[int, bytes]] = {}
    first = first_bare_roots(miners)
    out = []
    for r in scored.itertuples():
        pid, y, cited = int(r.pid), int(r.y), set(r.cited)
        w = scored_week(pid, issue, int(r.pub_n), randomness_hex, genesis=genesis)
        if w is None:
            continue   # published too recently for any sealed table to cover it: not scored
        errs, fails = {}, {}
        if w is not None and w not in qmeta:
            q = qi.queue(w)
            qmeta[w] = (len(q), queue_hash(q))
        pos = qi.position(w, pid) if w is not None else None
        for m in miners:
            leaf, fail = None, None
            c = m.commitments.get(w) if w is not None else None
            rec = m.reveals.get((pid, w)) if w is not None else None
            if w is None or pos is None:
                fail = "no_week"
            elif c is None:
                fail = "no_commitment"
            elif not m.on_time.get(w, False):
                fail = "G1_late"
            elif (c.n, c.queue_hash) != qmeta[w]:
                fail = "G2_queue"
            elif not c.bound and w not in LEGACY_WEEKS:
                fail = "G3_unbound"
            elif not c.bound and first[(w, c.root)] != m.hotkey:
                fail = "G3_copy"
            elif rec is None:
                fail = "missing_reveal"
            else:
                try:
                    lb = bytes.fromhex(rec["leaf"])
                    path = [bytes.fromhex(h) for h in rec["path"]]
                    if int(rec["i"]) != pos or not merkle.verify_leaf(
                            lb, pos, c.n, path, c.root, m.hotkey if c.bound else None):
                        fail = "G3_proof"
                    else:
                        lf = Leaf.from_bytes(lb)
                        if lf.process != pid:
                            fail = "G4_leaf"
                        else:
                            leaf = lf
                except (LeafError, ValueError, KeyError, TypeError):
                    fail = "G4_leaf"
            errs[m.hotkey] = e_micro(leaf, y, cited)
            if fail:
                fails[m.hotkey] = fail
        out.append(ItemScore(pid, w, errs, fails))
    return out
