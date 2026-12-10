"""Xen trace files as xentrace stores them (RAW-FORMAT.md section 3.1), fixture side only.

Second implementation written from Xen's xen/include/public/trace.h (struct t_rec: event:28,
extra_u32:3, cycles_included:1, then cycles_lo and cycles_hi when bit 31 is set, then up to 7
data words) and tools/xentrace/xentrace.c (write_buffer: before every window of one CPU's buffer
xentrace writes a TRC_TRACE_CPU_CHANGE record, struct cpu_change_record {header; int cpu;
unsigned window_size}, window_size being the byte count of that window). The TRC_MEM_LEND_*
payloads and their order follow the xen lane's commit e96b07f5 (`public/trace.h`,
`xen/arch/x86/mm/mem_lending.c`: every record is TRACE_TIME, so it carries a TSC). It shares no
code with lend-qa.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

TRC_LOST_RECORDS = 0x0001F001
TRC_TRACE_CPU_CHANGE = 0x0001F003
TRC_MEM_PAGE_GRANT_MAP = 0x0010F001      # TRACE_TIME(..., op->dom): 1 word, timed
TRC_MEM_PAGE_GRANT_UNMAP = 0x0010F002    # TRACE_TIME(..., dom): 1 word, timed
TRC_MEM_DECREASE_RESERVATION = 0x0010F005  # trace(): gfn_lo, gfn_hi, domid, order; untimed

LEND_OPEN = 0x0010F020         # borrower, lease, first_gfn (64), frames
LEND_CLOSE = 0x0010F021        # lease, reason
LEND_MAP = 0x0010F022          # lease, gfn (64), frame (64), kind | flags << 8, epoch_lo
LEND_REVOKE_BEGIN = 0x0010F023  # lease, epoch (64), first_gfn (64), frames
LEND_LEAF_CLEAR = 0x0010F024   # lease, epoch (64), last gfn cleared (64)
LEND_FLUSH_DONE = 0x0010F025   # lease, epoch (64)
LEND_REF_PUT = 0x0010F026      # lease, epoch (64), frames
LEND_REVOKE_END = 0x0010F027   # lease, epoch (64), result
LEND_FAULT = 0x0010F028        # lease, gfn (64), access, vcpu, request (64)
LEND_FAULT_DONE = 0x0010F029   # request (64), reply

READ, WRITE = 0, 1
INVALID, RETRY, FAIL = 0, 1, 2                      # IOREQ_FAULT_*
CLOSE_UNMAP, CLOSE_DESTROY, CLOSE_BORROWER, CLOSE_LENDER, CLOSE_FAILED = 0, 1, 2, 3, 4
RAM, MMIO = 0, 1
F_WRITABLE = 1 << 0                                 # XEN_LEND_F_*
F_CACHE_WB, F_CACHE_WC, F_CACHE_UC = 0 << 1, 1 << 1, 2 << 1
LEND_CHUNK = 256

TSC_HZ = 3_800_000_000        # invariant TSC of the 3.8 GHz host; one clock for every pCPU
POLL_NS = 100_000_000         # xentrace's default poll period
WINDOW_MAX = 256 * 4096 - 8   # `xentrace -S 256`: 256 pages per CPU minus struct t_buf


def lohi(value: int) -> list[int]:
    return [value & 0xFFFFFFFF, (value >> 32) & 0xFFFFFFFF]


def tsc_of(ns: int) -> int:
    return ns * TSC_HZ // 1_000_000_000


def encode_record(event: int, words: list[int], tsc: int | None) -> bytes:
    if len(words) > 7 or event >> 28:
        raise ValueError(f"record {event:#x} with {len(words)} words cannot be encoded")
    header = event | (len(words) << 28) | (0x80000000 if tsc is not None else 0)
    data = struct.pack("<I", header)
    if tsc is not None:
        data += struct.pack("<II", *lohi(tsc))
    return data + struct.pack(f"<{len(words)}I", *(w & 0xFFFFFFFF for w in words))


def encode_cpu_change(cpu: int, window_size: int) -> bytes:
    return struct.pack("<IiI", TRC_TRACE_CPU_CHANGE | (2 << 28), cpu, window_size)


@dataclass(eq=False)
class Rec:
    cpu: int
    ns: int          # Xen system time in ns; the TSC is derived from it
    event: int
    words: list[int]
    timed: bool = True
    tags: dict = field(default_factory=dict)


class XenTrace:
    """The records of one xentrace run, kept per pCPU and written as xentrace would."""

    def __init__(self, ncpus: int, start_ns: int):
        self.ncpus = ncpus
        self.start_ns = start_ns
        self.recs: list[Rec] = []

    def add(self, cpu: int, ns: int, event: int, words: list[int], timed: bool = True, **tags) -> Rec:
        if ns <= self.start_ns:
            raise ValueError("record before xentrace started")
        rec = Rec(cpu, ns, event, list(words), timed, tags)
        self.recs.append(rec)
        return rec

    def open(self, cpu, ns, borrower, lease, first_gfn, frames):
        return self.add(cpu, ns, LEND_OPEN, [borrower, lease, *lohi(first_gfn), frames], lease=lease)

    def close(self, cpu, ns, lease, reason):
        return self.add(cpu, ns, LEND_CLOSE, [lease, reason], lease=lease)

    def map(self, cpu, ns, lease, gfn, frame, kind, flags, epoch, **tags):
        return self.add(cpu, ns, LEND_MAP, [lease, *lohi(gfn), *lohi(frame), kind | (flags << 8),
                                            epoch & 0xFFFFFFFF], lease=lease, gfn=gfn, **tags)

    def fault(self, cpu, ns, lease, gfn, access, vcpu, request, **tags):
        return self.add(cpu, ns, LEND_FAULT, [lease, *lohi(gfn), access, vcpu, *lohi(request)],
                        lease=lease, gfn=gfn, req=request, **tags)

    def fault_done(self, cpu, ns, request, reply, **tags):
        return self.add(cpu, ns, LEND_FAULT_DONE, [*lohi(request), reply], req=request, **tags)

    def chunk(self, cpu: int, ns: int, lease: int, epoch: int, first_gfn: int, frames: int,
              cleared: list[int], result: int = 0) -> int:
        """lend_revoke_chunk(): BEGIN, then LEAF_CLEAR, FLUSH_DONE and REF_PUT if it cleared an entry,
        then END; returns the END record's time."""
        if not 0 < frames <= LEND_CHUNK or any(not first_gfn <= g < first_gfn + frames for g in cleared):
            raise ValueError("bad revoke chunk")
        e = lohi(epoch)
        tags = {"lease": lease, "epoch": epoch}
        t = ns
        self.add(cpu, t, LEND_REVOKE_BEGIN, [lease, *e, *lohi(first_gfn), frames], step="begin", **tags)
        t += 180 + 11 * frames + 55 * len(cleared)       # p2m walk and clears under the p2m lock
        if cleared:
            self.add(cpu, t, LEND_LEAF_CLEAR, [lease, *e, *lohi(max(cleared))], step="leaf", **tags)
            t += 2_600 + 6 * len(cleared)                # p2m_tlb_flush_sync(): every pCPU flushed
            self.add(cpu, t, LEND_FLUSH_DONE, [lease, *e], step="flush", **tags)
            t += 140                                     # p2m_unlock()
            self.add(cpu, t, LEND_REF_PUT, [lease, *e, len(cleared)], step="refput", **tags)
            t += 90 + 38 * len(cleared)                  # lend_put_frame() per frame
        t += 60
        self.add(cpu, t, LEND_REVOKE_END, [lease, *e, result & 0xFFFFFFFF], step="end", **tags)
        return t

    def grant_map(self, cpu, ns, granter):
        return self.add(cpu, ns, TRC_MEM_PAGE_GRANT_MAP, [granter])

    def grant_unmap(self, cpu, ns, granter):
        return self.add(cpu, ns, TRC_MEM_PAGE_GRANT_UNMAP, [granter])

    def decrease_reservation(self, cpu, ns, gfn, domid, order=0):
        return self.add(cpu, ns, TRC_MEM_DECREASE_RESERVATION, [*lohi(gfn), domid, order], timed=False)

    def find(self, **tags) -> list[Rec]:
        return [r for r in self.recs if all(r.tags.get(k) == v for k, v in tags.items())]

    def encode(self, recs: list[Rec] | None = None) -> bytes:
        """xentrace's output: per poll, for CPU 0..n-1, a CPU_CHANGE record and that CPU's new records."""
        recs = self.recs if recs is None else recs
        per_cpu: dict[int, list[Rec]] = {}
        for rec in recs:
            per_cpu.setdefault(rec.cpu, []).append(rec)
        for cpu, lst in per_cpu.items():
            lst.sort(key=lambda r: r.ns)
            for a, b in zip(lst, lst[1:]):
                if b.ns <= a.ns:
                    raise ValueError(f"pCPU {cpu}: two records at {a.ns} and {b.ns}")
        if not recs:
            return b""
        end = max(r.ns for r in recs)
        out = bytearray()
        pos = {cpu: 0 for cpu in per_cpu}
        bound = self.start_ns + POLL_NS
        while True:
            for cpu in range(self.ncpus):
                lst = per_cpu.get(cpu, [])
                i = j = pos.get(cpu, 0)
                while j < len(lst) and lst[j].ns <= bound:
                    j += 1
                if j > i:
                    body = b"".join(encode_record(r.event, r.words, tsc_of(r.ns) if r.timed else None)
                                    for r in lst[i:j])
                    if len(body) > WINDOW_MAX:
                        raise ValueError(f"pCPU {cpu}: {len(body)} bytes in one poll would lose records")
                    out += encode_cpu_change(cpu, len(body)) + body
                    pos[cpu] = j
            if bound >= end:
                return bytes(out)
            bound += POLL_NS
