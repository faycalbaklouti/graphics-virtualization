"""lendqa/ablate.py (D3) on S01's positive fixture: what each check read, the four variants, a careless check reported,
and exemptions that give a reason and must be used."""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lendqa import ablate  # noqa: E402
from lendqa.cases import VERIFIERS  # noqa: E402
from lendqa.raw import CaseData  # noqa: E402
from lendqa.verdict import Report  # noqa: E402

POSITIVE = ROOT / "fixtures/positive/S01/basic"


def careless(data, rep, flags, expect):
    """TEST DOUBLE of a verifier with one check that reads the candidate's uname but not its exit status or boot"""
    rep.check("careless", lambda: ("lend1" in data.cmd("candidate/uname").out, "uname names the candidate kernel"))


def clock_only(data, rep, flags, expect):
    """TEST DOUBLE of a verifier whose one check reads stock's xl info for its clock alone"""
    rep.check("clocked", lambda: (data.clock("stock/xl-info")[2] > 0, "stock's xl info has a realtime start"))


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


if __name__ == "__main__":
    unittest.main()
