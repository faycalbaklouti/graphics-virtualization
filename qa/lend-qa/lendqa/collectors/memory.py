from __future__ import annotations

import contextlib
import itertools
import os
import re
import time

from ..collect import Collector, Session
from ..common import (CGROUP, DISPLACE_MIN, I915_DROP, I915_MOVES, LENDER_SCOPE, LENDER_UNIT, NOUVEAU_MOVES,
                      RECLAIM_ATTEMPTS, RECLAIM_WAIT, RECLAIMED, TT_SHRINK, WRITE, drained, reclaim_request)
from .lab import (TRACEFS, Phase, PinTrace, RefTrace, borrower_facts, expected_window, guest, lend_memfd, lend_window,
                  lender_probe, page_refs, privcmd_event_switches, probe, ran, resolved_frames)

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
    if col.vendor == "intel":   # allgpu (PLAN A3): no page-reference instrument, see RAW-FORMAT.md S06
        with PinTrace(col, "lend-path-trace.txt"):
            s06_i915(col, vm, xid, first_gfn, nr, slot, size, root)
        return
    if col.vendor == "nvidia":
        with PinTrace(col, "lend-path-trace.txt"):
            s06_nouveau(col, vm, xid, first_gfn, nr, slot, size, root)
        return
    with PinTrace(col, "lend-path-trace.txt"), RefTrace(col, "refs/linux-trace.txt"):
        s06_lend_and_evict(col, vm, xid, first_gfn, nr, slot, size, root)


def s06_preflight(col: Collector) -> None:
    """allgpu (PLAN A3): what S06's moves need on an Intel host, checked before collect changes anything (lab.probe_lender's
    `ready`): an active swap area in dom0 with room for the BO, since i915's shrinker releases a WILLNEED object's pages
    only when swap is available (Linux v7.3.7 gem/i915_gem_shrinker.c:22-39, checked at :210) and the reclaim pushes them
    there; and cgroup v2 with its memory controller, which the lender's unit needs for memory.reclaim. Nothing on an AMD
    host."""
    if col.vendor != "intel":
        return
    swaps = col.run("preflight/swaps", ["cat", "/proc/swaps"])
    rows = [line.split() for line in (swaps.stdout.decode() if ran(swaps) else "").splitlines()[1:]]
    free = sum(int(r[2]) - int(r[3]) for r in rows if len(r) == 5 and r[2].isdigit() and r[3].isdigit()) * 1024
    if free < int(col.cfg["bo_bytes"]):
        raise SystemExit(f"lend-qa S06: dom0 has no active swap area with room for the BO ({free} bytes free in /proc/swaps)")
    controllers = col.run("preflight/cgroup-controllers", ["cat", f"{CGROUP}/cgroup.controllers"])
    if "memory" not in (controllers.stdout.decode() if ran(controllers) else "").split():
        raise SystemExit(f"lend-qa S06: {CGROUP} offers no cgroup v2 memory controller, which memory.reclaim needs")


def lender_cgroup(col: Collector) -> str:
    """allgpu (PLAN A3): the cgroup directory of the lender's unit (LENDER_UNIT), read once the probe runs in it; it must
    have memory.reclaim (a memory controller), and collect stops before the probe lends anything otherwise"""
    shown = col.run("lender-cgroup", ["systemctl", "show", "--property=ControlGroup", "--value", LENDER_UNIT])
    path = shown.stdout.decode().strip() if ran(shown) else ""
    cgroup = f"{CGROUP}{path}"
    if not path.startswith("/") or not ran(col.run("lender-reclaim", ["test", "-w", f"{cgroup}/memory.reclaim"])):
        raise SystemExit(f"lend-qa S06: the lender's unit {LENDER_UNIT} has no cgroup with memory.reclaim ({path!r})")
    return cgroup


def numbered(p: Session):
    """round 6 (review 5 F1): p.command with each command sent as `id=<n> <command>`, n counting from 1, so that lend-probe
    names in each line the command it answers (RAW-FORMAT.md 2.1)"""
    ids = itertools.count(1)
    return lambda line, key: p.command(f"id={next(ids)} {line}", key)


def probe_field(line: str | None, key: str) -> str:
    m = re.search(rf"\b{key}=(\S+)", line or "")
    if m is None or " result=ok" not in line:
        raise SystemExit(f"lend-qa S06: lend-probe printed {line!r}, not a successful line with {key}=")
    return m.group(1)


