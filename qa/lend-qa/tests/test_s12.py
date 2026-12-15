"""S12 identical-bases on copies of the S12 fixtures, the regression report's extra controls on records written here
(PLAN.md A30), run-tests' failure lines, and the suite-inputs record that collect takes of a scratch git checkout (V6).
Not hardware."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POSITIVE = ROOT / "fixtures/positive/S12/basic"
REVISION = "d5ebc231022834d7284e49d01b135507cbc72780"
NOT_RUN = "not run (non-blocking, GOAL host-mapping update)"
NO_COMMAND = "the context configures no 'attachlab_cmd_disposable_control' for this stage"
sys.path.insert(0, str(ROOT))

from lendqa import regress  # noqa: E402
from lendqa.cases import s12  # noqa: E402
from lendqa.collect import Collector, now  # noqa: E402
from lendqa.collectors import host  # noqa: E402
from lendqa.raw import CaseData  # noqa: E402
from lendqa.verdict import Report  # noqa: E402


def report(src: Path, change=None) -> dict:
    """S12.json of `lend-qa S12 verify` on a copy of the fixture `src`, after change(<the copy's private/>)"""
    with tempfile.TemporaryDirectory(prefix="lend-qa-s12-") as tmp:
        case = Path(tmp) / "S12"
        shutil.copytree(src, case, ignore=shutil.ignore_patterns("NEGATIVE.json"))
        if change:
            change(case / "private")
        salt = Path(tmp) / "salt"
        salt.write_bytes(b"lend-qa unit test salt")
        salt.chmod(0o600)
        subprocess.run([sys.executable, str(ROOT / "lend-qa"), "S12", "verify", str(case)], capture_output=True,
                       env={**os.environ, "LEND_QA_SALT_FILE": str(salt)}, timeout=300)
        return json.loads((case / "S12.json").read_text())


def failed_checks(project: str) -> list[str]:
    """S12/basic with `project` as both stages' project-rev and as the revision their suite-inputs records list"""
    def change(private: Path) -> None:
        for stage in s12.STAGES:
            (private / stage / "project-rev.stdout").write_text(project + "\n")
            listing = private / stage / "suite-inputs.cmd.json"
            record = json.loads(listing.read_text())
            record["argv"][5] = project   # git -C <checkout> ls-tree -r <revision> -- <roots>
            listing.write_text(json.dumps(record) + "\n")
    return report(POSITIVE, change)["failed"]


class IdenticalBases(unittest.TestCase):
    def test_identical_bases_needs_a_revision(self):
        for project in ("", "HEAD", REVISION[:8], REVISION.upper()):
            self.assertIn("identical-bases", failed_checks(project), f"project-rev printed {project!r} in both stages")
        self.assertNotIn("identical-bases", failed_checks(REVISION))

    def test_identical_bases_names_the_item_and_the_path(self):
        checks = report(ROOT / "fixtures/negative/S12-input-differs")["checks"]
        detail = next(check["detail"] for check in checks if check["id"] == "identical-bases")
        self.assertIn("frontend-cargo-test: components/xen-events/0003-mmio-Ignore-queue-registers-of-a-queue-that-does-not.patch ",
                      detail)

    def test_every_required_item_names_its_inputs(self):
        self.assertEqual([item.name for item in regress.ITEMS if item.blocking and not item.inputs], [])

    def test_a_context_may_name_the_frontend_items_inputs(self):
        # r10 (COMPAT H5): the frontend port's series lives elsewhere; a context without the key is r9's
        port = ["components/transport-lending/qubes-sync/", "components/virtgpu-host/*.patch"]
        for item in regress.ITEMS:
            want = tuple(port) if item.name in ("frontend-cargo-test", "frontend-lint") else item.inputs
            self.assertEqual(regress.inputs(item, {"frontend_inputs": port}), want, item.name)
            self.assertEqual(regress.inputs(item, {}), item.inputs, item.name)
        self.assertIn("components/transport-lending/qubes-sync/", regress.input_roots({"frontend_inputs": port}))
        self.assertNotIn("components/xen-events/", regress.input_roots({"frontend_inputs": port}))
        self.assertIn("components/xen-events/", regress.input_roots({}))
        cargo = next(item for item in regress.ITEMS if item.name == "frontend-cargo-test")
        for given in ([], "components/transport-lending/qubes-sync/", ["/srv/project/components"], [""]):
            with self.subTest(given=given), self.assertRaises(ValueError):
                regress.inputs(cargo, {"frontend_inputs": given})


class RunTestsOutput(unittest.TestCase):
    def test_run_tests_failures_are_named(self):
        item = next(item for item in regress.ITEMS if item.name == "core-admin-cases")
        out = ("qubes.tests.vm.dispvm/TC_00_DispVM/test_010_create_direct ... ok\n"
               "qubes.tests.vm.dispvm/TC_00_DispVM/test_011_create_direct_generate_name ... FAIL\n"
               "qubes.tests.ext_virtgpu/TC_00_VirtGPU/test_012_not_opted_in ... ERROR (KeyError: 'virtio-gpu')\n"
               "test_000_from_appvm (qubes.tests.vm.dispvm.TC_00_DispVM.test_000_from_appvm) ... ERROR\n\n"
               + "-" * 70 + "\nRan 4 tests in 0.512s\n\nFAILED (failures=1, errors=2)\n")
        self.assertEqual(regress.parse(item, 1, out).failures, [
            "qubes.tests.vm.dispvm/TC_00_DispVM/test_011_create_direct_generate_name",
            "qubes.tests.ext_virtgpu/TC_00_VirtGPU/test_012_not_opted_in",
            "test_000_from_appvm (qubes.tests.vm.dispvm.TC_00_DispVM.test_000_from_appvm)"])


class GitDouble(Collector):
    """TEST DOUBLE of S12's collector on a scratch git checkout: git runs, every item's command is recorded unrun"""

    def __init__(self, root: Path, cfg: dict):
        self.case, self.flags, self.context, self.cfg = "S12", {}, {}, cfg
        self.dir, self.private = root, root / "private"
        self.private.mkdir(parents=True)

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=60):
        if argv[0] == "git":
            return super().run(obs, argv, where, stdin, cwd, timeout)
        self._record(obs, argv, where, None, b"", b"", now(), now(), error="not run by this test")
        return None


