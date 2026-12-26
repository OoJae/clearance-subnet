"""The crown test: does a challenger beat the head by a margin that survives removing any single
trademark agent, applicant or goods class, or the two classes in which it gains most?

For a set S of scored items, a removal group g and bootstrap replicate b:

    R_b(g) = sum_{s in S \\ g} w_b(cluster(s)) * e_H(s)  /  sum_{s in S \\ g} w_b(cluster(s)) * e_C(s)

w_b are multinomial cluster weights (a cluster bootstrap by trademark agent; items filed without an
agent are their own cluster). The challenger passes look k when, for EVERY group g,

    #{b : R_b(g) < THETA} <= ALLOWED_BELOW[K][k]

i.e. the lower q_k-quantile of R(g) is at least THETA = e^0.03 (the challenger's total error is at
least ~3% lower than the head's). q_k follows an O'Brien-Fleming-shaped boundary over K weekly looks,
q_k = Phi(-C_OBF * sqrt(K / k)), so early looks need overwhelming evidence.

Groups G = {nothing removed} + each of the TOP_AGENTS largest agents + each of the TOP_APPLICANTS
largest applicants + each Nice class present + the two classes in which the challenger gains most, together.
Removing a group must not flip the verdict, so an insider who knows one firm's, one applicant's or two classes'
outcomes early cannot win a crown with it. One who knows three or more classes still can.

Everything is exact and platform-independent:
  * item errors are integers (clearance.protocol.score);
  * bootstrap weights come from PCG64's raw 64-bit stream (bit-stable across platforms per NEP 19),
    seeded by SHA-256 of the drand randomness and the look identifier, mapped to clusters by modulo;
  * weighted sums use int64 matrix products (no floating point, no BLAS);
  * the comparison with THETA uses a pinned rational and Python integers;
  * the boundary counts ALLOWED_BELOW are pinned integers (tests check them against math.erfc).
Simulated on two years of replay data (audit/crown_sim.py): 0 false crowns in 960 null trials.
"""
from __future__ import annotations

import hashlib
import math
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal, localcontext

import numpy as np

B = 2000                       # bootstrap replicates
C_OBF = 2.05                   # boundary constant
THETA_NUM, THETA_DEN = 1_030_454_534, 1_000_000_000   # e^0.03 = 1.0304545339..., rounded up
TOP_AGENTS = 20
TOP_APPLICANTS = 20
ROWS = 100                     # replicates in memory at a time: all 2000 of a long test would take gigabytes


def allowed_below(K: int, k: int, b: int = B, c: float = C_OBF) -> int:
    """floor(q_k * B) with q_k = Phi(-c * sqrt(K/k)). Used only to build/check the pinned table."""
    q = 0.5 * math.erfc(c * math.sqrt(K / k) / math.sqrt(2))
    return int(math.floor(q * b))


# Pinned boundary for K = 12 weekly looks, B = 2000, C_OBF = 2.05 (index k = 1..12).
ALLOWED_BELOW = {12: [None, 0, 0, 0, 0, 1, 3, 7, 12, 17, 24, 32, 40]}


@dataclass(frozen=True)
class Item:
    process: int
    agent: str        # trademark agent (procurador) at decision, "" if none
    applicant: str    # applicant (titular) at decision
    nice: str         # first Nice class, "" if unknown
    e_head: int
    e_chal: int


def seed_from(drand_randomness_hex: str, look_id: str) -> int:
    h = hashlib.sha256(bytes.fromhex(drand_randomness_hex) + look_id.encode()).digest()
    return int.from_bytes(h, "big")


def weight_rows(n_clusters: int, seed: int, b: int = B) -> Iterator[np.ndarray]:
    """The rows of bootstrap_weights, ROWS at a time."""
    bg = np.random.PCG64(seed)
    for done in range(0, b, ROWS):
        rows = min(ROWS, b - done)
        raw = bg.random_raw(rows * n_clusters).astype(np.uint64)
        idx = (raw % np.uint64(n_clusters)).astype(np.int64)
        flat = idx + np.repeat(np.arange(rows, dtype=np.int64) * n_clusters, n_clusters)
        yield np.bincount(flat, minlength=rows * n_clusters).astype(np.int64).reshape(rows, n_clusters)


def bootstrap_weights(n_clusters: int, seed: int, b: int = B) -> np.ndarray:
    """(b, n_clusters) int64 multinomial counts: each replicate draws n_clusters clusters with
    replacement. Deterministic: PCG64 raw stream, modulo mapping."""
    return np.concatenate(list(weight_rows(n_clusters, seed, b)))


