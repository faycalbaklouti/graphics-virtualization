"""Unit tests for round 10b S07 interval/clock helpers and S11 partial-trace fail-closed guard."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lendqa.ablate import judge_in_place  # noqa: E402
from lendqa.cases import s07  # noqa: E402


class S07R10bTests(unittest.TestCase):
    def test_overlap_count_and_add_interval(self):
        ivs: list[tuple[int, int]] = []
        s07._add_interval(ivs, 10, 14)
        s07._add_interval(ivs, 20, 24)
        s07._add_interval(ivs, 14, 18)
        self.assertEqual(ivs, [(10, 18), (20, 24)])
        self.assertEqual(s07._overlap_count(ivs, 8, 22), 10)
        self.assertEqual(s07._overlap_count(ivs, 18, 20), 0)
        s07._add_interval(ivs, 17, 21)
        self.assertEqual(ivs, [(10, 24)])

    def test_failed_open_before_ok_open_does_not_shift_sweep_t0(self):
        pos = ROOT / "fixtures/positive/S07/kcompactd-pre-sweep"
        if not pos.is_dir():
            self.skipTest("S07/kcompactd-pre-sweep fixture absent")
        tsv_path = pos / "private/sweep/probe.session.tsv"
        lines = tsv_path.read_text().splitlines()
        first_open_idx = next(i for i, l in enumerate(lines) if "\tout\tOPEN " in l)
        t_open = int(lines[first_open_idx].split("\t", 1)[0])
        # Prepend an earlier failed OPEN 6 seconds before the real OPEN: if open_out accepted result=error,
        # win_open - open_out would shift sweep_t0 forward by 6 s and exclude the real sweep callback.
        fake_in = f"{t_open - 6_001_000_000}\tin\topen 18 0x100000 1"
        fake_out = f"{t_open - 6_000_000_000}\tout\tOPEN dom=18 first_gfn=0x100000 nr=1 result=error errno=EPERM"
        new_tsv = "\n".join([fake_in, fake_out, *lines]) + "\n"
        cmd = json.loads((pos / "private/sweep/probe.cmd.json").read_text())
        cmd["t0_mono_ns"] = min(cmd["t0_mono_ns"], t_open - 6_002_000_000)
        cmd["t0_real_ns"] -= 6_002_000_000
        new_cmd = (json.dumps(cmd, indent=1, sort_keys=True) + "\n").encode()
        results, _, crashed = judge_in_place("S07", pos, {
            "sweep/probe.session.tsv": new_tsv.encode(),
            "sweep/probe.cmd.json": new_cmd,
        })
        self.assertFalse(crashed, results)
        self.assertEqual(results["sweep-bound"][0], "pass", results["sweep-bound"])


class S11R10bPartialTraceGuardTests(unittest.TestCase):
    def test_deleting_amdgpu_trace_does_not_fall_back_to_server_log(self):
        pos = ROOT / "fixtures/positive/S11/r10-rc5-amdgpu-trace"
        if not pos.is_dir():
            self.skipTest("S11/r10-rc5-amdgpu-trace fixture absent")
        forged_log = (
            "[ 3012.300000] dom0 qubes-virtgpu-host[4811]: amdgpu_ccmd_cs_submit:1: ok -> seqno={v=1 a=1} r=0\n"
            "[ 3012.311000] dom0 qubes-virtgpu-host[4811]: amdgpu_ccmd_cs_submit:2: ok -> seqno={v=2 a=1} r=0\n"
        ).encode()
        results, _, crashed = judge_in_place("S11", pos, {
            "after-kill/amdgpu-trace.txt": None,
            "after-kill/server-log.stdout": forged_log,
        })
        self.assertFalse(crashed, results)
        self.assertEqual(results["other-keeps-rendering"][0], "fail", results["other-keeps-rendering"])

    def test_early_server_pid_fails_amdgpu_trace(self):
        pos = ROOT / "fixtures/positive/S11/r10-rc5-amdgpu-trace"
        if not pos.is_dir():
            self.skipTest("S11/r10-rc5-amdgpu-trace fixture absent")
        client_cmd = json.loads((pos / "private/after-kill/client.cmd.json").read_text())
        pid_cmd = json.loads((pos / "private/after-kill/server-pid.cmd.json").read_text())
        pid_cmd["t0_mono_ns"] = client_cmd["t0_mono_ns"] - 1_000_000
        pid_cmd["t1_mono_ns"] = client_cmd["t0_mono_ns"] - 500_000
        results, _, crashed = judge_in_place("S11", pos, {
            "after-kill/server-pid.cmd.json": (json.dumps(pid_cmd, indent=1, sort_keys=True) + "\n").encode(),
        })
        self.assertFalse(crashed, results)
        self.assertEqual(results["other-keeps-rendering"][0], "fail", results["other-keeps-rendering"])


if __name__ == "__main__":
    unittest.main()
