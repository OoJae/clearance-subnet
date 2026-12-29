"""Chain adapter for bittensor 11.3.x. Deliberately thin: every scoring decision lives in the pure,
chain-free modules (clearance.protocol, clearance.validator), so anyone can replay them offline.

Table commitments use channel commitments (512-byte payloads, one per (netuid, mechid, channel,
hotkey), optionally priced by an owner-set floating TAO burn). A channel holds only the latest payload,
so weekly roots rotate over CHANNELS channels: week w goes to channel w % CHANNELS, and the last 16
weeks of roots stay readable in live chain state. That covers the 12-week scoring horizon. Validators
also archive every commitment they observe, with its block, for the public verify command.

Payload (UTF-8, at most 512 bytes):
    CLR2|<week>|<bound root hex>|<leaf count>|<queue hash hex>|<reveal mirror URL>
The bound root is the table's Merkle root sealed to the miner's hotkey (merkle.bind_root), so repeating
someone else's payload scores nothing. CLR1, the first format, carried the bare root. It counts only for
the two tables in LEGACY_SEALS.

All writes default to dry_run=True and return the intent instead of signing it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

CHANNELS = 16
MECHID = 0
MAX_PAYLOAD = 512
# The two tables of the testnet's genesis week, which were sealed before roots were bound to hotkeys:
# (week, root) -> the hotkey that sealed it first. No other bare seal counts.
LEGACY_SEALS = {
    (2920, bytes.fromhex("9c08b420d5fde3c62ea963c003077939cdd442bdda04d689d648b0d067742f83")): "5DnnzjstBnfBDfKXS1sgohsyqWyRM5KqHbCVY7cKx25FGEsc",
    (2920, bytes.fromhex("26e1435480f13ad324b0e5399929d73b1e4cbff5c6830c02bab0cc904d7f91c3")): "5DDNVKYKCDHczfwMGi9b3ChXPcxe3ub3H6R5Nxr9VtQwBs6r"}
PAYLOAD = re.compile(r"(CLR[12])\|([0-9]{1,10})\|([0-9a-fA-F]{64})\|([0-9]{1,10})\|([0-9a-fA-F]{64})\|(.*)", re.DOTALL)


@dataclass(frozen=True)
class TableCommitment:
    week: int
    root: bytes
    n: int
    queue_hash: bytes
    mirror: str
    block: int | None = None
    bound: bool = False           # root is merkle.bind_root(table root, hotkey), payload tag CLR2


def channel_for(week: int) -> int:
    return week % CHANNELS


def raw_field_bytes(value: str) -> bytes:
    """Bytes of one Raw commitment field as the SDK transport renders it: 0x-prefixed hex when the
    bytes are not UTF-8, otherwise the UTF-8 text itself (an ASCII payload such as CLR1 arrives as text)."""
    if value.startswith("0x"):
        try:
            return bytes.fromhex(value[2:])
        except ValueError:
            pass
    return value.encode("utf-8")


def _patch_sdk_commitment_decoder() -> None:
    """bittensor 11.3.11 joins Raw fields with bytes.fromhex, which fails on text-rendered payloads
    (every CLR1 payload), so the channel_commitment read raises. Swap in a decoder that follows the
    transport's own rendering rule. Idempotent; a no-op if the SDK layout changes."""
    try:
        from bittensor import metagraph as mg
        from bittensor.reads import identity
    except ImportError:
        return
    if getattr(identity._decode_commitment_data, "_clearance", False):
        return

    def _decode(fields: list) -> str:
        data = b""
        for entry in fields:
            for variant, value in mg._field_items(entry):
                if (variant.startswith("Raw") or variant == "BigRaw") and isinstance(value, str):
                    data += raw_field_bytes(value)
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return "0x" + data.hex()

    _decode._clearance = True
    identity._decode_commitment_data = _decode


def encode_payload(c: TableCommitment) -> str:
    s = f"{'CLR2' if c.bound else 'CLR1'}|{c.week}|{c.root.hex()}|{c.n}|{c.queue_hash.hex()}|{c.mirror}"
    if len(s.encode()) > MAX_PAYLOAD:
        raise ValueError("payload over 512 bytes (shorten the mirror URL)")
    if "|" in c.mirror:
        raise ValueError("mirror URL may not contain '|'")
    return s


