"""S09: UAPI errors, read-only mappings, unresolvable faults fail closed (A9), MM races."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .. import ftrace, kunit, lending, order
from ..common import (BORROWER_ABLATION_EXEMPT, INJECT, bound_borrower_checks, brief, fail_closed, guest_args,
                      linux, lower_generation_reads, probe, probe_only_check, trace_coverage, xen)
from ..probelines import first, parse
from ..raw import CaseData, Cmd, Unbound
from ..verdict import Outcome, Report, all_ok

FAIL_SUBDIRS = {"ro-write-fails-closed": ("ro-write", True),
                "loss-fails-closed": ("loss", False),
                "no-slot-fails-closed": ("no-slot", True)}
#: F7 (qa round 6): what collect sets up in a fail-closed sub-run before the guest's write (collectors/isolation.py
#: crash_case): the protection of the one slot it adds, then, after the guest's check, the change that takes the backing
#: away (loss: TRUNCATE of the memfd to 0 pages; no-slot: SLOT op=del of that slot; ro-write: none)
FAIL_SETUPS = {"ro-write": ("ro", None), "loss": ("rw", "TRUNCATE"), "no-slot": ("rw", "SLOT")}
MAX_NONBLOCKING_FRAMES = 256
OWN_TEARDOWN = ("slot-del", "munmap", "exec", "close-lending", "stop")
KUNIT_TESTS = [f"{kunit.SUITE}.lend_test_nonblockable"]   # A27: privcmd's non-blockable KUnit test
#: exit statuses of a guest write that did not crash its borrower, or of an OOM-killed lender that was not killed: it
#: ran to its end, or it did not run at all
NOT_CRASHED = (None, 0, 126, 127)
#: the races lender's exit statuses: it closes, or (the non-blockable models) SIGKILL ends it while it lends
RACES_EXIT = (0, -9)
#: F7 (qa round 6): a lending crash line (CRASH) with its domain, vCPU, GPA, access and the lender's reply
CRASHED = re.compile(r"\bd(\d+)v(\d+) lent gpa (0x[0-9a-f]+) (read|write): lender replied (0x[0-9a-f]+), crashing domain")
UNIT_SHOW = ["systemctl", "show", "-p", "Result", "-p", "ExecMainCode", "-p", "ExecMainStatus"]
#: D3 exemptions: the borrower checks' scan of every record (common.py)
ABLATION_EXEMPT = dict(BORROWER_ABLATION_EXEMPT)


def lender(sub: str, argv: list[str], xid: int) -> bool:
    """collect's lend-probe command for a sub-run (RAW-FORMAT.md S09): as the frontend user through runuser (uapi), in
    its own systemd-run unit named for the borrower's XID, with a memory limit and no swap (oom), else lend-probe"""
    if sub == "uapi":
        return len(argv) == 5 and argv[:2] == ["runuser", "-u"] and argv[3] == "--" and Path(argv[4]).name == "lend-probe"
    if sub == "oom":
        return argv[:5] == ["systemd-run", "--pipe", "--wait", "--quiet", f"--unit=lend-qa-oom-{xid}.service"] \
            and "MemorySwapMax=0" in argv and any(a.startswith("MemoryMax=") for a in argv) \
            and Path(argv[-1]).name == "lend-probe"
    return len(argv) == 1 and Path(argv[0]).name == "lend-probe"


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    @data.memo
    def xid(obs: str) -> tuple[str, int, Cmd]:
        """A qube's XID record (D2): `xl domid <qube>` in dom0, exit 0, printing the XID; the qube, XID and record"""
        c = data.cmd(obs)
        if len(c.argv) != 3 or c.argv[:2] != ["xl", "domid"] or c.where != "dom0" or c.rc != 0 \
                or not c.out.strip().isdigit():
            raise Unbound(f"{obs}: {c.argv} on {c.where} exit {c.rc} printed {c.out.strip()[:20]!r}: no XID")
        return c.argv[2], int(c.out), c

    def named(sub: str) -> str:
        return "window-xid" if sub == "uapi" else f"{sub}/window-xid"

    @data.memo
    def session(sub: str) -> tuple[Cmd, list[dict], dict]:
        """A sub-run's lend-probe session bound to it (D2): collect's command for it (lender) in dom0, started after the
        sub-run's window-xid record, exit 0 (races: or SIGKILL; oom: the status of the OOM kill, none of NOT_CRASHED),
        its fd restricted to the borrower's XID with an OPEN of that XID's window; its record, lines and OPEN"""
        _, x, read = xid(named(sub))
        c = data.cmd(sub if sub == "uapi" else f"{sub}/probe")
        status = c.rc not in NOT_CRASHED if sub == "oom" else c.rc in RACES_EXIT if sub == "races" else c.rc == 0
        if not lender(sub, c.argv, x) or c.where != "dom0" or not status or c.t0 < read.t1:
            raise Unbound(f"{c.obs}: {c.argv[:5]} on {c.where} exit {c.rc}, not collect's lend-probe for {sub} in dom0 "
                          f"with the exit status it must have, started after {read.obs}")
        lines = probe(data, c.obs)
        op = first(lines, _key="OPEN", result="ok")
        if first(lines, _key="RESTRICT", result="ok", dom=x) is None or op is None or op.get("dom") != x:
            raise Unbound(f"{c.obs}: no OPEN of the borrower d{x} on a fd restricted to it ({brief(op)})")
        return c, lines, op

    def lines() -> list[dict]:
        return session("uapi")[1]

    def guest(sub: str, name: str, command: str) -> Cmd:
        """A guest record of the sub-run bound to it (D2): lend-guest <command> with numeric arguments in the sub-run's
        borrower qube, run while its probe session ran (races: started while it ran, since SIGKILL may end the lender
        first), with exit 0, or for a write the status of the crash it caused, none of NOT_CRASHED"""
        qube = xid(named(sub))[0]
        p = session(sub)[0]
        c = data.cmd(name if sub == "uapi" else f"{sub}/{name}")
        args = guest_args(c, qube) or []
        status = c.rc not in NOT_CRASHED if command == "write" else c.rc == 0
        inside = p.t0 <= c.t0 <= p.t1 and (sub == "races" or c.t1 <= p.t1)
        if args[:1] != [command] or len(args) < 3 or not all(a.isdigit() for a in args[1:]) or not status or not inside:
            raise Unbound(f"{c.obs}: {c.argv} on {c.where} exit {c.rc}, not lend-guest {command} in {qube} during "
                          f"{p.obs} with {'the status of a crash' if command == 'write' else 'exit 0'}")
        return c

    @data.memo
    def crashed(sub: str) -> Cmd:
        """A fail-closed sub-run bound before fail_closed judges it (D2): its XID record and probe session, the guest
        write that the crash ended, an `xl dmesg` read in dom0 after the write whose last lending crash line is the
        borrower's, and the Xen trace of the window the probe opened (order.opened_lease); the dmesg record"""
        x = xid(named(sub))[1]
        op = session(sub)[2]
        write = guest(sub, "guest-write", "write")
        dmesg = data.cmd(f"{sub}/xl-dmesg")
        crashes = [int(c[0]) for c in CRASHED.findall(dmesg.out)]
        if dmesg.argv != ["xl", "dmesg"] or dmesg.where != "dom0" or dmesg.rc != 0 or dmesg.t0 < write.t1 \
                or crashes[-1:] != [x]:
            raise Unbound(f"{sub}/xl-dmesg: {dmesg.argv} on {dmesg.where} exit {dmesg.rc}, lending crashes of "
                          f"{crashes[-3:]}: not dom0's xl dmesg read after the write, ending with d{x}'s crash")
        order.opened_lease(xen(data, f"{sub}/xen-trace.bin"), f"{sub}/xen-trace.bin", op["dom"], op["first_gfn"],
                           op["nr"])
        return dmesg

    def setup(sub: str) -> Outcome:
        """F7 (qa round 6): the sub-run tested what its check names (FAIL_SETUPS). Its probe added one slot at the start
        of the borrower's window with the sub-run's protection; the guest's check of the memfd's pages for the PATTERN
        generation (`<sub>/guest-check`, during the probe session, after the slot and the PATTERN) found every page, so the
        mapping worked before the write; after that check and before the write the probe took the backing away as
        FAIL_SETUPS says (TRUNCATE to 0 pages, or SLOT op=del of the slot) and changed nothing else"""
        prot, change = FAIL_SETUPS[sub]
        _, seq, op = session(sub)
        check, write = guest(sub, "guest-check", "check"), guest(sub, "guest-write", "write")
        adds = [r for r in seq if r["_key"] == "SLOT" and r.get("op") == "add"]
        slot = adds[0] if len(adds) == 1 else None
        memfd, pattern = first(seq, _key="MEMFD", result="ok"), first(seq, _key="PATTERN", result="ok")
        added = slot is not None and (slot.get("result"), slot.get("prot"), slot.get("gfn")) == ("ok", prot, op["first_gfn"])
        found = parse(check.out, "CHECK")
        want = None if memfd is None or pattern is None else ["check", "0", str(memfd.get("pages")), str(pattern.get("gen"))]
        clean = (want is not None and guest_args(check, xid(named(sub))[0]) == want and len(found) == 1
                 and (found[0].get("pages"), found[0].get("bad")) == (memfd.get("pages"), 0)
                 and max(pattern["_ns"], slot["_ns"] if slot else 0) <= check.t0)
        taken = [r for r in seq if (r["_key"] == "TRUNCATE" or r["_key"] == "SLOT" and r.get("op") == "del") and r["_ns"] < write.t0]
        moved = ([r["_key"] for r in taken] == ([change] if change else []) and all(
            r.get("result") == "ok" and check.t1 <= r["_ns"]
            and (r.get("pages") == 0 if r["_key"] == "TRUNCATE" else slot is not None and r.get("slot") == slot.get("slot"))
            for r in taken))
        return added and clean and moved, (
            f"{sub}: slot added {brief(slot, ('slot', 'prot', 'result'))} (want one {prot} slot at the window's start) "
            f"{added}; guest check {[brief(r, ('first', 'pages', 'gen', 'bad')) for r in found]} of the PATTERN "
            f"generation before the change {clean}; before the write {[brief(r, ('_key', 'op', 'pages', 'result')) for r in taken]}"
            f" (want {change or 'nothing'} after the check) {moved}")

    def crash_reason(sub: str) -> Outcome:
        """F7 (qa round 6): crashed()'s crash line is the written page's fault's (GOAL.md S09: the borrower crashes with
        a logged reason, no #PF/#GP injected): the vCPU and write access of the written GFN's last write LEND_FAULT, a
        GPA in that GFN, and the lender's reply FAIL (0x2)"""
        qube, x, _ = xid(named(sub))
        op, write = session(sub)[2], guest(sub, "guest-write", "write")
        gfn = op["first_gfn"] + int(guest_args(write, qube)[1])
        line = [c for c in CRASHED.findall(crashed(sub).out) if int(c[0]) == x][-1]
        # R6-R52 (qa round 6): the GFN's write faults in Xen's order of sending, by request number, not TSC
        faults = sorted((r for r in xen(data, f"{sub}/xen-trace.bin").records
                         if r.name == "FAULT" and r.fields["gfn"] == gfn and r.fields["access"] == 1),
                        key=lambda r: r.fields["request"])
        bound = bool(faults) and (int(line[1]), int(line[2], 16) >> 12, line[3], int(line[4], 16)) == (
            faults[-1].fields["vcpu"], gfn, "write", 2)
        return bound, (f"{sub}: d{x}'s crash line names v{line[1]}, a {line[3]}, reply {line[4]}, the written GFN "
                       f"{int(line[2], 16) >> 12 == gfn}; the written GFN's last write fault was on "
                       f"{'v' + str(faults[-1].fields['vcpu']) if faults else 'no vCPU'}")

    def fails_closed(sub: str, readback: bool) -> Outcome:
        crashed(sub)
        results = [setup(sub), crash_reason(sub), fail_closed(data, sub, readback)]
        return all(ok for ok, _ in results), "; ".join(detail for _, detail in results)

    def slot_results(slot: int) -> list[dict]:
        return [r for r in lines() if r["_key"] == "SLOT" and r.get("op") == "add" and r.get("slot") == slot]

    def wrong_target() -> Outcome:
        """An OPEN of another qube's window (that qube's XID, from other-xid, read before the uapi session) on the fd
        restricted to the borrower fails with EPERM"""
        qube, other, read = xid("other-xid")
        c, seq, _ = session("uapi")
        if qube == xid("window-xid")[0] or read.t1 > c.t0:
            raise Unbound(f"other-xid names {qube}: the borrower itself, or read after the uapi session started")
        tries = [r for r in seq if r["_key"] == "OPEN" and r.get("dom") == other]
        return (bool(tries) and tries[0].get("result") == "error" and tries[0].get("errno") == "EPERM",
                f"OPEN of the other domain d{other}: {brief(tries[0] if tries else None)}")

    def errno_of(slot: int, want: str, child: bool = False) -> Outcome:
        tries = [r for r in slot_results(slot) if (r.get("mm") == "child") == child]
        got = tries[0] if tries else None
        ok = got is not None and got.get("result") == "error" and (want == "*" or got.get("errno") == want)
        return ok, f"slot {slot}{' from the child mm' if child else ''}: {brief(got)}"

    def retries() -> Outcome:
        results = []
        for slot in (3, 4):
            seq = slot_results(slot)
            fail_at = next((i for i, r in enumerate(seq) if r.get("result") == "error"), None)
            later = [r for r in seq[fail_at + 1:] if r.get("result") == "ok" and r.get("mm") != "child"] if fail_at is not None else []
            results.append((bool(later), f"slot {slot}: failed ADD then {len(later)} successful retries"))
        return all_ok(results)

    def checks_clean(obs: str) -> Outcome:
        found = parse(guest("uapi", obs, "check").out, "CHECK")
        return bool(found) and all(r.get("bad") == 0 for r in found), f"{obs}: bad pages {[r.get('bad') for r in found]}"

    def ro_read() -> Outcome:
        """F7 (qa round 6): the guest read through a read-only slot. The uapi probe mapped memfd r read-only (MMAP), added
        it as slot 5 read-only (its slot-add command names r) and wrote PATTERN r; `guest-ro-check` checked slot 5's pages
        (its offset in the borrower's window and its nr) for r's generation, and found every one"""
        _, seq, op = session("uapi")
        mapped = first(seq, _key="MMAP", name="r", result="ok")
        slot = first(seq, _key="SLOT", op="add", slot=5, result="ok")
        pattern = first(seq, _key="PATTERN", name="r", result="ok")
        named_r = any(e.stream == "in" and e.text.split()[:3] == ["slot-add", "5", "r"] for e in data.session("uapi")[1])
        c = guest("uapi", "guest-ro-check", "check")
        found = parse(c.out, "CHECK")
        if mapped is None or slot is None or pattern is None or not named_r or (mapped.get("prot"), slot.get("prot")) != ("ro", "ro") \
                or not isinstance(slot.get("gfn"), int):
            return False, (f"no read-only slot 5 of memfd r with a PATTERN: {brief(mapped, ('_key', 'prot', 'result'))}; "
                           f"{brief(slot, ('slot', 'prot', 'result'))}; slot-add names r {named_r}; {brief(pattern, ('gen', 'result'))}")
        want = [str(slot["gfn"] - op["first_gfn"]), str(slot.get("nr")), str(pattern.get("gen"))]
        args = guest_args(c, xid("window-xid")[0]) or []
        ok = args[1:] == want and len(found) == 1 and (found[0].get("first"), found[0].get("pages"), found[0].get("gen"),
                                                       found[0].get("bad")) == (int(want[0]), slot.get("nr"), pattern.get("gen"), 0)
        return ok, (f"guest-ro-check: lend-guest {' '.join(args)}, for slot 5 at page {want[0]} of the window with "
                    f"{want[1]} pages and r's generation {want[2]}: {[brief(r, ('pages', 'gen', 'bad')) for r in found]}")

    def readback(rec: dict | None, pages: int, bad: int, first_bad: int) -> bool:
        return rec is not None and (rec.get("pages"), rec.get("bad"), rec.get("first_bad")) == (pages, bad, first_bad if bad else -1)

    def rw() -> Outcome:
        """L5 (diag5): the guest's writes reach the lender's buffer through the lent pages alone. The guest filled slot 1
        (`guest-rw-fill`, run during the uapi session) with a generation G other than the lender's PATTERN generation P;
        the lender's READBACK of G finds G in exactly slot 1's pages (the buffer's first `nr`), and its READBACK of P finds
        P in every other page; the guest's check of P before the fill (`guest-rw-check`) saw no bad page."""
        seq = lines()
        slot = first(seq, _key="SLOT", op="add", slot=1, result="ok")
        pattern = first(seq, _key="PATTERN", name="m", result="ok")
        filled = first(parse(guest("uapi", "guest-rw-fill", "fill").out, "FILL"), result="ok")
        if slot is None or pattern is None or filled is None or filled.get("gen") == pattern.get("gen"):
            return False, (f"no slot 1, lender PATTERN of m or guest FILL of another generation: {brief(slot)}; "
                           f"{brief(pattern, ('gen', 'pages'))}; {brief(filled, ('gen', 'pages', 'result'))}")
        lent, pages = slot.get("nr"), pattern.get("pages")
        guest_gen = first(seq, _key="READBACK", name="m", gen=filled.get("gen"))
        own_gen = first(seq, _key="READBACK", name="m", gen=pattern.get("gen"))
        return all_ok([checks_clean("guest-rw-check"),
                       (readback(guest_gen, pages, pages - lent, lent),
                        f"READBACK of the guest's generation over {pages} pages, {lent} lent: "
                        f"{brief(guest_gen, ('gen', 'pages', 'bad', 'first_bad'))}"),
                       (readback(own_gen, pages, lent, 0),
                        f"READBACK of the lender's generation: {brief(own_gen, ('gen', 'pages', 'bad', 'first_bad'))}")])

    def no_injection() -> Outcome:
        """No injection log line and no FAULT_DONE INVALID in the fail-closed sub-runs. Each xl dmesg that ran and printed
        is bound by crashed() before its lines are read: it must end with its own borrower's crash line (D2)."""
        # W6 (qa round 4): a failed or empty xl dmesg has no injection line to find
        unread = [sub for sub, _ in FAIL_SUBDIRS.values() if data.cmd(f"{sub}/xl-dmesg").rc != 0
                  or not data.cmd(f"{sub}/xl-dmesg").out.strip()]
        logs = [line for sub, _ in FAIL_SUBDIRS.values() if sub not in unread
                for line in crashed(sub).out.splitlines() if INJECT.search(line)]
        invalid = [sub for sub, _ in FAIL_SUBDIRS.values() for r in xen(data, f"{sub}/xen-trace.bin").records
                   if r.name == "FAULT_DONE" and r.fields["reply"] == 0]
        return not logs and not invalid and not unread, (f"injection log lines {logs[:2]}, FAULT_DONE INVALID in {invalid}, "
                                                         f"xl dmesg failed or empty in {unread}")

    @data.memo
    def race_events() -> list[ftrace.TraceEvent]:
        """races/linux-trace.txt bound to the races sub-run (D2): the window its probe opened (ftrace.opened_window). An
        empty trace names no object; race_problems fails it as a trace without the race."""
        op = session("races")[2]
        evs = linux(data, "races/linux-trace.txt")
        if evs:
            ftrace.opened_window(evs, "races/linux-trace.txt", op["dom"], op["first_gfn"], op["nr"])
        return evs

    @data.memo
    def races() -> list[ftrace.Callback]:
        return ftrace.callbacks(race_events())[0]

    @data.memo
    def resident_at_start() -> dict[int, set[int]]:
        return ftrace.resident_at_start(race_events())

    @data.memo
    def race_problems() -> tuple[str, ...]:
        """Decision 3: races/ fails on any callback problem, and on a trace without the race: no callback that
        revoked frames, or no fault served."""
        problems = list(ftrace.callbacks(race_events())[1])
        revoking = [cb for cb in races() if cb.end is not None and cb.end.fields["ret"] == 1
                    and any(r.fields["rc"] == 0 for r in cb.revokes)]
        served = [e for e in race_events() if e.name == ftrace.RESOLVE and e.fields["rc"] == 0]
        if not revoking or not served:
            problems.append(f"races/linux-trace.txt: {len(revoking)} callbacks revoked frames and {len(served)} faults "
                            "were served, so no race was traced")
        return tuple(problems)

    def span(cb: ftrace.Callback) -> range:
        return range(cb.start.fields["first_gfn"], cb.start.fields["first_gfn"] + cb.start.fields["nr"])

    @data.memo
    def kunit_evidence() -> Outcome:
        """Decision 3 and A27: no live non-blockable invalidation can reach a slot, so privcmd's KUnit test on the final
        series (upstream round 4 and the R4.3 kernel's merged run) is the evidence, cited by name, commit and sha256."""
        return kunit.cited(data, expect, KUNIT_TESTS)

    def nonblockable() -> Outcome:
        nb = [cb for cb in races() if cb.start.fields["blockable"] == 0]
        bad = [*race_problems()]
        for cb in nb:
            ret = None if cb.end is None else cb.end.fields["ret"]
            frames = sum(r.fields["nr"] for r in cb.revokes)
            lent = resident_at_start()[cb.start.line] & set(span(cb))
            revoked = {g for r in cb.revokes if r.fields["rc"] == 0
                       for g in range(r.fields["first_gfn"], r.fields["first_gfn"] + r.fields["nr"])}
            clean = (ret == 0 and not cb.revokes) or (ret == 1 and not cb.revokes and not lent) or (
                ret == 1 and cb.revokes and frames <= MAX_NONBLOCKING_FRAMES and all(r.fields["rc"] == 0 for r in cb.revokes)
                and lent <= revoked)
            if not clean:
                bad.append(f"line {cb.start.line}: ret={ret} after {len(cb.revokes)} revokes of {frames} frames, "
                           f"{len(lent)} frames lent at its start, {len(lent - revoked)} of them not revoked")
        ok, evidence = kunit_evidence()
        return ok and not bad, f"{evidence}; {len(nb)} live non-blockable callbacks; problems: {bad[:3]}"

    def stale_reads() -> list[str]:
        out = guest("races", "guest", "run").out
        run = first(parse(out, "RUN"), _key="RUN")
        backwards = lower_generation_reads(parse(out, "OBS"))
        return [] if run is not None and run.get("stale") == 0 and not backwards else \
            [f"races guest RUN stale={None if run is None else run.get('stale')}, {backwards} decreasing observations"]

    def retry() -> Outcome:
        """A refused non-blockable callback is redone by a blockable one of the same window and slot generation over
        an overlapping range, which revokes every frame of the refused range lent at its start (one that a
        concurrent fault mapped in between included); the races guest never reads a stale frame."""
        cbs, problems = races(), stale_reads()
        problems += race_problems()
        refused = [i for i, cb in enumerate(cbs) if cb.start.fields["blockable"] == 0 and cb.end and cb.end.fields["ret"] == 0]
        for i in refused:
            cb = cbs[i]
            later = [c for c in cbs[i + 1:] if c.start.fields["blockable"] == 1 and c.end is not None
                     and c.end.fields["ret"] == 1 and c.start.fields["window"] == cb.start.fields["window"]
                     and c.start.fields["gen"] == cb.start.fields["gen"] and set(span(c)) & set(span(cb))
                     and all(r.fields["rc"] == 0 for r in c.revokes)]
            if not later:
                problems.append(f"line {cb.start.line}: no blockable retry of the same window, gen and range")
                continue
            revoked = {g for r in later[0].revokes for g in range(r.fields["first_gfn"], r.fields["first_gfn"] + r.fields["nr"])}
            left = resident_at_start()[later[0].start.line] & set(span(cb)) - revoked
            if left:
                problems.append(f"line {cb.start.line}: its retry (line {later[0].start.line}) leaves {len(left)} lent frames")
        ok, evidence = kunit_evidence()
        return ok and not problems, f"{evidence}; {len(refused)} refused live callbacks; problems: {problems[:3]}"

    def oom_kill() -> Outcome:
        """A27: the lender, OOM-killed in its own memory-limited unit while it held a lent slot, tore the slot down
        through the blockable path (an exit_mmap RELEASE callback of its task that revoked and returned true, and no
        blockable=0 callback), and Xen's trace keeps no leaf of the window."""
        p, seq, op = session("oom")
        shown = data.cmd("oom/unit")
        if shown.argv != UNIT_SHOW + [p.argv[4].split("=", 1)[1]] or shown.where != "dom0" or shown.rc != 0 \
                or shown.t0 < p.t1:
            raise Unbound(f"oom/unit: {shown.argv} on {shown.where} exit {shown.rc}, not systemctl show of the lender's unit "
                          "in dom0 with exit 0 after the lender ended")
        unit = dict(line.split("=", 1) for line in shown.out.splitlines() if "=" in line)
        killed = (unit.get("Result"), unit.get("ExecMainCode"), unit.get("ExecMainStatus")) == ("oom-kill", "2", "9")
        _, sent = data.session("oom/probe")
        held = first(seq, _key="SLOT", op="add", result="ok") is not None
        own = [e.text for e in sent if e.stream == "in" and e.text.split()[:1] and e.text.split()[0] in OWN_TEARDOWN]
        evs = linux(data, "oom/linux-trace.txt")
        ftrace.opened_window(evs, "oom/linux-trace.txt", op["dom"], op["first_gfn"], op["nr"])
        trace = xen(data, "oom/xen-trace.bin")
        order.opened_lease(trace, "oom/xen-trace.bin", op["dom"], op["first_gfn"], op["nr"])
        cbs, problems = ftrace.callbacks(evs)
        lender = set(ftrace.window_lenders(evs).values())
        nonblocking = [cb.start.line for cb in cbs if cb.start.fields["blockable"] == 0]
        released = [cb for cb in cbs if cb.start.fields["event"] == ftrace.MMU_NOTIFY_RELEASE and cb.start.pid in lender
                    and cb.end is not None and cb.end.fields["ret"] == 1 and cb.revokes
                    and all(r.fields["rc"] == 0 for r in cb.revokes)]
        leaves_ok, leaves = lending.refs_balanced(trace)
        ok = killed and held and not own and not nonblocking and bool(released) and not problems and leaves_ok
        return ok, (f"unit Result={unit.get('Result')} code={unit.get('ExecMainCode')} status={unit.get('ExecMainStatus')}; "
                    f"slot held {held}; own teardown commands {own}; blockable=0 callbacks {nonblocking[:3]}; "
                    f"{len(released)} RELEASE callbacks of the lender revoked and returned true; callback problems "
                    f"{problems[:2]}; {leaves}")

    rep.check("trace-covers-operation", lambda: trace_coverage(data))   # R6-R53 (qa round 6)
    bound_borrower_checks(rep, data)
    probe_only_check(rep, data, ["uapi", *(f"{sub}/probe" for sub in (*(s for s, _ in FAIL_SUBDIRS.values()), "races", "oom"))])
    rep.check("wrong-target-eperm", wrong_target)
    rep.check("overlap-eexist", lambda: errno_of(2, "EEXIST"))
    rep.check("misaligned-einval", lambda: errno_of(3, "EINVAL"))
    rep.check("wrong-mm-rejected", lambda: errno_of(4, "*", child=True))
    rep.check("no-partial-mapping", retries)
    rep.check("authorized-rw", rw)
    rep.check("ro-read", ro_read)
    for check_id, (sub, readback) in FAIL_SUBDIRS.items():
        rep.check(check_id, lambda s=sub, r=readback: fails_closed(s, r))
    rep.check("no-injection", no_injection)
    rep.check("nonblockable-no-false-success", nonblockable)
    rep.check("blockable-retry-succeeds", retry)
    rep.check("oom-kill-blockable-teardown", oom_kill)
    rep.publish("uapi.json", json.dumps({c["id"]: {"ok": c["ok"], "detail": c["detail"]} for c in rep.checks}, indent=1) + "\n")
