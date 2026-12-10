"""S07 rule 3 against privcmd's install-path revoke (lend_install), on hand-written traces."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lendqa import ftrace, order  # noqa: E402
from lendqa.xentrace import Record  # noqa: E402

WINDOW = " lend-probe-900 [002] ..... 100.000001: privcmd_lend_window: window=3 dom=7 server=1 first_gfn=0x140000 nr=262144 open\n"
UPGRADE = ["privcmd_lend_fault: window=3 dom=7 gfn=0x140005 access=read vcpu=1 request=87",
           "privcmd_lend_resolve: window=3 gen=1 gfn=0x140005 access=read kind=ram frame=0x2a000 rc=0 reason=none",
           "privcmd_lend_fault: window=3 dom=7 gfn=0x140005 access=write vcpu=1 request=88",
           "privcmd_lend_revoke: window=3 first_gfn=0x140005 nr=1 epoch=9 rc=0",
           "privcmd_lend_resolve: window=3 gen=1 gfn=0x140005 access=write kind=ram frame=0x2a000 rc=0 reason=none"]
CALLBACK = ["privcmd_lend_invalidate_start: window=3 gen=1 first_gfn=0x140000 nr=256 blockable=1 seq=4 event=1",
            "privcmd_lend_revoke: window=3 first_gfn=0x140000 nr=256 epoch=9 rc=0",
            "privcmd_lend_invalidate_end: window=3 gen=1 ret=true"]


def linux(lines: list[str]) -> list[ftrace.TraceEvent]:
    return ftrace.events(WINDOW + "".join(f" kworker/u8:3-412 [001] ..... 100.{i + 10:06d}: {line}\n"
                                          for i, line in enumerate(lines)))


def epoch(first_gfn: int, nr: int) -> dict:
    events = [Record(0, 0, 0, 0, 0, 1, "REVOKE_BEGIN", {"lease": 5, "epoch": 9, "first_gfn": first_gfn, "nr": nr}),
              Record(1, 0, 0, 0, 1, 2, "REVOKE_END", {"lease": 5, "epoch": 9, "rc": 0})]
    return {(5, 9): order.Epoch(5, 7, 9, events)}


def problems(lines: list[str], first_gfn: int, nr: int) -> list[str]:
    evs = linux(lines)
    cbs, found = ftrace.callbacks(evs)
    return found + order.link_problems(epoch(first_gfn, nr), evs, cbs)


class InstallPathRevoke(unittest.TestCase):
    def test_upgrade_revoke_needs_no_callback(self):
        self.assertEqual(problems(UPGRADE, 0x140005, 1), [])

    def test_hardirq_fault_between_revoke_and_resolve(self):
        claim = "privcmd_lend_fault: window=3 dom=7 gfn=0x140009 access=write vcpu=2 request=89"
        self.assertEqual(problems(UPGRADE[:4] + [claim] + UPGRADE[4:], 0x140005, 1), [])

    def test_write_resolve_of_another_generation_is_rejected(self):
        self.assertTrue(problems(UPGRADE[:4] + [UPGRADE[4].replace("gen=1", "gen=2")], 0x140005, 1))

    def test_revoke_before_a_read_resolve_is_rejected(self):
        self.assertTrue(problems(UPGRADE[:4] + [UPGRADE[4].replace("access=write", "access=read")], 0x140005, 1))

    def test_revoke_before_a_resolve_of_another_gfn_is_rejected(self):
        self.assertTrue(problems(UPGRADE[:4] + [UPGRADE[4].replace("gfn=0x140005", "gfn=0x140006")], 0x140005, 1))

    def test_multi_frame_revoke_outside_a_callback_is_rejected(self):
        self.assertTrue(problems(UPGRADE[:3] + [UPGRADE[3].replace("nr=1", "nr=4"), UPGRADE[4]], 0x140005, 4))

    def test_callback_revoke_still_needs_ret_true(self):
        self.assertEqual(problems(CALLBACK, 0x140000, 256), [])
        self.assertTrue(problems(CALLBACK[:2] + [CALLBACK[2].replace("ret=true", "ret=false")], 0x140000, 256))


if __name__ == "__main__":
    unittest.main()
