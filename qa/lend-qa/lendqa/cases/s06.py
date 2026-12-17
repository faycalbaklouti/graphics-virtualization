"""S06: the selected amdgpu BO really moves while lent, with no pin on the lend path; allgpu (PLAN A3): on an Intel host,
an i915 BO, moved twice by a shrink and a reclaim."""
from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path

from .. import ftrace, lending
from ..common import (BORROWER_ABLATION_EXEMPT, CGROUP, DISPLACE_MIN, EAGAIN, I915_DROP, I915_MOVES, LENDER_SCOPE, LENDER_UNIT,
                      MANIFEST, NOUVEAU_MOVES, NOUVEAU_PIN_FUNCTIONS, PIN_FUNCTIONS, REF_EVENTS, REF_PROBES, REFS_SCRIPT,
                      TT_SHRINK, WRITE, bound_borrower_checks, brief, drained, guest_args, linux, memory_stat,
                      probe_only_check, reclaim_request, trace_coverage, trace_setting, traced_text, xen, xenstore_window)
from ..flags import csv
from ..probelines import first, parse, session_out
from ..raw import CaseData, Cmd, Unbound, Unparseable
from ..verdict import Outcome, Report, all_ok

PLACEMENTS = ("VRAM VISIBLE", "MMIO REMAP", "VRAM", "GTT", "CPU", "GDS", "GWS", "OA", "PREEMPTIBLE",
              "DOORBELL", "NPA", "NONE", "UNKNOWN")
VRAM = ("VRAM VISIBLE", "VRAM")
MOVES = {"vram": (VRAM, ("GTT",)), "gtt": (("GTT",), ("CPU",)), "gpu": (("GTT", "CPU"), VRAM)}
#: A28 (qa round 3b): the first counted move must be VRAM to GTT; the others' placements are recorded, since a counted
#: second move may be a re-validation into VRAM or a TTM swap-out and swap-in
REQUIRED_MOVES = ("vram",)
_CLOCK = ("each phase's linux-trace-clock.txt is tracefs' trace_clock, a host-wide setting that collect writes before "
          "every phase: another phase's copy holds the same bytes, so no check can tell them apart")
ABLATION_EXEMPT = {**BORROWER_ABLATION_EXEMPT,
                   **{(check, "*/linux-trace-clock.txt", "other"): _CLOCK
                      for check in ("revoke-refault", "counted-moves", "gtt-same-pages-correct-bytes",
                                    "bo-mapped-before-add", "host-visible-ram-only")},
                   # R6-R58 (qa round 6): no-lend-path-refs reads the phases' traces through phase_traces too, and the
                   # page-reference instrument's tracefs instance, whose trace_clock collect sets to global as well
                   ("no-lend-path-refs", "*/linux-trace-clock.txt", "other"):
                       "every phase's and the page-reference instrument's linux-trace-clock.txt is a trace_clock that "
                       "collect sets to global: another directory's copy holds the same bytes, so no check can tell them "
                       "apart"}
DEBUGFS_NAME = re.compile(r"(/sys/kernel/debug/dri/[^/\s]+)/name")
#: F6 (qa round 4): privcmd's own symbols on the lend path in a built-in privcmd (CONFIG_XEN_PRIVCMD=y), where no module
#: tag names them and its lend_* helpers may be inlined into privcmd_lend_open or the ioctl path
BUILTIN_LEND_SYMBOLS = ("privcmd_lend_", "privcmd_ioctl")
#: R6-B3 (qa round 6): the page-reference instrument's snapshot (collectors.lab.RefTrace), and what amdgpu_bo_print_info
#: adds to a BO's line for a TTM pin (`pin count N`, N > 0) or a DMA-BUF export or import
REFS = "refs/linux-trace.txt"
GEM_PIN = re.compile(r"\bpin count \d+")
GEM_DMA_BUF = re.compile(r"\b(?:exported as|imported from) ino:")
#: allgpu (PLAN A3): what S06 reads of the lent BO's render fd's fdinfo on an Intel host (Linux v7.3.7
#: drivers/gpu/drm/drm_file.c:845-863 drm_fdinfo_print_size(), i915_drm_client.c:73-109 show_meminfo())
FDINFO_DRIVER = re.compile(r"^drm-driver:\t(\S+)$", re.M)
FDINFO_SIZE = re.compile(r"^drm-(total|resident)-system0:\t(\d+)( KiB| MiB)?$", re.M)
FDINFO_UNITS = {None: 1, " KiB": 1 << 10, " MiB": 1 << 20}
#: round 6 (review 5 F1): S06's lend-probe sessions on an Intel host, exactly: in order, each command collect sends, as
#: `id=<n> <command>` with n counting from 1, and the one line lend-probe answers it with, `<KEY> id=<n> <fields>`
#: (RAW-FORMAT.md 2.1). Tokens are one ASCII space apart; each {name} is a number in canonical decimal ({name:x}: 0x and
#: lower-case hex, {name:s}: -1 too), the same text wherever it recurs. MMAP, SLOT op=add, PATTERN and READBACK show the
#: lent BO's one mapping: its address {addr}, its length (the BO's {bytes}) and its tag, 1 as lend-probe's first mapping,
#: which `pattern b` wrote into the BO's pages as their generation, the one the guest's checks and READBACK read back. A
#: buffer unmapped and mapped again gets another tag, even at the same address
LENDER_SESSION = (
    ("restrict {dom}", "RESTRICT dom={dom} result=ok"),
    ("open {dom} {first_gfn:x} {nr}", "OPEN dom={dom} first_gfn={first_gfn:x} nr={nr} result=ok fd={open_fd}"),
    ("bo-i915 b {bytes}", "BO name=b bytes={bytes} domain=system handle={handle} fd={bo_fd} result=ok"),
    ("mmap b rw", "MMAP name=b prot=rw addr={addr:x} len={bytes} tag=1 result=ok"),
    ("slot-add {slot} b {first_gfn:x} {pages} rw",
     "SLOT op=add slot={slot} gfn={first_gfn:x} nr={pages} prot=rw addr={addr:x} tag=1 result=ok"),
    ("pattern b", "PATTERN name=b gen=1 pages={pages} addr={addr:x} len={bytes} tag=1 result=ok"),
    ("memfd g 1", "MEMFD name=g pages=1 result=ok"),
    ("mmap g rw", "MMAP name=g prot=rw addr={g_addr:x} len=4096 tag=2 result=ok"),
    ("gup-control g", "GUP_CONTROL name=g pid={pid} result=ok"),
    ("gpu-batch", "GPU_BATCH handle={batch} result=ok"),
    ("readback b", "READBACK name=b gen=1 pages={pages} bad={bad} first_bad={first_bad:s} addr={addr:x} len={bytes} tag=1"),
)
#: round 6 (review 5 F1): each move's displacement probe (collectors/memory.py fill), exactly as LENDER_SESSION: it holds
#: as many one-page i915 objects as it asked for and a memfd of as many pages, fills that through its one mapping, and
#: lends nothing
DISPLACE_SESSION = (
    ("hold-i915 {held}", "HOLD pages={held} held={held} result=ok"),
    ("memfd m {held}", "MEMFD name=m pages={held} result=ok"),
    ("mmap m rw", "MMAP name=m prot=rw addr={addr:x} len={bytes} tag=1 result=ok"),
    ("pattern m", "PATTERN name=m gen=1 pages={held} addr={addr:x} len={bytes} tag=1 result=ok"),
)
#: round 6: each {name}'s spelling in those templates: canonical decimal, 0x-hex as lend-probe and Python's #x print it,
#: or decimal and -1 (first_bad)
LENDER_SESSION_NVIDIA = (
    *LENDER_SESSION[:2],
    ("bo-nouveau b {bytes}",
     "BO name=b bytes={bytes} domain=gart kind=0 tile_mode=0 exportable=1 handle={handle} fd={bo_fd} result=ok"),
    *LENDER_SESSION[3:9],
    LENDER_SESSION[10],
)
DISPLACE_SESSION_NVIDIA = (
    ("hold-nouveau {held}",
     "HOLD pages={held} held={held} domain=gart kind=0 tile_mode=0 exportable=1 addr={hold_addr:x} len={bytes} result=ok"),
    *DISPLACE_SESSION[1:],
)
NUMBERS = {"": "0|[1-9][0-9]*", "x": "0x(?:0|[1-9a-f][0-9a-f]*)", "s": "-1|0|[1-9][0-9]*"}


