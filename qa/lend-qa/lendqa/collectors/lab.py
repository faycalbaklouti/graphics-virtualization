from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from .. import ftrace, kunit
from ..collect import Collector, Session, now
from ..common import (HOLDERS, LENDER_PREFS, MANIFEST, NOUVEAU_PIN_FUNCTIONS, PIN_FUNCTIONS, PROBE_ONLY_DROPIN, PROBE_ONLY_TEXT,
                      QUBE_KERNELS, REF_GROUP, REF_PROBES, REFS_SCRIPT, helper_ops, holders, probe_only_path,
                      trace_setting, trace_stats, xenstore_window)
from ..raw import Unparseable

TRACEFS = Path("/sys/kernel/tracing")
TRC_MEM_MASK = "0x0010f000"
#: R6-R53 (qa round 6): the line xentrace prints once it set the event mask (tools/xentrace/xentrace.c, set_evt_mask()),
#: and how many seconds collect waits for it
EVTMASK = re.compile(rb"^change evtmask to 0x[0-9a-f]+$", re.M)
EVTMASK_S = 30
#: R6-R63 (qa round 6): how many seconds stop() waits for a run's SIGINT handler (SigCgt) before it gives up
SIGCGT_S = 10
#: T2 (diag5): each CPU's tracefs ring buffer while a case traces. The candidate held about 7 KB per CPU and lost S07's
#: rounds; a round traces about ten events of under 100 bytes on one CPU, so 1000 rounds fit with ample room
TRACE_BUFFER_KB = 8192
#: R6-B3, R6-B5 (qa round 6): the clock of every trace a probe-lender case takes. global orders events across CPUs
#: (ftrace.CROSS_CPU_CLOCKS); tracefs' default, local, and a new instance's clock are per CPU
TRACE_CLOCK = "global"
#: the tracefs files collect writes (ftrace_start, ftrace_save, tracing), checked by preflight (T2)
TRACEFS_FILES = ("tracing_on", "trace_clock", "trace", "buffer_size_kb", "events/xen_privcmd/enable")
# What OPEN names on a qube without a window (S01 stock, S08's device-assigned borrower): a range privcmd's
# lend_create() accepts (nr in 1..LEND_MAX_FRAMES, no overflow: privcmd-lend.c:1255-1257 at de92b31720a6), so the
# borrower check, not the range, decides the OPEN.
NOMINAL_RANGE = (0x140000, 256)
WINDOW_LENDER_UNIT = re.compile(r"[\w.\\-]+@\{xid\}\.service")


def ran(proc: subprocess.CompletedProcess | None) -> bool:
    return proc is not None and proc.returncode == 0


