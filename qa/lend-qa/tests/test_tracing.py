"""T1, T2 (diag5): collect checks Xen tracing and tracefs before a probe-lender case changes anything, sizes and
restores the tracefs ring buffer, and records each CPU's ring-buffer statistics with every snapshot. TEST DOUBLES only:
a directory stands in for tracefs and a script for xentrace; nothing here touches a real tracefs or Xen."""
import subprocess
import sys
import tempfile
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
XENTRACE_WORKS = "import sys\nopen(sys.argv[-1], 'wb').close()\n"
#: TEST DOUBLE of xentrace on a Xen built without CONFIG_TRACEBUFFER
XENTRACE_ENOSYS = "import sys\nprint('xentrace: Failed to get trace buffer pointer: Function not implemented', " \
                  "file=sys.stderr)\nsys.exit(1)\n"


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
        with self.assertRaises(SystemExit) as stop:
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
