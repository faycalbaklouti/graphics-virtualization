"""A26 (round 3b): per window, every LEND_MAP is matched by a reference put of the revoke chunk that cleared it, and
the window has a LEND_CLOSE; equal totals are not enough. Hand-written traces."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lendqa import lending  # noqa: E402
from lendqa.xentrace import Record, Trace  # noqa: E402


def xen(puts: tuple[int, int], close: bool = True, late_map: bool = False, leaf: bool = True,
        after_close: bool = False, unrevoked_map: bool = False, nr: int = 262144) -> Trace:
    """Lease 31: LEND_MAPs of GFNs 0x140000-1 and 0x140004-5, and of 0x140008, which neither chunk revokes
    (unrevoked_map); epoch 1 revokes the four GFNs from 0x140000 and puts
    puts[0] frames, epoch 2 the four from 0x140004 and puts puts[1], each clearing its leaves (LEAF_CLEAR, unless not
    `leaf`) and flushing before the put, as Xen records a chunk that cleared entries; then a LEND_MAP that no chunk
    revokes (late_map), LEND_CLOSE (close), and a LEND_FAULT of the window after it (after_close)."""
    rows = [("OPEN", {"borrower": 25, "lease": 31, "first_gfn": 0x140000, "nr": nr})]
    rows += [("MAP", {"lease": 31, "gfn": gfn, "frame": 0x2a000 + i, "kind": 0, "flags": 1, "epoch_lo": 0})
             for i, gfn in enumerate((0x140000, 0x140001, 0x140004, 0x140005))]
    if unrevoked_map:
        rows.append(("MAP", {"lease": 31, "gfn": 0x140008, "frame": 0x2a006, "kind": 0, "flags": 1, "epoch_lo": 0}))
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

    # R6-R52 (qa round 6): test_map_never_put's late map has the last chunk's epoch, so events_after_close rejects it
    # too. This frame is mapped before either chunk, at a GFN neither revokes, and nothing follows LEND_CLOSE: the
    # never-put rule alone rejects it.
    def test_map_that_no_chunk_revokes_never_put(self):
        trace = xen((2, 2), unrevoked_map=True)
        self.assertEqual(lending.events_after_close(trace), [])
        self.assertFalse(lending.refs_balanced(trace)[0])

    # F5 (qa round 4): each chunk puts its own frames, but cleared no leaf first.
    def test_puts_without_leaf_clear(self):
        self.assertFalse(lending.refs_balanced(xen((2, 2), leaf=False))[0])

    def test_fault_after_close(self):
        self.assertFalse(lending.refs_balanced(xen((2, 2), after_close=True))[0])


def skewed(late_map: tuple[int, int] = (1, 7000), chunk2: bool = True, teardown_tsc: int = 6000) -> Trace:
    """R6-R52 (qa round 6): s10-m1's close race on two clocks. Lease 5's page 0x100000 is mapped read-only (epoch_lo 0),
    revoked by epoch 1, mapped writable, and revoked by epoch 2 (unless not chunk2); epoch 3 is the window's teardown,
    256 frames from 0x100000, which finds nothing left and runs on CPU 2 at teardown_tsc; then LEND_CLOSE. CPU 1 runs the
    rest but the writable map, which CPU 0 traces with late_map = (epoch_lo, TSC): CPU 0's TSC runs ahead, so that map
    sorts after the revokes."""
    rows = [("OPEN", {"borrower": 6, "lease": 5, "first_gfn": 0x100000, "nr": 8192}, 1, 1000),
            ("MAP", {"lease": 5, "gfn": 0x100000, "frame": 0x1303d3, "kind": 0, "flags": 0, "epoch_lo": 0}, 1, 2000)]
    t = 3000
    for epoch, nr in ((1, 1), (2, 1), (3, 256)):
        if epoch == 2 and not chunk2:
            continue
        t = teardown_tsc if epoch == 3 else t
        cpu = 2 if epoch == 3 else 1
        rows.append(("REVOKE_BEGIN", {"lease": 5, "epoch": epoch, "first_gfn": 0x100000, "nr": nr}, cpu, t))
        if nr == 1:
            rows += [("LEAF_CLEAR", {"lease": 5, "epoch": epoch, "last_gfn": 0x100000}, cpu, t + 1),
                     ("FLUSH_DONE", {"lease": 5, "epoch": epoch}, cpu, t + 2),
                     ("REF_PUT", {"lease": 5, "epoch": epoch, "count": 1}, cpu, t + 3)]
        rows.append(("REVOKE_END", {"lease": 5, "epoch": epoch, "rc": 0}, cpu, t + 4))
        t += 1000
    rows += [("MAP", {"lease": 5, "gfn": 0x100000, "frame": 0x1303d3, "kind": 0, "flags": 1, "epoch_lo": late_map[0]}, 0,
              late_map[1]),
             ("CLOSE", {"lease": 5, "reason": 1}, 1, 8000)]
    seq = {}
    records = []
    for i, (name, fields, cpu, tsc) in enumerate(rows):
        seq[cpu] = seq.get(cpu, -1) + 1
        records.append(Record(i, 0, 0, cpu, seq[cpu], tsc, name, fields))
    return Trace(records)


class SkewedClocks(unittest.TestCase):
    """R6-R52 (qa round 6): maps and revoke chunks placed by the epochs Xen takes under the window lock, not by TSC"""

    # s10-m1: the writable map (epoch_lo 1) sorts after epoch 2, which cleared it, and after the teardown
    def test_map_sorting_after_its_chunk_is_put_by_it(self):
        self.assertTrue(lending.refs_balanced(skewed())[0])

    # a real surviving leaf: the epoch-1 map, and no later chunk cleared it (the teardown put nothing)
    def test_map_no_later_chunk_cleared_survives(self):
        self.assertFalse(lending.refs_balanced(skewed(chunk2=False))[0])

    # the writable map sorts after LEND_CLOSE, yet epoch 2 cleared it: it came before the close
    def test_map_sorting_after_close_came_before_it(self):
        self.assertTrue(lending.refs_balanced(skewed(late_map=(1, 9500)))[0])
        self.assertEqual(lending.events_after_close(skewed(late_map=(1, 9500))), [])

    # the teardown's records sort after LEND_CLOSE on TSC; LEND_CLOSE follows the window's last chunk
    def test_chunk_sorting_after_close_came_before_it(self):
        self.assertTrue(lending.refs_balanced(skewed(teardown_tsc=8500))[0])

    # a map with the last chunk's epoch came after the teardown, and so after LEND_CLOSE, whatever its TSC
    def test_map_after_the_last_chunk_follows_close(self):
        late = [r.name for r in lending.events_after_close(skewed(late_map=(3, 7000)))]
        self.assertEqual(late, ["MAP"])

    # a GFN's frames in the order Xen mapped them: by epoch_lo, though the second map sorts first on TSC
    def test_map_frames_in_epoch_order(self):
        trace = skewed(late_map=(1, 1500))
        trace.records[-2].fields["frame"] = 0x2a000
        self.assertEqual(lending.map_frames(trace)[0x100000], [0x1303d3, 0x2a000])


def on_cpus(rows: list[tuple[str, dict, int, int]]) -> Trace:
    """R6-R83 (qa round 6): records (name, fields, CPU, TSC), each CPU's numbered in list order (cpu_seq)"""
    seq: dict[int, int] = {}
    records = []
    for i, (name, fields, cpu, tsc) in enumerate(rows):
        seq[cpu] = seq.get(cpu, -1) + 1
        records.append(Record(i, 0, 0, cpu, seq[cpu], tsc, name, fields))
    return Trace(records)


