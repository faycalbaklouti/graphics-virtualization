from __future__ import annotations

import re
from collections import Counter, defaultdict

from . import order
from .ftrace import REVOKE, TraceEvent, callbacks, window_lenders
from .probelines import first
from .raw import Unbound, Unparseable
from .xentrace import FAULT_REPLIES, Record, Trace


def slot_range(lines: list[dict], slot: int) -> tuple[int, int]:
    rec = first(lines, _key="SLOT", op="add", slot=slot, result="ok")
    if rec is None:
        raise Unparseable(f"no successful SLOT op=add slot={slot}")
    return rec["gfn"], rec["nr"]


def in_range(gfn: int, rng: tuple[int, int]) -> bool:
    return rng[0] <= gfn < rng[0] + rng[1]


#: R6-R52 (qa round 6): LEND_MAP carries the low 32 bits of the window's epoch, read under the window lock
EPOCH_LO = 0xFFFFFFFF


def after_chunk(mapped: Record, epoch: int) -> bool:
    """R6-R52 (qa round 6): a LEND_MAP came after revoke chunk `epoch` of its window: Xen traces the map with the
    window's epoch (epoch_lo) under the lock that orders maps against revoke chunks, and each chunk takes the next epoch
    under that lock, so the map and the chunk need no clock"""
    return mapped.fields["epoch_lo"] >= epoch & EPOCH_LO


def map_frames(trace: Trace, lease: int | None = None) -> dict[int, list[int]]:
    """Each GFN's mapped frames in Xen's order, of every window or of `lease`'s. R6-R52 (qa round 6): ordered by
    epoch_lo, not by TSC: a GFN is mapped again only after a revoke chunk cleared it, which takes a new epoch, so its
    maps' epochs increase"""
    frames: dict[int, list[int]] = defaultdict(list)
    for r in sorted(trace.named("MAP"), key=lambda r: r.fields["epoch_lo"]):
        if lease is None or r.lease == lease:
            frames[r.fields["gfn"]].append(r.fields["frame"])
    return frames


def changed_frames(before: Trace, after: Trace) -> list[int]:
    last = {gfn: seq[-1] for gfn, seq in map_frames(before).items()}
    return sorted(gfn for gfn, seq in map_frames(after).items() if gfn in last and any(f != last[gfn] for f in seq))


def refs_balanced(trace: Trace) -> tuple[bool, str]:
    """A26: per window (lease), every LEND_MAP is matched by a reference put and a LEND_CLOSE is recorded. Each revoke
    chunk (lease, epoch) puts exactly the frames that lease mapped in its range and had not put since; no mapped
    frame is left at the end; and every lease lent frames. F5 (qa round 4): every revoke chunk of the trace also passes
    S07's per-epoch rules (order.epoch_problems: a chunk that put frames cleared their leaves and flushed every CPU
    first, records each of LEAF_CLEAR, FLUSH_DONE and REF_PUT once, and ends with REVOKE_END 0), and no record of a
    window follows its LEND_CLOSE (events_after_close). R6-R52 (qa round 6): each LEND_MAP is owed by the first revoke
    chunk of its window with a later epoch whose range holds its GFN (after_chunk), not by TSC order, which two CPUs'
    clocks can invert; a map that no such chunk covers is never put."""
    chunks: dict[int, list[Record]] = defaultdict(list)
    for r in trace.records:
        if r.name == "REVOKE_BEGIN":
            chunks[r.lease].append(r)
    for found in chunks.values():
        found.sort(key=lambda r: r.fields["epoch"])
    maps, live = defaultdict(int), defaultdict(lambda: defaultdict(int))
    owed, puts = defaultdict(int), defaultdict(int)
    for r in trace.records:
        if r.name == "MAP":
            maps[r.lease] += 1
            chunk = next((c for c in chunks[r.lease] if not after_chunk(r, c.fields["epoch"])
                          and c.fields["first_gfn"] <= r.fields["gfn"] < c.fields["first_gfn"] + c.fields["nr"]), None)
            if chunk is None:
                live[r.lease][r.fields["gfn"]] += 1
            else:
                owed[(r.lease, chunk.fields["epoch"])] += 1
        elif r.name == "REF_PUT":
            puts[(r.lease, r.fields["epoch"])] += r.fields["count"]
    disorder = [x for ep in order.epochs(trace).values() for x in order.epoch_problems(ep)]
    late = events_after_close(trace)
    if disorder or late:
        return False, (f"revoke chunks against XSA-535 order {disorder[:3]} ({len(disorder)}); records after their "
                       f"window's LEND_CLOSE {[f'{r.name} w{r.lease}' for r in late[:3]]} ({len(late)})")
    leases = set(maps) | {lease for lease, _ in puts} | {r.lease for r in trace.records if r.name == "OPEN"}
    closed = {r.lease for r in trace.records if r.name == "CLOSE"}
    chunks = {f"w{k[0]} epoch {k[1]}": (owed[k], puts[k]) for k in set(owed) | set(puts) if owed[k] != puts[k]}
    bad = {f"w{lease}": what for lease in sorted(leases) for what, ok in (
        ("lent nothing", maps[lease] > 0), (f"{sum(live[lease].values())} mapped frames never put", not any(live[lease].values())),
        ("no LEND_CLOSE", lease in closed)) if not ok}
    return bool(leases) and not bad and not chunks, (f"per window: LEND_MAP frames {dict((f'w{k}', v) for k, v in maps.items())}; "
                                                    f"chunks whose puts differ from their mapped frames {chunks}; {bad or 'every map put, every window closed'}")


