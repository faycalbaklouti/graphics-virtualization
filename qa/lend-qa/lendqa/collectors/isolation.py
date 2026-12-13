from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

from .. import kunit
from ..cases.s08 import CONRING_MIN, IOMMU_KEYS, MARKER, OPS, conring_size
from ..cases.s09 import KUNIT_TESTS as S09_KUNIT_TESTS
from ..cases.s10 import (FREE_MEMORY_SLACK_PAGES, PAGES_ARGV, PRIVCMD_HOLDERS, RACE_VCPUS, REFCNT, REFCNT_READS,
                         REUSE_NOT_APPLICABLE, SETTLE_S, UNITS_GONE_READS, UNITS_SHOW, page_snapshot, units_running,
                         xl_rows)
from ..collect import Collector, Session, now
from ..common import helper_ops, xenstore_window
from ..raw import Unparseable
from .lab import (Phase, XenTrace, borrower_facts, domid, expected_window, ftrace_save, ftrace_start, guest, kunit_cite,
                  lend_memfd, lender_probe, open_range, ran, recreated, throwaway, trace_from_now, window_free)

PAGES = 16
COPY_IN_GEN = 0x7FF0  # DOMID_SELF in bits 48-63 of every word: lend-guest hcall copy-in's domid_t
# A domain's tot_pages read in dom0 as qmemman reads it (qubes-core-admin qubes/qmemman/systemstate.py:63):
# domain_getinfo(first_dom, 1) describes the first domain at or above first_dom, and mem_kb = tot_pages * 4
# (xen tools/python/xen/lowlevel/xc/xc.c:400), so the line names the domain it found.
DOMINFO = ("import sys, xen.lowlevel.xc\n"
           "for d in xen.lowlevel.xc.xc().domain_getinfo(int(sys.argv[1]), 1):\n"
           "    print(f\"DOMINFO dom={d['domid']} tot_pages={d['mem_kb'] // 4}\")\n")
#: A35 F4, C2 (qa round 6): lend-guest pins the run's thread i to vCPU i; lender-death's run has one on each vCPU, and
#: collect waits for the first OBS line of both (each touched the window), in either order (R6-R17), before the lender
#: dies. The reads after the death are pinned to vCPU 1, then vCPU 0; one that has not ended in ACCESS_TIMEOUT s is a hang
RUN_CPU, OTHER_CPU, ACCESS_TIMEOUT = 0, 1, 300
#: R6-R18, R6-R64 (qa round 6): at most this many reads, SETTLE_S s apart, until Xen's memory reads the same twice, both
#: before the lender starts (settled_before) and after the lender-death part (settled)
SETTLE_READS = 60
#: R6-R39, R6-R41 (qa round 6): at most this many `xl list` reads, GONE_S s apart, for ended domains to be gone with no
#: domain dying
GONE_READS, GONE_S = 150, 0.2
#: R6-R41 (qa round 6): after a failed or interrupted lender-kallsyms, how many seconds collect watches, one `xl domid`
#: a second, for qubesd starting the lender late
LATE_START_S = 30
#: R6-R42, R6-R49 (qa round 6): how long collect waits for the run's and the lender's probe's readers to end after a
#: touched() timeout
TOUCHED_CLOSE_S = 30


def iommu_dump(col: Collector, phase: str) -> subprocess.CompletedProcess | None:
    """R6-C3, C4: one IOMMU dump, an 'h' marker before and after it: `xl debug-keys hoh`, then `xl dmesg`"""
    if not ran(col.run(f"iommu/{phase}-keys", IOMMU_KEYS)):
        return None
    return col.run(f"iommu/{phase}", ["xl", "dmesg"])


def iommu_preflight(col: Collector) -> None:
    """R6-C4: before any lending setup, Xen's console ring must hold a whole IOMMU dump: the Xen command line (`xl
    info`) asks for at least CONRING_MIN, and one dump kept its opening marker. collect stops otherwise."""
    info = col.run("preflight/xl-info", ["xl", "info"])
    size = conring_size(info.stdout.decode("utf-8", "replace")) if ran(info) else None
    if size is None or size < CONRING_MIN:
        raise SystemExit(f"lend-qa {col.case}: Xen's conring_size is {size}, not at least {CONRING_MIN} bytes: an IOMMU "
                         "dump would overflow the console ring")
    dump = iommu_dump(col, "preflight")
    lines = dump.stdout.decode("utf-8", "replace").splitlines() if ran(dump) else []
    marks = sum(bool(MARKER.match(line)) for line in lines)
    if marks < 2:
        raise SystemExit(f"lend-qa {col.case}: the preflight IOMMU dump kept {marks} of its 2 'h' markers: the console "
                         "ring lost its start")


#: S08 (round-6 nested smoke): Linux switches transparent huge pages off by default in a guest that boots with less than
#: 512 MiB (hugepage_init()), and a Qubes app qube starts with 400 MiB, so the matrix's populate-2m RAM cells would get
#: no 2 MiB page in such a borrower. Since R6-R59 those cells map a hugetlb page the borrower reserved at boot instead.
THP = "/sys/kernel/mm/transparent_hugepage"


