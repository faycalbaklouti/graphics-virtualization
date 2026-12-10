"""S10 `--race del,munmap,exec,close,borrower-death,lender-death --reuse-xid` fixtures.

RAW-FORMAT.md section 4, S10. Each race has its own throwaway borrower (doms 21-25 and 27, 2 vCPUs) running
`lend-guest run 0 64 2 ...`; Xen leases 31-36, privcmd windows 18-22 in dom0 and window 1 in the driver domain
lend-driver (dom 26). collect triggers each teardown once the run's first OBS line arrived, so the borrower is still
faulting pages in: frames are lent, and one fault is in flight when Xen's first revoke after the last LEND_MAP begins.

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
from casedir import CaseDir, changed_files_except_negative_json, make_negative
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
NA_CONTEXT = {"reuse_borrower": REUSE_VM, "reuse_xid": "not-applicable: qubes-patch-1011"}
NA_PART = ["stale-handle-rejected", "reuse-domid-held", "reuse-same-xid", "new-incarnation-intact"]
#: A34: the s10-lender harness's nested record of the XID reuse part on the upstream staging series, as the
#: orchestrator checked it (out/SHA256SUMS), kept in m_data/ with that file
IMPORT_RECORD, STEPS_JSONL = "r19-staging", "dom0-out/steps.jsonl"
IMPORT_DATA = Path(__file__).resolve().parent / "m_data" / IMPORT_RECORD
IMPORT_SHA256SUMS = "5ef781e4ed43556f45110f3e2ec7f08a55312b401bc35de32061864ff5b88ea8"
IMPORT_SOURCE = ("the s10-lender lane's nested Xen harness (lab/tests/s10lab.py, scenario reuse) on the upstream staging "
                 "series, outside lend-qa")


def _units(cd: CaseDir, sub: str, dom: int, t: int, active: tuple[str, ...] = ()) -> None:
    """A26: collect's stopped_units(): the stopped instance's units (all inactive, no control group) and every thread
    with its unit."""
    names = [f"qubes-virtgpu-host@{dom}.service", f"qubes-virtgpu-xenstore@{dom}.service"]
    shown = "\n".join(f"Id={u}\nActiveState={'active' if u in active else 'inactive'}\nControlGroup="
                      + (f"/system.slice/{u}" if u in active else "") + "\n" for u in names)
    cd.cmd(f"{sub}/units", ["systemctl", "show", "-p", "Id", "-p", "ActiveState", "-p", "ControlGroup", *names], "dom0", 0,
           shown, "", t, t + 30 * MS)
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


def _race(cd: CaseDir, race: str, t: int, seed: int) -> dict:
    rng = random.Random(seed)
    n = RACES.index(race)
    dom, vm = DOMS[race], VMS[race]
    lender_death = race == "lender-death"
    threads = 1 if lender_death else 2                 # A35 F4: lender-death's run leaves CPU 1 out of the window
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
    # the run's two threads fault their halves of the slot in; collect reacts to the first OBS line
    g = sim.Session()
    g0 = t + 2 * MS
    start = g0 + 160 * MS
    g.recv(start, *[f"THREAD id={i} cpu={i} pinned=1" for i in range(threads)])
    tf_, k, seq, trigger = start + 300 * US, 0, [0, 0], None
    while True:
        thread, page = k % threads, (k % threads) * (PAGES // threads) + k // threads
        tf_, _ = lend.fault(tf_, gfn=FIRST_GFN + page, vcpu=thread, bpcpu=6 + thread, write=True, frame=frames.new())
        g.recv(tf_ + 2 * US, f"OBS thread={thread} cpu={thread} page={page} gen=1 seq={seq[thread]}")
        seq[thread] += rng.randint(1, 3)
        trigger = trigger or tf_ + 1_800 * US          # expect() returned; collect sends the teardown now
        k += 1
        tf_ += rng.randint(90, 210) * US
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
        _, req = lend.fault(t_cmd - 12 * US, gfn=gfn, vcpu=thread, bpcpu=6 + thread, write=True, answered=False)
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
        x.fault_done(6 + thread, CLK.xen(reply + 9 * US), req, xt.FAIL)
        res["req"], t_crash = req, reply + 12 * US
        if race == "exec":                             # do_close_on_exec(): the window closes before the crash teardown
            tt = lend.destroy(reply + 30 * US, task, cpu, pcpu)
            for e in lt.entries:
                if e.pid == task[1]:
                    e.comm = "true"                    # tracefs prints the pid's last comm
            t_exit = tt + 2 * MS
        else:
            p.recv(te + 35 * US, RACE_CMD[race][1])
            lend.teardown(t_crash + 40 * MS, 4, xt.CLOSE_BORROWER, dying=True)   # libxl destroys the crashed borrower
            t_exit = release_dead(lend, t_crash + 90 * MS, task, cpu, pcpu)
    elif race == "close":                              # interrupts off: the fault Xen sends now is never claimed
        _, req = lend.fault(t_cmd + 20 * US, gfn=gfn, vcpu=thread, bpcpu=6 + thread, write=True, claimed=False)
        tt = lend.destroy(t_cmd, task, cpu, pcpu)
        close_ns = max(r.ns for r in x.recs if r.event == xt.LEND_CLOSE)
        x.fault_done(6 + thread, close_ns + 7_000, req, xt.FAIL)              # CLOSE fails the request (A8)
        p.recv(tt + 20 * US, RACE_CMD[race][1])
        _lender_fds(cd, race, task[1], "d", tt + 400 * US)
        res["req"], t_crash, t_exit = req, CLK.mono_of_xen(close_ns) + 10 * US, tt + 2 * MS
    elif race == "borrower-death":                     # privcmd resolves; the dying borrower never resumes the vCPU
        _, req = lend.fault(t_cmd - 12 * US, gfn=gfn, vcpu=thread, bpcpu=6 + thread, write=True, answered=False)
        lend.teardown(t_cmd, 4, xt.CLOSE_BORROWER, dying=True)
        lend.linux(t_cmd + 8 * US, lend.worker, lend.worker_cpu,
                   tf.resolve(lend.window, slot.gen, gfn, True, False, frames.new(), -3), gfn=gfn, req=lend.lreq)
        lend.linux(t_cmd + 10 * US, lend.worker, lend.worker_cpu, tf.reply(lend.window, thread, lend.lreq, xt.FAIL),
                   req=lend.lreq)
        t_exit = release_dead(lend, trigger + 300 * MS, task, cpu, pcpu)
    else:                                              # lender-death: claimed by the driver domain, never answered
        _, req = lend.fault(t_cmd - 12 * US, gfn=gfn, vcpu=thread, bpcpu=6 + thread, write=True, answered=False)
        t_close = lend.teardown(t_cmd + 190 * US, 4, xt.CLOSE_LENDER, dying=False)
        x.fault_done(6 + thread, CLK.xen(t_close + 7 * US), req, xt.FAIL)      # the quiesce fails the request
        res["req"], t_exit = req, trigger + 230 * MS
        res["died"] = crash(t_close + 9 * US, dom, thread, gfn)                # which crashes the borrower
    stdout_end = (t_crash or t_cmd) + 40 * MS
    g.write(cd, f"{race}/guest", ["lend-guest", *RUN[:3], str(threads), *RUN[4:]], f"vm:{vm}", 255, g0, stdout_end)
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
    cd.cmd(f"lender-death/access-{which}", ["qvm-run", "-p", "--no-gui", "--no-autostart", "-u", "root", vm,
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


def _xl_info(free_mib: int) -> str:
    """`xl info`'s memory lines, as tools/xl/xl_info.c prints them"""
    return "".join(f"{key:<23}: {value}\n" for key, value in (
        ("host", "dom0"), ("release", "7.3.7-1.qubes.virtgpulab3.fc41.x86_64"), ("total_memory", "63094"),
        ("free_memory", str(free_mib)), ("sharing_freed_memory", "0"), ("sharing_used_memory", "0"),
        ("outstanding_claims", "0"), ("xen_major", "4"), ("xen_minor", "19"), ("xen_extra", ".6")))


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


