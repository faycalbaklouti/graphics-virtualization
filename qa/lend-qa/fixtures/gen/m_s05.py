"""S05 `--memfd --move-pages --pageout --keep-slot` fixtures (RAW-FORMAT.md section 4, S05).

Parts: `pageout` on the AMD host (borrower gpu-a, dom 7), `move-pages` in a two-node NUMA lab
(borrower lend-numa, dom 4) and `truncate` with a throwaway borrower (lend-tmp, dom 9). Slot 1
lends a 64-page memfd at the window's first GFN 0x140000. Xen traces are one xentrace run per phase.
The S05 binding accepts two shapes of tracefs snapshots, and each positive shows one.
`positive/S05/basic`: each part's operation snapshot still holds its setup's events, the shape of a
buffer that is not cleared, so a setup snapshot swapped for the operation's fails only on the order
of the operation's callbacks after the setup's last event. `positive/S05/one-node`: collect's own
shape, where the buffer is cleared as each phase starts (`ftrace_start`) and only `setup/` has the
window's `privcmd_lend_window ... open` line; it runs on a host with one NUMA node (L6, diag5), whose
move-pages part's move fails with ENODEV and moves nothing, so that part's operation snapshot is empty.
"""
from __future__ import annotations

import dataclasses
import json
import random
import re
import shutil
import tempfile
from pathlib import Path

import m_sim as sim
import m_text as txt
import m_tracefs as tf
import m_xentrace as xt
from casedir import CaseDir, changed_files_except_negative_json, make_negative
from m_sim import MS, PAGE, US

CASE = "S05"
#: R6-R53 (qa round 6): S05's live record (run live-final-amd2-20261211T0701Z) as collect wrote it, without verify's outputs
LIVE = Path(__file__).resolve().parent / "m_data" / "live-amd2-S05"
FLAGS = {"memfd": True, "move_pages": True, "pageout": True, "keep_slot": True}
ARGV = ["lend-qa", "S05", "collect", "--memfd", "--move-pages", "--pageout", "--keep-slot"]
SLOT, FIRST_GFN, WINDOW_NR, PAGES = 1, 0x140000, 262144, 64
FULL_MAP = "0x" + format((1 << PAGES) - 1, "x")
PROBE = ["lend-probe"]


def _setup(cd: CaseDir, part: str, c: dict, rng: random.Random):
    """Commands from `restrict` to the first `readback m 2`, traced as phase `setup`."""
    clk = sim.Clocks(c["trace_off"], c["xen_off"])
    probe = sim.Session()
    task = ("lend-probe", c["probe_pid"])
    t = c["mono0"]
    xs = xt.XenTrace(c["xen_ncpus"], clk.xen(t + 3 * MS))
    lt = tf.TraceText(c["linux_ncpus"])
    lend = sim.Lending(xs, lt, clk, dom=c["dom"], lease=c["lease"], window=c["window"], server=c["server"],
                       first_gfn=FIRST_GFN, nr=WINDOW_NR, worker=c["worker"], worker_cpu=c["worker_cpu"],
                       worker_pcpu=c["worker_pcpu"], seq0=c["seq0"])
    dom = c["dom"]
    t += 6 * MS
    t = probe.exch(t, f"restrict {dom}", [f"RESTRICT dom={dom} result=ok"], took=110 * US) + 300 * US
    probe.send(t, f"open {dom} {FIRST_GFN:#x} {WINDOW_NR}")
    t = lend.open(t + 40 * US, task, c["probe_cpu"], c["probe_pcpu"])
    t = probe.recv(t + 30 * US, f"OPEN dom={dom} first_gfn={FIRST_GFN:#x} nr={WINDOW_NR} result=ok fd=4") + 250 * US
    t = probe.exch(t, f"memfd m {PAGES}", [f"MEMFD name=m pages={PAGES} result=ok"]) + 200 * US
    t = probe.exch(t, "mmap m rw", ["MMAP name=m prot=rw result=ok"]) + 200 * US
    lend.add_slot(SLOT, c["gen"], FIRST_GFN, PAGES, c["va"], True)
    t = probe.exch(t, f"slot-add {SLOT} m {FIRST_GFN:#x} {PAGES} rw",
                   [f"SLOT op=add slot={SLOT} gfn={FIRST_GFN:#x} nr={PAGES} prot=rw result=ok"], took=260 * US)
    t = probe.exch(t + 200 * US, "pattern m 1", [f"PATTERN name=m gen=1 pages={PAGES} result=ok"],
                   took=410 * US) + 2 * MS
    frames = {p: c["frames0"].new() for p in range(PAGES)}
    g0 = t
    tg = g0 + 162 * MS
    for p in range(PAGES):                         # `check` reads: lent read-only
        tg, _ = lend.fault(tg, gfn=FIRST_GFN + p, vcpu=1, bpcpu=c["bpcpu"], frame=frames[p], resolve_ns=5 * US)
        tg += rng.randint(240, 420) * US
    g1 = tg + 41 * MS
    sim.guest(cd, f"{part}/guest-check-1", c["vm"], ["check", "0", str(PAGES), "1"], g0, g1,
              f"CHECK first=0 pages={PAGES} gen=1 bad=0 first_bad=-1\n")
    g0 = g1 + 3 * MS
    tg = g0 + 159 * MS
    for p in range(PAGES):                         # `fill` writes: revoke the read-only frame, lend it writable
        tg, _ = lend.fault(tg, gfn=FIRST_GFN + p, vcpu=1, bpcpu=c["bpcpu"], write=True, frame=frames[p],
                           resolve_ns=4 * US)
        tg += rng.randint(230, 380) * US
    g1 = tg + 40 * MS
    sim.guest(cd, f"{part}/guest-fill-2", c["vm"], ["fill", "0", str(PAGES), "2"], g0, g1,
              f"FILL first=0 pages={PAGES} gen=2 result=ok\n")
    t = probe.exch(g1 + 3 * MS, "readback m 2", [f"READBACK name=m gen=2 pages={PAGES} bad=0 first_bad=-1"],
                   took=520 * US)
    if c.get("noise"):
        # dom0's GUI daemon maps the qube's window grants; another qube balloons down 64 KiB
        xs.grant_map(c["probe_pcpu"], clk.xen(g0 + 21 * MS), dom)
        xs.grant_map(c["probe_pcpu"], clk.xen(g0 + 21 * MS + 6 * US), dom)
        for i in range(16):
            xs.decrease_reservation(7, clk.xen(g0 + 64 * MS + i * 3 * US), 0x3F8F0 + i, 5)
    return clk, probe, lend, frames, xs, lt, t


