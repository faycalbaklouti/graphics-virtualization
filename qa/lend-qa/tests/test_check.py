"""check's own copies: mutant trees and verifier fixture copies made of hard links to the files they copy. Not
hardware."""
import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import select
import signal
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load_check():
    loader = importlib.machinery.SourceFileLoader("lend_qa_check_links", str(ROOT / "check"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


def stats(root: Path) -> dict:
    return {p.relative_to(root): (s.st_ino, s.st_size, s.st_mtime_ns, s.st_mode)
            for p in root.rglob("*") if p.is_file() for s in [p.stat()]}


class LinkedCopyTests(unittest.TestCase):
    def test_mutant_tree_leaves_the_tree_it_links_untouched(self):
        check = load_check()
        with tempfile.TemporaryDirectory() as src, tempfile.TemporaryDirectory() as t, \
                mock.patch.object(check, "ROOT", Path(src)):
            (Path(src) / "lendqa").mkdir()
            (Path(src) / "lendqa/a.py").write_text("x = 1\n")
            (Path(src) / "lendqa/b.py").write_text("y = 2\n")
            copy = check.mutant_tree({"file": "lendqa/a.py", "from": "x = 1", "to": "x = 3"}, Path(t))
            self.assertEqual((Path(src) / "lendqa/a.py").read_text(), "x = 1\n")
            self.assertEqual((copy / "lendqa/a.py").read_text(), "x = 3\n")
            self.assertEqual((copy / "lendqa/b.py").stat().st_ino, (Path(src) / "lendqa/b.py").stat().st_ino)

    def test_verify_of_a_linked_fixture_leaves_the_fixture_untouched(self):
        check = load_check()
        src = ROOT / "fixtures/positive/S08/basic"
        before = stats(src)
        with tempfile.TemporaryDirectory() as t:
            rc, report, _ = check.run_verify("S08", src, Path(t))
        self.assertEqual((rc, report and report["verdict"]), (0, "PASS"))
        self.assertEqual(stats(src), before)


class MutantRunnerTests(unittest.TestCase):
    """The mutant runner judges an ablation-caught mutant on its caught_by cell's positive alone, and a catcher that
    runs too long fails its own mutant instead of ending the run"""

    @staticmethod
    def tiny_mutant(src: Path, **fields) -> dict:
        (src / "lendqa").mkdir()
        (src / "lendqa/a.py").write_text("x = 1\n")
        return {"id": "tiny", "file": "lendqa/a.py", "what": "a tiny mutant", "from": "x = 1", "to": "x = 3", **fields}

    def test_a_catcher_that_runs_too_long_fails_its_mutant_alone(self):
        check = load_check()
        slow = subprocess.TimeoutExpired(["check", "verifier"], 3600)
        with tempfile.TemporaryDirectory() as src, mock.patch.object(check, "ROOT", Path(src)), \
                mock.patch.object(check, "check_cmd", side_effect=slow):
            ok, line = check.mutant_one(self.tiny_mutant(Path(src), caught_by="negative S08-tiny"), Path(src) / "fixtures")
        self.assertFalse(ok)
        self.assertEqual(line, "FAIL mutant tiny (lendqa/a.py: a tiny mutant): its catcher ran longer than 3600 s; "
                               "expected negative S08-tiny")

    def test_an_ablation_caught_mutant_is_judged_on_its_cells_positive_alone(self):
        check = load_check()
        calls = []

        def run(argv, **kwargs):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 1, "", "")
        with tempfile.TemporaryDirectory() as src, mock.patch.object(check, "ROOT", Path(src)), \
                mock.patch.object(check, "run_catcher", side_effect=run):
            check.mutant_one(self.tiny_mutant(Path(src), via="ablate",
                                              caught_by="ablate S10/basic workers-gone borrower-death/units empty"),
                             Path(src) / "fixtures")
        self.assertEqual(len(calls), 1)
        at = calls[0].index("--case")
        self.assertEqual(calls[0][at:at + 4], ["--case", "S10", "--positive", "basic"])

    def test_ablate_with_a_positive_judges_that_positive_of_the_case_alone(self):
        check = load_check()
        judged = []
        fake = types.SimpleNamespace(ablate=lambda positives, workers: judged.extend(positives) or ([], []),
                                     write_matrix=lambda path, rows: None)
        with tempfile.TemporaryDirectory() as fixtures, mock.patch.dict(os.environ), \
                mock.patch.dict(sys.modules, {"lendqa": types.SimpleNamespace(ablate=fake)}):
            for name in ("basic", "other"):
                (Path(fixtures) / "positive/S10" / name).mkdir(parents=True)
            check.ablate(argparse.Namespace(case="S10", positive="basic", fixtures=fixtures, matrix=None))
        self.assertEqual([(case, p.name) for case, p in judged], [("S10", "basic")])

    def test_a_malformed_ablation_cell_fails_its_mutant_alone(self):
        check = load_check()
        with tempfile.TemporaryDirectory() as src, mock.patch.object(check, "ROOT", Path(src)), \
                mock.patch.object(check, "run_catcher") as run:
            ok, line = check.mutant_one(self.tiny_mutant(Path(src), via="ablate", caught_by="ablate S10 workers-gone"),
                                        Path(src) / "fixtures")
        self.assertEqual((ok, run.call_count), (False, 0))
        self.assertEqual(line, "FAIL mutant tiny (lendqa/a.py: a tiny mutant): its caught_by 'ablate S10 workers-gone' is "
                               "no ablation cell (ablate <case>/<positive> <check> <observation> <variant>)")

    #: a catcher that starts a long-lived child holding the write end of the test's pipe (fd argv[1]), writes the
    #: child's pid into fd argv[2], and waits; the child keeps no other file of the catcher's open
    FORKS = ("import os, subprocess, sys, time\n"
             "w, pw = int(sys.argv[1]), int(sys.argv[2])\n"
             "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'], pass_fds=(w,),\n"
             "                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
             "os.write(pw, str(child.pid).encode())\n"
             "os.close(pw)\n"
             "time.sleep(300)\n")

    def test_a_catcher_that_runs_too_long_leaves_no_process_behind(self):
        # R6-R95: the catcher's timeout expires once its child runs, never before: the first communicate() of this Popen
        # reads the child's pid from the catcher, then raises TimeoutExpired, and run_catcher's own handling follows.
        # The read end of the test's pipe sees end of file only once every holder of its write end is gone: the
        # catcher and its child
        check = load_check()
        r, w = os.pipe()
        pr, pw = os.pipe()
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, pr)
        child = []

        class ExpiresOnceTheChildRuns(subprocess.Popen):
            def communicate(self, input=None, timeout=None):
                if child:
                    return super().communicate(input, timeout)
                os.close(w)
                os.close(pw)
                ready, _, _ = select.select([pr], [], [], 60)
                child.append(int(os.read(pr, 32) or b"0") if ready else 0)
                raise subprocess.TimeoutExpired(self.args, timeout)
        with mock.patch.object(check.subprocess, "Popen", ExpiresOnceTheChildRuns), \
                self.assertRaises(subprocess.TimeoutExpired):
            check.run_catcher([sys.executable, "-c", self.FORKS, str(w), str(pw)], timeout=3600, pass_fds=(w, pw))
        self.assertNotEqual(child, [0], "the catcher never started its child")
        readable, _, _ = select.select([r], [], [], 30)
        if not readable:   # the child still holds the pipe, so its pid is still that child's
            os.kill(child[0], signal.SIGKILL)
        self.assertEqual(readable, [r])
        self.assertEqual(os.read(r, 1), b"")

    def test_a_stale_exemption_counts_only_in_a_run_over_every_positive(self):
        check = load_check()
        problems = ["S10: stale exemption a b c", "S10/basic workers-gone passes borrower-death/units empty (pass)"]
        fake = types.SimpleNamespace(ablate=lambda positives, workers: ([("S10", "basic", "c", "o", "empty", "", "fail", "")],
                                                                        list(problems)),
                                     write_matrix=lambda path, rows: None)
        printed = {}
        with tempfile.TemporaryDirectory() as fixtures, mock.patch.dict(os.environ), \
                mock.patch.dict(sys.modules, {"lendqa": types.SimpleNamespace(ablate=fake)}):
            (Path(fixtures) / "positive/S10/basic").mkdir(parents=True)
            for positive in (None, "basic"):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    check.ablate(argparse.Namespace(case="S10", positive=positive, fixtures=fixtures, matrix=None))
                printed[positive] = out.getvalue()
        self.assertIn("S10: stale exemption a b c", printed[None])
        self.assertNotIn("stale exemption", printed["basic"])
        self.assertIn("workers-gone passes", printed["basic"])


    def test_a_unit_test_whose_status_line_a_warning_broke_still_counts(self):
        # a warning printed during the test splits its status line in two; the summary block still names the test, for
        # a failure and for an error alike
        check = load_check()
        for flavour in ("FAIL", "ERROR"):
            stderr = ("test_ok (test_m.C.test_ok) ... ok\n"
                      "test_named (test_m.C.test_named) ... /usr/lib/python3/subprocess.py:1127: ResourceWarning: "
                      "subprocess 7 is still running\n"
                      "  ResourceWarning: Enable tracemalloc to get the object allocation traceback\n"
                      f"{flavour}\n\n"
                      "======================================================================\n"
                      f"{flavour}: test_named (test_m.C.test_named)\n"
                      "----------------------------------------------------------------------\n"
                      "AssertionError: SystemExit not raised\n\n"
                      "Ran 2 tests in 0.010s\n\nFAILED (failures=1)\n")
            with self.subTest(flavour=flavour), tempfile.TemporaryDirectory() as src, \
                    mock.patch.object(check, "ROOT", Path(src)), \
                    mock.patch.object(check, "unit_cmd", return_value=subprocess.CompletedProcess([], 1, "", stderr)):
                ok, line = check.mutant_one(self.tiny_mutant(Path(src), via="unit", caught_by="unit test_named"),
                                            Path(src) / "fixtures")
                self.assertTrue(ok, line)

    def test_a_stray_fail_line_outside_the_summary_credits_no_test(self):
        # R6-R100: only the line right after unittest's 70-'=' separator names a failed test; a line that merely starts
        # "FAIL: test_named (" elsewhere, logged during the run or inside another test's message, credits nothing
        check = load_check()
        summary = ("=" * 70 + "\nFAIL: test_other (test_m.C.test_other)\n" + "-" * 70 + "\n"
                   "AssertionError: unittest printed:\n{inside}\n\nRan 2 tests in 0.010s\n\nFAILED (failures=1)\n")
        stray = "FAIL: test_named (test_m.C.test_named)"
        for where, stderr in (("logged during the run", "test_named (test_m.C.test_named) ... ok\n"
                                                         f"test_other (test_m.C.test_other) ... \n{stray}\nFAIL\n\n"
                                                         + summary.format(inside="something else")),
                              ("inside another test's message", "test_named (test_m.C.test_named) ... ok\n"
                                                                "test_other (test_m.C.test_other) ... FAIL\n\n"
                                                                + summary.format(inside=stray))):
            with self.subTest(where=where), tempfile.TemporaryDirectory() as src, \
                    mock.patch.object(check, "ROOT", Path(src)), \
                    mock.patch.object(check, "unit_cmd", return_value=subprocess.CompletedProcess([], 1, "", stderr)):
                ok, line = check.mutant_one(self.tiny_mutant(Path(src), via="unit", caught_by="unit test_named"),
                                            Path(src) / "fixtures")
                self.assertFalse(ok, line)

    def test_a_colour_forcing_environment_still_parses(self):
        # R6-R100: unit_cmd runs unittest with colour off. Python 3.14 colours the summary headers when the caller sets
        # FORCE_COLOR or PYTHON_COLORS=1, and UNIT_FAILED then reads nothing. The suite below colours its headers by the
        # same rule (PYTHON_COLORS, then NO_COLOR, then FORCE_COLOR), so the test holds whether or not the Python that
        # runs it colours unittest's output
        check = load_check()
        suite = "\n".join((
            "import os",
            "import unittest",
            "",
            "env = os.environ",
            "if env.get('PYTHON_COLORS') == '1' or (env.get('PYTHON_COLORS') != '0' and not env.get('NO_COLOR')",
            "                                      and env.get('FORCE_COLOR')):",
            "    def coloured(self, flavour, errors):",
            "        for test, err in errors:",
            "            self.stream.writeln(self.separator1)",
            "            self.stream.writeln(f'\\x1b[31m{flavour}\\x1b[0m\\x1b[1;31m: {self.getDescription(test)}\\x1b[0m')",
            "            self.stream.writeln(self.separator2)",
            "            self.stream.writeln(str(err))",
            "    unittest.TextTestResult.printErrorList = coloured",
            "",
            "",
            "class C(unittest.TestCase):",
            "    def test_named(self):",
            "        self.fail('caught')",
            ""))
        with tempfile.TemporaryDirectory() as src, mock.patch.dict(os.environ, {"FORCE_COLOR": "1", "PYTHON_COLORS": "1"}):
            (Path(src) / "tests").mkdir()
            (Path(src) / "tests/test_m.py").write_text(suite)
            proc = check.unit_cmd(Path(src))
        self.assertEqual([m[1] for m in check.UNIT_FAILED.finditer(proc.stderr)], ["test_named"], proc.stderr[-300:])


