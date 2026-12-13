"""R6-R53 (qa round 6): a capture gap is reported once, by trace-covers-operation. On S05's live record, whose operation
phase's Xen trace began after its revokes, every check that reads that trace ends not applicable instead of judging it.
R6-R85 (qa round 6): S05's chained setup and operation are judged as one, revokes are counted, and a Xen revoke chunk
that privcmd did not trace is a gap too (on S05's positive, rewritten here)."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from lendqa import xentrace  # noqa: E402
from lendqa import ablate, common  # noqa: E402
from lendqa.raw import CaseData  # noqa: E402
from lendqa.cli import verify  # noqa: E402
from lendqa.verdict import NA, TRACE_GAP_NA  # noqa: E402
from test_fail_closed import S05, cpu_change, record, report, written  # noqa: E402

LIVE = ROOT / "fixtures/negative/S05-live-amd2-trace-gap"
REVOKE = "privcmd_lend_revoke: window=6 first_gfn=0x140019 nr=1 epoch=90 rc=0"
NEXT_REVOKE = "privcmd_lend_revoke: window=6 first_gfn=0x14001a nr=1 epoch=91 rc=0"


def boundary_in_xen(private: Path) -> None:
    """pageout's last setup fault, and every record Xen traced after it, in the operation's Xen trace: what privcmd
    did after setup's Xen trace stopped and before its Linux snapshot was taken (RAW-FORMAT.md 3.1)"""
    setup_path, op_path = private / "pageout/setup/xen-trace.bin", private / "pageout/operation/xen-trace.bin"
    setup_data, op_data = setup_path.read_bytes(), op_path.read_bytes()
    setup = xentrace.decode(setup_data)
    cut = max(r.tsc for r in setup.records if r.name == "FAULT")
    setup_path.write_bytes(written(setup_data, [r for r in setup.records if r.tsc < cut]))
    op_path.write_bytes(written(setup_data, [r for r in setup.records if r.tsc >= cut])
                        + written(op_data, xentrace.decode(op_data).records))


def torn_down_at_its_end(private: Path) -> None:
    """pageout's window torn down and closed at the end of its chain, as lend_window_teardown() does it: one more revoke
    chunk from the window's first GFN, then LEND_CLOSE; privcmd traces no revoke for it"""
    opened = xentrace.decode((private / "pageout/setup/xen-trace.bin").read_bytes()).named("OPEN")[0].fields
    lease, first = opened["lease"], opened["first_gfn"]
    path = private / "pageout/operation/xen-trace.bin"
    data = path.read_bytes()
    trace = xentrace.decode(data)
    last = max(trace.records, key=lambda r: r.tsc)
    epoch = max(r.fields["epoch"] for r in trace.records if r.name == "REVOKE_BEGIN") + 1
    end = (("REVOKE_BEGIN", [lease, epoch, 0, first & 0xFFFFFFFF, first >> 32, 256]), ("REVOKE_END", [lease, epoch, 0, 0]),
           ("CLOSE", [lease, 0]))
    path.write_bytes(data + cpu_change(last.cpu)
                     + b"".join(record(name, last.tsc + 10 * (i + 1), words) for i, (name, words) in enumerate(end)))


def linux_revokes(old: str, new: list[str]):
    """pageout's operation snapshot with its line of this revoke replaced by these lines"""
    def change(private: Path) -> None:
        path = private / "pageout/operation/linux-trace.txt"
        lines = path.read_text().splitlines(keepends=True)
        at = next(i for i, line in enumerate(lines) if line.rstrip().endswith(old))
        lines[at:at + 1] = [lines[at].replace(old, text) for text in new]
        path.write_text("".join(lines))
    return change


class CaptureGap(unittest.TestCase):
    def test_live_s05_gap_is_reported_once_and_judges_no_product_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "S05"
            shutil.copytree(LIVE, work, ignore=shutil.ignore_patterns("NEGATIVE.json"))
            with contextlib.redirect_stdout(io.StringIO()):
                verify("S05", work)
            report = json.loads((work / "S05.json").read_text())
        reasons = {c["id"]: c["detail"] for c in report["checks"] if c.get("state") == NA}
        self.assertEqual(report["failed"], ["trace-covers-operation"])
        self.assertEqual(reasons.get("refault"), TRACE_GAP_NA)

    def test_an_operation_at_a_chain_boundary_is_no_gap(self):
        rep = report("S05", S05, boundary_in_xen)
        self.assertEqual(rep["failed"], [])

    def test_two_windows_revokes_of_one_chunk_need_two_chunks(self):
        rep = report("S05", S05, linux_revokes(REVOKE, [REVOKE, REVOKE.replace("window=6", "window=7")]))
        self.assertIn("trace-covers-operation", rep["failed"])

    def test_a_revoke_of_another_range_is_no_chunk_of_its_epoch(self):
        rep = report("S05", S05, linux_revokes(REVOKE, [REVOKE, REVOKE.replace("0x140019", "0x1400f9")]))
        self.assertIn("trace-covers-operation", rep["failed"])

    def test_a_window_teardown_in_a_chain_needs_no_privcmd_revoke(self):
        rep = report("S05", S05, torn_down_at_its_end)
        self.assertNotIn("trace-covers-operation", rep["failed"])

    def test_a_xen_chunk_without_its_privcmd_revoke_is_a_gap(self):
        rep = report("S05", S05, linux_revokes(NEXT_REVOKE, []))
        reasons = {c["id"]: c["detail"] for c in rep["checks"] if c.get("state") == NA}
        self.assertIn("trace-covers-operation", rep["failed"])
        self.assertEqual(reasons.get("refault"), TRACE_GAP_NA)


