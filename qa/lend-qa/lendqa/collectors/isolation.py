from __future__ import annotations

import json
import re
import sys
import time

from .. import kunit
from ..cases.s08 import OPS
from ..cases.s09 import KUNIT_TESTS as S09_KUNIT_TESTS
from ..cases.s10 import REUSE_NOT_APPLICABLE, xl_rows
from ..collect import Collector, Session, now
from ..common import xenstore_window
from ..raw import Unparseable
from .lab import (Phase, XenTrace, borrower_facts, domid, expected_window, ftrace_save, ftrace_start, guest, kunit_cite,
                  lend_memfd, lender_probe, open_range, ran, recreated, throwaway, window_free)

PAGES = 16
COPY_IN_GEN = 0x7FF0  # DOMID_SELF in bits 48-63 of every word: lend-guest hcall copy-in's domid_t
# A domain's tot_pages read in dom0 as qmemman reads it (qubes-core-admin qubes/qmemman/systemstate.py:63):
# domain_getinfo(first_dom, 1) describes the first domain at or above first_dom, and mem_kb = tot_pages * 4
# (xen tools/python/xen/lowlevel/xc/xc.c:400), so the line names the domain it found.
DOMINFO = ("import sys, xen.lowlevel.xc\n"
           "for d in xen.lowlevel.xc.xc().domain_getinfo(int(sys.argv[1]), 1):\n"
           "    print(f\"DOMINFO dom={d['domid']} tot_pages={d['mem_kb'] // 4}\")\n")
#: A35 F4: lender-death's run is one thread, which lend-guest pins to CPU 0, so the borrower's other vCPU (CPU 1) never
#: touches the window before the lender dies; a read after the death that has not ended in ACCESS_TIMEOUT s is a hang
RUN_CPU, OTHER_CPU, ACCESS_TIMEOUT = 0, 1, 300


def s08(col: Collector) -> None:
    cfg, f = col.cfg, col.flags
    vm, slot = cfg["borrower"], int(cfg["slot"])
    borrower_facts(col, vm)
    xid, first_gfn, nr = expected_window(col, "window", vm)
    holder = lender_probe(col, "holder")
    lend_memfd(holder, xid, first_gfn, nr, slot, "x", PAGES)
    holder.command(f"pattern x {COPY_IN_GEN}", "PATTERN")
    with Phase(col, "present"):
        guest(col, "make-present", vm, f"check 0 {PAGES} {COPY_IN_GEN}")
    rows = []
    ftrace_start(col)
    trace = XenTrace(col, "matrix-xen-trace.bin")
    for state in f["matrix"].split(","):
        if state == "revoked":
            holder.command("mprotect x ro", "MPROTECT")
            holder.command("mprotect x rw", "MPROTECT")
        for actor in f["actors"].split(","):
            for op in OPS.get(actor, ()):
                for target in ("window", "ram"):
                    obs = f"cells/{state}-{actor}-{op}-{target}"
                    gfn = first_gfn if target == "window" else int(cfg["ram_gfn"], 0)
                    if actor == "borrower":
                        tot = target == "ram" and op == "copy-in"   # its result is tot_pages: read it around
                        if tot:
                            col.run(f"{obs}-tot-before", ["python3", "-c", DOMINFO, str(xid)])
                        guest(col, obs, vm, f"hcall {op} 0 {target}")
                        if tot:
                            col.run(f"{obs}-tot-after", ["python3", "-c", DOMINFO, str(xid)])
                    elif actor == "dom0":
                        col.run(obs, [col.tool("lend_probe")], stdin=f"foreign-map {xid} {gfn:#x}\n".encode())
                    elif "peer_cmd" in cfg:
                        col.vm(obs, cfg["peer"], f"{cfg['peer_cmd']} {op} {xid} {gfn:#x}", user="root")
                    else:
                        col._record(obs, ["peer", op], "none", None, b"", b"", now(), now(),
                                    error="no peer tool configured (needs a guest-kernel grant helper)")
                    rows.append("\t".join((state, actor, op, target, obs)))
    trace.stop()
    ftrace_save(col, "matrix")
    holder.command(f"readback x {COPY_IN_GEN}", "READBACK")
    (col.private / "cells.tsv").write_text("state\tactor\top\ttarget\tobservation\n" + "\n".join(rows) + "\n")
    col.run("iommu-keys", ["xl", "debug-keys", "ho"])
    col.run("iommu", ["xl", "dmesg"])
    col.run("xl-list", ["xl", "list", "-l", vm])
    col.run("assignable", ["xl", "pci-assignable-list"])
    attach = col.run("open-then-assign", ["xl", "pci-attach", vm, cfg["assignable_bdf"]])
    col.run("open-then-assign-pci-list", ["xl", "pci-list", vm])
    if attach is not None and attach.returncode == 0:
        col.run("open-then-assign-undo", ["xl", "pci-detach", vm, cfg["assignable_bdf"]])
    holder.close()
    target = open_range(col, "assign-window", cfg["assigned_borrower"])
    if target is None:   # no XID: verify fails assign-then-open-refused on the assign-window-xid record
        return
    axid, afirst, anr = target
    uuid = ["xenstore-read", f"/local/domain/{axid}/vm"]   # libxl's /vm/<uuid>: the same domain before and after
    col.run("assign-uuid-before", uuid)
    col.run("assign-pci-list", ["xl", "pci-list", str(axid)])
    # what else lend_borrower_check() could refuse it for: its type, HAP, nested HVM and altp2m, and the host's HAP
    col.run("assign-xl-list", ["xl", "list", "-l", str(axid)])
    col.run("assign-xl-info", ["xl", "info"])
    p = lender_probe(col, "assign-then-open")
    p.command(f"restrict {axid}", "RESTRICT")
    p.command(f"open {axid} {afirst:#x} {anr}", "OPEN")
    p.close()
    col.run("assign-uuid-after", uuid)


