"""S05: shmem pages move while lent (pageout on Q, move_pages on a NUMA lab), same slot throughout."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .. import ftrace, lending, order, xentrace
from ..common import (BORROWER_ABLATION_EXEMPT, CRASH, bound_borrower_checks, brief, fail_closed, follows, guest_args,
                      linux, probe, probe_only_check, trace_coverage, xen)
from ..probelines import first, parse
from ..raw import CaseData, Cmd, Unbound, Unparseable
from ..verdict import NotApplicable, Outcome, Report, all_ok

PARTS = ("pageout", "move-pages")
PHASES = ("setup", "operation")
OPERATION = {"pageout": ("PAGEOUT", "guest-check-2"), "move-pages": ("MOVED", "guest-check-3")}
#: the guest records collect writes for a part (RAW-FORMAT.md S05, collectors/memory.py s05): lend-guest's subcommand
#: and the generation it checks or writes, over pages 0..<pages>
GUEST = {"guest-check-1": ("check", 1), "guest-fill-2": ("fill", 2), "guest-check-2": ("check", 2),
         "guest-check-3": ("check", 2)}
#: exit statuses of a guest write that did not crash its borrower: it ran to its end, or it did not run at all
NOT_CRASHED = (None, 0, 126, 127)
NODES_ONLINE = ["cat", "/sys/devices/system/node/online"]
#: R6-R9 (qa round 6): a lending crash line (CRASH, RAW-FORMAT.md 2.4) with its domain, vCPU, GPA, access and the
#: lender's reply
CRASHED = re.compile(r"\bd(\d+)v(\d+) lent gpa (0x[0-9a-f]+) (read|write): lender replied (0x[0-9a-f]+), crashing domain")
_CLOCK = ("each phase's linux-trace-clock.txt is tracefs' trace_clock, a host-wide setting that collect writes before "
          "every phase: another phase's copy holds the same bytes, so no check can tell them apart")
#: D3 exemptions: the borrower checks' scan of every record (common.py), and the trace clock files, which name no object
ABLATION_EXEMPT = {**BORROWER_ABLATION_EXEMPT,
                   **{(check, "*/linux-trace-clock.txt", "other"): _CLOCK
                      for check in ("trace-nonempty", "same-slot-generation", "refault")}}


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    def number(key: str, low: int) -> int:
        """D1: an expect.json integer, `slot` (>= 0) or `pages` (>= 1)"""
        value = expect[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < low:
            raise Unparseable(f"expect.json {key} {value!r} is not an integer >= {low}")
        return value

    @data.memo
    def borrower(sub: str) -> tuple[str, int, Cmd]:
        """The sub-run's borrower (D2): the qube its `window-xid` record names (`xl domid <qube>` in dom0, exit 0) and
        the XID that printed"""
        c = data.cmd(f"{sub}/window-xid")
        if len(c.argv) != 3 or c.argv[:2] != ["xl", "domid"] or c.where != "dom0" or c.rc != 0 \
                or not c.out.strip().isdigit():
            raise Unbound(f"{sub}/window-xid: {c.argv} on {c.where} exit {c.rc} printed {c.out.strip()[:20]!r}: no "
                          "borrower XID")
        return c.argv[2], int(c.out), c

    @data.memo
    def session(sub: str) -> tuple[Cmd, list[dict], dict]:
        """The sub-run's lend-probe session (D2): lend-probe in dom0, exit 0, started after the window-xid record, with
        its fd restricted to the borrower's XID and an OPEN of that XID's window; its record, its lines and that OPEN"""
        _, xid, named = borrower(sub)
        c = data.cmd(f"{sub}/probe")
        if len(c.argv) != 1 or Path(c.argv[0]).name != "lend-probe" or c.where != "dom0" or c.rc != 0 \
                or c.t0 < named.t1:
            raise Unbound(f"{sub}/probe: {c.argv} on {c.where} exit {c.rc}, not lend-probe in dom0 with exit 0 started "
                          f"after {sub}/window-xid")
        lines = probe(data, f"{sub}/probe")
        op = first(lines, _key="OPEN", result="ok")
        if first(lines, _key="RESTRICT", result="ok", dom=xid) is None or op is None or op.get("dom") != xid:
            raise Unbound(f"{sub}/probe: no OPEN of the borrower d{xid} on a fd restricted to it ({brief(op)})")
        return c, lines, op

    def guest(sub: str, name: str, want: list[str], crash: bool = False) -> Cmd:
        """A guest record of the sub-run bound to it (D2): lend-guest with exactly these arguments in the borrower's
        qube, run while the sub-run's probe session ran, with exit 0, or (crash) with the status of a write that
        crashed its borrower, none of NOT_CRASHED"""
        qube = borrower(sub)[0]
        p = session(sub)[0]
        c = data.cmd(f"{sub}/{name}")
        status = c.rc not in NOT_CRASHED if crash else c.rc == 0
        if guest_args(c, qube) != want or not status or not p.t0 <= c.t0 <= c.t1 <= p.t1:
            raise Unbound(f"{sub}/{name}: {c.argv} on {c.where} exit {c.rc}, not lend-guest {' '.join(want)} in {qube} "
                          f"during {sub}/probe with {'the status of a crash' if crash else 'exit 0'}")
        return c

    def trace_clock(part: str, phase: str) -> None:
        clock = ftrace.selected_clock(data.text(f"{part}/{phase}/linux-trace-clock.txt"))
        if clock not in ftrace.CROSS_CPU_CLOCKS:
            raise Unbound(f"{part}/{phase}/linux-trace-clock.txt selects {clock}: no clock that orders events across "
                          "CPUs, so the phases cannot be ordered")

    @data.memo
    def xen_phase(part: str, phase: str) -> xentrace.Trace:
        """A phase's Xen trace bound to the part (D2): setup's opened the window of the part's probe
        (order.opened_lease); operation's continues that lease and follows setup's trace (follows)"""
        op = session(part)[2]
        where = f"{part}/{phase}/xen-trace.bin"
        trace = xen(data, where)
        if phase == "setup":
            order.opened_lease(trace, where, op["dom"], op["first_gfn"], op["nr"])
        else:
            setup = xen_phase(part, "setup")
            order.continued_lease(trace, where, setup.named("OPEN")[0].fields["lease"])
            follows(setup, trace, f"{part}: setup's and operation's Xen traces")
        return trace

    @data.memo
    def linux_phase(part: str, phase: str) -> list[ftrace.TraceEvent]:
        """A phase's tracefs snapshot bound to the part (D2): setup's opened the window of the part's probe
        (ftrace.opened_window); operation's is of that window and holds the operation, invalidation callbacks that
        start after setup's last event, in trace clocks that order events across CPUs. collect clears the buffer as
        each phase starts; a snapshot that still holds the setup's events passes as well."""
        op = session(part)[2]
        where = f"{part}/{phase}/linux-trace.txt"
        evs = linux(data, where)
        if phase == "setup":
            ftrace.opened_window(evs, where, op["dom"], op["first_gfn"], op["nr"])
            return evs
        setup = linux_phase(part, "setup")
        window = ftrace.opened_window(setup, f"{part}/setup/linux-trace.txt", op["dom"], op["first_gfn"], op["nr"])
        ftrace.continued_window(evs, where, window)
        for ph in PHASES:
            trace_clock(part, ph)
        last = max(e.ns for e in setup)
        if not any(e.name == ftrace.START and e.ns > last for e in evs):
            raise Unbound(f"{where}: no invalidation callback starts after {part}/setup's last event: not the trace of "
                          "the operation")
        return evs

    @data.memo
    def online() -> set[int]:
        """The NUMA nodes online for the move-pages part (`nodes-online`: collect's command in dom0, exit 0, read between
        the part's window-xid record and its probe); every Linux host has a node online, so an empty list is no record"""
        named = borrower("move-pages")[2]
        p = session("move-pages")[0]
        nodes = data.cmd("move-pages/nodes-online")
        if nodes.argv != NODES_ONLINE or nodes.where != "dom0" or nodes.rc != 0 \
                or not named.t1 <= nodes.t0 <= nodes.t1 <= p.t0 or not lending.node_set(nodes.out):
            raise Unbound(f"move-pages/nodes-online: {nodes.argv} on {nodes.where} exit {nodes.rc}, not "
                          f"{' '.join(NODES_ONLINE)} in dom0 with exit 0 between move-pages/window-xid and its probe, "
                          "listing the nodes online")
        return lending.node_set(nodes.out)

    @data.memo
    def one_node() -> bool:
        """L6 (diag5): the move-pages part ran on a one-node host, from its bound records alone: nodes-online lists one
        node, and the move the part's probe asked for failed with ENODEV. Moving pages between nodes cannot apply there."""
        moved = first(session("move-pages")[1], _key="MOVED")
        return len(online()) == 1 and moved is not None and (moved.get("result"), moved.get("errno")) == ("error", "ENODEV")

    def judged_parts() -> tuple[str, ...]:
        """The parts whose operation phase the trace checks judge: on a one-node host the move-pages part's move did not
        apply (one_node), so that phase has nothing of it to show"""
        return tuple(p for p in PARTS if p != "move-pages" or not one_node())

    def nonempty() -> Outcome:
        return all_ok([(bool(xen_phase(p, ph).records) and bool(linux_phase(p, ph)),
                        f"{p}/{ph}: LEND and privcmd_lend events present") for p in PARTS for ph in PHASES
                       if p in judged_parts() or ph == "setup"])

    def same_generation(part: str) -> Outcome:
        """One slot generation throughout: R6-B1 (qa round 6), that of the slot's own GFNs (expect.json slot), which
        privcmd resolved with rc 0 in both phases"""
        setup, op = xen_phase(part, "setup"), xen_phase(part, "operation")
        rng = lending.slot_range(session(part)[1], number("slot", 0))
        last = max(e.ns for e in linux_phase(part, "setup"))     # an operation snapshot may still hold setup's events
        resolved = {ph: {e.fields["gen"] for e in linux_phase(part, ph) if e.name == "privcmd_lend_resolve"
                         and e.fields["rc"] == 0 and lending.in_range(e.fields["gfn"], rng)
                         and (ph == "setup" or e.ns > last)} for ph in PHASES}
        gens = set().union(*resolved.values())
        opens = setup.named("OPEN")
        closes = setup.named("CLOSE") + op.named("CLOSE")
        foreign = op.leases() - {r.lease for r in opens}
        ok = len(gens) == 1 and all(resolved.values()) and len(opens) == 1 and not closes and not foreign
        return ok, (f"{part}: the slot's rc 0 resolve generations {sorted(gens)}, in the operation "
                    f"{sorted(resolved['operation'])}; {len(opens)} OPEN, {len(closes)} CLOSE, other leases {sorted(foreign)}")

    def residency() -> Outcome:
        seq = [r for r in session("pageout")[1] if r["_key"] in ("RESIDENCY", "PAGEOUT")]
        at = next((i for i, r in enumerate(seq) if r["_key"] == "PAGEOUT"), None)
        before = [r["resident"] for r in seq[:at] if r["_key"] == "RESIDENCY"] if at is not None else []
        after = [r["resident"] for r in seq[at + 1:] if r["_key"] == "RESIDENCY"] if at is not None else []
        ok = bool(before) and len(after) >= 2 and after[0] < before[-1] and after[1] > after[0]
        return ok, f"resident pages before pageout {before[-1:]}, after {after[:1]}, after the guest re-read {after[1:2]}"

    def refault(part: str) -> Outcome:
        """The operation revoked the slot's GFNs and the guest faulted them in again: every GFN of the slot that faults
        in the operation lies in the range of a revoke epoch that cleared entries (REF_PUT) and ended rc 0, and is
        mapped again; privcmd traced the revoke and the fault (sweep, qa round 4: any REVOKE_END rc 0, on any range,
        passed before)."""
        rng = lending.slot_range(session(part)[1], number("slot", 0))
        trace = xen_phase(part, "operation")
        lin = linux_phase(part, "operation")
        revoked: set[int] = set()
        for ep in order.epochs(trace).values():
            begin, end = ep.first("REVOKE_BEGIN"), ep.first("REVOKE_END")
            if begin and end and end.fields["rc"] == 0 and ep.first("REF_PUT"):
                revoked |= {g for g in range(begin.fields["first_gfn"], begin.fields["first_gfn"] + begin.fields["nr"])
                            if lending.in_range(g, rng)}
        faults = {r.fields["gfn"] for r in trace.named("FAULT") if lending.in_range(r.fields["gfn"], rng)}
        maps = {r.fields["gfn"] for r in trace.named("MAP") if lending.in_range(r.fields["gfn"], rng)}
        names = {e.name for e in lin}
        # R6-B1 (qa round 6): the re-faults come after the operation's revoke, and privcmd resolved each with rc 0 after
        # its revoke. R6-R52 (qa round 6): by Xen's window lock, not TSC: Xen mapped each GFN again after the revoke
        # epoch that cleared it (LEND_MAP's epoch_lo, lending.after_chunk), and it maps a GFN only for a fault
        cleared: dict[int, int] = {}
        for ep in order.epochs(trace).values():
            begin, end = ep.first("REVOKE_BEGIN"), ep.first("REVOKE_END")
            if begin and end and end.fields["rc"] == 0 and ep.first("REF_PUT"):
                for g in range(begin.fields["first_gfn"], begin.fields["first_gfn"] + begin.fields["nr"]):
                    cleared[g] = max(cleared.get(g, 0), ep.epoch)
        mapped = {m.fields["gfn"] for m in trace.named("MAP")
                  if m.fields["gfn"] in faults & set(cleared) and lending.after_chunk(m, cleared[m.fields["gfn"]])}
        lin_revoked: dict[int, int] = {}
        for e in lin:
            if e.name == ftrace.REVOKE and e.fields["rc"] == 0:
                for g in range(e.fields["first_gfn"], e.fields["first_gfn"] + e.fields["nr"]):
                    lin_revoked[g] = e.ns
        resolved = {e.fields["gfn"] for e in lin if e.name == ftrace.RESOLVE and e.fields["rc"] == 0
                    and e.ns > lin_revoked.get(e.fields["gfn"], float("inf"))}
        after = mapped == faults and faults <= resolved
        ok = bool(faults) and after and {"privcmd_lend_revoke", "privcmd_lend_fault"} <= names
        return ok, (f"{part}: {len(revoked)} slot GFNs revoked by epochs that cleared entries and ended rc 0; "
                    f"{len(faults)} faulted again, {len(faults - revoked)} of them never revoked, "
                    f"{len(faults - maps)} never mapped again; {len(mapped)} mapped again after their revoke epoch, "
                    f"{len(faults & resolved)} resolved with rc 0 after their revoke; Linux {sorted(names)}")

    def numa() -> Outcome:
        """The NUMA lab has two nodes online and move-pages moved a page to another node. On a one-node host (L6,
        one_node) the check is not applicable, and says so."""
        if one_node():
            raise NotApplicable("not applicable on a one-node host")
        seq = session("move-pages")[1]
        nodes = online()
        first_move = next((i for i, r in enumerate(seq) if r["_key"] == "MOVE"), len(seq))
        before = {r["page"]: r["node"] for r in seq[:first_move] if r["_key"] == "NODE"}
        moved = [r["page"] for r in seq if r["_key"] == "MOVE" and isinstance(r.get("status"), int)
                 and r["status"] >= 0 and before.get(r["page"]) not in (None, r["status"])]
        return len(nodes) >= 2 and bool(moved), f"online nodes {sorted(nodes)}, {len(moved)} pages moved to another node"

    def changed(part: str) -> Outcome:
        """A GFN of the slot (expect.json slot; R6-B1, qa round 6) got a different frame"""
        rng = lending.slot_range(session(part)[1], number("slot", 0))
        diff = [g for g in lending.changed_frames(xen_phase(part, "setup"), xen_phase(part, "operation"))
                if lending.in_range(g, rng)]
        return bool(diff), f"{part}: {len(diff)} GFNs of the slot got a different frame"

    @data.memo
    def ordered(part: str) -> None:
        """R6-B1 (qa round 6): the part's probe lines and guest records in collect's order, on its clock: the slot added,
        the lender's PATTERN, guest-check-1, guest-fill-2 and the lender's READBACK, then the operation (PAGEOUT or
        MOVED), the guest's check after it (in pageout between the RESIDENCY lines that follow the page-out) and the
        lender's last READBACK; no SLOT op=del before that check ended. Unbound otherwise."""
        pages, (marker, post) = number("pages", 1), OPERATION[part]
        seq = session(part)[1]
        slot, pattern, mark = (first(seq, _key="SLOT", op="add", result="ok"), first(seq, _key="PATTERN", result="ok"),
                               first(seq, _key=marker))
        if slot is None or pattern is None or mark is None:
            raise Unbound(f"{part}/probe: no SLOT op=add, PATTERN or {marker} line to order the guest's records by")
        c1, fill, check = (guest(part, name, [GUEST[name][0], "0", str(pages), str(GUEST[name][1])])
                           for name in ("guest-check-1", "guest-fill-2", post))
        reads = [r["_ns"] for r in seq if r["_key"] == "READBACK"]
        before, after = [t for t in reads if t < mark["_ns"]][-1:], [t for t in reads if t > mark["_ns"]][-1:]
        around = [r["_ns"] for r in seq if r["_key"] == "RESIDENCY" and r["_ns"] > mark["_ns"]][:2] if part == "pageout" else []
        times = [slot["_ns"], pattern["_ns"], c1.t0, c1.t1, fill.t0, fill.t1, *before, mark["_ns"], *around[:1], check.t0,
                 check.t1, *around[1:], *after]
        killed = [r for r in seq if r["_key"] == "SLOT" and r.get("op") == "del" and r["_ns"] < check.t1]
        if not before or not after or len(around) != (2 if part == "pageout" else 0) or times != sorted(times) or killed:
            raise Unbound(f"{part}: the slot, PATTERN, guest-check-1, guest-fill-2, READBACK, {marker}, {post} and the "
                          "last READBACK are not in collect's order (or the slot was deleted before the check)")

    def roundtrip(part: str) -> Outcome:
        """The guest-written generation survives the operation: the lender's last READBACK before and after it
        and the guest's CHECK after it all carry the guest FILL's generation, over every page, with bad=0. R6-B1, R6-B2
        (qa round 6): in collect's order (ordered), and guest-check-1 read the lender's PATTERN generation."""
        ordered(part)
        pages, (marker, post) = number("pages", 1), OPERATION[part]
        checked = lambda name: guest(part, name, [GUEST[name][0], "0", str(pages), str(GUEST[name][1])])
        seq = session(part)[1]
        fill = first(parse(checked("guest-fill-2").out, "FILL"), result="ok")
        pattern = first(seq, _key="PATTERN", result="ok")
        if fill is None or pattern is None or fill.get("gen") == pattern.get("gen"):
            return False, f"{part}: no guest FILL of a generation other than the lender's PATTERN ({brief(fill, ('gen', 'result'))})"
        at = next((i for i, r in enumerate(seq) if r["_key"] == marker), len(seq))
        records = {"READBACK before the operation": [r for r in seq[:at] if r["_key"] == "READBACK"][-1:],
                   "READBACK after it": [r for r in seq[at:] if r["_key"] == "READBACK"][-1:],
                   f"{post} CHECK": parse(checked(post).out, "CHECK")}
        results = [(len(recs) == 1 and all(r.get("gen") == fill["gen"] and r.get("pages") == pages and r.get("bad") == 0
                                           for r in recs), f"{part} {what}: {[brief(r, ('gen', 'pages', 'bad')) for r in recs]}")
                   for what, recs in records.items()]
        found = parse(checked("guest-check-1").out, "CHECK")
        results.append((len(found) == 1 and found[0].get("gen") == pattern.get("gen") and found[0].get("bad") == 0
                        and found[0].get("pages") == pages,
                        f"{part}/guest-check-1: {[brief(r, ('gen', 'pages', 'bad')) for r in found]}, the PATTERN's "
                        f"generation {pattern.get('gen')}"))
        return all_ok(results)

    def truncate() -> Outcome:
        """D2: the truncate sub-run bound before fail_closed judges it: its borrower and probe, the guest write that
        the crash ended, an `xl dmesg` read in dom0 after it whose last lending crash line is the borrower's, and the
        Xen trace of the window the probe opened. R6-R9 (qa round 6, R6-B7's binding, as S09's setup and crash_reason):
        the probe added one rw slot at the window's start and wrote the PATTERN; the guest's check of the memfd's pages
        for that generation (`truncate/guest-check`, during the session, after the slot and the PATTERN) found every
        page, so the mapping worked before the write; after that check and before the write the probe truncated the
        memfd to 0 pages and took nothing else away; and the borrower's last crash line is the written GFN's last write
        fault's: its vCPU, a GPA in that GFN, a write, and the lender's reply FAIL (0x2)"""
        sub = "truncate"
        qube, xid, _ = borrower(sub)
        _, seq, op = session(sub)
        write = guest(sub, "guest-write", ["write", "0", "4"], crash=True)
        dmesg = data.cmd(f"{sub}/xl-dmesg")
        crashes = [int(c[0]) for c in CRASHED.findall(dmesg.out)]
        if dmesg.argv != ["xl", "dmesg"] or dmesg.where != "dom0" or dmesg.rc != 0 or dmesg.t0 < write.t1 \
                or crashes[-1:] != [xid]:
            raise Unbound(f"{sub}/xl-dmesg: {dmesg.argv} on {dmesg.where} exit {dmesg.rc}, lending crashes of "
                          f"{crashes[-3:]}: not dom0's xl dmesg read after the write, ending with d{xid}'s crash")
        order.opened_lease(xen(data, f"{sub}/xen-trace.bin"), f"{sub}/xen-trace.bin", op["dom"], op["first_gfn"],
                           op["nr"])
        memfd, pattern = first(seq, _key="MEMFD", result="ok"), first(seq, _key="PATTERN", result="ok")
        if memfd is None or pattern is None:
            raise Unbound(f"{sub}/probe: no successful MEMFD and PATTERN ({brief(memfd)}, {brief(pattern)})")
        check = guest(sub, "guest-check", ["check", "0", str(memfd.get("pages")), str(pattern.get("gen"))])
        found = parse(check.out, "CHECK")
        adds = [r for r in seq if r["_key"] == "SLOT" and r.get("op") == "add"]
        added = len(adds) == 1 and (adds[0].get("result"), adds[0].get("prot"), adds[0].get("gfn")) == ("ok", "rw", op["first_gfn"])
        checked = [(r.get("gen"), r.get("pages"), r.get("bad")) for r in found] == [(pattern.get("gen"), memfd.get("pages"), 0)]
        clean = added and checked and max(adds[0]["_ns"], pattern["_ns"]) <= check.t0
        taken = [r for r in seq if (r["_key"] == "TRUNCATE" or r["_key"] == "SLOT" and r.get("op") == "del")
                 and r["_ns"] < write.t0]
        took = [(r["_key"], r.get("pages"), r.get("result")) for r in taken]
        truncated = took == [("TRUNCATE", 0, "ok")] and check.t1 <= taken[0]["_ns"]
        gfn = op["first_gfn"] + int(guest_args(write, qube)[1])
        # R6-R52 (qa round 6): the GFN's write faults in Xen's order of sending, by request number, not TSC
        faults = sorted((r for r in xen(data, f"{sub}/xen-trace.bin").records
                         if r.name == "FAULT" and r.fields["gfn"] == gfn and r.fields["access"] == 1),
                        key=lambda r: r.fields["request"])
        line = CRASHED.findall(dmesg.out)[-1]
        named = (int(line[1]), int(line[2], 16) >> 12, line[3], int(line[4], 16))
        bound = bool(faults) and named == (faults[-1].fields["vcpu"], gfn, "write", 2)
        results = [(added and clean, f"{sub}: slot adds {[brief(r, ('slot', 'prot', 'result')) for r in adds]} "
                                     f"(want one rw slot at the window's start); guest-check "
                                     f"{[brief(r, ('pages', 'gen', 'bad')) for r in found]} of the PATTERN generation "
                                     f"{pattern.get('gen')}, after the slot and the PATTERN: {clean}"),
                   (truncated, f"{sub}: before the write {took} (want TRUNCATE to 0 pages, result=ok, after the check)"),
                   (bound, f"{sub}: d{xid}'s crash line names v{named[0]}, a {named[2]}, reply {named[3]:#x}, the written "
                           f"GFN {named[1] == gfn}; the written GFN's last write fault was on "
                           f"{'v' + str(faults[-1].fields['vcpu']) if faults else 'no vCPU'}"),
                   fail_closed(data, sub, require_readback=False)]
        return all(ok for ok, _ in results), "; ".join(detail for _, detail in results)

    rep.check("trace-covers-operation", lambda: trace_coverage(data))   # R6-R53 (qa round 6)
    bound_borrower_checks(rep, data)
    probe_only_check(rep, data, [f"{p}/probe" for p in (*PARTS, "truncate")])
    rep.check("trace-nonempty", nonempty)
    rep.check("same-slot-generation", lambda: all_ok([same_generation(p) for p in judged_parts()]))
    rep.check("pageout-residency-loss", residency)
    rep.check("refault", lambda: all_ok([refault(p) for p in judged_parts()]))
    rep.check("move-distinct-nodes", numa)
    rep.check("changed-frame", lambda: all_ok([changed(p) for p in judged_parts()]))
    rep.check("bytes-roundtrip", lambda: all_ok([roundtrip(p) for p in PARTS]))
    rep.check("truncate-fails-closed", truncate)
    rep.publish("migration.json", json.dumps({c["id"]: {"ok": c["ok"], "detail": c["detail"]} for c in rep.checks}, indent=1) + "\n")
    with data.unjudged("residency.tsv, a published summary that no check reads"):
        if data.exists("pageout/probe.session.tsv"):
            rows = [f"{r.get('_ns')}\t{r.get('resident')}\t{r.get('pages')}" for r in probe(data, "pageout/probe")
                    if r["_key"] == "RESIDENCY"]
            rep.publish("residency.tsv", "mono_ns\tresident\tpages\n" + "\n".join(rows) + "\n")
