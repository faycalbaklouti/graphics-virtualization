"""Collector code on a TEST DOUBLE of a Qubes dom0: window discovery and S01's stock stage without virtio backend keys
(decision 2), the record of a recreated borrower incarnation (decision 6), and S04's border calibration stage
(PLAN.md A29)."""
import contextlib
import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lendqa.cases import s01, s03, s11  # noqa: E402
from lendqa.collect import Collector  # noqa: E402
from lendqa import collectors, common  # noqa: E402
from lendqa.collectors import COLLECTORS, gpu, host, isolation, lab, memory  # noqa: E402
from lendqa.common import HOLDERS, LENDER_SCOPE, WRITE  # noqa: E402

WINDOW_LENDER_UNIT = "xen-vhost-frontend@{xid}.service"

XID = 12
STOCK_BACKENDS = "".join(f'{path} = "{value}"\n' for path, value in (
    ("/local/domain/0/backend", ""), ("/local/domain/0/backend/vbd", ""),
    (f"/local/domain/0/backend/vbd/{XID}/51712/frontend", f"/local/domain/{XID}/device/vbd/51712"),
    (f"/local/domain/0/backend/vbd/{XID}/51712/state", "4")))
#: dom0's dnf history list after HOWTO-INSTALL's two transactions (S01c), as the live candidate boot printed it
HISTORY_LIST = ("ID Command line                           Date and time       Action(s) Altered\n"
                " 2 dnf install --exclude=qubes-template-* 2026-12-10 02:31:38                 4\n"
                " 1 dnf upgrade --exclude=qubes-template-* 2026-12-10 02:31:24                38\n")


class Dom0Double(Collector):
    """TEST DOUBLE of a collector on stock Qubes: canned output per command (an XID, dom0's backend tree without a
    virtio GPU), collect's own record writer, and probe sessions that only keep the lines sent."""

    def __init__(self, root: Path, cfg: dict | None = None):
        self.case, self.flags, self.context, self.cfg = "S01", {}, {}, cfg or {}
        self.dir, self.private = root, root / "private"
        self.private.mkdir(parents=True)
        self.argvs: list[list[str]] = []
        self.sessions: dict[str, list[str]] = {}

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        canned = {"domid": f"{XID}\n", "xenstore-ls": STOCK_BACKENDS, "-n": "/lib/modules/7.3.7/xen-privcmd.ko\n",
                  HOLDERS[2]: "HOLDERS 0\n"}
        stdout = (HISTORY_LIST if argv[-3:] == ["dnf", "history", "list"] else
                  next((out for token, out in canned.items() if token in argv), "")).encode()
        self.argvs.append(list(argv))
        self._record(obs, list(argv), where, 0, stdout, b"", (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, 0, stdout, b"")

    def session(self, obs, argv, where="dom0"):
        sent = self.sessions.setdefault(obs, [])

        class SessionDouble:   # TEST DOUBLE of collect.Session
            def command(self, line, result_key, timeout=600):
                sent.append(line)

            def close(self, timeout=600):
                return 0

        return SessionDouble()


class WindowTests(unittest.TestCase):
    def test_window_without_keys_is_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(lab.window(Dom0Double(Path(tmp)), "probe-window", "lend-probe-a"))

    def test_s01_stock_collects_without_window(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"LEND_QA_STAGE": "stock"}):
            col = Dom0Double(Path(tmp), {"probe_qube": "lend-probe-a", "expect": {"packages": ["xen-hypervisor"]}})
            host.s01(col)
            self.assertIn(["qvm-start", "--skip-if-running", "lend-probe-a"], col.argvs)
            first, nr = lab.NOMINAL_RANGE
            self.assertEqual(col.sessions.get("stock/probe"), [f"restrict {XID}", f"open {XID} {first:#x} {nr}"])

    def test_s01_stages_record_what_the_verifier_binds(self):
        for stage in s01.STAGES:
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.dict(os.environ, {"LEND_QA_STAGE": stage}):
                col = Dom0Double(Path(tmp), {"probe_qube": "lend-probe-a", "window_lender_unit": WINDOW_LENDER_UNIT,
                                             "expect": {"packages": ["xen"]}})
                host.s01(col)
                argv = {str(p.relative_to(col.private / stage)).removesuffix(".cmd.json"): json.loads(p.read_text())["argv"]
                        for p in (col.private / stage).rglob("*.cmd.json")}
                transactions = {"dnf-history-tx-2", "dnf-history-tx-1"} if stage in s01.QUBES else set()
                shutdown = {f"{s01.PROBE_SHUTDOWN}lend-probe-a"} if stage in s01.QUBES else set()
                self.assertEqual(set(argv) | {obs.split("/", 1)[1] for obs in col.sessions},
                                 set(s01.RECORDS[stage]) | transactions | shutdown)
                self.assertEqual({name: argv[name] for name in s01.ARGV if name in argv},
                                 {name: want for name, want in s01.ARGV.items() if name in s01.RECORDS[stage]})
                if stage == "stock":
                    self.assertEqual(argv["rpm"], s01.RPM_QUERY + list(s01.STOCK_PACKAGES))
                elif stage in s01.QUBES_STAGES:
                    self.assertEqual(argv["rpm"][:4], s01.RPM_QUERY)
                    self.assertEqual(set(argv["rpm"][4:]), {*s01.CANDIDATE_PACKAGES, "xen"})
                    self.assertEqual(argv["rpm-rsaheader"], s01.RPM_RSA_QUERY + argv["rpm"][4:])
                    for tid in ("2", "1"):
                        self.assertEqual(argv[f"dnf-history-tx-{tid}"], s01.DNF_HISTORY_INFO + [tid])

    def test_s01_candidate_and_return_probe_under_probe_only(self):
        for stage in s01.QUBES:
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.dict(os.environ, {"LEND_QA_STAGE": stage}):
                col = Dom0Double(Path(tmp), {"probe_qube": "lend-probe-a", "window_lender_unit": WINDOW_LENDER_UNIT,
                                             "expect": {"packages": ["xen"]}})
                host.s01(col)
                folder = "/run/systemd/system/xen-vhost-frontend@.service.d"
                steps = [["sh", "-c", 'mkdir -p "$1" && cat > "$1/$2"', "sh", folder, "lend-qa-probe-only.conf"],
                         ["systemctl", "daemon-reload"], ["qvm-start", "--skip-if-running", "lend-probe-a"], HOLDERS,
                         ["qvm-shutdown", "--wait", "--timeout", "120", "lend-probe-a"],
                         ["rm", "-f", f"{folder}/lend-qa-probe-only.conf"]]
                for argv in steps:
                    self.assertIn(argv, col.argvs)
                at = [col.argvs.index(argv) for argv in steps]
                self.assertEqual(at, sorted(at))
                self.assertEqual(col.argvs[-1], ["systemctl", "daemon-reload"])
                self.assertEqual(len(col.sessions.get(f"{stage}/probe", [])), 2)

    def test_s01_stage_keeps_earlier_expect(self):
        with tempfile.TemporaryDirectory() as tmp:
            full = {"S01": {"probe_qube": "lend-probe-a", "expect": {"packages": ["xen"], "kernel_release": "7.3.7"}}}
            env = {"LEND_QA_EVIDENCE": tmp, "LEND_QA_RUN_ID": "run", "LEND_QA_CONTEXT": str(Path(tmp) / "context.json")}
            with mock.patch.dict(os.environ, env):
                Path(env["LEND_QA_CONTEXT"]).write_text(json.dumps(full))
                Collector("S01", {})
                Path(env["LEND_QA_CONTEXT"]).write_text(json.dumps({"S01": {}}))
                col = Collector("S01", {})
            self.assertEqual(json.loads((col.dir / "expect.json").read_text()), full["S01"]["expect"])
            self.assertEqual(json.loads((col.private / "context.json").read_text())["probe_qube"], "lend-probe-a")

    def test_s01_stage_merges_nested_expect(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"LEND_QA_EVIDENCE": tmp, "LEND_QA_RUN_ID": "run", "LEND_QA_CONTEXT": str(Path(tmp) / "context.json")}
            with mock.patch.dict(os.environ, env):
                Path(env["LEND_QA_CONTEXT"]).write_text(json.dumps(
                    {"S01": {"probe_qube": "lend-probe-a", "expect": {"packages": ["xen"], "kernel_release": "7.3.7"}}}))
                Collector("S01", {})
                Path(env["LEND_QA_CONTEXT"]).write_text(json.dumps({"S01": {"expect": {"target_esp_partuuid": "p1"}}}))
                col = Collector("S01", {})
            want = {"packages": ["xen"], "kernel_release": "7.3.7", "target_esp_partuuid": "p1"}
            self.assertEqual(json.loads((col.dir / "expect.json").read_text()), want)
            self.assertEqual(json.loads((col.private / "context.json").read_text())["expect"], want)

    def test_s01_stage_refuses_a_different_expect(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"LEND_QA_EVIDENCE": tmp, "LEND_QA_RUN_ID": "run", "LEND_QA_CONTEXT": str(Path(tmp) / "context.json")}
            with mock.patch.dict(os.environ, env):
                Path(env["LEND_QA_CONTEXT"]).write_text(json.dumps({"S01": {"expect": {"kernel_release": "7.3.7"}}}))
                Collector("S01", {})
                Path(env["LEND_QA_CONTEXT"]).write_text(json.dumps({"S01": {"expect": {"kernel_release": "7.3.8"}}}))
                with self.assertRaises(SystemExit):
                    Collector("S01", {})

    def test_s01_stage_collected_again_keeps_the_first_aside(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"LEND_QA_STAGE": "recovery"}):
            col = Dom0Double(Path(tmp), {"probe_qube": "lend-probe-a", "expect": {}})
            host.s01(col)
            (col.private / "recovery" / "stale.cmd.json").write_text("{}")
            host.s01(col)
            self.assertFalse((col.private / "recovery" / "stale.cmd.json").exists())
            self.assertTrue((col.private / "recovery.replaced-1" / "stale.cmd.json").exists())
            self.assertTrue((col.private / "recovery" / "boot-id.cmd.json").exists())


