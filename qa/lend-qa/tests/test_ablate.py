"""lendqa/ablate.py (D3) on S01's positive fixture: what each check read, the four variants, a careless check reported,
and exemptions that give a reason and must be used."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lendqa import ablate  # noqa: E402
from lendqa.cases import VERIFIERS  # noqa: E402
from lendqa.raw import CaseData  # noqa: E402
from lendqa.verdict import TRACE_GAP_NA, NotApplicable, Report  # noqa: E402

POSITIVE = ROOT / "fixtures/positive/S01/basic"
S05_POSITIVE = ROOT / "fixtures/positive/S05/basic"


def careless(data, rep, flags, expect):
    """TEST DOUBLE of a verifier with one check that reads the candidate's uname but not its exit status or boot"""
    rep.check("careless", lambda: ("lend1" in data.cmd("candidate/uname").out, "uname names the candidate kernel"))


def clock_only(data, rep, flags, expect):
    """TEST DOUBLE of a verifier whose one check reads stock's xl info for its clock alone"""
    rep.check("clocked", lambda: (data.clock("stock/xl-info")[2] > 0, "stock's xl info has a realtime start"))


def gap_double(data, rep, flags, expect):
    """TEST DOUBLE of S05's verifier: its trace-covers-operation and a product check read truncate's xl dmesg, and the
    product check ends not applicable for a capture gap where that record printed nothing"""
    def crashed() -> tuple[bool, str]:
        c = data.cmd("truncate/xl-dmesg")
        return c.rc == 0 and "crashing domain" in c.out, "xl dmesg logs the borrower's crash"

    def product() -> tuple[bool, str]:
        if not data.cmd("truncate/xl-dmesg").out.strip():
            raise NotApplicable(TRACE_GAP_NA)
        return crashed()
    rep.check("trace-covers-operation", crashed)
    rep.check("refault", product)


def cell(check: str, verdict: str, detail: str = "", variant: str = "empty", positive: str = "basic",
         obs: str = "pageout/operation/linux-trace.txt", sibling: str = "", case: str = "S05") -> tuple:
    """One matrix row of a case's positive's observation ablated with `variant` (and `sibling`)"""
    return (case, positive, check, obs, variant, sibling, verdict, detail)


GAP = " ".join(TRACE_GAP_NA.split())


class CaptureGapCells(unittest.TestCase):
    """R6-R93 (qa round 6): a TRACE_GAP_NA cell is no violation only where trace-covers-operation fails on the same
    positive, observation, variant and sibling"""

    @staticmethod
    def verdicts(*rows: tuple) -> list[str]:
        return [row[6] for row in ablate.gap_cells(list(rows))]

    def test_ablation_lists_a_gap_cell_beside_failing_coverage_as_no_violation(self):
        with mock.patch.dict(VERIFIERS, {"S05": gap_double}), mock.patch.object(ablate, "exemptions", lambda case: {}):
            rows, problems = ablate.ablate([("S05", S05_POSITIVE)], 1)
        cells = {(row[2], row[4]): row[6] for row in rows if row[3] == "truncate/xl-dmesg" and not row[5]}
        self.assertEqual((cells[("refault", "empty")], cells[("trace-covers-operation", "empty")]), (ablate.GAP_NA, "fail"))
        self.assertEqual(problems, [])

    def test_gap_cell_beside_failing_coverage_is_no_violation(self):
        self.assertEqual(self.verdicts(cell("trace-covers-operation", "fail"), cell("refault", "n/a", GAP)),
                         ["fail", ablate.GAP_NA])
        self.assertNotIn(ablate.GAP_NA, ablate.VIOLATIONS)

    def test_gap_cell_beside_passing_coverage_stays_a_violation(self):
        self.assertEqual(self.verdicts(cell("trace-covers-operation", "pass"), cell("refault", "n/a", GAP)),
                         ["pass", "n/a"])

    def test_another_failing_check_excuses_no_gap_cell(self):
        self.assertEqual(self.verdicts(cell("trace-covers-operation", "pass"), cell("same-slot-generation", "fail"),
                                       cell("refault", "n/a", GAP)), ["pass", "fail", "n/a"])

    def test_gap_cell_without_a_coverage_cell_stays_a_violation(self):
        self.assertEqual(self.verdicts(cell("refault", "n/a", GAP)), ["n/a"])

    def test_other_not_applicable_beside_failing_coverage_stays_a_violation(self):
        self.assertEqual(self.verdicts(cell("trace-covers-operation", "fail"),
                                       cell("move-distinct-nodes", "n/a", "not applicable on a one-node host")),
                         ["fail", "n/a"])

    def test_coverage_failing_on_another_variant_excuses_no_gap_cell(self):
        self.assertEqual(self.verdicts(cell("trace-covers-operation", "fail", variant="missing"),
                                       cell("refault", "n/a", GAP)), ["fail", "n/a"])

    def test_gap_cell_of_a_swapped_file_stays_a_violation(self):
        # R6-R96c (qa round 6): a swapped file is no capture gap: the binding checks judge it
        self.assertEqual(self.verdicts(cell("trace-covers-operation", "fail", variant="other"),
                                       cell("refault", "n/a", GAP, variant="other")), ["fail", "n/a"])

    def test_coverage_failing_in_another_case_excuses_no_gap_cell(self):
        # R6-R99 (qa round 6): one `check ablate` judges every case's positives
        self.assertEqual(self.verdicts(cell("trace-covers-operation", "fail", case="S06"),
                                       cell("refault", "n/a", GAP)), ["fail", "n/a"])

    def test_coverage_failing_on_another_positive_excuses_no_gap_cell(self):
        self.assertEqual(self.verdicts(cell("trace-covers-operation", "fail", positive="one-node"),
                                       cell("refault", "n/a", GAP)), ["fail", "n/a"])

    def test_coverage_failing_on_another_observation_excuses_no_gap_cell(self):
        self.assertEqual(self.verdicts(cell("trace-covers-operation", "fail", obs="move-pages/operation/linux-trace.txt"),
                                       cell("refault", "n/a", GAP)), ["fail", "n/a"])

    def test_coverage_failing_on_another_sibling_excuses_no_gap_cell(self):
        self.assertEqual(self.verdicts(cell("trace-covers-operation", "fail", sibling="pageout/setup/linux-trace.txt"),
                                       cell("refault", "n/a", GAP)), ["fail", "n/a"])