def template_pattern(template: str) -> re.Pattern:
    """round 6 (review 5 F1): a session template as a regex: its text literally, each {name} a group of the name's
    spelling (NUMBERS), each repeat of a name in the template the same text"""
    seen: set[str] = set()

    def group(m: re.Match) -> str:
        name, kind = m[1], m[2] or ""
        if name in seen:
            return f"(?P={name})"
        seen.add(name)
        return f"(?P<{name}>{NUMBERS[kind]})"
    return re.compile(re.sub(r"\\\{(\w+)(?::(\w))?\\\}", group, re.escape(template)))


def exact_session(events: list, templates: tuple, what: str) -> dict[str, str]:
    """round 6 (review 5 F1): a lend-probe session that is exactly `templates`: its events are one `in` line and its one
    `out` answer per template in turn, and nothing else (no `err` line), each later than the one before (round 7, review
    6 F3: collect reads its clock once for each line, after the line before); command n (from 1) is `id=<n> <command>`
    and its answer `<KEY> id=<n> <fields>`, each matching its template whole, every recurring {name} the same text.
    Returns each name's text; Unparseable otherwise, naming the first line that differs (by its template, since a line
    may hold a GFN, which no report may publish)"""
    streams = [e.stream for e in events]
    if streams != ["in", "out"] * len(templates):
        raise Unparseable(f"{what}: {streams.count('in')} commands, {streams.count('out')} answers and "
                          f"{streams.count('err')} stderr lines, not collect's {len(templates)} commands each answered by "
                          "one line in turn")
    if any(a.ns >= b.ns for a, b in zip(events, events[1:])):
        raise Unparseable(f"{what}: its events are not each later than the one before")
    values: dict[str, str] = {}
    for n, (command, reply) in enumerate(templates, 1):
        key, _, fields = reply.partition(" ")
        for line, template in ((2 * n - 1, f"id={n} {command}"), (2 * n, f"{key} id={n} {fields}")):
            m = template_pattern(template).fullmatch(events[line - 1].text)
            if m is None:
                raise Unparseable(f"{what}: line {line} is not `{template}`")
            for name, text in m.groupdict().items():
                if values.setdefault(name, text) != text:
                    raise Unparseable(f"{what}: line {line} shows another {name} than the lines before it")
    return values


def collected(c: Cmd, events: list) -> None:
    """round 7 (review 6 F3): a lend-probe session record as collect writes one (collect.Session): its events within the
    run of its command, from t0 to t1, its stdout their `out` lines in turn and its stderr empty, as it has no `err` line
    (exact_session); Unbound otherwise"""
    if not (events and c.t0 <= events[0].ns and events[-1].ns <= c.t1):
        raise Unbound(f"{c.obs}: its events are not within its run, from {c.t0} to {c.t1}")
    if c.stderr != b"":
        raise Unbound(f"{c.obs}: lend-probe printed on stderr, which its session does not show")
    if c.out != "".join(e.text + "\n" for e in events if e.stream == "out"):
        raise Unbound(f"{c.obs}: its stdout is not its session's answers in turn")


def gem_line(text: str, pid: int, handle: int) -> str | None:
    """The BO's amdgpu_gem_info line after `byte `: its placement, then its attributes"""
    current = None
    for line in text.splitlines():
        m = re.match(r"^pid\s+(\d+) command .*:$", line)
        if m:
            current = int(m.group(1))
            continue
        m = re.match(r"^\s+0x([0-9a-f]{8}):\s+\d+ byte (.*)$", line)
        if m and current == pid and int(m.group(1), 16) == handle:
            return m.group(2)
    return None


def gem_placement(text: str, pid: int, handle: int) -> str | None:
    line = gem_line(text, pid, handle)
    return None if line is None else next((p for p in PLACEMENTS if line.startswith(p)), line)


