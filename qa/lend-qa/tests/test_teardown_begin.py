"""Decision 7 (round 3): an S10 teardown that the lender's task triggered begins at the revoke the trigger made, not at
an earlier revoke of that task, on hand-written traces."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lendqa import ftrace, lending  # noqa: E402
from lendqa.xentrace import Record, Trace  # noqa: E402

LENDER, WORKER = "lend-probe-4105 [006]", "kworker/u33:2-412 [005]"
OPEN = "privcmd_lend_window: window=18 dom=25 server=0 first_gfn=0x140000 nr=262144 open"
PUNCH = ["privcmd_lend_invalidate_start: window=18 gen=40 first_gfn=0x140000 nr=4 blockable=1 seq=21 event=1",
         "privcmd_lend_revoke: window=18 first_gfn=0x140000 nr=2 epoch=1 rc=0",
         "privcmd_lend_invalidate_end: window=18 gen=40 ret=true"]
SLOT_KILL = ["privcmd_lend_revoke: window=18 first_gfn=0x140002 nr=2 epoch=2 rc=0"]
UNMAP = ["privcmd_lend_invalidate_start: window=18 gen=40 first_gfn=0x140000 nr=4 blockable=1 seq=23 event=0",
         "privcmd_lend_revoke: window=18 first_gfn=0x140002 nr=2 epoch=2 rc=0",
         "privcmd_lend_invalidate_end: window=18 gen=40 ret=true"]


def linux(trigger: list[str]) -> list[ftrace.TraceEvent]:
    """lend-probe opens window 18, the guest faults four pages in, the lender's own punch revokes two of them after
    the last of those faults, then the trigger's lines follow on the lender's task."""
    lines = [(LENDER, OPEN)]
    lines += [(WORKER, f"privcmd_lend_resolve: window=18 gen=40 gfn={0x140000 + i:#x} access=write kind=ram "
                       f"frame={0x2a000 + i:#x} rc=0 reason=none") for i in range(4)]
    lines += [(LENDER, line) for line in PUNCH + trigger]
    return ftrace.events("".join(f" {task} ..... 200.{n:06d}: {line}\n" for n, (task, line) in enumerate(lines, 1)))


def xen() -> Trace:
    """Lease 31: four LEND_MAPs, then epoch 1 (the punch, two frames) and epoch 2 (the trigger, two frames)."""
    rows = [("OPEN", {"borrower": 25, "lease": 31, "first_gfn": 0x140000, "nr": 262144})]
    rows += [("MAP", {"lease": 31, "gfn": 0x140000 + i, "frame": 0x2a000 + i, "kind": 0, "flags": 1, "epoch_lo": 0})
             for i in range(4)]
    for epoch, first_gfn in ((1, 0x140000), (2, 0x140002)):
        rows += [("REVOKE_BEGIN", {"lease": 31, "epoch": epoch, "first_gfn": first_gfn, "nr": 2}),
                 ("LEAF_CLEAR", {"lease": 31, "epoch": epoch, "last_gfn": first_gfn + 1}),
                 ("FLUSH_DONE", {"lease": 31, "epoch": epoch}),
                 ("REF_PUT", {"lease": 31, "epoch": epoch, "count": 2}),
                 ("REVOKE_END", {"lease": 31, "epoch": epoch, "rc": 0})]
    return Trace([Record(i, 0, 0, 1, i, 1000 + i, name, fields) for i, (name, fields) in enumerate(rows)])


class TriggerTeardown(unittest.TestCase):
    def begin(self, trigger: list[str], event: int | None) -> int | None:
        found = lending.trigger_begin(xen(), 31, linux(trigger), event)
        return None if found is None else found.fields["epoch"]

    # slot-del: the slot kill, a revoke of the lender outside any callback, is epoch 2; its punch was epoch 1.
    def test_slot_kill_after_lender_punch(self):
        self.assertEqual(self.begin(SLOT_KILL, None), 2)

    # munmap: the lender's MMU_NOTIFY_UNMAP callback revoked epoch 2, after its own punch (MMU_NOTIFY_CLEAR).
    def test_unmap_after_lender_punch(self):
        self.assertEqual(self.begin(UNMAP, ftrace.MMU_NOTIFY_UNMAP), 2)

    # A trigger that revoked nothing gives no teardown, although the lender's punch revoked before it.
    def test_trigger_without_revoke(self):
        self.assertIsNone(self.begin([], None))


if __name__ == "__main__":
    unittest.main()