class ExpectedWindowTests(unittest.TestCase):
    def test_case_needing_a_window_stops_with_reason(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            lab.expected_window(Dom0Double(Path(tmp)), "window", "lend-borrower")
        self.assertIn("lend-borrower has no lending window", str(stop.exception))

    def test_backend_window_without_keys_is_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(isolation.backend_window(Dom0Double(Path(tmp)), "death/window", "lend-borrower"))


class StubDomainDouble(Dom0Double):
    """TEST DOUBLE of dom0 on Qubes: d11's device model runs in the stub domain `stub`; None: no device-model-domid
    key, which xenstore-read reports with exit 1"""

    def __init__(self, root: Path, stub: int | None):
        super().__init__(root)
        self.stub = stub

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        if not argv[-1].endswith("/image/device-model-domid"):
            return super().run(obs, argv, where, stdin, cwd, timeout)
        rc, out = (1, b"") if self.stub is None else (0, f"{self.stub}\n".encode())
        self.argvs.append(list(argv))
        self._record(obs, list(argv), where, rc, out, b"", (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, rc, out, b"")


class PciBackendTests(unittest.TestCase):
    def test_pci_backend_is_the_stub_domains(self):
        for stub, listed in ((12, "/local/domain/0/backend/pci/12"), (None, "/local/domain/0/backend/pci/11")):
            with self.subTest(stub=stub), tempfile.TemporaryDirectory() as tmp:
                col = StubDomainDouble(Path(tmp), stub)
                isolation.pci_backend(col, 11)
                self.assertEqual(col.argvs, [["xenstore-read", "/local/domain/11/image/device-model-domid"],
                                             ["xenstore-ls", "-f", listed]])


class IncarnationTests(unittest.TestCase):
    def test_recreated_borrower_recorded_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = Dom0Double(Path(tmp))
            lab.borrower_facts(col, "lend-reuse")
            lab.recreated(col, "lend-reuse")
            lab.borrower_facts(col, "lend-reuse")
            self.assertEqual(json.loads((col.private / "borrowers.json").read_text()), ["lend-reuse", "lend-reuse@2"])
            recorded = sorted(p.parent.name for p in col.private.glob("borrowers/*/virtio-drivers.cmd.json"))
            self.assertEqual(recorded, ["lend-reuse", "lend-reuse@2"])



#: `xset q` on a desktop with its screen saver and DPMS on
XSET_Q = ("Keyboard Control:\n  auto repeat:  on    key click percent:  0    LED mask:  00000000\n"
          "Screen Saver:\n  prefer blanking:  yes    allow exposures:  yes\n  timeout:  600    cycle:  600\n"
          "DPMS (Energy Star):\n  Standby: 600    Suspend: 600    Off: 600\n  DPMS is Enabled\n  Monitor is On\n")


def x_tools_present(tool):   # TEST DOUBLE of shutil.which in a dom0 that has every X tool
    return f"/usr/bin/{tool}"


class DesktopDouble(Dom0Double):
    """TEST DOUBLE of a dom0 desktop: every client session presents at once and keeps the lines sent to it; `xset q`
    answers XSET_Q, or fails when there is no display; it keeps the DISPLAY each command ran with"""
    display = True

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        self.displays = getattr(self, "displays", []) + [os.environ.get("DISPLAY")]
        if argv != ["xset", "q"]:
            return super().run(obs, argv, where, stdin, cwd, timeout)
        rc, out = (0, XSET_Q.encode()) if self.display else (1, b"")
        self.argvs.append(list(argv))
        self._record(obs, list(argv), where, rc, out, b"", (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, rc, out, b"")

    def session(self, obs, argv, where="dom0"):
        sent = self.sessions.setdefault(obs, [])

        class PresentingDouble:   # TEST DOUBLE of collect.Session
            def expect(self, pattern, timeout=120):
                return pattern

            def send(self, line):
                sent.append(line)

            def close(self, timeout=600):
                return 0

        return PresentingDouble()


WINDOW_BACKENDS = STOCK_BACKENDS + "".join(f'{path} = "{value}"\n' for path, value in (
    (f"/local/domain/0/backend/virtio/{XID}/0/shm_base", "0x140000000"),
    (f"/local/domain/0/backend/virtio/{XID}/0/shm_size", "0x40000000")))
TOOLS = {"lend_probe": "/usr/libexec/lend-qa/lend-probe", "lend_guest": "/usr/local/bin/lend-guest",
         "s10_set_target": "/usr/libexec/lend-qa/s10-domctl"}
SET_TARGET_ONLY = "usage: s10-domctl set-target LENDER TARGET\n"
THROWAWAYS = {XID: "lend-t-ldeath", 26: "lend-driver"}
KUNIT = {"privcmd": "/usr/local/lib/lend-qa/kunit/privcmd.raw.log", "r43-kernel": "/usr/local/lib/lend-qa/kunit/r43.raw.log"}
DROP_IN = "/run/systemd/system/xen-vhost-frontend@.service.d/lend-qa-probe-only.conf"
S09_CFG = {"borrower": "lend-borrower-a", "other_domain": "lend-borrower-b", "slot": 1, "frontend_user": "lendfe",
           "throwaway": {"ro-write": "lend-t-1", "loss": "lend-t-2", "no-slot": "lend-t-3", "races": "lend-t-4",
                         "oom": "lend-t-5"},
           "race_pages": 64, "race_rounds": 2, "guest_run_ms": 1000, "oom_memory_max": "64M", "oom_hog_pages": 64,
           "kunit": KUNIT, "window_lender_unit": "xen-vhost-frontend@{xid}.service"}
S10_CFG = {"slot": 1, "race_pages": 4096, "guest_run_ms": 1000, "lender_domain": "lend-driver",
           "lender_probe": "/usr/local/bin/lend-probe", "reuse_borrower": "lend-reuse",
           "borrowers": {"lender-death": "lend-t-ldeath"}, "stopped_units": ["qubes-virtgpu-host@{xid}.service"],
           "kunit": KUNIT, "window_lender_unit": "xen-vhost-frontend@{xid}.service"}


class LenderDouble(Dom0Double):
    """TEST DOUBLE of an R4.3 dom0 with probe-lender borrowers (diag5): each qube runs with XID 12 and a lending window;
    a command whose argv holds a `failing` text exits 1, the lend-session holders listing shows the borrower's
    frontend when `held`, and the lender domain's kallsyms has `lend_symbols` privcmd_lend symbols. A34, A35: the staged
    s10-domctl prints `usage`, `doms` gives a qube another XID, and XenStore names each XID as `names` says. It keeps what
    collect writes on stdin. R6-R18: the context's lender qube is stopped until a qvm-run names it (`lender_up`)."""

    def __init__(self, root: Path, case: str, cfg: dict, failing=(), held=False, lend_symbols=3, usage=SET_TARGET_ONLY,
                 doms=None, names=None):
        super().__init__(root, cfg)
        self.case, self.context = case, {"tools": TOOLS}
        self.failing, self.held, self.lend_symbols = failing, held, lend_symbols
        self.usage, self.doms, self.names = usage, doms or {}, names or {}
        self.stdins: dict[str, bytes] = {}
        self.lender_up = False
        self.vcpu_counts: dict[str, int] = {}   # R6-R66: a throwaway's vCPUs other than its race's (qvm-prefs)

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        text = " ".join(argv)
        rc, stdout, stderr = 0, "", ""
        if argv[0] == "qvm-run" and self.cfg.get("lender_domain") in argv:
            self.lender_up = True
        if argv == isolation.PAGES_ARGV:   # R6-R64: a steady page total, so S10's baseline settles at its second read
            stdout = "FREE pages=4508\nDOM dom=0 tot_pages=1048576 dying=0\n"
        elif any(f in text for f in self.failing):
            rc = 1
        elif argv[:1] == ["qvm-prefs"] and argv[2:] == ["vcpus"]:   # R6-R66: as the context's throwaways are set up
            default = 2 if argv[1] == self.cfg.get("borrowers", {}).get("lender-death") else isolation.RACE_VCPUS
            stdout = f"{self.vcpu_counts.get(argv[1], default)}\n"
        elif argv == [TOOLS["s10_set_target"]]:
            rc, stderr = 2, self.usage
        elif argv[0] == "xenstore-read":
            name = self.names.get(int(argv[1].split("/")[3]))
            rc, stdout = (0, f"{name}\n") if name else (1, "")
        elif "privcmd-lend" in text:
            stdout = f"pid=50798 unit=xen-vhost-frontend@{XID}.service\nHOLDERS 1\n" if self.held else "HOLDERS 0\n"
        elif "/proc/kallsyms" in text:
            rc, stdout = (0 if self.lend_symbols else 1), f"{self.lend_symbols}\n"
        elif "domid" in argv and argv[-1] == self.cfg.get("lender_domain") and not self.lender_up:
            rc, stderr = 1, f"Can't get domid of domain name '{argv[-1]}', maybe this domain does not exist.\n"
        elif "domid" in argv:
            stdout = f"{self.doms.get(argv[-1], XID)}\n"
        elif "xenstore-ls" in argv:
            stdout = WINDOW_BACKENDS
        if stdin is not None:
            self.stdins[obs] = stdin
        self.argvs.append(list(argv))
        self._record(obs, list(argv), where, rc, stdout.encode(), stderr.encode(), (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, rc, stdout.encode(), stderr.encode())


class NoDomidDouble(LenderDouble):
    """TEST DOUBLE of the R4.3 target's dom0 (A33): a command that asks Xen for an explicit domid (--domid, the lab
    helper's `create --domid`, the context's recreate_same_xid_cmd) or destroys the reuse borrower fails the test, as
    Qubes' Xen patch 1011 would leak the domctl lock and hang dom0's domain management"""

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        text, recreate = " ".join(argv), self.cfg.get("recreate_same_xid_cmd", "").split("{xid}")[0]
        if "--domid" in text or "create --domid" in text or recreate and recreate in text \
                or argv[:2] == ["xl", "destroy"] and self.cfg.get("reuse_borrower") in argv:
            raise AssertionError(f"{obs}: {argv} asks Xen for a domid or destroys the reuse borrower")
        return super().run(obs, argv, where, stdin, cwd, timeout)


class ReuseDouble(LenderDouble):
    """TEST DOUBLE of the nested lab's dom0 for S10's XID reuse part: LenderDouble's commands, lend-probe sessions that
    take collect's marks, and Reached at the request for the old XID (reuse/recreate)"""

    class Reached(Exception):
        pass

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        if obs == "reuse/recreate":
            raise self.Reached(argv)
        return super().run(obs, argv, where, stdin, cwd, timeout)

    def session(self, obs, argv, where="dom0"):
        double = super().session(obs, argv, where)
        double.mark, double.proc = (lambda name: None), mock.Mock(pid=4398)
        return double


class SettleDouble(LenderDouble):
    """TEST DOUBLE for R6-R18, R6-R40: S10's LenderDouble whose page snapshot prints the next free page count of `free`
    (4508 once it runs out) beside a fixed Domain-0, and whose `xl info` prints a fixed free memory, a record only; it
    keeps the name of every observation in order (`order`)"""

    def __init__(self, root: Path, free, **kwargs):
        super().__init__(root, "S10", S10_CFG, names=THROWAWAYS, **kwargs)
        self.free, self.order = iter(free), []

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        self.order.append(obs)
        if argv == ["xl", "info"]:
            out = b"free_memory            : 4508\n"
        elif argv == isolation.PAGES_ARGV:
            out = f"FREE pages={next(self.free, 4508)}\nDOM dom=0 tot_pages=1048576 dying=0\n".encode()
        else:
            return super().run(obs, argv, where, stdin, cwd, timeout)
        self._record(obs, list(argv), where, 0, out, b"", (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, 0, out, b"")


def never_trace(col):
    raise AssertionError("collect started tracing")


def no_trace_preflight(col):
    """TEST DOUBLE of lab.trace_preflight: T1 and T2's checks are tests/test_tracing.py's"""


@mock.patch.object(lab, "ftrace_start", never_trace)   # nothing here may reach tracefs or xentrace
@mock.patch.object(lab, "trace_preflight", no_trace_preflight)
@mock.patch.object(lab, "tracing", lambda col: contextlib.nullcontext())
class ProbeLenderTests(unittest.TestCase):
    """diag5: what a probe-lender case (S05-S10) checks before it changes anything (T3, T4, T6), the no-op window lender
    unit and its undo (L1), the XID reuse part's skip (T7), and the part on the R4.3 target and in the nested lab (A33)"""

    def test_lend_probe_not_executable_stops_before_any_change(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            col = LenderDouble(Path(tmp), "S06", {"borrower": "lend-borrower-a", "bo_bytes": 4096,
                                                  "expect": {"slot": 1, "gpu_pci_slot": "0000:00:00.0"}},
                               failing=["test -x"])
            COLLECTORS["S06"](col)
        self.assertIn(f"lend_probe {TOOLS['lend_probe']} is not an executable file in dom0", str(stop.exception))
        self.assertEqual(col.argvs, [["test", "-x", TOOLS["lend_probe"]]])

    def test_lend_guest_missing_in_a_borrower_stops(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            col = LenderDouble(Path(tmp), "S06", {}, failing=["command -v"])
            lab.borrower_facts(col, "lend-borrower-a")
        self.assertIn(f"lend_guest {TOOLS['lend_guest']} is not in lend-borrower-a", str(stop.exception))
        self.assertFalse((col.private / "borrowers/lend-borrower-a/cmdline.cmd.json").exists())

    def test_empty_kunit_log_stops_before_any_change(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            col = LenderDouble(Path(tmp), "S09", S09_CFG, failing=["test -s"])
            col.flags = {}
            COLLECTORS["S09"](col)
        self.assertIn(f"KUnit log {KUNIT['privcmd']} is missing or empty", str(stop.exception))
        self.assertEqual(col.argvs, [["test", "-x", TOOLS["lend_probe"]], ["test", "-s", KUNIT["privcmd"]]])

    def test_window_held_stops_with_its_unit(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            col = LenderDouble(Path(tmp), "S09", S09_CFG, held=True)
            col.flags = {}
            COLLECTORS["S09"](col)
        self.assertIn(f"window held by xen-vhost-frontend@{XID}.service", str(stop.exception))
        self.assertEqual(col.sessions, {})

    def test_s09_oom_lists_holders_inside_its_phase_right_before_its_probe(self):
        steps = []

        class PhaseDouble:   # TEST DOUBLE of lab.Phase: when it starts and stops is under test, not its traces
            def __init__(self, col, phase, *args, **kwargs):
                self.phase = phase

            def __enter__(self):
                steps.append(f"enter {self.phase}")
                return self

            def __exit__(self, *exc):
                steps.append(f"exit {self.phase}")

        class OomDouble(LenderDouble):
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                steps.append(obs)
                return super().run(obs, argv, where, stdin, cwd, timeout)

            def session(self, obs, argv, where="dom0"):
                steps.append(obs)
                double = super().session(obs, argv, where)
                double.send = lambda line: None
                return double

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation, "Phase", PhaseDouble):
            isolation.oom(OomDouble(Path(tmp), "S09", S09_CFG), S09_CFG, 1)
        at = steps.index("oom/probe-holders")
        self.assertEqual(steps[at - 1:at + 2], ["enter oom", "oom/probe-holders", "oom/probe"])

    def test_window_lender_unit_is_a_noop_until_the_borrowers_stopped(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit):
            col = LenderDouble(Path(tmp), "S09", S09_CFG, held=True)
            col.flags = {}
            COLLECTORS["S09"](col)
        drop_in = next(i for i, a in enumerate(col.argvs) if DROP_IN.rsplit("/", 1)[1] in a)
        first_qube = next(i for i, a in enumerate(col.argvs) if a[0] == "qvm-run")
        stopped = [i for i, a in enumerate(col.argvs) if a[0] == "qvm-shutdown"]
        undone = col.argvs.index(["rm", "-f", DROP_IN])
        self.assertEqual(col.stdins["probe-only/drop-in"],
                         b"[Service]\nType=simple\nExecStart=\nExecStart=/usr/bin/sleep infinity\nSystemCallFilter=\n")
        self.assertLess(drop_in, first_qube)
        self.assertEqual(sorted(col.argvs[i][-1] for i in stopped), sorted([S09_CFG["borrower"], *S09_CFG["throwaway"].values()]))
        self.assertLess(max(stopped), undone)
        self.assertEqual(col.argvs[undone + 1], ["systemctl", "daemon-reload"])

    def test_lender_without_lend_interface_stops_before_the_races(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            col = LenderDouble(Path(tmp), "S10", S10_CFG, lend_symbols=0)
            col.flags = {"race": "lender-death"}
            isolation.s10(col)
        self.assertIn("lender lend-driver has no lend interface", str(stop.exception))
        self.assertFalse(any(a[:2] == ["xl", "destroy"] for a in col.argvs))

    def test_xid_reuse_without_a_way_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()) as said:
            col = LenderDouble(Path(tmp), "S10", S10_CFG)
            isolation.reuse(col, col.cfg, 1)
            self.assertEqual((col.private / "reuse/skipped").read_text(), f"no way to reuse XID {XID} in this boot\n")
        self.assertIn(f"no way to reuse XID {XID} in this boot", said.getvalue())
        self.assertFalse(any(a[:2] == ["xl", "destroy"] for a in col.argvs))

    def test_xid_reuse_not_applicable_asks_for_no_domid(self):
        cfg = {**S10_CFG, "recreate_same_xid_cmd": "s10-domctl create --domid {xid} /etc/lend-reuse.json",
               "reuse_xid": "not-applicable: qubes-patch-1011"}
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            col = NoDomidDouble(Path(tmp), "S10", cfg)
            isolation.reuse(col, col.cfg, 1)
            written = sorted(str(p.relative_to(col.private)) for p in col.private.rglob("*"))
        self.assertEqual((col.argvs, col.sessions, written), ([], {}, []))

    def test_recreate_same_xid_cmd_names_the_old_xid(self):
        cfg = {**S10_CFG, "recreate_same_xid_cmd": "s10-domctl create --domid {xid} /etc/lend-reuse.json"}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation, "Phase", NoTrace), \
                self.assertRaises(ReuseDouble.Reached) as reached:
            isolation.reuse(ReuseDouble(Path(tmp), "S10", cfg), cfg, 1)
        self.assertEqual(reached.exception.args, (["sh", "-c", f"s10-domctl create --domid {XID} /etc/lend-reuse.json"],))


    def test_s10_helper_offering_create_stops_before_any_change(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            col = LenderDouble(Path(tmp), "S10", S10_CFG, usage=SET_TARGET_ONLY + "       s10-domctl create --domid N "
                               "[--reuse-timeout SECONDS] CONFIG.json\n")
            col.flags = {"race": "lender-death"}
            COLLECTORS["S10"](col)
        self.assertIn(f"s10-domctl {TOOLS['s10_set_target']} offers more than set-target", str(stop.exception))
        self.assertEqual(col.argvs[-1], [TOOLS["s10_set_target"]])
        self.assertFalse(any(a[0] in ("sh", "qvm-run", "xl") for a in col.argvs))

    def test_s10_baseline_follows_the_trace_preflight(self):
        order = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(lab, "trace_preflight", lambda col: order.append("trace")), \
                mock.patch.object(lab, "lender_preflight", lambda col: order.append("lender")):
            col = LenderDouble(Path(tmp), "S10", S10_CFG)
            lab.preflight(col, kunit_logs=False, lender=True)
        self.assertEqual(order, ["trace", "lender"])

    def test_s10_names_not_throwaway_refuse_set_target(self):
        for names in ({XID: "lend-t-ldeath", 26: "sys-usb"}, {XID: "sys-net", 26: "lend-driver"}):
            with self.subTest(names=names), tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
                col = LenderDouble(Path(tmp), "S10", S10_CFG, doms={"lend-driver": 26}, names=names)
                col.flags = {"race": "lender-death"}
                isolation.s10(col)
            self.assertIn("no set-target", str(stop.exception))
            self.assertEqual([a for a in col.argvs if a[0] == "xenstore-read"][:2],
                             [["xenstore-read", "/local/domain/26/name"], ["xenstore-read", f"/local/domain/{XID}/name"]])
            self.assertFalse(any(a[1:2] == ["set-target"] for a in col.argvs))
            # R6-R31: the cleanup ends the qubes XenStore names as the context's throwaways, never another domain
            self.assertEqual([a for a in col.argvs if a[:2] == ["xl", "destroy"]],
                             [["xl", "destroy", str(dom)] for dom, name in names.items() if name in ("lend-t-ldeath", "lend-driver")])

    def test_s10_set_target_failing_stops_before_the_race(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            col = LenderDouble(Path(tmp), "S10", S10_CFG, failing=["set-target"], doms={"lend-driver": 26},
                               names=THROWAWAYS)
            col.flags = {"race": "lender-death"}
            isolation.s10(col)
        self.assertIn(f"could not make d26 the device model of d{XID}", str(stop.exception))
        target = col.argvs.index([TOOLS["s10_set_target"], "set-target", "26", str(XID)])
        self.assertLess(col.argvs.index(["xenstore-read", f"/local/domain/{XID}/name"]), target)
        self.assertEqual(col.sessions, {})
        # R6-R31: the lender may run from lender-kallsyms on, so a failed set-target still ends both throwaway qubes
        self.assertEqual([a for a in col.argvs[target:] if a[:2] == ["xl", "destroy"]],
                         [["xl", "destroy", str(XID)], ["xl", "destroy", "26"]])

    def test_s10_ends_both_throwaways_when_a_step_after_set_target_raises(self):
        class LenderGone(LenderDouble):   # TEST DOUBLE: the lender's probe session cannot start
            def session(self, obs, argv, where="dom0"):
                raise BrokenPipeError(obs)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation, "Phase", NoTrace), \
                self.assertRaises(BrokenPipeError):
            col = LenderGone(Path(tmp), "S10", S10_CFG, doms={"lend-driver": 26}, names=THROWAWAYS)
            col.flags = {"race": "lender-death"}
            isolation.s10(col)
        target = col.argvs.index([TOOLS["s10_set_target"], "set-target", "26", str(XID)])
        self.assertEqual([a for a in col.argvs[target:] if a[:2] == ["xl", "destroy"]],
                         [["xl", "destroy", str(XID)], ["xl", "destroy", "26"]])

    def test_s09_oom_stops_and_resets_its_unit_when_the_lender_dies_early(self):
        closes = []

        class EarlyDeath(LenderDouble):   # TEST DOUBLE: the memcg killed the lender before its MEMFD reply
            def session(self, obs, argv, where="dom0"):
                double = super().session(obs, argv, where)
                command = double.command

                def dies_at_hog(line, result_key, timeout=600):
                    if line.startswith("memfd hog"):
                        raise BrokenPipeError(line)
                    return command(line, result_key, timeout)

                def close(timeout=600):   # the first close() fails on the dead pipe, as Session.close() does
                    closes.append(obs)
                    if len(closes) == 1:
                        raise BrokenPipeError(obs)
                    return -9

                double.command, double.close, double.send = dies_at_hog, close, lambda line: None
                return double

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation, "Phase", NoTrace), \
                self.assertRaises(BrokenPipeError):
            col = EarlyDeath(Path(tmp), "S09", S09_CFG)
            isolation.oom(col, S09_CFG, 1)
        unit = f"lend-qa-oom-{XID}.service"
        self.assertEqual(closes, ["oom/probe", "oom/probe"])
        self.assertEqual([a for a in col.argvs if a[0] == "systemctl"],
                         [["systemctl", "stop", unit], ["systemctl", "reset-failed", unit]])

    def test_s10_reads_after_lender_death_never_start_the_borrower(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = LenderDouble(Path(tmp), "S10", S10_CFG, names=THROWAWAYS)
            isolation.after_lender_death(col, "lender-death", ("lend-t-ldeath", XID), ("lend-driver", 26), 64)
        self.assertEqual([a for a in col.argvs if a[0] == "qvm-run"],
                         [["qvm-run", "-v", "-p", "--no-gui", "--no-autostart", "-u", "root", "lend-t-ldeath",
                           f"{TOOLS['lend_guest']} read 0 64 1 {cpu}"] for cpu in (1, 0)])
        self.assertEqual([a for a in col.argvs if a[:2] == ["xl", "destroy"]], [["xl", "destroy", str(XID)], ["xl", "destroy", "26"]])

    def test_s10_end_destroys_only_qubes_still_named_throwaway(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = LenderDouble(Path(tmp), "S10", S10_CFG, names={XID: "sys-usb"})
            isolation.after_lender_death(col, "lender-death", ("lend-t-ldeath", XID), ("lend-driver", 26), 64)
        self.assertEqual([a for a in col.argvs if a[0] == "xenstore-read"],
                         [["xenstore-read", f"/local/domain/{XID}/name"], ["xenstore-read", "/local/domain/26/name"]])
        self.assertFalse(any(a[:2] == ["xl", "destroy"] for a in col.argvs))

    def lender_death_run(self, lines: list[str]) -> tuple[list[str], list[str], list[str]]:
        """S10's lender-death race on LenderDouble, with a run that prints `lines`: the run's command, the lender's
        destroy, and the run's lines collect had read at the destroy (as collect.Session.expect, each line up to a match)"""
        read, runs = [], []

        class Destroyed(Exception):
            pass

        def expect(pattern, timeout=120):
            while lines:
                read.append(lines.pop(0))
                if re.search(pattern, read[-1]):
                    return read[-1]
            return None

        class DeathDouble(LenderDouble):
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if obs == "lender-death/destroy":
                    raise Destroyed(argv, list(read))
                return super().run(obs, argv, where, stdin, cwd, timeout)

            def session(self, obs, argv, where="dom0"):
                double = super().session(obs, argv, where)
                if obs == "lender-death/guest":
                    runs.append(argv[-1])
                    double.expect = expect
                return double

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation, "Phase", NoTrace), \
                self.assertRaises(Destroyed) as death:
            col = DeathDouble(Path(tmp), "S10", S10_CFG, doms={"lend-driver": 26}, names=THROWAWAYS)
            col.flags = {"race": "lender-death"}
            isolation.s10(col)
        return runs, *death.exception.args

    def test_s10_lender_dies_only_after_both_vcpus_touched_the_window(self):
        # R6-R17: in both nested smoke runs thread 1 printed its first OBS line first, and the lender died before vCPU 0
        # had touched the window
        def obs(*threads):
            return [f"OBS thread={cpu} cpu={cpu} page={seq} gen=1 seq={seq}" for seq, cpu in enumerate(threads, 1)]

        run, destroy = [f"{TOOLS['lend_guest']} run 0 4096 2 1000"], ["xl", "destroy", "lend-driver"]
        one_first, zero_first = obs(1, 1, 0, 0), obs(0, 0, 1, 1)
        self.assertEqual(self.lender_death_run(list(one_first)), (run, destroy, one_first[:3]))
        self.assertEqual(self.lender_death_run(list(zero_first)), (run, destroy, zero_first[:3]))

    def test_s10_runs_the_lender_death_race_first(self):
        # R6-R30: the context lists lender-death last; collect still runs it before any other race's borrower starts
        races = ["del", "munmap", "exec", "close", "borrower-death", "lender-death"]

        class Reached(Exception):
            pass

        def window(col, obs, vm, *args):
            raise Reached(obs)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation, "expected_window", window), \
                self.assertRaises(Reached) as first:
            col = SettleDouble(Path(tmp), [])
            col.cfg = {**S10_CFG, "borrowers": {race: f"lend-t-{race}" for race in races}}
            col.flags = {"race": ",".join(races)}
            isolation.s10(col)
        self.assertEqual(first.exception.args, ("lender-death/window",))

    def test_s10_stops_before_the_lender_when_another_race_borrower_runs(self):
        # R6-R30: a borrower of another race left running would change the domains between the lender-death part's
        # readings, so collect stops before it starts the lender
        races = ["del", "lender-death"]

        class Leftover(SettleDouble):   # TEST DOUBLE: `xl list` shows the del race's borrower running
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if argv != ["xl", "list"]:
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                self.order.append(obs)
                out = b"Name ID Mem VCPUs State Time(s)\nDomain-0 0 4096 4 r----- 9.0\nlend-t-del 31 400 2 -b---- 2.0\n"
                self._record(obs, list(argv), where, 0, out, b"", (0, 0), (0, 0))
                return subprocess.CompletedProcess(argv, 0, out, b"")

        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            col = Leftover(Path(tmp), [])
            col.cfg = {**S10_CFG, "borrowers": {race: f"lend-t-{race}" for race in races}}
            col.flags = {"race": ",".join(races)}
            isolation.s10(col)
        self.assertIn("lend-t-del", str(stop.exception))
        self.assertEqual(col.order, ["baseline/refcnt-before", "baseline/privcmd-holders-before", "lender-death/lender-absent",
                                     "lender-death/pre-xl-list"])

    def test_s10_ends_the_lender_when_a_step_fails_before_set_target(self):
        # R6-R31: lender-kallsyms's qvm-run starts the lender, so a failure after it and before the race's set-target
        # must still end lend-driver, or a re-collection stops at lender-absent
        for failing in ("lender-death/refcnt-with-lender", "lender-death/lender-xid"):
            class FailsAt(SettleDouble):   # TEST DOUBLE: the step `failing` loses its connection
                def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                    if obs == failing:
                        raise RuntimeError(obs)
                    return super().run(obs, argv, where, stdin, cwd, timeout)

            with self.subTest(failing=failing), tempfile.TemporaryDirectory() as tmp, self.assertRaises(RuntimeError):
                col = FailsAt(Path(tmp), [], doms={"lend-driver": 26})
                col.flags = {"race": "lender-death"}
                isolation.s10(col)
            self.assertIn("lender-death/cleanup-lender-destroy", col.order)
            self.assertIn(["xl", "destroy", "26"], col.argvs)
            self.assertEqual(col.argvs[-1], ["xl", "list"])   # R6-R41: then until it is gone

    def test_s10_stops_without_the_lender_death_when_a_vcpu_never_touches_the_window(self):
        # R6-R32: the thread on vCPU 0 never printed an OBS line: collect records it, does not destroy the lender as for
        # a race and takes the cleanup path
        lines = [f"OBS thread=1 cpu=1 page={seq} gen=1 seq={seq}" for seq in (1, 2)]

        def expect(pattern, timeout=120):
            return lines.pop(0) if lines else None

        class OneVcpu(SettleDouble):   # TEST DOUBLE: only the thread on vCPU 1 prints OBS lines
            def session(self, obs, argv, where="dom0"):
                double = super().session(obs, argv, where)
                if obs == "lender-death/guest":
                    double.expect = expect
                return double

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation, "Phase", NoTrace), \
                mock.patch.object(isolation, "end_session", lambda session, timeout: session.close(timeout)):
            col = OneVcpu(Path(tmp), [4508, 4508], doms={"lend-driver": 26})
            col.flags = {"race": "lender-death"}
            with self.assertRaises(SystemExit):
                isolation.s10(col)
            note = col.private / "lender-death/touched-timeout"
            note = note.read_text() if note.is_file() else ""
        self.assertIn("vCPU [0]", note)
        self.assertNotIn("lender-death/destroy", col.order)
        self.assertIn("lender-death/cleanup-lender-destroy", col.order)

    def test_s10_refuses_a_lent_window_not_larger_than_the_free_memory_slack(self):
        # R6-R33: a leak of the whole lent window must exceed FREE_MEMORY_SLACK_PAGES, or lender-death-free-memory passes it
        with tempfile.TemporaryDirectory() as tmp:
            col = SettleDouble(Path(tmp), [])
            col.cfg = {**S10_CFG, "race_pages": isolation.FREE_MEMORY_SLACK_PAGES}
            col.flags = {"race": "lender-death"}
            with self.assertRaises(SystemExit) as stop:
                isolation.s10(col)
        self.assertIn("free-memory slack", str(stop.exception))
        self.assertEqual(col.order, [])

    def test_s10_ends_every_borrower_before_its_after_baselines(self):
        # R6-R39: after a six-race run the four plain races' borrowers still run; the after-baselines come only once each
        # of them is gone and no domain is dying
        plain = {"del": 31, "munmap": 32, "exec": 33, "close": 34}
        cfg = {**S10_CFG, "borrowers": {race: f"lend-t-{race}" for race in [*plain, "borrower-death", "lender-death"]}}

        class Running(LenderDouble):   # TEST DOUBLE: the plain borrowers run until shut down, then are dying for 2 lists
            def __init__(self, root):
                super().__init__(root, "S10", cfg, names={x: f"lend-t-{r}" for r, x in plain.items()})
                self.up, self.dying, self.at_baseline = set(plain.values()), {}, None

            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                xids = {f"lend-t-{r}": x for r, x in plain.items()}
                if argv[:2] == ["xl", "domid"] or argv[0] in ("qvm-shutdown", "qvm-kill") or argv == ["xl", "list"]:
                    out, rc = "", 0
                    if argv[:2] == ["xl", "domid"]:
                        out, rc = (f"{xids[argv[-1]]}\n", 0) if xids.get(argv[-1]) in self.up else ("", 1)
                    elif argv[0] in ("qvm-shutdown", "qvm-kill"):
                        self.up.discard(xids[argv[-1]])
                        self.dying.setdefault(xids[argv[-1]], 2)
                    else:
                        rows = [f"lend-t-{r} {x} 400 2 {'-b----' if x in self.up else '--ps-d'} 1.0\n" for r, x in plain.items()
                                if x in self.up or self.dying.get(x, 0) > 0]
                        out = "Name ID Mem VCPUs State Time(s)\nDomain-0 0 4096 16 r----- 9.0\n" + "".join(rows)
                        self.dying = {x: n - 1 for x, n in self.dying.items()}
                    self.argvs.append(list(argv))
                    self._record(obs, list(argv), where, rc, out.encode(), b"", (0, 0), (0, 0))
                    return subprocess.CompletedProcess(argv, rc, out.encode(), b"")
                if obs == "baseline/refcnt-after":
                    self.at_baseline = sorted(self.up | {x for x, n in self.dying.items() if n > 0})
                return super().run(obs, argv, where, stdin, cwd, timeout)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None), \
                mock.patch.object(isolation, "kunit_cite", lambda col, suites: None):
            col = Running(Path(tmp))
            isolation.end_s10(col, cfg, {}, 1)
        self.assertEqual(col.at_baseline, [])
        self.assertEqual(sorted(a[-1] for a in col.argvs if a[0] == "qvm-shutdown"), sorted(f"lend-t-{r}" for r in plain))

    def test_s10_stops_before_its_after_baselines_when_a_borrower_stays(self):
        # R6-R39: a borrower that never goes away stops collect before the after-baselines
        cfg = {**S10_CFG, "borrowers": {"del": "lend-t-del", "lender-death": "lend-t-ldeath"}}

        class Stuck(LenderDouble):   # TEST DOUBLE: lend-t-del stays listed whatever collect does
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if argv == ["xl", "list"]:
                    out = b"Name ID Mem VCPUs State Time(s)\nlend-t-del 31 400 2 -b---- 1.0\n"
                    self.argvs.append(list(argv))
                    self._record(obs, list(argv), where, 0, out, b"", (0, 0), (0, 0))
                    return subprocess.CompletedProcess(argv, 0, out, b"")
                return super().run(obs, argv, where, stdin, cwd, timeout)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None), \
                mock.patch.object(isolation, "kunit_cite", lambda col, suites: None), self.assertRaises(SystemExit):
            col = Stuck(Path(tmp), "S10", cfg, doms={"lend-t-del": 31, "lend-t-ldeath": 12}, names={31: "lend-t-del"})
            isolation.end_s10(col, cfg, {}, 1)
        self.assertNotIn(["cat", "/sys/module/xen_privcmd/refcnt"], col.argvs)

    def test_s10_waits_for_the_ended_lender_to_be_gone(self):
        # R6-R41: after the cleanup's destroy, `xl list` until the lender is no longer listed, dying or not
        class DyingLender(SettleDouble):   # TEST DOUBLE: refcnt-with-lender fails; the destroyed lender lists as dying twice
            polls = 0

            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if obs == "lender-death/refcnt-with-lender":
                    raise RuntimeError(obs)
                if obs != "lender-death/cleanup-gone":
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                self.polls += 1
                out = ("Name ID Mem VCPUs State Time(s)\nDomain-0 0 4096 16 r----- 9.0\n"
                       + ("lend-driver 26 0 1 --ps-d 2.0\n" if self.polls < 3 else "")).encode()
                self.order.append(obs)
                self.argvs.append(list(argv))
                self._record(obs, list(argv), where, 0, out, b"", (0, 0), (0, 0))
                return subprocess.CompletedProcess(argv, 0, out, b"")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None), \
                self.assertRaises(RuntimeError):
            col = DyingLender(Path(tmp), [], doms={"lend-driver": 26})
            col.flags = {"race": "lender-death"}
            isolation.s10(col)
        self.assertEqual(col.polls, 3)

    def test_s10_records_a_lender_its_cleanup_could_not_end(self):
        # R6-R48: a destroy that did nothing leaves the lender listed and running, not dying: gone() gives up after
        # GONE_READS reads, and the cleanup records why while collect stops with the failure that led to it
        class Undying(SettleDouble):   # TEST DOUBLE: refcnt-with-lender fails; the lender stays listed, running, after its destroy
            polls = 0

            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if obs == "lender-death/refcnt-with-lender":
                    raise RuntimeError(obs)
                if obs != "lender-death/cleanup-gone":
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                self.polls += 1
                out = b"Name ID Mem VCPUs State Time(s)\nDomain-0 0 4096 16 r----- 9.0\nlend-driver 26 400 1 -b---- 2.0\n"
                self.order.append(obs)
                self.argvs.append(list(argv))
                self._record(obs, list(argv), where, 0, out, b"", (0, 0), (0, 0))
                return subprocess.CompletedProcess(argv, 0, out, b"")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(RuntimeError):
            col = Undying(Path(tmp), [], doms={"lend-driver": 26})
            col.flags = {"race": "lender-death"}
            try:
                isolation.s10(col)
            finally:
                left = col.private / "lender-death/cleanup-left"
                reason = left.read_text() if left.is_file() else ""
        self.assertEqual(col.polls, isolation.GONE_READS)
        self.assertTrue(reason.startswith("d[12, 26] still listed"), reason)

    def test_s10_ends_a_lender_qubesd_starts_after_a_failed_kallsyms(self):
        # R6-R41: qvm-run failed, but qubesd starts the lender late: collect watches for it and ends it
        class LateLender(SettleDouble):   # TEST DOUBLE: lender-kallsyms fails; the lender shows up at the third late look
            looks = 0

            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if obs == "lender-death/lender-kallsyms":
                    self.order.append(obs)
                    self.argvs.append(list(argv))
                    self._record(obs, list(argv), where, 1, b"", b"qvm-run: error\n", (0, 0), (0, 0))
                    return subprocess.CompletedProcess(argv, 1, b"", b"")
                if obs == "lender-death/late-xid":
                    self.looks += 1
                    self.lender_up = self.looks >= 3
                return super().run(obs, argv, where, stdin, cwd, timeout)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None), \
                self.assertRaises(SystemExit):
            col = LateLender(Path(tmp), [], doms={"lend-driver": 26})
            col.flags = {"race": "lender-death"}
            isolation.s10(col)
        self.assertEqual(col.looks, 3)
        self.assertIn("lender-death/late-lender-destroy", col.order)

    def test_s10_stops_before_the_lender_starts_without_a_lender_death_borrower(self):
        # R6-R41: the lender-death borrower's name is resolved before the lender may run
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(KeyError):
            col = SettleDouble(Path(tmp), [])
            col.cfg = {**S10_CFG, "borrowers": {}}
            col.flags = {"race": "lender-death"}
            isolation.s10(col)
        self.assertNotIn("lender-death/lender-kallsyms", col.order)

    def test_s10_records_the_run_and_the_probe_when_a_vcpu_never_touches_the_window(self):
        # R6-R42, R6-R49: on a touched() timeout collect ends the lender-death throwaways first, once, and only then the
        # run and the lender's probe. Both are real processes whose child, as qvm-run's qrexec-client does, holds their
        # pipes until the double destroys that qube: a close before the destroys would block for ever.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            connections = {12: root / "runner.pid", 26: root / "probe.pid"}   # the borrower's and the lender's qrexec
            order, outcome, started = [], [], []

            class Connected(SettleDouble):   # TEST DOUBLE: real sessions; `xl destroy <xid>` ends that qube's connection
                def session(self, obs, argv, where="dom0"):
                    xid, program = (12, HELD_RUN) if obs.endswith("/guest") else (26, HELD_PROBE)
                    session = isolation.Session(self, obs, [sys.executable, "-c", program, str(connections[xid])], where)
                    started.append(session)
                    return session

                def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                    if argv[:2] == ["xl", "destroy"] and int(argv[2]) in connections:
                        end_connection(connections[int(argv[2])])
                    return super().run(obs, argv, where, stdin, cwd, timeout)

                def _record(self, obs, *args, **kwargs):
                    order.append(obs)
                    return super()._record(obs, *args, **kwargs)

            def collect():
                try:
                    isolation.s10(col)
                except SystemExit as stop:
                    outcome.append(str(stop))

            col = Connected(root / "case", [4508, 4508], doms={"lend-driver": 26})
            col.flags = {"race": "lender-death"}
            with mock.patch.object(isolation, "Phase", NoTrace), mock.patch.object(isolation.time, "sleep", lambda s: None), \
                    mock.patch.object(isolation, "touched", lambda runner, cpus, timeout=120: {0}), \
                    mock.patch.object(isolation, "TOUCHED_CLOSE_S", 5), contextlib.redirect_stderr(io.StringIO()):
                thread = threading.Thread(target=collect, daemon=True)
                thread.start()
                thread.join(60)
                blocked = thread.is_alive()
                for path in connections.values():   # whatever happened, no connection outlives the test
                    end_connection(path)
                thread.join(60)
                for session in started:   # nor a process or a pipe of the sessions collect left open
                    release(session)
        self.assertFalse(blocked, "collect blocked ending a session")
        self.assertEqual(len(outcome), 1)
        self.assertLess(order.index("lender-death/cleanup-borrower-destroy"), order.index("lender-death/guest"))
        self.assertLess(order.index("lender-death/cleanup-lender-destroy"), order.index("lender-death/probe"))
        self.assertEqual(sum(a == ["xl", "destroy", "12"] for a in col.argvs), 1)

    def test_end_session_kills_every_process_that_holds_its_pipes(self):
        # R6-R49: the run's process waits on a child that holds its pipes; ending the session kills both, so its readers
        # reach EOF and Session.close() records it
        with tempfile.TemporaryDirectory() as tmp:
            col, child = Dom0Double(Path(tmp) / "case"), Path(tmp) / "child.pid"
            session = isolation.Session(col, "run", [sys.executable, "-c", HELD_RUN, str(child)], "dom0")
            try:
                self.assertIsNotNone(session.expect(r"^OBS ", 30))
                thread = threading.Thread(target=isolation.end_session, args=(session, 5), daemon=True)
                thread.start()
                thread.join(30)
                ended, reading = not thread.is_alive(), [r.is_alive() for r in session.readers]
                recorded = (col.private / "run.cmd.json").is_file()
            finally:
                end_connection(child)
                session.proc.kill()
        self.assertEqual((ended, reading, recorded), (True, [False, False], True))

    def test_end_session_records_a_session_whose_reader_still_blocks(self):
        # R6-R49: when no process could be killed, a reader stays blocked; the session is still recorded, as far as it
        # got, within the bound
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation, "kill_pipe_holders", lambda proc: []):
            col, child = Dom0Double(Path(tmp) / "case"), Path(tmp) / "child.pid"
            session = isolation.Session(col, "run", [sys.executable, "-c", HELD_RUN, str(child)], "dom0")
            thread = threading.Thread(target=isolation.end_session, args=(session, 1), daemon=True)
            try:
                self.assertIsNotNone(session.expect(r"^OBS ", 30))
                thread.start()
                thread.join(30)
                ended = not thread.is_alive()
                out = (col.private / "run.stdout").read_text() if (col.private / "run.stdout").is_file() else ""
            finally:
                end_connection(child)
                session.proc.kill()
                if thread.ident is not None:
                    thread.join(30)
        self.assertEqual((ended, out), (True, "OBS thread=1 cpu=1 page=0 gen=1 seq=1\n"))

    def test_s10_guards_count_the_reuse_borrower(self):
        # R6-R50: the XID reuse part's qube is S10's too: running before S10 starts, it stops collect before the lender
        # starts; still running at S10's end, it is shut down before the after-baselines
        header = "Name ID Mem VCPUs State Time(s)\nDomain-0 0 4096 16 r----- 9.0\n"

        class ReuseUp(LenderDouble):   # TEST DOUBLE: lend-reuse runs as d40 until qvm-shutdown ends it
            up = True

            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if argv[:1] == ["qvm-shutdown"] and argv[-1] == "lend-reuse":
                    self.up = False
                if argv == ["xl", "list"]:
                    rc, out = 0, header + ("lend-reuse 40 400 2 -b---- 1.0\n" if self.up else "")
                elif argv[:2] == ["xl", "domid"] and argv[-1] == "lend-reuse":
                    rc, out = (0, "40\n") if self.up else (1, "")
                else:
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                self.argvs.append(list(argv))
                self._record(obs, list(argv), where, rc, out.encode(), b"", (0, 0), (0, 0))
                return subprocess.CompletedProcess(argv, rc, out.encode(), b"")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None):
            col = ReuseUp(Path(tmp), "S10", S10_CFG, names={40: "lend-reuse"})
            with self.assertRaises(SystemExit) as stop:
                isolation.no_other_borrower(col, S10_CFG)
            isolation.end_borrowers(col, S10_CFG)
        self.assertIn("lend-reuse", str(stop.exception))
        self.assertIn(["qvm-shutdown", "--wait", "--timeout", "120", "lend-reuse"], col.argvs)

    def test_s10_stops_when_its_own_lender_death_borrower_runs_before_it_starts(self):
        # R6-R44: nothing of S10's may run before S10 starts, lender-death's own borrower included
        class Leftover(SettleDouble):   # TEST DOUBLE: `xl list` shows lend-t-ldeath running
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if argv != ["xl", "list"]:
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                self.order.append(obs)
                out = b"Name ID Mem VCPUs State Time(s)\nDomain-0 0 4096 4 r----- 9.0\nlend-t-ldeath 12 400 2 -b---- 2.0\n"
                self._record(obs, list(argv), where, 0, out, b"", (0, 0), (0, 0))
                return subprocess.CompletedProcess(argv, 0, out, b"")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
            col = Leftover(Path(tmp), [])
            col.flags = {"race": "lender-death"}
            isolation.s10(col)
        self.assertIn("lend-t-ldeath", str(stop.exception))
        self.assertEqual(col.order, ["baseline/refcnt-before", "baseline/privcmd-holders-before", "lender-death/lender-absent",
                                     "lender-death/pre-xl-list"])

    def test_s10_stops_when_pre_xl_list_cannot_be_read(self):
        # R6-R44: a pre-xl-list that cannot be read stops collect before the lender starts
        class Unreadable(SettleDouble):   # TEST DOUBLE: `xl list` fails
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if argv != ["xl", "list"]:
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                self.order.append(obs)
                self._record(obs, list(argv), where, 1, b"", b"xl: error\n", (0, 0), (0, 0))
                return subprocess.CompletedProcess(argv, 1, b"", b"xl: error\n")

        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            col = Unreadable(Path(tmp), [])
            col.flags = {"race": "lender-death"}
            isolation.s10(col)
        self.assertIn("could not be read", str(stop.exception))
        self.assertNotIn("lender-death/lender-kallsyms", col.order)

    def test_s10_reads_its_baselines_before_the_lender_starts(self):
        first = ["baseline/refcnt-before", "baseline/privcmd-holders-before", "lender-death/lender-absent",
                 "lender-death/pre-xl-list",
                 "baseline/pages-before-a", "baseline/pages-before-b", "lender-death/lender-kallsyms",
                 "lender-death/refcnt-with-lender"]

        class Reached(Exception):
            pass

        class StartDouble(SettleDouble):   # TEST DOUBLE: stops at the first observation after the lender's start
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if obs not in first:
                    raise Reached(obs)
                return super().run(obs, argv, where, stdin, cwd, timeout)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None), \
                self.assertRaises(Reached):
            col = StartDouble(Path(tmp), [], doms={"lend-driver": 26})
            col.flags = {"race": "lender-death"}
            isolation.s10(col)
        self.assertEqual(col.order, first)

    @staticmethod
    def page_baseline(free, dying=0) -> tuple[list[str], list, str, bool]:
        """R6-R64 (qa round 6): S10's collect up to the lender's start, its page snapshots giving the free page counts
        `free` (4508 once they run out), the first `dying` of them with a dying domain d7: the page snapshots it read, its
        sleeps until the lender's start, whether it then started the lender or stopped, and whether it wrote
        baseline/settle-failed"""
        sleeps, started = [], []

        class Started(Exception):
            pass

        class BaselineDouble(SettleDouble):   # TEST DOUBLE: stops at the lender's start; a dying d7 in `dying` snapshots
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                nonlocal dying
                if obs == "lender-death/lender-kallsyms":
                    started.append(len(sleeps))   # collect's R6-R41 watch after a failed kallsyms sleeps, too
                    raise Started(obs)
                if argv != isolation.PAGES_ARGV or not dying:
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                dying -= 1
                self.order.append(obs)
                out = (f"FREE pages={next(self.free, 4508)}\nDOM dom=0 tot_pages=1048576 dying=0\n"
                       "DOM dom=7 tot_pages=256 dying=1\n").encode()
                self._record(obs, list(argv), where, 0, out, b"", (0, 0), (0, 0))
                return subprocess.CompletedProcess(argv, 0, out, b"")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", sleeps.append), \
                contextlib.redirect_stderr(io.StringIO()):
            col = BaselineDouble(Path(tmp), free, doms={"lend-driver": 26})
            col.flags = {"race": "lender-death"}
            stopped = False
            try:
                isolation.s10(col)
            except Started:
                pass
            except SystemExit:
                stopped = True
            failed = (col.private / "baseline/settle-failed").is_file()
        end = "started the lender" if started else "stopped" if stopped else "went on"
        reads = [obs for obs in col.order if obs.startswith("baseline/pages-before")]
        return reads, sleeps[:started[0]] if started else sleeps, end, failed

    def test_s10_reads_its_page_baseline_until_two_reads_agree(self):
        # R6-R64 (qa round 6): the page total moves once, then reads the same twice, 1 s apart, before the lender starts
        self.assertEqual(self.page_baseline([4507, 4508, 4508]),
                         (["baseline/pages-before-a", "baseline/pages-before-b", "baseline/pages-before-a"], [1, 1],
                          "started the lender", False))

    def test_s10_stops_before_the_lender_when_its_page_baseline_never_settles(self):
        # R6-R64: collect records every read, writes why it stopped, and starts no lender
        reads, _, end, failed = self.page_baseline([4507 + n % 2 for n in range(isolation.SETTLE_READS)])
        self.assertEqual((len(reads), end, failed), (isolation.SETTLE_READS, "stopped", True))

    def test_s10_page_baseline_waits_until_no_domain_is_dying(self):
        # R6-R64: two reads with the same total while d7 is dying do not settle; the two after it is gone do
        reads, sleeps, end, failed = self.page_baseline([], dying=2)
        self.assertEqual((len(reads), sleeps, end, failed), (4, [1, 1, 1], "started the lender", False))

    def test_s10_starts_no_lender_that_already_runs(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit):
            col = SettleDouble(Path(tmp), [], doms={"lend-driver": 26})
            col.flags, col.lender_up = {"race": "lender-death"}, True
            isolation.s10(col)
        self.assertEqual(col.order, ["baseline/refcnt-before", "baseline/privcmd-holders-before", "lender-death/lender-absent"])

    @staticmethod
    def settle_on(snapshots, settle) -> list[str]:
        """R6-R73 (qa round 6): the page snapshots `settle` reads when they print `snapshots` in turn, each (free pages,
        {domid: tot_pages} beside Domain-0), then the last one again"""
        class Domains(SettleDouble):   # TEST DOUBLE: each page snapshot lists Domain-0 and the extra domains given
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if argv != isolation.PAGES_ARGV:
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                self.order.append(obs)
                free, extra = next(self.snaps, snapshots[-1])
                out = (f"FREE pages={free}\nDOM dom=0 tot_pages=1048576 dying=0\n"
                       + "".join(f"DOM dom={d} tot_pages={n} dying=0\n" for d, n in extra.items())).encode()
                self._record(obs, list(argv), where, 0, out, b"", (0, 0), (0, 0))
                return subprocess.CompletedProcess(argv, 0, out, b"")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None):
            col = Domains(Path(tmp), [])
            col.snaps = iter(snapshots)
            settle(col)
        return [o for o in col.order if "/pages-" in o]

    def test_s10_settles_its_page_readings_only_when_the_domains_agree_too(self):
        # R6-R73: two snapshots with the same page total, the second with a domain d7 that the first does not list, do
        # not settle; the next one, with the same domains again, does
        moved = [(4508, {}), (4252, {7: 256}), (4252, {7: 256})]
        self.assertEqual(self.settle_on(moved, lambda col: isolation.settled(col, "lender-death", True)),
                         ["lender-death/pages-a", "lender-death/pages-b", "lender-death/pages-a"])
        self.assertEqual(self.settle_on(moved, isolation.settled_before),
                         ["baseline/pages-before-a", "baseline/pages-before-b", "baseline/pages-before-a"])

    def test_s10_reads_free_memory_until_two_reads_agree(self):
        sleeps = []
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", sleeps.append):
            col = SettleDouble(Path(tmp), [4507, 4508, 4508])
            isolation.settled(col, "lender-death", True)
        self.assertEqual((col.order, sleeps), (["lender-death/free-a", "lender-death/pages-a", "lender-death/free-b",
                                                "lender-death/pages-b", "lender-death/free-a", "lender-death/pages-a",
                                                "lender-death/post-xl-list"], [1, 1]))

    def test_s10_stops_when_free_memory_never_reads_the_same_twice(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None):
            col = SettleDouble(Path(tmp), [4507 + n % 2 for n in range(isolation.SETTLE_READS)])
            with self.assertRaises(SystemExit):
                isolation.settled(col, "lender-death", True)
            failed = (col.private / "lender-death/settle-failed").is_file()
        self.assertEqual((len(col.order), failed), (2 * isolation.SETTLE_READS, True))

    def test_s10_reads_no_free_memory_while_its_domains_are_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = SettleDouble(Path(tmp), [4508, 4508])
            (col.private / "lender-death").mkdir()
            with self.assertRaises(SystemExit):
                isolation.settled(col, "lender-death", False)
            failed = (col.private / "lender-death/settle-failed").is_file()
        self.assertEqual((col.order, failed), ([], True))

    def test_s10_lender_death_ends_only_once_both_domains_are_gone(self):
        class Listing(LenderDouble):   # TEST DOUBLE: `xl list` prints `listing`
            listing = ""

            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if argv != ["xl", "list"]:
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                self._record(obs, list(argv), where, 0, self.listing.encode(), b"", (0, 0), (0, 0))
                return subprocess.CompletedProcess(argv, 0, self.listing.encode(), b"")

        ended = []
        for listing in ("", "Name ID Mem VCPUs State Time(s)\nlend-driver 26 400 1 -b---- 2.0\n"):
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None):
                col = Listing(Path(tmp), "S10", S10_CFG, names=THROWAWAYS)
                col.listing = listing
                ended.append(isolation.after_lender_death(col, "lender-death", ("lend-t-ldeath", XID), ("lend-driver", 26), 64))
        self.assertEqual(ended, [True, False])


