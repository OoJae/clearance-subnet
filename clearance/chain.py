"""Chain adapter for bittensor 11.3.x. Deliberately thin: every scoring decision lives in the pure,
chain-free modules (clearance.protocol, clearance.validator), so anyone can replay them offline.

Table commitments use channel commitments (512-byte payloads, one per (netuid, mechid, channel,
hotkey), optionally priced by an owner-set floating TAO burn). A channel holds only the latest payload,
so weekly roots rotate over CHANNELS channels: week w goes to channel w % CHANNELS, and the last 16
weeks of roots stay readable in live chain state. That covers the 12-week scoring horizon. Validators
also archive every commitment they observe, with its block, for the public verify command.

Payload (UTF-8, at most 512 bytes):
    CLR1|<week>|<root hex>|<leaf count>|<queue hash hex>|<reveal mirror URL>

All writes default to dry_run=True and return the intent instead of signing it.
"""
from __future__ import annotations

from dataclasses import dataclass

CHANNELS = 16
MECHID = 0
MAX_PAYLOAD = 512


@dataclass(frozen=True)
class TableCommitment:
    week: int
    root: bytes
    n: int
    queue_hash: bytes
    mirror: str
    block: int | None = None


def channel_for(week: int) -> int:
    return week % CHANNELS


def encode_payload(c: TableCommitment) -> str:
    s = f"CLR1|{c.week}|{c.root.hex()}|{c.n}|{c.queue_hash.hex()}|{c.mirror}"
    if len(s.encode()) > MAX_PAYLOAD:
        raise ValueError("payload over 512 bytes (shorten the mirror URL)")
    if "|" in c.mirror:
        raise ValueError("mirror URL may not contain '|'")
    return s


def decode_payload(s: str, block: int | None = None) -> TableCommitment | None:
    try:
        tag, week, root, n, qh, mirror = s.split("|", 5)
        if tag != "CLR1":
            return None
        r, q = bytes.fromhex(root), bytes.fromhex(qh)
        if len(r) != 32 or len(q) != 32:
            return None
        return TableCommitment(int(week), r, int(n), q, mirror, block)
    except (ValueError, AttributeError):
        return None


class Chain:
    def __init__(self, network: str = "test", netuid: int | None = None, dry_run: bool = True):
        self.network, self.netuid, self.dry_run = network, netuid, dry_run
        self._sub = None

    @property
    def sub(self):
        if self._sub is None:
            import bittensor as bt
            self._sub = bt.Subtensor(self.network)
        return self._sub

    # ---------------------------------------------------------------- miner side
    def commit_table(self, wallet, c: TableCommitment, max_burn_tao: float = 0.0):
        import bittensor as bt
        intent = bt.SetChannelCommitment(netuid=self.netuid, mechid=MECHID, channel=channel_for(c.week),
                                         data=encode_payload(c), max_burn_tao=bt.tao(max_burn_tao))
        if self.dry_run:
            return {"dry_run": True, "intent": repr(intent)}
        return self.sub.execute(intent, wallet)

    # ---------------------------------------------------------------- validator side
    def read_table_commitment(self, hotkey: str, week: int, block: int | None = None) -> TableCommitment | None:
        view = self.sub.at(block) if block is not None else self.sub
        cc = view.read("channel_commitment", netuid=self.netuid, mechid=MECHID, channel=channel_for(week),
                       hotkey_ss58=hotkey)
        if cc is None or not cc.data:
            return None
        tc = decode_payload(cc.data, cc.block)
        return tc if tc is not None and tc.week == week else None

    def block_timestamp(self, block: int) -> int:
        """Unix seconds of a block (the Timestamp pallet stores milliseconds)."""
        ms = self.sub.at(block).read("timestamp")
        return int(ms) // 1000 if int(ms) > 10**11 else int(ms)

    def hotkeys(self) -> dict[str, int]:
        mg = self.sub.read("metagraph", netuid=self.netuid)
        return {hk: uid for uid, hk in enumerate(mg.hotkeys)}

    def set_weights(self, wallet_name: str, hotkey_name: str, uids: list[int], weights_u16: list[int]):
        import bittensor as bt
        if self.dry_run:
            return {"dry_run": True, "uids": uids, "weights": weights_u16}
        return bt.set_weights(self.netuid, dict(zip(uids, weights_u16)), wallet=wallet_name, hotkey=hotkey_name,
                              network=self.network)


def drand_randomness(round_: int, timeout: float = 10.0) -> str:
    """Quicknet randomness for a round from the public drand HTTP API (hex)."""
    import json
    import urllib.request
    from .protocol.horizon import QUICKNET_CHAIN
    url = f"https://api.drand.sh/{QUICKNET_CHAIN}/public/{round_}"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "clearance-subnet"}),
                                timeout=timeout) as r:
        return json.loads(r.read(1 << 16))["randomness"]