def lend_path_frame(frame: str) -> bool:
    """A stack frame of privcmd's lending code: module xen_privcmd, a lend_* symbol, or a privcmd_lend_* or
    privcmd_ioctl* symbol with no module tag, of a built-in privcmd (F6, qa round 4)."""
    if "[" not in frame and frame.startswith(BUILTIN_LEND_SYMBOLS):
        return True
    return frame.endswith("[xen_privcmd]") or frame.startswith("lend_")


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    intel, nvidia = rep.vendor == "intel", rep.vendor == "nvidia"
    domains = csv(flags, "evict")
    phases = [f"evict-{d}" for d in domains] + ["gpu-move"]
    steps = list(zip(domains + ["gpu"], phases, ["setup"] + phases[:-1]))
    if intel:   # allgpu (PLAN A3): GOAL's flags, the vendor's moves: two shrinks and reclaims, each a phase of its own
        phases = list(I915_MOVES)
        steps = list(zip(I915_MOVES, phases, ["setup", *phases[:-1]]))
    elif nvidia:
        phases = list(NOUVEAU_MOVES)
        steps = list(zip(NOUVEAU_MOVES, phases, ["setup", *phases[:-1]]))
    #: R6-R58 (qa round 6): the steps measured while the BO is lent, in collect's order, and the phase of each
    measured = ["setup", *domains, "gpu"]
    measured_phase = {"setup": "setup", **{d: f"evict-{d}" for d in domains}, "gpu": "gpu-move"}

    def rec(obs: str, argv, where: str = "dom0") -> Cmd:
        """A record bound to its command (D2, qa round 5): S06's command for it (the argv given, or a test of it), on
        its host, exit 0; Unbound otherwise"""
        c = data.cmd(obs)
        if not (argv(c.argv) if callable(argv) else c.argv == argv) or c.where != where or c.rc != 0:
            raise Unbound(f"{obs}: {c.argv} on {c.where} exit {c.rc}, not S06's command for it on {where} with exit 0")
        return c

    def probe_tail() -> list[str]:
        """lend-probe's arguments after its path: `--render` and expect.json's render_node, unless that is lend-probe's
        default (REVIEW-9 F2). Review r10c F1: an NVIDIA run's expect.json names the render node, and a render_node given
        is one (/dev/dri/renderD<n>), so a missing, empty or malformed value fails each check that binds lend-probe"""
        render = expect["render_node"] if nvidia else expect.get("render_node")
        if (nvidia or render is not None) \
                and not (isinstance(render, str) and re.fullmatch(r"/dev/dri/renderD\d+", render)):
            raise Unparseable(f"../expect.json#render_node: {render!r} is no render node (/dev/dri/renderD<n>)")
        return ["--render", render] if isinstance(render, str) and render and render != "/dev/dri/renderD128" else []

    @data.memo
    def session() -> tuple[Cmd, list]:
        """The probe's session, bound to it: lend-probe in dom0, exit 0; allgpu (PLAN A3): on an Intel host, started in the
        lender's unit (LENDER_SCOPE); round 6 (review 5 F1): and there exactly collect's commands and their answers
        (LENDER_SESSION)"""
        c, events = data.session("probe")
        scope, tail = (LENDER_SCOPE if intel else []), probe_tail()
        if not (c.argv[:len(scope)] == scope and len(c.argv) == len(scope) + 1 + len(tail)
                and Path(c.argv[len(scope)]).name == "lend-probe" and c.argv[len(scope) + 1:] == tail) \
                or c.where != "dom0" or c.rc != 0:
            raise Unbound(f"probe: {c.argv} on {c.where} exit {c.rc}, not lend-probe {'in its unit ' if intel else ''}in "
                          "dom0 with exit 0")
        if intel:
            exact_session(events, LENDER_SESSION, "probe")
            collected(c, events)
        elif nvidia:
            exact_session(events, LENDER_SESSION_NVIDIA, "probe")
            collected(c, events)
        return c, events

    lines = data.memo(lambda: session_out(session()[1]))

    def verb(e) -> list[str]:
        """a probe command's verb, as a list of one word; round 6: on an Intel or NVIDIA host after its id"""
        return e.text.split()[1:2] if intel or nvidia else e.text.split()[:1]

    @data.memo
    def debugfs() -> Cmd:
        """The run's DRM debugfs name file, read with exit 0: drm_name_info()'s line for an amdgpu device (dev=); allgpu: an
        i915 device on an Intel host"""
        c = rec("debugfs-name", lambda argv: len(argv) == 2 and argv[0] == "cat" and bool(DEBUGFS_NAME.fullmatch(argv[1])))
        words, driver = c.out.split(), "i915" if intel else "nouveau" if nvidia else "amdgpu"
        if words[:1] != [driver] or not any(w.startswith("dev=") for w in words):
            raise Unbound(f"debugfs-name: {c.out.strip()!r} names no {driver} device")
        return c

    def dri() -> str:
        return DEBUGFS_NAME.fullmatch(debugfs().argv[1])[1]

    @data.memo
    def borrower() -> str:
        """S06's one borrower: the only qube in collect's manifest"""
        names = data.json(MANIFEST)
        if not (isinstance(names, list) and len(names) == 1 and isinstance(names[0], str) and names[0]):
            raise Unparseable(f"{MANIFEST}: {names!r} does not name S06's one borrower")
        return names[0]

    def guest_check(step: str) -> Cmd:
        """guest-check-<step> bound to the borrower (D2): `lend-guest check 0 <the BO's pages> 1` in it, exit 0"""
        c = data.cmd(f"guest-check-{step}")
        if guest_args(c, borrower()) != ["check", "0", str(pages()), "1"] or c.rc != 0:
            raise Unbound(f"{c.obs}: {c.argv} on {c.where} exit {c.rc}, not `lend-guest check 0 {pages()} 1` in "
                          f"{borrower()} with exit 0")
        if not parse(c.out, "CHECK"):
            raise Unbound(f"{c.obs}: lend-guest printed no CHECK line")
        return c

    def evicted(domain: str) -> Cmd:
        """The read of amdgpu_evict_<domain> bound to it: exit 0, printing amdgpu_ttm_evict_resources()'s 0 (every BO
        of the domain moved)"""
        c = rec(f"evict-{domain}", ["cat", f"{dri()}/amdgpu_evict_{domain}"])
        if c.out.strip() != "0":
            raise Unbound(f"evict-{domain} printed {c.out.strip()!r}, not amdgpu's 0 for a completed eviction")
        return c

    def trigger(step: str) -> tuple[int, int]:
        """When the step's move was triggered, on collect's clock: the read of amdgpu_evict_<domain> (exit 0), or from
        the probe's `gpu-use` of the BO to its successful GPU_USE line"""
        if step != "gpu":
            c = evicted(step)
            return c.t0, c.t1
        name = record("BO")["name"]
        sent = [e.ns for e in session()[1] if e.stream == "in" and e.text.split() == ["gpu-use", name]]
        if not sent:
            raise Unbound(f"probe: no `gpu-use {name}` sent")
        return sent[0], record("GPU_USE", name=name)["_ns"]

    @data.memo
    def timeline() -> dict[str, tuple[Cmd, Cmd, Cmd, str, str]]:
        """D2 (qa round 5): each step's gem-info records (the run's amdgpu_gem_info, exit 0, listing the BO) and its
        guest check, bound to the step by collect's order: gem-info before, then the trigger, then the guest check and
        gem-info after; each step after the one before it, the first after the probe's setup (its GUP_CONTROL line).
        With them the BO's placement before and after the step."""
        gem, last, out = ["cat", f"{dri()}/amdgpu_gem_info"], record("GUP_CONTROL")["_ns"], {}
        pid, handle = record("GUP_CONTROL")["pid"], record("BO")["handle"]
        for step, _, _ in steps:
            before, after, check = rec(f"gem-info-before-{step}", gem), rec(f"gem-info-after-{step}", gem), guest_check(step)
            times = [last, before.t0, before.t1, *trigger(step), min(check.t0, after.t0)]
            if times != sorted(times):
                raise Unbound(f"{step}: gem-info before, the trigger, then the guest check and gem-info after are not "
                              f"in collect's order after the step before: {times}")
            where = [gem_placement(c.out, pid, handle) for c in (before, after)]
            if None in where:
                raise Unbound(f"{step}: gem-info {'before' if where[0] is None else 'after'} lists no BO {handle:#x} of "
                              f"pid {pid}")
            out[step], last = (before, check, after, *where), max(check.t1, after.t1)
        return out

    @data.memo
    def lender() -> tuple[str, Cmd]:
        """allgpu (PLAN A3): the cgroup directory of the lender's unit: lender-cgroup, `systemctl show
        --property=ControlGroup --value LENDER_UNIT` in dom0, exit 0, an absolute cgroup path, read once the probe ran in
        that unit (session)"""
        c = rec("lender-cgroup", ["systemctl", "show", "--property=ControlGroup", "--value", LENDER_UNIT])
        path = c.out.strip()
        if not path.startswith("/") or not session()[0].t0 <= c.t0:
            raise Unbound(f"lender-cgroup printed {path!r}: no cgroup path of {LENDER_UNIT}, or read before the probe ran "
                          "in it")
        return f"{CGROUP}{path}", c

    @data.memo
    def moves() -> dict[str, tuple[Cmd, list[tuple[Cmd, Cmd]], Cmd, Cmd]]:
        """allgpu (PLAN A3), D2: each Intel move's records bound to their commands, in collect's order: drop-caches-S (`sh
        -c WRITE sh I915_DROP <the run's debugfs dir>/i915_gem_drop_caches`, exit 0), its reclaim asks, then
        guest-check-S; the first move after the probe's setup (its GUP_CONTROL line) and lender-cgroup, each next one after
        the move before. Review 2 F1: the asks are memory-stat-S-<n> (`cat <the lender unit's cgroup>/memory.stat`, exit
        0) and reclaim-S-<n> (reclaim_request of that memory.stat into the cgroup's memory.reclaim, exit 0 or EAGAIN),
        for n = 1, 2, ... while reclaim-S-<n> exists; the next memory-stat-S-<n>, the last, a memory.stat with those three
        keys, ends them (shrink_ops judges what it shows), and no memory-stat-S-<n+1> follows it, which a missing ask would
        leave. All in dom0. Per move:
        drop-caches-S, the (memory-stat, reclaim) pairs, the last memory-stat and guest-check-S"""
        (cgroup, named), out = lender(), {}
        last = max(record("GUP_CONTROL")["_ns"], named.t1)
        for step, _, _ in steps:
            drop = rec(f"drop-caches-{step}", ["sh", "-c", WRITE, "sh", I915_DROP, f"{dri()}/i915_gem_drop_caches"])
            asks, n = [], 1
            while data.exists(f"reclaim-{step}-{n}.cmd.json"):
                stat = rec(f"memory-stat-{step}-{n}", ["cat", f"{cgroup}/memory.stat"])
                ask = data.cmd(f"reclaim-{step}-{n}")
                want = ["sh", "-c", WRITE, "sh", reclaim_request(stat.out), f"{cgroup}/memory.reclaim"]
                if ask.argv != want or ask.where != "dom0" or not (ask.rc == 0 or ask.rc == 1 and EAGAIN in ask.err):
                    raise Unbound(f"{ask.obs}: {ask.argv[4:]} on {ask.where} exit {ask.rc} {ask.err.strip()[:80]!r}, not "
                                  f"{stat.obs}'s anon, shmem and swapcached bytes into the lender unit's memory.reclaim "
                                  "in dom0, exit 0 or EAGAIN")
                asks.append((stat, ask))
                n += 1
            final = rec(f"memory-stat-{step}-{n}", ["cat", f"{cgroup}/memory.stat"])
            if reclaim_request(final.out) is None:
                raise Unbound(f"{final.obs} shows no anon, shmem and swapcached bytes: not the lender unit's memory.stat")
            if data.exists(f"memory-stat-{step}-{n + 1}.cmd.json"):
                raise Unbound(f"{step}: memory-stat-{step}-{n + 1} follows {final.obs} with no reclaim-{step}-{n} between "
                              "them: a reclaim ask of the move is not recorded")
            check = guest_check(step)
            times = [last, drop.t0, drop.t1, *(t for pair in asks for c in pair for t in (c.t0, c.t1)), final.t0, final.t1,
                     check.t0]
            if times != sorted(times):
                raise Unbound(f"{step}: drop-caches, the reclaim asks, the last memory-stat and the guest check are not in "
                              f"collect's order after the step before: {times}")
            out[step], last = (drop, asks, final, check), check.t1
        return out

    @data.memo
    def bo() -> dict:
        """allgpu (review 2 F3): the lent BO's line on an Intel host: an i915 BO in system memory on a render fd (session:
        LENDER_SESSION), of the slot's pages (`BO name=b bytes=<the slot's pages x 4096> ...`)"""
        r = record("BO")
        if r.get("bytes") != pages() * 4096:
            raise Unparseable(f"probe: BO {brief(r, ('name', 'bytes'))}: not of the slot's {pages()} pages")
        return r

    def written() -> dict:
        """The PATTERN line that wrote the BO's data, the session's one (on an Intel host: LENDER_SESSION)"""
        return record("PATTERN")

    @data.memo
    def nvidia_moves() -> dict[str, tuple[list[tuple[Cmd, int]], Cmd]]:
        last, out = record("GUP_CONTROL")["_ns"], {}
        for step, _, _ in steps:
            prefix = f"tt-shrink-{step}-"
            nums = []
            for name in data.glob(f"{prefix}*.cmd.json"):
                tail = name.removeprefix(prefix).removesuffix(".cmd.json")
                if not re.fullmatch(r"[1-9][0-9]*", tail):
                    raise Unbound(f"{step}: unexpected tt-shrink record name {name!r}")
                nums.append(int(tail))
            nums.sort()
            if not nums:
                raise Unbound(f"{step}: no tt-shrink-{step}-1 read recorded")
            if nums != list(range(1, len(nums) + 1)):
                raise Unbound(f"{step}: tt-shrink indices {nums} have a gap (expected 1..{len(nums)})")
            reads = []
            for n in nums:
                c = rec(f"tt-shrink-{step}-{n}", ["cat", TT_SHRINK])
                raw_val = c.out.strip()
                if not re.fullmatch(r"0|[1-9][0-9]*", raw_val):
                    raise Unbound(f"{c.obs} printed {raw_val!r}, not a non-negative TTM swapout page count")
                reads.append((c, int(raw_val)))
            if any(val == 0 for _, val in reads[:-1]):
                raise Unbound(f"{step}: a non-final tt-shrink read returned 0 before the drain ended")
            if reads[-1][1] != 0:
                raise Unbound(f"{step}: {reads[-1][0].obs} did not finish the TTM drain with zero pages")
            check = guest_check(step)
            times = [last, *(t for c, _ in reads for t in (c.t0, c.t1)), check.t0]
            if times != sorted(times):
                raise Unbound(f"{step}: tt-shrink reads and guest check are not in collect's order after the step before: {times}")
            out[step], last = (reads, check), check.t1
        return out

    def swapout_ops() -> Outcome:
        bo_pages, rows = bo()["bytes"] // 4096, []
        for step, _, _ in steps:
            reads, _ = nvidia_moves()[step]
            counts = [val for _, val in reads]
            swapped = sum(counts)
            rows.append((swapped >= bo_pages, f"{step}: {len(reads)} {TT_SHRINK} reads {counts}, total {swapped} pages "
                                              f"(BO {bo_pages})"))
        return all_ok(rows)

    def host_visible_ram_only() -> Outcome:
        phase_traces()
        win, slot_gen, _ = own()
        want_gfns = bo_gfns()
        rows = []
        for phase in ["setup", *phases]:
            resolves = [e for e in linux(data, f"{phase}/linux-trace.txt")
                        if e.name == "privcmd_lend_resolve" and e.fields["window"] == win
                        and e.fields["gen"] == slot_gen and e.fields["rc"] == 0 and e.fields["gfn"] in want_gfns]
            seen = {e.fields["gfn"] for e in resolves}
            iomem = [e for e in resolves if e.fields["kind"] != "ram"]
            rows.append((seen == want_gfns and not iomem,
                         f"{phase}: {len(seen)} of {len(want_gfns)} BO GFNs resolved on window {win} gen {slot_gen}, "
                         f"{len(iomem)} non-ram (iomem) resolves"))
        return all_ok(rows)

    def step_check(step: str) -> Cmd:
        """The step's guest check (timeline; allgpu: moves on an Intel or NVIDIA host)"""
        return moves()[step][3] if intel else nvidia_moves()[step][1] if nvidia else timeline()[step][1]

    def first_record() -> Cmd:
        """The first step's first record: its gem-info-before (allgpu: drop-caches or tt-shrink on Intel/NVIDIA)"""
        return moves()[steps[0][0]][0] if intel else nvidia_moves()[steps[0][0]][0][0][0] if nvidia else timeline()[steps[0][0]][0]

    def last_record() -> Cmd:
        """The last step's last record: its gem-info-after (allgpu: the last move's guest check on Intel/NVIDIA)"""
        return moves()[steps[-1][0]][3] if intel else nvidia_moves()[steps[-1][0]][1] if nvidia else timeline()[steps[-1][0]][2]

    def shrink_ops() -> Outcome:
        """allgpu (PLAN A3): each move wrote I915_DROP into i915_gem_drop_caches and asked the lender unit's
        memory.reclaim for its swap-backed bytes (moves), and the BO's pages were the unit's to reclaim: the first ask's
        memory.stat held at least the BO's bytes of shmem. Review 2 F1: the asks went on until the move's memory.stat
        reads showed the unit's shmem pages gone: no shmem, and the swap cache empty or settled (drained). Between the
        moves the lender's GPU ran its batch that writes nothing: GPU_BATCH ok, sent once, after the first move's guest
        check ended, and answered before the second move's drop-caches write began."""
        size, rows = bo()["bytes"], []
        for step, _, _ in steps:
            drop, asks, final, _ = moves()[step]
            shmem = memory_stat(asks[0][0].out).get("shmem", 0) if asks else 0
            left = memory_stat(final.out)
            gone = drained([stat.out for stat, _ in asks] + [final.out])
            rows.append((shmem >= size and gone,
                         f"{step}: {drop.obs} wrote {I915_DROP}; {len(asks)} reclaim asks for the lender unit's anon, shmem "
                         f"and swapcached bytes ({sum(ask.rc != 0 for _, ask in asks)} answered EAGAIN), the first with "
                         f"{shmem} bytes of shmem (the BO's {size}); {final.obs}: shmem {left.get('shmem')} and "
                         f"swapcached {left.get('swapcached')} bytes, {'drained' if gone else 'not drained'}"))
        # review 3 F2, round 6 (review 5 F1): the session's one gpu-batch command and its answer (LENDER_SESSION)
        n = [command for command, _ in LENDER_SESSION].index("gpu-batch")
        sent, answer = session()[1][2 * n:2 * n + 2]
        start, end = moves()[steps[0][0]][3].t1, moves()[steps[-1][0]][0].t0
        between = start <= sent.ns and answer.ns <= end
        rows.append((between, f"gpu-batch, command {n + 1}, sent and answered (GPU_BATCH "
                              f"{brief(record('GPU_BATCH'), ('handle', 'result'))}) "
                              f"{'between' if between else 'not between'} the moves"))
        return all_ok(rows)

    def pages_released() -> Outcome:
        """allgpu (PLAN A3): fdinfo-after-S, `cat /proc/<the probe's pid>/fdinfo/<the BO's fd>` in dom0, exit 0, after
        the move's last memory-stat and before guest-check-S, names i915, counts the BO alone (drm-total-system0: the BO's
        bytes) and none of it resident (drm-resident-system0: 0): i915 released the BO's pages, which the guest then
        faults in again"""
        size, rows = bo()["bytes"], []
        argv = ["cat", f"/proc/{record('GUP_CONTROL')['pid']}/fdinfo/{bo()['fd']}"]
        for step, _, _ in steps:
            _, _, final, check = moves()[step]
            c = rec(f"fdinfo-after-{step}", argv)
            if not final.t1 <= c.t0 <= c.t1 <= check.t0:
                raise Unbound(f"{c.obs} ran from {c.t0} to {c.t1}, not between {final.obs} and guest-check-{step}")
            found = FDINFO_DRIVER.search(c.out)
            driver = found[1] if found else None
            sizes = {m[1]: int(m[2]) * FDINFO_UNITS[m[3]] for m in FDINFO_SIZE.finditer(c.out)}
            rows.append((driver == "i915" and sizes.get("total") == size and sizes.get("resident") == 0,
                         f"{step}: {c.obs}: driver {driver}, total {sizes.get('total')} bytes (the BO's {size}), "
                         f"resident {sizes.get('resident')}"))
        return all_ok(rows)


    @data.memo
    def phase_traces() -> None:
        """D2 (qa round 5): each phase's traces are its own: its Linux trace has events of the BO's window and its Xen
        trace records of the BO's lease, and the phases' traces follow one another in collect's order (setup, the
        evictions, the GPU use), so none is empty or another phase's"""
        window, _, lease = own()
        spans = []
        for phase in ["setup", *phases]:
            clock = ftrace.selected_clock(data.text(f"{phase}/linux-trace-clock.txt"))
            if clock not in ftrace.CROSS_CPU_CLOCKS:     # R6-B4 (qa round 6)
                raise Unbound(f"{phase}/linux-trace-clock.txt selects {clock}: no clock that orders events across CPUs, "
                              "so the phases' traces cannot be ordered")
            ns = [e.ns for e in linux(data, f"{phase}/linux-trace.txt") if e.fields.get("window") == window]
            tsc = [r.tsc for r in xen(data, f"{phase}/xen-trace.bin").records if r.lease == lease]
            if not ns or not tsc:
                raise Unbound(f"{phase}: {len(ns)} Linux events of the BO's window {window}, {len(tsc)} Xen records of "
                              f"its lease {lease}")
            spans.append((phase, min(ns), max(ns), min(tsc), max(tsc)))
        late = [f"{a[0]} -> {b[0]}" for a, b in zip(spans, spans[1:]) if not (a[2] < b[1] and a[4] < b[3])]
        if late:
            raise Unbound(f"phase traces not in collect's order: {late}")

    def record(key: str, **match) -> dict:
        rec = first(lines(), _key=key, result="ok", **match)
        if rec is None:
            raise Unparseable(f"probe has no successful {key} line {match or ''}")
        return rec

    def pages() -> int:
        return record("SLOT", op="add", slot=int(expect["slot"]))["nr"]

    def placements(step: str) -> tuple[int, int, str, str]:
        """The BO's placement in the step's gem-info records (timeline)"""
        return record("GUP_CONTROL")["pid"], record("BO")["handle"], *timeline()[step][3:]

    def moved(step: str) -> Outcome:
        pid, handle, before, after = placements(step)
        want_from, want_to = MOVES[step]
        return before in want_from and after in want_to, \
            f"{step}: BO {handle:#x} of pid {pid}: {before} -> {after} (expected {'|'.join(want_from)} -> {'|'.join(want_to)})"

    def operations() -> Outcome:
        """Each eviction ran (its amdgpu_evict_<domain> read, exit 0, printed 0: amdgpu_ttm_evict_resources() moved
        every BO of the domain) and the lender used the BO on the GPU"""
        done = [evicted(d).obs for d in domains]
        use = first(lines(), _key="GPU_USE", name=record("BO")["name"])
        return use is not None and use.get("result") == "ok", \
            f"{', '.join(done)} printed 0; GPU_USE {brief(use, ('name', 'result', 'errno'))}"

    def bo_gfns() -> set[int]:
        first_gfn, nr = lending.slot_range(lines(), int(expect["slot"]))
        return set(range(first_gfn, first_gfn + nr))

    @data.memo
    def borrower_window() -> tuple[int, int, int, Cmd]:
        """R6-B4 (qa round 6): the borrower's XID (window-xid: `xl domid <borrower>` in dom0, exit 0) and its window
        (window-xenstore: dom0's XenStore backend tree, exit 0, listing that XID's window): XID, first GFN, frames and
        the window-xid record"""
        named = rec("window-xid", ["xl", "domid", borrower()])
        if not named.out.strip().isdigit():
            raise Unbound(f"window-xid printed {named.out.strip()[:20]!r}: no XID")
        found = xenstore_window(rec("window-xenstore", ["xenstore-ls", "-f", "/local/domain/0/backend"]).out, int(named.out))
        if found is None:
            raise Unbound(f"window-xenstore lists no window of d{int(named.out)}")
        return int(named.out), *found, named

    @data.memo
    def own() -> tuple[int, int, int]:
        """F10 (qa round 4): the BO's own window, slot generation and Xen lease, so that no other window's records
        count. The window is the one whose privcmd_lend_window open in setup/linux-trace.txt has the probe's OPEN
        domain, first GFN and size; the generation is the one privcmd resolved the BO's GFNs with in setup; the lease
        is the one of setup/xen-trace.bin's LEND_OPEN with that borrower, first GFN and size. R6-B4 (qa round 6): the
        probe's RESTRICT and OPEN are of the borrower's window, as window-xid and window-xenstore name it, and the probe
        started after window-xid. R6-R16 (qa round 6): the RESTRICT came before the OPEN."""
        op = record("OPEN")
        key = (op["dom"], op["first_gfn"], op["nr"])
        xid, first_gfn, nr, named = borrower_window()
        restricted = first(lines()[:lines().index(op)], _key="RESTRICT", result="ok", dom=xid) is not None
        if not restricted or key != (xid, first_gfn, nr) or session()[0].t0 < named.t1:
            raise Unbound(f"probe: OPEN of d{op['dom']} on a fd {'' if restricted else 'not '}restricted to the borrower "
                          f"d{xid} before it, not of its window as window-xenstore lists it, or before window-xid")
        evs = linux(data, "setup/linux-trace.txt")
        wins = {e.fields["window"] for e in evs if e.name == "privcmd_lend_window" and e.fields.get("state") == "open"
                and (e.fields["dom"], e.fields["first_gfn"], e.fields["nr"]) == key}
        if len(wins) != 1:
            raise Unparseable(f"setup/linux-trace.txt: {len(wins)} privcmd_lend_window opens match the probe's OPEN")
        window = wins.pop()
        gens = {e.fields["gen"] for e in evs if e.name == "privcmd_lend_resolve" and e.fields["window"] == window
                and e.fields["rc"] == 0 and e.fields["gfn"] in bo_gfns()}
        leases = {r.lease for r in xen(data, "setup/xen-trace.bin").named("OPEN")
                  if (r.fields["borrower"], r.fields["first_gfn"], r.fields["nr"]) == key}
        if len(gens) != 1 or len(leases) != 1:
            raise Unparseable(f"setup: window {window} resolved the BO's GFNs with generations {sorted(gens)}; "
                              f"{len(leases)} LEND_OPEN records match the probe's OPEN")
        return window, gens.pop(), leases.pop()

    def revoke_refault(phase: str) -> Outcome:
        """A callback on the BO's own window and slot generation revoked every GFN of the BO and returned true, then
        the borrower faulted every one of them again and privcmd resolved each with rc 0 for that window and
        generation (F10, qa round 4); any callback problem fails (decision 7)."""
        phase_traces()
        evs = linux(data, f"{phase}/linux-trace.txt")
        cbs, problems = ftrace.callbacks(evs)
        window, gen, _ = own()
        bo = bo_gfns()
        good = [cb for cb in cbs if cb.start.fields["window"] == window and cb.start.fields["gen"] == gen
                and cb.end and cb.end.fields["ret"] == 1 and cb.revokes
                and all(r.fields["rc"] == 0 and r.fields["window"] == window for r in cb.revokes)
                and bo <= {g for r in cb.revokes for g in range(r.fields["first_gfn"], r.fields["first_gfn"] + r.fields["nr"])}]

        def refaulted(cb: ftrace.Callback) -> tuple[set[int], set[int]]:
            later = [e for e in evs if e.line > cb.end.line and e.fields.get("window") == window]
            return ({e.fields["gfn"] for e in later if e.name == "privcmd_lend_fault"} & bo,
                    {e.fields["gfn"] for e in later if e.name == "privcmd_lend_resolve" and e.fields["rc"] == 0
                     and e.fields["gen"] == gen} & bo)
        faulted, resolved = max((refaulted(cb) for cb in good), key=lambda fr: len(fr[0] & fr[1]), default=(set(), set()))
        return bool(good) and not problems and faulted == bo and resolved == bo, \
            (f"{phase}: {len(good)} completed callbacks on the BO's window {window} generation {gen} revoking all "
             f"{len(bo)} of its GFNs, then {len(faulted)} of them faulted and {len(resolved)} resolved with rc 0 on that "
             f"window and generation; callback problems {problems[:2]}")

    def whole_slot(phase: str) -> bool:
        """round 7 (review 6 F3): the phase's trace has a callback on the BO's own window and slot generation (own())
        whose range is the slot's GFNs, all of them and no other: privcmd traces the part of an invalidated range that lies
        in the slot (patch 0102, lend_invalidate()), so that callback invalidated the BO's mapping [addr, addr + bytes),
        which the slot lends; in the phase's own trace (phase_traces: each phase's traces its own, in collect's order)"""
        phase_traces()
        window, gen = own()[:2]
        cbs, _ = ftrace.callbacks(linux(data, f"{phase}/linux-trace.txt"))
        return (window, gen, *lending.slot_range(lines(), int(expect["slot"]))) in {
            (cb.start.fields["window"], cb.start.fields["gen"], cb.start.fields["first_gfn"], cb.start.fields["nr"])
            for cb in cbs}

    def generations(*phase_names: str) -> set:
        window = own()[0]
        return {e.fields["gen"] for ph in phase_names for e in linux(data, f"{ph}/linux-trace.txt")
                if e.name == "privcmd_lend_resolve" and e.fields["window"] == window and e.fields["gfn"] in bo_gfns()}

    def bo_frames(trace) -> dict[int, list[int]]:
        """R6-R52 (qa round 6): the BO's GFNs' frames in Xen's order (lending.map_frames: by epoch_lo, not TSC)"""
        return {gfn: frames for gfn, frames in lending.map_frames(trace, own()[2]).items() if gfn in bo_gfns()}

    def backing(step: str, phase: str, prev: str) -> Outcome:
        """F10 (qa round 4): every GFN of the BO is mapped again in the phase, on the BO's own lease, to a frame other
        than its last one before; and the resolves of the BO's GFNs carry the BO's one slot generation."""
        phase_traces()
        before, after = xen(data, f"{prev}/xen-trace.bin"), xen(data, f"{phase}/xen-trace.bin")
        last = {g: seq[-1] for g, seq in bo_frames(before).items()}
        moved = sorted(g for g, seq in bo_frames(after).items() if g in last and any(f != last[g] for f in seq))
        same_lease = after.leases() <= before.leases()
        gens = generations(prev, phase)
        return len(moved) == len(bo_gfns()) and same_lease and gens == {own()[1]}, \
            (f"{step}: {len(moved)} of the BO's {len(bo_gfns())} GFNs changed frame on its lease {own()[2]}, same "
             f"lease {same_lease}, resolve generations {sorted(gens)} (the BO's is {own()[1]})")

    def counted_moves() -> Outcome:
        """A28 (qa round 3b): a move counts only when the BO's backing changed while lent (its GFNs changed frame in
        Xen's trace, same lease and slot generation) and it shows a notifier revoke, a refault and correct data, for
        the same live BO (listed in every gem-info record: placements). Two counted moves are required, VRAM to GTT among them; otherwise the detail names every move
        the run made and what it lacked. A GTT to system eviction keeps its pages, so it is recorded, not counted.
        allgpu (PLAN A3): on an Intel host both moves must count, each bound by moves() through its guest check: i915
        released the BO's pages and the reclaim pushed them to swap, so the borrower's refault found new frames, and a
        reference the lend path kept would have kept a page, and its frame, from being freed."""
        rows, counted = [], []
        for step, phase, prev in steps:
            where = "" if intel or nvidia else " {} -> {}".format(*placements(step)[2:])
            facts = {"backing change": backing(step, phase, prev)[0], "revoke and refault": revoke_refault(phase)[0],
                     "correct data": checks_ok(step)[0]}
            missing = [name for name, ok in facts.items() if not ok]
            if not missing:
                counted.append(step)
            rows.append(f"{step}{where}: " + ("counted" if not missing else f"not counted, no {', no '.join(missing)}"))
        detail = f"counted {counted}; moves made: " + "; ".join(rows)
        if intel or nvidia:
            return len(counted) == len(steps), detail
        return "vram" in counted and len(counted) >= 2, detail

    def checks_ok(step: str) -> Outcome:
        check = step_check(step)
        found = parse(check.out, "CHECK")
        ok = bool(found) and all(r.get("bad") == 0 and r.get("pages") == pages() for r in found)
        return ok, f"{check.obs}: " + ("; ".join(brief(r, ("pages", "gen", "bad")) for r in found) or "no CHECK record")

    def gtt_pages() -> Outcome:
        step, phase, prev = next(s for s in steps if s[0] == "gtt")
        phase_traces()
        last = {g: seq[-1] for g, seq in bo_frames(xen(data, f"{prev}/xen-trace.bin")).items()}
        remapped = {g: seq for g, seq in bo_frames(xen(data, f"{phase}/xen-trace.bin")).items() if g in last}
        kept = sum(all(f == last[g] for f in seq) for g, seq in remapped.items())
        ok, detail = checks_ok(step)
        return ok and len(remapped) == len(bo_gfns()), (
            f"{step}: {len(remapped)} of the BO's {len(bo_gfns())} GFNs re-mapped on its lease, {kept} of them kept "
            f"their frame (recorded, not backing-change evidence); {detail}")

    def readback_ok(r: dict) -> Outcome:
        """R6-R16 (qa round 6): a READBACK read the BO's pages correctly, and its `readback` (the last one sent before
        it) was sent after the last step's gem-info-after listing ended, so after the BO's last move. R6-R38 (qa round
        6): it read back the lent BO (its name) and the generation that PATTERN wrote, as data_ok() binds
        guest-check-setup to that generation. allgpu: on an Intel host, sent after the last move's guest check ended"""
        last = last_record()
        sent = max((e.ns for e in session()[1] if e.stream == "in" and verb(e) == ["readback"] and e.ns <= r["_ns"]),
                   default=None)
        after = sent is not None and last.t1 <= sent
        named = r.get("name") == record("BO")["name"]
        gen = r.get("gen") == written()["gen"]
        return r.get("bad") == 0 and r.get("pages") == pages() and named and gen and after, \
            (f"final READBACK {brief(r, ('name', 'pages', 'gen', 'bad'))} of the BO {record('BO')['name']} and the "
             f"PATTERN generation {written()['gen']}, sent {'after' if after else 'not after'} {last.obs} ended")

    def data_ok() -> Outcome:
        """Every guest check and the final READBACK read the BO's pages correctly. R6-B4 (qa round 6): guest-check-setup
        too, before the first step's gem-info listing. R6-R16 (qa round 6): guest-check-setup checked the generation
        that PATTERN wrote and began after the SLOT add and PATTERN, and the final READBACK came after the last move
        (readback_ok)."""
        readback = [r for r in lines() if r["_key"] == "READBACK"][-1:]
        results = [checks_ok(step) for step, _, _ in steps]
        setup, listed = guest_check("setup"), first_record()
        found, pattern = parse(setup.out, "CHECK"), written()
        gen = all(r.get("gen") == pattern["gen"] for r in found)
        began = max(record("SLOT", op="add", slot=int(expect["slot"]))["_ns"], pattern["_ns"]) <= setup.t0
        results.append((bool(found) and all(r.get("bad") == 0 and r.get("pages") == pages() for r in found)
                        and gen and began and setup.t1 <= listed.t0,
                        f"guest-check-setup: {'; '.join(brief(r, ('pages', 'gen', 'bad')) for r in found) or 'no CHECK record'}"
                        f" (PATTERN gen={pattern['gen']}), {'after' if began else 'not after'} the SLOT add and PATTERN, "
                        f"{'before' if setup.t1 <= listed.t0 else 'not before'} {listed.obs}"))
        results += [readback_ok(r) for r in readback]
        return all_ok(results) if readback else (False, "no final READBACK")

    def no_pins() -> Outcome:
        """No traced pin, GUP or attach call has a lend-path frame. F6 (qa round 4): the trace holds calls, each with its
        stack (func_stack_trace), since without the stacks no frame could show the lend path"""
        calls = ftrace.function_calls(traced_text(data, "lend-path-trace.txt"))
        bare = [c.line for c in calls if not c.stack]
        bad = [f"line {c.line}: {c.func} from pid {c.pid}" for c in calls if any(lend_path_frame(f) for f in c.stack)]
        return bool(calls) and not bare and not bad, (f"{len(calls)} traced pin/GUP/attach calls in every step, "
                                                     f"{len(bare)} without a stack {bare[:3]}, with a lend-path frame: {bad[:5]}")

    @data.memo
    def ref_events() -> dict[int, list[ftrace.TraceEvent]]:
        """R6-B3 (qa round 6): the page-reference instrument's events per pid, from its snapshot kept whole (REFS), with
        REF_PROBES as the kernel listed them and its instance on a cross-CPU clock"""
        listed = data.text(trace_setting(REFS, "probes")).splitlines()
        clock = ftrace.selected_clock(data.text(trace_setting(REFS, "clock")))
        if sorted(listed) != sorted(REF_PROBES) or clock not in ftrace.CROSS_CPU_CLOCKS:
            raise Unbound(f"{REFS}: probes {listed}, trace clock {clock}: not REF_PROBES on a cross-CPU clock")
        out: dict[int, list[ftrace.TraceEvent]] = {}
        for e in ftrace.probe_events(traced_text(data, REFS), REF_EVENTS):
            out.setdefault(e.pid, []).append(e)
        return out

    def resolved(step: str) -> list[tuple[str, int]]:
        """R6-R58 (qa round 6): the BO's frames as the lend path resolved them in the step's phase, page by page: each
        GFN's last rc=0 privcmd_lend_resolve on the BO's own window and slot generation (own), as (kind, frame), from
        the phase's own trace (phase_traces: in collect's order)"""
        phase_traces()
        phase, (window, gen, _) = measured_phase[step], own()
        last = {e.fields["gfn"]: (e.fields["kind"], e.fields["frame"]) for e in linux(data, f"{phase}/linux-trace.txt")
                if e.name == "privcmd_lend_resolve" and e.fields["window"] == window and e.fields["gen"] == gen
                and e.fields["rc"] == 0}
        gfns = sorted(bo_gfns())
        missing = [g for g in gfns if g not in last]
        if missing:
            raise Unbound(f"{phase}/linux-trace.txt: {len(missing)} of the BO's {len(gfns)} GFNs have no rc=0 "
                          f"privcmd_lend_resolve on its window {window} and slot generation {gen}")
        return [last[g] for g in gfns]

    @data.memo
    def refs(when: str, step: str) -> tuple[dict[tuple[str, int], int | None], list[int]]:
        """refs/<when>-<step> bound (D2): S06's measurement, `python3 -c REFS_SCRIPT <when> <the probe's pid> <the BO's
        bytes> <kind>:<frame> ...` in dom0, exit 0. R6-R58 (qa round 6): `during` (after setup, after each evicted
        domain's phase and after the GPU use) on the frames the lend path resolved in the step's phase (resolved),
        `before` (from the second evicted domain on) on those refs/during of the step before read. In collect's order:
        during after the step's guest check and before the next step's trigger (the probe's end, after the GPU use),
        before after the step's trigger and before its guest check. It found the lender's one mapping of the BO and
        printed a PAGE line for each BO page in order, with the frame given; a ram frame's read returned an entry (its pfn,
        through the M2P on PV dom0, lies in dom0's memmap) and an iomem frame's none (it has no struct page; one that has
        would need a revoke count, so it fails closed). Its process's events (SELF pid), in order: three reads of the
        control page, the second while a pipe held a reference to it (a higher count, the first again after), then one
        per page: a kpf_read of its pfn's entry, followed, when the read returned one, by a page_ref of a non-NULL struct
        page with a count. Returns {(kind, frame): count, None for an iomem frame} of the BO's pages, and the control's
        counts."""
        i = measured.index(step)
        expected = list(refs("during", measured[i - 1])[0]) if when == "before" else resolved(step)
        c = rec(f"refs/{when}-{step}", ["python3", "-c", REFS_SCRIPT, when, str(record("GUP_CONTROL")["pid"]),
                                       str(record("BO")["bytes"]), *[f"{kind}:{frame:#x}" for kind, frame in expected]])
        check = guest_check(step)
        after = measured[i + 1] if i + 1 < len(measured) else None
        until = session()[0].t1 if after is None else trigger("gpu")[0] if after == "gpu" else evicted(after).t0
        start, end = (check.t1, until) if when == "during" else (evicted(step).t1, check.t0)
        if not start <= c.t0 <= c.t1 <= end:
            raise Unbound(f"{c.obs} ran from {c.t0} to {c.t1}, not between {start} and {end}: not in collect's order")
        out = parse(c.out)
        me, control, bo = (first(out, _key=key) for key in ("SELF", "CONTROL", "BO"))
        rows = [r for r in out if r["_key"] == "PAGE"]
        if me is None or control is None or bo is None or bo.get("mappings") != 1 \
                or [r.get("index") for r in rows] != list(range(pages())) \
                or [(r.get("kind"), r.get("frame")) for r in rows] != expected \
                or any(r.get("kind") == "ram" and r.get("entry") != 8 for r in rows) \
                or any(r.get("kind") == "iomem" and r.get("entry") != 0 for r in rows):
            raise Unbound(f"{c.obs}: {len(rows)} PAGE lines for the BO's {pages()} pages, BO "
                          f"{brief(bo, ('mappings', 'pages'))}: not one mapping and, per page, the frame given, a ram "
                          "frame read in dom0's memmap and an iomem frame past it")
        reads = [(control["pfn"], 8)] * 3 + [(r["pfn"], r["entry"]) for r in rows]
        evs, counts = iter(ref_events().get(me["pid"], [])), []
        for pfn, got in reads:
            a = next(evs, None)
            b = next(evs, None) if got else None
            if a is None or a.name != "kpf_read" or a.fields.get("pos") != pfn * 8 or got and (
                    b is None or b.name != "page_ref" or not b.fields.get("page")
                    or not isinstance(b.fields.get("refcount"), int)):
                raise Unbound(f"{c.obs}: the events of its pid {me['pid']} are not, per read in order, a kpf_read and, "
                              "when the read returned an entry, a page_ref of a struct page with a count")
            counts.append(b.fields["refcount"] if got else None)
        if next(evs, None) is not None:
            raise Unbound(f"{c.obs}: its pid {me['pid']} has more instrument events than its {len(reads)} reads")
        if not (0 < counts[0] < counts[1] and counts[2] == counts[0]):
            raise Unbound(f"{c.obs}: the control page counted {counts[:3]}: the instrument did not see the pipe's "
                          "reference come and go")
        return dict(zip(expected, counts[3:])), counts[:3]

    def no_refs() -> Outcome:
        """R6-B3 (qa round 6): no driver page, DRM or TTM reference on the lend path across the borrower's faults, by
        counts an instrument that sees a reference measured (refs). Pages: each eviction step's BO pages are counted
        while lent, after the borrower's fault (refs/during-<step>), once the next step's move revoked them, before the
        borrower faults again (refs/before-<next>), and while lent again (refs/during-<next>). A page TTM kept has the
        same count at all three; a page TTM released counts 0 after the revoke (no reference of any kind left). At least
        one page is counted lent and after its revoke. DRM and TTM: the BO's line in every gem-info record shows no pin
        count (amdgpu prints `pin count N` for N > 0) and no DMA-BUF export or import. R6-R58 (qa round 6): every
        measurement reads the frames the lend path resolved (refs), the BO's VRAM after setup and after the GPU use
        included; an iomem frame has no struct page, so no reference can be counted on it, and the counts are those of
        the ram frames."""
        changed, kept, released = [], 0, 0
        for prev, step in zip(domains, domains[1:]):
            lent, after, again = refs("during", prev)[0], refs("before", step)[0], refs("during", step)[0]
            for index, (frame, count) in enumerate(lent.items()):
                if frame[0] != "ram":
                    continue
                if frame in again:
                    kept += 1
                    if not count == after[frame] == again[frame]:
                        changed.append(f"page {index}: {count} lent in {prev}, {after[frame]} after the revoke, "
                                       f"{again[frame]} lent in {step}")
                else:
                    released += 1
                    if after[frame] != 0:
                        changed.append(f"page {index}: released by TTM, {after[frame]} after the revoke")
        pid, handle = record("GUP_CONTROL")["pid"], record("BO")["handle"]
        listings = [c for step, _, _ in steps for c in (timeline()[step][0], timeline()[step][2])]
        shared = [f"{c.obs}: {gem_line(c.out, pid, handle)}" for c in listings
                  if GEM_PIN.search(gem_line(c.out, pid, handle)) or GEM_DMA_BUF.search(gem_line(c.out, pid, handle))]
        controls = [refs("during", s)[1] for s in measured]
        iomem = sum(kind == "iomem" for s in measured for kind, _ in refs("during", s)[0])
        return not changed and kept + released > 0 and not shared, (
            f"{kept} BO pages TTM kept and {released} it released, each counted lent and after its revoke; {iomem} iomem "
            "reads past dom0's memmap; changed "
            f"counts {changed[:3]}; instrument controls {controls}; the BO pinned or DMA-BUF-shared in "
            f"{shared[:2] or 'none'} of {len(listings)} gem-info listings")

    def tracer_control() -> Outcome:
        """The GUP control's call is traced with its stack. R6-B3 (qa round 6): and the tracer could see every pin entry
        point, its events ordered across CPUs: the functions the kernel resolved from PIN_FUNCTIONS, read back from
        set_ftrace_filter (lend-path-trace-filter.txt), include one for each pattern, and the instance's trace clock
        (lend-path-trace-clock.txt) is cross-CPU"""
        gup = record("GUP_CONTROL")
        memfd = first(lines(), _key="MEMFD", name=gup["name"], result="ok")
        mapped = first(lines(), _key="MMAP", name=gup["name"], result="ok")
        # F6 (qa round 4): only a call traced with its stack shows that func_stack_trace was on
        hits = [c for c in ftrace.function_calls(traced_text(data, "lend-path-trace.txt")) if c.pid == gup["pid"] and c.stack]
        traced = {line.split()[0] for line in data.text(trace_setting("lend-path-trace.txt", "filter")).splitlines()
                  if line.strip() and not line.startswith("#")}
        want_pins = NOUVEAU_PIN_FUNCTIONS if nvidia else PIN_FUNCTIONS
        unseen = [pattern for pattern in want_pins if not fnmatch.filter(traced, pattern)]
        clock = ftrace.selected_clock(data.text(trace_setting("lend-path-trace.txt", "clock")))
        return memfd is not None and mapped is not None and bool(hits) and not unseen \
            and clock in ftrace.CROSS_CPU_CLOCKS, \
            (f"GUP_CONTROL on {gup['name']} ({'a mapped memfd' if memfd and mapped else 'not a mapped memfd'}), "
             f"{len(hits)} traced calls with a stack from its pid {gup['pid']}; the filter traces {len(traced)} "
             f"functions, none for {unseen or 'no pattern'}; trace clock {clock}")

    @data.memo
    def displaced() -> int:
        """round 6 (review 5 F1): each move's displacement probe, displace-<move> (`lend-probe`, outside the lender's unit,
        in dom0, exit 0), ran exactly fill's commands (DISPLACE_SESSION), so it lent nothing, and ran them in its move:
        after the move's last memory-stat ended and answered before its guest check began, which faults the BO in on
        frames the displacement does not hold. Round 7 (review 6 F3): as collect records a session (collected), holding
        fill's pages (at least max(4 x the BO's bytes, DISPLACE_MIN), collectors/memory.py fill) and its memfd mapped
        whole at a page, not at 0, until the guest check ended. Returns the moves' count"""
        tail = probe_tail()
        for step, _, _ in steps:
            c, events = data.session(f"displace-{step}")
            if len(c.argv) != 1 + len(tail) or Path(c.argv[0]).name != "lend-probe" or c.argv[1:] != tail or c.where != "dom0" or c.rc != 0:
                raise Unbound(f"{c.obs}: {c.argv} on {c.where} exit {c.rc}, not lend-probe alone in dom0 with exit 0")
            if nvidia:
                exact_session(events, DISPLACE_SESSION_NVIDIA, c.obs)
                collected(c, events)
            else:
                exact_session(events, DISPLACE_SESSION, c.obs)
                collected(c, events)
            final, check = (nvidia_moves()[step][0][-1][0], nvidia_moves()[step][1]) if nvidia else moves()[step][2:]
            if not (final.t1 <= events[0].ns and events[-1].ns <= check.t0):
                raise Unbound(f"{c.obs}: its commands ran from {events[0].ns} to {events[-1].ns}, not between {final.obs} "
                              f"and {check.obs}")
            held, mapped = (first(session_out(events), _key=key) for key in ("HOLD", "MMAP"))
            need = max(4 * bo()["bytes"], DISPLACE_MIN) // 4096
            if held["held"] < need or mapped["len"] != held["held"] * 4096:
                raise Unbound(f"{c.obs}: it held {held['held']} pages, fill's {need} at least, and mapped {mapped['len']} "
                              "bytes, not all of them")
            if not (mapped["addr"] > 0 and mapped["addr"] % 4096 == 0):
                raise Unbound(f"{c.obs}: its mapping does not begin at a page, or begins at 0")
            if nvidia and not (held["addr"] > 0 and held["addr"] % 4096 == 0):
                raise Unbound(f"{c.obs}: hold-nouveau mapping is not page-aligned and non-zero")
            if c.t1 < check.t1:
                raise Unbound(f"{c.obs} ended before {check.obs} did: it no longer held its pages for the guest's refault")
        return len(steps)

    def mapped_before_add() -> Outcome:
        if intel or nvidia:
            # allgpu (review 2 F3, review 3 F2, review 4 F1), round 6 (review 5 F1): the probe's session is collect's
            # commands exactly (session: LENDER_SESSION), each answered in turn by its id: the i915 BO was made, mapped and
            # lent at the slot, filled and read back through that one mapping (its address, length and tag), and no other
            # command came; and the displacement probes lent nothing (displaced)
            add = record("SLOT", op="add", slot=int(expect["slot"]))
            # round 7 (review 6 F3): the BO's mapping and g's each begin at a page, not at 0, and lie apart; the BO is not
            # on the lending fd; and each move's callback covered the slot's GFNs exactly (whole_slot), the BO's mapping
            start, g = record("MMAP", name="b")["addr"], record("MMAP", name="g")["addr"]
            end = start + bo()["bytes"]
            problems = [what for ok, what in (
                (start > 0 and start % 4096 == 0, "the BO's mapping does not begin at a page, or begins at 0"),
                (g > 0 and g % 4096 == 0, "g's mapping does not begin at a page, or begins at 0"),
                (g + 4096 <= start or end <= g, "g's page lies in the BO's mapping"),
                (record("OPEN")["fd"] != bo()["fd"], "the BO's fd is the lending fd"),
                (all(whole_slot(phase) for _, phase, _ in steps), "a move has no callback that covered the slot's GFNs "
                 "exactly")) if not ok]
            fine = "its mapping and g's apart, each at a page, the BO on a fd of its own, and each move revoked the whole slot"
            tpl = LENDER_SESSION_NVIDIA if nvidia else LENDER_SESSION
            dtpl = DISPLACE_SESSION_NVIDIA if nvidia else DISPLACE_SESSION
            bo_label = "nouveau N4" if nvidia else "i915"
            return not problems, (f"the probe's session is collect's {len(tpl)} commands, each answered in turn "
                                  f"by its id: slot {add['slot']} lent the {bo_label} BO {bo()['name']!r} at its mapping (tag "
                                  f"{add['tag']}), the one PATTERN wrote and READBACK read; {'; '.join(problems) or fine}; "
                                  f"{displaced()} displacement sessions of fill's {len(dtpl)} commands alone")
        name = record("BO")["name"]
        order = [i for i, r in enumerate(lines()) if r.get("result") == "ok" and (
            (r["_key"] == "BO" and r.get("name") == name) or (r["_key"] == "MMAP" and r.get("name") == name)
            or (r["_key"] == "SLOT" and r.get("op") == "add"))]
        keys = [lines()[i]["_key"] for i in order]
        return keys[:3] == ["BO", "MMAP", "SLOT"], f"successful records in session order: {keys}"

    def identity() -> Outcome:
        """The run's DRM device is the expected GPU: a full PCI address in the context, named by dev= in the
        debugfs name file, read with exit 0 (an empty address matched any device; sweep, qa round 4)."""
        slot, name = expect.get("gpu_pci_slot"), debugfs()
        bdf = isinstance(slot, str) and re.fullmatch(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]", slot) is not None
        return bdf and name.rc == 0 and f"dev={slot}" in name.out.split(), \
            f"expected GPU {slot!r} ({'a' if bdf else 'not a'} full PCI address); debugfs name {name.out.strip()!r}, exit {name.rc}"

    rep.check("trace-covers-operation", lambda: trace_coverage(data))   # R6-R53 (qa round 6)
    bound_borrower_checks(rep, data)
    probe_only_check(rep, data, ["probe"])
    rep.check("debugfs-identity", identity)
    rep.check("shrink-ops-recorded" if intel else "swapout-ops-recorded" if nvidia else "evict-ops-recorded",
              shrink_ops if intel else swapout_ops if nvidia else operations)
    rep.check("bo-mapped-before-add", mapped_before_add)
    if intel:   # allgpu (PLAN A3)
        rep.check("bo-pages-released", pages_released)
    elif nvidia:
        rep.check("host-visible-ram-only", host_visible_ram_only)
    else:
        rep.check("bo-moved", lambda: (all(moved(step)[0] for step in REQUIRED_MOVES),
                                       "; ".join(moved(step)[1] for step, _, _ in steps)))
    rep.check("revoke-refault", lambda: all_ok([revoke_refault(phase) for _, phase, _ in steps]))
    rep.check("counted-moves", counted_moves)
    if not intel and not nvidia:
        rep.check("gtt-same-pages-correct-bytes", gtt_pages)
    rep.check("data-correct", data_ok)
    rep.check("no-lend-path-pins", no_pins)
    if not intel and not nvidia:   # allgpu (PLAN A3): counted-moves shows it on Intel and NVIDIA (RAW-FORMAT.md S06)
        rep.check("no-lend-path-refs", no_refs)
    rep.check("pin-tracer-control", tracer_control)
    rep.publish("bo-move.json", json.dumps({c["id"]: {"ok": c["ok"], "detail": c["detail"]} for c in rep.checks}, indent=1) + "\n")
