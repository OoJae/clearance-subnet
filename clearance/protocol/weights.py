"""The crown's holder to weights.

The current leader gets all the weight while it holds the crown. The owner's hotkeys never receive any: while the owner's
baseline leads, everything goes to the subnet's burn uid. Past winners get nothing. An earlier rule paid them for some
weeks more, and a leader could renew that pay by losing on purpose, again and again, to a second hotkey of its own.

All arithmetic is decimal (40 digits) and the final u16 vector uses largest-remainder rounding with a
fixed tie-break by uid, so every validator produces the identical vector.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext

U16 = 65535


@dataclass(frozen=True)
class Crown:
    hotkey: str
    issue: int
    d: Decimal


def shares(head: str, owner_hotkeys: set[str]) -> dict[str, Decimal]:
    return {} if head in owner_hotkeys else {head: Decimal(1)}


def to_u16(sh: dict[str, Decimal], uid_of: dict[str, int], fallback_uid: int) -> tuple[list[int], list[int]]:
    """Largest-remainder rounding to integers summing to U16. With nobody to pay, all weight goes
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