class SuiteInputs(unittest.TestCase):
    def test_collect_lists_the_input_roots_at_each_stages_revision(self):
        with tempfile.TemporaryDirectory(prefix="lend-qa-s12-") as tmp:
            repo = Path(tmp) / "project"
            for rel in ("components/xen-events/0001-a.patch", "components/xen-events/README.md", "docs/notes.md",
                        "qa/render/Makefile"):
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel).write_text(rel + "\n")
            git = ["git", "-C", str(repo), "-c", "user.name=lend-qa", "-c", "user.email=lend-qa@invalid", "-c",
                   "commit.gpgsign=false"]
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run([*git, "add", "."], check=True)
            subprocess.run([*git, "commit", "-q", "-m", "inputs"], check=True)
            rev = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
            col = GitDouble(Path(tmp) / "case", {"stages": {stage: {"project": str(repo), "work": tmp} for stage in s12.STAGES}})
            host.s12(col)
            for stage in s12.STAGES:
                record = json.loads((col.private / stage / "suite-inputs.cmd.json").read_text())
                listed = (col.private / stage / "suite-inputs.stdout").read_text().splitlines()
                self.assertEqual(record["argv"], ["git", "-C", str(repo), "ls-tree", "-r", rev, "--", *regress.input_roots({})])
                self.assertEqual((record["where"], record["rc"]), ("build-host", 0))
                self.assertEqual([line.split("\t")[1] for line in listed],
                                 ["components/xen-events/0001-a.patch", "components/xen-events/README.md", "qa/render/Makefile"])

    def test_collect_lists_the_contexts_own_frontend_inputs(self):
        # r10 (COMPAT H5): a context that names the frontend items' inputs gets them listed, r9's series no longer
        with tempfile.TemporaryDirectory(prefix="lend-qa-s12-") as tmp:
            repo = Path(tmp) / "project"
            for rel in ("components/transport-lending/qubes-sync/frontend/0001-a.patch", "components/xen-events/0001-a.patch",
                        "qa/render/Makefile"):
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel).write_text(rel + "\n")
            git = ["git", "-C", str(repo), "-c", "user.name=lend-qa", "-c", "user.email=lend-qa@invalid", "-c",
                   "commit.gpgsign=false"]
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run([*git, "add", "."], check=True)
            subprocess.run([*git, "commit", "-q", "-m", "inputs"], check=True)
            cfg = {"frontend_inputs": ["components/transport-lending/qubes-sync/"],
                   "stages": {stage: {"project": str(repo), "work": tmp} for stage in s12.STAGES}}
            col = GitDouble(Path(tmp) / "case", cfg)
            host.s12(col)
            listed = (col.private / "final/suite-inputs.stdout").read_text().splitlines()
            self.assertEqual([line.split("\t")[1] for line in listed],
                             ["components/transport-lending/qubes-sync/frontend/0001-a.patch", "qa/render/Makefile"])
            with self.assertRaises(SystemExit):
                host.s12(GitDouble(Path(tmp) / "bad", {**cfg, "frontend_inputs": "components/"}))



def record(private: Path, obs: str, rc: int | None, error: str | None = None) -> None:
    rec = {"argv": ["sh", "-c", "attachlab harness"], "where": "attachlab", "rc": rc,
           "t0_mono_ns": 0, "t1_mono_ns": 1, "t0_real_ns": 0, "t1_real_ns": 1}
    if error:
        rec["error"] = error
    (private / obs).parent.mkdir(parents=True, exist_ok=True)
    (private / f"{obs}.cmd.json").write_text(json.dumps(rec) + "\n")
    for stream in ("stdout", "stderr"):
        (private / f"{obs}.{stream}").write_text("")


class ExtraControls(unittest.TestCase):
    def test_attachlab_reported_as_extra_control(self):
        absent, red = [item for item in regress.ITEMS if not item.blocking][:2]
        required = next(item for item in regress.ITEMS if item.blocking)
        with tempfile.TemporaryDirectory(prefix="lend-qa-s12-") as tmp:
            record(Path(tmp) / "private", f"final/{absent.name}", None, NO_COMMAND)
            record(Path(tmp) / "private", f"final/{red.name}", 1)
            data = CaseData(Path(tmp))
            rep = Report("S12", data)
            s12.verify(data, rep, {}, {})
            table = json.loads(rep.published["regression.json"])
        self.assertEqual([table[i.name].get("role") for i in (absent, red, required)], ["extra control", "extra control", "required"])
        self.assertEqual(table[absent.name]["baseline"], {"not run": "no record", "status": NOT_RUN})
        self.assertEqual(table[absent.name]["final"], {"not run": NO_COMMAND, "status": NOT_RUN})
        self.assertIs(table[red.name]["final"].get("passed"), False)
        self.assertEqual(table[required.name]["final"], {"not run": "no record"})


if __name__ == "__main__":
    unittest.main()
