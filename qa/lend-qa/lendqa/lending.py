from __future__ import annotations

import re
from collections import defaultdict

from . import order
from .ftrace import REVOKE, TraceEvent, callbacks, window_lenders
from .probelines import first
from .raw import Unparseable
from .xentrace import Record, Trace


def slot_range(lines: list[dict], slot: int) -> tuple[int, int]:
    rec = first(lines, _key="SLOT", op="add", slot=slot, result="ok")
    if rec is None:
        raise Unparseable(f"no successful SLOT op=add slot={slot}")
    return rec["gfn"], rec["nr"]


def in_range(gfn: int, rng: tuple[int, int]) -> bool:
    return rng[0] <= gfn < rng[0] + rng[1]


def map_frames(trace: Trace) -> dict[int, list[int]]:
    frames: dict[int, list[int]] = defaultdict(list)
    for r in trace.named("MAP"):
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
    window follows its LEND_CLOSE (events_after_close)."""
    maps, live = defaultdict(int), defaultdict(lambda: defaultdict(int))
    owed, puts = defaultdict(int), defaultdict(int)
    for r in trace.merged():
        if r.name == "MAP":
            maps[r.lease] += 1
            live[r.lease][r.fields["gfn"]] += 1
        elif r.name == "REVOKE_BEGIN":
            span = range(r.fields["first_gfn"], r.fields["first_gfn"] + r.fields["nr"])
            owed[(r.lease, r.fields["epoch"])] += sum(live[r.lease].pop(g) for g in [g for g in live[r.lease] if g in span])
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


def unanswered_faults(trace: Trace) -> list[Record]:
    done = {r.fields["request"] for r in trace.records if r.name == "FAULT_DONE"}
    return [r for r in trace.records if r.name == "FAULT" and r.fields["request"] not in done]


def events_after_close(trace: Trace) -> list[Record]:
    merged = trace.merged()
    closes = {r.lease: i for i, r in enumerate(merged) if r.name == "CLOSE"}
    return [r for i, r in enumerate(merged) if r.lease in closes and i > closes[r.lease]]


def trigger_begin(trace: Trace, lease: int, linux: list[TraceEvent], event: int | None) -> Record | None:
    """Decision 7: where a teardown that the lender's task triggered begins in Xen. Of the lease's LEND_REVOKE_BEGIN
    records after its last LEND_MAP, the first with the epoch, first GFN and frame count of a privcmd_lend_revoke with
    rc 0 of the trigger's kind by the lender's task (the pid that traced the window's open): a slot kill, outside any
    callback, when `event` is None (slot-del, close-lending), else one inside a callback of MMU notifier event `event`
    (munmap, exec). The task's earlier revokes of another kind do not count; Xen times are never compared with
    collect's clock."""
    merged = trace.merged()
    maps = [i for i, r in enumerate(merged) if r.name == "MAP" and r.lease == lease]
    begins = [r for i, r in enumerate(merged) if maps and i > maps[-1] and r.name == "REVOKE_BEGIN" and r.lease == lease]
    lenders = window_lenders(linux)
    kind = {id(rv): cb.start.fields["event"] for cb in callbacks(linux)[0] for rv in cb.revokes}
    caused = {(e.fields["epoch"], e.fields["first_gfn"], e.fields["nr"]) for e in linux
              if e.name == REVOKE and e.fields["rc"] == 0 and lenders.get(e.fields["window"]) == e.pid
              and kind.get(id(e)) == event}
    return next((r for r in begins if (r.fields["epoch"], r.fields["first_gfn"], r.fields["nr"]) in caused), None)


def death_begin(trace: Trace, lease: int) -> Record | None:
    """Decision 7: where Xen's own teardown of a dead domain's window begins. lend_window_teardown() revokes the window
    chunk by chunk from its first GFN, so it is the lease's last LEND_REVOKE_BEGIN at that GFN."""
    first_gfn = next(r.fields["first_gfn"] for r in trace.records if r.name == "OPEN" and r.lease == lease)
    return next((r for r in reversed(trace.named("REVOKE_BEGIN"))
                 if r.lease == lease and r.fields["first_gfn"] == first_gfn), None)


def teardown_load(trace: Trace, begin: Record) -> tuple[int, list[Record]]:
    """At a teardown that begins with the LEND_REVOKE_BEGIN `begin`: the frames still lent (LEND_REF_PUT of its lease
    from there on) and the faults in flight (a LEND_FAULT of its lease before it whose LEND_FAULT_DONE comes after it,
    or never)."""
    lease = begin.lease
    merged = trace.merged()
    start = next(i for i, r in enumerate(merged) if r is begin)
    done = {r.fields["request"]: i for i, r in enumerate(merged) if r.name == "FAULT_DONE"}
    lent = sum(r.fields["count"] for r in merged[start:] if r.name == "REF_PUT" and r.lease == lease)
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