class AblateTests(unittest.TestCase):
    def test_reads_are_recorded_per_check(self):
        results, outside, crashed = ablate.judge_in_place("S01", POSITIVE, {})
        self.assertFalse(crashed)
        self.assertEqual(results["xen-candidate"][2]["candidate/xl-info"], ["cmd", "stderr", "stdout"])
        self.assertEqual(results["xen-candidate"][2]["../expect.json#xen_build_id"], ["key"])
        self.assertEqual(results["stage-chain"][2]["stock/rpm"], ["cmd", "stderr", "stdout"])
        self.assertEqual(set(outside), ablate.JUDGE_READS)

    def test_cached_value_charges_every_check_with_its_reads(self):
        data = CaseData(POSITIVE)
        uname = data.memo(lambda: data.cmd("candidate/uname").out)
        rep = Report("S01", data)
        rep.check("first", lambda: (bool(uname()), ""))
        rep.check("second", lambda: (bool(uname()), ""))
        self.assertEqual([c["reads"] for c in rep.checks], [{"candidate/uname": ["cmd", "stderr", "stdout"]}] * 2)

    def test_every_variant_of_a_bound_record_fails(self):
        rows = ablate.ablate_observation(("S01", str(POSITIVE), "candidate/xl-info"))
        self.assertEqual({r[4] for r in rows}, {"missing", "empty", "error", "other"})
        self.assertEqual({r[6] for r in rows}, {"fail"})
        self.assertIn("stock/xl-info", {r[5] for r in rows})

    def test_check_ignoring_exit_status_and_object_is_reported(self):
        with mock.patch.dict(VERIFIERS, {"S01": careless}), mock.patch.object(ablate, "exemptions", lambda case: {}):
            rows, problems = ablate.ablate([("S01", POSITIVE)], 1)
        self.assertIn("S01/basic careless passes candidate/uname error (pass)", problems)
        self.assertIn("S01/basic careless passes candidate/uname other <- return/uname (pass)", problems)
        self.assertNotIn("S01/basic careless passes candidate/uname missing (pass)", problems)

    def test_record_read_only_for_its_clock_is_reported(self):
        with mock.patch.dict(VERIFIERS, {"S01": clock_only}), mock.patch.object(ablate, "exemptions", lambda case: {}):
            rows, problems = ablate.ablate([("S01", POSITIVE)], 1)
        self.assertIn("S01/basic: stock/xl-info is read only for its clock or presence, by ['clocked']", problems)

    def test_exemption_gives_its_reason_and_must_be_used(self):
        rules = {("careless", "candidate/*", "error"): "TEST: the reason", ("careless", "nothing/*", "missing"): "unused"}
        with mock.patch.dict(VERIFIERS, {"S01": careless}), mock.patch.object(ablate, "exemptions", lambda case: rules):
            rows, problems = ablate.ablate([("S01", POSITIVE)], 1)
        exempted = [r for r in rows if r[3] == "candidate/uname" and r[4] == "error"]
        self.assertEqual([(r[6], r[7]) for r in exempted], [("exempt-pass", "TEST: the reason")])
        self.assertIn("S01: stale exemption careless nothing/* missing", problems)
        self.assertNotIn("S01/basic careless passes candidate/uname error (pass)", problems)


class OverlayGlob(unittest.TestCase):
    """round 10c (review F4): Ablated.glob() lists a case's files as the overlay leaves them, so a check that finds its
    records by a pattern (S06's NVIDIA tt-shrink reads) sees an ablated record gone and a swapped-in one there"""

    def glob(self, overlay: dict) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "private").mkdir()
            for n in (1, 2):
                (root / "private" / f"tt-shrink-swapout-1-{n}.cmd.json").write_text("{}\n")
            return ablate.Ablated(root, overlay).glob("tt-shrink-swapout-1-*.cmd.json")

    def test_ablated_glob_drops_a_file_the_overlay_removes(self):
        self.assertEqual(self.glob({"tt-shrink-swapout-1-1.cmd.json": None}), ["tt-shrink-swapout-1-2.cmd.json"])

    def test_ablated_glob_lists_a_file_the_overlay_adds(self):
        self.assertEqual(self.glob({"tt-shrink-swapout-1-99.cmd.json": b"{}\n", "../expect.json": b"{}\n"}),
                         ["tt-shrink-swapout-1-1.cmd.json", "tt-shrink-swapout-1-2.cmd.json",
                          "tt-shrink-swapout-1-99.cmd.json"])


if __name__ == "__main__":
    unittest.main()