def _window_xid(cd: CaseDir, part: str, c: dict) -> None:
    """`xl domid <borrower>`, which collect runs for the part's window before anything else of the part (D2, qa round 5)"""
    cd.cmd(f"{part}/window-xid", ["xl", "domid", c["vm"]], "dom0", 0, f"{c['dom']}\n", "", c["mono0"] - 44 * MS,
           c["mono0"] - 43 * MS)


def _write_phase(cd: CaseDir, part: str, phase: str, x: xt.XenTrace, lt: tf.TraceText):
    cd.file(f"{part}/{phase}/xen-trace.bin", x.encode())
    cd.file(f"{part}/{phase}/linux-trace.txt", lt.render())
    cd.file(f"{part}/{phase}/linux-trace-clock.txt", tf.trace_clock_text("global"))


def _pageout(cd: CaseDir, cleared: bool = False) -> dict:
    """The pageout part; cleared: the tracefs buffer is cleared as the operation phase starts, as collect does"""
    part = "pageout"
    rng = random.Random(0x505)
    c = dict(mono0=3_101_220_000_000, trace_off=-1_870_412, xen_off=11_482_337_190, xen_ncpus=8,
             linux_ncpus=8, dom=7, lease=14, window=6, server=1, gen=9, vm="gpu-a", probe_pid=3412,
             probe_cpu=3, probe_pcpu=2, bpcpu=5, worker=("kworker/u33:2", 412), worker_cpu=5, worker_pcpu=1,
             seq0=211, noise=True, va=0x7F2E4C5A0000, frames0=sim.Frames(rng, (0x210000, 0xE40000)))
    clk, probe, lend, frames, xs, lt, t = _setup(cd, part, c, rng)
    _write_phase(cd, part, "setup", xs, lt)
    xo = xt.XenTrace(8, clk.xen(t + 6 * MS))
    if cleared:
        lt = tf.TraceText(c["linux_ncpus"])
        lend.retarget(xo, lt, keep_linux=False)
    else:
        lend.retarget(xo)
    setup_entries = 0 if cleared else len(lt.entries)
    task = ("lend-probe", c["probe_pid"])
    slot = lend.slots[SLOT]
    t = probe.exch(t + 9 * MS, "residency m", [f"RESIDENCY name=m pages={PAGES} resident={PAGES} map={FULL_MAP}"])
    probe.send(t + 300 * US, "pageout m")
    tt = t + 345 * US
    for p in range(PAGES):                         # reclaim unmaps each folio: one callback per page
        tt = lend.callback(tt, task, 3, 2, slot, start=c["va"] + p * PAGE, end=c["va"] + (p + 1) * PAGE,
                           event=tf.MMU_NOTIFY_CLEAR) + rng.randint(60, 140) * US
    t = probe.recv(tt + 2 * MS, "PAGEOUT name=m result=ok") + 400 * US
    t = probe.exch(t, "residency m", [f"RESIDENCY name=m pages={PAGES} resident=0 map=0x0"]) + 3 * MS
    reused = {5, 22, 40}             # the page allocator handed these frames back on swap-in
    g0 = t
    tg = g0 + 158 * MS
    for p in range(PAGES):
        frame = frames[p] if p in reused else c["frames0"].new()
        tg, _ = lend.fault(tg, gfn=FIRST_GFN + p, vcpu=0, bpcpu=4, frame=frame,
                           resolve_ns=rng.randint(90, 240) * US)   # swap-in
        tg += rng.randint(380, 900) * US
    g1 = tg + 39 * MS
    sim.guest(cd, f"{part}/guest-check-2", c["vm"], ["check", "0", str(PAGES), "2"], g0, g1,
              f"CHECK first=0 pages={PAGES} gen=2 bad=0 first_bad=-1\n")
    t = probe.exch(g1 + 3 * MS, "residency m", [f"RESIDENCY name=m pages={PAGES} resident={PAGES} map={FULL_MAP}"])
    t = probe.exch(t + 300 * US, "readback m 2", [f"READBACK name=m gen=2 pages={PAGES} bad=0 first_bad=-1"],
                   took=530 * US)
    _write_phase(cd, part, "operation", xo, lt)
    probe.write(cd, f"{part}/probe", PROBE, "dom0", 0, c["mono0"], t + 8 * MS)
    _window_xid(cd, part, c)
    cd.cmd(f"{part}/nodes-online", ["cat", "/sys/devices/system/node/online"], "dom0", 0, "0\n", "",
           c["mono0"] - 40 * MS, c["mono0"] - 39 * MS)
    cd.cmd(f"{part}/swaps", ["cat", "/proc/swaps"], "dom0", 0,
           txt.proc_swaps([("/dev/dm-1", True, 4194300, 1536, -2)]), "",
           c["mono0"] - 38 * MS, c["mono0"] - 37 * MS)
    return {"setup_x": xs, "op_x": xo, "lt": lt, "setup_entries": setup_entries,
            "setup_mfn": {FIRST_GFN + p: f for p, f in frames.items()}}


