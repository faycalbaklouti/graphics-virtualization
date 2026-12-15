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


class RefusedQueries(unittest.TestCase):
    """r10 (COMPAT H6): S03 notes the queries that the native session's server answered EINVAL"""

    def notes(self, line: str | None, stamp: str | None = None, unread: bool = False,
              change=None) -> tuple[int, list, str]:
        """verify's exit status, S03.json's notes and its output on a copy of the positive whose native server log ends
        with a line `line` stamped as its last line is, or begins with it stamped `stamp` (none: the positive as it
        is); unread: without the native server log's record; change: a function that edits the copy's private/native"""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "S03"
            shutil.copytree(POSITIVE, work)
            log = work / "private/native/server-log.stdout"
            if line is not None:
                last, host, unit, _ = log.read_text().splitlines()[-1].split(" ", 3)
                added = f"{stamp or last} {host} {unit} {line}\n"
                log.write_text(added + log.read_text() if stamp else log.read_text() + added)
            if unread:
                for part in ("cmd.json", "stdout", "stderr"):
                    (work / f"private/native/server-log.{part}").unlink()
            if change:
                change(work / "private/native")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = verify("S03", work)
            return rc, json.loads((work / "S03.json").read_text()).get("notes", []), out.getvalue()

    def test_s03_notes_a_refused_query(self):
        rc, notes, out = self.notes("[2025-12-09T06:40:03Z DEBUG rutabaga_gfx::virgl_renderer] drm: "
                                    "amdgpu_ccmd_query_info:642: ioctl error: fd: 12 request.query: 0x1f r: -22|-22 Success")
        self.assertEqual(rc, 0)
        self.assertEqual([kind for kind, _ in notes], ["INFO"])
        self.assertIn("native/server-log: 1 queries answered EINVAL", notes[0][1])
        self.assertIn("INFO S03 native/server-log: 1 queries", out)

    def test_s03_notes_nothing_without_one(self):
        rc, notes, out = self.notes(None)
        self.assertEqual((rc, notes), (0, []))
        self.assertNotIn("INFO", out)

    def test_s03_notes_no_query_from_before_the_console(self):
        # review 3 F4: a refused query that the server log has from before the native console began (after the log's
        # --since, 1 ms before the console) is of an earlier run of the instance and is not counted
        rc, notes, out = self.notes("[2025-12-09T06:39:59Z DEBUG rutabaga_gfx::virgl_renderer] drm: amdgpu_ccmd_query_info:642: "
                                    "ioctl error: fd: 12 request.query: 0x1f r: -22|-22 Success",
                                    stamp="2025-12-09T06:39:59.999500+00:00")
        self.assertEqual((rc, notes), (0, []))
        self.assertNotIn("INFO", out)

    def test_s03_says_when_it_could_not_count(self):
        # review 3: a server log that cannot be read is said so in the note, never counted as no refused query
        _, notes, out = self.notes(None, unread=True)
        self.assertEqual([kind for kind, _ in notes], ["INFO"])
        self.assertTrue(notes[0][1].startswith("native/server-log: the queries answered EINVAL were not counted (no "),
                        notes[0][1])
        self.assertIn("INFO S03 native/server-log: the queries answered EINVAL were not counted", out)

    def test_s03_says_when_the_log_is_not_bound(self):
        # review 4 F2: so is a server log record that is not S03's read of the log, here one taken in the qube
        def in_qube(native: Path) -> None:
            path = native / "server-log.cmd.json"
            path.write_text(json.dumps({**json.loads(path.read_text()), "where": "vm:gpu-a"}))
        _, notes, _ = self.notes(None, change=in_qube)
        self.assertEqual([kind for kind, _ in notes], ["INFO"])
        self.assertIn("were not counted (native/server-log: ", notes[0][1])
        self.assertIn(" on vm:gpu-a, not ", notes[0][1])

    def test_s03_says_when_the_log_record_is_unparseable(self):
        # review 4 F2: and one whose record cannot be parsed
        _, notes, _ = self.notes(None, change=lambda native: (native / "server-log.cmd.json").write_text("{"))
        self.assertEqual([kind for kind, _ in notes], ["INFO"])
        self.assertIn("were not counted (", notes[0][1])
        self.assertIn("server-log.cmd.json", notes[0][1])


class ConsoleNonce(unittest.TestCase):
    def test_s03_refuses_a_console_that_echoes_no_nonce(self):
        # review 4 F4: a native console command that echoes LEND_QA_RUN=(no nonce), as S03 builds the command it expects
        # when the argv names no nonce, fails the checks that read the console with that reason, and verify still ends
        # with its verdict
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "S03"
            shutil.copytree(POSITIVE, work)
            path = work / "private/native/console.cmd.json"
            record = json.loads(path.read_text())
            record["argv"][-1] = "echo LEND_QA_RUN=(no nonce); " + record["argv"][-1].split("; ", 1)[1]
            path.write_text(json.dumps(record))
            with contextlib.redirect_stdout(io.StringIO()):
                rc = verify("S03", work)
            report = json.loads((work / "S03.json").read_text())
        refused = [c["id"] for c in report["checks"] if "echoes no LEND_QA_RUN nonce" in c.get("detail", "")]
        self.assertEqual((rc, report["verdict"]), (1, "FAIL"))
        self.assertIn("shader-rgba", refused)


if __name__ == "__main__":
    unittest.main()