def decode_payload(s: str, block: int | None = None) -> TableCommitment | None:
    """The table a payload commits to, or None. A payload is whatever its miner put on chain, so anything but the
    exact format is no commitment, and nothing in it can raise. Only the mirror is free text: clearance.download
    copes with one that is no address."""
    g = PAYLOAD.fullmatch(s) if isinstance(s, str) else None
    if g is None:
        return None
    tag, week, root, n, qh, mirror = g.groups()
    return TableCommitment(int(week), bytes.fromhex(root), int(n), bytes.fromhex(qh), mirror, block, tag == "CLR2")


def keychain_wallet(spec: str, path: str | None = None):
    """A 'coldkey/hotkey' wallet whose coldkey unlocks without a prompt, so a miner can sign its weekly
    commitment unattended: from the file named by BT_WALLET_PASSWORD_FILE on any system, or on macOS from the
    Keychain (stored once with `btcli wallet keychain save`). The password never passes through this code.
    Other wallet shapes are returned unchanged."""
    if not isinstance(spec, str):
        return spec
    import sys
    from types import SimpleNamespace

    import bittensor as bt
    from bittensor.signing import WalletSigner
    w = bt.Wallet(spec, path=path) if path else bt.Wallet(spec)
    return SimpleNamespace(coldkey=WalletSigner(w, "coldkey", keychain=sys.platform == "darwin"), coldkeypub=w.coldkeypub,
                           hotkey=w.hotkey)


class Chain:
    wallet_path = None        # folder that holds the wallets, None for bittensor's own (~/.bittensor/wallets)

    def __init__(self, network: str = "test", netuid: int | None = None, dry_run: bool = True):
        self.network, self.netuid, self.dry_run = network, netuid, dry_run
        self._sub = None

    @property
    def sub(self):
        if self._sub is None:
            import bittensor as bt
            _patch_sdk_commitment_decoder()
            self._sub = bt.Subtensor(self.network)
        return self._sub

    # ---------------------------------------------------------------- miner side
    def commit_table(self, wallet, c: TableCommitment, max_burn_tao: float = 0.0):
        import bittensor as bt
        intent = bt.SetChannelCommitment(netuid=self.netuid, mechid=MECHID, channel=channel_for(c.week),
                                         data=encode_payload(c), max_burn_tao=bt.tao(max_burn_tao))
        if self.dry_run:
            return {"dry_run": True, "intent": repr(intent)}
        return self.sub.execute(intent, keychain_wallet(wallet, self.wallet_path))

    # ---------------------------------------------------------------- validator side
    def read_table_commitment(self, hotkey: str, week: int, block: int | None = None) -> TableCommitment | None:
        """None when the hotkey sealed nothing readable for that week. The SDK hands over any on-chain data, however
        odd, as text, so an exception here is always about the chain or the connection to it: it must not be caught
        and taken for a missing seal."""
        view = self.sub.at(block) if block is not None else self.sub
        cc = view.read("channel_commitment", netuid=self.netuid, mechid=MECHID, channel=channel_for(week),
                       hotkey_ss58=hotkey)
        if cc is None or not cc.data:
            return None
        tc = decode_payload(cc.data, cc.block)
        return tc if tc is not None and tc.week == week else None

    def block_timestamp(self, block: int) -> int:
        """Unix seconds of a block (the Timestamp pallet stores milliseconds)."""
        t = self.sub.at(block).read("timestamp")
        if isinstance(t, dict):            # bittensor 11.3: {"block", "unix", "iso"}
            return int(t["unix"])
        ms = int(t)
        return ms // 1000 if ms > 10**11 else ms

    def metagraph(self, block: int | None = None) -> dict:
        """Who is registered, in uid order, and who owns the subnet: now, with the block that answers, or at a block."""
        mg = (self.sub.at(block) if block is not None else self.sub).read("metagraph", netuid=self.netuid)
        got = {k: mg.get(k) if isinstance(mg, dict) else getattr(mg, k, None)
               for k in ("block", "hotkeys", "coldkeys", "owner_hotkey", "owner_coldkey")}
        if not got["hotkeys"]:             # never true of a real subnet: its owner is always registered
            raise RuntimeError(f"the chain lists no hotkey on subnet {self.netuid}")
        return got

    def hotkeys(self) -> dict[str, int]:
        return {hk: uid for uid, hk in enumerate(self.metagraph()["hotkeys"])}

    def validator_weights(self, hotkey: str) -> dict:
        """What the chain holds of one validator now: its "shares" by miner hotkey, which add up to 1 ({} when it has set
        none), and how many newer weights it has "pending": committed, and not opened by the chain yet."""
        hotkeys = self.metagraph()["hotkeys"]
        rows = self.sub.read("weights", netuid=self.netuid) or {}
        row = next((r for u, r in rows.items() if hotkeys[int(u):int(u) + 1] == [hotkey]), {})
        total = sum(row.values())
        commits = self.sub.read("timelocked_weight_commits", netuid=self.netuid) or {}
        return {"shares": {hotkeys[int(u)]: w / total for u, w in row.items() if w > 0 and int(u) < len(hotkeys)},
                "pending": sum(c["hotkey"] == hotkey for epoch in commits.values() for c in epoch)}

    def set_weights(self, wallet, uids: list[int], weights_u16: list[int]):
        """wallet: anything the SDK accepts (a Wallet, a "coldkey/hotkey" name, or a keyed dev wallet).
        Signed by the hotkey; plaintext or timelocked commit-reveal is picked from the subnet's settings."""
        import bittensor as bt
        if self.dry_run:
            return {"dry_run": True, "uids": uids, "weights": weights_u16}
        return self.sub.execute(bt.SetWeights(netuid=self.netuid, uids=list(uids), weights=list(weights_u16)),
                                wallet)