@contextlib.contextmanager
def one_cpu(col: Collector, step: str):
    """allgpu (review 2 F2): collect, and every process it starts inside, runs on one CPU of collect's affinity (the
    lowest); cpu-<step>, a process started there, shows that it is pinned to it. A freed page joins the per-CPU free list
    of the CPU that frees it, and an allocation takes the top of its own CPU's list first (Linux v7.3.7 mm/page_alloc.c
    free_frozen_page_commit(), rmqueue_pcplist()), so the reclaim's frees and the displacement's allocations meet there."""
    allowed = os.sched_getaffinity(0)
    os.sched_setaffinity(0, {min(allowed)})
    try:
        col.run(f"cpu-{step}", ["grep", "^Cpus_allowed_list:", "/proc/self/status"])
        yield
    finally:
        os.sched_setaffinity(0, allowed)


def reclaim(col: Collector, step: str, cgroup: str) -> None:
    """allgpu (review 2 F1): asks the lender unit's memory.reclaim for all of its swap-backed memory (reclaim-<step>-<n>,
    the reclaim_request of memory-stat-<step>-<n>) until its memory.stat reads show its shmem pages gone (drained), at
    most RECLAIM_ATTEMPTS times, RECLAIM_WAIT apart. An ask may answer EAGAIN while swap writes are in flight; a later
    one frees the pages they wrote. A unit that never drains ends the loop after the last ask, and verify fails the
    move."""
    stats: list[str] = []
    for n in range(1, RECLAIM_ATTEMPTS + 2):
        stat = col.run(f"memory-stat-{step}-{n}", ["cat", f"{cgroup}/memory.stat"])
        stats.append(stat.stdout.decode() if ran(stat) else "")
        if drained(stats) or n > RECLAIM_ATTEMPTS:
            return
        request = reclaim_request(stats[-1])
        if request is None:
            raise SystemExit(f"lend-qa S06: {cgroup}/memory.stat names no {', '.join(RECLAIMED)} bytes")
        col.run(f"reclaim-{step}-{n}", ["sh", "-c", WRITE, "sh", request, f"{cgroup}/memory.reclaim"])
        time.sleep(RECLAIM_WAIT)


def fill(held: Session, size: int, hold: str = "hold-i915") -> None:
    """allgpu (review 2 F2, review 3 F1): the displacement probe holds max(4 x the BO's bytes, DISPLACE_MIN) of each
    page type the BO's refault could take. The refault allocates order-0 pages with i915's mapping gfp, GFP_HIGHUSER |
    __GFP_RECLAIMABLE (Linux v7.3.7 gem/i915_gem_shmem.c:566), from the per-CPU list of that type, and a freed page joins
    the list of its pageblock's type, reclaimable or movable. i915 makes its objects on its huge=within_size mount
    (:672-676), so only objects of one page get order-0 reclaimable pages (one of 16 MiB gets huge folios, from other
    lists): `hold-i915` makes that many objects of one page each; a memfd of as many pages takes movable ones, filled
    through its mapping. Each command carries its id (numbered). A command the probe refuses stops collect."""
    pages = max(4 * size, DISPLACE_MIN) // 4096
    command = numbered(held)
    for line, key in ((f"{hold} {pages}", "HOLD"), (f"memfd m {pages}", "MEMFD"), ("mmap m rw", "MMAP"),
                      ("pattern m", "PATTERN")):
        answer = command(line, key)
        if answer is None or " result=ok" not in answer:
            raise SystemExit(f"lend-qa S06: the displacement probe answered `{line}` with {answer!r}")


@contextlib.contextmanager
def swapped_out(col: Collector, step: str, cgroup: str, size: int, *, drain=None, hold: str = "hold-i915"):
    """allgpu (review 2 F1, F2): the move's reclaim (reclaim), then the steps inside while a second lend-probe,
    displace-<step>, outside the lender's unit, holds the frames the reclaim freed (fill), so that the guest's refault gets
    other frames: the page allocator hands a CPU's most recently freed page out first. The probe starts, and the reclaim
    runs, on one CPU (one_cpu), whose lists then hold the BO's freed pages; the probe ends once the steps inside did."""
    with one_cpu(col, step):
        held = probe(col, f"displace-{step}")
        try:
            if drain is None:
                reclaim(col, step, cgroup)
            else:
                drain(col, step)
            fill(held, size, hold=hold)
        except BaseException:
            held.close()
            raise
    try:
        yield
    finally:
        held.close()


