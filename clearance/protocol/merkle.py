"""Merkle tree over a table's leaves: RFC 6962 / RFC 9162 (Certificate Transparency) hashing.

    leaf hash  = SHA-256(0x00 || leaf bytes)
    node hash  = SHA-256(0x01 || left || right)

The 0x00/0x01 prefixes separate leaves from interior nodes, so no interior node can be passed off as a
leaf (the second-preimage weakness of Bitcoin-style trees that duplicate the last node). The tree is
the RFC 6962 left-full tree: building level by level and carrying an unpaired last node up unchanged
gives exactly the RFC 6962 Merkle Tree Hash. Inclusion proofs are verified with the RFC 9162
section 2.1.3.2 algorithm, which also checks the proof against the tree size.
"""
from __future__ import annotations

import hashlib


def leaf_hash(data: bytes) -> bytes:
    return hashlib.sha256(b"\x00" + data).digest()


def node_hash(left: bytes, right: bytes) -> bytes:
    return hashlib.sha256(b"\x01" + left + right).digest()


EMPTY_ROOT = hashlib.sha256(b"").digest()


class Tree:
    """All levels kept in memory: ~64 bytes per leaf (a 700k-leaf weekly table is ~45 MB)."""

    def __init__(self, leaf_hashes: list[bytes]):
        self.levels = [list(leaf_hashes)]
        while len(self.levels[-1]) > 1:
            cur = self.levels[-1]
            nxt = [node_hash(cur[i], cur[i + 1]) for i in range(0, len(cur) - 1, 2)]
            if len(cur) % 2:
                nxt.append(cur[-1])
            self.levels.append(nxt)

    @property
    def size(self) -> int:
        return len(self.levels[0])

    @property
    def root(self) -> bytes:
        return self.levels[-1][0] if self.size else EMPTY_ROOT

    def path(self, index: int) -> list[bytes]:
        if not (0 <= index < self.size):
            raise IndexError(index)
        out = []
        i = index
        for lvl in self.levels[:-1]:
            sib = i ^ 1
            if sib < len(lvl):
                out.append(lvl[sib])
            i >>= 1
        return out


def bind_root(root: bytes, hotkey: str) -> bytes:
    """What a miner commits instead of the bare root: the root sealed to its own hotkey. Commitments are
    public the moment they are made, so with a bare root anyone could repeat a rival's commitment in the
    same week, point at the rival's reveals and score the same. A repeated bound root opens only for the
    hotkey it was made for, and the bare root stays unknown until that miner's first reveal."""
    return hashlib.sha256(b"clearance/bind/v1" + root + hotkey.encode()).digest()


def root_from_path(leaf_h: bytes, index: int, size: int, path: list[bytes]) -> bytes | None:
    """The root an inclusion proof leads to (RFC 9162 section 2.1.3.2), None if the proof has a wrong shape."""
    if not (0 <= index < size):
        return None
    fn, sn, r = index, size - 1, leaf_h
    for p in path:
        if sn == 0:
            return None
        if fn & 1 or fn == sn:
            r = node_hash(p, r)
            if not fn & 1:
                while not fn & 1 and fn != 0:
                    fn >>= 1
                    sn >>= 1
        else:
            r = node_hash(r, p)
        fn >>= 1
        sn >>= 1
    return r if sn == 0 else None


def verify(leaf_h: bytes, index: int, size: int, path: list[bytes], root: bytes) -> bool:
    return root_from_path(leaf_h, index, size, path) == root


def verify_leaf(leaf_bytes: bytes, index: int, committed_size: int, path: list[bytes], root: bytes,
                hotkey: str | None = None) -> bool:
    """What validators call: hash the revealed leaf bytes themselves and verify against the root AND the
    leaf count committed on chain with it. An RFC 9162 proof is bound to the tree size published with
    the root; the committed size must also equal the canonical queue length |Q_w|. With `hotkey`, `root` is
    a bound root (bind_root) and must have been made for that hotkey."""
    r = root_from_path(leaf_hash(leaf_bytes), index, committed_size, path)
    return r is not None and (r if hotkey is None else bind_root(r, hotkey)) == root


def mth(leaf_hashes: list[bytes]) -> bytes:
    """Reference recursive RFC 6962 Merkle Tree Hash (tests only)."""
    n = len(leaf_hashes)
    if n == 0:
        return EMPTY_ROOT
    if n == 1:
        return leaf_hashes[0]
    k = 1
    while k * 2 < n:
        k *= 2
    return node_hash(mth(leaf_hashes[:k]), mth(leaf_hashes[k:]))
