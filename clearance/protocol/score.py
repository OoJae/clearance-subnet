"""Per-item error, in exact integers (micro-units, 1e-6).

Two-part rule (adopted after the data audit, research/audit/AUDIT.md):

    e = (p - y)^2 + y * (1 - AP@10(earlier, L))

    y        1 if the first merit decision is a conflict outcome (Art. 124 XIX refusal citing earlier
             marks, or a suspension naming earlier marks), else 0 (approval)
    p        the leaf's conflict probability, p_conflict / 1000
    L        the earlier processes the examiner cited (refusal) or named as blockers (suspension)
    AP@10    (1/min(|L|,10)) * sum_{k<=10} P@k * 1[earlier_k in L]

Both parts are proper scoring rules: the expected error is minimised by reporting the true
probability and the best ranking, so no strategy beats honest forecasting. Approvals score only the
probability; conflicts score both. A missing, unverifiable or malformed leaf scores E_MISSING, the
worst possible value for that item, so withholding never helps.

Integer form: e_micro = (p_conflict - 1000*y)^2 + y * (10^6 - AP_micro), where
AP_micro = floor(10^6 * AP@10) is computed exactly with the common denominator S_AP below.
"""
from __future__ import annotations

from .leaf import Leaf, P_SCALE

MICRO = 1_000_000
# lcm{k*m : 1 <= k, m <= 10} = 2^6 * 3^4 * 5^2 * 7^2: every term P@k/m = hits/(k*m) is an integer
# multiple of 1/S_AP, so AP@10 * S_AP is an exact integer.
S_AP = 6_350_400


def ap_micro(earlier: tuple[int, ...] | list[int], cited: set[int]) -> int:
    if not cited:
        return 0
    m = min(len(cited), 10)
    hits = 0
    acc = 0
    for k, e in enumerate(list(earlier)[:10], 1):
        if e in cited:
            hits += 1
            acc += hits * (S_AP // (k * m))
    return (acc * MICRO) // S_AP


def e_micro(leaf: Leaf | None, y: int, cited: set[int]) -> int:
    if y not in (0, 1):
        raise ValueError("y must be 0 or 1")
    if leaf is None:
        return E_MISSING[y]
    brier = (leaf.p_conflict - P_SCALE * y) ** 2
    return brier + (y * (MICRO - ap_micro(leaf.earlier, cited)) if y else 0)


# worst case per outcome: certain and wrong, with an empty list
E_MISSING = {0: P_SCALE ** 2, 1: P_SCALE ** 2 + MICRO}
E_MAX = max(E_MISSING.values())


def ap10_legacy(earlier_with_none: list, labels: set) -> float:
    """The original design's AP@10 with a NONE token (kept for comparison only)."""
    if not labels:
        return 0.0
    hits = 0
    s = 0.0
    for k, e in enumerate(earlier_with_none[:10], 1):
        if e in labels:
            hits += 1
            s += hits / k
    return s / min(len(labels), 10)