def _move_pages(cd: CaseDir, one_node: bool = False, cleared: bool = False) -> dict:
    """The move-pages part; one_node: on a host with one NUMA node, where the move fails with ENODEV (diag5, L6);
    cleared: the tracefs buffer is cleared as the operation phase starts, as collect does"""
    part = "move-pages"
    rng = random.Random(0x5050)
    c = dict(mono0=1_942_500_000_000, trace_off=-903_221, xen_off=7_220_515_004, xen_ncpus=4, linux_ncpus=4,
             dom=4, lease=3, window=2, server=0, gen=2, vm="lend-numa", probe_pid=1907, probe_cpu=1,
             probe_pcpu=1, bpcpu=3, worker=("kworker/u9:1", 233), worker_cpu=2, worker_pcpu=0, seq0=57,
             va=0x7FB1D8C40000, frames0=sim.Frames(rng, (0x101000, 0x1FF000)))
    node1 = sim.Frames(rng, (0x301000, 0x3FF000))
    clk, probe, lend, frames, xs, lt, t = _setup(cd, part, c, rng)
    _write_phase(cd, part, "setup", xs, lt)
    xo = xt.XenTrace(4, clk.xen(t + 6 * MS))
    if cleared:
        lt = tf.TraceText(c["linux_ncpus"])
        lend.retarget(xo, lt, keep_linux=False)
    else:
        lend.retarget(xo)
    task = ("lend-probe", c["probe_pid"])
    slot = lend.slots[SLOT]
    t = probe.exch(t + 9 * MS, "nodes m", [f"NODE name=m page={i} node=0" for i in range(PAGES)], took=170 * US)
    if one_node:                  # the kernel finds no node 1: nothing moves, so nothing is revoked or faulted again
        t = probe.exch(t + 400 * US, "move-pages m 1",
                       [f"MOVED name=m node=1 moved=0 pages={PAGES} result=error errno=ENODEV"], took=90 * US)
        t = probe.exch(t + 400 * US, "nodes m", [f"NODE name=m page={i} node=0" for i in range(PAGES)],
                       took=170 * US) + 3 * MS
        g0 = t
        g1 = g0 + 214 * MS
    else:
        probe.send(t + 400 * US, "move-pages m 1")
        tt = t + 450 * US
        for p in range(PAGES):                         # try_to_migrate() unmaps each folio
            tt = lend.callback(tt, task, 1, 1, slot, start=c["va"] + p * PAGE, end=c["va"] + (p + 1) * PAGE,
                               event=tf.MMU_NOTIFY_CLEAR) + rng.randint(40, 90) * US
        t = probe.recv(tt + 900 * US, *[f"MOVE name=m page={i} status=1" for i in range(PAGES)],
                       f"MOVED name=m node=1 moved={PAGES} pages={PAGES}") + 400 * US
        t = probe.exch(t, "nodes m", [f"NODE name=m page={i} node=1" for i in range(PAGES)], took=170 * US) + 3 * MS
        g0 = t
        tg = g0 + 171 * MS
        for p in range(PAGES):
            tg, _ = lend.fault(tg, gfn=FIRST_GFN + p, vcpu=0, bpcpu=2, frame=node1.new(), resolve_ns=5 * US)
            tg += rng.randint(250, 430) * US
        g1 = tg + 44 * MS
    sim.guest(cd, f"{part}/guest-check-3", c["vm"], ["check", "0", str(PAGES), "2"], g0, g1,
              f"CHECK first=0 pages={PAGES} gen=2 bad=0 first_bad=-1\n")
    t = probe.exch(g1 + 3 * MS, "readback m 2", [f"READBACK name=m gen=2 pages={PAGES} bad=0 first_bad=-1"],
                   took=530 * US)
    _write_phase(cd, part, "operation", xo, lt)
    probe.write(cd, f"{part}/probe", PROBE, "dom0", 0, c["mono0"], t + 8 * MS)
    _window_xid(cd, part, c)
    cd.cmd(f"{part}/nodes-online", ["cat", "/sys/devices/system/node/online"], "dom0", 0, "0\n" if one_node else "0-1\n",
           "", c["mono0"] - 40 * MS, c["mono0"] - 39 * MS)
    cd.cmd(f"{part}/swaps", ["cat", "/proc/swaps"], "dom0", 0,
           txt.proc_swaps([("/swapfile", False, 2097148, 0, -2)]), "",
           c["mono0"] - 38 * MS, c["mono0"] - 37 * MS)
    return {"op_x": xo, "setup_mfn": {FIRST_GFN + p: f for p, f in frames.items()}}


