"""S05: shmem pages move while lent (pageout on Q, move_pages on a NUMA lab), same slot throughout."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .. import ftrace, lending, order, xentrace
from ..common import (BORROWER_ABLATION_EXEMPT, CRASH, bound_borrower_checks, brief, fail_closed, guest_args, linux,
                      probe, probe_only_check, xen)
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
CRASHED = re.compile(CRASH.replace("{dom}", r"(\d+)"))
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
        (order.opened_lease); operation's continues that lease and follows setup's trace in Xen time"""
        op = session(part)[2]
        where = f"{part}/{phase}/xen-trace.bin"
        trace = xen(data, where)
        if phase == "setup":
            order.opened_lease(trace, where, op["dom"], op["first_gfn"], op["nr"])
        else:
            setup = xen_phase(part, "setup")
            order.continued_lease(trace, where, setup.named("OPEN")[0].fields["lease"])
            order.ends_before(setup, trace, f"{part}: setup's and operation's Xen traces")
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
        setup, op = xen_phase(part, "setup"), xen_phase(part, "operation")
        gens = {e.fields["gen"] for ph in PHASES for e in linux_phase(part, ph) if e.name == "privcmd_lend_resolve"}
        opens = setup.named("OPEN")
        closes = setup.named("CLOSE") + op.named("CLOSE")
        foreign = op.leases() - {r.lease for r in opens}
        ok = len(gens) == 1 and len(opens) == 1 and not closes and not foreign
        return ok, f"{part}: resolve generations {sorted(gens)}, {len(opens)} OPEN, {len(closes)} CLOSE, other leases {sorted(foreign)}"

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
        ok = bool(faults) and faults <= revoked and faults <= maps and {"privcmd_lend_revoke", "privcmd_lend_fault"} <= names
        return ok, (f"{part}: {len(revoked)} slot GFNs revoked by epochs that cleared entries and ended rc 0; "
                    f"{len(faults)} faulted again, {len(faults - revoked)} of them never revoked, "
                    f"{len(faults - maps)} never mapped again; Linux {sorted(names)}")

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
        diff = lending.changed_frames(xen_phase(part, "setup"), xen_phase(part, "operation"))
        return bool(diff), f"{part}: {len(diff)} GFNs got a different frame"

    def roundtrip(part: str) -> Outcome:
        """The guest-written generation survives the operation: the lender's last READBACK before and after it
        and the guest's CHECK after it all carry the guest FILL's generation, over every page, with bad=0."""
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
        for name in sorted(p.name[:-9] for p in (data.private / part).glob("guest-check-*.cmd.json")):
            if name not in GUEST:
                raise Unbound(f"{part}/{name}: not a guest record collect writes for {part}")
            if name == post:
                continue   # judged above, with the READBACKs around the operation
            found = parse(checked(name).out, "CHECK")
            results.append((len(found) == 1 and found[0].get("bad") == 0 and found[0].get("pages") == pages,
                            f"{part}/{name}: {[brief(r, ('gen', 'pages', 'bad')) for r in found]}"))
        return all_ok(results)

    def truncate() -> Outcome:
        """D2: the truncate sub-run bound before fail_closed judges it: its borrower and probe, the guest write that
        the crash ended, an `xl dmesg` read in dom0 after it whose last lending crash line is the borrower's, and the
        Xen trace of the window the probe opened"""
        sub = "truncate"
        xid = borrower(sub)[1]
        op = session(sub)[2]
        write = guest(sub, "guest-write", ["write", "0", "4"], crash=True)
        dmesg = data.cmd(f"{sub}/xl-dmesg")
        crashes = [int(d) for d in CRASHED.findall(dmesg.out)]
        if dmesg.argv != ["xl", "dmesg"] or dmesg.where != "dom0" or dmesg.rc != 0 or dmesg.t0 < write.t1 \
                or crashes[-1:] != [xid]:
            raise Unbound(f"{sub}/xl-dmesg: {dmesg.argv} on {dmesg.where} exit {dmesg.rc}, lending crashes of "
                          f"{crashes[-3:]}: not dom0's xl dmesg read after the write, ending with d{xid}'s crash")
        order.opened_lease(xen(data, f"{sub}/xen-trace.bin"), f"{sub}/xen-trace.bin", op["dom"], op["first_gfn"],
                           op["nr"])
        return fail_closed(data, sub, require_readback=False)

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