def preflight(col: Collector, kunit_logs: bool, lender: bool = False) -> None:
    """T3, T4 (diag5): what a probe-lender case needs in dom0, checked before it changes anything: lend-probe is an
    executable file, and each KUnit log a case that cites them (S09, S10) copies at its end is there and not empty;
    then Xen tracing and tracefs (trace_preflight: T1, T2), whose first xentrace in a boot allocates Xen's trace
    buffers; then, with S10's lender-death race, what its lender needs (lender_preflight: A34), whose baseline of Xen's
    free memory (lender_state) is so taken with those buffers allocated"""
    tool = col.tool("lend_probe")
    if not ran(col.run("preflight/lend-probe", ["test", "-x", tool])):
        raise SystemExit(f"lend-qa {col.case}: lend_probe {tool} is not an executable file in dom0")
    for source in kunit.SOURCES if kunit_logs else ():
        log = col.cfg.get("kunit", {}).get(source)
        if not log:
            raise SystemExit(f"lend-qa {col.case}: the context names no KUnit log for {source}")
        if not ran(col.run(f"preflight/kunit-{source}", ["test", "-s", log])):
            raise SystemExit(f"lend-qa {col.case}: KUnit log {log} is missing or empty")
    trace_preflight(col)
    if lender:
        lender_preflight(col)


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
def probe_only(col: Collector, prefix: str = "", qubes: tuple[str, ...] | None = None):
    """L1 (diag5): with automatic services, a borrower's window_lender_unit (xen-vhost-frontend@<xid>.service) opens
    the window's lend session when the qube starts, so the probe's OPEN gets EEXIST; stopping the unit while the qube
    runs hangs the qube, and a runtime mask makes qubesd refuse the start. So, before any borrower starts, a runtime
    drop-in makes every instance of the unit's template a no-op (Type=simple, ExecStart=/usr/bin/sleep infinity);
    after the case, collect shuts down the borrowers it listed, then removes the drop-in and reloads systemd. Each
    step is recorded (probe-only/*, each name after `prefix`). `qubes`, when given, are the qubes shut down instead of
    the listed borrowers: S01's probe qube (R6-A1)."""
    unit = col.cfg.get("window_lender_unit", "")
    if not (isinstance(unit, str) and WINDOW_LENDER_UNIT.fullmatch(unit)):
        raise SystemExit(f"lend-qa {col.case}: the context's window_lender_unit {unit!r} names no unit with {{xid}}")
    folder, path = probe_only_path(unit)
    if not ran(col.run(f"{prefix}probe-only/absent", ["test", "!", "-e", path])):
        raise SystemExit(f"lend-qa {col.case}: {path} is there already: remove it once the qubes it served have stopped")
    try:
        if not ran(col.run(f"{prefix}probe-only/drop-in", ["sh", "-c", 'mkdir -p "$1" && cat > "$1/$2"', "sh", folder,
                                                           PROBE_ONLY_DROPIN], stdin=PROBE_ONLY_TEXT.encode())) \
                or not ran(col.run(f"{prefix}probe-only/daemon-reload", ["systemctl", "daemon-reload"])):
            raise SystemExit(f"lend-qa {col.case}: could not make {unit} a no-op with {path}")
        yield
    finally:
        for vm in sorted(set(qubes) if qubes is not None else {name.split("@")[0] for name in _listed(col)}):
            if not ran(col.run(f"{prefix}probe-only/shutdown-{vm}", ["qvm-shutdown", "--wait", "--timeout", "120", vm])):
                col.run(f"{prefix}probe-only/kill-{vm}", ["qvm-kill", vm])
        col.run(f"{prefix}probe-only/undo-drop-in", ["rm", "-f", path])
        col.run(f"{prefix}probe-only/undo-daemon-reload", ["systemctl", "daemon-reload"])