def _truncate(cd: CaseDir) -> None:
    part = "truncate"
    rng = random.Random(0x5051)
    clk = sim.Clocks(-1_870_412, 11_482_337_190)
    frames = sim.Frames(rng, (0x210000, 0xE40000))
    mono0 = 3_164_900_000_000
    x = xt.XenTrace(8, clk.xen(mono0 + 3 * MS))
    lt = tf.TraceText(8)              # R6-R96 (qa round 6): lab.Phase saves both halves, as live S05-final shows
    dom, pages, slot_id, va = 9, 16, 2, 0x7F9D02BE0000
    task = ("lend-probe", 3561)
    lend = sim.Lending(x, lt, clk, dom=dom, lease=15, window=7, server=0, first_gfn=FIRST_GFN, nr=WINDOW_NR,
                       seq0=5)
    _window_xid(cd, part, {"vm": "lend-tmp", "dom": dom, "mono0": mono0})
    probe = sim.Session()
    t = probe.exch(mono0 + 6 * MS, f"restrict {dom}", [f"RESTRICT dom={dom} result=ok"]) + 300 * US
    probe.send(t, f"open {dom} {FIRST_GFN:#x} {WINDOW_NR}")
    t = lend.open(t + 40 * US, task, 3, 2)
    t = probe.recv(t + 30 * US, f"OPEN dom={dom} first_gfn={FIRST_GFN:#x} nr={WINDOW_NR} result=ok fd=4") + 250 * US
    t = probe.exch(t, f"memfd t {pages}", [f"MEMFD name=t pages={pages} result=ok"]) + 200 * US
    t = probe.exch(t, "mmap t rw", ["MMAP name=t prot=rw result=ok"]) + 200 * US
    slot = lend.add_slot(slot_id, 10, FIRST_GFN, pages, va, True)
    t = probe.exch(t, f"slot-add {slot_id} t {FIRST_GFN:#x} {pages} rw",
                   [f"SLOT op=add slot={slot_id} gfn={FIRST_GFN:#x} nr={pages} prot=rw result=ok"], took=240 * US)
    t = probe.exch(t + 200 * US, "pattern t 3", [f"PATTERN name=t gen=3 pages={pages} result=ok"], took=150 * US)
    c0 = t + 2 * MS
    tg = t + 170 * MS                 # the guest reads the slot once (`check 0 16 3`)
    for p in range(pages):
        tg, _ = lend.fault(tg, gfn=FIRST_GFN + p, vcpu=0, bpcpu=6, frame=frames.new())
        tg += rng.randint(240, 400) * US
    # R6-R9 (qa round 6): collect's record of that read (lendqa/collectors/memory.py, truncate/guest-check)
    sim.guest(cd, f"{part}/guest-check", "lend-tmp", ["check", "0", str(pages), "3"], c0, tg + 41 * MS,
              f"CHECK first=0 pages={pages} gen=3 bad=0 first_bad=-1\n")
    t = tg + 60 * MS
    probe.send(t, "truncate t 0")
    t = lend.callback(t + 40 * US, task, 3, 2, slot, start=va, end=va + pages * PAGE, event=tf.MMU_NOTIFY_CLEAR)
    t = probe.recv(t + 70 * US, "TRUNCATE name=t pages=0 result=ok") + 3 * MS
    g0 = t
    tw = g0 + 166 * MS
    # beyond the end of the file: hmm_range_fault() gets SIGBUS, privcmd replies FAIL, Xen crashes dom 9
    tw, _ = lend.fault(tw, gfn=FIRST_GFN, vcpu=0, bpcpu=6, write=True, rc=-14, resolve_ns=4 * US)
    t_close = lend.teardown(tw + 31 * MS, 2, xt.CLOSE_BORROWER, dying=True)   # the toolstack destroys it
    g1 = tw + 52 * MS
    sim.guest(cd, f"{part}/guest-write", "lend-tmp", ["write", "0", "4"], g0, g1, "", rc=255)
    # the file lost its pages: readback counts every page of the buffer and reads the lost ones as zeroes
    t = probe.exch(max(g1, t_close) + 4 * MS, "readback t 3",
                   [f"READBACK name=t gen=3 pages={pages} bad={pages} first_bad=0"])
    probe.write(cd, f"{part}/probe", PROBE, "dom0", 0, mono0, t + 6 * MS)
    cd.cmd(f"{part}/xl-dmesg", ["xl", "dmesg"], "dom0", 0,
           txt.crash_excerpt(clk.xen(tw - 1 * US), dom, 0, 6, FIRST_GFN, "w", 0x401D2E, 0x7FFD9B2E1468), "",
           t + 9 * MS, t + 21 * MS)
    cd.file(f"{part}/xen-trace.bin", x.encode())
    cd.file(f"{part}/linux-trace.txt", lt.render())
    cd.file(f"{part}/linux-trace-clock.txt", tf.trace_clock_text("global"))