def groups(items: list[Item]) -> list[tuple[str, str | tuple[str, str]]]:
    G = [("all", "")]
    ag = Counter(i.agent for i in items if i.agent)
    ap = Counter(i.applicant for i in items if i.applicant)
    G += [("agent", a) for a, _ in sorted(ag.items(), key=lambda t: (-t[1], t[0]))[:TOP_AGENTS]]
    G += [("applicant", a) for a, _ in sorted(ap.items(), key=lambda t: (-t[1], t[0]))[:TOP_APPLICANTS]]
    gain = Counter()
    for i in items:
        if i.nice:
            gain[i.nice] += i.e_head - i.e_chal
    G += [("nice", c) for c in sorted(gain)]
    if len(gain) > 1:
        G.append(("nice", tuple(sorted(sorted(gain, key=lambda c: (-gain[c], c))[:2]))))
    return G


def _cluster_keys(items: list[Item]) -> tuple[np.ndarray, int]:
    keys = [i.agent if i.agent else f"_item{i.process:09d}" for i in items]
    uniq = sorted(set(keys))
    pos = {k: j for j, k in enumerate(uniq)}
    return np.array([pos[k] for k in keys], dtype=np.int64), len(uniq)


@dataclass
class LookResult:
    passed: bool
    worst_group: tuple[str, str | tuple[str, str]]   # the removal group closest to failing (or failing worst)
    worst_below: int               # replicates with R < THETA in that group
    allowed: int
    d_lcb: Decimal | None          # min over groups of ln(R at the q_k quantile), if passed


def _keep_mask(items: list[Item], kind: str, val: str | tuple[str, str]) -> np.ndarray:
    if kind == "all":
        return np.ones(len(items), dtype=bool)
    gone = val if isinstance(val, tuple) else (val,)
    return np.array([getattr(i, kind) not in gone for i in items], dtype=bool)


def look(items: list[Item], K: int, k: int, drand_randomness_hex: str, look_id: str,
         robust: bool = True) -> LookResult:
    """Evaluate look k of K on the challenger's scored items so far. The crown size d_lcb (min over
    groups of the log of the q_k-quantile ratio) is computed only when the look passes.
    robust=False drops the removal groups (used only to show what an insider would win without them)."""
    allowed = ALLOWED_BELOW[K][k]
    if not items:
        return LookResult(False, ("all", ""), B, allowed, None)
    clus, n_c = _cluster_keys(items)
    eH = np.array([i.e_head for i in items], dtype=np.int64)
    eC = np.array([i.e_chal for i in items], dtype=np.int64)
    G = groups(items) if robust else [("all", "")]
    sums = []                      # per group: each cluster's error for the head, and for the challenger
    for kind, val in G:
        keep = _keep_mask(items, kind, val)
        # cluster sums are integers far below 2^53, so the float64 bincount is exact; convert back
        sums.append([np.bincount(clus[keep], weights=e[keep], minlength=n_c).astype(np.int64) for e in (eH, eC)])
    kept = [[] for _ in G]         # per group: the two totals of every replicate
    for W in weight_rows(n_c, seed_from(drand_randomness_hex, look_id)):
        for (sH, sC), pairs in zip(sums, kept):
            pairs.extend(zip((W @ sH).tolist(), (W @ sC).tolist()))
    passed, worst = True, None
    for group, pairs in zip(G, kept):
        below = sum(1 for h, c in pairs if (h == 0 and c == 0) or h * THETA_DEN < c * THETA_NUM)
        passed = passed and below <= allowed
        if worst is None or below > worst[1]:
            worst = (group, below)
    d_min = None
    if passed:
        for pairs in kept:
            h_q, c_q = sorted(pairs, key=lambda t: _Frac(*t))[allowed]
            d = _ln_ratio(h_q, c_q)
            d_min = d if d_min is None else min(d_min, d)
    return LookResult(passed, worst[0], worst[1], allowed, d_min)


class _Frac:
    """Order key for h/c with c possibly 0 (h/0 = +inf; 0/0 sorts lowest, as 'no evidence')."""
    __slots__ = ("h", "c")

    def __init__(self, h, c):
        self.h, self.c = h, c

    def __lt__(self, o):
        if self.c == 0 and self.h == 0:
            return not (o.c == 0 and o.h == 0)
        if o.c == 0 and o.h == 0:
            return False
        if self.c == 0:
            return False
        if o.c == 0:
            return True
        return self.h * o.c < o.h * self.c


def _ln_ratio(h: int, c: int) -> Decimal:
    """ln(h/c) to 1e-9, in a local 40-digit decimal context (libmpdec: identical on every platform).
    Infinite ratios are capped at +-10."""
    if h == 0 and c == 0:
        return Decimal(0)
    if c == 0:
        return Decimal(10)
    if h == 0:
        return Decimal(-10)
    with localcontext() as ctx:
        ctx.prec = 40
        return (Decimal(h) / Decimal(c)).ln().quantize(Decimal("1e-9"))
