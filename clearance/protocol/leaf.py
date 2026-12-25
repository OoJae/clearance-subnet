"""Leaf format of a sealed weekly table (INPI lane).

A table sealed for week w covers the canonical queue Q_w (see clearance.rpi.queue): the ascending
process numbers of every pending national word or mixed mark application as of gazette issue w.
Leaf k must hold Q_w[k]. Positions are fixed, so one process has exactly one leaf per table and a
miner cannot grind several answers for the same application.

Canonical bytes (big-endian), 10 to 50 bytes:
    b"CL1"            3 bytes   version tag
    process           4 bytes   uint32, INPI process number (9 digits)
    p_conflict        2 bytes   uint16, 0..1000: forecast probability, in thousandths, that the first
                                merit decision is a conflict outcome (Art. 124 XIX refusal or a
                                suspension pending an earlier mark)
    n                 1 byte    0..10, number of ranked earlier marks
    earlier[0..n-1]   4 bytes each, uint32 process numbers, most likely citation first; distinct and
                                different from `process`
"""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass

TAG = b"CL1"
MAX_RANK = 10
P_SCALE = 1000
MAX_PROCESS = 999_999_999
_HEAD = struct.Struct(">3sIHB")


class LeafError(ValueError):
    pass


@dataclass(frozen=True)
class Leaf:
    process: int
    p_conflict: int
    earlier: tuple[int, ...] = ()

    def validate(self) -> "Leaf":
        if not (0 < self.process <= MAX_PROCESS):
            raise LeafError(f"process out of range: {self.process}")
        if not (0 <= self.p_conflict <= P_SCALE):
            raise LeafError(f"p_conflict out of range: {self.p_conflict}")
        if len(self.earlier) > MAX_RANK:
            raise LeafError(f"more than {MAX_RANK} earlier marks")
        if len(set(self.earlier)) != len(self.earlier):
            raise LeafError("duplicate earlier marks")
        for e in self.earlier:
            if not (0 < e <= MAX_PROCESS) or e == self.process:
                raise LeafError(f"bad earlier mark: {e}")
        return self

    def to_bytes(self) -> bytes:
        try:
            self.validate()
            return _HEAD.pack(TAG, self.process, self.p_conflict, len(self.earlier)) + b"".join(
                struct.pack(">I", e) for e in self.earlier)
        except (TypeError, struct.error):
            raise LeafError(f"process numbers and p_conflict must be whole numbers: {self}") from None

    @classmethod
    def from_bytes(cls, b: bytes) -> "Leaf":
        if len(b) < _HEAD.size:
            raise LeafError("leaf too short")
        tag, proc, p, n = _HEAD.unpack_from(b)
        if tag != TAG:
            raise LeafError("bad tag")
        if n > MAX_RANK or len(b) != _HEAD.size + 4 * n:
            raise LeafError("bad length")
        earlier = tuple(struct.unpack_from(">I", b, _HEAD.size + 4 * i)[0] for i in range(n))
        return cls(proc, p, earlier).validate()

    def to_json(self) -> str:
        return json.dumps({"process": f"{self.process:09d}", "p_conflict": self.p_conflict,
                           "earlier": [f"{e:09d}" for e in self.earlier]}, separators=(",", ":"))

    @classmethod
    def from_obj(cls, o: dict) -> "Leaf":
        return cls(int(o["process"]), int(o["p_conflict"]), tuple(int(x) for x in o.get("earlier", ()))).validate()

