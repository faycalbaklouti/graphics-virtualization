"""S10's XID reuse part on copies of its positives: on the R4.3 target, whose context declares the part not applicable
(PLAN.md A33), the part's checks give the declaration's text; judged on the imported record r19-staging (A34), the
verdict line names the record and says it was collected outside lend-qa."""
import contextlib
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
from lendqa import xentrace  # noqa: E402
from lendqa.cases import s10  # noqa: E402
from lendqa.cli import verify  # noqa: E402
from lendqa.verdict import S10_IMPORT_UNJUDGED  # noqa: E402

FIXTURES = ROOT / "fixtures/positive/S10"
PART = ("stale-handle-rejected", "reuse-domid-held", "reuse-same-xid", "new-incarnation-intact")
NA_REASON = "not applicable on R4.3 (Qubes patch 1011 never reuses domids)"
#: the checks whose sub-runs include the reuse part's while the run's context declares nothing (A33)
REUSE_SCOPED = ("back-to-baseline", "borrower-window-probe-only", "privcmd-counters", "workers-gone")


def judged(positive: str, flags: dict | None = None, missing: str | None = None, edit=None) -> tuple[dict, str]:
    """verify's S10.json and printed lines on a copy of a positive (with other invocation flags, without one of
    its files, after `edit` changed the copy)"""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "S10"
        shutil.copytree(FIXTURES / positive, work)
        if flags is not None:
            invocation = work / "invocation.json"
            invocation.write_text(json.dumps({**json.loads(invocation.read_text()), "flags": flags}))
        if missing is not None:
            (work / missing).unlink()
        if edit is not None:
            edit(work)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            verify("S10", work)
        return json.loads((work / "S10.json").read_text()), out.getvalue()


class ReuseOnTarget(unittest.TestCase):
    def test_reuse_part_reads_not_applicable(self):
        report, printed = judged("reuse-not-applicable")
        part = {c["id"]: (c.get("state"), c["detail"]) for c in report["checks"] if c["id"] in PART}
        self.assertEqual((part, report["verdict"], sorted(report["not_applicable"])),
                         ({check: ("n/a", NA_REASON) for check in PART}, "PASS", sorted(PART)))
        self.assertIn(f"N/A S10 xid-reuse: {NA_REASON}", printed.splitlines())


class ImportedReuseRecord(unittest.TestCase):
    def test_imported_record_is_named_on_the_verdict_line(self):
        report, printed = judged("import-r19-staging")
        unjudged = report["not_applicable"]
        self.assertEqual(sorted(unjudged), sorted(S10_IMPORT_UNJUDGED))   # R6-R11: never a full S10 PASS
        self.assertIn(f"VERDICT S10 PASS failed=- not-applicable={','.join(unjudged)} imported record r19-staging "
                      "(out/SHA256SUMS sha256 5ef781e4ed43556f45110f3e2ec7f08a55312b401bc35de32061864ff5b88ea8): S10's "
                      "XID reuse part only, on lending handles (lend file descriptors, windows and slots), collected "
                      "outside lend-qa; S10's teardown races are judged on the target run", printed.splitlines())
        self.assertIn("INFO S10 restricted privcmd descriptor, information only: steps.jsonl line 66: rc=0 frame_err=-22; "
                      "steps.jsonl line 86: rc=0 frame_err=-22", printed.splitlines())


class WorkersScope(unittest.TestCase):
    def test_workers_gone_fails_with_no_stopped_instance_in_scope(self):
        # R6-R69: as collect lists them for the close race alone, its end listings name only the units of its borrower,
        # so workers-gone has only C6's rule left to fail it (r6-c6-empty-scope)
        def close_alone(work: Path) -> None:
            xid = (work / "private/close/window-xid.stdout").read_text().strip()
            for path in sorted((work / "private/end").glob("domain-units-*.cmd.json")):
                rec = json.loads(path.read_text())
                rec["argv"] = [a for a in rec["argv"] if not a.startswith("*@")] + [f"*@{xid}.service"]
                path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
        report, _ = judged("basic", flags={"race": "close", "reuse_xid": False}, edit=close_alone)
        self.assertEqual([c["ok"] for c in report["checks"] if c["id"] == "workers-gone"], [False])


