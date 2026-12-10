"""Conformance with real tools and between lend-qa's own writer and reader. Not fixtures, not hardware."""
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lendqa import probelines, xentrace, xwd  # noqa: E402
from lendqa.raw import CaseData  # noqa: E402

FIXTURE_TRACE = ROOT / "fixtures/positive/S07/basic/private/refault/xen-trace.bin.gz"
FIXTURE_CAPTURE = ROOT / "fixtures/positive/S04/basic/private/capture-1.stdout.gz"
XENTRACE_FORMAT = ROOT / "tests/third_party/xentrace_format"


class RealXwdDump(unittest.TestCase):
    """An independent fixture image, drawn by a real X server (xwud) and dumped by the real xwd, reads back the same."""

    def test_xwd_of_an_xwud_window_equals_the_source(self):
        for p in ("Xvfb", "xwud", "xwd"):
            self.assertIsNotNone(shutil.which(p), f"{p} is required for this conformance test")
        source_bytes = gzip.decompress(FIXTURE_CAPTURE.read_bytes())
        source = xwd.parse(source_bytes)
        env = {**os.environ, "DISPLAY": ":93"}
        with tempfile.TemporaryDirectory() as tmp:
            image_file = Path(tmp) / "source.xwd"
            image_file.write_bytes(source_bytes)
            xvfb = subprocess.Popen(["Xvfb", ":93", "-screen", "0", f"{source.width}x{source.height}x24", "-nolisten", "tcp"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            viewer = None
            try:
                deadline, captured = time.monotonic() + 20, None
                while time.monotonic() < deadline:
                    dump = subprocess.run(["xwd", "-root", "-silent"], env=env, capture_output=True)
                    if dump.returncode == 0:
                        viewer = viewer or subprocess.Popen(["xwud", "-in", str(image_file)], env=env)
                        captured = xwd.parse(dump.stdout)
                        if captured.rgb == source.rgb:
                            break
            finally:
                if viewer:
                    viewer.terminate()
                    viewer.wait()
                xvfb.terminate()
                xvfb.wait()
        self.assertIsNotNone(captured, "Xvfb never accepted xwd")
        wrong = sum(captured.rgb[i:i + 3] != source.rgb[i:i + 3] for i in range(0, len(source.rgb), 3))
        self.assertEqual(wrong, 0, f"{wrong} of {source.width * source.height} pixels differ after the X round trip")


class HistoricalXentraceFormat(unittest.TestCase):
    """Xen's own pre-4.19 decoder and lend-qa's decoder see the same records in a fixture trace."""

    def test_same_records(self):
        self.assertTrue(FIXTURE_TRACE.is_file(), "the S07 fixture trace is missing")
        trace = gzip.decompress(FIXTURE_TRACE.read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            formats = Path(tmp) / "formats"
            formats.write_text("".join(f"{event_id:#010x}  CPU%(cpu)d %(tsc)d LEND_{name} [ %(1)x %(2)x %(3)x %(4)x %(5)x %(6)x %(7)x ]\n"
                                       for name, (event_id, _) in xentrace.LEND_EVENTS.items()))
            run = subprocess.run([sys.executable, str(XENTRACE_FORMAT), str(formats)], input=trace,
                                 capture_output=True, check=True)
        theirs = [(int(m.group(1)), int(m.group(2)), m.group(3), tuple(int(w, 16) for w in m.group(4).split()))
                  for m in re.finditer(r"^CPU(\d+) (\d+) LEND_(\w+) \[ ([0-9a-f ]*?) ?\]$", run.stdout.decode(), re.M)]
        ours = [(r.cpu, r.tsc, r.name, r.words) for r in xentrace.decode(trace).records]
        self.assertGreater(len(ours), 1000)
        self.assertEqual(len(theirs), len(ours))
        for mine, xens in zip(ours, theirs):
            self.assertEqual(mine, xens[:3] + (xens[3][:len(mine[3])],))


class CollectReadBack(unittest.TestCase):
    """collect's command and session records are read back unchanged by verify's reader."""

    def test_command_and_session_round_trip(self):
        from lendqa.collect import Collector
        with tempfile.TemporaryDirectory() as tmp:
            context = Path(tmp) / "context.json"
            context.write_text(json.dumps({"S07": {"expect": {"slot": 1}}}))
            os.environ.update(LEND_QA_CONTEXT=str(context), LEND_QA_EVIDENCE=f"{tmp}/evidence", LEND_QA_RUN_ID="r1")
            col = Collector("S07", {"vcpus": 4})
            col.run("a/cmd", ["sh", "-c", "printf 'out\\n'; printf err >&2; exit 3"])
            s = col.session("a/sess", ["sh", "-c", "read x; echo got $x; echo warn >&2"])
            s.send("hi")
            self.assertEqual(s.expect(r"^got hi$", timeout=10), "got hi")
            self.assertEqual(s.close(), 0)
            data = CaseData(Path(tmp) / "evidence/r1/S07")
            cmd = data.cmd("a/cmd")
            self.assertEqual((cmd.rc, cmd.stdout, cmd.stderr), (3, b"out\n", b"err"))
            self.assertLessEqual(cmd.t0, cmd.t1)
            scmd, events = data.session("a/sess")
            self.assertEqual(scmd.rc, 0)
            self.assertEqual([(e.stream, e.text) for e in events if e.stream != "err"], [("in", "hi"), ("out", "got hi")])
            self.assertEqual(json.loads((data.root / "expect.json").read_text()), {"slot": 1})
            self.assertEqual(oct((data.root / "private").stat().st_mode & 0o777), "0o700")


class ProbeLineGrammar(unittest.TestCase):
    def test_values(self):
        rec = probelines.parse('DEVICE name="AMD \\"X\\" GPU" vendorID=0x1002 id=-3 kind=ram path=/dev/dri/renderD128')[0]
        self.assertEqual(rec, {"_key": "DEVICE", "name": 'AMD "X" GPU', "vendorID": 0x1002, "id": -3, "kind": "ram",
                               "path": "/dev/dri/renderD128"})

    def test_malformed_or_truncated_records_raise(self):
        for line in ('READBACK name=m gen=2 pages=', 'WINDOW result=error reason="no window', 'CHECK page=3 gen=2 ok',
                     'CHECK page=3 gen=2 bad=0 "stray"', 'lend-guest: killed', 'READBACK name=m gen=2 pages=16 bad=0 first_bad=-1\nCHE'):
            with self.subTest(line=line), self.assertRaises(probelines.Unparseable):
                probelines.parse(line)


if __name__ == "__main__":
    unittest.main()