def closed(*after: tuple[str, dict, int, int], nr: int = 262144) -> Trace:
    """xen((2, 2), nr=nr), all on CPU 1 with LEND_CLOSE last, then `after`"""
    return on_cpus([*((r.name, r.fields, r.cpu, r.tsc) for r in xen((2, 2), nr=nr).records), *after])


def revoke(epoch: int, cpu: int, tsc: int, nr: int = 1) -> list[tuple[str, dict, int, int]]:
    """R6-R87 (qa round 6): a revoke chunk of lease 31's `nr` GFNs from 0x140000, as epoch `epoch` on `cpu` from `tsc`
    on, which puts one frame"""
    return [("REVOKE_BEGIN", {"lease": 31, "epoch": epoch, "first_gfn": 0x140000, "nr": nr}, cpu, tsc),
            ("LEAF_CLEAR", {"lease": 31, "epoch": epoch, "last_gfn": 0x140000}, cpu, tsc + 1),
            ("FLUSH_DONE", {"lease": 31, "epoch": epoch}, cpu, tsc + 2),
            ("REF_PUT", {"lease": 31, "epoch": epoch, "count": 1}, cpu, tsc + 3),
            ("REVOKE_END", {"lease": 31, "epoch": epoch, "rc": 0}, cpu, tsc + 4)]


