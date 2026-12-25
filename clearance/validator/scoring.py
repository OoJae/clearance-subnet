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
Two tables of week 2920 were sealed with a bare root (LEGACY_SEALS). Whoever saw one on the chain could seal it again, bare
or bound to a hotkey of its own, and later serve the reveals of the first. So each counts for the hotkey that sealed it
first and for nobody else, whoever is registered (G3_copy), and no other bare seal counts at all (G3_unbound).
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

import pandas as pd

from ..chain import LEGACY_SEALS, TableCommitment
from ..protocol import merkle
from ..protocol.horizon import scored_week
from ..protocol.leaf import Leaf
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


def open_leaf(m: MinerInputs, pid: int, w: int, pos: int | None, queue: tuple[int, bytes],
              rec: dict | None) -> tuple[Leaf | None, str | None]:
    """The leaf one record reveals, or the first gate it fails."""
    c = m.commitments.get(w)
    if pos is None:
        return None, "no_week"
    if c is None:
        return None, "no_commitment"
    if not m.on_time.get(w, False):
        return None, "G1_late"
    if (c.n, c.queue_hash) != queue:
        return None, "G2_queue"
    if not c.bound and (w, c.root) not in LEGACY_SEALS:
        return None, "G3_unbound"
    if not c.bound and LEGACY_SEALS[(w, c.root)] != m.hotkey:
        return None, "G3_copy"
    if rec is None:
        return None, "missing_reveal"
    try:
        lb = bytes.fromhex(rec["leaf"])
        path = [bytes.fromhex(h) for h in rec["path"]]
        if (int(rec["i"]) != pos or any(len(h) != 32 for h in path)
                or not merkle.verify_leaf(lb, pos, c.n, path, c.root, m.hotkey if c.bound else None)):
            return None, "G3_proof"
        # the proof of a bound seal gives away the bare root under it, which may be somebody else's
        if c.bound and LEGACY_SEALS.get((w, merkle.root_from_path(merkle.leaf_hash(lb), pos, c.n, path)), m.hotkey) != m.hotkey:
            return None, "G3_copy"
        leaf = Leaf.from_bytes(lb)
        return (leaf, None) if leaf.process == pid else (None, "G4_leaf")
    except Exception:          # whatever a miner puts in a record, it costs that miner that item and nothing else
        return None, "G4_leaf"


def score_issue(issue: int, scored: pd.DataFrame, qi: QueueIndex, randomness_hex: str, miners: list[MinerInputs],
                genesis: int = 0, fetch: Callable[[MinerInputs, set], dict | None] | None = None,
                leaves: dict[tuple[str, int], Leaf] | None = None, kept: dict | None = None,
                proven: Callable[[MinerInputs, list[dict]], None] | None = None) -> list[ItemScore]:
    """Every miner's error on every scored item.
      fetch    fetch(miner, wanted) returns that miner's reveals when its turn comes, so that only one miner's file is
               in memory at a time; `wanted` is the set of (process, week) scored. None leaves the miner out for now
      leaves   receives every valid leaf under (hotkey, process)
      kept     holds each miner's result between calls about the same issue: a miner in it is not fetched again
      proven   proven(miner, records) gets the records that passed every gate, as they were revealed"""
    out, items = [], []
    for r in scored.itertuples():
        w = scored_week(int(r.pid), issue, int(r.pub_n), randomness_hex, genesis=genesis)
        if w is not None:      # else published too recently for any sealed table to cover it: not scored
            out.append(ItemScore(int(r.pid), w, {}, {}))
            items.append((int(r.y), set(r.cited), qi.position(w, int(r.pid))))
    queues = {w: (len(q), queue_hash(q)) for w in {s.week for s in out} for q in [qi.queue(w)]}
    keys = [(s.pid, s.week) for s in out]
    wanted, basis = set(keys), (issue, randomness_hex, keys, items, queues)
    kept = {} if kept is None else kept
    if kept.get(None) != basis:            # results that rest on anything else are no use here
        kept.clear()
        kept[None] = basis
    for m in miners:
        seals = (dict(m.commitments), dict(m.on_time))
        if kept.get(m.hotkey, ((),))[0] != seals:
            reveals = m.reveals if fetch is None else fetch(m, wanted)
            if reveals is None:
                continue
            opened = [open_leaf(m, *k, pos, queues[k[1]], reveals.get(k)) for k, (_, _, pos) in zip(keys, items)]
            if proven is not None:
                proven(m, [{**reveals[k], "p": k[0], "w": k[1]} for k, (leaf, _) in zip(keys, opened) if leaf is not None])
            kept[m.hotkey] = seals, [e_micro(leaf, y, cited) for (leaf, _), (y, cited, _) in zip(opened, items)], [fail for _, fail in opened]
            if leaves is not None:
                leaves.update({(m.hotkey, k[0]): leaf for k, (leaf, _) in zip(keys, opened) if leaf is not None})
        for s, e, fail in zip(out, *kept[m.hotkey][1:]):
            s.errors[m.hotkey] = e
            if fail:
                s.gate_fail[m.hotkey] = fail
    return out


def miner_result(items: list[ItemScore], hotkey: str, first_week: int | None) -> dict:
    """One miner's results on one issue. mean_error covers every scored item, and items drawn for weeks before the
    miner's first on-time seal count in it as the worst case. The fields named since_first_week leave those items
    out, as the crown test does (state.py). They are empty for a miner that never sealed on time."""
    def over(rows: list[ItemScore]) -> tuple[int, float | None, dict]:
        errs = [s.errors[hotkey] for s in rows]
        return len(errs), sum(errs) / len(errs) / 1e6 if errs else None, dict(Counter(s.gate_fail.get(hotkey, "ok") for s in rows))
    rows = [s for s in items if hotkey in s.errors]
    n, mean, gates = over(rows)
    n1, mean1, gates1 = over([s for s in rows if first_week is not None and s.week >= first_week])
    return {"items": n, "mean_error": mean, "gates": gates, "first_week": first_week, "items_since_first_week": n1,
            "mean_error_since_first_week": mean1, "gates_since_first_week": gates1}
