"""R6-R84 (qa round 6): fail_closed() finds the maps after a failed fault by the window lock's rules, not by the order
xentrace wrote its per-CPU buffers in, and S05 orders its chained setup and operation traces on each CPU and by epoch,
never by one CPU's TSC against another's. R6-R92 (qa round 6): S07's parts too, which each open a window of their
own, so only their CPUs can order them. The records are the S09, S05 and S07 positives', rewritten as xentrace could
have written them."""
import contextlib
import gzip
import io
import json
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lendqa import common, xentrace  # noqa: E402
from lendqa.cli import verify  # noqa: E402
from lendqa.raw import CaseData, Unbound  # noqa: E402

S09 = ROOT / "fixtures/positive/S09/basic"
S05 = ROOT / "fixtures/positive/S05/basic"
S07 = ROOT / "fixtures/positive/S07/basic"
S07_PARTS = ("refault", "no-service", "sweep")


def cpu_change(cpu: int) -> bytes:
    return struct.pack("<IiI", xentrace.TRC_TRACE_CPU_CHANGE | 2 << 28, cpu, 0)


def raw(data: bytes, r: xentrace.Record) -> bytes:
    return data[r.offset:r.offset + r.length]


def written(data: bytes, records: list[xentrace.Record], extra: dict[int, bytes] | None = None) -> bytes:
    """These records of the file `data` in this order, each run of one CPU's after a CPU change, and after the record
    with index i the bytes extra[i] (a record of that record's CPU)"""
    out, cpu = bytearray(), None
    for r in records:
        if r.cpu != cpu:
            out += cpu_change(r.cpu)
            cpu = r.cpu
        out += raw(data, r) + (extra or {}).get(r.index, b"")
    return bytes(out)


def record(name: str, tsc: int, words: list[int]) -> bytes:
    return struct.pack(f"<IQ{len(words)}I", len(words) << 28 | 1 << 31 | xentrace.LEND_EVENTS[name][0], tsc, *words)


def lend_map(like: xentrace.Record, flags: int, epoch_lo: int) -> bytes:
    words = list(like.words)
    words[5], words[6] = like.fields["kind"] | flags << 8, epoch_lo
    return record("MAP", like.tsc + 1, words)


def report(case: str, src: Path, change) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / case
        shutil.copytree(src, work)
        change(work / "private")
        with contextlib.redirect_stdout(io.StringIO()):
            verify(case, work)
        return json.loads((work / f"{case}.json").read_text())


def written_fault(private: Path, sub: str):
    data = (private / sub / "xen-trace.bin").read_bytes()
    trace = xentrace.decode(data)
    fault = max((r for r in trace.records if r.name == "FAULT" and r.fields["access"] == 1),
                key=lambda r: r.fields["request"])
    return data, trace, fault


def flushed_late(private: Path) -> None:
    """Each fail-closed sub-run's guest-check map of the written GFN, with its CPU's records from there on, written
    after every other record (that CPU's buffer flushed at the phase's end), so it follows the fault in the file"""
    for sub in ("ro-write", "loss", "no-slot"):
        data, trace, fault = written_fault(private, sub)
        m = next(r for r in trace.records if r.name == "MAP" and r.fields["gfn"] == fault.fields["gfn"])
        late = {r.index for r in trace.records if r.cpu == m.cpu and r.index >= m.index}
        (private / sub / "xen-trace.bin").write_bytes(written(
            data, [r for r in trace.records if r.index not in late] + [r for r in trace.records if r.index in late]))


def mapped_again(sub: str, flags: int, epoch: str):
    """A map of the written GFN in the sub-run, written before the fault in the file, with these flags and an epoch_lo
    of the window's first revoke chunk over the GFN (`taken`) or of the guest's check (`check`)"""
    def change(private: Path) -> None:
        data, trace, fault = written_fault(private, sub)
        m = next(r for r in trace.records if r.name == "MAP" and r.fields["gfn"] == fault.fields["gfn"])
        gfn = fault.fields["gfn"]
        chunk = min(r.fields["epoch"] for r in trace.records if r.name == "REVOKE_BEGIN"
                    and r.fields["first_gfn"] <= gfn < r.fields["first_gfn"] + r.fields["nr"])
        forged = lend_map(m, flags, chunk if epoch == "taken" else m.fields["epoch_lo"])
        (private / sub / "xen-trace.bin").write_bytes(written(data, trace.records, {m.index: forged}))
    return change


