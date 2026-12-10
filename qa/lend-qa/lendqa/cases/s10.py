"""S10: teardown races leave nothing behind, and a reused XID gets a clean new incarnation."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .. import ftrace, kunit, lending, xentrace
from ..common import (BORROWER_ABLATION_EXEMPT, CRASH, LENDER_GONE, LENDER_PREFS, QUBE_KERNELS, SET_TARGET_HELPER,
                      bound_borrower_checks, brief, crashed, guest_args, helper_ops, int_any, probe_only_check,
                      records, traced_text)
from ..common import xen as xen_trace
from ..flags import csv
from ..probelines import first, parse, session_out
from ..raw import CaseData, Cmd, Unbound, Unparseable
from ..verdict import NA, NOT_APPLICABLE, S10_REUSE_NA, NotApplicable, Outcome, Report

DEATHS = ("borrower-death", "lender-death")
CLOSE_REASONS = {"close": (0, 1), "borrower-death": (2,), "lender-death": (3,)}
BORROWER_DIED = 2
TRIGGERS = {"del": "slot-del", "munmap": "munmap", "exec": "exec", "close": "close-lending"}
# The revokes each trigger makes the lender's task issue (decision 7): slot-del and close-lending kill slots, outside
# any callback (None); munmap and exec run the slot's MMU notifier with these events.
TRIGGER_EVENTS = {"del": None, "close": None, "munmap": ftrace.MMU_NOTIFY_UNMAP, "exec": ftrace.MMU_NOTIFY_RELEASE}
OWN_TEARDOWN = ("slot-del", "munmap", "exec", "close-lending", "stop")
# A25: the stale commands, each sent on the dead window's fd and again after the XID was reused; ADD and the foreign
# map must fail, DELETE and the punch (a lender-side revoke) may return 0 or an error.
STALE_SENT = (("SLOT", "del"), ("SLOT", "add"), ("PUNCH", None), ("FOREIGN", None))
# privcmd events that a task traces in its own context (a fault claim is stamped with whichever task ran).
TASK_EVENTS = (ftrace.START, ftrace.END, ftrace.REVOKE, ftrace.RESOLVE, "privcmd_lend_window")
# A26: the borrower instances that stopped, whose units must be gone.
STOPPED = ("borrower-death", "reuse/old")
# F6 (qa round 4): what the new window may not record while the stale commands run and guest-after reads it.
STALE_PHASE_FORBIDDEN = ("REVOKE_BEGIN", "LEAF_CLEAR", "FLUSH_DONE", "REF_PUT", "FAULT", "MAP")
# F7 (qa round 4): the lenders that close their lending fd and live on (sub -> its probe session), and the fd targets
# that matter in `ls -l /proc/<pid>/fd` (privcmd-lend.c:1346 at 6a28b5578e0d names the lending fd's inode).
LENDER_FDS = {"close": "close/probe", "reuse/old": "reuse/old-probe"}
PRIVCMD_DEV, LEND_FD = "/dev/xen/privcmd", "anon_inode:[privcmd-lend]"
INVOCATION = re.compile(r"[0-9a-f]{32}")
# xenstore-ls -f lines naming a domain: its own directory, or a backend for it in any backend domain.
NODE = re.compile(r"^/local/domain/(?:\d+/backend/[^/ ]+/)?(\d+)(?:/| = )")
#: D1 (qa round 5): the worker units of a stopped borrower instance that workers-gone judges whatever the context's
#: stopped_units adds (docs/context.example.json; RAW-FORMAT.md names the instance's services by its XID)
WORKER_UNITS = ("qubes-virtgpu-host@{xid}.service", "qubes-virtgpu-xenstore@{xid}.service")
REFCNT = ["cat", "/sys/module/xen_privcmd/refcnt"]
#: D2 (qa round 5): the sub-runs whose borrower's `xl domid` and lender session are not <sub>/window-xid and <sub>/probe
XID_OBS = {"reuse/old": "reuse/old-window-xid", "reuse": "reuse/new-window-xid"}
PROBE_OBS = {"reuse/old": "reuse/old-probe", "reuse": "reuse/new-probe"}
#: the race whose lender runs in the driver domain: dom0's tracefs sees none of its privcmd events
DRIVER_LENDER = "lender-death"
#: A33: the context's declaration (reuse_xid) that the XID reuse part cannot apply on this target, and the text the part's
#: checks give then. Qubes' Xen patch 1011 never reuses a domid, and its refusal of a requested one leaks the domctl lock,
#: so nothing may ask Xen for a domid there. The part's checks end not applicable then (L6), with the one reason that
#: verdict.NOT_APPLICABLE registers for them, S10_REUSE_NA.
REUSE_NOT_APPLICABLE = "not-applicable: qubes-patch-1011"
REUSE_PART = tuple(check for case, check in NOT_APPLICABLE if case == "S10")
#: A34: Xen's free memory at S10's end may differ from its baseline by this many MiB. The s10-lender lane's 77 readings
#: with no lab domain running all read 4543 MiB (records r5-rpm to r22-fix); `xl info` rounds free pages down to whole
#: MiB, so a single page can move a reading by 1.
FREE_MEMORY_SLACK_MIB = 1
#: A35 F1: collect reads both domids' XenStore names right before set-target: at most this long before it starts
NAMES_LEAD_NS = 2_000_000_000
#: the borrower checks' scan of every record (common.BORROWER_ABLATION_EXEMPT) reads S10's observations outside
#: borrowers/ whose names start with b, too
ABLATION_EXEMPT = {**BORROWER_ABLATION_EXEMPT,
                   **{(check, pattern, "*"): BORROWER_ABLATION_EXEMPT[(check, "[!b]*", "*")]
                      for check in ("borrower-no-virtio-gpu", "devmem-config-recorded")
                      for pattern in ("baseline/*", "borrower-death/*")},
                   # A33: on a run declared not applicable the part's checks read every record only to find a request
                   # for an explicit domid; a record removed, emptied, failed or swapped for another of the run adds none.
                   # Not reuse/ (the part's own records) nor import/ (A34's imported record, which these checks judge)
                   **{(check, "[!ir]*", "*"): "the A33 scan of every record for a domid request" for check in REUSE_PART}}


def xl_rows(text: str) -> dict[int, dict]:
    """`xl list` (tools/xl/xl_info.c list_domains): name, ID, Mem, VCPUs, the six state letters r b p s <reason> d."""
    rows = {}
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 6 or not parts[1].isdigit() or not parts[2].isdigit() or len(parts[4]) != 6:
            raise Unparseable(f"xl list row {line!r}")
        rows[int(parts[1])] = {"name": parts[0], "mem": int(parts[2]), "state": parts[4]}
    return rows


def info_mib(text: str, key: str) -> int:
    """The one `<key> : <MiB>` line of `xl info`"""
    found = re.findall(rf"^{key}\s*:\s*(\d+)$", text, re.M)
    if len(found) != 1:
        raise Unparseable(f"xl info has {len(found)} {key} lines")
    return int(found[0])


def qube_kernels(text: str) -> dict[str, str]:
    """QUBE_KERNELS' listing: one `<name>|<kernel>` line per qube"""
    rows = [line.split("|") for line in text.splitlines()]
    if not rows or any(len(row) != 2 or not row[0] for row in rows) or len({row[0] for row in rows}) != len(rows):
        raise Unparseable(f"qvm-ls listing {text[:120]!r}")
    return dict(rows)


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    imported = data.top_json("invocation.json").get("import")   # A34: read where cli.judge reads it, before any check
    if imported is not None:
        verify_imported(data, rep, imported)
        return
    races = csv(flags, "race")

    def rec(obs: str, argv, rcs=(0,)) -> Cmd:
        """A dom0 record bound to its command (D2, qa round 5): S10's argv for it (or a test of it), in dom0, with an exit
        status S10 accepts for it; Unbound otherwise"""
        c = data.cmd(obs)
        if not (argv(c.argv) if callable(argv) else c.argv == argv) or c.where != "dom0" or c.rc not in rcs:
            raise Unbound(f"{obs}: {c.argv} on {c.where} exit {c.rc}, not S10's command for it in dom0 with exit "
                          f"{' or '.join(map(str, rcs))}")
        return c

    def domid(obs: str) -> tuple[str, int]:
        """A qube and its XID: `xl domid <qube>`, exit 0, printing the XID"""
        c = rec(obs, lambda argv: len(argv) == 3 and argv[:2] == ["xl", "domid"])
        return c.argv[2], int_any(c.out)

    @data.memo
    def borrower(sub: str) -> tuple[str, int]:
        """The sub-run's borrower qube and its XID while the sub-run ran (its window-xid record)"""
        return domid(XID_OBS.get(sub, f"{sub}/window-xid"))

    @data.memo
    def lender_domain() -> tuple[str, int]:
        """lender-death's driver domain, where its lender ran, and that domain's XID"""
        return domid("lender-death/lender-xid")

    @data.memo
    def session(sub: str) -> tuple[Cmd, list, list[dict]]:
        """The sub-run's lender session bound to it (D2, qa round 5): lend-probe, whose successful OPEN names the sub-run's
        borrower XID; in dom0 with exit 0, or for lender-death, killed with its domain (whose host lender_killed
        judges), an exit status that shows it ran (not 0, 126 or 127). With its events and output lines."""
        obs = PROBE_OBS.get(sub, f"{sub}/probe")
        c, events = data.session(obs)
        words = c.argv[-1].split() if c.argv else []
        ran = c.rc not in (0, None, 126, 127) if sub == DRIVER_LENDER else c.where == "dom0" and c.rc == 0
        lines = session_out(events)
        opened = first(lines, _key="OPEN", result="ok")
        bound = bool(words) and Path(words[0]).name == "lend-probe" and opened is not None
        if not (bound and ran and opened.get("dom") == borrower(sub)[1]):
            raise Unbound(f"{obs}: {c.argv} on {c.where} exit {c.rc}, OPEN {brief(opened)}: not the lender of {sub}'s "
                          f"borrower d{borrower(sub)[1]}")
        return c, events, lines

    def guest(sub: str) -> tuple[Cmd, list]:
        """The race's borrower run bound to it: `lend-guest run ...` in the race's borrower qube, with an exit status
        that shows it ran (collect's teardown ends it: not 126 or 127)"""
        c, events = data.session(f"{sub}/guest")
        args = guest_args(c, borrower(sub)[0])
        if args is None or args[:1] != ["run"] or c.rc in (None, 126, 127):
            raise Unbound(f"{sub}/guest: {c.argv} on {c.where} exit {c.rc}, not lend-guest run in {borrower(sub)[0]}")
        return c, events

    def guest_check(obs: str) -> Cmd:
        """A record of `lend-guest check ...` in the reused borrower qube, exit 0, with a CHECK line"""
        c = data.cmd(obs)
        args = guest_args(c, borrower("reuse")[0])
        if args is None or args[:1] != ["check"] or c.rc != 0 or not parse(c.out, "CHECK"):
            raise Unbound(f"{obs}: {c.argv} on {c.where} exit {c.rc}, not lend-guest check in {borrower('reuse')[0]} "
                          "with exit 0 and a CHECK line")
        return c

    def destroyed(sub: str) -> Cmd:
        """collect's `xl destroy` of the sub-run's domain, exit 0: its borrower's, or lender-death's driver domain"""
        qube = lender_domain()[0] if sub == DRIVER_LENDER else borrower(sub)[0]
        return rec("reuse/destroy" if sub == "reuse/old" else f"{sub}/destroy", ["xl", "destroy", qube])

    def recreated() -> Cmd:
        """collect's recreate_same_xid_cmd, run with `sh -c`, exit 0"""
        return rec("reuse/recreate", lambda argv: argv[:2] == ["sh", "-c"])

    @data.memo
    def reuse_declared() -> str | None:
        """A33: the run's context's reuse_xid (private/context.json), the declaration that the XID reuse part cannot
        apply on this target, or None"""
        if not data.exists("context.json"):
            return None
        context = data.json("context.json")
        if not isinstance(context, dict):
            raise Unparseable(f"context.json is a {type(context).__name__}, not an object")
        return context.get("reuse_xid")

    def reusing() -> bool:
        """--reuse-xid without a declaration that the part cannot apply (A33): the reuse part's records exist"""
        return bool(flags.get("reuse_xid")) and reuse_declared() is None

    def domid_requests() -> list[str]:
        """A33: the records that asked Xen for an explicit domid, whatever their names: the reuse part's recreate
        record, and each command record whose argv names --domid (the lab helper's `create --domid N`)"""
        named = ["reuse/recreate"] if data.exists("reuse/recreate.cmd.json") else []
        return named + [c.obs for c in records(data) if any("--domid" in arg for arg in c.argv) and c.obs not in named]

    def xl_list(obs: str) -> tuple[Cmd, dict[int, dict]]:
        """An `xl list`, exit 0, that lists Domain-0, and its rows by domid"""
        c = rec(obs, ["xl", "list"])
        rows = xl_rows(c.out)
        if 0 not in rows:
            raise Unbound(f"{obs}: `xl list` lists no Domain-0")
        return c, rows

    @data.memo
    def xen(sub: str) -> xentrace.Trace:
        """The sub-run's Xen trace, bound to it (D2, qa round 5): one LEND_OPEN, of the sub-run's borrower XID"""
        trace = xen_trace(data, f"{sub}/xen-trace.bin")
        opens = [r.fields["borrower"] for r in trace.named("OPEN")]
        if opens != [borrower(sub)[1]]:
            raise Unbound(f"{sub}/xen-trace.bin: LEND_OPEN borrowers {opens}, not one of d{borrower(sub)[1]}")
        return trace

    def lease_of(sub: str) -> int:
        opens = xen(sub).named("OPEN")
        if len(opens) != 1:
            raise Unparseable(f"{sub}/xen-trace.bin has {len(opens)} LEND_OPEN records, expected 1")
        return opens[0].lease

    @data.memo
    def linux(sub: str) -> list[ftrace.TraceEvent]:
        """The sub-run's Linux trace in dom0, bound to it (D2, qa round 5): a tracefs dump whose privcmd windows were
        all opened for the sub-run's borrower; lender-death's lender runs in the driver domain, so its dump in dom0 has
        no privcmd lending event"""
        text = traced_text(data, f"{sub}/linux-trace.txt")
        if not text.startswith("# tracer:"):
            raise Unbound(f"{sub}/linux-trace.txt is no tracefs dump")
        evs = ftrace.events(text)
        doms = set(ftrace.window_doms(evs).values())
        privcmd = [e.line for e in evs if e.name in ftrace.LINUX_EVENTS]
        if privcmd if sub == DRIVER_LENDER else doms != {borrower(sub)[1]}:
            raise Unbound(f"{sub}/linux-trace.txt: privcmd windows opened for {sorted(doms)}, {len(privcmd)} privcmd "
                          f"events: not {sub}'s")
        return evs

    def callback_problems(sub: str) -> list[str]:
        """Decision 7: a hung, nested or unopened MMU-notifier callback, or a revoke that is neither an install-path
        upgrade nor a slot kill (ftrace.callbacks), fails the case."""
        return ftrace.callbacks(linux(sub))[1]

    def teardown_begin(race: str) -> xentrace.Record | None:
        """Decision 7: the first Xen revoke the trigger caused, tied to it by causality (lending.trigger_begin for
        slot-del, munmap, exec and close-lending; lending.death_begin for a death)."""
        if race in DEATHS:
            return lending.death_begin(xen(race), lease_of(race))
        return lending.trigger_begin(xen(race), lease_of(race), linux(race), TRIGGER_EVENTS[race])

    def teardown(race: str) -> Outcome:
        """The race's own teardown happened, and its Linux trace has no callback problem (decision 7)."""
        ok, detail = teardown_done(race)
        problems = callback_problems(race)
        return ok and not problems, f"{detail}; Linux callback problems {problems[:2]}"

    def teardown_done(race: str) -> Outcome:
        trace = xen(race)
        if race == "del":
            deleted = first(session(race)[2], _key="SLOT", op="del", result="ok")
            ends = [r for r in trace.named("REVOKE_END") if r.fields["rc"] == 0]
            return bool(deleted) and bool(ends), f"del: SLOT op=del ok {bool(deleted)}, {len(ends)} REVOKE_END rc 0"
        if race in ("munmap", "exec"):
            cbs = ftrace.callbacks(linux(race))[0]
            good = [cb for cb in cbs if cb.end and cb.end.fields["ret"] == 1 and cb.revokes
                    and all(r.fields["rc"] == 0 for r in cb.revokes)]
            return bool(good), f"{race}: {len(good)} callbacks revoked and returned true"
        reasons = [r.fields["reason"] for r in trace.named("CLOSE")]
        ok = len(reasons) == 1 and reasons[0] in CLOSE_REASONS[race]
        detail = f"{race}: LEND_CLOSE reasons {reasons}, expected one of {CLOSE_REASONS[race]}"
        if race == "lender-death":
            killed, why = lender_killed(race)
            return ok and killed, f"{detail}; {why}"
        if race == "close":                   # decision 7: collect's close of the lending fd succeeded
            closed = first(session("close")[2], _key="CLOSE_LENDING", result="ok")
            return ok and closed is not None, f"{detail}; CLOSE_LENDING result=ok {closed is not None}"
        return ok, detail

    def lender_killed(race: str) -> Outcome:
        """The lender process ran in the domain collect destroyed, held a slot then, and tore nothing down itself."""
        p, events, lines = session(race)
        destroy = destroyed(race)
        held = [r for r in lines
                if r["_key"] == "SLOT" and r.get("op") == "add" and r.get("result") == "ok" and r["_ns"] < destroy.t0]
        own = [e.text for e in events if e.stream == "in" and e.text.split()[:1] and e.text.split()[0] in OWN_TEARDOWN]
        ok = p.where == f"vm:{destroy.argv[-1]}" and bool(held) and not own and p.rc not in (0, None) and p.t1 >= destroy.t0
        return ok, (f"lender ran in {p.where}, collect destroyed {destroy.argv[-1]}; {len(held)} slots held then; "
                    f"own teardown commands {own}; lender exit {p.rc}")

    def trigger_ns(race: str) -> int:
        if race in DEATHS:
            return destroyed(race).t0
        sent = [e.ns for e in session(race)[1]
                if e.stream == "in" and e.text.split()[:1] == [TRIGGERS[race]]]
        if not sent:
            raise Unparseable(f"{race}/probe never sent {TRIGGERS[race]}")
        return sent[0]

    def under_load(race: str) -> Outcome:
        """The teardown met a busy borrower: frames were lent and a fault was in flight when the first Xen revoke that
        the trigger caused began, and the borrower's run had printed an OBS line before collect triggered it."""
        begin = teardown_begin(race)
        lent, flying = lending.teardown_load(xen(race), begin) if begin else (0, [])
        obs = [e.ns for e in guest(race)[1] if e.stream == "out" and e.text.startswith("OBS ")]
        before = bool(obs) and obs[0] < trigger_ns(race)
        busy = lent > 0 and bool(flying)
        return busy and before, (f"{race}: at the teardown {lent} frames lent, {len(flying)} faults in flight"
                                 f"{'' if begin else ' (no Xen revoke that the trigger caused)'}; OBS before the trigger {before}")

    def faults_done(race: str) -> Outcome:
        """Every fault is answered, except where the borrower died first (LEND_CLOSE 2): its vCPUs never resume."""
        trace = xen(race)
        merged = trace.merged()
        death = {r.lease: i for i, r in enumerate(merged) if r.name == "CLOSE" and r.fields["reason"] == BORROWER_DIED}
        at = {id(r): i for i, r in enumerate(merged)}
        open_ = [f for f in lending.unanswered_faults(trace) if not (f.lease in death and at[id(f)] < death[f.lease])]
        faults = trace.named("FAULT")     # W4 (qa round 4): a race the borrower never faulted in has nothing to judge
        return bool(faults) and not open_, (f"{race}: {len(open_)} of {len(faults)} LEND_FAULT without LEND_FAULT_DONE "
                                            f"{[r.fields['request'] for r in open_[:5]]}")

    def after_close(race: str) -> Outcome:
        late = lending.events_after_close(xen(race))
        closed = xen(race).named("CLOSE")     # W5 (qa round 4): without a LEND_CLOSE nothing can come after one
        return bool(closed) and not late, f"{race}: {len(closed)} LEND_CLOSE, {len(late)} LEND events after their incarnation's LEND_CLOSE"

    def vcpus(race: str) -> Outcome:
        """The race's borrower has no paused vCPU (`xl vcpu-list <qube>`, whose rows count with exit 0), or it is gone
        (xl exits 1) and `xl dmesg` (exit 0) has its fail-closed crash line (D2, qa round 5: both bound to it)"""
        qube, dom = borrower(race)
        listing = rec(f"{race}/vcpu-list", ["xl", "vcpu-list", qube], rcs=(0, 1))
        rows = [l.split() for l in listing.out.splitlines()[1:] if l.strip()] if listing.rc == 0 else []
        paused = [r for r in rows if len(r) >= 5 and "p" in r[4]]
        if rows:
            return not paused, f"{race}: {len(rows)} vCPUs, paused {[r[2] for r in paused]}"
        crash = LENDER_GONE if race == DRIVER_LENDER else CRASH     # A35 F4: lender-death's borrower dies of its lender
        failed_closed = crashed(rec(f"{race}/xl-dmesg", ["xl", "dmesg"]).out, dom, crash)
        return failed_closed, \
            f"{race}: borrower d{dom} gone (vcpu-list exit {listing.rc}), fail-closed crash line {failed_closed}"

    def stale_closed() -> dict | None:
        """The stale lender's CLOSE_LENDING: its lending fd, which kept the dead borrower's domain, is closed."""
        return first(session("reuse/old")[2], _key="CLOSE_LENDING", result="ok")

    def stale_part(part: str, lo: int, hi: int) -> list[str]:
        """A25: every stale command kind was sent between lo and hi (collect's clock); ADD and FOREIGN failed."""
        sent = [r for r in session("reuse/old")[2] if r["_key"] in ("SLOT", "PUNCH", "FOREIGN") and lo < r["_ns"] < hi]
        missing = [k for k in STALE_SENT if k not in {(r["_key"], r.get("op")) for r in sent}]
        took = [f"{r['_key']} {r.get('op', '')}" for r in sent if r.get("result") != "error"
                and (r["_key"] == "FOREIGN" or r.get("op") == "add")]
        return ([f"{part}: not sent {missing}"] if missing else []) + [f"{part}: stale {t} succeeded" for t in took]

    def stale_phase() -> list[str]:
        """F6 (qa round 4): collect records the stale commands on the reused XID, the stale process's exit and
        reuse/guest-after as a phase of their own before the new window's close: reuse/stale/xen-trace.bin is the middle
        of three xentrace runs that leave tracing on, so it is a cut of reuse/xen-trace.bin. The run must cover those
        steps on collect's clock, and in it the new window records no revoke, leaf clear, flush, reference put, fault or
        map: its leaves stayed, and guest-after read them without a refault."""
        run, after, recreate = data.cmd("reuse/stale/xen-trace-xentrace"), guest_check("reuse/guest-after"), recreated()
        holder, events, _ = session("reuse/old")
        sent = [e.ns for e in events if e.stream == "in" and e.ns > recreate.t1]
        cut, lease = data.bytes("reuse/stale/xen-trace.bin"), lease_of("reuse")
        seen = [r.name for r in xentrace.decode(cut).merged() if r.lease == lease and r.name in STALE_PHASE_FORBIDDEN]
        return [f"stale phase: {p}" for p, bad in (
            (f"its xentrace (exit {run.rc}) does not cover the {len(sent)} stale commands, the stale process's exit and "
             "guest-after", run.rc != 0 or not sent or not run.t0 < min(sent) or not max(holder.t1, after.t1) < run.t1),
            ("reuse/stale/xen-trace.bin is not a cut of reuse/xen-trace.bin", cut not in data.bytes("reuse/xen-trace.bin")),
            (f"{len(seen)} records of the new window w{lease}: {seen[:4]}", len(seen) > 0),
        ) if bad]

    def touched() -> list[str]:
        """A25: the reused-XID instance is untouched: the stale task (the old window's lender) traced no privcmd
        lending event of its own in the new incarnation's trace, the new trace has one window, and the guest reads
        its data unchanged after the stale commands. F6 (qa round 4): no event of the new incarnation's Linux trace
        names a window of the stale fd, whatever task traced it, and the stale phase's Xen trace (stale_phase) holds no
        record of the new window."""
        stale_pids = set(ftrace.window_lenders(linux("reuse/old")).values())
        by_stale = [f"line {e.line} {e.name} pid {e.pid}" for e in linux("reuse") if e.pid in stale_pids and e.name in TASK_EVENTS]
        opens = xen("reuse").named("OPEN")
        after = parse(guest_check("reuse/guest-after").out, "CHECK")
        stale_windows = set(ftrace.window_lenders(linux("reuse/old")))
        return by_stale[:3] + ([f"{len(opens)} LEND_OPEN in the new incarnation"] if len(opens) != 1 else []) + \
            ([f"guest-after bad pages {[c.get('bad') for c in after]}"] if not after or any(c.get("bad") != 0 for c in after) else []) + \
            [f"line {e.line} {e.name} of the stale fd's window {e.fields['window']}" for e in linux("reuse")
             if e.fields.get("window") in stale_windows][:3] + stale_phase()

    def stale() -> Outcome:
        """A25: the old lending fd after the borrower's death (dead window, domid held), and the same lender process
        after the XID was reused (fd closed, privcmd fd and memory kept): a stale slot-add or foreign map fails, a
        stale slot-del or punch may return 0 or an error, and the reused-XID instance is untouched. Xen's death
        teardown of the old window left no leaf and served no fault after the death."""
        holder = session("reuse/old")[0]
        destroy, recreate, fd_closed = destroyed("reuse/old"), recreated(), stale_closed()
        sent = stale_part("dead window", destroy.t1, fd_closed["_ns"] if fd_closed else holder.t1) + \
            stale_part("reused XID", recreate.t1, holder.t1 + 1) + ([] if fd_closed else ["no CLOSE_LENDING result=ok"])
        untouched = touched()
        merged, lease = xen("reuse/old").merged(), lease_of("reuse/old")
        closes = [i for i, r in enumerate(merged) if r.name == "CLOSE" and r.lease == lease]
        reason = merged[closes[0]].fields["reason"] if len(closes) == 1 else None
        asked = {r.fields["request"] for r in merged if r.name == "FAULT" and r.lease == lease}
        late = [r.name for r in merged[closes[0] + 1:] if r.lease == lease
                or r.name == "FAULT_DONE" and r.fields["request"] in asked] if closes else []
        balanced, leaves = lending.refs_balanced(xen("reuse/old"))
        evs, problems = linux("reuse/old"), callback_problems("reuse/old")
        windows = {w for w, d in ftrace.window_doms(evs).items() if d == data.json("reuse/xids").get("old")}
        closed = {e.fields["window"] for e in evs if e.name == "privcmd_lend_window" and e.fields.get("state") == "close"}
        ok = not sent and not untouched \
            and reason == BORROWER_DIED and not late and balanced and holder.rc == 0 and bool(windows) and windows <= closed \
            and not problems
        return ok, (f"stale commands {sent[:3] or 'as required'}; new instance {untouched[:3] or 'untouched'}; LEND_CLOSE "
                    f"reason {reason}, {late[:4]} after it; {leaves}; lend-probe exit {holder.rc}, windows {sorted(windows)} "
                    f"closed {sorted(windows & closed)}; Linux callback problems {problems[:2]}")

    def domid_held() -> Outcome:
        """While the dead borrower's lending fd is open its domain stays dying, so its domid cannot be reused; after the
        close it is gone."""
        old, closed = data.json("reuse/xids").get("old"), stale_closed()
        destroy, (held, held_rows), (released, released_rows) = destroyed("reuse/old"), xl_list("reuse/held"), \
            xl_list("reuse/released")
        during, after = held_rows.get(old), released_rows.get(old)
        order = closed is not None and destroy.t1 <= held.t0 and held.t1 <= closed["_ns"] <= released.t0
        ok = during is not None and during["state"].endswith("d") and after is None and order
        return ok, (f"d{old} while the stale fd was open: {during['state'] if during else 'absent'}; "
                    f"after it closed: {'still listed' if after else 'gone'}; in that order {order}")

    def reuse_xid() -> Outcome:
        xids = data.json("reuse/xids")
        opens = [r.fields["borrower"] for r in xen("reuse").named("OPEN")]
        closed = stale_closed()
        later = closed is not None and recreated().t0 >= closed["_ns"]
        ok = xids.get("old") == xids.get("new") and opens == [xids.get("new")] and later
        return ok, f"xids {xids}, new LEND_OPEN borrowers {opens}, recreated after the stale fd closed {later}"

    def intact() -> Outcome:
        checks = parse(guest_check("reuse/guest-check").out, "CHECK")
        merged = xen("reuse").merged()
        new_open = next((i for i, r in enumerate(merged) if r.name == "OPEN"), None)
        lease = merged[new_open].lease if new_open is not None else None
        other = [r for r in merged[(new_open or 0) + 1:] if r.lease is not None and r.lease != lease] if lease is not None else []
        old = lease_of("reuse/old")
        seen_old = [r for r in merged if old is not None and r.lease == old]
        problems = callback_problems("reuse")
        closed_clean, leaves = lending.refs_balanced(xen("reuse"))     # F6 (qa round 4): after fresh.close()
        ok = bool(checks) and all(c.get("bad") == 0 for c in checks) and new_open is not None and not other \
            and lease != old and not seen_old and not problems and closed_clean
        return ok, (f"guest CHECK bad pages {[c.get('bad') for c in checks]}, {len(other)} events of another lease after "
                    f"the new LEND_OPEN, {len(seen_old)} events of the old lease w{old} in the new incarnation; "
                    f"Linux callback problems {problems[:2]}; after its close: {leaves}")

    def baseline() -> Outcome:
        """Back to baseline: every window closed (privcmd and Xen), the xen_privcmd module reference count as before,
        no dying domain, and no XenStore node left for an S10 domain that is gone. D2 (qa round 5): each sub-run's
        windows are its own lender's (session) and borrower's (linux, xen), and the gone domains are the XIDs the
        sub-runs' window-xid records and lender-death's lender-xid name."""
        subs = list(races) + (["reuse/old", "reuse"] if reusing() else [])
        unclosed, leases = [], []
        for sub in subs:
            session(sub)
            if sub != DRIVER_LENDER:     # a lender in a destroyed driver domain closes nothing in dom0
                evs = linux(sub)
                states = {s: {e.fields["window"] for e in evs if e.name == "privcmd_lend_window" and e.fields.get("state") == s}
                          for s in ("open", "close")}
                unclosed += [f"{sub} window {w}" for w in sorted(states["open"] - states["close"])]
            records = xen(sub).records
            leases += [f"{sub} w{w}" for w in sorted({r.lease for r in records if r.name == "OPEN"}
                                                    - {r.lease for r in records if r.name == "CLOSE"})]
        before, after = (int_any(rec(f"baseline/refcnt-{w}", REFCNT).out) for w in ("before", "after"))
        listed, nodes = data.cmd("baseline/xl-list"), data.cmd("baseline/xenstore")
        rows = xl_rows(listed.out)
        dying = [f"d{d}" for d, r in sorted(rows.items()) if r["state"].endswith("d")]
        doms = {borrower(s)[1] for s in subs} | ({lender_domain()[1]} if DRIVER_LENDER in races else set())
        gone = sorted(doms - set(rows))
        left = [line for line in nodes.out.splitlines() if (m := NODE.match(line)) and int(m.group(1)) in gone]
        # W1 (qa round 4): a failed xl list or xenstore-ls leaves an empty listing, with no dying domain and no node in it
        unseen = listed.rc != 0 or 0 not in rows or nodes.rc != 0 or "0" not in {m.group(1) for line in nodes.out.splitlines() if (m := NODE.match(line))}
        ok = not unclosed and not leases and before == after and not dying and not left and not unseen
        return ok, (f"privcmd windows not closed {unclosed}; Xen windows not closed {leases}; xen_privcmd refcnt "
                    f"{before} -> {after}; dying {dying}; XenStore nodes of gone domains {gone}: {left[:3]}; xl list exit "
                    f"{listed.rc} and xenstore-ls exit {nodes.rc}, Domain-0 {'missing from' if unseen else 'in'} both")

    def workers() -> Outcome:
        """A26: every unit of a stopped borrower instance is inactive with no control group, and `ps -L` lists no
        thread of it. F7 (qa round 4): `systemctl show` exits 0 with ActiveState=inactive for a unit that does not exist,
        so each named unit must also have been loaded and started while the instance ran (units-start, recorded before
        collect destroyed it: LoadState=loaded and an InvocationID). F1 (qa round 5): the instance's own WORKER_UNITS, @ its
        XID, are among the units (D1); each unit was active with a control group then; every unit started is listed
        after the stop; units and threads were listed after the destroy ended (for reuse/old, before the XID was reused);
        and no thread of any unit @<XID>.service is left, whatever its name."""
        problems = []
        for sub in [s for s in STOPPED if s in races or s == "reuse/old" and reusing()]:
            units, threads = data.cmd(f"{sub}/units"), data.cmd(f"{sub}/threads")
            shown = [dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
                     for block in units.out.split("\n\n") if block.strip()]
            xid = borrower(sub)[1]
            listed = {u.get("Id") for u in shown} - {None}
            names = listed | {u.format(xid=xid) for u in WORKER_UNITS}
            start, destroy = data.cmd(f"{sub}/units-start"), destroyed(sub)
            began = [dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
                     for block in start.out.split("\n\n") if block.strip()]
            loaded = {u.get("Id") for u in began if u.get("LoadState") == "loaded" and INVOCATION.fullmatch(u.get("InvocationID", ""))
                      and u.get("ActiveState") == "active" and u.get("ControlGroup")}
            problems += [f"{sub}: units not loaded and started while it ran {sorted(names - loaded)} (start record exit "
                         f"{start.rc}, before the destroy {start.t1 < destroy.t0})"] \
                if start.rc != 0 or start.t1 >= destroy.t0 or not names <= loaded else []
            live = [u.get("Id") for u in shown if u.get("ActiveState") not in ("inactive", "failed") or u.get("ControlGroup")]
            left = [line.split()[1] for line in threads.out.splitlines() if len(line.split()) > 2
                    and (line.split()[2] in names or line.split()[2].endswith(f"@{xid}.service"))]
            reused = recreated().t0 if sub == "reuse/old" else None
            late = [c.obs for c in (units, threads) if c.t0 < destroy.t1 or reused is not None and c.t1 > reused]
            problems += [f"{sub}: {p}" for p, bad in ((f"systemctl show exit {units.rc}, ps exit {threads.rc}",
                                                        units.rc != 0 or threads.rc != 0 or not threads.out.strip()),
                                                       (f"units started but not listed after the stop "
                                                        f"{sorted(loaded - listed)}", bool(loaded - listed)),
                                                       (f"{late} not listed between the destroy's end and the XID's reuse",
                                                        bool(late)),
                                                       (f"units still running {live}", bool(live)),
                                                       (f"threads left {left[:4]}", bool(left))) if bad]
        return not problems, f"stopped instances' units and threads: {problems[:3] or 'none left'}"

    def lender_fds(sub: str) -> list[str]:
        """F7 (b): `ls -l /proc/<pid>/fd` of a lender after it closed its lending fd, while it lives on: its privcmd fd
        is still there (so the listing is the live lender's), and no [privcmd-lend] fd is. F2 (qa round 5): the listing
        is the lender's, `ls -l /proc/<pid>/fd` in dom0 of the one task that opened the sub-run's window in its Linux
        trace, and was taken after that lender's CLOSE_LENDING."""
        listing = data.cmd(f"{sub}/lender-fds")
        pids = sorted(set(ftrace.window_lenders(linux(sub)).values()))
        closed = first(session(sub)[2], _key="CLOSE_LENDING", result="ok")
        targets = [line.split(" -> ", 1)[1] for line in listing.out.splitlines() if " -> " in line]
        return [f"{sub}: {p}" for p, bad in (
            (f"ls exit {listing.rc}", listing.rc != 0),
            (f"the listing is `{' '.join(listing.argv)}` on {listing.where}, not of the lender, pid {pids}",
             len(pids) != 1 or listing.argv != ["ls", "-l", f"/proc/{pids[0]}/fd"] or listing.where != "dom0"),
            ("the listing was taken before the lender's CLOSE_LENDING", closed is None or listing.t0 < closed["_ns"]),
            (f"no {PRIVCMD_DEV} fd, so not the live lender's listing", PRIVCMD_DEV not in targets),
            (f"{targets.count(LEND_FD)} lending fds ({LEND_FD}) still open", LEND_FD in targets),
        ) if bad]

    def fresh_ids() -> list[str]:
        """F7 (c): the window re-opened for the reused XID after the old one's teardown has an id and slot generations
        newer than every one traced before (dom0's lenders only: a driver domain's privcmd counts on its own)."""
        earlier = [s for s in [*races, "reuse/old"] if s != DRIVER_LENDER]
        old_windows = {e.fields["window"] for s in earlier for e in linux(s) if "window" in e.fields}
        old_gens = {e.fields["gen"] for s in earlier for e in linux(s) if "gen" in e.fields}
        opened = {e.fields["window"] for e in linux("reuse") if e.name == "privcmd_lend_window" and e.fields.get("state") == "open"}
        gens = {e.fields["gen"] for e in linux("reuse") if e.fields.get("window") in opened and "gen" in e.fields}
        if len(opened) != 1 or not gens or not old_windows or not old_gens:
            return [f"re-opened windows {sorted(opened)} with slot generations {sorted(gens)}; earlier windows "
                    f"{len(old_windows)}, generations {len(old_gens)}: nothing to compare"]
        stale_ids = min(opened) <= max(old_windows) or min(gens) <= max(old_gens)
        return [f"re-opened window {min(opened)}, generations {sorted(gens)}: not newer than window {max(old_windows)} "
                f"and generation {max(old_gens)} from before the teardown"] if stale_ids else []

    def counters() -> Outcome:
        """F7 (qa round 4): A26's privcmd counters, judged on observable state. lend_windows and lend_slot_gens hand out
        window ids and slot generations (atomic64_inc_return, privcmd-lend.c:1270 and :1055 at 6a28b5578e0d), and no
        KUnit test asserts them. (a) Xen's windows and frames per domain from the lending traces: every LEND_OPEN has its
        LEND_CLOSE and every map is put by its chunk (lending.refs_balanced on each S10 trace); (b) lender_fds; (c)
        fresh_ids."""
        subs = list(races) + (["reuse/old", "reuse"] if reusing() else [])
        unbalanced = [f"{s}: {lending.refs_balanced(xen(s))[1][:100]}" for s in subs if not lending.refs_balanced(xen(s))[0]]
        fds = [p for s in LENDER_FDS if s in races or s == "reuse/old" and reusing() for p in lender_fds(s)]
        judged = [s for s in LENDER_FDS if s in races or s == "reuse/old" and reusing()]
        # A33: no XID comes back on a target declared not applicable; the nested run judges the re-opened window
        na = bool(flags.get("reuse_xid")) and reuse_declared() == REUSE_NOT_APPLICABLE
        ids = fresh_ids() if reusing() else [] if na else ["no --reuse-xid run: no re-opened window to judge"]
        problems = unbalanced + fds + ids + ([] if judged else ["no lender closed its lending fd and lived on"])
        return not problems, (f"Xen windows and frames balanced in {len(subs) - len(unbalanced)} of {len(subs)} traces; "
                              f"lender fd listings {judged}; problems {problems[:3] or 'none'}"
                              + (f"; re-opened window: {S10_REUSE_NA}, judged by the nested run" if na else ""))

    def kunit_suite() -> Outcome:
        """F7 (qa round 4): supplementary only; privcmd-counters judges the counters."""
        ok, detail = cite()
        return ok, f"supplementary, does not cover lend_windows or lend_slot_gens (no cited test asserts them): {detail}"

    @data.memo
    def helper() -> Cmd:
        """A34: the staged s10-domctl, run with no arguments in dom0 before S10 changed anything: its usage, exit 2"""
        return rec("preflight/s10-domctl", lambda argv: len(argv) == 1 and Path(argv[0]).name == SET_TARGET_HELPER,
                   rcs=(2,))

    def set_target_only() -> Outcome:
        """A34: the staged s10-domctl offers set-target only, so it cannot ask Xen for a domain or a domid (A33)"""
        ops = helper_ops(helper().out + helper().err)
        return ops == ["set-target"], f"{helper().argv[0]} offers {ops or 'nothing'}"

    def throwaway_names() -> Outcome:
        """A35 F1: right before set-target, XenStore named the lender's and the borrower's domids as the throwaway qubes
        collect had resolved them from (lender-xid, window-xid)"""
        found = {role: (qube, dom, rec(f"{DRIVER_LENDER}/{role}-name", ["xenstore-read", f"/local/domain/{dom}/name"]).out)
                 for role, (qube, dom) in (("lender", lender_domain()), ("borrower", borrower(DRIVER_LENDER)))}
        wrong = [f"d{dom} is {got.strip()!r}, not {qube}" for qube, dom, got in found.values() if got != f"{qube}\n"]
        return not wrong, f"XenStore names {wrong or 'both domids as their throwaway qubes'}"

    def set_target() -> Outcome:
        """A34, A35 F1: collect ran the staged s10-domctl's `set-target <lender XID> <borrower XID>` in dom0, exit 0,
        printing SET_TARGET for them: after both domains were up and XenStore had named both, at most NAMES_LEAD_NS
        after the names, and before the lender's probe started"""
        (_, lender_xid), (_, xid) = lender_domain(), borrower(DRIVER_LENDER)
        c = rec(f"{DRIVER_LENDER}/set-target", [helper().argv[0], "set-target", str(lender_xid), str(xid)])
        up = max(data.clock(f"{DRIVER_LENDER}/{obs}")[1] for obs in ("lender-xid", "window-xid"))
        named = [data.clock(f"{DRIVER_LENDER}/{role}-name") for role in ("lender", "borrower")]
        said = c.out == f"SET_TARGET lender={lender_xid} target={xid}\n"
        timed = up <= min(n[0] for n in named) and max(n[1] for n in named) <= c.t0 <= max(n[1] for n in named) + \
            NAMES_LEAD_NS and c.t1 <= data.clock(f"{DRIVER_LENDER}/probe")[0]
        return said and timed, f"{c.out.strip()!r}; after both domains were up and named, before the probe: {timed}"

    def lender_prefs() -> Outcome:
        """A34: before S10 changed anything, the lender qube was PVH with memory balancing off (maxmem 0) and ran the
        lab-test kernel (expect.lender_kernel)"""
        lender, kernel = lender_domain()[0], expect.get("lender_kernel")
        got = {pref: rec(f"preflight/lender-{pref.replace('_', '-')}", ["qvm-prefs", lender, pref]).out.strip()
               for pref in LENDER_PREFS}
        want = {"virt_mode": "pvh", "maxmem": "0", "kernel": kernel}
        return bool(kernel) and got == want, f"{lender}: {got}, expected {want}"

    def state(name: str, argv: list[str], when: str) -> Cmd:
        """A34: a record of lender_state, `before` ended before the lender-death part began (lender-xid), `after` began
        once its domains were gone (gone)"""
        c = rec(f"baseline/{name}-{when}", argv)
        if not (c.t1 <= data.clock(f"{DRIVER_LENDER}/lender-xid")[0] if when == "before"
                else c.t0 >= data.clock(f"{DRIVER_LENDER}/gone")[1]):
            raise Unbound(f"baseline/{name}-{when}: not taken {when} the lender-death part")
        return c

    def kernel_prefs() -> Outcome:
        """A34: from before S10 changed anything to its end, the default kernel and every other qube's kernel stayed as
        they were, and only the lender ran the lab-test kernel (qubes listed only once are named in the detail)"""
        kernel, lender = expect.get("lender_kernel"), lender_domain()[0]
        default = {w: state("default-kernel", ["qubes-prefs", "default-kernel"], w).out.strip() for w in ("before", "after")}
        qubes = {w: qube_kernels(state("qube-kernels", QUBE_KERNELS, w).out) for w in ("before", "after")}
        changed = sorted(q for q in qubes["before"].keys() & qubes["after"].keys()
                         if q != lender and qubes["before"][q] != qubes["after"][q])
        others = sorted({q for listing in qubes.values() for q, k in listing.items() if q != lender and k == kernel})
        lender_ok = all(listing.get(lender) == kernel for listing in qubes.values())
        ok = bool(kernel) and default["before"] == default["after"] not in ("", kernel) and not changed and not others \
            and lender_ok
        return ok, (f"default kernel {default['before']!r} -> {default['after']!r}; changed {changed}; on {kernel} besides "
                    f"{lender}: {others}; {lender} on it before and after: {lender_ok}; listed once "
                    f"{sorted(qubes['before'].keys() ^ qubes['after'].keys())}")

    def vcpu_reads() -> Outcome:
        """A35 F4: after the lender died and the run ended, one read of the run's pages pinned to another vCPU, then
        one pinned to the run's (`lend-guest read 0 <pages> 1 <cpu>` in the borrower, which --no-autostart never starts
        again). Each either reads all ones (a vCPU with no retried lending fault there meets unbacked memory) or meets
        the borrower crashed by Xen with its reason (LENDER_GONE in xl-dmesg) and gone (vcpu-list exit 1). Lent data read
        back (a lent leaf left), any other read, or a read that never ended (a hang) fails."""
        qube, dom = borrower(DRIVER_LENDER)
        run, events = guest(DRIVER_LENDER)
        threads = [line for line in session_out(events) if line["_key"] == "THREAD"]
        if len(threads) != 1 or threads[0].get("pinned") != 1:
            raise Unbound(f"{DRIVER_LENDER}/guest: THREAD lines {threads}: not one pinned thread")
        cpu, pages = threads[0].get("cpu"), int_any(guest_args(run, qube)[2])
        gone = rec(f"{DRIVER_LENDER}/vcpu-list", ["xl", "vcpu-list", qube], rcs=(0, 1)).rc == 1
        crash = crashed(rec(f"{DRIVER_LENDER}/xl-dmesg", ["xl", "dmesg"]).out, dom, LENDER_GONE)
        after, outcomes = max(destroyed(DRIVER_LENDER).t1, run.t1), []
        for which, on_run_cpu in (("other", False), ("faulted", True)):
            c = data.cmd(f"{DRIVER_LENDER}/access-{which}")
            args = guest_args(c, qube) or []
            if not (c.argv[:6] == ["qvm-run", "-p", "--no-gui", "--no-autostart", "-u", "root"] and len(args) == 5
                    and args[:4] == ["read", "0", str(pages), "1"] and (args[4] == str(cpu)) == on_run_cpu
                    and c.t0 >= after):
                raise Unbound(f"{c.obs}: {c.argv} on {c.where}: not a pinned read of the run's pages after the death")
            after, read = c.t1, parse(c.out, "READ")
            if c.rc is None:
                outcomes.append((False, f"{which}: no end (a hang)"))
            elif read:
                r, want = read[0], int(args[4])
                ones = c.rc == 0 and len(read) == 1 and (r.get("cpu"), r.get("on"), r.get("pages"), r.get("ones"),
                                                         r.get("lent"), r.get("other")) == (want, want, pages, pages, 0, 0)
                outcomes.append((ones, f"{which}: cpu {r.get('on')}, {r.get('ones')} pages all ones, {r.get('lent')} "
                                       f"lent, {r.get('other')} other"))
            else:
                died = c.rc not in (0, 126, 127) and gone and crash
                outcomes.append((died, f"{which}: exit {c.rc}, borrower gone {gone}, Xen's reason logged {crash}"))
        return all(ok for ok, _ in outcomes), "; ".join(detail for _, detail in outcomes)

    def end_destroyed() -> Outcome:
        """A35 F1: after the reads, collect destroyed each throwaway qube by its domid only while XenStore still named it
        so (end-<role>-name, exit 0, then end-<role>-destroy, exit 0); `gone`, its last `xl list` after them, lists
        neither domid and no dying domain (a lent leaf or any reference left would keep the dead lender dying)"""
        qube = borrower(DRIVER_LENDER)[0]
        problems, after = [], rec(f"{DRIVER_LENDER}/vcpu-list", ["xl", "vcpu-list", qube], rcs=(0, 1)).t1
        for role, (qube, dom) in (("borrower", borrower(DRIVER_LENDER)), ("lender", lender_domain())):
            name = rec(f"{DRIVER_LENDER}/end-{role}-name", ["xenstore-read", f"/local/domain/{dom}/name"], rcs=(0, 1))
            named = name.rc == 0 and name.out == f"{qube}\n"
            if name.t0 < after:
                problems.append(f"{role} name read before the vCPU listing")
            if data.exists(f"{DRIVER_LENDER}/end-{role}-destroy.cmd.json"):
                kill = rec(f"{DRIVER_LENDER}/end-{role}-destroy", ["xl", "destroy", str(dom)])
                if not named or kill.t0 < name.t1:
                    problems.append(f"d{dom} destroyed while XenStore named it {name.out.strip()!r}, not {qube}")
                after = max(after, kill.t1)
            elif named:
                problems.append(f"{qube} d{dom} still named so, and not destroyed")
            after = max(after, name.t1)
        listing, rows = xl_list(f"{DRIVER_LENDER}/gone")
        left = sorted({borrower(DRIVER_LENDER)[1], lender_domain()[1]} & rows.keys())
        dying = [f"d{dom}" for dom, row in sorted(rows.items()) if row["state"].endswith("d")]
        ok = not problems and not left and not dying and listing.t0 >= after
        return ok, f"{problems or 'destroys bound to their names'}; listed {left}, dying {dying}"

    def free_memory() -> Outcome:
        """A34: once S10's borrowers had stopped, Xen's free memory (`xl info`) was its baseline from before S10 changed
        anything, within FREE_MEMORY_SLACK_MIB, with the same domains holding the same memory (`xl list`) at both
        readings; otherwise qmemman moved memory meanwhile, and the readings say nothing"""
        free = {w: info_mib(state("xl-info", ["xl", "info"], w).out, "free_memory") for w in ("before", "after")}
        held = {w: sorted((r["name"], r["mem"]) for r in xl_rows(state("xl-list", ["xl", "list"], w).out).values())
                for w in ("before", "after")}
        same = held["before"] == held["after"] and any(name == "Domain-0" for name, _ in held["before"])
        ok = same and abs(free["after"] - free["before"]) <= FREE_MEMORY_SLACK_MIB
        moved = sorted(set(held["before"]) ^ set(held["after"]))
        return ok, (f"Xen free memory {free['before']} -> {free['after']} MiB (slack {FREE_MEMORY_SLACK_MIB} MiB); domains "
                    f"and their memory {'the same' if same else f'differ: {moved[:4]}'}")

    cite = lambda: kunit.cited(data, expect, [kunit.SUITE])   # noqa: E731

    bound_borrower_checks(rep, data)
    probe_only_check(rep, data, lambda: [f"{r}/probe" for r in races if r != DRIVER_LENDER]   # A33: read in the check
                     + (["reuse/old-probe", "reuse/new-probe"] if reusing() else []))
    for race in races:
        rep.check(f"{race}-under-load", lambda r=race: under_load(r))
        rep.check(f"{race}-teardown", lambda r=race: teardown(r))
        rep.check(f"{race}-no-surviving-leaf", lambda r=race: lending.refs_balanced(xen(r)))
        rep.check(f"{race}-faults-completed", lambda r=race: faults_done(r))
        rep.check(f"{race}-no-events-after-close", lambda r=race: after_close(r))
        if race not in DEATHS:
            rep.check(f"{race}-no-paused-vcpu", lambda r=race: vcpus(r))
    if DRIVER_LENDER in races:   # A34, A35
        rep.check("lender-death-set-target-only", set_target_only)
        rep.check("lender-death-throwaway-names", throwaway_names)
        rep.check("lender-death-set-target", set_target)
        rep.check("lender-death-lender-prefs", lender_prefs)
        rep.check("lender-death-kernel-prefs", kernel_prefs)
        rep.check("lender-death-vcpu-reads", vcpu_reads)
        rep.check("lender-death-no-paused-vcpu", lambda: vcpus(DRIVER_LENDER))
        rep.check("lender-death-destroyed", end_destroyed)
        rep.check("lender-death-free-memory", free_memory)
    def unless_skipped(fn):
        """T7 (diag5): collect's note that the XID could not be reused in this boot fails the part's checks by name.
        A33: with the context's exact declaration that the part cannot apply on this target each check ends not
        applicable (S10_REUSE_NA), unless the records show a request for an explicit domid, which must never run there;
        another declaration fails them, and so does a run without the part and without the declaration."""
        def judge() -> Outcome:
            declared = reuse_declared()
            if declared is not None:
                if declared != REUSE_NOT_APPLICABLE:
                    return False, f"reuse_xid {declared!r} is not the declaration {REUSE_NOT_APPLICABLE!r}"
                asked = domid_requests()
                if asked:
                    return False, f"declared {REUSE_NOT_APPLICABLE!r}, but records ask for a domid: {asked[:4]}"
                raise NotApplicable(S10_REUSE_NA)
            if data.exists("reuse/skipped"):
                return False, f"the XID reuse part did not run: {data.text('reuse/skipped').strip()}"
            return fn()
        return judge

    if flags.get("reuse_xid"):
        rep.check("stale-handle-rejected", unless_skipped(stale))
        rep.check("reuse-domid-held", unless_skipped(domid_held))
        rep.check("reuse-same-xid", unless_skipped(reuse_xid))
        rep.check("new-incarnation-intact", unless_skipped(intact))
        if all(c.get("state") == NA for c in rep.checks if c["id"] in REUSE_PART):     # A33: the part's one line
            rep.notes.append(("N/A", f"xid-reuse: {S10_REUSE_NA}"))
    rep.check("back-to-baseline", baseline)
    rep.check("workers-gone", workers)
    rep.check("privcmd-counters", counters)              # A26, F7 (qa round 4)
    rep.check("privcmd-kunit-suite", kunit_suite)       # A26: supplementary
    rep.publish("teardown.json", json.dumps({c["id"]: {"ok": c["ok"], "detail": c["detail"]} for c in rep.checks}, indent=1) + "\n")