def probe_lender(collect_case, kunit_logs: bool = False, lender: bool = False, ready=None):
    """L1, T1-T4 (diag5): a probe-lender case (S05-S10) checks what it needs before it changes anything (preflight),
    then runs with its window lender unit a no-op until its borrowers have stopped (probe_only), tracing with a ring
    buffer sized for it (traced). A34: when a lender case (S10) runs its lender-death race, collect records lender_state
    again once the borrowers stopped, also after a stop. R6-R63 (qa round 6): however the case ends, Xen tracing is off
    after it (xen_tracing_guard). allgpu: `ready`, the case's own checks of what it needs, runs right after preflight
    (S06 on an Intel host: memory.s06_preflight)."""
    collect_case = traced(collect_case)

    @functools.wraps(collect_case)
    def collect(col: Collector) -> None:
        dies = lender and "lender-death" in col.flags.get("race", "").split(",")
        with xen_tracing_guard(col):   # R6-R63 (qa round 6)
            preflight(col, kunit_logs, dies)
            if ready:
                ready(col)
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
        """One xentrace run into <rel>. `first`: drop what the trace buffers hold from before (-D). `last`: disable
        tracing when xentrace exits; otherwise (-x) tracing stays on, and the next run (first=False) takes every record
        this one left behind. R6-R53 (qa round 6): the run returns once xentrace printed its evtmask line, within
        EVTMASK_S s, and its record keeps its stderr up to there too; without that line collect ends the run, records
        it and stops. xentrace prints that line before it turns tracing on and, with -D, drops the old records
        (tools/xentrace/xentrace.c: main() sets the mask, then monitor_tbufs() calls get_tbufs() and discards), so a
        phase starts its trace with trace_from_now(), not with a first run. R6-R63, R6-R72 (qa round 6): once a run printed
        its evtmask line, with -x or without, collect notes that tracing may be on (col.xen_tracing_on): it turns tracing
        on as it goes on, and only a run without -x that exits 0 (stop) turned it off again."""
        self.col, self.rel, self.last, self.stopped = col, rel, last, False
        self.path = col.private / rel
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.argv = [col.tool("xentrace"), *(["-D"] if first else []), *([] if last else ["-x"]), "-e", mask, "-S", "256",
                     str(self.path)]
        self.t0 = now()
        self.proc = subprocess.Popen(self.argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.head = b""
        fd, deadline = self.proc.stderr.fileno(), time.monotonic() + EVTMASK_S
        while not EVTMASK.search(self.head):
            ready = select.select([fd], [], [], max(0.0, deadline - time.monotonic()))[0]
            chunk = os.read(fd, 4096) if ready else b""
            if not chunk:
                self.proc.kill()
                self.stop()
                said = self.head.decode("utf-8", "replace").strip()[-200:]
                raise SystemExit(f"lend-qa {col.case}: xentrace for {rel} printed no `change evtmask` line within "
                                 f"{EVTMASK_S} s: {said!r}")
            self.head += chunk
        col.xen_tracing_on = True   # R6-R72 (qa round 6): from its evtmask line on, the run may turn tracing on

    def stop(self) -> None:
        """Stops the run with SIGINT, as xentrace expects, and records it; R6-R63 (qa round 6): once, so a second call
        does nothing. xentrace prints its evtmask line before it sets its SIGINT handler (tools/xentrace/xentrace.c),
        and a SIGINT before then kills it with tracing on, so the SIGINT waits until /proc/<pid>/status lists SIGINT as
        caught (SigCgt) or the run has exited, at most SIGCGT_S s. Past that collect kills the run, records it and
        stops, with tracing noted as maybe on. A run without -x that exited 0 turned tracing off."""
        if self.stopped:
            return
        self.stopped = True
        deadline = time.monotonic() + SIGCGT_S
        while self.proc.poll() is None and not sigint_caught(self.proc.pid):
            if time.monotonic() >= deadline:
                self.col.xen_tracing_on = True
                self.proc.kill()
                self.save()
                raise SystemExit(f"lend-qa {self.col.case}: xentrace for {self.rel} set no SIGINT handler within "
                                 f"{SIGCGT_S} s")
            time.sleep(0.01)
        self.proc.send_signal(signal.SIGINT)
        self.save()
        if self.last and self.proc.returncode == 0:
            self.col.xen_tracing_on = False

    def save(self) -> None:
        out, err = self.proc.communicate(timeout=120)
        self.col._record(self.rel.removesuffix(".bin") + "-xentrace", self.argv, "dom0", self.proc.returncode, out,
                         self.head + err, self.t0, now())


def ftrace_start(col: Collector) -> None:
    for name, value in (("tracing_on", "0"), ("trace_clock", TRACE_CLOCK), ("trace", ""),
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


def short_xen_trace(col: Collector, rel: str, **kwargs) -> XenTrace:
    """xentrace for up to about a second, then stopped: one that cannot trace (ENOSYS) has exited with its error by
    then, and one that runs has set its signal handlers, so the SIGINT lets it save what it read and, unless -x, turn
    Xen tracing off. R6-R72 (qa round 6): however the wait ends, the run is stopped and recorded."""
    run = XenTrace(col, rel, **kwargs)
    try:
        run.proc.wait(timeout=1)
    except subprocess.TimeoutExpired:
        pass
    finally:
        run.stop()
    return run


def trace_from_now(col: Collector, rel: str, mask: str = TRC_MEM_MASK, last: bool = True) -> XenTrace:
    """R6-R53 (qa round 6): a Xen trace into <rel> of every record from this call on. A short run drops the old records
    and leaves tracing on (-D -x into <rel>-arm.bin, as short_xen_trace runs it: SIGINT about a second after its
    evtmask line); collect stops unless it exited 0. The run returned then starts without -D, so whatever happens while
    it starts waits in Xen's buffers until it reads them. R6-R63 (qa round 6): if either run fails, tracing_off()
    switches tracing off (<rel>-off) before collect stops."""
    try:
        arm = short_xen_trace(col, rel.removesuffix(".bin") + "-arm.bin", mask=mask, last=False)
        if arm.proc.returncode != 0:
            raise SystemExit(f"lend-qa {col.case}: the xentrace that turns tracing on for {rel} exited "
                             f"{arm.proc.returncode}")
        return XenTrace(col, rel, mask, first=False, last=last)
    except BaseException:
        report(tracing_off(col, rel.removesuffix(".bin") + "-off.bin"))   # R6-R63 (qa round 6)
        raise


def sigint_caught(pid: int) -> bool:
    """R6-R63 (qa round 6): whether /proc/<pid>/status lists SIGINT among the signals the process catches (SigCgt, a hex
    mask with bit n-1 for signal n)"""
    try:
        status = Path(f"/proc/{pid}/status").read_text()
    except OSError:
        return False
    found = re.search(r"^SigCgt:\s*([0-9a-f]+)$", status, re.M)
    return found is not None and bool(int(found[1], 16) >> (signal.SIGINT - 1) & 1)


def tracing_off(col: Collector, rel: str) -> str | None:
    """R6-R63 (qa round 6): when a run may have left Xen tracing on (col.xen_tracing_on), a short xentrace run without
    -x into <rel>, recorded as <rel>-xentrace without .bin, which turns tracing off as it exits. Returns why tracing may
    still be on, or None."""
    if not getattr(col, "xen_tracing_on", False):
        return None
    try:
        run = short_xen_trace(col, rel, first=False)
    except SystemExit as stop:
        return str(stop)
    if getattr(col, "xen_tracing_on", False):
        return f"lend-qa {col.case}: {run.rel}: xentrace exited {run.proc.returncode}, so Xen tracing may still be on"
    return None


def report(why: str | None) -> None:
    """R6-R63 (qa round 6): an error path's tracing_off() result, printed beside the error that ends the case, which
    stays the error"""
    if why:
        print(why, file=sys.stderr)


@contextlib.contextmanager
def xen_tracing_guard(col: Collector):
    """R6-R63 (qa round 6): around a probe-lender case, collect's last step on Xen tracing: however the case ends,
    tracing_off() switches tracing off if a run may have left it on (xen-trace-off); a case that ended without an error
    stops if tracing may still be on"""
    try:
        yield
    except BaseException:
        report(tracing_off(col, "xen-trace-off.bin"))
        raise
    why = tracing_off(col, "xen-trace-off.bin")
    if why:
        raise SystemExit(why)


def xen_trace_check(col: Collector) -> None:
    """T1 (diag5): xentrace runs for about a second. It allocates Xen's trace buffers itself (-S) where this boot has
    none; when it fails, ENOSYS from a Xen built without CONFIG_TRACEBUFFER included, the case stops."""
    run = short_xen_trace(col, "preflight/xen-trace.bin")
    if run.proc.returncode != 0:
        raise SystemExit(f"lend-qa {col.case}: Xen has no trace buffers")


@contextlib.contextmanager
def tracing(col: Collector):
    """T2 (diag5): around a probe-lender case, after its preflight. The tracefs settings it changes are recorded
    (`tracefs-before`), then each CPU's ring buffer holds TRACE_BUFFER_KB and the trace clock is TRACE_CLOCK, read back
    as `tracefs-clock` (R6-B3, R6-B5, qa round 6). When the case ends, or stops, tracing is off and the buffer size, the
    clock and the xen_privcmd event switches go back to the recorded values (`tracefs-after`)."""
    clock = TRACEFS / "trace_clock"
    settings = [TRACEFS / "buffer_size_kb", clock, *privcmd_event_switches()]
    col.run("tracefs-before", ["grep", "-H", ".", *map(str, settings)])
    old = {path: path.read_text() for path in settings}
    old[settings[0]] = in_use_kb(old[settings[0]])
    old[clock] = ftrace.selected_clock(old[clock])    # trace_clock lists every clock, the selected one in brackets
    (TRACEFS / "buffer_size_kb").write_text(f"{TRACE_BUFFER_KB}\n")
    clock.write_text(f"{TRACE_CLOCK}\n")
    col.run("tracefs-clock", ["grep", "-H", ".", str(clock)])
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
    what the last one left in the buffers, and on exit <phase>/xen-trace.bin is the three runs' output joined. R6-R53 (qa
    round 6): a phase that starts a chain (`first`) starts its trace with trace_from_now(); a later phase of a chain
    (first=False) follows one that left tracing on (last=False), and its run takes every record from that phase's end
    on, so nothing between the two is lost. R6-R63 (qa round 6): a phase that ends with an error switches Xen tracing off
    (tracing_off, <phase>/xen-trace-off), since its runs may have left it on."""

    def __init__(self, col: Collector, phase: str, mask: str = TRC_MEM_MASK, inner: str | None = None, first: bool = True,
                 last: bool = True):
        self.col, self.phase, self.mask, self.inner_phase = col, phase, mask, inner
        self.first, self.last = first, last
        self.runs: list[XenTrace] = []

    def __enter__(self) -> "Phase":
        ftrace_start(self.col)
        cut = self.inner_phase is not None
        rel, last = f"{self.phase}/xen-trace{'-1' if cut else ''}.bin", self.last and not cut
        self.runs.append(trace_from_now(self.col, rel, self.mask, last) if self.first
                         else XenTrace(self.col, rel, self.mask, first=False, last=last))
        return self

    @contextlib.contextmanager
    def inner(self):
        self.runs[-1].stop()
        self.runs.append(XenTrace(self.col, f"{self.inner_phase}/xen-trace.bin", self.mask, first=False, last=False))
        try:
            yield
        finally:
            self.runs[-1].stop()
            self.runs.append(XenTrace(self.col, f"{self.phase}/xen-trace-3.bin", self.mask, first=False, last=self.last))

    def __exit__(self, exc_type, *exc) -> None:
        self.runs[-1].stop()
        if self.inner_phase is not None and len(self.runs) == 1:
            # R6-R2 (qa round 6): inner() never ran, so run 1 exited with Xen tracing left on (-x): a last run turns it off
            self.runs.append(short_xen_trace(self.col, f"{self.phase}/xen-trace-3.bin", mask=self.mask, first=False,
                                             last=self.last))
        if exc_type is not None:
            # R6-R63 (qa round 6): the phase ended with an error, and its runs may have left Xen tracing on
            report(tracing_off(self.col, f"{self.phase}/xen-trace-off.bin"))
        elif self.inner_phase is not None:
            (self.col.private / self.phase / "xen-trace.bin").write_bytes(b"".join(r.path.read_bytes() for r in self.runs))
        ftrace_save(self.col, self.phase)


def fresh_instance(inst: Path) -> None:
    """R6-B3 (qa round 6): collect's own tracefs instance, on TRACE_CLOCK (a new instance's clock is local, per CPU), with
    no event left from an instance of that name that was there before"""
    inst.mkdir(exist_ok=True)
    (inst / "trace_clock").write_text(f"{TRACE_CLOCK}\n")
    (inst / "trace").write_text("\n")


class PinTrace:
    """Function tracer with stacks on pin/GUP/attach entry points, in its own tracefs instance (fresh_instance). R6-B3
    (qa round 6): collect records the functions the kernel resolved from PIN_FUNCTIONS (<rel>-filter.txt) and the
    instance's clock (<rel>-clock.txt)"""

    def __init__(self, col: Collector, rel: str):
        self.col, self.rel = col, rel
        self.inst = TRACEFS / "instances" / "lend-qa-pins"

    def __enter__(self) -> "PinTrace":
        try:
            self.start()
        except BaseException:    # R6-R2 (qa round 6): a start that fails part-way leaves no tracer on
            if self.inst.exists():
                self.inst.rmdir()    # tracefs turns an instance's tracer off as it removes the instance
            raise
        return self

    def start(self) -> None:
        fresh_instance(self.inst)
        pins = NOUVEAU_PIN_FUNCTIONS if getattr(self.col, "vendor", "amd") == "nvidia" else PIN_FUNCTIONS
        (self.inst / "set_ftrace_filter").write_text(" ".join(pins) + "\n")
        shutil.copyfile(self.inst / "set_ftrace_filter", self.col.private / trace_setting(self.rel, "filter"))
        shutil.copyfile(self.inst / "trace_clock", self.col.private / trace_setting(self.rel, "clock"))
        (self.inst / "current_tracer").write_text("function\n")
        (self.inst / "options/func_stack_trace").write_text("1\n")
        (self.inst / "options/sym-offset").write_text("1\n")    # frames carry their module, e.g. [xen_privcmd]
        (self.inst / "buffer_size_kb").write_text(f"{TRACE_BUFFER_KB}\n")    # T2; the instance goes away on exit
        (self.inst / "tracing_on").write_text("1\n")

    def __exit__(self, *exc) -> None:
        (self.inst / "tracing_on").write_text("0\n")
        shutil.copyfile(self.inst / "trace", self.col.private / self.rel)
        save_stats(self.inst, self.col.private / trace_stats(self.rel))
        (self.inst / "options/func_stack_trace").write_text("0\n")
        (self.inst / "options/sym-offset").write_text("0\n")
        (self.inst / "current_tracer").write_text("nop\n")
        self.inst.rmdir()


