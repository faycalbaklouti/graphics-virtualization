from __future__ import annotations

import contextlib
import os
import re
import time

from ..collect import Collector, Session
from .lab import (TRACEFS, Phase, PinTrace, RefTrace, borrower_facts, expected_window, guest, lend_memfd, lend_window,
                  lender_probe, page_refs, privcmd_event_switches, resolved_frames)

S05_PARTS = ("pageout", "move-pages", "truncate")
#: R6-R70 (qa round 6): privcmd's per-fault tracepoints, off while S07's sweep part faults its whole slot in
FAULT_EVENTS = ("privcmd_lend_fault", "privcmd_lend_resolve", "privcmd_lend_reply")


@contextlib.contextmanager
def fault_events_off(col: Collector, rel: str):
    """R6-R70 (qa round 6): the steps inside run with privcmd's per-fault tracepoints (FAULT_EVENTS) off and every other
    xen_privcmd event as the phase set it, and the switches are read back after each change (<rel>-events-off,
    <rel>-events-on). S07's sweep part faults in its whole slot first, 262144 pages with three events each, more than
    any per-CPU ring buffer of TRACE_BUFFER_KB holds, and no S07 check reads those events; the sweep's invalidate and
    revoke events stay on. Raising buffer_size_kb instead would cost dom0 48 MiB of ring buffer per vCPU."""
    switches = [TRACEFS / "events" / "xen_privcmd" / event / "enable" for event in FAULT_EVENTS]
    for path in switches:
        path.write_text("0\n")
    col.run(f"{rel}-events-off", ["grep", "-H", ".", *map(str, privcmd_event_switches())])
    try:
        yield
    finally:
        for path in switches:
            path.write_text("1\n")
        col.run(f"{rel}-events-on", ["grep", "-H", ".", *map(str, privcmd_event_switches())])


def s05(col: Collector) -> None:
    cfg = col.cfg
    parts = os.environ.get("LEND_QA_STAGE", ",".join(S05_PARTS)).split(",")
    slot, pages = int(cfg["expect"]["slot"]), int(cfg["expect"]["pages"])
    for part in parts:
        vm = cfg["truncate_borrower"] if part == "truncate" else cfg["borrower"]
        borrower_facts(col, vm)
        xid, first_gfn, nr = expected_window(col, f"{part}/window", vm)
        if part == "truncate":
            with Phase(col, part):
                p = lender_probe(col, f"{part}/probe")
                lend_memfd(p, xid, first_gfn, nr, slot, "t", 16)
                p.command("pattern t 3", "PATTERN")
                guest(col, f"{part}/guest-check", vm, "check 0 16 3")
                p.command("truncate t 0", "TRUNCATE")
                guest(col, f"{part}/guest-write", vm, "write 0 4")
                p.close()
            col.run(f"{part}/xl-dmesg", ["xl", "dmesg"])
            continue
        col.run(f"{part}/nodes-online", ["cat", "/sys/devices/system/node/online"])
        col.run(f"{part}/swaps", ["cat", "/proc/swaps"])
        p = lender_probe(col, f"{part}/probe")
        with Phase(col, f"{part}/setup", last=False):   # R6-R53 (qa round 6): chained, see RAW-FORMAT.md 3.1
            lend_memfd(p, xid, first_gfn, nr, slot, "m", pages)
            p.command("pattern m 1", "PATTERN")
            guest(col, f"{part}/guest-check-1", vm, f"check 0 {pages} 1")
            guest(col, f"{part}/guest-fill-2", vm, f"fill 0 {pages} 2")
            p.command("readback m 2", "READBACK")
            p.command("residency m", "RESIDENCY")
        with Phase(col, f"{part}/operation", first=False):
            if part == "pageout":
                p.command("pageout m", "PAGEOUT")
                p.command("residency m", "RESIDENCY")
                guest(col, f"{part}/guest-check-2", vm, f"check 0 {pages} 2")
                p.command("residency m", "RESIDENCY")
            else:
                p.command("nodes m", "NODE")
                p.command(f"move-pages m {cfg['target_node']}", "MOVED")
                p.command("nodes m", "NODE")
                guest(col, f"{part}/guest-check-3", vm, f"check 0 {pages} 2")
            p.command("readback m 2", "READBACK")
        p.close()


