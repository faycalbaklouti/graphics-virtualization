"""./check contract against stand-in trees (tests/contract_trees.py, test doubles): only matching trees pass."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests import contract, contract_trees  # noqa: E402


def run(variant: str, **kw) -> tuple[int, str]:
    with tempfile.TemporaryDirectory(prefix="lend-qa-contract-") as t:
        xen, linux = contract_trees.build(Path(t), variant)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = contract.compare(xen, linux, **kw)
    return rc, out.getvalue()


class ContractTest(unittest.TestCase):
    def assert_fails(self, variant: str, problem: str) -> None:
        rc, out = run(variant)
        self.assertEqual(rc, 1, out)
        self.assertIn(problem, out)

    def test_matching_trees_pass(self):
        rc, out = run("match")
        self.assertEqual(rc, 0, out)
        self.assertIn("CONTRACT PASS", out)

    def test_no_trees_fail(self):
        self.assert_fails("no-trees", "MISSING xen: no --xen-tree given")

    def test_spec_only_passes_without_trees(self):
        rc, out = run("no-trees", spec_only=True)
        self.assertEqual(rc, 0, out)

    def test_missing_branch_fails(self):
        self.assert_fails("no-lending-branch", "has no branch lending")

    def test_missing_trace_header_fails(self):
        self.assert_fails("no-trace-header", "has no include/trace/events/xen_privcmd.h")

    def test_missing_uapi_fails(self):
        self.assert_fails("no-uapi", "MISSING uapi")

    def test_extra_privcmd_event_fails(self):
        self.assert_fails("extra-event", "EXTRA privcmd_lend_extra")

    def test_extra_xen_event_fails(self):
        self.assert_fails("xen-extra-event", "EXTRA TRC_MEM_LEND_EXTRA")

    def test_narrowed_payload_fails(self):
        self.assert_fails("payload-narrowed", "DIFFERS payload FAULT")

    def test_resolve_without_reason_fails(self):
        self.assert_fails("resolve-without-reason", "DIFFERS privcmd_lend_resolve")

    def assert_passes(self, variant: str) -> None:
        rc, out = run(variant)
        self.assertEqual(rc, 0, out)

    def test_split_printk_matches(self):
        self.assert_passes("printk-split")

    def test_split_printk_extra_field_fails(self):
        self.assert_fails("printk-split-extra", "DIFFERS privcmd_lend_resolve")

    def test_define_event_takes_class_format(self):
        self.assert_passes("define-event")

    def test_define_event_class_without_reason_fails(self):
        self.assert_fails("define-event-class", "DIFFERS privcmd_lend_resolve")

    def test_untimed_trace_site_fails(self):
        self.assert_fails("trace-untimed-site", "DIFFERS payload FAULT")

    def test_trace_xd_narrowed_fails(self):
        self.assert_fails("trace-xd-narrowed", "DIFFERS payload CLOSE")

    def test_trace_xd_same_words_pass(self):
        self.assert_passes("trace-xd-same")

    def test_trace_buffer_site_fails(self):
        self.assert_fails("trace-buffer-site", "DIFFERS payload MAP")

    def test_literals_and_comments_never_close_a_call(self):
        text = 'f(a, ")", /* ) */ g(b, c), \'(\') tail'
        self.assertEqual(contract.call_args(text, "f"), [("f", ["a", '")"', "g(b, c)", "'('"])])


if __name__ == "__main__":
    unittest.main()