def completions(trace: Trace, lease: int, part: str) -> dict[int, Record]:
    """R6-R101, R6-R102 (qa round 6): each LEND_FAULT_DONE of the trace by its request number, which pairs it with its
    fault. LEND_FAULT_DONE carries only the request number and the reply, and each window numbers its own requests, so
    a completion is attributed only in a trace that pairs uniquely: (i) every LEND_FAULT is of `lease`, (ii) no request
    number is on two LEND_FAULTs, (iii) nor on two LEND_FAULT_DONEs, and (iv) every LEND_FAULT_DONE has a LEND_FAULT of
    its number. Otherwise the check that pairs them fails as unverifiable (`part` names the trace's sub-run). Pairing by
    number does not depend on order, so TSC skew between the CPUs' buffers cannot misattribute a completion. R6-R103
    (qa round 6): a LEND_FAULT_DONE whose reply is not a known one (FAULT_REPLIES) makes the trace unverifiable too, so
    a completed fault never reads as unanswered."""
    faults, done = trace.named("FAULT"), trace.named("FAULT_DONE")
    asked, answered = Counter(r.fields["request"] for r in faults), Counter(r.fields["request"] for r in done)
    other = sorted({r.lease for r in faults} - {lease})
    twice = sorted(n for n, k in asked.items() if k > 1)
    again = sorted(n for n, k in answered.items() if k > 1)
    surplus = sorted(set(answered) - set(asked))
    unknown = sorted((r.fields["request"], r.fields["reply"]) for r in done if r.fields["reply"] not in FAULT_REPLIES)
    problems = []
    if other:
        problems.append(f"LEND_FAULT of lease {other} beside lease {lease}")
    if twice:
        problems.append(f"request {twice[:4]} on two or more LEND_FAULTs")
    if again:
        problems.append(f"request {again[:4]} on two or more LEND_FAULT_DONEs")
    if surplus:
        problems.append(f"LEND_FAULT_DONE of request {surplus[:4]} without a LEND_FAULT")
    if unknown:
        problems.append(f"LEND_FAULT_DONE (request, reply) {unknown[:4]} with a reply that is not a known one")
    if problems:
        raise Unbound(f"{part}: fault completions unverifiable (LEND_FAULT_DONE carries no lease): "
                      f"{'; '.join(problems)}")
    return {r.fields["request"]: r for r in done}


def unanswered_faults(trace: Trace) -> list[Record]:
    done = {r.fields["request"] for r in trace.records if r.name == "FAULT_DONE"}
    return [r for r in trace.records if r.name == "FAULT" and r.fields["request"] not in done]


