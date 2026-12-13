"""T1, T2 (diag5): collect checks Xen tracing and tracefs before a probe-lender case changes anything, sizes and
restores the tracefs ring buffer, and records each CPU's ring-buffer statistics with every snapshot. TEST DOUBLES only:
a directory stands in for tracefs and a script for xentrace; nothing here touches a real tracefs or Xen."""
import contextlib
import errno
import io
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lendqa.collect import Collector  # noqa: E402
from lendqa.collectors import lab  # noqa: E402

STATS = "entries: {n}\noverrun: 0\ncommit overrun: 0\nbytes: 64\noldest event ts:  1000.000100\nnow ts:  1000.900000\n" \
        "dropped events: 0\nread events: 0\n"
#: TEST DOUBLE of a working xentrace: writes its trace file and exits 0 at once, so the SIGINT that stops a real
#: xentrace finds it gone (Popen.send_signal skips a process that has exited) and no timing is involved
XENTRACE_WORKS = "import sys\nprint('change evtmask to 0x10f000', file=sys.stderr)\nopen(sys.argv[-1], 'wb').close()\n"
#: TEST DOUBLE of xentrace on a Xen built without CONFIG_TRACEBUFFER
XENTRACE_ENOSYS = "import sys\nprint('change evtmask to 0x10f000', file=sys.stderr)\n" \
                  "print('xentrace: Failed to get trace buffer pointer: Function not implemented', " \
                  "file=sys.stderr)\nsys.exit(1)\n"
#: TEST DOUBLE of a xentrace that prints its evtmask line late. It sets its SIGINT handler first, which writes its trace
#: file and exits 0 as XENTRACE_SIGNALLED's does, prints its first line and writes "ready" into the FIFO named in
#: LEND_QA_TEST_READY; it prints its evtmask line only after reading a line from the FIFO named in LEND_QA_TEST_GO, then
#: waits for its SIGINT
XENTRACE_GATED = ("import os, signal, sys\n"
                  "def done(*_):\n"
                  "    open(sys.argv[-1], 'wb').close()\n"
                  "    os._exit(0)\n"
                  "signal.signal(signal.SIGINT, done)\n"
                  "print('xentrace: starting', file=sys.stderr, flush=True)\n"
                  "with open(os.environ['LEND_QA_TEST_READY'], 'w') as ready:\n"
                  "    ready.write('ready\\n')\n"
                  "with open(os.environ['LEND_QA_TEST_GO']) as go:\n"
                  "    go.readline()\n"
                  "print('change evtmask to 0x10f000', file=sys.stderr, flush=True)\n"
                  "while True:\n"
                  "    signal.pause()\n")

#: TEST DOUBLE of xentrace with its SIGINT handler set before its evtmask line: it waits, and on SIGINT writes its trace
#: file and exits 0. A run into a file whose name ends with $LEND_QA_TEST_FAIL prints nothing and exits 1, as a xentrace
#: that cannot start
XENTRACE_SIGNALLED = ("import os, signal, sys\n"
                      "if sys.argv[-1].endswith(os.environ.get('LEND_QA_TEST_FAIL') or '\\0'):\n"
                      "    sys.exit(1)\n"
                      "def done(*_):\n"
                      "    open(sys.argv[-1], 'wb').close()\n"
                      "    os._exit(0)\n"
                      "signal.signal(signal.SIGINT, done)\n"
                      "print('change evtmask to 0x10f000', file=sys.stderr, flush=True)\n"
                      "while True:\n"
                      "    signal.pause()\n")
#: TEST DOUBLE of xentrace that prints its evtmask line, then, for a file whose name ends with $LEND_QA_TEST_FAIL, exits 1
#: (a run that may have turned tracing on and failed); otherwise it waits, and on SIGINT writes its file and exits 0
XENTRACE_FAILS_AFTER_EVTMASK = ("import os, signal, sys\n"
                                "def done(*_):\n"
                                "    open(sys.argv[-1], 'wb').close()\n"
                                "    os._exit(0)\n"
                                "signal.signal(signal.SIGINT, done)\n"
                                "print('change evtmask to 0x10f000', file=sys.stderr, flush=True)\n"
                                "if sys.argv[-1].endswith(os.environ.get('LEND_QA_TEST_FAIL') or '\\0'):\n"
                                "    sys.exit(1)\n"
                                "while True:\n"
                                "    signal.pause()\n")
