"""Decode xentrace's binary records (RAW-FORMAT.md 3.1).

LEND_EVENTS is the one field map of the Xen LEND_* trace events, as the xen lane defines them
(branch lending, commit b8c34285628a: xen/include/public/trace.h, xen/arch/x86/mm/mem_lending.c);
`./check contract` compares the ids and payload words with that tree.
"""
from __future__ import annotations

import struct
from collections import defaultdict
from dataclasses import dataclass, field

from .raw import Unparseable

TRC_LOST_RECORDS = 0x0001F001
TRC_TRACE_CPU_CHANGE = 0x0001F003
TRC_MEM = 0x0010F000

U32, U64, S32, KIND_FLAGS = "u32", "u64", "s32", "kind_flags"
LEND_EVENTS: dict[str, tuple[int, list[tuple[str, str]]]] = {
    "OPEN": (TRC_MEM + 32, [("borrower", U32), ("lease", U32), ("first_gfn", U64), ("nr", U32)]),
    "CLOSE": (TRC_MEM + 33, [("lease", U32), ("reason", U32)]),
    "MAP": (TRC_MEM + 34, [("lease", U32), ("gfn", U64), ("frame", U64), ("kind_flags", KIND_FLAGS),
                           ("epoch_lo", U32)]),
    "REVOKE_BEGIN": (TRC_MEM + 35, [("lease", U32), ("epoch", U64), ("first_gfn", U64), ("nr", U32)]),
    "LEAF_CLEAR": (TRC_MEM + 36, [("lease", U32), ("epoch", U64), ("last_gfn", U64)]),
    "FLUSH_DONE": (TRC_MEM + 37, [("lease", U32), ("epoch", U64)]),
    "REF_PUT": (TRC_MEM + 38, [("lease", U32), ("epoch", U64), ("count", U32)]),
    "REVOKE_END": (TRC_MEM + 39, [("lease", U32), ("epoch", U64), ("rc", S32)]),
    "FAULT": (TRC_MEM + 40, [("lease", U32), ("gfn", U64), ("access", U32), ("vcpu", U32), ("request", U64)]),
    "FAULT_DONE": (TRC_MEM + 41, [("request", U64), ("reply", U32)]),
}
BY_ID = {event_id: name for name, (event_id, _) in LEND_EVENTS.items()}
SALTED_FIELDS = frozenset({"gfn", "first_gfn", "last_gfn", "frame"})
CLOSE_REASONS = {0: "unmap", 1: "destroy", 2: "borrower-died", 3: "lender-died", 4: "registration-failed"}
FAULT_REPLIES = {0: "INVALID", 1: "RETRY", 2: "FAIL"}
WORDS = {U32: 1, S32: 1, KIND_FLAGS: 1, U64: 2}


@dataclass
class Record:
    index: int
    offset: int
    length: int
    cpu: int
    cpu_seq: int
    tsc: int
    name: str
    fields: dict[str, int]
    words: tuple[int, ...] = ()

    @property
    def lease(self) -> int | None:
        return self.fields.get("lease")

    @property
    def incarnation(self) -> str:
        return "" if self.lease is None else f"w{self.lease}"


@dataclass
class Trace:
    records: list[Record] = field(default_factory=list)
    lost_records: int = 0
    other_events: int = 0

    def merged(self) -> list[Record]:
        return sorted(self.records, key=lambda r: (r.tsc, r.cpu, r.cpu_seq))

    def named(self, *names: str) -> list[Record]:
        return [r for r in self.merged() if r.name in names]

    def borrowers(self) -> dict[int, int]:
        """lease -> borrower domid, from the LEND_OPEN records in this trace."""
        return {r.fields["lease"]: r.fields["borrower"] for r in self.records if r.name == "OPEN"}

    def leases(self) -> set[int]:
        return {r.lease for r in self.records if r.lease is not None}


def _fields(name: str, words: tuple[int, ...]) -> dict[str, int]:
    layout = LEND_EVENTS[name][1]
    expected = sum(WORDS[kind] for _, kind in layout)
    if len(words) != expected:
        raise Unparseable(f"LEND_{name} has {len(words)} data words, the field map expects {expected}")
    out: dict[str, int] = {}
    i = 0
    for fname, kind in layout:
        w = words[i]
        if kind == KIND_FLAGS:
            out["kind"], out["flags"] = w & 0xFF, w >> 8
        elif kind == S32:
            out[fname] = w - (1 << 32) if w & 0x80000000 else w
        elif kind == U64:
            out[fname] = w | words[i + 1] << 32
        else:
            out[fname] = w
        i += WORDS[kind]
    return out


def decode(data: bytes) -> Trace:
    trace = Trace()
    pos, cpu = 0, None
    seq: dict[int, int] = defaultdict(int)
    while pos < len(data):
        if pos + 4 > len(data):
            raise Unparseable(f"xentrace: truncated header at byte {pos}")
        (header,) = struct.unpack_from("<I", data, pos)
        n, has_tsc, event = (header >> 28) & 7, header >> 31, header & 0x0FFFFFFF
        size = 4 + 8 * has_tsc + 4 * n
        if pos + size > len(data):
            raise Unparseable(f"xentrace: truncated record at byte {pos}")
        tsc = struct.unpack_from("<Q", data, pos + 4)[0] if has_tsc else None
        words = struct.unpack_from(f"<{n}I", data, pos + 4 + 8 * has_tsc)
        if event == TRC_TRACE_CPU_CHANGE:
            if n < 1:
                raise Unparseable(f"xentrace: CPU change record without a CPU at byte {pos}")
            cpu = words[0]
        elif event == TRC_LOST_RECORDS:
            trace.lost_records += 1
        elif event in BY_ID:
            if cpu is None or tsc is None:
                raise Unparseable(f"xentrace: LEND record without a CPU or TSC at byte {pos}")
            name = BY_ID[event]
            trace.records.append(Record(len(trace.records), pos, size, cpu, seq[cpu], tsc, name,
                                        _fields(name, words), tuple(words)))
            seq[cpu] += 1
        else:
            trace.other_events += 1
        pos += size
    return trace
