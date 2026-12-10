"""S03: actual AMD work, judged by the project's verify_native.py plus lend-qa's own pixel check."""
from __future__ import annotations

import base64
import binascii
import gzip
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from ..common import BoundRecords, no_added_privcmd_relaxation, stock_record, xenstore
from ..desktop import SUBMIT, server_of, server_record
from ..images import kvm_pattern_rgba
from ..raw import CaseData, Cmd, Missing, Unbound, Unparseable
from ..verdict import Outcome, Report

SOFTWARE = ("llvmpipe", "softpipe", "swrast", "lavapipe")
SESSIONS = ("native", "no-window", "software")
#: verify_native.py checks a control must fail: its two GL programs ran without the AMD hardware path
CONTROL_FAILS = ("renderer_names_vendor", "probe_renderer_names_vendor")
#: and checks it must pass: the same virtio GPU was there and the read-back pixels match, so the rejection
#: comes from the missing hardware path and nothing else
CONTROL_PASSES = ("guest_dri_nodes_are_the_virtio_gpu", "capset_drm_without_legacy", "readback_pixels_match")
#: the context key of each session's console command (collectors/gpu.py s03)
CONSOLE_COMMAND = {"native": "native_console_cmd", "no-window": "native_console_cmd", "software": "software_console_cmd"}
#: the session records whose output is evidence only from a command that succeeded; the pci-list, cmdline and
#: privcmd-params records' exit statuses are judged by the checks that read them, the server records' by
#: desktop.server_record
EXIT_ZERO = ("start", "console")
#: Rule E (update r6): Qubes cannot build a virtio GPU without a memory window. Its extension refuses a device
#: without one, and its launcher refuses a qube that did not opt in. With the context's no_window_refusal set to
#: this name, the no-window control is a qube without the opt-in, and its rejection is the launcher's refusal for
#: that qube's domain, before any device exists.
REFUSAL = "qubes-virtgpu-launch"
LAUNCHER = "/usr/libexec/qubes-virtgpu/qubes-virtgpu-launch"
REFUSED = "qubes-virtgpu-launch: qubesd started no virtio GPU instance for domain {xid}"
BACKEND_LISTING = ["xenstore-ls", "-f", "/local/domain/0/backend"]


def project_root() -> Path:
    env = os.environ.get("LEND_QA_PROJECT")
    return Path(env) if env else Path(__file__).resolve().parents[3]


def verify_native(console: bytes, server: bytes) -> tuple[int | None, dict | None, str]:
    script = project_root() / "qa/kvm/remote/verify_native.py"
    if not script.is_file():
        return None, None, f"{script} not found (set LEND_QA_PROJECT to the project checkout)"
    with tempfile.TemporaryDirectory(prefix="lend-qa-s03-") as tmp:
        (Path(tmp) / "console.log").write_bytes(console)
        (Path(tmp) / "server.log").write_bytes(server)
        run = subprocess.run([sys.executable, str(script), f"{tmp}/console.log", f"{tmp}/server.log", "AMD"],
                             capture_output=True, text=True, timeout=300)
    try:
        report = json.loads(run.stdout)
    except json.JSONDecodeError:
        report = None
    return run.returncode, report, run.stderr.strip()[-300:]