MARKER_LINE = "(XEN) 'h' pressed -> showing installed handlers"


class S08Double(LenderDouble):
    """TEST DOUBLE of S08's dom0: like subprocess.run without text=True, it refuses stdin that is not bytes (the live
    dry run's TypeError); `xl info` prints `xl_info`, every `xl dmesg` prints `dmesg` (one IOMMU dump between two 'h'
    markers); `xl list -l <borrower>`, S08's first command after its cells and IOMMU dumps, ends the run with Reached"""
    xl_info = "xen_commandline        : placeholder console=none conring_size=32M\n"
    dmesg = (f"{MARKER_LINE}\n(XEN)  key 'o' (ascii '6f') => dump iommu page tables\n"
             f"(XEN) AMD IOMMU d1 table has 3 levels\n{MARKER_LINE}\n")

    class Reached(Exception):
        pass

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        if stdin is not None and not isinstance(stdin, bytes):
            raise TypeError("memoryview: a bytes-like object is required, not 'str'")
        if obs == "xl-list":
            raise self.Reached(obs)
        canned = {("xl", "info"): self.xl_info, ("xl", "dmesg"): self.dmesg}.get(tuple(argv))
        if canned is None:
            return super().run(obs, argv, where, stdin, cwd, timeout)
        self.argvs.append(list(argv))
        self._record(obs, list(argv), where, 0, canned.encode(), b"", (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, 0, canned.encode(), b"")


class TimelineDouble(S08Double):
    """TEST DOUBLE of S08's dom0 that keeps one timeline of collect's records and the first word of each line it
    sends a probe session"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.timeline: list[str] = []

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        self.timeline.append(obs)
        return super().run(obs, argv, where, stdin, cwd, timeout)

    def session(self, obs, argv, where="dom0"):
        inner, timeline = super().session(obs, argv, where), self.timeline

        class Logged:   # TEST DOUBLE of collect.Session
            def command(self, line, result_key, timeout=600):
                timeline.append(f"{obs}: {line.split()[0]}")
                return inner.command(line, result_key, timeout)

            def __getattr__(self, name):
                return getattr(inner, name)

        return Logged()


class CellFails(Exception):
    pass


#: TEST DOUBLES of qvm-run sessions whose child, as qvm-run's qrexec-client, holds the session's pipes until it dies;
#: each writes that child's PID to the file it is given. HELD_RUN prints one OBS line; HELD_PROBE answers each command
#: with its result key, as lend-probe does, and exits once the child died.
HELD_RUN = ("import subprocess, sys\n"
            "child = subprocess.Popen(['sleep', '600'])\n"
            "open(sys.argv[1], 'w').write(str(child.pid))\n"
            "print('OBS thread=1 cpu=1 page=0 gen=1 seq=1', flush=True)\n"
            "child.wait()\n")
HELD_PROBE = ("import os, subprocess, sys, threading\n"
              "child = subprocess.Popen(['sleep', '600'])\n"
              "open(sys.argv[1], 'w').write(str(child.pid))\n"
              "KEYS = {'restrict': 'RESTRICT', 'open': 'OPEN', 'memfd': 'MEMFD', 'mmap': 'MMAP', 'slot-add': 'SLOT', "
              "'pattern': 'PATTERN'}\n"
              "def serve():\n"
              "    for line in sys.stdin:\n"
              "        print(KEYS.get((line.split() or [''])[0], 'USAGE') + ' result=ok', flush=True)\n"
              "threading.Thread(target=serve, daemon=True).start()\n"
              "child.wait()\n"
              "os._exit(0)\n")


def release(session) -> None:
    """ends a real collect.Session a test started, if collect left it open: its process, its readers and its pipes, so
    that no ResourceWarning lands in the test run's output"""
    session.proc.kill()
    session.proc.wait(10)
    for reader in session.readers:
        reader.join(10)
    for stream in (session.proc.stdin, session.proc.stdout, session.proc.stderr):
        if stream is not None and not stream.closed:
            stream.close()


def end_connection(pid_file: Path) -> None:
    """kills the held session's child named in pid_file, if it was started and still runs"""
    with contextlib.suppress(FileNotFoundError, ProcessLookupError, ValueError):
        os.kill(int(pid_file.read_text()), signal.SIGKILL)


class NoTrace:   # TEST DOUBLE of lab.Phase and lab.XenTrace: S08's tracing is not under test here
    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def stop(self):
        pass


class S10SlicedRaceTests(unittest.TestCase):
    """R6-R66 (qa round 6): S10's races other than lender-death run `lend-guest run ... sliced` on their throwaway's 4
    vCPUs, and collect fires a race's trigger only once every thread of its run printed its first OBS line"""

    @staticmethod
    def obs(thread: int) -> str:
        return f"OBS thread={thread} cpu={thread} page={1024 * thread} gen=1 seq=0"

    def race(self, race: str, lines: list, vcpu_counts: dict | None = None) -> dict:
        """collect's `race` alone, throwaway lend-t-<race>, until its trigger reaches the probe: the run's double returns
        `lines` in turn to each expect (None: no line within its timeout). What collect sent the probe and the OBS lines
        it read, in order; the run's command; how collect ended (`triggered` or its SystemExit); its records"""
        seen, runs, closed = [], [], []
        trigger = {"del": "slot-del 1", "munmap": "munmap d", "exec": "exec", "close": "close-lending"}[race]

        class Triggered(Exception):
            pass

        class RaceDouble(LenderDouble):
            def session(self, obs, argv, where="dom0"):
                double = super().session(obs, argv, where)
                if obs == f"{race}/guest":
                    runs.append(argv[-1])

                    def expect(pattern, timeout=120):
                        line = lines.pop(0) if lines else None
                        seen.extend([line] if line else [])
                        return line
                    double.expect = expect
                elif obs == f"{race}/probe":
                    def command(line, result_key, timeout=600):
                        seen.append(line)
                        if line == trigger:
                            raise Triggered()
                    double.command = command
                return double

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation, "Phase", NoTrace), \
                mock.patch.object(isolation.time, "sleep", lambda s: None), \
                mock.patch.object(isolation, "end_session", lambda session, timeout: closed.append(timeout)):
            col = RaceDouble(Path(tmp), "S10", {**S10_CFG, "borrowers": {race: f"lend-t-{race}"}},
                             names={XID: f"lend-t-{race}"})
            col.flags, col.vcpu_counts = {"race": race}, vcpu_counts or {}
            try:
                isolation.s10(col)
                end = "returned"
            except Triggered:
                end = "triggered"
            except SystemExit as stop:
                end = str(stop)
            records = {str(p.relative_to(col.private)): p.read_text() for p in col.private.rglob("*")
                       if p.is_file() and p.suffix in ("", ".stdout")}
        sent = seen[seen.index("pattern d 1") + 1:] if "pattern d 1" in seen else seen
        return {"sent": sent, "runs": runs, "end": end, "records": records, "closed": closed, "argvs": col.argvs}

    def test_s10_fires_a_race_only_after_every_thread_touched_the_window(self):
        # the live S10 pre-fix run: slot-del reached the lender 46 us after the run's first OBS line, while the other
        # thread had not faulted yet. Thread 3 prints its first OBS line last, after threads 0, 2 and 1
        got = self.race("del", [self.obs(t) for t in (0, 2, 1, 3)])
        self.assertEqual((got["sent"], got["end"]), ([self.obs(0), self.obs(2), self.obs(1), self.obs(3), "slot-del 1"],
                                                      "triggered"))
        self.assertEqual(got["runs"], [f"{TOOLS['lend_guest']} run 0 4096 4 1000 sliced"])
        self.assertEqual(got["records"]["borrowers/lend-t-del/vcpus.stdout"], "4\n")

    def test_s10_stops_before_a_race_whose_throwaway_has_another_vcpu_count(self):
        got = self.race("del", [self.obs(t) for t in range(4)], vcpu_counts={"lend-t-del": 2})
        self.assertIn("del: throwaway lend-t-del has vcpus 2, not the 4 its run pins a thread on", got["end"])
        self.assertEqual((got["runs"], got["sent"]), ([], []))   # no probe and no run started

    def test_s10_stops_a_race_whose_thread_never_touches_the_window_before_its_trigger(self):
        # R6-R66: every race takes lender-death's touched-timeout path (R6-R32, R6-R42, R6-R49): its throwaway ends first,
        # then the run and the probe within TOUCHED_CLOSE_S, and collect stops without the trigger
        got = self.race("munmap", [self.obs(0), self.obs(1), self.obs(2), None])
        self.assertEqual(got["sent"], [self.obs(0), self.obs(1), self.obs(2)])
        self.assertIn("munmap: the run's thread on vCPU [3] printed no OBS line within 120 s", got["end"])
        self.assertEqual(got["records"]["munmap/touched-timeout"], "no OBS line from the run's thread on vCPU [3] within "
                         "120 s: collect stopped before the munmap race's trigger\n")
        self.assertIn(["xl", "destroy", str(XID)], got["argvs"])
        self.assertEqual(got["closed"], [isolation.TOUCHED_CLOSE_S] * 2)