def borrower_thp_on(col: Collector, vm: str) -> dict[str, str]:
    """S08: the borrower's transparent huge page settings (`borrower/thp-before`), then madvise for `enabled` and
    `defrag` (`borrower/thp-madvise`) and the settings again (`borrower/thp-set`), all as root in the borrower; dom0 is
    not changed. Returns what thp-before showed, for borrower_thp_back(). R6-R28: when thp-before does not show both
    settings, nothing is written, since nothing could be restored: `borrower/thp-skip` records why. The populate-2m RAM
    cells do not depend on THP since R6-R59."""
    before = col.vm("borrower/thp-before", vm, f"cat {THP}/enabled {THP}/defrag", user="root")
    shown = re.findall(r"\[([\w+]+)\]", before.stdout.decode("utf-8", "replace")) if ran(before) else []
    if len(shown) != 2:
        col._record("borrower/thp-skip", ["borrower-thp", "skip"], "none", None, b"", b"", now(), now(),
                    error=f"borrower/thp-before showed {len(shown)} of the 2 settings: THP left as it is")
        return {}
    col.vm("borrower/thp-madvise", vm, f"echo madvise > {THP}/enabled && echo madvise > {THP}/defrag", user="root")
    col.vm("borrower/thp-set", vm, f"cat {THP}/enabled {THP}/defrag", user="root")
    return dict(zip(("enabled", "defrag"), shown))


def borrower_thp_back(col: Collector, vm: str, settings: dict[str, str]) -> None:
    """S08: after the matrix, the borrower's THP settings as borrower/thp-before showed them (`borrower/thp-restore`)"""
    if settings:
        col.vm("borrower/thp-restore", vm, " && ".join(f"echo {v} > {THP}/{k}" for k, v in settings.items()),
               user="root")


def pci_backend(col: Collector, xid: int) -> None:
    """S08 (R6-R74): the pci backend that holds d<xid>'s passthrough devices, after `assign-dm-domid` named the domain
    it belongs to. libxl adds a PCI device to the guest's device model stub domain first (libxl__device_pci_add(),
    Qubes R4.3's Xen 4.19.6 tools/libs/light/libxl_pci.c:1722-1750), and pci_add_dm_done() writes a pci backend only
    for a domain without such a stub domain (:1552-1553). So on Qubes an HVM qube's device is in its stub domain's
    backend, and `xl pci-list <xid>` lists none. libxl_get_stubdom_id() finds that domain in
    /local/domain/<xid>/image/device-model-domid (libxl_utils.c:197-211); without the key the backend is d<xid>'s."""
    dm = col.run("assign-dm-domid", ["xenstore-read", f"/local/domain/{xid}/image/device-model-domid"])
    stub = dm.stdout.decode("utf-8", "replace").strip() if ran(dm) else ""
    col.run("assign-pci-backend", ["xenstore-ls", "-f", f"/local/domain/0/backend/pci/{stub if stub.isdigit() else xid}"])


def s08(col: Collector) -> None:
    cfg, f = col.cfg, col.flags
    vm, slot = cfg["borrower"], int(cfg["slot"])
    states = f["matrix"].split(",")
    iommu_preflight(col)
    borrower_facts(col, vm)
    xid, first_gfn, nr = expected_window(col, "window", vm)
    holder = lender_probe(col, "holder")
    lend_memfd(holder, xid, first_gfn, nr, slot, "x", PAGES)
    holder.command(f"pattern x {COPY_IN_GEN}", "PATTERN")
    with Phase(col, "present"):
        guest(col, "make-present", vm, f"check 0 {PAGES} {COPY_IN_GEN}")
    if "present" in states:   # R6-C3: the IOMMU tables while the 16 pages are lent
        iommu_dump(col, "present")
    peer = cfg["peer"] if "peer" in f["actors"].split(",") else None
    # R6-R59: the populate-2m RAM cells map the hugetlb page the borrower reserved at boot (hugepagesz=2M hugepages=1)
    col.vm("borrower/hugepages", vm, "grep -E '^HugePages_(Total|Free|Rsvd):' /proc/meminfo", user="root")
    thp = borrower_thp_on(col, vm)   # before set-target: the peer is the borrower's device model only around its cells
    try:
        peer_xid = peer_target(col, peer, (vm, xid)) if peer else None
    except BaseException:
        borrower_thp_back(col, vm, thp)
        raise
    trace: XenTrace | None = None
    # set-target cannot be undone (XEN_DOMCTL_set_target): the peer holds a reference on the borrower until it dies, so
    # it dies whatever happens after set-target (R6-C8)
    try:
        rows = []
        ftrace_start(col)
        trace = trace_from_now(col, "matrix-xen-trace.bin")   # R6-R53 (qa round 6)
        for state in states:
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
    finally:
        if peer and throwaway(col, "peer/end-name", peer_xid, peer):
            col.run("peer/destroy", ["xl", "destroy", str(peer_xid)])
        if trace is not None:   # R6-R2: a failed matrix must not leave xentrace holding VIRQ_TBUF in dom0
            trace.stop()
        borrower_thp_back(col, vm, thp)
    ftrace_save(col, "matrix")
    if "revoked" in states:   # R6-C3: the IOMMU tables after the revocation, before the holder's READBACK
        iommu_dump(col, "revoked")
    holder.command(f"readback x {COPY_IN_GEN}", "READBACK")
    (col.private / "cells.tsv").write_text("state\tactor\top\ttarget\tobservation\n" + "\n".join(rows) + "\n")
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
    pci_backend(col, axid)
    # what else lend_borrower_check() could refuse it for: its type, HAP, nested HVM and altp2m, and the host's HAP
    col.run("assign-xl-list", ["xl", "list", "-l", str(axid)])
    col.run("assign-xl-info", ["xl", "info"])
    p = lender_probe(col, "assign-then-open")
    p.command(f"restrict {axid}", "RESTRICT")
    p.command(f"open {axid} {afirst:#x} {anr}", "OPEN")
    p.close()
    col.run("assign-uuid-after", uuid)