def s06_i915(col: Collector, vm: str, xid: int, first_gfn: int, nr: int, slot: int, size: int, root: str) -> None:
    """allgpu (PLAN A3): S06 on an Intel host. lend-probe runs in the lender's unit (LENDER_SCOPE) and lends an i915 BO
    (`bo-i915`). Each move (I915_MOVES) writes I915_DROP to i915_gem_drop_caches, which releases the BO's shmem pages and
    revokes the CPU mapping the slot lends, then asks the unit's memory.reclaim for its swap-backed memory until its
    shmem pages are gone (swapped_out, review 2 F1), which pushes them to swap, since the shrinker never writes them back
    itself (Linux v7.3.7 gem/i915_gem_shmem.c:338-347). fdinfo-after-<move> reads the BO's render fd, which holds the BO
    alone, before the guest's check faults the BO in again, on new frames while a displacement holds the freed ones
    (review 2 F2). Between the moves the lender's GPU runs a batch that writes nothing, on a render fd of its own
    (`gpu-batch`): an iGPU has no VRAM, and execbuffer pins a BO's existing pages, so no GPU use moves the BO. Round 6
    (review 5 F1): each command carries its id (numbered); `pattern b` writes the tag of the BO's mapping, which its MMAP
    line shows, into the BO's pages as their generation, which the guest's checks and `readback b` read back."""
    pages = size // 4096
    p = lender_probe(col, "probe", scope=LENDER_SCOPE)
    command = numbered(p)
    cgroup = lender_cgroup(col)
    with Phase(col, "setup", last=False):
        command(f"restrict {xid}", "RESTRICT")
        command(f"open {xid} {first_gfn:#x} {nr}", "OPEN")
        bo = command(f"bo-i915 b {size}", "BO")
        tag = probe_field(command("mmap b rw", "MMAP"), "tag")
        command(f"slot-add {slot} b {first_gfn:#x} {pages} rw", "SLOT")
        command("pattern b", "PATTERN")
        guest(col, "guest-check-setup", vm, f"check 0 {pages} {tag}")
        command("memfd g 1", "MEMFD")
        command("mmap g rw", "MMAP")
        gup = command("gup-control g", "GUP_CONTROL")
    fdinfo = f"/proc/{probe_field(gup, 'pid')}/fdinfo/{probe_field(bo, 'fd')}"
    for step in I915_MOVES:
        if step != I915_MOVES[0]:
            command("gpu-batch", "GPU_BATCH")
        with Phase(col, step, first=False, last=step == I915_MOVES[-1]):
            col.run(f"drop-caches-{step}", ["sh", "-c", WRITE, "sh", I915_DROP, f"{root}/i915_gem_drop_caches"])
            with swapped_out(col, step, cgroup, size):
                col.run(f"fdinfo-after-{step}", ["cat", fdinfo])
                guest(col, f"guest-check-{step}", vm, f"check 0 {pages} {tag}")
    command("readback b", "READBACK")
    p.close()


def tt_shrink_move(col: Collector, step: str) -> None:
    limit = RECLAIM_ATTEMPTS + 1
    n = 1
    while n <= limit:
        res = col.run(f"tt-shrink-{step}-{n}", ["cat", TT_SHRINK])
        if ran(res) and res.stdout.decode().strip() == "0":
            return
        n += 1


def s06_nouveau(col: Collector, vm: str, xid: int, first_gfn: int, nr: int, slot: int, size: int, root: str) -> None:
    _ = root
    bo_pages = size // 4096
    p = lender_probe(col, "probe")
    send = numbered(p)
    with Phase(col, "setup", last=False):
        send(f"restrict {xid}", "RESTRICT")
        send(f"open {xid} {first_gfn:#x} {nr}", "OPEN")
        send(f"bo-nouveau b {size}", "BO")
        gen_tag = probe_field(send("mmap b rw", "MMAP"), "tag")
        send(f"slot-add {slot} b {first_gfn:#x} {bo_pages} rw", "SLOT")
        send("pattern b", "PATTERN")
        guest(col, "guest-check-setup", vm, f"check 0 {bo_pages} {gen_tag}")
        send("memfd g 1", "MEMFD")
        send("mmap g rw", "MMAP")
        send("gup-control g", "GUP_CONTROL")
    for step in NOUVEAU_MOVES:
        with Phase(col, step, first=False, last=step == NOUVEAU_MOVES[-1]):
            with swapped_out(col, step, "", size, drain=tt_shrink_move, hold="hold-nouveau"):
                guest(col, f"guest-check-{step}", vm, f"check 0 {bo_pages} {gen_tag}")
    send("readback b", "READBACK")
    p.close()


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
