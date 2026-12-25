"""Crown credit to weights.

    w_i = sum_{j in C_i} h_j * min(D_j, D_CAP) * 2^(-(N - N_j) / HALF_LIFE)   (normalised over all crowns)

C_i     crowns won by hotkey i; N_j the issue it was won in; D_j its size (crown.LookResult.d_lcb)
h_j     1 while the holder is the head, or stays within THETA of the head's error on the latest issue with
        decisions drawn for weeks since both had joined; 0 otherwise (a bait-and-switch holder loses its credit)
D_CAP   0.15: one lucky week cannot dominate
Owner hotkeys never receive weight. Credit is additive in log-improvement, so splitting one gain across
several hotkeys or several small steps earns no more than winning it once. A leader that loses on purpose to
a second hotkey of its own does renew its credit, but it cannot hold up a clearly better miner for long (validator/state.py).

All arithmetic is decimal (40 digits) and the final u16 vector uses largest-remainder rounding with a
fixed tie-break by uid, so every validator produces the identical vector.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext

D_CAP = Decimal("0.15")
HALF_LIFE_WEEKS = 2
U16 = 65535


@dataclass(frozen=True)
class Crown:
    hotkey: str
    issue: int
    d: Decimal


def shares(crowns: list[Crown], issue: int, active: dict[str, bool], owner_hotkeys: set[str]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    with localcontext() as ctx:
        ctx.prec = 40
        for c in crowns:
            if c.hotkey in owner_hotkeys or not active.get(c.hotkey, False):
                continue
            decay = Decimal(2) ** (Decimal(-(issue - c.issue)) / Decimal(HALF_LIFE_WEEKS))
            out[c.hotkey] = out.get(c.hotkey, Decimal(0)) + min(c.d, D_CAP) * decay
        tot = sum(out.values(), Decimal(0))
        if tot <= 0:
            return {}
        return {k: v / tot for k, v in out.items()}


def to_u16(sh: dict[str, Decimal], uid_of: dict[str, int], fallback_uid: int) -> tuple[list[int], list[int]]:
    """Largest-remainder rounding to integers summing to U16. With no eligible crown, all weight goes
    to `fallback_uid` (the subnet's burn uid)."""
    sh = {k: v for k, v in sh.items() if k in uid_of}
    if not sh:
        return [fallback_uid], [U16]
    with localcontext() as ctx:
        ctx.prec = 40
        raw = {uid_of[k]: v * U16 for k, v in sh.items()}
        base = {u: int(x) for u, x in raw.items()}
        rem = U16 - sum(base.values())
        order = sorted(raw, key=lambda u: (-(raw[u] - base[u]), u))
        for u in order[:rem]:
            base[u] += 1
    uids = sorted(base)
    return uids, [base[u] for u in uids]
