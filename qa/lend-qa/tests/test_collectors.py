"""Collector code on a TEST DOUBLE of a Qubes dom0: window discovery and S01's stock stage without virtio backend keys
(decision 2), the record of a recreated borrower incarnation (decision 6), and S04's border calibration stage
(PLAN.md A29)."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lendqa.cases import s01, s11  # noqa: E402
from lendqa.collect import Collector  # noqa: E402
from lendqa import collectors  # noqa: E402
from lendqa.collectors import COLLECTORS, gpu, host, isolation, lab  # noqa: E402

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
        canned = {"domid": f"{XID}\n", "xenstore-ls": STOCK_BACKENDS, "-n": "/lib/modules/7.3.7/xen-privcmd.ko\n"}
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
                col = Dom0Double(Path(tmp), {"probe_qube": "lend-probe-a", "expect": {"packages": ["xen"]}})
                host.s01(col)
                argv = {p.name.removesuffix(".cmd.json"): json.loads(p.read_text())["argv"]
                        for p in (col.private / stage).glob("*.cmd.json")}
                transactions = {"dnf-history-tx-2", "dnf-history-tx-1"} if stage in s01.QUBES else set()
                self.assertEqual(set(argv) | {obs.split("/", 1)[1] for obs in col.sessions},
                                 set(s01.RECORDS[stage]) | transactions)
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
S10_CFG = {"slot": 1, "race_pages": 64, "guest_run_ms": 1000, "lender_domain": "lend-driver",
           "lender_probe": "/usr/local/bin/lend-probe", "reuse_borrower": "lend-reuse",
           "borrowers": {"lender-death": "lend-t-ldeath"}, "stopped_units": ["qubes-virtgpu-host@{xid}.service"],
           "kunit": KUNIT, "window_lender_unit": "xen-vhost-frontend@{xid}.service"}


class LenderDouble(Dom0Double):
    """TEST DOUBLE of an R4.3 dom0 with probe-lender borrowers (diag5): each qube runs with XID 12 and a lending window;
    a command whose argv holds a `failing` text exits 1, the lend-session holders listing shows the borrower's
    frontend when `held`, and the lender domain's kallsyms has `lend_symbols` privcmd_lend symbols. A34, A35: the staged
    s10-domctl prints `usage`, `doms` gives a qube another XID, and XenStore names each XID as `names` says. It keeps what
    collect writes on stdin."""

    def __init__(self, root: Path, case: str, cfg: dict, failing=(), held=False, lend_symbols=3, usage=SET_TARGET_ONLY,
                 doms=None, names=None):
        super().__init__(root, cfg)
        self.case, self.context = case, {"tools": TOOLS}
        self.failing, self.held, self.lend_symbols = failing, held, lend_symbols
        self.usage, self.doms, self.names = usage, doms or {}, names or {}
        self.stdins: dict[str, bytes] = {}

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        text = " ".join(argv)
        rc, stdout, stderr = 0, "", ""
        if any(f in text for f in self.failing):
            rc = 1
        elif argv == [TOOLS["s10_set_target"]]:
            rc, stderr = 2, self.usage
        elif argv[0] == "xenstore-read":
            name = self.names.get(int(argv[1].split("/")[3]))
            rc, stdout = (0, f"{name}\n") if name else (1, "")
        elif "privcmd-lend" in text:
            stdout = f"pid=50798 unit=xen-vhost-frontend@{XID}.service\nHOLDERS 1\n" if self.held else "HOLDERS 0\n"
        elif "/proc/kallsyms" in text:
            rc, stdout = (0 if self.lend_symbols else 1), f"{self.lend_symbols}\n"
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
                         b"[Service]\nType=simple\nExecStart=\nExecStart=/usr/bin/sleep infinity\n")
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

    def test_s10_names_not_throwaway_refuse_set_target(self):
        for names in ({XID: "lend-t-ldeath", 26: "sys-usb"}, {XID: "sys-net", 26: "lend-driver"}):
            with self.subTest(names=names), tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as stop:
                col = LenderDouble(Path(tmp), "S10", S10_CFG, doms={"lend-driver": 26}, names=names)
                col.flags = {"race": "lender-death"}
                isolation.s10(col)
            self.assertIn("no set-target", str(stop.exception))
            self.assertEqual([a for a in col.argvs if a[0] == "xenstore-read"],
                             [["xenstore-read", "/local/domain/26/name"], ["xenstore-read", f"/local/domain/{XID}/name"]])
            self.assertFalse(any(a[1:2] == ["set-target"] for a in col.argvs))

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
        self.assertFalse(any(a[:2] == ["xl", "destroy"] for a in col.argvs))

    def test_s10_reads_after_lender_death_never_start_the_borrower(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = LenderDouble(Path(tmp), "S10", S10_CFG, names=THROWAWAYS)
            isolation.after_lender_death(col, "lender-death", ("lend-t-ldeath", XID), ("lend-driver", 26), 64)
        self.assertEqual([a for a in col.argvs if a[0] == "qvm-run"],
                         [["qvm-run", "-p", "--no-gui", "--no-autostart", "-u", "root", "lend-t-ldeath",
                           f"{TOOLS['lend_guest']} read 0 64 1 {cpu}"] for cpu in (1, 0)])
        self.assertEqual([a for a in col.argvs if a[:2] == ["xl", "destroy"]], [["xl", "destroy", str(XID)], ["xl", "destroy", "26"]])

    def test_s10_end_destroys_only_qubes_still_named_throwaway(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = LenderDouble(Path(tmp), "S10", S10_CFG, names={XID: "sys-usb"})
            isolation.after_lender_death(col, "lender-death", ("lend-t-ldeath", XID), ("lend-driver", 26), 64)
        self.assertEqual([a for a in col.argvs if a[0] == "xenstore-read"],
                         [["xenstore-read", f"/local/domain/{XID}/name"], ["xenstore-read", "/local/domain/26/name"]])
        self.assertFalse(any(a[:2] == ["xl", "destroy"] for a in col.argvs))


class S08Double(LenderDouble):
    """TEST DOUBLE of S08's dom0: like subprocess.run without text=True, it refuses stdin that is not bytes (the live
    dry run's TypeError); `xl debug-keys`, S08's first command after its cells, ends the run with Reached"""

    class Reached(Exception):
        pass

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        if stdin is not None and not isinstance(stdin, bytes):
            raise TypeError("memoryview: a bytes-like object is required, not 'str'")
        if argv[:2] == ["xl", "debug-keys"]:
            raise self.Reached(obs)
        return super().run(obs, argv, where, stdin, cwd, timeout)


class NoTrace:   # TEST DOUBLE of lab.Phase and lab.XenTrace: S08's tracing is not under test here
    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def stop(self):
        pass


S08_CFG = {"borrower": "lend-borrower-a", "slot": 1, "ram_gfn": "0x1000", "assignable_bdf": "0000:03:00.0",
           "assigned_borrower": "lend-borrower-b", "window_lender_unit": "xen-vhost-frontend@{xid}.service"}


@mock.patch.object(lab, "trace_preflight", no_trace_preflight)
@mock.patch.object(lab, "tracing", lambda col: contextlib.nullcontext())
class S08CellTests(unittest.TestCase):
    """diag5 (L2): S08 collect crashed on its first dom0 cell, so no dom0, IOMMU or peer record was taken"""

    def test_s08_dom0_cells_reach_the_iommu_records(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(isolation, "Phase", NoTrace), \
                mock.patch.object(isolation, "XenTrace", NoTrace), \
                mock.patch.object(isolation, "ftrace_start", lambda col: None), \
                mock.patch.object(isolation, "ftrace_save", lambda col, phase: None):
            col = S08Double(Path(tmp), "S08", S08_CFG)
            col.flags = {"matrix": "present", "actors": "dom0"}
            with self.assertRaises(S08Double.Reached):
                COLLECTORS["S08"](col)
        self.assertEqual(col.stdins["cells/present-dom0-foreign-map-window"], f"foreign-map {XID} 0x140000\n".encode())
        self.assertEqual(col.stdins["cells/present-dom0-foreign-map-ram"], f"foreign-map {XID} 0x1000\n".encode())


class CalibrationTests(unittest.TestCase):
    def test_s04_calibration_stage_records_only_the_calibration(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"LEND_QA_STAGE": "calibration"}), \
                mock.patch("shutil.which", x_tools_present):
            col = DesktopDouble(Path(tmp))
            col.flags = {"app": "gpu-a", "markers": 2}
            gpu.s04(col)
            recorded = sorted(str(p.relative_to(col.private)).removesuffix(".cmd.json") for p in col.private.rglob("*.cmd.json"))
            self.assertEqual(recorded, ["calibration/capture-1", "calibration/start", "calibration/tree-1",
                                        "calibration/x/restore", "calibration/x/screen-awake", "calibration/x/xset-after",
                                        "calibration/x/xset-before", "calibration/xprop-1"])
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
            self.assertEqual(col.argvs, [])

    def test_s04_stops_without_display(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = DesktopDouble(Path(tmp))
            col.display = False
            with self.assertRaises(SystemExit) as stop:
                self.collect(col)
            self.assertEqual(str(stop.exception), "lend-qa S04: no X display at :0")
            self.assertEqual(col.argvs, [["xset", "q"]])

    def test_s04_keeps_the_screen_awake(self):
        with tempfile.TemporaryDirectory() as tmp:
            col = DesktopDouble(Path(tmp))
            self.collect(col)
            self.assertEqual(col.argvs[:2], [["xset", "q"], ["xset", "s", "off", "-dpms"]])
            self.assertEqual(col.argvs[-2:], [["xset", "s", "600", "600", "+dpms"], ["xset", "q"]])
            self.assertEqual(set(col.displays), {":0"})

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


class RefusedControlDouble(Dom0Double):
    """TEST DOUBLE of an R4.3 dom0 for S03's refused control: qvm-features exits 1 silently for a qube without the
    opt-in, or prints `opted` for one that has it"""
    opted = ""

    def run(self, obs, argv, where="dom0", stdin=None, cwd=None, timeout=0):
        if argv[0] != "qvm-features":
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

    def test_s03_refused_control_asks_the_launcher_after_the_opt_in_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.collect(tmp, S03_CFG)
        feature = self.argvs.index(["qvm-features", "gpu-nowindow", "virtio-gpu"])
        refusal = self.argvs.index([S03_LAUNCHER, "server", str(XID)])
        backend = self.argvs.index(["xenstore-ls", "-f", "/local/domain/0/backend"])
        console = self.argvs.index(["qvm-run", "-p", "--no-gui", "-u", "root", "gpu-nowindow", "sh native.sh AMD"])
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
        self.assertFalse(any(argv[0] in (S03_LAUNCHER, "qvm-features") for argv in self.argvs))
        self.assertIn(["qvm-run", "-p", "--no-gui", "-u", "root", "gpu-nowindow", "sh native.sh AMD"], self.argvs)


def s11_cfg() -> dict:
    """S11's context, fresh for each run: collect adds to its expect.json the paths that the probes try"""
    return {"expect": {"render_node": "/dev/dri/renderD128", "sensitive_paths": ["/dev/dri/card1"]},
            "socket_path": "/run/qubes-virtgpu/{xid}/gpu.sock0", "server_unit": "qubes-virtgpu-host@{xid}.service"}