def readback(console: str) -> bytes | None:
    m = re.findall(r"^SMOKE readback_rgba_gz_b64=([A-Za-z0-9+/=]+)$", console, re.M)
    if len(m) != 1:
        return None
    try:
        return gzip.decompress(base64.b64decode(m[0], validate=True))
    except (binascii.Error, OSError, EOFError):
        return None


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    def context(key: str) -> str:
        value = data.json("context.json").get(key)
        if not isinstance(value, str) or not value:
            raise Unparseable(f"context.json names no {key}")
        return value

    def qube(session: str) -> str:
        """The qube the session ran in: the app, or for no-window the context's no_window_vm (collectors/gpu.py s03)"""
        return context("no_window_vm") if session == "no-window" else flags.get("app")

    def command(session: str, name: str) -> tuple[list[str], str] | None:
        """S03's command and host for the session's start and console; None for the other records"""
        vm = qube(session)
        if name == "start":
            return ["qvm-start", "--skip-if-running", vm], "dom0"
        if name == "console":
            return ["qvm-run", "-p", "--no-gui", "-u", "root", vm, context(CONSOLE_COMMAND[session])], f"vm:{vm}"
        if name == "feature":
            return ["qvm-features", vm, "virtio-gpu"], "dom0"
        if name == "refusal":
            return [LAUNCHER, "server", bound(session, "server-xid").out.strip()], "dom0"
        if name == "backend":
            return BACKEND_LISTING, "dom0"
        return None

    def window(session: str) -> tuple[int, int]:
        """When the session ran: from its qube's start to the next session's start, or the stock control's; the
        sessions started in their order"""
        i = SESSIONS.index(session)
        start = bound(session, "start")
        if i and start.t0 < bound(SESSIONS[i - 1], "start").t1:
            raise Unbound(f"{session}/start was taken before {SESSIONS[i - 1]}'s")
        later = SESSIONS[i + 1:]
        return start.t1, bound(later[0], "start").t0 if later else stock_record(data, "start").t0

    def bound(session: str, name: str) -> Cmd:
        """A record of the session bound to it (D2): taken while the session ran, exit 0 where its output is evidence
        (EXIT_ZERO), and S03's command for the start and the console; the server records as desktop.server_record binds
        them, the server log read after the console ended. Which unit the server records name, and the pci-list,
        cmdline and privcmd-params commands, are judged by the checks that read them (desktop.server_of, no_passthrough,
        no_added_privcmd_relaxation)"""
        if name.startswith("server-"):
            start, end = window(session)
            if name == "server-log":   # the journal of the session's unit, covering the console's run (its end alone is read)
                bound(session, "server-unit")
                start = data.clock(f"{session}/console")[1]
            return server_record(data, f"{session}/", name, (start, end), "cat")
        c = data.cmd(f"{session}/{name}")
        want = command(session, name)
        if want is not None and (c.argv != want[0] or c.where != want[1]):
            raise Unbound(f"{session}/{name}: {c.argv} on {c.where}, not {want[0]} on {want[1]}")
        if name in EXIT_ZERO and c.rc != 0:
            raise Unbound(f"{session}/{name}: {c.argv} exit {c.rc}")
        if name != "start":
            start, end = window(session)
            if not start <= c.t0 <= c.t1 <= end:
                raise Unbound(f"{session}/{name} [{c.t0}, {c.t1}] was not taken while the session ran ({start} to {end})")
        return c

    def record(obs: str) -> Cmd:
        """A record by name, bound by S03's rules or the stock control's (common.stock_record)"""
        owner, name = obs.split("/", 1)
        return stock_record(data, name) if owner == "stock" else bound(owner, name)

    @data.memo
    def run(session: str):
        """verify_native.py on the session's console, with the native session's server log; a control's is judged with an
        empty one, since a server log only adds verify_native.py's host check, which no control criterion reads"""
        server = bound(session, "server-log").stdout if session == "native" else b""
        return verify_native(bound(session, "console").stdout, server)

    def published(session: str):
        try:
            return run(session)
        except (Missing, Unparseable, Unbound) as exc:
            return None, None, str(exc)

    def native_verdict() -> Outcome:
        rc, report, err = run("native")
        failed = [k for k, v in (report or {}).get("checks", {}).items() if not v]
        ok = rc == 0 and report is not None and report.get("verdict") == "PASS"
        return ok, f"verify_native.py exit {rc}, verdict {(report or {}).get('verdict')}, failed checks {failed} {err}"

    def radeonsi() -> Outcome:
        m = re.search(r"^GL renderer: (.*)$", bound("native", "console").out, re.M)
        name = m.group(1) if m else ""
        return "radeonsi" in name and not any(s in name.lower() for s in SOFTWARE), f"GL renderer {name!r}"

    def pixels() -> Outcome:
        got, want = readback(bound("native", "console").out), kvm_pattern_rgba(0x123456)
        if got is None or len(got) != len(want):
            return False, f"readback {'missing or undecodable' if got is None else f'{len(got)} bytes'}, expected {len(want)}"
        wrong = sum(got[i:i + 4] != want[i:i + 4] for i in range(0, len(want), 4))
        return wrong == 0, f"{wrong} of 32768 RGBA pixels differ from pattern.h (marker 0x123456, alpha 0xff)"

    def submissions() -> Outcome:
        bound("native", "server-xid"), bound("native", "server-uuid")
        unit = dict(l.split("=", 1) for l in bound("native", "server-unit").out.splitlines() if "=" in l)
        log = bound("native", "server-log")
        scoped = f"_SYSTEMD_INVOCATION_ID={unit.get('InvocationID', '?')}" in log.argv
        count = sum(1 for line in log.out.splitlines() if SUBMIT.search(line))
        app_server = server_of(data, "native/", flags.get("app"))
        return (scoped and count >= 2 and app_server[0],
                f"{count} accepted amdgpu submissions; log scoped to the instance: {scoped}; {app_server[1]}")

    def workload(session: str):
        """A control's guest run: verify_native.py's exit status, report and note, the console, whether the workload
        booted and finished, the report's checks, and the hardware-path checks that did not fail"""
        rc, report, err = run(session)
        console = bound(session, "console").out
        booted = (re.search(r"^SMOKE_BOOT mode=native ", console, re.M) is not None
                  and re.search(r"^SMOKE_DONE mode=native$", console, re.M) is not None)
        checks = (report or {}).get("checks", {})
        hardware = [k for k in CONTROL_FAILS if checks.get(k) is not False]
        return rc, report, err, console, booted, checks, hardware

    def refused() -> Outcome:
        """Rule E: the no-window control is a qube without the opt-in, and Qubes refused it before any device existed:
        the feature is unset, the launcher refused the qube's domain with its own message, dom0's backend tree read
        after that holds no virtio device of the domain, its server unit never ran, and in the guest the workload
        finished without the hardware path and without a virtio GPU node"""
        vm, xid = qube("no-window"), bound("no-window", "server-xid").out.strip()
        feature, refusal, backend = bound("no-window", "feature"), bound("no-window", "refusal"), bound("no-window", "backend")
        unset = feature.rc == 1 and not feature.out and not feature.err
        said = refusal.rc == 1 and not refusal.out and refusal.err.strip() == REFUSED.format(xid=xid)
        devices = [path for path in xenstore(backend.out) if path.startswith(f"/local/domain/0/backend/virtio/{xid}/")]
        listed = backend.rc == 0 and backend.t0 >= refusal.t1 and bool(xenstore(backend.out))
        unit = dict(l.split("=", 1) for l in bound("no-window", "server-unit").out.splitlines() if "=" in l)
        bound("no-window", "server-uuid")
        own = server_of(data, "no-window/", vm)
        never_ran = own[0] and unit.get("InvocationID") == ""
        rc, report, err, _, booted, checks, hardware = workload("no-window")
        guest_node = checks.get("guest_dri_nodes_are_the_virtio_gpu") is not False
        ok = unset and said and listed and not devices and never_ran and not hardware and not guest_node and booted
        return ok, (f"no-window: refused before any device exists: {vm} (domain {xid}) has no opt-in {unset}; launcher exit "
                    f"{refusal.rc}, {refusal.err.strip()!r}; backend tree read after it {listed}, virtio devices of the "
                    f"domain {devices}; {own[1]}, which never ran {never_ran}; guest: verify_native.py exit {rc}, verdict "
                    f"{(report or {}).get('verdict')}, booted and finished {booted}, hardware-path checks not failed "
                    f"{hardware}, a virtio GPU node in the guest {guest_node} {err}".rstrip())

    def rejected(session: str) -> Outcome:
        """F15: the control booted and finished its workload, and verify_native.py rejects it for the named reason"""
        if session == "no-window" and data.json("context.json").get("no_window_refusal") is not None:
            if data.json("context.json")["no_window_refusal"] != REFUSAL:
                return False, f"no-window: context.json no_window_refusal names no known refusal, only {REFUSAL!r} is"
            return refused()
        rc, report, err, console, booted, checks, hardware = workload(session)
        missing = [k for k in CONTROL_PASSES if checks.get(k) is not True]
        windowless = session != "no-window" or re.search(r"^PROBE param HOST_VISIBLE=0 \(required\)$", console, re.M) is not None
        ok = rc == 1 and (report or {}).get("verdict") == "FAIL" and booted and not hardware and not missing and windowless
        return ok, (f"{session}: verify_native.py exit {rc}, verdict {(report or {}).get('verdict')}, booted and finished {booted}, "
                    f"hardware-path checks not failed {hardware}, device or pixel checks not passed {missing}"
                    + (f", no host-visible region {windowless}" if session == "no-window" else "") + f" {err}".rstrip())

    def no_passthrough() -> Outcome:
        """`xl pci-list` of the app's own domain exited 0 and listed no device"""
        rec = bound("native", "pci-list")
        rows = [l for l in rec.out.splitlines() if l.strip() and not l.startswith("Vdev")]
        listed = rec.rc == 0
        mine = rec.argv == ["xl", "pci-list", flags.get("app")]
        return listed and mine and not rows, f"{' '.join(rec.argv)} exit {rec.rc}, devices: {rows}"

    rep.check("native-verdict", native_verdict)
    rep.check("native-radeonsi", radeonsi)
    rep.check("shader-rgba", lambda: (re.search(r"^RGBA8: ff0000ff 00ff00ff$", bound("native", "console").out, re.M) is not None,
                                      "native RGBA8 line is ff0000ff 00ff00ff"))
    rep.check("readback-pixels", pixels)
    rep.check("host-submissions", submissions)
    rep.check("no-passthrough", no_passthrough)
    rep.check("no-window-control-rejected", lambda: rejected("no-window"))
    rep.check("software-control-rejected", lambda: rejected("software"))
    rep.check("no-added-privcmd-relaxation", lambda: no_added_privcmd_relaxation(BoundRecords(record), list(SESSIONS)))
    with data.unjudged("verify-native.json and controls.json publish verify_native.py's runs, which the checks judge"):
        rep.publish("verify-native.json", json.dumps(published("native")[1], indent=1) + "\n")
        rep.publish("controls.json", json.dumps({s: {"exit": published(s)[0], "verdict": (published(s)[1] or {}).get("verdict"),
                                                     "failed": sorted(k for k, v in (published(s)[1] or {}).get("checks", {}).items() if not v)}
                                                 for s in SESSIONS[1:]}, indent=1) + "\n")