def peer_target(col: Collector, peer: str, borrower: tuple[str, int]) -> int | None:
    """S08's peer reaches the borrower's pages only as its device model: a foreign map needs XSM_TARGET (p2m.c:1967),
    a grant entry in the borrower's table its grant-table frames (XSM_DM_PRIV, memory.c:1448). So, as for S10's lender
    (A34, A35 F1): the staged s10-domctl offers set-target only (`preflight/s10-domctl`: its usage, exit 2; collect stops
    otherwise), collect starts the peer, reads its domid and makes it the borrower's device model (set_target)."""
    tool = col.tool("s10_set_target")
    usage = col.run("preflight/s10-domctl", [tool])
    ops = helper_ops((usage.stdout + usage.stderr).decode("utf-8", "replace")) if usage is not None else []
    if usage is None or usage.returncode != 2 or ops != ["set-target"]:
        raise SystemExit(f"lend-qa {col.case}: s10-domctl {tool} offers {ops or 'nothing'} with exit "
                         f"{usage.returncode if usage is not None else None}, not set-target only with exit 2")
    col.run("peer/start", ["qvm-start", "--skip-if-running", peer])
    peer_xid = domid(col, "peer/xid", peer)
    set_target(col, "peer", (peer, peer_xid), borrower)
    return peer_xid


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
    p = None
    try:
        with Phase(col, "oom"):
            window_free(col, "oom/probe")   # F11 (qa round 6): right before its session, as lender_probe(), not before the phase
            p = col.session("oom/probe", ["systemd-run", "--pipe", "--wait", "--quiet", f"--unit={unit}",
                                          "-p", f"MemoryMax={cfg['oom_memory_max']}", "-p", "MemorySwapMax=0",
                                          col.tool("lend_probe")])
            lend_memfd(p, xid, first_gfn, nr, slot, "o", pages)
            p.command("pattern o 1", "PATTERN")
            guest(col, "oom/guest", vm, f"check 0 {pages} 1")          # the borrower faults the slot in
            p.command(f"memfd hog {cfg['oom_hog_pages']}", "MEMFD")
            p.send("pattern hog 1")                                     # past MemoryMax: the memcg OOM-kills the lender
            p.close()
    except BaseException:
        stop_oom_lender(col, unit, p)
        raise
    col.run("oom/unit", ["systemctl", "show", "-p", "Result", "-p", "ExecMainCode", "-p", "ExecMainStatus", unit])
    col.run("oom/reset-failed", ["systemctl", "reset-failed", unit])



