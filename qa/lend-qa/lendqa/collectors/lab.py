from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import re
import shutil
import signal
import subprocess
from pathlib import Path

from .. import kunit
from ..collect import Collector, Session, now
from ..common import HOLDERS, LENDER_PREFS, MANIFEST, QUBE_KERNELS, helper_ops, holders, trace_stats, xenstore_window
from ..raw import Unparseable

TRACEFS = Path("/sys/kernel/tracing")
TRC_MEM_MASK = "0x0010f000"
#: T2 (diag5): each CPU's tracefs ring buffer while a case traces. The candidate held about 7 KB per CPU and lost S07's
#: rounds; a round traces about ten events of under 100 bytes on one CPU, so 1000 rounds fit with ample room
TRACE_BUFFER_KB = 8192
#: the tracefs files collect writes (ftrace_start, ftrace_save, tracing), checked by preflight (T2)
TRACEFS_FILES = ("tracing_on", "trace_clock", "trace", "buffer_size_kb", "events/xen_privcmd/enable")
PIN_FUNCTIONS = ("pin_user_pages*", "get_user_pages*", "__get_user_pages", "dma_buf_attach",
                 "dma_buf_dynamic_attach", "dma_buf_pin", "memfd_pin_folios")
# What OPEN names on a qube without a window (S01 stock, S08's device-assigned borrower): a range privcmd's
# lend_create() accepts (nr in 1..LEND_MAX_FRAMES, no overflow: privcmd-lend.c:1255-1257 at de92b31720a6), so the
# borrower check, not the range, decides the OPEN.
NOMINAL_RANGE = (0x140000, 256)
#: L1 (diag5): the runtime drop-in that makes every instance of the context's window_lender_unit a no-op while a
#: probe-lender case runs, so that only the probe lends a borrower's window (live-diag5's 91-diag-noop.conf)
PROBE_ONLY_DROPIN = "lend-qa-probe-only.conf"
PROBE_ONLY_TEXT = "[Service]\nType=simple\nExecStart=\nExecStart=/usr/bin/sleep infinity\n"
WINDOW_LENDER_UNIT = re.compile(r"[\w.\\-]+@\{xid\}\.service")


def ran(proc: subprocess.CompletedProcess | None) -> bool:
    return proc is not None and proc.returncode == 0


def preflight(col: Collector, kunit_logs: bool, lender: bool = False) -> None:
    """T3, T4 (diag5): what a probe-lender case needs in dom0, checked before it changes anything: lend-probe is an
    executable file, and each KUnit log a case that cites them (S09, S10) copies at its end is there and not empty;
    with S10's lender-death race, what its lender needs (lender_preflight: A34); then Xen tracing and tracefs
    (trace_preflight: T1, T2)"""
    tool = col.tool("lend_probe")
    if not ran(col.run("preflight/lend-probe", ["test", "-x", tool])):
        raise SystemExit(f"lend-qa {col.case}: lend_probe {tool} is not an executable file in dom0")
    for source in kunit.SOURCES if kunit_logs else ():
        log = col.cfg.get("kunit", {}).get(source)
        if not log:
            raise SystemExit(f"lend-qa {col.case}: the context names no KUnit log for {source}")
        if not ran(col.run(f"preflight/kunit-{source}", ["test", "-s", log])):
            raise SystemExit(f"lend-qa {col.case}: KUnit log {log} is missing or empty")
    if lender:
        lender_preflight(col)
    trace_preflight(col)


