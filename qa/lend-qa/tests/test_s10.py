"""S10's XID reuse part on copies of its positives: on the R4.3 target, whose context declares the part not applicable
(PLAN.md A33), the part's checks give the declaration's text; judged on the imported record r19-staging (A34), the
verdict line names the record and says it was collected outside lend-qa."""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lendqa.cli import verify  # noqa: E402

FIXTURES = ROOT / "fixtures/positive/S10"
PART = ("stale-handle-rejected", "reuse-domid-held", "reuse-same-xid", "new-incarnation-intact")
NA_REASON = "not applicable on R4.3 (Qubes patch 1011 never reuses domids)"


def judged(positive: str) -> tuple[dict, str]:
    """verify's S10.json and printed lines on a copy of a positive"""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "S10"
        shutil.copytree(FIXTURES / positive, work)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            verify("S10", work)
        return json.loads((work / "S10.json").read_text()), out.getvalue()


class ReuseOnTarget(unittest.TestCase):
    def test_reuse_part_reads_not_applicable(self):
        report, printed = judged("reuse-not-applicable")
        part = {c["id"]: (c.get("state"), c["detail"]) for c in report["checks"] if c["id"] in PART}
        self.assertEqual((part, report["verdict"], sorted(report["not_applicable"])),
                         ({check: ("n/a", NA_REASON) for check in PART}, "PASS", sorted(PART)))
        self.assertIn(f"N/A S10 xid-reuse: {NA_REASON}", printed.splitlines())


class ImportedReuseRecord(unittest.TestCase):
    def test_imported_record_is_named_on_the_verdict_line(self):
        _, printed = judged("import-r19-staging")
        self.assertIn("VERDICT S10 PASS failed=- imported record r19-staging (out/SHA256SUMS sha256 "
                      "5ef781e4ed43556f45110f3e2ec7f08a55312b401bc35de32061864ff5b88ea8): lending handles (lend file "
                      "descriptors, windows and slots), collected outside lend-qa", printed.splitlines())
        self.assertIn("INFO S10 restricted privcmd descriptor, information only: steps.jsonl line 66: rc=0 frame_err=-22; "
                      "steps.jsonl line 86: rc=0 frame_err=-22", printed.splitlines())


if __name__ == "__main__":
    unittest.main()