class ChainTests(unittest.TestCase):
    """R6-R53 (qa round 6): the traced phases whose boundary can hold the events under test are chained (RAW-FORMAT.md
    3.1): the earlier leaves Xen tracing on, the later takes every record from there"""

    def test_s05_and_s06_chain_their_phases(self):
        calls = []

        class Recording(NoTrace):   # TEST DOUBLE of lab.Phase: only the chain flags are under test
            def __init__(self, col, phase, mask=None, inner=None, first=True, last=True):
                calls.append((phase, first, last))

        class ProbeDouble:   # TEST DOUBLE of lend-probe's session
            proc = mock.Mock(pid=2841)

            def command(self, line, result_key, timeout=600):
                return f"{result_key} result=ok"

            def close(self, timeout=600):
                return 0

        cfg = {"borrower": "lend-borrower-a", "truncate_borrower": "lend-borrower-b", "target_node": 1,
               "expect": {"slot": 1, "pages": 16}}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(memory, "Phase", Recording), \
                mock.patch.object(memory, "lender_probe", lambda col, obs: ProbeDouble()), \
                mock.patch.object(memory, "guest", lambda col, obs, vm, args: None), \
                mock.patch.object(memory, "lend_memfd", lambda *args, **kwargs: None), \
                mock.patch.object(memory, "borrower_facts", lambda col, vm: None), \
                mock.patch.object(memory, "expected_window", lambda col, obs, vm: (XID, 0x140000, 256)), \
                mock.patch.object(memory, "page_refs", lambda *args, **kwargs: [0x10]), \
                mock.patch.object(memory, "lend_window", lambda *args: 9), \
                mock.patch.object(memory, "resolved_frames", lambda *args: []), \
                mock.patch.dict(os.environ, {"LEND_QA_STAGE": "pageout,move-pages,truncate"}):
            memory.s05(Dom0Double(Path(tmp) / "s05", cfg))
            s06 = Dom0Double(Path(tmp) / "s06")
            s06.flags = {"evict": "vram,gtt"}
            memory.s06_lend_and_evict(s06, "lend-borrower-a", XID, 0x140000, 256, 1, 8192, "/sys/kernel/debug/dri/0")
        self.assertEqual(calls, [("pageout/setup", True, False), ("pageout/operation", False, True),
                                 ("move-pages/setup", True, False), ("move-pages/operation", False, True),
                                 ("truncate", True, True), ("setup", True, False), ("evict-vram", False, False),
                                 ("evict-gtt", False, False), ("gpu-move", False, True)])


class S07SweepTests(unittest.TestCase):
    def test_s07_sweep_touches_every_page_of_its_slot_by_default(self):
        # R6-R55: with no sweep_touch_pages in the context, the guest reads every page of the sweep slot before the
        # sweep, so the sweep revokes a fully lent window
        guests = []

        class ProbeDouble:   # TEST DOUBLE of lend-probe's session: every command and the rounds succeed
            proc = mock.Mock(pid=2841)

            def command(self, line, result_key, timeout=600):
                return f"{result_key.split('|')[0]} result=ok"

            def send(self, line):
                pass

            def expect(self, pattern, timeout=120):
                return "ROUNDS done=1 result=ok"

            def close(self, timeout=600):
                return 0

        class RunnerDouble:   # TEST DOUBLE of a round part's lend-guest run: it saw both hot pages
            def __init__(self):
                self.pages = iter(range(2))

            def expect(self, pattern, timeout=120):
                return f"OBS thread=0 cpu=0 page={next(self.pages, 0)} gen=1 seq=1"

            def close(self, timeout=600):
                return 0

        class Col(LenderDouble):   # TEST DOUBLE: the round parts' runs are RunnerDoubles
            def session(self, obs, argv, where="dom0"):
                return RunnerDouble()

        cfg = {"borrower": "lend-borrower-a", "slot": 1, "guest_run_ms": 1000}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(memory, "Phase", NoTrace), \
                mock.patch.object(memory, "fault_events_off", lambda col, rel: contextlib.nullcontext()), \
                mock.patch.object(memory, "lender_probe", lambda col, obs: ProbeDouble()), \
                mock.patch.object(memory, "guest", lambda col, obs, vm, args: guests.append((obs, args))), \
                mock.patch.object(memory, "lend_memfd", lambda *args, **kwargs: None), \
                mock.patch.object(memory, "borrower_facts", lambda col, vm: None), \
                mock.patch.object(memory, "expected_window", lambda col, obs, vm: (XID, 0x140000, 4096)):
            col = Col(Path(tmp), "S07", cfg)
            col.flags = {"hot_pages": "2", "rounds": "1", "vcpus": "1"}
            memory.s07(col)
        self.assertEqual(guests, [("sweep/guest", "check 0 4096 1")])


class S10LiveFixTests(unittest.TestCase):
    """R6-R68, R6-R69 (qa round 6): the S10 collector fixes of the live S10 pre-fix run: how the reads after the
    lender's death call qvm-run, and what S10 waits for before its after-baselines"""

    def test_s10_post_death_reads_make_qvm_run_say_not_started(self):
        # R6-R68: qvm-run says "Qube '<qube>' not started" only at verbosity 1 or more, and -p lowers its default of 1 by
        # one (qubes-core-admin-client qvm_run.py), so a read of a borrower Xen crashed says it only with -v
        class Stopped(LenderDouble):   # TEST DOUBLE: qvm-run --no-autostart of a stopped borrower, answered as qvm-run does
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if argv[0] == "qvm-run" and "lend-t-ldeath" in argv:
                    verbose = 1 + argv.count("-v") - argv.count("-p")
                    err = b"Qube 'lend-t-ldeath' not started\n" if verbose > 0 else b""
                    self.argvs.append(list(argv))
                    self._record(obs, list(argv), where, 1, b"", err, (0, 0), (0, 0))
                    return subprocess.CompletedProcess(argv, 1, b"", err)
                return super().run(obs, argv, where, stdin, cwd, timeout)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None), \
                contextlib.redirect_stderr(io.StringIO()):
            col = Stopped(Path(tmp), "S10", S10_CFG, names=THROWAWAYS)
            isolation.after_lender_death(col, "lender-death", ("lend-t-ldeath", XID), ("lend-driver", 26), 64)
            reads = {which: (json.loads((col.private / f"lender-death/access-{which}.cmd.json").read_text()),
                             (col.private / f"lender-death/access-{which}.stderr").read_bytes()) for which in ("other", "faulted")}
        self.assertEqual({which: (rec["argv"][:5], rec["rc"], err) for which, (rec, err) in reads.items()},
                         {which: (["qvm-run", "-v", "-p", "--no-gui", "--no-autostart"], 1, b"Qube 'lend-t-ldeath' not started\n")
                          for which in ("other", "faulted")})

    @staticmethod
    def answer(col, obs, argv, where, out: bytes):
        """A double's canned answer, recorded as collect records it"""
        col.argvs.append(list(argv))
        col._record(obs, list(argv), where, 0, out, b"", (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, 0, out, b"")

    def test_s10_lists_a_stopped_instances_units_once_they_are_inactive(self):
        # R6-R69: a stopped instance's units stop on their own after the destroy; collect lists them, systemctl show
        # only, until they did, then <sub>/units and the threads
        answer = self.answer

        class Stopping(LenderDouble):   # TEST DOUBLE: the GPU server unit is still active for 3 listings, then inactive
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if argv[:2] != ["systemctl", "show"]:
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                state = (b"active\nControlGroup=/system.slice/qubes-virtgpu-host@25.service\n"
                         if sum(a[:2] == ["systemctl", "show"] for a in self.argvs) < 3 else b"inactive\nControlGroup=\n")
                return answer(self, obs, argv, where, b"Id=qubes-virtgpu-host@25.service\nActiveState=" + state)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None), \
                contextlib.redirect_stderr(io.StringIO()):
            col = Stopping(Path(tmp), "S10", S10_CFG)
            isolation.stopped_units(col, "borrower-death", 25)
            polls = sorted(p.name for p in (col.private / "borrower-death").glob("units-*.cmd.json"))
            last = (col.private / "borrower-death/units.stdout").read_text()
        self.assertEqual(polls, [f"units-{n}.cmd.json" for n in range(4)])
        self.assertIn("ActiveState=inactive\n", last)
        self.assertEqual(col.argvs, [[*isolation.UNITS_SHOW, "qubes-virtgpu-host@25.service"]] * 5
                         + [["ps", "-e", "-L", "-o", "pid=,lwp=,unit=,comm="]])

    def test_s10_reads_refcnt_after_once_the_count_is_back_and_steady(self):
        # R6-R69: once S10's domains went, xen_privcmd's count reads 50 twice before it is back at 44: refcnt-after comes
        # only after two reads in a row, SETTLE_S s apart, gave the count before
        answer = self.answer

        class Settling(LenderDouble):   # TEST DOUBLE: the count is 44 before S10, then 50, 50, and 44 from then on
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.counts, self.seen = ["44", "50", "50"], []

            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                self.seen.append(obs)
                if argv != isolation.REFCNT:
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                return answer(self, obs, argv, where, f"{self.counts.pop(0) if self.counts else '44'}\n".encode())

        sleeps = []
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", sleeps.append), \
                mock.patch.object(isolation, "kunit_cite", lambda col, suites: None), contextlib.redirect_stderr(io.StringIO()):
            col = Settling(Path(tmp), "S10", S10_CFG)
            col.run("baseline/refcnt-before", isolation.REFCNT)
            isolation.end_s10(col, S10_CFG, {}, 1)
            after = (col.private / "baseline/refcnt-after.stdout").read_text()
        self.assertEqual([obs for obs in col.seen if "refcnt" in obs],
                         ["baseline/refcnt-before", *(f"end/refcnt-{n}" for n in range(4)), "baseline/refcnt-after"])
        self.assertEqual(after, "44\n")
        self.assertEqual(sleeps, [isolation.SETTLE_S] * 3)

    def test_s10_goes_on_to_its_after_baselines_when_units_stay_up(self):
        # R6-R69: a unit of an S10 domain still running after UNITS_GONE_READS listings is S10's result (workers-gone),
        # so collect writes it to end/units-left and goes on; the listings name every S10 domain that ran
        answer = self.answer

        class Up(LenderDouble):   # TEST DOUBLE: the lender-death borrower's frontend unit never stops
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if argv[:2] != ["systemctl", "show"]:
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                unit = f"xen-vhost-frontend@{XID}.service"
                return answer(self, obs, argv, where,
                              f"Id={unit}\nActiveState=active\nControlGroup=/system.slice/{unit}\n".encode())

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None), \
                mock.patch.object(isolation, "kunit_cite", lambda col, suites: None), contextlib.redirect_stderr(io.StringIO()):
            col = Up(Path(tmp), "S10", S10_CFG, doms={"lend-driver": 26})
            col.run("lender-death/window-xid", ["xl", "domid", "lend-t-ldeath"])
            col.lender_up = True
            col.run("lender-death/lender-xid", ["xl", "domid", "lend-driver"])
            isolation.end_s10(col, S10_CFG, {}, 1)
            left = path.read_text() if (path := col.private / "end/units-left").is_file() else ""
        self.assertIn(f"xen-vhost-frontend@{XID}.service", left)
        self.assertEqual([a for a in col.argvs if a[:2] == ["systemctl", "show"]],
                         [[*isolation.UNITS_SHOW, f"*@{XID}.service", "*@26.service"]] * isolation.UNITS_GONE_READS)
        self.assertIn(isolation.REFCNT, col.argvs)

    def test_s10_goes_on_to_its_after_baselines_when_the_count_never_settles(self):
        # R6-R69: a privcmd reference still held after REFCNT_READS reads is S10's result (back-to-baseline), so collect
        # writes the reads and who holds /dev/xen/privcmd to end/refcnt-unsettled and goes on
        answer = self.answer
        holder = f"pid=50798 unit=xen-vhost-frontend@{XID}.service comm=xen-vhost-front fds=1\nEND\n".encode()

        class Held(LenderDouble):   # TEST DOUBLE: a frontend keeps one privcmd reference more than before S10
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if argv == isolation.REFCNT:
                    return answer(self, obs, argv, where, b"44\n" if obs == "baseline/refcnt-before" else b"45\n")
                if argv[:2] == ["sh", "-c"] and "/dev/xen/privcmd" in argv[2]:   # the holders listing
                    return answer(self, obs, argv, where, holder)
                return super().run(obs, argv, where, stdin, cwd, timeout)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation.time, "sleep", lambda s: None), \
                mock.patch.object(isolation, "kunit_cite", lambda col, suites: None), contextlib.redirect_stderr(io.StringIO()):
            col = Held(Path(tmp), "S10", S10_CFG)
            col.run("baseline/refcnt-before", isolation.REFCNT)
            isolation.end_s10(col, S10_CFG, {}, 1)
            unsettled = path.read_text() if (path := col.private / "end/refcnt-unsettled").is_file() else ""
            reads = len(list((col.private / "end").glob("refcnt-*.cmd.json")))
            listed = [p.is_file() for p in (col.private / "end/privcmd-holders.cmd.json",
                                            col.private / "baseline/privcmd-holders-after.cmd.json")]
        self.assertIn(f"unit=xen-vhost-frontend@{XID}.service", unsettled)
        self.assertEqual(reads, isolation.REFCNT_READS)
        self.assertEqual(listed, [True, True])
        self.assertEqual(col.argvs[-4:-2], [isolation.REFCNT, isolation.PRIVCMD_HOLDERS])