def lender_preflight(col: Collector) -> None:
    """A34, S10 lender-death: the staged s10-domctl (`tools.s10_set_target`) offers set-target only: run with no
    arguments, it prints its usage, and collect stops if that lists anything else. Then the lender qube's prefs, and the
    state verify compares S10's end with (lender_state)."""
    tool = col.tool("s10_set_target")
    usage = col.run("preflight/s10-domctl", [tool])
    ops = helper_ops((usage.stdout + usage.stderr).decode("utf-8", "replace")) if usage is not None else []
    if ops != ["set-target"]:
        raise SystemExit(f"lend-qa {col.case}: s10-domctl {tool} offers more than set-target" if ops else
                         f"lend-qa {col.case}: s10-domctl {tool} printed no usage")
    for pref in LENDER_PREFS:
        col.run(f"preflight/lender-{pref.replace('_', '-')}", ["qvm-prefs", col.cfg["lender_domain"], pref])
    lender_state(col, "before")


def lender_state(col: Collector, when: str) -> None:
    """A34: Xen's free memory and domains, the default kernel and every qube's kernel: before S10 changes anything, and
    once its borrowers stopped"""
    col.run(f"baseline/xl-info-{when}", ["xl", "info"])
    col.run(f"baseline/xl-list-{when}", ["xl", "list"])
    col.run(f"baseline/default-kernel-{when}", ["qubes-prefs", "default-kernel"])
    col.run(f"baseline/qube-kernels-{when}", QUBE_KERNELS)


def throwaway(col: Collector, obs: str, xid: int, qube: str) -> bool:
    """A35 F1: XenStore names domain `xid` as the throwaway qube `qube` (`xenstore-read /local/domain/<xid>/name`)"""
    proc = col.run(obs, ["xenstore-read", f"/local/domain/{xid}/name"])
    return ran(proc) and proc.stdout.decode("utf-8", "replace") == f"{qube}\n"


def trace_preflight(col: Collector) -> None:
    """T1, T2 (diag5): the tracefs files collect writes exist; last, xentrace runs once (xen_trace_check), which
    allocates Xen's trace buffers where this boot has none"""
    missing = [name for name in TRACEFS_FILES if not (TRACEFS / name).is_file()]
    missing += [] if stats_files(TRACEFS) else ["per_cpu/cpu*/stats"]
    missing += [] if privcmd_event_switches() else ["events/xen_privcmd/*/enable"]
    if missing:
        raise SystemExit(f"lend-qa {col.case}: tracefs has no {missing[0]}")
    xen_trace_check(col)


@contextlib.contextmanager
def probe_only(col: Collector):
    """L1 (diag5): with automatic services, a borrower's window_lender_unit (xen-vhost-frontend@<xid>.service) opens
    the window's lend session when the qube starts, so the probe's OPEN gets EEXIST; stopping the unit while the qube
    runs hangs the qube, and a runtime mask makes qubesd refuse the start. So, before any borrower starts, a runtime
    drop-in makes every instance of the unit's template a no-op (Type=simple, ExecStart=/usr/bin/sleep infinity);
    after the case, collect shuts down the borrowers it listed, then removes the drop-in and reloads systemd. Each
    step is recorded (probe-only/*)."""
    unit = col.cfg.get("window_lender_unit", "")
    if not (isinstance(unit, str) and WINDOW_LENDER_UNIT.fullmatch(unit)):
        raise SystemExit(f"lend-qa {col.case}: the context's window_lender_unit {unit!r} names no unit with {{xid}}")
    folder = f"/run/systemd/system/{unit.replace('{xid}', '')}.d"
    path = f"{folder}/{PROBE_ONLY_DROPIN}"
    if not ran(col.run("probe-only/absent", ["test", "!", "-e", path])):
        raise SystemExit(f"lend-qa {col.case}: {path} is there already: remove it once the qubes it served have stopped")
    try:
        if not ran(col.run("probe-only/drop-in", ["sh", "-c", 'mkdir -p "$1" && cat > "$1/$2"', "sh", folder,
                                                 PROBE_ONLY_DROPIN], stdin=PROBE_ONLY_TEXT.encode())) \
                or not ran(col.run("probe-only/daemon-reload", ["systemctl", "daemon-reload"])):
            raise SystemExit(f"lend-qa {col.case}: could not make {unit} a no-op with {path}")
        yield
    finally:
        for vm in sorted({name.split("@")[0] for name in _listed(col)}):
            if not ran(col.run(f"probe-only/shutdown-{vm}", ["qvm-shutdown", "--wait", "--timeout", "120", vm])):
                col.run(f"probe-only/kill-{vm}", ["qvm-kill", vm])
        col.run("probe-only/undo-drop-in", ["rm", "-f", path])
        col.run("probe-only/undo-daemon-reload", ["systemctl", "daemon-reload"])


