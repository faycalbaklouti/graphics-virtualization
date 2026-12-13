"""S06 `--amdgpu-bo --evict vram,gtt --keep-slot` fixtures (RAW-FORMAT.md section 4, S06).

Borrower gpu-a (dom 7, Xen lease 17, privcmd window 9, lending server 1) on the AMD host;
lend-probe (pid 2841) lends a 256 KiB CPU-mappable VRAM BO (GEM handle 1), mapped before the ADD, as
slot 1 (gen 12) at GFN 0x140000. Its CPU mapping is a TTM VM_PFNMAP mapping, so privcmd follows the
PTEs: VRAM pages are lent as MMIO (write-combined), system pages as RAM (write-back). collect reads
amdgpu_evict_vram (VRAM to GTT: new pages), then amdgpu_evict_gtt (GTT to system: TTM keeps the
pages), then lend-probe's `gpu-use b` submission validates the BO back into VRAM (decision 4). Each
move unmaps the BO (ttm_bo_unmap_virtual), which privcmd sees as one callback in the task that moved
it, and the guest re-faults the slot. The GUP control runs on a one-page memfd. Each phase has its own
traces: collect clears tracefs when a phase starts.

`basic` keeps the GTT pages across amdgpu_evict_gtt, as TTM does, and its pin tracer runs with the
sym-offset option, as collect sets it (`func+0xoff/0xsize [module]`). `gtt-new-pages` is the same run
with new pages there and a tracer without sym-offset; both lend-qa rounds accept it, so its negatives
show what round 1 missed.

Round 3b (A28): a move counts only when the BO's backing changes while lent. `second-move-swap` is `basic` in which
the BO's system pages were swapped out after amdgpu_evict_gtt, and `gpu-use b` validated it into GTT with new pages
(a TTM swap-out and swap-in) instead of into VRAM; it counts as the second move. Negative `gpu-move-same-frames` is
built on `basic`, where GTT to system keeps the pages, so it is left with one counted move.
"""
from __future__ import annotations

import json
import random
import re
import shutil
import tempfile
import zlib
from pathlib import Path

import m_sim as sim
import m_text as txt
import m_tracefs as tf
import m_xentrace as xt
from casedir import CaseDir, make_negative
from m_sim import MS, PAGE, US

CASE = "S06"
FLAGS = {"amdgpu_bo": True, "evict": "vram,gtt", "keep_slot": True}
ARGV = ["lend-qa", "S06", "collect", "--amdgpu-bo", "--evict", "vram,gtt", "--keep-slot"]
SLOT, FIRST_GFN, WINDOW_NR, PAGES = 1, 0x140000, 262144, 64
GPU = "0000:7c:00.0"
DRI = "/sys/kernel/debug/dri/0"
PROBE_PID = 2841
BAR_BASE = 0xF7E400                 # the APU's VRAM carve-out, outside dom0's RAM: a BAR frame for Xen
BAR_AFTER_GPU = 0xF7F100            # where amdgpu validates the BO back into VRAM
VA = 0x7F8A17E00000
#: R6-B3 (qa round 6): collect's page-reference instrument as it defines and runs it (lendqa/common.py REF_PROBES and
#: REFS_SCRIPT), a second copy since nothing here imports lend-qa: the positives' argv binding keeps the two equal
REF_PROBES = ("p:lend_qa_refs/kpf_read kpageflags_read pos=+0($arg4):u64",
              "p:lend_qa_refs/page_ref stable_page_flags page=$arg1:x64 refcount=+52($arg1):s32")
REFS_SCRIPT = r'''import ctypes, ctypes.util, mmap, os, struct, sys

PAGE = 4096
FRAME = (1 << 55) - 1
mode, pid, size = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
given = [(kind, int(frame, 16)) for kind, frame in (a.split(":") for a in sys.argv[4:])]
flags = os.open("/proc/kpageflags", os.O_RDONLY)


class Iovec(ctypes.Structure):
    _fields_ = [("base", ctypes.c_void_p), ("len", ctypes.c_size_t)]


def entry(pagemap, va):
    return struct.unpack("<Q", os.pread(pagemap, 8, va // PAGE * 8))[0]


def measure(pfn):
    return len(os.pread(flags, 8, pfn * 8))


def pfn_of_ram():
    if open("/sys/hypervisor/guest_type").read().strip() != "PV":
        return lambda frame: frame
    xc = ctypes.CDLL(ctypes.util.find_library("xenctrl"))
    xg = ctypes.CDLL(ctypes.util.find_library("xenguest"))
    xc.xc_interface_open.restype = ctypes.c_void_p
    xc.xc_interface_open.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
    xc.xc_maximum_ram_page.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    xg.xc_map_m2p.restype = ctypes.POINTER(ctypes.c_uint64)
    xg.xc_map_m2p.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_void_p]
    xch = xc.xc_interface_open(None, None, 0)
    top = ctypes.c_ulong()
    if not xch or xc.xc_maximum_ram_page(xch, ctypes.byref(top)):
        sys.exit(2)
    table = xg.xc_map_m2p(xch, top.value, mmap.PROT_READ, None)
    if not table:
        sys.exit(2)
    return lambda frame: table[frame] if frame < top.value else FRAME + 1


print(f"SELF pid={os.getpid()}", flush=True)
memfd = os.memfd_create("lend-qa-refs")
os.ftruncate(memfd, PAGE)
page = mmap.mmap(memfd, PAGE)
page[0] = 1
va = ctypes.addressof(ctypes.c_char.from_buffer(page))
control = entry(os.open("/proc/self/pagemap", os.O_RDONLY), va) & FRAME
r, w = os.pipe()
measure(control)
spliced = ctypes.CDLL(None, use_errno=True).vmsplice(w, ctypes.byref(Iovec(va, PAGE)), 1, 0)
measure(control)
os.read(r, PAGE)
measure(control)
print(f"CONTROL pfn={control:#x} spliced={spliced}", flush=True)
maps = [line.split() for line in open(f"/proc/{pid}/maps")]
bo = [[int(x, 16) for x in m[0].split("-")] for m in maps if len(m) == 6 and m[5].startswith("/dev/dri/")]
bo = [lo for lo, hi in bo if hi - lo == size]
print(f"BO mappings={len(bo)} pages={size // PAGE}", flush=True)
if len(bo) != 1 or len(given) != size // PAGE:
    sys.exit(1)
ram_pfn = pfn_of_ram()
for i, (kind, frame) in enumerate(given):
    pfn = ram_pfn(frame) if kind == "ram" else frame
    got = measure(pfn) if pfn <= FRAME else 0
    print(f"PAGE index={i} kind={kind} frame={frame:#x} pfn={pfn:#x} entry={got}", flush=True)
'''
#: R6-B3 (qa round 6): set_ftrace_filter as the kernel resolved the pin tracer's patterns (Linux mm/gup.c, dma-buf.c)
PIN_FILTER = ("__get_user_pages", "get_user_pages_remote", "get_user_pages", "get_user_pages_unlocked",
              "pin_user_pages_remote", "pin_user_pages", "pin_user_pages_unlocked", "memfd_pin_folios",
              "get_user_pages_fast_only", "get_user_pages_fast", "pin_user_pages_fast", "dma_buf_dynamic_attach",
              "dma_buf_attach", "dma_buf_pin")