DRAND_ENDPOINTS = ("https://api.drand.sh", "https://drand.cloudflare.com", "https://api2.drand.sh",
                   "https://api3.drand.sh")
_DRAND_CACHE: dict[int, str] = {}


def check_drand_beacon(round_: int, beacon: dict) -> str:
    """The beacon's randomness (hex) after checking it is the requested round and that randomness is
    sha256(signature), as drand defines it. (Not a BLS check: anyone can re-verify that offline.)"""
    import hashlib
    if int(beacon.get("round", -1)) != round_:
        raise ValueError(f"drand returned round {beacon.get('round')}, asked for {round_}")
    rnd, sig = beacon["randomness"], beacon["signature"]
    if hashlib.sha256(bytes.fromhex(sig)).hexdigest() != rnd.lower():
        raise ValueError(f"drand round {round_}: randomness is not sha256(signature)")
    return rnd.lower()


def drand_randomness(round_: int, timeout: float = 15.0, attempts: int = 4, backoff: float = 5.0) -> str:
    """Quicknet randomness for a round (hex), tried across the public drand mirrors with retries.
    Rounds are immutable once published, so results are cached for the life of the process."""
    import json
    import time
    import urllib.request
    from .protocol.horizon import QUICKNET_CHAIN
    if round_ in _DRAND_CACHE:
        return _DRAND_CACHE[round_]
    errors = []
    for attempt in range(attempts):
        for base in DRAND_ENDPOINTS:
            url = f"{base}/{QUICKNET_CHAIN}/public/{round_}"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "clearance-subnet"})
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    rnd = check_drand_beacon(round_, json.loads(r.read(1 << 16)))
                _DRAND_CACHE[round_] = rnd
                return rnd
            except Exception as e:          # network, HTTP, JSON or a failed check: try the next mirror
                errors.append(f"{base}: {type(e).__name__}: {e}"[:200])
        if attempt < attempts - 1:
            time.sleep(backoff * (attempt + 1))
    raise RuntimeError(f"drand round {round_} unavailable after {attempts} passes: {errors[-len(DRAND_ENDPOINTS):]}")
