"""allgpu: the vendor parameter. What collect records for an Intel host, on a TEST DOUBLE of dom0 and a stand-in tracefs
directory (invocation.json's vendor, the server's main process, the client's --driver, collect's i915 tracefs instance),
and how lend-qa reads an i915 trace. Not fixtures, not hardware."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lendqa import cli, collect, desktop, flags, ftrace  # noqa: E402
from lendqa.collect import Collector  # noqa: E402
from lendqa.cases import s03  # noqa: E402
from lendqa.collectors import gpu  # noqa: E402
from lendqa.raw import CaseData, Unparseable  # noqa: E402
from lendqa.verdict import Report  # noqa: E402

UNIT = "qubes-virtgpu-host@21.service"
TRACE = ("# tracer: nop\n#\n# entries-in-buffer/entries-written: 3/3   #P:4\n#\n"
         "         python3-3301    (   3301) [000] ..... 2399.999000: tracing_mark_write: lend-qa-i915 begin\n"
         " qubes-virtgpu-h-5133    (   5121) [002] ..... 2401.101000: i915_request_queue: dev=0, engine=0:0, ctx=13, "
         "seqno=2, flags=0x0\n"
         " qubes-virtgpu-h-5140    (-------) [001] ..... 2403.000000: i915_request_queue: dev=0, engine=1:0, ctx=14, "
         "seqno=9, flags=0x0\n")
CLOCK = "local global counter uptime perf [mono] mono_raw boot tai\n"


def i915_case(root: Path, trace: str, stats: str) -> CaseData:
    """A case directory holding native/'s i915 trace on mono with its ring-buffer statistics"""
    native = root / "private" / "native"
    native.mkdir(parents=True)
    for name, text in (("i915-trace.txt", trace), ("i915-trace-clock.txt", CLOCK), ("i915-trace-stats.txt", stats)):
        (native / name).write_text(text)
    return CaseData(root)


def collector(tmp: str, context: dict, case: str = "S03") -> Collector:
    env = {"LEND_QA_EVIDENCE": tmp, "LEND_QA_RUN_ID": "run", "LEND_QA_CONTEXT": str(Path(tmp) / "context.json")}
    with mock.patch.dict(os.environ, env):
        Path(env["LEND_QA_CONTEXT"]).write_text(json.dumps(context))
        return Collector(case, {})


class GpuDouble(Collector):
    """TEST DOUBLE of a collector in dom0: keeps each record's name and argv; `xl domid` prints 21 and `systemctl show`
    an Id and an InvocationID"""

    def __init__(self, root: Path, vendor: str):
        self.case, self.flags, self.vendor = "S03", {}, vendor
        self.context, self.cfg = {"tools": {"client": "vk-nonce-present"}}, {"server_unit": "qubes-virtgpu-host@{xid}.service"}
        self.dir, self.private = root, root / "private"
        self.records: list[tuple[str, list[str]]] = []

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        self.records.append((obs, list(argv)))
        stdout = "21\n" if argv[:2] == ["xl", "domid"] else f"Id={UNIT}\nInvocationID=0f\n" if "Id,InvocationID" in argv else ""
        return subprocess.CompletedProcess(argv, 0, stdout.encode(), b"")