#: A34: an imported record's step log (the s10-lender harness's dom0-out/steps.jsonl) and its XID reuse scenario; the
#: harness mirrors lend-qa's reuse part and stale_commands (collectors/isolation.py)
IMPORT_STEPS, IMPORT_SCENARIO = "dom0-out/steps.jsonl", "xid-reuse"
#: A35 F3: of the stale commands, slot-add (a lending-handle operation) must fail; foreign-map uses the privcmd descriptor,
#: so only its frame_err at the old window's address is judged (old-window-frame-einval), and its rc is information
STALE_KINDS, STALE_MUST_FAIL = ("slot-del", "slot-add", "punch", "foreign-map"), ("slot-add",)
FOREIGN = re.compile(r"\bgfn=(0x[0-9a-f]+)\b.*?\brc=(-?\d+)\b.*?\bframe_err=(-?\d+)\b")
EEXIST_REFUSAL = re.compile(r"\bDomain (\d+):domain creation fail: File exists$", re.M)
#: A35 F6: Xen's lending reason lines (RAW-FORMAT.md 2.4, and the lender-death reasons of A34), in the record's
#: dom0-out/xl-dmesg.txt and serial.log; serial.log interleaves them with the harness's `S10REC <step>` lines
REASON = re.compile(r"^\(XEN\) (?:\[[^\]]*\] )?.*?\bd(\d+)v\d+\b.*\b(?:lent gpa|window went)\b.*$")
STEP_MARK = "S10REC "
CREATED = re.compile(r"^CREATED domid=(\d+) want=(\d+)", re.M)
CREATE_FAILED = re.compile(r"^CREATE_FAILED want=\d+ rc=-?\d+$", re.M)
BAD_PAGES = re.compile(r"^CHECK .*\bbad=(-?\d+)")
FREE_MEMORY = re.compile(r"^free_memory\s*:\s*(\d+)$", re.M)
SHA256 = re.compile(r"[0-9a-f]{64}")


