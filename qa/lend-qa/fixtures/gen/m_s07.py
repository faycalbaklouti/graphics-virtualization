"""S07 `--vcpus 4 --hot-pages 256 --rounds 1000 --deadline-ms 250 --trace-order` fixtures.

RAW-FORMAT.md section 4, S07. Borrower gpu-a (dom 7, lending server 1, 4 vCPUs on pCPUs 4-7) on
the AMD host. `refault`: lend-probe runs `rounds m 1000 punch` while `lend-guest run 0 256 4 3000`
writes and reads the 256 hot pages; each round punches the memfd, which privcmd sees as one
blockable callback over the 256 pages, revoked by one XEN_DMOP_lend_revoke over the span of
resident frames: one Xen epoch (BEGIN, LEAF_CLEAR, FLUSH_DONE, REF_PUT, END on one pCPU) and its
privcmd_lend_revoke. `no-service`: the same rounds by a forked helper while the slot owner is
stopped. `sweep`: one invalidation of a 1 GiB slot of which the guest had touched one page per
MiB: 1024 one-frame revokes. Every trace stops before the lending fd closes.

Round 2: the guest is a session record, as collect starts it, and its first OBS precedes the rounds
command; in `refault` thread 0 reads page 0 before it writes it, so privcmd's install path revokes the
read-only frame and lends it writable (one-frame revoke outside a callback). collect records the TSC
facts (dom0's CPU flags, Xen's `xl debug-keys s` line). `upgrade-preempted` is `basic` with the
hardirq claim of the next fault landing, on the kworker's pid, between that revoke and its resolve;
it does not happen in `basic`, which round 1 also accepts.

Round 3 (decision 5): Xen revokes one chunk under the window lock, so an epoch on two pCPUs is never a
continued revoke, and no trace record could tie it to one. Round 2's `continued-epoch` positive (epoch
300 continued on pCPU 6 after an unrelated dm_op entry there) is now the negative `cross-cpu-dm-op`.

Round 3b (decision 5, clarified): each chunk takes a new epoch and -ERESTART comes only between chunks, so a
continued revoke may run its next chunk, with its next epoch, on another pCPU. `sweep-two-pcpus` is `basic` with
every odd sweep epoch on pCPU 3 (it passes); negative `sweep-epoch-out-of-order` reorders one of them. Negative
`round-two-chunks` is the refault part generated again with round 730 revoked one frame per DMOP, so that round has
several chunks and epochs; it changes both traces of the part, consistently, and nothing else.
"""
from __future__ import annotations

import dataclasses
import gzip
import json
import random
import re
import shutil
import tempfile
from pathlib import Path

import m_sim as sim
import m_tracefs as tf
import m_xentrace as xt
from casedir import CaseDir, changed_files_except_negative_json, make_negative
from m_sim import MS, PAGE, US

CASE = "S07"
FLAGS = {"vcpus": 4, "hot_pages": 256, "rounds": 1000, "deadline_ms": 250, "trace_order": True}
ARGV = ["lend-qa", "S07", "collect", "--vcpus", "4", "--hot-pages", "256", "--rounds", "1000",
        "--deadline-ms", "250", "--trace-order"]
FIRST_GFN, WINDOW_NR, HOT, ROUNDS, VCPUS, RUN_MS = 0x140000, 262144, 256, 1000, 4, 3000
SWEEP_PAGES = 262144
PROBE_CPU, PROBE_PCPU = 2, 1
CPU_FLAGS = ("flags\t\t: fpu vme de pse tsc msr pae mce cx8 apic sep mtrr pge mca cmov pat pse36 clflush mmx fxsr "
             "sse sse2 ht syscall nx mmxext fxsr_opt pdpe1gb rdtscp lm constant_tsc rep_good nopl nonstop_tsc "
             "cpuid extd_apicid aperfmperf rapl pni pclmulqdq ssse3 fma cx16 sse4_1 sse4_2 movbe popcnt aes "
             "xsave avx f16c rdrand hypervisor lahf_lm cmp_legacy extapic cr8_legacy abm sse4a misalignsse "
             "3dnowprefetch osvw topoext perfctr_core ibpb ibrs stibp vmmcall fsgsbase bmi1 avx2 bmi2 erms "
             "rdseed adx clflushopt clwb sha_ni xsaveopt xsavec xgetbv1 avx512f avx512dq avx512bw avx512vl\n")
XEN_TSC_RELIABLE = "(XEN) [ 3520.391872] TSC marked as reliable, warp = 0 (count=2)\n(XEN) [ 3520.391877] No domains have emulated TSC\n"
CONTINUED_EPOCH, CONTINUED_PCPU = 300, 6
#: round 3b: the round whose callback ends 1.38 ms after its revoke (room for more DMOPs at the same end), and the
#: pCPU of every odd sweep epoch in sweep-two-pcpus
TWO_CHUNK_ROUND, SWEEP_ALT_PCPU = 730, 3
REFAULT = dict(seed=0x707, mono0=3_520_400_000_000, owner_pid=2917, helper_pid=None, va=0x7F5C3A000000, lease=44,
               window=27, gen=31, noise=True, upgrade=True)
NO_SERVICE = dict(seed=0x7071, mono0=3_580_900_000_000, owner_pid=2971, helper_pid=2988, va=0x7F0D92300000, lease=45,
                  window=28, gen=32, noise=False, upgrade=False)
#: R6-R54 (qa round 6): the one-page callbacks that shmem's per-folio truncation issues after each punch's whole-range
#: callback in positive/S07/folio-unmaps (the live S07 record has 8 to 11 a round), and the round whose punch stops a
#: page short in S07-folio-999-rounds
FOLIO_UNMAPS, SHORT_ROUND = 3, 640
TRC_PV_HYPERCALL_V2, HYPERVISOR_DM_OP = 0x0020100D, 41   # public/trace.h TRC_PV_ENTRY + 13; dm_op logs no argument


def _probe_setup(probe: sim.Session, lend: sim.Lending, task, t: int, pages: int, gen: int, va: int,
                 slot_pages: int | None = None) -> int:
    t = probe.exch(t, "restrict 7", ["RESTRICT dom=7 result=ok"]) + 300 * US
    probe.send(t, f"open 7 {FIRST_GFN:#x} {WINDOW_NR}")
    t = lend.open(t + 40 * US, task, PROBE_CPU, PROBE_PCPU)
    t = probe.recv(t + 30 * US, f"OPEN dom=7 first_gfn={FIRST_GFN:#x} nr={WINDOW_NR} result=ok fd=4") + 250 * US
    t = probe.exch(t, f"memfd m {pages}", [f"MEMFD name=m pages={pages} result=ok"]) + 200 * US
    t = probe.exch(t, "mmap m rw", ["MMAP name=m prot=rw result=ok"]) + 200 * US
    lent = pages if slot_pages is None else slot_pages      # a slot that lends part of the memfd
    lend.add_slot(1, gen, FIRST_GFN, lent, va, True)
    return probe.exch(t, f"slot-add 1 m {FIRST_GFN:#x} {lent} rw",
                      [f"SLOT op=add slot=1 gfn={FIRST_GFN:#x} nr={lent} prot=rw result=ok"], took=310 * US)