def stop_oom_lender(col: Collector, unit: str, p: Session | None) -> None:
    """R6-R13: oom() stopped early (the memcg killed the lender before its last command, or a step failed). Stop the
    lender's unit, close its probe session and reset the unit's failed state, so that no lend-qa-oom unit outlives
    collect. Session.close() flushes stdin first; when the lender is gone that flush fails with BrokenPipeError but still
    closes stdin, so a second close() waits for the process and writes the session's records."""
    try:
        col.run("oom/cleanup-stop", ["systemctl", "stop", unit])
        if p is not None:
            try:
                p.close()
            except BrokenPipeError:
                p.close()
    finally:
        col.run("oom/cleanup-reset-failed", ["systemctl", "reset-failed", unit])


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
    # R6-R30 (qa round 6): the lender-death race runs first, before any other race's borrower starts, so that its
    # readings before (refcnt-before, preflight's lender_state) and after (settled) see the same domains
    races = sorted(f["race"].split(","), key=lambda race: race != "lender-death")
    if "lender-death" in races and pages <= FREE_MEMORY_SLACK_PAGES:   # R6-R33, R6-R43 (qa round 6)
        raise SystemExit(f"lend-qa S10: race_pages {pages} is not more than the {FREE_MEMORY_SLACK_PAGES}-page "
                         "free-memory slack, so a leak of the whole lent window would pass lender-death-free-memory")
    col.run("baseline/refcnt-before", REFCNT)       # R6-R18 (qa round 6): with no lender
    col.run("baseline/privcmd-holders-before", PRIVCMD_HOLDERS)   # R6-R69 (qa round 6): and who holds privcmd then
    if "lender-death" in races:     # T6 (diag5): a lender kernel without privcmd's lend interface
        lender = cfg["lender_domain"]              # answers OPEN with ENOTTY: check it before the races
        ld_borrower = cfg["borrowers"]["lender-death"]   # R6-R41 (qa round 6): known before the lender may run
        # R6-R18: S10's baselines (refcnt-before, preflight's lender_state) are read with no lender, and the qvm-run
        # below starts a stopped qube
        if domid(col, "lender-death/lender-absent", lender) is not None:
            raise SystemExit(f"lend-qa S10: lender {lender} runs before S10 starts it: shut it down, so that S10's "
                             "baselines are read without a lender")
        no_other_borrower(col, cfg)   # R6-R30, R6-R44
        settled_before(col)   # R6-R40, R6-R64 (qa round 6): page-exact and settled, with nothing of S10's running
        found = None
        try:   # R6-R31 (qa round 6): from here on the lender may run
            found = col.run("lender-death/lender-kallsyms", ["qvm-run", "-p", "--no-gui", "-u", "root", lender,
                                                            "grep -c privcmd_lend /proc/kallsyms"], where=f"vm:{lender}")
            count = found.stdout.decode("utf-8", "replace").strip() if ran(found) else ""
            if not count.isdigit() or int(count) == 0:
                raise SystemExit(f"lend-qa S10: lender {lender} has no lend interface")
            col.run("lender-death/refcnt-with-lender", REFCNT)   # R6-R18: the reading before R6-R18, kept as a record
        except BaseException:
            end_lender_death(col, "lender-death", lender, ld_borrower)
            if not ran(found):   # R6-R41: qubesd may still start the lender that a failed or interrupted qvm-run asked for
                late_lender(col, lender, ld_borrower)
            raise
    for race in races:
        vm = cfg["borrowers"][race]
        lender = cfg["lender_domain"] if race == "lender-death" else None
        ended = False   # R6-R49 (qa round 6): whether a touched() timeout already ended the race's throwaways
        try:
            borrower_facts(col, vm)
            race_vcpus(col, race, vm, 2 if lender else RACE_VCPUS)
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
                # R6-R66 (qa round 6): one pinned thread per vCPU; the five other races' threads each sweep their own
                # slice and print only their first read (sliced); A35 F4: lender-death keeps its 2-vCPU every-page run
                cpus, sliced = tuple(range(2 if lender else RACE_VCPUS)), "" if lender else " sliced"
                runner = col.session(f"{race}/guest", ["qvm-run", "-p", "-u", "root", vm,
                                                       f"{col.tool('lend_guest')} run 0 {pages} {len(cpus)} "
                                                       f"{cfg['guest_run_ms']}{sliced}"],
                                     where=f"vm:{vm}")
                # the borrower faults the slot in: tear it down under load; C2, R6-R17, R6-R66 (qa round 6): the
                # trigger (the lender's death, too) fires only once every thread of the run touched the window
                missing = touched(runner, cpus)
                if missing:   # R6-R32 (qa round 6): no trigger, and no wait on a wedged borrower
                    timeout = col.private / race / "touched-timeout"
                    timeout.parent.mkdir(parents=True, exist_ok=True)
                    stopped = "without the lender's death" if lender else f"before the {race} race's trigger"
                    timeout.write_text(f"no OBS line from the run's thread on vCPU {sorted(missing)} within 120 s: "
                                       f"collect stopped {stopped}\n")
                    # R6-R49 (qa round 6): the throwaways end first, which ends the borrower's qrexec connection;
                    # then the run and the probe, each within a bound no blocked reader can hold, recorded (R6-R42)
                    end_lender_death(col, race, lender, vm)
                    ended = True
                    for session in (runner, p):
                        end_session(session, TOUCHED_CLOSE_S)
                    raise SystemExit(f"lend-qa S10: {race}: the run's thread on vCPU {sorted(missing)} printed no OBS "
                                     "line within 120 s")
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
                settled(col, race, after_lender_death(col, race, (vm, xid), (lender, lender_xid), pages))
        except BaseException:
            # R6-R13, R6-R31: whatever fails once the lender may run, the race's borrower and the lender end: after
            # set-target a lender left running keeps device-model authority over the borrower (the next set-target meets
            # -EBUSY), and before it a running lender stops the next collect at lender-absent
            if lender and not ended:
                end_lender_death(col, race, lender, vm)
            raise
    end_s10(col, cfg, f, slot)


def end_s10(col: Collector, cfg: dict, f: dict, slot: int) -> None:
    """S10's end: the XID reuse part when asked for; then, R6-R39 (qa round 6), every borrower of the context's that still
    runs ends (end_borrowers) before the after-baselines, since a running borrower holds dom0 privcmd references.
    R6-R69 (qa round 6): and only once the units of every S10 domain that ran stopped (s10_units_gone) and the privcmd
    count is back (s10_refcnt_back), as they stop and drop their references after their domain is gone; with who holds
    /dev/xen/privcmd after."""
    if f.get("reuse_xid"):
        reuse(col, cfg, slot)
    end_borrowers(col, cfg)
    s10_units_gone(col, s10_xids(col, cfg))
    s10_refcnt_back(col)
    kunit_cite(col, [kunit.SUITE])
    col.run("baseline/refcnt-after", ["cat", "/sys/module/xen_privcmd/refcnt"])
    col.run("baseline/privcmd-holders-after", PRIVCMD_HOLDERS)
    col.run("baseline/xl-list", ["xl", "list"])
    col.run("baseline/xenstore", ["xenstore-ls", "-f", "/local/domain"])