OTHER_LEASE, OTHER_FRAMES = 18, 0xE80000   # another borrower's window, for the wrong-lease negative
REUSED_LEASE, REUSED_LENDER = 16, ("qubes-virtgpu-h", 2766)   # d8's earlier window, for the reused-window-id negative

EXEC_STACK = ["get_user_pages_remote", "get_arg_page", "{copy}", "do_execveat_common.isra.0",
              "__x64_sys_execve", "x64_sys_call", "do_syscall_64", "entry_SYSCALL_64_after_hwframe"]
VMSPLICE_STACK = ["__iov_iter_get_pages_alloc", "iov_iter_get_pages2", "iter_to_pipe", "vmsplice_to_pipe",
                  "__x64_sys_vmsplice", "x64_sys_call", "do_syscall_64", "entry_SYSCALL_64_after_hwframe"]
# privcmd-lend.c's fault path (privcmd lane 6ced75c76b17), a pin directly under privcmd's ioctl, and (F6, qa round 4)
# the same under a built-in privcmd's OPEN, whose frames carry no module tag once lend_* helpers are inlined
LEND_PATH_STACK = ["pin_user_pages_remote", "lend_follow_pfnmap", "lend_resolve", "lend_fault_slot", "lend_fault_work",
                   "process_one_work", "worker_thread", "kthread", "ret_from_fork", "ret_from_fork_asm"]
BUILTIN_PIN_STACK = ["pin_user_pages_fast", "privcmd_lend_open", "privcmd_ioctl", "__x64_sys_ioctl", "x64_sys_call",
                     "do_syscall_64", "entry_SYSCALL_64_after_hwframe"]
IOCTL_PIN_STACK = ["pin_user_pages_fast", "privcmd_ioctl [xen_privcmd]", "__x64_sys_ioctl", "x64_sys_call",
                   "do_syscall_64", "entry_SYSCALL_64_after_hwframe"]


def _sym(frame: str) -> str:
    """A frame as the sym-offset option prints it: `name+0xoff/0xsize`, then the module if any (fixed offsets)."""
    name, _, module = frame.partition(" ")
    crc = zlib.crc32(name.encode())
    size = 0x80 + (crc & 0x3f0)
    return f"{name}+{(crc >> 12) % size:#x}/{size:#x}" + (f" {module}" if module else "")


def _gem(probe_placement: str, xorg2: str, gtt_bos: str, probe_attrs: str = " CPU_ACCESS_REQUIRED") -> str:
    return txt.gem_info([
        (1873, "Xorg", [(1, 8388608, "VRAM VISIBLE", " pin count 1 VRAM_CONTIGUOUS"),
                        (2, 8388608, xorg2, ""), (3, 65536, gtt_bos, " CPU_GTT_USWC")]),
        (2310, "qubes-virtgpu-h", [(1, 2097152, gtt_bos, " CPU_GTT_USWC")]),
        (PROBE_PID, "lend-probe", [(1, PAGES * PAGE, probe_placement, probe_attrs)]),
    ])


