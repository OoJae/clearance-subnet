"""Crown state across weeks: head, challengers' sequential tests, crowns and weights.

Every miner that is not the head is a challenger from the first decision issue after its first
on-time commitment. For challenger c, the scored set S_c is every scored item decided since c entered
whose drawn week is no earlier than the first committed week of c and that of the head: neither could have
sealed the weeks before it joined (both sides are compared on the same items; a side without a valid leaf
takes the missing-leaf error). Look k (k = 1..K) happens after the
k-th decision issue. The first look at which crown.look passes crowns c: c becomes head, and the crown is
recorded with its size D. If several pass at once, it goes to the one that joined first, unless one that joined
later passes the same look against that one too. The other tests go on, now against the new head on the same items.
A challenger not crowned after K looks restarts from the next issue (on chain, re-entry costs a new burn).

A challenger that missed a week starts again at its next seal, as a new hotkey could. For the head a missed week
counts as the worst case. So does, for everybody, a week whose seal was seen in time and was replaced after its deadline.

A leader can hand the crown to a second hotkey of its own. Simulated against a miner that is at least 4% better, this
holds it up by an issue at most if the second hotkey has sealed for as long as the first. If it joined late, the test
against it has few items: up to three issues. A miner only 3.5% better was kept out for all 26 simulated issues.

A challenger whose hotkey is no longer registered leaves the test, and starts a new one if it registers
again. When the head is no longer registered, the owner's baseline takes its place, as at the start.

A seal that repeats another miner's table (gate G3_copy) is void: its items count neither for nor against it.
"""
from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field, replace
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
    sealed: dict = field(default_factory=dict)            # hotkey -> the weeks that were seen sealed in time

    def copy(self) -> "CrownState":
        """A state that can be changed without touching this one. What is recorded never changes, so it is shared."""
        return replace(self, first_week=dict(self.first_week), challengers=dict(self.challengers),
                       crowns=list(self.crowns), records=list(self.records), log=list(self.log), sealed=dict(self.sealed))

    def register_commit(self, hotkey: str, week: int) -> None:
        if hotkey not in self.first_week:
            self.first_week[hotkey] = week

    def register_seals(self, hotkey: str, on_time: Collection[int], weeks: Iterable[int]) -> None:
        """Before an issue: which of the `weeks` it can draw did this miner seal in time? A challenger with a gap between
        two of its seals starts again after the gap. A week that was seen sealed in time at an earlier issue is no gap, even
        if a late seal has replaced it since: nobody may take a table back once its outcomes are known."""
        if not on_time:
            return
        self.sealed[hotkey] = seen = self.sealed.get(hotkey, frozenset()).union(on_time)
        self.register_commit(hotkey, min(on_time))
        missed = [w for w in weeks if self.first_week[hotkey] <= w < max(on_time) and w not in seen]
        if missed and hotkey != self.head:
            self.first_week[hotkey] = min(w for w in on_time if w > max(missed))
            self.challengers.pop(hotkey, None)

    def _shared(self, rec: IssueRecord, a: str, b: str) -> list:
        """The items of one issue on which two miners can be compared: drawn for weeks since the later of them joined."""
        start = max(self.first_week.get(a, 0), self.first_week.get(b, 0))
        return [s for s in rec.items if s.week is not None and s.week >= start and a in s.errors and b in s.errors]

    def _items_for(self, ch: Challenger, head: str) -> list[C.Item]:
        return [C.Item(s.pid, *rec.meta[s.pid], s.errors[head], s.errors[ch.hotkey])
                for rec in self.records if rec.issue >= ch.entry_issue for s in self._shared(rec, ch.hotkey, head)]

    def on_issue(self, issue: int, items: list, meta: dict, randomness_hex: str, hotkeys: list[str],
                 counterfactual: tuple[str, ...] = ()) -> dict:
        base = min(self.owner_hotkeys & set(hotkeys), default=None)
        if self.head not in hotkeys and base:      # the leader has left, and any table at all would beat one that seals nothing
            self.head = base
        # records last for K looks, so they hold only what a test can need: errors of miners that ever sealed on time
        keep = self.first_week.keys() | {self.head}
        items = [replace(s, errors={hk: e for hk, e in s.errors.items() if hk in keep and s.gate_fail.get(hk) != "G3_copy"},
                         gate_fail={}) for s in items]
        self.records.append(IssueRecord(issue, items, meta))
        self.records = self.records[-(K_LOOKS + 1):]
        self.challengers = {hk: ch for hk, ch in self.challengers.items() if hk in hotkeys}
        self.sealed = {hk: weeks for hk, weeks in self.sealed.items() if hk in hotkeys}      # the chain deletes the seals of one that left
        for hk in hotkeys:
            if (hk != self.head and hk not in self.challengers and hk in self.first_week
                    and hk not in self.owner_hotkeys):      # a dethroned owner never re-enters
                self.challengers[hk] = Challenger(hk, issue, self.first_week[hk])
        def look(ch: Challenger, its: list[C.Item], against: str = "", **kw) -> C.LookResult:
            k = issue - ch.entry_issue + 1
            return C.look(its, K_LOOKS, min(k, K_LOOKS), randomness_hex, f"issue{issue}/{ch.hotkey}/trial{ch.trials}/look{k}{against}", **kw)
        results = {}
        winners = []
        for hk in sorted(self.challengers, key=lambda h: (self.challengers[h].entry_issue, h)):
            ch = self.challengers[hk]
            k = issue - ch.entry_issue + 1
            its = self._items_for(ch, self.head)
            res = look(ch, its)
            results[hk] = {"look": k, "items": len(its), "passed": res.passed, "d": str(res.d_lcb),
                           "worst_group": res.worst_group, "below": res.worst_below, "allowed": res.allowed}
            if hk in counterfactual:
                results[hk]["would_pass_without_removal_groups"] = look(ch, its, robust=False).passed
            if res.passed:
                winners.append((ch, res.d_lcb))
            if k >= K_LOOKS:
                self.challengers[hk] = Challenger(hk, issue + 1, self.first_week[hk], ch.trials + 1)
        if winners:
            # the first to join, then the larger crown. The others are tested against it straight away
            winners.sort(key=lambda t: (-self.first_week[t[0].hotkey], t[1], t[0].hotkey), reverse=True)
            best, d = winners[0]
            for ch, d_ in winners[1:]:
                if look(ch, self._items_for(ch, best.hotkey), f"/{best.hotkey}").passed:
                    best, d = ch, d_
            hk, old = best.hotkey, self.head
            self.crowns.append(Crown(hk, issue, d))
            self.head = hk
            del self.challengers[hk]
            if old not in self.owner_hotkeys:
                self.challengers[old] = Challenger(old, issue + 1, self.first_week.get(old, 0), 1)
            self.log.append({"issue": issue, "event": "crown", "hotkey": hk, "d": str(d), "dethroned": old})
        return results

    def active(self) -> dict[str, bool]:
        """h_j: the head, or a past winner within THETA of the head's error on the latest issue with items to compare
        them on."""
        if not self.records:
            return {}
        act = {self.head: True}
        for hk in {cr.hotkey for cr in self.crowns} - {self.head}:
            its = next((x for rec in reversed(self.records) if (x := self._shared(rec, hk, self.head))), [])
            eh, ec = sum(s.errors[self.head] for s in its), sum(s.errors[hk] for s in its)
            act[hk] = bool(its) and ec * C.THETA_DEN <= eh * C.THETA_NUM
        return act

    def weights(self, issue: int, uid_of: dict[str, int], burn_uid: int) -> tuple[list[int], list[int], dict]:
        sh = shares(self.crowns, issue, self.active(), self.owner_hotkeys)
        uids, w = to_u16(sh, uid_of, burn_uid)
        return uids, w, {k: str(v) for k, v in sh.items()}