def rec(cpu: int, tsc: int, name: str, **fields) -> xentrace.Record:
    return xentrace.Record(0, 0, 0, cpu, 0, tsc, name, fields)


def follows(first: list[xentrace.Record], then: list[xentrace.Record]) -> None:
    common.follows(xentrace.Trace(first), xentrace.Trace(then), "test")


class FailClosedMaps(unittest.TestCase):
    def test_a_map_flushed_after_the_fault_is_not_after_it(self):
        rep = report("S09", S09, flushed_late)
        self.assertEqual(rep["failed"], [])

    def test_a_map_after_the_backing_went_fails_closed(self):
        rep = report("S09", S09, mapped_again("loss", 0, "taken"))
        self.assertIn("loss-fails-closed", rep["failed"])

    def test_a_writable_map_of_a_read_only_slot_fails_closed(self):
        rep = report("S09", S09, mapped_again("ro-write", 1, "check"))
        self.assertIn("ro-write-fails-closed", rep["failed"])

    def test_a_second_read_only_map_fails_closed(self):
        rep = report("S09", S09, mapped_again("ro-write", 0, "check"))
        self.assertIn("ro-write-fails-closed", rep["failed"])


class FailClosedPairing(unittest.TestCase):
    """R6-R102 (qa round 6): fail_closed() binds its trace to the probe's window (order.opened_lease) and takes the
    fault's own completion, paired by request number, and only in a trace that pairs uniquely with the window's lease
    (lending.completions)"""

    def test_a_second_completion_of_the_fault_is_unverifiable(self):
        # ro-write's judged fault is answered RETRY, and a FAIL of its request is written first in the file: two
        # completions of one request, which xentrace's buffer order does not attribute
        def change(private: Path) -> None:
            data, trace, fault = written_fault(private, "ro-write")
            request = fault.fields["request"]
            done = next(r for r in trace.records if r.name == "FAULT_DONE" and r.fields["request"] == request)
            edited = bytearray(data)
            edited[done.offset + done.length - 4:done.offset + done.length] = struct.pack("<I", 1)
            fail = record("FAULT_DONE", fault.tsc + 1, [request & 0xFFFFFFFF, request >> 32, 2])
            first = {trace.records[0].index: fail}
            (private / "ro-write" / "xen-trace.bin").write_bytes(written(bytes(edited), trace.records, first))
        check = next(c for c in report("S09", S09, change)["checks"] if c["id"] == "ro-write-fails-closed")
        self.assertFalse(check["ok"])
        self.assertIn("fault completions unverifiable", check["detail"])

    def test_a_trace_of_another_window_than_the_probes_is_unbound(self):
        # every LEND_FAULT of loss's trace is of the lease after the probe's window's: the trace pairs uniquely with the
        # judged fault's lease, but that is not the window the probe opened. S09 binds the trace before fail_closed
        # runs, so fail_closed is called alone: it binds its own trace too
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "S09"
            shutil.copytree(S09, work)
            data, trace, _ = written_fault(work / "private", "loss")
            edited = bytearray(data)
            for r in trace.records:
                if r.name == "FAULT":
                    edited[r.offset + 12:r.offset + 16] = struct.pack("<I", r.lease + 1)
            (work / "private/loss/xen-trace.bin").write_bytes(bytes(edited))
            with self.assertRaisesRegex(Unbound, "besides the window's"):
                common.fail_closed(CaseData(work), "loss", False)


def behind_on_its_own_cpu(private: Path) -> None:
    """pageout's operation records on the CPU setup did not use, traced by a TSC that runs behind: they start before
    setup's last record on another CPU, as two CPUs' TSCs may differ"""
    setup = xentrace.decode((private / "pageout/setup/xen-trace.bin").read_bytes())
    path = private / "pageout/operation/xen-trace.bin"
    data = bytearray(path.read_bytes())
    op = xentrace.decode(bytes(data))
    cpu = min({r.cpu for r in op.records} - {r.cpu for r in setup.records})
    shift = min(r.tsc for r in op.records if r.cpu == cpu) - max(r.tsc for r in setup.records) + 1000
    for r in op.records:
        if r.cpu == cpu:
            struct.pack_into("<Q", data, r.offset + 4, r.tsc - shift)
    path.write_bytes(bytes(data))


