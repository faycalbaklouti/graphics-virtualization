"""S10: teardown races leave nothing behind, and a reused XID gets a clean new incarnation."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from .. import common, ftrace, kunit, lending, xentrace
from ..common import (ACCESS, BORROWER_ABLATION_EXEMPT, LENDER_PREFS, QUBE_KERNELS, SET_TARGET_HELPER,
                      bound_borrower_checks, brief, guest_args, helper_ops, int_any, probe_only_check, trace_coverage,
                      records, traced_text)
from ..common import xen as xen_trace
from ..flags import csv
from ..probelines import first, parse, session_out
from ..raw import CaseData, Cmd, Unbound, Unparseable
from ..verdict import NA, NOT_APPLICABLE, S10_IMPORT_NA, S10_REUSE_NA, NotApplicable, Outcome, Report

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
#: C6 (qa round 6): collect's listings of a stopped instance's units, after the stop and while it ran, then the units'
#: names; and of every thread with its systemd unit (collectors/isolation.py stopped_units, running_units)
UNITS_SHOW = ["systemctl", "show", "-p", "Id", "-p", "ActiveState", "-p", "ControlGroup"]
UNITS_START = ["systemctl", "show", "-p", "Id", "-p", "LoadState", "-p", "ActiveState", "-p", "InvocationID", "-p",
               "ControlGroup"]
THREADS = ["ps", "-e", "-L", "-o", "pid=,lwp=,unit=,comm="]
#: R6-R69 (qa round 6): collect lists a stopped domain's units (`systemctl show` only: it never stops one itself) 1 s
#: apart until each is inactive or failed with no control group, at most this many times: a stopped instance's named
#: units (`<sub>/units-<n>`), and after end_borrowers every `*@<xid>.service` unit of every S10 domain that ran
#: (`end/domain-units-<n>`)
UNITS_GONE_READS = 60
#: R6-R69: then it reads xen_privcmd's refcnt every SETTLE_S s (`end/refcnt-<n>`) until two reads in a row give
#: refcnt-before's count, at most this many times: a domain's start and teardown move the count a lot
REFCNT_READS = 300
#: R6-R69: each process with dom0's /dev/xen/privcmd (or xenfs's /proc/xen/privcmd) open, as `pid=<pid> unit=<unit>
#: comm=<name> fds=<how many>`, then END; read-only (baseline/privcmd-holders-before and -after, end/privcmd-holders)
PRIVCMD_HOLDERS = ["sh", "-c", "cd /proc || exit 1; for p in [0-9]*; do n=$(ls -l \"$p/fd\" 2>/dev/null | grep -c -e "
                   "' -> /dev/xen/privcmd$' -e ' -> /proc/xen/privcmd$'); [ \"$n\" -gt 0 ] 2>/dev/null || continue; "
                   "echo \"pid=$p unit=$(ps -o unit= -p \"$p\" | tr -d ' ') comm=$(tr -d ' \\n' < \"$p/comm\" 2>/dev/null) "
                   "fds=$n\"; done; echo END"]
#: D2 (qa round 5): the sub-runs whose borrower's `xl domid` and lender session are not <sub>/window-xid and <sub>/probe
XID_OBS = {"reuse/old": "reuse/old-window-xid", "reuse": "reuse/new-window-xid"}
PROBE_OBS = {"reuse/old": "reuse/old-probe", "reuse": "reuse/new-probe"}
#: the race whose lender runs in the driver domain: dom0's tracefs sees none of its privcmd events
DRIVER_LENDER = "lender-death"
#: R6-R66 (qa round 6): the vCPUs of the five races' throwaways other than lender-death's (A35 F4: 2), one pinned thread of
#: `lend-guest run ... sliced` on each, sweeping its own slice of the window
RACE_VCPUS = 4
#: R6-R47, R6-R56 (qa round 6): Xen's reasons for crashing a borrower whose access fell in a lent window that Xen did not
#: serve (mem_lending_npf), each with its kind in gone_lines and the races whose borrower may end with it, bound to the
#: race (window_crashes): an access retried after its window went, in a plain race and, R6-R81 (qa round 6), in
#: lender-death, whose borrower crashes so at its next access once the window went; an access to a window that is not
#: LEND_OPEN (being filled or torn down) or whose ioreq server is disabled, in the races that close the window
WINDOW_CRASHES = {"retried after its window went": ("retried", ("del", "munmap", "exec", "close", DRIVER_LENDER)),
                  "window not open": ("not-open", ("close", DRIVER_LENDER))}
#: Survivors (qa round 6, review 5p F1): Xen's crash records for a borrower, each as Xen's vsprintf renders it (%#
#: drops the 0x of a zero value; the doubled braces survive str.format). The lending series' lines: 0007 (R4.3 1306)
#: "lent gpa %#"PRIpaddr" %s: lender replied %#"PRIx64"%s, crashing domain" (x86 PRIpaddr 016lx, so a zero gpa is 16
#: zeros; " after the window closed" for a RETRY that came after its window closed) and "lent gfn %#lx %s: %s, crashing
#: domain" with any reason, a later Xen's too; 0003 (1302) "%pd: page table walk through lent gfn %#"PRI_gfn (05lx);
#: 0005 (1304) "%pd: lending window %#lx: revoking gfns %#lx-%#lx failed". And Xen's own report of a domain's first
#: crash, whatever its cause (common/domain.c __domain_crash), the only record of a crash through the generic NPF error
#: path. A superset of common.CRASH and of every gone_lines line: R6-R81's gate takes each form as the borrower's crash
#: and only rejects, while fail_closed (CRASH) and the gone branch (gone_lines) keep what they bind
GATE_GPA = (r"\bd{dom}v\d+ lent gpa (?:0x[0-9a-f]+|0{{16}}) (?:read|write): lender replied (?:0x[0-9a-f]+|0)"
            r"(?: after the window closed)?, crashing domain")
GATE_GFN = r"\bd{dom}v\d+ lent gfn (?:0x[0-9a-f]+|0) (?:fetch|read|write): [a-z ]+, crashing domain"
GATE_WALK = r"\bd{dom}: page table walk through lent gfn (?:0x[0-9a-f]+|0{{5}})"
GATE_REVOKE = r"\bd{dom}: lending window (?:0x[0-9a-f]+|0): revoking gfns (?:0x[0-9a-f]+|0)-(?:0x[0-9a-f]+|0) failed"
GATE_REPORT = r"\bDomain {dom} (?:\(vcpu#\d+\) crashed|reported crashed by domain \d+) on cpu#\d+:"
GATE_CRASH = "|".join((GATE_GPA, GATE_GFN, GATE_WALK, GATE_REVOKE, GATE_REPORT))


def crashed(dmesg: str, dom: int) -> bool:
    """Survivors (qa round 6): Xen logged a crash record for dom in any of its forms (GATE_CRASH)"""
    return common.crashed(dmesg, dom, GATE_CRASH)


#: Survivors (qa round 6, landing pre-check): Xen's line for a range of a borrower's lending window that the window's
#: teardown could not return to unpopulated space (xen-lending 0004, R4.3 backport 1303: "%pd: lending window gfn %#lx
#: order %u not released: %d", %pd the borrower). <R>-no-surviving-leaf binds it by the domain alone
NOT_RELEASED = r"\bd{dom}: lending window gfn (?:0x[0-9a-f]+|0) order \d+ not released: -?\d+"


#: C2 (qa round 6): a LENDER_GONE line with its domain and vCPU, then the GPA and access of a fault the dead lender
#: failed, or the GFN and access of an access in a window Xen did not serve, and Xen's reason (WINDOW_CRASHES)
GONE_LINE = re.compile(r"\bd(\d+)v(\d+) lent (?:gpa (0x[0-9a-f]+) (read|write): lender replied 0x2|"
                       rf"gfn (0x[0-9a-f]+) (fetch|read|write): ({'|'.join(map(re.escape, WINDOW_CRASHES))})), "
                       r"crashing domain")
#: A33: the context's declaration (reuse_xid) that the XID reuse part cannot apply on this target, and the text the part's
#: checks give then. Qubes' Xen patch 1011 never reuses a domid, and its refusal of a requested one leaks the domctl lock,
#: so nothing may ask Xen for a domid there. The part's checks end not applicable then (L6), with the one reason that
#: verdict.NOT_APPLICABLE registers for them, S10_REUSE_NA.
REUSE_NOT_APPLICABLE = "not-applicable: qubes-patch-1011"
REUSE_PART = tuple(check for (case, check), reason in NOT_APPLICABLE.items() if (case, reason) == ("S10", S10_REUSE_NA))
#: R6-R40 (qa round 6): the dom0 command that prints Xen's free pages and every domain's tot_pages page-exactly, the way
#: qmemman reads them: xc physinfo's free_memory and domain_getinfo's mem_kb are pages times 4 KiB (xen
#: tools/python/xen/lowlevel/xc/xc.c). It prints one `FREE pages=<n>` line, then one `DOM dom=<id> tot_pages=<n>
#: dying=<0|1>` line per domain.
PAGES_ARGV = ["python3", "-c", "import xen.lowlevel.xc\n"
              "x = xen.lowlevel.xc.xc()\n"
              "print(f\"FREE pages={x.physinfo()['free_memory'] // 4}\")\n"
              "for d in x.domain_getinfo(0, 1024):\n"
              "    print(f\"DOM dom={d['domid']} tot_pages={d['mem_kb'] // 4} dying={int(d['dying'])}\")\n"]
#: A34, R6-R18, R6-R40, R6-R64 (qa round 6): once the lender-death part's domains were gone and the page total had
#: settled, the total (Xen's free pages plus every domain's tot_pages) may differ from the settled one before collect
#: started the lender by this many pages (128 KiB). qmemman moves pages between Xen's free pool and the domains, which
#: leaves the total as it was. Xen also grows dom0's own xenheap structures for good (per-vCPU maptrack frames,
#: event-channel and grant-table frames) when dom0's backends first serve new domains on a vCPU. Those pages are in no
#: domain's tot_pages, so a fresh boot can lose a few pages with nothing leaked. The nine control cycles on the R4.3
#: target (amd2, Xen r9) lost none, but they ran in a warm boot (R6-R40b). A lent frame left behind is still caught: a
#: held page reference keeps the dead lender dying (the gone and settle checks), and <race>-no-surviving-leaf,
#: privcmd-counters and the KUnit suite require zero lending leaks. collect and verify refuse a run that lends no more
#: pages than this (R6-R33, R6-R43, R6-R51), so a leak of the whole lent window still fails.
FREE_MEMORY_SLACK_PAGES = 32
#: R6-R18, R6-R40 (qa round 6): collect reads the page total this many seconds apart until two reads in a row agree
SETTLE_S = 1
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
                   **{(check, "[!ir]*", "*"): "the A33 scan of every record for a domid request" for check in REUSE_PART},
                   # R6-R69 (qa round 6): `systemctl show` of `*@<xid>.service` patterns lists only the units still loaded,
                   # and none once all of them stopped and were unloaded: the last listing emptied still shows no unit
                   # running, while a listing before it, which must show one, fails emptied
                   **{(check, "end/domain-units-*", "empty"): "a glob listing of units that all stopped may be empty"
                      for check in ("workers-gone", "back-to-baseline")},
                   # Survivors (qa round 6, landing pre-check): <R>-no-surviving-leaf reads its race's xl dmesg only
                   # for the absence of the borrower's NOT_RELEASED line, so the record emptied (its command, exit
                   # status and times kept) still shows none; removed, failed or another race's, it fails (rec, the
                   # race's window)
                   **{(f"{race}-no-surviving-leaf", f"{race}/xl-dmesg", "empty"): "an emptied xl dmesg holds no line "
                      "that the leaf term rejects" for race in (*TRIGGERS, DRIVER_LENDER)}}


def xl_rows(text: str) -> dict[int, dict]:
    """`xl list` (tools/xl/xl_info.c list_domains): name, ID, Mem, VCPUs, the six state letters r b p s <reason> d."""
    rows = {}
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 6 or not parts[1].isdigit() or not parts[2].isdigit() or len(parts[4]) != 6:
            raise Unparseable(f"xl list row {line!r}")
        rows[int(parts[1])] = {"name": parts[0], "mem": int(parts[2]), "state": parts[4]}
    return rows


def unit_blocks(text: str) -> list[dict[str, str]]:
    """A `systemctl show -p ...` listing: the properties of each unit it lists, in its order"""
    return [dict(line.split("=", 1) for line in block.splitlines() if "=" in line) for block in text.split("\n\n")
            if block.strip()]


def units_running(text: str) -> list[str]:
    """R6-R69 (qa round 6): the units of a UNITS_SHOW listing that are neither inactive nor failed, or keep a control
    group"""
    return [u.get("Id", "?") for u in unit_blocks(text)
            if u.get("ActiveState") not in ("inactive", "failed") or u.get("ControlGroup")]


def info_mib(text: str, key: str) -> int:
    """The one `<key> : <MiB>` line of `xl info`"""
    found = re.findall(rf"^{key}\s*:\s*(\d+)$", text, re.M)
    if len(found) != 1:
        raise Unparseable(f"xl info has {len(found)} {key} lines")
    return int(found[0])


FREE_LINE = re.compile(r"FREE pages=(\d+)")
DOM_LINE = re.compile(r"DOM dom=(\d+) tot_pages=(\d+) dying=([01])")


def page_snapshot(text: str) -> tuple[int, dict[int, int], set[int]]:
    """R6-R40 (qa round 6): PAGES_ARGV's output: Xen's free pages, every domain's tot_pages by domid, and the domains
    dying"""
    lines = text.splitlines()
    free = FREE_LINE.fullmatch(lines[0]) if lines else None
    doms = [DOM_LINE.fullmatch(line) for line in lines[1:]]
    if free is None or not doms or not all(doms):
        raise Unparseable("page snapshot: not a FREE line followed by DOM lines")
    found = {int(m[1]): int(m[2]) for m in doms}
    if len(found) != len(doms):
        raise Unparseable("page snapshot: a domain listed twice")
    return int(free[1]), found, {int(m[1]) for m in doms if m[3] == "1"}


def conserved(before: str, after: str, slack: int) -> tuple[bool, str]:
    """R6-R40 (qa round 6): whether the page total (Xen's free pages plus every domain's tot_pages) of snapshot `after`
    is that of `before` within `slack` pages, with the same domains, Domain-0 among them"""
    (free_b, doms_b, _), (free_a, doms_a, _) = page_snapshot(before), page_snapshot(after)
    total_b, total_a = free_b + sum(doms_b.values()), free_a + sum(doms_a.values())
    same = set(doms_b) == set(doms_a) and 0 in doms_b
    ok = same and abs(total_a - total_b) <= slack
    return ok, (f"page total {total_b} -> {total_a} ({total_a - total_b:+d} pages, slack {slack}); free pages {free_b} "
                f"-> {free_a}; domains {'the same' if same else f'differ: {sorted(set(doms_b) ^ set(doms_a))[:6]}'}")


def qube_kernels(text: str) -> dict[str, str]:
    """QUBE_KERNELS' listing: one `<name>|<kernel>` line per qube"""
    rows = [line.split("|") for line in text.splitlines()]
    if not rows or any(len(row) != 2 or not row[0] for row in rows) or len({row[0] for row in rows}) != len(rows):
        raise Unparseable(f"qvm-ls listing {text[:120]!r}")
    return dict(rows)