def kprobe_events(lines: list[str]) -> None:
    """Append to tracefs' kprobe_events, one write per line, through an O_APPEND descriptor: Python's and glibc's append
    modes also seek to the end, which kprobe_events refuses (EINVAL)"""
    fd = os.open(TRACEFS / "kprobe_events", os.O_WRONLY | os.O_APPEND)
    try:
        for line in lines:
            os.write(fd, f"{line}\n".encode())
    finally:
        os.close(fd)


class RefTrace:
    """R6-B3 (qa round 6): S06's page-reference instrument. It defines REF_PROBES and enables them in its own tracefs
    instance (fresh_instance); collect records the definitions as the kernel lists them (<rel>-probes.txt) and the
    instance's clock (<rel>-clock.txt). On exit it saves the instance's trace (<rel>) and statistics, then removes the
    instance and the definitions."""

    def __init__(self, col: Collector, rel: str):
        self.col, self.rel = col, rel
        self.inst = TRACEFS / "instances" / "lend-qa-refs"

    def __enter__(self) -> "RefTrace":
        if (TRACEFS / "events" / REF_GROUP).exists():
            raise SystemExit(f"lend-qa {self.col.case}: kprobe events {REF_GROUP} are there already: remove them once the "
                             "lend-qa run that defined them has ended")
        try:
            self.start()
        except BaseException:    # R6-R2 (qa round 6): a start that fails part-way removes what it set up
            self.remove()
            raise
        return self

    def start(self) -> None:
        kprobe_events(list(REF_PROBES))
        (self.col.private / self.rel).parent.mkdir(parents=True, exist_ok=True)
        defined = (TRACEFS / "kprobe_events").read_text().splitlines(keepends=True)
        (self.col.private / trace_setting(self.rel, "probes")).write_text(
            "".join(line for line in defined if f":{REF_GROUP}/" in line))
        fresh_instance(self.inst)
        shutil.copyfile(self.inst / "trace_clock", self.col.private / trace_setting(self.rel, "clock"))
        (self.inst / "buffer_size_kb").write_text(f"{TRACE_BUFFER_KB}\n")
        (self.inst / "events" / REF_GROUP / "enable").write_text("1\n")
        (self.inst / "tracing_on").write_text("1\n")

    def remove(self) -> None:
        """What a start that failed part-way left: the instance (tracefs turns its events off as it removes it), then
        the probes of REF_GROUP that kprobe_events lists"""
        if self.inst.exists():
            self.inst.rmdir()
        kprobe_events([f"-:{line.split()[0][2:]}" for line in (TRACEFS / "kprobe_events").read_text().splitlines()
                       if line.startswith(f"p:{REF_GROUP}/")])

    def __exit__(self, *exc) -> None:
        (self.inst / "tracing_on").write_text("0\n")
        shutil.copyfile(self.inst / "trace", self.col.private / self.rel)
        save_stats(self.inst, self.col.private / trace_stats(self.rel))
        (self.inst / "events" / REF_GROUP / "enable").write_text("0\n")
        self.inst.rmdir()
        kprobe_events([f"-:{probe.split()[0][2:]}" for probe in REF_PROBES])