def one_cpu_ahead(private: Path) -> None:
    """S07's parts on a host where one CPU's TSC runs ahead of the others, by more than the parts lie apart (which only
    makes the case plain): on a CPU that the sweep part did not use, every record of the earlier parts carries that
    lead, so no-service's last records there come after the sweep's first records on the other CPUs"""
    paths = {p: private / p / "xen-trace.bin" for p in S07_PARTS}
    for path in paths.values():   # S07's traces are stored packed
        packed = path.with_name("xen-trace.bin.gz")
        if packed.is_file():
            path.write_bytes(gzip.decompress(packed.read_bytes()))
            packed.unlink()
    traces = {p: xentrace.decode(paths[p].read_bytes()) for p in S07_PARTS}
    cpu = min({r.cpu for r in traces["no-service"].records} - {r.cpu for r in traces["sweep"].records})
    lead = (min(r.tsc for r in traces["sweep"].records)
            - max(r.tsc for r in traces["no-service"].records if r.cpu == cpu) + 1000)
    for part in ("refault", "no-service"):
        path = paths[part]
        data = bytearray(path.read_bytes())
        for r in traces[part].records:
            if r.cpu == cpu:
                struct.pack_into("<Q", data, r.offset + 4, r.tsc + lead)
        path.write_bytes(bytes(data))


class ChainedOrder(unittest.TestCase):
    def test_s07_parts_follow_on_each_cpu_though_one_cpu_runs_ahead(self):
        rep = report("S07", S07, one_cpu_ahead)
        self.assertEqual(rep["failed"], [])

    def test_two_windows_without_a_shared_cpu_do_not_follow(self):
        with self.assertRaises(Unbound):
            follows([rec(0, 100, "REVOKE_BEGIN", lease=1, epoch=1)], [rec(1, 200, "REVOKE_BEGIN", lease=2, epoch=2)])

    def test_another_windows_chunks_and_maps_do_not_order_its_chunks(self):
        follows([rec(0, 100, "REVOKE_BEGIN", lease=1, epoch=5), rec(0, 110, "MAP", lease=1, epoch_lo=5)],
                [rec(0, 200, "REVOKE_BEGIN", lease=2, epoch=1)])

    def test_s05_operation_behind_on_another_cpu_follows_setup(self):
        rep = report("S05", S05, behind_on_its_own_cpu)
        self.assertEqual(rep["failed"], [])

    def test_later_on_each_cpu_and_by_epoch_follows(self):
        follows([rec(0, 1000, "MAP", epoch_lo=0), rec(1, 1100, "REVOKE_BEGIN", epoch=1)],
                [rec(2, 900, "REVOKE_BEGIN", epoch=2), rec(0, 1200, "MAP", epoch_lo=2)])

    def test_earlier_on_one_cpu_does_not_follow(self):
        with self.assertRaises(Unbound):
            follows([rec(0, 100, "MAP", epoch_lo=0)], [rec(0, 50, "MAP", epoch_lo=0)])

    def test_a_chunk_of_no_later_epoch_does_not_follow(self):
        with self.assertRaises(Unbound):
            follows([rec(0, 100, "REVOKE_BEGIN", epoch=5)], [rec(1, 200, "REVOKE_BEGIN", epoch=5)])

    def test_a_chunk_before_an_earlier_map_does_not_follow(self):
        with self.assertRaises(Unbound):
            follows([rec(0, 100, "MAP", epoch_lo=7)], [rec(1, 200, "REVOKE_BEGIN", epoch=7)])

    def test_nothing_to_order_by_does_not_follow(self):
        with self.assertRaises(Unbound):
            follows([rec(0, 100, "OPEN")], [rec(1, 200, "FAULT")])


if __name__ == "__main__":
    unittest.main()