class Unjudged:
    """R6-R11 (qa round 6): an imported record's report for the checks of a full S10 run that follow its own. Each one
    the import did not judge ends not applicable (verdict.S10_IMPORT_NA), so none passes and an import's verdict is
    never a full S10 PASS; the teardown races are judged on the target run. The import publishes no teardown.json."""

    def __init__(self, rep: Report):
        self.rep, self.checks, self.notes = rep, rep.checks, rep.notes

    def check(self, check_id: str, fn) -> bool:
        judged = [c["ok"] for c in self.checks if c["id"] == check_id]
        if judged:
            return judged[0]

        def unjudged() -> Outcome:
            raise NotApplicable(S10_IMPORT_NA)
        return self.rep.check(check_id, unjudged)

    def publish(self, name: str, content: str | bytes) -> None:
        pass


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    imported = data.top_json("invocation.json").get("import")   # A34: read where cli.judge reads it, before any check
    if imported is not None:
        verify_imported(data, rep, imported)
        rep = Unjudged(rep)   # R6-R11: the full run's checks below that the import did not judge end not applicable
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
        """The race's borrower run bound to it: `lend-guest run <first page> <pages> <threads> <ms>` (R6-R51 (qa round
        6): all four, so a check that reads one finds it), and `sliced` in every race but lender-death (R6-R66), in the
        race's borrower qube, with an exit status that shows it ran (collect's teardown ends it: not 126 or 127)"""
        c, events = data.session(f"{sub}/guest")
        args = guest_args(c, borrower(sub)[0])
        mode = [] if sub == DRIVER_LENDER else ["sliced"]
        if args is None or args[:1] != ["run"] or len(args) != 5 + len(mode) or args[5:] != mode or c.rc in (None, 126, 127):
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
    def context() -> dict:
        """The case's section of the context file as collect read it (private/context.json)"""
        value = data.json("context.json")
        if not isinstance(value, dict):
            raise Unparseable(f"context.json is a {type(value).__name__}, not an object")
        return value

    @data.memo
    def reuse_declared() -> str | None:
        """A33: the run's context's reuse_xid (private/context.json), the declaration that the XID reuse part cannot
        apply on this target, or None; collect writes the context of every run, so a run without it fails here"""
        return context().get("reuse_xid")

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

    @data.memo
    def gone_lines(race: str) -> list[tuple[str, int, int, str]]:
        """C2, R6-R12 (qa round 6): the borrower's LENDER_GONE crash lines in the race's `xl dmesg` (dom0, exit 0): each
        ("failed", vCPU, GFN, access) for a fault the dead lender failed (reply 0x2), or (kind, vCPU, GFN, access) for an
        access in a window Xen did not serve, by Xen's reason (WINDOW_CRASHES: "retried", R6-R56 "not-open")"""
        dom = borrower(race)[1]
        return [("failed", int(m[2]), int(m[3], 16) >> 12, m[4]) if m[3] else (WINDOW_CRASHES[m[7]][0], int(m[2]),
                                                                                 int(m[5], 16), m[6])
                for m in GONE_LINE.finditer(rec(f"{race}/xl-dmesg", ["xl", "dmesg"]).out) if int(m[1]) == dom]

    def window_crashes(race: str) -> list[tuple[str, int, int, str]]:
        """R6-R47, R6-R56 (qa round 6): the borrower's crash lines (gone_lines: its domain) for an access in a window Xen
        did not serve, of a kind the race's borrower may end with (WINDOW_CRASHES), bound to the race: a GFN of the race's
        window (its probe's OPEN), and a time after the race's trigger. The race's Xen trace has the window go (its
        lease's one LEND_CLOSE) only after the first revoke the trigger caused (teardown_begin). R6-R52 (qa round 6): by
        Xen's window lock, not TSC: LEND_CLOSE follows the window's last revoke chunk, so it follows every chunk of the
        window, the trigger's included, once that chunk is in the trace. Xen logs a retried line only once the window is
        gone, so after that LEND_CLOSE. It logs a not-open line while the window exists but is not open or its ioreq
        server is disabled; before the trigger that crash would have ended the borrower, whose death closes its window,
        so the trigger would have found no window to revoke. Either way the line came after the trigger"""
        op = first(session(race)[2], _key="OPEN", result="ok")
        closes = [r for r in xen(race).records if r.name == "CLOSE" and r.lease == lease_of(race)]
        went = teardown_begin(race) is not None and len(closes) == 1
        kinds = {kind for kind, races in WINDOW_CRASHES.values() if race in races}
        return [line for line in gone_lines(race) if line[0] in kinds
                and op["first_gfn"] <= line[2] < op["first_gfn"] + op["nr"] and went]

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

    def before_next_trigger(race: str, c: Cmd) -> bool:
        """Survivors (qa round 6, landing pre-check): `c` was read before the next race's trigger, by the records' own
        trigger times (the live order has lender-death first, the fixtures del first), so that, read after `race`'s own
        trigger, it is the race's own read of a log that every race's run appends to. Review 5r: the next race is one
        the run ran (its race flag, which scopes every other part of S10), and another race triggered at `race`'s own
        time leaves the order open, which fails closed"""
        own = trigger_ns(race)
        nxt = min((t for r in races if r != race and (t := trigger_ns(r)) >= own), default=None)
        return nxt is None or c.t0 < nxt

    def under_load(race: str) -> Outcome:
        """The teardown met a busy borrower: frames were lent and a fault was in flight when the first Xen revoke that
        the trigger caused began, and (R6-R66 (qa round 6)) the run's want threads (2 for lender-death, RACE_VCPUS
        otherwise), one pinned on each vCPU 0..want-1, had each printed its first OBS line before collect triggered it."""
        begin = teardown_begin(race)
        lent, flying = lending.teardown_load(xen(race), begin, race) if begin else (0, [])
        want, out = 2 if race == DRIVER_LENDER else RACE_VCPUS, session_out(guest(race)[1])
        threads = sorted((r.get("id", -1), r.get("cpu", -1), r.get("pinned", -1)) for r in out if r["_key"] == "THREAD")
        first_obs: dict = {}
        for r in out:
            if r["_key"] == "OBS":
                thread = r.get("thread", -1)
                first_obs[thread] = min(r["_ns"], first_obs.get(thread, r["_ns"]))
        pinned = threads == [(i, i, 1) for i in range(want)]
        before = pinned and sorted(first_obs) == list(range(want)) and max(first_obs.values()) < trigger_ns(race)
        busy = lent > 0 and bool(flying)
        return busy and before, (f"{race}: at the teardown {lent} frames lent, {len(flying)} faults in flight"
                                 f"{'' if begin else ' (no Xen revoke that the trigger caused)'}; THREAD lines {threads} "
                                 f"(want {want} pinned threads, one per vCPU), first OBS lines of threads "
                                 f"{sorted(first_obs)}, every thread's before the trigger {before}")

    def completions(race: str) -> dict[int, str | None]:
        """R6-R101, R6-R102 (qa round 6): the reply (xentrace.FAULT_REPLIES) of each completion of the race's faults, by
        request number: lending.completions, which fails as unverifiable unless the race's trace pairs uniquely with
        its lease. A fault without a completion is the faults-completed rule's."""
        done = lending.completions(xen(race), lease_of(race), race)
        return {n: xentrace.FAULT_REPLIES.get(r.fields["reply"]) for n, r in done.items()}

    def crash_of(fault: xentrace.Record, merged: list[xentrace.Record], at: dict[int, int]) -> bool:
        """R6-R19 (qa round 6): a lender-death fault without a completion has its own crash line: the borrower's
        LENDER_GONE line with reply 0x2 naming the fault's vCPU, GFN and access. The crash came after the fault, so that
        line is not one that a traced FAIL completion of an earlier fault with the same vCPU, GFN and access printed (Xen
        prints one for each); and the fault began before the lender's death, at the death's first revoke (teardown_begin).
        R6-R25 (qa round 6): one to one. Each traced FAIL completion printed one crash line of its fault's vCPU, GFN and
        access, which no fault without a completion can take, whenever that completion came; and the fault is the last
        fault of its vCPU, which the crash never ran again. So each vCPU, and with it each crash line, explains one fault
        without a completion at most. R6-R35 (qa round 6): and the borrower is gone (lender-death/vcpu-list exit 1), as
        the crash line says. R6-R37 (qa round 6): the fault is the lender-death window's (its lease), and its access is
        a read or a write (ACCESS). R6-R86 (qa round 6): and vcpu-list and xl-dmesg were read after the death."""
        vcpu, gfn, access = fault.fields["vcpu"], fault.fields["gfn"], ACCESS.get(fault.fields["access"])
        named = [line for line in gone_lines(DRIVER_LENDER)
                 if line[0] == "failed" and line[1] == vcpu and line[2] == gfn and line[3] == access]
        failed = {n for n, reply in completions(DRIVER_LENDER).items() if reply == "FAIL"}   # R6-R101 (qa round 6)
        taken = [r for r in merged if r.name == "FAULT" and r.fields["request"] in failed
                 and (r.fields["vcpu"], r.fields["gfn"], r.fields["access"]) == (vcpu, gfn, fault.fields["access"])]
        # R6-R52 (qa round 6): the vCPU's last fault by request number, which Xen takes from the window's counter
        last = max((r for r in merged if r.name == "FAULT" and r.fields["vcpu"] == vcpu),
                   key=lambda r: r.fields["request"]) is fault
        begin = teardown_begin(DRIVER_LENDER)
        before = begin is not None and at[id(fault)] < at[id(begin)]
        listing = rec(f"{DRIVER_LENDER}/vcpu-list", ["xl", "vcpu-list", borrower(DRIVER_LENDER)[0]], rcs=(0, 1))
        dmesg = rec(f"{DRIVER_LENDER}/xl-dmesg", ["xl", "dmesg"])
        # R6-R86 (qa round 6): the listing that found the borrower gone and the crash line were read after the death
        read_after = min(listing.t0, dmesg.t0) >= trigger_ns(DRIVER_LENDER)
        own = fault.lease == lease_of(DRIVER_LENDER)
        return len(named) > len(taken) and last and before and listing.rc == 1 and own and read_after

    def privcmd_answered(race: str) -> bool:
        """R6-R82 (qa round 6): privcmd replied to every fault Xen sent it in the race: each privcmd_lend_fault of the
        race's Linux trace has a privcmd_lend_reply of its window and request"""
        events = linux(race)
        replied = {(e.fields["window"], e.fields["request"]) for e in events if e.name == "privcmd_lend_reply"}
        return all((e.fields["window"], e.fields["request"]) in replied for e in events
                   if e.name == "privcmd_lend_fault")

    def bystander_of(race: str, fault: xentrace.Record, trace: xentrace.Trace) -> bool:
        """R6-R67 (qa round 6): a plain race's fault left unanswered because Xen crashed its borrower fail-closed for
        another fault. Xen fails the requests in flight when the window goes (ioreq_server_lend_quiesce), but a crashed
        domain's vCPU never picks the reply up, so no LEND_FAULT_DONE is traced. It passes only when the borrower is
        gone (vcpu-list exit 1), vcpu-list and xl-dmesg were read after the trigger, the fault is the last one its vCPU
        made (by request number, which Xen takes from the window's counter when it sends a fault: no clock), and the
        crash is bound to the race: a `lender replied 0x2` line of the borrower names the vCPU, GFN and access of a
        fault of the lease whose LEND_FAULT_DONE has reply 2 (R6-R25's key), or a window crash line is bound to the
        race (window_crashes). R6-R82 (qa round 6): the fault is of the race's lease; the fault answered FAIL is the
        last of its vCPU too, so it is another vCPU's; a window crash line counts only for another vCPU; and the fault
        was not left unanswered while the borrower ran: privcmd replied to every fault Xen sent it, and no vCPU had two
        faults answered RETRY with later request numbers"""
        listing = rec(f"{race}/vcpu-list", ["xl", "vcpu-list", borrower(race)[0]], rcs=(0, 1))
        dmesg = rec(f"{race}/xl-dmesg", ["xl", "dmesg"])
        if listing.rc != 1 or min(listing.t0, dmesg.t0) < trigger_ns(race) or fault.lease != lease_of(race):
            return False
        vcpu, request = fault.fields["vcpu"], fault.fields["request"]
        faults = [r for r in trace.records if r.name == "FAULT" and r.lease == fault.lease]
        last = {r.fields["vcpu"]: r.fields["request"] for r in sorted(faults, key=lambda r: r.fields["request"])}
        if last[vcpu] != request:
            return False
        replies = completions(race)     # R6-R101 (qa round 6)
        retried = Counter(r.fields["vcpu"] for r in faults
                          if r.fields["request"] > request and replies.get(r.fields["request"]) == "RETRY")
        if max(retried.values(), default=0) > 1 or not privcmd_answered(race):
            return False
        failed = {(r.fields["vcpu"], r.fields["gfn"], ACCESS.get(r.fields["access"])) for r in faults
                  if r.fields["request"] == last[r.fields["vcpu"]] and replies.get(r.fields["request"]) == "FAIL"}
        lines = {line[1:] for line in gone_lines(race) if line[0] == "failed"}
        return bool(failed & lines) or any(line[1] != vcpu for line in window_crashes(race))

    def faults_done(race: str) -> Outcome:
        """Every fault is answered, except where the borrower died first (LEND_CLOSE 2): its vCPUs never resume. R6-R19
        (qa round 6): in the lender-death race Xen traces no completion for a fault in flight when the lender died: it
        fails that fault by crashing the borrower (LENDER_GONE, reply 0x2). Such a fault passes with its own crash line
        alone (crash_of); every other fault needs its completion. R6-R67 (qa round 6): in a plain race, a fault left
        unanswered by Xen's fail-closed crash of the borrower for another fault passes when bound to that crash
        (bystander_of), whichever teardown finished first; the LEND_CLOSE 2 exemption stays. R6-R101 (qa round 6):
        only in a trace that pairs its faults and completions uniquely (completions), where pairing them by request
        number, as lending.unanswered_faults does, is exact."""
        trace = xen(race)
        completions(race)
        merged = trace.merged()
        death = {r.lease: i for i, r in enumerate(merged) if r.name == "CLOSE" and r.fields["reason"] == BORROWER_DIED}
        at = {id(r): i for i, r in enumerate(merged)}
        open_ = [f for f in lending.unanswered_faults(trace) if not (f.lease in death and at[id(f)] < death[f.lease])]
        if race == DRIVER_LENDER:
            open_ = [f for f in open_ if not crash_of(f, merged, at)]
        elif race not in DEATHS:
            open_ = [f for f in open_ if not bystander_of(race, f, trace)]
        faults = trace.named("FAULT")     # W4 (qa round 4): a race the borrower never faulted in has nothing to judge
        return bool(faults) and not open_, (f"{race}: {len(open_)} of {len(faults)} LEND_FAULT without LEND_FAULT_DONE "
                                            f"{[r.fields['request'] for r in open_[:5]]}")

    def after_close(race: str) -> Outcome:
        late = lending.events_after_close(xen(race))
        closed = xen(race).named("CLOSE")     # W5 (qa round 4): without a LEND_CLOSE nothing can come after one
        return bool(closed) and not late, f"{race}: {len(closed)} LEND_CLOSE, {len(late)} LEND events after their incarnation's LEND_CLOSE"

    def no_leaf(race: str) -> Outcome:
        """(A26) lending.refs_balanced on the race's Xen trace. Survivors (qa round 6, landing pre-check): and, in a
        race with an xl dmesg (every race but borrower-death), Xen logged no range of the borrower's window that it
        could not release (NOT_RELEASED) in the race's own xl dmesg: read after the race's trigger and before the next
        race's"""
        ok, detail = lending.refs_balanced(xen(race))
        if race not in (*TRIGGERS, DRIVER_LENDER):
            return ok, detail
        dom = borrower(race)[1]
        dmesg = rec(f"{race}/xl-dmesg", ["xl", "dmesg"])
        window = dmesg.t0 >= trigger_ns(race) and before_next_trigger(race, dmesg)
        kept = [line.strip() for line in dmesg.out.splitlines() if re.search(NOT_RELEASED.format(dom=dom), line)]
        return ok and window and not kept, (f"{detail}; xl dmesg read in the race's window {window}, "
                                           f"ranges Xen did not release {kept[:2]}")

    def failed_bound(race: str) -> list[tuple[str, int, int, str]]:
        """R6-R81 (qa round 6): the borrower's `lender replied 0x2` crash lines (gone_lines' "failed") bound to a fault
        of the race's lease with the line's vCPU, GFN and access. In a plain race that fault is the last its vCPU made
        (by request number) and Xen answered it FAIL (LEND_FAULT_DONE reply 2); in lender-death it was in flight (no
        LEND_FAULT_DONE) or answered FAIL. R6-R101 (qa round 6): paired with its completion by number (completions)"""
        trace = xen(race)
        faults = [r for r in trace.records if r.name == "FAULT" and r.lease == lease_of(race)]
        replies = completions(race)
        if race == DRIVER_LENDER:
            bound = [f for f in faults if replies.get(f.fields["request"]) in (None, "FAIL")]
        else:
            last = {f.fields["vcpu"]: f for f in sorted(faults, key=lambda f: f.fields["request"])}
            bound = [f for f in last.values() if replies.get(f.fields["request"]) == "FAIL"]
        keys = {(f.fields["vcpu"], f.fields["gfn"], ACCESS.get(f.fields["access"])) for f in bound}
        return [line for line in gone_lines(race) if line[0] == "failed" and line[1:] in keys]

    def failed_requests(race: str) -> list[int]:
        """The requests of faults of the race's lease that Xen answered FAIL (LEND_FAULT_DONE reply 2). R6-R100,
        R6-R101 (qa round 6): paired with their completions by request number (completions), in a trace that pairs
        uniquely"""
        return sorted(n for n, reply in completions(race).items() if reply == "FAIL")

    def vcpus(race: str) -> Outcome:
        """The race's borrower has no paused vCPU (`xl vcpu-list <qube>`, whose rows count with exit 0), or it is gone
        (xl exits 1) and `xl dmesg` (exit 0) has its fail-closed crash line (D2, qa round 5: both bound to it). C7 (qa
        round 6): both were read after the race's trigger, and every row is the borrower's domid's. R6-R35, R6-R81 (qa
        round 6): in every race, a borrower that Xen logged a crash record for (GATE_CRASH, which takes every gone_lines
        line too) is gone, and its `lender replied 0x2` line counts only when bound to a fault of the race
        (failed_bound). R6-R47, R6-R56 (qa round 6): the gone borrower's crash line may also be one of an access in a
        window Xen did not serve, of a kind the race allows and bound to the race (window_crashes), when vcpu-list exits
        1: a retried access in a plain race or lender-death, an access to a window that is not open in close and
        lender-death. Survivors (qa round 6, landing pre-check): xl dmesg too was read after the trigger, and for a
        listed borrower before the next race's trigger (before_next_trigger), so that it is the race's own record.
        Review 5q F1: and Xen did not close a listed borrower's race window with reason 2, its own teardown"""
        qube, dom = borrower(race)
        listing = rec(f"{race}/vcpu-list", ["xl", "vcpu-list", qube], rcs=(0, 1))
        dmesg = rec(f"{race}/xl-dmesg", ["xl", "dmesg"])
        # Survivors (qa round 6, landing pre-check): xl dmesg too was read after the trigger, in both branches
        after = listing.t0 >= trigger_ns(race) and dmesg.t0 >= trigger_ns(race)
        rows = [l.split() for l in listing.out.splitlines()[1:] if l.strip()] if listing.rc == 0 else []
        paused = [r for r in rows if len(r) >= 5 and "p" in r[4]]
        if listing.rc != 1 and crashed(dmesg.out, dom):
            return False, f"{race}: Xen logged d{dom}'s lending crash, but vcpu-list (exit {listing.rc}) does not find it gone"
        if rows:
            own = all(len(r) >= 5 and r[1] == str(dom) for r in rows)
            # Xen crashes a borrower for a fault it answers FAIL (the lender's reply 2, or in lender-death the quiesce
            # at the lender's death), so a borrower still listed had none (qa round 6, survivors). R6-R81's rule above
            # already failed it for any crash line, so none can bind such a fault here
            # Survivors (qa round 6, landing pre-check): and before the next race's trigger (before_next_trigger), so
            # that it is the race's own xl dmesg and would hold a crash line of the borrower
            after = after and before_next_trigger(race, dmesg)
            failed = failed_requests(race)
            # Review 5q F1: Xen closes a window with reason 2 (LEND_CLOSE_BORROWER) only from the dying borrower's own
            # teardown in domain_kill (xen-lending 0004), so a borrower still listed after it is a stale domain. Every
            # close in the race's own trace precedes the listing: collect stops the race's xentrace run as the race's
            # Phase exits (collectors/isolation.py:387-426), before <race>/vcpu-list runs (:428); lender-death lists
            # later, in after_lender_death (:706). A collector that traced its cleanup would fail a correct borrower
            # here, visibly, and could never pass a dying one
            died = [r for r in xen(race).named("CLOSE")
                    if r.lease == lease_of(race) and r.fields["reason"] == BORROWER_DIED]
            ok = after and own and not paused and not failed and not died
            return ok, (f"{race}: {len(rows)} vCPUs, all of d{dom} {own}, paused {[r[2] for r in paused]}, "
                        f"vcpu-list and xl dmesg read in the race's window {after}, "
                        f"requests answered FAIL {failed[:4]}, "
                        f"window closed by the borrower's own teardown {bool(died)}")
        failed_closed = listing.rc == 1 and bool(failed_bound(race))
        # R6-R47, R6-R56 (qa round 6): or a borrower gone (exit 1) after a window crash line bound to the race
        bound = listing.rc == 1 and bool(window_crashes(race))
        return (failed_closed or bound) and after, (f"{race}: borrower d{dom} gone (vcpu-list exit {listing.rc}), "
                                                    f"fail-closed crash line bound to a fault of the race "
                                                    f"{failed_closed}, a window crash line bound to the race {bound}, "
                                                    f"both read after the trigger {after}")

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

    def polls(prefix: str, argv_ok, named: list[str] | None) -> tuple[list[Cmd], list[str]]:
        """R6-R69 (qa round 6): collect's listings `<prefix>-0`, `<prefix>-1`, ... of units that stop on their own, 1 s
        apart until none runs (units_running): each S10's `systemctl show` for them (argv_ok, so never a stop) in dom0
        with exit 0, each after the one before, at most UNITS_GONE_READS; each lists every unit `named` (a glob may
        match none); each but the last still shows a unit running, as collect goes on at the first that shows none;
        and the last shows none running"""
        got: list[Cmd] = []
        while len(got) <= UNITS_GONE_READS and data.exists(f"{prefix}-{len(got)}.cmd.json"):
            got.append(rec(f"{prefix}-{len(got)}", argv_ok))
        running = [units_running(c.out) for c in got]
        return got, [p for p, bad in (
            (f"no {prefix}-0", not got),
            (f"{len(got)} {prefix} listings, more than {UNITS_GONE_READS}", len(got) > UNITS_GONE_READS),
            (f"{prefix} listings out of order", any(b.t0 < a.t1 for a, b in zip(got, got[1:]))),
            (f"{prefix} listings without each unit they name",
             named is not None and any({u.get("Id") for u in unit_blocks(c.out)} != set(named) for c in got)),
            (f"{prefix} listed on after a listing with no unit running", any(not r for r in running[:-1])),
            (f"units still running at the last {prefix} listing {running[-1][:4] if got else []}", bool(got and running[-1])),
        ) if bad]

    def s10_domains() -> list[int]:
        """R6-R69 (qa round 6): the XID of every S10 domain that ran: each sub-run's borrower, and lender-death's lender"""
        subs = list(races) + (["reuse/old", "reuse"] if reusing() else [])
        return sorted({borrower(s)[1] for s in subs} | ({lender_domain()[1]} if DRIVER_LENDER in races else set()))

    def end_units() -> tuple[list[Cmd], list[str]]:
        """R6-R69 (qa round 6): after end_borrowers, collect's listings of every `*@<xid>.service` unit of every S10
        domain that ran (`end/domain-units-<n>`, polls()), and end/units-left if it gave up"""
        want = [*UNITS_SHOW, *(f"*@{xid}.service" for xid in s10_domains())]
        got, problems = polls("end/domain-units", lambda argv: argv == want, None)
        if data.exists("end/units-left"):
            problems.append(f"collect: {data.text('end/units-left').strip()[:300]}")
        return got, problems

    def refcnt_polls(before: Cmd) -> tuple[list[Cmd], list[str]]:
        """R6-R69 (qa round 6): then collect's reads of xen_privcmd's refcnt (`end/refcnt-<n>`, REFCNT in dom0 with
        exit 0), each after the one before, at most REFCNT_READS, until two in a row SETTLE_S s apart gave refcnt-before's
        count: collect goes on at the first such pair; and end/refcnt-unsettled if it gave up"""
        got: list[Cmd] = []
        while len(got) <= REFCNT_READS and data.exists(f"end/refcnt-{len(got)}.cmd.json"):
            got.append(rec(f"end/refcnt-{len(got)}", REFCNT))
        count = before.out.strip()
        pairs = [n for n in range(1, len(got)) if got[n - 1].out.strip() == got[n].out.strip() == count
                 and got[n].t0 - got[n - 1].t1 >= SETTLE_S * 1_000_000_000]
        problems = [p for p, bad in (
            ("no end/refcnt-0", not got),
            (f"{len(got)} end/refcnt reads, more than {REFCNT_READS}", len(got) > REFCNT_READS),
            ("end/refcnt reads out of order", any(b.t0 < a.t1 for a, b in zip(got, got[1:]))),
            (f"the end/refcnt reads did not stop at the first two in a row, {SETTLE_S} s apart, giving refcnt-before's "
             f"{count!r} (the last {[c.out.strip() for c in got[-3:]]})", pairs[:1] != [len(got) - 1]),
        ) if bad]
        if data.exists("end/refcnt-unsettled"):
            problems.append(f"collect: {data.text('end/refcnt-unsettled').strip()[:400]}")
        return got, problems

    def baseline() -> Outcome:
        """Back to baseline: every window closed (privcmd and Xen), the xen_privcmd module reference count as before,
        no dying domain, and no XenStore node left for an S10 domain that is gone. D2 (qa round 5): each sub-run's
        windows are its own lender's (session) and borrower's (linux, xen), and the gone domains are the XIDs the
        sub-runs' window-xid records and lender-death's lender-xid name. R6-R69 (qa round 6): refcnt-after starts after
        collect's last listing of every S10 domain's units (end_units()) and its last read of the count (refcnt_polls(),
        which stops once the count is back and steady); when the counts differ, the detail names the holders of
        /dev/xen/privcmd that differ between privcmd-holders-before and -after."""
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
        refcnt = {w: rec(f"baseline/refcnt-{w}", REFCNT) for w in ("before", "after")}
        if DRIVER_LENDER in races:   # R6-R18 (qa round 6): with no lender, and once Xen's free memory had come back
            came_back = max(data.clock(f"{DRIVER_LENDER}/free-{x}")[1] for x in "ab")
            if refcnt["before"].t1 > lender_absent().t0 or refcnt["after"].t0 < came_back:
                raise Unbound("baseline/refcnt-before not read before collect started the lender, or refcnt-after before "
                              "Xen's free memory had come back after the lender-death part")
        before, after = (int_any(refcnt[w].out) for w in ("before", "after"))
        # R6-R69 (qa round 6): refcnt-after only once every S10 domain's units stopped and the count was back and steady
        units, waits = end_units()
        reads, unsettled = refcnt_polls(refcnt["before"])
        waits += unsettled
        early = [c.obs for c in units[-1:] + reads[-1:] if refcnt["after"].t0 < c.t1]
        held = ""
        if before != after:   # R6-R69: the holders of /dev/xen/privcmd that differ
            seen = {w: set(data.cmd(f"baseline/privcmd-holders-{w}").out.splitlines()) - {"END"} for w in ("before", "after")
                    if data.exists(f"baseline/privcmd-holders-{w}.cmd.json")}
            held = (f"; /dev/xen/privcmd holders only before {sorted(seen['before'] - seen['after'])[:3]}, only after "
                    f"{sorted(seen['after'] - seen['before'])[:3]}" if len(seen) == 2 else "; no privcmd holders listing")
        listed, nodes = data.cmd("baseline/xl-list"), data.cmd("baseline/xenstore")
        rows = xl_rows(listed.out)
        dying = [f"d{d}" for d, r in sorted(rows.items()) if r["state"].endswith("d")]
        doms = set(s10_domains())
        gone = sorted(doms - set(rows))
        left = [line for line in nodes.out.splitlines() if (m := NODE.match(line)) and int(m.group(1)) in gone]
        # W1 (qa round 4): a failed xl list or xenstore-ls leaves an empty listing, with no dying domain and no node in it
        unseen = listed.rc != 0 or 0 not in rows or nodes.rc != 0 or "0" not in {m.group(1) for line in nodes.out.splitlines() if (m := NODE.match(line))}
        ok = not unclosed and not leases and before == after and not dying and not left and not unseen and not waits \
            and not early
        return ok, (f"privcmd windows not closed {unclosed}; Xen windows not closed {leases}; xen_privcmd refcnt "
                    f"{before} -> {after}{held}; collect's waits before it {waits[:2] or 'ended'}, refcnt-after not after "
                    f"{early}; dying {dying}; XenStore nodes of gone domains {gone}: {left[:3]}; xl list exit "
                    f"{listed.rc} and xenstore-ls exit {nodes.rc}, Domain-0 {'missing from' if unseen else 'in'} both")

    def workers() -> Outcome:
        """A26: every unit of a stopped borrower instance is inactive with no control group, and `ps -L` lists no
        thread of it. F7 (qa round 4): `systemctl show` exits 0 with ActiveState=inactive for a unit that does not exist,
        so each named unit must also have been loaded and started while the instance ran (units-start, recorded before
        collect destroyed it: LoadState=loaded and an InvocationID). F1 (qa round 5): the instance's own WORKER_UNITS, @ its
        XID, are among the units (D1); each unit was active with a control group then; every unit started is listed
        after the stop; units and threads were listed after the destroy ended (for reuse/old, before the XID was reused);
        and no thread of any unit @<XID>.service is left, whatever its name. R6-R69 (qa round 6): collect listed the
        units until they stopped (`<sub>/units-<n>`, polls()), then `<sub>/units`, then the threads; and after
        end_borrowers every `*@<xid>.service` unit of every S10 domain that ran (end_units()) until none ran."""
        problems, subs = [], [s for s in STOPPED if s in races or s == "reuse/old" and reusing()]
        if not subs:      # C6 (qa round 6): nothing stopped, nothing judged
            return False, "no stopped borrower instance in scope (borrower-death, or reuse/old of the XID reuse part)"
        for sub in subs:
            # C6 (qa round 6): collect's commands for them, in dom0 (collectors/isolation.py stopped_units, running_units)
            units, threads = rec(f"{sub}/units", lambda argv: argv[:len(UNITS_SHOW)] == UNITS_SHOW and len(argv) > 8), \
                rec(f"{sub}/threads", THREADS)
            polled, unstopped = polls(f"{sub}/units", lambda argv: argv == units.argv, units.argv[len(UNITS_SHOW):])
            problems += [f"{sub}: {p}" for p in unstopped]
            shown = unit_blocks(units.out)
            xid = borrower(sub)[1]
            listed = {u.get("Id") for u in shown} - {None}
            names = listed | {u.format(xid=xid) for u in WORKER_UNITS}
            start, destroy = rec(f"{sub}/units-start",
                                 lambda argv: argv[:len(UNITS_START)] == UNITS_START and len(argv) > 12), destroyed(sub)
            began = [dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
                     for block in start.out.split("\n\n") if block.strip()]
            loaded = {u.get("Id") for u in began if u.get("LoadState") == "loaded" and INVOCATION.fullmatch(u.get("InvocationID", ""))
                      and u.get("ActiveState") == "active" and u.get("ControlGroup")}
            problems += [f"{sub}: units not loaded and started while it ran {sorted(names - loaded)} (start record exit "
                         f"{start.rc}, before the destroy {start.t1 < destroy.t0})"] \
                if start.rc != 0 or start.t1 >= destroy.t0 or not names <= loaded else []
            live = units_running(units.out)
            left = [line.split()[1] for line in threads.out.splitlines() if len(line.split()) > 2
                    and (line.split()[2] in names or line.split()[2].endswith(f"@{xid}.service"))]
            reused = recreated().t0 if sub == "reuse/old" else None
            late = [c.obs for c in (*polled, units, threads) if c.t0 < destroy.t1 or reused is not None and c.t1 > reused]
            unordered = [c.obs for c, after in ((units, polled[-1:]), (threads, [units])) if any(c.t0 < a.t1 for a in after)]
            problems += [f"{sub}: {p}" for p, bad in ((f"systemctl show exit {units.rc}, ps exit {threads.rc}",
                                                        units.rc != 0 or threads.rc != 0 or not threads.out.strip()),
                                                       (f"units started but not listed after the stop "
                                                        f"{sorted(loaded - listed)}", bool(loaded - listed)),
                                                       (f"{late} not listed between the destroy's end and the XID's reuse",
                                                        bool(late)),
                                                       (f"{unordered} not listed after the units' last listing, threads "
                                                        "after units", bool(unordered)),
                                                       (f"units still running {live}", bool(live)),
                                                       (f"threads left {left[:4]}", bool(left))) if bad]
        problems += end_units()[1]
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
        collect had resolved them from (lender-xid, window-xid). C5 (qa round 6): those are the run's context's qubes
        (private/context.json): its lender_domain, which A34 makes lend-driver, and its borrowers' lender-death qube,
        two different qubes"""
        borrowers = context().get("borrowers")
        want = (context().get("lender_domain"), borrowers.get(DRIVER_LENDER) if isinstance(borrowers, dict) else None)
        found = {role: (qube, dom, rec(f"{DRIVER_LENDER}/{role}-name", ["xenstore-read", f"/local/domain/{dom}/name"]).out)
                 for role, (qube, dom) in (("lender", lender_domain()), ("borrower", borrower(DRIVER_LENDER)))}
        wrong = [f"d{dom} is {got.strip()!r}, not {qube}" for qube, dom, got in found.values() if got != f"{qube}\n"]
        named = (lender_domain()[0], borrower(DRIVER_LENDER)[0]) == want and want[0] == "lend-driver" and want[0] != want[1]
        return not wrong and named, (f"XenStore names {wrong or 'both domids as their throwaway qubes'}; lender-xid and "
                                     f"window-xid name the context's lend-driver lender and lender-death borrower {named}")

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

    @data.memo
    def lender_absent() -> Cmd:
        """R6-R18 (qa round 6): collect's `xl domid` of the context's lender right before qvm-run started it, which found
        no such domain (exit 1)"""
        return rec(f"{DRIVER_LENDER}/lender-absent", ["xl", "domid", context().get("lender_domain")], rcs=(1,))

    @data.memo
    def settled() -> tuple[Cmd, Cmd]:
        """R6-R18, R6-R40 (qa round 6): collect's last two page snapshots once the lender-death part's domains were gone
        (pages-a and pages-b, in time order): both after the last gone listing, at least SETTLE_S s apart, with the same
        page total, R6-R73 (qa round 6): the same domains, and no domain dying"""
        first, last = sorted((rec(f"{DRIVER_LENDER}/pages-{x}", PAGES_ARGV) for x in "ab"), key=lambda c: c.t0)
        if first.t0 < data.clock(f"{DRIVER_LENDER}/gone")[1]:
            raise Unbound(f"{first.obs}: read before the lender-death part's domains were gone")
        if last.t0 - first.t1 < SETTLE_S * 1_000_000_000:
            raise Unbound(f"{last.obs}: read {(last.t0 - first.t1) // 1_000_000} ms after {first.obs}, not {SETTLE_S} s")
        (free_a, doms_a, dying_a), (free_b, doms_b, dying_b) = page_snapshot(first.out), page_snapshot(last.out)
        if dying_a or dying_b:
            raise Unbound(f"{first.obs}, {last.obs}: domains {sorted(dying_a | dying_b)} were dying")
        if set(doms_a) != set(doms_b):   # R6-R73 (qa round 6)
            raise Unbound(f"{first.obs}, {last.obs}: the domains differ: {sorted(set(doms_a) ^ set(doms_b))[:6]}")
        if free_a + sum(doms_a.values()) != free_b + sum(doms_b.values()):
            raise Unbound(f"{first.obs}, {last.obs}: Xen's page total still moved, {free_a + sum(doms_a.values())} -> "
                          f"{free_b + sum(doms_b.values())}")
        return first, last

    @data.memo
    def pages_before() -> Cmd:
        """R6-R40, R6-R64 (qa round 6): collect's last two page snapshots from before the lender started
        (baseline/pages-before-a and pages-before-b, in time order), bound as settled() binds the two after: both after
        lender-absent found no lender and before lender-kallsyms's qvm-run started it, at least SETTLE_S s apart, with the
        same page total, the same domains and no domain dying. The earlier one is the baseline."""
        early, late = sorted((rec(f"baseline/pages-before-{x}", PAGES_ARGV) for x in "ab"), key=lambda c: c.t0)
        if not (lender_absent().t1 <= early.t0 and late.t1 <= data.clock(f"{DRIVER_LENDER}/lender-kallsyms")[0]):
            raise Unbound(f"{early.obs}, {late.obs}: not both read between lender-absent and lender-kallsyms (the "
                          "lender's start)")
        if late.t0 - early.t1 < SETTLE_S * 1_000_000_000:
            raise Unbound(f"{late.obs}: read {(late.t0 - early.t1) // 1_000_000} ms after {early.obs}, not {SETTLE_S} s")
        (free_e, doms_e, dying_e), (free_l, doms_l, dying_l) = page_snapshot(early.out), page_snapshot(late.out)
        if dying_e or dying_l:
            raise Unbound(f"{early.obs}, {late.obs}: domains {sorted(dying_e | dying_l)} were dying")
        if set(doms_e) != set(doms_l):
            raise Unbound(f"{early.obs}, {late.obs}: the domains differ: {sorted(set(doms_e) ^ set(doms_l))[:6]}")
        if free_e + sum(doms_e.values()) != free_l + sum(doms_l.values()):
            raise Unbound(f"{early.obs}, {late.obs}: Xen's page total still moved, {free_e + sum(doms_e.values())} -> "
                          f"{free_l + sum(doms_l.values())}")
        return early

    def state(name: str, argv: list[str], when: str) -> Cmd:
        """A34, R6-R18: a record of lender_state, `before` ended before collect found no lender running (lender-absent)
        and started it, `after` began once the lender-death part's domains were gone (gone)"""
        c = rec(f"baseline/{name}-{when}", argv)
        if not (c.t1 <= lender_absent().t0 if when == "before"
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
        """A35 F4, C2 (qa round 6): what each borrower vCPU met when the lender died. The run has a thread pinned on each
        vCPU, and each touched the window before collect destroyed the lender (an OBS line of thread i, on vCPU i, before
        the trigger: collect waited for both, R6-R17). Each crash line Xen logged for the borrower (LENDER_GONE) is attributed
        to one access: a failed fault (reply 0x2) to a fault in flight when the death's first revoke began (its vCPU, GFN
        and access in the Xen trace); a retried access after the window went to a vCPU whose run touched the window (one
        of the run's pages), or to a read after the death that the crash ended (its vCPU, a GFN it read, a read). Each read
        after the death
        (`lend-guest read 0 <pages> 1 <cpu>` in the borrower, pinned to vCPU 1, then vCPU 0; --no-autostart never starts
        it again, and R6-R68 (qa round 6) -v makes qvm-run say so of a stopped borrower, which -p alone silences) read all ones, or ended in the borrower's crash with a line attributed to that read, or found the
        borrower not started and gone (vcpu-list exit 1) after an attributed crash. Lent data read back (a lent leaf
        left), a read that failed otherwise or never ended (a hang), a crash line no access explains, or a vCPU that never
        touched the window fails. R6-R12 (qa round 6): a read that died is bound to its own crash line, a retried read of
        its vCPU and of one of the run's pages, and to the crash coming after it: the next read found the borrower not
        started, or, for the last read, vcpu-list after it found the borrower gone. R6-R32 (qa round 6): when collect
        stopped because a vCPU's thread never touched the window (touched-timeout), the check fails with that reason.
        R6-R35 (qa round 6): after a failed fault's crash line (reply 0x2), which Xen logs at the death, both reads found
        the borrower not started. R6-R36 (qa round 6): the lines logged before the reads explain a crash only when the
        read on vCPU 1 found the borrower not started; a read that ran in the borrower and died bounds the crash by its
        own end. R6-R56 (qa round 6): among those lines, one of an access to a window that is not open is attributed to
        the race when bound to it as no-paused-vcpu binds it (window_crashes). R6-R86, R6-R91 (qa round 6): a retried
        or not-open line counts only once bound to the race (window_crashes), for the run only on a touched vCPU, one
        of the run's pages and for a read or a write; each vCPU has at most one crash line, a read that died exactly
        one, and xl dmesg was read after the attributed crash."""
        if data.exists(f"{DRIVER_LENDER}/touched-timeout"):
            return False, f"collect stopped before the lender's death: {data.text(f'{DRIVER_LENDER}/touched-timeout').strip()}"
        qube, dom = borrower(DRIVER_LENDER)
        run, events = guest(DRIVER_LENDER)
        out = session_out(events)
        threads = sorted((r.get("id"), r.get("cpu"), r.get("pinned")) for r in out if r["_key"] == "THREAD")
        if threads != [(0, 0, 1), (1, 1, 1)]:
            raise Unbound(f"{DRIVER_LENDER}/guest: THREAD lines {threads}: not one pinned thread on each of vCPU 0 and 1")
        pages, death = int_any(guest_args(run, qube)[2]), destroyed(DRIVER_LENDER)
        first_gfn = first(session(DRIVER_LENDER)[2], _key="OPEN", result="ok")["first_gfn"]
        touched = [v for v in (0, 1) if any(r["_key"] == "OBS" and r.get("thread") == v and r["_ns"] < death.t0 for r in out)]
        listing = rec(f"{DRIVER_LENDER}/vcpu-list", ["xl", "vcpu-list", qube], rcs=(0, 1))
        gone, lines = listing.rc == 1, gone_lines(DRIVER_LENDER)
        dmesg = rec(f"{DRIVER_LENDER}/xl-dmesg", ["xl", "dmesg"])

        def not_started(c: Cmd) -> bool:
            return c.rc == 1 and c.err == f"Qube '{qube}' not started\n" and not c.out
        begin = teardown_begin(DRIVER_LENDER)
        reads = {which: data.cmd(f"{DRIVER_LENDER}/access-{which}") for which in ("other", "faulted")}
        # R6-R36 (qa round 6): the lines logged before the reads (a fault in flight at the death, a retried access of the
        # run, R6-R56: a window-not-open access bound to the race) explain the borrower's crash only when it crashed
        # before the reads: access-other found it not started.
        # Otherwise explained starts empty and crash at None, and a read that ran in the borrower and died ends it (below)
        explained = set()
        if not_started(reads["other"]):
            # R6-R102 (qa round 6): a fault in flight explains a crash line only when its paired completion is FAIL, or
            # it has none: a RETRY resumes the vCPU
            flying = lending.teardown_load(xen(DRIVER_LENDER), begin, DRIVER_LENDER)[1] if begin else []
            replies = completions(DRIVER_LENDER)
            explained = {("failed", f.fields["vcpu"], f.fields["gfn"], ACCESS.get(f.fields["access"])) for f in flying
                         if replies.get(f.fields["request"]) in (None, "FAIL")}
            # R6-R86, R6-R91 (qa round 6): a retried or window-not-open line bound to the race (window_crashes), of a
            # vCPU that touched the window, on one of the run's pages, of a read or a write
            explained |= {line for line in window_crashes(DRIVER_LENDER) if line[1] in touched
                          and first_gfn <= line[2] < first_gfn + pages and line[3] in ("read", "write")}
        after, outcomes = max(death.t1, run.t1), []
        # R6-R26 (qa round 6): the end of the record in which the borrower's attributed crash came: the death's and the
        # run's (`after`) for a logged line attributed to a fault in flight at the death or to a retried access of the
        # run; a read's own end for the line attributed to that read (below)
        crash = after if any(line in explained for line in lines) else None
        for which, cpu in (("other", 1), ("faulted", 0)):
            c = reads[which]
            args = guest_args(c, qube) or []
            if not (c.argv[:7] == ["qvm-run", "-v", "-p", "--no-gui", "--no-autostart", "-u", "root"] and len(args) == 5
                    and args[:4] == ["read", "0", str(pages), "1"] and args[4] == str(cpu) and c.t0 >= after):
                raise Unbound(f"{c.obs}: {c.argv} on {c.where}: not a read of the run's pages pinned to vCPU {cpu} after "
                              "the death")
            after, read = c.t1, parse(c.out, "READ")
            # R6-R12 (qa round 6): a read after the death can only be retried or, R6-R56, meet its window not open
            # (R6-R35 fails a read that ran after a failed line), and the crash came after this read and before the next
            # record: the next read found the borrower not started, or vcpu-list, taken after the last read, found it gone
            ended = not_started(data.cmd(f"{DRIVER_LENDER}/access-faulted")) if which == "other" else gone and listing.t0 >= c.t1
            # R6-R86, R6-R91 (qa round 6): a retried or not-open line only once the window went (window_crashes)
            run_reads = {(cpu, g, "read") for g in range(first_gfn, first_gfn + pages)}
            mine = [line for line in lines if line[1:] in run_reads
                    and line in window_crashes(DRIVER_LENDER)]
            if c.rc is None:
                outcomes.append((False, f"vCPU {cpu}: no end (a hang)"))
            elif read:
                r = read[0]
                ones = c.rc == 0 and len(read) == 1 and (r.get("cpu"), r.get("on"), r.get("pages"), r.get("ones"),
                                                         r.get("lent"), r.get("other")) == (cpu, cpu, pages, pages, 0, 0)
                outcomes.append((ones, f"vCPU {cpu}: {r.get('ones')} pages all ones, {r.get('lent')} lent, {r.get('other')} other"))
            elif not_started(c):
                # R6-R26: explained only by an attributed crash before it, a listing taken after that crash that found
                # the borrower gone, and no other read that ran in the borrower and ended after that crash
                ran = [o.obs for o in reads.values() if o is not c and parse(o.out, "READ") and o.t1 > crash] if crash is not None else []
                shown = crash is not None and gone and listing.t0 >= crash
                outcomes.append((shown and not ran, f"vCPU {cpu}: borrower not started; an attributed crash before it "
                                                    f"{crash is not None}, vcpu-list after it found the borrower gone {shown}, "
                                                    f"reads that ran after it {ran}"))
            else:
                died = c.rc not in (0, 126, 127) and not c.out and ended and len(mine) == 1   # R6-R86: one line
                explained |= set(mine) if died else set()
                crash = c.t1 if died and crash is None else crash
                outcomes.append((died, f"vCPU {cpu}: exit {c.rc}, borrower gone {gone}, crash lines attributed to this "
                                       f"read {len(mine)}"))
        # R6-R35 (qa round 6): Xen logs a failed fault (reply 0x2) at the death, when it crashed the borrower, so both
        # reads after the death found the borrower not started
        at_death = not any(line[0] == "failed" for line in lines) or all(not_started(c) for c in reads.values())
        unexplained = [line for line in lines if line not in explained]
        # R6-R86 (qa round 6): one crash line per vCPU, which a crash ends, and xl dmesg read after the attributed crash
        one_each = all(n == 1 for n in Counter(line[1] for line in lines).values())
        logged = crash is None or dmesg.t0 >= crash
        ok = (touched == [0, 1] and all(ok for ok, _ in outcomes) and not unexplained and at_death and one_each
              and logged)
        return ok, (f"vCPUs that touched the window before the death {touched}; {len(lines)} crash lines, "
                    f"{len(unexplained)} attributed to no access, at most one per vCPU {one_each}, xl dmesg read "
                    f"after the attributed crash {logged}; after a failed fault's crash line both reads found the "
                    f"borrower not started {at_death}; " + "; ".join(detail for _, detail in outcomes))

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
        """A34, R6-R18, R6-R40, R6-R64 (qa round 6): once the lender-death part's domains were gone and the page total
        had settled (settled), the page total, Xen's free pages plus every domain's tot_pages, was the settled one from
        before collect started the lender (pages_before) within FREE_MEMORY_SLACK_PAGES, with the same domains: qmemman's
        moves between Xen's free pool and the domains leave the total as it was. R6-R43, R6-R51: the lender's own SLOT line (lender-death/probe's
        `SLOT op=add ... nr=<pages> ... result=ok`) must lend the context's race_pages, and more pages than the slack, or
        a leak of its whole window would pass. The MiB readings (`xl info`) are records only."""
        added = first(session(DRIVER_LENDER)[2], _key="SLOT", op="add", result="ok")
        if added is None:
            raise Unbound(f"{DRIVER_LENDER}/probe: no SLOT op=add with result=ok")
        lent, asked = int_any(added.get("nr", "")), int_any(context().get("race_pages", ""))
        if lent != asked:
            return False, f"the lender lent {lent} pages, not the context's race_pages {asked} (R6-R51)"
        if lent <= FREE_MEMORY_SLACK_PAGES:
            return False, (f"the lender lent {lent} pages, not more than the {FREE_MEMORY_SLACK_PAGES}-page slack, so a "
                           "leak of its whole window would pass (R6-R43)")
        return conserved(pages_before().out, settled()[1].out, FREE_MEMORY_SLACK_PAGES)

    cite = lambda: kunit.cited(data, expect, [kunit.SUITE])   # noqa: E731

    rep.check("trace-covers-operation", lambda: trace_coverage(data))   # R6-R53 (qa round 6)
    bound_borrower_checks(rep, data)
    probe_only_check(rep, data, lambda: [f"{r}/probe" for r in races if r != DRIVER_LENDER]   # A33: read in the check
                     + (["reuse/old-probe", "reuse/new-probe"] if reusing() else []))
    for race in races:
        rep.check(f"{race}-under-load", lambda r=race: under_load(r))
        rep.check(f"{race}-teardown", lambda r=race: teardown(r))
        rep.check(f"{race}-no-surviving-leaf", lambda r=race: no_leaf(r))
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
#: C1 (qa round 6): the one record an import may be, the s10-lender lane's nested run r19-staging (its out/records/
#: r19-staging on the build host, read 2026-12-10), pinned here: its name; the SHA-256 of its host.log (the run, and the
#: digests of its Xen image, dom0 root and helper) and of its in-SHA256SUMS (the guest kernel, initramfs and tools it
#: ran); the files it must hold; and, as its setup steps print them, its Xen (upstream staging with the lending series)
#: and its lending kernel
IMPORT_PIN = "r19-staging"
IMPORT_DIGESTS = {"host.log": "47550b32fa22d51b5302f76e52e7d400e96f0bf14721efdd2bbe6480c13290c5",
                  "in-SHA256SUMS": "ade4fe47922d6524ab0c36f80d266560d9ea55e0fb5ecbae9fde15975eee3ebe"}
IMPORT_FILES = ("host.log", "in-SHA256SUMS", "plan.txt", "serial.log", IMPORT_STEPS, "dom0-out/xl-dmesg.txt",
                "dom0-out/run.log", *(f"dom0-out/consoles/{name}.log" for name in (
                    "dom0-fresh-probe", "dom0-stale-probe", "s10-b-c", "s10-b-reuse", "s10-b-reuse-new", "s10-l-c")))
IMPORT_XEN, IMPORT_KERNEL = "4.23-unstable", "7.3.7-1.qubes.virtgpulab3.fc41.x86_64"
#: the harness's console copy of a step (s10lab.record): `S10REC ` and the first 300 characters of its steps.jsonl line
STEP_CHARS = 300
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
    rep.verdict_note = (f"imported record {record} (out/SHA256SUMS sha256 {pinned}): S10's XID reuse part only, on "
                        "lending handles (lend file descriptors, windows and slots), collected outside lend-qa; S10's "
                        "teardown races are judged on the target run")     # A35 F3, C1 (qa round 6)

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

    def setup() -> list[str]:
        """C1 (qa round 6): the record's setup steps in dom0 show the pinned Xen (xl info's xen_version), the lending
        kernel (uname -r) and every input of in-SHA256SUMS verified (sha256sum -c, exit 0, one OK line each, in order)"""
        rows = [s for s in steps() if s.get("scenario") == "setup" and s.get("where") == "dom0"]
        info = next((s for s in rows if cmd(s).startswith("xl info") and s.get("rc") == 0 and "xen_version" in cmd(s)), {})
        version = re.search(r"^xen_version\s*:\s*(\S+)$", str(info.get("out", "")), re.M)
        uname = next((s for s in rows if cmd(s).startswith("uname -r") and s.get("rc") == 0), {})
        sums = next((s for s in rows if cmd(s) == "cd /in && sha256sum -c SHA256SUMS"), {})
        inputs = [line.split(None, 1)[1] for line in data.text(f"{base}/in-SHA256SUMS").splitlines() if len(line.split(None, 1)) == 2]
        checked = sums.get("rc") == 0 and str(sums.get("out", "")).splitlines() == [f"{name}: OK" for name in inputs]
        kernel = str(uname.get("out", "")).split("\n", 1)[0]
        return [p for p, bad in ((f"Xen {version[1] if version else None}, not {IMPORT_XEN}", not version or version[1] != IMPORT_XEN),
                                 (f"kernel {kernel!r}, not {IMPORT_KERNEL}", kernel != IMPORT_KERNEL),
                                 ("in-SHA256SUMS not verified by its setup", not inputs or not checked)) if bad]

    def integrity() -> Outcome:
        """The import block names the record and pins out/SHA256SUMS by its SHA-256, which is that file's; each file of
        the record has its line there with its SHA-256, and no line names a file the record lacks. C1 (qa round 6): the
        record is r19-staging (IMPORT_PIN) with every file of IMPORT_FILES; its host.log and in-SHA256SUMS are the nested
        run's (IMPORT_DIGESTS); its setup ran the pinned Xen and lending kernel on verified inputs (setup()); and each of
        serial.log's step lines is its steps.jsonl line, cut to STEP_CHARS. R6-R11 (qa round 6): and private/ holds the
        import alone"""
        if not named:
            return False, f"invocation.json's import block {block!r} names no record and SHA-256"
        others = [d for d in data.subdirs() if d != "import"]   # R6-R11 (qa round 6)
        if others:
            return False, (f"private/ holds {others[:4]} beside the import: a target run's records, which an import "
                           "leaves unjudged; an import's directory holds the record alone")
        root = data.private / base
        present = sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()) if root.is_dir() else []
        lacking = [f for f in IMPORT_FILES if f not in present]
        if record != IMPORT_PIN or lacking:
            return False, f"the import is {record} with {len(present)} files, not {IMPORT_PIN} with all of {lacking[:3]}"
        digests = {f: hashlib.sha256(data.bytes(f"{base}/{f}")).hexdigest() for f in IMPORT_DIGESTS}
        lines = [line for line in data.text(f"{base}/{IMPORT_STEPS}").splitlines() if line.strip()]
        marks = [line[len(STEP_MARK):] for line in serial() if line.startswith(STEP_MARK)]
        pinned_run = [p for p, bad in (
            (f"host.log and in-SHA256SUMS are not the nested run's: {sorted(f for f in digests if digests[f] != IMPORT_DIGESTS[f])}",
             digests != IMPORT_DIGESTS),
            (f"serial.log's {len(marks)} step lines are not its {len(lines)} steps.jsonl lines",
             marks != [line[:STEP_CHARS] for line in lines]),
        ) if bad] + setup()
        sums = data.bytes("import/SHA256SUMS")
        own, prefix = hashlib.sha256(sums).hexdigest(), f"./records/{record}/"
        listed = {path[len(prefix):]: digest for digest, path in (line.split(None, 1) for line in
                  sums.decode("utf-8", "replace").splitlines() if len(line.split(None, 1)) == 2) if path.startswith(prefix)}
        wrong = [f for f in present if f in listed and hashlib.sha256(data.bytes(f"{base}/{f}")).hexdigest() != listed[f]]
        unlisted, absent = [f for f in present if f not in listed], [f for f in listed if f not in present]
        problems = pinned_run + [p for p, bad in (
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
