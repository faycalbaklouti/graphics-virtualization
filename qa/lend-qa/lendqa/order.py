"""The S07 XSA-535 ordering oracle (RAW-FORMAT.md section 4, S07 rules 1-3).

Order comes only from causality: one Xen CPU's record order within an epoch, epoch numbers that
Xen hands to Linux, and one Linux task's event order. Clocks of different domains are never
compared.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .ftrace import REVOKE, Callback, TraceEvent, upgrade_revokes, window_doms
from .raw import Unbound
from .xentrace import Record, Trace

REVOKE_EVENTS = ("REVOKE_BEGIN", "LEAF_CLEAR", "FLUSH_DONE", "REF_PUT", "REVOKE_END")
# F1 (qa round 4): xen 4de49e4944dc records these three only for a revoke chunk that cleared at least one entry
# (xen/include/public/trace.h:133-134, xen/arch/x86/mm/mem_lending.c:296-370); a chunk that cleared nothing has
# REVOKE_BEGIN and REVOKE_END alone.
CLEARED = ("LEAF_CLEAR", "FLUSH_DONE", "REF_PUT")


@dataclass
class Epoch:
    lease: int
    borrower: int | None
    epoch: int
    events: list[Record] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"w{self.lease} epoch {self.epoch}"

    def first(self, name: str) -> Record | None:
        return next((r for r in self.events if r.name == name), None)


def cleared(ep: Epoch) -> bool:
    """F1 (qa round 4): the chunk cleared at least one entry, so Xen recorded its LEAF_CLEAR, FLUSH_DONE and REF_PUT."""
    return all(ep.first(name) is not None for name in CLEARED)


def epochs(trace: Trace) -> dict[tuple[int, int], Epoch]:
    borrowers = trace.borrowers()
    out: dict[tuple[int, int], Epoch] = {}
    for r in trace.merged():
        if r.name in REVOKE_EVENTS:
            key = (r.fields["lease"], r.fields["epoch"])
            out.setdefault(key, Epoch(key[0], borrowers.get(key[0]), key[1])).events.append(r)
    for ep in out.values():
        ep.events.sort(key=lambda r: (r.cpu, r.cpu_seq))
    return out


def epoch_problems(ep: Epoch) -> list[str]:
    """Rule 1: BEGIN < every LEAF_CLEAR < FLUSH_DONE < first REF_PUT <= END, in the one CPU's record order. An epoch on
    several CPUs fails (decision 5, round 3): Xen runs one revoke chunk under the window lock with no preemption point
    (lend_revoke_chunk), a continued XEN_DMOP_lend_revoke goes on with the next chunk and epoch, and no trace record
    ties records on another CPU to the same domain, dm_op, window and epoch (TRC_PV_HYPERCALL_V2 records no dm_op
    argument, and no LEND record names the caller or a continuation). The xen lane's round 3 (4de49e4944dc) keeps
    that: each chunk takes a new epoch, carried by all five of its records, and -ERESTART comes only between chunks
    (decision 5, qa round 3b), so consecutive epochs may run on different CPUs, which nothing here compares.

    F1 (qa round 4): Xen records LEAF_CLEAR, FLUSH_DONE and REF_PUT only for a chunk that cleared an entry, so an
    epoch of REVOKE_BEGIN and REVOKE_END alone passes here (an epoch that had to clear something is judged by the
    caller: S07's revoke-epochs-cleared, lending.refs_balanced). The three are all or nothing: if any is present, each
    is present exactly once, a missing one fails by name, and they come in the order LEAF_CLEAR < FLUSH_DONE < REF_PUT;
    LEAF_CLEAR's last GFN lies in the chunk [first_gfn, first_gfn + nr), and REF_PUT puts 1..nr frames."""
    cpus = sorted({r.cpu for r in ep.events})
    if len(cpus) != 1:
        return [f"{ep.label}: events on CPUs {cpus}; one CPU's record order is required, and no trace record ties "
                "them to one continued XEN_DMOP_lend_revoke"]
    names = [r.name for r in ep.events]
    problems = []
    for name in ("REVOKE_BEGIN", "REVOKE_END"):
        if names.count(name) != 1:
            problems.append(f"{ep.label}: {names.count(name)} {name} records")
    if names[0] != "REVOKE_BEGIN":
        problems.append(f"{ep.label}: first record is {names[0]}, not REVOKE_BEGIN")
    if names[-1] != "REVOKE_END":
        problems.append(f"{ep.label}: last record is {names[-1]}, not REVOKE_END")
    flush = [i for i, n in enumerate(names) if n == "FLUSH_DONE"]
    leaves = [i for i, n in enumerate(names) if n == "LEAF_CLEAR"]
    puts = [i for i, n in enumerate(names) if n == "REF_PUT"]
    for name, found in (("LEAF_CLEAR", leaves), ("FLUSH_DONE", flush), ("REF_PUT", puts)):
        if len(found) > 1:
            problems.append(f"{ep.label}: {len(found)} {name} records")
    if (flush or puts) and not leaves:
        problems.append(f"{ep.label}: missing LEAF_CLEAR ({len(flush)} FLUSH_DONE, {len(puts)} REF_PUT)")
    if (flush or leaves) and not puts:
        problems.append(f"{ep.label}: missing REF_PUT ({len(leaves)} LEAF_CLEAR, {len(flush)} FLUSH_DONE)")
    if (leaves or puts) and not flush:
        problems.append(f"{ep.label}: missing FLUSH_DONE ({len(leaves)} LEAF_CLEAR, {len(puts)} REF_PUT)")
    elif flush:
        if any(i > flush[0] for i in leaves):
            problems.append(f"{ep.label}: LEAF_CLEAR after FLUSH_DONE")
        if any(i < flush[0] for i in puts):
            problems.append(f"{ep.label}: REF_PUT before FLUSH_DONE")
    begin, leaf, put = ep.first("REVOKE_BEGIN"), ep.first("LEAF_CLEAR"), ep.first("REF_PUT")
    if begin is not None and leaf is not None and \
            not begin.fields["first_gfn"] <= leaf.fields["last_gfn"] < begin.fields["first_gfn"] + begin.fields["nr"]:
        problems.append(f"{ep.label}: LEAF_CLEAR's last GFN is outside the chunk of {begin.fields['nr']} frames")
    if begin is not None and put is not None and not 1 <= put.fields["count"] <= begin.fields["nr"]:
        problems.append(f"{ep.label}: REF_PUT puts {put.fields['count']} frames, not 1..{begin.fields['nr']}")
    end = ep.first("REVOKE_END")
    if end is not None and end.fields["rc"] != 0:
        problems.append(f"{ep.label}: REVOKE_END result {end.fields['rc']}")
    return problems


def contiguity_problems(eps: dict[tuple[int, int], Epoch], trace: Trace) -> list[str]:
    """Rule 2: a lease opened in the trace has epochs 1..n; one opened before it has min..max."""
    by_lease: dict[int, list[int]] = defaultdict(list)
    for lease, number in eps:
        by_lease[lease].append(number)
    opened = trace.borrowers()
    problems = []
    for lease, numbers in sorted(by_lease.items()):
        low = 1 if lease in opened else min(numbers)
        missing = sorted(set(range(low, max(numbers) + 1)) - set(numbers))
        if missing:
            problems.append(f"w{lease}: epochs {missing[:5]}{'...' if len(missing) > 5 else ''} missing")
    return problems


def chunk_index(eps: dict[tuple[int, int], Epoch]) -> dict[tuple[int, int, int], list[Epoch]]:
    """(epoch, first_gfn, nr) of each epoch's REVOKE_BEGIN -> the epochs: the key a Linux revoke names its chunk by."""
    index: dict[tuple[int, int, int], list[Epoch]] = defaultdict(list)
    for ep in eps.values():
        begin = ep.first("REVOKE_BEGIN")
        if begin is not None:
            index[(ep.epoch, begin.fields["first_gfn"], begin.fields["nr"])].append(ep)
    return index


def named_epochs(rv: TraceEvent, index: dict[tuple[int, int, int], list[Epoch]], doms: dict) -> list[Epoch]:
    """The Xen epochs with a Linux revoke's epoch, first_gfn and nr whose borrower is its window's."""
    dom = doms.get(rv.fields["window"])
    return [ep for ep in index.get((rv.fields["epoch"], rv.fields["first_gfn"], rv.fields["nr"]), [])
            if dom is None or ep.borrower is None or ep.borrower == dom]


def link_problems(eps: dict[tuple[int, int], Epoch], linux: list[TraceEvent],
                  cbs: list[Callback]) -> list[str]:
    """Rule 3: each Xen epoch has exactly one Linux revoke (same epoch, first_gfn and nr, of a window of the
    same borrower) inside a callback that ends with ret=true, or privcmd's install-path upgrade revoke, and
    each Linux revoke has a Xen epoch."""
    index = chunk_index(eps)
    doms = window_doms(linux)
    owner = {id(rv): cb for cb in cbs for rv in cb.revokes}
    upgrades = upgrade_revokes(linux)
    matched: dict[tuple[int, int], int] = defaultdict(int)
    problems = []
    for rv in (e for e in linux if e.name == REVOKE):
        found = named_epochs(rv, index, doms)
        if len(found) != 1:
            problems.append(f"Linux line {rv.line}: revoke of window {rv.fields['window']} epoch {rv.fields['epoch']} "
                            f"matches {len(found)} Xen epochs with its range and borrower (window or incarnation mismatch)")
            continue
        ep = found[0]
        matched[(ep.lease, ep.epoch)] += 1
        cb = owner.get(id(rv))
        if cb is None and rv.line in upgrades:
            continue
        if cb is None or cb.end is None or cb.end.fields["ret"] != 1:
            problems.append(f"Linux line {rv.line}: revoke of {ep.label} is not followed by invalidate_end ret=true "
                            f"on pid {rv.pid}")
    for key, ep in sorted(eps.items()):
        if matched[key] != 1:
            problems.append(f"{ep.label}: {matched[key]} Linux revoke events, expected 1")
    return problems


def reordered_control(data: bytes, trace: Trace) -> bytes | None:
    """A copy of the trace with one epoch's FLUSH_DONE moved after its first REF_PUT (S07 control)."""
    for ep in sorted(epochs(trace).values(), key=lambda e: e.events[0].tsc):
        flush, put = ep.first("FLUSH_DONE"), ep.first("REF_PUT")
        if flush and put and flush.cpu == put.cpu and flush.offset < put.offset:
            moved = data[flush.offset:flush.offset + flush.length]
            body = data[:flush.offset] + data[flush.offset + flush.length:]
            insert_at = put.offset - flush.length + put.length
            return body[:insert_at] + moved + body[insert_at:]
    return None


def opened_lease(trace: Trace, where: str, dom: int, first_gfn: int, nr: int) -> int:
    """D2 (qa round 5): the lease of the one lending window a sub-run's Xen trace opened, which binds the trace to the
    sub-run: exactly one LEND_OPEN, of the borrower XID and range the sub-run's lender opened (its probe's OPEN line),
    and no LEND record of another lease. Unbound otherwise: an empty trace, one started after the window opened, or
    another sub-run's (another window: another lease, and another borrower, range or OPEN)."""
    opens = trace.named("OPEN")
    if len(opens) != 1:
        raise Unbound(f"{where}: {len(opens)} LEND_OPEN records, not the one of the window this sub-run opened")
    o = opens[0].fields
    if (o["borrower"], o["first_gfn"], o["nr"]) != (dom, first_gfn, nr):
        raise Unbound(f"{where}: LEND_OPEN of d{o['borrower']}, {o['nr']} frames at {o['first_gfn']:#x}; the sub-run "
                      f"opened d{dom}, {nr} frames at {first_gfn:#x}")
    other = sorted(trace.leases() - {o["lease"]})
    if other:
        raise Unbound(f"{where}: LEND records of leases {other[:3]} besides the window's w{o['lease']}")
    return o["lease"]


def continued_lease(trace: Trace, where: str, lease: int) -> None:
    """D2 (qa round 5): a later phase's Xen trace of a window an earlier phase opened (S05 `operation`): LEND records,
    every lease the window's, and no LEND_OPEN, since the window stays open from one phase to the next"""
    if not trace.records or trace.named("OPEN") or trace.leases() != {lease}:
        raise Unbound(f"{where}: {len(trace.records)} LEND records, {len(trace.named('OPEN'))} LEND_OPEN, leases "
                      f"{sorted(trace.leases())[:3]}: not a later phase of w{lease}")


def ends_before(first: Trace, then: Trace, where: str) -> None:
    """D2 (qa round 5): two traces of one Xen boot, in the order collect took them. Xen's TSC is one clock domain
    (RAW-FORMAT.md 3.1), so every record of the earlier trace precedes every record of the later one."""
    if not first.records or not then.records or max(r.tsc for r in first.records) >= min(r.tsc for r in then.records):
        raise Unbound(f"{where}: the two traces do not follow one another in Xen time (TSC) as collect took them")