def s10_borrowers(cfg: dict) -> dict[str, str]:
    """R6-R50 (qa round 6): S10's borrowers by part: each race's, and the XID reuse part's (`reuse`) when the context
    names one. That part runs only with --reuse-xid, but S10's guards do not depend on it."""
    reuse = cfg.get("reuse_borrower")
    return {**cfg["borrowers"], **({"reuse": reuse} if reuse else {})}


def end_borrowers(col: Collector, cfg: dict) -> None:
    """R6-R39, R6-R50 (qa round 6): every borrower of S10's (s10_borrowers) that still runs ends: its XID (`end/<race>-xid`); only while
    XenStore names that XID as the borrower (`end/<race>-name`, the A35 F1 rule), `end/<race>-shutdown` (qvm-shutdown
    --wait --timeout 120) and, if it is still listed under that XID and name (`end/<race>-xid-after`,
    `end/<race>-name-after`), `end/<race>-kill` (qvm-kill). Then `end/gone` (gone()) until none of them is listed and no
    domain is dying; otherwise collect writes the reason to end/borrowers-left and stops."""
    ended = {}
    for race, qube in sorted(s10_borrowers(cfg).items()):
        dom = domid(col, f"end/{race}-xid", qube)
        if dom is None or not throwaway(col, f"end/{race}-name", dom, qube):
            continue
        ended[race] = dom
        col.run(f"end/{race}-shutdown", ["qvm-shutdown", "--wait", "--timeout", "120", qube], timeout=180)
        if domid(col, f"end/{race}-xid-after", qube) == dom and throwaway(col, f"end/{race}-name-after", dom, qube):
            col.run(f"end/{race}-kill", ["qvm-kill", qube])
    if not gone(col, "end/gone", set(ended.values())):
        reason = (f"S10's borrowers {sorted(ended)} were still listed, or a domain was dying, after {GONE_READS} "
                  f"`xl list` reads {GONE_S} s apart")
        (col.private / "end").mkdir(parents=True, exist_ok=True)
        (col.private / "end" / "borrowers-left").write_text(reason + "\n")
        raise SystemExit(f"lend-qa S10: {reason}")


def s10_xids(col: Collector, cfg: dict) -> list[int]:
    """R6-R69 (qa round 6): the XID of every S10 domain that ran, as its records name it (verify's S10 domains): each
    race's borrower (`<race>/window-xid`), lender-death's lender (`lender-death/lender-xid`), and the XID reuse part's
    old and new borrower (`reuse/old-window-xid`, `reuse/new-window-xid`)"""
    obs = [*(f"{race}/window-xid" for race in cfg["borrowers"]), "lender-death/lender-xid", "reuse/old-window-xid",
           "reuse/new-window-xid"]
    return sorted({int(text) for text in (col.out(o).strip() for o in obs) if text.isdigit()})


def s10_units_gone(col: Collector, xids: list[int]) -> None:
    """R6-R69 (qa round 6): once end_borrowers ended S10's borrowers, every `*@<xid>.service` unit of the S10 domains
    `xids` (`end/domain-units-<n>`, `systemctl show` only: collect never stops a unit itself), 1 s apart until each unit
    listed is inactive or failed with no control group, at most UNITS_GONE_READS times. Otherwise collect writes why, with
    the last listing, to end/units-left and goes on to the after-baselines: a unit left running is a result of S10's
    (workers-gone), not a reason to stop."""
    if not xids:
        return
    argv, proc = [*UNITS_SHOW, *(f"*@{xid}.service" for xid in xids)], None
    for n in range(UNITS_GONE_READS):
        proc = col.run(f"end/domain-units-{n}", argv)
        if ran(proc) and not units_running(proc.stdout.decode("utf-8", "replace")):
            return
        time.sleep(1)
    left = col.private / "end" / "units-left"
    left.parent.mkdir(parents=True, exist_ok=True)
    left.write_text(f"units of S10's domains {xids} still running after {UNITS_GONE_READS} listings 1 s apart; the last:\n"
                    + (proc.stdout.decode("utf-8", "replace") if proc is not None else "(none)\n"))