class AfterClose(unittest.TestCase):
    """R6-R83 (qa round 6): a lease's second LEND_CLOSE, and the records one CPU logged after LEND_CLOSE by its own
    order, follow the close; a revoke chunk among them does not move the window's last chunk"""
    CLOSE_TSC = xen((2, 2)).records[-1].tsc

    def test_second_close_follows_the_first(self):
        trace = closed(("CLOSE", {"lease": 31, "reason": 1}, 2, self.CLOSE_TSC + 5))
        self.assertEqual([r.name for r in lending.events_after_close(trace)], ["CLOSE"])

    def test_record_after_close_on_its_cpu(self):
        # CPU 1 logged this LEND_FAULT after LEND_CLOSE, at a TSC that sorts before it
        fault = {"lease": 31, "gfn": 0x140000, "access": 0, "vcpu": 0, "request": 9}
        trace = closed(("FAULT", fault, 1, self.CLOSE_TSC - 5))
        self.assertEqual([r.name for r in lending.events_after_close(trace)], ["FAULT"])

    def test_post_close_chunk_keeps_the_boundary(self):
        # after LEND_CLOSE CPU 1 maps 0x140000 again and revokes it as epoch 3; CPU 2 maps 0x140001 after the window's
        # last chunk before the close (epoch_lo 2), at a TSC that sorts before LEND_CLOSE
        t = self.CLOSE_TSC
        trace = closed(
            ("MAP", {"lease": 31, "gfn": 0x140000, "frame": 0x2a007, "kind": 0, "flags": 1, "epoch_lo": 2}, 1, t + 1),
            ("REVOKE_BEGIN", {"lease": 31, "epoch": 3, "first_gfn": 0x140000, "nr": 1}, 1, t + 2),
            ("LEAF_CLEAR", {"lease": 31, "epoch": 3, "last_gfn": 0x140000}, 1, t + 3),
            ("FLUSH_DONE", {"lease": 31, "epoch": 3}, 1, t + 4),
            ("REF_PUT", {"lease": 31, "epoch": 3, "count": 1}, 1, t + 5),
            ("REVOKE_END", {"lease": 31, "epoch": 3, "rc": 0}, 1, t + 6),
            ("MAP", {"lease": 31, "gfn": 0x140001, "frame": 0x2a008, "kind": 0, "flags": 1, "epoch_lo": 2}, 2, t - 1))
        late = lending.events_after_close(trace)
        self.assertIn((2, 0x140001), [(r.cpu, r.fields["gfn"]) for r in late if r.name == "MAP"])
        self.assertEqual(len(late), 7)
        self.assertFalse(lending.refs_balanced(trace)[0])

    # R6-R87 (qa round 6): with an 8-page LEND_OPEN, chunks 1 and 2 tile the window: its teardown sweep
    def test_post_close_chunk_on_another_cpu(self):
        # CPU 2 revokes 0x140000 again as epoch 3, at TSCs that sort before LEND_CLOSE
        trace = closed(*revoke(3, 2, self.CLOSE_TSC - 6), nr=8)
        late = lending.events_after_close(trace)
        self.assertEqual([r.name for r in late], ["REVOKE_BEGIN", "LEAF_CLEAR", "FLUSH_DONE", "REF_PUT", "REVOKE_END"])
        self.assertFalse(lending.refs_balanced(trace)[0])

    def test_post_close_map_and_revoke_on_another_cpu(self):
        # CPU 2 maps 0x140000 after the sweep's first chunk (epoch_lo 1) and revokes it as epoch 3, at TSCs that sort
        # before LEND_CLOSE
        t = self.CLOSE_TSC
        mapped = {"lease": 31, "gfn": 0x140000, "frame": 0x2a007, "kind": 0, "flags": 1, "epoch_lo": 1}
        trace = closed(("MAP", mapped, 2, t - 8), *revoke(3, 2, t - 6), nr=8)
        late = lending.events_after_close(trace)
        self.assertEqual([r.name for r in late], ["MAP", "REVOKE_BEGIN", "LEAF_CLEAR", "FLUSH_DONE", "REF_PUT",
                                                  "REVOKE_END"])
        self.assertFalse(lending.refs_balanced(trace)[0])

    def test_post_close_map_and_full_window_revoke_on_another_cpu(self):
        # R6-R90 (qa round 6): CPU 2 maps 0x140000 after the sweep (epoch_lo 2), then revokes the whole window as epoch
        # 3, a second tiling run, after LEND_CLOSE by TSC; only a run that ends on LEND_CLOSE's CPU is the sweep
        t = self.CLOSE_TSC
        mapped = {"lease": 31, "gfn": 0x140000, "frame": 0x2a007, "kind": 0, "flags": 1, "epoch_lo": 2}
        trace = closed(("MAP", mapped, 2, t + 2), *revoke(3, 2, t + 4, nr=8), nr=8)
        late = lending.events_after_close(trace)
        self.assertEqual([r.name for r in late], ["MAP", "REVOKE_BEGIN", "LEAF_CLEAR", "FLUSH_DONE", "REF_PUT",
                                                  "REVOKE_END"])
        self.assertFalse(lending.refs_balanced(trace)[0])


if __name__ == "__main__":
    unittest.main()