def teardown_sweep(records: list[Record], first_gfn: int, nr: int, close_cpu: int) -> tuple[int, int] | None:
    """R6-R87 (qa round 6): the first and last epochs of a window's teardown sweep, the last run of its revoke chunks
    that, in epoch order, tiles [first_gfn, first_gfn + nr) from the first GFN to the end: lend_window_teardown sweeps
    the window so before LEND_CLOSE (in all 128 closed windows of the live records and the positive fixtures). R6-R90
    (qa round 6): and whose final chunk ran on LEND_CLOSE's CPU, before LEND_CLOSE there (the caller passes no record
    after it): lend_window_teardown does not preempt after its final chunk before it traces LEND_CLOSE"""
    chunks = sorted((r for r in records if r.name == "REVOKE_BEGIN"), key=lambda r: r.fields["epoch"])
    found = None
    for i, chunk in enumerate(chunks):
        if chunk.fields["first_gfn"] != first_gfn:
            continue
        j, end = i, first_gfn + chunk.fields["nr"]
        while end < first_gfn + nr and j + 1 < len(chunks) and chunks[j + 1].fields["first_gfn"] == end:
            j += 1
            end += chunks[j].fields["nr"]
        if end == first_gfn + nr and chunks[j].cpu == close_cpu:
            found = (chunk.fields["epoch"], chunks[j].fields["epoch"])
    return found


def events_after_close(trace: Trace) -> list[Record]:
    """The records of a window that follow its LEND_CLOSE. R6-R52 (qa round 6): where Xen's window lock orders them,
    not by TSC. LEND_CLOSE comes after the window's last revoke chunk (lend_window_teardown), so no chunk record
    follows it, and a LEND_MAP follows it only with an epoch_lo of that last chunk or later. Other records (a
    LEND_FAULT) carry no epoch and keep TSC order. R6-R83 (qa round 6): a lease's second LEND_CLOSE follows its first,
    and every record of the lease after a LEND_CLOSE on that LEND_CLOSE's CPU (cpu_seq: one CPU's records in hardware
    order) follows it, whatever its epoch or TSC; such a chunk does not count toward the window's last one. R6-R87 (qa
    round 6): on any CPU, a revoke record with an epoch after the window's teardown sweep (teardown_sweep, from its
    LEND_OPEN) and a LEND_MAP after the sweep's first chunk follow the close; R6-R83's last chunk stands in only for a
    window without its LEND_OPEN or without such a sweep."""
    merged = trace.merged()
    closes: dict[int, list[Record]] = {}
    first: dict[int, int] = {}
    for i, r in enumerate(merged):
        if r.name == "CLOSE":
            closes.setdefault(r.lease, []).append(r)
            first.setdefault(r.lease, i)

    def on_close_cpu(r: Record) -> bool:
        return any(r.cpu == c.cpu and r.cpu_seq > c.cpu_seq for c in closes.get(r.lease, ()))
    of_lease: dict[int, list[Record]] = {}
    for r in trace.records:
        if r.lease in closes and not on_close_cpu(r):
            of_lease.setdefault(r.lease, []).append(r)
    sweeps: dict[int, tuple[int, int]] = {}
    for lease, records in of_lease.items():
        opened = next((r for r in records if r.name == "OPEN"), None)
        sweep = (teardown_sweep(records, opened.fields["first_gfn"], opened.fields["nr"], closes[lease][0].cpu)
                 if opened else None)
        if sweep:
            sweeps[lease] = sweep
    last: dict[int, int] = {}
    for r in trace.records:
        if r.name == "REVOKE_BEGIN" and r.lease not in sweeps and not on_close_cpu(r):
            last[r.lease] = max(last.get(r.lease, 0), r.fields["epoch"])

    def after(i: int, r: Record) -> bool:
        if on_close_cpu(r):
            return True
        if r.lease in sweeps and r.name in order.REVOKE_EVENTS:
            return r.fields["epoch"] > sweeps[r.lease][1]
        if r.lease in sweeps and r.name == "MAP":
            return after_chunk(r, sweeps[r.lease][0])
        if r.name in order.REVOKE_EVENTS and r.lease in last:
            return False
        if r.name == "MAP" and r.lease in last:
            return after_chunk(r, last[r.lease])
        return i > first[r.lease]
    return ([c for cs in closes.values() for c in cs[1:]]
            + [r for i, r in enumerate(merged) if r.lease in closes and r.name != "CLOSE" and after(i, r)])