def s10_refcnt_back(col: Collector) -> None:
    """R6-R69 (qa round 6): then xen_privcmd's refcnt every SETTLE_S s (`end/refcnt-<n>`) until two reads in a row give
    refcnt-before's count, at most REFCNT_READS times: a domain's start and teardown move the count a lot, and its last
    references may take minutes to go. Otherwise collect lists who holds /dev/xen/privcmd (`end/privcmd-holders`),
    writes why, the last reads and that listing to end/refcnt-unsettled, and goes on to the after-baselines: a reference
    left is a result of S10's (back-to-baseline), not a reason to stop."""
    before, reads = col.out("baseline/refcnt-before").strip(), []
    for n in range(REFCNT_READS if before.isdigit() else 0):   # an unreadable count before has nothing to come back to
        proc = col.run(f"end/refcnt-{n}", REFCNT)
        reads.append(proc.stdout.decode("utf-8", "replace").strip() if ran(proc) else None)
        if reads[-2:] == [before, before]:
            return
        time.sleep(SETTLE_S)
    holders = col.run("end/privcmd-holders", PRIVCMD_HOLDERS)
    unsettled = col.private / "end" / "refcnt-unsettled"
    unsettled.parent.mkdir(parents=True, exist_ok=True)
    unsettled.write_text(f"xen_privcmd's refcnt did not read refcnt-before's {before!r} twice in a row, {SETTLE_S} s apart, "
                         f"in {len(reads)} reads (the last {reads[-3:]}); /dev/xen/privcmd holders:\n"
                         + (holders.stdout.decode("utf-8", "replace") if holders is not None else "(none)\n"))


def gone(col: Collector, obs: str, doms: set[int]) -> bool:
    """R6-R39, R6-R41 (qa round 6): `xl list` (`obs`: the last of up to GONE_READS reads GONE_S s apart) until none of
    `doms` is listed and no domain is dying; whether it got there"""
    for _ in range(GONE_READS):
        proc = col.run(obs, ["xl", "list"])
        try:
            rows = xl_rows(proc.stdout.decode("utf-8", "replace")) if ran(proc) else None
        except Unparseable:
            rows = None
        if rows is not None and not doms & rows.keys() and not any(r["state"].endswith("d") for r in rows.values()):
            return True
        time.sleep(GONE_S)
    return False


def no_other_borrower(col: Collector, cfg: dict) -> None:
    """R6-R30, R6-R44 (qa round 6): right before the lender starts, `xl list` (`lender-death/pre-xl-list`). collect stops
    when it cannot read it, or when any borrower of S10's runs (s10_borrowers: lender-death's own and the XID reuse
    part's included, R6-R50): nothing of S10's may run before S10 starts, since the lender-death part's readings before
    and after must see the same domains."""
    listing = col.run("lender-death/pre-xl-list", ["xl", "list"])
    try:
        names = {row["name"] for row in xl_rows(listing.stdout.decode("utf-8", "replace")).values()} if ran(listing) else None
    except Unparseable:
        names = None
    if names is None:
        raise SystemExit("lend-qa S10: lender-death/pre-xl-list: `xl list` could not be read before the lender starts")
    running = sorted(names & set(s10_borrowers(cfg).values()))
    if running:
        raise SystemExit(f"lend-qa S10: S10's borrowers {running} run before S10 starts them: shut them down, so that "
                         "the lender-death part's readings before and after see the same domains")


def race_vcpus(col: Collector, race: str, vm: str, want: int) -> None:
    """R6-R66 (qa round 6): `borrowers/<vm>/vcpus` (`qvm-prefs <vm> vcpus`); the race's run pins one thread on each of
    `want` vCPUs, so collect stops before a race whose throwaway has another vCPU count"""
    proc = col.run(f"borrowers/{vm}/vcpus", ["qvm-prefs", vm, "vcpus"])
    got = proc.stdout.decode("utf-8", "replace").strip() if ran(proc) else "unread"
    if got != str(want):
        raise SystemExit(f"lend-qa S10: {race}: throwaway {vm} has vcpus {got}, not the {want} its run pins a thread on: "
                         f"set qvm-prefs {vm} vcpus {want}")


def end_lender_death(col: Collector, race: str, lender: str | None, borrower: str, step: str = "cleanup") -> None:
    """R6-R13, R6-R31, R6-R41 (qa round 6): the race's borrower and the lender (R6-R66: a race without one, its borrower
    alone) end, each by its domid at this moment
    (`<race>/<step>-<role>-xid`), destroyed only while XenStore names it as the throwaway qube the context names
    (`<race>/<step>-<role>-name`, `<race>/<step>-<role>-destroy`); then `<race>/<step>-gone` (gone()) until neither is
    listed and no domain is dying. If they stay, collect writes the reason to <race>/<step>-left; what collect then
    reports is the failure that led here."""
    doms = set()
    for role, qube in (("borrower", borrower), ("lender", lender)) if lender else (("borrower", borrower),):
        dom = domid(col, f"{race}/{step}-{role}-xid", qube)
        if dom is not None and throwaway(col, f"{race}/{step}-{role}-name", dom, qube):
            col.run(f"{race}/{step}-{role}-destroy", ["xl", "destroy", str(dom)])
            doms.add(dom)
    if doms and not gone(col, f"{race}/{step}-gone", doms):
        reason = f"d{sorted(doms)} still listed, or a domain dying, after {GONE_READS} `xl list` reads {GONE_S} s apart"
        (col.private / race).mkdir(parents=True, exist_ok=True)
        (col.private / race / f"{step}-left").write_text(reason + "\n")
        print(f"lend-qa {col.case}: {race}: {step}: {reason}", file=sys.stderr)   # R6-R48: beside the failure that led here


