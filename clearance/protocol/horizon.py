"""Which sealed table is scored for a decided item: one week drawn by a public random beacon.

A miner seals one table per gazette week w, built on the RPI issue w and committed on chain before the
Saturday after it (INPI's open-data dump comes out on Saturdays; see research/audit/AUDIT.md). When the
item is decided in issue N, the week whose table is scored is drawn uniformly from

    [max(pub_issue, N - H_WEEKS), N - 1]

using the drand quicknet round that follows the publication of issue N. A live subnet also passes its
genesis week (the first week any table was sealed): weeks before it are never drawn, so a new subnet is
scored only on tables that could exist. Every miner is scored on the
same week for the same item, so the draw is fair. A miner cannot know the week in advance, so it must
keep every weekly table good. It cannot coast on old forecasts or forecast only at the last minute.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

H_WEEKS = 12

# drand quicknet (the beacon Bittensor's commit-reveal uses): 3-second rounds.
QUICKNET_CHAIN = "52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971"
QUICKNET_GENESIS = 1692803367
QUICKNET_PERIOD = 3


def quicknet_round_at(ts: int) -> int:
    """First quicknet round emitted at or after unix time ts (round r is emitted at
    genesis + (r - 1) * period)."""
    if ts <= QUICKNET_GENESIS:
        return 1
    return -(-(ts - QUICKNET_GENESIS) // QUICKNET_PERIOD) + 1


def beacon_time_for_issue(issue_date: str) -> int:
    """The beacon for an issue published on Tuesday `issue_date` (YYYY-MM-DD) is the first round at or
    after Wednesday 12:00 UTC, after every observed upload time of the gazette zip."""
    d = datetime.strptime(issue_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return int((d + timedelta(days=1, hours=12)).timestamp())


def scored_week(process: int, decision_issue: int, pub_issue: int, randomness_hex: str,
                h: int = H_WEEKS, genesis: int = 0) -> int | None:
    lo = max(pub_issue, decision_issue - h, genesis)
    hi = decision_issue - 1
    if lo > hi:
        return None
    x = hashlib.sha256(bytes.fromhex(randomness_hex) + b"clearance/week" + process.to_bytes(4, "big")
                       + decision_issue.to_bytes(4, "big")).digest()
    return lo + int.from_bytes(x, "big") % (hi - lo + 1)