def _positive(root: Path, *, gtt_new_pages: bool, sym_offset: bool, gpu_same_frames: bool = False,
              gpu_swapped_in: bool = False, gpu_one_page_moved: bool = False, other_lease: bool = False,
              gtt_one_page_mapped: bool = False, reused_window_id: bool = False) -> dict:
    """One S06 run; gpu_same_frames builds the variant in which the GPU use left the BO in system memory,
    gpu_swapped_in the one in which it validated the swapped-out BO into GTT with new pages. The two variants of qa
    round 4 consume no extra randomness, so their other traces equal basic's: gpu_one_page_moved re-maps only the BO's
    first page to a new frame in the GPU use, and other_lease adds another borrower's window that maps the BO's GFN
    numbers to new frames of its own in evict-gtt and gpu-move (with gpu_same_frames, the BO keeps its frames), and
    gtt_one_page_mapped drops evict-gtt's LEND_MAP records of every BO page but the first. reused_window_id (R6-R89, qa
    round 6) adds to setup's traces, before the BO's window opens, another lender's window of d8 that privcmd traced with
    the BO window's id, its LEND_OPEN, and a Xen revoke chunk of it without its privcmd_lend_revoke; it draws no
    randomness either."""
    if root.exists():
        shutil.rmtree(root)
    cd = CaseDir(root, CASE, FLAGS, ARGV)
    cd.expect({"gpu_pci_slot": GPU, "slot": SLOT})
    sim.borrower_facts(cd, "gpu-a", 3_401_000_000_000)
    rng = random.Random(0x606)
    clk = sim.Clocks(-1_870_412, 11_482_337_190)
    ram = sim.Frames(rng, (0x210000, 0xE40000))
    mono0 = 3_402_700_000_000
    gup = tf.TraceText(8, tracer="function")
    exec_pid = [3101]
    probe_task = ("lend-probe", PROBE_PID)
    sym = (lambda frames: [_sym(f) for f in frames]) if sym_offset else list

    def record(obs, argv, stdout, t0, took=2 * MS, where="dom0"):
        """A dom0 command run by collect (python3): its execve shows in the function tracer."""
        pid = exec_pid[0]
        exec_pid[0] += rng.randint(3, 9)
        for i, copy in enumerate(("copy_string_kernel", "copy_strings.isra.0")):
            frames = sym([f.format(copy=copy) for f in EXEC_STACK])
            gup.function(clk.trace(t0 + 410 * US + i * 31 * US), ("python3", pid), rng.choice([1, 4, 6]), frames)
        cd.cmd(obs, argv, where, 0, stdout, "", t0, t0 + took)
        return t0 + took, pid

    def guest_check(obs, t0, frames, iomem, lend, bpcpu):
        tg = t0 + 165 * MS
        for p in range(PAGES):        # the TTM fault handler fills the PTE first (fixup_user_fault, retry)
            tg, _ = lend.fault(tg, gfn=FIRST_GFN + p, vcpu=1, bpcpu=bpcpu, frame=frames[p], iomem=iomem,
                               resolve_ns=rng.randint(14, 30) * US)
            tg += rng.randint(230, 410) * US
        t1 = tg + 40 * MS
        sim.guest(cd, obs, "gpu-a", ["check", "0", str(PAGES), "1"], t0, t1,
                  f"CHECK first=0 pages={PAGES} gen=1 bad=0 first_bad=-1\n")
        return t1

    def phase(name: str, t: int) -> tuple[xt.XenTrace, tf.TraceText]:
        x, lt = xt.XenTrace(8, clk.xen(t)), tf.TraceText(8)
        lend.retarget(x, lt, keep_linux=False)
        return x, lt

    def save(name: str, x: xt.XenTrace, lt: tf.TraceText) -> None:
        cd.file(f"{name}/xen-trace.bin", x.encode())
        cd.file(f"{name}/linux-trace.txt", lt.render())
        cd.file(f"{name}/linux-trace-clock.txt", tf.trace_clock_text("global"))

    rrng = random.Random(0x6063)        # R6-B3: the page-reference records draw from a generator of their own
    refs, refs_pid, control = tf.TraceText(8), [4207], 0x5A3E21

    def page_refs(when: str, step: str, t0: int, pages: dict, count: int, kind: str = "ram") -> int:
        """R6-B3, R6-R58 (qa round 6): collect's refs/<when>-<step> on the frames given (kind:frame) and its events in
        refs/linux-trace.txt: the control page's three reads (3, then 4 while the pipe holds it, then 3 again), then one
        per BO page: a ram frame read at its dom0 pfn (M2P) with its entry and TTM's count, an iomem frame read past
        dom0's memmap, with no entry and no page_ref"""
        pid = refs_pid[0]
        refs_pid[0] += rrng.randint(3, 9)
        for i, copy in enumerate(("copy_string_kernel", "copy_strings.isra.0")):    # its execve, as record() shows
            gup.function(clk.trace(t0 + 410 * US + i * 31 * US), ("python3", pid), rrng.choice([1, 4, 6]),
                         sym([f.format(copy=copy) for f in EXEC_STACK]))
        cpu, ns = rrng.choice([0, 3, 5]), clk.trace(t0 + 38 * MS)
        pfn = {p: _m2p(pages[p]) if kind == "ram" else pages[p] for p in range(PAGES)}
        entry = 8 if kind == "ram" else 0
        for frame, n in [(control, 3), (control, 4), (control, 3)] + [(pfn[p], count if entry else None)
                                                                         for p in range(PAGES)]:
            refs.event(ns, ("python3", pid), cpu, f"kpf_read: (kpageflags_read+0x0/0x30) pos={frame * 8}")
            if n is not None:
                refs.event(ns + 1_800, ("python3", pid), cpu, "page_ref: (stable_page_flags+0x0/0x370) "
                           f"page={0xFFFFEA0000000000 + frame * 64:#x} refcount={n}")
            ns += 7_400
        stdout = (f"SELF pid={pid}\nCONTROL pfn={control:#x} spliced={PAGE}\nBO mappings=1 pages={PAGES}\n"
                  + "".join(f"PAGE index={p} kind={kind} frame={pages[p]:#x} pfn={pfn[p]:#x} entry={entry}\n"
                            for p in range(PAGES)))
        given = [f"{kind}:{pages[p]:#x}" for p in range(PAGES)]
        cd.cmd(f"refs/{when}-{step}", ["python3", "-c", REFS_SCRIPT, when, str(PROBE_PID), str(PAGES * PAGE), *given],
               "dom0", 0, stdout, "", t0, t0 + 52 * MS)
        return t0 + 52 * MS

    t, _ = record("debugfs-name", ["cat", f"{DRI}/name"], txt.dri_name(GPU), mono0)
    # R6-B4 (qa round 6): collect's window records (lab.expected_window) before the probe starts; dom0's backend tree
    # also lists another opted-in qube's window (d8)
    cd.cmd("window-xid", ["xl", "domid", "gpu-a"], "dom0", 0, "7\n", "", t + 1 * MS, t + 2 * MS)
    cd.cmd("window-xenstore", ["xenstore-ls", "-f", "/local/domain/0/backend"], "dom0", 0, txt.xenstore_ls(
        [(f"/local/domain/0/backend/virtio/{dom}{key}", value) for dom in (7, 8) for key, value in
         (("", ""), ("/0", ""), ("/0/shm_base", f"{FIRST_GFN << 12:#x}"), ("/0/shm_size", f"{WINDOW_NR << 12:#x}"),
          ("/0/state", "4"), ("/0/type", "virtio,device16"))]), "", t + 2 * MS, t + 4 * MS)
    probe = sim.Session()
    p0 = t + 5 * MS
    xs, lts = xt.XenTrace(8, clk.xen(p0 + 2 * MS)), tf.TraceText(8)
    lend = sim.Lending(xs, lts, clk, dom=7, lease=17, window=9, server=1, first_gfn=FIRST_GFN, nr=WINDOW_NR,
                       seq0=95)
    if reused_window_id:   # d8's window as window-xenstore lists it, opened on other CPUs while the probe starts
        other = sim.Lending(xs, lts, clk, dom=8, lease=REUSED_LEASE, window=9, server=1, first_gfn=FIRST_GFN,
                            nr=WINDOW_NR)
        other.chunk(other.open(p0 + 2_100 * US, REUSED_LENDER, 1, 4) + 200 * US, 4, FIRST_GFN + 0x100, 16)
    t = probe.exch(p0 + 6 * MS, "restrict 7", ["RESTRICT dom=7 result=ok"]) + 300 * US
    probe.send(t, f"open 7 {FIRST_GFN:#x} {WINDOW_NR}")
    t = lend.open(t + 40 * US, probe_task, 3, 2)
    t = probe.recv(t + 30 * US, f"OPEN dom=7 first_gfn={FIRST_GFN:#x} nr={WINDOW_NR} result=ok fd=4") + 250 * US
    t = probe.exch(t, f"bo b {PAGES * PAGE} vram",
                   [f"BO name=b bytes={PAGES * PAGE} domain=vram handle=1 result=ok"], took=900 * US) + 200 * US
    t = probe.exch(t, "mmap b rw", ["MMAP name=b prot=rw result=ok"]) + 200 * US
    slot = lend.add_slot(SLOT, 12, FIRST_GFN, PAGES, VA, True)
    t = probe.exch(t, f"slot-add {SLOT} b {FIRST_GFN:#x} {PAGES} rw",
                   [f"SLOT op=add slot={SLOT} gfn={FIRST_GFN:#x} nr={PAGES} prot=rw result=ok"], took=270 * US)
    t = probe.exch(t + 200 * US, "pattern b 1", [f"PATTERN name=b gen=1 pages={PAGES} result=ok"], took=380 * US)
    bar = {p: BAR_BASE + p for p in range(PAGES)}  # PV dom0: identity frames, the pfn is the machine frame
    t = guest_check("guest-check-setup", t, bar, True, lend, 5) + 3 * MS
    t = probe.exch(t, "memfd g 1", ["MEMFD name=g pages=1 result=ok"]) + 200 * US
    t = probe.exch(t, "mmap g rw", ["MMAP name=g prot=rw result=ok"]) + 200 * US
    probe.send(t + 300 * US, "gup-control g")
    tv = clk.trace(t + 341 * US)
    gup.function(tv, probe_task, 3, sym(["get_user_pages_fast", *VMSPLICE_STACK]))
    gup.function(tv + 6_100, probe_task, 3,
                 sym(["__get_user_pages", "__gup_longterm_locked", "gup_fast_fallback", "get_user_pages_fast",
                      *VMSPLICE_STACK]))
    t = probe.recv(t + 420 * US, f"GUP_CONTROL name=g pid={PROBE_PID} result=ok") + 3 * MS
    save("setup", xs, lts)
    t = page_refs("during", "setup", t, bar, 1, "iomem") + 2 * MS   # R6-R58: the BO in VRAM, after its phase

    frames, lent = {"setup": bar}, None
    for dom_name, before, after, pcpu, bpcpu in (
            ("vram", _gem("VRAM VISIBLE", "VRAM VISIBLE", "GTT"), _gem("GTT", "GTT", "GTT"), 6, 4),
            ("gtt", _gem("GTT", "GTT", "GTT"), _gem("CPU", "CPU", "CPU"), 2, 7)):
        t, _ = record(f"gem-info-before-{dom_name}", ["cat", f"{DRI}/amdgpu_gem_info"], before, t + 2 * MS)
        x, lt = phase(f"evict-{dom_name}", t + 2 * MS)
        t0 = t + 5 * MS
        _, pid = record(f"evict-{dom_name}", ["cat", f"{DRI}/amdgpu_evict_{dom_name}"], "0\n", t0, took=14 * MS)
        lend.callback(t0 + 1_900 * US, ("cat", pid), pcpu, pcpu + 1, slot, start=VA, end=VA + PAGES * PAGE,
                      event=tf.MMU_NOTIFY_CLEAR)
        t = t0 + 16 * MS
        keep = dom_name == "gtt" and not gtt_new_pages
        if lent is not None:      # R6-B3: the step before's pages once this move revoked them: TTM's count, 0 if released
            t = page_refs("before", dom_name, t, lent, 1 if keep else 0) + MS
        t, _ = record(f"gem-info-after-{dom_name}", ["cat", f"{DRI}/amdgpu_gem_info"], after, t + 2 * MS)
        frames[dom_name] = frames["vram"] if keep else {p: ram.new() for p in range(PAGES)}
        t = guest_check(f"guest-check-{dom_name}", t + 3 * MS, frames[dom_name], False, lend, bpcpu) + 3 * MS
        t = page_refs("during", dom_name, t, frames[dom_name], 1) + 2 * MS
        lent = frames[dom_name]
        if other_lease and dom_name == "gtt":
            _other_maps(x, clk.xen(t), OTHER_FRAMES)
        if gtt_one_page_mapped and dom_name == "gtt":
            x.recs = [r for r in x.recs if r.event != xt.LEND_MAP or r.tags.get("gfn") == FIRST_GFN]
        save(f"evict-{dom_name}", x, lt)

    t, _ = record("gem-info-before-gpu", ["cat", f"{DRI}/amdgpu_gem_info"], _gem("CPU", "CPU", "CPU"), t + 2 * MS)
    x, lt = phase("gpu-move", t + 2 * MS)
    t0 = probe.send(t + 5 * MS, "gpu-use b")
    lend.callback(t0 + 610 * US, probe_task, 3, 2, slot, start=VA, end=VA + PAGES * PAGE, event=tf.MMU_NOTIFY_CLEAR)
    t = probe.recv(t0 + 2_300 * US, "GPU_USE name=b handle=1 result=ok") + 2 * MS
    t, _ = record("gem-info-after-gpu", ["cat", f"{DRI}/amdgpu_gem_info"],
                  _gem("GTT" if gpu_swapped_in else "VRAM VISIBLE", "CPU", "CPU"), t)
    moved = (frames["gtt"] if gpu_same_frames else {p: ram.new() for p in range(PAGES)} if gpu_swapped_in
             else {p: BAR_AFTER_GPU + p for p in range(PAGES)})
    if gpu_one_page_moved:
        moved = {**frames["gtt"], 0: OTHER_FRAMES + 2 * PAGES}
    gpu_vram = not (gpu_same_frames or gpu_swapped_in or gpu_one_page_moved)
    t = guest_check("guest-check-gpu", t + 3 * MS, moved, gpu_vram, lend, 6) + 3 * MS
    t = page_refs("during", "gpu", t, moved, 1, "iomem" if gpu_vram else "ram") + 2 * MS   # R6-R58
    if other_lease:
        _other_maps(x, clk.xen(t), OTHER_FRAMES + PAGES)
    save("gpu-move", x, lt)

    t = probe.exch(t + 2 * MS, "readback b 1", [f"READBACK name=b gen=1 pages={PAGES} bad=0 first_bad=-1"],
                   took=600 * US)
    probe.write(cd, "probe", ["lend-probe"], "dom0", 0, p0, t + 6 * MS)
    cd.file("lend-path-trace.txt", gup.render())
    cd.file("lend-path-trace-filter.txt", "".join(f"{name}\n" for name in PIN_FILTER))
    cd.file("lend-path-trace-clock.txt", tf.trace_clock_text("global"))
    cd.file("refs/linux-trace.txt", refs.render())
    cd.file("refs/linux-trace-probes.txt", "".join(f"{probe}\n" for probe in REF_PROBES))
    cd.file("refs/linux-trace-clock.txt", tf.trace_clock_text("global"))
    return {"t": t, "gup": gup, "clk": clk, "sym": sym}