def late_lender(col: Collector, lender: str, borrower: str) -> None:
    """R6-R41 (qa round 6): after a failed or interrupted lender-kallsyms, qubesd may still start the lender that
    qvm-run asked for: for up to LATE_START_S s, `xl domid` of the lender once a second (`lender-death/late-xid`); when it
    appears, it ends as end_lender_death() ends it (`lender-death/late-*`)"""
    for n in range(LATE_START_S):
        if n:
            time.sleep(1)
        if domid(col, "lender-death/late-xid", lender) is not None:
            end_lender_death(col, "lender-death", lender, borrower, step="late")
            return


def kill_pipe_holders(proc: subprocess.Popen) -> list[int]:
    """R6-R49 (qa round 6): SIGKILL to every process but collect that holds the session's stdout or stderr pipe: qvm-run,
    and the qrexec-client it started, which inherits both and keeps them open once qvm-run is gone, wherever it was
    reparented. Each is found by the pipe's inode in /proc/<pid>/fd, through a pidfd taken before that look, so a PID
    reused meanwhile is never signalled. Returns the PIDs signalled."""
    pipes = {f"pipe:[{os.fstat(stream.fileno()).st_ino}]" for stream in (proc.stdout, proc.stderr)}
    killed = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            pidfd = os.pidfd_open(int(entry.name))
        except OSError:
            continue
        try:
            if any(os.readlink(fd) in pipes for fd in (entry / "fd").iterdir()):
                signal.pidfd_send_signal(pidfd, signal.SIGKILL)
                killed.append(int(entry.name))
        except OSError:
            pass
        finally:
            os.close(pidfd)
    return killed


def end_session(session: Session, timeout: float) -> None:
    """R6-R49 (qa round 6): the session ends and is recorded within about `timeout` s, even one whose output never
    reaches EOF. Session.close() kills qvm-run alone, then blocks for ever closing a pipe whose reader thread holds the
    pipe's lock while it waits for data that qvm-run's qrexec-client child never sends. collect's sessions run in
    collect's own process group, so instead every process that holds the session's pipes is killed
    (kill_pipe_holders) and the readers reach EOF; once they ended, Session.close() records the session. A reader that
    still blocks keeps its pipe open, and the session is recorded as far as it got (Session._write), unclosed."""
    kill_pipe_holders(session.proc)
    for reader in session.readers:
        reader.join(timeout)
    if not any(reader.is_alive() for reader in session.readers):
        session.close(timeout)
        return
    with contextlib.suppress(subprocess.TimeoutExpired):
        session.proc.wait(timeout)
    end, events = now(), list(session.events)
    session._write(session.obs, events, session.proc.returncode, session.t0, end)
    if session.tail:
        obs, start, t0 = session.tail
        session._write(obs, events[start:], session.proc.returncode, t0, end)


def touched(runner: Session, cpus: tuple[int, ...], timeout: float = 120) -> set[int]:
    """R6-R17 (qa round 6): until the run's thread on each of `cpus` printed its first OBS line (it read a page of the
    window), in either order, or `timeout` s passed. One loop reads every OBS line: Session.expect drops the lines before
    its match, so a wait for one vCPU's line and then the other's would miss a line the second printed first. Returns the vCPUs whose thread printed none in time (R6-R32)."""
    left, deadline = set(cpus), time.monotonic() + timeout
    while left and (line := runner.expect(r"^OBS ", deadline - time.monotonic())) is not None:
        left -= {cpu for cpu in left if line.startswith(f"OBS thread={cpu} cpu={cpu} ")}
    return left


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


def after_lender_death(col: Collector, race: str, borrower: tuple[str, int], lender: tuple[str, int], pages: int) -> bool:
    """A35 F4: after the lender died, two reads of the run's pages in the borrower, each pinned by lend-guest: first on
    vCPU 1 (`access-other`), then on vCPU 0 (`access-faulted`); qvm-run never starts the borrower again (a crash ends
    it), and stops a read after ACCESS_TIMEOUT s. R6-R68 (qa round 6): with -v, since -p lowers qvm-run's verbosity to 0,
    at which it says nothing of a qube that is not running; so a read of a borrower Xen crashed ends with exactly "Qube
    '<qube>' not started". Then its vCPUs. A35 F1: collect destroys
    both throwaway qubes by domid, each only while XenStore still names it so, lists the domains until neither domid is
    listed and none is dying (`gone`: the last of up to 150 tries 0.2 s apart), and keeps Xen's console. Returns
    whether the listing got there (R6-R18)."""
    (qube, xid), (lender_qube, lender_xid) = borrower, lender
    for which, cpu in (("other", OTHER_CPU), ("faulted", RUN_CPU)):
        col.run(f"{race}/access-{which}", ["qvm-run", "-v", "-p", "--no-gui", "--no-autostart", "-u", "root", qube,
                                           f"{col.tool('lend_guest')} read 0 {pages} 1 {cpu}"],
                where=f"vm:{qube}", timeout=ACCESS_TIMEOUT)
    col.run(f"{race}/vcpu-list", ["xl", "vcpu-list", qube])
    end_throwaways(col, f"{race}/end", borrower, lender)
    ended = False
    for _ in range(150):
        proc = col.run(f"{race}/gone", ["xl", "list"])
        try:
            rows = xl_rows(proc.stdout.decode("utf-8", "replace")) if ran(proc) else None
        except Unparseable:
            rows = None
        gone = rows is not None and not {xid, lender_xid} & rows.keys()
        if gone and not any(r["state"].endswith("d") for r in rows.values()):
            ended = True
            break
        time.sleep(0.2)
    col.run(f"{race}/xl-dmesg", ["xl", "dmesg"])
    return ended


