"""Crown state across weeks: head, challengers' sequential tests, crowns and weights.

Every miner that is not the head is a challenger from the first decision issue after its first
on-time commitment. For challenger c, the scored set S_c is every scored item decided since c entered
whose drawn week is no earlier than c's first committed week (both sides are compared on the same
items; a side without a valid leaf takes the missing-leaf error). Look k (k = 1..K) happens after the
k-th decision issue. The first look at which crown.look passes crowns c: c becomes head, the crown is
recorded with its size D, and every other challenger restarts its test against the new head. A
challenger not crowned after K looks restarts from the next issue (on chain, re-entry costs a new burn).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from ..protocol import crown as C
from ..protocol.weights import Crown, shares, to_u16

K_LOOKS = 12


@dataclass
class Challenger:
    hotkey: str
    entry_issue: int
    first_week: int
    trials: int = 1


@dataclass
class IssueRecord:
    issue: int
    items: list            # list[validator.scoring.ItemScore]
    meta: dict             # pid -> (agent, applicant, nice1)


@dataclass
class CrownState:
    head: str
    owner_hotkeys: set
    first_week: dict = field(default_factory=dict)        # hotkey -> first on-time committed week
    challengers: dict = field(default_factory=dict)       # hotkey -> Challenger
    crowns: list = field(default_factory=list)            # list[Crown]
    records: list = field(default_factory=list)           # list[IssueRecord]
    log: list = field(default_factory=list)

    def register_commit(self, hotkey: str, week: int) -> None:
        if hotkey not in self.first_week:
            self.first_week[hotkey] = week

    def _items_for(self, ch: Challenger) -> list[C.Item]:
        out = []
        for rec in self.records:
            if rec.issue < ch.entry_issue:
                continue
            for s in rec.items:
                if s.week is None or s.week < ch.first_week:
                    continue
                if self.head not in s.errors or ch.hotkey not in s.errors:
                    continue
                ag, appl, nice = rec.meta[s.pid]
                out.append(C.Item(s.pid, ag, appl, nice, s.errors[self.head], s.errors[ch.hotkey]))
        return out

    def on_issue(self, issue: int, items: list, meta: dict, randomness_hex: str, hotkeys: list[str],
                 counterfactual: tuple[str, ...] = ()) -> dict:
        self.records.append(IssueRecord(issue, items, meta))
        self.records = self.records[-(K_LOOKS + 1):]
        for hk in hotkeys:
            if (hk != self.head and hk not in self.challengers and hk in self.first_week
                    and hk not in self.owner_hotkeys):      # a dethroned owner never re-enters
                self.challengers[hk] = Challenger(hk, issue, self.first_week[hk])
        results = {}
        winners = []
        for hk in sorted(self.challengers, key=lambda h: (self.challengers[h].entry_issue, h)):
            ch = self.challengers[hk]
            k = issue - ch.entry_issue + 1
            its = self._items_for(ch)
            res = C.look(its, K_LOOKS, min(k, K_LOOKS), randomness_hex, f"issue{issue}/{hk}/trial{ch.trials}/look{k}")
            results[hk] = {"look": k, "items": len(its), "passed": res.passed, "d": str(res.d_lcb),
                           "worst_group": res.worst_group, "below": res.worst_below, "allowed": res.allowed}
            if hk in counterfactual:
                cf = C.look(its, K_LOOKS, min(k, K_LOOKS), randomness_hex,
                            f"issue{issue}/{hk}/trial{ch.trials}/look{k}", robust=False)
                results[hk]["would_pass_without_removal_groups"] = cf.passed
            if res.passed:
                winners.append((res.d_lcb, hk))
            elif k >= K_LOOKS:
                self.challengers[hk] = Challenger(hk, issue + 1, self.first_week[hk], ch.trials + 1)
        if winners:
            # simultaneous passes: the earliest entrant wins, then the larger crown
            _, d, hk = max((-self.first_week[h], d_, h) for d_, h in winners)
            self.crowns.append(Crown(hk, issue, d))
            old = self.head
            self.head = hk
            del self.challengers[hk]
            for other in list(self.challengers):
                c0 = self.challengers[other]
                self.challengers[other] = Challenger(other, issue + 1, c0.first_week, c0.trials + 1)
            if old not in self.owner_hotkeys:
                self.challengers[old] = Challenger(old, issue + 1, self.first_week.get(old, 0), 1)
            self.log.append({"issue": issue, "event": "crown", "hotkey": hk, "d": str(d), "dethroned": old})
        return results

    def active(self) -> dict[str, bool]:
        """h_j: the head, or a past winner within THETA of the head's error on the latest issue."""
        if not self.records:
            return {}
        last = self.records[-1].items
        act = {self.head: True}
        for cr in self.crowns:
            if cr.hotkey == self.head:
                continue
            eh = sum(s.errors.get(self.head, 0) for s in last)
            ec = sum(s.errors.get(cr.hotkey, 0) for s in last)
            act[cr.hotkey] = ec * C.THETA_DEN <= eh * C.THETA_NUM
        return act

    def weights(self, issue: int, uid_of: dict[str, int], burn_uid: int) -> tuple[list[int], list[int], dict]:
        sh = shares(self.crowns, issue, self.active(), self.owner_hotkeys)
        uids, w = to_u16(sh, uid_of, burn_uid)
        return uids, w, {k: str(v) for k, v in sh.items()}
