"""A26 (round 3b): per window, every LEND_MAP is matched by a reference put of the revoke chunk that cleared it, and
the window has a LEND_CLOSE; equal totals are not enough. Hand-written traces."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lendqa import lending  # noqa: E402
from lendqa.xentrace import Record, Trace  # noqa: E402


def xen(puts: tuple[int, int], close: bool = True, late_map: bool = False, leaf: bool = True,
        after_close: bool = False) -> Trace:
    """Lease 31: LEND_MAPs of GFNs 0x140000-1 and 0x140004-5; epoch 1 revokes the four GFNs from 0x140000 and puts
    puts[0] frames, epoch 2 the four from 0x140004 and puts puts[1], each clearing its leaves (LEAF_CLEAR, unless not
    `leaf`) and flushing before the put, as Xen records a chunk that cleared entries; then a LEND_MAP that no chunk
    revokes (late_map), LEND_CLOSE (close), and a LEND_FAULT of the window after it (after_close)."""
    rows = [("OPEN", {"borrower": 25, "lease": 31, "first_gfn": 0x140000, "nr": 262144})]
    rows += [("MAP", {"lease": 31, "gfn": gfn, "frame": 0x2a000 + i, "kind": 0, "flags": 1, "epoch_lo": 0})
             for i, gfn in enumerate((0x140000, 0x140001, 0x140004, 0x140005))]
    for epoch, first_gfn, count in ((1, 0x140000, puts[0]), (2, 0x140004, puts[1])):
        rows += [("REVOKE_BEGIN", {"lease": 31, "epoch": epoch, "first_gfn": first_gfn, "nr": 4})]
        rows += [("LEAF_CLEAR", {"lease": 31, "epoch": epoch, "last_gfn": first_gfn + 1})] if leaf else []
        rows += [("FLUSH_DONE", {"lease": 31, "epoch": epoch}),
                 ("REF_PUT", {"lease": 31, "epoch": epoch, "count": count}),
                 ("REVOKE_END", {"lease": 31, "epoch": epoch, "rc": 0})]
    if late_map:
        rows.append(("MAP", {"lease": 31, "gfn": 0x140008, "frame": 0x2a004, "kind": 0, "flags": 1, "epoch_lo": 2}))
    if close:
        rows.append(("CLOSE", {"lease": 31, "reason": 1}))
    if after_close:
        rows.append(("FAULT", {"lease": 31, "gfn": 0x140000, "access": 0, "vcpu": 0, "request": 9}))
    return Trace([Record(i, 0, 0, 1, i, 1000 + i, name, fields) for i, (name, fields) in enumerate(rows)])


class Leaves(unittest.TestCase):
    def test_each_chunk_puts_its_own_frames(self):
        self.assertTrue(lending.refs_balanced(xen((2, 2)))[0])

    # Four frames put in all, as many as were mapped, but epoch 1 cleared two and put three.
    def test_puts_moved_between_chunks(self):
        self.assertFalse(lending.refs_balanced(xen((3, 1)))[0])

    def test_window_without_close(self):
        self.assertFalse(lending.refs_balanced(xen((2, 2), close=False))[0])

    # A frame mapped after the last chunk is never put.
    def test_map_never_put(self):
        self.assertFalse(lending.refs_balanced(xen((2, 2), late_map=True))[0])

    # F5 (qa round 4): each chunk puts its own frames, but cleared no leaf first.
    def test_puts_without_leaf_clear(self):
        self.assertFalse(lending.refs_balanced(xen((2, 2), leaf=False))[0])

    def test_fault_after_close(self):
        self.assertFalse(lending.refs_balanced(xen((2, 2), after_close=True))[0])


if __name__ == "__main__":
    unittest.main()