#: TEST DOUBLE of xentrace as it starts: it prints its evtmask line before it sets its SIGINT handler
#: (tools/xentrace/xentrace.c), so a SIGINT before then kills it; it sets the handler once $LEND_QA_TEST_GO exists
XENTRACE_LATE_HANDLER = ("import os, signal, sys, time\n"
                         "signal.signal(signal.SIGINT, signal.SIG_DFL)\n"
                         "print('change evtmask to 0x10f000', file=sys.stderr, flush=True)\n"
                         "while not os.path.exists(os.environ['LEND_QA_TEST_GO']):\n"
                         "    time.sleep(0.01)\n"
                         "def done(*_):\n"
                         "    open(sys.argv[-1], 'wb').close()\n"
                         "    os._exit(0)\n"
                         "signal.signal(signal.SIGINT, done)\n"
                         "while True:\n"
                         "    signal.pause()\n")


def kill_children_running(script: str) -> int:
    """R6-R95: SIGKILL this process's children whose command line names script, and count them. A child's pid stays
    its own until this process reaps it, so no other process can be hit."""
    killed = 0
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            ppid = int(stat.read_text().rsplit(")", 1)[1].split()[1])
            cmdline = (stat.parent / "cmdline").read_bytes().split(b"\0")
        except (OSError, IndexError, ValueError):   # a process that ended during the scan
            continue
        if ppid == os.getpid() and script.encode() in cmdline:
            os.kill(int(stat.parent.name), signal.SIGKILL)
            killed += 1
    return killed


def fake_tracefs(root: Path) -> Path:
    """TEST DOUBLE of /sys/kernel/tracing: the files collect reads and writes, as plain files"""
    for name, text in (("tracing_on", "1\n"), ("trace_clock", "local [global]\n"), ("trace", "# tracer: nop\n"),
                       ("buffer_size_kb", "7 (expanded: 1408)\n"), ("events/xen_privcmd/enable", "X\n"),
                       ("events/xen_privcmd/privcmd_lend_window/enable", "0\n"),
                       ("events/xen_privcmd/privcmd_lend_fault/enable", "1\n"),
                       ("per_cpu/cpu0/stats", STATS.format(n=3)), ("per_cpu/cpu1/stats", STATS.format(n=0))):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


