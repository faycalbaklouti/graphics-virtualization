"""S02's collector on a TEST DOUBLE of dom0 (test_collectors.Dom0Double): each role's inventory keeps the SHA-256 of
the script collect pipes into it (R6-A4), which S02's verifier compares with the project's guest inventory"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lendqa.collectors import host  # noqa: E402
from lendqa.cases.s02 import DEFAULT_KERNEL_QUERY  # noqa: E402
from tests.test_collectors import Dom0Double  # noqa: E402

CFG = {"dvm_template": "gpu-dvm", "disp_copy_name": "disp4183", "clone_name": "gpu-a-clone", "disp_own_name": "disp7402",
       "stock_vm": "stock-a"}
ROLES = ("app", "control", "disp-copy", "clone", "disp-own", "revoked", "unsupported")


class InventoryScript(unittest.TestCase):
    def test_s02_collect_records_the_inventory_it_pipes(self):
        with tempfile.TemporaryDirectory(prefix="lend-qa-s02-") as tmp:
            script = Path(tmp) / "guest-inventory"
            script.write_bytes(b"#!/bin/sh\necho 'virtio GPU devices: 0'\n")
            col = Dom0Double(Path(tmp) / "case", CFG)
            col.flags = {"app": "gpu-a", "control": "gpu-off"}
            col.context = {"tools": {"guest_inventory": str(script)}}
            host.s02(col)
            want = hashlib.sha256(script.read_bytes()).hexdigest() + "\n"
            self.assertEqual({role: (col.private / role / "inventory.stdin.sha256").read_text() for role in ROLES},
                             dict.fromkeys(ROLES, want))


class StopOnRaise(unittest.TestCase):
    def test_s02_shuts_its_started_qube_down_when_a_step_raises(self):
        class UnitListingFails(Dom0Double):   # TEST DOUBLE: the app's unit listing raises, as a lost qrexec connection would
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if obs != "app/units":
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                self.argvs.append(list(argv))
                raise RuntimeError(obs)

        with tempfile.TemporaryDirectory(prefix="lend-qa-s02-") as tmp:
            col = UnitListingFails(Path(tmp) / "case", CFG)
            col.flags = {"app": "gpu-a", "control": "gpu-off"}
            with self.assertRaises(RuntimeError):
                host.s02(col)
            self.assertEqual(col.argvs[-1], ["qvm-shutdown", "--wait", "gpu-a"])


def collect_with_tools(col: Dom0Double, tmp: str) -> Dom0Double:
    """The double with the guest inventory script every role's inventory pipes in, and S02's flags"""
    script = Path(tmp) / "guest-inventory"
    script.write_bytes(b"#!/bin/sh\necho 'virtio GPU devices: 0'\n")
    col.flags = {"app": "gpu-a", "control": "gpu-off"}
    col.context = {"tools": {"guest_inventory": str(script)}}
    return col


class RestoreOnRaise(unittest.TestCase):
    """R6-R23: the control qube and the stock qube end as they began whatever a step does"""

    def test_s02_restores_the_control_qube_when_its_inventory_raises(self):
        class DumpxmlFails(Dom0Double):   # TEST DOUBLE: the unsupported-mode inventory loses its qrexec connection
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if obs == "unsupported/dumpxml":
                    self.argvs.append(list(argv))
                    raise RuntimeError(obs)
                return super().run(obs, argv, where, stdin, cwd, timeout)

        with tempfile.TemporaryDirectory(prefix="lend-qa-s02-") as tmp:
            col = collect_with_tools(DumpxmlFails(Path(tmp) / "case", CFG), tmp)
            with self.assertRaises(RuntimeError):
                host.s02(col)
        self.assertEqual(col.argvs[-3:], [["qvm-shutdown", "--wait", "gpu-off"],
                                          ["qvm-features", "--unset", "gpu-off", "virtio-gpu"],
                                          ["qvm-prefs", "--default", "gpu-off", "virt_mode"]])

    def test_s02_carries_on_when_a_command_of_its_inventory_times_out(self):
        class UnitListingTimesOut(Dom0Double):   # TEST DOUBLE: a unit listing times out, recorded as collect does
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if obs != "unsupported/units":
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                self.argvs.append(list(argv))
                self._record(obs, list(argv), where, None, b"", b"", (0, 0), (0, 0), error="TimeoutExpired()")
                return None

        with tempfile.TemporaryDirectory(prefix="lend-qa-s02-") as tmp:
            col = collect_with_tools(UnitListingTimesOut(Path(tmp) / "case", CFG), tmp)
            host.s02(col)
        self.assertIn(["qvm-prefs", "--default", "gpu-off", "virt_mode"], col.argvs)
        self.assertEqual(col.argvs[-1], list(DEFAULT_KERNEL_QUERY))

    def test_stock_control_shuts_its_qube_down_when_a_read_raises(self):
        class CmdlineFails(Dom0Double):   # TEST DOUBLE: the stock qube's first read loses its qrexec connection
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if obs == "stock/cmdline":
                    self.argvs.append(list(argv))
                    raise RuntimeError(obs)
                return super().run(obs, argv, where, stdin, cwd, timeout)

        with tempfile.TemporaryDirectory(prefix="lend-qa-s02-") as tmp:
            col = CmdlineFails(Path(tmp) / "case", CFG)
            with self.assertRaises(RuntimeError):
                host.stock_control(col)
        self.assertEqual(col.argvs[-1], ["qvm-shutdown", "--wait", "stock-a"])


class PublishedLayout(unittest.TestCase):
    def test_the_default_project_is_the_root_of_the_published_repository(self):
        # R6-R57 (qa round 6): in the public repository lend-qa lives at qa/lend-qa; without LEND_QA_PROJECT, S02's guest
        # inventory and S03's verify_native.py are read from that repository's root
        lend_qa = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "graphics-virtualization"
            shutil.copytree(lend_qa / "lendqa", repo / "qa/lend-qa/lendqa",
                            ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copy(lend_qa / "lend-qa", repo / "qa/lend-qa/lend-qa")
            for rel in ("qa/qubes/guest-inventory", "qa/kvm/remote/verify_native.py"):
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel).write_text("stand-in\n")
            probe = ("from lendqa.cases.s02 import GUEST_INVENTORY\n"
                     "from lendqa.cases.s03 import project_root\n"
                     "print(project_root(), (project_root() / GUEST_INVENTORY).is_file(),\n"
                     "      (project_root() / 'qa/kvm/remote/verify_native.py').is_file())\n")
            env = {k: v for k, v in os.environ.items() if k != "LEND_QA_PROJECT"}
            out = subprocess.run([sys.executable, "-c", probe], cwd=repo / "qa/lend-qa", env=env, capture_output=True,
                                 text=True, timeout=60)
        self.assertEqual((out.returncode, out.stdout), (0, f"{repo.resolve()} True True\n"), out.stderr[-300:])


if __name__ == "__main__":
    unittest.main()
