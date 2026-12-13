"""S09 `--restricted --ro --fail-in --mm-races` fixtures (RAW-FORMAT.md section 4, S09).

Borrower gpu-a (dom 7) with a second qube dom 8 as the wrong target; the UAPI session runs as
the non-root frontend user. Three throwaway borrowers (dom 13, 14, 15; Xen leases 52, 53, 54)
show the fail-closed policy of PLAN.md A9: privcmd replies FAIL (no slot, a write to a read-only
slot, or SIGBUS from the truncated memfd), Xen crashes the borrower and tears the window down
(LEND_CLOSE reason 2). races/ (privcmd window 42) shows the OOM reaper's non-blockable callbacks
next to a concurrent fault on the same slot, then the victim's exit.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import random
import shutil
from pathlib import Path

import m_kunit
import m_sim as sim
import m_text as txt
import m_tracefs as tf
import m_xentrace as xt
from casedir import CaseDir, make_negative
from m_sim import MS, PAGE, US

CASE = "S09"
FLAGS = {"restricted": True, "ro": True, "fail_in": True, "mm_races": True}
ARGV = ["lend-qa", "S09", "collect", "--restricted", "--ro", "--fail-in", "--mm-races"]
FIRST_GFN, WINDOW_NR = 0x140000, 262144
CLK = sim.Clocks(-1_870_412, 11_482_337_190)
OVERLAP = "SLOT op=add slot=2 gfn=0x140008 nr=16 prot=rw result=error errno=EEXIST"
RO_READBACK = "READBACK name=c gen=9 pages=16 bad=0 first_bad=-1"


def _uapi(cd: CaseDir, t: int) -> int:
    p = sim.Session()
    p0 = t
    steps = [
        ("restrict 7", ["RESTRICT dom=7 result=ok"]),
        ("open 8 0x140000 262144", ["OPEN dom=8 first_gfn=0x140000 nr=262144 result=error errno=EPERM"]),
        ("open 7 0x140000 262144", ["OPEN dom=7 first_gfn=0x140000 nr=262144 result=ok fd=4"]),
        ("memfd m 64", ["MEMFD name=m pages=64 result=ok"]),
        ("mmap m rw", ["MMAP name=m prot=rw result=ok"]),
        ("slot-add 1 m 0x140000 16 rw", ["SLOT op=add slot=1 gfn=0x140000 nr=16 prot=rw result=ok"]),
        ("slot-add 2 m 0x140008 16 rw", [OVERLAP]),
        ("slot-add-raw 3 m 100 0x140010 16 1",
         ["SLOT op=add slot=3 gfn=0x140010 nr=16 prot=rw result=error errno=EINVAL"]),
        ("slot-add-child 4 m 0x140020 16 rw", ["SLOT op=add slot=4 mm=child result=error errno=EPERM"]),
        ("slot-add 3 m 0x140010 16 rw", ["SLOT op=add slot=3 gfn=0x140010 nr=16 prot=rw result=ok"]),
        ("slot-add 4 m 0x140020 16 rw", ["SLOT op=add slot=4 gfn=0x140020 nr=16 prot=rw result=ok"]),
        ("slot-del 3", ["SLOT op=del slot=3 result=ok"]),
        ("slot-del 4", ["SLOT op=del slot=4 result=ok"]),
        ("memfd r 16", ["MEMFD name=r pages=16 result=ok"]),
        ("mmap r ro", ["MMAP name=r prot=ro result=ok"]),
        ("slot-add 5 r 0x140030 16 ro", ["SLOT op=add slot=5 gfn=0x140030 nr=16 prot=ro result=ok"]),
        ("pattern m 5", ["PATTERN name=m gen=5 pages=64 result=ok"]),
        ("pattern r 1", ["PATTERN name=r gen=1 pages=16 result=ok"]),
    ]
    t += 6 * MS
    for line, outs in steps:
        took = 1_400 * US if "child" in line else (41_900 * US if line.startswith("open 7") else 160 * US)
        t = p.exch(t, line, outs, took=took) + 250 * US
    for obs, args, out in (
            ("guest-rw-check", ["check", "0", "16", "5"], "CHECK first=0 pages=16 gen=5 bad=0 first_bad=-1"),
            ("guest-rw-fill", ["fill", "0", "16", "6"], "FILL first=0 pages=16 gen=6 result=ok")):
        sim.guest(cd, obs, "gpu-a", args, t + 2 * MS, t + 236 * MS, out + "\n")
        t += 240 * MS
    # L5 (diag5): the guest filled slot 1's 16 pages of the 64; the other 48 keep the lender's generation 5
    t = p.exch(t, "readback m 6", ["READBACK name=m gen=6 pages=64 bad=48 first_bad=16"], took=230 * US)
    t = p.exch(t + 250 * US, "readback m 5", ["READBACK name=m gen=5 pages=64 bad=16 first_bad=0"], took=230 * US)
    sim.guest(cd, "guest-ro-check", "gpu-a", ["check", "48", "16", "1"], t + 2 * MS, t + 229 * MS,
              "CHECK first=48 pages=16 gen=1 bad=0 first_bad=-1\n")
    p.write(cd, "uapi", ["runuser", "-u", "lend-frontend", "--", "lend-probe"], "dom0", 0, p0, t + 240 * MS)
    return t + 400 * MS


def _fail_closed(cd: CaseDir, sub: str, t: int, *, dom: int, lease: int, window: int, prot: str,
                 between: str | None) -> int:
    """A throwaway borrower writes where the lender cannot serve a write (collect's crash_case): FAIL, crash, bytes
    intact. The probe lends memfd c's 16 pages as slot 1 with `prot` and writes PATTERN 9; the guest's check faults them
    in; F7 (qa round 6): then `between` takes the backing away (loss: truncate c 0; no-slot: slot-del 1; ro-write: none)
    and the guest writes page 0. collect reads the bytes back where the backing still exists (ro-write, no-slot)."""
    rng = random.Random(0xF7 + dom)
    frames = sim.Frames(rng, (0x320000 + dom * 0x10000, 0x320000 + dom * 0x10000 + 0x8000))
    x = xt.XenTrace(8, CLK.xen(t + 2 * MS))
    lt = tf.TraceText(8)              # R6-R96 (qa round 6): lab.Phase saves both halves, as live S09-final shows
    lend = sim.Lending(x, lt, CLK, dom=dom, lease=lease, window=window, server=0, first_gfn=FIRST_GFN,
                       nr=WINDOW_NR, seq0=7)
    task = ("lend-probe", 3700 + dom)
    va = 0x7F52E0A00000 + dom * 0x100000
    _window_xid(cd, f"{sub}/window-xid", "lend-tmp", dom, t)
    p = sim.Session()
    p0 = t
    t = p.exch(t + 6 * MS, f"restrict {dom}", [f"RESTRICT dom={dom} result=ok"]) + 300 * US
    p.send(t, f"open {dom} {FIRST_GFN:#x} {WINDOW_NR}")
    t = lend.open(t + 40 * US, task, 3, 2)
    t = p.recv(t + 30 * US, f"OPEN dom={dom} first_gfn={FIRST_GFN:#x} nr={WINDOW_NR} result=ok fd=4") + 250 * US
    t = p.exch(t, "memfd c 16", ["MEMFD name=c pages=16 result=ok"]) + 250 * US
    t = p.exch(t, f"mmap c {prot}", [f"MMAP name=c prot={prot} result=ok"]) + 250 * US
    slot = lend.add_slot(1, 70 + dom, FIRST_GFN, 16, va, prot == "rw")
    t = p.exch(t, f"slot-add 1 c {FIRST_GFN:#x} 16 {prot}",
               [f"SLOT op=add slot=1 gfn={FIRST_GFN:#x} nr=16 prot={prot} result=ok"]) + 250 * US
    t = p.exch(t, "pattern c 9", ["PATTERN name=c gen=9 pages=16 result=ok"]) + 250 * US
    g0 = t + 2 * MS
    tg = g0 + 150 * MS
    for page in range(16):                      # the guest's check faults the slot's pages in
        tg, _ = lend.fault(tg, gfn=FIRST_GFN + page, vcpu=0, bpcpu=5, frame=frames.new())
        tg += rng.randint(230, 400) * US
    sim.guest(cd, f"{sub}/guest-check", "lend-tmp", ["check", "0", "16", "9"], g0, tg + 30 * MS,
              "CHECK first=0 pages=16 gen=9 bad=0 first_bad=-1\n")
    t = tg + 34 * MS
    if between == "truncate":
        p.send(t, "truncate c 0")
        t = lend.callback(t + 40 * US, task, 3, 2, slot, start=va, end=va + 16 * PAGE, event=tf.MMU_NOTIFY_CLEAR)
        t = p.recv(t + 60 * US, "TRUNCATE name=c pages=0 result=ok") + 2 * MS
    elif between == "slot-del":
        p.send(t, "slot-del 1")
        t = lend.slot_kill(t + 40 * US, task, 3, 2, slot)
        t = p.recv(t + 30 * US, "SLOT op=del slot=1 result=ok") + 2 * MS
    g0 = t
    tw, _ = lend.fault(g0 + 163 * MS, gfn=FIRST_GFN, vcpu=0, bpcpu=5, write=True,
                       rc=-14 if between == "truncate" else 0, resolve_ns=4 * US)
    t_close = lend.teardown(tw + 31 * MS, 2, xt.CLOSE_BORROWER, dying=True)
    g1 = tw + 50 * MS
    sim.guest(cd, f"{sub}/guest-write", "lend-tmp", ["write", "0", "10"], g0, g1, "", rc=255)
    t = max(g1, t_close)
    if between != "truncate":
        t = p.exch(t + 4 * MS, "readback c 9", [RO_READBACK], took=140 * US)
    p.write(cd, f"{sub}/probe", ["lend-probe"], "dom0", 0, p0, t + 5 * MS)
    cd.cmd(f"{sub}/xl-dmesg", ["xl", "dmesg"], "dom0", 0,
           txt.crash_excerpt(CLK.xen(tw - 1 * US), dom, 0, 5, FIRST_GFN, "w", 0x401C6B, 0x7FFE0C3A9F28),
           "", t + 9 * MS, t + 20 * MS)
    cd.file(f"{sub}/xen-trace.bin", x.encode())
    cd.file(f"{sub}/linux-trace.txt", lt.render())
    cd.file(f"{sub}/linux-trace-clock.txt", tf.trace_clock_text("global"))
    return t + 300 * MS


KUNIT_TESTS = ["xen_privcmd_lend.lend_test_nonblockable"]
RACES_VM, RACES_DOM = "lend-throwaway-4", 12
OTHER_VM, OTHER_DOM = "lend-other", 8     # the wrong target of the uapi part's first OPEN


def _window_xid(cd: CaseDir, obs: str, vm: str, dom: int, t: int) -> None:
    """`xl domid <qube>`, which collect runs before the part that uses the qube's window (D2, qa round 5)"""
    cd.cmd(obs, ["xl", "domid", vm], "dom0", 0, f"{dom}\n", "", t - 8 * MS, t - 7 * MS)   # before the holders listing
OOM_VM, OOM_DOM, OOM_PAGES, OOM_HOG = "lend-throwaway-5", 16, 64, 32768
OOM_UNIT = f"lend-qa-oom-{OOM_DOM}.service"
OOM_ARGV = ["systemd-run", "--pipe", "--wait", "--quiet", f"--unit={OOM_UNIT}", "-p", "MemoryMax=64M", "-p",
            "MemorySwapMax=0", "/usr/libexec/lend-qa/lend-probe"]


def _oom(cd: CaseDir, t: int) -> tuple[xt.XenTrace, tf.TraceText]:
    """oom/ (A27): the lender, run by systemd-run as its own unit with MemoryMax, lends slot 1 and the borrower faults
    it in; writing a memfd past the limit gets the lender OOM-killed. The OOM reaper skips the shared slot; exit_mmap's
    RELEASE callback (blockable) revokes every lent frame, then the lending fd's release closes the window."""
    rng = random.Random(0xA27)
    frames = sim.Frames(rng, (0x210000, 0xE40000))
    x, lt = xt.XenTrace(8, CLK.xen(t)), tf.TraceText(8)
    lend = sim.Lending(x, lt, CLK, dom=OOM_DOM, lease=56, window=43, server=0, first_gfn=FIRST_GFN, nr=WINDOW_NR,
                       seq0=91)
    task, va = ("lend-probe", 5120), 0x7F3B11400000
    _window_xid(cd, "oom/window-xid", OOM_VM, OOM_DOM, t)
    p, p0 = sim.Session(), t
    t = p.exch(t + 6 * MS, f"restrict {OOM_DOM}", [f"RESTRICT dom={OOM_DOM} result=ok"]) + 300 * US
    p.send(t, f"open {OOM_DOM} {FIRST_GFN:#x} {WINDOW_NR}")
    t = lend.open(t + 40 * US, task, 2, 1)
    t = p.recv(t + 30 * US, f"OPEN dom={OOM_DOM} first_gfn={FIRST_GFN:#x} nr={WINDOW_NR} result=ok fd=4") + 250 * US
    for line, out in ((f"memfd o {OOM_PAGES}", f"MEMFD name=o pages={OOM_PAGES} result=ok"),
                      ("mmap o rw", "MMAP name=o prot=rw result=ok"),
                      (f"slot-add 1 o {FIRST_GFN:#x} {OOM_PAGES} rw",
                       f"SLOT op=add slot=1 gfn={FIRST_GFN:#x} nr={OOM_PAGES} prot=rw result=ok"),
                      ("pattern o 1", f"PATTERN name=o gen=1 pages={OOM_PAGES} result=ok")):
        if line.startswith("slot-add"):
            slot = lend.add_slot(1, 71, FIRST_GFN, OOM_PAGES, va, True)
        t = p.exch(t, line, [out]) + 250 * US
    g0 = t + 2 * MS
    tg = g0 + 160 * MS
    for page in range(OOM_PAGES):
        tg, _ = lend.fault(tg, gfn=FIRST_GFN + page, vcpu=1, bpcpu=6, frame=frames.new())
        tg += rng.randint(230, 400) * US
    sim.guest(cd, "oom/guest", OOM_VM, ["check", "0", str(OOM_PAGES), "1"], g0, tg + 40 * MS,
              f"CHECK first=0 pages={OOM_PAGES} gen=1 bad=0 first_bad=-1\n")
    t = p.exch(tg + 60 * MS, f"memfd hog {OOM_HOG}", [f"MEMFD name=hog pages={OOM_HOG} result=ok"]) + 250 * US
    p.send(t, "pattern hog 1")                    # past MemoryMax: the memcg OOM-kills the lender mid-write
    te = lend.callback(t + 38 * MS, task, 2, 1, slot, start=0, end=(1 << 64) - 1, event=tf.MMU_NOTIFY_RELEASE)
    te = lend.destroy(te + 60 * US, task, 2, 1)   # exit_files(): the lending fd's last close
    p.write(cd, "oom/probe", OOM_ARGV, "dom0", 1, p0, te + 3 * MS)
    cd.cmd("oom/unit", ["systemctl", "show", "-p", "Result", "-p", "ExecMainCode", "-p", "ExecMainStatus", OOM_UNIT],
           "dom0", 0, "Result=oom-kill\nExecMainCode=2\nExecMainStatus=9\n", "", te + 9 * MS, te + 15 * MS)
    cd.cmd("oom/reset-failed", ["systemctl", "reset-failed", OOM_UNIT], "dom0", 0, "", "", te + 16 * MS, te + 20 * MS)
    cd.file("oom/xen-trace.bin", x.encode())
    cd.file("oom/linux-trace.txt", lt.render())
    return x, lt


def _races(cd: CaseDir, t: int, mode: str):
    """races/: the guest (`lend-guest run 0 64 2 ...`) reads both slots while invalidations race with its faults.

    `blockable`: the owner's punch rounds, the only invalidation a lent (shared) slot gets (decision 3).
    `nonblockable`: the OOM reaper's non-blockable callbacks as round 1 modelled them, then exit_mmap's
    blockable retry; no kernel sends them to a shared mapping, but both lend-qa rounds must accept the trace.
    `zero-resident`: that, and the reaper also visits a slot with nothing lent, which ends ret=true unrevoked."""
    rng = random.Random(0x909)
    lt = tf.TraceText(8)
    frames = sim.Frames(rng, (0x210000, 0xE40000))
    x = xt.XenTrace(8, CLK.xen(t))     # R6-R96 (qa round 6): lab.Phase saves both halves, as live S09-final shows
    lend = sim.Lending(x, lt, CLK, dom=RACES_DOM, lease=55, window=42, server=1, first_gfn=FIRST_GFN,
                       nr=WINDOW_NR, seq0=77)
    owner = ("lend-probe", 3301)
    reaper = ("oom_reaper", 46)
    va_m, va_n, va_q = 0x7F61A0400000, 0x7F61A03F0000, 0x7F61A03E0000
    _window_xid(cd, "races/window-xid", RACES_VM, RACES_DOM, t)
    p = sim.Session()
    p0 = t
    t = p.exch(t + 6 * MS, f"restrict {RACES_DOM}", [f"RESTRICT dom={RACES_DOM} result=ok"]) + 300 * US
    p.send(t, f"open {RACES_DOM} 0x140000 262144")
    t = lend.open(t + 40 * US, owner, 2, 1)
    t = p.recv(t + 30 * US, f"OPEN dom={RACES_DOM} first_gfn=0x140000 nr=262144 result=ok fd=4") + 250 * US
    steps = [("memfd m 64", "MEMFD name=m pages=64 result=ok"), ("mmap m rw", "MMAP name=m prot=rw result=ok"),
             ("slot-add 6 m 0x140000 64 rw", "SLOT op=add slot=6 gfn=0x140000 nr=64 prot=rw result=ok"),
             ("memfd n 16", "MEMFD name=n pages=16 result=ok"), ("mmap n rw", "MMAP name=n prot=rw result=ok"),
             ("slot-add 7 n 0x140040 16 rw", "SLOT op=add slot=7 gfn=0x140040 nr=16 prot=rw result=ok"),
             ("pattern m 1", "PATTERN name=m gen=1 pages=64 result=ok"),
             ("pattern n 1", "PATTERN name=n gen=1 pages=16 result=ok")]
    if mode == "zero-resident":
        steps += [("memfd q 16", "MEMFD name=q pages=16 result=ok"), ("mmap q rw", "MMAP name=q prot=rw result=ok"),
                  ("slot-add 8 q 0x140050 16 rw", "SLOT op=add slot=8 gfn=0x140050 nr=16 prot=rw result=ok")]
    if mode != "blockable":
        steps += [("memfd big 1048576", "MEMFD name=big pages=1048576 result=ok"),
                  ("mmap big rw", "MMAP name=big prot=rw result=ok")]
    for line, out in steps:
        if line.startswith("slot-add 6"):
            lend.add_slot(6, 61, FIRST_GFN, 64, va_m, True)
        if line.startswith("slot-add 7"):
            lend.add_slot(7, 62, FIRST_GFN + 64, 16, va_n, True)
        if line.startswith("slot-add 8"):
            lend.add_slot(8, 63, FIRST_GFN + 80, 16, va_q, True)
        t = p.exch(t, line, [out]) + 250 * US
    slot6, slot7 = lend.slots[6], lend.slots[7]
    seen: list[tuple[int, str]] = []
    seq = [0, 0]

    def observe(when: int, page: int, gen: int):
        thread = page % 2
        seq[thread] += 1
        seen.append((when, f"OBS thread={thread} cpu={thread} page={page} gen={gen} seq={seq[thread]}"))

    g0 = t + 5 * MS
    seen += [(g0 + 150 * MS + i * 30 * US, f"THREAD id={i} cpu={i} pinned=1") for i in range(2)]
    tg = g0 + 160 * MS
    for page in [*range(0, 40), *range(64, 80)]:
        tg, _ = lend.fault(tg, gfn=FIRST_GFN + page, vcpu=page % 2, bpcpu=4 + page % 2, frame=frames.new())
        observe(tg + 2 * US, page, 1)
        tg += rng.randint(180, 300) * US
    if mode == "blockable":
        tr = p.send(tg + 3 * MS, "rounds m 5 punch")
        for k in range(5):
            # a fault on page 40 is being installed when the round's callback comes: it waits for slot 6's lock
            if k == 2:
                lend.fault(tr + 2 * US, gfn=FIRST_GFN + 40, vcpu=0, bpcpu=4, frame=frames.new(), resolve_ns=11 * US)
                observe(tr + 30 * US, 40, 1)
            cb_end = lend.callback(tr + 40 * US, owner, 2, 1, slot6, start=va_m, end=va_m + 64 * PAGE,
                                   event=tf.MMU_NOTIFY_CLEAR)
            written = cb_end + rng.randint(170, 260) * US
            p.recv(written + 15 * US, f"ROUND name=m i={k} gen={k + 2} elapsed_ns={written - tr}")
            tf_ = written + 25 * US
            for page in range(0, 8):          # the guest's threads see the new generation and re-fault
                tf_, _ = lend.fault(tf_, gfn=FIRST_GFN + page, vcpu=page % 2, bpcpu=4 + page % 2, frame=frames.new())
                observe(tf_ + 2 * US, page, k + 2)
                tf_ += rng.randint(30, 90) * US
            tr = tf_ + rng.randint(400, 900) * US
        p.recv(tr, "ROUNDS name=m done=5 max_ns=" + str(1_400 * US))
        te = p.send(tr + 2 * MS, "slot-del 6")
        te = lend.slot_kill(te + 30 * US, owner, 2, 1, slot6)
        te = p.recv(te + 20 * US, "SLOT op=del slot=6 result=ok") + 300 * US
        te = lend.destroy(p.send(te, "stop") + 60 * US, owner, 2, 1)
        rc = 0
    else:
        p.send(tg + 1 * MS, "pattern big 1")
        tk = tg + 1_840 * MS                           # OOM kill of lend-probe 3301, stuck in reclaim
        tr = tk + 2_000 * MS                           # the OOM reaper's first pass (OOM_REAPER_DELAY)
        # a fault on page 40 is being installed: its worker holds slot 6's lock when the reaper comes
        resolve_ns = 11 * US
        lend.fault(tr - 16 * US - resolve_ns - 1 * US, gfn=FIRST_GFN + 40, vcpu=0, bpcpu=4, frame=frames.new(),
                   resolve_ns=resolve_ns)
        observe(tr - 3 * US, 40, 1)
        t1 = lend.callback(tr, reaper, 4, 3, slot6, start=va_m, end=va_m + 64 * PAGE, event=tf.MMU_NOTIFY_CLEAR,
                           blockable=False, would_block=True)
        if mode == "zero-resident":
            t1 = lend.callback(t1 + 12 * US, reaper, 4, 3, lend.slots[8], start=va_q, end=va_q + 16 * PAGE,
                               event=tf.MMU_NOTIFY_CLEAR, blockable=False)
        lend.callback(t1 + 30 * US, reaper, 4, 3, slot7, start=va_n, end=va_n + 16 * PAGE,
                      event=tf.MMU_NOTIFY_CLEAR, blockable=False)
        # the victim gets out of reclaim and exits: exit_mmap() releases, then unmaps its VMAs
        te = tr + 140 * MS
        seq_ = lend.next_seq()
        te = lend.callback(te, owner, 2, 1, slot6, start=0, end=(1 << 64) - 1, event=tf.MMU_NOTIFY_RELEASE, seq=seq_)
        te = lend.callback(te + 3 * US, owner, 2, 1, slot7, start=0, end=(1 << 64) - 1, event=tf.MMU_NOTIFY_RELEASE,
                           seq=seq_)
        te = lend.callback(te + 40 * US, owner, 2, 1, slot7, start=va_n, end=va_n + 16 * PAGE, event=tf.MMU_NOTIFY_UNMAP)
        te = lend.callback(te + 9 * US, owner, 2, 1, slot6, start=va_m, end=va_m + 64 * PAGE, event=tf.MMU_NOTIFY_UNMAP)
        te = lend.destroy(te + 120 * US, owner, 2, 1)  # exit_files(): the lending fd's last close
        rc = -9
    reads = 37 * len(seen)
    seen.sort(key=lambda e: e[0])
    stdout = "".join(line + "\n" for _, line in seen) + f"RUN threads=2 reads={reads} writes=0 stale=0\n"
    sim.guest(cd, "races/guest", RACES_VM, ["run", "0", "64", "2", "120000"], g0, te + 30 * MS, stdout)
    p.write(cd, "races/probe", ["lend-probe"], "dom0", rc, p0, te + 2 * MS)
    cd.file("races/xen-trace.bin", x.encode())
    cd.file("races/linux-trace.txt", lt.render())
    return lt


def _positive(fixtures: Path, name: str, mode: str) -> tuple[tf.TraceText, tuple[xt.XenTrace, tf.TraceText]]:
    root = fixtures / "positive" / CASE / name
    if root.exists():
        shutil.rmtree(root)
    cd = CaseDir(root, CASE, FLAGS, ARGV)
    cd.expect(m_kunit.pins())
    for i, vm in enumerate(("gpu-a", "lend-tmp", "lend-throwaway-4", OOM_VM)):
        sim.borrower_facts(cd, vm, 3_800_000_000_000 + i * 1_000 * MS)
    _window_xid(cd, "window-xid", "gpu-a", 7, 3_811_000_000_000 - 2 * MS)
    _window_xid(cd, "other-xid", OTHER_VM, OTHER_DOM, 3_811_000_000_000)
    t = _uapi(cd, 3_811_000_000_000)
    t = _fail_closed(cd, "ro-write", t, dom=13, lease=52, window=39, prot="ro", between=None)
    t = _fail_closed(cd, "loss", t, dom=14, lease=53, window=40, prot="rw", between="truncate")
    t = _fail_closed(cd, "no-slot", t, dom=15, lease=54, window=41, prot="rw", between="slot-del")
    lt = _races(cd, t, mode)
    t += 900_000 * MS                             # after the races part, as collect runs them
    oom = _oom(cd, t)
    m_kunit.cite(cd, KUNIT_TESTS, t + 2_000 * MS)
    return lt, oom


def generate(fixtures: Path) -> None:
    basic, (oom_x, oom_lt) = _positive(fixtures, "basic", "blockable")
    lt, _ = _positive(fixtures, "nonblockable-sample", "nonblockable")
    _positive(fixtures, "zero-resident-true", "zero-resident")
    twin = "nonblockable-sample"

    def edit(rel: str, old: str, new: str):
        def mutate(d: Path):
            path = d / "private" / rel
            text = path.read_text()
            if text.count(old) != 1:
                raise SystemExit(f"{rel}: expected one {old!r}")
            path.write_text(text.replace(old, new))
        return mutate

    def linux(change):
        return lambda d: (d / "private/races/linux-trace.txt").write_text(lt.render([change(e) for e in lt.entries]))

    failed = next(e for e in lt.entries if e.text.startswith("privcmd_lend_invalidate_end:") and e.text.endswith("ret=false"))
    retries = {e.tags["cb"] for e in lt.entries if e.text.startswith("privcmd_lend_invalidate_start:")
               and " gen=61 " in e.text and " blockable=1 " in e.text}
    release_revoke = next(e for e in lt.entries if e.text.startswith("privcmd_lend_revoke:") and e.tags.get("cb") == min(retries))
    retry_start = lambda e: e.tags.get("cb") in retries and e.tags.get("step") == "start"
    retry_line = lambda e: e.tags.get("cb") in retries and e.tags.get("step") in ("start", "end")

    make_negative(fixtures, CASE, "basic", "overlap-accepted",
                  "uapi.session.tsv: the overlapping slot-add 2 reports result=ok", ["overlap-eexist"],
                  edit("uapi.session.tsv", OVERLAP, OVERLAP.replace("result=error errno=EEXIST", "result=ok")))
    make_negative(fixtures, CASE, "basic", "ro-write-landed",
                  "ro-write/probe.session.tsv: the readback after the guest write reports bad=1",
                  ["ro-write-fails-closed"],
                  edit("ro-write/probe.session.tsv", RO_READBACK, RO_READBACK.replace("bad=0 first_bad=-1", "bad=1 first_bad=0")))
    # F7 (qa round 6): the review's records of fail-closed sub-runs that did not set up what they test, a crash line of
    # another access, and a read-only read run against the read-write slot 1
    ro_slot = f"SLOT op=add slot=1 gfn={FIRST_GFN:#x} nr=16 prot=ro result=ok"
    make_negative(fixtures, CASE, "basic", "ro-write-slot-refused",
                  "ro-write/probe.session.tsv: the read-only slot-add failed, so the write that failed closed met no "
                  "read-only slot", ["ro-write-fails-closed"],
                  edit("ro-write/probe.session.tsv", ro_slot, ro_slot.replace("result=ok", "result=error errno=EINVAL")))
    make_negative(fixtures, CASE, "basic", "loss-not-truncated",
                  "loss/probe.session.tsv: the memfd's truncate failed, so the backing was never lost before the write",
                  ["loss-fails-closed"], edit("loss/probe.session.tsv", "TRUNCATE name=c pages=0 result=ok",
                                              "TRUNCATE name=c pages=16 result=error errno=EPERM"))
    make_negative(fixtures, CASE, "basic", "no-slot-not-deleted",
                  "no-slot/probe.session.tsv: the slot-del failed, so the slot was still there at the write",
                  ["no-slot-fails-closed"], edit("no-slot/probe.session.tsv", "SLOT op=del slot=1 result=ok",
                                                 "SLOT op=del slot=1 result=error errno=ENOENT"))
    make_negative(fixtures, CASE, "basic", "ro-write-check-failed",
                  "ro-write/guest-check.stdout: the guest's check before the write found no page of the read-only slot",
                  ["ro-write-fails-closed"], edit("ro-write/guest-check.stdout", "CHECK first=0 pages=16 gen=9 bad=0 first_bad=-1",
                                                  "CHECK first=0 pages=16 gen=9 bad=16 first_bad=0"))
    make_negative(fixtures, CASE, "basic", "ro-write-crash-other-access",
                  "ro-write/xl-dmesg.stdout: the borrower's crash line names another vCPU, a read and another page than "
                  "the written page's write fault", ["ro-write-fails-closed"],
                  edit("ro-write/xl-dmesg.stdout", f"d13v0 lent gpa {FIRST_GFN << 12:#x} write: lender replied 0x2",
                       f"d13v1 lent gpa {(FIRST_GFN + 5) << 12:#x} read: lender replied 0x2"))

    def ro_read_rw_slot(d: Path) -> None:
        """the guest's read-only check ran against slot 1 (page 0) for memfd m's generation 5: the read-write slot"""
        path = d / "private/guest-ro-check.cmd.json"
        rec = json.loads(path.read_text())
        rec["argv"] = [*rec["argv"][:-3], "0", "16", "5"]
        path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
        edit("guest-ro-check.stdout", "CHECK first=48 pages=16 gen=1", "CHECK first=0 pages=16 gen=5")(d)
    make_negative(fixtures, CASE, "basic", "ro-read-rw-slot",
                  "guest-ro-check: the read-only check read the read-write slot 1 (lend-guest check 0 16 5), not slot 5",
                  ["ro-read"], ro_read_rw_slot,
                  files=["private/guest-ro-check.cmd.json", "private/guest-ro-check.stdout"])
    make_negative(fixtures, CASE, twin, "nonblockable-false-success",
                  "races: the oom_reaper's blockable=0 callback of slot 6 ends ret=true without a privcmd_lend_revoke",
                  ["nonblockable-no-false-success"],
                  linux(lambda e: dataclasses.replace(e, text=e.text.replace("ret=false", "ret=true")) if e is failed else e))
    both = ["nonblockable-no-false-success", "blockable-retry-succeeds"]
    r43 = m_kunit.files("r43-kernel")
    make_negative(fixtures, CASE, twin, "kunit-nonblockable-failed",
                  "kunit/r43-kernel: the merged KUnit run reports not ok for lend_test_nonblockable (record and pin "
                  "match the log)", both,
                  m_kunit.recite("r43-kernel", m_kunit.log("r43-kernel", {"lend_test_nonblockable": "not ok"})), files=r43)

    def cited_commit(d: Path) -> None:
        for rel, pin in (("private/kunit/privcmd.json", lambda j: j), ("expect.json", lambda j: j["kunit"]["privcmd"])):
            j = json.loads((d / rel).read_text())
            pin(j)["commit"] = m_kunit.PRIVCMD_ROUND3
            (d / rel).write_text(json.dumps(j, indent=1, sort_keys=True) + "\n")
    make_negative(fixtures, CASE, twin, "kunit-other-tree",
                  "kunit/privcmd: the citation and its pin name privcmd round 3 (de92b31720a6), but the log's kernel was "
                  "built from round 4", both, cited_commit, files=["expect.json", "private/kunit/privcmd.json"])

    # A27 (round 3b): the KUnit citation and the OOM-killed lender
    make_negative(fixtures, CASE, "basic", "kunit-log-swapped",
                  "kunit/privcmd.stdout: the copied log is not the cited one (one line more, so its sha256 differs)",
                  both, lambda d: (d / "private/kunit/privcmd.stdout").write_text(m_kunit.log("privcmd") + "ok\n"))
    make_negative(fixtures, CASE, "basic", "kunit-test-skipped",
                  "kunit/r43-kernel: the merged run skipped lend_test_nonblockable (ok # SKIP), so it is no evidence",
                  both, m_kunit.recite("r43-kernel", m_kunit.log("r43-kernel", {"lend_test_nonblockable": "ok # SKIP no hypervisor"})),
                  files=r43)
    make_negative(fixtures, CASE, "basic", "kunit-gntdev-failed",
                  "kunit/r43-kernel: the merged run has a not ok gntdev test, so it is not a clean run of the final series",
                  both, m_kunit.recite("r43-kernel", m_kunit.log("r43-kernel", {"gntdev_test_copy_killed": "not ok"})),
                  files=r43)

    def drop_r43(d: Path) -> None:
        for f in d.glob("private/kunit/r43-kernel.*"):
            f.unlink()
    make_negative(fixtures, CASE, "basic", "kunit-r43-missing",
                  "kunit/: only privcmd's own KUnit run is cited, not the R4.3 kernel's merged run", both, drop_r43,
                  files=[f"private/kunit/r43-kernel.{s}" for s in ("cmd.json", "json", "stderr", "stdout")])
    make_negative(fixtures, CASE, "basic", "oom-nonblockable-teardown",
                  "oom/linux-trace.txt: the killed lender's RELEASE callback runs with blockable=0",
                  ["oom-kill-blockable-teardown"],
                  lambda d: (d / "private/oom/linux-trace.txt").write_text(oom_lt.render(
                      [dataclasses.replace(e, text=e.text.replace(" blockable=1 ", " blockable=0 "))
                       if e.text.startswith("privcmd_lend_invalidate_start:") else e for e in oom_lt.entries])))
    make_negative(fixtures, CASE, "basic", "oom-not-killed",
                  "oom/unit: the lender's unit ended with Result=success, so no OOM kill tore the slot down",
                  ["oom-kill-blockable-teardown"],
                  edit("oom/unit.stdout", "Result=oom-kill\nExecMainCode=2\nExecMainStatus=9\n",
                       "Result=success\nExecMainCode=1\nExecMainStatus=0\n"))
    short = copy.deepcopy(oom_x)
    put = next(r for r in short.recs if r.event == xt.LEND_REF_PUT and r.words[-1] > 0)
    put.words[-1] -= 1
    make_negative(fixtures, CASE, "basic", "oom-leaf-left",
                  "oom/xen-trace.bin: the RELEASE callback's revoke chunk puts one frame less than it mapped",
                  ["oom-kill-blockable-teardown"], lambda d: (d / "private/oom/xen-trace.bin").write_bytes(short.encode()))
    def dmesg_failed(d: Path) -> None:
        """W6 (qa round 4 sweep): ro-write's xl dmesg failed with no output."""
        (d / "private/ro-write/xl-dmesg.stdout").write_text("")
        path = d / "private/ro-write/xl-dmesg.cmd.json"
        rec = json.loads(path.read_text())
        rec["rc"] = 1
        path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    make_negative(fixtures, CASE, "basic", "dmesg-failed",
                  "ro-write/xl-dmesg: xl dmesg failed (exit 1, no output), so no injection line can be found in it",
                  ["no-injection"], dmesg_failed,
                  files=["private/ro-write/xl-dmesg.cmd.json", "private/ro-write/xl-dmesg.stdout"])
    late = copy.deepcopy(oom_x)          # F5 (qa round 4): a record of the window after its LEND_CLOSE
    opened, closed = (next(r for r in late.recs if r.event == e) for e in (xt.LEND_OPEN, xt.LEND_CLOSE))
    req = max(r.tags["req"] for r in late.recs if r.event == xt.LEND_FAULT) + 1
    late.fault(6, closed.ns + 40_000, opened.words[1], opened.words[2] | opened.words[3] << 32, xt.READ, 0, req)
    late.fault_done(6, closed.ns + 52_000, req, xt.FAIL)
    make_negative(fixtures, CASE, "basic", "oom-fault-after-close",
                  "oom/xen-trace.bin: Xen records a LEND_FAULT of the killed lender's window after its LEND_CLOSE "
                  "(and fails it)", ["oom-kill-blockable-teardown"],
                  lambda d: (d / "private/oom/xen-trace.bin").write_bytes(late.encode()))

    def holders_before_phase(d: Path) -> None:
        """F11 (qa round 6): collect's old order, window_free before Phase.__enter__: oom's holders listing ended
        260 ms before its session started, past HOLDERS_LEAD_NS"""
        path = d / "private/oom/probe-holders.cmd.json"
        rec = json.loads(path.read_text())
        for key in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"):
            rec[key] -= 259 * MS
        path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    make_negative(fixtures, CASE, "basic", "oom-holders-before-phase",
                  "oom/probe-holders: the lend-session holders listing ended 260 ms before the oom probe started, as when "
                  "collect listed them before entering the oom phase", ["borrower-window-probe-only"], holders_before_phase)
    make_negative(fixtures, CASE, twin, "retry-other-gen",
                  "races: the blockable callbacks of slot 6 after the refused one name slot generation 64, not 61",
                  ["blockable-retry-succeeds"],
                  linux(lambda e: dataclasses.replace(e, text=e.text.replace(" gen=61", " gen=64")) if retry_line(e) else e))

    def other_range(e):
        """R5 D3 (qa round 6): slot 6's refused callback over the slot's last 23 GFNs, which no fault ever resolved,
        and its blockable callbacks after it over the first 41, the frames they revoke"""
        if e.tags.get("cb") == failed.tags["cb"] and e.tags.get("step") == "start":
            return dataclasses.replace(e, text=e.text.replace("first_gfn=0x140000 nr=64", "first_gfn=0x140029 nr=23"))
        if retry_start(e):
            return dataclasses.replace(e, text=e.text.replace("first_gfn=0x140000 nr=64", "first_gfn=0x140000 nr=41"))
        return e
    make_negative(fixtures, CASE, twin, "retry-other-range",
                  "races: slot 6's refused non-blockable callback covers the slot's last 23 GFNs, none of them ever lent, "
                  "and its blockable callbacks after it cover the first 41, which they revoke: no retry of the refused "
                  "range", ["blockable-retry-succeeds"], linux(other_range))
    make_negative(fixtures, CASE, twin, "retry-leaves-frames",
                  "races: exit_mmap's retry of slot 6 revokes 40 frames and leaves page 40, mapped by the "
                  "concurrent fault, lent", ["blockable-retry-succeeds"],
                  linux(lambda e: dataclasses.replace(e, text=e.text.replace(" nr=41 ", " nr=40 ")) if e is release_revoke else e))
    make_negative(fixtures, CASE, twin, "races-stale",
                  "races/guest: the guest saw one stale frame (RUN stale=1)", ["blockable-retry-succeeds"],
                  edit("races/guest.stdout", " stale=0\n", " stale=1\n"))

    # decision 3 (round 3)
    nb_cbs = {e.tags["cb"] for e in lt.entries if e.text.startswith("privcmd_lend_invalidate_start:") and " blockable=0 " in e.text}
    nb_revoke = next(e for e in lt.entries if e.text.startswith("privcmd_lend_revoke:") and e.tags.get("cb") in nb_cbs)
    make_negative(fixtures, CASE, twin, "nonblockable-partial-revoke",
                  "races: the oom_reaper's blockable=0 callback of slot 7 revokes 15 of the 16 frames lent at its start "
                  "(privcmd_lend_revoke nr=15) and ends ret=true", ["nonblockable-no-false-success"],
                  linux(lambda e: dataclasses.replace(e, text=e.text.replace(" nr=16 ", " nr=15 ")) if e is nb_revoke else e))

    def basic_linux(entries):
        return lambda d: (d / "private/races/linux-trace.txt").write_text(basic.render(entries))

    last_punch = max(e.tags["cb"] for e in basic.entries if e.tags.get("step") == "start")
    make_negative(fixtures, CASE, "basic", "races-callback-unclosed",
                  "races: the owner's last punch callback of slot 6 has no privcmd_lend_invalidate_end", both,
                  basic_linux([e for e in basic.entries if not (e.tags.get("cb") == last_punch and e.tags.get("step") == "end")]))
    make_negative(fixtures, CASE, "basic", "races-empty",
                  "races/linux-trace.txt: tracefs recorded no privcmd_lend event", both, basic_linux([]))

    # D2 (qa round 5): each binding that no ablated variant of the positive isolates, shown by one defect
    make_negative(fixtures, CASE, "basic", "oom-probe-swap-allowed",
                  "oom/probe: the lender's unit had no MemorySwapMax=0, so its memory limit need not end in an OOM "
                  "kill", ["oom-kill-blockable-teardown"], edit("oom/probe.cmd.json", '  "-p",\n  "MemorySwapMax=0",\n', ""))
    make_negative(fixtures, CASE, "basic", "other-xid-not-target",
                  "other-xid: `xl domid lend-other` printed 9, while the refused OPEN named d8", ["wrong-target-eperm"],
                  edit("other-xid.stdout", "8\n", "9\n"))

    # L5 (diag5): the guest's generation in exactly the lent pages, the lender's in every other page
    filled = "READBACK name=m gen=6 pages=64 bad=48 first_bad=16"
    kept = "READBACK name=m gen=5 pages=64 bad=16 first_bad=0"
    make_negative(fixtures, CASE, "basic", "rw-lent-pages-missed",
                  "uapi: the lender's READBACK of the guest's generation 6 finds it in 8 of the 16 lent pages",
                  ["authorized-rw"], edit("uapi.session.tsv", filled, "READBACK name=m gen=6 pages=64 bad=56 first_bad=8"))
    make_negative(fixtures, CASE, "basic", "rw-other-page-written",
                  "uapi: the lender's READBACK of its own generation 5 finds 17 pages changed, one outside the 16 lent",
                  ["authorized-rw"], edit("uapi.session.tsv", kept, "READBACK name=m gen=5 pages=64 bad=17 first_bad=0"))
    make_negative(fixtures, CASE, "basic", "rw-check-failed",
                  "guest-rw-check: the guest's check of the lender's generation exited 1", ["authorized-rw"],
                  edit("guest-rw-check.cmd.json", '"rc": 0', '"rc": 1'))
    make_negative(fixtures, CASE, "basic", "oom-trace-empty",
                  "oom/xen-trace.bin is empty while oom's Linux trace shows its faults and revoke: a capture gap (R6-R53)",
                  ["trace-covers-operation"], lambda d: (d / "private/oom/xen-trace.bin").write_bytes(b""))

    def later_crash(d: Path) -> None:
        """R5 D2 (qa round 6): 3 ms after the borrower's crash, loss's xl dmesg logs another domain's lending crash, so
        its last lending crash line is d21's"""
        path = d / "private/loss/xl-dmesg.stdout"
        text = path.read_text()
        seconds, micros = text[text.index("[") + 1:text.index("]")].strip().split(".")
        ns = (int(seconds) * 1_000_000 + int(micros)) * 1000 + 3 * MS
        path.write_text(text + txt.crash_excerpt(ns, 21, 1, 3, FIRST_GFN + 2, "w", 0x401D02, 0x7FFC51E07B40))
    make_negative(fixtures, CASE, "basic", "loss-dmesg-later-crash",
                  "loss/xl-dmesg.stdout: after the borrower's crash, xl dmesg logs d21's lending crash, so the last lending "
                  "crash line is not the borrower's", ["loss-fails-closed", "no-injection"], later_crash,
                  files=["private/loss/xl-dmesg.stdout"])