def debugfs_dir(col: Collector) -> str:
    listing = col.run("debugfs-list", ["sh", "-c", "grep -l . /sys/kernel/debug/dri/*/name | xargs grep -H ."]).stdout.decode()
    slot = col.cfg["expect"]["gpu_pci_slot"]
    m = next((re.match(r"^(.*)/name:", l) for l in listing.splitlines() if slot in l), None)
    if m is None:
        raise SystemExit(f"lend-qa S06: no DRM debugfs directory names {slot}")
    return m.group(1)


def s06(col: Collector) -> None:
    cfg, vm = col.cfg, col.cfg["borrower"]
    slot, size = int(cfg["expect"]["slot"]), int(cfg["bo_bytes"])
    root = debugfs_dir(col)
    col.run("debugfs-name", ["cat", f"{root}/name"])
    borrower_facts(col, vm)
    xid, first_gfn, nr = expected_window(col, "window", vm)
    with PinTrace(col, "lend-path-trace.txt"), RefTrace(col, "refs/linux-trace.txt"):
        s06_lend_and_evict(col, vm, xid, first_gfn, nr, slot, size, root)


def s06_lend_and_evict(col: Collector, vm: str, xid: int, first_gfn: int, nr: int, slot: int, size: int, root: str) -> None:
    pages = size // 4096
    p = lender_probe(col, "probe")
    with Phase(col, "setup", last=False):   # R6-R53 (qa round 6): setup, the evictions and gpu-move are chained
        p.command(f"restrict {xid}", "RESTRICT")
        p.command(f"open {xid} {first_gfn:#x} {nr}", "OPEN")
        p.command(f"bo b {size} vram", "BO")
        p.command("mmap b rw", "MMAP")
        p.command(f"slot-add {slot} b {first_gfn:#x} {pages} rw", "SLOT")
        p.command("pattern b 1", "PATTERN")
        guest(col, "guest-check-setup", vm, f"check 0 {pages} 1")
        p.command("memfd g 1", "MEMFD")      # vmsplice cannot pin the BO's VM_PFNMAP pages
        p.command("mmap g rw", "MMAP")
        p.command("gup-control g", "GUP_CONTROL")
    # R6-R58 (qa round 6): each placement is measured right after its phase, still lent, on the frames the lend path
    # resolved in it (the phase's saved trace): the BO in VRAM after setup and after the GPU use, its pages after each
    # eviction
    window = lend_window(col, "setup", xid, first_gfn, nr)
    page_refs(col, "during", "setup", p.proc.pid, size, resolved_frames(col, "setup", window, first_gfn, pages))
    lent: list[tuple[str, int]] = []      # R6-B3: the BO's frames, measured while lent in the step before
    for domain in col.flags["evict"].split(","):
        col.run(f"gem-info-before-{domain}", ["cat", f"{root}/amdgpu_gem_info"])
        with Phase(col, f"evict-{domain}", first=False, last=False):
            col.run(f"evict-{domain}", ["cat", f"{root}/amdgpu_evict_{domain}"])
            if lent:
                page_refs(col, "before", domain, p.proc.pid, size, lent)
            guest(col, f"guest-check-{domain}", vm, f"check 0 {pages} 1")
        lent = page_refs(col, "during", domain, p.proc.pid, size,
                         resolved_frames(col, f"evict-{domain}", window, first_gfn, pages))
        col.run(f"gem-info-after-{domain}", ["cat", f"{root}/amdgpu_gem_info"])
    col.run("gem-info-before-gpu", ["cat", f"{root}/amdgpu_gem_info"])
    with Phase(col, "gpu-move", first=False):                  # decision 4: the lender's own GPU work moves the BO back to VRAM
        p.command("gpu-use b", "GPU_USE")
        guest(col, "guest-check-gpu", vm, f"check 0 {pages} 1")
    page_refs(col, "during", "gpu", p.proc.pid, size, resolved_frames(col, "gpu-move", window, first_gfn, pages))
    col.run("gem-info-after-gpu", ["cat", f"{root}/amdgpu_gem_info"])
    p.command("readback b 1", "READBACK")
    p.close()