class S07TouchTests(unittest.TestCase):
    def test_s07_sweep_touch_runs_with_the_per_fault_tracepoints_off(self):
        # R6-R70: the guest faults the whole sweep slot in with privcmd's fault, resolve and reply tracepoints off, and
        # they are on again before the probe's sweep
        events = ("privcmd_lend_fault", "privcmd_lend_resolve", "privcmd_lend_reply", "privcmd_lend_revoke")
        seen, sent = [], []

        class ProbeDouble:   # TEST DOUBLE of lend-probe's session: every command and the rounds succeed
            proc = mock.Mock(pid=2841)

            def command(self, line, result_key, timeout=600):
                if line.startswith("sweep"):
                    sent.append(switches())
                return f"{result_key.split('|')[0]} result=ok"

            def send(self, line):
                pass

            def expect(self, pattern, timeout=120):
                return "ROUNDS done=1 result=ok"

            def close(self, timeout=600):
                return 0

        class RunnerDouble:   # TEST DOUBLE of a round part's lend-guest run: it saw both hot pages
            def __init__(self):
                self.pages = iter(range(2))

            def expect(self, pattern, timeout=120):
                return f"OBS thread=0 cpu=0 page={next(self.pages, 0)} gen=1 seq=1"

            def close(self, timeout=600):
                return 0

        class Col(LenderDouble):   # TEST DOUBLE: the round parts' runs are RunnerDoubles
            def session(self, obs, argv, where="dom0"):
                return RunnerDouble()

        with tempfile.TemporaryDirectory() as tmp:
            tracefs = Path(tmp) / "tracing"
            for event in events:
                (tracefs / "events/xen_privcmd" / event).mkdir(parents=True)
                (tracefs / "events/xen_privcmd" / event / "enable").write_text("1\n")

            def switches() -> dict:
                return {e: (tracefs / "events/xen_privcmd" / e / "enable").read_text().strip() for e in events}
            cfg = {"borrower": "lend-borrower-a", "slot": 1, "guest_run_ms": 1000}
            with mock.patch.object(memory, "TRACEFS", tracefs, create=True), mock.patch.object(lab, "TRACEFS", tracefs), \
                    mock.patch.object(memory, "Phase", NoTrace), \
                    mock.patch.object(memory, "lender_probe", lambda col, obs: ProbeDouble()), \
                    mock.patch.object(memory, "guest", lambda col, obs, vm, args: seen.append((obs, switches()))), \
                    mock.patch.object(memory, "lend_memfd", lambda *args, **kwargs: None), \
                    mock.patch.object(memory, "borrower_facts", lambda col, vm: None), \
                    mock.patch.object(memory, "expected_window", lambda col, obs, vm: (XID, 0x140000, 4096)):
                col = Col(Path(tmp) / "case", "S07", cfg)
                col.flags = {"hot_pages": "2", "rounds": "1", "vcpus": "1"}
                memory.s07(col)
        on = dict.fromkeys(events, "1")
        self.assertEqual(seen, [("sweep/guest", {**on, "privcmd_lend_fault": "0", "privcmd_lend_resolve": "0",
                                                 "privcmd_lend_reply": "0"})])
        self.assertEqual(sent, [on])


class S06RefsTests(unittest.TestCase):
    """R6-B3 (qa round 6): S06 counts the BO's page references after each eviction step's borrower fault, and before the
    next step's fault on the frames counted the step before"""

    def test_s06_measures_each_placement_on_the_frames_its_phase_resolved(self):
        # R6-B3, R6-R58: after each phase, still lent, S06 measures the BO's pages on the frames the lend path resolved
        # in it: after setup, after each eviction (from the second on, before the borrower faults, also the step before's
        # frames once this move revoked them), and after the GPU use
        order, calls = [], []
        resolved = {"setup": [("iomem", 0x105DE00)], "evict-vram": [("ram", 0xD0C600)], "evict-gtt": [("ram", 0xD0C601)],
                    "gpu-move": [("iomem", 0x105F600)]}

        class ProbeDouble:   # TEST DOUBLE of lend-probe's session
            proc = mock.Mock(pid=2841)

            def command(self, line, result_key, timeout=600):
                order.append(line.split()[0])

            def close(self, timeout=600):
                return 0

        class Phases(NoTrace):   # TEST DOUBLE of lab.Phase: keeps when each phase ends
            def __init__(self, col, phase, *args, **kwargs):
                self.phase = phase

            def __exit__(self, *exc):
                order.append(f"end:{self.phase}")
                return False

        def page_refs(col, when, step, pid, size, frames):
            calls.append((when, step, pid, size, frames))
            order.append(f"refs/{when}-{step}")
            return list(frames)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(memory, "Phase", Phases), \
                mock.patch.object(memory, "lender_probe", lambda col, obs: ProbeDouble()), \
                mock.patch.object(memory, "guest", lambda col, obs, vm, args: order.append(obs)), \
                mock.patch.object(memory, "lend_window", lambda col, phase, xid, first_gfn, nr: 9), \
                mock.patch.object(memory, "resolved_frames",
                                  lambda col, phase, window, first_gfn, pages: resolved[phase] if window == 9 else []), \
                mock.patch.object(memory, "page_refs", page_refs):
            col = Dom0Double(Path(tmp))
            col.flags = {"evict": "vram,gtt"}
            run = col.run
            col.run = lambda obs, argv, *args, **kwargs: (order.append(obs), run(obs, argv, *args, **kwargs))[1]
            memory.s06_lend_and_evict(col, "lend-borrower-a", XID, 0x140000, 256, 1, 8192, "/sys/kernel/debug/dri/0")
        self.assertEqual([o for o in order if o.startswith(("evict-", "guest-check-", "refs/", "end:", "gem-info-after-"))],
                         ["guest-check-setup", "end:setup", "refs/during-setup", "evict-vram", "guest-check-vram",
                          "end:evict-vram", "refs/during-vram", "gem-info-after-vram", "evict-gtt", "refs/before-gtt",
                          "guest-check-gtt", "end:evict-gtt", "refs/during-gtt", "gem-info-after-gtt", "guest-check-gpu",
                          "end:gpu-move", "refs/during-gpu", "gem-info-after-gpu"])
        self.assertEqual([(when, step, frames) for when, step, _, _, frames in calls],
                         [("during", "setup", resolved["setup"]), ("during", "vram", resolved["evict-vram"]),
                          ("before", "gtt", resolved["evict-vram"]), ("during", "gtt", resolved["evict-gtt"]),
                          ("during", "gpu", resolved["gpu-move"])])


SWAPS = "Filename\t\t\t\tType\t\tSize\t\tUsed\t\tPriority\n/dev/dm-1  partition\t8388604\t\t0\t\t-2\n"
UNIT_CGROUP = "/system.slice/lend-qa-lender.scope"
#: the lender unit's memory.stat before each reclaim ask of a move and after the last (review 2 F1): the BO's and the GUP
#: control's pages in shmem; three pages in the swap cache after the first ask; none left after the second
UNIT_STATS = ("anon 1105920\nfile 0\nshmem 266240\nswapcached 0\n", "anon 8192\nfile 0\nshmem 0\nswapcached 12288\n",
              "anon 12288\nfile 0\nshmem 0\nswapcached 0\n")
EAGAIN_ERR = "sh: line 1: echo: write error: Resource temporarily unavailable\n"