def verify_imported(data: CaseData, rep: Report, block) -> None:
    """A34: the XID reuse part judged on a record collected outside lend-qa, which reaches guests only through qvm-run:
    invocation.json's `import` block names the record (private/import/records/<record>/) and pins the SHA-256 of the
    harness's out/SHA256SUMS (private/import/SHA256SUMS), and the verdict line says so. The checks are the reuse part's
    own, judged on the record's step log; it holds no Xen or Linux trace, so what those show is not judged here."""
    named = isinstance(block, dict) and isinstance(block.get("record"), str) and re.fullmatch(r"[\w.-]+", block["record"]) \
        and isinstance(block.get("sha256sums"), str) and SHA256.fullmatch(block["sha256sums"])
    record, pinned = (block["record"], block["sha256sums"]) if named else ("?", "?")
    base = f"import/records/{record}"
    rep.verdict_note = (f"imported record {record} (out/SHA256SUMS sha256 {pinned}): lending handles (lend file "
                        "descriptors, windows and slots), collected outside lend-qa")     # A35 F3

    def cmd(step: dict) -> str:
        return str(step.get("cmd", ""))

    def stale_kind(step: dict, lender) -> str | None:
        words = cmd(step).split()
        return words[0] if step.get("where") == lender and words and words[0] in STALE_KINDS else None

    def bad_pages(step: dict | None) -> list[int]:
        return [int(m.group(1)) for line in (step or {}).get("lines", []) if (m := BAD_PAGES.match(str(line)))]

    @data.memo
    def steps() -> list[dict]:
        """The record's step log, one JSON object per line"""
        lines = [line for line in data.text(f"{base}/{IMPORT_STEPS}").splitlines() if line.strip()]
        try:
            parsed = [json.loads(line) for line in lines]
        except json.JSONDecodeError as exc:
            raise Unparseable(f"{base}/{IMPORT_STEPS}: {exc}") from exc
        if not parsed or not all(isinstance(step, dict) for step in parsed):
            raise Unparseable(f"{base}/{IMPORT_STEPS}: no step objects")
        return [{**step, "_line": n} for n, step in enumerate(parsed, 1)]

    @data.memo
    def reuse() -> dict:
        """The XID reuse scenario's steps, its borrower and old XID, and where its parts begin: the old instance's
        destroy, the stale lender's close-lending, the first request that created a domain after it, and the fresh
        lender's OPEN"""
        part = [step for step in steps() if step.get("scenario") == IMPORT_SCENARIO]

        def first(test, start: int, what: str) -> int:
            found = next((k for k in range(start, len(part)) if test(part[k])), None)
            if found is None:
                raise Unbound(f"{base}/{IMPORT_STEPS}: no {what} in the {IMPORT_SCENARIO} scenario")
            return found

        listed = part[first(lambda s: cmd(s).startswith("xl domid ") and s.get("rc") == 0, 0, "`xl domid` with exit 0")]
        qube, old = cmd(listed).split()[2], int_any(listed.get("out", ""))
        destroy = first(lambda s: cmd(s) == f"xl destroy {qube}" and s.get("rc") == 0, 0, f"`xl destroy {qube}`")
        opened = first(lambda s: cmd(s).startswith("open ") and s.get("result") == "ok", 0, "lender OPEN")
        stale = part[opened].get("where")
        closed = first(lambda s: s.get("where") == stale and cmd(s) == "close-lending" and s.get("result") == "ok",
                       destroy + 1, "close-lending of the stale lender after the destroy")
        made = first(lambda s: s.get("rc") == 0 and CREATED.search(str(s.get("out", ""))), closed + 1,
                     "request that created a domain after the stale lender's close")
        fresh = first(lambda s: cmd(s).startswith("open ") and s.get("result") == "ok", made + 1, "lender OPEN after it")
        return {"part": part, "qube": qube, "old": old, "destroy": destroy, "stale": stale, "closed": closed, "made": made,
                "fresh": fresh, "opened": opened}

    def integrity() -> Outcome:
        """The import block names the record and pins out/SHA256SUMS by its SHA-256, which is that file's; each file of
        the record has its line there with its SHA-256, and no line names a file the record lacks"""
        if not named:
            return False, f"invocation.json's import block {block!r} names no record and SHA-256"
        sums = data.bytes("import/SHA256SUMS")
        own, prefix = hashlib.sha256(sums).hexdigest(), f"./records/{record}/"
        listed = {path[len(prefix):]: digest for digest, path in (line.split(None, 1) for line in
                  sums.decode("utf-8", "replace").splitlines() if len(line.split(None, 1)) == 2) if path.startswith(prefix)}
        root = data.private / base
        present = sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()) if root.is_dir() else []
        wrong = [f for f in present if f in listed and hashlib.sha256(data.bytes(f"{base}/{f}")).hexdigest() != listed[f]]
        unlisted, absent = [f for f in present if f not in listed], [f for f in listed if f not in present]
        problems = [p for p, bad in (
            (f"out/SHA256SUMS has sha256 {own}, not the pinned one", own != pinned),
            (f"{len(wrong)} record files differ from their SHA256SUMS lines: {wrong[:3]}", bool(wrong)),
            (f"files without a line {unlisted[:3]}, lines without a file {absent[:3]}", bool(unlisted or absent or not listed)),
        ) if bad]
        return not problems, f"{record}: {len(listed)} files listed, {len(present)} present; {problems or 'all match'}"

    def stale_part(part: str, window: list[dict], lender) -> list[str]:
        """A25: every stale command kind was sent in the window by the stale lender; slot-add and foreign-map failed"""
        sent = [(stale_kind(s, lender), s) for s in window if stale_kind(s, lender)]
        missing = [k for k in STALE_KINDS if k not in {kind for kind, _ in sent}]
        took = [cmd(s) for kind, s in sent if kind in STALE_MUST_FAIL and s.get("result") != "error"]
        return ([f"{part}: not sent {missing}"] if missing else []) + [f"{part}: stale `{t}` succeeded" for t in took]

    @data.memo
    def reasons() -> list[str]:
        """A35 F6: Xen's lending reason lines that name the reused domid during the XID reuse scenario: in serial.log
        between the scenario's first and last `S10REC` step lines, and in xl-dmesg.txt, which has no step lines and
        so is bound by that domid alone (the reuse borrower's in this record)"""
        old, rows, found = reuse()["old"], steps(), []
        # the k-th `S10REC` line is the k-th step (the console may cut a long one, so its JSON is not read)
        marks = [k for k, line in enumerate(serial()) if line.startswith(STEP_MARK)]
        if len(marks) != len(rows):
            raise Unbound(f"{base}/serial.log has {len(marks)} {STEP_MARK.strip()} lines for {len(rows)} steps")
        span = [marks[k] for k, step in enumerate(rows) if step.get("scenario") == IMPORT_SCENARIO]
        for source, lines in (("serial.log", serial()[span[0]:span[-1] + 1]), ("xl-dmesg.txt", dmesg())):
            found += [f"{source}: {line}" for line in lines if (m := REASON.match(line)) and int(m.group(1)) == old]
        return found

    def serial() -> list[str]:
        return [line.rstrip("\r") for line in data.text(f"{base}/serial.log").split("\n")]

    def dmesg() -> list[str]:
        """dom0-out/xl-dmesg.txt, Xen's log without step lines, bound to the reuse by its lines of the reused domid's
        vCPUs: without them it would not cover the scenario"""
        lines, old = [line.rstrip("\r") for line in data.text(f"{base}/dom0-out/xl-dmesg.txt").split("\n")], reuse()["old"]
        if not any(re.search(rf"\bd{old}v\d+\b", line) for line in lines if line.startswith("(XEN)")):
            raise Unbound(f"{base}/dom0-out/xl-dmesg.txt has no Xen line of d{old}'s vCPUs, so it does not cover the reuse")
        return lines

    def stale() -> Outcome:
        """A25 on the record: the stale lender (the one that opened the old instance's window) sent each stale command on
        the dead window, after the destroy and before its close-lending, and again after the old XID was recreated; each
        stale slot-add failed; the recreated instance's guest, checked after them, reads its data; and Xen logged no
        lending reason line for the reused domid during the scenario (A35 F6)"""
        s = reuse()
        part, lender = s["part"], s["stale"]
        after = part[s["made"] + 1:]
        last = max((k for k, step in enumerate(after) if stale_kind(step, lender)), default=None)
        checked = next((step for step in after[last + 1:] if cmd(step).startswith("lend-guest check") and step.get("rc") == 0),
                       None) if last is not None else None
        bad = bad_pages(checked)
        problems = stale_part("dead window", part[s["destroy"] + 1:s["closed"]], lender) \
            + stale_part("reused XID", after, lender) \
            + ([] if bad and not any(bad) else [f"guest-after: CHECK bad pages {bad or 'none'}"]) \
            + [f"Xen reason line {line}" for line in reasons()]
        return not problems, f"stale commands {problems[:3] or 'as required'}; the guest after them: bad pages {bad}"

    def open_eexist() -> Outcome:
        """A35 F3: while the stale lender's lending fd was open, each request for the old XID was refused with EEXIST
        (libxl: `Domain <old>:domain creation fail: File exists`), and there was one"""
        s = reuse()
        asked = [step for step in s["part"][s["destroy"] + 1:s["closed"]]
                 if CREATED.search(str(step.get("out", ""))) or CREATE_FAILED.search(str(step.get("out", "")))]
        eexist = [step for step in asked if s["old"] in map(int, EEXIST_REFUSAL.findall(str(step.get("out", ""))))]
        ok = bool(asked) and len(eexist) == len(asked)
        return ok, f"{len(asked)} requests for d{s['old']} while the lending fd was open, {len(eexist)} refused with EEXIST"

    def closed_ebadf() -> Outcome:
        """A35 F3: after the stale lender's close-lending, each of its lending-handle commands (slot-del, slot-add) failed
        with EBADF, and it sent both"""
        s = reuse()
        sent = [step for step in s["part"][s["closed"] + 1:] if stale_kind(step, s["stale"]) in ("slot-del", "slot-add")]
        ebadf = [step for step in sent if step.get("result") == "error" and "errno=EBADF" in str(step.get("reply", ""))]
        ok = {stale_kind(step, s["stale"]) for step in sent} == {"slot-del", "slot-add"} and len(ebadf) == len(sent)
        return ok, f"{len(sent)} lending-handle commands after the close, {len(ebadf)} failed with EBADF"

    def frame_einval() -> Outcome:
        """A35 F3: each stale foreign map at the old window's first GFN got frame_err -22. Its rc is the restricted privcmd
        descriptor's, bound to a domid number (pre-existing upstream behaviour): reported as information, never judged"""
        s = reuse()
        first = re.search(r"\bfirst_gfn=(0x[0-9a-f]+)", str(s["part"][s["opened"]].get("reply", "")))
        maps = [(step["_line"], *(m.groups() if (m := FOREIGN.search(str(step.get("reply", "")))) else (None, None, None)))
                for step in s["part"] if stale_kind(step, s["stale"]) == "foreign-map"]
        info = "; ".join(f"steps.jsonl line {n}: rc={rc} frame_err={err}" for n, _, rc, err in maps)
        rep.notes.append(("INFO", f"restricted privcmd descriptor, information only: {info}"))
        ok = first is not None and bool(maps) and all(gfn == first.group(1) and err == "-22" for _line, gfn, _rc, err in maps)
        return ok, f"stale foreign maps at the old window {first.group(1) if first else None}: {[(g, e) for _, g, _, e in maps]}"

    def held() -> Outcome:
        """While the stale lender's lending fd was open the old domain stayed dying, and no request for its XID created a
        domain then; after the close an `xl list` before the recreate no longer lists it"""
        s = reuse()
        part, old = s["part"], s["old"]
        window = part[s["destroy"] + 1:s["closed"]]
        listings = [xl_rows(str(step.get("out", ""))) for step in window if cmd(step) == "xl list" and step.get("rc") == 0]
        dying = any(rows.get(old, {}).get("state", "").endswith("d") for rows in listings)
        early = [cmd(step) for step in window if CREATED.search(str(step.get("out", "")))]
        refused = [cmd(step) for step in window if CREATE_FAILED.search(str(step.get("out", "")))]
        gone = any(old not in xl_rows(str(step.get("out", ""))) for step in part[s["closed"] + 1:s["made"]]
                   if cmd(step) == "xl list" and step.get("rc") == 0)
        ok = dying and not early and gone
        return ok, (f"d{old} while the stale fd was open: {'dying' if dying else 'not listed dying'}, requests for it "
                    f"refused {len(refused)}, created {early}; after the close: {'gone' if gone else 'still listed'}")

    def same() -> Outcome:
        """The first request that created a domain after the stale lender's close recreated the old XID (CREATED
        domid=<old> want=<old>), and the fresh lender's OPEN names it"""
        s = reuse()
        created = [(int(n), int(w)) for n, w in CREATED.findall(str(s["part"][s["made"]].get("out", "")))]
        reply = str(s["part"][s["fresh"]].get("reply", ""))
        opened = re.search(r"\bdom=(\d+)", reply)
        ok = created == [(s["old"], s["old"])] and opened is not None and int(opened.group(1)) == s["old"]
        return ok, f"recreated {created} for d{s['old']}; the fresh lender's {reply!r}"

    def intact() -> Outcome:
        """The recreated instance's guest reads the fresh lender's data before the stale commands (CHECK bad=0), and the
        fresh lender's close-lending succeeds"""
        s = reuse()
        after = s["part"][s["fresh"] + 1:]
        first_stale = next((k for k, step in enumerate(after) if stale_kind(step, s["stale"])), len(after))
        bad = bad_pages(next((step for step in after[:first_stale] if cmd(step).startswith("lend-guest check")
                              and step.get("rc") == 0), None))
        lender = s["part"][s["fresh"]].get("where")
        closed = any(step.get("where") == lender and cmd(step) == "close-lending" and step.get("result") == "ok"
                     for step in after)
        return bool(bad) and not any(bad) and closed, f"guest-check bad pages {bad}; fresh close-lending ok {closed}"

    def baseline() -> Outcome:
        """At the record's end no domain is dying (its last `xl list` and its last count of (null) rows), and Xen's free
        memory equals that of the record's first `xl info`"""
        every = steps()
        infos = [s for s in every if cmd(s).startswith("xl info") and FREE_MEMORY.search(str(s.get("out", "")))]
        lists = [s for s in every if cmd(s) == "xl list" and s.get("rc") == 0]
        counts = [s for s in every if "(null)" in cmd(s) and cmd(s).endswith("wc -l") and s.get("rc") == 0]
        if not infos or not lists or not counts:
            raise Unbound(f"{base}/{IMPORT_STEPS}: {len(infos)} xl info, {len(lists)} xl list, {len(counts)} dying counts")
        rows = xl_rows(str(lists[-1].get("out", "")))
        dying = [f"d{d}" for d, row in sorted(rows.items()) if row["state"].endswith("d") or row["name"] == "(null)"]
        left = str(counts[-1].get("out", "")).strip()
        before, after = (int(FREE_MEMORY.search(str(infos[k]["out"])).group(1)) for k in (0, -1))
        ok = not dying and left == "0" and before == after
        return ok, f"at the end: dying {dying}, (null) rows {left}; free memory {before} MB -> {after} MB"

    rep.check("imported-record", integrity)
    rep.check("stale-handle-rejected", stale)
    rep.check("reuse-domid-held", held)
    rep.check("lend-handle-open-eexist", open_eexist)          # A35 F3
    rep.check("lend-handle-closed-ebadf", closed_ebadf)
    rep.check("old-window-frame-einval", frame_einval)
    rep.check("reuse-same-xid", same)
    rep.check("new-incarnation-intact", intact)
    rep.check("back-to-baseline", baseline)