def probe_lender(collect_case, kunit_logs: bool = False, lender: bool = False):
    """L1, T1-T4 (diag5): a probe-lender case (S05-S10) checks what it needs before it changes anything (preflight),
    then runs with its window lender unit a no-op until its borrowers have stopped (probe_only), tracing with a ring
    buffer sized for it (traced). A34: when a lender case (S10) runs its lender-death race, collect records lender_state
    again once the borrowers stopped, also after a stop."""
    collect_case = traced(collect_case)

    @functools.wraps(collect_case)
    def collect(col: Collector) -> None:
        dies = lender and "lender-death" in col.flags.get("race", "").split(",")
        preflight(col, kunit_logs, dies)
        try:
            with probe_only(col):
                collect_case(col)
        finally:
            if dies:
                lender_state(col, "after")
    return collect


def traced(collect_case):
    """T2 (diag5): the case runs with each CPU's tracefs ring buffer at TRACE_BUFFER_KB, restored when it ends or stops
    (tracing)"""
    @functools.wraps(collect_case)
    def run(col: Collector) -> None:
        with tracing(col):
            collect_case(col)
    return run


def window_free(col: Collector, session: str) -> None:
    """L1 (diag5): right before a probe session opens a window, every holder of a lend session in dom0
    (`<session>-holders`); collect stops if there is any, since the probe must be the window's only lender"""
    proc = col.run(f"{session}-holders", HOLDERS)
    try:
        found = holders(proc.stdout.decode("utf-8", "replace")) if ran(proc) else None
    except Unparseable:
        found = None
    if found is None:
        raise SystemExit(f"lend-qa {col.case}: {session}-holders: could not list the lend-session holders")
    if found:
        raise SystemExit(f"lend-qa {col.case}: window held by {found[0].split('unit=', 1)[1]}")