class RunContext(unittest.TestCase):
    def test_reuse_scoped_checks_fail_without_the_runs_context(self):
        report, _ = judged("basic", missing="private/context.json")
        self.assertEqual(sorted((c["id"], c["ok"]) for c in report["checks"] if c["id"] in REUSE_SCOPED),
                         sorted((check, False) for check in REUSE_SCOPED))


class SettledBaselines(unittest.TestCase):
    def failed(self, negative: str) -> list[str]:
        """R6-R18 (qa round 6): verify's failed checks on a copy of a generated negative"""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "S10"
            shutil.copytree(ROOT / "fixtures/negative" / negative, work, ignore=shutil.ignore_patterns("NEGATIVE.json"))
            with contextlib.redirect_stdout(io.StringIO()):
                verify("S10", work)
            return json.loads((work / "S10.json").read_text())["failed"]

    def test_refcnt_read_with_the_lender_fails_back_to_baseline(self):
        self.assertIn("back-to-baseline", self.failed("S10-lender-death-refcnt-with-lender"))

    def test_refcnt_read_before_free_memory_settled_fails_back_to_baseline(self):
        # refcnt-after after R6-R69's end polls, before the lender-death part's free memory came back: R6-R18 alone
        self.assertIn("back-to-baseline", self.failed("S10-lender-death-free-memory-back-after-refcnt"))

    def test_lender_running_before_collect_started_it_fails_back_to_baseline(self):
        self.assertIn("back-to-baseline", self.failed("S10-lender-death-lender-running-before"))

    def test_free_memory_read_with_the_lender_fails(self):
        self.assertIn("lender-death-free-memory", self.failed("S10-lender-death-free-memory-with-lender"))

    def test_lent_window_leak_fails_free_memory(self):
        self.assertIn("lender-death-free-memory", self.failed("S10-lender-memory-below-baseline"))

    def test_unsettled_free_memory_fails(self):
        self.assertIn("lender-death-free-memory", self.failed("S10-lender-death-free-memory-unsettled"))

    def test_free_memory_read_before_the_domains_were_gone_fails(self):
        self.assertIn("lender-death-free-memory", self.failed("S10-lender-death-free-memory-before-gone"))

    def test_free_memory_reads_closer_than_settle_s_fail(self):
        self.assertIn("lender-death-free-memory", self.failed("S10-lender-death-free-memory-reads-close"))


class TouchedTimeout(unittest.TestCase):
    def test_touched_timeout_fails_vcpu_reads_with_its_reason(self):
        # R6-R32 (qa round 6): collect stopped because a vCPU's thread never touched the window; vcpu-reads says why
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "S10"
            shutil.copytree(FIXTURES / "basic", work)
            (work / "private/lender-death/touched-timeout").write_text("no OBS line from the run's thread on vCPU [0] "
                                                                        "within 120 s\n")
            with contextlib.redirect_stdout(io.StringIO()):
                verify("S10", work)
            report = json.loads((work / "S10.json").read_text())
        detail = next((c["detail"] for c in report["checks"] if c["id"] == "lender-death-vcpu-reads"), "")
        self.assertIn("lender-death-vcpu-reads", report["failed"])
        self.assertIn("vCPU [0]", detail)


class PageTotal(unittest.TestCase):
    """R6-R40 (qa round 6): the page total, Xen's free pages plus every domain's tot_pages"""

    @staticmethod
    def snapshot(free: int, doms: dict[int, int]) -> str:
        return f"FREE pages={free}\n" + "".join(f"DOM dom={d} tot_pages={n} dying=0\n" for d, n in sorted(doms.items()))

    def test_qmemman_moves_keep_the_page_total(self):
        before = self.snapshot(500_000, {0: 1_048_576, 1: 102_400})
        after = self.snapshot(495_000, {0: 1_053_576, 1: 102_400})   # 5000 pages from the free pool to dom0
        self.assertTrue(s10.conserved(before, after, s10.FREE_MEMORY_SLACK_PAGES)[0])

    def test_a_leak_of_the_lent_window_fails_the_page_total(self):
        before = self.snapshot(500_000, {0: 1_048_576, 1: 102_400})
        after = self.snapshot(500_000 - 4096, {0: 1_048_576, 1: 102_400})
        self.assertFalse(s10.conserved(before, after, s10.FREE_MEMORY_SLACK_PAGES)[0])

    def test_a_changed_domain_set_fails_the_page_total(self):
        before = self.snapshot(500_000, {0: 1_048_576, 1: 102_400})
        after = self.snapshot(498_976, {0: 1_048_576, 1: 102_400, 7: 1024})
        self.assertFalse(s10.conserved(before, after, s10.FREE_MEMORY_SLACK_PAGES)[0])