def _later(path: Path, ns: int) -> None:
    """A command record that started `ns` later, on both of its clocks."""
    rec = json.loads(path.read_text())
    rec["t0_mono_ns"] += ns
    rec["t0_real_ns"] += ns
    path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")


def _late_obs(path: Path) -> None:
    """Move every OBS line of a guest session 50 ms later: past the trigger of the teardown."""
    lines = []
    for line in path.read_text().splitlines():
        ns, stream, text = line.split("\t", 2)
        lines.append(f"{int(ns) + 50 * MS if text.startswith('OBS ') else ns}\t{stream}\t{text}")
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
    _negatives(fixtures, results, reuse, final, alive)
    _lender_negatives(fixtures, results)                                       # A34, A35
    _positive(fixtures / "positive" / CASE / "reuse-not-applicable", not_applicable=True)     # A33
    _na_negatives(fixtures)
    _imported(fixtures)                                                                       # A34
    _import_negatives(fixtures)


def _positive(root: Path, not_applicable: bool = False) -> tuple[dict, dict, list, list]:
    """One S10 run: the six races, then the XID reuse part, which a target declared not applicable skips (A33)"""
    if root.exists():
        shutil.rmtree(root)
    cd = CaseDir(root, CASE, FLAGS, ARGV)
    cd.expect({**m_kunit.pins(), "lender_kernel": LAB_KERNEL})
    if not_applicable:
        cd.file("context.json", json.dumps(NA_CONTEXT, indent=1) + "\n")
        (root / "POSITIVE.json").write_text(json.dumps({"not_applicable": NA_PART}, indent=1) + "\n")   # L6
    t = 3_902_000_000_000
    _lender_preflight(cd, t - 40_000 * MS)
    for i, vm in enumerate([*VMS.values()] + ([] if not_applicable else [REUSE_VM])):
        sim.borrower_facts(cd, vm, t - 30_000 * MS + i * 1_000 * MS)
    cd.cmd("baseline/refcnt-before", ["cat", "/sys/module/xen_privcmd/refcnt"], "dom0", 0, "3\n", "", t - MS,
           t - MS + 400 * US)
    results = {}
    for n, race in enumerate(RACES):
        results[race] = _race(cd, race, t, 0x1000 + n)
        t += 9_000 * MS
    _units(cd, "borrower-death", DOMS["borrower-death"], t)
    reuse = {"t": t} if not_applicable else _reuse(cd, t + 500 * MS)
    t = m_kunit.cite(cd, ["xen_privcmd_lend"], reuse["t"] + 100 * MS) + 500 * MS
    cd.cmd("baseline/refcnt-after", ["cat", "/sys/module/xen_privcmd/refcnt"], "dom0", 0, "3\n", "", t, t + 400 * US)
    alive = [0, 1, 2, 3] + ([] if not_applicable else [REUSE_DOM])
    final = [*SYSTEM] + ([] if not_applicable else [(REUSE_VM, REUSE_DOM, 2000, 2, "-b----", 6.3)])
    cd.cmd("baseline/xl-list", ["xl", "list"], "dom0", 0, txt.xl_list(final), "", t + MS, t + 71 * MS)
    cd.cmd("baseline/xenstore", ["xenstore-ls", "-f", "/local/domain"], "dom0", 0,
           txt.xenstore_ls(_xenstore(alive, None if not_applicable else REUSE_DOM)), "", t + 80 * MS, t + 120 * MS)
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
        ("close-not-under-load", "close/xen-trace.bin of a teardown that came before the borrower faulted anything in: "
         "no LEND_FAULT, no LEND_MAP", ["close-under-load"],
         lambda d: (priv(d) / "close/xen-trace.bin").write_bytes(cx.encode(idle))),
        ("close-before-obs", "close/guest.session.tsv: the run printed its first OBS line only after collect sent "
         "close-lending", ["close-under-load"], lambda d: _late_obs(priv(d) / "close/guest.session.tsv")),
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
             txt.xl_list([*final[:4], (None, 25, 0, 2, "--p--d", 4.0), final[4]]))),
        ("xenstore-backend-left", "baseline/xenstore.stdout: dom0 still has a vbd backend node of the destroyed dom 25",
         ["back-to-baseline"],
         lambda d: (priv(d) / "baseline/xenstore.stdout").write_text(txt.xenstore_ls(_xenstore(alive) + [leftover]))),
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
        ("del-no-faults", "del/xen-trace.bin holds no LEND_FAULT or LEND_FAULT_DONE: the borrower never faulted in",
         ["del-faults-completed"], lambda d: (priv(d) / "del/xen-trace.bin").write_bytes(
             dx.encode([r for r in dx.recs if r.event not in (xt.LEND_FAULT, xt.LEND_FAULT_DONE)]))),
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
    ):
        make_negative(fixtures, CASE, "basic", defect, description, must_fail, mutate)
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
        for rel in ("units-start.cmd.json", "units-start.stdout", "units.cmd.json", "units.stdout"):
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

    def other_pid(d: Path) -> None:
        path = priv(d) / "close/lender-fds.cmd.json"
        rec = json.loads(path.read_text())
        rec["argv"] = ["ls", "-l", "/proc/1874/fd"]
        path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")

    units_files = [f"private/borrower-death/{n}" for n in ("units-start.cmd.json", "units-start.stdout", "units.cmd.json",
                                                           "units.stdout")]
    during = [moved(f"borrower-death/{n}.cmd.json", "borrower-death/destroy", "t0_mono_ns", MS) for n in ("units", "threads")]
    for defect, description, must_fail, mutate, files in (
        ("workers-other-instance-units", "borrower-death/units and units-start: collect listed dom 24's units "
         "(qubes-virtgpu-host@24.service, qubes-virtgpu-xenstore@24.service), not those of the destroyed dom 25",
         ["workers-gone"], other_instance_units, units_files),
        ("workers-start-inactive", "borrower-death/units-start.stdout: both units had exited before collect destroyed "
         "the borrower: loaded, with their last InvocationID, but inactive and without a control group",
         ["workers-gone"], exited_at_start, None),
        ("workers-frontend-thread-left", "borrower-death/threads.stdout: a thread of xen-vhost-frontend@25.service, a "
         "unit of the destroyed dom 25 that the context's stopped_units does not name, still runs",
         ["workers-gone"], frontend_thread, None),
        ("workers-listed-during-destroy", "borrower-death/units and threads were listed 1 ms after collect started xl "
         "destroy, before it returned", ["workers-gone"], lambda d: [m(d) for m in during],
         ["private/borrower-death/threads.cmd.json", "private/borrower-death/units.cmd.json"]),
        ("lender-fds-other-pid", "close/lender-fds.cmd.json: the listing is ls -l /proc/1874/fd, of another dom0 process "
         "that holds /dev/xen/privcmd and no lending fd, not of the lender (pid 4216 in close/linux-trace.txt)",
         ["privcmd-counters"], other_pid, None),
        ("lender-fds-before-open", "close/lender-fds.cmd.json: the lender's fds were listed 1 ms after its session "
         "started, before its OPEN and so before its CLOSE_LENDING", ["privcmd-counters"],
         moved("close/lender-fds.cmd.json", "close/probe", "t0_mono_ns", MS), None),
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

    def steps(change, level: int = 2):
        """change(steps) edits the parsed steps in place; only the lines it changed are written again"""
        def mutate(d: Path) -> None:
            path = d / rel
            lines = path.read_text().split("\n")
            parsed = [json.loads(line) if line.strip() else None for line in lines]
            before = [json.dumps(p, sort_keys=True) if p is not None else "" for p in parsed]
            change([p for p in parsed if p is not None])
            path.write_text("\n".join(json.dumps(p, sort_keys=True) if p is not None and json.dumps(p, sort_keys=True) != b
                                      else line for p, b, line in zip(parsed, before, lines)))
            restamp(d, STEPS_JSONL, level)
        return mutate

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
    files = [rel, sums_rel, "invocation.json"]
    serial_files = [f"private/import/records/{IMPORT_RECORD}/serial.log", sums_rel, "invocation.json"]
    for defect, description, must_fail, mutate, changed in (
        ("recreate-while-open", "steps.jsonl: the request for dom 3 while the stale lending fd was open created it (exit 0, "
         "CREATED domid=3 want=3)", ["reuse-domid-held"], steps(created_while_open), files),
        ("open-other-errno", "steps.jsonl: the request for dom 3 while the stale lending fd was open was refused with "
         "EINVAL, not EEXIST", ["lend-handle-open-eexist"], steps(open_other_errno), files),
        ("stale-add-new", "steps.jsonl: the stale slot-add against the recreated dom 3 succeeded", ["stale-handle-rejected"],
         steps(stale_add_new), files),
        ("closed-other-errno", "steps.jsonl: after its close-lending the stale slot-add failed with EINVAL, not EBADF",
         ["lend-handle-closed-ebadf"], steps(closed_other_errno), files),
        ("old-window-mapped", "steps.jsonl: the stale foreign map of the old window's first GFN in the recreated dom 3 "
         "mapped a frame (frame_err=0)", ["old-window-frame-einval"], steps(old_window_mapped), files),
        ("new-data-changed", "steps.jsonl: after the stale commands the recreated instance's guest reads one changed page",
         ["stale-handle-rejected"], steps(data_changed), files),
        ("serial-reason", "serial.log: Xen's lending reason line for dom 3 after the stale commands, only in serial.log",
         ["stale-handle-rejected"], serial_reason, serial_files),
        ("dying-left", "steps.jsonl: after the last destroy, xl list and the counts show dom 3 left dying to the end",
         ["back-to-baseline"], steps(dying_left), files),
        ("tampered", "steps.jsonl: the first step's time changed, so the file no longer has its SHA256SUMS line",
         ["imported-record"], steps(later, 0), None),
        ("sums-unpinned", "steps.jsonl and its SHA256SUMS line changed together, so SHA256SUMS is not the pinned one",
         ["imported-record"], steps(later, 1), [rel, sums_rel]),
    ):
        make_negative(fixtures, CASE, f"import-{IMPORT_RECORD}", f"import-{defect}", description, must_fail, mutate,
                      files=changed)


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

    def other_qube_destroyed(d: Path) -> None:
        record(d, "end-borrower-name", rc=0)
        outputs(d, "end-borrower-name", "sys-usb\n")
        record(d, "end-borrower-destroy", at="end-borrower-name", argv=["xl", "destroy", str(dom)], rc=0)
        outputs(d, "end-borrower-destroy")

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

    usage_also_create = USAGE + "       s10-domctl create --domid N [--reuse-timeout SECONDS] CONFIG.json\n"
    kernels_after = "private/baseline/qube-kernels-after.stdout"
    for defect, description, must_fail, mutate, changed in (
        ("lender-helper-offers-create", "preflight/s10-domctl: the staged helper is the lane's full build, whose usage also "
         "offers create", ["lender-death-set-target-only"],
         lambda d: (d / "private/preflight/s10-domctl.stderr").write_text(usage_also_create), None),
        ("lender-wrong-borrower-name", f"lender-death/borrower-name: XenStore names d{dom} sys-usb, not {vm}, so collect "
         "ran no set-target", ["lender-death-throwaway-names", "lender-death-set-target"], wrong_name,
         files("borrower-name.stdout", "set-target.cmd.json", "set-target.stdout", "set-target.stderr")),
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
        ("lender-death-dying-left", f"lender-death/gone: the dead lender d{DRIVER_DOM} is still listed, dying",
         ["lender-death-destroyed"],
         lambda d: priv(d, "gone.stdout").write_text(txt.xl_list([*SYSTEM, (None, DRIVER_DOM, 0, 1, "--p--d", 2.0)])), None),
        ("lender-death-other-qube-destroyed", f"lender-death/end-borrower-name: d{dom} is now sys-usb in XenStore, and "
         "collect destroyed it anyway", ["lender-death-destroyed"], other_qube_destroyed,
         files("end-borrower-name.cmd.json", "end-borrower-name.stdout", "end-borrower-name.stderr",
               "end-borrower-destroy.cmd.json", "end-borrower-destroy.stdout", "end-borrower-destroy.stderr")),
        ("lender-memory-below-baseline", "baseline/xl-info-after: Xen's free memory is 400 MiB below its baseline, with the "
         "same domains running", ["lender-death-free-memory"],
         lambda d: (d / "private/baseline/xl-info-after.stdout").write_text(_xl_info(FREE_MIB - 400)), None),
        ("lender-death-idle-ones", "lender-death: no fault was in flight when the lender died (xen-trace.bin), so the "
         "borrower lived on: the read on CPU 1 got all ones, and the one on CPU 0 met Xen's retried-fault crash. A35 F4 "
         "accepts both; only decision 7's under-load fails", ["lender-death-under-load"], idle,
         files("xen-trace.bin", "access-other.cmd.json", "access-other.stdout", "access-other.stderr",
               "access-faulted.cmd.json", "access-faulted.stderr", "xl-dmesg.stdout")),
    ):
        make_negative(fixtures, CASE, "basic", defect, description, must_fail, mutate, files=changed)