class SwapTests(unittest.TestCase):
    """A swap runs the verifier on the swapped negative's own case, and a verifier that runs too long fails that swap
    alone"""

    @staticmethod
    def fixtures(root: Path, case: str = "S10") -> Path:
        (root / f"positive/{case}/basic").mkdir(parents=True)
        (root / f"positive/{case}/basic/record.txt").write_text("positive\n")
        neg = root / f"negative/{case}-tiny"
        neg.mkdir(parents=True)
        (neg / "record.txt").write_text("negative\n")
        (neg / "NEGATIVE.json").write_text(json.dumps({"case": case, "twin": f"positive/{case}/basic", "defect": "tiny",
                                                       "must_fail": ["x"], "changed": "record.txt"}))
        return neg

    def test_each_swap_runs_the_verifier_on_its_own_case(self):
        # R6-R98: a verifier double that names the positive of the case it was asked about, so a swap that asks about
        # another case finds no line naming its twin
        check = load_check()

        def verifier(root, fixtures, case=None):
            return subprocess.CompletedProcess([], 1, f"FAIL positive {case}/basic: verifier {case} exit 1\n", "")
        for case in ("S05", "S12"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as t, \
                    mock.patch.object(check, "check_cmd", side_effect=verifier):
                ok, line = check.swap_one(Path(t), self.fixtures(Path(t), case))
                self.assertTrue(ok, line)

    def test_a_swap_whose_negative_names_no_case_fails_alone(self):
        # R6-R98: a missing, empty or null case fails that swap with a named line, and no verifier runs
        check = load_check()
        for shape in ("missing", "", None):
            with self.subTest(case=shape), tempfile.TemporaryDirectory() as t, mock.patch.object(check, "check_cmd") as run:
                neg = self.fixtures(Path(t))
                meta = json.loads((neg / "NEGATIVE.json").read_text())
                if shape == "missing":
                    del meta["case"]
                else:
                    meta["case"] = shape
                (neg / "NEGATIVE.json").write_text(json.dumps(meta))
                ok, line = check.swap_one(Path(t), neg)
                self.assertEqual((ok, run.call_count), (False, 0))
                named = None if shape == "missing" else shape
                self.assertEqual(line, f"FAIL swap S10-tiny: its NEGATIVE.json names no case of S01-S12 ({named!r})")

    def test_a_swap_runs_the_verifier_on_the_negatives_case(self):
        check = load_check()
        seen = []

        def verifier(root, fixtures, case=None):
            seen.append((case, (fixtures / "positive/S10/basic/record.txt").read_text()))
            return subprocess.CompletedProcess([], 1, "FAIL positive S10/basic: verifier S10 exit 1\n", "")
        with tempfile.TemporaryDirectory() as t, mock.patch.object(check, "check_cmd", side_effect=verifier):
            ok, line = check.swap_one(Path(t), self.fixtures(Path(t)))
        self.assertEqual(seen, [("S10", "negative\n")])
        self.assertTrue(ok, line)

    def test_a_swap_whose_verifier_runs_too_long_fails_alone(self):
        check = load_check()
        slow = subprocess.TimeoutExpired(["check", "verifier"], 3600)
        with tempfile.TemporaryDirectory() as t, mock.patch.object(check, "check_cmd", side_effect=slow):
            ok, line = check.swap_one(Path(t), self.fixtures(Path(t)))
        self.assertEqual((ok, line), (False, "FAIL swap S10-tiny -> positive/S10/basic: its verifier ran longer than 3600 s"))


if __name__ == "__main__":
    unittest.main()