def wait_all_seen(runner: Session, pages: int, timeout: float = 120) -> None:
    """F7: the rounds start only once lend-guest has seen every hot page (one OBS line per page at least)."""
    seen: set[int] = set()
    deadline = time.monotonic() + timeout
    while len(seen) < pages:
        line = runner.expect(r"^OBS ", timeout=max(0.1, deadline - time.monotonic()))
        if line is None:
            raise SystemExit(f"lend-qa S07: lend-guest saw {len(seen)} of {pages} hot pages within {timeout:.0f} s")
        seen.add(int(re.search(r"\bpage=(\d+)", line).group(1)))


def relay_refaults(p: Session, runner: Session, result_key: str, timeout: float = 60) -> str | None:
    """Decision 8 (round 3): before each next punch lend-probe prints `AWAIT name=<b> gen=<g>` and waits. collect
    answers `resident <g>` once lend-guest has printed an OBS line of generation g: the guest faulted a page of the last
    round back in, so the next round finds a frame lent. A guest that does not within `timeout` stops collect.
    Returns the probe's result line."""
    while True:
        line = p.expect(rf"^(?:AWAIT|{result_key}|USAGE)\b", timeout=3600)
        if line is None or not line.startswith("AWAIT "):
            return line
        gen = int(re.search(r"\bgen=(\d+)", line).group(1))
        if runner.expect(rf"^OBS .*\bgen={gen}\b", timeout=timeout) is None:
            raise SystemExit(f"lend-qa S07: lend-guest printed no OBS line of generation {gen} within {timeout:.0f} s")
        p.send(f"resident {gen}")


def s07(col: Collector) -> None:
    cfg, f = col.cfg, col.flags
    vm, slot = cfg["borrower"], int(cfg["slot"])
    hot, rounds, vcpus = int(f["hot_pages"]), int(f["rounds"]), int(f["vcpus"])
    borrower_facts(col, vm)
    xid, first_gfn, nr = expected_window(col, "window", vm)
    col.run("tsc-cpu-flags", ["grep", "-m1", "^flags", "/proc/cpuinfo"])   # decision 5: is the TSC invariant?
    col.run("tsc-xen-keys", ["xl", "debug-keys", "s"])
    col.run("tsc-xen-dmesg", ["xl", "dmesg"])
    for part in ("refault", "no-service", "sweep"):
        pages = nr if part == "sweep" else hot
        p = lender_probe(col, f"{part}/probe")
        with Phase(col, part):
            lend_memfd(p, xid, first_gfn, nr, slot, "h", pages)
            p.command("pattern h 1", "PATTERN")
            if part == "sweep":
                # R6-R55 (qa round 6): by default the guest reads every page of the slot first, so the sweep
                # revokes a fully lent 1 GiB; R6-R70: with the per-fault tracepoints off
                with fault_events_off(col, f"{part}/touch"):
                    guest(col, f"{part}/guest", vm, f"check 0 {cfg.get('sweep_touch_pages', pages)} 1")
                p.command("sweep h", "SWEEP", timeout=60)
            else:
                runner = col.session(f"{part}/guest", ["qvm-run", "-p", "-u", "root", vm,
                                                       f"{col.tool('lend_guest')} run 0 {hot} {vcpus} {cfg['guest_run_ms']}"],
                                     where=f"vm:{vm}")
                wait_all_seen(runner, hot)
                p.send(f"rounds h {rounds} punch await" if part == "refault" else f"rounds-helper h {rounds} await")
                relay_refaults(p, runner, "ROUNDS|HELPER")
                runner.close(timeout=int(cfg["guest_run_ms"]) // 1000 + 120)
        p.command(f"slot-del {slot}", "SLOT")
        p.close()