def page_total(proc: subprocess.CompletedProcess) -> tuple[int, frozenset[int]] | None:
    """R6-R40, R6-R64, R6-R73 (qa round 6): a page snapshot's page total, Xen's free pages plus every domain's tot_pages,
    with the domains it lists; None when the snapshot did not run, cannot be parsed or lists a domain dying. Two
    snapshots agree only when both match: a domain that started or ended between them can leave the total as it was."""
    try:
        free, doms, dying = page_snapshot(proc.stdout.decode("utf-8", "replace")) if ran(proc) else (None, {}, set())
    except Unparseable:
        return None
    return (free + sum(doms.values()), frozenset(doms)) if free is not None and not dying else None


def settled_before(col: Collector) -> None:
    """R6-R64 (qa round 6): S10's page baseline, settled as settled() settles the reading after: before the lender
    starts, the page snapshot (PAGES_ARGV, alternately baseline/pages-before-a and baseline/pages-before-b) every
    SETTLE_S s, until two snapshots in a row give the same page total and the same domains (R6-R73) with no domain
    dying, at most SETTLE_READS times.
    Otherwise collect writes the reason to baseline/settle-failed and stops before the lender starts."""
    last = None
    for n in range(SETTLE_READS):
        before = page_total(col.run(f"baseline/pages-before-{'ab'[n % 2]}", PAGES_ARGV))
        if before is not None and before == last:
            return
        last = before
        time.sleep(SETTLE_S)
    reason = (f"Xen's page total did not read the same twice in a row with no domain dying, {SETTLE_S} s apart, in "
              f"{SETTLE_READS} reads before the lender started")
    (col.private / "baseline" / "settle-failed").write_text(reason + "\n")
    raise SystemExit(f"lend-qa {col.case}: baseline: {reason}")


def settled(col: Collector, race: str, ended: bool) -> None:
    """R6-R18, R6-R40 (qa round 6): once the lender-death part's domains were gone (`ended`), every SETTLE_S s Xen's free
    memory (`xl info`, alternately <race>/free-a and <race>/free-b, kept as records only) and the page snapshot
    (PAGES_ARGV, alternately <race>/pages-a and <race>/pages-b), until two snapshots in a row give the same page total
    and the same domains (R6-R73) with no domain dying, at most SETTLE_READS times; then the domains (<race>/post-xl-list). S10's refcnt-after comes
    later. Otherwise collect writes the reason to <race>/settle-failed and stops."""
    last = None
    for n in range(SETTLE_READS if ended else 0):
        if n:
            time.sleep(SETTLE_S)
        col.run(f"{race}/free-{'ab'[n % 2]}", ["xl", "info"])
        total = page_total(col.run(f"{race}/pages-{'ab'[n % 2]}", PAGES_ARGV))
        if total is not None and total == last:
            col.run(f"{race}/post-xl-list", ["xl", "list"])
            return
        last = total
    reason = (f"Xen's page total did not read the same twice in a row, {SETTLE_S} s apart, in {SETTLE_READS} reads"
              if ended else "the lender or the borrower was still listed, or a domain was dying")
    (col.private / race / "settle-failed").write_text(reason + "\n")
    raise SystemExit(f"lend-qa {col.case}: {race}: {reason}")


def end_throwaways(col: Collector, prefix: str, borrower: tuple[str, int], lender: tuple[str, int]) -> None:
    """A35 F1: destroy the borrower and the lender qube by domid, each only while XenStore still names it as the
    throwaway qube the context names (`<prefix>-<role>-name`, then `<prefix>-<role>-destroy`)"""
    for role, (name, dom) in (("borrower", borrower), ("lender", lender)):
        if throwaway(col, f"{prefix}-{role}-name", dom, name):
            col.run(f"{prefix}-{role}-destroy", ["xl", "destroy", str(dom)])


def stopped_units(col: Collector, sub: str, xid: int) -> None:
    """A26: the units of a borrower instance that stopped (context `stopped_units`, `{xid}` filled in) and every
    thread with its systemd unit. R6-R69 (qa round 6): the units 1 s apart (`<sub>/units-<n>`, `systemctl show` only:
    collect never stops one itself) until each is inactive or failed with no control group, at most UNITS_GONE_READS
    times, as they stop on their own after their domain is gone; then `<sub>/units`, the listing workers-gone judges,
    and the threads."""
    argv = [*UNITS_SHOW, *[u.format(xid=xid) for u in col.cfg["stopped_units"]]]
    for n in range(UNITS_GONE_READS):
        proc = col.run(f"{sub}/units-{n}", argv)
        if ran(proc) and not units_running(proc.stdout.decode("utf-8", "replace")):
            break
        time.sleep(1)
    col.run(f"{sub}/units", argv)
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