def trigger_begin(trace: Trace, lease: int, linux: list[TraceEvent], event: int | None) -> Record | None:
    """Decision 7: where a teardown that the lender's task triggered begins in Xen. Of the lease's LEND_REVOKE_BEGIN
    records after its last LEND_MAP, the first with the epoch, first GFN and frame count of a privcmd_lend_revoke with
    rc 0 of the trigger's kind by the lender's task (the pid that traced the window's open): a slot kill, outside any
    callback, when `event` is None (slot-del, close-lending), else one inside a callback of MMU notifier event `event`
    (munmap, exec). The task's earlier revokes of another kind do not count; Xen times are never compared with
    collect's clock."""
    maps = [r for r in trace.records if r.name == "MAP" and r.lease == lease]
    # R6-R52 (qa round 6): "after its last LEND_MAP" by epoch: a chunk with a later epoch than every map's epoch_lo
    begins = sorted((r for r in trace.records if maps and r.name == "REVOKE_BEGIN" and r.lease == lease
                     and all(not after_chunk(m, r.fields["epoch"]) for m in maps)), key=lambda r: r.fields["epoch"])
    lenders = window_lenders(linux)
    kind = {id(rv): cb.start.fields["event"] for cb in callbacks(linux)[0] for rv in cb.revokes}
    caused = {(e.fields["epoch"], e.fields["first_gfn"], e.fields["nr"]) for e in linux
              if e.name == REVOKE and e.fields["rc"] == 0 and lenders.get(e.fields["window"]) == e.pid
              and kind.get(id(e)) == event}
    return next((r for r in begins if (r.fields["epoch"], r.fields["first_gfn"], r.fields["nr"]) in caused), None)


def death_begin(trace: Trace, lease: int) -> Record | None:
    """Decision 7: where Xen's own teardown of a dead domain's window begins. lend_window_teardown() revokes the window
    chunk by chunk from its first GFN, so it is the lease's last LEND_REVOKE_BEGIN at that GFN. R6-R52 (qa round 6):
    last by epoch, which Xen takes under the window lock, not by TSC."""
    first_gfn = next(r.fields["first_gfn"] for r in trace.records if r.name == "OPEN" and r.lease == lease)
    return max((r for r in trace.records if r.name == "REVOKE_BEGIN" and r.lease == lease
                and r.fields["first_gfn"] == first_gfn), key=lambda r: r.fields["epoch"], default=None)


def teardown_load(trace: Trace, begin: Record, part: str) -> tuple[int, list[Record]]:
    """At a teardown that begins with the LEND_REVOKE_BEGIN `begin`: the frames still lent (LEND_REF_PUT of its lease
    from there on) and the faults in flight (a LEND_FAULT of its lease before it whose LEND_FAULT_DONE comes after it,
    or never). R6-R52 (qa round 6): the frames still lent are put by chunks of its epoch or later, which the window lock
    orders; a fault and its completion carry no epoch, so the faults in flight keep TSC order. R6-R102 (qa round 6):
    that completion is the fault's own, paired by request number (completions), so `part`'s trace must pair uniquely."""
    lease = begin.lease
    merged = trace.merged()
    start = next(i for i, r in enumerate(merged) if r is begin)
    at = {id(r): i for i, r in enumerate(merged)}
    done = {n: at[id(r)] for n, r in completions(trace, lease, part).items()}
    lent = sum(r.fields["count"] for r in trace.records if r.name == "REF_PUT" and r.lease == lease
               and r.fields["epoch"] >= begin.fields["epoch"])
    flying = [r for r in merged[:start]
              if r.name == "FAULT" and r.lease == lease and done.get(r.fields["request"], len(merged)) > start]
    return lent, flying


def node_set(text: str) -> set[int]:
    nodes: set[int] = set()
    for part in text.strip().split(","):
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part.strip())
        if not m:
            raise Unparseable(f"node list {text.strip()!r}")
        nodes.update(range(int(m.group(1)), int(m.group(2) or m.group(1)) + 1))
    return nodes