def _rounds_part(cd: CaseDir, part: str, *, seed: int, mono0: int, owner_pid: int, helper_pid: int | None,
                 va: int, lease: int, window: int, gen: int, noise: bool, upgrade: bool,
                 split_round: int | None = None, cb_ends: list[int] | None = None, folio_unmaps: int = 0,
                 short_round: int | None = None) -> dict:
    rng = random.Random(seed)
    clk = sim.Clocks(-1_870_412, 11_482_337_190)
    frames = sim.Frames(rng, (0x210000, 0xE40000))
    x = xt.XenTrace(8, clk.xen(mono0 + 2 * MS))
    lt = tf.TraceText(8)
    lend = sim.Lending(x, lt, clk, dom=7, lease=lease, window=window, server=1, first_gfn=FIRST_GFN,
                       nr=WINDOW_NR, seq0=1201)
    probe = sim.Session()
    owner = ("lend-probe", owner_pid)
    runner = ("lend-probe", helper_pid) if helper_pid else owner
    t = _probe_setup(probe, lend, owner, mono0 + 6 * MS, HOT, gen, va)
    slot = lend.slots[1]
    t = probe.exch(t + 200 * US, "pattern m 1", [f"PATTERN name=m gen=1 pages={HOT} result=ok"], took=1_300 * US)

    g0 = t + 2 * MS
    start = g0 + 158 * MS
    out: list[tuple[int, str]] = [(start + i * 40 * US, f"THREAD id={i} cpu={i} pinned=1") for i in range(VCPUS)]
    seq = [0] * VCPUS
    seen: dict[tuple[int, int], int] = {}

    def observe(when, thread, page, gen_):
        if seen.get((thread, page)) == gen_:
            return
        seen[(thread, page)] = gen_
        seq[thread] += rng.randint(1, 4)
        out.append((when, f"OBS thread={thread} cpu={thread} page={page} gen={gen_} seq={seq[thread]}"))

    # first pass: thread i faults its quarter of the hot pages (a visit writes word 504+t first)
    for j in range(HOT // VCPUS):
        for i in range(VCPUS):
            page = i * (HOT // VCPUS) + j
            frame, tw = frames.new(), start + 300 * US + j * 310 * US + i * 70 * US
            if upgrade and page == 0:   # a read first: lend_install revokes the read-only frame on the write
                tw, _ = lend.fault(tw - 30 * US, gfn=FIRST_GFN, vcpu=i, bpcpu=4 + i, write=False, frame=frame)
            tf_, _ = lend.fault(tw, gfn=FIRST_GFN + page, vcpu=i, bpcpu=4 + i, write=True, frame=frame)
            observe(tf_ + 2 * US, i, page, 1)
    t_first = start + 300 * US + (HOT // VCPUS) * 310 * US + 2 * MS
    for i in range(VCPUS):
        for k, page in enumerate(sorted(range(HOT), key=lambda p: (p - i * (HOT // VCPUS)) % HOT)):
            observe(t_first + i * 13 * US + k * 2 * US, i, page, 1)
    if noise:
        x.grant_map(2, clk.xen(t_first + 3 * MS), 7)
        x.grant_unmap(2, clk.xen(t_first + 3 * MS + 9 * US), 7)

    tr = t_first + 61 * MS
    cmd = f"rounds-helper m {ROUNDS} await" if helper_pid else f"rounds m {ROUNDS} punch await"
    probe.send(tr - 150 * US, cmd)
    cursor = [i * (HOT // VCPUS) for i in range(VCPUS)]
    max_ns, ends = 0, []
    for k in range(ROUNDS):
        cpu, pcpu = (PROBE_CPU, PROBE_PCPU) if (k // 173) % 2 == 0 else (6, 3)
        extra = 1_380 * US if k == TWO_CHUNK_ROUND else rng.randint(0, 25) * US
        if k == split_round:      # round 3b: privcmd revokes this round one frame per DMOP, ending when basic's did
            lend.max_span = 1
        punched = HOT - 1 if k == short_round else HOT     # R6-R54: short_round's punch stops a page short
        cb_end = lend.callback(tr + 31 * US, runner, cpu, pcpu, slot, start=va, end=va + punched * PAGE,
                               event=tf.MMU_NOTIFY_CLEAR, extra_ns=extra,
                               end_at=cb_ends[k] if k == split_round else None)
        lend.max_span = xt.LEND_CHUNK
        ends.append(cb_end)
        t_folio = cb_end
        for n in range(folio_unmaps):   # R6-R54 (qa round 6): shmem's per-folio truncation inside the same punch
            page = (k * 37 + n) % HOT
            t_folio = lend.callback(t_folio + 4 * US, runner, cpu, pcpu, slot, start=va + page * PAGE,
                                    end=va + (page + 1) * PAGE, event=tf.MMU_NOTIFY_CLEAR)
        written = cb_end + rng.randint(170, 260) * US
        elapsed = written - tr
        max_ns = max(max_ns, elapsed)
        if not helper_pid:
            probe.recv(written + 15 * US, f"ROUND name=m i={k} gen={k + 2} elapsed_ns={elapsed}")
        if k + 1 < ROUNDS:        # decision 8: the probe waits until collect relays the guest's refault
            probe.recv(written + 20 * US, f"AWAIT name=m gen={k + 2}")
        tf_ = written + 25 * US
        served = [k % VCPUS, (k + 1) % VCPUS] + ([(k + 2) % VCPUS] if k % 3 == 0 else [])
        seen_at = None
        for i in served:
            page = cursor[i]
            tf_, _ = lend.fault(tf_, gfn=FIRST_GFN + page, vcpu=i, bpcpu=4 + i, write=True, frame=frames.new())
            observe(tf_ + 2 * US, i, page, k + 2)
            seen_at = seen_at or tf_ + 2 * US
            cursor[i] = (page + 1) % HOT
            tf_ += rng.randint(30, 90) * US
        if k + 1 < ROUNDS:        # collect read the guest's first OBS line of the generation and answers
            probe.send(seen_at + 30 * US, f"resident {k + 2}")
        if noise and k == 455:
            for n in range(32):   # another qube (dom 5) balloons down 128 KiB meanwhile
                x.decrease_reservation(6, clk.xen(tf_ + 3 * US + n * 2 * US), 0x2C4F0 + n, 5)
        tr = tf_ + rng.randint(40, 120) * US
    done = (f"HELPER name=m owner_stopped=1 done={ROUNDS} max_ns={max_ns} result=ok" if helper_pid
            else f"ROUNDS name=m done={ROUNDS} max_ns={max_ns} result=ok")
    probe.recv(tr + 20 * US, done)
    g_end = start + RUN_MS * MS
    reads = sum(seq) * 37
    out.sort(key=lambda e: e[0])
    out.append((g_end + 40 * MS, f"RUN threads={VCPUS} reads={reads} writes={reads} stale=0"))
    argv = ["qvm-run", "-p", "-u", "root", "gpu-a", f"lend-guest run 0 {HOT} {VCPUS} {RUN_MS}"]
    cd.session(f"{part}/guest", argv, "vm:gpu-a", 0, [(ns, "out", line) for ns, line in out], g0, g_end + 45 * MS,
               compress=True)
    probe.write(cd, f"{part}/probe", ["lend-probe"], "dom0", 0, mono0, g_end + 60 * MS)
    cd.file(f"{part}/xen-trace.bin", x.encode(), compress=True)
    cd.file(f"{part}/linux-trace.txt", lt.render(), compress=True)
    cd.file(f"{part}/linux-trace-clock.txt", tf.trace_clock_text("global"))
    return {"x": x, "lt": lt, "first_obs": min(ns for ns, line in out if line.startswith("OBS ")), "cb_ends": ends,
            "epochs": lend.epoch}


#: R6-B6, R6-R55 (qa round 6): the pages the guest checks before the sweep: collect's default sweep_touch_pages, every
#: page of the slot
SWEEP_TOUCH = SWEEP_PAGES


def _sweep(cd: CaseDir, touch: int = SWEEP_TOUCH, slot_pages: int = SWEEP_PAGES, kcompactd_pages: int = 0) -> dict:
    rng = random.Random(0x7077)
    clk = sim.Clocks(-1_870_412, 11_482_337_190)
    frames = sim.Frames(rng, (0x210000, 0xE40000))
    mono0 = 3_640_100_000_000
    x = xt.XenTrace(8, clk.xen(mono0 + 2 * MS))
    lt = tf.TraceText(8)
    lend = sim.Lending(x, lt, clk, dom=7, lease=46, window=29, server=1, first_gfn=FIRST_GFN, nr=WINDOW_NR,
                       seq0=3)
    probe = sim.Session()
    task = ("lend-probe", 3060)
    va = 0x7F1B40000000
    t = _probe_setup(probe, lend, task, mono0 + 6 * MS, SWEEP_PAGES, 33, va, slot_pages)
    slot = lend.slots[1]
    t = probe.exch(t + 200 * US, "pattern m 1", [f"PATTERN name=m gen=1 pages={SWEEP_PAGES} result=ok"], took=1_900 * US)
    # R6-B6, R6-R55 (qa round 6): before the sweep the guest reads every page of the slot (sweep/guest, collect's
    # `lend-guest check 0 <sweep_touch_pages> 1`), so the sweep's 1024 chunks each clear and put 256 frames. Xen's
    # trace keeps one fault per chunk, and the slot's other pages are lent (privcmd's resident bitmap and Xen's leaves)
    # without fault records: no check reads them, and the fixture stays small. R6-R70 (qa round 6): the touch runs with
    # privcmd's per-fault tracepoints off, so the Linux trace has none of its faults
    g0 = t + 3 * MS
    tg = g0 + 177 * MS
    switches = ["privcmd_lend_fault", "privcmd_lend_invalidate_end", "privcmd_lend_invalidate_start", "privcmd_lend_reply",
                "privcmd_lend_resolve", "privcmd_lend_revoke", "privcmd_lend_window"]

    def events(off: bool) -> str:
        return "".join(f"/sys/kernel/tracing/events/xen_privcmd/{e}/enable:"
                       f"{0 if off and e in ('privcmd_lend_fault', 'privcmd_lend_resolve', 'privcmd_lend_reply') else 1}\n"
                       for e in switches)
    cd.cmd("sweep/touch-events-off", ["grep", "-H", ".", *(f"/sys/kernel/tracing/events/xen_privcmd/{e}/enable"
                                                            for e in switches)], "dom0", 0, events(True), "",
           g0 - 2 * MS, g0 - 1 * MS)
    linux, lend.lt = lend.lt, None
    # R6-R79 (qa round 6): a touch of fewer pages than the slot, as the live S07-final's context ran it (64), faults in
    # and lends only those pages, one fault each, so the sweep's one callback revokes them as one span
    step = 256 if touch == SWEEP_PAGES else 1
    for k in range(touch // step):
        tg, _ = lend.fault(tg, gfn=FIRST_GFN + step * k, vcpu=k % VCPUS, bpcpu=4 + k % VCPUS, frame=frames.new())
        tg += rng.randint(60, 140) * US
    lend.lt = linux
    for i in range(touch):
        slot.resident.setdefault(i, False)
        lend.leaves.setdefault(slot.gfn + i, frames.new())
    sim.guest(cd, "sweep/guest", "gpu-a", ["check", "0", str(touch), "1"], g0, tg + 35 * MS,
              f"CHECK first=0 pages={touch} gen=1 bad=0 first_bad=-1\n")
    cd.cmd("sweep/touch-events-on", ["grep", "-H", ".", *(f"/sys/kernel/tracing/events/xen_privcmd/{e}/enable"
                                                           for e in switches)], "dom0", 0, events(False), "",
           tg + 36 * MS, tg + 37 * MS)
    if kcompactd_pages:
        tk = g0 + 300 * MS
        kbase = 0x3b9ab
        for ki in range(kcompactd_pages):
            off = kbase + ki
            tk = lend.callback(tk + 5 * US, ("kcompactd0", 76), 1, 2, slot, start=va + off * PAGE,
                               end=va + (off + 1) * PAGE, event=tf.MMU_NOTIFY_CLEAR)
        tg = max(tg, g0 + 6_500 * MS)
    t0 = probe.send(tg + 40 * MS, "sweep m")
    t = lend.callback(t0 + 38 * US, task, PROBE_CPU, PROBE_PCPU, slot, start=va, end=va + SWEEP_PAGES * PAGE,
                      event=tf.MMU_NOTIFY_CLEAR)
    probe.recv(t + 21 * US, f"SWEEP name=m pages={SWEEP_PAGES} elapsed_ns={t + 9 * US - t0} result=ok")
    probe.write(cd, "sweep/probe", ["lend-probe"], "dom0", 0, mono0, t + 30 * MS)
    cd.file("sweep/xen-trace.bin", x.encode(), compress=True)
    cd.file("sweep/linux-trace.txt", lt.render(), compress=True)
    cd.file("sweep/linux-trace-clock.txt", tf.trace_clock_text("global"))
    return {"x": x, "lt": lt}


def generate(fixtures: Path) -> None:
    root = fixtures / "positive" / CASE / "basic"
    cd = CaseDir(root, CASE, FLAGS, ARGV)
    cd.expect({})
    tsc0 = 3_520_391_000_000
    cd.cmd("tsc-cpu-flags", ["grep", "-m1", "^flags", "/proc/cpuinfo"], "dom0", 0, CPU_FLAGS, "", tsc0, tsc0 + 2 * MS)
    cd.cmd("tsc-xen-keys", ["xl", "debug-keys", "s"], "dom0", 0, "", "", tsc0 + 3 * MS, tsc0 + 9 * MS)
    cd.cmd("tsc-xen-dmesg", ["xl", "dmesg"], "dom0", 0, XEN_TSC_RELIABLE, "", tsc0 + 10 * MS, tsc0 + 14 * MS)
    sim.borrower_facts(cd, "gpu-a", tsc0 - 2_000 * MS)
    # `xl domid gpu-a`, which collect runs for the window before the TSC records and the parts (D2, qa round 5)
    cd.cmd("window-xid", ["xl", "domid", "gpu-a"], "dom0", 0, "7\n", "", tsc0 - 1_000 * MS, tsc0 - 999 * MS)
    ref = _rounds_part(cd, "refault", **REFAULT)
    nos = _rounds_part(cd, "no-service", **NO_SERVICE)
    sweep = _sweep(cd)
    sweep_x = sweep["x"]
    x: xt.XenTrace = ref["x"]
    lt: tf.TraceText = ref["lt"]
    xen_path = "private/refault/xen-trace.bin.gz"
    linux_path = "private/refault/linux-trace.txt.gz"
    stats_path = "private/refault/linux-trace-stats.txt"

    def xen_with(recs):
        return lambda d: (d / xen_path).write_bytes(sim.gz(x.encode(recs)))

    def linux_with(entries):
        return lambda d: (d / linux_path).write_bytes(sim.gz(lt.render(entries)))

    def swapped(epoch: int, a_step: str, b_step: str, recs: list[xt.Rec] | None = None):
        """The records of steps a and b of one epoch trade places (their times stay)."""
        recs = x.recs if recs is None else recs
        a, b = ([r for r in recs if r.tags.get("epoch") == epoch and r.tags.get("step") == step][0]
                for step in (a_step, b_step))
        out = []
        for r in recs:
            if r is a:
                r = dataclasses.replace(r, event=b.event, words=b.words, tags=b.tags)
            elif r is b:
                r = dataclasses.replace(r, event=a.event, words=a.words, tags=a.tags)
            out.append(r)
        return out

    def revoke_line(epoch: int):
        return next(e for e in lt.entries if e.text.startswith("privcmd_lend_revoke:") and e.tags.get("epoch") == epoch)

    def deadline(d: Path):
        cb = revoke_line(17).tags["cb"]
        start = next(e for e in lt.entries if e.tags.get("cb") == cb and e.tags.get("step") == "start")
        end = next(e for e in lt.entries if e.tags.get("cb") == cb and e.tags.get("step") == "end")
        shift = start.ns + 251_000_400 - end.ns
        entries = [dataclasses.replace(e, ns=e.ns + shift) if e.ns >= end.ns else e for e in lt.entries]
        (d / linux_path).write_bytes(sim.gz(lt.render(entries)))

    def without_obs(path: Path) -> None:
        text = gzip.decompress(path.read_bytes()).decode()
        path.write_bytes(sim.gz("".join(line for line in text.splitlines(keepends=True) if not line.startswith("OBS "))))

    def round_epoch(epoch: int) -> int:
        """F1 (qa round 4): an epoch that a round's revoke names (its privcmd_lend_revoke runs inside a callback)."""
        if revoke_line(epoch).tags.get("cb") is None:
            raise SystemExit(f"S07: refault epoch {epoch} is not a round's")
        return epoch

    def dropped(recs: list[xt.Rec], epoch: int, *steps: str) -> list[xt.Rec]:
        out = [r for r in recs if not (r.tags.get("epoch") == epoch and r.tags.get("step") in steps)]
        if len(recs) - len(out) != len(steps):
            raise SystemExit(f"S07: epoch {epoch} lacks a record of {steps}")
        return out

    def reworded(recs: list[xt.Rec], epoch: int, step: str, change) -> list[xt.Rec]:
        """One record's data words changed; its time and pCPU stay."""
        return [dataclasses.replace(r, words=change(list(r.words)))
                if r.tags.get("epoch") == epoch and r.tags.get("step") == step else r for r in recs]

    def split_put(recs: list[xt.Rec], epoch: int) -> list[xt.Rec]:
        """The epoch's REF_PUT recorded as two records that put its frames between them."""
        out = []
        for r in recs:
            if r.tags.get("epoch") == epoch and r.tags.get("step") == "refput":
                if r.words[-1] < 2:
                    raise SystemExit(f"S07: epoch {epoch} puts {r.words[-1]} frames, cannot split")
                half = r.words[-1] // 2
                out += [dataclasses.replace(r, words=[*r.words[:-1], half]),
                        dataclasses.replace(r, ns=r.ns + 50, words=[*r.words[:-1], r.words[-1] - half])]
            else:
                out.append(r)
        return out

    def leaf_past_chunk(recs: list[xt.Rec], epoch: int) -> list[xt.Rec]:
        """The epoch's LEAF_CLEAR names first_gfn + nr, the GFN just past its chunk."""
        begin = next(r for r in recs if r.tags.get("epoch") == epoch and r.tags.get("step") == "begin")
        past = (begin.words[3] | begin.words[4] << 32) + begin.words[5]
        return reworded(recs, epoch, "leaf", lambda w: [*w[:3], *xt.lohi(past)])

    first_gfn_77 = revoke_line(77).text.split("first_gfn=")[1].split()[0]
    moved_gfn = f"{int(first_gfn_77, 16) + 0x100:#x}"
    negatives = [
        ("missing-flush", "refault: the FLUSH_DONE of epoch 417 is removed from xen-trace.bin",
         ["xen-epoch-order"], xen_with([r for r in x.recs if r not in x.find(epoch=417, step="flush")])),
        ("shuffled", "refault: epoch 234's LEAF_CLEAR is recorded after its FLUSH_DONE",
         ["xen-epoch-order"], xen_with(swapped(234, "leaf", "flush"))),
        ("refput-before-flush", "refault: epoch 641's REF_PUT is recorded before its FLUSH_DONE",
         ["xen-epoch-order"], xen_with(swapped(641, "flush", "refput"))),
        ("no-linux-revoke-done", "refault: the privcmd_lend_revoke of epoch 512 is removed",
         ["linux-link"], linux_with([e for e in lt.entries if e is not revoke_line(512)])),
        ("window-mismatch",
         f"refault: epoch 77's privcmd_lend_revoke names first_gfn={moved_gfn} instead of {first_gfn_77}, so the Xen trace "
         "has no chunk of that epoch and range: a capture gap (R6-R53)", ["trace-covers-operation"],
         linux_with([dataclasses.replace(e, text=e.text.replace(f"first_gfn={first_gfn_77} ", f"first_gfn={moved_gfn} "))
                     if e is revoke_line(77) else e for e in lt.entries])),
        ("missing-epoch", "refault: every record of epoch 500 is removed from xen-trace.bin, while the Linux trace shows "
         "its revoke: a capture gap (R6-R53)", ["trace-covers-operation"], xen_with([r for r in x.recs if r.tags.get("epoch") != 500])),
        ("deadline", "refault: the callback that revoked epoch 17 lasts 251 ms (later Linux events shift with it)",
         ["callback-deadline"], deadline),
        ("empty-trace", "refault: xen-trace.bin holds no record while the part's Linux trace shows its operations: a "
         "capture gap (R6-R53)", ["trace-covers-operation"],
         lambda d: (d / xen_path).write_bytes(sim.gz(b""))),
        # F1 (qa round 4): the review's two records, and one per rule epoch_problems gained
        ("no-leaf-clear", "refault: round epoch 101 records FLUSH_DONE and REF_PUT of its frames but no LEAF_CLEAR: "
         "references put while the borrower's leaves stay", ["xen-epoch-order"],
         xen_with(dropped(x.recs, round_epoch(101), "leaf"))),
        ("no-ref-put", "refault: round epoch 202 records LEAF_CLEAR and FLUSH_DONE but no REF_PUT: the cleared frames' "
         "references leak", ["xen-epoch-order"], xen_with(dropped(x.recs, round_epoch(202), "refput"))),
        ("two-ref-puts", "refault: round epoch 303's frames are put by two REF_PUT records", ["xen-epoch-order"],
         xen_with(split_put(x.recs, round_epoch(303)))),
        ("leaf-outside-chunk", "refault: round epoch 404's LEAF_CLEAR names the GFN just past its chunk",
         ["xen-epoch-order"], xen_with(leaf_past_chunk(x.recs, round_epoch(404)))),
        ("refput-count-zero", "refault: round epoch 606 clears and flushes, then its REF_PUT puts 0 frames",
         ["xen-epoch-order"], xen_with(reworded(x.recs, round_epoch(606), "refput", lambda w: [*w[:-1], 0]))),
        ("round-epoch-empty", "refault: round epoch 707 records REVOKE_BEGIN and REVOKE_END only, though the round "
         "revoked hot pages the guest had faulted in", ["revoke-epochs-cleared"],
         xen_with(dropped(x.recs, round_epoch(707), "leaf", "flush", "refput"))),
        ("sweep-epoch-empty", "sweep: epoch 600 of the sweep records REVOKE_BEGIN and REVOKE_END only, though its "
         "range was faulted in", ["revoke-epochs-cleared"],
         lambda d: (d / "private/sweep/xen-trace.bin.gz").write_bytes(
             sim.gz(sweep_x.encode(dropped(sweep_x.recs, 600, "leaf", "flush", "refput"))))),
        # W2, W3 (qa round 4 sweep): checks that passed on an empty observation
        ("no-service-no-callbacks", "no-service/linux-trace.txt holds no MMU-notifier callback (no invalidate_start or "
         "invalidate_end line), so no round can be judged", ["hot-pages"],
         lambda d: (d / "private/no-service/linux-trace.txt.gz").write_bytes(sim.gz(nos["lt"].render(
             [e for e in nos["lt"].entries if not e.text.startswith(("privcmd_lend_invalidate_start:",
                                                                      "privcmd_lend_invalidate_end:"))])))),
        ("guest-no-observations", "no-service/guest.stdout keeps the guest's THREAD and RUN stale=0 lines but no OBS "
         "line", ["guest-no-stale"], lambda d: without_obs(d / "private/no-service/guest.stdout.gz")),
    ]
    for defect, description, must_fail, mutate in negatives:
        make_negative(fixtures, CASE, "basic", defect, description, must_fail, mutate)

    with tempfile.TemporaryDirectory(prefix="lend-qa-s07-") as tmp:
        two = _rounds_part(CaseDir(Path(tmp), CASE, FLAGS, ARGV), "refault", **REFAULT, split_round=TWO_CHUNK_ROUND,
                           cb_ends=ref["cb_ends"])
        diff = changed_files_except_negative_json(root / "private/refault", Path(tmp) / "private/refault")
        if diff != ["linux-trace-stats.txt", "linux-trace.txt.gz", "xen-trace.bin.gz"]:
            raise SystemExit(f"the refault part with round {TWO_CHUNK_ROUND} split differs from basic's in {diff}")
        traces = {p: (Path(tmp) / p).read_bytes() for p in (xen_path, linux_path, stats_path)}
    make_negative(fixtures, CASE, "basic", "round-two-chunks",
                  f"refault: round {TWO_CHUNK_ROUND}'s revoke runs as {two['epochs'] - ref['epochs'] + 1} Xen chunks, "
                  "one epoch and one privcmd_lend_revoke each (one DMOP per resident frame); later epochs renumbered "
                  "in both traces", ["round-one-chunk"],
                  lambda d: [(d / p).write_bytes(data) for p, data in traces.items()],
                  files=[xen_path, linux_path, stats_path])

    first_obs = ref["first_obs"]
    upgrade_rv = next(e for e in lt.entries if e.text.startswith("privcmd_lend_revoke:") and e.tags.get("cb") is None)
    upgrade_res = next(e for e in lt.entries if e.ns > upgrade_rv.ns and e.text.startswith("privcmd_lend_resolve:")
                       and " access=write " in e.text)
    next_claim = next(e for e in lt.entries if e.ns > upgrade_res.ns and e.text.startswith("privcmd_lend_fault:"))
    starts = sorted((e for e in lt.entries if e.tags.get("step") == "start"), key=lambda e: e.ns)
    ends = {e.tags["cb"]: e for e in lt.entries if e.tags.get("step") == "end"}

    def variant(name: str, files: dict[str, bytes]) -> None:
        """positive/S07/<name>: basic with raw files replaced."""
        dst = fixtures / "positive" / CASE / name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(root, dst)
        for rel, data in files.items():
            (dst / "private" / rel).write_bytes(data)
            if rel.endswith("linux-trace.txt.gz"):     # T2: a snapshot's ring-buffer statistics come with it
                (dst / "private" / rel.replace("linux-trace.txt.gz", "linux-trace-stats.txt")).write_text(
                    tf.stats_text(gzip.decompress(data).decode()))

    # the event channel's hardirq claims the next fault on the kworker's CPU while it is in lend_install()
    preempted = [dataclasses.replace(e, ns=upgrade_rv.ns + 900, comm=upgrade_rv.comm, pid=upgrade_rv.pid,
                                     cpu=upgrade_rv.cpu, flags=sim.IRQ_FLAGS) if e is next_claim else e
                 for e in lt.entries]
    assert upgrade_rv.ns + 900 < upgrade_res.ns
    variant("upgrade-preempted", {"refault/linux-trace.txt.gz": sim.gz(lt.render(preempted))})
    sweep_alt = [dataclasses.replace(r, cpu=SWEEP_ALT_PCPU) if r.tags.get("epoch", 0) % 2 else r for r in sweep_x.recs]
    variant("sweep-two-pcpus", {"sweep/xen-trace.bin.gz": sim.gz(sweep_x.encode(sweep_alt))})
    odd = sorted({r.tags["epoch"] for r in sweep_alt if r.tags.get("step") == "refput" and r.tags["epoch"] % 2})
    late = odd[len(odd) // 2]
    make_negative(fixtures, CASE, "sweep-two-pcpus", "sweep-epoch-out-of-order",
                  f"sweep: epoch {late}'s REF_PUT is recorded before its FLUSH_DONE, on pCPU {SWEEP_ALT_PCPU}",
                  ["xen-epoch-order"], lambda d: (d / "private/sweep/xen-trace.bin.gz").write_bytes(
                      sim.gz(sweep_x.encode(swapped(late, "flush", "refput", sweep_alt)))))
    # R6-R55 (qa round 6): the sweep revokes a fully lent slot
    refputs = [r for r in sweep_x.recs if r.tags.get("step") == "refput"]
    e1, e2 = refputs[0].tags["epoch"], refputs[1].tags["epoch"]

    def sparse_touch(d: Path) -> None:
        path = d / "private/sweep/guest.cmd.json"
        rec = json.loads(path.read_text())
        rec["argv"] = [a if a != str(SWEEP_PAGES) else "64" for a in rec["argv"]]
        path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
        out = d / "private/sweep/guest.stdout"
        out.write_text(out.read_text().replace(f"pages={SWEEP_PAGES} ", "pages=64 "))

    def chunk_not_cleared() -> list:
        """epoch e1's chunk clears nothing, and epoch e2's REF_PUT puts e1's frames too"""
        out = []
        for r in sweep_x.recs:
            if r.tags.get("epoch") == e1 and r.tags.get("step") in ("leaf", "flush", "refput"):
                continue
            out.append(dataclasses.replace(r, words=[*r.words[:-1], r.words[-1] * 2]) if r is refputs[1] else r)
        return out

    # R6-R71 (qa round 6): the sweep's cleared chunks tile the slot, each cleared to its end and every frame put once
    begin_of = {r.tags["epoch"]: r for r in sweep_x.recs if r.tags.get("step") == "begin"}
    leaf_of = {r.tags["epoch"]: r for r in sweep_x.recs if r.tags.get("step") == "leaf"}
    chunk_epochs = sorted(leaf_of)

    def one_leaf(r):
        """a LEAF_CLEAR naming its chunk's first GFN as the last it cleared"""
        lo = begin_of[r.tags["epoch"]].tags.get("first_gfn")
        first = begin_of[r.tags["epoch"]].words[3] | (begin_of[r.tags["epoch"]].words[4] << 32) if lo is None else lo
        return dataclasses.replace(r, words=[*r.words[:3], first & 0xFFFFFFFF, first >> 32])

    def duplicated(epoch: int, as_epoch: int) -> list:
        """the sweep's records, then epoch's once more as epoch as_epoch, after the last record in time"""
        own = [r for r in sweep_x.recs if r.tags.get("epoch") == epoch]
        lo, hi, after = as_epoch & 0xFFFFFFFF, as_epoch >> 32, max(r.ns for r in sweep_x.recs) + 1_000
        return [*sweep_x.recs, *(dataclasses.replace(x, ns=after + x.ns - own[0].ns, words=[x.words[0], lo, hi, *x.words[3:]],
                                                     tags={**x.tags, "epoch": as_epoch}) for x in own)]

    last_epoch = max(r.tags.get("epoch", 0) for r in sweep_x.recs)
    make_negative(fixtures, CASE, "basic", "sweep-one-leaf-per-chunk",
                  "sweep: every chunk's LEAF_CLEAR names the chunk's first GFN as the last it cleared, while its REF_PUT "
                  "still puts 256 frames: no chunk was cleared to its end", ["sweep-bound"],
                  lambda d: (d / "private/sweep/xen-trace.bin.gz").write_bytes(sim.gz(sweep_x.encode(
                      [one_leaf(r) if r.tags.get("step") == "leaf" else r for r in sweep_x.recs]))))
    make_negative(fixtures, CASE, "basic", "sweep-chunks-overlap",
                  f"sweep: epoch {chunk_epochs[3]}'s chunk is revoked, cleared and put a second time, as epoch "
                  f"{last_epoch + 1}: two cleared chunks overlap", ["sweep-bound"],
                  lambda d: (d / "private/sweep/xen-trace.bin.gz").write_bytes(sim.gz(sweep_x.encode(
                      duplicated(chunk_epochs[3], last_epoch + 1)))))
    # R6-R53 (qa round 6): a revoke that the Linux trace shows and Xen's lacks is a capture gap, which no product check
    # judges, so the chunk is missing from both traces, as a sweep whose callback revoked less than the slot shows it
    make_negative(fixtures, CASE, "basic", "sweep-chunk-gap",
                  f"sweep: epoch {chunk_epochs[5]}, one chunk of 256 pages, is missing from Xen's trace and its "
                  "privcmd_lend_revoke from the Linux trace: the cleared chunks leave a gap in the slot", ["sweep-bound"],
                  lambda d: ((d / "private/sweep/xen-trace.bin.gz").write_bytes(sim.gz(sweep_x.encode(
                      [r for r in sweep_x.recs if r.tags.get("epoch") != chunk_epochs[5]]))),
                             (d / "private/sweep/linux-trace.txt.gz").write_bytes(sim.gz(sweep["lt"].render(
                                 [e for e in sweep["lt"].entries if e.tags.get("epoch") != chunk_epochs[5]])))),
                  files=["private/sweep/xen-trace.bin.gz", "private/sweep/linux-trace.txt.gz",
                         "private/sweep/linux-trace-stats.txt"])
    make_negative(fixtures, CASE, "basic", "sweep-put-outside-a-cleared-chunk",
                  f"sweep: epoch {last_epoch + 1} revokes epoch {chunk_epochs[7]}'s chunk again and puts 256 frames without "
                  "clearing a leaf or flushing: frames put twice", ["sweep-bound"],
                  lambda d: (d / "private/sweep/xen-trace.bin.gz").write_bytes(sim.gz(sweep_x.encode(
                      [r for r in duplicated(chunk_epochs[7], last_epoch + 1)
                       if not (r.tags.get("epoch") == last_epoch + 1 and r.tags.get("step") in ("leaf", "flush"))]))))
    make_negative(fixtures, CASE, "basic", "sweep-sparse-touch",
                  "sweep/guest: `lend-guest check 0 64 1`, as collect's old default ran it on the target: the guest read 64 "
                  f"of the slot's {SWEEP_PAGES} pages before the sweep", ["sweep-bound"], sparse_touch,
                  ["private/sweep/guest.cmd.json", "private/sweep/guest.stdout"])
    # the sweep part's files that a regenerated sweep (_sweep) changes
    sweep_part = [f"private/sweep/{name}" for name in (
        "guest.cmd.json", "guest.stdout", "linux-trace-stats.txt", "linux-trace.txt.gz", "probe.cmd.json",
        "probe.session.tsv", "probe.stdout", "touch-events-on.cmd.json", "xen-trace.bin.gz")]
    # R6-R79 (qa round 6): the live S07-final's context touched 64 pages, so the guest checked and lent only those and
    # the sweep's one revoke cleared and put 64 frames. sweep-bound fails it on touched and on R6-R71's tiling gap, each
    # alone; sparse-touch, over the fully lent slot, is the negative that touched alone fails
    make_negative(fixtures, CASE, "basic", "sweep-touch-fewer-pages",
                  "sweep/guest: `lend-guest check 0 64 1`, as the live S07-final's context ran it: the guest "
                  f"checked and lent 64 of the slot's {SWEEP_PAGES} pages, so the sweep revoked, cleared and put only "
                  "those 64", ["sweep-bound"], lambda d: _sweep(CaseDir(d, CASE, FLAGS, ARGV), touch=64),
                  files=sweep_part)
    make_negative(fixtures, CASE, "basic", "sweep-partial-put",
                  f"sweep: epoch {e1}'s REF_PUT puts 255 frames, one fewer than its chunk of the fully lent slot holds",
                  ["sweep-bound"], lambda d: (d / "private/sweep/xen-trace.bin.gz").write_bytes(sim.gz(sweep_x.encode(
                      [dataclasses.replace(r, words=[*r.words[:-1], r.words[-1] - 1]) if r is refputs[0] else r
                       for r in sweep_x.recs]))))
    make_negative(fixtures, CASE, "basic", "sweep-chunk-not-cleared",
                  f"sweep: epoch {e1}'s chunk clears nothing (no LEAF_CLEAR, FLUSH_DONE or REF_PUT) and epoch {e2}'s REF_PUT "
                  "puts 512 frames, so the puts add up to the slot's pages while the chunks that cleared do not cover it",
                  ["sweep-bound"], lambda d: (d / "private/sweep/xen-trace.bin.gz").write_bytes(
                      sim.gz(sweep_x.encode(chunk_not_cleared()))))
    # round 2's continued-epoch: epoch 300's REF_PUT and END on another pCPU after a dm_op entry there
    epoch = [r for r in x.recs if r.tags.get("epoch") == CONTINUED_EPOCH]
    flush = next(r for r in epoch if r.tags.get("step") == "flush")
    put = next(r for r in epoch if r.tags.get("step") == "refput")
    moved = [r for r in epoch if r.tags.get("step") in ("refput", "end")]
    hypercall = xt.Rec(CONTINUED_PCPU, (flush.ns + put.ns) // 2, TRC_PV_HYPERCALL_V2, [HYPERVISOR_DM_OP],
                       tags={"step": "dm_op"})
    continued = [dataclasses.replace(r, cpu=CONTINUED_PCPU) if r in moved else r for r in x.recs]

    def not_resident(d: Path):
        k_end, next_start = ends[starts[500].tags["cb"]].ns, starts[501].ns
        (d / linux_path).write_bytes(sim.gz(lt.render([e for e in lt.entries if not (
            e.text.startswith("privcmd_lend_resolve:") and k_end < e.ns < next_start)])))

    def without_revoke(d: Path):
        cb = starts[600].tags["cb"]
        (d / linux_path).write_bytes(sim.gz(lt.render([e for e in lt.entries if not (
            e.text.startswith("privcmd_lend_revoke:") and e.tags.get("cb") == cb)])))

    def rounds_first(d: Path):
        path = d / "private/refault/probe.session.tsv"
        lines = path.read_text().splitlines(keepends=True)
        path.write_text("".join(f"{first_obs - 1 * MS}\tin\trounds m {ROUNDS} punch await\n"
                                if line.endswith(f"\tin\trounds m {ROUNDS} punch await\n") else line for line in lines))

    def tsc_dmesg(text: str):
        return lambda d: (d / "private/tsc-xen-dmesg.stdout").write_text(text)

    round2 = [
        ("round-not-resident", "basic", "refault: no privcmd_lend_resolve between round 500's callback and round 501's, "
         "so round 501 revokes frames the guest never had lent", ["round-revokes"], not_resident),
        ("round-without-revoke", "basic", "refault: round 600's callback has no privcmd_lend_revoke (its Xen epoch stays)",
         ["round-revokes"], without_revoke),
        ("rounds-before-guest", "basic", "refault/probe.session.tsv: the rounds command was sent before lend-guest's "
         "first OBS line", ["guest-before-rounds"], rounds_first),
        ("sweep-no-refput", "basic", "sweep: the Xen trace has no LEND_REF_PUT", ["sweep-bound"],
         lambda d: (d / "private/sweep/xen-trace.bin.gz").write_bytes(
             sim.gz(sweep_x.encode([r for r in sweep_x.recs if r.tags.get("step") != "refput"])))),
        ("upgrade-other-gen", "basic", "refault: the write resolve after the install-path revoke carries slot "
         "generation 30, not the read-only frame's 31", ["linux-link"],
         linux_with([dataclasses.replace(e, text=e.text.replace(" gen=31 ", " gen=30 ")) if e is upgrade_res else e
                     for e in lt.entries])),
        ("tsc-unrecorded", "basic", "tsc-xen-dmesg: no Xen TSC line was recorded", ["tsc-recorded"], tsc_dmesg("")),
        ("devmem-unrecorded", "basic", "borrowers/gpu-a/devmem-config: the guest kernel's STRICT_DEVMEM options were "
         "not recorded", ["devmem-config-recorded"],
         lambda d: (d / "private/borrowers/gpu-a/devmem-config.stdout").write_text("")),
        ("cross-cpu-no-continuation", "basic", f"refault: epoch {CONTINUED_EPOCH} runs on two pCPUs with no "
         "dm_op hypercall entry between them", ["xen-epoch-order"],
         lambda d: (d / xen_path).write_bytes(sim.gz(x.encode(continued)))),
    ]
    for defect, twin, description, must_fail, mutate in round2:
        make_negative(fixtures, CASE, twin, defect, description, must_fail, mutate)

    # decision 5 (round 3): Xen's trace ties no record on another pCPU to a continued XEN_DMOP_lend_revoke
    first = [r for r in x.recs if r.tags.get("epoch") == 1]
    leaf1 = next(r for r in first if r.tags.get("step") == "leaf")
    flush1 = next(r for r in first if r.tags.get("step") == "flush")
    moved1 = [r for r in first if r.tags.get("step") in ("flush", "refput", "end")]
    dm_op1 = xt.Rec(CONTINUED_PCPU, (leaf1.ns + flush1.ns) // 2, TRC_PV_HYPERCALL_V2, [HYPERVISOR_DM_OP],
                    tags={"step": "dm_op"})
    split1 = [dataclasses.replace(r, cpu=CONTINUED_PCPU) if r in moved1 else r for r in x.recs]
    round3 = [
        ("cross-cpu-dm-op", f"refault: epoch {CONTINUED_EPOCH}'s REF_PUT and REVOKE_END run on pCPU {CONTINUED_PCPU} "
         "after a dm_op hypercall entry there that no trace record ties to its XEN_DMOP_lend_revoke (round 2's "
         "continued-epoch positive)", ["xen-epoch-order"],
         lambda d: (d / xen_path).write_bytes(sim.gz(x.encode(continued + [hypercall])))),
        ("control-on-continued-epoch", f"refault: epoch 1, the one the reordered control picks, runs FLUSH_DONE, "
         f"REF_PUT and REVOKE_END on pCPU {CONTINUED_PCPU} after a dm_op hypercall entry there",
         ["xen-epoch-order", "reordered-control-caught"],
         lambda d: (d / xen_path).write_bytes(sim.gz(x.encode(split1 + [dm_op1])))),
    ]
    for defect, description, must_fail, mutate in round3:
        make_negative(fixtures, CASE, "basic", defect, description, must_fail, mutate)

    def keys_failed(d: Path):
        path = d / "private/tsc-xen-keys.cmd.json"
        text = path.read_text()
        if text.count('"rc": 0') != 1:
            raise SystemExit("S07 tsc-xen-keys.cmd.json: expected one exit status")
        path.write_text(text.replace('"rc": 0', '"rc": 1'))

    # decision 8 (round 3)
    make_negative(fixtures, CASE, "basic", "tsc-keys-failed", "tsc-xen-keys: `xl debug-keys s` exits 1, so the Xen TSC "
                  "line in tsc-xen-dmesg is not a fresh check", ["tsc-recorded"], keys_failed)

    def dmesg_first(d: Path):
        path = d / "private/tsc-xen-dmesg.cmd.json"
        rec = json.loads(path.read_text())
        for key in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"):
            rec[key] -= 8 * MS
        path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")

    def other_domain(d: Path):
        (d / "private/window-xid.stdout").write_text("8\n")

    # D2 (qa round 5): each binding that no ablated variant of the positive isolates, shown by one defect
    make_negative(fixtures, CASE, "basic", "tsc-dmesg-before-keys", "tsc-xen-dmesg was read before `xl debug-keys s` "
                  "ended, so its Xen TSC line may be an old one", ["tsc-recorded"], dmesg_first)
    make_negative(fixtures, CASE, "basic", "window-xid-other-domain", "window-xid: `xl domid gpu-a` printed 8, while "
                  "every part's probe restricted its fd to d7 and opened d7's window", ["trace-nonempty"], other_domain)

    def torn_reads(dst: Path) -> None:
        """L3 (diag5): in both round parts, the third read each thread makes of each page, after two reads with a
        generation, is torn (gen=-1: the page changed while the guest read it), in the guest's output and its session
        alike"""
        for part in ("refault", "no-service"):
            out, ses = dst / f"private/{part}/guest.stdout.gz", dst / f"private/{part}/guest.session.tsv.gz"
            text, reads, torn = gzip.decompress(out.read_bytes()).decode(), {}, {}
            for line in text.splitlines():
                m = re.match(r"OBS thread=(\d+) cpu=\d+ page=(\d+) gen=\d+ ", line)
                if m:
                    reads[m.groups()] = reads.get(m.groups(), 0) + 1
                    if reads[m.groups()] == 3:
                        torn[line] = re.sub(r" gen=\d+ ", " gen=-1 ", line, count=1)
            out.write_bytes(sim.gz("".join(torn.get(line, line) + "\n" for line in text.splitlines())))
            rows = gzip.decompress(ses.read_bytes()).decode().splitlines()
            ses.write_bytes(sim.gz("".join("\t".join(row.split("\t", 2)[:2] + [torn.get(row.split("\t", 2)[2], row.split("\t", 2)[2])])
                                           + "\n" for row in rows)))

    torn = fixtures / "positive" / CASE / "torn-reads"
    if torn.exists():
        shutil.rmtree(torn)
    shutil.copytree(root, torn)
    torn_reads(torn)

    def overrun(d: Path):
        trace = gzip.decompress((d / "private/refault/linux-trace.txt.gz").read_bytes()).decode()
        (d / "private/refault/linux-trace-stats.txt").write_text(tf.stats_text(trace, overrun={2: 3191}))

    make_negative(fixtures, CASE, "basic", "linux-overrun", "refault: CPU 2's tracefs ring buffer overwrote 3191 events "
                  "(overrun), so rounds and their revokes are missing from the trace, as in diag5's 813 of 1000",
                  ["round-revokes", "guest-before-rounds"], overrun)

    # R6-B5 (qa round 6): callbacks paired by window and slot generation, within their GFN range; one slot per part;
    # the rounds' own result; the callback deadline on a cross-CPU trace clock
    def field_changed(entries: list, field: str, change):
        """refault's Linux trace with field changed in these entries"""
        ids = {id(e) for e in entries}

        def edit(e):
            return dataclasses.replace(e, text=re.sub(rf"\b{field}=(\S+)", lambda m: f"{field}={change(m[1])}", e.text,
                                                      count=1))
        return linux_with([edit(e) if id(e) in ids else e for e in lt.entries])

    def next_gen(value: str) -> str:
        return str(int(value) + 1)

    make_negative(fixtures, CASE, "basic", "callback-end-other-generation",
                  "refault: the invalidate_end that follows round 600's invalidate_start on its pid is of the next slot "
                  "generation (another slot's), so the round's own callback never ends",
                  ["callbacks-complete", "linux-link", "round-revokes"],
                  field_changed([ends[starts[600].tags["cb"]]], "gen", next_gen))
    def two_frame_round() -> tuple[int, int]:
        """the first round from 600 on whose revoke covers two frames or more, and that revoke's first GFN"""
        for k in range(600, ROUNDS):
            rv = next((e for e in lt.entries if e.text.startswith("privcmd_lend_revoke:")
                       and e.tags.get("cb") == starts[k].tags["cb"]), None)
            if rv is not None and int(re.search(r"\bnr=(\d+)", rv.text)[1]) >= 2:
                return k, int(re.search(r"\bfirst_gfn=(0x[0-9a-f]+)", rv.text)[1], 16)
        raise SystemExit("S07: no round from 600 on revokes two frames")

    shifted, revoked_from = two_frame_round()
    make_negative(fixtures, CASE, "basic", "callback-range-shifted",
                  f"refault: round {shifted}'s invalidate_start names a range starting one page above its revoke's first "
                  "GFN, so the revoke runs partly outside the callback's range, and the callback partly outside the slot",
                  ["linux-link", "round-revokes"],
                  field_changed([starts[shifted]], "first_gfn", lambda value: f"{revoked_from + 1:#x}"))
    make_negative(fixtures, CASE, "basic", "round-other-slot-generation",
                  "refault: round 700's callback, invalidate_start to invalidate_end, is of the next slot generation, "
                  "another slot's", ["round-revokes"],
                  field_changed([starts[700], ends[starts[700].tags["cb"]]], "gen", next_gen))

    def rounds_failed(d: Path):
        path = d / "private/refault/probe.session.tsv"
        text, n = re.subn(rf"\tROUNDS name=m done={ROUNDS} (max_ns=\d+) result=ok$",
                          r"\tROUNDS name=m done=813 \1 result=error errno=EINTR", path.read_text(), flags=re.M)
        assert n == 1, n
        path.write_text(text)

    make_negative(fixtures, CASE, "basic", "rounds-failed",
                  "refault/probe: ROUNDS done=813 result=error: the probe's rounds failed after 813 of 1000, while the "
                  "trace still holds 1000 callbacks of the slot", ["round-revokes"], rounds_failed)
    make_negative(fixtures, CASE, "basic", "deadline-local-clock",
                  "refault/linux-trace-clock.txt: refault's trace ran on the per-CPU local clock, so a callback that ends "
                  "on another CPU has no comparable duration", ["callback-deadline", "linux-trace-clock"],
                  lambda d: (d / "private/refault/linux-trace-clock.txt").write_text(tf.trace_clock_text("local")))

    # R6-B6 (qa round 6): the whole 1 GiB sweep: its one slot, every callback ended, their total duration, and the
    # guest's check before it
    sweep_lt, sweep_linux = sweep["lt"], "private/sweep/linux-trace.txt.gz"
    sweep_start = next(e for e in sweep_lt.entries if e.tags.get("step") == "start")
    window, gen = (int(re.search(rf"\b{name}=(\d+)", sweep_start.text)[1]) for name in ("window", "gen"))
    half = SWEEP_PAGES // 2

    def sweep_with(entries: list):
        return lambda d: (d / sweep_linux).write_bytes(sim.gz(sweep_lt.render(entries)))

    def upper_half(after_ns: int, ended: bool) -> list:
        """a non-blockable callback of the slot's upper half, after_ns after the sweep's, finding nothing lent there"""
        start = dataclasses.replace(sweep_start, ns=sweep_start.ns + after_ns, tags={}, text=tf.invalidate_start(
            window, gen, FIRST_GFN + half, half, False, 7, tf.MMU_NOTIFY_CLEAR))
        return [start, dataclasses.replace(start, ns=start.ns + 3_000, text=tf.invalidate_end(window, gen, True))][:1 + ended]

    make_negative(fixtures, CASE, "basic", "sweep-split-over-limit",
                  "sweep/linux-trace.txt: a second, non-blockable callback of the slot's upper half follows 6 s after "
                  "the sweep's own: each callback short, the whole sweep over 5 s", ["sweep-bound"],
                  sweep_with(sweep_lt.entries + upper_half(6_000_000_000, True)))
    make_negative(fixtures, CASE, "basic", "sweep-callback-unclosed",
                  "sweep/linux-trace.txt: a non-blockable callback of the slot's upper half never ends, so the sweep has "
                  "no duration", ["linux-link", "sweep-bound"],
                  sweep_with(sweep_lt.entries + upper_half(1_000_000_000, False)))

    # s07-r6-sweep-slot (survivors at 9b9b87e1): a sweep whose slot lends 1 page of the 1 GiB memfd, consistent in every
    # other way: the guest checks that page, the callback over the whole mapping revokes it, and SWEEP still counts the
    # 262144 pages it swept, so only R6-B6's rule that the slot lends the 1 GiB rejects it
    make_negative(fixtures, CASE, "basic", "sweep-slot-one-page",
                  "sweep: the slot lends 1 page of the 1 GiB memfd (SLOT op=add nr=1); the guest checked that page and "
                  "the sweep's callback revoked it, while SWEEP still counts 262144 pages", ["sweep-bound"],
                  lambda d: _sweep(CaseDir(d, CASE, FLAGS, ARGV), touch=1, slot_pages=1), files=sweep_part)

    def helper_failed(d: Path):
        path = d / "private/no-service/probe.session.tsv"
        text, n = re.subn(r"(\tHELPER name=m owner_stopped=1 done=\d+ max_ns=\d+) result=ok$", r"\1 result=error errno=EIO",
                          path.read_text(), flags=re.M)
        assert n == 1, n
        path.write_text(text)

    make_negative(fixtures, CASE, "basic", "helper-failed",
                  "no-service/probe: the helper's rounds ended with result=error errno=EIO, though it counted every round",
                  ["no-service-owner-stopped"], helper_failed)
    make_negative(fixtures, CASE, "basic", "sweep-guest-bad-pages",
                  "sweep/guest: the guest's check before the sweep read 3 of its 64 pages wrong", ["sweep-bound"],
                  lambda d: (d / "private/sweep/guest.stdout").write_text(
                      f"CHECK first=0 pages={SWEEP_TOUCH} gen=1 bad=3 first_bad=17\n"))

    # R6-R10 (qa round 6): sweep-bound counts toward the slot's cover only callbacks that returned true and needs that
    # cover to reach the slot's end; neither sweep-bound nor callback-deadline takes a callback whose end the trace
    # stamps before its start
    sweep_xen, sweep_stats = "private/sweep/xen-trace.bin.gz", "private/sweep/linux-trace-stats.txt"
    sweep_end = next(e for e in sweep_lt.entries if e.tags.get("step") == "end" and e.tags.get("cb") == sweep_start.tags["cb"])

    def sweep_cut(pages: int, rest_failed: bool, xen_whole: bool = False):
        """the sweep's callback covers only the slot's first `pages` pages and revokes only what was lent there: its
        other privcmd_lend_revoke lines and their Xen epochs are gone; with rest_failed a non-blockable callback of the
        rest of the slot follows it and bails out (ret=false) without a revoke. R6-R55 (qa round 6): with xen_whole,
        Xen's trace keeps every chunk of the slot revoked, cleared and put, so only the callbacks show the gap"""
        def revoked_gfn(e) -> int:
            return int(re.search(r"\bfirst_gfn=(0x[0-9a-f]+)", e.text)[1], 16)
        gone = {e.tags["epoch"] for e in sweep_lt.entries
                if e.text.startswith("privcmd_lend_revoke:") and revoked_gfn(e) >= FIRST_GFN + pages}
        entries = [dataclasses.replace(e, text=re.sub(r"\bnr=\d+", f"nr={pages}", e.text, count=1)) if e is sweep_start
                   else e for e in sweep_lt.entries if e.tags.get("epoch") not in gone]
        if rest_failed:
            start = dataclasses.replace(sweep_end, ns=sweep_end.ns + 5_000, tags={}, text=tf.invalidate_start(
                window, gen, FIRST_GFN + pages, SWEEP_PAGES - pages, False, 7, tf.MMU_NOTIFY_CLEAR))
            entries += [start, dataclasses.replace(start, ns=start.ns + 3_000, text=tf.invalidate_end(window, gen, False))]
        recs = list(sweep_x.recs) if xen_whole else [r for r in sweep_x.recs if r.tags.get("epoch") not in gone]
        assert gone and (xen_whole or len(recs) < len(sweep_x.recs))

        def mutate(d: Path):
            (d / sweep_linux).write_bytes(sim.gz(sweep_lt.render(entries)))
            if not xen_whole:
                (d / sweep_xen).write_bytes(sim.gz(sweep_x.encode(recs)))
        return mutate

    def stamped_before_start(lt_: tf.TraceText, start, end, path: str):
        """the trace with a callback's end line stamped 2 us before its start line, left in its place in the file"""
        def mutate(d: Path):
            text, line = lt_.render(), end.render()
            assert text.count(line) == 1, line
            (d / path).write_bytes(sim.gz(text.replace(line, dataclasses.replace(end, ns=start.ns - 2_000).render())))
        return mutate

    make_negative(fixtures, CASE, "basic", "sweep-upper-callback-failed",
                  "sweep: the sweep's callback covers only the slot's first 64 pages and revokes the one frame lent there; "
                  "a non-blockable callback of the other 262080 pages bails out (ret=false) and revokes nothing, so the "
                  "frames lent there stay lent", ["sweep-bound"], sweep_cut(64, True),
                  files=[sweep_linux, sweep_xen, sweep_stats])
    make_negative(fixtures, CASE, "basic", "sweep-callback-short",
                  "sweep: the sweep's one callback, which returned true, stops 256 pages (1 MiB) short of the slot's end, "
                  "and nothing revokes the frame lent in that last MiB", ["sweep-bound"],
                  sweep_cut(SWEEP_PAGES - 256, False), files=[sweep_linux, sweep_xen, sweep_stats])
    # R6-R55 (qa round 6): with the slot fully lent, a gap in the callbacks also leaves frames unput, which sweep-bound's
    # counts catch on their own; these two keep Xen's trace whole, so only R6-R10's cover rule can reject them
    make_negative(fixtures, CASE, "basic", "sweep-cover-upper-failed",
                  "sweep: as S07-sweep-upper-callback-failed, the callbacks that returned true cover only the slot's first "
                  "64 pages, while Xen's trace still records every chunk of the slot revoked, cleared and put",
                  ["sweep-bound"], sweep_cut(64, True, xen_whole=True), files=[sweep_linux, sweep_stats])
    make_negative(fixtures, CASE, "basic", "sweep-cover-short",
                  "sweep: as S07-sweep-callback-short, the one callback stops 256 pages short of the slot's end, while Xen's "
                  "trace still records every chunk of the slot revoked, cleared and put", ["sweep-bound"],
                  sweep_cut(SWEEP_PAGES - 256, False, xen_whole=True), files=[sweep_linux, sweep_stats])
    round_start = [e for e in lt.entries if e.tags.get("step") == "start" and " blockable=1 " in e.text][10]
    round_end = next(e for e in lt.entries if e.tags.get("step") == "end" and e.tags.get("cb") == round_start.tags["cb"])
    make_negative(fixtures, CASE, "basic", "refault-callback-ends-before-start",
                  "refault/linux-trace.txt: the end line of the 11th blockable round callback is stamped 2 us before its "
                  "start line, in its place in the file: a callback that ends before it starts", ["callback-deadline"],
                  stamped_before_start(lt, round_start, round_end, linux_path))
    make_negative(fixtures, CASE, "basic", "sweep-callback-ends-before-start",
                  "sweep/linux-trace.txt: the end line of the sweep's callback is stamped 2 us before its start line, in "
                  "its place in the file: a sweep that ends before it starts", ["sweep-bound"],
                  stamped_before_start(sweep_lt, sweep_start, sweep_end, sweep_linux))

    # R6-R29 (qa round 6): sweep-bound rejects a negative probe-reported SWEEP time, as it does negative callback times
    def sweep_elapsed(value: int):
        def mutate(d: Path):
            path = d / "private/sweep/probe.session.tsv"
            text, n = re.subn(rf"(\tSWEEP name=m pages={SWEEP_PAGES} elapsed_ns=)\d+( result=ok)$", rf"\g<1>{value}\2",
                              path.read_text(), flags=re.M)
            assert n == 1, n
            path.write_text(text)
        return mutate

    make_negative(fixtures, CASE, "basic", "sweep-elapsed-negative",
                  "sweep/probe: SWEEP reports elapsed_ns=-1, a sweep that ended before it began", ["sweep-bound"],
                  sweep_elapsed(-1))

    # R6-R54 (qa round 6): a round is a callback over the part's whole hot range. After each punch's own callback,
    # shmem's per-folio truncation invalidates single pages from the probe itself, as in the live S07 record: those
    # callbacks find nothing lent and are not rounds
    with tempfile.TemporaryDirectory(prefix="lend-qa-s07-") as tmp:
        fcd = CaseDir(Path(tmp), CASE, FLAGS, ARGV)
        folio = {"refault": _rounds_part(fcd, "refault", **REFAULT, folio_unmaps=FOLIO_UNMAPS),
                 "no-service": _rounds_part(fcd, "no-service", **NO_SERVICE, folio_unmaps=FOLIO_UNMAPS)}
        for part in folio:
            diff = changed_files_except_negative_json(root / "private" / part, Path(tmp) / "private" / part)
            if diff != ["linux-trace-stats.txt", "linux-trace.txt.gz"]:
                raise SystemExit(f"the {part} part with per-folio unmaps differs from basic's in {diff}")
        variant("folio-unmaps", {f"{part}/linux-trace.txt.gz": (Path(tmp) / "private" / part / "linux-trace.txt.gz")
                                 .read_bytes() for part in folio})
    with tempfile.TemporaryDirectory(prefix="lend-qa-s07-") as tmp:
        _rounds_part(CaseDir(Path(tmp), CASE, FLAGS, ARGV), "refault", **REFAULT, folio_unmaps=FOLIO_UNMAPS,
                     short_round=SHORT_ROUND)
        short_traces = {p: (Path(tmp) / p).read_bytes() for p in (xen_path, linux_path, stats_path)}
    f_lt = folio["refault"]["lt"]
    f_starts = sorted((e for e in f_lt.entries if e.tags.get("step") == "start"), key=lambda e: e.ns)
    f_ends = {e.tags["cb"]: e for e in f_lt.entries if e.tags.get("step") == "end"}
    f_rounds = [e for e in f_starts if f" nr={HOT} " in e.text]
    f_folios = [e for e in f_starts if " nr=1 " in e.text]
    if (len(f_rounds), len(f_folios)) != (ROUNDS, ROUNDS * FOLIO_UNMAPS):
        raise SystemExit(f"S07 folio-unmaps: {len(f_rounds)} rounds and {len(f_folios)} one-page callbacks")
    folio_start = f_folios[FOLIO_UNMAPS * 300]        # the first per-folio callback after round 300's punch
    folio_end = f_ends[folio_start.tags["cb"]]
    fwin, fgen = (int(re.search(rf"\b{name}=(\d+)", folio_start.text)[1]) for name in ("window", "gen"))
    fgfn = int(re.search(r"\bfirst_gfn=(0x[0-9a-f]+)", folio_start.text)[1], 16)
    failed_revoke = dataclasses.replace(folio_end, ns=folio_end.ns - 1_000, tags={"cb": folio_start.tags["cb"]},
                                        text=tf.revoke(fwin, fgfn, 1, 0, -16))
    late = folio_start.ns + 251_000_400 - folio_end.ns

    def f_linux_with(entries: list):
        return lambda d: (d / linux_path).write_bytes(sim.gz(f_lt.render(entries)))

    folio_negatives = [
        ("folio-round-without-revoke", "refault: round 600's callback over the whole hot range has no "
         "privcmd_lend_revoke (its Xen epoch stays), among the per-folio callbacks that revoke nothing",
         ["round-revokes"], f_linux_with([e for e in f_lt.entries if not (
             e.text.startswith("privcmd_lend_revoke:") and e.tags.get("cb") == f_rounds[600].tags["cb"])])),
        ("folio-callback-ret-false", "refault: the first per-folio callback after round 300's punch ends with "
         "ret=false", ["callbacks-complete"],
         f_linux_with([dataclasses.replace(e, text=tf.invalidate_end(fwin, fgen, False)) if e is folio_end else e
                       for e in f_lt.entries])),
        ("folio-callback-revoke-failed", "refault: the first per-folio callback after round 300's punch traces a "
         "privcmd_lend_revoke of its page that failed (rc=-16)", ["callbacks-complete", "linux-link"],
         f_linux_with([x_ for e in f_lt.entries for x_ in ((failed_revoke, e) if e is folio_end else (e,))])),
        ("folio-callback-over-deadline", "refault: the first per-folio callback after round 300's punch lasts 251 ms "
         "(later Linux events shift with it)", ["callback-deadline"],
         f_linux_with([dataclasses.replace(e, ns=e.ns + late) if e.ns >= folio_end.ns else e for e in f_lt.entries])),
    ]
    for defect, description, must_fail, mutate in folio_negatives:
        make_negative(fixtures, CASE, "folio-unmaps", defect, description, must_fail, mutate)
    make_negative(fixtures, CASE, "folio-unmaps", "folio-999-rounds",
                  f"refault: round {SHORT_ROUND}'s punch stops a page short of the hot range (nothing was lent on that "
                  f"page, so its revoke is the same), so its callback covers {HOT - 1} pages and the trace has 999 "
                  f"callbacks over the whole hot range, while the probe reports {ROUNDS} rounds",
                  ["round-revokes", "callbacks-complete"],
                  lambda d: [(d / p).write_bytes(data) for p, data in short_traces.items()])
    with tempfile.TemporaryDirectory(prefix="lend-qa-s07-kcompact-") as tmp:
        kcd = CaseDir(Path(tmp), CASE, FLAGS, ARGV)
        ksweep = _sweep(kcd, kcompactd_pages=8)
        kfiles = {f"sweep/{p.name}": p.read_bytes() for p in (Path(tmp) / "private/sweep").iterdir() if p.is_file()}
    variant("kcompactd-pre-sweep", kfiles)
    k_lt, k_x = ksweep["lt"], ksweep["x"]
    k_starts = [e for e in k_lt.entries if e.tags.get("step") == "start"]
    k_ends = {e.tags["cb"]: e for e in k_lt.entries if e.tags.get("step") == "end"}
    k_pre_start = k_starts[0]
    k_pre_end = k_ends[k_pre_start.tags["cb"]]
    k_sweep_start = k_starts[-1]
    k_sweep_end = k_ends[k_sweep_start.tags["cb"]]
    k_partial_put = next(r for r in k_x.recs if r.tags.get("step") == "refput" and r.words[-1] == 248)
    make_negative(fixtures, CASE, "kcompactd-pre-sweep", "sweep-kcompactd-extra-deficit",
                  "sweep: chunk with 8 pre-sweep kcompactd0 pages puts 247 instead of 248 (1 leaked page)",
                  ["sweep-bound"],
                  lambda d: (d / sweep_xen).write_bytes(sim.gz(k_x.encode(
                      [dataclasses.replace(r, words=[*r.words[:-1], 247]) if r is k_partial_put else r for r in k_x.recs]))))
    pre_shift = k_pre_start.ns + 15_000_000 - k_pre_end.ns
    make_negative(fixtures, CASE, "kcompactd-pre-sweep", "sweep-presweep-slow",
                  "sweep: pre-sweep kcompactd0 callback lasts 15 ms, over CALLBACK_LIMIT_NS (10 ms)",
                  ["sweep-bound"],
                  lambda d: (d / sweep_linux).write_bytes(sim.gz(k_lt.render(
                      [dataclasses.replace(e, ns=e.ns + pre_shift) if e.ns >= k_pre_end.ns else e for e in k_lt.entries]))))
    slow_shift = k_sweep_start.ns + 5_100_000_000 - k_sweep_end.ns
    make_negative(fixtures, CASE, "kcompactd-pre-sweep", "sweep-slow-callback",
                  "sweep: main sweep callback lasts 5.1 s, over SWEEP_LIMIT_NS (5 s)",
                  ["sweep-bound"],
                  lambda d: (d / sweep_linux).write_bytes(sim.gz(k_lt.render(
                      [dataclasses.replace(e, ns=e.ns + slow_shift) if e.ns >= k_sweep_end.ns else e for e in k_lt.entries]))))
    with tempfile.TemporaryDirectory(prefix="lend-qa-s07-ksum-") as tmp:
        sc = CaseDir(Path(tmp), CASE, FLAGS, ARGV)
        ksum = _sweep(sc, kcompactd_pages=560)
        s_lt = ksum["lt"]
        s_starts = [e for e in s_lt.entries if e.tags.get("step") == "start"][:-1]
        s_ends = {e.tags["cb"]: e for e in s_lt.entries if e.tags.get("step") == "end"}
        stretched, acc = [], 0
        cb_start_ns = {e.tags["cb"]: e.ns for e in s_starts}
        end_ids = {id(s_ends[e.tags["cb"]]): e.tags["cb"] for e in s_starts}
        for e in s_lt.entries:
            if id(e) in end_ids:
                cb_id = end_ids[id(e)]
                want_end = cb_start_ns[cb_id] + acc + 9_200_000
                cur_end = e.ns + acc
                if want_end > cur_end:
                    acc += want_end - cur_end
            stretched.append(dataclasses.replace(e, ns=e.ns + acc))
        (Path(tmp) / sweep_linux).write_bytes(sim.gz(s_lt.render(stretched)))
        (Path(tmp) / sweep_stats).write_text(tf.stats_text(s_lt.render(stretched)))
        ksum_files = {f"private/sweep/{p.name}": p.read_bytes() for p in (Path(tmp) / "private/sweep").iterdir() if p.is_file()}
    make_negative(fixtures, CASE, "basic", "sweep-presweep-sum-over-limit",
                  "sweep: 560 pre-sweep kcompactd0 callbacks each 9.2 ms (<= 10 ms) sum to 5.15 s (> 5 s)",
                  ["sweep-bound"],
                  lambda d: [(d / rel).write_bytes(raw) for rel, raw in ksum_files.items()],
                  files=sorted(rel for rel, raw in ksum_files.items() if not (root / rel).is_file() or (root / rel).read_bytes() != raw))
    k_chunk5_leaf = next(r for r in sweep_x.recs if r.tags.get("epoch") == chunk_epochs[5] and r.tags.get("step") == "leaf")
    k_chunk5_begin = begin_of[chunk_epochs[5]]
    c5_lo = k_chunk5_begin.words[3] | (k_chunk5_begin.words[4] << 32)
    c5_short_last = c5_lo + 254
    make_negative(fixtures, CASE, "basic", "sweep-leaf-one-short",
                  "sweep: one chunk LEAF_CLEAR stops 1 page short of chunk end",
                  ["sweep-bound"],
                  lambda d: (d / sweep_xen).write_bytes(sim.gz(sweep_x.encode(
                      [dataclasses.replace(r, words=[*r.words[:3], c5_short_last & 0xFFFFFFFF, c5_short_last >> 32])
                       if r is k_chunk5_leaf else r for r in sweep_x.recs]))))
    k_chunk6_begin = begin_of[chunk_epochs[6]]
    k_chunk6_leaf = leaf_of[chunk_epochs[6]]
    k_chunk6_put = next(r for r in sweep_x.recs if r.tags.get("epoch") == chunk_epochs[6] and r.tags.get("step") == "refput")
    c6_lo = k_chunk6_begin.words[3] | (k_chunk6_begin.words[4] << 32)
    c6_end = c6_lo + 254
    c6_rv = next(e for e in sweep_lt.entries if e.tags.get("epoch") == chunk_epochs[6])
    make_negative(fixtures, CASE, "basic", "sweep-one-gfn-gap",
                  "sweep: one chunk covers 255 pages instead of 256, leaving a 1-GFN gap in the slot",
                  ["sweep-bound"],
                  lambda d: ((d / sweep_xen).write_bytes(sim.gz(sweep_x.encode([
                      dataclasses.replace(r, words=[*r.words[:5], 255]) if r is k_chunk6_begin
                      else dataclasses.replace(r, words=[*r.words[:3], c6_end & 0xFFFFFFFF, c6_end >> 32]) if r is k_chunk6_leaf
                      else dataclasses.replace(r, words=[*r.words[:-1], 255]) if r is k_chunk6_put
                      else r for r in sweep_x.recs]))),
                      (d / sweep_linux).write_bytes(sim.gz(sweep_lt.render([
                          dataclasses.replace(e, text=e.text.replace(" nr=256 ", " nr=255 ")) if e is c6_rv else e
                          for e in sweep_lt.entries])))),
                  files=[sweep_xen, sweep_linux, sweep_stats])
