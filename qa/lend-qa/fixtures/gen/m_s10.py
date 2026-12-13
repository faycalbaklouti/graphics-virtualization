"""S10 `--race del,munmap,exec,close,borrower-death,lender-death --reuse-xid` fixtures.

RAW-FORMAT.md section 4, S10. Each race has its own throwaway borrower (doms 21-25 and 27) running `lend-guest run 0
64 4 ... sliced` on 4 vCPUs (R6-R66), lender-death's `lend-guest run 0 64 2 ...` on 2; Xen leases 31-36, privcmd
windows 18-22 in dom0 and window 1 in the driver domain lend-driver (dom 26). collect triggers each teardown once every
thread of the run printed its first OBS line, so the borrower is still faulting pages in: frames are lent, and one
fault is in flight when Xen's first revoke after the last LEND_MAP begins.

- del: the in-flight fault's worker finds the slot dead and answers FAIL; Xen crashes the borrower, whose destruction
  tears the window down (LEND_CLOSE 2). munmap: the fault's resolve meets the unmapped VMA (rc -14), FAIL, crash,
  LEND_CLOSE 2. exec: RELEASE revokes and marks the slot lost, the fault fails, then the O_CLOEXEC fd closes the
  window (LEND_CLOSE 0) before the crashed borrower is destroyed. close: lend_destroy() turned the interrupts off, so
  the fault Xen sends is never claimed; Xen's CLOSE (reason 0) fails it (LEND_FAULT_DONE reply 2) and the borrower
  crashes. In del and munmap the probe's exit finds a window Xen already tore down: only the close is traced.
- borrower-death: collect destroys the borrower while privcmd resolves a fault; the dead vCPU never resumes (no
  LEND_FAULT_DONE), Xen's teardown ends in LEND_CLOSE 2, and the probe's exit revokes into -ESRCH.
- lender-death: lend-probe runs in lend-driver and holds slot 1 when collect destroys lend-driver: LEND_CLOSE 3, then
  the quiesce fails the claimed fault, which crashes dom 27. dom0's tracefs sees nothing of the driver's kernel.
- reuse: lend-reuse (dom 28, lease 37) faults 16 pages in; collect destroys it with the lending fd open (LEND_CLOSE
  2). On the dead window (A25) the stale `slot-del 1` revokes into -ESRCH and succeeds, `slot-add 2` gets ESRCH, the
  punch revokes nothing, the foreign map of the dying dom 28 gets ESRCH, and `xl list` shows the dying dom 28.
  close-lending closes the fd, dom 28 is gone, and the new dom 28 (lease 38) gets a clean window; the stale process
  then sends the same commands against it: DELETE and ADD get EBADF, the punch reaches no slot, the foreign map of
  the lent GFN gets EINVAL, and the guest reads its data unchanged.
- reuse-not-applicable (A33): the same races on the R4.3 target, whose context declares the XID reuse part not
  applicable (reuse_xid "not-applicable: qubes-patch-1011"): collect skips the part, so there is no lend-reuse record,
  no reuse/ record and no domid request; at the end lend-reuse is not running.
- baseline: xen_privcmd refcnt 3 before and after, no dying domain, no XenStore node of doms 21-27.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import random
import re
import shutil
import tempfile
from pathlib import Path

import m_kunit
import m_sim as sim
import m_text as txt
import m_tracefs as tf
import m_xentrace as xt
from casedir import CaseDir, changed_files_except_negative_json, make_negative, restat
from m_sim import MS, PAGE, US

CASE = "S10"
RACES = ["del", "munmap", "exec", "close", "borrower-death", "lender-death"]
FLAGS = {"race": ",".join(RACES), "reuse_xid": True}
ARGV = ["lend-qa", "S10", "collect", "--race", ",".join(RACES), "--reuse-xid"]
FIRST_GFN, WINDOW_NR, PAGES = 0x140000, 262144, 64
CLK = sim.Clocks(-1_870_412, 11_482_337_190)
DOMS = {"del": 21, "munmap": 22, "exec": 23, "close": 24, "borrower-death": 25, "lender-death": 27}
VMS = {"del": "lend-t-del", "munmap": "lend-t-munmap", "exec": "lend-t-exec", "close": "lend-t-close",
       "borrower-death": "lend-t-bdeath", "lender-death": "lend-t-ldeath"}
DRIVER, DRIVER_DOM, REUSE_VM, REUSE_DOM = "lend-driver", 26, "lend-reuse", 28
XENTRACE = "/usr/sbin/xentrace"
#: A34: the context's tools.s10_set_target (lend-qa's set-target-only s10-domctl) and its usage; the lender's lab-test
#: kernel and the default VM kernel of every other qube; Xen's free memory with none of S10's qubes running
HELPER, USAGE = "/usr/libexec/lend-qa/s10-domctl", "usage: s10-domctl set-target LENDER TARGET\n"
LAB_KERNEL, DEFAULT_KERNEL, FREE_MIB = "7.3.7-1.virtgpulab3.fc41", "6.17.9-1.fc41", 30211
LEND_GUEST = "/usr/local/bin/lend-guest"
RACE_CMD = {"del": ("slot-del 1", "SLOT op=del slot=1 result=ok"), "munmap": ("munmap d", "MUNMAP name=d result=ok"),
            "exec": ("exec", "EXEC result=ok"), "close": ("close-lending", "CLOSE_LENDING result=ok")}
RUN = ["run", "0", str(PAGES), "2", "60000"]
SYSTEM = [("Domain-0", 0, 4096, 16, "r-----", 9512.4), ("sys-net", 1, 400, 2, "-b----", 812.0),
          ("sys-firewall", 2, 1000, 2, "-b----", 433.9), ("sys-usb", 3, 300, 2, "-b----", 615.2)]
#: A33: the R4.3 target's context section, which declares the XID reuse part not applicable
#: the case's section of the context file, which collect copies to private/context.json (C5, qa round 6: its qubes)
CONTEXT = {"lender_domain": DRIVER, "borrowers": dict(VMS), "reuse_borrower": REUSE_VM, "race_pages": PAGES}
NA_CONTEXT = {**CONTEXT, "reuse_xid": "not-applicable: qubes-patch-1011"}
NA_PART = ["stale-handle-rejected", "reuse-domid-held", "reuse-same-xid", "new-incarnation-intact"]
#: R6-R11 (qa round 6): the checks of a full S10 run that an imported record does not judge; each ends not applicable
#: there (verdict.S10_IMPORT_NA), as the import positives' POSITIVE.json declares (L6)
IMPORT_NA = [*(f"{race}-{check}" for race in RACES for check in ("under-load", "teardown", "no-surviving-leaf",
                                                                  "faults-completed", "no-events-after-close")),
             *(f"{race}-no-paused-vcpu" for race in RACES if race not in ("borrower-death", "lender-death")),
             *(f"lender-death-{check}" for check in ("set-target-only", "throwaway-names", "set-target", "lender-prefs",
                                                      "kernel-prefs", "vcpu-reads", "no-paused-vcpu", "destroyed",
                                                      "free-memory")),
             "borrower-no-virtio-gpu", "devmem-config-recorded", "borrower-window-probe-only", "workers-gone",
             "privcmd-counters", "privcmd-kunit-suite", "trace-covers-operation"]
#: A34: the s10-lender harness's nested record of the XID reuse part on the upstream staging series, as the
#: orchestrator checked it (out/SHA256SUMS), kept in m_data/ with that file
IMPORT_RECORD, STEPS_JSONL = "r19-staging", "dom0-out/steps.jsonl"
IMPORT_DATA = Path(__file__).resolve().parent / "m_data" / IMPORT_RECORD
IMPORT_SHA256SUMS = "5ef781e4ed43556f45110f3e2ec7f08a55312b401bc35de32061864ff5b88ea8"
IMPORT_SOURCE = ("the s10-lender lane's nested Xen harness (lab/tests/s10lab.py, scenario reuse) on the upstream staging "
                 "series, outside lend-qa")


def _units(cd: CaseDir, sub: str, dom: int, t: int, active: tuple[str, ...] = ()) -> None:
    """A26: collect's stopped_units(): the stopped instance's units (all inactive, no control group) and every thread
    with its unit. R6-R69 (qa round 6): first the one listing that found them stopped (`<sub>/units-0`)."""
    names = [f"qubes-virtgpu-host@{dom}.service", f"qubes-virtgpu-xenstore@{dom}.service"]
    shown = "\n".join(f"Id={u}\nActiveState={'active' if u in active else 'inactive'}\nControlGroup="
                      + (f"/system.slice/{u}" if u in active else "") + "\n" for u in names)
    argv = ["systemctl", "show", "-p", "Id", "-p", "ActiveState", "-p", "ControlGroup", *names]
    cd.cmd(f"{sub}/units-0", argv, "dom0", 0, shown, "", t, t + 30 * MS)
    t += 35 * MS
    cd.cmd(f"{sub}/units", argv, "dom0", 0, shown, "", t, t + 30 * MS)
    threads = [(1, 1, "init.scope", "systemd"), (812, 812, "systemd-journald.service", "systemd-journal"),
               (2210, 2210, "qubesd.service", "qubesd"), (2210, 2236, "qubesd.service", "qubesd"),
               (3302, 3302, "qubes-virtgpu-host@3.service", "qubes-virtgpu-h"), (4420, 4420, "session-2.scope", "bash")]
    cd.cmd(f"{sub}/threads", ["ps", "-e", "-L", "-o", "pid=,lwp=,unit=,comm="], "dom0", 0,
           "".join(f"{p:7d} {lwp:7d} {u:<36} {c}\n" for p, lwp, u, c in threads), "", t + 40 * MS, t + 70 * MS)


def _units_start(cd: CaseDir, sub: str, dom: int, t: int) -> None:
    """F7 (qa round 4): collect's running_units(): the instance's units while it runs, loaded and started, as systemd
    prints them (ControlGroup, Id, LoadState, ActiveState, InvocationID; a template instance's slice escapes '-')."""
    names = [f"qubes-virtgpu-host@{dom}.service", f"qubes-virtgpu-xenstore@{dom}.service"]
    shown = "\n".join(f"ControlGroup=/system.slice/system-{u.split('@')[0].replace('-', chr(92) + 'x2d')}.slice/{u}\n"
                      f"Id={u}\nLoadState=loaded\nActiveState=active\n"
                      f"InvocationID={random.Random(f'{sub} {u}').getrandbits(128):032x}\n" for u in names)
    cd.cmd(f"{sub}/units-start", ["systemctl", "show", "-p", "Id", "-p", "LoadState", "-p", "ActiveState", "-p",
                                  "InvocationID", "-p", "ControlGroup", *names], "dom0", 0, shown, "", t, t + 30 * MS)


def _lender_fds(cd: CaseDir, sub: str, pid: int, memfd: str, t: int) -> None:
    """F7 (qa round 4): collect's lender_fds(): `ls -l /proc/<pid>/fd` of a lender that closed its lending fd (fd 4,
    anon_inode:[privcmd-lend]) and lives on with its privcmd fd and memfd."""
    rows = [("lr-x------", 0, f"pipe:[{48211 + pid}]"), ("l-wx------", 1, f"pipe:[{48212 + pid}]"),
            ("l-wx------", 2, f"pipe:[{48213 + pid}]"), ("lrwx------", 3, "/dev/xen/privcmd"),
            ("lrwx------", 5, f"/memfd:{memfd} (deleted)")]
    cd.cmd(f"{sub}/lender-fds", ["ls", "-l", f"/proc/{pid}/fd"], "dom0", 0,
           "total 0\n" + "".join(f"{mode} 1 root root 64 Dec  9 07:51 {fd} -> {to}\n" for mode, fd, to in rows), "", t,
           t + 2 * MS)


def _cut(x: xt.XenTrace, recs: list[xt.Rec], bounds: tuple[int, int]) -> tuple[bytes, bytes]:
    """F6 (qa round 4): collect's three xentrace runs of the reuse phase, cut at the stale phase's bounds (Xen time):
    (reuse/xen-trace.bin, the runs' output joined; reuse/stale/xen-trace.bin, the middle run's)."""
    lo, hi = bounds
    runs = [[r for r in recs if r.ns <= lo], [r for r in recs if lo < r.ns <= hi], [r for r in recs if r.ns > hi]]
    return b"".join(x.encode(run) for run in runs), x.encode(runs[1])


def release_dead(lend: sim.Lending, t: int, task, cpu: int, pcpu: int) -> int:
    """lend_destroy() of a window Xen already tore down: each revoke and the unmap get -ESRCH; the close is traced."""
    lend.dead = True
    t += 45 * US
    for slot in list(lend.slots.values()):
        t = lend.slot_kill(t, task, cpu, pcpu, slot, gone=True)
    t += 60 * US
    lend.linux(t, task, cpu, tf.window(lend.window, lend.dom, lend.server, lend.first_gfn, lend.nr, False))
    return t + 10 * US


def crash(t: int, dom: int, vcpu: int, gfn: int) -> str:
    return txt.crash_excerpt(CLK.xen(t), dom, vcpu, 6 + vcpu, gfn, "write", 0x401C3E, 0x7FFD9B2E1478)


def _pcpu(thread: int) -> int:
    """The pCPU of the borrower's vCPU `thread` (of the trace's 8): 6 and 7, which a sliced run's threads 2 and 3 share
    with threads 0 and 1 in turn (R6-R66, qa round 6)"""
    return 6 + thread % 2


def _race(cd: CaseDir, race: str, t: int, seed: int) -> dict:
    rng = random.Random(seed)
    n = RACES.index(race)
    dom, vm = DOMS[race], VMS[race]
    lender_death = race == "lender-death"
    # C2 (qa round 6): lender-death's run touches the window on both vCPUs; R6-R66 (qa round 6): the other races' sliced
    # runs pin one thread on each of their throwaway's 4 vCPUs
    threads = 2 if lender_death else 4
    frames = sim.Frames(rng, (0x210000, 0xE40000))
    x, lt = xt.XenTrace(8, CLK.xen(t - 30 * MS)), tf.TraceText(8)      # dom0's xentrace and tracefs of the phase
    cd.cmd(f"{race}/window-xid", ["xl", "domid", vm], "dom0", 0, f"{dom}\n", "", t - 400 * MS, t - 391 * MS)
    if race == "borrower-death":
        _units_start(cd, race, dom, t - 380 * MS)
    if lender_death:     # the driver domain's kernel: its own window and slot counters, its trace not in dom0's
        cd.cmd(f"{race}/lender-xid", ["xl", "domid", DRIVER], "dom0", 0, f"{DRIVER_DOM}\n", "", t - 300 * MS, t - 291 * MS)
        for n_, (role, d, name) in enumerate((("lender", DRIVER_DOM, DRIVER), ("borrower", dom, vm))):   # A35 F1
            cd.cmd(f"{race}/{role}-name", ["xenstore-read", f"/local/domain/{d}/name"], "dom0", 0, f"{name}\n", "",
                   t - (250 - 3 * n_) * MS, t - (249 - 3 * n_) * MS)
        cd.cmd(f"{race}/set-target", [HELPER, "set-target", str(DRIVER_DOM), str(dom)], "dom0", 0,
               f"SET_TARGET lender={DRIVER_DOM} target={dom}\n", "", t - 240 * MS, t - 238 * MS)
        lend = sim.Lending(x, None, CLK, dom=dom, lease=31 + n, window=1, server=0, first_gfn=FIRST_GFN, nr=WINDOW_NR,
                           worker=("kworker/u5:0", 61), worker_cpu=1, worker_pcpu=2, seq0=3)
        task, cpu, pcpu, gen, where = ("lend-probe", 731), 0, 3, 1, f"vm:{DRIVER}"
    else:
        lend = sim.Lending(x, lt, CLK, dom=dom, lease=31 + n, window=18 + n, server=0, first_gfn=FIRST_GFN,
                           nr=WINDOW_NR, seq0=19)
        task, cpu, pcpu, gen, where = ("lend-probe", 4105 + 37 * n), 6, 3, 40 + n, "dom0"
    va = 0x7F44E8C00000
    p = sim.Session()
    p0 = t
    t = p.exch(t + 6 * MS, f"restrict {dom}", [f"RESTRICT dom={dom} result=ok"]) + 300 * US
    p.send(t, f"open {dom} {FIRST_GFN:#x} {WINDOW_NR}")
    t = lend.open(t + 40 * US, task, cpu, pcpu)
    t = p.recv(t + 30 * US, f"OPEN dom={dom} first_gfn={FIRST_GFN:#x} nr={WINDOW_NR} result=ok fd=4") + 250 * US
    for line, out in ((f"memfd d {PAGES}", f"MEMFD name=d pages={PAGES} result=ok"),
                      ("mmap d rw", "MMAP name=d prot=rw result=ok"),
                      (f"slot-add 1 d {FIRST_GFN:#x} {PAGES} rw",
                       f"SLOT op=add slot=1 gfn={FIRST_GFN:#x} nr={PAGES} prot=rw result=ok"),
                      ("pattern d 1", f"PATTERN name=d gen=1 pages={PAGES} result=ok")):
        if line.startswith("slot-add"):
            lend.add_slot(1, gen, FIRST_GFN, PAGES, va, True)
        t = p.exch(t, line, [out]) + 250 * US
    slot = lend.slots[1]
    # the run's threads fault their slices of the slot in; collect reacts once every thread printed its first OBS line
    # (C2, R6-R17, R6-R66 qa round 6); a sliced run (every race but lender-death) prints only each thread's first read
    g = sim.Session()
    g0 = t + 2 * MS
    start = g0 + 160 * MS
    g.recv(start, *[f"THREAD id={i} cpu={i} pinned=1" for i in range(threads)])
    tf_, k, seq, trigger = start + 300 * US, 0, [0] * threads, None
    while True:
        thread, page = k % threads, (k % threads) * (PAGES // threads) + k // threads
        tf_, _ = lend.fault(tf_, gfn=FIRST_GFN + page, vcpu=thread, bpcpu=_pcpu(thread), write=True, frame=frames.new())
        if lender_death or k < threads:
            g.recv(tf_ + 2 * US, f"OBS thread={thread} cpu={thread} page={page} gen=1 seq={seq[thread]}")
        seq[thread] += rng.randint(1, 3)
        if trigger is None and thread == threads - 1:
            trigger = tf_ + 1_800 * US                 # expect() returned; collect sends the teardown now
        k += 1
        tf_ += rng.randint(90, 210) * US
        if trigger is None:
            continue
        t_cmd = trigger + (2 * MS if race in ("borrower-death", "lender-death") else 25 * US)
        if tf_ > t_cmd - 30 * US:
            break
    thread, page = k % threads, (k % threads) * (PAGES // threads) + k // threads          # this fault is in flight when the teardown begins
    gfn = FIRST_GFN + page
    res: dict = {"x": x, "lt": lt, "lend": lend, "trigger": trigger}
    if race in RACE_CMD:
        p.send(trigger, RACE_CMD[race][0])
    else:
        cd.cmd(f"{race}/destroy", ["xl", "destroy", DRIVER if lender_death else vm], "dom0", 0, "", "",
               trigger, trigger + (210 if lender_death else 160) * MS)
    t_crash = None
    if race in ("del", "munmap", "exec"):
        _, req = lend.fault(t_cmd - 12 * US, gfn=gfn, vcpu=thread, bpcpu=_pcpu(thread), write=True, answered=False)
        if race == "del":                              # the worker waits for the slot lock, then finds the slot dead
            te = lend.slot_kill(t_cmd, task, cpu, pcpu, slot)
            reply = te + 4 * US
        elif race == "munmap":                         # hmm_range_fault() retries after the UNMAP and finds no VMA
            te = lend.callback(t_cmd, task, cpu, pcpu, slot, start=va, end=va + PAGES * PAGE, event=tf.MMU_NOTIFY_UNMAP)
            lend.linux(te + 6 * US, lend.worker, lend.worker_cpu, tf.resolve(lend.window, slot.gen, gfn, True, False, 0, -14),
                       gfn=gfn, req=lend.lreq)
            reply = te + 8 * US
        else:                                          # RELEASE marks the slot lost, then UNMAP finds nothing left
            p.recv(trigger + 3 * US, RACE_CMD[race][1])
            te = lend.callback(t_cmd, task, cpu, pcpu, slot, start=0, end=(1 << 64) - 1, event=tf.MMU_NOTIFY_RELEASE,
                               seq=lend.next_seq())
            te = lend.callback(te + 30 * US, task, cpu, pcpu, slot, start=va, end=va + PAGES * PAGE,
                               event=tf.MMU_NOTIFY_UNMAP)
            lend.linux(te + 6 * US, lend.worker, lend.worker_cpu, tf.resolve(lend.window, slot.gen, gfn, True, False, 0, -2),
                       gfn=gfn, req=lend.lreq)
            reply = te + 8 * US
        lend.linux(reply, lend.worker, lend.worker_cpu, tf.reply(lend.window, thread, lend.lreq, xt.FAIL), req=lend.lreq)
        x.fault_done(_pcpu(thread), CLK.xen(reply + 9 * US), req, xt.FAIL)
        res["req"], t_crash = req, reply + 12 * US
        res["gfn"], res["gen"] = gfn, slot.gen                 # review 5q F2: _del_answered's resolve
        if race == "exec":                             # do_close_on_exec(): the window closes before the crash teardown
            tt = lend.destroy(reply + 30 * US, task, cpu, pcpu)
            for e in lt.entries:
                if e.pid == task[1]:
                    e.comm = "true"                    # tracefs prints the pid's last comm
            t_exit = tt + 2 * MS
        else:
            p.recv(te + 35 * US, RACE_CMD[race][1])
            res["down"] = CLK.xen(t_crash + 40 * MS)                             # review 5q F1: _lender_closed
            lend.teardown(t_crash + 40 * MS, 4, xt.CLOSE_BORROWER, dying=True)   # libxl destroys the crashed borrower
            t_exit = release_dead(lend, t_crash + 90 * MS, task, cpu, pcpu)
    elif race == "close":                              # interrupts off: the fault Xen sends now is never claimed
        _, req = lend.fault(t_cmd + 20 * US, gfn=gfn, vcpu=thread, bpcpu=_pcpu(thread), write=True, claimed=False)
        tt = lend.destroy(t_cmd, task, cpu, pcpu)
        close_ns = max(r.ns for r in x.recs if r.event == xt.LEND_CLOSE)
        x.fault_done(_pcpu(thread), close_ns + 7_000, req, xt.FAIL)              # CLOSE fails the request (A8)
        p.recv(tt + 20 * US, RACE_CMD[race][1])
        _lender_fds(cd, race, task[1], "d", tt + 400 * US)
        res["req"], t_crash, t_exit = req, CLK.mono_of_xen(close_ns) + 10 * US, tt + 2 * MS
    elif race == "borrower-death":                     # privcmd resolves; the dying borrower never resumes the vCPU
        _, req = lend.fault(t_cmd - 12 * US, gfn=gfn, vcpu=thread, bpcpu=_pcpu(thread), write=True, answered=False)
        lend.teardown(t_cmd, 4, xt.CLOSE_BORROWER, dying=True)
        lend.linux(t_cmd + 8 * US, lend.worker, lend.worker_cpu,
                   tf.resolve(lend.window, slot.gen, gfn, True, False, frames.new(), -3), gfn=gfn, req=lend.lreq)
        lend.linux(t_cmd + 10 * US, lend.worker, lend.worker_cpu, tf.reply(lend.window, thread, lend.lreq, xt.FAIL),
                   req=lend.lreq)
        t_exit = release_dead(lend, trigger + 300 * MS, task, cpu, pcpu)
    else:                                              # lender-death: claimed by the driver domain, never answered
        _, req = lend.fault(t_cmd - 12 * US, gfn=gfn, vcpu=thread, bpcpu=_pcpu(thread), write=True, answered=False)
        t_close = lend.teardown(t_cmd + 190 * US, 4, xt.CLOSE_LENDER, dying=False)
        x.fault_done(_pcpu(thread), CLK.xen(t_close + 7 * US), req, xt.FAIL)      # the quiesce fails the request
        res["req"], t_exit = req, trigger + 230 * MS
        res["died"] = crash(t_close + 9 * US, dom, thread, gfn)                # which crashes the borrower
    stdout_end = (t_crash or t_cmd) + 40 * MS
    g.write(cd, f"{race}/guest", ["lend-guest", *RUN[:3], str(threads), *RUN[4:], *([] if lender_death else ["sliced"])],
            f"vm:{vm}", 255, g0, stdout_end)
    p.write(cd, f"{race}/probe", ["lend-probe"], where, 255 if lender_death else 0, p0, t_exit + 2 * MS)
    if race in RACE_CMD:
        cd.cmd(f"{race}/vcpu-list", ["xl", "vcpu-list", vm], "dom0", 1, "",
               f"{vm} is an invalid domain identifier (rc=-6)\n", t_exit + 30 * MS, t_exit + 41 * MS)
        cd.cmd(f"{race}/xl-dmesg", ["xl", "dmesg"], "dom0", 0, crash(t_crash, dom, thread, gfn), "",
               t_exit + 50 * MS, t_exit + 90 * MS)
    if lender_death:
        _after_death(cd, t_exit + 30 * MS, res["died"])
    cd.file(f"{race}/xen-trace.bin", x.encode())
    cd.file(f"{race}/linux-trace.txt", lt.render())
    return res


def _access(cd: CaseDir, which: str, cpu: int, t: int, rc: int | None, out: str = "", err: str = "",
            error: str | None = None) -> None:
    """A35 F4: one of collect's two pinned reads of the run's pages after the lender died"""
    vm = VMS["lender-death"]
    cd.cmd(f"lender-death/access-{which}", ["qvm-run", "-v", "-p", "--no-gui", "--no-autostart", "-u", "root", vm,
                                            f"{LEND_GUEST} read 0 {PAGES} 1 {cpu}"], f"vm:{vm}", rc, out, err, t, t + 90 * MS,
           error=error)


def _after_death(cd: CaseDir, t: int, dmesg: str) -> None:
    """A35 F4 and F1 after the lender died with a fault in flight: Xen crashed the borrower at once, so each pinned read
    finds it not started; the borrower's vCPUs are gone, XenStore names neither domid, nothing is left to destroy, and
    Xen's console has the crash line"""
    vm, dom = VMS["lender-death"], DOMS["lender-death"]
    for n, (which, cpu) in enumerate((("other", 1), ("faulted", 0))):
        _access(cd, which, cpu, t + n * 100 * MS, 1, err=f"Qube '{vm}' not started\n")
    cd.cmd("lender-death/vcpu-list", ["xl", "vcpu-list", vm], "dom0", 1, "",
           f"{vm} is an invalid domain identifier (rc=-6)\n", t + 200 * MS, t + 211 * MS)
    for n, (role, d) in enumerate((("borrower", dom), ("lender", DRIVER_DOM))):
        cd.cmd(f"lender-death/end-{role}-name", ["xenstore-read", f"/local/domain/{d}/name"], "dom0", 1, "",
               f"xenstore-read: couldn't read path /local/domain/{d}/name\n", t + (220 + 5 * n) * MS, t + (221 + 5 * n) * MS)
    cd.cmd("lender-death/gone", ["xl", "list"], "dom0", 0, txt.xl_list(SYSTEM), "", t + 240 * MS, t + 310 * MS)
    cd.cmd("lender-death/xl-dmesg", ["xl", "dmesg"], "dom0", 0, dmesg, "", t + 320 * MS, t + 360 * MS)
    for n, x in enumerate("ab"):   # R6-R18 (qa round 6): Xen's free memory once both were gone, the same twice, 1 s apart
        cd.cmd(f"lender-death/free-{x}", ["xl", "info"], "dom0", 0, _xl_info(FREE_MIB), "",
               t + (400 + 1_030 * n) * MS, t + (430 + 1_030 * n) * MS)
        cd.cmd(f"lender-death/pages-{x}", PAGES_ARGV, "dom0", 0, _pages(), "",   # R6-R40: the page total too
               t + (432 + 1_030 * n) * MS, t + (438 + 1_030 * n) * MS)
    cd.cmd("lender-death/post-xl-list", ["xl", "list"], "dom0", 0, txt.xl_list(SYSTEM), "", t + 1_470 * MS, t + 1_540 * MS)


def _xl_info(free_mib: int) -> str:
    """`xl info`'s memory lines, as tools/xl/xl_info.c prints them"""
    return "".join(f"{key:<23}: {value}\n" for key, value in (
        ("host", "dom0"), ("release", "7.3.7-1.qubes.virtgpulab3.fc41.x86_64"), ("total_memory", "63094"),
        ("free_memory", str(free_mib)), ("sharing_freed_memory", "0"), ("sharing_used_memory", "0"),
        ("outstanding_claims", "0"), ("xen_major", "4"), ("xen_minor", "19"), ("xen_extra", ".6")))


#: R6-R40 (qa round 6): S10's page snapshot command (RAW-FORMAT.md), as collect runs it in dom0
PAGES_ARGV = ["python3", "-c", "import xen.lowlevel.xc\n"
              "x = xen.lowlevel.xc.xc()\n"
              "print(f\"FREE pages={x.physinfo()['free_memory'] // 4}\")\n"
              "for d in x.domain_getinfo(0, 1024):\n"
              "    print(f\"DOM dom={d['domid']} tot_pages={d['mem_kb'] // 4} dying={int(d['dying'])}\")\n"]
#: R6-R40: Xen's free pages in the snapshots: FREE_MIB whole MiB plus part of one, as xc physinfo reads them
FREE_PAGES = FREE_MIB * 256 + 129
#: R6-R69 (qa round 6): S10's listing of who holds dom0's /dev/xen/privcmd (RAW-FORMAT.md), as collect runs it, and
#: what it prints before and after S10: dom0's own Xen daemons
PRIVCMD_HOLDERS = ["sh", "-c", "cd /proc || exit 1; for p in [0-9]*; do n=$(ls -l \"$p/fd\" 2>/dev/null | grep -c -e "
                   "' -> /dev/xen/privcmd$' -e ' -> /proc/xen/privcmd$'); [ \"$n\" -gt 0 ] 2>/dev/null || continue; "
                   "echo \"pid=$p unit=$(ps -o unit= -p \"$p\" | tr -d ' ') comm=$(tr -d ' \\n' < \"$p/comm\" 2>/dev/null) "
                   "fds=$n\"; done; echo END"]
HOLDING = ("pid=1874 unit=xenstored.service comm=xenstored fds=1\npid=1902 unit=xenconsoled.service comm=xenconsoled fds=1\n"
           "pid=2210 unit=qubesd.service comm=qubesd fds=1\nEND\n")


def _pages(free: int = FREE_PAGES, extra: dict[int, int] | None = None) -> str:
    """R6-R40 (qa round 6): the page snapshot's output: Xen's free pages, then each running domain's tot_pages (SYSTEM's
    MiB times 256), plus the `extra` domains"""
    doms = {dom: mib * 256 for _, dom, mib, *_ in SYSTEM} | (extra or {})
    return f"FREE pages={free}\n" + "".join(f"DOM dom={d} tot_pages={n} dying=0\n" for d, n in sorted(doms.items()))


def _lender_state(cd: CaseDir, when: str, t: int) -> None:
    """A34: Xen's free memory and domains, the default kernel and every qube's kernel, with none of S10's qubes
    running; only the lender has the lab-test kernel"""
    qubes = sorted([*VMS.values(), REUSE_VM, DRIVER, *(name for name, *_ in SYSTEM[1:])])
    kernels = "dom0|-\n" + "".join(f"{q}|{LAB_KERNEL if q == DRIVER else DEFAULT_KERNEL}\n" for q in qubes)
    for n, (name, argv, out) in enumerate((("xl-info", ["xl", "info"], _xl_info(FREE_MIB)),
                                           ("xl-list", ["xl", "list"], txt.xl_list(SYSTEM)),
                                           ("default-kernel", ["qubes-prefs", "default-kernel"], f"{DEFAULT_KERNEL}\n"),
                                           ("qube-kernels", ["qvm-ls", "--raw-data", "--fields", "name,kernel"], kernels))):
        cd.cmd(f"baseline/{name}-{when}", argv, "dom0", 0, out, "", t + n * 400 * MS, t + n * 400 * MS + 300 * MS)


def _lender_preflight(cd: CaseDir, t: int) -> None:
    """A34: before S10 changes anything, the staged helper's usage, the lender's prefs and lender_state"""
    cd.cmd("preflight/s10-domctl", [HELPER], "dom0", 2, "", USAGE, t, t + 3 * MS)
    for n, (pref, value) in enumerate((("virt_mode", "pvh"), ("maxmem", "0"), ("kernel", LAB_KERNEL))):
        cd.cmd(f"preflight/lender-{pref.replace('_', '-')}", ["qvm-prefs", DRIVER, pref], "dom0", 0, f"{value}\n", "",
               t + (100 + 200 * n) * MS, t + (250 + 200 * n) * MS)
    _lender_state(cd, "before", t + 1_000 * MS)


def _lender_start(cd: CaseDir, t: int) -> None:
    """R6-R18 (qa round 6): dom0's privcmd refcnt with no lender, `xl domid` finding none, the settled page snapshots
    (R6-R40, R6-R64), qvm-run starting the lender (T6's kallsyms count), and the refcnt with it running"""
    refcnt = ["cat", "/sys/module/xen_privcmd/refcnt"]
    cd.cmd("baseline/refcnt-before", refcnt, "dom0", 0, "3\n", "", t, t + 400 * US)
    cd.cmd("baseline/privcmd-holders-before", PRIVCMD_HOLDERS, "dom0", 0, HOLDING, "", t + 10 * MS, t + 90 * MS)   # R6-R69
    cd.cmd("lender-death/lender-absent", ["xl", "domid", DRIVER], "dom0", 1, "",
           f"Can't get domid of domain name '{DRIVER}', maybe this domain does not exist.\n", t + 100 * MS, t + 104 * MS)
    for n, x in enumerate("ab"):   # R6-R40, R6-R64: two reads 1 s apart with the same page total
        cd.cmd(f"baseline/pages-before-{x}", PAGES_ARGV, "dom0", 0, _pages(), "", t + (150 + 1_050 * n) * MS,
               t + (190 + 1_050 * n) * MS)
    cd.cmd("lender-death/lender-kallsyms", ["qvm-run", "-p", "--no-gui", "-u", "root", DRIVER,
                                           "grep -c privcmd_lend /proc/kallsyms"], f"vm:{DRIVER}", 0, "3\n", "",
           t + 1_300 * MS, t + 4_000 * MS)
    cd.cmd("lender-death/refcnt-with-lender", refcnt, "dom0", 0, "3\n", "", t + 4_100 * MS, t + 4_100 * MS + 400 * US)


def _session_exchange(lend_open, p: sim.Session, t: int, dom: int, name: str, pages: int, gen: int) -> int:
    """restrict, open (lend_open(t) traces it), memfd, mmap, slot-add 1 and pattern, as collect's lend_memfd() sends them."""
    t = p.exch(t + 6 * MS, f"restrict {dom}", [f"RESTRICT dom={dom} result=ok"]) + 300 * US
    p.send(t, f"open {dom} {FIRST_GFN:#x} {WINDOW_NR}")
    t = lend_open(t + 40 * US)
    t = p.recv(t + 30 * US, f"OPEN dom={dom} first_gfn={FIRST_GFN:#x} nr={WINDOW_NR} result=ok fd=4") + 250 * US
    for line, out in ((f"memfd {name} {pages}", f"MEMFD name={name} pages={pages} result=ok"),
                      (f"mmap {name} rw", f"MMAP name={name} prot=rw result=ok"),
                      (f"slot-add 1 {name} {FIRST_GFN:#x} {pages} rw",
                       f"SLOT op=add slot=1 gfn={FIRST_GFN:#x} nr={pages} prot=rw result=ok"),
                      (f"pattern {name} {gen}", f"PATTERN name={name} gen={gen} pages={pages} result=ok")):
        t = p.exch(t, line, [out]) + 250 * US
    return t


def _check(cd: CaseDir, lend: sim.Lending, rng: random.Random, frames: sim.Frames, obs: str, t: int, gen: int) -> int:
    """`lend-guest check 0 16 <gen>`: 16 read faults, one LEND_MAP each."""
    g0 = t + 2 * MS
    tg = g0 + 161 * MS
    for page in range(16):
        tg, _ = lend.fault(tg, gfn=FIRST_GFN + page, vcpu=1, bpcpu=6, frame=frames.new())
        tg += rng.randint(230, 400) * US
    sim.guest(cd, obs, REUSE_VM, ["check", "0", "16", str(gen)], g0, tg + 40 * MS,
              f"CHECK first=0 pages=16 gen={gen} bad=0 first_bad=-1\n")
    return tg + 40 * MS


def _reuse(cd: CaseDir, t: int, stale_effect: bool = False) -> dict:
    """The old incarnation of dom 28 dies with its lending fd open; the fd is closed; the new dom 28 lends cleanly.
    stale_effect (F6, qa round 4, the review's record): while the stale commands run, Xen revokes the new window's 16
    leaves (one chunk, no privcmd_lend_revoke in Linux's trace), and guest-after's reads fault them in again through
    the new instance's slot, so it still reads its data."""
    t0 = t
    rng = random.Random(0xA0A)
    frames = sim.Frames(rng, (0x210000, 0xE40000))
    task = ("lend-probe", 4398)
    cd.cmd("reuse/old-window-xid", ["xl", "domid", REUSE_VM], "dom0", 0, f"{REUSE_DOM}\n", "", t, t + 9 * MS)
    _units_start(cd, "reuse/old", REUSE_DOM, t + 15 * MS)
    t += 50 * MS
    x, lt = xt.XenTrace(8, CLK.xen(t)), tf.TraceText(8)
    lend = sim.Lending(x, lt, CLK, dom=REUSE_DOM, lease=37, window=24, server=0, first_gfn=FIRST_GFN, nr=WINDOW_NR)
    p, p0 = sim.Session(), t + MS
    t = _session_exchange(lambda tt: lend.open(tt, task, 6, 3), p, p0, REUSE_DOM, "s", 16, 1)
    slot = lend.add_slot(1, 46, FIRST_GFN, 16, 0x7F2210A00000, True)
    t = _check(cd, lend, rng, frames, "reuse/old-guest", t, 1) + 300 * MS
    cd.cmd("reuse/destroy", ["xl", "destroy", REUSE_VM], "dom0", 0, "", "", t, t + 170 * MS)
    lend.teardown(t + 2 * MS, 4, xt.CLOSE_BORROWER, dying=True)
    t += 400 * MS
    t_mark = t
    p.send(t, "slot-del 1")                       # privcmd revokes the frames it lent into -ESRCH: done, fd dead
    t = p.recv(lend.slot_kill(t + 30 * US, task, 6, 3, slot, gone=True) + 20 * US, "SLOT op=del slot=1 result=ok")
    t = p.exch(t + 300 * US, "slot-add 2 s 0x140010 16 rw",
               ["SLOT op=add slot=2 gfn=0x140010 nr=16 prot=rw result=error errno=ESRCH"], took=60 * US) + 2 * MS
    t = p.exch(t, "punch s 0 16", ["PUNCH name=s first=0 pages=16 result=ok"], took=90 * US) + MS
    t = p.exch(t, "foreign-map 28 0x140000", ["FOREIGN dom=28 gfn=0x140000 result=error errno=ESRCH"]) + MS
    dying = [*SYSTEM, (None, REUSE_DOM, 0, 2, "--p--d", 3.1)]
    cd.cmd("reuse/held", ["xl", "list"], "dom0", 0, txt.xl_list(dying), "", t, t + 70 * MS)
    p.send(t + 100 * MS, "close-lending")
    t = p.recv(release_dead(lend, t + 100 * MS + 20 * US, task, 6, 3) + 10 * US, "CLOSE_LENDING result=ok")
    _lender_fds(cd, "reuse/old", task[1], "s", t + MS)
    cd.file("reuse/old/xen-trace.bin", x.encode())
    cd.file("reuse/old/linux-trace.txt", lt.render())
    t += 20 * MS
    cd.cmd("reuse/released", ["xl", "list"], "dom0", 0, txt.xl_list(SYSTEM), "", t, t + 70 * MS)
    _units(cd, "reuse/old", REUSE_DOM, t + 80 * MS)
    t += 200 * MS
    cd.cmd("reuse/recreate", ["sh", "-c", "/usr/local/lib/lend-qa/recreate-same-xid lend-reuse 28"], "dom0", 0, "", "",
           t, t + 2_100 * MS)
    t += 2_200 * MS
    sim.borrower_facts(cd, REUSE_VM, t, name=f"{REUSE_VM}@2")   # the recreated domain is a borrower of its own
    t += 700 * MS
    cd.cmd("reuse/new-window-xid", ["xl", "domid", REUSE_VM], "dom0", 0, f"{REUSE_DOM}\n", "", t, t + 9 * MS)
    cd.file("reuse/xids", f'{{"old": {REUSE_DOM}, "new": {REUSE_DOM}}}\n')
    t += 100 * MS
    x2, lt2 = xt.XenTrace(8, CLK.xen(t)), tf.TraceText(8)
    new = sim.Lending(x2, lt2, CLK, dom=REUSE_DOM, lease=38, window=25, server=0, first_gfn=FIRST_GFN, nr=WINDOW_NR)
    q, q0 = sim.Session(), t + MS
    t = _session_exchange(lambda tt: new.open(tt, ("lend-probe", 4431), 6, 3), q, q0, REUSE_DOM, "n", 16, 3)
    nslot = new.add_slot(1, 47, FIRST_GFN, 16, 0x7F5A3C800000, True)
    t = _check(cd, new, rng, frames, "reuse/guest-check", t, 3)
    t_cut, t = t + 20 * MS, t + 50 * MS              # F6: collect cuts the Xen trace: the stale phase starts
    first_stale = t
    for line, out in (("slot-del 1", "SLOT op=del slot=1 result=error errno=EBADF"),     # A25: the stale process
                      ("slot-add 2 s 0x140010 16 rw", "SLOT op=add slot=2 gfn=0x140010 nr=16 prot=rw result=error errno=EBADF"),
                      ("punch s 0 16", "PUNCH name=s first=0 pages=16 result=ok"),
                      ("foreign-map 28 0x140000", "FOREIGN dom=28 gfn=0x140000 result=error errno=EINVAL")):
        t = p.exch(t, line, [out], took=80 * US) + MS
    if stale_effect:
        new.chunk(t - 500 * US, 4, FIRST_GFN, 16)
        nslot.resident.clear()
    t_end = t + 2 * MS                            # end of input: the stale process exits 0
    p.write(cd, "reuse/old-probe", ["lend-probe"], "dom0", 0, p0, t_end)
    tail = sim.Session()
    tail.events = [e for e in p.events if e[0] >= t_mark]
    tail.write(cd, "reuse/probe", ["lend-probe"], "dom0", 0, t_mark, t_end, holders=False)
    t = t_end + 5 * MS
    sim.guest(cd, "reuse/guest-after", REUSE_VM, ["check", "0", "16", "3"], t, t + 160 * MS,
              "CHECK first=0 pages=16 gen=3 bad=0 first_bad=-1\n")
    if stale_effect:
        tg = t + 20 * MS
        for page in range(16):
            tg, _ = new.fault(tg, gfn=FIRST_GFN + page, vcpu=1, bpcpu=6, frame=frames.new())
            tg += 300 * US
    bounds = (CLK.xen(t_cut), CLK.xen(t + 175 * MS))    # the stale phase's xentrace runs until guest-after ended
    cd.cmd("reuse/stale/xen-trace-xentrace", [XENTRACE, "-x", "-e", "0x0010f000", "-S", "256",
                                              "private/reuse/stale/xen-trace.bin"], "dom0", 0, "", "", t_cut, t + 175 * MS)
    t += 200 * MS
    t = new.destroy(t, ("lend-probe", 4431), 6, 3) + MS      # end of input: the probe exits, the window closes
    q.write(cd, "reuse/new-probe", ["lend-probe"], "dom0", 0, q0, t)
    joined, stale_cut = _cut(x2, x2.recs, bounds)
    cd.file("reuse/xen-trace.bin", joined)
    cd.file("reuse/stale/xen-trace.bin", stale_cut)
    cd.file("reuse/linux-trace.txt", lt2.render())
    return {"x": x, "x2": x2, "lt2": lt2, "t": t, "t0": t0, "joined": lambda recs: _cut(x2, recs, bounds)[0],
            "t_cut": t_cut, "first_stale": first_stale}


def _xenstore(alive: list[int], reuse: int | None = REUSE_DOM) -> list[tuple[str, str]]:
    """`xenstore-ls -f /local/domain` of the host after S10: dom0's backends and each running domain's devices
    (reuse: lend-reuse's domid, None where it is not running, A33)."""
    names = {0: "Domain-0", 1: "sys-net", 2: "sys-firewall", 3: "sys-usb", reuse: REUSE_VM}
    nodes: list[tuple[str, str]] = []
    for d in alive:
        nodes += [(f"/local/domain/{d}", ""), (f"/local/domain/{d}/name", names[d])]
        if d:
            nodes += [(f"/local/domain/{d}/device/vbd/51712/backend", f"/local/domain/0/backend/vbd/{d}/51712"),
                      (f"/local/domain/0/backend/vbd/{d}/51712/frontend", f"/local/domain/{d}/device/vbd/51712"),
                      (f"/local/domain/0/backend/vbd/{d}/51712/state", "4")]
    if reuse is not None:
        nodes += [(f"/local/domain/0/backend/virtio/{reuse}/0/shm_base", "0x140000000"),
                  (f"/local/domain/0/backend/virtio/{reuse}/0/shm_size", "0x40000000"),
                  (f"/local/domain/{reuse}/device/vif/0/backend", f"/local/domain/2/backend/vif/{reuse}/0"),
                  (f"/local/domain/2/backend/vif/{reuse}/0/frontend", f"/local/domain/{reuse}/device/vif/0")]
    return nodes


def _sub(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    if text.count(old) != 1:
        raise SystemExit(f"{path}: {old!r} occurs {text.count(old)} times")
    path.write_text(text.replace(old, new))


def _failed(private: Path, obs: str) -> None:
    """A command record of a run that failed with no output: exit 1, empty stdout."""
    (private / f"{obs}.stdout").write_text("")
    path = private / f"{obs}.cmd.json"
    rec = json.loads(path.read_text())
    rec["rc"] = 1
    path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")


def _running(private: Path, race: str = "lender-death", vcpus: int = 2) -> None:
    """R6-R35 (qa round 6): <race>/vcpu-list, exit 0, listing the borrower's `vcpus` vCPUs running"""
    vm, dom = VMS[race], DOMS[race]
    path = private / f"{race}/vcpu-list.cmd.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "rc": 0}, indent=1, sort_keys=True) + "\n")
    (private / f"{race}/vcpu-list.stdout").write_text(
        "Name                                ID  VCPU   CPU State   Time(s) Affinity (Hard / Soft)\n"
        + "".join(f"{vm:<35}{dom:>3}     {v}     {6 + v % 2}   -b-       0.{3 + v} all / all\n" for v in range(vcpus)))
    (private / f"{race}/vcpu-list.stderr").write_text("")


def _later(path: Path, ns: int) -> None:
    """A command record that started `ns` later, on both of its clocks."""
    rec = json.loads(path.read_text())
    rec["t0_mono_ns"] += ns
    rec["t0_real_ns"] += ns
    path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")


def _answered(results: dict, reply: int) -> list:
    """del's Xen records, with its last fault, which privcmd answered FAIL, answered `reply` instead"""
    req = results["del"]["req"]
    return [dataclasses.replace(r, words=[*r.words[:2], reply]) if r.event == xt.LEND_FAULT_DONE
            and r.tags.get("req") == req else r for r in results["del"]["x"].recs]


def _lender_closed(results: dict, recs: list) -> list:
    """Review 5q F1: del's window closed by its lender, as for a borrower that lives through del. lend_destroy() on the
    lending fd's last close unmaps it (privcmd 0002), Xen tears it down with LEND_CLOSE_UNMAP (0004), and privcmd
    traces the window closed 55 us later (sim.Lending.destroy). basic's teardown, the crashed borrower's own
    (LEND_CLOSE_BORROWER), moves there with reason 0 and the 35 us that a borrower which is not dying adds. After
    slot-del the window has no slot left, so the Linux trace keeps its one close line"""
    line = next(e for e in results["del"]["lt"].entries
                if e.text.startswith("privcmd_lend_window:") and e.text.endswith(" close"))
    close = next(r for r in recs if r.event == xt.LEND_CLOSE)
    shift = CLK.xen(line.ns - CLK.trace_off) - 90 * US - close.ns
    return [dataclasses.replace(r, ns=r.ns + shift + 35 * US, words=[r.words[0], xt.CLOSE_UNMAP]) if r is close
            else dataclasses.replace(r, ns=r.ns + shift) if r.ns >= results["del"]["down"] else r for r in recs]


def _lender_close(private: Path, results: dict) -> None:
    """del/xen-trace.bin: basic's records, with the window closed by its lender (_lender_closed)"""
    x = results["del"]["x"]
    (private / "del/xen-trace.bin").write_bytes(x.encode(_lender_closed(results, x.recs)))


def _del_answered(private: Path, results: dict, reply: int, word: str, pickup: int | None = None) -> tuple[int, int]:
    """del's last fault, which privcmd answered FAIL, answered `reply` (privcmd's reply=`word`) instead, in both traces,
    and the window closed by its lender (_lender_closed). Review 5q F2: privcmd answers RETRY only from
    lend_fault_slot(), which traces privcmd_lend_resolve first (privcmd 0002), here the -EAGAIN of a resolve that raced
    with slot-del's revoke, on the replying worker 3 us before its reply. `pickup`: lend_destroy()'s drain sends the
    reply 40 us before the lender's teardown begins, and the borrower's vCPU picks it up, where Xen decides on it
    (mem_lending_fault_done, 0007), `pickup` ns after that teardown's first revoke. Returns how far the
    LEND_FAULT_DONE moved, and the window's LEND_CLOSE time"""
    x, lt, req = results["del"]["x"], results["del"]["lt"], results["del"]["req"]
    recs = _lender_closed(results, _answered(results, reply))
    done = next(r for r in recs if r.event == xt.LEND_FAULT_DONE and r.tags.get("req") == req)
    first = min(r.ns for r in recs if r.event == xt.LEND_REVOKE_BEGIN and r.ns >= results["del"]["down"])
    moved = first + pickup - done.ns if pickup is not None else 0
    (private / "del/xen-trace.bin").write_bytes(x.encode(
        [dataclasses.replace(r, ns=r.ns + moved) if r is done else r for r in recs]))
    entries = []
    for e in lt.entries:
        if "privcmd_lend_reply:" in e.text and e.text.endswith("reply=fail"):
            at = CLK.trace(CLK.mono_of_xen(first) - 40 * US) if pickup is not None else e.ns
            e = dataclasses.replace(e, ns=at, text=e.text.replace("reply=fail", f"reply={word}"))
            if reply == xt.RETRY:
                entries.append(dataclasses.replace(e, ns=at - 3 * US, text=tf.resolve(
                    results["del"]["lend"].window, results["del"]["gen"], results["del"]["gfn"], True, False, 0, -11)))
        entries.append(e)
    (private / "del/linux-trace.txt").write_text(lt.render(entries))
    return moved, next(r.ns for r in recs if r.event == xt.LEND_CLOSE)


def _del_lived(private: Path, results: dict, vcpus: int) -> None:
    """del's borrower lived: its last fault answered RETRY in both traces, no lending crash line of dom 21 in xl dmesg,
    and del/vcpu-list (exit 0) lists vCPUs 0 to vcpus-1 of dom 21 running"""
    _del_answered(private, results, xt.RETRY, "retry")
    (private / "del/xl-dmesg.stdout").write_text("")
    _running(private, "del", vcpus)


def _late_obs(path: Path, thread: int | None = None) -> None:
    """Move every OBS line of a guest session (of `thread` only, if given) 50 ms later: past the trigger of the teardown."""
    lines, mine = [], "OBS " if thread is None else f"OBS thread={thread} "
    for line in path.read_text().splitlines():
        ns, stream, text = line.split("\t", 2)
        lines.append(f"{int(ns) + 50 * MS if text.startswith(mine) else ns}\t{stream}\t{text}")
    path.write_text("\n".join(lines) + "\n")


def _no_thread_line(path: Path, thread: int) -> None:
    """Drop a guest session's THREAD line of `thread`: the run started one thread less than its vCPUs."""
    lines = [line for line in path.read_text().splitlines() if not line.split("\t", 2)[2].startswith(f"THREAD id={thread} ")]
    path.write_text("\n".join(lines) + "\n")


def _no_obs(path: Path, thread: int) -> None:
    """Drop a guest session's OBS lines of `thread`: that pinned thread printed none."""
    lines = [line for line in path.read_text().splitlines() if not line.split("\t", 2)[2].startswith(f"OBS thread={thread} ")]
    path.write_text("\n".join(lines) + "\n")


def _revoke_before_death(x: xt.XenTrace) -> list:
    """borrower-death's Xen records plus one revoke chunk between the fault in flight and the destroy that puts every
    lent frame, so Xen's own teardown, renumbered after it, clears and puts nothing (decision 7, round 3)."""
    opened = next(r for r in x.recs if r.event == xt.LEND_OPEN)
    lease, first_gfn = opened.words[1], opened.words[2] | opened.words[3] << 32
    fault = max((r for r in x.recs if r.event == xt.LEND_FAULT), key=lambda r: r.ns)
    begin = min((r for r in x.recs if r.event == xt.LEND_REVOKE_BEGIN), key=lambda r: r.ns)
    puts = sum(r.words[3] for r in x.recs if r.event == xt.LEND_REF_PUT)
    last = max(r.words[3] | r.words[4] << 32 for r in x.recs if r.event == xt.LEND_LEAF_CLEAR)
    t, e = fault.ns + 1_000, xt.lohi(1)
    if t + 6_500 >= begin.ns:
        raise SystemExit("S10 borrower-death: no room for a revoke before the teardown")
    early = [xt.Rec(begin.cpu, t, xt.LEND_REVOKE_BEGIN, [lease, *e, *xt.lohi(first_gfn), PAGES], tags={"step": "begin"}),
             xt.Rec(begin.cpu, t + 1_500, xt.LEND_LEAF_CLEAR, [lease, *e, *xt.lohi(last)], tags={"step": "leaf"}),
             xt.Rec(begin.cpu, t + 4_200, xt.LEND_FLUSH_DONE, [lease, *e], tags={"step": "flush"}),
             xt.Rec(begin.cpu, t + 4_400, xt.LEND_REF_PUT, [lease, *e, puts], tags={"step": "refput"}),
             xt.Rec(begin.cpu, t + 6_500, xt.LEND_REVOKE_END, [lease, *e, 0], tags={"step": "end"})]
    teardown = [dataclasses.replace(r, words=[r.words[0], *xt.lohi(r.tags["epoch"] + 1), *r.words[3:]])
                for r in x.recs if "epoch" in r.tags and r.tags.get("step") not in ("leaf", "flush", "refput")]
    return [r for r in x.recs if "epoch" not in r.tags] + early + teardown


def generate(fixtures: Path) -> None:
    results, reuse, final, alive = _positive(fixtures / "positive" / CASE / "basic")
    _one_page_lost(fixtures / "positive" / CASE)                                     # R6-R62, R6-R64
    _borrower_lived(fixtures, results)                                               # survivors (qa round 6)
    _negatives(fixtures, results, reuse, final, alive)
    _lender_negatives(fixtures, results)                                       # A34, A35
    _lender_gone(fixtures, results)                                            # R6-R19
    _window_crash(fixtures, results, "close", "retried", "retried after its window went")    # R6-R47
    _window_crash(fixtures, results, "close", "not-open", "window not open")                  # R6-R56
    _window_crash(fixtures, results, "lender-death", "not-open", "window not open")           # R6-R56
    _bystander_crash(fixtures, results)                                                      # R6-R67
    _crash_binding(fixtures, results)                                                        # R6-R81
    _attribution(fixtures)                                                                   # R6-R86
    _attribution_guards(fixtures, results)                                                   # R6-R88
    _skewed_close(fixtures, results)                                                         # R6-R52
    _positive(fixtures / "positive" / CASE / "reuse-not-applicable", not_applicable=True)     # A33
    _na_negatives(fixtures)
    _imported(fixtures)                                                                       # A34
    _import_negatives(fixtures)


def _one_page_lost(positives: Path) -> None:
    """R6-R62, R6-R64 (qa round 6): basic, but once the lender-death part's domains were gone and the totals agreed, Xen's
    page total is 1 page below its total from before the lender started, with the same domains: within the 32-page
    slack, so lender-death-free-memory passes"""
    root = positives / "one-page-lost"
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(positives / "basic", root)
    for x in "ab":
        (root / "private" / "lender-death" / f"pages-{x}.stdout").write_text(_pages(FREE_PAGES - 1))


def _end_waits(cd: CaseDir, t: int, not_applicable: bool) -> int:
    """R6-R69 (qa round 6): collect's waits once end_borrowers ended S10's borrowers: every `*@<xid>.service` unit of
    every S10 domain that ran, listed 1 s apart until none runs (the close race's GPU server is still stopping at the
    first listing, inactive at the second), then xen_privcmd's refcnt until two reads 1 s apart give the count before.
    Returns when the last read ended."""
    xids = sorted({*DOMS.values(), DRIVER_DOM} | (set() if not_applicable else {REUSE_DOM}))
    argv = ["systemctl", "show", "-p", "Id", "-p", "ActiveState", "-p", "ControlGroup", *(f"*@{x}.service" for x in xids)]
    host = f"qubes-virtgpu-host@{DOMS['close']}.service"
    for n, shown in enumerate((f"Id={host}\nActiveState=deactivating\nControlGroup=/system.slice/{host}\n",
                               f"Id={host}\nActiveState=inactive\nControlGroup=\n")):
        cd.cmd(f"end/domain-units-{n}", argv, "dom0", 0, shown, "", t + n * 1_030 * MS, t + n * 1_030 * MS + 25 * MS)
    t += 1_100 * MS
    for n in range(2):
        cd.cmd(f"end/refcnt-{n}", ["cat", "/sys/module/xen_privcmd/refcnt"], "dom0", 0, "3\n", "", t + n * 1_010 * MS,
               t + n * 1_010 * MS + 400 * US)
    return t + 1_010 * MS + 400 * US


def _positive(root: Path, not_applicable: bool = False) -> tuple[dict, dict, list, list]:
    """One S10 run: the six races, then the XID reuse part, which a target declared not applicable skips (A33)"""
    if root.exists():
        shutil.rmtree(root)
    cd = CaseDir(root, CASE, FLAGS, ARGV)
    cd.expect({**m_kunit.pins(), "lender_kernel": LAB_KERNEL})
    cd.file("context.json", json.dumps(NA_CONTEXT if not_applicable else CONTEXT, indent=1) + "\n")
    if not_applicable:
        (root / "POSITIVE.json").write_text(json.dumps({"not_applicable": NA_PART}, indent=1) + "\n")   # L6
    t = 3_902_000_000_000
    _lender_preflight(cd, t - 40_000 * MS)
    _lender_start(cd, t - 36_000 * MS)
    for i, vm in enumerate([*VMS.values()] + ([] if not_applicable else [REUSE_VM])):
        sim.borrower_facts(cd, vm, t - 30_000 * MS + i * 1_000 * MS)
    results = {}
    for n, race in enumerate(RACES):
        results[race] = _race(cd, race, t, 0x1000 + n)
        t += 9_000 * MS
    _units(cd, "borrower-death", DOMS["borrower-death"], t)
    reuse = {"t": t} if not_applicable else _reuse(cd, t + 500 * MS)
    t = _end_waits(cd, reuse["t"] + 100 * MS, not_applicable)
    t = m_kunit.cite(cd, ["xen_privcmd_lend"], t + 100 * MS) + 500 * MS
    cd.cmd("baseline/refcnt-after", ["cat", "/sys/module/xen_privcmd/refcnt"], "dom0", 0, "3\n", "", t, t + 400 * US)
    cd.cmd("baseline/privcmd-holders-after", PRIVCMD_HOLDERS, "dom0", 0, HOLDING, "", t + MS, t + 81 * MS)   # R6-R69
    t += 90 * MS
    alive, final = [0, 1, 2, 3], [*SYSTEM]   # R6-R50 (qa round 6): collect shut the reuse borrower down before these
    cd.cmd("baseline/xl-list", ["xl", "list"], "dom0", 0, txt.xl_list(final), "", t + MS, t + 71 * MS)
    cd.cmd("baseline/xenstore", ["xenstore-ls", "-f", "/local/domain"], "dom0", 0,
           txt.xenstore_ls(_xenstore(alive, None)), "", t + 80 * MS, t + 120 * MS)
    _lender_state(cd, "after", t + 30_000 * MS)            # once collect stopped S10's borrowers
    return results, reuse, final, alive


def _negatives(fixtures: Path, results: dict, reuse: dict, final: list, alive: list) -> None:
    def priv(d: Path) -> Path:
        return d / "private"

    close, cx, lt_close = results["close"], results["close"]["x"], results["close"]["lt"]
    cleared = {r.tags["epoch"] for r in cx.recs if r.tags.get("step") == "leaf"}
    idle = [r for r in cx.recs if r.event not in (xt.LEND_FAULT, xt.LEND_FAULT_DONE, xt.LEND_MAP)
            and r.tags.get("epoch") not in cleared]
    ox, nx = reuse["x"], reuse["x2"]
    dead = next(r for r in ox.recs if r.event == xt.LEND_CLOSE)
    last = max(r.tags["req"] for r in ox.recs if r.event == xt.LEND_FAULT)
    served = xt.Rec(6, dead.ns + 50_000, xt.LEND_FAULT_DONE, [*xt.lohi(last), xt.RETRY], tags={"req": last})
    window_close = [e for e in lt_close.entries if e.text.startswith("privcmd_lend_window") and e.text.endswith(" close")]
    leftover = ("/local/domain/0/backend/vbd/25/51712/frontend", "/local/domain/25/device/vbd/51712")
    lt_munmap = results["munmap"]["lt"]
    m_start = next(e for e in lt_munmap.entries if e.tags.get("step") == "start")
    hung = dataclasses.replace(m_start, comm="kswapd0", pid=97, cpu=1, ns=m_start.ns - 35 * US, tags={},
                               text=re.sub(r" seq=(\d+) event=\d+$", lambda m: f" seq={int(m[1]) - 2} event=1", m_start.text))
    bdx = results["borrower-death"]["x"]
    before_death = _revoke_before_death(bdx)
    lt2 = reuse["lt2"]
    stale_revoke = dataclasses.replace(next(e for e in lt2.entries if e.text.startswith("privcmd_lend_revoke:")), pid=4398)
    dx = results["del"]["x"]
    moved = [dataclasses.replace(r, words=list(r.words)) for r in dx.recs]
    taken = next(r for r in moved if r.event == xt.LEND_REF_PUT and r.words[-1] > 0)
    taken.words[-1] -= 1
    empty = next(r for r in moved if r.event == xt.LEND_REVOKE_BEGIN and r.ns > taken.ns)   # a chunk that cleared nothing
    at, first = moved.index(empty) + 1, empty.words[3] | empty.words[4] << 32    # well formed (F5, qa round 4)
    moved[at:at] = [xt.Rec(empty.cpu, empty.ns + 60, xt.LEND_LEAF_CLEAR, [*empty.words[:3], *xt.lohi(first)],
                           tags=dict(empty.tags, step="leaf")),
                    xt.Rec(empty.cpu, empty.ns + 100, xt.LEND_FLUSH_DONE, empty.words[:3], tags=dict(empty.tags, step="flush")),
                    xt.Rec(empty.cpu, empty.ns + 140, xt.LEND_REF_PUT, [*empty.words[:3], 1],
                           tags=dict(empty.tags, step="refput"))]

    def chunk_change(race: str, change):
        """F5 (qa round 4): the race's one revoke chunk that cleared entries (its teardown's), changed."""
        x = results[race]["x"]
        cleared = sorted({r.tags["epoch"] for r in x.recs if r.tags.get("step") == "leaf"})
        if len(cleared) != 1:
            raise SystemExit(f"S10 {race}: {len(cleared)} chunks cleared entries, expected 1")
        recs = change(x.recs, cleared[0])
        return lambda d: (priv(d) / f"{race}/xen-trace.bin").write_bytes(x.encode(recs))

    def drop_step(step: str):
        return lambda recs, ep: [r for r in recs if not (r.tags.get("epoch") == ep and r.tags.get("step") == step)]

    def put_first(recs, ep):
        """The chunk's FLUSH_DONE and REF_PUT trade places; their times stay."""
        flush, put = (next(r for r in recs if r.tags.get("epoch") == ep and r.tags.get("step") == s) for s in ("flush", "refput"))
        return [dataclasses.replace(r, event=put.event, words=put.words, tags=put.tags) if r is flush else
                dataclasses.replace(r, event=flush.event, words=flush.words, tags=flush.tags) if r is put else r for r in recs]

    def end_rc(rc: int):
        return lambda recs, ep: [dataclasses.replace(r, words=[*r.words[:-1], rc & 0xFFFFFFFF])
                                 if r.tags.get("epoch") == ep and r.tags.get("step") == "end" else r for r in recs]

    def not_released(d: Path) -> None:
        """Survivors (qa round 6, landing pre-check): del/xl-dmesg with Xen's line for a range of the borrower's window
        that the window's teardown (LEND_CLOSE reason 2: libxl destroying the crashed borrower) could not release, 2 us
        before that close: lend_window_teardown() prints it before it traces the close (xen-lending 0004, 0008)"""
        closes = [r for r in results["del"]["x"].recs if r.event == xt.LEND_CLOSE]
        if len(closes) != 1:
            raise SystemExit(f"S10 del: {len(closes)} LEND_CLOSE records, expected 1")
        path = priv(d) / "del/xl-dmesg.stdout"
        path.write_text(path.read_text() + txt.xen_line(closes[0].ns - 2 * US, f"d{DOMS['del']}: lending window gfn "
                                                      f"{FIRST_GFN:#x} order 18 not released: -12"))

    if sum(r.event == xt.LEND_REF_PUT for r in nx.recs) != 1:
        raise SystemExit("S10 reuse: expected one reference put, the new window's teardown")
    short_put = [dataclasses.replace(r, words=[*r.words[:-1], r.words[-1] - 1]) if r.event == xt.LEND_REF_PUT else r
                 for r in nx.recs]
    stale_reply = tf.Entry(CLK.trace(reuse["first_stale"] + 300 * US), "kworker/u16:2", 77, 3, tf.reply(24, 0, 9, xt.RETRY))
    for defect, description, must_fail, mutate in (
        ("fault-not-completed", "close/xen-trace.bin without the LEND_FAULT_DONE that Xen's CLOSE gave the fault in flight",
         ["close-faults-completed"],
         lambda d: (priv(d) / "close/xen-trace.bin").write_bytes(cx.encode(
             [r for r in cx.recs if not (r.event == xt.LEND_FAULT_DONE and r.tags.get("req") == close["req"])]))),
        ("close-before-obs", "close/guest.session.tsv: the run printed its first OBS line only after collect sent "
         "close-lending", ["close-under-load"], lambda d: _late_obs(priv(d) / "close/guest.session.tsv")),
        ("del-trigger-before-every-thread-faulted", "del/guest.session.tsv: thread 3 of the sliced run printed its first "
         "OBS line only after collect sent slot-del (R6-R66)", ["del-under-load"],
         lambda d: _late_obs(priv(d) / "del/guest.session.tsv", thread=3)),
        ("del-thread-without-obs", "del/guest.session.tsv: thread 2 of the sliced run, pinned to vCPU 2, printed no OBS "
         "line (survivors)", ["del-under-load"], lambda d: _no_obs(priv(d) / "del/guest.session.tsv", 2)),
        ("del-three-threads", "del/guest.session.tsv: the 4-vCPU race's run shows 3 THREAD lines, none for vCPU 3 (R6-R66)",
         ["del-under-load"], lambda d: _no_thread_line(priv(d) / "del/guest.session.tsv", 3)),
        ("xen-window-not-closed", "reuse/xen-trace.bin without the new incarnation's LEND_CLOSE: Xen kept the window",
         ["back-to-baseline"],
         lambda d: (priv(d) / "reuse/xen-trace.bin").write_bytes(reuse["joined"]([r for r in nx.recs if r.event != xt.LEND_CLOSE]))),
        ("lender-in-dom0", "lender-death/probe.cmd.json: the lender ran in dom0 while collect destroyed the driver domain",
         ["lender-death-teardown"],
         lambda d: _sub(priv(d) / "lender-death/probe.cmd.json", f'"where": "vm:{DRIVER}"', '"where": "dom0"')),
        ("stale-add-accepted", "reuse/old-probe.session.tsv: the stale slot-add on the dead window succeeds (A25: it "
         "must fail)", ["stale-handle-rejected"],
         lambda d: _sub(priv(d) / "reuse/old-probe.session.tsv", "prot=rw result=error errno=ESRCH", "prot=rw result=ok")),
        ("stale-add-accepted-reused", "reuse/old-probe.session.tsv: the stale slot-add after the XID was reused succeeds",
         ["stale-handle-rejected"],
         lambda d: _sub(priv(d) / "reuse/old-probe.session.tsv", "prot=rw result=error errno=EBADF", "prot=rw result=ok")),
        ("stale-map-succeeded", "reuse/old-probe.session.tsv: the stale process maps the reused-XID instance's lent GFN",
         ["stale-handle-rejected"],
         lambda d: _sub(priv(d) / "reuse/old-probe.session.tsv", "gfn=0x140000 result=error errno=EINVAL",
                        "gfn=0x140000 result=ok")),
        ("stale-revoke-new-window", "reuse/linux-trace.txt: the stale lender's task (pid 4398) revokes on the new "
         "incarnation's window", ["stale-handle-rejected", "new-incarnation-intact"],
         lambda d: (priv(d) / "reuse/linux-trace.txt").write_text(lt2.render(lt2.entries + [stale_revoke]))),
        ("new-data-changed", "reuse/guest-after.stdout: after the stale commands the guest reads one changed page",
         ["stale-handle-rejected"],
         lambda d: _sub(priv(d) / "reuse/guest-after.stdout", "bad=0 first_bad=-1", "bad=1 first_bad=5")),
        ("workers-thread-left", "borrower-death/threads.stdout: a thread of the dead borrower's GPU server unit remains",
         ["workers-gone"],
         lambda d: (priv(d) / "borrower-death/threads.stdout").write_text(
             (priv(d) / "borrower-death/threads.stdout").read_text()
             + f"{5210:7d} {5214:7d} {'qubes-virtgpu-host@25.service':<36} qubes-virtgpu-h\n")),
        ("workers-unit-active", "reuse/old/units.stdout: the old dom 28's GPU server unit is still active with its cgroup",
         ["workers-gone"],
         lambda d: _sub(priv(d) / "reuse/old/units.stdout", "Id=qubes-virtgpu-host@28.service\nActiveState=inactive\n"
                        "ControlGroup=\n", "Id=qubes-virtgpu-host@28.service\nActiveState=active\n"
                        "ControlGroup=/system.slice/qubes-virtgpu-host@28.service\n")),
        ("del-puts-moved", "del/xen-trace.bin: the slot kill's chunk puts one frame less and a later teardown chunk one "
         "more (with a leaf clear and a flush, in a range where nothing was mapped), so the totals still match and every "
         "chunk is well formed", ["del-no-surviving-leaf"],
         lambda d: (priv(d) / "del/xen-trace.bin").write_bytes(dx.encode(moved))),
        ("stale-fault-served", "reuse/old/xen-trace.bin: Xen completes a request of the dead window (reply RETRY) after "
         "its LEND_CLOSE", ["stale-handle-rejected"],
         lambda d: (priv(d) / "reuse/old/xen-trace.bin").write_bytes(ox.encode(ox.recs + [served]))),
        ("domid-reused-while-open", "reuse/held.stdout: dom 28 is no longer listed while the stale lending fd is open",
         ["reuse-domid-held"], lambda d: (priv(d) / "reuse/held.stdout").write_text(txt.xl_list(SYSTEM))),
        ("incarnation-unrecorded", f"borrowers.json lists {REUSE_VM}@3, a recreated incarnation with no borrower record "
         "(round 2 recorded no recreated incarnation)", ["borrower-no-virtio-gpu", "devmem-config-recorded"],
         lambda d: _sub(priv(d) / "borrowers.json", f'"{REUSE_VM}@2"]', f'"{REUSE_VM}@2", "{REUSE_VM}@3"]')),
        ("privcmd-ref-leaked", "baseline/refcnt-after.stdout: xen_privcmd holds one reference more than before S10",
         ["back-to-baseline"], lambda d: (priv(d) / "baseline/refcnt-after.stdout").write_text("4\n")),
        ("dying-domain-left", "baseline/xl-list.stdout: the destroyed dom 25 is still listed, dying",
         ["back-to-baseline"],
         lambda d: (priv(d) / "baseline/xl-list.stdout").write_text(
             txt.xl_list([*final[:4], (None, 25, 0, 2, "--p--d", 4.0), *final[4:]]))),
        ("xenstore-backend-left", "baseline/xenstore.stdout: dom0 still has a vbd backend node of the destroyed dom 25",
         ["back-to-baseline"],
         lambda d: (priv(d) / "baseline/xenstore.stdout").write_text(txt.xenstore_ls(_xenstore(alive, None) + [leftover]))),
        ("window-not-closed", "close/linux-trace.txt without privcmd's window close: the lending window never closed",
         ["back-to-baseline"],
         lambda d: (priv(d) / "close/linux-trace.txt").write_text(
             lt_close.render([e for e in lt_close.entries if e not in window_close]))),
        ("close-lending-failed", "close/probe.session.tsv: collect's close-lending fails (CLOSE_LENDING result=error "
         "errno=EIO) while Xen still records LEND_CLOSE reason 0", ["close-teardown"],
         lambda d: _sub(priv(d) / "close/probe.session.tsv", "CLOSE_LENDING result=ok",
                        "CLOSE_LENDING result=error errno=EIO")),
        ("munmap-callback-unclosed", "munmap/linux-trace.txt: a kswapd0 reclaim callback over the slot starts before "
         "the munmap and never ends", ["munmap-teardown"],
         lambda d: (priv(d) / "munmap/linux-trace.txt").write_text(lt_munmap.render(lt_munmap.entries + [hung]))),
        ("death-revoke-before-trigger", "borrower-death/xen-trace.bin: a revoke chunk between the fault in flight and "
         "the destroy puts every lent frame, so Xen's death teardown finds nothing lent", ["borrower-death-under-load"],
         lambda d: (priv(d) / "borrower-death/xen-trace.bin").write_bytes(bdx.encode(before_death))),
        # F5 (qa round 4): teardown chunks that refs_balanced passed before it ran S07's per-epoch rules
        ("borrower-death-no-leaf-clear", "borrower-death/xen-trace.bin: Xen's death teardown chunk flushes and puts the "
         "frames it owed but records no LEAF_CLEAR: the borrower's leaves stay",
         ["borrower-death-no-surviving-leaf", "privcmd-counters"], chunk_change("borrower-death", drop_step("leaf"))),
        ("lender-death-no-flush", "lender-death/xen-trace.bin: the teardown chunk clears the leaves and puts the frames "
         "with no FLUSH_DONE", ["lender-death-no-surviving-leaf", "privcmd-counters"],
         chunk_change("lender-death", drop_step("flush"))),
        ("munmap-refput-before-flush", "munmap/xen-trace.bin: the munmap's revoke chunk puts the frames before its "
         "all-CPU flush completed", ["munmap-no-surviving-leaf", "privcmd-counters"], chunk_change("munmap", put_first)),
        ("close-revoke-end-failed", "close/xen-trace.bin: the close's teardown chunk ends with REVOKE_END -16 (EBUSY)",
         ["close-no-surviving-leaf", "privcmd-counters"], chunk_change("close", end_rc(-16))),
        # F6 (qa round 4)
        ("stale-phase-late", "reuse/stale/xen-trace-xentrace: the stale phase's xentrace started 31 ms late, after the "
         "first stale command was sent", ["stale-handle-rejected"],
         lambda d: _later(priv(d) / "reuse/stale/xen-trace-xentrace.cmd.json", reuse["first_stale"] - reuse["t_cut"] + MS)),
        ("stale-phase-other-trace", "reuse/stale/xen-trace.bin holds the old incarnation's trace, not a cut of the reuse "
         "trace", ["stale-handle-rejected"], lambda d: (priv(d) / "reuse/stale/xen-trace.bin").write_bytes(ox.encode())),
        ("stale-window-event", "reuse/linux-trace.txt: a kworker (pid 77) traces a fault reply on the stale fd's window "
         "24 while the stale commands run", ["stale-handle-rejected"],
         lambda d: (priv(d) / "reuse/linux-trace.txt").write_text(lt2.render(lt2.entries + [stale_reply]))),
        ("reuse-put-short", "reuse/xen-trace.bin: the new window's teardown chunk puts 15 of the 16 frames it mapped",
         ["new-incarnation-intact", "privcmd-counters"],
         lambda d: (priv(d) / "reuse/xen-trace.bin").write_bytes(reuse["joined"](short_put))),
        # W4, W5 (qa round 4 sweep): checks that passed on an empty observation
        ("exec-no-close", "exec/xen-trace.bin holds no LEND_CLOSE", ["exec-no-events-after-close"],
         lambda d: (priv(d) / "exec/xen-trace.bin").write_bytes(results["exec"]["x"].encode(
             [r for r in results["exec"]["x"].recs if r.event != xt.LEND_CLOSE]))),
        # F7 (qa round 4)
        ("counters-gen-reused", "reuse/linux-trace.txt: the re-opened window's slot has generation 46, the old window's",
         ["privcmd-counters"], lambda d: (priv(d) / "reuse/linux-trace.txt").write_text(lt2.render(
             [dataclasses.replace(e, text=e.text.replace(" gen=47 ", " gen=46 ")) for e in lt2.entries]))),
        ("lending-fd-left", "reuse/old/lender-fds.stdout: after close-lending the stale lender still holds its lending "
         "fd (4 -> anon_inode:[privcmd-lend])", ["privcmd-counters"],
         lambda d: _sub(priv(d) / "reuse/old/lender-fds.stdout", "3 -> /dev/xen/privcmd\n",
                        "3 -> /dev/xen/privcmd\nlrwx------ 1 root root 64 Dec  9 07:51 4 -> anon_inode:[privcmd-lend]\n")),
        ("lender-fds-other-process", "reuse/old/lender-fds.stdout lists a process with no privcmd fd, not the live "
         "stale lender", ["privcmd-counters"],
         lambda d: (priv(d) / "reuse/old/lender-fds.stdout").write_text(
             "total 0\nlr-x------ 1 root root 64 Dec  9 07:51 0 -> /dev/null\n"
             "l-wx------ 1 root root 64 Dec  9 07:51 1 -> pipe:[52610]\nl-wx------ 1 root root 64 Dec  9 07:51 2 -> pipe:[52611]\n")),
        # Survivors (qa round 6, landing pre-check): Xen's line for a range of the window its teardown could not release
        ("del-not-released-leaf", f"del/xl-dmesg: Xen logged `d{DOMS['del']}: lending window gfn {FIRST_GFN:#x} "
         "order 18 not released: -12` as the crashed borrower's window went (LEND_CLOSE reason 2)",
         ["del-no-surviving-leaf"], not_released),
    ):
        make_negative(fixtures, CASE, "basic", defect, description, must_fail, mutate)
    # R6-R53 (qa round 6): a race whose traces both lack an operation, as Xen and privcmd would show it, is a product
    # result; a race whose Xen trace alone lacks one is a capture gap, which trace-covers-operation reports
    asked = ("privcmd_lend_fault:", "privcmd_lend_resolve:", "privcmd_lend_reply:")
    lt_del = results["del"]["lt"]

    def linux_without(lt_: tf.TraceText, rel: str, drop):
        return lambda d: (priv(d) / rel).write_text(lt_.render([e for e in lt_.entries if not drop(e)]))

    make_negative(fixtures, CASE, "basic", "close-not-under-load",
                  "close/xen-trace.bin and close/linux-trace.txt of a teardown that came before the borrower faulted "
                  "anything in: no fault, no LEND_MAP, no revoke that cleared a leaf", ["close-under-load"],
                  lambda d: ((priv(d) / "close/xen-trace.bin").write_bytes(cx.encode(idle)), linux_without(
                      lt_close, "close/linux-trace.txt", lambda e: e.text.startswith(asked) or (
                          e.text.startswith("privcmd_lend_revoke:") and e.tags.get("epoch") in cleared))(d)),
                  files=["private/close/xen-trace.bin", "private/close/linux-trace.txt"])
    make_negative(fixtures, CASE, "basic", "del-no-faults",
                  "del/xen-trace.bin and del/linux-trace.txt hold no fault: the borrower never faulted in",
                  ["del-faults-completed"], lambda d: ((priv(d) / "del/xen-trace.bin").write_bytes(
                      dx.encode([r for r in dx.recs if r.event not in (xt.LEND_FAULT, xt.LEND_FAULT_DONE)])),
                      linux_without(lt_del, "del/linux-trace.txt", lambda e: e.text.startswith(asked))(d)),
                  files=["private/del/xen-trace.bin", "private/del/linux-trace.txt"])
    traced = next(r for r in dx.recs if r.event == xt.LEND_FAULT)
    make_negative(fixtures, CASE, "basic", "del-fault-not-traced",
                  f"del/xen-trace.bin lacks the LEND_FAULT of request {traced.tags['req']}, which del's Linux trace shows "
                  "privcmd answering: a capture gap (R6-R53)", ["trace-covers-operation"],
                  lambda d: (priv(d) / "del/xen-trace.bin").write_bytes(dx.encode([r for r in dx.recs if r is not traced])))
    make_negative(fixtures, CASE, "basic", "kunit-counters-skipped",
                  "kunit/privcmd: lend_test_open_order, which opens windows, was skipped (ok # SKIP), so privcmd's KUnit "
                  "suite, cited as supplementary evidence, did not pass", ["privcmd-kunit-suite"],
                  m_kunit.recite("privcmd", m_kunit.log("privcmd", {"lend_test_open_order": "ok # SKIP no hypervisor"})),
                  files=m_kunit.files("privcmd"))
    with tempfile.TemporaryDirectory(prefix="lend-qa-s10-") as tmp:      # F6 (qa round 4): the review's record
        _reuse(CaseDir(Path(tmp), CASE, FLAGS, ARGV), reuse["t0"], stale_effect=True)
        diff = changed_files_except_negative_json(fixtures / "positive" / CASE / "basic" / "private/reuse",
                                                  Path(tmp) / "private/reuse")
        if diff != ["linux-trace-stats.txt", "linux-trace.txt", "stale/xen-trace.bin", "xen-trace.bin"]:
            raise SystemExit(f"S10 reuse with the stale effect differs from basic's in {diff}")
        effect = {rel: (Path(tmp) / "private/reuse" / rel).read_bytes() for rel in diff}
    make_negative(fixtures, CASE, "basic", "stale-revoke-refault",
                  "reuse: while the stale commands run, Xen revokes the new window's 16 leaves (one chunk, no "
                  "privcmd_lend_revoke in Linux's trace), and guest-after's reads fault them in again through the new "
                  "instance's active slot (16 LEND_FAULT and LEND_MAP), so guest-after still prints bad=0",
                  ["stale-handle-rejected"], lambda d: [(priv(d) / "reuse" / rel).write_bytes(b) for rel, b in effect.items()],
                  files=[f"private/reuse/{rel}" for rel in effect])

    def misspelt(d: Path) -> None:
        """F7 (qa round 4): the context's stopped_units misspells the GPU server unit; systemctl show reports the name
        as a unit that is not found, inactive and has no control group, before and after."""
        for rel in ("units-start.cmd.json", "units.cmd.json", "units.stdout"):
            path = priv(d) / "reuse/old" / rel
            path.write_text(path.read_text().replace("qubes-virtgpu-host@28.service", "qubes-virtgpu-hots@28.service"))
        start = priv(d) / "reuse/old/units-start.stdout"
        text = start.read_text()
        start.write_text(text.replace(text.split("\n\n")[0], "ControlGroup=\nId=qubes-virtgpu-hots@28.service\n"
                                      "LoadState=not-found\nActiveState=inactive\nInvocationID="))
    make_negative(fixtures, CASE, "basic", "baseline-unlisted",       # W1 (qa round 4 sweep)
                  "baseline: xl list and xenstore-ls both failed (exit 1, no output), so no dying domain and no leftover "
                  "XenStore node can be seen", ["back-to-baseline"],
                  lambda d: [_failed(priv(d), obs) for obs in ("baseline/xl-list", "baseline/xenstore")],
                  files=[f"private/baseline/{n}" for n in ("xenstore.cmd.json", "xenstore.stdout", "xl-list.cmd.json",
                                                           "xl-list.stdout")])
    make_negative(fixtures, CASE, "basic", "baseline-xenstore-failed",
                  "baseline/xenstore: xenstore-ls failed (exit 1, no output), so no leftover node of a gone domain can "
                  "be seen", ["back-to-baseline"], lambda d: _failed(priv(d), "baseline/xenstore"),
                  files=["private/baseline/xenstore.cmd.json", "private/baseline/xenstore.stdout"])

    def start_after_destroy(d: Path) -> None:
        """F7 (qa round 4): the old instance's units-start record taken 1 ms after collect destroyed it."""
        end = json.loads((priv(d) / "reuse/destroy.cmd.json").read_text())["t1_mono_ns"]
        path = priv(d) / "reuse/old/units-start.cmd.json"
        rec = json.loads(path.read_text())
        shift = end + MS - rec["t0_mono_ns"]
        for k in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"):
            rec[k] += shift
        path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    make_negative(fixtures, CASE, "basic", "workers-units-start-late",
                  "reuse/old/units-start.cmd.json: the units were listed only after collect destroyed the old instance",
                  ["workers-gone"], start_after_destroy)
    make_negative(fixtures, CASE, "basic", "workers-unit-misspelt",
                  "reuse/old: the stopped_units name of the GPU server unit is misspelt (qubes-virtgpu-hots@28.service); "
                  "systemctl show reports it inactive with no control group after the stop, and not found while the "
                  "instance ran", ["workers-gone"], misspelt,
                  files=[f"private/reuse/old/{n}" for n in ("units-start.cmd.json", "units-start.stdout", "units.cmd.json",
                                                            "units.stdout")])

    # F1 and F2 (qa round 5): the review's records of workers-gone and of the lender's fd listing
    def other_instance_units(d: Path) -> None:
        for rel in ("units-start.cmd.json", "units-start.stdout", "units-0.cmd.json", "units-0.stdout",
                    "units.cmd.json", "units.stdout"):
            path = priv(d) / "borrower-death" / rel
            path.write_text(path.read_text().replace("@25.service", "@24.service"))

    def exited_at_start(d: Path) -> None:
        path = priv(d) / "borrower-death/units-start.stdout"
        text = re.sub(r"(?m)^ControlGroup=.*$", "ControlGroup=", path.read_text())
        path.write_text(text.replace("ActiveState=active", "ActiveState=inactive"))

    def frontend_thread(d: Path) -> None:
        path = priv(d) / "borrower-death/threads.stdout"
        path.write_text(path.read_text() + f"{5120:7d} {5133:7d} {'xen-vhost-frontend@25.service':<36} xen-vhost-front\n")

    def moved(rel: str, to_obs: str, at: str, ns: int):
        """A command record moved, both clocks, to start `ns` after `at` (t0_mono_ns) of the record to_obs"""
        def mutate(d: Path) -> None:
            start = json.loads((priv(d) / f"{to_obs}.cmd.json").read_text())[at] + ns
            path = priv(d) / rel
            rec = json.loads(path.read_text())
            shift = start - rec["t0_mono_ns"]
            for k in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"):
                rec[k] += shift
            path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
        return mutate

    def del_crash_line(d: Path, reason: str) -> None:
        """del/xl-dmesg holding only the borrower's lending crash line, its reason replaced by `reason` and its gpa as
        Xen prints it (%#"PRIpaddr", x86 016lx): a domain already shutting down gets no second crash report"""
        path = priv(d) / "del/xl-dmesg.stdout"
        line = next(l for l in path.read_text().splitlines() if re.search(rf"\bd{DOMS['del']}v\d+ lent gpa ", l))
        gpa = re.search(r" lent gpa (0x[0-9a-f]+) ", line)[1]
        path.write_text(line.replace(gpa, f"{int(gpa, 16):#016x}").replace("lender replied 0x2", reason) + "\n")

    def vcpu_list_other_domain(d: Path) -> None:
        """C7 (qa round 6): del/vcpu-list printed the vCPUs of another domain (dom 99) of the same name. The race's
        dom 21 had no lending crash: privcmd answered its last fault RETRY, not FAIL, in both traces, and xl dmesg has
        no lending crash line of it, so neither R6-R81's rule (a borrower with such a line is gone) nor the rule that a
        borrower still listed had no fault answered FAIL decides first"""
        _del_answered(priv(d), results, xt.RETRY, "retry")
        (priv(d) / "del/xl-dmesg.stdout").write_text("")
        recorded("del/vcpu-list", rc=0)(d)
        (priv(d) / "del/vcpu-list.stdout").write_text(
            "Name                                ID  VCPU   CPU State   Time(s) Affinity (Hard / Soft)\n"
            + "".join(f"{VMS['del']:<35} 99 {v:>5} {6 + v:>5}   -b-       0.4 all / all\n" for v in (0, 1)))
        (priv(d) / "del/vcpu-list.stderr").write_text("")

    def failed_fault_borrower_running(d: Path) -> None:
        """Fail open (qa round 6, survivors): del's last fault stays answered FAIL in both traces, xl dmesg has no
        lending crash line of dom 21, and del/vcpu-list (exit 0) lists its four vCPUs running. Review 5q F1: its lender
        closed the window (_lender_close)"""
        _lender_close(priv(d), results)
        (priv(d) / "del/xl-dmesg.stdout").write_text("")
        _running(priv(d), "del", vcpus=4)

    def invalid_reply_borrower_running(d: Path) -> None:
        """Survivors (qa round 6, landing pre-check): R6-R81's crash branch alone, and its rule in every race. del's
        last fault is answered INVALID (reply 0) in both traces, and its crash line in xl dmesg is Xen's `lender
        replied 0` (Xen's %#x prints a zero reply as 0): a lending crash line, but no gone line. del/vcpu-list (exit 0)
        lists the borrower's vCPUs running, as in del-crash-line-borrower-running"""
        _del_answered(priv(d), results, xt.INVALID, "invalid")
        del_crash_line(d, "lender replied 0")
        _running(priv(d), "del", 4)

    def retried_line_borrower_running(d: Path) -> None:
        """Survivors (qa round 6, landing pre-check): R6-R81's gone-line branch alone. del's last fault is answered
        RETRY in both traces, and its lending crash line in xl dmesg is Xen's `retried after its window went` for the
        same vCPU, GFN and access instead of `lender replied 0x2`, its only crash record: a gone line bound to the race,
        which the gate's gfn form takes. del/vcpu-list (exit 0) lists the borrower's four vCPUs running. Review 5q F2
        (6b): its vCPU picks the RETRY up 10 us before the lender's unmap teardown begins, and the retried access
        faults only once that teardown removed the window (mem_lending_npf, 0007), where Xen logs the line, 5 us after
        the LEND_CLOSE"""
        _, close = _del_answered(priv(d), results, xt.RETRY, "retry", pickup=-10 * US)
        path = priv(d) / "del/xl-dmesg.stdout"
        line = next(l for l in path.read_text().splitlines() if re.search(rf"\bd{DOMS['del']}v\d+ lent gpa ", l))
        m = re.search(rf"\bd{DOMS['del']}v(\d+) lent gpa (0x[0-9a-f]+) (read|write): lender replied 0x2", line)
        path.write_text(txt.xen_line(close + 5 * US, f"d{DOMS['del']}v{m[1]} lent gfn {int(m[2], 16) >> 12:#x} {m[3]}: "
                                                    "retried after its window went, crashing domain"))
        _running(priv(d), "del", 4)

    def paused_vcpu_borrower_running(d: Path) -> None:
        """Survivors (qa round 6, landing pre-check): a listed borrower's paused vCPU alone. del's borrower lived
        (del_borrower_lived), but vCPU 1, whose last fault was answered RETRY, is listed paused (state --p)"""
        _del_lived(priv(d), results, 4)
        path = priv(d) / "del/vcpu-list.stdout"
        rows = path.read_text().split("\n")
        rows[2] = rows[2].replace("   -b-   ", "   --p   ")
        path.write_text("\n".join(rows))

    def lived_borrower_listed_before_trigger(d: Path) -> None:
        """Survivors (qa round 6, landing pre-check): a listed borrower's listing time alone. del's borrower lived
        (del_borrower_lived), but del/vcpu-list was recorded 20 ms before collect sent slot-del"""
        _del_lived(priv(d), results, 4)
        vcpu_list_before_trigger(d)

    def retry_after_close_borrower_running(d: Path) -> None:
        """Survivors (qa round 6, landing pre-check): Xen's crash line for a RETRY that came after its window closed.
        del's last fault is answered RETRY in both traces, and its crash line in xl dmesg is Xen's `lender replied 0x1
        after the window closed` for the same vCPU, GPA and access: a lending crash line, but no gone line.
        del/vcpu-list (exit 0) lists the borrower's vCPUs running, as in del-crash-line-borrower-running. Review 5q F2:
        Xen prints that line as the borrower's vCPU picks the RETRY up after a teardown marked the window closing
        (0007), here the lender's unmap (picked up 5 us after its first revoke), and the line moves with that
        LEND_FAULT_DONE"""
        moved, _ = _del_answered(priv(d), results, xt.RETRY, "retry", pickup=5 * US)
        del_crash_line(d, "lender replied 0x1 after the window closed")
        path = priv(d) / "del/xl-dmesg.stdout"
        stamp = re.match(r"\(XEN\) \[ *(\d+)\.(\d{6})\] (.*)", path.read_text().rstrip("\n"))
        path.write_text(txt.xen_line((int(stamp[1]) * 1_000_000 + int(stamp[2])) * 1000 + moved, stamp[3]))
        _running(priv(d), "del", 4)

    def vcpu_list_before_trigger(d: Path) -> None:
        """C7 (qa round 6): del/vcpu-list (exit 1: no such domain) was recorded before collect sent slot-del"""
        sent = next(int(line.split("\t", 1)[0]) for line in (priv(d) / "del/probe.session.tsv").read_text().splitlines()
                    if "\tin\tslot-del " in line)
        path = priv(d) / "del/vcpu-list.cmd.json"
        rec = json.loads(path.read_text())
        shift = rec["t0_mono_ns"] - (sent - 20 * MS)
        for k in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"):
            rec[k] -= shift
        path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")

    def other_pid(d: Path) -> None:
        path = priv(d) / "close/lender-fds.cmd.json"
        rec = json.loads(path.read_text())
        rec["argv"] = ["ls", "-l", "/proc/1874/fd"]
        path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")

    def threads_without_unit(d: Path) -> None:
        """C6 (qa round 6): the threads were listed without a unit column (ps -e -L -o pid=,lwp=,comm=)"""
        path = priv(d) / "borrower-death/threads.cmd.json"
        rec = json.loads(path.read_text())
        rec["argv"] = ["ps", "-e", "-L", "-o", "pid=,lwp=,comm="]
        path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
        out = priv(d) / "borrower-death/threads.stdout"
        out.write_text("".join(f"{w[0]:>7} {w[1]:>7} {w[3]}\n" for w in (line.split() for line in out.read_text().splitlines())))

    def recorded(obs: str, **changes):
        def mutate(d: Path) -> None:
            path = priv(d) / f"{obs}.cmd.json"
            path.write_text(json.dumps({**json.loads(path.read_text()), **changes}, indent=1, sort_keys=True) + "\n")
        return mutate

    units_files = [f"private/borrower-death/{n}" for n in ("units-start.cmd.json", "units-start.stdout",
                                                           "units-0.cmd.json", "units-0.stdout", "units.cmd.json",
                                                           "units.stdout")]
    during = [moved(f"borrower-death/{n}.cmd.json", "borrower-death/destroy", "t0_mono_ns", ns)   # R6-R69: in order
              for n, ns in (("units-0", MS), ("units", 36 * MS), ("threads", 71 * MS))]

    def units_stopped(d: Path) -> None:   # R6-R69 (qa round 6): collect stopping the units it should only list
        path = priv(d) / "end/domain-units-1.cmd.json"
        rec = json.loads(path.read_text())
        path.write_text(json.dumps({**rec, "argv": ["systemctl", "stop", *rec["argv"][8:]]}, indent=1, sort_keys=True) + "\n")
        (priv(d) / "end/domain-units-1.stdout").write_text("")
    for defect, description, must_fail, mutate, files in (
        ("workers-other-instance-units", "borrower-death/units-start, units-0 and units: collect listed dom 24's units "
         "(qubes-virtgpu-host@24.service, qubes-virtgpu-xenstore@24.service), not those of the destroyed dom 25, in "
         "every listing, R6-R69's poll units-0 included",
         ["workers-gone"], other_instance_units, units_files),
        ("workers-start-inactive", "borrower-death/units-start.stdout: both units had exited before collect destroyed "
         "the borrower: loaded, with their last InvocationID, but inactive and without a control group",
         ["workers-gone"], exited_at_start, None),
        ("workers-frontend-thread-left", "borrower-death/threads.stdout: a thread of xen-vhost-frontend@25.service, a "
         "unit of the destroyed dom 25 that the context's stopped_units does not name, still runs",
         ["workers-gone"], frontend_thread, None),
        ("workers-listed-during-destroy", "borrower-death/units-0, units and threads were listed from 1 ms after collect "
         "started xl destroy, before it returned", ["workers-gone"], lambda d: [m(d) for m in during],
         ["private/borrower-death/threads.cmd.json", "private/borrower-death/units-0.cmd.json",
          "private/borrower-death/units.cmd.json"]),
        ("workers-threads-without-unit", "borrower-death/threads: collect's listing ran without the unit column (ps -e -L "
         "-o pid=,lwp=,comm=), so no thread could name the dead borrower's units", ["workers-gone"], threads_without_unit,
         ["private/borrower-death/threads.cmd.json", "private/borrower-death/threads.stdout"]),
        ("workers-units-in-vm", "borrower-death/units: the stopped units were listed in the borrower qube "
         f"(vm:{VMS['borrower-death']}), not in dom0", ["workers-gone"],
         recorded("borrower-death/units", where=f"vm:{VMS['borrower-death']}"), None),
        ("lender-fds-other-pid", "close/lender-fds.cmd.json: the listing is ls -l /proc/1874/fd, of another dom0 process "
         "that holds /dev/xen/privcmd and no lending fd, not of the lender (pid 4216 in close/linux-trace.txt)",
         ["privcmd-counters"], other_pid, None),
        ("lender-fds-before-open", "close/lender-fds.cmd.json: the lender's fds were listed 1 ms after its session "
         "started, before its OPEN and so before its CLOSE_LENDING", ["privcmd-counters"],
         moved("close/lender-fds.cmd.json", "close/probe", "t0_mono_ns", MS), None),
        ("del-vcpu-list-other-domain", "del/vcpu-list: the listing shows two running vCPUs of dom 99, another domain of "
         "del's borrower's name, not of the race's dom 21, which had no lending crash: its last fault answered RETRY "
         "in both traces, and no lending crash line of it", ["del-no-paused-vcpu"], vcpu_list_other_domain,
         ["private/del/vcpu-list.cmd.json", "private/del/vcpu-list.stdout", "private/del/vcpu-list.stderr",
          "private/del/xl-dmesg.stdout", "private/del/xen-trace.bin", "private/del/linux-trace.txt"]),
        ("del-failed-fault-borrower-running", f"del: request {results['del']['req']}, answered FAIL in both traces, "
         "crashed nothing: del/xl-dmesg has no lending crash line of dom 21, and del/vcpu-list (exit 0) lists its four "
         "vCPUs running", ["del-no-paused-vcpu"], failed_fault_borrower_running,
         ["private/del/vcpu-list.cmd.json", "private/del/vcpu-list.stdout", "private/del/vcpu-list.stderr",
          "private/del/xl-dmesg.stdout", "private/del/xen-trace.bin"]),
        ("del-invalid-reply-borrower-running", f"del: request {results['del']['req']}, answered INVALID in both "
         "traces; del/xl-dmesg holds only its lending crash line, `lender replied 0`, with no gone line and no crash "
         "report; del/vcpu-list (exit 0) lists the four vCPUs of dom 21 running", ["del-no-paused-vcpu"],
         invalid_reply_borrower_running,
         ["private/del/linux-trace.txt", "private/del/vcpu-list.cmd.json", "private/del/vcpu-list.stdout",
          "private/del/vcpu-list.stderr", "private/del/xen-trace.bin", "private/del/xl-dmesg.stdout"]),
        ("del-retry-after-close-borrower-running", f"del: request {results['del']['req']}, answered RETRY in both "
         "traces; del/xl-dmesg holds only its lending crash line, `lender replied 0x1 after the window closed`, with no "
         "gone line and no crash report; del/vcpu-list (exit 0) lists the four vCPUs of dom 21 running",
         ["del-no-paused-vcpu"],
         retry_after_close_borrower_running,
         ["private/del/linux-trace.txt", "private/del/vcpu-list.cmd.json", "private/del/vcpu-list.stdout",
          "private/del/vcpu-list.stderr", "private/del/xen-trace.bin", "private/del/xl-dmesg.stdout"]),
        ("del-retried-line-borrower-running", f"del: request {results['del']['req']}, answered RETRY in both traces, "
         "and del/xl-dmesg holds only Xen's `retried after its window went` line of dom 21, with no `lender replied` line "
         "and no crash report; del/vcpu-list (exit 0) lists the four vCPUs of dom 21 running", ["del-no-paused-vcpu"],
         retried_line_borrower_running,
         ["private/del/linux-trace.txt", "private/del/vcpu-list.cmd.json", "private/del/vcpu-list.stdout",
          "private/del/vcpu-list.stderr", "private/del/xen-trace.bin", "private/del/xl-dmesg.stdout"]),
        ("del-paused-vcpu-borrower-running", f"del: request {results['del']['req']}, answered RETRY in both traces, "
         "crashed nothing (no lending crash line of dom 21 in del/xl-dmesg), and del/vcpu-list (exit 0, read after the "
         "trigger) lists dom 21's vCPU 1 paused (--p) and its other three vCPUs running", ["del-no-paused-vcpu"],
         paused_vcpu_borrower_running,
         ["private/del/linux-trace.txt", "private/del/vcpu-list.cmd.json", "private/del/vcpu-list.stdout",
          "private/del/vcpu-list.stderr", "private/del/xen-trace.bin", "private/del/xl-dmesg.stdout"]),
        ("del-borrower-listed-before-trigger", f"del: request {results['del']['req']}, answered RETRY in both traces, "
         "crashed nothing (no lending crash line of dom 21 in del/xl-dmesg), and del/vcpu-list (exit 0) lists the four "
         "vCPUs of dom 21 running, but was recorded 20 ms before collect sent slot-del", ["del-no-paused-vcpu"],
         lived_borrower_listed_before_trigger,
         ["private/del/linux-trace.txt", "private/del/vcpu-list.cmd.json", "private/del/vcpu-list.stdout",
          "private/del/vcpu-list.stderr", "private/del/xen-trace.bin", "private/del/xl-dmesg.stdout"]),
        ("del-vcpu-list-before-trigger", "del/vcpu-list: the borrower's vCPUs were listed 20 ms before collect sent "
         "slot-del", ["del-no-paused-vcpu"], vcpu_list_before_trigger, None),
        # R6-R69 (qa round 6): collect's waits before the after-baselines
        ("refcnt-after-before-the-wait", "baseline/refcnt-after: read while collect's last end/refcnt read still ran, "
         "before the count was seen back and steady", ["back-to-baseline"],
         moved("baseline/refcnt-after.cmd.json", "end/refcnt-1", "t0_mono_ns", 100 * US), None),
        ("end-unit-active-at-last-listing", f"end/domain-units-1.stdout: the close race's GPU server of dom {DOMS['close']} "
         "is still active with its cgroup at collect's last listing of S10's units", ["workers-gone", "back-to-baseline"],
         lambda d: _sub(priv(d) / "end/domain-units-1.stdout", "ActiveState=inactive\nControlGroup=\n",
                        f"ActiveState=active\nControlGroup=/system.slice/qubes-virtgpu-host@{DOMS['close']}.service\n"), None),
        ("end-units-stopped", "end/domain-units-1: collect's last listing of S10's units is a `systemctl stop` of them, "
         "where collect only lists", ["workers-gone", "back-to-baseline"], units_stopped,
         ["private/end/domain-units-1.cmd.json", "private/end/domain-units-1.stdout"]),
    ):
        make_negative(fixtures, CASE, "basic", defect, description, must_fail, mutate, files=files)

    # T7 (diag5): collect's note that the context gives no way to reuse the XID in this boot fails the part by name
    make_negative(fixtures, CASE, "basic", "reuse-skipped",
                  "reuse/skipped: collect noted that it skipped the XID reuse part (no recreate_same_xid_cmd in the "
                  "context); the records of an earlier reuse are still there",
                  ["stale-handle-rejected", "reuse-domid-held", "reuse-same-xid", "new-incarnation-intact"],
                  lambda d: (priv(d) / "reuse/skipped").write_text(f"no way to reuse XID {REUSE_DOM} in this boot\n"))


def _na_negatives(fixtures: Path) -> None:
    """A33: defects of a run declared not applicable, each in positive/S10/reuse-not-applicable's records"""
    part = ["stale-handle-rejected", "reuse-domid-held", "reuse-same-xid", "new-incarnation-intact"]

    def context(value: dict):
        return lambda d: (d / "private/context.json").write_text(json.dumps(value, indent=1) + "\n")

    def request(obs: str, command: str, rc: int, out: str):
        """A command record added at the end of the races, before the KUnit citation"""
        def mutate(d: Path) -> None:
            t = json.loads((d / "private/borrower-death/units.cmd.json").read_text())["t1_mono_ns"] + 50 * MS
            CaseDir(d, CASE, FLAGS, ARGV).cmd(obs, ["sh", "-c", command], "dom0", rc, out, "", t, t + 60 * MS)
        return mutate

    record = [f"private/{{}}.{n}" for n in ("cmd.json", "stderr", "stdout")]
    for defect, description, mutate, files in (
        ("undeclared", "private/context.json without reuse_xid: no declaration, and the reuse part did not run",
         context({k: v for k, v in NA_CONTEXT.items() if k != "reuse_xid"}), None),
        ("other-reason", "private/context.json declares reuse_xid \"not-applicable: qubes patch 1011\", a near miss of the "
         "declaration", context({**NA_CONTEXT, "reuse_xid": "not-applicable: qubes patch 1011"}), None),
        ("recreate-record", "reuse/recreate: the reuse part's request for the old XID ran on the target (its argv names no "
         "--domid)", request("reuse/recreate", f"/usr/local/lib/lend-qa/recreate-same-xid {REUSE_VM} {REUSE_DOM}", 0, ""),
         [f.format("reuse/recreate") for f in record]),
        ("domid-probe", "baseline/domid-probe: a record of another name asked Xen for domid 28 with the lab helper",
         request("baseline/domid-probe", f"/usr/local/lib/lend-qa/s10-domctl create --domid {REUSE_DOM} "
                 "/usr/local/lib/lend-qa/lend-reuse.json", 1, f"CREATE_FAILED want={REUSE_DOM} rc=-3\n"),
         [f.format("baseline/domid-probe") for f in record]),
    ):
        make_negative(fixtures, CASE, "reuse-not-applicable", f"reuse-na-{defect}", description, part, mutate, files=files)


def _pin(d: Path) -> None:
    """invocation.json's import block (A34): the record and the SHA-256 of the out/SHA256SUMS copied beside it"""
    path = d / "invocation.json"
    sums = hashlib.sha256((d / "private/import/SHA256SUMS").read_bytes()).hexdigest()
    path.write_text(json.dumps({**json.loads(path.read_text()), "import": {"record": IMPORT_RECORD, "sha256sums": sums,
                                                                            "source": IMPORT_SOURCE}},
                               indent=1, sort_keys=True) + "\n")


def _imported(fixtures: Path) -> None:
    """A34: the s10-lender harness's record r19-staging as the orchestrator checked it, copied as it is"""
    root = fixtures / "positive" / CASE / f"import-{IMPORT_RECORD}"
    if root.exists():
        shutil.rmtree(root)
    cd = CaseDir(root, CASE, FLAGS, [], run_id=IMPORT_RECORD)
    cd.expect({})
    shutil.copytree(IMPORT_DATA / "records" / IMPORT_RECORD, cd.private / "import/records" / IMPORT_RECORD)
    shutil.copy(IMPORT_DATA / "SHA256SUMS", cd.private / "import/SHA256SUMS")
    _pin(root)
    if json.loads((root / "invocation.json").read_text())["import"]["sha256sums"] != IMPORT_SHA256SUMS:
        raise SystemExit(f"S10 import: {IMPORT_DATA}/SHA256SUMS is not the out/SHA256SUMS the orchestrator checked")
    (root / "POSITIVE.json").write_text(json.dumps({"not_applicable": IMPORT_NA}, indent=1) + "\n")   # R6-R11, L6


def _import_negatives(fixtures: Path) -> None:
    """A34, A35: defects of an imported record. Each record defect comes with the record's SHA256SUMS line and pin made
    again, as the harness would write them, unless the defect is the sums themselves. A35 F3 adds a positive whose
    restricted privcmd results differ, which must still pass: they are information, not a check."""
    sums_rel = "private/import/SHA256SUMS"
    rel = f"private/import/records/{IMPORT_RECORD}/{STEPS_JSONL}"

    def restamp(d: Path, name: str, level: int) -> None:
        """level 2: the record file's SHA256SUMS line and the pin made again; 1: the line only; 0: neither"""
        if level:
            digest = hashlib.sha256((d / f"private/import/records/{IMPORT_RECORD}/{name}").read_bytes()).hexdigest()
            line = re.search(rf"^[0-9a-f]{{64}}  \./records/{IMPORT_RECORD}/{re.escape(name)}$", (d / sums_rel).read_text(),
                             re.M).group(0)
            _sub(d / sums_rel, line, f"{digest}  ./records/{IMPORT_RECORD}/{name}")
        if level == 2:
            _pin(d)

    def console(d: Path, rows: list[str]) -> None:
        """C1 (qa round 6): serial.log's k-th step line made again from the k-th steps.jsonl line where they differ, as
        s10lab.record writes it (`S10REC ` and the line's first 300 characters)"""
        path = d / f"private/import/records/{IMPORT_RECORD}/serial.log"
        lines = path.read_bytes().split(b"\n")
        for k, row in zip([k for k, line in enumerate(lines) if line.startswith(b"S10REC ")], rows):
            lines[k] = b"S10REC " + row[:300].encode() + lines[k][len(lines[k].rstrip(b"\r")):]
        path.write_bytes(b"\n".join(lines))

    def steps(change, level: int = 2):
        """change(steps) edits the parsed steps in place; only the lines it changed are written again (level 2: and
        their copies in serial.log, C1 qa round 6)"""
        def mutate(d: Path) -> None:
            path = d / rel
            lines = path.read_text().split("\n")
            parsed = [json.loads(line) if line.strip() else None for line in lines]
            before = [json.dumps(p, sort_keys=True) if p is not None else "" for p in parsed]
            change([p for p in parsed if p is not None])
            path.write_text("\n".join(json.dumps(p, sort_keys=True) if p is not None and json.dumps(p, sort_keys=True) != b
                                      else line for p, b, line in zip(parsed, before, lines)))
            if level == 2:
                console(d, [line for line in path.read_text().split("\n") if line.strip()])
                restamp(d, "serial.log", 1)
            restamp(d, STEPS_JSONL, level)
        return mutate

    def changed_by(mutate, twin: Path | None = None) -> list[str]:
        """the files a mutation of the import positive (or of `twin`) changes (a dry run on a copy)"""
        base = twin or positive
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "copy"
            shutil.copytree(base, copy)
            mutate(copy)
            return changed_files_except_negative_json(base, copy)

    def partial(d: Path) -> None:
        """C1 (qa round 6): the record without plan.txt, dom0-out/run.log and its console logs, its SHA256SUMS lines
        dropped and the pin made again"""
        gone = ["plan.txt", "dom0-out/run.log", *(f"dom0-out/consoles/{p.name}" for p in
                (d / f"private/import/records/{IMPORT_RECORD}/dom0-out/consoles").glob("*.log"))]
        for name in gone:
            (d / f"private/import/records/{IMPORT_RECORD}/{name}").unlink()
        (d / f"private/import/records/{IMPORT_RECORD}/dom0-out/consoles").rmdir()   # git keeps no empty directory
        kept = [line for line in (d / sums_rel).read_text().splitlines()
                if not any(line.endswith(f"./records/{IMPORT_RECORD}/{name}") for name in gone)]
        (d / sums_rel).write_text("\n".join(kept) + "\n")
        _pin(d)

    def other_host_log(d: Path) -> None:
        """C1 (qa round 6): host.log names another Xen image (the R4.3 RPM Xen's digest), the record restamped"""
        _sub(d / f"private/import/records/{IMPORT_RECORD}/host.log",
             "xen 9ad5b564824abc1ae88b2ed6eb54ce9e8872735b07842851c1445d74c0ed0717",
             "xen 844e7599bfb4633764e4bc366d9174d9182965a8a5f71cb3ca39a563a8cdb8c4")
        restamp(d, "host.log", 2)

    def other_xen(steps_: list[dict]) -> None:
        info = steps_[0]
        info["out"] = _replaced(info["out"], "xen_version            : 4.23-unstable", "xen_version            : 4.19.6")

    def bare_marks(d: Path) -> None:
        """C1 (qa round 6): serial.log replaced with one bare `S10REC ` line per step, so it holds no Xen line"""
        rows = [line for line in (d / rel).read_text().split("\n") if line.strip()]
        (d / f"private/import/records/{IMPORT_RECORD}/serial.log").write_text("S10REC \n" * len(rows))
        restamp(d, "serial.log", 2)

    def reuse(steps_: list[dict]) -> list[dict]:
        return [s for s in steps_ if s.get("scenario") == "xid-reuse"]

    def stale(steps_: list[dict], kind: str) -> list[dict]:
        return [s for s in reuse(steps_) if s.get("where") == "dom0-stale-probe" and str(s.get("cmd")).startswith(kind)]

    def created_while_open(steps_: list[dict]) -> None:
        first = next(s for s in reuse(steps_) if "CREATE_FAILED" in str(s.get("out", "")))
        first["rc"], first["out"] = 0, "CREATED domid=3 want=3 name=s10-b-reuse\nParsing config from /out/cfg/s10-b-reuse.cfg\n"

    def open_other_errno(steps_: list[dict]) -> None:
        first = next(s for s in reuse(steps_) if "CREATE_FAILED" in str(s.get("out", "")))
        if first["out"].count("domain creation fail: File exists") != 1:
            raise SystemExit("S10 import: the refused request has no single EEXIST line")
        first["out"] = first["out"].replace("domain creation fail: File exists", "domain creation fail: Invalid argument")

    def stale_add_new(steps_: list[dict]) -> None:
        add = stale(steps_, "slot-add")[-1]
        add["reply"], add["result"] = "SLOT op=add slot=2 gfn=0x100010 nr=16 prot=rw result=ok", "ok"

    def closed_other_errno(steps_: list[dict]) -> None:
        add = stale(steps_, "slot-add")[-1]
        add["reply"] = _replaced(add["reply"], "errno=EBADF", "errno=EINVAL")

    def old_window_mapped(steps_: list[dict]) -> None:
        mapped = stale(steps_, "foreign-map")[-1]
        mapped["reply"], mapped["result"] = re.sub(r"frame_err=-22\b.*$", "frame_err=0 result=ok", mapped["reply"]), "ok"

    def privcmd_rc(steps_: list[dict]) -> None:
        for mapped in stale(steps_, "foreign-map"):
            mapped["reply"] = _replaced(mapped["reply"], " rc=0 ", " rc=-1 ")

    def data_changed(steps_: list[dict]) -> None:
        check = [s for s in reuse(steps_) if str(s.get("cmd")).startswith("lend-guest check")][-1]
        check["lines"] = ["CHECK first=0 pages=16 gen=3 bad=1 first_bad=5"]

    def dying_left(steps_: list[dict]) -> None:
        end = max(k for k, s in enumerate(steps_) if s.get("cmd") == "xl destroy s10-b-reuse")
        for s in steps_[end + 1:]:
            if s.get("cmd") == "xl list":
                s["out"] += "(null)                                       3     0     1     --p--d      30.1\n"
            elif "(null)" in str(s.get("cmd")) and str(s.get("cmd")).endswith("wc -l"):
                s["out"] = "1\n"
            elif str(s.get("event", "")).startswith("snapshot-"):
                s["dying"] = "1"

    def later(steps_: list[dict]) -> None:
        steps_[0]["t"] = round(steps_[0]["t"] + 0.001, 3)

    def serial_reason(d: Path) -> None:
        """A35 F6: a lending reason line for dom 3 that only serial.log holds, after the stale foreign map against the
        recreated dom 3"""
        path = d / f"private/import/records/{IMPORT_RECORD}/serial.log"
        lines = path.read_bytes().split(b"\n")
        at = [k for k, line in enumerate(lines) if line.startswith(b"S10REC ") and b'"foreign-map 3 0x100000"' in line
              and b'"xid-reuse"' in line][-1]
        ending = lines[at][len(lines[at].rstrip(b"\r")):]
        lines.insert(at + 1, b"(XEN) d3v0 lent gpa 0x100000 read: lender replied 0x2, crashing domain" + ending)
        path.write_bytes(b"\n".join(lines))
        restamp(d, "serial.log", 2)

    positive = fixtures / "positive" / CASE / f"import-{IMPORT_RECORD}"
    variant = fixtures / "positive" / CASE / f"import-{IMPORT_RECORD}-privcmd-rc"
    if variant.exists():
        shutil.rmtree(variant)
    shutil.copytree(positive, variant)
    steps(privcmd_rc)(variant)
    for defect, description, must_fail, mutate in (
        ("recreate-while-open", "steps.jsonl: the request for dom 3 while the stale lending fd was open created it (exit 0, "
         "CREATED domid=3 want=3)", ["reuse-domid-held"], steps(created_while_open)),
        ("open-other-errno", "steps.jsonl: the request for dom 3 while the stale lending fd was open was refused with "
         "EINVAL, not EEXIST", ["lend-handle-open-eexist"], steps(open_other_errno)),
        ("stale-add-new", "steps.jsonl: the stale slot-add against the recreated dom 3 succeeded", ["stale-handle-rejected"],
         steps(stale_add_new)),
        ("closed-other-errno", "steps.jsonl: after its close-lending the stale slot-add failed with EINVAL, not EBADF",
         ["lend-handle-closed-ebadf"], steps(closed_other_errno)),
        ("old-window-mapped", "steps.jsonl: the stale foreign map of the old window's first GFN in the recreated dom 3 "
         "mapped a frame (frame_err=0)", ["old-window-frame-einval"], steps(old_window_mapped)),
        ("new-data-changed", "steps.jsonl: after the stale commands the recreated instance's guest reads one changed page",
         ["stale-handle-rejected"], steps(data_changed)),
        ("serial-reason", "serial.log: Xen's lending reason line for dom 3 after the stale commands, only in serial.log",
         ["stale-handle-rejected"], serial_reason),
        ("dying-left", "steps.jsonl: after the last destroy, xl list and the counts show dom 3 left dying to the end",
         ["back-to-baseline"], steps(dying_left)),
        ("partial", "the record without plan.txt, dom0-out/run.log and its six console logs, its SHA256SUMS lines and pin "
         "made again for what is left", ["imported-record"], partial),
        ("other-host-log", "host.log names another Xen image (the R4.3 RPM Xen's digest), with the record's SHA256SUMS "
         "line and pin made again", ["imported-record"], other_host_log),
        ("other-xen-version", "steps.jsonl: the setup's xl info prints xen_version 4.19.6, a Xen other than the pinned "
         "upstream staging one, with the record restamped", ["imported-record"], steps(other_xen)),
        ("serial-bare-marks", "serial.log: one bare S10REC line per step and no Xen line, restamped", ["imported-record"],
         bare_marks),
    ):
        make_negative(fixtures, CASE, f"import-{IMPORT_RECORD}", f"import-{defect}", description, must_fail, mutate,
                      files=changed_by(mutate))
    for defect, description, must_fail, mutate, changed in (
        ("tampered", "steps.jsonl: the first step's time changed, so the file no longer has its SHA256SUMS line",
         ["imported-record"], steps(later, 0), None),
        ("sums-unpinned", "steps.jsonl and its SHA256SUMS line changed together, so SHA256SUMS is not the pinned one",
         ["imported-record"], steps(later, 1), [rel, sums_rel]),
    ):
        make_negative(fixtures, CASE, f"import-{IMPORT_RECORD}", f"import-{defect}", description, must_fail, mutate,
                      files=changed)

    def beside_target_run(d: Path) -> None:
        """R6-R11 (qa round 6): the target run's directory with the imported record and invocation.json's import block
        added; its del race failed: del/vcpu-list exited 1 with no output"""
        shutil.copytree(positive / "private/import", d / "private/import")
        _pin(d)
        _failed(d / "private", "del/vcpu-list")

    target = fixtures / "positive" / CASE / "basic"
    make_negative(fixtures, CASE, "basic", "import-beside-target-run",
                  "the target run's directory, whose del race failed (del/vcpu-list exit 1, no output), with the imported "
                  f"record {IMPORT_RECORD} and invocation.json's import block added: the import leaves the races unjudged",
                  ["imported-record"], beside_target_run, files=changed_by(beside_target_run, target))


def _replaced(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise SystemExit(f"S10 import: {old!r} occurs {text.count(old)} times in {text!r}")
    return text.replace(old, new)


def _lender_negatives(fixtures: Path, results: dict) -> None:
    """A34, A35: the lender-death part's negatives, each failing its named checks"""
    ld, vm, dom = "lender-death", VMS["lender-death"], DOMS["lender-death"]

    def priv(d: Path, rel: str) -> Path:
        return d / "private" / ld / rel

    def record(d: Path, obs: str, at: str | None = None, **changes) -> None:
        """lender-death/<obs>.cmd.json with changes; at: a record whose end it starts 1 ms after"""
        path = priv(d, f"{obs}.cmd.json")
        rec = json.loads((priv(d, f"{at}.cmd.json") if at else path).read_text())
        if at:
            rec = {**rec, "t0_mono_ns": rec["t1_mono_ns"] + MS, "t1_mono_ns": rec["t1_mono_ns"] + 40 * MS,
                   "t0_real_ns": rec["t1_real_ns"] + MS, "t1_real_ns": rec["t1_real_ns"] + 40 * MS}
        path.write_text(json.dumps({**rec, **changes}, indent=1, sort_keys=True) + "\n")

    def outputs(d: Path, obs: str, out: str = "", err: str = "") -> None:
        priv(d, f"{obs}.stdout").write_text(out)
        priv(d, f"{obs}.stderr").write_text(err)

    def files(*names: str) -> list[str]:
        return [f"private/{ld}/{name}" for name in names]

    def ends(d: Path, rel: str) -> int:
        return json.loads((d / "private" / f"{rel}.cmd.json").read_text())["t1_mono_ns"]

    def moved(d: Path, rel: str, t0: int) -> None:
        """private/<rel>: the same record, taken from t0 on (both clocks)"""
        path = d / "private" / f"{rel}.cmd.json"
        rec = json.loads(path.read_text())
        shift = t0 - rec["t0_mono_ns"]
        rec.update({k: rec[k] + shift for k in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns")})
        path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")

    def window_leaked(d: Path) -> None:
        """R6-R18, R6-R40: once settled, Xen's page total is 4096 pages short: the target's whole lent window"""
        for x in "ab":
            priv(d, f"pages-{x}.stdout").write_text(_pages(FREE_PAGES - 4096))

    def over_slack(d: Path) -> None:
        """R6-R62, R6-R64: once settled, Xen's page total is 33 pages short: the 32-page slack plus one"""
        for x in "ab":
            priv(d, f"pages-{x}.stdout").write_text(_pages(FREE_PAGES - 33))

    def before(d: Path, x: str) -> Path:
        """R6-R64: the stdout of baseline/pages-before-<x>"""
        return d / "private" / "baseline" / f"pages-before-{x}.stdout"

    def lender_running(d: Path) -> None:
        """R6-R18: `xl domid` found the lender running before collect's qvm-run started it"""
        record(d, "lender-absent", rc=0)
        outputs(d, "lender-absent", f"{DRIVER_DOM}\n")

    def wrong_name(d: Path) -> None:
        priv(d, "borrower-name.stdout").write_text("sys-usb\n")
        for part in ("cmd.json", "stdout", "stderr"):
            priv(d, f"set-target.{part}").unlink()

    def set_target_failed(d: Path) -> None:
        record(d, "set-target", rc=1)
        outputs(d, "set-target", f"SET_TARGET_FAILED lender={DRIVER_DOM} target={dom} errno=1\n",
                f"s10-domctl: set-target {DRIVER_DOM} {dom}: Operation not permitted\n")

    def lent_read(d: Path) -> None:
        record(d, "access-other", rc=0)
        outputs(d, "access-other", f"READ first=0 pages={PAGES} gen=1 cpu=1 on=1 lent={PAGES} ones=0 other=0 first_lent=0\n")

    def paused(d: Path) -> None:
        record(d, "vcpu-list", rc=0)
        outputs(d, "vcpu-list", "Name                                ID  VCPU   CPU State   Time(s) Affinity (Hard / Soft)\n"
                f"{vm:<35}{dom:>3}     0     6   --p       0.8 all / all\n"
                f"{vm:<35}{dom:>3}     1     7   -b-       0.3 all / all\n")

    def hang(d: Path) -> None:
        record(d, "access-other", rc=None, error="TimeoutExpired(cmd=['qvm-run'], timeout=300)")
        outputs(d, "access-other")

    def destroyed_between(d: Path) -> None:
        """end-borrower-destroy, exit 0, between the borrower's name read and the lender's, as collect runs them"""
        name = json.loads(priv(d, "end-borrower-name.cmd.json").read_text())
        lender = json.loads(priv(d, "end-lender-name.cmd.json").read_text())
        t0, t1 = name["t1_mono_ns"] + MS // 2, lender["t0_mono_ns"] - MS // 2
        real = name["t1_real_ns"] - name["t1_mono_ns"]
        record(d, "end-borrower-destroy", at="end-borrower-name", argv=["xl", "destroy", str(dom)], rc=0,
               t0_mono_ns=t0, t1_mono_ns=t1, t0_real_ns=t0 + real, t1_real_ns=t1 + real)
        outputs(d, "end-borrower-destroy")

    def other_qube_destroyed(d: Path) -> None:
        """the destroy runs between the two name reads, so A35 F1's rule that the name read and the destroy are bound
        decides alone"""
        record(d, "end-borrower-name", rc=0)
        outputs(d, "end-borrower-name", "sys-usb\n")
        destroyed_between(d)

    def failed_fault_borrower_running(d: Path) -> None:
        """Fail open (qa round 6, survivors): the quiesce's FAIL answer at the lender's death crashed nothing. xl dmesg
        has no crash line, vcpu-list (exit 0) lists the borrower's two vCPUs running, both reads after the death ran in
        it and read all ones, and collect destroyed it at the end while XenStore still named it"""
        priv(d, "xl-dmesg.stdout").write_text("")
        _running(d / "private")
        record(d, "access-other", rc=0)
        outputs(d, "access-other", f"READ first=0 pages={PAGES} gen=1 cpu=1 on=1 lent=0 ones={PAGES} other=0 first_lent=-1\n")
        faulted_ran(d)
        record(d, "end-borrower-name", rc=0)
        outputs(d, "end-borrower-name", f"{vm}\n")
        destroyed_between(d)

    x, req = results[ld]["x"], results[ld]["req"]
    calm = [r for r in x.recs if not (r.tags.get("req") == req and r.event in (xt.LEND_FAULT, xt.LEND_FAULT_DONE))]

    def idle(d: Path) -> None:
        priv(d, "xen-trace.bin").write_bytes(x.encode(calm))
        record(d, "access-other", rc=0)
        outputs(d, "access-other", f"READ first=0 pages={PAGES} gen=1 cpu=1 on=1 lent=0 ones={PAGES} other=0 first_lent=-1\n")
        record(d, "access-faulted", rc=255)
        outputs(d, "access-faulted", "", f"{vm}: command failed with code: 255\n")
        priv(d, "xl-dmesg.stdout").write_text(f"(XEN) d{dom}v0 lent gfn {FIRST_GFN:#x} read: retried after its window went, "
                                              f"crashing domain\n(XEN) Domain {dom} (vcpu#0) crashed on cpu#6:\n")

    def one_thread(d: Path) -> None:
        """C2 (qa round 6): the run as A35 F4's collect started it, one thread on vCPU 0, so vCPU 1 never touched the
        window; both reads after the death found the borrower gone"""
        path = priv(d, "guest.session.tsv")
        path.write_text("".join(line for line in path.read_text().splitlines(True)
                                if "\tTHREAD id=1 " not in line and "\tOBS thread=1 " not in line))
        rec = json.loads(priv(d, "guest.cmd.json").read_text())
        rec["argv"][4] = "1"                          # lend-guest run 0 <pages> 1 <ms>
        priv(d, "guest.cmd.json").write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")

    def vcpu1_raced(d: Path) -> None:
        """C2 (qa round 6): collect destroyed the lender before vCPU 1's first OBS line"""
        path = priv(d, "guest.session.tsv")
        death = json.loads(priv(d, "destroy.cmd.json").read_text())["t0_mono_ns"]
        path.write_text("".join(line for line in path.read_text().splitlines(True)
                                if not ("\tOBS thread=1 " in line and int(line.split("\t", 1)[0]) < death)))

    def other_cpu_sigbus(d: Path) -> None:
        """C2 (qa round 6, review C F2): no fault in flight, so the borrower lived on; the read on vCPU 1 died of SIGBUS in
        the guest, and the later read on vCPU 0 met Xen's retried-fault crash"""
        idle(d)
        record(d, "access-other", rc=135)
        outputs(d, "access-other", "", f"{vm}: command failed with code: 135\n")

    def crash_unexplained(d: Path) -> None:
        """C2 (qa round 6): the borrower's crash line names the other vCPU and another page than the fault in flight"""
        path = priv(d, "xl-dmesg.stdout")
        text = path.read_text()
        m = re.search(rf"\bd{dom}v(\d) lent gpa (0x[0-9a-f]+) write", text)
        path.write_text(text.replace(m[0], f"d{dom}v{1 - int(m[1])} lent gpa {((int(m[2], 16) >> 12) + 9) << 12:#x} write", 1))

    fault = next(r for r in x.recs if r.tags.get("req") == req and r.event == xt.LEND_FAULT)
    fault_gpa = (fault.words[1] | fault.words[2] << 32) << 12
    assert fault.words[4] == 1, "the fault in flight at the death is vCPU 1's"

    def lent_on(ran: bool, read_fault: bool, lines: list[str]):
        """R6-R12 (qa round 6, review F4): a Xen that logs lending crash lines without crashing the borrower, which runs
        on: the read on vCPU 1 died of SIGSEGV (exit 139) in the guest; the read on vCPU 0 then ran and met a crash
        (ran) or found the borrower not started; read_fault: the fault in flight at the death was a read"""
        def mutate(d: Path) -> None:
            if read_fault:
                priv(d, "xen-trace.bin").write_bytes(x.encode(
                    [dataclasses.replace(r, words=[*r.words[:3], xt.READ, *r.words[4:]]) if r is fault else r for r in x.recs]))
            record(d, "access-other", rc=139)
            outputs(d, "access-other", "", f"{vm}: command failed with code: 139\n")
            if ran:
                record(d, "access-faulted", rc=255)
                outputs(d, "access-faulted", "", f"{vm}: command failed with code: 255\n")
            priv(d, "xl-dmesg.stdout").write_text("".join(f"(XEN) {line}\n" for line in lines))
        return mutate

    failed = {access: f"d{dom}v1 lent gpa {fault_gpa:#x} {access}: lender replied 0x2, crashing domain"
              for access in ("read", "write")}
    retried = [f"d{dom}v{v} lent gfn {FIRST_GFN + v:#x} read: retried after its window went, crashing domain" for v in (0, 1)]
    crashed = f"Domain {dom} (vcpu#0) crashed on cpu#6:"

    def idle_lent_read(d: Path) -> None:
        """R6-R26: the idle record (no fault in flight; the read on vCPU 0 met Xen's retried-fault crash) whose read on
        vCPU 1 read lent data back: a lent leaf left"""
        idle(d)
        outputs(d, "access-other", f"READ first=0 pages={PAGES} gen=1 cpu=1 on=1 lent={PAGES} ones=0 other=0 first_lent=0\n")

    def crash_extra_line(d: Path) -> None:
        """R6-R26: beside the crash line of the fault in flight, a second one that names the other vCPU and another page"""
        path = priv(d, "xl-dmesg.stdout")
        text = path.read_text()
        m = re.search(rf"^.*\bd{dom}v(\d) lent gpa (0x[0-9a-f]+) write.*\n", text, re.M)
        extra = m[0].replace(f"d{dom}v{m[1]} lent gpa {m[2]}",
                             f"d{dom}v{1 - int(m[1])} lent gpa {((int(m[2], 16) >> 12) + 9) << 12:#x}")
        path.write_text(text.replace(m[0], extra + m[0], 1))

    def ran_after_crash(d: Path) -> None:
        """R6-R26 (review F2): the read on vCPU 1 ran in the borrower after the death and read all ones"""
        record(d, "access-other", rc=0)
        outputs(d, "access-other", f"READ first=0 pages={PAGES} gen=1 cpu=1 on=1 lent=0 ones={PAGES} other=0 first_lent=-1\n")

    def moved_listing(d: Path, at: int) -> None:
        """vcpu-list moved to start at the monotonic time `at`, as long as it was"""
        listing = json.loads(priv(d, "vcpu-list.cmd.json").read_text())
        shift = at - listing["t0_mono_ns"]
        record(d, "vcpu-list", **{k: listing[k] + shift for k in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns")})

    def listing_early(d: Path) -> None:
        """R6-R26: vcpu-list taken 85 ms after the lender's destruction began, before that destruction ended"""
        moved_listing(d, json.loads(priv(d, "destroy.cmd.json").read_text())["t0_mono_ns"] + 85 * MS)

    def listing_before_reads(d: Path) -> None:
        """R6-R36: vcpu-list taken 20 ms after the lender's destruction and the run both ended, before the reads"""
        moved_listing(d, max(json.loads(priv(d, f"{obs}.cmd.json").read_text())["t1_mono_ns"] for obs in ("destroy", "guest"))
                      + 20 * MS)

    def faulted_ran(d: Path) -> None:
        """R6-R35: the read on vCPU 0 ran in the borrower too and read all ones"""
        record(d, "access-faulted", rc=0)
        outputs(d, "access-faulted", f"READ first=0 pages={PAGES} gen=1 cpu=0 on=0 lent=0 ones={PAGES} other=0 first_lent=-1\n")

    def exited(d: Path, which: str) -> None:
        """R6-R35: the read died in the guest (exit 255)"""
        record(d, f"access-{which}", rc=255)
        outputs(d, f"access-{which}", "", f"{vm}: command failed with code: 255\n")

    def logged(d: Path, line: str) -> None:
        """R6-R35: Xen also logged `line`"""
        path = priv(d, "xl-dmesg.stdout")
        path.write_text(path.read_text() + f"(XEN) {line}\n")

    def faulted_died(d: Path) -> None:
        """R6-R35: the read on vCPU 0 met Xen's retried-fault crash (exit 255), which Xen logged"""
        exited(d, "faulted")
        logged(d, retried[0])

    retry_done = x.encode([dataclasses.replace(r, words=[*r.words[:2], xt.RETRY])
                           if r.tags.get("req") == req and r.event == xt.LEND_FAULT_DONE else r for r in x.recs])

    def answered(d: Path) -> None:
        """R6-R35: the fault in flight at the death was answered (RETRY), so Xen logged no failed fault; the borrower's
        crash line is a retried access of vCPU 1 after the window went"""
        priv(d, "xen-trace.bin").write_bytes(retry_done)
        path = priv(d, "xl-dmesg.stdout")
        text = path.read_text()
        assert text.count(failed["write"]) == 1, failed["write"]
        path.write_text(text.replace(failed["write"], retried[1]))

    def read_crashed(run_retry: bool):
        """R6-R36 (review F2): answered; the read on vCPU 1 ran in the borrower and died of Xen's retried-fault crash, and
        the read on vCPU 0 found the borrower not started; run_retry: Xen also logged a retried access of vCPU 0 during
        the run without crashing the borrower"""
        def mutate(d: Path) -> None:
            answered(d)
            exited(d, "other")
            if run_retry:
                logged(d, retried[0])
        return mutate

    usage_also_create = USAGE + "       s10-domctl create --domid N [--reuse-timeout SECONDS] CONFIG.json\n"
    kernels_after = "private/baseline/qube-kernels-after.stdout"
    for defect, description, must_fail, mutate, changed in (
        ("lender-helper-offers-create", "preflight/s10-domctl: the staged helper is the lane's full build, whose usage also "
         "offers create", ["lender-death-set-target-only"],
         lambda d: (d / "private/preflight/s10-domctl.stderr").write_text(usage_also_create), None),
        ("lender-wrong-borrower-name", f"lender-death/borrower-name: XenStore names d{dom} sys-usb, not {vm}, so collect "
         "ran no set-target", ["lender-death-throwaway-names", "lender-death-set-target"], wrong_name,
         files("borrower-name.stdout", "set-target.cmd.json", "set-target.stdout", "set-target.stderr")),
        ("lender-context-other-qubes", "private/context.json names sys-net as lender_domain and personal as the "
         "lender-death borrower, while lender-xid, window-xid and set-target ran on lend-driver and lend-t-ldeath",
         ["lender-death-throwaway-names"],
         lambda d: (d / "private/context.json").write_text(json.dumps(
             {**CONTEXT, "lender_domain": "sys-net", "borrowers": {**VMS, "lender-death": "personal"}}, indent=1) + "\n"),
         None),
        ("lender-set-target-failed", f"lender-death/set-target: Xen refused to make d{DRIVER_DOM} the device model of "
         f"d{dom} (exit 1, SET_TARGET_FAILED errno=1)", ["lender-death-set-target"], set_target_failed,
         files("set-target.cmd.json", "set-target.stdout", "set-target.stderr")),
        ("lender-prefs-balanced", "preflight/lender-maxmem: the lender qube has maxmem 4000, so qmemman balances its memory",
         ["lender-death-lender-prefs"], lambda d: (d / "private/preflight/lender-maxmem.stdout").write_text("4000\n"), None),
        ("lender-other-kernel-changed", "baseline/qube-kernels-after: sys-net's kernel changed from the default during S10",
         ["lender-death-kernel-prefs"], lambda d: _sub(d / kernels_after, f"sys-net|{DEFAULT_KERNEL}", "sys-net|6.18.51-1.fc41"),
         None),
        ("lender-death-no-crash-line", f"lender-death/xl-dmesg: d{dom} crashed and is gone, with no logged reason",
         ["lender-death-vcpu-reads", "lender-death-no-paused-vcpu"],
         lambda d: priv(d, "xl-dmesg.stdout").write_text(f"(XEN) Domain {dom} (vcpu#0) crashed on cpu#6:\n"), None),
        ("lender-death-lent-data-read", "lender-death/access-other: the read on CPU 1 after the lender died got the lent "
         "pattern back: a lent leaf left", ["lender-death-vcpu-reads"], lent_read,
         files("access-other.cmd.json", "access-other.stdout", "access-other.stderr")),
        ("lender-death-paused-vcpu", f"lender-death/vcpu-list: d{dom} lives on with vCPU 0 paused, so the reads met no crash",
         ["lender-death-vcpu-reads", "lender-death-no-paused-vcpu"], paused,
         files("vcpu-list.cmd.json", "vcpu-list.stdout", "vcpu-list.stderr")),
        ("lender-death-read-hang", "lender-death/access-other: the read on CPU 1 never ended (qvm-run timed out after 300 s)",
         ["lender-death-vcpu-reads"], hang, files("access-other.cmd.json", "access-other.stderr")),
        ("lender-death-read-without-v", "lender-death/access-other and access-faulted: qvm-run without -v, as before "
         "R6-R68, where -p alone leaves it silent about a stopped qube, so their not-started lines cannot be trusted",
         ["lender-death-vcpu-reads"], lambda d: [record(d, f"access-{which}", argv=[
             a for a in json.loads(priv(d, f"access-{which}.cmd.json").read_text())["argv"] if a != "-v"])
             for which in ("other", "faulted")], files("access-other.cmd.json", "access-faulted.cmd.json")),
        ("lender-death-read-silent-exit", "lender-death/access-other: the read on CPU 1 after the lender died exited 1 "
         "with empty stdout and stderr, although its qvm-run had -v, which makes qvm-run say that a stopped qube is not "
         "started (R6-R76)", ["lender-death-vcpu-reads"], lambda d: outputs(d, "access-other"),
         files("access-other.stderr")),
        ("lender-death-dying-left", f"lender-death/gone: d{DOMS['del']}, the del race's dead borrower, is still "
         "listed, dying, after the lender-death part's destroys; neither of that part's domains is listed",
         ["lender-death-destroyed"],
         lambda d: priv(d, "gone.stdout").write_text(txt.xl_list([*SYSTEM, (None, DOMS["del"], 0, 1, "--p--d", 2.0)])),
         None),
        ("lender-death-failed-fault-borrower-running", f"lender-death: request {results[ld]['req']}, which the "
         "quiesce at the lender's death answered FAIL, crashed nothing: xl-dmesg has no crash line, vcpu-list (exit 0) "
         "lists the borrower's two vCPUs running, and both reads after the death ran in it and read all ones",
         ["lender-death-no-paused-vcpu"], failed_fault_borrower_running,
         files(*(f"{obs}.{part}" for obs in ("access-faulted", "access-other", "end-borrower-destroy", "end-borrower-name",
                                             "vcpu-list") for part in ("cmd.json", "stderr", "stdout")), "xl-dmesg.stdout")),
        ("lender-death-other-qube-destroyed", f"lender-death/end-borrower-name: d{dom} is now sys-usb in XenStore, and "
         "collect destroyed it anyway", ["lender-death-destroyed"], other_qube_destroyed,
         files("end-borrower-name.cmd.json", "end-borrower-name.stdout", "end-borrower-name.stderr",
               "end-borrower-destroy.cmd.json", "end-borrower-destroy.stdout", "end-borrower-destroy.stderr")),
        ("lender-death-slot-short", "lender-death/probe: the lender lent 63 pages (SLOT op=add ... nr=63), one fewer than "
         "the context's race_pages, 64 (R6-R51)", ["lender-death-free-memory"],
         lambda d: [_sub(priv(d, f"probe.{kind}"), "SLOT op=add slot=1 gfn=0x140000 nr=64 prot=rw result=ok",
                         "SLOT op=add slot=1 gfn=0x140000 nr=63 prot=rw result=ok") for kind in ("stdout", "session.tsv")],
         files("probe.stdout", "probe.session.tsv")),
        ("lender-death-guest-argv-short", "lender-death/guest: the run's recorded command is `lend-guest run 0`, its page "
         "count and the rest missing (R6-R51)", ["lender-death-under-load", "lender-death-vcpu-reads"],
         lambda d: record(d, "guest", argv=["lend-guest", "run", "0"]), files("guest.cmd.json")),
        ("lender-memory-below-baseline", "lender-death/pages-a, pages-b: once the domains were gone and the totals agreed, "
         "Xen's page total is 4096 pages (the target's whole lent window) below its total from before the lender started, "
         "with the same domains running", ["lender-death-free-memory"], window_leaked, files("pages-a.stdout", "pages-b.stdout")),
        ("lender-death-refcnt-with-lender", "baseline/refcnt-before: read after qvm-run started the lender, as collect read it "
         "before R6-R18, with the count refcnt-after shows", ["back-to-baseline"],
         lambda d: moved(d, "baseline/refcnt-before", ends(d, f"{ld}/lender-kallsyms") + MS), None),
        ("lender-death-refcnt-unsettled", "baseline/refcnt-after: read right after the lender-death part's domains were gone, "
         "before Xen's free memory had read the same twice", ["back-to-baseline"],
         lambda d: moved(d, "baseline/refcnt-after", ends(d, f"{ld}/gone") + MS), None),
        # r6-r18-refcnt-after-bound (survivors at 9b9b87e1): refcnt-after stays after R6-R69's end polls, so only
        # R6-R18's rule that it follows the lender-death part's free memory coming back rejects it
        ("lender-death-free-memory-back-after-refcnt", "lender-death/free-b: collect read Xen's free memory the second "
         "time, which shows it back after the lender-death part, only after baseline/refcnt-after",
         ["back-to-baseline"],
         lambda d: moved(d, f"{ld}/free-b", ends(d, "baseline/refcnt-after") + MS), None),
        ("lender-death-free-memory-with-lender", "baseline/pages-before-b: read after qvm-run started the lender, though "
         "before the lender-death part began", ["lender-death-free-memory"],
         lambda d: moved(d, "baseline/pages-before-b", ends(d, f"{ld}/lender-kallsyms") + MS), None),
        ("lender-death-kernel-prefs-with-lender", "baseline/default-kernel-before: read after qvm-run started the lender, "
         "though before the lender-death part began", ["lender-death-kernel-prefs"],
         lambda d: moved(d, "baseline/default-kernel-before", ends(d, f"{ld}/lender-kallsyms") + MS), None),
        ("lender-death-free-memory-unsettled", "lender-death/pages-a: Xen's page total 1 page short of pages-b's, read 1 s "
         "before it: not yet settled", ["lender-death-free-memory"],
         lambda d: priv(d, "pages-a.stdout").write_text(_pages(FREE_PAGES - 1)), None),
        ("lender-death-free-memory-before-gone", "lender-death/pages-a: read before the lender-death part's domains were gone",
         ["lender-death-free-memory"], lambda d: moved(d, f"{ld}/pages-a", ends(d, f"{ld}/gone") - 50 * MS), None),
        ("lender-death-free-memory-reads-close", "lender-death/pages-b: read 100 ms after pages-a, not 1 s",
         ["lender-death-free-memory"], lambda d: moved(d, f"{ld}/pages-b", ends(d, f"{ld}/pages-a") + 100 * MS), None),
        ("lender-death-free-memory-domains-differ", "lender-death/pages-b: a domain d7 that pages-before does not list holds "
         "1024 pages that Xen's free pool lost, so the page total is the same but the domains are not",
         ["lender-death-free-memory"], lambda d: priv(d, "pages-b.stdout").write_text(_pages(FREE_PAGES - 1024, {7: 1024})),
         None),
        ("lender-death-free-memory-settle-domains-differ", "lender-death/pages-a: a domain d7 holds 1024 pages that Xen's "
         "free pool lost, so pages-a and pages-b give the same page total with other domains: the reading had not settled "
         "(R6-R73)", ["lender-death-free-memory"],
         lambda d: priv(d, "pages-a.stdout").write_text(_pages(FREE_PAGES - 1024, {7: 1024})), None),
        ("lender-death-free-memory-over-slack", "lender-death/pages-a, pages-b: once the domains were gone and the totals "
         "agreed, Xen's page total is 33 pages (the 32-page slack plus one) below its total from before the lender "
         "started, with the same domains running (R6-R62, R6-R64)", ["lender-death-free-memory"], over_slack,
         files("pages-a.stdout", "pages-b.stdout")),
        ("lender-death-free-memory-baseline-unsettled", "baseline/pages-before-b: Xen's page total 1 page short of "
         "pages-before-a's, read 1 s after it: the total before the lender started had not settled (R6-R64)",
         ["lender-death-free-memory"], lambda d: before(d, "b").write_text(_pages(FREE_PAGES - 1)), None),
        ("lender-death-free-memory-baseline-dying", "baseline/pages-before-a: sys-net (d1) was dying, with the same "
         "domains and page total as pages-before-b (R6-R64)", ["lender-death-free-memory"],
         lambda d: _sub(before(d, "a"), "DOM dom=1 tot_pages=102400 dying=0\n", "DOM dom=1 tot_pages=102400 dying=1\n"),
         None),
        ("lender-death-free-memory-baseline-reads-close", "baseline/pages-before-b: read 100 ms after pages-before-a, "
         "not 1 s (R6-R64)", ["lender-death-free-memory"],
         lambda d: moved(d, "baseline/pages-before-b", ends(d, "baseline/pages-before-a") + 100 * MS), None),
        ("lender-death-free-memory-baseline-domains-differ", "baseline/pages-before-b: a domain d7 that pages-before-a "
         "does not list holds 1024 pages that Xen's free pool lost, so the page total is the same but the domains are "
         "not (R6-R64)", ["lender-death-free-memory"],
         lambda d: before(d, "b").write_text(_pages(FREE_PAGES - 1024, {7: 1024})), None),
        ("lender-death-lender-running-before", f"lender-death/lender-absent: the lender ran (d{DRIVER_DOM}) before collect's "
         "qvm-run started it, so S10's baselines were read with it",
         ["back-to-baseline", "lender-death-free-memory", "lender-death-kernel-prefs"], lender_running, files("lender-absent.cmd.json", "lender-absent.stdout", "lender-absent.stderr")),
        ("lender-death-idle-ones", "lender-death: no fault was in flight when the lender died (xen-trace.bin), so the "
         "borrower lived on: the read on CPU 1 got all ones, and the one on CPU 0 met Xen's retried-fault crash. A35 F4 "
         "accepts both; only decision 7's under-load fails", ["lender-death-under-load"], idle,
         files("xen-trace.bin", "access-other.cmd.json", "access-other.stdout", "access-other.stderr",
               "access-faulted.cmd.json", "access-faulted.stderr", "xl-dmesg.stdout")),
        ("lender-death-one-thread", "lender-death/guest: the run had one thread, on vCPU 0, as A35 F4's collect started "
         "it, so vCPU 1 never touched the window before the lender died, and both reads after the death found the borrower "
         "gone", ["lender-death-vcpu-reads"], one_thread, files("guest.session.tsv", "guest.cmd.json")),
        ("lender-death-vcpu1-raced", "lender-death/guest.session.tsv: collect destroyed the lender before vCPU 1's first "
         "OBS line, so vCPU 1 never touched the window before the death", ["lender-death-vcpu-reads"], vcpu1_raced, None),
        ("lender-death-other-cpu-sigbus", "lender-death: no fault was in flight at the death; the read on vCPU 1 died of "
         "SIGBUS (exit 135) with the borrower running, and the later read on vCPU 0 met Xen's retried-fault crash, whose "
         "line names vCPU 0", ["lender-death-vcpu-reads", "lender-death-under-load"], other_cpu_sigbus,
         files("xen-trace.bin", "access-other.cmd.json", "access-other.stderr", "access-faulted.cmd.json",
               "access-faulted.stderr", "xl-dmesg.stdout")),
        ("lender-death-crash-unexplained", "lender-death/xl-dmesg: the borrower's crash line names the other vCPU and "
         "another page than the fault in flight at the death", ["lender-death-vcpu-reads"], crash_unexplained, None),
        ("lender-death-other-cpu-sigsegv", "lender-death (R6-R12, review F4): Xen logged the failed read of vCPU 1's fault "
         "in flight at the death without crashing the borrower; the read on vCPU 1 died of SIGSEGV (exit 139) in the "
         "running guest, and the later read on vCPU 0 met Xen's retried-fault crash", ["lender-death-vcpu-reads"],
         lent_on(True, True, [failed["read"], retried[0], crashed]),
         files("xen-trace.bin", "access-other.cmd.json", "access-other.stderr", "access-faulted.cmd.json",
               "access-faulted.stderr", "xl-dmesg.stdout")),
        ("lender-death-sigsegv-before-crash", "lender-death (R6-R12): as other-cpu-sigsegv, but vCPU 0's retried-fault "
         "crash came before the read on vCPU 0, which found the borrower not started; no retried line is the vCPU 1 "
         "read's own", ["lender-death-vcpu-reads"], lent_on(False, True, [failed["read"], retried[0], crashed]),
         files("xen-trace.bin", "access-other.cmd.json", "access-other.stderr", "xl-dmesg.stdout")),
        ("lender-death-sigsegv-own-retry", "lender-death (R6-R12): Xen logged a retried read on vCPU 1 without crashing the "
         "borrower; the read on vCPU 1 died of SIGSEGV in the running guest, and the later read on vCPU 0 ran and met the "
         "crash, so the crash came after the vCPU 1 read had ended", ["lender-death-vcpu-reads"],
         lent_on(True, False, [failed["write"], retried[1], retried[0], crashed]),
         files("access-other.cmd.json", "access-other.stderr", "access-faulted.cmd.json", "access-faulted.stderr",
               "xl-dmesg.stdout")),
        ("lender-death-read-after-crash", "lender-death (R6-R26, review F2): Xen logged the failed write of the fault in "
         "flight at the death without crashing the borrower; the read on vCPU 1 then ran in it and read all ones, and the "
         "read on vCPU 0 found the borrower not started, with no crash of its own", ["lender-death-vcpu-reads"],
         ran_after_crash, files("access-other.cmd.json", "access-other.stdout", "access-other.stderr")),
        ("lender-death-listing-before-crash", "lender-death/vcpu-list (R6-R26): the listing that found the borrower gone was "
         "taken 85 ms into the lender's destruction, before the crash it is to show", ["lender-death-vcpu-reads"],
         listing_early, None),
        ("lender-death-reads-ran-borrower-running", "lender-death (R6-R35, review F1): Xen logged the failed write of the "
         "fault in flight at the death without crashing the borrower: both reads after the death ran in it and read all "
         "ones, and vcpu-list (exit 0) lists both of its vCPUs running", ["lender-death-vcpu-reads",
                                                                         "lender-death-no-paused-vcpu"],
         lambda d: (ran_after_crash(d), faulted_ran(d), _running(d / "private")),
         files("access-other.cmd.json", "access-other.stdout", "access-other.stderr", "access-faulted.cmd.json",
               "access-faulted.stdout", "access-faulted.stderr", "vcpu-list.cmd.json", "vcpu-list.stdout",
               "vcpu-list.stderr")),
        ("lender-death-ran-then-died", "lender-death (R6-R35, review F1): Xen logged the failed write of the fault in flight "
         "at the death without crashing the borrower: the read on vCPU 1 then ran in it and read all ones, and the read on "
         "vCPU 0 met Xen's retried-fault crash", ["lender-death-vcpu-reads"], lambda d: (ran_after_crash(d), faulted_died(d)),
         files("access-other.cmd.json", "access-other.stdout", "access-other.stderr", "access-faulted.cmd.json",
               "access-faulted.stderr", "xl-dmesg.stdout")),
        ("lender-death-died-after-not-started", "lender-death (R6-R35): after the failed write of the fault in flight at the "
         "death, the read on vCPU 1 found the borrower not started, yet the later read on vCPU 0 met Xen's retried-fault "
         "crash in it", ["lender-death-vcpu-reads"], faulted_died,
         files("access-faulted.cmd.json", "access-faulted.stderr", "xl-dmesg.stdout")),
        ("lender-death-idle-read-hang", "lender-death (R6-R35): no fault was in flight at the death; the read on vCPU 1 "
         "never ended (a hang), and the read on vCPU 0 met Xen's retried-fault crash", ["lender-death-vcpu-reads",
                                                                                      "lender-death-under-load"],
         lambda d: (idle(d), hang(d)),
         files("xen-trace.bin", "access-other.cmd.json", "access-other.stderr", "access-faulted.cmd.json",
               "access-faulted.stderr", "xl-dmesg.stdout")),
        ("lender-death-died-without-own-line", "lender-death (R6-R35): answered, and Xen logged a retried access of vCPU 1; "
         "the read on vCPU 1 found the borrower not started, yet the later read on vCPU 0 died with no crash line of its "
         "own", ["lender-death-vcpu-reads"], lambda d: (answered(d), exited(d, "faulted")),
         files("xen-trace.bin", "xl-dmesg.stdout", "access-faulted.cmd.json", "access-faulted.stderr")),
        ("lender-death-ran-after-read-crash", "lender-death (R6-R35): answered; the read on vCPU 1 died of a retried-fault "
         "crash that Xen logged, yet the later read on vCPU 0 ran in the borrower and read all ones",
         ["lender-death-vcpu-reads"], lambda d: (answered(d), exited(d, "other"), faulted_ran(d)),
         files("xen-trace.bin", "xl-dmesg.stdout", "access-other.cmd.json", "access-other.stderr",
               "access-faulted.cmd.json", "access-faulted.stdout", "access-faulted.stderr")),
        ("lender-death-not-started-then-ran", "lender-death (R6-R35): answered, and Xen logged a retried access of vCPU 1; "
         "the read on vCPU 1 found the borrower not started, yet the later read on vCPU 0 ran in it and read all ones",
         ["lender-death-vcpu-reads"], lambda d: (answered(d), faulted_ran(d)),
         files("xen-trace.bin", "xl-dmesg.stdout", "access-faulted.cmd.json", "access-faulted.stdout",
               "access-faulted.stderr")),
        ("lender-death-listing-before-read-crash", "lender-death (R6-R36, review F2): the fault in flight at the death was "
         "answered (RETRY); the read on vCPU 1 ran in the borrower and died of Xen's retried-fault crash, the read on vCPU 0 "
         "found the borrower not started, and vcpu-list was taken 20 ms after the death and the run ended, before the read "
         "on vCPU 1 crashed the borrower", ["lender-death-vcpu-reads"],
         lambda d: (read_crashed(False)(d), listing_before_reads(d)),
         files("xen-trace.bin", "xl-dmesg.stdout", "access-other.cmd.json", "access-other.stderr", "vcpu-list.cmd.json")),
        ("lender-death-run-retry-borrower-lived", "lender-death (R6-R36, review F2): as listing-before-read-crash with "
         "vcpu-list after the reads, and Xen also logged a retried access of vCPU 0 during the run without crashing the "
         "borrower, which then ran the read on vCPU 1", ["lender-death-vcpu-reads"], read_crashed(True),
         files("xen-trace.bin", "xl-dmesg.stdout", "access-other.cmd.json", "access-other.stderr")),
        ("lender-death-idle-lent-read", "lender-death (R6-R26): no fault was in flight at the death; the read on vCPU 1 "
         "read lent data back (a lent leaf left), and the later read on vCPU 0 met Xen's retried-fault crash",
         ["lender-death-vcpu-reads", "lender-death-under-load"], idle_lent_read,
         files("xen-trace.bin", "access-other.cmd.json", "access-other.stdout", "access-other.stderr",
               "access-faulted.cmd.json", "access-faulted.stderr", "xl-dmesg.stdout")),
        ("lender-death-crash-extra-line", "lender-death/xl-dmesg (R6-R26): beside the crash line of the fault in flight, a "
         "second one names the other vCPU and another page, which no access explains", ["lender-death-vcpu-reads"],
         crash_extra_line, None),
    ):
        make_negative(fixtures, CASE, "basic", defect, description, must_fail, mutate, files=changed)


def _borrower_lived(fixtures: Path, results: dict) -> None:
    """Survivors (qa round 6, sweep): a del borrower that lived, the first positive of <R>-no-paused-vcpu's listed branch:
    its last fault, which basic's privcmd answered FAIL, answered RETRY in both traces, no lending crash line of it in xl
    dmesg, and vcpu-list (exit 0) listing its four vCPUs running. A positive, and one negative: a row cut short"""
    twin = "del-borrower-lived"
    root = fixtures / "positive" / CASE / twin
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(fixtures / "positive" / CASE / "basic", root)
    _del_lived(root / "private", results, 4)
    restat(fixtures / "positive" / CASE / "basic", root)     # review 5q F2: the resolve line's tracefs statistics

    def short_row(d: Path) -> None:
        path = d / "private/del/vcpu-list.stdout"
        rows = path.read_text().split("\n")
        name, dom, vcpu = rows[4].split()[:3]
        rows[4] = f"{name:<35}{dom:>3}     {vcpu}"
        path.write_text("\n".join(rows))
    make_negative(fixtures, CASE, twin, "del-short-vcpu-row", f"del/vcpu-list (survivors): the row of vCPU 3 of dom "
                  f"{DOMS['del']} ends after its VCPU column, so it shows neither CPU nor state", ["del-no-paused-vcpu"],
                  short_row)
    # review 5q F1: Xen closed the lived borrower's window as the borrower died (its own teardown), before vcpu-list
    # listed it: a dying domain still listed
    dying = results["del"]["x"].encode(_answered(results, xt.RETRY))
    make_negative(fixtures, CASE, twin, "del-listed-borrower-dying", "del/xen-trace.bin (review 5q F1): Xen closed the "
                  "lived borrower's window with reason 2 (LEND_CLOSE_BORROWER, its own domain teardown) 76 ms before "
                  "vcpu-list (exit 0) listed its four vCPUs running", ["del-no-paused-vcpu"],
                  lambda d: (d / "private/del/xen-trace.bin").write_bytes(dying))
    # review 5p F1: crash records the gate takes, each the only one of the lived borrower: Xen's line for a request
    # refused because the server was disabled after the lockless check (0007), and Xen's generic crash report
    basic = (fixtures / "positive" / CASE / "basic" / "private/del/xl-dmesg.stdout").read_text().splitlines()
    m = re.search(rf"\b(d{DOMS['del']}v\d+) lent gpa (0x[0-9a-f]+) (read|write): lender replied 0x2, crashing domain", basic[0])
    refused = basic[0].replace(m[0], f"{m[1]} lent gfn {int(m[2], 16) >> 12:#x} {m[3]}: request refused, crashing domain")
    # review 5q F2 (6b): every server disable pauses the borrower (Xen 4.19 ioreq.c), so ioreq_send() refuses a
    # request of an open window's enabled server only on a bad slot state or event channel, which it logs first:
    # here state 3 (IORESP_READY), which a lender that wrote a reply with no request pending left; privcmd never does
    bad = basic[0].replace(basic[0].split("] ", 1)[1], f"{m[1]} device model set bad IO state 3")
    make_negative(fixtures, CASE, twin, "del-request-refused-borrower-running", "del/xl-dmesg (survivors, review 5p): its "
                  f"only crash record is Xen's `{m[1]} lent gfn {int(m[2], 16) >> 12:#x} {m[3]}: request refused` line, for "
                  "the GFN of the last fault, after Xen's `device model set bad IO state 3`; every traced fault is "
                  "answered, and vcpu-list (exit 0) lists the four vCPUs running", ["del-no-paused-vcpu"],
                  lambda d: (d / "private/del/xl-dmesg.stdout").write_text(bad + "\n" + refused + "\n"))
    report = [basic[0].replace(basic[0].split("] ", 1)[1], "domain_crash called from arch/x86/hvm/svm/svm.c:1659")] + basic[1:]

    def dmesg_moved(race: str, word: str, offset: int):
        """del/xl-dmesg's record moved, both clocks, to start `offset` ns after `race`'s probe sent `word` (its trigger)"""
        def mutate(d: Path) -> None:
            sent = next(int(line.split("\t", 1)[0]) for line in (d / f"private/{race}/probe.session.tsv").read_text()
                        .splitlines() if f"\tin\t{word} " in line)
            path = d / "private/del/xl-dmesg.cmd.json"
            rec = json.loads(path.read_text())
            shift = sent + offset - rec["t0_mono_ns"]
            for k in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"):
                rec[k] += shift
            path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
        return mutate
    # landing pre-check: the xl dmesg that the listed branch and the leaf term read must be the race's own: read after
    # its trigger, before the next's
    make_negative(fixtures, CASE, twin, "del-dmesg-before-trigger", "del/xl-dmesg (survivors, landing pre-check): the "
                  "lived borrower's xl dmesg was recorded 20 ms before collect sent slot-del",
                  ["del-no-paused-vcpu", "del-no-surviving-leaf"], dmesg_moved("del", "slot-del", -20 * MS))
    make_negative(fixtures, CASE, twin, "del-dmesg-after-next-trigger", "del/xl-dmesg (survivors, landing pre-check): the "
                  "lived borrower's xl dmesg was recorded 1 s after collect sent munmap, the next race's trigger",
                  ["del-no-paused-vcpu", "del-no-surviving-leaf"], dmesg_moved("munmap", "munmap", 1000 * MS))
    make_negative(fixtures, CASE, twin, "del-generic-crash-report", "del/xl-dmesg (survivors, review 5p): its only crash "
                  "record is Xen's generic report, `domain_crash called from arch/x86/hvm/svm/svm.c:1659` then `"
                  f"{basic[1].split('] ', 1)[1]}` and the register dump, with no lending line; vcpu-list (exit 0) lists the "
                  "four vCPUs running", ["del-no-paused-vcpu"],
                  lambda d: (d / "private/del/xl-dmesg.stdout").write_text("\n".join(report) + "\n"))


def _lender_gone(fixtures: Path, results: dict) -> None:
    """R6-R19 (qa round 6): the lender-death race as Xen traces it: the fault in flight when the lender died gets no
    LEND_FAULT_DONE, because Xen fails it by crashing the borrower (LENDER_GONE, reply 0x2). A positive, and one negative
    per binding of that crash line to the fault"""
    ld, dom = "lender-death", DOMS["lender-death"]
    x, req = results[ld]["x"], results[ld]["req"]
    fault = next(r for r in x.recs if r.tags.get("req") == req and r.event == xt.LEND_FAULT)
    done = next(r for r in x.recs if r.tags.get("req") == req and r.event == xt.LEND_FAULT_DONE)
    traced = [r for r in x.recs if r is not done]
    twin = "lender-death-no-completion"
    root = fixtures / "positive" / CASE / twin
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(fixtures / "positive" / CASE / "basic", root)
    (root / f"private/{ld}/xen-trace.bin").write_bytes(x.encode(traced))
    vcpu, gfn = fault.words[4], fault.words[1] | fault.words[2] << 32
    line = f"d{dom}v{vcpu} lent gpa {gfn << 12:#x} write:"

    def dmesg(new: str, old: str = line):
        def mutate(d: Path) -> None:
            path = d / f"private/{ld}/xl-dmesg.stdout"
            text = path.read_text()
            assert text.count(old) == 1, old
            path.write_text(text.replace(old, new))
        return mutate

    def trace(recs: list):
        return lambda d: (d / f"private/{ld}/xen-trace.bin").write_bytes(x.encode(recs))

    # an earlier fault of the same vCPU, GFN and access, failed by Xen (LEND_FAULT_DONE FAIL), so its crash line came first
    prev = max(r.ns for r in traced if r.cpu == fault.cpu and r.ns < fault.ns)
    spare = 1 + max(r.words[5] | r.words[6] << 32 for r in x.recs if r.event == xt.LEND_FAULT)
    earlier = [dataclasses.replace(fault, ns=prev + (fault.ns - prev) // 3, words=[*fault.words[:5], *xt.lohi(spare)],
                                   tags={"req": spare}),
               dataclasses.replace(done, cpu=fault.cpu, ns=prev + 2 * (fault.ns - prev) // 3,
                                   words=[*xt.lohi(spare), xt.FAIL], tags={"req": spare})]
    # the death's first revoke (lending.death_begin): the lease's last LEND_REVOKE_BEGIN at the window's first GFN
    begin = max((r for r in x.recs if r.event == xt.LEND_REVOKE_BEGIN and r.words[0] == fault.words[0]
                 and (r.words[3] | r.words[4] << 32) == FIRST_GFN), key=lambda r: r.ns)
    late = [dataclasses.replace(r, ns=begin.ns + 1_000) if r is fault else r for r in traced]
    # R6-R25 (qa round 6): another write fault of the same vCPU and GFN without a completion, between the vCPU's
    # previous record and the fault in flight; and a fault of that vCPU after the fault in flight and before the death's
    # first revoke, a read of the next page that the lender answered (RETRY)
    unanswered = dataclasses.replace(fault, ns=prev + (fault.ns - prev) // 2, words=[*fault.words[:5], *xt.lohi(spare)],
                                     tags={"req": spare})
    room = begin.ns - fault.ns
    assert room > 4_000, room
    again = [dataclasses.replace(fault, ns=fault.ns + room // 4,
                                 words=[fault.words[0], *xt.lohi(gfn + 1), xt.READ, vcpu, *xt.lohi(spare)], tags={"req": spare}),
             dataclasses.replace(done, cpu=fault.cpu, ns=fault.ns + room // 2, words=[*xt.lohi(spare), xt.RETRY],
                                 tags={"req": spare})]
    for defect, description, must_fail, mutate in (
        ("lender-gone-other-vcpu", f"{ld}/xl-dmesg: the borrower's crash line names vCPU {1 - vcpu}, not vCPU {vcpu}, "
         "whose fault in flight at the death has no completion", ["lender-death-faults-completed", "lender-death-vcpu-reads"],
         dmesg(f"d{dom}v{1 - vcpu} lent gpa {gfn << 12:#x} write:")),
        ("lender-gone-other-gfn", f"{ld}/xl-dmesg: the borrower's crash line names the next GFN, not the one of the fault in "
         "flight at the death, which has no completion", ["lender-death-faults-completed", "lender-death-vcpu-reads"],
         dmesg(f"d{dom}v{vcpu} lent gpa {(gfn + 1) << 12:#x} write:")),
        ("lender-gone-crash-before-fault", f"{ld}/xen-trace.bin: an earlier write fault of the same vCPU and GFN, which Xen "
         "failed (LEND_FAULT_DONE FAIL), printed the one crash line before the fault in flight at the death, which has no "
         "completion and no crash line of its own", ["lender-death-faults-completed"], trace(traced + earlier)),
        ("lender-gone-fault-after-death", f"{ld}/xen-trace.bin: the fault without a completion began after the death's "
         "first revoke, not before it", ["lender-death-faults-completed", "lender-death-under-load",
                                         "lender-death-vcpu-reads"], trace(late)),
        ("lender-gone-two-faults-one-line", f"{ld}/xen-trace.bin (R6-R25): an earlier write fault of the same vCPU and GFN, "
         "also without a completion, so the one crash line is left for two faults", ["lender-death-faults-completed"],
         trace(traced + [unanswered])),
        ("lender-gone-fault-after-unanswered", f"{ld}/xen-trace.bin (R6-R25): after the fault in flight at the death, which "
         "has no completion, the same vCPU faulted again (a read of the next page, answered RETRY), so the crash did not "
         "end that vCPU", ["lender-death-faults-completed"], trace(traced + again)),
        ("lender-gone-other-access", f"{ld}/xl-dmesg (R6-R25): the borrower's crash line names a read, not the write of the "
         "fault in flight at the death, which has no completion", ["lender-death-faults-completed",
                                                                   "lender-death-vcpu-reads"],
         dmesg(f"d{dom}v{vcpu} lent gpa {gfn << 12:#x} read:")),
        ("lender-gone-other-lease", f"{ld}/xen-trace.bin (R6-R37): the fault in flight at the death, which has no "
         f"completion, is lease {fault.words[0] + 1}'s, a window the trace never opened, not the lender-death window's lease "
         f"{fault.words[0]}", ["lender-death-faults-completed", "lender-death-under-load", "lender-death-vcpu-reads"],
         trace([dataclasses.replace(r, words=[r.words[0] + 1, *r.words[1:]]) if r is fault else r for r in traced])),
        ("lender-gone-window-line-only", f"{ld}/xl-dmesg (survivors): the crash line of the fault in flight at the death, "
         "which has no completion, is Xen's `window not open` for its vCPU, GFN and access, not `lender replied 0x2`",
         ["lender-death-faults-completed"],
         dmesg(f"d{dom}v{vcpu} lent gfn {gfn:#x} write: window not open", f"{line} lender replied 0x2")),
    ):
        make_negative(fixtures, CASE, twin, defect, description, must_fail, mutate)
    make_negative(fixtures, CASE, "basic", "lender-gone-steals-later-fail",
                  f"{ld}/xen-trace.bin (R6-R25): an earlier write fault of the same vCPU and GFN without a completion, before "
                  "the fault in flight at the death, whose LEND_FAULT_DONE FAIL printed the one crash line",
                  ["lender-death-faults-completed"], trace(x.recs + [unanswered]))
    make_negative(fixtures, CASE, twin, "lender-gone-borrower-running",
                  f"{ld}/vcpu-list (R6-R35): Xen logged the crash of the fault in flight at the death, which has no "
                  "completion, but vcpu-list (exit 0) lists both of the borrower's vCPUs running",
                  ["lender-death-faults-completed", "lender-death-no-paused-vcpu", "lender-death-vcpu-reads"],
                  lambda d: _running(d / "private"),
                  files=[f"private/{ld}/vcpu-list.{part}" for part in ("cmd.json", "stdout", "stderr")])
    fetch = trace([dataclasses.replace(r, words=[*r.words[:3], 2, *r.words[4:]]) if r is fault else r for r in traced])
    make_negative(fixtures, CASE, twin, "lender-gone-fetch-read-line",
                  f"{ld} (R6-R37): the fault in flight at the death, which has no completion, is an instruction fetch "
                  "(access 2) in xen-trace.bin, and the borrower's crash line in xl-dmesg names a read",
                  ["lender-death-faults-completed", "lender-death-vcpu-reads"],
                  lambda d: (fetch(d), dmesg(f"d{dom}v{vcpu} lent gpa {gfn << 12:#x} read:")(d)),
                  files=[f"private/{ld}/xen-trace.bin", f"private/{ld}/xl-dmesg.stdout"])


def _window_crash(fixtures: Path, results: dict, race: str, kind: str, reason: str) -> None:
    """R6-R47, R6-R56 (qa round 6): a race's borrower that Xen ended for an access in a window it did not serve, with
    Xen's reason: an access retried after its window went, as in the smoke s10-m1's close race (R6-R47), or one to a
    window that is not open, as in the smoke s10-m2's second lender-death cycle (R6-R56). A positive, and one negative
    per binding of that line to the race. In the lender-death positive the teardown answers the fault in flight at the
    death RETRY: a FAIL reply would have crashed the borrower with `lender replied 0x2`, while the vCPU's write, made
    again, finds the window torn down and not open"""
    dom = DOMS[race]
    twin = f"{race}-{kind}-crash"
    root = fixtures / "positive" / CASE / twin
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(fixtures / "positive" / CASE / "basic", root)
    path = root / f"private/{race}/xl-dmesg.stdout"
    text = path.read_text()
    m = re.search(rf"\bd{dom}v(\d) lent gpa (0x[0-9a-f]+) write: lender replied 0x2, crashing domain", text)
    vcpu, gfn = int(m[1]), int(m[2], 16) >> 12
    crashed = f"d{dom}v{vcpu} lent gfn {gfn:#x} write: {reason}, crashing domain"
    path.write_text(text.replace(m[0], crashed))
    x = results[race]["x"]
    recs = x.recs
    if race == "lender-death":
        recs = [dataclasses.replace(r, words=[*r.words[:2], xt.RETRY])
                if r.tags.get("req") == results[race]["req"] and r.event == xt.LEND_FAULT_DONE else r for r in recs]
        (root / f"private/{race}/xen-trace.bin").write_bytes(x.encode(recs))
    label = {"retried": "retried-access", "not-open": "window-not-open"}[kind]
    unbound = [f"{race}-no-paused-vcpu"] + ([f"{race}-vcpu-reads"] if race == "lender-death" else [])
    # R6-R52 (qa round 6): the time binding by Xen's window lock. LEND_CLOSE follows every revoke chunk of its window,
    # so a close race's line is placed after the trigger by the trigger's revoke: without it in either trace, nothing
    # shows the window alive at the trigger. The lender-death race's trigger revoke is its teardown's own, so its line
    # is placed by collect's clock: xl-dmesg read before the lender's destroy
    lt, trigger = results[race]["lt"], results[race]["trigger"]
    if race == "close":
        kills = [e for e in lt.entries if e.text.startswith("privcmd_lend_revoke:") and e.tags.get("cb") is None]
        if len(kills) != 1:
            raise SystemExit(f"S10 close: {len(kills)} privcmd_lend_revoke outside callbacks, not the trigger's one")
        kill = kills[0]

        def before_trigger(d: Path) -> None:
            """the trigger's slot kill: its privcmd_lend_revoke and its Xen chunk are gone from both traces"""
            kept = [r for r in recs if r.tags.get("epoch") != kill.tags["epoch"]]
            (d / f"private/{race}/xen-trace.bin").write_bytes(x.encode(kept))
            (d / f"private/{race}/linux-trace.txt").write_text(lt.render([e for e in lt.entries if e is not kill]))
        third = (f"{race}-{kind}-no-trigger-revoke", f"{race}: the trigger's revoke (epoch {kill.tags['epoch']}) is in "
                 f"neither trace, so nothing shows the window alive at the trigger and the {label} crash line may "
                 "predate it", [*unbound, f"{race}-under-load", f"{race}-no-surviving-leaf", "privcmd-counters"],
                 before_trigger, [f"private/{race}/xen-trace.bin", f"private/{race}/linux-trace.txt"])
    else:
        def before_trigger(d: Path) -> None:
            """collect read xl dmesg 2 ms before it destroyed the lender"""
            path = d / f"private/{race}/xl-dmesg.cmd.json"
            cmd = json.loads(path.read_text())
            real, t0 = cmd["t0_real_ns"] - cmd["t0_mono_ns"], trigger - 2 * MS
            path.write_text(json.dumps({**cmd, "t0_mono_ns": t0, "t0_real_ns": t0 + real, "t1_mono_ns": t0 + MS,
                                        "t1_real_ns": t0 + MS + real}, indent=1, sort_keys=True) + "\n")
        third = (f"{race}-{kind}-dmesg-before-trigger", f"{race}/xl-dmesg: collect read the {label} crash line 2 ms "
                 "before it destroyed the lender", [f"{race}-no-paused-vcpu"], before_trigger, None)

    def line(new: str):
        return lambda d: (d / f"private/{race}/xl-dmesg.stdout").write_text(text.replace(m[0], new))

    def listed(d: Path) -> None:
        """vcpu-list exits 0 with its header and no row: it does not find the borrower gone"""
        rec = d / f"private/{race}/vcpu-list.cmd.json"
        rec.write_text(json.dumps({**json.loads(rec.read_text()), "rc": 0}, indent=1, sort_keys=True) + "\n")
        (d / f"private/{race}/vcpu-list.stdout").write_text(
            "Name                                ID  VCPU   CPU State   Time(s) Affinity (Hard / Soft)\n")
        (d / f"private/{race}/vcpu-list.stderr").write_text("")

    for defect, description, must_fail, mutate, files in (
        (f"{race}-{kind}-other-domain", f"{race}/xl-dmesg: the {label} crash line names d{DOMS['exec']}, the exec "
         f"race's borrower, not d{dom}", unbound, line(crashed.replace(f"d{dom}v", f"d{DOMS['exec']}v", 1)), None),
        (f"{race}-{kind}-outside-window", f"{race}/xl-dmesg: the {label} crash line names GFN "
         f"{FIRST_GFN + WINDOW_NR:#x}, the first one past the race's window", unbound,
         line(crashed.replace(f"gfn {gfn:#x}", f"gfn {FIRST_GFN + WINDOW_NR:#x}")), None),
        third,
        (f"{race}-{kind}-borrower-listed", f"{race}/vcpu-list: exit 0 with its header and no row, so it does not find the "
         "borrower gone", unbound, listed,
         [f"private/{race}/vcpu-list.{part}" for part in ("cmd.json", "stdout", "stderr")]),
    ):
        make_negative(fixtures, CASE, twin, defect, description, must_fail, mutate, files=files)

def _bystander_crash(fixtures: Path, results: dict) -> None:
    """R6-R67 (qa round 6): the close race as in the live S10 run before the fixes. Xen crashed the borrower
    fail-closed on the reply 2 of its fault in flight while its other vCPU had a fault in flight too, which that crash
    left unanswered: Xen traced its LEND_FAULT, and no vCPU picked the reply up. A positive, one whose crash line is a
    window-not-open line bound to the race (R6-R56), and one negative per binding of that fault to the crash"""
    race, dom = "close", DOMS["close"]
    x, req, trigger = results[race]["x"], results[race]["req"], results[race]["trigger"]
    lt = results[race]["lt"]
    reply = next(e for e in lt.entries if "privcmd_lend_reply:" in e.text)
    unreplied = lt.render([e for e in lt.entries if e is not reply])     # R6-R82: privcmd's first reply dropped

    def request(r: xt.Rec) -> int:
        return r.words[5] | r.words[6] << 32

    faults = [r for r in x.recs if r.event == xt.LEND_FAULT]
    failed = next(r for r in faults if request(r) == req)
    lease, gfn, vcpu = failed.words[0], failed.words[1] | failed.words[2] << 32, failed.words[4]
    # R6-R82 (qa round 6): the unanswered fault is another of the race's four vCPUs' (R6-R66), traced on a pCPU of its
    # own; `1 - vcpu` named no vCPU once the fault answered FAIL was on vCPU 2
    other, late, ocpu = (vcpu + 1) % 4, max(request(r) for r in faults) + 1, failed.cpu - 1
    bystander = xt.Rec(ocpu, failed.ns + 4_137, xt.LEND_FAULT,
                       [lease, *xt.lohi(gfn + 1), xt.READ, other, *xt.lohi(late)])
    xen_path, dmesg_path = f"private/{race}/xen-trace.bin", f"private/{race}/xl-dmesg.stdout"
    text = (fixtures / "positive" / CASE / "basic" / dmesg_path).read_text()
    m = re.search(rf"\bd{dom}v{vcpu} lent gpa (0x[0-9a-f]+) write: lender replied 0x2, crashing domain", text)
    not_open = f"d{dom}v{vcpu} lent gfn {gfn:#x} write: window not open, crashing domain"
    twin = "close-bystander-crash"
    for name, line in ((twin, m[0]), ("close-bystander-window-crash", not_open)):
        root = fixtures / "positive" / CASE / name
        if root.exists():
            shutil.rmtree(root)
        shutil.copytree(fixtures / "positive" / CASE / "basic", root)
        (root / xen_path).write_bytes(x.encode([*x.recs, bystander]))
        (root / dmesg_path).write_text(text.replace(m[0], line))

    def xen_with(recs: list):
        return lambda d: (d / xen_path).write_bytes(x.encode(recs))

    def dmesg_with(line: str):
        return lambda d: (d / dmesg_path).write_text(text.replace(m[0], line))

    def read_before_trigger(d: Path) -> None:
        """collect read xl dmesg 2 ms before the race's trigger"""
        path = d / f"private/{race}/xl-dmesg.cmd.json"
        cmd = json.loads(path.read_text())
        real = cmd["t0_real_ns"] - cmd["t0_mono_ns"]
        t0, t1 = trigger - 2 * MS, trigger - 1 * MS
        path.write_text(json.dumps({**cmd, "t0_mono_ns": t0, "t0_real_ns": t0 + real, "t1_mono_ns": t1,
                                    "t1_real_ns": t1 + real}, indent=1, sort_keys=True) + "\n")

    again = [xt.Rec(ocpu, failed.ns + 9_211, xt.LEND_FAULT,
                    [lease, *xt.lohi(gfn + 2), xt.READ, other, *xt.lohi(late + 1)]),
             xt.Rec(ocpu, failed.ns + 21_377, xt.LEND_FAULT_DONE, [*xt.lohi(late + 1), xt.RETRY])]
    again_own = [xt.Rec(failed.cpu, failed.ns + 9_211, xt.LEND_FAULT,
                        [lease, *xt.lohi(gfn + 3), xt.READ, vcpu, *xt.lohi(late + 1)]),
                 xt.Rec(failed.cpu, failed.ns + 21_377, xt.LEND_FAULT_DONE, [*xt.lohi(late + 1), xt.RETRY])]
    third = (vcpu + 2) % 4
    twice = [rec for k in (0, 1) for rec in (
        xt.Rec(ocpu, failed.ns + 5_000 + 9_000 * k, xt.LEND_FAULT,
               [lease, *xt.lohi(gfn + 3 + k), xt.READ, third, *xt.lohi(late + 1 + k)]),
        xt.Rec(ocpu, failed.ns + 8_000 + 9_000 * k, xt.LEND_FAULT_DONE, [*xt.lohi(late + 1 + k), xt.RETRY]))]
    retried = [dataclasses.replace(r, words=[*r.words[:2], xt.RETRY])
               if r.event == xt.LEND_FAULT_DONE and r.tags.get("req") == req else r for r in x.recs]
    moved = m[0].replace(f"gpa {m[1]}", f"gpa {int(m[1], 16) + 5 * PAGE:#x}")
    for defect, description, must_fail, mutate, files in (
        ("close-bystander-borrower-alive", f"{race}/vcpu-list: exit 0, listing both of d{dom}'s vCPUs running, so the "
         "borrower is not gone", [f"{race}-faults-completed"], lambda d: _running(d / "private", race),
         [f"private/{race}/vcpu-list.{part}" for part in ("cmd.json", "stdout", "stderr")]),
        ("close-bystander-not-last", f"{race}/xen-trace.bin: vCPU {other} faulted again after its unanswered fault, "
         "answered RETRY, so the crash did not end that vCPU's run there", [f"{race}-faults-completed"],
         xen_with([*x.recs, bystander, *again]), None),
        ("close-bystander-dmesg-before-trigger", f"{race}/xl-dmesg: collect read the crash line 2 ms before the race's "
         "trigger", [f"{race}-faults-completed", f"{race}-no-paused-vcpu"], read_before_trigger, None),
        ("close-bystander-line-other-gfn", f"{race}/xl-dmesg: the borrower's crash line names GFN {gfn + 5:#x}, which "
         "no fault with reply 2 had", [f"{race}-faults-completed"], dmesg_with(moved), None),
        ("close-bystander-line-fault-retried", f"{race}/xen-trace.bin: the fault the crash line names was answered "
         "RETRY, not FAIL, so no fault with reply 2 explains the crash", [f"{race}-faults-completed"],
         xen_with([*retried, bystander]), None),
        # R6-R82 (qa round 6)
        ("close-bystander-fail-not-last", f"{race}/xen-trace.bin: vCPU {vcpu}, whose fault answered FAIL the "
         "crash line names, faulted again after it, answered RETRY, so that fault was not the last of its vCPU",
         [f"{race}-faults-completed", f"{race}-no-paused-vcpu"], xen_with([*x.recs, bystander, *again_own]), None),
        ("close-bystander-retried-twice-after", f"{race}/xen-trace.bin: vCPU {third} had two faults numbered after the "
         "unanswered one, both answered RETRY: the borrower ran on while that fault went unanswered",
         [f"{race}-faults-completed"], xen_with([*x.recs, bystander, *twice]), None),
        ("close-bystander-privcmd-unanswered", f"{race}/linux-trace.txt: privcmd traced a fault of the window "
         "(privcmd_lend_fault) and never its reply (privcmd_lend_reply)", [f"{race}-faults-completed"],
         lambda d: (d / f"private/{race}/linux-trace.txt").write_text(unreplied), None),
    ):
        make_negative(fixtures, CASE, twin, defect, description, must_fail, mutate, files=files)
    window_twin = "close-bystander-window-crash"
    same_vcpu = f"d{dom}v{other} lent gfn {gfn:#x} write: window not open, crashing domain"
    other_lease = dataclasses.replace(bystander, words=[lease + 1, *bystander.words[1:]])
    for defect, description, mutate in (
        ("close-bystander-window-line-same-vcpu", f"{race}/xl-dmesg: the window-not-open line names vCPU {other}, "
         "the unanswered fault's own", dmesg_with(same_vcpu)),
        ("close-bystander-other-lease", f"{race}/xen-trace.bin: the unanswered fault is of lease {lease + 1}, not the "
         f"race's lease {lease}", xen_with([*x.recs, other_lease])),
    ):
        make_negative(fixtures, CASE, window_twin, defect, description, [f"{race}-faults-completed"], mutate)


def _crash_binding(fixtures: Path, results: dict) -> None:
    """R6-R81 (qa round 6): in every race a lending crash line for the borrower means the borrower is gone, and a gone
    borrower's `lender replied 0x2` line counts only when bound to a fault of the race: in a plain race its vCPU's last
    fault, answered FAIL; in lender-death a fault in flight or answered FAIL"""
    basic = fixtures / "positive" / CASE / "basic" / "private"

    def moved(race: str):
        """<race>/xl-dmesg with the borrower's `lender replied 0x2` line moved five pages past its fault's GPA"""
        text = (basic / f"{race}/xl-dmesg.stdout").read_text()
        m = re.search(rf"\bd{DOMS[race]}v\d+ lent gpa (0x[0-9a-f]+) (?:read|write): lender replied 0x2, crashing "
                      r"domain", text)
        new = text.replace(m[0], m[0].replace(f"gpa {m[1]}", f"gpa {int(m[1], 16) + 5 * PAGE:#x}"))
        return lambda d: (d / f"private/{race}/xl-dmesg.stdout").write_text(new)

    def lender_closed_running(d: Path) -> None:
        """Review 5q F1: a listed borrower's window closed by its lender (_lender_close), and both vCPUs listed"""
        _lender_close(d / "private", results)
        _running(d / "private", "del")

    for defect, description, must_fail, mutate, files in (
        ("del-crash-line-borrower-running", f"del/vcpu-list: exit 0, listing both of d{DOMS['del']}'s vCPUs running, "
         "while xl-dmesg has its lending crash line", ["del-no-paused-vcpu"], lender_closed_running,
         [f"private/del/vcpu-list.{part}" for part in ("cmd.json", "stdout", "stderr")]
         + ["private/del/xen-trace.bin"]),
        ("del-crash-line-other-gfn", "del/xl-dmesg: the borrower's `lender replied 0x2` line names a GPA five pages "
         "past its fault's: no fault there was its vCPU's last, answered FAIL", ["del-no-paused-vcpu"], moved("del"),
         None),
        ("lender-death-crash-line-other-gfn", "lender-death/xl-dmesg: the borrower's `lender replied 0x2` line names a "
         "GPA five pages past its fault's: no fault there was in flight or answered FAIL",
         ["lender-death-no-paused-vcpu", "lender-death-vcpu-reads"], moved("lender-death"), None),
    ):
        make_negative(fixtures, CASE, "basic", defect, description, must_fail, mutate, files=files)


def _attribution(fixtures: Path) -> None:
    """R6-R86 (qa round 6): lender-death's crash lines bound to accesses: vcpu-list and xl-dmesg read after the death,
    xl dmesg read after the crash it shows, a window-not-open line of the run's pages, one line per vCPU"""
    ld = "lender-death"
    positive = fixtures / "positive" / CASE
    basic = positive / "basic" / "private" / ld
    text = (basic / "xl-dmesg.stdout").read_text()
    line = next(l for l in text.splitlines(keepends=True) if re.search(rf"\bd{DOMS[ld]}v\d+ lent gpa ", l))
    destroy = json.loads((basic / "destroy.cmd.json").read_text())
    not_open = (positive / "lender-death-not-open-crash" / "private" / ld / "xl-dmesg.stdout").read_text()
    m = re.search(rf"\bd{DOMS[ld]}v\d+ lent gfn (0x[0-9a-f]+) \w+: window not open", not_open)
    outside = not_open.replace(m[0], m[0].replace(m[1], f"{FIRST_GFN + 4096:#x}"))

    def dmesg(new: str):
        return lambda d: (d / f"private/{ld}/xl-dmesg.stdout").write_text(new)

    def dmesg_at(t0: int):
        def mutate(d: Path) -> None:
            path = d / f"private/{ld}/xl-dmesg.cmd.json"
            rec = json.loads(path.read_text())
            real = rec["t0_real_ns"] - rec["t0_mono_ns"]
            path.write_text(json.dumps({**rec, "t0_mono_ns": t0, "t0_real_ns": t0 + real, "t1_mono_ns": t0 + MS,
                                        "t1_real_ns": t0 + MS + real}, indent=1, sort_keys=True) + "\n")
        return mutate

    for twin, defect, description, must_fail, mutate in (
        ("basic", "lender-death-crash-line-twice", f"{ld}/xl-dmesg: the borrower's `lender replied 0x2` line is there "
         "twice, two crash lines for one vCPU", [f"{ld}-vcpu-reads"], dmesg(text.replace(line, line + line))),
        ("lender-death-no-completion", "lender-death-dmesg-before-death", f"{ld}/xl-dmesg: collect read the crash line "
         "2 ms before it destroyed the lender, whose fault in flight its crash line must explain", [f"{ld}-faults-completed", f"{ld}-no-paused-vcpu", f"{ld}-vcpu-reads"],
         dmesg_at(destroy["t0_mono_ns"] - 2 * MS)),
        ("basic", "lender-death-dmesg-before-run-end", f"{ld}/xl-dmesg: read 100 ms into the lender's destruction, "
         "before it and the run ended, so before the crash it is said to show", [f"{ld}-vcpu-reads"],
         dmesg_at(destroy["t0_mono_ns"] + 100 * MS)),
        ("lender-death-not-open-crash", "lender-death-not-open-outside-run", f"{ld}/xl-dmesg: the window-not-open "
         f"line names GFN {FIRST_GFN + 4096:#x}, in the window but past the run's {PAGES} pages",
         [f"{ld}-vcpu-reads"], dmesg(outside)),
    ):
        make_negative(fixtures, CASE, twin, defect, description, must_fail, mutate)


def _attribution_guards(fixtures: Path, results: dict) -> None:
    """R6-R88 (qa round 6): one negative per guard on lender-death's window-not-open lines (R6-R86), each failing that
    guard alone: a read that died of a not-open line while the window never went, and a not-open line before the reads
    of a vCPU that never touched the window, or of a fetch"""
    ld, dom = "lender-death", DOMS["lender-death"]
    x = results[ld]["x"]
    text = (fixtures / "positive" / CASE / "basic" / "private" / ld / "xl-dmesg.stdout").read_text()
    m = re.search(rf"\bd{dom}v\d+ lent gpa 0x[0-9a-f]+ (?:read|write): lender replied 0x2, crashing domain", text)
    twin = "lender-death-not-open-crash"
    not_open = (fixtures / "positive" / CASE / twin / "private" / ld / "xl-dmesg.stdout").read_text()
    n = re.search(rf"\bd{dom}v(\d+) lent gfn (0x[0-9a-f]+) (read|write): window not open, crashing domain", not_open)

    def read_died_window_stayed(reason: str):
        """access-other ran on vCPU 1 and died, exit 1 without output, of a crash line for `reason` on one of the run's
        pages, and the Xen trace has no LEND_CLOSE: the window never went"""
        def mutate(d: Path) -> None:
            private = d / "private" / ld
            (private / "xl-dmesg.stdout").write_text(
                text.replace(m[0], f"d{dom}v1 lent gfn {FIRST_GFN + 3:#x} read: {reason}, crashing domain"))
            (private / "access-other.stderr").write_text("")
            (private / "xen-trace.bin").write_bytes(x.encode([r for r in x.recs if r.event != xt.LEND_CLOSE]))
        return mutate

    def line(new: str):
        return lambda d: (d / f"private/{ld}/xl-dmesg.stdout").write_text(not_open.replace(n[0], new))

    for defect, label, reason in (
        ("lender-death-read-not-open-window-stayed", "window-not-open", "window not open"),
        ("lender-death-read-retried-window-stayed", "retried", "retried after its window went"),   # R6-R91
    ):
        make_negative(fixtures, CASE, "basic", defect, f"{ld}: access-other ran on vCPU 1 and died, exit 1 without "
                      f"output, of a {label} line of one of the run's pages, while the Xen trace has no LEND_CLOSE: "
                      "the window never went", [f"{ld}-vcpu-reads"], read_died_window_stayed(reason),
                      files=[f"private/{ld}/{name}" for name in ("xl-dmesg.stdout", "access-other.stderr",
                                                                 "xen-trace.bin")])
    for defect, description, new in (
        ("lender-death-not-open-untouched-vcpu", f"{ld}/xl-dmesg: the window-not-open line names vCPU 2, on which "
         "no thread of the run touched the window", n[0].replace(f"d{dom}v{n[1]} ", f"d{dom}v2 ")),
        ("lender-death-not-open-fetch", f"{ld}/xl-dmesg: the window-not-open line is of a fetch, not a read or a write",
         n[0].replace(f" {n[3]}: window not open", " fetch: window not open")),
        ("lender-death-retried-fetch", f"{ld}/xl-dmesg: the crash line is a retried one of a fetch, not a read or a "
         "write (R6-R91)", n[0].replace(f" {n[3]}: window not open", " fetch: retried after its window went")),
    ):
        make_negative(fixtures, CASE, twin, defect, description, [f"{ld}-vcpu-reads"], line(new))


def _skewed_close(fixtures: Path, results: dict) -> None:
    """R6-R52 (qa round 6): the close race on a bed whose CPUs' TSCs disagree, as in the smoke s10-m1. A positive: the
    window's last LEND_MAP before the trigger, traced on CPU 0 whose TSC runs ahead, sorts after the trigger's revoke
    and the window's teardown, though its epoch_lo places it before them. A negative, a real surviving leaf: a writable
    LEND_MAP of the window's first GFN after the trigger's revoke (epoch_lo 1), which the window's teardown, whose
    first chunk covers that GFN, never put"""
    race, x = "close", results["close"]["x"]
    maps = [r for r in x.recs if r.event == xt.LEND_MAP]
    last, close = max(maps, key=lambda r: r.ns), next(r for r in x.recs if r.event == xt.LEND_CLOSE)
    late = dataclasses.replace(last, cpu=0, ns=close.ns - 1_000)
    root = fixtures / "positive" / CASE / "close-map-sorts-late"
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(fixtures / "positive" / CASE / "basic", root)
    (root / f"private/{race}/xen-trace.bin").write_bytes(x.encode([late if r is last else r for r in x.recs]))
    end1 = next(r for r in x.recs if r.tags.get("epoch") == 1 and r.tags.get("step") == "end")
    begin2 = next(r for r in x.recs if r.tags.get("epoch") == 2 and r.tags.get("step") == "begin")
    frame = (last.words[3] | last.words[4] << 32) + 0x100
    kept = xt.Rec(last.cpu, (end1.ns + begin2.ns) // 2, xt.LEND_MAP,
                  [last.words[0], *xt.lohi(FIRST_GFN), *xt.lohi(frame), 1 << 8, 1], tags={"lease": last.words[0]})
    make_negative(fixtures, CASE, "basic", "close-surviving-leaf",
                  f"close/xen-trace.bin: a writable LEND_MAP of GFN {FIRST_GFN:#x} with epoch_lo 1, after the "
                  "trigger's revoke, which the window's teardown chunk 2 covers and never puts: a leaf left mapped",
                  [f"{race}-no-surviving-leaf", f"{race}-under-load", "privcmd-counters"],
                  lambda d: (d / f"private/{race}/xen-trace.bin").write_bytes(x.encode([*x.recs, kept])))