def coverage_cell(case: str, positive: str, obs: str, variant: str, sibling: str = "", root: Path | None = None,
                  check: str = "trace-covers-operation") -> str:
    """A check's verdict (trace-covers-operation's unless named) on one ablation cell (lendqa.ablate): the positive
    judged again with one observation missing, empty or another object's, or (variant None) judged as it is"""
    root = root or ROOT / "fixtures/positive" / case / positive
    inv = ablate.inventory(root)
    overlay = {} if variant is None else next(
        o for v, s, o in ablate.variants(root, obs, inv, ablate.sibling_groups(inv)) if (v, s) == (variant, sibling))
    with tempfile.TemporaryDirectory() as tmp:   # as `check ablate` judges: a salt of its own, none in fixtures/
        salt = Path(tmp) / "fixture.salt"
        salt.write_bytes(b"lend-qa test salt, not secret")
        salt.chmod(0o600)
        with mock.patch.dict(os.environ, {"LEND_QA_SALT_FILE": str(salt)}):
            return ablate.judge_in_place(case, root, overlay)[0][check][0]


@contextlib.contextmanager
def swapped(case: str, positive: str, *pairs: tuple[str, str]):
    """A copy of the positive with each pair of phase halves swapped between their two phases (a tracefs snapshot with
    its ring-buffer statistics), so that no file is there twice"""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / positive
        shutil.copytree(ROOT / "fixtures/positive" / case / positive, work)
        for a, b in pairs:
            for x, y in ((a, b),) + (((a[:-4] + "-stats.txt", b[:-4] + "-stats.txt"),) if a.endswith(".txt") else ()):
                fx, fy = (next(p for p in (work / "private" / r, work / "private" / (r + ".gz")) if p.exists())
                          for r in (x, y))
                bx, by = fx.read_bytes(), fy.read_bytes()
                fx.write_bytes(by)
                fy.write_bytes(bx)
        yield work


