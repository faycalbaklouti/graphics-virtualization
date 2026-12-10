"""L6 (diag5): the third check state. Only a check that verdict.NOT_APPLICABLE lists may end not applicable, with its
listed reason; the report keeps it apart from the failed checks; a positive ends not applicable exactly where its
POSITIVE.json declares; ablate counts a check that stays not applicable on an ablated observation; and a round entry's
positive side names the state its check must end in. The verifiers here are TEST DOUBLES."""
import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import rounds  # noqa: E402
from lendqa import ablate, verdict  # noqa: E402
from lendqa.cases import VERIFIERS  # noqa: E402
from lendqa.raw import CaseData  # noqa: E402
from lendqa.verdict import NotApplicable, Report  # noqa: E402

POSITIVE = ROOT / "fixtures/positive/S01/basic"
REASON = "not applicable on a one-node host"


def load_check():
    loader = importlib.machinery.SourceFileLoader("lend_qa_check", str(ROOT / "check"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


def not_applicable(reason: str = REASON):
    def check():
        raise NotApplicable(reason)
    return check


def stays_not_applicable(data, rep, flags, expect):
    """TEST DOUBLE of a verifier whose one check ends not applicable whenever the candidate's uname record is there,
    whatever it holds"""
    def check():
        data.cmd("candidate/uname")
        raise NotApplicable(REASON)
    rep.check("careless-na", check)


class NotApplicableTests(unittest.TestCase):
    def test_not_applicable_only_where_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = Report("S05", CaseData(Path(tmp)))
            rep.check("move-distinct-nodes", not_applicable())
            rep.check("refault", not_applicable())
            rep.check("move-distinct-nodes", not_applicable("not applicable here"))
        self.assertEqual([c.get("state") for c in rep.checks], [verdict.NA, None, None])
        self.assertEqual([c["ok"] for c in rep.checks], [False, False, False])

    def test_report_keeps_not_applicable_apart(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = Report("S05", CaseData(Path(tmp)))
            rep.check("move-distinct-nodes", not_applicable())
            rep.check("refault", lambda: (True, "judged"))
            self.assertEqual(rep.finish(), 0)
            report = json.loads((Path(tmp) / "S05.json").read_text())
        self.assertEqual((report["verdict"], report["failed"], report["not_applicable"]),
                         ("PASS", [], ["move-distinct-nodes"]))

    def test_declared_not_applicable(self):
        report = {"not_applicable": ["move-distinct-nodes"]}
        self.assertIsNone(verdict.declared_not_applicable(report, ["move-distinct-nodes"]))
        self.assertIsNotNone(verdict.declared_not_applicable(report, []))
        self.assertIsNotNone(verdict.declared_not_applicable({"not_applicable": []}, ["move-distinct-nodes"]))

    def test_positive_must_end_not_applicable_as_declared(self):
        check = load_check()
        report = {"verdict": "PASS", "failed": [], "not_applicable": ["move-distinct-nodes"], "checks": []}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(check, "run_verify", lambda case, pos, work: (0, report, "")), \
                mock.patch.object(check, "leaks", lambda path: []):
            pos = Path(tmp) / "one-node"
            pos.mkdir()
            undeclared = check.judge_positive("S05", pos, Path(tmp))[0]
            (pos / "POSITIVE.json").write_text(json.dumps({"not_applicable": ["move-distinct-nodes"]}))
            declared = check.judge_positive("S05", pos, Path(tmp))[0]
        self.assertEqual((undeclared, declared), (False, True))

    def test_check_staying_not_applicable_is_reported(self):
        allowed = {("S01", "careless-na"): REASON}
        with mock.patch.dict(VERIFIERS, {"S01": stays_not_applicable}), \
                mock.patch.object(verdict, "NOT_APPLICABLE", allowed), \
                mock.patch.object(ablate, "exemptions", lambda case: {}):
            _, problems = ablate.ablate([("S01", POSITIVE)], 1)
        self.assertEqual([p for p in problems if "does not pass" in p], [])
        self.assertIn("S01/basic careless-na passes candidate/uname error (n/a)", problems)

    def test_positive_entry_state(self):
        na_report = {"verdict": "PASS", "failed": [], "not_applicable": ["move-distinct-nodes"]}
        pass_report = {"verdict": "PASS", "failed": [], "not_applicable": []}
        self.assertTrue(rounds.positive_new({"check": "move-distinct-nodes", "state": "n/a"}, 0, na_report)[0])
        self.assertFalse(rounds.positive_new({"check": "move-distinct-nodes", "state": "n/a"}, 0, pass_report)[0])
        self.assertFalse(rounds.positive_new({"check": "move-distinct-nodes"}, 0, na_report)[0])
        self.assertTrue(rounds.positive_new({"check": "move-distinct-nodes"}, 0, pass_report)[0])