def _m2p(frame: int) -> int:
    """R6-R58 (qa round 6): a fixed stand-in for PV dom0's M2P, a ram machine frame's dom0 pfn"""
    return 0x40000 + (frame & 0xFFFFF)


def _other_maps(x: xt.XenTrace, ns: int, base: int) -> None:
    """Another borrower's window (lease OTHER_LEASE) maps GFNs with the BO's numbers to frames from `base`."""
    for p in range(PAGES):
        x.map(1, ns + p * 3 * US, OTHER_LEASE, FIRST_GFN + p, base + p, 0, 1, 1)


def generate(fixtures: Path) -> None:
    runs = {name: _positive(fixtures / "positive" / CASE / name, gtt_new_pages=new, sym_offset=not new)
            for name, new in (("basic", False), ("gtt-new-pages", True))}
    runs["second-move-swap"] = _positive(fixtures / "positive" / CASE / "second-move-swap", gtt_new_pages=False,
                                         sym_offset=True, gpu_swapped_in=True)
    with tempfile.TemporaryDirectory(prefix="lend-qa-s06-") as tmp:
        _positive(Path(tmp) / "same", gtt_new_pages=False, sym_offset=True, gpu_same_frames=True)
        gpu_same = (Path(tmp) / "same/private/gpu-move/xen-trace.bin").read_bytes()
        _positive(Path(tmp) / "one", gtt_new_pages=False, sym_offset=True, gpu_one_page_moved=True)
        gpu_one = (Path(tmp) / "one/private/gpu-move/xen-trace.bin").read_bytes()
        _positive(Path(tmp) / "other", gtt_new_pages=False, sym_offset=True, gpu_same_frames=True, other_lease=True)
        other = {ph: (Path(tmp) / f"other/private/{ph}/xen-trace.bin").read_bytes() for ph in ("evict-gtt", "gpu-move")}
        _positive(Path(tmp) / "gtt-one", gtt_new_pages=False, sym_offset=True, gtt_one_page_mapped=True)
        gtt_one = (Path(tmp) / "gtt-one/private/evict-gtt/xen-trace.bin").read_bytes()
        _positive(Path(tmp) / "reused", gtt_new_pages=False, sym_offset=True, reused_window_id=True)
        reused = {name: (Path(tmp) / f"reused/private/setup/{name}").read_bytes()
                  for name in ("xen-trace.bin", "linux-trace.txt")}
    def extra_pin(run: dict, task: tuple[str, int], frames: list[str], stacks: bool = True):
        """The run's pin trace with one more traced call; stacks=False writes it as the function tracer does with
        func_stack_trace off, every call's line without its stack (F6, qa round 4)"""
        def mutate(d: Path):
            extra = tf.TraceText(8, tracer="function")
            extra.entries = list(run["gup"].entries)
            extra.function(run["clk"].trace(run["t"] - 400 * MS), task, 5, run["sym"](frames))
            if not stacks:
                extra.entries = [e for e in extra.entries if not e.text.startswith("<stack trace>")]
            (d / "private/lend-path-trace.txt").write_text(extra.render())
        return mutate

    def session_edit(d: Path, edit):
        path = d / "private/probe.session.tsv"
        path.write_text(edit(path.read_text()))

    def gup_on_bo(text: str) -> str:
        return text.replace("\tgup-control g\n", "\tgup-control b\n").replace("GUP_CONTROL name=g ", "GUP_CONTROL name=b ")

    def unmapped_at_add(text: str) -> str:
        return "".join(line for line in text.splitlines(keepends=True)
                       if not line.endswith(("\tmmap b rw\n", "\tMMAP name=b prot=rw result=ok\n")))

    def not_moved(d: Path):
        (d / "private/gem-info-after-vram.stdout").write_text(_gem("VRAM VISIBLE", "GTT", "GTT"))

    make_negative(fixtures, CASE, "gtt-new-pages", "lend-path-pin",
                  "lend-path-trace.txt: a pin_user_pages_remote call from the fault worker whose stack has "
                  "privcmd-lend.c's frames (lend_follow_pfnmap ... lend_fault_work), printed without sym-offset",
                  ["no-lend-path-pins"], extra_pin(runs["gtt-new-pages"], ("kworker/u33:2", 412), LEND_PATH_STACK))
    make_negative(fixtures, CASE, "basic", "lend-path-pin-module-tag",
                  "lend-path-trace.txt: a pin_user_pages_fast call made directly by privcmd_ioctl [xen_privcmd] "
                  "(no lend_ frame; only the module names it)", ["no-lend-path-pins"],
                  extra_pin(runs["basic"], ("lend-probe", PROBE_PID), IOCTL_PIN_STACK))
    make_negative(fixtures, CASE, "gtt-new-pages", "gup-on-bo",
                  "probe: the GUP control vmsplices the BO's VM_PFNMAP mapping instead of the memfd",
                  ["pin-tracer-control"], lambda d: session_edit(d, gup_on_bo))
    make_negative(fixtures, CASE, "gtt-new-pages", "bo-unmapped-at-add",
                  "probe: the session adds the slot without mapping the BO first (no `mmap b rw`)",
                  ["bo-mapped-before-add"], lambda d: session_edit(d, unmapped_at_add))
    make_negative(fixtures, CASE, "basic", "gpu-move-same-frames",
                  "gpu-move/xen-trace.bin: after `gpu-use b` the guest re-faults the system pages it had "
                  "(the BO did not move back to VRAM), so VRAM to GTT is the only counted move", ["counted-moves"],
                  lambda d: (d / "private/gpu-move/xen-trace.bin").write_bytes(gpu_same))
    make_negative(fixtures, CASE, "basic", "bo-not-moved",
                  "gem-info-after-vram: the probe BO is still VRAM VISIBLE", ["bo-moved"], not_moved)

    # decision 7 (round 3)
    def phase_trace(phase: str, edit):
        def mutate(d: Path):
            path = d / "private" / phase / "linux-trace.txt"
            path.write_text(edit(path.read_text()))
        return mutate

    def refaults_failed(text: str) -> str:
        """Every privcmd_lend_resolve after the evict callback's invalidate_end fails with EFAULT and no PTE."""
        head, sep, tail = text.partition("privcmd_lend_invalidate_end:")
        nl = tail.index("\n") + 1
        body, n = re.subn(r"frame=0x[0-9a-f]+ rc=0 reason=none", "frame=0x0 rc=-14 reason=no-pte", tail[nl:])
        if not sep or not n:
            raise SystemExit("S06 evict trace: no resolve after the callback")
        return head + sep + tail[:nl] + body

    def reclaim_hangs(text: str) -> str:
        """A kswapd0 reclaim callback over the slot starts 35 us before the evict callback and never ends."""
        m = re.search(r"^.* (\d+)\.(\d{6}): (privcmd_lend_invalidate_start: .* seq=)(\d+) event=\d+\n", text, re.M)
        hung = tf.TraceText(8).event(int(m[1]) * 1_000_000_000 + int(m[2]) * 1_000 - 35 * US, ("kswapd0", 97), 1,
                                     f"{m[3]}{int(m[4]) - 2} event=1")
        return text[:m.start()] + hung.render() + text[m.start():]

    make_negative(fixtures, CASE, "basic", "refault-resolve-failed",
                  "evict-vram/linux-trace.txt: after the evict callback every privcmd_lend_resolve fails "
                  "(rc=-14 reason=no-pte)", ["revoke-refault"], phase_trace("evict-vram", refaults_failed))
    make_negative(fixtures, CASE, "basic", "reclaim-callback-unclosed",
                  "evict-gtt/linux-trace.txt: a kswapd0 reclaim callback over the slot starts before the evict "
                  "callback and never ends", ["revoke-refault"], phase_trace("evict-gtt", reclaim_hangs))

    # F10 (qa round 4): every frame of the BO, only on the BO's own window, slot generation and lease
    def one_page_refaulted(text: str) -> str:
        """After the evict callback only the BO's first GFN faults again: the other GFNs' fault, resolve and reply
        records are gone, and the header's entry counts follow."""
        head, sep, tail = text.partition("privcmd_lend_invalidate_end:")
        nl = tail.index("\n") + 1
        kept, requests, dropped = [], set(), 0
        for line in tail[nl:].splitlines(keepends=True):
            gfn, req = re.search(r" gfn=(0x[0-9a-f]+) ", line), re.search(r" request=(\d+)", line)
            other = gfn is not None and int(gfn[1], 16) != FIRST_GFN
            if "privcmd_lend_fault:" in line and other:
                requests.add(req[1])
            if (other and ("privcmd_lend_fault:" in line or "privcmd_lend_resolve:" in line)) or (
                    "privcmd_lend_reply:" in line and req[1] in requests):
                dropped += 1
                continue
            kept.append(line)
        if len(requests) != PAGES - 1 or dropped != 3 * (PAGES - 1):
            raise SystemExit(f"S06 evict trace: dropped {len(requests)} faults and {dropped} records")
        return re.sub(r"entries-in-buffer/entries-written: (\d+)/(\d+)",
                      lambda m: f"entries-in-buffer/entries-written: {int(m[1]) - dropped}/{int(m[2]) - dropped}",
                      head + sep + tail[:nl] + "".join(kept), count=1)

    def renumbered(field: str, old: int, new: int, keep_last_reply: bool = False):
        """keep_last_reply: the phase's last line, a privcmd_lend_reply, keeps the old value, so that the phase still
        has an event of the BO's window (D2's binding) while its callback, revoke, faults and resolves move"""
        def edit(text: str) -> str:
            head, last = text.rstrip("\n").rsplit("\n", 1) if keep_last_reply else (text, "")
            if keep_last_reply and (" privcmd_lend_reply: " not in last or f" {field}={old} " not in last):
                raise SystemExit(f"S06 evict trace: its last line is no privcmd_lend_reply with {field}={old}")
            out, n = re.subn(rf" {field}={old} ", f" {field}={new} ", head)
            if not n:
                raise SystemExit(f"S06 evict trace: no {field}={old}")
            return out + "\n" + last + "\n" if keep_last_reply else out
        return edit

    make_negative(fixtures, CASE, "basic", "one-page-moved",
                  "gpu-move/xen-trace.bin: the GPU use maps one of the BO's 64 GFNs to a new frame while the other 63 "
                  "keep their system frames, so only VRAM to GTT moved the whole BO", ["counted-moves"],
                  lambda d: (d / "private/gpu-move/xen-trace.bin").write_bytes(gpu_one))
    make_negative(fixtures, CASE, "basic", "one-page-refaulted",
                  "evict-vram/linux-trace.txt: after the evict callback only the BO's first GFN faults and resolves "
                  "again; the other 63 GFNs show no refault", ["revoke-refault"],
                  phase_trace("evict-vram", one_page_refaulted))
    make_negative(fixtures, CASE, "basic", "refault-other-window",
                  "evict-vram/linux-trace.txt: the phase's callback, revoke and refaults are all on window 10, another "
                  "window with the same generation number; the BO's window 9 shows only the phase's last reply",
                  ["revoke-refault"],
                  phase_trace("evict-vram", renumbered("window", 9, 10, keep_last_reply=True)))
    make_negative(fixtures, CASE, "basic", "refault-other-generation",
                  "evict-vram/linux-trace.txt: the phase's callback and resolves carry slot generation 13, not the BO "
                  "slot's generation 12", ["revoke-refault"], phase_trace("evict-vram", renumbered("gen", 12, 13)))

    def other_lease(d: Path):
        for ph, data in other.items():
            (d / "private" / ph / "xen-trace.bin").write_bytes(data)

    make_negative(fixtures, CASE, "basic", "move-other-lease",
                  "evict-gtt and gpu-move xen-trace.bin: another borrower's window (lease 18) maps GFNs with the BO's "
                  "numbers to new frames, while the BO's own lease 17 keeps its system frames through the GPU use",
                  ["counted-moves"], other_lease,
                  files=["private/evict-gtt/xen-trace.bin", "private/gpu-move/xen-trace.bin"])

    # sweep (qa round 4): the GTT eviction's re-maps cover the whole BO; the GPU is named by a full PCI address
    make_negative(fixtures, CASE, "basic", "gtt-one-page-remapped",
                  "evict-gtt/xen-trace.bin: after the GTT eviction Xen re-maps only the BO's first GFN; the other 63 "
                  "have no LEND_MAP", ["gtt-same-pages-correct-bytes"],
                  lambda d: (d / "private/evict-gtt/xen-trace.bin").write_bytes(gtt_one))

    def no_slot(d: Path):
        path = d / "expect.json"
        path.write_text(path.read_text().replace(f'"gpu_pci_slot": "{GPU}"', '"gpu_pci_slot": ""'))

    make_negative(fixtures, CASE, "basic", "gpu-slot-empty",
                  "expect.json: the context leaves gpu_pci_slot empty, so any DRM device's debugfs name matches",
                  ["debugfs-identity"], no_slot)

    # F6 (qa round 4): a pin trace without stacks cannot show a lend-path frame; a built-in privcmd's frames have no tag
    make_negative(fixtures, CASE, "basic", "pin-trace-no-stacks",
                  "lend-path-trace.txt: written with func_stack_trace off, every traced call without its stack, among "
                  "them a pin_user_pages_remote call from the lend path's fault worker",
                  ["no-lend-path-pins", "pin-tracer-control"],
                  extra_pin(runs["basic"], ("kworker/u33:2", 412), LEND_PATH_STACK, stacks=False))
    make_negative(fixtures, CASE, "basic", "lend-path-pin-builtin",
                  "lend-path-trace.txt: a pin_user_pages_fast call under privcmd_lend_open and privcmd_ioctl of a "
                  "built-in privcmd, with no module tag and no lend_ frame", ["no-lend-path-pins"],
                  extra_pin(runs["basic"], ("lend-probe", PROBE_PID), BUILTIN_PIN_STACK))

    def gem_before_late(d: Path):
        """D2 (qa round 5): gem-info-before-vram, the listing that shows the BO in VRAM, was taken 1 ms after the read of
        amdgpu_evict_vram ended"""
        end = json.loads((d / "private/evict-vram.cmd.json").read_text())["t1_mono_ns"] + MS
        path = d / "private/gem-info-before-vram.cmd.json"
        rec = json.loads(path.read_text())
        shift = end - rec["t0_mono_ns"]
        for k in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"):
            rec[k] += shift
        path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")

    make_negative(fixtures, CASE, "basic", "gem-info-before-after-evict",
                  "gem-info-before-vram.cmd.json: the listing that shows the BO in VRAM was taken 1 ms after the VRAM "
                  "eviction, so it is no placement from before the move", ["bo-moved"], gem_before_late)

    # L1 (diag5): the borrower's own xen-vhost-frontend held the window's lend session when the probe opened it
    make_negative(fixtures, CASE, "basic", "window-held",
                  "probe-holders.stdout: right before the probe started, xen-vhost-frontend@7.service (pid 50798), the "
                  "borrower's frontend, held a lend session, so the probe was not the window's only lender",
                  ["borrower-window-probe-only"],
                  lambda d: (d / "private/probe-holders.stdout").write_text(
                      "pid=50798 unit=xen-vhost-frontend@7.service\nHOLDERS 1\n"))

    # R6-B3 (qa round 6): the pin tracer's filter and clock, as collect read them back from its tracefs instance
    make_negative(fixtures, CASE, "basic", "pin-filter-gup-only",
                  "lend-path-trace-filter.txt: the kernel resolved the pin tracer's filter to GUP entry points only, with "
                  "no dma_buf_attach, dma_buf_dynamic_attach, dma_buf_pin or memfd_pin_folios, so no DMA-BUF attachment "
                  "or folio pin could be traced", ["pin-tracer-control"],
                  lambda d: (d / "private/lend-path-trace-filter.txt").write_text(
                      "".join(f"{name}\n" for name in PIN_FILTER if not name.startswith(("dma_buf_", "memfd_")))))
    make_negative(fixtures, CASE, "basic", "pin-trace-local-clock",
                  "lend-path-trace-clock.txt: the pin tracer's instance ran on the per-CPU local clock",
                  ["pin-tracer-control"],
                  lambda d: (d / "private/lend-path-trace-clock.txt").write_text(tf.trace_clock_text("local")))

    # R6-B3 (qa round 6): the BO's driver pages and TTM pins across the borrower's faults, by measured counts
    def page_ref(record: str, read: int, delta: int):
        """refs/linux-trace.txt with the count of refs/<record>'s read'th read (0-2: the control page's) changed by
        delta"""
        def mutate(d: Path):
            pid = re.search(r"^SELF pid=(\d+)$", (d / f"private/refs/{record}.stdout").read_text(), re.M)[1]
            path = d / "private/refs/linux-trace.txt"
            lines = path.read_text().split("\n")
            line = [i for i, text in enumerate(lines) if f"-{pid} " in text and "page_ref:" in text][read]
            m = re.search(r"refcount=(\d+)$", lines[line])
            lines[line] = lines[line][:m.start(1)] + str(int(m[1]) + delta)
            path.write_text("\n".join(lines))
        return mutate

    make_negative(fixtures, CASE, "basic", "lend-path-page-ref",
                  "refs/linux-trace.txt: lent after the borrower's fault in evict-vram, the BO's first page counts one "
                  "reference more than once evict-gtt revoked it and while lent again: a reference the lend path held",
                  ["no-lend-path-refs"], page_ref("during-vram", 3, 1))
    make_negative(fixtures, CASE, "basic", "refs-control-unchanged",
                  "refs/linux-trace.txt: in refs/during-vram the control page counts 3 while the pipe held its "
                  "vmsplice'd reference too, so the instrument read no reference count", ["no-lend-path-refs"],
                  page_ref("during-vram", 1, -1))
    make_negative(fixtures, CASE, "basic", "bo-pinned-while-lent",
                  "gem-info-after-vram: the BO's line has `pin count 1` while it is lent", ["no-lend-path-refs"],
                  lambda d: (d / "private/gem-info-after-vram.stdout").write_text(
                      _gem("GTT", "GTT", "GTT", " pin count 1 CPU_ACCESS_REQUIRED")))

    # R6-R58 (qa round 6): each measurement reads the frames the lend path resolved, judged by each frame's kind
    def refs_page(d: Path, record: str, index: int, edit) -> None:
        path = d / f"private/refs/{record}.stdout"
        lines = path.read_text().split("\n")
        n = next(i for i, text in enumerate(lines) if text.startswith(f"PAGE index={index} "))
        lines[n] = edit(lines[n])
        path.write_text("\n".join(lines))

    def refs_lines(d: Path, record: str) -> tuple[Path, list[str], list[int]]:
        """refs/linux-trace.txt's lines, and the indices of refs/<record>'s instrument events among them"""
        pid = re.search(r"^SELF pid=(\d+)$", (d / f"private/refs/{record}.stdout").read_text(), re.M)[1]
        path = d / "private/refs/linux-trace.txt"
        lines = path.read_text().split("\n")
        return path, lines, [i for i, text in enumerate(lines) if f"-{pid} " in text
                             and ("kpf_read:" in text or "page_ref:" in text)]

    def pagemap_shape(d: Path) -> None:
        """every PAGE line as 8ee6ca6's pagemap read printed it on the target"""
        for path in sorted((d / "private/refs").glob("*.stdout")):
            path.write_text(re.sub(r"^PAGE index=(\d+) .*$", r"PAGE index=\1 present=0 pfn=0x0", path.read_text(),
                                   flags=re.M))

    def frame_not_resolved(d: Path) -> None:
        refs_page(d, "during-gpu", 0, lambda line: re.sub(r"frame=(0x[0-9a-f]+)",
                                                          lambda m: f"frame={int(m[1], 16) + 0x40:#x}", line))

    def ram_past_memmap(d: Path) -> None:
        """the first page, a ram frame, read with no entry (an untranslated machine frame on PV dom0), so no page_ref"""
        refs_page(d, "during-gpu", 0, lambda line: line.replace(" entry=8", " entry=0"))
        path, lines, mine = refs_lines(d, "during-gpu")
        del lines[mine[7]]       # the control's three reads are mine[0:6]; the first page's kpf_read, then its page_ref
        path.write_text("\n".join(lines))

    def iomem_with_page(d: Path) -> None:
        """the first page, an iomem frame, read with an entry and a counted page_ref of a struct page"""
        refs_page(d, "during-setup", 0, lambda line: line.replace(" entry=0", " entry=8"))
        path, lines, mine = refs_lines(d, "during-setup")
        read = lines[mine[6]]
        pos = int(re.search(r"pos=(\d+)", read)[1])
        lines.insert(mine[6] + 1, read[:read.index("kpf_read:")] + "page_ref: (stable_page_flags+0x0/0x370) "
                     f"page={0xFFFFEA0000000000 + pos // 8 * 64:#x} refcount=1")
        path.write_text("\n".join(lines))

    make_negative(fixtures, CASE, "basic", "refs-pagemap-shape",
                  "refs/*: every PAGE line is `present=0 pfn=0x0`, as 8ee6ca6's pagemap read printed it on the target: the "
                  "page walker skips TTM's VM_PFNMAP mapping of the BO, so the measurement read no BO frame",
                  ["no-lend-path-refs"], pagemap_shape,
                  [f"private/refs/{n}.stdout" for n in ("before-gtt", "during-gpu", "during-gtt", "during-setup",
                                                        "during-vram")])
    make_negative(fixtures, CASE, "basic", "refs-frames-not-resolved",
                  "refs/during-gpu: its first PAGE line names a frame 0x40 above the one collect gave it, gpu-move's last "
                  "rc=0 resolve of that GFN", ["no-lend-path-refs"], frame_not_resolved)
    make_negative(fixtures, CASE, "second-move-swap", "refs-ram-frame-no-entry",
                  "refs/during-gpu: the first page, a ram frame, read past dom0's memmap (entry=0, no page_ref), as an "
                  "untranslated machine frame reads on PV dom0", ["no-lend-path-refs"], ram_past_memmap,
                  ["private/refs/during-gpu.stdout", "private/refs/linux-trace.txt"])
    make_negative(fixtures, CASE, "basic", "refs-iomem-struct-page",
                  "refs/during-setup: the first page, an iomem frame of the BO's VRAM, read with an entry and a counted "
                  "page_ref: a struct page that the lend path's revokes do not account for", ["no-lend-path-refs"],
                  iomem_with_page, ["private/refs/during-setup.stdout", "private/refs/linux-trace.txt"])

    # R6-B4 (qa round 6): the probe bound to the borrower's window, guest-check-setup judged, the phases' clocks
    make_negative(fixtures, CASE, "basic", "window-xid-other-domain",
                  "window-xid: `xl domid gpu-a` printed 8, another opted-in qube's XID, while the probe restricted its "
                  "fd to d7 and opened d7's window", ["counted-moves", "gtt-same-pages-correct-bytes", "revoke-refault"],
                  lambda d: (d / "private/window-xid.stdout").write_text("8\n"))
    make_negative(fixtures, CASE, "basic", "guest-check-setup-bad",
                  "guest-check-setup: the guest's first check read 4 of the BO's pages wrong", ["data-correct"],
                  lambda d: (d / "private/guest-check-setup.stdout").write_text(
                      f"CHECK first=0 pages={PAGES} gen=1 bad=4 first_bad=2\n"))
    make_negative(fixtures, CASE, "basic", "phase-local-clock",
                  "evict-vram/linux-trace-clock.txt: the VRAM eviction's trace ran on the per-CPU local clock, so its "
                  "events cannot be ordered against the other phases'", ["counted-moves", "gtt-same-pages-correct-bytes", "revoke-refault"],
                  lambda d: (d / "private/evict-vram/linux-trace-clock.txt").write_text(tf.trace_clock_text("local")))

    # R6-R16 (qa round 6): the RESTRICT before the OPEN, guest-check-setup of PATTERN's generation and begun after the SLOT
    # add and PATTERN, the final READBACK after the last move
    def moved(words: tuple[str, ...], to: str, by: int):
        """session_edit's edit: the probe session's lines that begin with one of `words` (a command and its reply's key)
        moved to `by` ns after the first line that begins with `to`, as far apart as they were, the session in time order"""
        def edit(text: str) -> str:
            rows = [line.split("\t", 2) for line in text.splitlines()]
            at = {line.split()[0]: int(ns) for ns, _, line in reversed(rows)}
            shift = at[to] + by - at[words[0]]
            rows = [[str(int(ns) + shift) if line.split()[0] in words else ns, stream, line] for ns, stream, line in rows]
            return "".join("\t".join(row) + "\n" for row in sorted(rows, key=lambda row: int(row[0])))
        return edit

    make_negative(fixtures, CASE, "basic", "restrict-after-open",
                  "probe: the session opened the borrower's window on an unrestricted fd and restricted the fd to the "
                  "borrower only after the OPEN", ["counted-moves", "gtt-same-pages-correct-bytes", "revoke-refault"],
                  lambda d: session_edit(d, moved(("restrict", "RESTRICT"), "OPEN", 50 * US)))
    make_negative(fixtures, CASE, "basic", "guest-check-setup-other-gen",
                  "guest-check-setup: the guest's first check found generation 2's pattern on every page, not the "
                  "generation 1 that the probe's PATTERN wrote", ["data-correct"],
                  lambda d: (d / "private/guest-check-setup.stdout").write_text(
                      f"CHECK first=0 pages={PAGES} gen=2 bad=0 first_bad=-1\n"))
    make_negative(fixtures, CASE, "basic", "guest-check-setup-before-pattern",
                  "probe: PATTERN ran only after guest-check-setup ended, 1 ms before `memfd g 1`, so the guest's first "
                  "check cannot have read the probe's pattern", ["data-correct"],
                  lambda d: session_edit(d, moved(("pattern", "PATTERN"), "memfd", -MS)))
    make_negative(fixtures, CASE, "basic", "guest-check-setup-before-slot",
                  "probe: the SLOT add ran only after guest-check-setup ended, 1 ms before `memfd g 1`, so the guest's "
                  "first check cannot have read the BO through the slot", ["data-correct"],
                  lambda d: session_edit(d, moved(("slot-add", "SLOT"), "memfd", -MS)))
    make_negative(fixtures, CASE, "basic", "readback-before-gpu-move",
                  "probe: the final READBACK ran 1 ms before `gpu-use b`, so it does not show the BO's bytes after its "
                  "last move", ["data-correct"],
                  lambda d: session_edit(d, moved(("readback", "READBACK"), "gpu-use", -MS)))

    # R6-R38 (qa round 6): the final READBACK reads back the lent BO (b) with the generation PATTERN wrote (1)
    def final_readback(name: str, gen: int):
        """session_edit's edit: the session's last `readback b 1` and its READBACK reply name another buffer or
        generation"""
        def edit(text: str) -> str:
            for old, new in (("\treadback b 1\n", f"\treadback {name} {gen}\n"),
                             ("\tREADBACK name=b gen=1 ", f"\tREADBACK name={name} gen={gen} ")):
                head, found, tail = text.rpartition(old)
                assert found, old
                text = head + new + tail
            return text
        return edit

    make_negative(fixtures, CASE, "basic", "readback-other-buffer",
                  "probe: the final readback read back buffer g2 (READBACK name=g2 gen=1, all pages correct), not the lent "
                  "BO b", ["data-correct"], lambda d: session_edit(d, final_readback("g2", 1)))
    make_negative(fixtures, CASE, "basic", "readback-other-gen",
                  "probe: the final readback of the BO checked generation 9 (READBACK name=b gen=9, all pages correct), not "
                  "the generation 1 that PATTERN wrote", ["data-correct"], lambda d: session_edit(d, final_readback("b", 9)))
    make_negative(fixtures, CASE, "basic", "gpu-move-trace-empty",
                  "gpu-move/xen-trace.bin is empty while gpu-move's Linux trace shows its faults and revoke: a capture gap "
                  "(R6-R53)", ["trace-covers-operation"], lambda d: (d / "private/gpu-move/xen-trace.bin").write_bytes(b""))
    make_negative(fixtures, CASE, "basic", "reused-window-id-revoke-lost",
                  "setup's traces: before the BO's window, another lender opened d8's window, which privcmd traced with the "
                  "BO window's id 9 and Xen as lease 16, and Xen revoked a chunk of it whose privcmd_lend_revoke the "
                  "capture lost (R6-R89)", ["trace-covers-operation"],
                  lambda d: [(d / "private/setup" / name).write_bytes(data) for name, data in reused.items()],
                  files=["private/setup/xen-trace.bin", "private/setup/linux-trace.txt"])
