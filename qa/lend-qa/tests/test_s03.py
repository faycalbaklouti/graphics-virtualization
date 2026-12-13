"""S03's verifier on a copy of its positive: the context's software_console_cmd that S03 accepts (R6-A5, R6-R6,
R6-R34, R6-R46)"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lendqa.cli import verify  # noqa: E402

POSITIVE = ROOT / "fixtures/positive/S03/basic"
NATIVE = "sh /usr/local/lib/lend-qa/native-console.sh AMD"
PINNED = f"LIBGL_ALWAYS_SOFTWARE=1 GBM_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe {NATIVE}"


def judged(software: str) -> tuple[int, dict]:
    """verify's exit status and S03.json on a copy of the positive whose context.json names `software` as its
    software_console_cmd"""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "S03"
        shutil.copytree(POSITIVE, work)
        path = work / "private/context.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "software_console_cmd": software}))
        with contextlib.redirect_stdout(io.StringIO()):
            rc = verify("S03", work)
        return rc, json.loads((work / "S03.json").read_text())


class SoftwareControlCommand(unittest.TestCase):
    def test_s03_context_pins_the_software_control_to_mesa_software_paths(self):
        # R6-R34: with LIBGL_ALWAYS_SOFTWARE alone the live S03 run's control still rendered on radeonsi through GBM.
        # R6-R46: verify's own exit status and verdict, with verify_native.py run from LEND_QA_PROJECT as `check unit` sets it
        self.assertTrue(os.environ.get("LEND_QA_PROJECT"), "LEND_QA_PROJECT names no project checkout for verify_native.py")
        rc, report = judged(PINNED)
        self.assertEqual((rc, report["verdict"], report["failed"]), (0, "PASS", []))
        for partial in (f"LIBGL_ALWAYS_SOFTWARE=1 {NATIVE}", f"LIBGL_ALWAYS_SOFTWARE=1 GBM_ALWAYS_SOFTWARE=1 {NATIVE}"):
            rc, report = judged(partial)
            refused = [c["id"] for c in report["checks"] if "software_console_cmd is" in c.get("detail", "")]
            self.assertEqual((rc, report["verdict"], bool(refused)), (1, "FAIL", True), partial)


if __name__ == "__main__":
    unittest.main()