class Dom0Double(Collector):
    """TEST DOUBLE of a collector in dom0: each command is recorded with exit 0 (the tracefs settings it greps print as
    `path:value`), and the context's xentrace is a stand-in script"""

    def __init__(self, root: Path, xentrace: str):
        self.case, self.flags, self.cfg = "S05", {}, {}
        root.mkdir(parents=True)
        script = root / "xentrace"
        script.write_text(f"#!{sys.executable}\n{xentrace}")
        script.chmod(0o755)
        self.context = {"tools": {"xentrace": str(script), "lend_probe": "/bin/true"}}
        self.dir, self.private = root, root / "private"
        self.private.mkdir(parents=True)
        self.observations: list[str] = []

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        self.observations.append(obs)
        out = "".join(f"{p}:{Path(p).read_text().strip()}\n" for p in argv[3:]).encode() if argv[:3] == ["grep", "-H", "."] \
            else b""
        self._record(obs, list(argv), where, 0, out, b"", (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, 0, out, b"")


class TracingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tracefs = fake_tracefs(Path(self.tmp.name) / "tracing")
        patcher = mock.patch.object(lab, "TRACEFS", self.tracefs)
        patcher.start()
        self.addCleanup(patcher.stop)

    def collector(self, xentrace: str) -> Dom0Double:
        return Dom0Double(Path(self.tmp.name) / "case", xentrace)

    def test_no_trace_buffers_stops_before_any_change(self):
        col, ran = self.collector(XENTRACE_ENOSYS), []
        with self.assertRaises(SystemExit) as stop, contextlib.redirect_stderr(io.StringIO()):
            lab.probe_lender(lambda c: ran.append(c))(col)
        self.assertEqual(str(stop.exception), "lend-qa S05: Xen has no trace buffers")
        self.assertEqual(ran, [])
        self.assertEqual((self.tracefs / "buffer_size_kb").read_text(), "7 (expanded: 1408)\n")
        self.assertEqual(col.observations, ["preflight/lend-probe"])
        self.assertTrue((col.private / "preflight/xen-trace-xentrace.cmd.json").is_file())

    def test_missing_tracefs_file_stops_before_any_change(self):
        (self.tracefs / "buffer_size_kb").unlink()
        col = self.collector(XENTRACE_WORKS)
        with self.assertRaises(SystemExit) as stop:
            lab.preflight(col, kunit_logs=False)
        self.assertEqual(str(stop.exception), "lend-qa S05: tracefs has no buffer_size_kb")
        self.assertFalse((col.private / "preflight/xen-trace-xentrace.cmd.json").exists())

    def test_buffer_sized_while_tracing_and_restored(self):
        col = self.collector(XENTRACE_WORKS)
        lab.preflight(col, kunit_logs=False)
        self.assertTrue((col.private / "preflight/xen-trace-xentrace.cmd.json").is_file())
        with self.assertRaises(RuntimeError), lab.tracing(col):
            self.assertEqual((self.tracefs / "buffer_size_kb").read_text(), f"{lab.TRACE_BUFFER_KB}\n")
            raise RuntimeError("the case stopped")
        self.assertEqual((self.tracefs / "buffer_size_kb").read_text(), "1408\n")
        self.assertEqual((self.tracefs / "events/xen_privcmd/privcmd_lend_window/enable").read_text(), "0\n")
        self.assertEqual((self.tracefs / "events/xen_privcmd/privcmd_lend_fault/enable").read_text(), "1\n")
        self.assertEqual((self.tracefs / "tracing_on").read_text(), "0\n")
        self.assertIn("buffer_size_kb:7 (expanded: 1408)", (col.private / "tracefs-before.stdout").read_text())
        self.assertTrue((col.private / "tracefs-after.cmd.json").is_file())

    def test_trace_clock_global_while_tracing_and_restored(self):
        clock = self.tracefs / "trace_clock"
        clock.write_text("[local] global counter\n")
        col = self.collector(XENTRACE_WORKS)
        with lab.tracing(col):
            self.assertEqual(clock.read_text(), f"{lab.TRACE_CLOCK}\n")
        self.assertEqual(lab.TRACE_CLOCK, "global")
        self.assertEqual(clock.read_text(), "local\n")
        self.assertIn(f"{clock}:[local] global counter", (col.private / "tracefs-before.stdout").read_text())
        self.assertEqual((col.private / "tracefs-clock.stdout").read_text(), f"{clock}:global\n")
        self.assertIn(f"{clock}:local", (col.private / "tracefs-after.stdout").read_text())

    def test_phase_saves_per_cpu_stats(self):
        col = self.collector(XENTRACE_WORKS)
        lab.ftrace_save(col, "refault")
        self.assertEqual((col.private / "refault/linux-trace-stats.txt").read_text(),
                         f"cpu0\n{STATS.format(n=3)}cpu1\n{STATS.format(n=0)}")

    def test_pin_trace_sizes_its_buffer_and_saves_stats(self):
        inst = self.tracefs / "instances/lend-qa-pins"
        fake_tracefs(inst)
        (inst / "options").mkdir()
        col = self.collector(XENTRACE_WORKS)
        with mock.patch.object(Path, "rmdir"), lab.PinTrace(col, "lend-path-trace.txt"):
            self.assertEqual((inst / "buffer_size_kb").read_text(), f"{lab.TRACE_BUFFER_KB}\n")
        self.assertEqual((col.private / "lend-path-trace-stats.txt").read_text(),
                         f"cpu0\n{STATS.format(n=3)}cpu1\n{STATS.format(n=0)}")

    def test_pin_trace_records_filter_and_global_clock(self):
        inst = self.tracefs / "instances/lend-qa-pins"
        fake_tracefs(inst)
        (inst / "options").mkdir()
        (inst / "trace").write_text("a leftover event\n")
        col = self.collector(XENTRACE_WORKS)
        with mock.patch.object(Path, "rmdir"), lab.PinTrace(col, "lend-path-trace.txt"):
            self.assertEqual((inst / "trace_clock").read_text(), "global\n")
            self.assertEqual((inst / "trace").read_text(), "\n")
        self.assertEqual((col.private / "lend-path-trace-filter.txt").read_text(), " ".join(lab.PIN_FUNCTIONS) + "\n")
        self.assertEqual((col.private / "lend-path-trace-clock.txt").read_text(), "global\n")

    def test_ref_trace_defines_records_and_removes_its_probes(self):
        (self.tracefs / "kprobe_events").write_text("")
        inst = self.tracefs / "instances/lend-qa-refs"
        fake_tracefs(inst)
        (inst / "events" / lab.REF_GROUP).mkdir(parents=True)
        col = self.collector(XENTRACE_WORKS)
        with mock.patch.object(Path, "rmdir"), lab.RefTrace(col, "refs/linux-trace.txt"):
            self.assertEqual((inst / "events" / lab.REF_GROUP / "enable").read_text(), "1\n")
            self.assertEqual((inst / "trace_clock").read_text(), "global\n")
        defined = "".join(f"{probe}\n" for probe in lab.REF_PROBES)
        self.assertEqual((col.private / "refs/linux-trace-probes.txt").read_text(), defined)
        self.assertEqual((col.private / "refs/linux-trace-clock.txt").read_text(), "global\n")
        self.assertEqual((inst / "events" / lab.REF_GROUP / "enable").read_text(), "0\n")
        self.assertEqual((self.tracefs / "kprobe_events").read_text(),
                         defined + "".join(f"-:{probe.split()[0][2:]}\n" for probe in lab.REF_PROBES))

    def test_ref_trace_refuses_probes_left_defined(self):
        (self.tracefs / "kprobe_events").write_text("")
        (self.tracefs / "events" / lab.REF_GROUP).mkdir(parents=True)
        col = self.collector(XENTRACE_WORKS)
        with self.assertRaises(SystemExit) as stop, lab.RefTrace(col, "refs/linux-trace.txt"):
            pass
        self.assertIn(f"kprobe events {lab.REF_GROUP} are there already", str(stop.exception))
        self.assertEqual((self.tracefs / "kprobe_events").read_text(), "")

    def test_page_refs_passes_kind_and_frame(self):
        # R6-R58: the measurement gets each BO page's frame with its kind, as the lend path resolved it
        col = self.collector(XENTRACE_WORKS)
        self.assertEqual(lab.page_refs(col, "before", "gtt", 2841, 8192, [("ram", 0x10), ("iomem", 0x11)]), [])
        self.assertEqual(json.loads((col.private / "refs/before-gtt.cmd.json").read_text())["argv"],
                         ["python3", "-c", lab.REFS_SCRIPT, "before", "2841", "8192", "ram:0x10", "iomem:0x11"])

    def test_resolved_frames_takes_each_gfns_last_good_resolve(self):
        # R6-R58: per GFN, the last rc=0 privcmd_lend_resolve on the BO's window: a later failed resolve and another
        # window's resolve of the same GFN number do not count
        col = self.collector(XENTRACE_WORKS)
        lines = [f"lend-probe-2841 [003] ..... 100.{n:06d}: privcmd_lend_resolve: window={w} gen=12 gfn={g:#x} access=read "
                 f"kind={k} frame={f:#x} rc={rc} reason={'none' if rc == 0 else 'efault'}"
                 for n, (w, g, k, f, rc) in enumerate(((9, 0x140000, "ram", 0x10, 0), (9, 0x140001, "ram", 0x11, 0),
                                                        (9, 0x140000, "ram", 0x20, 0), (9, 0x140001, "ram", 0x30, -14),
                                                        (8, 0x140000, "ram", 0x40, 0)))]
        (col.private / "evict-vram").mkdir(parents=True)
        (col.private / "evict-vram/linux-trace.txt").write_text("# tracer: nop\n" + "\n".join(lines) + "\n")
        self.assertEqual(lab.resolved_frames(col, "evict-vram", 9, 0x140000, 2), [("ram", 0x20), ("ram", 0x11)])
        self.assertEqual(lab.resolved_frames(col, "evict-vram", 9, 0x140000, 3), [])

    def test_phase_ends_xen_tracing_when_it_fails_before_inner(self):
        # R6-R2: run 1 of a phase with an inner one exits with Xen tracing left on (-x), so a step that fails before
        # inner() must still end with a run that turns it off (neither -x nor -D)
        col, stop = self.collector(XENTRACE_WORKS), lab.XenTrace.stop
        def stop_after_exit(run):
            run.proc.wait()    # the stand-in exits by itself; waiting for that leaves no race with the SIGINT
            stop(run)
        with mock.patch.object(lab.XenTrace, "stop", stop_after_exit), self.assertRaises(SystemExit), \
                lab.Phase(col, "reuse", inner="reuse/stale"):
            raise SystemExit("lend-qa S05: a step failed")
        runs = [col.private / f"reuse/xen-trace-{n}-xentrace.cmd.json" for n in (1, 3)]
        self.assertTrue(runs[1].is_file())
        first, last = (json.loads(path.read_text())["argv"] for path in runs)
        self.assertIn("-x", first)
        self.assertNotIn("-x", last)
        self.assertNotIn("-D", last)

    def test_xen_trace_waits_for_xentrace_to_set_its_event_mask(self):
        # R6-R53: xentrace prints its evtmask line late; the run returns only after it, and its record keeps all of the
        # stderr it read on the way. R6-R94: the double says on one FIFO that it has started, and waits on another before
        # its evtmask line, so the run cannot have returned when it says so; no wait here is timed. R6-R95: neither FIFO
        # open blocks (the first is opened without blocking, the second read-write), and a run that never returns is
        # cleaned up: its double killed as this process's own child, whose pid stays its own until it is reaped
        ready_path, go_path = Path(self.tmp.name) / "ready", Path(self.tmp.name) / "go"
        os.mkfifo(ready_path)
        os.mkfifo(go_path)
        ready = os.open(ready_path, os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, ready)
        go = os.open(go_path, os.O_RDWR)
        self.addCleanup(os.close, go)
        done, runs = threading.Event(), []
        col = self.collector(XENTRACE_GATED)
        thread = threading.Thread(target=lambda: (runs.append(lab.XenTrace(col, "phase/xen-trace.bin")), done.set()),
                                  daemon=True)

        def clean_up():
            script = col.context["tools"]["xentrace"]
            if thread.is_alive():   # a run still starting: its double ends, and with it the run
                kill_children_running(script)
            thread.join(30)
            try:
                if runs:
                    runs[0].stop()
            finally:
                kill_children_running(script)   # a double that a failed or late run left behind, also if stop() raised
                thread.join(30)
        self.addCleanup(clean_up)
        with mock.patch.dict(os.environ, {"LEND_QA_TEST_READY": str(ready_path), "LEND_QA_TEST_GO": str(go_path)}):
            thread.start()
            said = os.read(ready, 64) if select.select([ready], [], [], 30)[0] else b""
            early = done.is_set()
            if said:   # a double that never said it started gets no go, so it cannot go on later
                os.write(go, b"go\n")
                done.wait(30)
        self.assertEqual((said, early, done.is_set()), (b"ready\n", False, True))
        runs[0].stop()
        stderr = (col.private / "phase/xen-trace-xentrace.stderr").read_text()
        self.assertEqual(stderr, "xentrace: starting\nchange evtmask to 0x10f000\n")

    def test_xen_trace_stops_when_xentrace_never_sets_its_event_mask(self):
        # R6-R53: a xentrace that exits before its evtmask line stops collect with the reason, and its run is recorded
        col, raised = self.collector("import sys\nprint('xentrace: cannot open privcmd', file=sys.stderr)\nsys.exit(1)\n"), []

        def start():
            try:
                lab.XenTrace(col, "phase/xen-trace.bin")
            except SystemExit as stop:
                raised.append(str(stop))
        thread = threading.Thread(target=start, daemon=True)
        thread.start()
        thread.join(30)
        self.assertEqual(len(raised), 1)
        self.assertIn("cannot open privcmd", raised[0])
        self.assertTrue((col.private / "phase/xen-trace-xentrace.cmd.json").is_file())

    def test_xen_trace_stops_when_the_evtmask_line_never_comes(self):
        # R6-R53: a xentrace that prints nothing is ended after EVTMASK_S s, and collect stops
        col, raised = self.collector("import time\ntime.sleep(45)\n"), []

        def start():
            try:
                lab.XenTrace(col, "phase/xen-trace.bin")
            except SystemExit as stop:
                raised.append(str(stop))
        with mock.patch.object(lab, "EVTMASK_S", 0.5):
            thread = threading.Thread(target=start, daemon=True)
            thread.start()
            thread.join(30)
        self.assertEqual(len(raised), 1)

    def test_phase_starts_its_trace_after_a_run_that_turns_tracing_on(self):
        # R6-R53: a phase that starts a chain first runs xentrace -D -x until a second after its evtmask line, then its
        # own run without -D, which reads every record Xen buffered since
        col = self.collector(XENTRACE_WORKS)
        with lab.Phase(col, "operation"):
            pass
        arm, run = (json.loads((col.private / f"operation/{name}-xentrace.cmd.json").read_text())["argv"]
                    for name in ("xen-trace-arm", "xen-trace"))
        self.assertEqual((arm[1:3], "-D" in run, "-x" in run), (["-D", "-x"], False, False))

    def test_phase_stops_when_the_run_that_turns_tracing_on_fails(self):
        # R6-R53: when xentrace -D -x does not exit 0, Xen may not trace, so the phase does not start
        col = self.collector(XENTRACE_ENOSYS)
        with self.assertRaises(SystemExit) as stop, lab.Phase(col, "operation"):
            pass
        self.assertIn("turns tracing on", str(stop.exception))

    def recorded(self, col: Dom0Double) -> list[tuple[str, list[str], int]]:
        """the collector's records as it writes them: (observation, argv, exit status)"""
        out, record = [], col._record

        def keep(obs, argv, where, rc, *rest, **kwargs):
            out.append((obs, list(argv), rc))
            return record(obs, argv, where, rc, *rest, **kwargs)
        col._record = keep
        return out

    @staticmethod
    def xentrace_runs(records: list) -> list[tuple[str, bool]]:
        """each xentrace record in the order collect wrote it: its run's file without .bin, and whether the run had -x"""
        return [(obs.removesuffix("-xentrace"), "-x" in argv) for obs, argv, _ in records if obs.endswith("-xentrace")]

    def test_an_error_inside_a_chained_phase_switches_xen_tracing_off(self):
        # R6-R63: a phase that leaves tracing on for the next one fails inside: its run ends, then a run without -x
        # switches tracing off, and each run is recorded once
        col = self.collector(XENTRACE_SIGNALLED)
        records = self.recorded(col)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(RuntimeError), \
                lab.Phase(col, "setup", last=False):
            raise RuntimeError("a step of the phase failed")
        self.assertEqual(self.xentrace_runs(records), [("setup/xen-trace-arm", True), ("setup/xen-trace", True),
                                                        ("setup/xen-trace-off", False)])
        self.assertFalse(col.xen_tracing_on)

    def test_an_error_between_chained_phases_switches_xen_tracing_off(self):
        # R6-R63: a probe-lender case fails after a phase left tracing on for the next: the case's end switches it off
        col = self.collector(XENTRACE_SIGNALLED)
        col.cfg = {"window_lender_unit": "xen-vhost-frontend@{xid}.service"}
        records = self.recorded(col)

        def case(c):
            with lab.Phase(c, "setup", last=False):
                pass
            raise RuntimeError("a step between the chained phases failed")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(RuntimeError):
            lab.probe_lender(case)(col)
        self.assertEqual(self.xentrace_runs(records), [("preflight/xen-trace", False), ("setup/xen-trace-arm", True),
                                                        ("setup/xen-trace", True), ("xen-trace-off", False)])
        self.assertFalse(col.xen_tracing_on)

    def test_a_case_that_leaves_xen_tracing_on_gets_it_switched_off(self):
        # R6-R63: a case that ends without an error, its last phase run with -x: the case's end switches tracing off
        col = self.collector(XENTRACE_SIGNALLED)
        records = self.recorded(col)
        with lab.xen_tracing_guard(col), lab.Phase(col, "setup", last=False):
            pass
        self.assertEqual(self.xentrace_runs(records), [("setup/xen-trace-arm", True), ("setup/xen-trace", True),
                                                        ("xen-trace-off", False)])
        self.assertFalse(col.xen_tracing_on)

    def test_chained_phases_end_with_xen_tracing_off_and_no_extra_run(self):
        # R6-R63: a chain that ends normally ends with a run without -x, which turns tracing off, so the case's end adds
        # no run
        col = self.collector(XENTRACE_SIGNALLED)
        records = self.recorded(col)
        with lab.xen_tracing_guard(col):
            with lab.Phase(col, "setup", last=False):
                pass
            with lab.Phase(col, "operation", first=False):
                pass
        self.assertEqual(self.xentrace_runs(records), [("setup/xen-trace-arm", True), ("setup/xen-trace", True),
                                                        ("operation/xen-trace", False)])
        self.assertFalse(col.xen_tracing_on)

    def test_a_failed_second_run_of_trace_from_now_switches_xen_tracing_off(self):
        # R6-R63: the arming run left tracing on and the phase's own run cannot start: tracing is switched off before
        # collect stops
        col, raised = self.collector(XENTRACE_SIGNALLED), []
        records = self.recorded(col)

        def phase():
            try:
                with lab.Phase(col, "operation"):
                    pass
            except SystemExit as stop:
                raised.append(stop)
        with mock.patch.dict(os.environ, {"LEND_QA_TEST_FAIL": "operation/xen-trace.bin"}), \
                contextlib.redirect_stderr(io.StringIO()):
            thread = threading.Thread(target=phase, daemon=True)   # a wait that never ends fails this test, not the run
            thread.start()
            thread.join(30)
        self.assertEqual(len(raised), 1)
        self.assertEqual(self.xentrace_runs(records), [("operation/xen-trace-arm", True), ("operation/xen-trace", False),
                                                        ("operation/xen-trace-off", False)])
        self.assertFalse(col.xen_tracing_on)

    def test_a_failed_third_run_of_an_inner_phase_switches_xen_tracing_off(self):
        # R6-R63: the run after inner() cannot start: the inner run is stopped and recorded once, and tracing is switched
        # off
        col, raised = self.collector(XENTRACE_SIGNALLED), []
        records = self.recorded(col)

        def phases():
            try:
                with lab.Phase(col, "reuse", inner="stale") as phase, phase.inner():
                    pass
            except SystemExit as stop:
                raised.append(stop)
        with mock.patch.dict(os.environ, {"LEND_QA_TEST_FAIL": "reuse/xen-trace-3.bin"}), \
                contextlib.redirect_stderr(io.StringIO()):
            thread = threading.Thread(target=phases, daemon=True)   # a wait that never ends fails this test, not the run
            thread.start()
            thread.join(30)
        self.assertEqual(len(raised), 1)
        self.assertEqual(self.xentrace_runs(records), [("reuse/xen-trace-1-arm", True), ("reuse/xen-trace-1", True),
                                                        ("stale/xen-trace", True), ("reuse/xen-trace-3", False),
                                                        ("reuse/xen-trace-off", False)])
        self.assertFalse(col.xen_tracing_on)

    def test_stop_waits_for_the_sigint_handler_xentrace_sets_after_its_evtmask_line(self):
        # R6-R63: xentrace prints its evtmask line before it sets its SIGINT handler, and a SIGINT before then kills it
        # with tracing on: stop() sends it only once /proc/<pid>/status shows SIGINT caught
        go, checked, outcome = Path(self.tmp.name) / "go", threading.Event(), []
        col, caught = self.collector(XENTRACE_LATE_HANDLER), lab.sigint_caught

        def seen(pid):
            found = caught(pid)
            if not found:
                checked.set()
            return found

        def stop():
            try:
                run.stop()
            except SystemExit as stopped:
                outcome.append(str(stopped))
        with mock.patch.dict(os.environ, {"LEND_QA_TEST_GO": str(go)}), mock.patch.object(lab, "sigint_caught", seen):
            run = lab.XenTrace(col, "phase/xen-trace.bin", last=False)
            stopper = threading.Thread(target=stop, daemon=True)
            stopper.start()
            waited = checked.wait(10)
            go.touch()
            stopper.join(30)
        if run.proc.poll() is None:
            run.proc.kill()
            run.proc.wait()
        self.assertEqual((waited, stopper.is_alive(), outcome, run.proc.returncode), (True, False, [], 0))

    def test_stop_gives_up_on_a_run_that_never_sets_its_sigint_handler(self):
        # R6-R63: within SIGCGT_S s; then collect kills the run, records it once and stops, with tracing noted as maybe
        # on
        col, outcome = self.collector(XENTRACE_LATE_HANDLER), []
        records = self.recorded(col)

        def stop():
            try:
                run.stop()
            except SystemExit as stopped:
                outcome.append(str(stopped))
        with mock.patch.dict(os.environ, {"LEND_QA_TEST_GO": str(Path(self.tmp.name) / "never")}), \
                mock.patch.object(lab, "SIGCGT_S", 0.5):
            run = lab.XenTrace(col, "phase/xen-trace.bin")
            stopper = threading.Thread(target=stop, daemon=True)
            stopper.start()
            stopper.join(10)
        alive = stopper.is_alive()
        if run.proc.poll() is None:
            run.proc.kill()
            run.proc.wait()
        stopper.join(10)
        self.assertEqual((alive, len(outcome), self.xentrace_runs(records)), (False, 1, [("phase/xen-trace", False)]))
        self.assertTrue(col.xen_tracing_on)

    def test_short_xen_trace_stops_its_run_however_its_wait_ends(self):
        # R6-R72: the wait for a short run ends with an error; the run is still stopped and recorded, once
        col, runs = self.collector(XENTRACE_SIGNALLED), []
        records, init = self.recorded(col), lab.XenTrace.__init__

        def interrupted_wait(run, *args, **kwargs):
            init(run, *args, **kwargs)
            runs.append(run)
            wait, calls = run.proc.wait, []

            def first_wait_fails(timeout=None):
                if not calls:
                    calls.append(timeout)
                    raise KeyboardInterrupt
                return wait(timeout)
            run.proc.wait = first_wait_fails
        try:
            with mock.patch.object(lab.XenTrace, "__init__", interrupted_wait), self.assertRaises(KeyboardInterrupt):
                lab.short_xen_trace(col, "preflight/xen-trace.bin")
        finally:
            for run in runs:   # a run no stop() ended is not left behind
                if run.proc.poll() is None:
                    run.proc.kill()
                    run.proc.wait()
                for stream in (run.proc.stdout, run.proc.stderr):
                    if not stream.closed:
                        stream.close()
        self.assertEqual(self.xentrace_runs(records), [("preflight/xen-trace", False)])
        self.assertIs(getattr(col, "xen_tracing_on", None), False)

    def test_a_run_without_x_that_fails_after_its_evtmask_line_gets_tracing_switched_off(self):
        # R6-R72: a preflight run, without -x, exits 1 after its evtmask line, when it may have turned tracing on: the
        # case's end switches tracing off
        col = self.collector(XENTRACE_FAILS_AFTER_EVTMASK)
        records = self.recorded(col)
        with mock.patch.dict(os.environ, {"LEND_QA_TEST_FAIL": "preflight/xen-trace.bin"}), lab.xen_tracing_guard(col):
            lab.short_xen_trace(col, "preflight/xen-trace.bin")
        self.assertEqual(self.xentrace_runs(records), [("preflight/xen-trace", False), ("xen-trace-off", False)])
        self.assertFalse(col.xen_tracing_on)

    def test_phase_runs_follow_its_first_and_last_flags(self):
        # R6-R65: -D only on a chain's arming run, -x on every run but the chain's last, and an arming run for each phase
        # that starts a chain
        calls = []

        class Run:   # TEST DOUBLE of lab.XenTrace: notes how each run starts, and writes an empty trace
            def __init__(self, col, rel, mask=lab.TRC_MEM_MASK, first=True, last=True):
                calls.append((rel, "-D" if first else "", "" if last else "-x"))
                self.rel, self.proc, self.path = rel, mock.Mock(returncode=0), col.private / rel
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_bytes(b"")

            def stop(self):
                pass

        col = self.collector(XENTRACE_WORKS)
        with mock.patch.object(lab, "XenTrace", Run):
            for name, first, last, inner in (("a", True, False, None), ("b", False, False, None), ("c", False, True, None),
                                             ("d", True, True, None), ("e", True, False, "ei"), ("f", False, True, "fi"),
                                             ("g", True, False, "gi")):
                with lab.Phase(col, name, first=first, last=last, inner=inner) as phase:
                    if name == "e":
                        with phase.inner():
                            pass
        self.assertEqual(calls, [("a/xen-trace-arm.bin", "-D", "-x"), ("a/xen-trace.bin", "", "-x"),
                                 ("b/xen-trace.bin", "", "-x"),
                                 ("c/xen-trace.bin", "", ""),
                                 ("d/xen-trace-arm.bin", "-D", "-x"), ("d/xen-trace.bin", "", ""),
                                 ("e/xen-trace-1-arm.bin", "-D", "-x"), ("e/xen-trace-1.bin", "", "-x"),
                                 ("ei/xen-trace.bin", "", "-x"), ("e/xen-trace-3.bin", "", "-x"),
                                 ("f/xen-trace-1.bin", "", "-x"), ("f/xen-trace-3.bin", "", ""),
                                 ("g/xen-trace-1-arm.bin", "-D", "-x"), ("g/xen-trace-1.bin", "", "-x"),
                                 ("g/xen-trace-3.bin", "", "-x")])

    def test_pin_trace_removes_its_instance_when_its_start_fails(self):
        # R6-R2: the instance's ring buffer cannot be sized (ENOMEM on a small dom0) after its function tracer is on;
        # a failed start must not leave that tracer running
        inst = self.tracefs / "instances/lend-qa-pins"
        fake_tracefs(inst)
        (inst / "options").mkdir()
        (inst / "buffer_size_kb").unlink()
        (inst / "buffer_size_kb").mkdir()    # so writing it fails
        col = self.collector(XENTRACE_WORKS)
        with mock.patch.object(Path, "rmdir", autospec=True, side_effect=shutil.rmtree), \
                self.assertRaises(IsADirectoryError), lab.PinTrace(col, "lend-path-trace.txt"):
            pass
        self.assertFalse(inst.exists())

    def test_ref_trace_removes_its_probe_when_the_next_is_refused(self):
        # R6-R2: a kernel that refuses the second probe (EINVAL) has defined the first, and a probe left defined stops
        # the next run (test_ref_trace_refuses_probes_left_defined)
        (self.tracefs / "kprobe_events").write_text("")
        col, write, refused = self.collector(XENTRACE_WORKS), os.write, f"{lab.REF_PROBES[1]}\n".encode()
        def kernel(fd, data):
            if data == refused:
                raise OSError(errno.EINVAL, "Invalid argument")
            return write(fd, data)
        with mock.patch.object(lab.os, "write", kernel), self.assertRaises(OSError), \
                lab.RefTrace(col, "refs/linux-trace.txt"):
            pass
        first = lab.REF_PROBES[0]
        self.assertEqual((self.tracefs / "kprobe_events").read_text(), f"{first}\n-:{first.split()[0][2:]}\n")

    def test_ref_trace_removes_instance_and_probes_when_its_start_fails(self):
        # R6-R2: the instance's ring buffer cannot be sized (ENOMEM) after both probes are defined
        (self.tracefs / "kprobe_events").write_text("")
        inst = self.tracefs / "instances/lend-qa-refs"
        fake_tracefs(inst)
        (inst / "buffer_size_kb").unlink()
        (inst / "buffer_size_kb").mkdir()    # so writing it fails
        col = self.collector(XENTRACE_WORKS)
        with mock.patch.object(Path, "rmdir", autospec=True, side_effect=shutil.rmtree), \
                self.assertRaises(IsADirectoryError), lab.RefTrace(col, "refs/linux-trace.txt"):
            pass
        self.assertFalse(inst.exists())
        self.assertEqual((self.tracefs / "kprobe_events").read_text(),
                         "".join(f"{probe}\n" for probe in lab.REF_PROBES)
                         + "".join(f"-:{probe.split()[0][2:]}\n" for probe in lab.REF_PROBES))