def page_refs(col: Collector, when: str, step: str, pid: int, size: int,
              frames: list[tuple[str, int]]) -> list[tuple[str, int]]:
    """R6-B3, R6-R58 (qa round 6): REFS_SCRIPT once while RefTrace's events are on (refs/<when>-<step>), on the BO's
    frames as (kind, frame) pairs: `during` those the lend path resolved in the step's phase (resolved_frames), `before`
    those of the step before. Returns the pairs it read, none when it failed."""
    run = col.run(f"refs/{when}-{step}", ["python3", "-c", REFS_SCRIPT, when, str(pid), str(size),
                                         *[f"{kind}:{frame:#x}" for kind, frame in frames]])
    if not ran(run):
        return []
    return [(kind, int(frame, 16)) for kind, frame in re.findall(
        r"^PAGE index=\d+ kind=(ram|iomem) frame=(0x[0-9a-f]+) pfn=0x[0-9a-f]+ entry=[08]$", run.stdout.decode(), re.M)]


def lend_window(col: Collector, phase: str, xid: int, first_gfn: int, nr: int) -> int | None:
    """R6-R58 (qa round 6): the privcmd window that opened xid's lending window (first_gfn, nr), from the phase's saved
    linux-trace.txt; None unless exactly one did"""
    wins = {e.fields["window"] for e in ftrace.events((col.private / phase / "linux-trace.txt").read_text())
            if e.name == "privcmd_lend_window" and e.fields.get("state") == "open"
            and (e.fields.get("dom"), e.fields.get("first_gfn"), e.fields.get("nr")) == (xid, first_gfn, nr)}
    return wins.pop() if len(wins) == 1 else None


