"""A34, A35 (S10 lender death): what a judged fixture shows beyond the checks its NEGATIVE.json names, which a negative
cannot show. The lender of S10-lender-death-idle-ones died with no fault in flight, so its borrower lived on: the read
on the vCPU that never faulted got all ones, and the one on the run's vCPU met Xen's retried-fault crash. A35 F4
accepts both, so only decision 7's under-load fails there."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class LenderDeathTests(unittest.TestCase):
    def test_s10_lender_death_accepts_all_ones_and_the_retried_crash(self):
        from lendqa import ablate
        results = ablate.judge_in_place("S10", ROOT / "fixtures/negative/S10-lender-death-idle-ones", {})[0]
        self.assertEqual(sorted(check for check, (state, *_) in results.items() if state != "pass"),
                         ["lender-death-under-load"])