class VendorContextTests(unittest.TestCase):
    def test_intel_context_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = collector(tmp, {"vendor": "intel", "S03": {}})
            self.assertEqual(col.vendor, "intel")
            self.assertEqual(json.loads((col.dir / "invocation.json").read_text())["vendor"], "intel")

    def test_amd_context_without_vendor_writes_invocation_as_before(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = collector(tmp, {"S03": {}})
            self.assertEqual(col.vendor, "amd")
            self.assertNotIn("vendor", json.loads((col.dir / "invocation.json").read_text()))

    def test_unknown_vendor_refused(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit):
            collector(tmp, {"vendor": "bogus", "S03": {}})

    def test_other_stage_vendor_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            collector(tmp, {"vendor": "amd", "S01": {}}, "S01")
            with self.assertRaises(SystemExit):
                collector(tmp, {"vendor": "intel", "S01": {}}, "S01")

    def test_stage_without_vendor_after_intel_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = collector(tmp, {"vendor": "intel", "S01": {}}, "S01")
            with self.assertRaises(SystemExit):
                collector(tmp, {"S01": {}}, "S01")
            self.assertEqual(json.loads((col.dir / "invocation.json").read_text())["vendor"], "intel")

    def test_intel_s06_collects(self):
        # allgpu (PLAN A3): S06 has Intel predicates
        with tempfile.TemporaryDirectory() as tmp:
            col = collector(tmp, {"vendor": "intel", "S06": {}}, "S06")
            self.assertEqual(json.loads((col.dir / "invocation.json").read_text())["vendor"], "intel")

    def test_intel_case_without_predicates_refused(self):
        # every case has Intel predicates now; a case added without them is refused before anything is written
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(collect, "INTEL_CASES", ("S01",)):
            with self.assertRaises(SystemExit):
                collector(tmp, {"vendor": "intel", "S02": {}}, "S02")
            self.assertFalse((Path(tmp) / "run").exists())

    def test_invocation_refuses_intel_case_without_predicates(self):
        invocation = {"case": "S02", "flags": flags.scenario("S02"), "vendor": "intel"}
        self.assertTrue(cli.invocation_check("S02", invocation)[0])
        with mock.patch.object(cli, "INTEL_CASES", ("S01",)):
            ok, detail = cli.invocation_check("S02", invocation)
        self.assertFalse(ok)
        self.assertIn("no Intel predicates", detail)


class IntelCollectTests(unittest.TestCase):
    def test_intel_server_pid_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            intel, amd = GpuDouble(Path(tmp), "intel"), GpuDouble(Path(tmp), "amd")
            gpu.server(intel, "native/", "gpu-a")
            gpu.server(amd, "native/", "gpu-a")
        self.assertIn(("native/server-pid", ["systemctl", "show", "-p", "MainPID", UNIT]), intel.records)
        self.assertNotIn("native/server-pid", [obs for obs, _ in amd.records])

    def test_intel_client_driver(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(gpu.client_command(GpuDouble(Path(tmp), "intel")), "vk-nonce-present --driver anv")
            self.assertEqual(gpu.client_command(GpuDouble(Path(tmp), "amd")), "vk-nonce-present")

    def test_i915_trace_instance_marks_clock_tgid_and_saved_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracefs, col = Path(tmp) / "tracing", GpuDouble(Path(tmp) / "case", "intel")
            inst = tracefs / "instances" / "lend-qa-i915"
            for d in (tracefs / "events/i915/i915_request_queue", inst / "options", inst / "events/i915/i915_request_queue",
                      inst / "per_cpu/cpu0"):
                d.mkdir(parents=True)
            (inst / "per_cpu/cpu0/stats").write_text("entries: 3\noverrun: 0\n")
            with mock.patch.object(gpu, "TRACEFS", tracefs), mock.patch.object(Path, "rmdir") as removed:
                with gpu.I915Trace(col, "native/"):
                    during = {name: (inst / name).read_text() for name in ("tracing_on", "trace_marker",
                                                                         "events/i915/i915_request_queue/enable")}
                    (inst / "trace").write_text(TRACE)
                after = {name: (inst / name).read_text() for name in ("trace_clock", "options/record-tgid", "tracing_on",
                                                                    "trace_marker", "events/i915/i915_request_queue/enable")}
            saved = {name: (col.private / "native" / name).read_text()
                     for name in ("i915-trace.txt", "i915-trace-clock.txt", "i915-trace-stats.txt")}
        self.assertEqual(during, {"tracing_on": "1\n", "trace_marker": f"{desktop.I915_MARK} begin\n",
                                  "events/i915/i915_request_queue/enable": "1\n"})
        self.assertEqual(after, {"trace_clock": f"{desktop.I915_CLOCK}\n", "options/record-tgid": "1\n", "tracing_on": "0\n",
                                 "trace_marker": f"{desktop.I915_MARK} end\n", "events/i915/i915_request_queue/enable": "0\n"})
        self.assertEqual(saved, {"i915-trace.txt": TRACE, "i915-trace-clock.txt": f"{desktop.I915_CLOCK}\n",
                                 "i915-trace-stats.txt": "cpu0\nentries: 3\noverrun: 0\n"})
        removed.assert_called_once_with()

    def test_i915_trace_needs_the_event(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(gpu, "TRACEFS", Path(tmp)), \
                self.assertRaises(SystemExit):
            with gpu.I915Trace(GpuDouble(Path(tmp) / "case", "intel"), "native/"):
                pass


class I915TraceReaderTests(unittest.TestCase):
    def test_i915_requests_reads_marks_and_processes(self):
        marks, requests = ftrace.i915_requests(TRACE)
        self.assertEqual(marks, [(2399_999_000_000, "lend-qa-i915 begin")])
        self.assertEqual(requests, [(2401_101_000_000, 5121, 0), (2403_000_000_000, None, 1)])

    def test_i915_request_without_its_fields_unparseable(self):
        with self.assertRaises(Unparseable):
            ftrace.i915_requests(TRACE.replace("ctx=13, seqno=2, flags=0x0", "ctx=13"))

    def test_i915_requests_counts_queue_events_only(self):
        # i915_request_add also traces requests no submitted batch made (CONTEXT_SETPARAM's SSEU change, i915 perf: Linux
        # v7.3.7 drivers/gpu/drm/i915/i915_request.c:1854) and those of an execbuffer2 that failed before eb_submit()
        # (gem/i915_gem_execbuffer.c:3468-3482); only i915_request_queue, traced in eb_submit(), counts
        add = (" qubes-virtgpu-h-5133    (   5121) [003] ..... 2401.200000: i915_request_add: dev=0, engine=0:0, ctx=13, "
               "seqno=3, tail=1152\n")
        self.assertEqual(ftrace.i915_requests(TRACE + add)[1], [(2401_101_000_000, 5121, 0), (2403_000_000_000, None, 1)])


class I915WindowTests(unittest.TestCase):
    """tracefs prints an event's CLOCK_MONOTONIC time rounded to the microsecond (Linux v7.3.7 ns2usecs(),
    kernel/trace/trace.c:370-375); the run's window is collect's own clock_gettime_ns() reads"""

    def test_i915_marks_bracket_the_window_as_tracefs_prints_it(self):
        # the begin mark at 2399.999999700 s prints as 2400.000000, after the window's start 2399.999999800 s; the end
        # mark at 2404.200000300 s prints as 2404.200000, before the window's end 2404.200000100 s
        trace = ("# tracer: nop\n#\n# entries-in-buffer/entries-written: 3/3   #P:4\n#\n"
                 "         python3-3301    (   3301) [000] ..... 2400.000000: tracing_mark_write: lend-qa-i915 begin\n"
                 " qubes-virtgpu-h-5133    (   5121) [002] ..... 2401.101000: i915_request_queue: dev=0, engine=0:0, "
                 "ctx=13, seqno=2, flags=0x0\n"
                 "         python3-3301    (   3301) [000] ..... 2404.200000: tracing_mark_write: lend-qa-i915 end\n")
        stats = ("cpu0\nentries: 2\noverrun: 0\noldest event ts: 2400.000000\nnow ts: 2404.201000\n"
                 "cpu2\nentries: 1\noverrun: 0\noldest event ts: 2401.101000\nnow ts: 2404.201000\n")
        with tempfile.TemporaryDirectory() as tmp:
            got = desktop.i915_requests(i915_case(Path(tmp), trace, stats), "native/", (2399_999_999_800, 2404_200_000_100))
        self.assertEqual(got, [(2401_101_000_000, 5121, 0)])

    def test_i915_requests_at_the_window_ends_as_tracefs_prints_them(self):
        # a request at 2400.000000450 s, inside the window from 2400.000000400 s, prints as 2400.000000; one at
        # 2404.199999550 s, inside the window to 2404.199999600 s, prints as 2404.200000
        trace = ("# tracer: nop\n#\n# entries-in-buffer/entries-written: 4/4   #P:4\n#\n"
                 "         python3-3301    (   3301) [000] ..... 2399.999000: tracing_mark_write: lend-qa-i915 begin\n"
                 " qubes-virtgpu-h-5133    (   5121) [002] ..... 2400.000000: i915_request_queue: dev=0, engine=0:0, "
                 "ctx=13, seqno=2, flags=0x0\n"
                 " qubes-virtgpu-h-5133    (   5121) [002] ..... 2404.200000: i915_request_queue: dev=0, engine=0:0, "
                 "ctx=13, seqno=3, flags=0x0\n"
                 "         python3-3301    (   3301) [000] ..... 2404.201000: tracing_mark_write: lend-qa-i915 end\n")
        stats = ("cpu0\nentries: 2\noverrun: 0\noldest event ts: 2399.999000\nnow ts: 2404.202000\n"
                 "cpu2\nentries: 2\noverrun: 0\noldest event ts: 2400.000000\nnow ts: 2404.202000\n")
        with tempfile.TemporaryDirectory() as tmp:
            got = desktop.i915_requests(i915_case(Path(tmp), trace, stats), "native/", (2400_000_000_400, 2404_199_999_600))
        self.assertEqual(got, [(2400_000_000_000, 5121, 0), (2404_200_000_000, 5121, 0)])


AMDGPU_TRACE = ("# tracer: nop\n#\n# entries-in-buffer/entries-written: 3/3   #P:4\n#\n"
                "         python3-3301    (   3301) [000] ..... 2399.999000: tracing_mark_write: lend-qa-amdgpu begin\n"
                " qubes-virtgpu-h-5133    (   5121) [002] ..... 2401.101000: amdgpu_cs_ioctl: timeline=gfx_0.0.0, fence=12:34, ring_name=gfx_0.0.0, num_ibs=1\n"
                " qubes-virtgpu-h-5140    (-------) [001] ..... 2403.000000: amdgpu_cs_ioctl: timeline=gfx_0.0.0, fence=12:35, ring_name=gfx_0.0.0, num_ibs=2\n")


class AmdgpuTraceTests(unittest.TestCase):
    def test_amdgpu_trace_instance_marks_clock_tgid_and_saved_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracefs, col = Path(tmp) / "tracing", GpuDouble(Path(tmp) / "case", "amd")
            col.case = "S11"
            inst = tracefs / "instances" / "lend-qa-amdgpu"
            for d in (tracefs / "events/amdgpu/amdgpu_cs_ioctl", inst / "options", inst / "events/amdgpu/amdgpu_cs_ioctl",
                      inst / "per_cpu/cpu0"):
                d.mkdir(parents=True)
            (inst / "per_cpu/cpu0/stats").write_text("entries: 3\noverrun: 0\n")
            with mock.patch.object(gpu, "TRACEFS", tracefs), mock.patch.object(Path, "rmdir") as removed:
                with gpu.AmdgpuTrace(col, "after-kill/"):
                    during = {name: (inst / name).read_text() for name in ("tracing_on", "trace_marker",
                                                                         "events/amdgpu/amdgpu_cs_ioctl/enable")}
                    (inst / "trace").write_text(AMDGPU_TRACE)
                after = {name: (inst / name).read_text() for name in ("trace_clock", "options/record-tgid", "tracing_on",
                                                                    "trace_marker", "events/amdgpu/amdgpu_cs_ioctl/enable")}
            saved = {name: (col.private / "after-kill" / name).read_text()
                     for name in ("amdgpu-trace.txt", "amdgpu-trace-clock.txt", "amdgpu-trace-stats.txt")}
        self.assertEqual(during, {"tracing_on": "1\n", "trace_marker": f"{desktop.AMDGPU_MARK} begin\n",
                                  "events/amdgpu/amdgpu_cs_ioctl/enable": "1\n"})
        self.assertEqual(after, {"trace_clock": f"{desktop.AMDGPU_CLOCK}\n", "options/record-tgid": "1\n", "tracing_on": "0\n",
                                 "trace_marker": f"{desktop.AMDGPU_MARK} end\n", "events/amdgpu/amdgpu_cs_ioctl/enable": "0\n"})
        self.assertEqual(saved, {"amdgpu-trace.txt": AMDGPU_TRACE, "amdgpu-trace-clock.txt": f"{desktop.AMDGPU_CLOCK}\n",
                                 "amdgpu-trace-stats.txt": "cpu0\nentries: 3\noverrun: 0\n"})
        removed.assert_called_once_with()

    def test_amdgpu_trace_needs_the_event(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(gpu, "TRACEFS", Path(tmp)), \
                self.assertRaises(SystemExit):
            with gpu.AmdgpuTrace(GpuDouble(Path(tmp) / "case", "amd"), "after-kill/"):
                pass

    def test_amdgpu_submissions_reads_marks_and_processes(self):
        marks, subs = ftrace.amdgpu_submissions(AMDGPU_TRACE)
        self.assertEqual(marks, [(2399_999_000_000, "lend-qa-amdgpu begin")])
        self.assertEqual(subs, [(2401_101_000_000, 5121, 1), (2403_000_000_000, None, 2)])

    def test_amdgpu_submission_without_fields_unparseable(self):
        with self.assertRaises(Unparseable):
            ftrace.amdgpu_submissions(AMDGPU_TRACE.replace("ring_name=gfx_0.0.0, num_ibs=1", "ring_name=gfx_0.0.0"))

    def test_amdgpu_marks_bracket_window_as_printed(self):
        trace = ("# tracer: nop\n#\n# entries-in-buffer/entries-written: 4/4   #P:4\n#\n"
                 "         python3-3301    (   3301) [000] ..... 2400.000000: tracing_mark_write: lend-qa-amdgpu begin\n"
                 " qubes-virtgpu-h-5133    (   5121) [002] ..... 2401.101000: amdgpu_cs_ioctl: timeline=gfx_0.0.0, fence=12:34, ring_name=gfx_0.0.0, num_ibs=1\n"
                 " qubes-virtgpu-h-5133    (   5121) [002] ..... 2404.200500: amdgpu_cs_ioctl: timeline=gfx_0.0.0, fence=12:35, ring_name=gfx_0.0.0, num_ibs=1\n"
                 "         python3-3301    (   3301) [000] ..... 2404.201000: tracing_mark_write: lend-qa-amdgpu end\n")
        stats = ("cpu0\nentries: 2\noverrun: 0\noldest event ts: 2400.000000\nnow ts: 2404.202000\n"
                 "cpu2\nentries: 2\noverrun: 0\noldest event ts: 2401.101000\nnow ts: 2404.202000\n")
        with tempfile.TemporaryDirectory() as tmp:
            ak = Path(tmp) / "private" / "after-kill"
            ak.mkdir(parents=True)
            (ak / "amdgpu-trace.txt").write_text(trace)
            (ak / "amdgpu-trace-clock.txt").write_text(CLOCK)
            (ak / "amdgpu-trace-stats.txt").write_text(stats)
            got = desktop.amdgpu_submissions(CaseData(Path(tmp)), "after-kill/", (2399_999_999_800, 2404_200_000_100))
        self.assertEqual(got, [(2401_101_000_000, 5121, 1)])


class NvidiaVendorTests(unittest.TestCase):
    def test_nouveau_submit_and_video_violations(self):
        ok_line = "[ 2000.300000] dom0 qubes-virtgpu-host[4711]: drm: nouveau_ccmd_exec:518: chan=0 pushes=1 -> r=0"
        bad_prefix = "[ 2000.300000] dom0 qubes-virtgpu-host[4711]: drm: nouveau_ccmd_exec:518: extra=1 chan=0 pushes=1 -> r=0"
        zero_push = "[ 2000.300000] dom0 qubes-virtgpu-host[4711]: drm: nouveau_ccmd_exec:518: chan=0 pushes=0 -> r=0"
        self.assertEqual(len(desktop.accepted_submissions(ok_line, "nvidia")), 1)
        self.assertEqual(desktop.accepted_submissions(bad_prefix, "nvidia"), [])
        self.assertEqual(desktop.accepted_submissions(zero_push, "nvidia"), [])
        self.assertTrue(desktop.nouveau_video_violations("selector=0x300 NOUVEAU_FIFO_ENGINE_NVDEC"))
        self.assertTrue(desktop.nouveau_video_violations("oclass=0xc4b0 NVC4B0_VIDEO_DECODER"))
        self.assertTrue(desktop.nouveau_video_violations("VK_QUEUE_VIDEO_DECODE_BIT_KHR"))
        self.assertEqual(desktop.nouveau_video_violations(ok_line), [])

    def test_client_nonces_requires_driver_nvk(self):
        from lendqa.raw import Cmd
        good = Cmd("client", ["qvm-run", "-p", "gpu-a", "MESA_VK_WSI_DEBUG=sw vk-nonce-present --driver nvk 11 22"],
                   "vm:gpu-a", 0, b"", b"", 1, 2, 1, 2)
        self.assertEqual(desktop.client_nonces(good, desktop.NOUVEAU_DRIVER), [11, 22])
        missing = Cmd("client", ["qvm-run", "-p", "gpu-a", "MESA_VK_WSI_DEBUG=sw vk-nonce-present 11 22"],
                      "vm:gpu-a", 0, b"", b"", 1, 2, 1, 2)
        with self.assertRaises(Unparseable):
            desktop.client_nonces(missing, desktop.NOUVEAU_DRIVER)



def mono(ns: int) -> str:
    """A CLOCK_MONOTONIC time as tracefs prints it"""
    return f"{ns // 1_000_000_000}.{ns // 1000 % 1_000_000:06d}"


def intel_s03(root: Path) -> CaseData:
    """S03's generated basic positive as an Intel host records its software session: invocation.json's vendor intel, the
    context's and the consoles' Intel commands, the server's main process (software/server-pid, read between the
    session's start and its console) and the console's i915 trace on mono, its marks around the console and no request
    in it; and no software server log, which no Intel verdict reads (the fixture generator of the Round 6 synthetic
    Intel case was lost, README.md)"""
    shutil.copytree(ROOT / "fixtures/positive/S03/basic", root)
    invocation = root / "invocation.json"
    invocation.write_text(json.dumps(dict(json.loads(invocation.read_text()), vendor="intel")))
    private = root / "private"
    context = json.loads((private / "context.json").read_text())
    context.update({key: s03.INTEL_CONTEXT[key] for key in ("native_console_cmd", "software_console_cmd")})
    (private / "context.json").write_text(json.dumps(context))
    for session in s03.SESSIONS:
        record = private / session / "console.cmd.json"
        cmd = json.loads(record.read_text())
        cmd["argv"][-1] = cmd["argv"][-1].replace(" AMD", " Intel")
        record.write_text(json.dumps(cmd))
    software = private / "software"
    console = json.loads((software / "console.cmd.json").read_text())
    start = json.loads((software / "start.cmd.json").read_text())
    unit = json.loads((software / "server-unit.cmd.json").read_text())["argv"][-1]
    t0 = (start["t1_mono_ns"] + console["t0_mono_ns"]) // 2
    (software / "server-pid.cmd.json").write_text(json.dumps({
        "argv": ["systemctl", "show", "-p", "MainPID", unit], "where": "dom0", "rc": 0, "t0_mono_ns": t0, "t1_mono_ns": t0 + 1}))
    (software / "server-pid.stdout").write_text("MainPID=5121\n")
    (software / "server-pid.stderr").write_text("")
    begin, end = console["t0_mono_ns"] - 1_000_000, console["t1_mono_ns"] + 1_000_000
    (software / "i915-trace.txt").write_text(
        "# tracer: nop\n#\n# entries-in-buffer/entries-written: 2/2   #P:4\n#\n"
        f"         python3-3301    (   3301) [000] ..... {mono(begin)}: tracing_mark_write: lend-qa-i915 begin\n"
        f"         python3-3301    (   3301) [000] ..... {mono(end)}: tracing_mark_write: lend-qa-i915 end\n")
    (software / "i915-trace-clock.txt").write_text(CLOCK)
    (software / "i915-trace-stats.txt").write_text(
        f"cpu0\nentries: 2\noverrun: 0\noldest event ts: {mono(begin)}\nnow ts: {mono(end + 1_000_000)}\n")
    for path in software.glob("server-log.*"):
        path.unlink()
    return CaseData(root)


class IntelVerdictTests(unittest.TestCase):
    def test_intel_software_control_reads_no_server_log(self):
        # the Intel software control counts its i915 trace's requests; its server log is no observation of it
        with tempfile.TemporaryDirectory() as tmp:
            rep = cli.judge(Report("S03", intel_s03(Path(tmp) / "intel")))
        check = next(c for c in rep.checks if c["id"] == "software-control-rejected")
        self.assertTrue(check["ok"], check["detail"])
        self.assertIn("software/i915-trace.txt", check["reads"])
        self.assertNotIn("software/server-log", check["reads"])


if __name__ == "__main__":
    unittest.main()