def resolved_frames(col: Collector, phase: str, window: int | None, first_gfn: int, pages: int) -> list[tuple[str, int]]:
    """R6-R58 (qa round 6): each BO page's (kind, frame) as the lend path last resolved it with rc 0 on the window, from
    the phase's saved linux-trace.txt; [] when the window is unknown or a GFN has no such resolve (REFS_SCRIPT then exits
    1, and verify fails no-lend-path-refs)"""
    if window is None:
        return []
    last = {e.fields["gfn"]: (e.fields["kind"], e.fields["frame"])
            for e in ftrace.events((col.private / phase / "linux-trace.txt").read_text())
            if e.name == "privcmd_lend_resolve" and e.fields.get("window") == window and e.fields.get("rc") == 0}
    frames = [last.get(first_gfn + i) for i in range(pages)]
    return frames if all(frames) else []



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


def lender_probe(col: Collector, obs: str, user: str | None = None, scope: list[str] | tuple = ()) -> Session:
    """A probe-lender case's lend-probe session (S05-S10), started once no other process holds a lend session; allgpu:
    `scope`, a command that starts it in a unit of its own (S06 on an Intel host: common.LENDER_SCOPE)"""
    window_free(col, obs)
    return probe(col, obs, user, scope)


def probe(col: Collector, obs: str, user: str | None = None, scope: list[str] | tuple = ()) -> Session:
    cfg = getattr(col, "cfg", None) or {}
    render = (cfg.get("render_node") or cfg.get("expect", {}).get("render_node")) if getattr(col, "case", "") == "S06" else None
    tail = ["--render", render] if isinstance(render, str) and render and render != "/dev/dri/renderD128" else []
    argv = [*scope, col.tool("lend_probe"), *tail]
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