class TraceHalves(unittest.TestCase):
    """R6-R93 (qa round 6): trace-covers-operation fails a phase with a missing, emptied or swapped half"""

    def test_a_chained_phase_without_its_linux_snapshot_fails(self):
        self.assertEqual(coverage_cell("S06", "basic", "evict-gtt/linux-trace.txt", "missing"), "fail")

    def test_phases_whose_collector_writes_both_halves_fail_without_either(self):
        # R6-R96a (qa round 6): lab.Phase saves both halves of S05's truncate and S09's sub-runs, as live S05-final and
        # S09-final hold them; ONE_HALF names none of these phases
        for case, obs in (("S05", "truncate/linux-trace.txt"), ("S09", "ro-write/linux-trace.txt"),
                          ("S09", "loss/linux-trace.txt"), ("S09", "no-slot/linux-trace.txt"),
                          ("S09", "races/xen-trace.bin")):
            with self.subTest(obs=obs):
                self.assertEqual(coverage_cell(case, "basic", obs, "missing"), "fail")

    def test_a_named_one_half_phase_without_its_half_fails(self):
        self.assertEqual(coverage_cell("S06", "basic", "refs/linux-trace.txt", "missing"), "fail")

    def test_another_parts_operation_trace_fails(self):
        # swapped, not copied, so that no half is another's byte for byte (R6-R96c) and only the leases tell
        with swapped("S05", "basic", ("move-pages/operation/xen-trace.bin", "pageout/operation/xen-trace.bin")) as work:
            self.assertEqual(coverage_cell("S05", "basic", "", None, root=work), "fail")

    def test_another_parts_setup_snapshot_fails(self):
        # move-pages' chain with pageout's setup snapshot, swapped: only the windows tell (pageout's chain, which got
        # move-pages' later snapshot, also fails the order)
        with swapped("S05", "one-node", ("move-pages/setup/linux-trace.txt", "pageout/setup/linux-trace.txt")) as work:
            self.assertTrue(common.binding(CaseData(work), ["move-pages/setup/xen-trace.bin",
                                                            "move-pages/operation/xen-trace.bin"]))

    def test_a_phase_holding_another_phases_snapshot_fails(self):
        # pageout's setup and operation snapshots swapped: the chain's events are the same, but its operation snapshot
        # holds nothing after its first's
        with swapped("S05", "basic", ("pageout/setup/linux-trace.txt", "pageout/operation/linux-trace.txt")) as work:
            self.assertEqual(coverage_cell("S05", "basic", "", None, root=work), "fail")

    def test_an_emptied_one_half_snapshot_fails(self):
        self.assertEqual(coverage_cell("S06", "basic", "refs/linux-trace.txt", "empty"), "fail")

    def test_an_emptied_linux_snapshot_fails(self):
        self.assertEqual(coverage_cell("S05", "one-node", "move-pages/operation/linux-trace.txt", "empty"), "fail")

    def test_mutually_swapped_race_traces_fail(self):
        # R6-R96b (qa round 6): two lone phases' Xen traces swapped: each phase's Xen windows are not its privcmd windows
        with swapped("S10", "basic", ("close/xen-trace.bin", "del/xen-trace.bin")) as work:
            self.assertEqual(coverage_cell("S10", "basic", "", None, root=work), "fail")

    def test_a_continued_phase_without_events_beside_records_fails(self):
        # R6-R96b (qa round 6): S08's present phase given S05/one-node's empty move-pages read: no event beside records
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "basic"
            shutil.copytree(ROOT / "fixtures/positive/S08/basic", work)
            empty_read = ROOT / "fixtures/positive/S05/one-node/private/move-pages/operation"
            present = work / "private/present"
            for name in ("linux-trace.txt", "linux-trace-stats.txt"):
                for old in present.glob(name + "*"):
                    old.unlink()
                for new in empty_read.glob(name + "*"):
                    shutil.copyfile(new, present / new.name)
            self.assertEqual(coverage_cell("S08", "basic", "", None, root=work), "fail")

    def test_an_emptied_chained_trace_is_no_binding(self):
        # R6-R96b (qa round 6): move-pages' operation snapshot holds events, so its emptied Xen trace is no binding
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "basic"
            shutil.copytree(ROOT / "fixtures/positive/S05/basic", work)
            operation = work / "private/move-pages/operation"
            for old in operation.glob("xen-trace.bin*"):
                old.unlink()
            (operation / "xen-trace.bin").write_bytes(b"")
            self.assertTrue(common.binding(CaseData(work), ["move-pages/setup/xen-trace.bin",
                                                            "move-pages/operation/xen-trace.bin"]))

    def test_a_dom0_snapshot_in_the_driver_lent_phase_is_no_binding(self):
        with swapped("S10", "basic", ("lender-death/linux-trace.txt", "close/linux-trace.txt")) as work:
            self.assertTrue(common.binding(CaseData(work), ["lender-death/xen-trace.bin"]))

    def test_a_driver_lent_trace_without_its_dead_lenders_close_is_no_binding(self):
        with swapped("S10", "basic", ("lender-death/xen-trace.bin", "close/xen-trace.bin")) as work:
            self.assertTrue(common.binding(CaseData(work), ["lender-death/xen-trace.bin"]))

    def test_an_emptied_operation_trace_fails_its_binding_not_the_gate(self):
        # R6-R96b, R6-R96c (qa round 6): a phase whose snapshot holds events holds Xen records, so no gate: S05's
        # continued_lease judges the emptied trace
        self.assertEqual(coverage_cell("S05", "basic", "move-pages/operation/xen-trace.bin", "empty",
                                       check="changed-frame"), "fail")

    def test_another_parts_trace_is_judged_not_gated(self):
        # R6-R96c (qa round 6): S07's parts share their window's borrower and range; a part's trace that is another's,
        # byte for byte, keeps the gate shut, and S07's follows() fails it by name
        self.assertEqual(coverage_cell("S07", "basic", "refault/xen-trace.bin", "other", "no-service/xen-trace.bin",
                                       check="xen-no-lost-records"), "fail")

    def test_another_continued_phases_snapshot_is_judged_not_gated(self):
        # R6-R96c (qa round 6): S08's present and matrix continue one window: matrix's snapshot in present keeps the gate
        # shut, and present-state-traced judges it
        self.assertEqual(coverage_cell("S08", "basic", "present/linux-trace.txt", "other", "matrix/linux-trace.txt",
                                       check="present-state-traced"), "fail")

    def test_an_emptied_operation_snapshot_fails_its_binding_not_the_gate(self):
        # R6-R96c (qa round 6): the chain's halves are not its own, so no gate: refault's Linux binding judges
        self.assertEqual(coverage_cell("S05", "basic", "move-pages/operation/linux-trace.txt", "empty",
                                       check="refault"), "fail")

    def test_a_first_snapshot_without_events_beside_records_fails(self):
        # pageout's setup snapshot swapped for S05/one-node's move-pages operation snapshot: a ring-buffer read that
        # holds no event, while pageout's setup Xen trace holds records; its operation snapshot still holds them all
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "basic"
            shutil.copytree(ROOT / "fixtures/positive/S05/basic", work)
            empty_read = ROOT / "fixtures/positive/S05/one-node/private/move-pages/operation"
            setup = work / "private/pageout/setup"
            for name in ("linux-trace.txt", "linux-trace-stats.txt"):
                for old in setup.glob(name + "*"):
                    old.unlink()
                for new in empty_read.glob(name + "*"):
                    shutil.copyfile(new, setup / new.name)
            self.assertEqual(coverage_cell("S05", "basic", "", None, root=work), "fail")


if __name__ == "__main__":
    unittest.main()