def crash_case(col: Collector, sub: str, vm: str, slot: int, prot: str, between: list[str], write_page: int = 0) -> None:
    xid, first_gfn, nr = expected_window(col, f"{sub}/window", vm)
    with Phase(col, sub):
        p = lender_probe(col, f"{sub}/probe")
        lend_memfd(p, xid, first_gfn, nr, slot, "c", PAGES, prot=prot)
        p.command("pattern c 9", "PATTERN")
        guest(col, f"{sub}/guest-check", vm, f"check 0 {PAGES} 9")
        for command in between:
            p.command(command, command.split()[0].upper().replace("-", "_"))
        guest(col, f"{sub}/guest-write", vm, f"write {write_page} 10")
        if prot == "ro" or "slot-del" in " ".join(between):
            p.command("readback c 9", "READBACK")
        p.close()
    col.run(f"{sub}/xl-dmesg", ["xl", "dmesg"])


def s09(col: Collector) -> None:
    cfg, slot = col.cfg, int(col.cfg["slot"])
    a, b = cfg["borrower"], cfg["other_domain"]
    for vm in (a, *cfg["throwaway"].values()):
        borrower_facts(col, vm)
    xa, first_gfn, nr = expected_window(col, "window", a)
    xb = col.run("other-xid", ["xl", "domid", b]).stdout.decode().strip()
    g = lambda pages: f"{first_gfn + pages:#x}"
    p = lender_probe(col, "uapi", user=cfg["frontend_user"])
    for command, key in ((f"restrict {xa}", "RESTRICT"), (f"open {xb} {first_gfn:#x} {nr}", "OPEN"),
                         (f"open {xa} {first_gfn:#x} {nr}", "OPEN"), ("memfd m 64", "MEMFD"), ("mmap m rw", "MMAP"),
                         (f"slot-add 1 m {g(0)} 16 rw", "SLOT"), (f"slot-add 2 m {g(8)} 16 rw", "SLOT"),
                         (f"slot-add-raw 3 m 100 {g(32)} 16 1", "SLOT"), (f"slot-add-child 4 m {g(48)} 16 rw", "SLOT"),
                         (f"slot-add 3 m {g(32)} 16 rw", "SLOT"), (f"slot-add 4 m {g(48)} 16 rw", "SLOT"),
                         ("slot-del 3", "SLOT"), ("slot-del 4", "SLOT"), ("memfd r 16", "MEMFD"), ("mmap r ro", "MMAP"),
                         (f"slot-add 5 r {g(64)} 16 ro", "SLOT"), ("pattern m 5", "PATTERN"), ("pattern r 7", "PATTERN")):
        p.command(command, key)
    guest(col, "guest-rw-check", a, "check 0 16 5")
    guest(col, "guest-rw-fill", a, "fill 0 16 6")
    p.command("readback m 6", "READBACK")
    p.command("readback m 5", "READBACK")         # L5 (diag5): the pages the guest did not write keep the lender's
    guest(col, "guest-ro-check", a, "check 64 16 7")
    p.close()
    crash_case(col, "ro-write", cfg["throwaway"]["ro-write"], slot, "ro", [])
    crash_case(col, "loss", cfg["throwaway"]["loss"], slot, "rw", ["truncate c 0"])
    crash_case(col, "no-slot", cfg["throwaway"]["no-slot"], slot, "rw", [f"slot-del {slot}"])
    # Decision 3: no live non-blockable invalidation can reach a lent (shared) slot, so the races part only
    # races blockable invalidations with the guest's faults; privcmd's KUnit result covers the non-blockable path.
    vr = cfg["throwaway"]["races"]
    xr, rfirst, rnr = expected_window(col, "races/window", vr)
    pages = int(cfg["race_pages"])
    with Phase(col, "races"):
        p = lender_probe(col, "races/probe")
        lend_memfd(p, xr, rfirst, rnr, slot, "o", pages)
        p.command("pattern o 1", "PATTERN")
        runner = col.session("races/guest", ["qvm-run", "-p", "-u", "root", vr,
                                             f"{col.tool('lend_guest')} run 0 {pages} 2 {cfg['guest_run_ms']}"],
                             where=f"vm:{vr}")
        if runner.expect(r"^OBS ", timeout=120) is None:
            raise SystemExit("lend-qa S09: the races guest faulted no page in within 120 s")
        p.command(f"rounds o {cfg['race_rounds']} punch", "ROUNDS", timeout=600)
        runner.close(timeout=int(cfg["guest_run_ms"]) // 1000 + 120)
        p.command(f"slot-del {slot}", "SLOT")
        p.close()
    oom(col, cfg, slot)
    kunit_cite(col, S09_KUNIT_TESTS)


def oom(col: Collector, cfg: dict, slot: int) -> None:
    """A27: the lender runs as its own transient unit with a memory limit and no swap, so the memory cgroup's OOM
    killer can pick only it (never a host- or dom0-wide OOM); a memfd written past the limit triggers it while the
    borrower's window has leaves."""
    vm, pages = cfg["throwaway"]["oom"], int(cfg["race_pages"])
    xid, first_gfn, nr = expected_window(col, "oom/window", vm)
    unit = f"lend-qa-oom-{xid}.service"
    window_free(col, "oom/probe")
    with Phase(col, "oom"):
        p = col.session("oom/probe", ["systemd-run", "--pipe", "--wait", "--quiet", f"--unit={unit}",
                                      "-p", f"MemoryMax={cfg['oom_memory_max']}", "-p", "MemorySwapMax=0",
                                      col.tool("lend_probe")])
        lend_memfd(p, xid, first_gfn, nr, slot, "o", pages)
        p.command("pattern o 1", "PATTERN")
        guest(col, "oom/guest", vm, f"check 0 {pages} 1")          # the borrower faults the slot in
        p.command(f"memfd hog {cfg['oom_hog_pages']}", "MEMFD")
        p.send("pattern hog 1")                                     # past MemoryMax: the memcg OOM-kills the lender
        p.close()
    col.run("oom/unit", ["systemctl", "show", "-p", "Result", "-p", "ExecMainCode", "-p", "ExecMainStatus", unit])
    col.run("oom/reset-failed", ["systemctl", "reset-failed", unit])


def backend_window(col: Collector, obs: str, vm: str) -> tuple[int, int, int] | None:
    """window() for a borrower whose virtio backend may run in any domain (S10 lender-death: the driver domain)."""
    xid = domid(col, f"{obs}-xid", vm)
    proc = None if xid is None else col.run(f"{obs}-xenstore", ["xenstore-ls", "-f", "/local/domain"])
    found = None if proc is None else xenstore_window(proc.stdout.decode("utf-8", "replace"), xid)
    return None if found is None else (xid, *found)


def s10(col: Collector) -> None:
    cfg, f = col.cfg, col.flags
    slot, pages = int(cfg["slot"]), int(cfg["race_pages"])
    actions = {"del": f"slot-del {slot}", "munmap": "munmap d", "exec": "exec", "close": "close-lending"}
    if "lender-death" in f["race"].split(","):     # T6 (diag5): a lender kernel without privcmd's lend interface
        lender = cfg["lender_domain"]              # answers OPEN with ENOTTY: check it before the races
        found = col.run("lender-death/lender-kallsyms", ["qvm-run", "-p", "--no-gui", "-u", "root", lender,
                                                        "grep -c privcmd_lend /proc/kallsyms"], where=f"vm:{lender}")
        count = found.stdout.decode("utf-8", "replace").strip() if ran(found) else ""
        if not count.isdigit() or int(count) == 0:
            raise SystemExit(f"lend-qa S10: lender {lender} has no lend interface")
    col.run("baseline/refcnt-before", ["cat", "/sys/module/xen_privcmd/refcnt"])
    for race in f["race"].split(","):
        vm = cfg["borrowers"][race]
        borrower_facts(col, vm)
        lender = cfg["lender_domain"] if race == "lender-death" else None
        xid, first_gfn, nr = expected_window(col, f"{race}/window", vm, backend_window if lender else None)
        if lender:
            lender_xid = domid(col, f"{race}/lender-xid", lender)
            set_target(col, race, (lender, lender_xid), (vm, xid))
        if race == "borrower-death":
            running_units(col, race, xid)
        with Phase(col, race):
            if lender:   # the real lender process, in the disposable driver domain that the race destroys
                p = col.session(f"{race}/probe", ["qvm-run", "-p", "--no-gui", "-u", "root", lender, cfg["lender_probe"]],
                                where=f"vm:{lender}")
            else:
                p = lender_probe(col, f"{race}/probe")
            lend_memfd(p, xid, first_gfn, nr, slot, "d", pages)
            p.command("pattern d 1", "PATTERN")
            runner = col.session(f"{race}/guest", ["qvm-run", "-p", "-u", "root", vm,
                                                   f"{col.tool('lend_guest')} run 0 {pages} {1 if lender else 2} "
                                                   f"{cfg['guest_run_ms']}"], where=f"vm:{vm}")
            runner.expect(r"^OBS ")   # the borrower faults the slot in: tear it down under load
            if race in actions:
                p.command(actions[race], actions[race].split()[0].upper().replace("-", "_"))
                if race == "close":
                    lender_fds(col, race, p)
            else:
                col.run(f"{race}/destroy", ["xl", "destroy", lender or vm])
            runner.close(timeout=int(cfg["guest_run_ms"]) // 1000 + 120)
            p.close()
        if race not in ("borrower-death", "lender-death"):
            col.run(f"{race}/vcpu-list", ["xl", "vcpu-list", vm])
            col.run(f"{race}/xl-dmesg", ["xl", "dmesg"])
        if race == "borrower-death":
            stopped_units(col, race, xid)
        if lender:
            after_lender_death(col, race, (vm, xid), (lender, lender_xid), pages)
    if f.get("reuse_xid"):
        reuse(col, cfg, slot)
    kunit_cite(col, [kunit.SUITE])
    col.run("baseline/refcnt-after", ["cat", "/sys/module/xen_privcmd/refcnt"])
    col.run("baseline/xl-list", ["xl", "list"])
    col.run("baseline/xenstore", ["xenstore-ls", "-f", "/local/domain"])


def set_target(col: Collector, race: str, lender: tuple[str, int | None], borrower: tuple[str, int]) -> None:
    """A34, A35 F1: set-target gives the lender irreversible, full device-model authority over the borrower. So right
    before it, XenStore must name both domids as the throwaway qubes the context names (`<race>/lender-name`,
    `<race>/borrower-name`); then lend-qa's set-target-only s10-domctl makes the lender the borrower's device model.
    collect stops if a name differs or set-target fails."""
    (lender_qube, lender_xid), (qube, xid) = lender, borrower
    if lender_xid is None:
        raise SystemExit(f"lend-qa {col.case}: {race}: lender {lender_qube} is not running")
    named = [throwaway(col, f"{race}/{role}-name", dom, name)
             for role, dom, name in (("lender", lender_xid, lender_qube), ("borrower", xid, qube))]
    if not all(named):
        raise SystemExit(f"lend-qa {col.case}: {race}: XenStore does not name d{lender_xid} {lender_qube} and d{xid} "
                         f"{qube}: no set-target")
    if not ran(col.run(f"{race}/set-target", [col.tool("s10_set_target"), "set-target", str(lender_xid), str(xid)])):
        raise SystemExit(f"lend-qa {col.case}: {race}/set-target: s10-domctl could not make d{lender_xid} the device "
                         f"model of d{xid}")


def after_lender_death(col: Collector, race: str, borrower: tuple[str, int], lender: tuple[str, int], pages: int) -> None:
    """A35 F4: after the lender died, two reads of the run's pages in the borrower, each pinned by lend-guest: first on
    the vCPU the run never used (`access-other`), then on the run's (`access-faulted`); qvm-run never starts the
    borrower again (a crash ends it), and stops a read after ACCESS_TIMEOUT s. Then its vCPUs. A35 F1: collect destroys
    both throwaway qubes by domid, each only while XenStore still names it so, lists the domains until neither domid is
    listed and none is dying (`gone`: the last of up to 150 tries 0.2 s apart), and keeps Xen's console."""
    (qube, xid), (lender_qube, lender_xid) = borrower, lender
    for which, cpu in (("other", OTHER_CPU), ("faulted", RUN_CPU)):
        col.run(f"{race}/access-{which}", ["qvm-run", "-p", "--no-gui", "--no-autostart", "-u", "root", qube,
                                           f"{col.tool('lend_guest')} read 0 {pages} 1 {cpu}"],
                where=f"vm:{qube}", timeout=ACCESS_TIMEOUT)
    col.run(f"{race}/vcpu-list", ["xl", "vcpu-list", qube])
    for role, name, dom in (("borrower", qube, xid), ("lender", lender_qube, lender_xid)):
        if throwaway(col, f"{race}/end-{role}-name", dom, name):
            col.run(f"{race}/end-{role}-destroy", ["xl", "destroy", str(dom)])
    for _ in range(150):
        proc = col.run(f"{race}/gone", ["xl", "list"])
        try:
            rows = xl_rows(proc.stdout.decode("utf-8", "replace")) if ran(proc) else None
        except Unparseable:
            rows = None
        gone = rows is not None and not {xid, lender_xid} & rows.keys()
        if gone and not any(r["state"].endswith("d") for r in rows.values()):
            break
        time.sleep(0.2)
    col.run(f"{race}/xl-dmesg", ["xl", "dmesg"])


def stopped_units(col: Collector, sub: str, xid: int) -> None:
    """A26: the units of a borrower instance that stopped (context `stopped_units`, `{xid}` filled in) and every
    thread with its systemd unit."""
    col.run(f"{sub}/units", ["systemctl", "show", "-p", "Id", "-p", "ActiveState", "-p", "ControlGroup",
                             *[u.format(xid=xid) for u in col.cfg["stopped_units"]]])
    col.run(f"{sub}/threads", ["ps", "-e", "-L", "-o", "pid=,lwp=,unit=,comm="])


def running_units(col: Collector, sub: str, xid: int) -> None:
    """F7 (qa round 4): the same units while the borrower instance runs, before collect stops it; each must show it
    was loaded and started (LoadState, InvocationID), as `systemctl show` reports a unit that does not exist inactive."""
    col.run(f"{sub}/units-start", ["systemctl", "show", "-p", "Id", "-p", "LoadState", "-p", "ActiveState", "-p",
                                   "InvocationID", "-p", "ControlGroup", *[u.format(xid=xid) for u in col.cfg["stopped_units"]]])


def lender_fds(col: Collector, sub: str, p: Session) -> None:
    """F7 (qa round 4): the open fds of a lender that closed its lending fd and lives on."""
    col.run(f"{sub}/lender-fds", ["ls", "-l", f"/proc/{p.proc.pid}/fd"])


def stale_commands(p: Session, slot: int, xid: int, first_gfn: int) -> None:
    """A25: a stale slot-del, slot-add, punch (a lender-side revoke) and foreign map of the window's first GFN."""
    p.command(f"slot-del {slot}", "SLOT")
    p.command(f"slot-add {slot + 1} s {first_gfn + PAGES:#x} {PAGES} rw", "SLOT")
    p.command(f"punch s 0 {PAGES}", "PUNCH")
    p.command(f"foreign-map {xid} {first_gfn:#x}", "FOREIGN")


def reuse(col: Collector, cfg: dict, slot: int) -> None:
    declared = cfg.get("reuse_xid")
    if declared is not None:     # A33: on this target nothing may ask Xen for a domid, nor destroy the reuse borrower
        print(f"lend-qa S10: the context declares reuse_xid {declared!r}: the XID reuse part is skipped and no domid is "
              "requested" + ("" if declared == REUSE_NOT_APPLICABLE else f"; verify fails it: not {REUSE_NOT_APPLICABLE!r}"),
              file=sys.stderr)
        return
    vm = cfg["reuse_borrower"]
    borrower_facts(col, vm)
    old_xid, first_gfn, nr = expected_window(col, "reuse/old-window", vm)
    if not cfg.get("recreate_same_xid_cmd"):      # T7 (diag5): verify fails the part by this note's name
        note = f"no way to reuse XID {old_xid} in this boot"
        (col.private / "reuse" / "skipped").write_text(note + "\n")
        print(f"lend-qa S10: {note}: the XID reuse part is skipped", file=sys.stderr)
        return
    running_units(col, "reuse/old", old_xid)
    with Phase(col, "reuse/old"):
        stale = lender_probe(col, "reuse/old-probe")
        lend_memfd(stale, old_xid, first_gfn, nr, slot, "s", PAGES)
        stale.command("pattern s 1", "PATTERN")
        guest(col, "reuse/old-guest", vm, f"check 0 {PAGES} 1")
        col.run("reuse/destroy", ["xl", "destroy", vm])
        stale.mark("reuse/probe")
        stale_commands(stale, slot, old_xid, first_gfn)    # on the dead window's open lending fd
        col.run("reuse/held", ["xl", "list"])   # the open lending fd keeps the dying domain and its domid
        stale.command("close-lending", "CLOSE_LENDING")    # the process lives on with its privcmd fd and memory
        lender_fds(col, "reuse/old", stale)
    listed = re.compile(rf"^\S+\s+{old_xid}\s", re.M)
    for _ in range(50):                          # privcmd unmaps the borrower's ioreq page last; Xen then frees the domid
        if not listed.search(col.run("reuse/released", ["xl", "list"]).stdout.decode()):
            break
        time.sleep(0.2)
    stopped_units(col, "reuse/old", old_xid)    # before the new instance starts units of the same name
    col.run("reuse/recreate", ["sh", "-c", cfg["recreate_same_xid_cmd"].replace("{xid}", str(old_xid))])
    recreated(col, vm)
    borrower_facts(col, vm)
    new_xid, _, _ = expected_window(col, "reuse/new-window", vm)
    (col.private / "reuse" / "xids").write_text(json.dumps({"old": old_xid, "new": new_xid}) + "\n")
    with Phase(col, "reuse", inner="reuse/stale") as phase:
        fresh = lender_probe(col, "reuse/new-probe")
        lend_memfd(fresh, new_xid, first_gfn, nr, slot, "n", PAGES)
        fresh.command("pattern n 3", "PATTERN")
        guest(col, "reuse/guest-check", vm, f"check 0 {PAGES} 3")
        with phase.inner():    # F6: the new window must record nothing while these run
            stale_commands(stale, slot, new_xid, first_gfn)    # A25: against the reused-XID instance, which is idle
            stale.close()
            guest(col, "reuse/guest-after", vm, f"check 0 {PAGES} 3")
        fresh.close()