class S06IntelDouble(LenderDouble):
    """TEST DOUBLE of an Intel host's dom0 for S06 (allgpu, PLAN A3): /proc/swaps lists `swaps`, the root cgroup offers
    `controllers`, the lender's unit has a cgroup whose memory.reclaim is writable when `reclaim`, and its memory.stat
    prints UNIT_STATS in turn, the n-th for memory-stat-<move>-<n> (the last for every later n), or the first for every n
    unless `drains`. Each move's first reclaim ask answers EAGAIN. `cpus` keeps the CPU affinity collect had for each
    command it ran"""

    def __init__(self, root: Path, swaps: str = SWAPS, controllers: str = "cpuset cpu io memory pids\n", reclaim=True,
                 drains=True, stats=UNIT_STATS):
        super().__init__(root, "S06", {"borrower": "lend-borrower-a", "bo_bytes": 8192,
                                       "expect": {"slot": 1, "gpu_pci_slot": "0000:00:02.0"},
                                       "window_lender_unit": WINDOW_LENDER_UNIT})
        self.vendor, self.swaps, self.controllers, self.reclaim = "intel", swaps, controllers, reclaim
        self.drains, self.stats, self.cpus = drains, stats, {}

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        self.cpus[obs] = os.sched_getaffinity(0)
        canned = {"/proc/swaps": self.swaps, "/sys/fs/cgroup/cgroup.controllers": self.controllers}
        rc, err = 0, ""
        if argv[:2] == ["systemctl", "show"]:
            out = f"{UNIT_CGROUP}\n"
        elif argv[:2] == ["test", "-w"]:
            rc, out = (0 if self.reclaim else 1), ""
        elif argv == ["cat", f"/sys/fs/cgroup{UNIT_CGROUP}/memory.stat"]:
            n = int(obs.rsplit("-", 1)[1])
            out = self.stats[min(n, len(self.stats)) - 1 if self.drains else 0]
        elif argv[-1] == f"/sys/fs/cgroup{UNIT_CGROUP}/memory.reclaim" and obs.endswith("-1"):
            rc, out, err = 1, "", EAGAIN_ERR
        elif argv[0] == "cat" and argv[-1] in canned:
            out = canned[argv[-1]]
        else:
            return super().run(obs, argv, where, stdin, cwd, timeout)
        self.argvs.append(list(argv))
        self._record(obs, list(argv), where, rc, out.encode(), err.encode(), (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, rc, out.encode(), err.encode())


@mock.patch.object(lab, "ftrace_start", never_trace)
@mock.patch.object(lab, "trace_preflight", no_trace_preflight)
@mock.patch.object(lab, "tracing", lambda col: contextlib.nullcontext())
class S06IntelTests(unittest.TestCase):
    """allgpu (PLAN A3): S06 on an Intel host: what collect checks before it changes anything, the lender's unit, and
    the two shrink-and-reclaim moves around the lender's GPU batch"""

    def setUp(self):
        # review 2 F2: collect pins this process while it reclaims; whatever a test leaves pinned, the next starts free
        self.affinity = os.sched_getaffinity(0)
        self.addCleanup(os.sched_setaffinity, 0, self.affinity)

    def moves(self, col):
        """memory.s06_i915 on col, with its probe, phases and guest checks as TEST DOUBLES; self.order keeps every step,
        returns the probe's scopes and the phases' names and chain flags"""
        order, scopes, phases = [], [], []
        self.order = order

        class ProbeDouble:   # TEST DOUBLE of lend-probe's session
            proc = mock.Mock(pid=2841)

            def command(self, line, result_key, timeout=600):
                order.append(line)
                # round 6: the BO's mapping has tag 3 here, so a guest check of the tag shows apart from one of 1
                return {"BO": "BO name=b bytes=8192 domain=system handle=1 fd=5 result=ok",
                        "MMAP": "MMAP id=4 name=b prot=rw addr=0x7f3c00000000 len=8192 tag=3 result=ok",
                        "GUP_CONTROL": "GUP_CONTROL name=g pid=2841 result=ok"}.get(result_key, f"{result_key} result=ok")

            def close(self, timeout=600):
                return 0

        class Phases(NoTrace):   # TEST DOUBLE of lab.Phase: its name and chain flags, and when it ends
            def __init__(self, col, phase, mask=None, inner=None, first=True, last=True):
                self.phase = phase
                phases.append((phase, first, last))

            def __exit__(self, *exc):
                order.append(f"end:{self.phase}")
                return False

        def lender_probe(col, obs, user=None, scope=()):
            scopes.append(list(scope))
            return ProbeDouble()

        refused = self.refused_hold

        class HeldDouble:   # TEST DOUBLE of the displacement's lend-probe session (review 2 F2)
            def __init__(self, obs):
                self.obs = obs

            def command(self, line, result_key, timeout=600):
                order.append(f"{self.obs}: {line}")
                if refused and line.split()[1] == "hold-i915":
                    return f"HOLD pages={line.split()[2]} held=12 result=error errno=ENOMEM"
                return f"{result_key} result=ok"

            def close(self, timeout=600):
                order.append(f"close:{self.obs}")
                return 0

        def displacement(col, obs, user=None, scope=()):
            order.append(f"start:{obs}")
            self.started[obs] = os.sched_getaffinity(0)
            return HeldDouble(obs)

        def guest(col, obs, vm, args):
            order.append(obs)
            self.guest_args[obs] = args
            if obs == self.failing_check:
                raise SystemExit(f"lend-qa S06: {obs} failed")

        self.started, self.guest_args = {}, {}
        run = col.run
        col.run = lambda obs, argv, *args, **kwargs: (order.append(obs), run(obs, argv, *args, **kwargs))[1]
        with mock.patch.object(memory, "Phase", Phases), mock.patch.object(memory, "lender_probe", lender_probe), \
                mock.patch.object(memory, "probe", displacement), mock.patch.object(memory, "guest", guest), \
                mock.patch.object(memory, "RECLAIM_WAIT", 0):
            memory.s06_i915(col, "lend-borrower-a", XID, 0x140000, 256, 1, 8192, "/sys/kernel/debug/dri/0")
        return scopes, phases

    failing_check = None
    refused_hold = False

    def test_s06_intel_moves_in_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = S06IntelDouble(Path(tmp))
            scopes, phases = self.moves(col)
            argvs = {obs: json.loads((col.private / f"{obs}.cmd.json").read_text())["argv"] for obs in self.order
                     if (col.private / f"{obs}.cmd.json").is_file()}
        self.assertEqual(scopes, [LENDER_SCOPE])
        self.assertEqual(phases, [("setup", True, False), ("shrink-1", False, False), ("shrink-2", False, True)])
        moves = ("lender-", "drop-caches-", "memory-stat-", "reclaim-", "fdinfo-after-", "guest-check-", "end:", "cpu-",
                 "start:", "close:", "displace-")

        def move(step):
            held = f"displace-{step}"
            return [f"drop-caches-{step}", f"cpu-{step}", f"start:{held}", f"memory-stat-{step}-1", f"reclaim-{step}-1",
                    f"memory-stat-{step}-2", f"reclaim-{step}-2", f"memory-stat-{step}-3",
                    # review 3 F1: 4096 i915 objects of one page each, then a memfd of as many pages
                    # round 6 (review 5 F1): each command with its id; the memfd filled with its mapping's tag
                    *(f"{held}: {line}" for line in ("id=1 hold-i915 4096", "id=2 memfd m 4096", "id=3 mmap m rw",
                                                     "id=4 pattern m")),
                    f"fdinfo-after-{step}", f"guest-check-{step}", f"close:{held}", f"end:{step}"]
        self.assertEqual([o for o in self.order if o.startswith(moves) or o in ("id=10 gpu-batch", "id=11 readback b")],
                         ["lender-cgroup", "lender-reclaim", "guest-check-setup", "end:setup", *move("shrink-1"),
                          "id=10 gpu-batch", *move("shrink-2"), "id=11 readback b"])
        # round 6 (review 5 F1): the lender's commands, each with its id, the BO filled and read back with its mapping's
        # tag, which every guest check reads
        self.assertEqual([o for o in self.order if o.startswith("id=")],
                         [f"id=1 restrict {XID}", f"id=2 open {XID} 0x140000 256", "id=3 bo-i915 b 8192", "id=4 mmap b rw",
                          "id=5 slot-add 1 b 0x140000 2 rw", "id=6 pattern b", "id=7 memfd g 1", "id=8 mmap g rw",
                          "id=9 gup-control g", "id=10 gpu-batch", "id=11 readback b"])
        self.assertEqual(self.guest_args, {obs: "check 0 2 3" for obs in ("guest-check-setup", "guest-check-shrink-1",
                                                                           "guest-check-shrink-2")})
        cgroup = f"/sys/fs/cgroup{UNIT_CGROUP}"
        self.assertEqual(argvs["drop-caches-shrink-1"],
                         ["sh", "-c", WRITE, "sh", "0x68", "/sys/kernel/debug/dri/0/i915_gem_drop_caches"])
        self.assertEqual(argvs["memory-stat-shrink-2-1"], ["cat", f"{cgroup}/memory.stat"])
        # review 2 F1: each ask is the unit's anon + shmem + swapcached of the memory.stat right before it
        self.assertEqual(argvs["reclaim-shrink-2-1"], ["sh", "-c", WRITE, "sh", "1372160 swappiness=max",
                                                       f"{cgroup}/memory.reclaim"])
        self.assertEqual(argvs["reclaim-shrink-2-2"], ["sh", "-c", WRITE, "sh", "20480 swappiness=max",
                                                       f"{cgroup}/memory.reclaim"])
        self.assertEqual(argvs["fdinfo-after-shrink-1"], ["cat", "/proc/2841/fdinfo/5"])

    def test_s06_intel_reclaims_and_displaces_on_one_cpu(self):
        # review 2 F2: the asks and the displacement probe's start run on one CPU of collect's affinity, and collect gets
        # its affinity back once the probe started
        allowed = self.affinity
        self.assertGreater(len(allowed), 1, "a pin to one CPU shows only where the process may run on two")
        with tempfile.TemporaryDirectory() as tmp:
            col = S06IntelDouble(Path(tmp))
            self.moves(col)
        one = {min(allowed)}
        for step in ("shrink-1", "shrink-2"):
            self.assertEqual(self.started[f"displace-{step}"], one)
            for obs in (f"cpu-{step}", f"memory-stat-{step}-1", f"reclaim-{step}-1", f"reclaim-{step}-2",
                        f"memory-stat-{step}-3"):
                self.assertEqual(col.cpus[obs], one, obs)
            self.assertEqual(col.cpus[f"fdinfo-after-{step}"], allowed)
            self.assertEqual(col.cpus[f"drop-caches-{step}"], allowed)
        self.assertEqual(os.sched_getaffinity(0), allowed)

    def test_s06_intel_reclaim_gives_up_after_its_asks(self):
        # review 2 F1: a unit that never drains gets RECLAIM_ATTEMPTS asks and a last memory.stat, and collect goes on,
        # for verify to fail the move
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(memory, "RECLAIM_ATTEMPTS", 3):
            col = S06IntelDouble(Path(tmp), drains=False)
            self.moves(col)
        asks = [o for o in self.order if o.startswith("reclaim-shrink-1-")]
        stats = [o for o in self.order if o.startswith("memory-stat-shrink-1-")]
        self.assertEqual(asks, ["reclaim-shrink-1-1", "reclaim-shrink-1-2", "reclaim-shrink-1-3"])
        self.assertEqual(stats, [f"memory-stat-shrink-1-{n}" for n in (1, 2, 3, 4)])
        self.assertIn("guest-check-shrink-2", self.order)

    def test_s06_drained_reads(self):
        # review 2 F1: a move's reads drain with no shmem left and the swap cache empty, or settled over RECLAIM_SETTLED
        # reads before the last, none of which had shmem
        shmem, empty = "anon 0\nshmem 4096\nswapcached 0\n", "anon 0\nshmem 0\nswapcached 0\n"
        left, both = "anon 0\nshmem 0\nswapcached 4096\n", "anon 0\nshmem 4096\nswapcached 4096\n"
        with mock.patch.object(common, "RECLAIM_SETTLED", 3):
            self.assertTrue(common.drained([shmem, empty]))
            self.assertFalse(common.drained([empty, shmem]))
            self.assertTrue(common.drained([shmem, left, left, left, left]))
            self.assertFalse(common.drained([left, left, left]))
            self.assertFalse(common.drained([left, left, both, left, left]))

    def test_s06_intel_reclaim_stops_once_the_swap_cache_settled(self):
        # review 2 F1: no shmem left, and the same swap-cached bytes over RECLAIM_SETTLED asks: no ask can free those
        settled = "anon 8192\nfile 0\nshmem 0\nswapcached 12288\n"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(common, "RECLAIM_SETTLED", 3):
            self.moves(S06IntelDouble(Path(tmp), stats=(UNIT_STATS[0], settled)))
        self.assertEqual([o for o in self.order if o.startswith(("memory-stat-shrink-1-", "reclaim-shrink-1-"))],
                         [f"{what}-shrink-1-{n}" for n in (1, 2, 3, 4) for what in ("memory-stat", "reclaim")]
                         + ["memory-stat-shrink-1-5"])

    def test_s06_intel_displacement_ends_when_a_step_fails(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit):
            self.failing_check = "guest-check-shrink-1"
            self.moves(S06IntelDouble(Path(tmp)))
        failed = self.order.index("guest-check-shrink-1")
        self.assertEqual(self.order[failed + 1:], ["close:displace-shrink-1", "end:shrink-1"])

    def test_s06_intel_displacement_ends_when_the_reclaim_stops(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            self.moves(S06IntelDouble(Path(tmp), stats=("anon 1105920\nfile 0\nshmem 266240\n",)))
        self.assertIn("swapcached", str(stop.exception))
        self.assertEqual(self.order[-3:], ["memory-stat-shrink-1-1", "close:displace-shrink-1", "end:shrink-1"])

    def test_s06_intel_stops_when_the_displacement_is_refused(self):
        # review 3 F1: a displacement that holds less than it should stops collect, and its probe ends with the move
        self.refused_hold = True
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            self.moves(S06IntelDouble(Path(tmp)))
        self.assertEqual(str(stop.exception), "lend-qa S06: the displacement probe answered `hold-i915 4096` with "
                                              "'HOLD pages=4096 held=12 result=error errno=ENOMEM'")
        self.assertEqual(self.order[-3:], ["displace-shrink-1: id=1 hold-i915 4096", "close:displace-shrink-1",
                                           "end:shrink-1"])

    def test_s06_intel_fill_holds_four_times_a_large_bo(self):
        # review 4 F2: a BO larger than a quarter of DISPLACE_MIN gets a displacement of four times its pages
        sent = []

        class Held:   # TEST DOUBLE of the displacement's lend-probe session
            def command(self, line, result_key, timeout=600):
                sent.append(line)
                return f"{result_key} result=ok"

        memory.fill(Held(), 8 << 20)
        self.assertEqual(sent, ["id=1 hold-i915 8192", "id=2 memfd m 8192", "id=3 mmap m rw", "id=4 pattern m"])

    def test_s06_intel_fill_stops_when_the_probe_gives_no_answer(self):
        # review 4 F2: a displacement probe that ended or timed out before it answered stops collect as a refusal does
        class Gone:   # TEST DOUBLE: the displacement's lend-probe session answers nothing
            def command(self, line, result_key, timeout=600):
                return None

        with self.assertRaises(SystemExit) as stop:
            memory.fill(Gone(), 8192)
        self.assertEqual(str(stop.exception), "lend-qa S06: the displacement probe answered `hold-i915 4096` with None")

    def test_s06_intel_stops_before_lending_without_the_units_memory_reclaim(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            self.moves(S06IntelDouble(Path(tmp), reclaim=False))
        self.assertIn("memory.reclaim", str(stop.exception))
        self.assertEqual(self.order, ["lender-cgroup", "lender-reclaim"])

    def test_s06_intel_preflight_needs_swap_with_room_for_the_bo(self):
        for swaps in (SWAPS.splitlines(keepends=True)[0], SWAPS.replace("\t0\t", "\t8388600\t")):
            with self.subTest(swaps=swaps), tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
                col = S06IntelDouble(Path(tmp), swaps=swaps)
                memory.s06_preflight(col)
            self.assertIn("no active swap area", str(stop.exception))
            self.assertEqual(col.argvs, [["cat", "/proc/swaps"]])

    def test_s06_intel_preflight_needs_the_memory_controller(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            memory.s06_preflight(S06IntelDouble(Path(tmp), controllers="cpuset cpu io pids\n"))
        self.assertIn("memory controller", str(stop.exception))

    def test_s06_preflight_checks_nothing_on_amd(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = S06IntelDouble(Path(tmp), swaps="")
            col.vendor = "amd"
            memory.s06_preflight(col)
        self.assertEqual(col.argvs, [])

    def test_s06_intel_collect_stops_without_swap_before_probe_only(self):
        # lab.probe_lender runs the case's `ready` check after preflight, before probe_only's drop-in
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            col = S06IntelDouble(Path(tmp), swaps=SWAPS.splitlines(keepends=True)[0])
            COLLECTORS["S06"](col)
        self.assertIn("no active swap area", str(stop.exception))
        self.assertEqual(col.argvs, [["test", "-x", TOOLS["lend_probe"]], ["cat", "/proc/swaps"]])

    def test_s06_dispatches_on_the_vendor(self):
        called = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(memory, "s06_i915", lambda *args: called.append("i915")), \
                mock.patch.object(memory, "s06_lend_and_evict", lambda *args: called.append("amdgpu")), \
                mock.patch.object(memory, "PinTrace", lambda col, rel: contextlib.nullcontext()), \
                mock.patch.object(memory, "RefTrace", lambda col, rel: called.append("refs") or contextlib.nullcontext()), \
                mock.patch.object(memory, "debugfs_dir", lambda col: "/sys/kernel/debug/dri/0"), \
                mock.patch.object(memory, "borrower_facts", lambda col, vm: None), \
                mock.patch.object(memory, "expected_window", lambda col, obs, vm: (XID, 0x140000, 256)):
            col = S06IntelDouble(Path(tmp))
            memory.s06(col)
            col.vendor = "amd"
            memory.s06(col)
        self.assertEqual(called, ["i915", "refs", "amdgpu"])

    def test_pin_trace_adds_nouveau_pins_for_nvidia(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracefs = Path(tmp) / "tracing"
            inst = tracefs / "instances" / "lend-qa-pins"
            (inst / "options").mkdir(parents=True)
            (inst / "trace_clock").write_text("[global]\n")
            col = LenderDouble(Path(tmp) / "case", "S06", {"expect": {"slot": 1}})
            col.vendor = "nvidia"
            with mock.patch.object(lab, "TRACEFS", tracefs):
                pt = lab.PinTrace(col, "lend-path-trace.txt")
                pt.start()
            written = (inst / "set_ftrace_filter").read_text().split()
            self.assertEqual(
                tuple(written),
                ("pin_user_pages*", "get_user_pages*", "__get_user_pages", "dma_buf_attach",
                 "dma_buf_dynamic_attach", "dma_buf_pin", "memfd_pin_folios",
                 "nouveau_bo_pin", "nouveau_bo_pin_locked", "nouveau_gem_prime_pin"),
            )

    def test_s06_probe_passes_render_flag_when_non_default(self):
        seen = []
        class ProbeCol(LenderDouble):
            def session(self, obs, argv, where="dom0"):
                seen.append((obs, list(argv)))
                return None
        with tempfile.TemporaryDirectory() as tmp:
            for idx, (cfg, want) in enumerate((
                ({"expect": {"slot": 1}}, [TOOLS["lend_probe"]]),
                ({"expect": {"slot": 1, "render_node": "/dev/dri/renderD128"}}, [TOOLS["lend_probe"]]),
                ({"expect": {"slot": 1, "render_node": "/dev/dri/renderD129"}}, [TOOLS["lend_probe"], "--render", "/dev/dri/renderD129"]),
                ({"render_node": "/dev/dri/renderD130", "expect": {"slot": 1}}, [TOOLS["lend_probe"], "--render", "/dev/dri/renderD130"]),
            )):
                seen.clear()
                col = ProbeCol(Path(tmp) / f"c{idx}", "S06", cfg)
                lab.probe(col, "probe")
                self.assertEqual(seen, [("probe", want)])
            seen.clear()
            col = ProbeCol(Path(tmp) / "s07", "S07", {"expect": {"render_node": "/dev/dri/renderD129"}})
            lab.probe(col, "probe")
            self.assertEqual(seen, [("probe", [TOOLS["lend_probe"]])])

    def test_s06_verify_accepts_configured_render_node_flag(self):
        from lendqa.ablate import judge_in_place
        pos = Path(__file__).resolve().parents[1] / "fixtures/positive/S06/nvidia-synthetic"
        if not pos.is_dir():
            self.skipTest("S06/nvidia-synthetic fixture absent")
        exp = json.loads((pos / "expect.json").read_text())
        exp["render_node"] = "/dev/dri/renderD129"
        overlay = {"../expect.json": (json.dumps(exp, indent=1, sort_keys=True) + "\n").encode()}
        for obs in ("probe", "displace-swapout-1", "displace-swapout-2"):
            rec = json.loads((pos / "private" / f"{obs}.cmd.json").read_text())
            rec["argv"] = [*rec["argv"], "--render", "/dev/dri/renderD129"]
            overlay[f"{obs}.cmd.json"] = (json.dumps(rec, indent=1, sort_keys=True) + "\n").encode()
        results, _, crashed = judge_in_place("S06", pos, overlay)
        self.assertFalse(crashed, results)
        self.assertEqual(results["bo-mapped-before-add"][0], "pass", results["bo-mapped-before-add"])
        bad_overlay = dict(overlay)
        rec = json.loads((pos / "private/displace-swapout-1.cmd.json").read_text())
        rec["argv"] = [*rec["argv"], "--render", "/dev/dri/renderD130"]
        bad_overlay["displace-swapout-1.cmd.json"] = (json.dumps(rec, indent=1, sort_keys=True) + "\n").encode()
        bad_results, _, _ = judge_in_place("S06", pos, bad_overlay)
        self.assertEqual(bad_results["bo-mapped-before-add"][0], "fail", bad_results["bo-mapped-before-add"])

    def test_nvidia_client_command_wires_driver_nvk(self):
        with tempfile.TemporaryDirectory() as tmp:
            for vendor, suffix in (
                ("amd", ""),
                ("intel", " --driver anv"),
                ("nvidia", " --driver nvk"),
            ):
                col = LenderDouble(Path(tmp) / vendor, "S04", {})
                col.vendor = vendor
                self.assertEqual(gpu.client_command(col), col.tool("client") + suffix)


class S06NouveauDouble(LenderDouble):
    """TEST DOUBLE of an NVIDIA host's dom0 for S06 (round 10c, review F2): DRM debugfs names the GPU's nouveau device,
    and each move's TTM drain reads 2 pages swapped out, then 0"""

    def __init__(self, root: Path):
        super().__init__(root, "S06", {"borrower": "lend-borrower-a", "bo_bytes": 8192,
                                       "expect": {"slot": 1, "gpu_pci_slot": "0000:00:05.0"}})
        self.vendor = "nvidia"

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        if obs == "debugfs-list":
            out = "/sys/kernel/debug/dri/0/name:nouveau dev=0000:00:05.0 unique=0000:00:05.0\n"
        elif obs.startswith("tt-shrink-"):
            out = "2\n" if obs.endswith("-1") else "0\n"
        else:
            return super().run(obs, argv, where, stdin, cwd, timeout)
        self.argvs.append(list(argv))
        self._record(obs, list(argv), where, 0, out.encode(), b"", (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, 0, out.encode(), b"")


@mock.patch.object(lab, "ftrace_start", never_trace)
@mock.patch.object(lab, "trace_preflight", no_trace_preflight)
@mock.patch.object(lab, "tracing", lambda col: contextlib.nullcontext())
class S06NouveauTests(unittest.TestCase):
    """round 10c (review F2): S06 on an NVIDIA host, collected through memory.s06's vendor dispatch"""

    def setUp(self):
        # one_cpu pins this process while a move drains; whatever a test leaves pinned, the next starts free
        self.addCleanup(os.sched_setaffinity, 0, os.sched_getaffinity(0))

    def test_s06_nvidia_moves_in_order(self):
        order, phases, scopes, traces, guest_args = [], [], [], [], {}

        class ProbeDouble:   # TEST DOUBLE of lend-probe's session: the BO's mapping has tag 3
            def command(self, line, result_key, timeout=600):
                order.append(line)
                return {"MMAP": "MMAP id=4 name=b prot=rw addr=0x7f3100000000 len=8192 tag=3 result=ok"}.get(
                    result_key, f"{result_key} result=ok")

            def close(self, timeout=600):
                return 0

        class HeldDouble:   # TEST DOUBLE of the displacement's lend-probe session
            def __init__(self, obs):
                self.obs = obs

            def command(self, line, result_key, timeout=600):
                order.append(f"{self.obs}: {line}")
                return f"{result_key} result=ok"

            def close(self, timeout=600):
                order.append(f"close:{self.obs}")
                return 0

        class Phases(NoTrace):   # TEST DOUBLE of lab.Phase: its name and chain flags, and when it ends
            def __init__(self, col, phase, mask=None, inner=None, first=True, last=True):
                self.phase = phase
                phases.append((phase, first, last))

            def __exit__(self, *exc):
                order.append(f"end:{self.phase}")
                return False

        def lender_probe(col, obs, user=None, scope=()):
            scopes.append(list(scope))
            return ProbeDouble()

        def displacement(col, obs, user=None, scope=()):
            order.append(f"start:{obs}")
            return HeldDouble(obs)

        def guest(col, obs, vm, args):
            order.append(obs)
            guest_args[obs] = args

        def trace(name):   # TEST DOUBLE of lab.PinTrace and lab.RefTrace: which of them collect started
            return lambda col, rel: traces.append(name) or contextlib.nullcontext()

        with tempfile.TemporaryDirectory() as tmp:
            col = S06NouveauDouble(Path(tmp))
            run = col.run
            col.run = lambda obs, argv, *args, **kwargs: (order.append(obs), run(obs, argv, *args, **kwargs))[1]
            with mock.patch.object(memory, "Phase", Phases), mock.patch.object(memory, "lender_probe", lender_probe), \
                    mock.patch.object(memory, "probe", displacement), mock.patch.object(memory, "guest", guest), \
                    mock.patch.object(memory, "PinTrace", trace("pins")), mock.patch.object(memory, "RefTrace", trace("refs")), \
                    mock.patch.object(memory, "borrower_facts", lambda col, vm: None), \
                    mock.patch.object(memory, "expected_window", lambda col, obs, vm: (XID, 0x140000, 256)):
                memory.s06(col)
            argvs = {obs: json.loads((col.private / f"{obs}.cmd.json").read_text())["argv"]
                     for obs in ("debugfs-name", "tt-shrink-swapout-1-1", "tt-shrink-swapout-2-2")}
        self.assertEqual((traces, scopes), (["pins"], [[]]))
        self.assertEqual(phases, [("setup", True, False), ("swapout-1", False, False), ("swapout-2", False, True)])

        def move(step):
            held = f"displace-{step}"
            # the TTM drain reads until one reads 0; then fill holds DISPLACE_MIN's pages in nouveau BOs and a memfd
            return [f"cpu-{step}", f"start:{held}", f"tt-shrink-{step}-1", f"tt-shrink-{step}-2",
                    *(f"{held}: {line}" for line in ("id=1 hold-nouveau 4096", "id=2 memfd m 4096", "id=3 mmap m rw",
                                                     "id=4 pattern m")),
                    f"guest-check-{step}", f"close:{held}", f"end:{step}"]
        self.assertEqual(order, ["debugfs-list", "debugfs-name", f"id=1 restrict {XID}", f"id=2 open {XID} 0x140000 256",
                                 "id=3 bo-nouveau b 8192", "id=4 mmap b rw", "id=5 slot-add 1 b 0x140000 2 rw",
                                 "id=6 pattern b", "guest-check-setup", "id=7 memfd g 1", "id=8 mmap g rw",
                                 "id=9 gup-control g", "end:setup", *move("swapout-1"), *move("swapout-2"),
                                 "id=10 readback b"])
        self.assertEqual(guest_args, {obs: "check 0 2 3" for obs in ("guest-check-setup", "guest-check-swapout-1",
                                                                      "guest-check-swapout-2")})
        self.assertEqual(argvs, {"debugfs-name": ["cat", "/sys/kernel/debug/dri/0/name"],
                                 "tt-shrink-swapout-1-1": ["cat", common.TT_SHRINK],
                                 "tt-shrink-swapout-2-2": ["cat", common.TT_SHRINK]})


S08_CFG = {"borrower": "lend-borrower-a", "slot": 1, "ram_gfn": "0x1000", "assignable_bdf": "0000:03:00.0",
           "assigned_borrower": "lend-borrower-b", "window_lender_unit": "xen-vhost-frontend@{xid}.service"}
PEER_DOM = 30


class PeerDouble(S08Double):
    """TEST DOUBLE of S08's dom0 with the peer qube at XID 30: once set-target ran, XenStore names the peer's XID
    `renamed` (when set)"""
    renamed = None

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        proc = super().run(obs, argv, where, stdin, cwd, timeout)
        if argv[1:2] == ["set-target"] and self.renamed:
            self.names[PEER_DOM] = self.renamed
        return proc


class BrokenCellDouble(PeerDouble):
    """TEST DOUBLE of S08's dom0 whose first matrix cell raises, as a lost qrexec connection would"""

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        if obs.startswith("cells/"):
            raise CellFails(obs)
        return super().run(obs, argv, where, stdin, cwd, timeout)


def s08_untraced():
    """S08's phases and traces replaced by NoTrace: they are not under test here"""
    stack = contextlib.ExitStack()
    for name, double in (("Phase", NoTrace), ("trace_from_now", NoTrace), ("ftrace_start", lambda col: None),
                         ("ftrace_save", lambda col, phase: None)):
        stack.enter_context(mock.patch.object(isolation, name, double))
    return stack


@mock.patch.object(lab, "trace_preflight", no_trace_preflight)
@mock.patch.object(lab, "tracing", lambda col: contextlib.nullcontext())
class S08CellTests(unittest.TestCase):
    """diag5 (L2): S08 collect crashed on its first dom0 cell, so no dom0, IOMMU or peer record was taken"""

    def test_s08_matrix_trace_starts_after_tracing_was_turned_on(self):
        # R6-R53: the matrix's Xen trace begins with trace_from_now(), so its first cells cannot fall into xentrace's
        # start-up
        armed, unarmed = [], []

        class Unarmed(NoTrace):   # TEST DOUBLE: keeps the file of a Xen trace started without trace_from_now
            def __init__(self, col, rel, *args, **kwargs):
                unarmed.append(rel)

        with tempfile.TemporaryDirectory() as tmp, s08_untraced(), \
                mock.patch.object(isolation, "trace_from_now", lambda col, rel, *args, **kwargs: armed.append(rel) or NoTrace()), \
                mock.patch.object(isolation, "XenTrace", Unarmed):
            col = S08Double(Path(tmp), "S08", S08_CFG)
            col.flags = {"matrix": "present", "actors": "dom0"}
            with self.assertRaises(S08Double.Reached):   # the double ends the run after the matrix
                isolation.s08(col)
        self.assertEqual((armed, unarmed), (["matrix-xen-trace.bin"], []))

    def test_s08_dom0_cells_reach_the_iommu_records(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation, "Phase", NoTrace), \
                mock.patch.object(isolation, "trace_from_now", NoTrace), \
                mock.patch.object(isolation, "ftrace_start", lambda col: None), \
                mock.patch.object(isolation, "ftrace_save", lambda col, phase: None):
            col = S08Double(Path(tmp), "S08", S08_CFG)
            col.flags = {"matrix": "present", "actors": "dom0"}
            with self.assertRaises(S08Double.Reached):
                COLLECTORS["S08"](col)
        self.assertEqual(col.stdins["cells/present-dom0-foreign-map-window"], f"foreign-map {XID} 0x140000\n".encode())
        self.assertEqual(col.stdins["cells/present-dom0-foreign-map-ram"], f"foreign-map {XID} 0x1000\n".encode())

    def test_s08_peer_is_the_borrowers_device_model_only_around_its_cells(self):
        cfg = {**S08_CFG, "peer": "lend-peer", "peer_cmd": "/usr/local/bin/lend-guest hcall"}
        cells = [["qvm-run", "-p", "--no-gui", "-u", "root", "lend-peer", f"/usr/local/bin/lend-guest hcall {op} {XID} {gfn}"]
                 for op in ("grant-map", "grant-copy", "foreign-map") for gfn in ("0x140000", "0x1000")]
        name = ["xenstore-read", f"/local/domain/{PEER_DOM}/name"]
        for renamed, end in ((None, [["xl", "destroy", str(PEER_DOM)]]), ("sys-usb", [])):
            with self.subTest(renamed=renamed), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(isolation, "Phase", NoTrace), mock.patch.object(isolation, "trace_from_now", NoTrace), \
                    mock.patch.object(isolation, "ftrace_start", lambda col: None), \
                    mock.patch.object(isolation, "ftrace_save", lambda col, phase: None):
                col = PeerDouble(Path(tmp), "S08", cfg, doms={"lend-peer": PEER_DOM},
                                 names={PEER_DOM: "lend-peer", XID: "lend-borrower-a"})
                col.renamed, col.flags = renamed, {"matrix": "present", "actors": "peer"}
                with self.assertRaises(S08Double.Reached):
                    COLLECTORS["S08"](col)
                tail = col.argvs[col.argvs.index([TOOLS["s10_set_target"]]):]
                tail = tail[:tail.index(["qvm-shutdown", "--wait", "--timeout", "120", "lend-borrower-a"])]   # probe_only's end
                self.assertEqual(tail, [
                    [TOOLS["s10_set_target"]], ["qvm-start", "--skip-if-running", "lend-peer"], ["xl", "domid", "lend-peer"],
                    name, ["xenstore-read", f"/local/domain/{XID}/name"],
                    [TOOLS["s10_set_target"], "set-target", str(PEER_DOM), str(XID)], *cells, name, *end])

    def test_s08_peer_dies_when_the_matrix_fails(self):
        # R6-C8: set-target cannot be undone, so collect destroys the peer when anything after set-target fails
        cfg = {**S08_CFG, "peer": "lend-peer", "peer_cmd": "/usr/local/bin/lend-guest hcall"}
        with tempfile.TemporaryDirectory() as tmp, s08_untraced(), self.assertRaises(CellFails):
            col = BrokenCellDouble(Path(tmp), "S08", cfg, doms={"lend-peer": PEER_DOM},
                                   names={PEER_DOM: "lend-peer", XID: "lend-borrower-a"})
            col.flags = {"matrix": "present", "actors": "peer"}
            COLLECTORS["S08"](col)
        target = col.argvs.index([TOOLS["s10_set_target"], "set-target", str(PEER_DOM), str(XID)])
        self.assertEqual(col.argvs[target + 1:target + 3], [["xenstore-read", f"/local/domain/{PEER_DOM}/name"],
                                                            ["xl", "destroy", str(PEER_DOM)]])

    def test_s08_stops_its_xen_trace_when_the_matrix_fails(self):
        # R6-R2: xentrace outlives a failed collect, and while it holds VIRQ_TBUF the next case's trace preflight fails
        stopped = []

        class Trace(NoTrace):
            def __init__(self, col, rel, *args, **kwargs):
                self.rel = rel

            def stop(self):
                stopped.append(self.rel)

        with tempfile.TemporaryDirectory() as tmp, s08_untraced(), mock.patch.object(isolation, "trace_from_now", Trace), \
                self.assertRaises(CellFails):
            col = BrokenCellDouble(Path(tmp), "S08", S08_CFG)
            col.flags = {"matrix": "present", "actors": "dom0"}
            COLLECTORS["S08"](col)
        self.assertEqual(stopped, ["matrix-xen-trace.bin"])

    def test_s08_stops_before_lending_without_room_for_a_dump(self):
        # R6-C4: a console ring below 32 MiB, or a preflight dump whose opening marker the ring dropped, stops S08
        # before any lending setup
        lost = S08Double.dmesg.split("\n", 1)[1]
        for attr, value, said in (("xl_info", "xen_commandline        : placeholder console=none\n", "conring_size is None"),
                                  ("xl_info", "xen_commandline        : placeholder conring_size=16M\n",
                                   f"conring_size is {16 << 20},"),
                                  ("dmesg", lost, "kept 1 of its 2 'h' markers")):
            with self.subTest(said=said), tempfile.TemporaryDirectory() as tmp, s08_untraced(), \
                    self.assertRaises(SystemExit) as stop:
                col = S08Double(Path(tmp), "S08", S08_CFG)
                setattr(col, attr, value)
                col.flags = {"matrix": "present", "actors": "dom0"}
                COLLECTORS["S08"](col)
            self.assertIn(said, str(stop.exception))
            self.assertNotIn("holder", col.sessions)

    def test_s08_records_the_borrowers_hugetlb_pool_before_the_matrix(self):
        # R6-R59: the populate-2m RAM cells map the hugetlb page the borrower reserved at boot
        with tempfile.TemporaryDirectory() as tmp, s08_untraced():
            col = TimelineDouble(Path(tmp), "S08", S08_CFG)
            col.flags = {"matrix": "present", "actors": "borrower"}
            with self.assertRaises(S08Double.Reached):
                COLLECTORS["S08"](col)
        cells = [i for i, obs in enumerate(col.timeline) if obs.startswith("cells/")]
        self.assertIn("borrower/hugepages", col.timeline[:cells[0]])
        self.assertIn(["qvm-run", "-p", "--no-gui", "-u", "root", "lend-borrower-a",
                       "grep -E '^HugePages_(Total|Free|Rsvd):' /proc/meminfo"], col.argvs)

    def test_s08_turns_the_borrowers_thp_on_for_the_matrix_and_back_after_it(self):
        settings = b"always madvise [never]\nalways defer defer+madvise madvise [never]\n"

        class SmallBorrower(TimelineDouble):   # TEST DOUBLE: a 400 MiB borrower, THP off by Linux's small-memory default
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if argv[-1].startswith("cat /sys/kernel/mm/transparent_hugepage/"):
                    self.timeline.append(obs)
                    self.argvs.append(list(argv))
                    self._record(obs, list(argv), where, 0, settings, b"", (0, 0), (0, 0))
                    return subprocess.CompletedProcess(argv, 0, settings, b"")
                return super().run(obs, argv, where, stdin, cwd, timeout)

        with tempfile.TemporaryDirectory() as tmp, s08_untraced():
            col = SmallBorrower(Path(tmp), "S08", S08_CFG)
            col.flags = {"matrix": "present,revoked", "actors": "borrower"}
            with self.assertRaises(S08Double.Reached):
                COLLECTORS["S08"](col)
        cells = [i for i, obs in enumerate(col.timeline) if obs.startswith("cells/")]
        self.assertIn("cells/present-borrower-populate-2m-ram", col.timeline)
        self.assertLess(col.timeline.index("borrower/thp-madvise"), cells[0])
        self.assertGreater(col.timeline.index("borrower/thp-restore"), cells[-1])
        thp = "/sys/kernel/mm/transparent_hugepage"
        self.assertEqual([a[-1] for a in col.argvs if a[0] == "qvm-run" and a[-1].startswith("echo ")],
                         [f"echo madvise > {thp}/enabled && echo madvise > {thp}/defrag",
                          f"echo never > {thp}/enabled && echo never > {thp}/defrag"])

    def test_s08_turns_the_borrowers_thp_back_when_set_target_fails(self):
        settings = b"always madvise [never]\nalways defer defer+madvise madvise [never]\n"
        cfg = {**S08_CFG, "peer": "lend-peer", "peer_cmd": "/usr/local/bin/lend-guest hcall"}

        class SmallBorrower(PeerDouble):   # TEST DOUBLE: a 400 MiB borrower, THP off by Linux's small-memory default
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if argv[-1].startswith("cat /sys/kernel/mm/transparent_hugepage/"):
                    self.argvs.append(list(argv))
                    self._record(obs, list(argv), where, 0, settings, b"", (0, 0), (0, 0))
                    return subprocess.CompletedProcess(argv, 0, settings, b"")
                return super().run(obs, argv, where, stdin, cwd, timeout)

        with tempfile.TemporaryDirectory() as tmp, s08_untraced(), self.assertRaises(SystemExit):
            col = SmallBorrower(Path(tmp), "S08", cfg, failing=["set-target"], doms={"lend-peer": PEER_DOM},
                                names={PEER_DOM: "lend-peer", XID: "lend-borrower-a"})
            col.flags = {"matrix": "present", "actors": "peer"}
            COLLECTORS["S08"](col)
        target = col.argvs.index([TOOLS["s10_set_target"], "set-target", str(PEER_DOM), str(XID)])
        thp = "/sys/kernel/mm/transparent_hugepage"
        self.assertEqual(col.argvs[target + 1], ["qvm-run", "-p", "--no-gui", "-u", "root", "lend-borrower-a",
                                                 f"echo never > {thp}/enabled && echo never > {thp}/defrag"])

    def test_s08_leaves_the_borrowers_thp_alone_when_it_cannot_read_it(self):
        class ThpReadTimesOut(TimelineDouble):   # TEST DOUBLE: the borrower's THP read times out, recorded as collect does
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if obs != "borrower/thp-before":
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                self.timeline.append(obs)
                self.argvs.append(list(argv))
                self._record(obs, list(argv), where, None, b"", b"", (0, 0), (0, 0), error="TimeoutExpired()")
                return None

        with tempfile.TemporaryDirectory() as tmp, s08_untraced():
            col = ThpReadTimesOut(Path(tmp), "S08", S08_CFG)
            col.flags = {"matrix": "present,revoked", "actors": "borrower"}
            with self.assertRaises(S08Double.Reached):
                COLLECTORS["S08"](col)
            skip = col.private / "borrower" / "thp-skip.cmd.json"
            error = json.loads(skip.read_text()).get("error", "") if skip.is_file() else None
        self.assertIn("cells/present-borrower-populate-2m-ram", col.timeline)
        self.assertEqual([a[-1] for a in col.argvs if a[0] == "qvm-run" and a[-1].startswith("echo ")], [])
        self.assertIn("thp-before", error or "")

    def test_s08_leaves_the_borrowers_thp_alone_when_it_reads_one_setting(self):
        class OneSettingShown(TimelineDouble):   # TEST DOUBLE: defrag reads back without brackets, so one setting shows
            def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
                if obs != "borrower/thp-before":
                    return super().run(obs, argv, where, stdin, cwd, timeout)
                out = b"always madvise [never]\nmadvise\n"
                self.timeline.append(obs)
                self.argvs.append(list(argv))
                self._record(obs, list(argv), where, 0, out, b"", (0, 0), (0, 0))
                return subprocess.CompletedProcess(argv, 0, out, b"")

        with tempfile.TemporaryDirectory() as tmp, s08_untraced():
            col = OneSettingShown(Path(tmp), "S08", S08_CFG)
            col.flags = {"matrix": "present,revoked", "actors": "borrower"}
            with self.assertRaises(S08Double.Reached):
                COLLECTORS["S08"](col)
            skip = col.private / "borrower" / "thp-skip.cmd.json"
            error = json.loads(skip.read_text()).get("error", "") if skip.is_file() else None
        self.assertIn("cells/present-borrower-populate-2m-ram", col.timeline)
        self.assertEqual([a[-1] for a in col.argvs if a[0] == "qvm-run" and a[-1].startswith("echo ")], [])
        self.assertIn("1 of the 2 settings", error or "")

    def test_s08_dumps_the_iommu_tables_in_each_state(self):
        # R6-C3: the preflight dump before the holder's lend session; one dump after make-present, while the 16 pages
        # are lent, before the first cell; one after the revocation and the last cell, before the holder's READBACK
        with tempfile.TemporaryDirectory() as tmp, s08_untraced():
            col = TimelineDouble(Path(tmp), "S08", S08_CFG)
            col.flags = {"matrix": "present,revoked", "actors": "dom0"}
            with self.assertRaises(S08Double.Reached):
                COLLECTORS["S08"](col)
        line = col.timeline.index
        cells = [i for i, obs in enumerate(col.timeline) if obs.startswith("cells/")]
        mprotects = [i for i, obs in enumerate(col.timeline) if obs == "holder: mprotect"]
        self.assertEqual(col.argvs.count(["xl", "debug-keys", "hoh"]), 3)
        self.assertLess(line("iommu/preflight"), line("holder: restrict"))
        self.assertLess(line("make-present"), line("iommu/present-keys"))
        self.assertLess(line("iommu/present"), cells[0])
        self.assertLess(max(cells[-1], mprotects[-1]), line("iommu/revoked-keys"))
        self.assertLess(line("iommu/revoked"), line("holder: readback"))


class CalibrationTests(unittest.TestCase):
    def test_s04_calibration_stage_records_only_the_calibration(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"LEND_QA_STAGE": "calibration"}), \
                mock.patch("shutil.which", x_tools_present):
            col = DesktopDouble(Path(tmp))
            col.flags = {"app": "gpu-a", "markers": 2}
            gpu.s04(col)
            recorded = sorted(str(p.relative_to(col.private)).removesuffix(".cmd.json") for p in col.private.rglob("*.cmd.json"))
            self.assertEqual(recorded, ["calibration/capture-1", "calibration/preflight/gpu-blocked-gpu-a", "calibration/start",
                                        "calibration/tree-1", "calibration/x/restore", "calibration/x/screen-awake",
                                        "calibration/x/xset-after", "calibration/x/xset-before", "calibration/xprop-1"])
            self.assertEqual(col.sessions, {"calibration/client": ["ACK"]})


R43_TREE = "\n".join([
    "", "xwininfo: Window id: 0x3d4 (the root window) (has no name)", "",
    "  Root window id: 0x3d4 (the root window) (has no name)", "  Parent window id: 0x0 (none)", "     2 children:",
    "     0x804301 (has no name): ()  264x156+20+21  +20+21", "        1 child:",
    '        0x3a00198 "vk-nonce-present": ("gpu-b:vk-nonce-present" "gpu-b:vk-nonce-present")  256x128+4+24  +24+45',
    "     0x804277 (has no name): ()  264x156+380+321  +380+321", "        1 child:",
    '        0x3e00198 "vk-nonce-present": ("gpu-a:vk-nonce-present" "gpu-a:vk-nonce-present")  256x128+4+24  +384+345',
    "", ""])


class R43TreeDouble(DesktopDouble):
    """TEST DOUBLE of Qubes R4.3's dom0 desktop: `xwininfo -root -tree` lists two windows of the client's bare title,
    gpu-b's above gpu-a's, each of class "<qube>:vk-nonce-present" (the shape live-pre r6 recorded)"""

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        if argv != ["xwininfo", "-root", "-tree"]:
            return super().run(obs, argv, where, stdin, cwd, timeout)
        self.argvs.append(list(argv))
        self._record(obs, list(argv), where, 0, R43_TREE.encode(), b"", (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, 0, R43_TREE.encode(), b"")


class WindowChoiceTests(unittest.TestCase):
    def test_s04_xprops_the_app_s_window_not_another_qube_s_of_the_same_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = R43TreeDouble(Path(tmp))
            gpu.capture(col, "", 1, "gpu-a")
            self.assertEqual([argv for argv in col.argvs if argv[0] == "xprop"], [["xprop", "-id", "0x3e00198"]])


class ScreenTests(unittest.TestCase):
    """S04's preflight in dom0 (live-diag4): the X tools and the display before any change, and the screen saver and
    DPMS off for the stage, then restored"""

    def collect(self, col, which=x_tools_present):
        with mock.patch.dict(os.environ, {"LEND_QA_STAGE": "calibration"}), mock.patch("shutil.which", which):
            os.environ.pop("DISPLAY", None)
            os.environ.pop("XAUTHORITY", None)
            col.flags = {"app": "gpu-a", "markers": 2}
            gpu.s04(col)

    def test_s04_stops_without_x_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = DesktopDouble(Path(tmp))
            with self.assertRaises(SystemExit) as stop:
                self.collect(col, lambda tool: None if tool == "xprop" else f"/usr/bin/{tool}")
            self.assertEqual(str(stop.exception), "lend-qa S04: dom0 has no xprop")
            self.assertEqual(col.argvs, [["qvm-features", "gpu-a", "gpu-blocked"]])

    def test_s04_stops_without_display(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = DesktopDouble(Path(tmp))
            col.display = False
            with self.assertRaises(SystemExit) as stop:
                self.collect(col)
            self.assertEqual(str(stop.exception), "lend-qa S04: no X display at :0")
            self.assertEqual(col.argvs, [["qvm-features", "gpu-a", "gpu-blocked"], ["xset", "q"]])

    def test_s04_keeps_the_screen_awake(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = DesktopDouble(Path(tmp))
            self.collect(col)
            self.assertEqual(col.argvs[:3], [["qvm-features", "gpu-a", "gpu-blocked"], ["xset", "q"],
                                             ["xset", "s", "off", "-dpms"]])
            self.assertEqual(col.argvs[-2:], [["xset", "s", "600", "600", "+dpms"], ["xset", "q"]])
            # every command from the X preflight on runs on the desktop's display; the GPU block query before it needs none
            self.assertEqual(set(col.displays[1:]), {":0"})

    def test_s04_restores_the_screen_after_a_failure(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(gpu, "present", side_effect=RuntimeError("client")):
            col = DesktopDouble(Path(tmp))
            with self.assertRaises(RuntimeError):
                self.collect(col)
            self.assertEqual(col.argvs[-2:], [["xset", "s", "600", "600", "+dpms"], ["xset", "q"]])


class S11Double(DesktopDouble):
    """TEST DOUBLE for S11's collector on DesktopDouble's dom0 desktop: keeps each command's argv and stdin and the order
    of the records, lists the services each qube's `units` asks for, and client sessions that present nothing"""

    def __init__(self, root: Path, cfg: dict):
        super().__init__(root, cfg)
        self.stdins: dict[str, bytes | None] = {}
        self.ran: dict[str, list[str]] = {}
        self.order: list[str] = []

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        self.stdins[obs], self.ran[obs] = stdin, list(argv)
        self.order.append(obs)
        if not obs.endswith("/units"):
            return super().run(obs, argv, where, stdin, cwd, timeout)
        listed = "".join(f"{unit} loaded active running virtio-GPU service\n" for unit in argv[6:]).encode()
        self.argvs.append(list(argv))
        self._record(obs, list(argv), where, 0, listed, b"", (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, 0, listed, b"")

    def session(self, obs, argv, where="dom0"):
        self.order.append(obs)

        class SessionDouble:   # TEST DOUBLE of collect.Session: the client presents nothing
            def expect(self, pattern, timeout=600):
                return None

            def send(self, line):
                pass

            def command(self, line, result_key, timeout=600):
                pass

            def close(self, timeout=600):
                return 0

        return SessionDouble()


S11_DRI = ("total 0\n"
           "drwxr-xr-x  2 root root         80 Dec 10 09:41 by-path\n"
           "crw-rw----+ 1 root video  226,   1 Dec 10 09:41 card1\n"
           "crw-rw----+ 1 root video  226,   2 Dec 10 09:41 card2\n"
           "lrwxrwxrwx  1 root root         10 Dec 10 09:41 qubes-virtgpu-render -> renderD128\n"
           "crw-rw-rw-+ 1 root render 226, 128 Dec 10 09:41 renderD128\n"
           "crw-rw-rw-+ 1 root render 226, 129 Dec 10 09:41 renderD129\n")


class S11DriDouble(S11Double):
    """TEST DOUBLE of S11's dom0 with two GPUs (R6-B9): `ls -l /dev/dri` lists card1, card2, renderD128 and renderD129"""

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        if argv != list(s11.DRI_LIST):
            return super().run(obs, argv, where, stdin, cwd, timeout)
        self.stdins[obs], self.ran[obs] = stdin, list(argv)
        self.order.append(obs)
        self.argvs.append(list(argv))
        self._record(obs, list(argv), where, 0, S11_DRI.encode(), b"", (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, 0, S11_DRI.encode(), b"")


class S11SandboxProbeTests(unittest.TestCase):
    def test_s11_probes_named_paths_the_context_omits(self):
        # D1 (qa round 5): the sibling probe and the root baseline try every path S11 names, after the context's own
        # and before the first app's renderer socket, however few paths the context lists
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ), mock.patch("shutil.which", x_tools_present):
            col = S11Double(Path(t) / "case", {"expect": {"render_node": "/dev/dri/renderD128",
                                                          "sensitive_paths": ["/dev/dri/card1"]},
                                               "socket_path": "/run/qubes-virtgpu/{xid}/gpu.sock0",
                                               "server_unit": "qubes-virtgpu-host@{xid}.service"})
            col.flags = {"apps": "gpu-a,gpu-b"}
            with self.assertRaises(SystemExit):   # the double's dom0 has no lending window: the cross-qube step stops
                gpu.s11(col)
            want = ["/dev/dri/card1", "/var/run/qubesd.sock", "/run/xenstored/socket", "/dev/xen/privcmd", "/dev/xen/evtchn",
                    "/dev/xen/xenbus", "/dev/xen/gntdev", f"/run/qubes-virtgpu/{XID}/gpu.sock0"]
            for obs in ("sibling-probe", "root-baseline"):
                self.assertEqual([line.split(" ", 1)[1] for line in col.stdins[obs].decode().splitlines()], want, obs)

    def test_s11_records_device_policies_and_probes_every_other_dri_node(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ), mock.patch("shutil.which", x_tools_present):
            col = S11DriDouble(Path(t) / "case", s11_cfg())
            col.flags = {"apps": "gpu-a,gpu-b"}
            with self.assertRaises(SystemExit):   # the double's dom0 has no lending window: the cross-qube step stops
                gpu.s11(col)
        renderer = [*s11.SHOW_DEVICES, f"qubes-virtgpu-host@{XID}.service"]
        self.assertEqual([obs for obs, argv in col.ran.items() if argv == renderer], ["gpu-a/devices", "gpu-b/devices"])
        self.assertLess(col.order.index("dri-nodes"), col.order.index("sibling-probe"))
        for obs in ("sibling-probe", "root-baseline"):
            probed = [line.split(" ", 1)[1] for line in col.stdins[obs].decode().splitlines()]
            self.assertEqual(probed[-3:], ["/dev/dri/card2", "/dev/dri/renderD129", f"/run/qubes-virtgpu/{XID}/gpu.sock0"], obs)
            self.assertEqual(probed.count("/dev/dri/card1"), 1, obs)


class SiblingProbeEnds(Exception):
    pass


class S11ProbeEndDouble(S11DriDouble):
    """TEST DOUBLE of S11's dom0 whose sibling probe does not exit 0 (R6-R7): it exits `ending`, or times out (None, as
    collect records a command killed at its timeout), or the error SiblingProbeEnds leaves the run; keeps each timeout"""

    def __init__(self, root: Path, cfg: dict, ending):
        super().__init__(root, cfg)
        self.ending, self.timeouts = ending, {}

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        self.timeouts[obs] = timeout
        done = super().run(obs, argv, where, stdin, cwd, timeout)
        if obs != "sibling-probe":
            return done
        if self.ending is SiblingProbeEnds:
            raise SiblingProbeEnds(obs)
        return None if self.ending is None else subprocess.CompletedProcess(argv, self.ending, b"", b"")


class S11SiblingProbeEndTests(unittest.TestCase):
    def test_s11_stops_and_resets_a_sibling_probe_unit_that_did_not_exit_0(self):
        # R6-R7: a probe that exits 1, times out or leaves the run with an error ran in a named transient unit with
        # --collect and a bounded wait, and collect then stops that unit and resets its failed state
        for ending in (1, None, SiblingProbeEnds):
            with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ), mock.patch("shutil.which", x_tools_present):
                col = S11ProbeEndDouble(Path(t) / "case", s11_cfg(), ending)
                col.flags = {"apps": "gpu-a,gpu-b"}
                with self.assertRaises((SystemExit, SiblingProbeEnds)):
                    gpu.s11(col)
            argv = col.ran["sibling-probe"]
            named = [arg for arg in argv if arg.startswith("--unit=lend-qa-sibling-")]
            self.assertEqual(len(named), 1, f"{ending}: {argv[:6]}")
            unit = named[0][len("--unit="):]
            self.assertEqual(argv[:6], ["systemd-run", "--wait", "--pipe", "--quiet", "--collect", named[0]], ending)
            self.assertEqual(col.timeouts["sibling-probe"], gpu.SIBLING_PROBE_SECONDS, ending)
            at = col.order.index("sibling-probe")
            self.assertEqual(col.order[at + 1:at + 3], ["sibling-probe-stop", "sibling-probe-reset"], ending)
            self.assertEqual(col.ran["sibling-probe-stop"], ["systemctl", "stop", unit], ending)
            self.assertEqual(col.ran["sibling-probe-reset"], ["systemctl", "reset-failed", unit], ending)


class RefusedControlDouble(Dom0Double):
    """TEST DOUBLE of an R4.3 dom0 for S03's refused control: qvm-features exits 1 silently for a qube without the
    opt-in, or prints `opted` for one that has it"""
    opted = ""

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        if argv[:1] != ["qvm-features"] or argv[2:] != ["virtio-gpu"]:
            return super().run(obs, argv, where, stdin, cwd, timeout)
        rc, out = (0, self.opted.encode()) if self.opted else (1, b"")
        self.argvs.append(list(argv))
        self._record(obs, list(argv), where, rc, out, b"", (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, rc, out, b"")


S03_LAUNCHER = "/usr/libexec/qubes-virtgpu/qubes-virtgpu-launch"
S03_CFG = {"native_console_cmd": "sh native.sh AMD", "software_console_cmd": "sh software.sh AMD",
           "no_window_vm": "gpu-nowindow", "server_unit": "qubes-virtgpu-host@{xid}.service", "stock_vm": "stock-a",
           "no_window_refusal": "qubes-virtgpu-launch"}


class RefusedControlTests(unittest.TestCase):
    """Rule E (update r6): S03's no-window control on Qubes is a qube without the opt-in, which the launcher refuses"""

    def collect(self, tmp, cfg, opted=""):
        col = RefusedControlDouble(Path(tmp), cfg)
        col.flags, col.opted = {"app": "gpu-a"}, opted
        try:
            gpu.s03(col)
        finally:
            self.argvs = col.argvs

    def console(self, vm: str, command: str) -> int:
        found = [i for i, argv in enumerate(self.argvs) if argv[:6] == ["qvm-run", "-p", "--no-gui", "-u", "root", vm]
                 and s03.CONSOLE_RUN.fullmatch(argv[-1]) and s03.CONSOLE_RUN.fullmatch(argv[-1]).group(2) == command]
        self.assertEqual(len(found), 1, f"consoles of {command!r} in {vm}")
        return found[0]

    def test_s03_refused_control_asks_the_launcher_after_the_opt_in_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.collect(tmp, S03_CFG)
        feature = self.argvs.index(["qvm-features", "gpu-nowindow", "virtio-gpu"])
        refusal = self.argvs.index([S03_LAUNCHER, "server", str(XID)])
        backend = self.argvs.index(["xenstore-ls", "-f", "/local/domain/0/backend"])
        console = self.console("gpu-nowindow", "sh native.sh AMD")
        self.assertLess(feature, refusal)
        self.assertLess(refusal, backend)
        self.assertLess(backend, console)
        self.assertEqual(sum(argv[0] == S03_LAUNCHER for argv in self.argvs), 1)

    def test_s03_refused_control_stops_for_an_opted_in_qube(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
            self.collect(tmp, S03_CFG, opted="native:5b2e8d14-a3c7-4f09-8e61-d4b0c2f7a958\n")
        self.assertIn("gpu-nowindow has the virtio-gpu feature", str(stop.exception))
        self.assertFalse(any(argv[0] == S03_LAUNCHER for argv in self.argvs))

    def test_s03_unknown_refusal_stops_before_any_command(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit):
            self.collect(tmp, {**S03_CFG, "no_window_refusal": "policy"})
        self.assertEqual(self.argvs, [])

    def test_s03_without_the_declaration_asks_no_launcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.collect(tmp, {key: value for key, value in S03_CFG.items() if key != "no_window_refusal"})
        self.assertFalse(any(argv[0] == S03_LAUNCHER or argv[:1] == ["qvm-features"] and argv[2:] == ["virtio-gpu"]
                             for argv in self.argvs))
        self.console("gpu-nowindow", "sh native.sh AMD")

    def test_s03_console_echoes_a_fresh_nonce_and_the_log_is_read_from_before_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            before = time.time_ns() // 1000
            self.collect(tmp, S03_CFG)
            after = time.time_ns() // 1000
        consoles = [i for i, argv in enumerate(self.argvs) if len(argv) == 7 and argv[-1].startswith("echo ")]
        runs = [s03.CONSOLE_RUN.fullmatch(self.argvs[i][-1]) for i in consoles]
        self.assertEqual([run.group(2) if run else None for run in runs],
                         ["sh native.sh AMD", "sh native.sh AMD", "sh software.sh AMD"])
        self.assertEqual(len({run.group(1) for run in runs}), 3)
        for i in consoles:
            log = self.argvs[i + 1]
            self.assertEqual(log[:3], ["journalctl", "-o", "short-iso-precise"])
            seconds, micro = log[3].removeprefix("--since=@").split(".")
            self.assertTrue(before <= int(seconds) * 1_000_000 + int(micro) <= after, log[3])


def s11_cfg() -> dict:
    """S11's context, fresh for each run: collect adds to its expect.json the paths that the probes try"""
    return {"expect": {"render_node": "/dev/dri/renderD128", "sensitive_paths": ["/dev/dri/card1"]},
            "socket_path": "/run/qubes-virtgpu/{xid}/gpu.sock0", "server_unit": "qubes-virtgpu-host@{xid}.service"}


class S11CollectorTests(unittest.TestCase):
    """S11's collector on S11Double (update r6's live run): S04's X preflight, each unit's descriptor store (finding G),
    and the first renderer killed before the second qube's client runs (fix 3)"""

    def collect(self, which=x_tools_present, display=True) -> S11Double:
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ), mock.patch("shutil.which", which), \
                mock.patch.object(gpu, "amdgpu_trace", lambda col, prefix: contextlib.nullcontext()):
            os.environ.pop("DISPLAY", None)
            os.environ.pop("XAUTHORITY", None)
            col = S11Double(Path(t) / "case", s11_cfg())
            col.flags, col.display = {"apps": "gpu-a,gpu-b"}, display
            with self.assertRaises(SystemExit) as stop:   # at the latest the cross-qube step: no lending window here
                gpu.s11(col)
        col.stopped = str(stop.exception)
        return col

    def test_s11_stops_without_x_tools(self):
        col = self.collect(lambda tool: None if tool == "xwd" else f"/usr/bin/{tool}")
        self.assertEqual((col.stopped, col.argvs), ("lend-qa S11: dom0 has no xwd", S11_PREFLIGHT))

    def test_s11_stops_without_display(self):
        col = self.collect(display=False)
        self.assertEqual((col.stopped, col.argvs), ("lend-qa S11: no X display at :0", S11_PREFLIGHT + [["xset", "q"]]))

    def test_s11_records_each_units_descriptor_store(self):
        col = self.collect()
        for unit in (f"qubes-virtgpu-xenstore@{XID}.service", f"qubes-virtgpu-host@{XID}.service",
                     f"xen-vhost-frontend@{XID}.service"):
            self.assertIn(["systemctl", "show", "-p", "FileDescriptorStoreMax,NFileDescriptorStore", unit], col.argvs)
            self.assertIn(["systemd-analyze", "fdstore", "--json=short", unit], col.argvs)

    def test_s11_keeps_the_screen_awake_to_its_end(self):
        col = self.collect()
        self.assertEqual(col.argvs[:5], S11_PREFLIGHT + [["xset", "q"], ["xset", "q"], ["xset", "s", "off", "-dpms"]])
        self.assertEqual(col.argvs[-2:], [["xset", "s", "600", "600", "+dpms"], ["xset", "q"]])

    def test_s11_records_each_frontends_binding(self):
        # r10 (sechost-sync2 round 4): before the kill, which units each qube's frontend unit is bound to, after and stops;
        # review 4 F3: in the same call, its XenStore filter's; round 6 (review 5 F2): and its GPU server's, then the mount
        # units of their mount paths; round 7 (review 6 F1, F2): with the slices of their templates and the hang observer
        col = self.collect()
        self.assertIn("FragmentPath", s11.SHOW_BINDING[3].split(","))
        for app in ("gpu-a", "gpu-b"):
            self.assertEqual(col.ran.get(f"{app}/frontend-deps"), [
                *s11.SHOW_BINDING, f"xen-vhost-frontend@{XID}.service", f"qubes-virtgpu-xenstore@{XID}.service",
                f"qubes-virtgpu-host@{XID}.service", "system-xen\\x2dvhost\\x2dfrontend.slice",
                "system-qubes\\x2dvirtgpu\\x2dxenstore.slice", "system-qubes\\x2dvirtgpu\\x2dhost.slice",
                "qubes-virtgpu-observer.service"])
            self.assertEqual(col.ran.get(f"{app}/frontend-mounts"), [
                "systemctl", "show", "-p", "Id,LoadState,FragmentPath", "--", "-.mount", "tmp.mount", "var.mount",
                "var-tmp.mount", "run.mount", "run-qubes\\x2dvirtgpu.mount", f"run-qubes\\x2dvirtgpu-{XID}.mount",
                "run-qubes\\x2dvirtgpu\\x2druns.mount"])
            self.assertLess(col.order.index(f"{app}/frontend-deps"), col.order.index("kill"))
            self.assertLess(col.order.index(f"{app}/frontend-mounts"), col.order.index("kill"))

    def test_s11_kills_the_first_renderer_before_the_survivor_client(self):
        col = self.collect()
        self.assertEqual(col.ran.get("kill"), ["systemctl", "kill", "--signal=SIGKILL", f"qubes-virtgpu-host@{XID}.service"])
        self.assertLess(col.order.index("kill"), col.order.index("after-kill/client"))


#: r10 (COMPAT H2): S11's first commands, before it changes anything: is either qube blocked from the GPU?
S11_PREFLIGHT = [["qvm-features", "gpu-a", "gpu-blocked"], ["qvm-features", "gpu-b", "gpu-blocked"]]
BLOCKED_VALUE = "2026-12-14T00:21:07Z server-crash SIGKILL"


class BlockedAnswers:
    """TEST DOUBLE mixin: qvm-features answers `qvm-features <qube> gpu-blocked` with `answers[qube]`, (exit status,
    output) or (exit status, output, stderr), or None, which Collector.run returns for a command that timed out; a qube
    not in `answers` has the feature unset (exit 1, nothing printed)"""
    answers: dict = {}

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        if argv[:1] != ["qvm-features"] or argv[2:] != ["gpu-blocked"]:
            return super().run(obs, argv, where, stdin, cwd, timeout)
        answer = self.answers.get(argv[1], (1, ""))
        self.argvs.append(list(argv))
        if answer is None:
            return None
        rc, out, err = (*answer, "")[:3]
        self._record(obs, list(argv), where, rc, out.encode(), err.encode(), (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, rc, out.encode(), err.encode())


class BlockedDouble(BlockedAnswers, DesktopDouble):
    """TEST DOUBLE: DesktopDouble's dom0 desktop with BlockedAnswers"""


class BlockedS11Double(BlockedAnswers, S11Double):
    """TEST DOUBLE: S11Double's dom0 with BlockedAnswers"""


class GpuBlockedTests(unittest.TestCase):
    """r10 (COMPAT H1, H2): a GPU case stops before it changes anything when a qube it gives the GPU is blocked from it,
    and S11 reads the block its kill set on the first qube and clears it, whatever its run did"""

    def collect(self, case: str, answers: dict, stage: str = "") -> BlockedDouble:
        """case's collector on a BlockedDouble whose qubes answer as `answers` says; self.stopped: why it stopped"""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"LEND_QA_STAGE": stage}), \
                mock.patch("shutil.which", x_tools_present), \
                mock.patch.object(gpu, "amdgpu_trace", lambda col, prefix: contextlib.nullcontext()):
            os.environ.pop("DISPLAY", None)
            os.environ.pop("XAUTHORITY", None)
            cfg = {"S02": {"dvm_template": "default-dvm", "disp_copy_name": "disp-copy", "clone_name": "gpu-clone",
                           "disp_own_name": "disp-own", "stock_vm": "stock-a"},
                   "S03": S03_CFG, "S04": {"server_unit": "qubes-virtgpu-host@{xid}.service",
                                            "lavapipe_icd": "/usr/share/vulkan/icd.d/lvp_icd.x86_64.json"},
                   "S11": s11_cfg()}[case]
            col = (BlockedS11Double if case == "S11" else BlockedDouble)(Path(tmp), cfg)
            col.case, col.answers = case, answers
            col.flags = {"S02": {"app": "gpu-a", "control": "gpu-off"}, "S03": {"app": "gpu-a"},
                         "S04": {"app": "gpu-a", "markers": 2}, "S11": {"apps": "gpu-a,gpu-b"}}[case]
            self.stopped = None
            try:
                {"S02": host.s02, "S03": gpu.s03, "S04": gpu.s04, "S11": gpu.s11}[case](col)
            except (SystemExit, OSError) as exc:   # past the preflight, the doubles end each run somewhere
                self.stopped = str(exc)
        return col

    def test_a_blocked_qube_stops_each_gpu_case_before_any_change(self):
        for case, stage, before in (("S02", "", [list(host.DEFAULT_KERNEL_QUERY)]), ("S03", "", []), ("S04", "", []),
                                    ("S04", "calibration", []), ("S11", "", [])):
            with self.subTest(case=case, stage=stage):
                col = self.collect(case, {"gpu-a": (0, BLOCKED_VALUE + "\n")}, stage)
                self.assertEqual(self.stopped, f"lend-qa {case}: gpu-a is blocked from the GPU ({BLOCKED_VALUE}); clear "
                                               "it with qvm-features gpu-a gpu-blocked ''")
                self.assertEqual(col.argvs, before + [["qvm-features", "gpu-a", "gpu-blocked"]])
        col = self.collect("S11", {"gpu-b": (0, BLOCKED_VALUE + "\n")})
        self.assertEqual(col.argvs, S11_PREFLIGHT)
        self.assertIn("gpu-b is blocked from the GPU", self.stopped)

    def test_an_unblocked_qube_goes_on(self):
        # exit 1 with nothing printed (no such feature) or exit 0 with an empty value (cleared with gpu-blocked '')
        for answer in ((1, ""), (0, "\n")):
            for case, stage in (("S02", ""), ("S03", ""), ("S04", ""), ("S04", "calibration"), ("S11", "")):
                with self.subTest(answer=answer, case=case, stage=stage):
                    col = self.collect(case, {"gpu-a": answer, "gpu-b": answer}, stage)
                    self.assertNotIn("blocked", self.stopped or "")
                    asked = [i for i, argv in enumerate(col.argvs) if argv[:1] == ["qvm-features"] and argv[2:] == ["gpu-blocked"]]
                    self.assertGreater(len(col.argvs), asked[-1] + 1)

    def test_a_failed_query_stops_the_case(self):
        # review 3 F3: qvm-features reports qubesd's errors on stderr with exit 1, the exit of an unset feature too;
        # every answer but the two unblocked ones stops the case before any change, with what qvm-features printed
        for answer, why in (((2, ""), "failed (exit 2): nothing printed"),
                            ((1, "", "qvm-features: error: no such domain: 'gpu-a'\n"),
                             "failed (exit 1): qvm-features: error: no such domain: 'gpu-a'"),
                            ((1, "", "qvm-features: error: Failed to connect to qubesd service: [Errno 2]\n"),
                             "failed (exit 1): qvm-features: error: Failed to connect to qubesd service: [Errno 2]"),
                            ((1, "unexpected\n"), "failed (exit 1): unexpected"),
                            ((0, "", "qvm-features: error: Got empty response from qubesd\n"),
                             "failed (exit 0): qvm-features: error: Got empty response from qubesd"),
                            (None, "did not run to its end")):
            with self.subTest(answer=answer):
                col = self.collect("S03", {"gpu-a": answer})
                self.assertEqual(self.stopped, f"lend-qa S03: qvm-features gpu-a gpu-blocked {why}")
                self.assertEqual(col.argvs, [["qvm-features", "gpu-a", "gpu-blocked"]])

    def test_s11_reads_final_blocked_without_unblock_after_a_failed_run(self):
        with mock.patch.object(gpu, "s11_run", side_effect=RuntimeError("stopped before the qubes' stops")):
            with self.assertRaises(RuntimeError):
                with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ), \
                        mock.patch("shutil.which", x_tools_present):
                    os.environ.pop("DISPLAY", None)
                    os.environ.pop("XAUTHORITY", None)
                    col = BlockedS11Double(Path(tmp), s11_cfg())
                    col.case, col.flags = "S11", {"apps": "gpu-a,gpu-b"}
                    gpu.s11(col)
        self.assertEqual(col.argvs[-3:], [["qvm-features", "gpu-a", "gpu-blocked"],
                                          ["xset", "s", "600", "600", "+dpms"], ["xset", "q"]])
        self.assertNotIn(["qvm-features", "--unset", "gpu-a", "gpu-blocked"], col.argvs)


S11_CGROUP = "/system.slice/system-qubes\\x2dvirtgpu\\x2dhost.slice/qubes-virtgpu-host@12.service"


class S11EndDouble(S11Double):
    """TEST DOUBLE of S11's dom0 run to its end: the first qube has a lending window, so the cross-qube step goes on,
    and `systemctl show` of a unit shows its cgroup"""

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        canned = (WINDOW_BACKENDS if "xenstore-ls" in argv else
                  f"ControlGroup={S11_CGROUP}\n" if argv[:4] == list(s11.SHOW_UNIT) else None)
        if canned is None:
            return super().run(obs, argv, where, stdin, cwd, timeout)
        self.stdins[obs], self.ran[obs] = stdin, list(argv)
        self.order.append(obs)
        self.argvs.append(list(argv))
        self._record(obs, list(argv), where, 0, canned.encode(), b"", (0, 0), (0, 0))
        return subprocess.CompletedProcess(argv, 0, canned.encode(), b"")


class S11EndTests(unittest.TestCase):
    """S11's collector to the end of the run (update r6's rulings 1 and 2): each unit's state after its listings, and the
    renderer the test kills, read right before the kill and again once both qubes stopped"""

    def test_s11_records_unit_states_and_the_killed_renderers_end(self):
        traced = []
        @contextlib.contextmanager
        def rec_trace(col, prefix):
            traced.append((col.vendor, prefix))
            yield
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ), mock.patch("shutil.which", x_tools_present), \
                mock.patch.object(gpu, "amdgpu_trace", rec_trace):
            col = S11EndDouble(Path(t) / "case", s11_cfg())
            col.flags = {"apps": "gpu-a,gpu-b"}
            gpu.s11(col)
        self.assertEqual(traced, [("amd", "after-kill/")])
        self.assertIn(("after-kill/server-pid", ["systemctl", "show", "-p", "MainPID", f"qubes-virtgpu-host@{XID}.service"]),
                      [(obs, argv) for obs, argv in col.ran.items()])
        killed = f"qubes-virtgpu-host@{XID}.service"
        for unit in (f"qubes-virtgpu-xenstore@{XID}.service", killed, f"xen-vhost-frontend@{XID}.service"):
            self.assertIn([*s11.SHOW_STATE, unit], col.argvs)
        self.assertEqual(col.ran.get("kill-target"), [*s11.SHOW_UNIT, killed])
        self.assertEqual(col.ran.get("final-killed"), [*s11.SHOW_STATE, killed])
        self.assertEqual(col.ran.get("final-killed-procs"), ["cat", f"/sys/fs/cgroup{S11_CGROUP}/cgroup.procs"])
        self.assertEqual(col.order.index("kill-target") + 1, col.order.index("kill"))
        self.assertLess(col.order.index("stop-gpu-b"), col.order.index("final-killed"))


class LocaleTests(unittest.TestCase):
    """Update r6's live run: dom0's UTF-8 locale changes the messages collect parses, so S02-S12 collect in LC_ALL=C"""

    def test_a_wrapped_collector_runs_in_the_c_locale(self):
        with mock.patch.dict(os.environ, {"LC_ALL": "en_US.UTF-8"}):
            self.assertEqual(collectors.c_locale(lambda col: os.environ.get("LC_ALL"))(None), "C")

    def test_every_case_but_s01_collects_in_the_c_locale(self):
        self.assertEqual({case for case, collect in COLLECTORS.items() if getattr(collect, "c_locale", False)},
                         set(COLLECTORS) - {"S01"})

    def test_s01_collects_in_dom0s_own_locale(self):
        self.assertIs(COLLECTORS["S01"], host.s01)


if __name__ == "__main__":
    unittest.main()