def generate(fixtures: Path) -> None:
    root = fixtures / "positive" / CASE / "basic"
    if root.exists():
        shutil.rmtree(root)
    cd = CaseDir(root, CASE, FLAGS, ARGV)
    cd.expect({"slot": SLOT, "window_first_gfn": FIRST_GFN, "pages": PAGES})
    for vm, t0 in (("gpu-a", 3_100_000_000_000), ("lend-numa", 1_941_000_000_000), ("lend-tmp", 3_163_000_000_000)):
        sim.borrower_facts(cd, vm, t0)
    po = _pageout(cd)
    mp = _move_pages(cd)
    _truncate(cd)

    lt: tf.TraceText = po["lt"]
    op_x: xt.XenTrace = po["op_x"]
    op_resolves = [e for e in lt.entries[po["setup_entries"]:] if e.text.startswith("privcmd_lend_resolve:")]
    victim = op_resolves[22]

    def other_generation(d: Path):
        entries = [dataclasses.replace(e, text=e.text.replace(" gen=9 ", " gen=10 ")) if e is victim else e
                   for e in lt.entries]
        (d / "private/pageout/operation/linux-trace.txt").write_text(lt.render(entries))

    def empty_trace(d: Path):
        (d / "private/pageout/operation/xen-trace.bin").write_bytes(b"")

    def unchanged_frames(x: xt.XenTrace, setup_mfn: dict, rel: str):
        """the operation trace with every LEND_MAP carrying the frame its GFN had in setup"""
        def mutate(d: Path):
            recs = []
            for r in x.recs:
                if r.event == xt.LEND_MAP:
                    words = list(r.words)
                    words[3:5] = xt.lohi(setup_mfn[r.tags["gfn"]])
                    r = dataclasses.replace(r, words=words)
                recs.append(r)
            (d / "private" / rel).write_bytes(x.encode(recs))
        return mutate

    same_frames = unchanged_frames(op_x, po["setup_mfn"], "pageout/operation/xen-trace.bin")

    make_negative(fixtures, CASE, "basic", "slot-generation",
                  "pageout operation: the 23rd privcmd_lend_resolve of the operation phase carries gen=10, "
                  "not the slot's gen=9", ["same-slot-generation"], other_generation)
    make_negative(fixtures, CASE, "basic", "empty-trace", "pageout operation: xen-trace.bin is empty while the operation's "
                  "Linux trace shows its revokes and faults: a capture gap (R6-R53)", ["trace-covers-operation"], empty_trace)

    def stdout(obs: str, text: str):
        return lambda d: (d / f"private/{obs}.stdout").write_text(text)

    def last_readback_no_pages(d: Path):
        path = d / "private/pageout/probe.session.tsv"
        head, tail = path.read_text().rsplit(f"READBACK name=m gen=2 pages={PAGES} bad=0 first_bad=-1", 1)
        path.write_text(head + "READBACK name=m gen=2 pages=0 bad=0 first_bad=-1" + tail)

    make_negative(fixtures, CASE, "basic", "borrower-virtio-gpu",
                  "borrowers/gpu-a/cmdline: the pageout borrower boots without module_blacklist=virtio_gpu",
                  ["borrower-no-virtio-gpu"],
                  stdout("borrowers/gpu-a/cmdline", sim.QUBES_CMDLINE.replace(" module_blacklist=virtio_gpu", "")))
    make_negative(fixtures, CASE, "basic", "no-post-move-check",
                  "move-pages: guest-check-3 printed no CHECK record (only the lender's READBACKs are left)",
                  ["bytes-roundtrip"], stdout("move-pages/guest-check-3", ""))
    make_negative(fixtures, CASE, "basic", "post-move-check-lender-gen",
                  "move-pages: guest-check-3 checked the lender's generation 1, not the guest-written 2",
                  ["bytes-roundtrip"],
                  stdout("move-pages/guest-check-3", f"CHECK first=0 pages={PAGES} gen=1 bad=0 first_bad=-1\n"))
    make_negative(fixtures, CASE, "basic", "readback-zero-pages",
                  "pageout: the READBACK after the pageout reports pages=0 bad=0", ["bytes-roundtrip"],
                  last_readback_no_pages)
    make_negative(fixtures, CASE, "basic", "truncated-check-record",
                  "pageout: guest-check-2's CHECK line is cut off after `first_b`", ["bytes-roundtrip"],
                  stdout("pageout/guest-check-2", f"CHECK first=0 pages={PAGES} gen=2 bad=0 first_b\n"))
    make_negative(fixtures, CASE, "basic", "no-changed-frame",
                  "pageout operation: every LEND_MAP carries the frame its GFN had in setup",
                  ["changed-frame"], same_frames)

    def unrevoked(d: Path):
        """sweep (qa round 4): the revoke epochs of the slot's upper 32 GFNs are gone; those pages still fault in."""
        gone = {r.tags["epoch"] for r in op_x.recs if r.event == xt.LEND_REVOKE_BEGIN
                and (r.words[3] | r.words[4] << 32) >= FIRST_GFN + PAGES // 2}
        if len(gone) != PAGES // 2:
            raise SystemExit(f"S05 pageout: {len(gone)} revoke epochs in the slot's upper half")
        revoke = (xt.LEND_REVOKE_BEGIN, xt.LEND_LEAF_CLEAR, xt.LEND_FLUSH_DONE, xt.LEND_REF_PUT, xt.LEND_REVOKE_END)
        recs = [r for r in op_x.recs if not (r.event in revoke and r.tags.get("epoch") in gone)]
        (d / "private/pageout/operation/xen-trace.bin").write_bytes(op_x.encode(recs))
        # R6-R53 (qa round 6): privcmd revoked none of them either, so this is a product result, not a capture gap
        (d / "private/pageout/operation/linux-trace.txt").write_text(lt.render(
            [e for e in lt.entries if not (e.text.startswith("privcmd_lend_revoke:") and e.tags.get("epoch") in gone)]))

    make_negative(fixtures, CASE, "basic", "refault-unrevoked",
                  "pageout operation: neither Xen's trace nor privcmd's has a revoke of the slot's upper 32 GFNs, while "
                  "those pages fault and are mapped again", ["refault"], unrevoked,
                  files=["private/pageout/operation/xen-trace.bin", "private/pageout/operation/linux-trace.txt"])

    def record(obs: str, change):
        def mutate(d: Path):
            path = d / "private" / f"{obs}.cmd.json"
            rec = json.loads(path.read_text())
            change(rec)
            path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
        return mutate

    def later(delta: int):
        def change(rec: dict):
            for key in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"):
                rec[key] += delta
        return change

    def reopened(d: Path):
        """the operation trace with a LEND_OPEN of the part's window (dom 7, lease 14) before its first record"""
        first = min(op_x.recs, key=lambda r: r.ns)
        extra = xt.Rec(first.cpu, first.ns - 1, xt.LEND_OPEN, [7, 14, *xt.lohi(FIRST_GFN), WINDOW_NR])
        (d / "private/pageout/operation/xen-trace.bin").write_bytes(op_x.encode(op_x.recs + [extra]))

    # D2 (qa round 5): each binding that no ablated variant of the positive isolates, shown by one defect
    make_negative(fixtures, CASE, "basic", "borrower-facts-late",
                  "borrowers/gpu-a/cmdline was read after the last lend-guest run in gpu-a: it describes no domain the "
                  "case lent to", ["borrower-no-virtio-gpu"],
                  record("borrowers/gpu-a/cmdline", later(2_100 * MS)))
    make_negative(fixtures, CASE, "basic", "guest-other-qube",
                  "pageout/guest-fill-2 ran in lend-numa, not in the part's borrower gpu-a", ["bytes-roundtrip"],
                  record("pageout/guest-fill-2", lambda rec: rec.update(where="vm:lend-numa")))
    make_negative(fixtures, CASE, "basic", "guest-outside-session",
                  "truncate/guest-write, the write whose crash the borrower took, returned 1.9 ms after the truncate "
                  "probe session ended and before xl dmesg (R5 D3, qa round 6: the other guest records lie between the "
                  "session's own lines)", ["truncate-fails-closed"],
                  record("truncate/guest-write", lambda rec: rec.update(t1_mono_ns=rec["t1_mono_ns"] + 12 * MS,
                                                                         t1_real_ns=rec["t1_real_ns"] + 12 * MS)))
    make_negative(fixtures, CASE, "basic", "operation-reopened",
                  "pageout operation: the Xen trace holds a LEND_OPEN of the window that the setup phase opened",
                  ["same-slot-generation"], reopened)

    # L6 (diag5): the same run on a host with one NUMA node, where the move fails with ENODEV
    one_root = fixtures / "positive" / CASE / "one-node"
    if one_root.exists():
        shutil.rmtree(one_root)
    one = CaseDir(one_root, CASE, FLAGS, ARGV)
    one.expect({"slot": SLOT, "window_first_gfn": FIRST_GFN, "pages": PAGES})
    for vm, t0 in (("gpu-a", 3_100_000_000_000), ("lend-numa", 1_941_000_000_000), ("lend-tmp", 3_163_000_000_000)):
        sim.borrower_facts(one, vm, t0)
    _pageout(one, cleared=True)
    _move_pages(one, one_node=True, cleared=True)
    _truncate(one)
    (one.root / "POSITIVE.json").write_text(json.dumps({"not_applicable": ["move-distinct-nodes"]}, indent=1) + "\n")

    def lost_records(d: Path):
        """T1: a TRC_LOST_RECORDS record (lost count, domain, vCPU, first TSC) after the trace's first record"""
        setup = po["setup_x"]
        start = min(setup.recs, key=lambda r: r.ns)
        lost = xt.Rec(start.cpu, start.ns + 1, xt.TRC_LOST_RECORDS, [37, 0, 0, 0])
        (d / "private/pageout/setup/xen-trace.bin").write_bytes(setup.encode(setup.recs + [lost]))

    def overrun(d: Path):
        rel = "private/pageout/operation/linux-trace.txt"
        (d / rel.replace(".txt", "-stats.txt")).write_text(tf.stats_text((d / rel).read_text(), overrun={3: 1834}))

    def edit_probe(old: str, new: str):
        def mutate(d: Path):
            path = d / "private/move-pages/probe.session.tsv"
            text = path.read_text()
            if text.count(old) != 1:
                raise SystemExit(f"S05 one-node move-pages/probe.session.tsv: expected one {old!r}")
            path.write_text(text.replace(old, new))
        return mutate

    make_negative(fixtures, CASE, "basic", "xen-lost-records",
                  "pageout setup: xentrace wrote a lost-record record: Xen dropped 37 trace records", ["trace-nonempty"],
                  lost_records)
    make_negative(fixtures, CASE, "basic", "linux-overrun",
                  "pageout operation: CPU 3's tracefs ring buffer overwrote 1834 events (overrun)", ["refault"], overrun)
    make_negative(fixtures, CASE, "one-node", "enodev-two-nodes",
                  "move-pages: the move got ENODEV although nodes-online lists two nodes", ["move-distinct-nodes"],
                  lambda d: (d / "private/move-pages/nodes-online.stdout").write_text("0-1\n"))
    make_negative(fixtures, CASE, "one-node", "one-node-move-einval",
                  "move-pages: on the one-node host the move failed with EINVAL, not ENODEV", ["move-distinct-nodes"],
                  edit_probe("errno=ENODEV", "errno=EINVAL"))
    make_negative(fixtures, CASE, "basic", "move-frames-unchanged",
                  "move-pages operation: every LEND_MAP carries the frame its GFN had in setup", ["changed-frame"],
                  unchanged_frames(mp["op_x"], mp["setup_mfn"], "move-pages/operation/xen-trace.bin"))

    # R6-B1 (qa round 6): the guest's reads, writes and re-faults after the page-out, in the slot (expect.json slot)
    def check_before_pageout(d: Path):
        """guest-check-2's record ends 1 ms before the probe's PAGEOUT line"""
        session = (d / "private/pageout/probe.session.tsv").read_text().splitlines()
        mark = next(int(line.split("\t")[0]) for line in session if line.split("\t")[2].startswith("PAGEOUT "))
        path = d / "private/pageout/guest-check-2.cmd.json"
        rec = json.loads(path.read_text())
        shift = mark - 1 * MS - rec["t1_mono_ns"]
        for key in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"):
            rec[key] += shift
        path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")

    make_negative(fixtures, CASE, "basic", "post-check-before-pageout",
                  "pageout/guest-check-2: the guest's check after the page-out ran before it, ending 1 ms before the "
                  "probe's PAGEOUT line", ["bytes-roundtrip"], check_before_pageout)

    def refault_before_revoke(d: Path):
        """the guest's faults and maps of the operation, re-timed in their order to before the page-out's first revoke
        ended: the operation's trace opens with that revoke's REVOKE_BEGIN, so they go between it and its REVOKE_END, each
        at a time of its own, a map after its fault. R6-R52 (qa round 6): and by Xen's window lock before that revoke:
        each map carries the epoch before the revoke's (epoch_lo)"""
        first = min((r for r in op_x.recs if r.event == xt.LEND_REVOKE_BEGIN), key=lambda r: r.ns)
        before = ((first.words[1] | first.words[2] << 32) - 1) & 0xFFFFFFFF
        begin = first.ns
        first_end = min(r.ns for r in op_x.recs if r.event == xt.LEND_REVOKE_END)
        last_end = max(r.ns for r in op_x.recs if r.event == xt.LEND_REVOKE_END)
        start = begin
        late = sorted((r for r in op_x.recs if r.ns > last_end
                       and r.event in (xt.LEND_FAULT, xt.LEND_FAULT_DONE, xt.LEND_MAP)), key=lambda r: r.ns)
        step = (first_end - begin) // (len(late) + 1)
        if step < 2:
            raise SystemExit(f"refault-before-revoke: no room for {len(late)} records before the first revoke ended")
        moving = {id(r) for r in late}
        taken = {(r.cpu, r.ns) for r in op_x.recs if id(r) not in moving}
        moved = {}
        for i, r in enumerate(late):          # each at the next nanosecond its pCPU has free
            ns = start + (i + 1) * step
            while (r.cpu, ns) in taken:
                ns += 1
            taken.add((r.cpu, ns))
            moved[id(r)] = ns
        recs = [dataclasses.replace(r, ns=moved[id(r)],
                                    words=[*r.words[:6], before] if r.event == xt.LEND_MAP else r.words)
                if id(r) in moved else r for r in op_x.recs]
        (d / "private/pageout/operation/xen-trace.bin").write_bytes(op_x.encode(recs))

    make_negative(fixtures, CASE, "basic", "refault-before-revoke",
                  "pageout operation: Xen faulted and mapped the slot's GFNs before the page-out's first revoke ended and "
                  "never after the revokes: no re-fault after the page-out", ["refault"], refault_before_revoke)

    def changed_outside_slot(d: Path):
        """every GFN of the slot keeps its setup frame (as in no-changed-frame), while GFN 7 above the slot, in the
        window, is mapped to one frame in setup and to another in the operation"""
        gfn = FIRST_GFN + PAGES + 7
        same = [dataclasses.replace(r, words=[*r.words[:3], *xt.lohi(po["setup_mfn"][r.tags["gfn"]]), *r.words[5:]])
                if r.event == xt.LEND_MAP else r for r in op_x.recs]
        for phase, x, recs, frame in (("setup", po["setup_x"], po["setup_x"].recs, 0xE3F001),
                                      ("operation", op_x, same, 0xE3F002)):
            mapped = next(r for r in recs if r.event == xt.LEND_MAP)
            extra = dataclasses.replace(mapped, ns=mapped.ns + 1_000, tags={**mapped.tags, "gfn": gfn},
                                        words=[mapped.words[0], *xt.lohi(gfn), *xt.lohi(frame), *mapped.words[5:]])
            (d / f"private/pageout/{phase}/xen-trace.bin").write_bytes(x.encode(recs + [extra]))

    make_negative(fixtures, CASE, "basic", "changed-frame-outside-slot",
                  "pageout: every GFN of the slot keeps its setup frame; only GFN 7 above the slot, in the window, is "
                  "mapped to another frame", ["changed-frame"], changed_outside_slot,
                  files=["private/pageout/operation/xen-trace.bin", "private/pageout/setup/xen-trace.bin"])

    def no_slot_resolve(d: Path):
        """the operation's privcmd_lend_resolve events of the slot's GFNs removed"""
        slot = range(FIRST_GFN, FIRST_GFN + PAGES)
        entries = [e for i, e in enumerate(lt.entries) if not (
            i >= po["setup_entries"] and e.text.startswith("privcmd_lend_resolve:")
            and int(re.search(r"\bgfn=(0x[0-9a-f]+)", e.text)[1], 16) in slot)]
        (d / "private/pageout/operation/linux-trace.txt").write_text(lt.render(entries))

    make_negative(fixtures, CASE, "basic", "operation-no-slot-resolve",
                  "pageout operation: privcmd resolved none of the slot's GFNs after the page-out (no privcmd_lend_resolve "
                  "of the slot in the operation's trace)", ["refault", "same-slot-generation"], no_slot_resolve)

    # R6-B2 (qa round 6): guest-check-1, read through the case data, of the lender's PATTERN generation
    def without_check_1(d: Path):
        for suffix in (".cmd.json", ".stderr", ".stdout"):
            (d / f"private/pageout/guest-check-1{suffix}").unlink()

    make_negative(fixtures, CASE, "basic", "no-guest-check-1",
                  "pageout: no guest-check-1 record: the guest's first check of the lender's pattern is missing",
                  ["bytes-roundtrip"], without_check_1,
                  files=[f"private/pageout/guest-check-1{suffix}" for suffix in (".cmd.json", ".stderr", ".stdout")])
    make_negative(fixtures, CASE, "basic", "guest-check-1-other-gen",
                  "pageout/guest-check-1: the guest's first check reports generation 2, not the lender's PATTERN "
                  "generation 1", ["bytes-roundtrip"],
                  lambda d: (d / "private/pageout/guest-check-1.stdout").write_text(
                      f"CHECK first=0 pages={PAGES} gen=2 bad=0 first_bad=-1\n"))

    # R6-R9 (qa round 6): the truncate part bound as R6-B7 binds S09's: one rw slot and the PATTERN before the guest's
    # check, which found every page; TRUNCATE to 0 pages after it; the borrower's crash line names the write fault
    def probe_line(old: str, new: str):
        def mutate(d: Path):
            path = d / "private/truncate/probe.session.tsv"
            text = path.read_text()
            assert text.count(f"\t{old}\n") == 1, old
            path.write_text(text.replace(f"\t{old}\n", f"\t{new}\n"))
        return mutate

    def crash_line(old: str, new: str):
        def mutate(d: Path):
            path = d / "private/truncate/xl-dmesg.stdout"
            text = path.read_text()
            assert text.count(old) == 1, old
            path.write_text(text.replace(old, new))
        return mutate

    slot_added = f"SLOT op=add slot=2 gfn={FIRST_GFN:#x} nr=16 prot=rw result=ok"
    make_negative(fixtures, CASE, "basic", "truncate-slot-failed",
                  "truncate/probe: the slot add failed (SLOT op=add result=error errno=EBUSY), so nothing was lent at the "
                  "GFN the guest wrote", ["truncate-fails-closed"],
                  probe_line(slot_added, slot_added.replace("result=ok", "result=error errno=EBUSY")))
    make_negative(fixtures, CASE, "basic", "truncate-check-bad",
                  "truncate/guest-check: the guest's check before the truncation found all 16 pages wrong (bad=16), so the "
                  "mapping did not work before the write", ["truncate-fails-closed"],
                  stdout("truncate/guest-check", "CHECK first=0 pages=16 gen=3 bad=16 first_bad=0\n"))
    make_negative(fixtures, CASE, "basic", "truncate-failed",
                  "truncate/probe: the truncation failed (TRUNCATE result=error errno=EPERM), so the memfd kept its pages",
                  ["truncate-fails-closed"],
                  probe_line("TRUNCATE name=t pages=0 result=ok", "TRUNCATE name=t pages=0 result=error errno=EPERM"))
    make_negative(fixtures, CASE, "basic", "truncate-crash-read",
                  "truncate/xl-dmesg: the borrower's crash line is for a read, not the guest's write",
                  ["truncate-fails-closed"], crash_line(" write: lender replied 0x2,", " read: lender replied 0x2,"))
    make_negative(fixtures, CASE, "basic", "truncate-crash-other-vcpu",
                  "truncate/xl-dmesg: the borrower's crash line names vCPU 1, not vCPU 0, whose write faulted",
                  ["truncate-fails-closed"], crash_line("d9v0 lent gpa", "d9v1 lent gpa"))

    # R6-R27 (qa round 6): the crash line's GPA and reply bindings, one negative each
    make_negative(fixtures, CASE, "basic", "truncate-crash-other-gfn",
                  "truncate/xl-dmesg: the borrower's crash line names a GPA in the next GFN, not in the GFN the guest wrote",
                  ["truncate-fails-closed"],
                  crash_line(f"lent gpa {FIRST_GFN << 12:#x} write", f"lent gpa {(FIRST_GFN + 1) << 12:#x} write"))
    make_negative(fixtures, CASE, "basic", "truncate-crash-other-reply",
                  "truncate/xl-dmesg: the borrower's crash line reports reply 0x0, not the FAIL (0x2) that the write fault's "
                  "LEND_FAULT_DONE traced", ["truncate-fails-closed"],
                  crash_line(" write: lender replied 0x2,", " write: lender replied 0x0,"))

    # R6-R53 (qa round 6): trace-covers-operation. The operation's last revoke chunk without its REVOKE_END is not whole
    # in the trace; and S05's live record, whose operation trace began after its revokes, is the gap the rule is from
    last_end = max((r for r in op_x.recs if r.event == xt.LEND_REVOKE_END), key=lambda r: r.ns)
    make_negative(fixtures, CASE, "basic", "revoke-end-not-traced",
                  f"pageout operation: xen-trace.bin lacks the REVOKE_END of epoch {last_end.tags['epoch']}, its last "
                  "revoke chunk, while the Linux trace shows that revoke: a capture gap (R6-R53)",
                  ["trace-covers-operation"], lambda d: (d / "private/pageout/operation/xen-trace.bin").write_bytes(
                      op_x.encode([r for r in op_x.recs if r is not last_end])))

    def live(d: Path) -> None:
        for p in list(d.iterdir()):
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
        shutil.copytree(LIVE, d, dirs_exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:   # the files the live record changes against basic
        dry = Path(tmp) / "dry"
        shutil.copytree(root, dry)
        live(dry)
        changed = changed_files_except_negative_json(root, dry)
    make_negative(fixtures, CASE, "basic", "live-amd2-trace-gap",
                  "S05's live record of run live-final-amd2-20261211T0701Z (collect at 8ee6ca6), as collect wrote it: the "
                  "pageout operation's Xen trace began after its 52 revokes (privcmd's epochs 65-116, rc 0; its first "
                  "LEND_MAP carries epoch_lo 116): a capture gap (R6-R53)", ["trace-covers-operation"], live, files=changed)

    # R6-R89 (qa round 6): a capture of pageout's chain that lost the window's privcmd_lend_window events and every
    # privcmd_lend_revoke, while Xen traced the window's LEND_OPEN and its chunks: dom0 still lent it
    snapshots = [f"private/pageout/{phase}/linux-trace.txt" for phase in ("setup", "operation")]

    def lost_window(d: Path) -> None:
        for rel in snapshots:
            path = d / rel
            path.write_text("".join(line for line in path.read_text().splitlines(keepends=True)
                                    if "privcmd_lend_window" not in line and "privcmd_lend_revoke" not in line))
    make_negative(fixtures, CASE, "basic", "chain-lost-window-and-revokes",
                  "pageout setup and operation: dom0's Linux snapshots lost the window's privcmd_lend_window events and "
                  "every privcmd_lend_revoke, while Xen's traces hold its LEND_OPEN and its 128 revoke chunks: a capture "
                  "gap of a window dom0 lent (R6-R89)", ["trace-covers-operation"], lost_window, files=snapshots)

    def write_other_generation(d: Path) -> None:
        """R5 D3 (qa round 6): the truncate sub-run's guest write ran lend-guest with another generation than collect's;
        its write to page 0 crashed the borrower as before, so every other record stays as it was"""
        path = d / "private/truncate/guest-write.cmd.json"
        rec = json.loads(path.read_text())
        if rec["argv"] != ["lend-guest", "write", "0", "4"]:
            raise SystemExit(f"{path}: not collect's lend-guest write 0 4")
        rec["argv"] = ["lend-guest", "write", "0", "5"]
        path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    make_negative(fixtures, CASE, "basic", "truncate-write-other-generation",
                  "truncate/guest-write ran lend-guest write 0 5, not collect's write 0 4; its write to page 0 crashed the "
                  "borrower as before", ["truncate-fails-closed"], write_other_generation,
                  files=["private/truncate/guest-write.cmd.json"])