class XenTrace:
    def __init__(self, col: Collector, rel: str, mask: str = TRC_MEM_MASK, first: bool = True, last: bool = True):
        """`first`: drop what the trace buffers hold from before (-D). `last`: disable tracing when xentrace exits;
        otherwise (-x) tracing stays on, and the next run (first=False) takes every record this one left behind."""
        self.col, self.rel = col, rel
        self.path = col.private / rel
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.argv = [col.tool("xentrace"), *(["-D"] if first else []), *([] if last else ["-x"]), "-e", mask, "-S", "256",
                     str(self.path)]
        self.t0 = now()
        self.proc = subprocess.Popen(self.argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def stop(self) -> None:
        self.proc.send_signal(signal.SIGINT)
        out, err = self.proc.communicate(timeout=120)
        self.col._record(self.rel.removesuffix(".bin") + "-xentrace", self.argv, "dom0", self.proc.returncode, out, err, self.t0, now())


def ftrace_start(col: Collector) -> None:
    for name, value in (("tracing_on", "0"), ("trace_clock", "global"), ("trace", ""),
                        ("events/xen_privcmd/enable", "1"), ("tracing_on", "1")):
        (TRACEFS / name).write_text(value + "\n")


def ftrace_save(col: Collector, phase: str) -> None:
    (TRACEFS / "tracing_on").write_text("0\n")
    target = col.private / phase
    target.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(TRACEFS / "trace", target / "linux-trace.txt")
    shutil.copyfile(TRACEFS / "trace_clock", target / "linux-trace-clock.txt")
    save_stats(TRACEFS, target / "linux-trace-stats.txt")


def stats_files(root: Path) -> list[Path]:
    return sorted(root.glob("per_cpu/cpu*/stats"), key=lambda path: int(path.parent.name[3:]))


def save_stats(root: Path, target: Path) -> None:
    """T2 (diag5): every CPU's ring-buffer statistics of a tracefs instance as a snapshot of it is taken, each after a
    line `cpu<N>` (RAW-FORMAT.md 3.2); the verifier fails a snapshot whose buffer overwrote events"""
    target.write_text("".join(f"{path.parent.name}\n{path.read_text()}" for path in stats_files(root)))


def privcmd_event_switches() -> list[Path]:
    return sorted(TRACEFS.glob("events/xen_privcmd/*/enable"))


def in_use_kb(text: str) -> str:
    """buffer_size_kb as read: `<kb>`, or `<kb> (expanded: <kb in use>)` while tracing has not used the buffer"""
    expanded = re.search(r"expanded: (\d+)", text)
    return expanded[1] if expanded else text.split()[0]


def xen_trace_check(col: Collector) -> None:
    """T1 (diag5): xentrace runs for about a second. It allocates Xen's trace buffers itself (-S) where this boot has
    none; when it fails, ENOSYS from a Xen built without CONFIG_TRACEBUFFER included, the case stops."""
    run = XenTrace(col, "preflight/xen-trace.bin")
    with contextlib.suppress(subprocess.TimeoutExpired):
        run.proc.wait(timeout=1)
    run.stop()
    if run.proc.returncode != 0:
        raise SystemExit(f"lend-qa {col.case}: Xen has no trace buffers")


@contextlib.contextmanager
def tracing(col: Collector):
    """T2 (diag5): around a probe-lender case, after its preflight. The tracefs settings it changes are recorded
    (`tracefs-before`), then each CPU's ring buffer holds TRACE_BUFFER_KB. When the case ends, or stops, tracing is off
    and the buffer size and the xen_privcmd event switches go back to the recorded values (`tracefs-after`)."""
    settings = [TRACEFS / "buffer_size_kb", *privcmd_event_switches()]
    col.run("tracefs-before", ["grep", "-H", ".", *map(str, settings)])
    old = {path: path.read_text() for path in settings}
    old[settings[0]] = in_use_kb(old[settings[0]])
    (TRACEFS / "buffer_size_kb").write_text(f"{TRACE_BUFFER_KB}\n")
    try:
        yield
    finally:
        (TRACEFS / "tracing_on").write_text("0\n")
        for path, value in old.items():
            path.write_text(value.strip() + "\n")
        col.run("tracefs-after", ["grep", "-H", ".", *map(str, settings)])


class Phase:
    """Xen and Linux traces of one phase: started on entry, stopped and saved on exit. F6 (qa round 4): a phase with
    an `inner` one gives the steps inside `with phase.inner():` a Xen trace of their own (<inner>/xen-trace.bin) with no
    gap in its own: the runs before and inside it exit with tracing left on, each next run starts without -D and takes
    what the last one left in the buffers, and on exit <phase>/xen-trace.bin is the three runs' output joined."""

    def __init__(self, col: Collector, phase: str, mask: str = TRC_MEM_MASK, inner: str | None = None):
        self.col, self.phase, self.mask, self.inner_phase = col, phase, mask, inner
        self.runs: list[XenTrace] = []

    def __enter__(self) -> "Phase":
        ftrace_start(self.col)
        cut = self.inner_phase is not None
        self.runs.append(XenTrace(self.col, f"{self.phase}/xen-trace{'-1' if cut else ''}.bin", self.mask, last=not cut))
        return self

    @contextlib.contextmanager
    def inner(self):
        self.runs[-1].stop()
        self.runs.append(XenTrace(self.col, f"{self.inner_phase}/xen-trace.bin", self.mask, first=False, last=False))
        try:
            yield
        finally:
            self.runs[-1].stop()
            self.runs.append(XenTrace(self.col, f"{self.phase}/xen-trace-3.bin", self.mask, first=False))

    def __exit__(self, *exc) -> None:
        self.runs[-1].stop()
        if self.inner_phase is not None:
            (self.col.private / self.phase / "xen-trace.bin").write_bytes(b"".join(r.path.read_bytes() for r in self.runs))
        ftrace_save(self.col, self.phase)


class PinTrace:
    """Function tracer with stacks on pin/GUP/attach entry points, in its own tracefs instance."""

    def __init__(self, col: Collector, rel: str):
        self.col, self.rel = col, rel
        self.inst = TRACEFS / "instances" / "lend-qa-pins"

    def __enter__(self) -> "PinTrace":
        self.inst.mkdir(exist_ok=True)
        (self.inst / "set_ftrace_filter").write_text(" ".join(PIN_FUNCTIONS) + "\n")
        (self.inst / "current_tracer").write_text("function\n")
        (self.inst / "options/func_stack_trace").write_text("1\n")
        (self.inst / "options/sym-offset").write_text("1\n")    # frames carry their module, e.g. [xen_privcmd]
        (self.inst / "buffer_size_kb").write_text(f"{TRACE_BUFFER_KB}\n")    # T2; the instance goes away on exit
        (self.inst / "tracing_on").write_text("1\n")
        return self

    def __exit__(self, *exc) -> None:
        (self.inst / "tracing_on").write_text("0\n")
        shutil.copyfile(self.inst / "trace", self.col.private / self.rel)
        save_stats(self.inst, self.col.private / trace_stats(self.rel))
        (self.inst / "options/func_stack_trace").write_text("0\n")
        (self.inst / "options/sym-offset").write_text("0\n")
        (self.inst / "current_tracer").write_text("nop\n")
        self.inst.rmdir()


def domid(col: Collector, obs: str, vm: str) -> int | None:
    """The qube's XID; None when `xl domid` names none (the qube is not running)."""
    proc = col.run(obs, ["xl", "domid", vm])
    text = proc.stdout.decode("utf-8", "replace").strip() if proc is not None and proc.returncode == 0 else ""
    return int(text) if text.isdigit() else None


def listed_window(col: Collector, obs: str, xid: int) -> tuple[int, int] | None:
    """First GFN and frame count of xid's window in dom0's XenStore backend tree, which exists on stock Qubes too."""
    proc = col.run(f"{obs}-xenstore", ["xenstore-ls", "-f", "/local/domain/0/backend"])
    return xenstore_window(proc.stdout.decode("utf-8", "replace") if proc is not None else "", xid)


def window(col: Collector, obs: str, vm: str) -> tuple[int, int, int] | None:
    """XID, first GFN and frame count of the qube's lending window, from libxl's XenStore keys; None, never an
    exception, when the qube has no XID or no shm_base/shm_size keys (stock Qubes, no opt-in)."""
    xid = domid(col, f"{obs}-xid", vm)
    found = None if xid is None else listed_window(col, obs, xid)
    return None if found is None else (xid, *found)


def open_range(col: Collector, obs: str, vm: str) -> tuple[int, int, int] | None:
    """XID and the range for an OPEN that may be refused before any window exists: the qube's window, else
    NOMINAL_RANGE; the probe's open line records which. None when the qube has no XID."""
    xid = domid(col, f"{obs}-xid", vm)
    return None if xid is None else (xid, *(listed_window(col, obs, xid) or NOMINAL_RANGE))


def expected_window(col: Collector, obs: str, vm: str, find=None) -> tuple[int, int, int]:
    """The window of a qube whose case needs one (S05-S11): without it the collection stops and says so, where
    window() returns None. find: another lookup taking window()'s arguments (S10's backend in a driver domain)."""
    found = (find or window)(col, obs, vm)
    if found is None:
        raise SystemExit(f"lend-qa: {obs}: {vm} has no lending window, and this case needs one")
    return found


def lender_probe(col: Collector, obs: str, user: str | None = None) -> Session:
    """A probe-lender case's lend-probe session (S05-S10), started once no other process holds a lend session"""
    window_free(col, obs)
    return probe(col, obs, user)


def probe(col: Collector, obs: str, user: str | None = None) -> Session:
    argv = [col.tool("lend_probe")]
    return col.session(obs, (["runuser", "-u", user, "--"] + argv) if user else argv)


def guest(col: Collector, obs: str, vm: str, args: str):
    return col.vm(obs, vm, f"{col.tool('lend_guest')} {args}", user="root")


def _listed(col: Collector) -> list[str]:
    path = col.private / MANIFEST
    return json.loads(path.read_text()) if path.is_file() else []


def _list(col: Collector, name: str) -> None:
    (col.private / MANIFEST).write_text(json.dumps(_listed(col) + [name]) + "\n")


def recreated(col: Collector, vm: str) -> None:
    """The qube's domain was destroyed and created again (S10 reuses its XID): a new borrower, listed in the manifest
    as <qube>@<n>, so verify fails unless borrower_facts() records it too."""
    _list(col, f"{vm}@{1 + sum(1 for name in _listed(col) if name.split('@')[0] == vm)}")


def borrower_facts(col: Collector, vm: str) -> None:
    """Decision 7, once per borrower incarnation: its kernel command line (module_blacklist=virtio_gpu), the virtio
    drivers it registered, and its /dev/mem restrictions, under borrowers/<the qube's latest name in the manifest>."""
    mine = [name for name in _listed(col) if name.split("@")[0] == vm]
    if not mine:
        _list(col, vm)
    base = f"borrowers/{mine[-1] if mine else vm}"
    if (col.private / f"{base}/cmdline.cmd.json").exists():
        return
    tool = col.tool("lend_guest")      # T3 (diag5): the first command in the borrower, before the case lends anything
    if not ran(col.vm(f"{base}/lend-guest", vm, f"command -v {tool}", user="root")):
        raise SystemExit(f"lend-qa {col.case}: lend_guest {tool} is not in {vm}")
    col.vm(f"{base}/cmdline", vm, "cat /proc/cmdline", user="root")
    col.vm(f"{base}/virtio-drivers", vm, "ls -1 /sys/bus/virtio/drivers", user="root")
    col.vm(f"{base}/devmem-config", vm, "{ zcat /proc/config.gz 2>/dev/null || cat /boot/config-$(uname -r); } "
           "| grep -E '^(# )?CONFIG_(IO_)?STRICT_DEVMEM[= ]'", user="root")


def lend_memfd(p: Session, xid: int, first_gfn: int, nr: int, slot: int, name: str, pages: int, prot: str = "rw",
               offset: int = 0) -> None:
    p.command(f"restrict {xid}", "RESTRICT")
    p.command(f"open {xid} {first_gfn:#x} {nr}", "OPEN")
    p.command(f"memfd {name} {pages}", "MEMFD")
    p.command(f"mmap {name} {prot}", "MMAP")
    p.command(f"slot-add {slot} {name} {first_gfn + offset:#x} {pages} {prot}", "SLOT")


def kunit_cite(col: Collector, tests: list[str]) -> None:
    """A26, A27: copy each KUnit source's log (context `kunit.<source>`) into the case and record its citation."""
    for source in kunit.SOURCES:
        log = col.cfg["kunit"][source]
        proc = col.run(f"kunit/{source}", ["cat", log])
        (col.private / "kunit" / f"{source}.json").write_text(json.dumps(
            {"log": log, "commit": col.cfg["expect"]["kunit"][source]["commit"], "tests": tests,
             "sha256": hashlib.sha256(proc.stdout if proc else b"").hexdigest()}, indent=1, sort_keys=True) + "\n")