class LentWindowAndSlack(unittest.TestCase):
    """R6-R43, R6-R51 (qa round 6): the window the lender lent, as free-memory and the checks that read the run see it"""

    @staticmethod
    def judged(edit) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "S10"
            shutil.copytree(FIXTURES / "basic", work)
            edit(work / "private")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc = verify("S10", work)
            report = json.loads((work / "S10.json").read_text())
        return {"rc": rc, "failed": report["failed"], **{c["id"]: c["detail"] for c in report["checks"]}}

    def test_a_lender_lending_no_more_than_the_slack_fails_free_memory(self):
        # R6-R43: the lender lent FREE_MEMORY_SLACK_PAGES pages, as the context asked: a leak of all of them would pass
        slack = s10.FREE_MEMORY_SLACK_PAGES

        def lend_slack(private: Path) -> None:
            for kind in ("stdout", "session.tsv"):
                path = private / f"lender-death/probe.{kind}"
                path.write_text(path.read_text().replace(" nr=64 ", f" nr={slack} "))
            context = private / "context.json"
            context.write_text(json.dumps({**json.loads(context.read_text()), "race_pages": slack}))

        report = self.judged(lend_slack)
        self.assertIn("lender-death-free-memory", report["failed"])
        self.assertIn("R6-R43", report["lender-death-free-memory"])

    def test_a_short_run_command_fails_its_checks_by_name(self):
        # R6-R51: a lender-death run whose recorded command lacks its page count fails the checks that read the run, by
        # name, and verify still writes its report
        def shorten(private: Path) -> None:
            path = private / "lender-death/guest.cmd.json"
            path.write_text(json.dumps({**json.loads(path.read_text()), "argv": ["lend-guest", "run", "0"]}))

        report = self.judged(shorten)
        self.assertEqual(report["rc"], 1)
        self.assertIn("lender-death-vcpu-reads", report["failed"])