class S11CollectorTests(unittest.TestCase):
    """S11's collector on S11Double (update r6's live run): S04's X preflight, each unit's descriptor store (finding G),
    and the first renderer killed before the second qube's client runs (fix 3)"""

    def collect(self, which=x_tools_present, display=True) -> S11Double:
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ), mock.patch("shutil.which", which):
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
        self.assertEqual((col.stopped, col.argvs), ("lend-qa S11: dom0 has no xwd", []))

    def test_s11_stops_without_display(self):
        col = self.collect(display=False)
        self.assertEqual((col.stopped, col.argvs), ("lend-qa S11: no X display at :0", [["xset", "q"]]))

    def test_s11_records_each_units_descriptor_store(self):
        col = self.collect()
        for unit in (f"qubes-virtgpu-xenstore@{XID}.service", f"qubes-virtgpu-host@{XID}.service",
                     f"xen-vhost-frontend@{XID}.service"):
            self.assertIn(["systemctl", "show", "-p", "FileDescriptorStoreMax,NFileDescriptorStore", unit], col.argvs)
            self.assertIn(["systemd-analyze", "fdstore", "--json=short", unit], col.argvs)

    def test_s11_kills_the_first_renderer_before_the_survivor_client(self):
        col = self.collect()
        self.assertEqual(col.ran.get("kill"), ["systemctl", "kill", "--signal=SIGKILL", f"qubes-virtgpu-host@{XID}.service"])
        self.assertLess(col.order.index("kill"), col.order.index("after-kill/client"))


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
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ), mock.patch("shutil.which", x_tools_present):
            col = S11EndDouble(Path(t) / "case", s11_cfg())
            col.flags = {"apps": "gpu-a,gpu-b"}
            gpu.s11(col)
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