class FaultCompletion(unittest.TestCase):
    """R6-R100, R6-R101 (qa round 6): LEND_FAULT_DONE carries only the request number and the reply, so S10 pairs a
    completion with its fault by number, and only in a trace that pairs uniquely (s10's completions): (i) every
    LEND_FAULT is of the race's lease, (ii) no request number is on two LEND_FAULTs, (iii) nor on two LEND_FAULT_DONEs,
    (iv) every LEND_FAULT_DONE has a LEND_FAULT of its number. Otherwise each check that pairs fails as unverifiable
    (R6-R102: lending.completions). xentrace writes each CPU's buffer in turn, so a record on another CPU can come later
    in the file."""

    # R6-R102 (qa round 6): every check of the part that pairs a fault with its completion
    LENDER_DEATH_PAIRING = ("lender-death-faults-completed", "lender-death-no-paused-vcpu", "lender-death-under-load",
                            "lender-death-vcpu-reads")
    DEL_PAIRING = ("del-faults-completed", "del-no-paused-vcpu", "del-under-load")
    OTHER_LEASE = "LEND_FAULT of lease"
    FAULT_TWICE = "on two or more LEND_FAULTs"
    DONE_TWICE = "on two or more LEND_FAULT_DONEs"
    SURPLUS = "without a LEND_FAULT"
    UNKNOWN = "with a reply that is not a known one"

    def checks(self, fixture: str, edit) -> dict[str, dict]:
        """S10's checks by id on a copy of fixtures/<fixture> after `edit` changed it"""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "S10"
            shutil.copytree(ROOT / "fixtures" / fixture, work, ignore=shutil.ignore_patterns("NEGATIVE.json"))
            edit(work)
            with contextlib.redirect_stdout(io.StringIO()):
                verify("S10", work)
            report = json.loads((work / "S10.json").read_text())
        return {c["id"]: c for c in report["checks"]}

    def assert_unverifiable(self, checks: dict[str, dict], ids: tuple[str, ...], *kinds: str) -> None:
        """each check in `ids` fails as unverifiable and names each violation kind in `kinds`"""
        for check in ids:
            self.assertFalse(checks[check]["ok"], check)
            self.assertIn("fault completions unverifiable", checks[check]["detail"], check)
            for kind in kinds:
                self.assertIn(kind, checks[check]["detail"], check)

    @staticmethod
    def append(work: Path, race: str, name: str, words: list[int], tsc: int) -> None:
        """<race>/xen-trace.bin with one more record `name` at `tsc` on CPU 3, after every record in the file"""
        path = work / f"private/{race}/xen-trace.bin"
        cpu = struct.pack("<III", xentrace.TRC_TRACE_CPU_CHANGE | 2 << 28, 3, 0)
        header = xentrace.LEND_EVENTS[name][0] | len(words) << 28 | 1 << 31
        record = struct.pack(f"<IQ{len(words)}I", header, tsc, *words)
        path.write_bytes(path.read_bytes() + cpu + record)

    @staticmethod
    def fault_words(fault: xentrace.Record, lease: int, request: int) -> list[int]:
        """LEND_FAULT's data words for `fault`'s GFN, access and vCPU, with `lease` and `request`"""
        gfn = fault.fields["gfn"]
        return [lease, gfn & 0xFFFFFFFF, gfn >> 32, fault.fields["access"], fault.fields["vcpu"], request & 0xFFFFFFFF,
                request >> 32]

    @staticmethod
    def records(work: Path, race: str) -> list[xentrace.Record]:
        return xentrace.decode((work / f"private/{race}/xen-trace.bin").read_bytes()).records

    def fault(self, work: Path, race: str, reply: str) -> tuple[xentrace.Record, xentrace.Record]:
        """<race>'s fault whose completion has `reply`, and that completion"""
        records = self.records(work, race)
        done = {r.fields["request"]: r for r in records if r.name == "FAULT_DONE"
                and xentrace.FAULT_REPLIES[r.fields["reply"]] == reply}
        fault = next(r for r in records if r.name == "FAULT" and r.fields["request"] in done)
        return fault, done[fault.fields["request"]]

    def test_another_leases_fault_is_unverifiable(self):
        # (i): lender-death's trace has a fault of another lease, numbered as no other fault is, without a completion
        def edit(work: Path) -> None:
            fault, _ = self.fault(work, "lender-death", "RETRY")
            request = max(r.fields["request"] for r in self.records(work, "lender-death") if r.name == "FAULT") + 1000
            self.append(work, "lender-death", "FAULT", self.fault_words(fault, fault.lease + 1, request), fault.tsc + 1)
        self.assert_unverifiable(self.checks("positive/S10/basic", edit), self.LENDER_DEATH_PAIRING, self.OTHER_LEASE)

    def test_a_request_on_two_faults_is_unverifiable(self):
        # (ii): del's trace has a second fault of its lease with the number of a fault answered RETRY
        def edit(work: Path) -> None:
            fault, _ = self.fault(work, "del", "RETRY")
            words = self.fault_words(fault, fault.lease, fault.fields["request"])
            self.append(work, "del", "FAULT", words, fault.tsc + 1)
        self.assert_unverifiable(self.checks("positive/S10/basic", edit), self.DEL_PAIRING, self.FAULT_TWICE)

    def test_a_request_on_two_completions_is_unverifiable(self):
        # (iii): lender-death's trace has a second completion, RETRY, of a request answered RETRY
        def edit(work: Path) -> None:
            fault, done = self.fault(work, "lender-death", "RETRY")
            request = fault.fields["request"]
            self.append(work, "lender-death", "FAULT_DONE", [request & 0xFFFFFFFF, request >> 32, 1], done.tsc + 1)
        self.assert_unverifiable(self.checks("positive/S10/basic", edit), self.LENDER_DEATH_PAIRING, self.DONE_TWICE)

    def test_a_completion_without_a_fault_is_unverifiable(self):
        # (iv): del's trace has a completion, RETRY, of a request number that no fault has
        def edit(work: Path) -> None:
            fault, done = self.fault(work, "del", "RETRY")
            request = max(r.fields["request"] for r in self.records(work, "del") if r.name == "FAULT") + 1000
            self.append(work, "del", "FAULT_DONE", [request & 0xFFFFFFFF, request >> 32, 1], done.tsc + 1)
        self.assert_unverifiable(self.checks("positive/S10/basic", edit), self.DEL_PAIRING, self.SURPLUS)

    def test_a_completion_with_an_unknown_reply_is_unverifiable(self):
        # R6-R103 (qa round 6): one of del's completions, of a fault answered RETRY, carries reply 3, which Xen does not
        # send: the completed fault must not read as unanswered
        request = []

        def edit(work: Path) -> None:
            fault, done = self.fault(work, "del", "RETRY")
            request.append(fault.fields["request"])
            path = work / "private/del/xen-trace.bin"
            data = bytearray(path.read_bytes())
            data[done.offset + done.length - 4:done.offset + done.length] = struct.pack("<I", 3)
            path.write_bytes(bytes(data))
        checks = self.checks("positive/S10/basic", edit)
        self.assert_unverifiable(checks, self.DEL_PAIRING, self.UNKNOWN, f"({request[0]}, 3)")

    def test_a_crash_line_of_an_in_flight_fault_answered_retry_is_unexplained(self):
        # review 5n F2: lender-death's fault in flight at the death, whose `lender replied 0x2` line the borrower
        # logged, is answered RETRY after the death instead of FAIL. A RETRY resumes the vCPU, so it explains no line
        def edit(work: Path) -> None:
            done = max((r for r in self.records(work, "lender-death") if r.name == "FAULT_DONE"
                        and xentrace.FAULT_REPLIES[r.fields["reply"]] == "FAIL"), key=lambda r: r.tsc)
            path = work / "private/lender-death/xen-trace.bin"
            data = bytearray(path.read_bytes())
            data[done.offset + done.length - 4:done.offset + done.length] = struct.pack("<I", 1)
            path.write_bytes(bytes(data))
        check = self.checks("positive/S10/basic", edit)["lender-death-vcpu-reads"]
        self.assertFalse(check["ok"])
        self.assertIn("1 attributed to no access", check["detail"])

    def test_a_fail_whose_completion_sorts_before_its_fault_still_counts(self):
        # review 5m F1: del's fault answered FAIL, no crash line, the borrower listed running; the completion's TSC
        # sorts before the fault's (TSC skew between CPUs). Pairing by number still finds the FAIL
        request = []

        def edit(work: Path) -> None:
            failed, done = self.fault(work, "del", "FAIL")
            request.append(failed.fields["request"])
            path = work / "private/del/xen-trace.bin"
            data = bytearray(path.read_bytes())
            data[done.offset + 4:done.offset + 12] = struct.pack("<Q", failed.tsc - 10)
            path.write_bytes(bytes(data))
        check = self.checks("negative/S10-del-failed-fault-borrower-running", edit)["del-no-paused-vcpu"]
        self.assertFalse(check["ok"])
        self.assertIn(f"requests answered FAIL {request}", check["detail"])

    def test_a_later_retry_does_not_hide_a_fail(self):
        # del's fault answered FAIL, no crash line, the borrower listed running; then a RETRY of the same request,
        # later in the file and in time: two completions of one request
        def edit(work: Path) -> None:
            failed, _ = self.fault(work, "del", "FAIL")
            last = max(r.tsc for r in self.records(work, "del"))
            request = failed.fields["request"]
            self.append(work, "del", "FAULT_DONE", [request & 0xFFFFFFFF, request >> 32, 1], last + 1000)
        self.assert_unverifiable(self.checks("negative/S10-del-failed-fault-borrower-running", edit),
                                 ("del-faults-completed", "del-no-paused-vcpu"), self.DONE_TWICE)

    def test_another_leases_fail_before_the_fault_is_not_its_completion(self):
        # del's borrower lived (its last fault answered RETRY, no crash line) and is listed running; a FAIL of the same
        # request number comes before that fault in time but after it in the file: two completions of one request
        def edit(work: Path) -> None:
            retried, _ = self.fault(work, "del", "RETRY")
            qube = json.loads((work / "private/del/window-xid.cmd.json").read_text())["argv"][2]
            dom = (work / "private/del/window-xid.stdout").read_text().strip()
            (work / "private/del/vcpu-list.stdout").write_text(
                "Name                                ID  VCPU   CPU State   Time(s) Affinity (Hard / Soft)\n"
                + "".join(f"{qube:<35}{dom:>3} {v:>5} {6 + v % 2:>5}   -b-       0.4 all / all\n" for v in range(4)))
            request = retried.fields["request"]
            self.append(work, "del", "FAULT_DONE", [request & 0xFFFFFFFF, request >> 32, 2], retried.tsc - 1000)
        self.assert_unverifiable(self.checks("negative/S10-del-vcpu-list-other-domain", edit),
                                 ("del-faults-completed", "del-no-paused-vcpu"), self.DONE_TWICE)

    def lived_with_other_fault(self, work: Path, when) -> None:
        """lender-death's borrower lived: its fault the quiesce answered FAIL is answered RETRY instead, it is listed
        running and both reads after the death ran; then another lease's fault of the same request number, outstanding,
        at the time `when` gives from that fault and its completion"""
        fault, done = self.fault(work, "lender-death", "FAIL")
        path = work / "private/lender-death/xen-trace.bin"
        data = bytearray(path.read_bytes())
        data[done.offset + done.length - 4:done.offset + done.length] = struct.pack("<I", 1)
        path.write_bytes(bytes(data))
        self.append(work, "lender-death", "FAULT", self.fault_words(fault, fault.lease + 1, fault.fields["request"]),
                    when(fault.tsc, done.tsc))

    def test_another_leases_outstanding_fault_before_ours_is_ambiguous(self):
        checks = self.checks("negative/S10-lender-death-failed-fault-borrower-running",
                             lambda work: self.lived_with_other_fault(work, lambda f, d: f - 1000))
        self.assert_unverifiable(checks, ("lender-death-faults-completed", "lender-death-no-paused-vcpu"),
                                 self.OTHER_LEASE, self.FAULT_TWICE)

    def test_another_leases_outstanding_fault_after_ours_is_ambiguous(self):
        checks = self.checks("negative/S10-lender-death-failed-fault-borrower-running",
                             lambda work: self.lived_with_other_fault(work, lambda f, d: (f + d) // 2))
        self.assert_unverifiable(checks, ("lender-death-faults-completed", "lender-death-no-paused-vcpu"),
                                 self.OTHER_LEASE, self.FAULT_TWICE)

class ListedWindow(unittest.TestCase):
    """Review 5r: the listed branch's next race is one the run ran (its race flag), and a race triggered at the
    race's own time leaves the order open, which fails closed"""

    def lived(self, edit) -> dict:
        """del-no-paused-vcpu on positive del-borrower-lived after `edit`, by FaultCompletion's copy-edit-verify helper,
        which uses nothing of its class"""
        return FaultCompletion.checks(self, "positive/S10/del-borrower-lived", edit)["del-no-paused-vcpu"]

    def test_a_race_the_run_did_not_run_does_not_fail_the_listed_branch(self):
        def edit(work: Path) -> None:   # collect --race del --no-reuse-xid
            invocation = json.loads((work / "invocation.json").read_text())
            invocation["flags"].update(race="del", reuse_xid=False)
            (work / "invocation.json").write_text(json.dumps(invocation, indent=1, sort_keys=True) + "\n")
            for part in ("munmap", "exec", "close", "borrower-death", "lender-death", "reuse"):
                shutil.rmtree(work / "private" / part)
        check = self.lived(edit)
        self.assertTrue(check["ok"], check["detail"])

    def test_a_race_triggered_at_the_races_own_time_fails_the_listed_branch(self):
        def sent(work: Path, race: str) -> list[list[str]]:
            return [line.split("\t") for line in (work / f"private/{race}/probe.session.tsv").read_text().splitlines()]

        def edit(work: Path) -> None:   # munmap's probe sent munmap at the very ns del's probe sent slot-del
            ns = next(row[0] for row in sent(work, "del") if row[1] == "in" and row[2].split()[:1] == ["slot-del"])
            rows = [[ns, *row[1:]] if row[1] == "in" and row[2].split()[:1] == ["munmap"] else row
                    for row in sent(work, "munmap")]
            (work / "private/munmap/probe.session.tsv").write_text("".join("\t".join(row) + "\n" for row in rows))
        self.assertFalse(self.lived(edit)["ok"])


if __name__ == "__main__":
    unittest.main()
