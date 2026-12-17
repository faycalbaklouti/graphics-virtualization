"""S03: actual AMD work, judged by the project's verify_native.py plus lend-qa's own pixel check."""
from __future__ import annotations

import base64
import binascii
import calendar
import gzip
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from ..common import BoundRecords, no_added_privcmd_relaxation, stock_record, xenstore
from ..desktop import (NOUVEAU_SUBMIT, SUBMIT, i915_requests, nouveau_video_violations, server_of, server_pid,
                       server_record, submit_pattern)
from ..images import kvm_pattern_rgba
from ..raw import CaseData, Cmd, Missing, Unbound, Unparseable
from ..verdict import Outcome, Report
from .s02 import SERVICES

SOFTWARE = ("llvmpipe", "softpipe", "swrast", "lavapipe", "venus", "swiftshader")
OTHER_WIRE1_DRIVERS = re.compile(r"\b(?:asahi|panfrost|panthor)\b", re.IGNORECASE)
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
#: R6-A5: the context values S03 accepts: the console of lend-qa's guest script (guest/native-console.sh), the same
#: script with Mesa's software renderer forced for the software session (R6-R6), and the qubes lane's renderer unit of
#: the qube's domain (S02's SERVICES)
NATIVE_CONSOLE = "sh /usr/local/lib/lend-qa/native-console.sh AMD"
#: R6-R34 (qa round 6): software for every path render-check --native takes: GL (LIBGL_ALWAYS_SOFTWARE), the GBM device
#: it opens renderD128 through (GBM_ALWAYS_SOFTWARE) and Gallium's driver (GALLIUM_DRIVER=llvmpipe). With
#: LIBGL_ALWAYS_SOFTWARE alone, the live S03 run's software control still rendered on radeonsi.
SOFTWARE_CONSOLE = f"LIBGL_ALWAYS_SOFTWARE=1 GBM_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe {NATIVE_CONSOLE}"
EXPECTED_CONTEXT = {"native_console_cmd": NATIVE_CONSOLE, "software_console_cmd": SOFTWARE_CONSOLE,
                    "server_unit": dict(SERVICES)["renderer"]}
#: allgpu: an Intel run's context: the same commands with the script's vendor argument Intel, the name that
#: verify_native.py looks for in GL_VENDOR and the renderer, and the guest's GL readback probe in the renderer
INTEL_CONTEXT = {key: value.replace(" AMD", " Intel") if key.endswith("_console_cmd") else value
                 for key, value in EXPECTED_CONTEXT.items()}
#: allgpu: Mesa's iris names a device `Mesa <device name>`, and Intel's device names start with Intel (Mesa 26.2.8
#: src/gallium/drivers/iris/iris_screen.c, iris_get_name(); iris_get_vendor() returns "Intel")
IRIS_RENDERER = "Mesa Intel"
NVIDIA_CONTEXT = {key: value.replace(" AMD", " NVIDIA") if key.endswith("_console_cmd") else value
                  for key, value in EXPECTED_CONTEXT.items()}
ZINK_VENDOR = "Mesa"
NOUVEAU_CAPSET_WORDS = re.compile(r"^PROBE get_caps\(drm\): first words 00000001 [0-9a-f]{8} [0-9a-f]{8} [0-9a-f]{8}$", re.M)
#: allgpu: the verify_native.py check that counts amdgpu's submission line in the server log; i915 prints none, so an
#: Intel run's host-submissions counts i915's requests (desktop.i915_requests) in its place
NATIVE_SUBMISSIONS = "host_accepted_gpu_submissions"
#: R6-A5: collect runs each session's console as `echo LEND_QA_RUN=<nonce>; <command>` (console_line) with a fresh
#: nonce, so its first line names the run that printed it
RUN_MARK = "LEND_QA_RUN"
CONSOLE_RUN = re.compile(rf"echo {RUN_MARK}=([0-9a-f]{{16}}); (.*)", re.S)
#: R6-A5: a session's server log, `journalctl -o short-iso-precise --since=@<seconds>.<microseconds> <scope>`, read
#: from a CLOCK_REALTIME taken right before the console; each entry line starts with its CLOCK_REALTIME
JOURNAL = "short-iso-precise"
ISO_LINE = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)\.(\d{6})([+-])(\d\d):?(\d\d) .*")


#: R6-R80 (qa round 6): the software control renders inside the guest, so the journal of its own GPU server may hold no
#: line in its window: an emptied software/server-log, still read, bound to the server's InvocationID and covering the
#: run, is a correct reading of no submission. Removing the record or failing it still fails the check.
SOFTWARE_LOG_EMPTY = ("the software control renders inside the guest with llvmpipe, so its own server's journal, read and "
                      "covering the run, may be empty: 0 submissions")
I915_CLOCK_COPY = ("each i915 trace's clock file is collect's instance's trace_clock, set to mono for every trace: another "
                   "session's copy holds the same bytes")
ABLATION_EXEMPT = {("software-control-rejected", "software/server-log", "empty"): SOFTWARE_LOG_EMPTY,
                   **{(check, "*/i915-trace-clock.txt", "other"): I915_CLOCK_COPY
                      for check in ("host-submissions", "software-control-rejected")}}


#: r10 (COMPAT H6): the server's line for a query that the native context answered EINVAL, as an allow-list answers one
#: it refuses (secnative 0009-0010; virglrenderer amdgpu_ccmd_query_info(): `ioctl error: fd: <fd> request.query: 0x<q>
#: r: -22|-22 <strerror>`)
REFUSED_QUERY = re.compile(r"ioctl error: .*\br: -22\b")


def console_line(run: str, command: str) -> str:
    return f"echo {RUN_MARK}={run}; {command}"


def since_ns(argument: str) -> int:
    """R6-R80 (qa round 6): a server-log read's start, `--since=@<seconds>.<microseconds>` (desktop.SINCE), as
    CLOCK_REALTIME ns"""
    seconds, micros = argument.removeprefix("--since=@").split(".")
    return int(seconds) * 1_000_000_000 + int(micros) * 1_000


def journal_lines(text: str) -> list[tuple[int, str]]:
    """`journalctl -o short-iso-precise` output -> (CLOCK_REALTIME ns, line) of each entry; a line without a timestamp
    (`-- No entries --`, a message's continuation) is none"""
    out = []
    for line in text.splitlines():
        m = ISO_LINE.fullmatch(line)
        if m:
            year, month, day, hour, minute, second, micro = map(int, m.groups()[:7])
            offset = (int(m[9]) * 3600 + int(m[10]) * 60) * (1 if m[8] == "+" else -1)
            seconds = calendar.timegm((year, month, day, hour, minute, second)) - offset
            out.append((seconds * 1_000_000_000 + micro * 1000, line))
    return out


def project_root() -> Path:
    """The graphics-virtualization checkout whose files S02 and S03 read: LEND_QA_PROJECT, or else, R6-R57 (qa round 6),
    the repository root of the published layout, two levels above lend-qa (<repo>/qa/lend-qa/lendqa/cases/s03.py)"""
    env = os.environ.get("LEND_QA_PROJECT")
    return Path(env) if env else Path(__file__).resolve().parents[4]


def verify_native(console: bytes, server: bytes, vendor: str = "AMD") -> tuple[int | None, dict | None, str]:
    script = project_root() / "qa/kvm/remote/verify_native.py"
    if not script.is_file():
        return None, None, f"{script} not found (set LEND_QA_PROJECT to the project checkout)"
    with tempfile.TemporaryDirectory(prefix="lend-qa-s03-") as tmp:
        (Path(tmp) / "console.log").write_bytes(console)
        (Path(tmp) / "server.log").write_bytes(server)
        run = subprocess.run([sys.executable, str(script), f"{tmp}/console.log", f"{tmp}/server.log", vendor],
                             capture_output=True, text=True, timeout=300)
    try:
        report = json.loads(run.stdout)
    except json.JSONDecodeError:
        report = None
    return run.returncode, report, run.stderr.strip()[-300:]


def is_zink_nvk(name: str) -> bool:
    return name.lower().startswith("zink ") and "NVK" in name and not any(s in name.lower() for s in SOFTWARE)


def _fnv1a64(data: bytes) -> str:
    value = 0xCBF29CE484222325
    for byte in data:
        value = ((value ^ byte) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return f"{value:016x}"


def _only(lines: list[str], pattern: str) -> re.Match | None:
    found = [m for m in map(re.compile(pattern).search, lines) if m]
    return found[0] if len(found) == 1 else None


def verify_native_nvidia(console: bytes, server: bytes) -> tuple[int, dict, str]:
    lines = [line.rstrip("\r\n").replace("\r", "") for line in console.decode("utf-8", "replace").splitlines()]
    backend = [line.rstrip("\r\n") for line in server.decode("utf-8", "replace").splitlines()]
    host_submissions = sum(1 for line in backend if NOUVEAU_SUBMIT.search(line))
    mask = _only(lines, r"^virtio capset mask: 0x([0-9a-f]+)$")
    mask_value = int(mask.group(1), 16) if mask else None
    driver = _only(lines, r"Mesa driver: (\S+)")
    renderer = _only(lines, r"^GL renderer: (.*)$")
    rgba = _only(lines, r"^RGBA8: ([0-9a-f]{8}) ([0-9a-f]{8})$")
    probe_renderer = _only(lines, r"^GLPROBE egl .* renderer='(.*)' version=")
    probe_vendor = _only(lines, r"^GLPROBE egl \S+ vendor='([^']*)' renderer=")
    rb = _only(lines, r"^GLPROBE readback (\d+)x(\d+) mismatches=(\d+) gl_error=0x([0-9a-f]+) "
                      r"pattern_fnv1a64=([0-9a-f]{16}) readback_fnv1a64=([0-9a-f]{16})$")
    pixels = readback("\n".join(lines))
    dri_nodes = sorted(m.group(1) for m in map(
        re.compile(r"^c\S+\s+\d+\s+\S+\s+\S+\s+226,\s+\d+\s+.*\s(card\d+|renderD\d+)$").search, lines) if m)
    guest_pci = [m.groups() for m in map(
        re.compile(r"^guest-pci\| \S+ 0x([0-9a-f]{4}):0x[0-9a-f]{4} class=0x([0-9a-f]{6})$").search, lines) if m]
    no_pci = _only(lines, r"^guest-pci\| none$") is not None
    pci_lines = sum(1 for line in lines if line.startswith("guest-pci| "))
    want_image = kvm_pattern_rgba(0x123456)
    want_hash = _fnv1a64(bytes(b for i, b in enumerate(want_image) if i % 4 != 3))
    mismatches = (sum(pixels[i:i + 4] != want_image[i:i + 4] for i in range(0, len(want_image), 4))
                  if pixels is not None and len(pixels) == len(want_image) else None)
    verdicts = ("capset_probe", "native_render_check", "native_gl_readback")
    checks = {
        "guest_dri_nodes_are_the_virtio_gpu": dri_nodes == ["card0", "renderD128"],
        "guest_has_no_other_display_device": (no_pci and pci_lines == 1) or (
            bool(guest_pci) and pci_lines == len(guest_pci)
            and all(cls[:2] != "03" or ven == "1af4" for ven, cls in guest_pci)),
        "capset_drm_without_legacy": mask_value in (1 << 6, (1 << 6) | (1 << 5)),
        "mesa_driver_virtio_gpu": bool(driver) and driver.group(1) == "virtio_gpu",
        "renderer_names_vendor": bool(renderer) and is_zink_nvk(renderer.group(1)),
        "shader_pixels_match": bool(rgba) and rgba.group(1) + rgba.group(2) == "ff0000ff00ff00ff",
        "probe_renderer_names_vendor": bool(probe_renderer) and is_zink_nvk(probe_renderer.group(1)),
        "probe_gl_vendor_is_vendor": bool(probe_vendor) and probe_vendor.group(1) == ZINK_VENDOR,
        "readback_reported_clean": bool(rb) and (int(rb.group(1)), int(rb.group(2))) == (256, 128)
        and int(rb.group(3)) == 0 and int(rb.group(4), 16) == 0,
        "readback_pixels_exported": pixels is not None and len(pixels) == len(want_image),
        "readback_pixels_match": mismatches == 0,
        "readback_hashes_agree": bool(rb) and rb.group(5) == want_hash and rb.group(6) == want_hash
        and pixels is not None and _fnv1a64(bytes(b for i, b in enumerate(pixels) if i % 4 != 3)) == want_hash,
        "guest_verdicts_pass": _only(lines, r"^PROBE_RESULT PASS failures=0$") is not None
        and _only(lines, r"^GLPROBE_RESULT PASS$") is not None
        and all(_only(lines, rf"^SMOKE_RESULT {name}=PASS$") is not None for name in verdicts)
        and _only(lines, r"^SMOKE_DONE mode=native$") is not None,
        "host_accepted_gpu_submissions": host_submissions >= 2,
        "no_forbidden_video": not nouveau_video_violations("\n".join(lines) + "\n" + "\n".join(backend)),
        "no_other_wire1_driver": not OTHER_WIRE1_DRIVERS.search("\n".join(lines)),
    }
    report = {
        "vendor": "NVIDIA",
        "guest_dri_nodes": dri_nodes,
        "capset_mask": f"0x{mask_value:x}" if mask_value is not None else None,
        "mesa_driver": driver.group(1) if driver else None,
        "gl_renderer": renderer.group(1) if renderer else None,
        "gl_vendor": probe_vendor.group(1) if probe_vendor else None,
        "shader_rgba": rgba.group(1) + rgba.group(2) if rgba else None,
        "expected_shader_rgba": "ff0000ff00ff00ff",
        "readback_bytes": len(pixels) if pixels is not None else None,
        "readback_pixel_mismatches": mismatches,
        "readback_fnv1a64": rb.group(6) if rb else None,
        "expected_fnv1a64": want_hash,
        "host_accepted_gpu_submissions": host_submissions,
        "checks": checks,
        "verdict": "PASS" if all(checks.values()) else "FAIL",
    }
    return (0 if report["verdict"] == "PASS" else 1), report, ""


def readback(console: str) -> bytes | None:
    m = re.findall(r"^SMOKE readback_rgba_gz_b64=([A-Za-z0-9+/=]+)$", console, re.M)
    if len(m) != 1:
        return None
    try:
        return gzip.decompress(base64.b64decode(m[0], validate=True))
    except (binascii.Error, OSError, EOFError):
        return None


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    intel, nvidia = rep.vendor == "intel", rep.vendor == "nvidia"
    expected_context = INTEL_CONTEXT if intel else NVIDIA_CONTEXT if nvidia else EXPECTED_CONTEXT

    def context(key: str) -> str:
        value = data.json("context.json").get(key)
        if not isinstance(value, str) or not value:
            raise Unparseable(f"context.json names no {key}")
        if key in expected_context and value != expected_context[key]:
            raise Unparseable(f"context.json {key} is {value!r}, not S03's {expected_context[key]!r} (R6-A5, R6-R6, R6-R34)")
        return value

    def qube(session: str) -> str:
        """The qube the session ran in: the app, or for no-window the context's no_window_vm (collectors/gpu.py s03)"""
        return context("no_window_vm") if session == "no-window" else flags.get("app")

    def command(session: str, name: str, argv: list[str]) -> tuple[list[str], str] | None:
        """S03's command and host for the session's start and console (the console with the nonce its argv names);
        None for the other records"""
        vm = qube(session)
        if name == "start":
            return ["qvm-start", "--skip-if-running", vm], "dom0"
        if name == "console":
            run = CONSOLE_RUN.fullmatch(argv[-1]) if argv else None
            line = console_line(run.group(1) if run else "(no nonce)", context(CONSOLE_COMMAND[session]))
            return ["qvm-run", "-p", "--no-gui", "-u", "root", vm, line], f"vm:{vm}"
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
            return server_record(data, f"{session}/", name, (start, end), JOURNAL, since=True)
        c = data.cmd(f"{session}/{name}")
        want = command(session, name, c.argv)
        if want is not None and (c.argv != want[0] or c.where != want[1]):
            raise Unbound(f"{session}/{name}: {c.argv} on {c.where}, not {want[0]} on {want[1]}")
        if name in EXIT_ZERO and c.rc != 0:
            raise Unbound(f"{session}/{name}: {c.argv} exit {c.rc}")
        if name == "console":   # R6-A5: printed by this run, whose nonce the command echoed first
            run = CONSOLE_RUN.fullmatch(c.argv[-1])
            if run is None:   # review 4 F4: a command that echoes no nonce, as command() builds one for it
                raise Unbound(f"{session}/console: its command echoes no {RUN_MARK} nonce of 16 hex digits")
            nonce, first = run.group(1), c.out.split("\n", 1)[0]
            if first != f"{RUN_MARK}={nonce}":
                raise Unbound(f"{session}/console: its first line {first[:60]!r} is not its command's {RUN_MARK}={nonce}")
            if c.t0_real is None:
                raise Unbound(f"{session}/console has no CLOCK_REALTIME start")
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
        """verify_native.py on the session's console, with its own server log from the console's start on (R6-R45 (qa
        round 6): the software control's too); the no-window control's is judged with an empty one, since its server unit
        never ran, and so is (allgpu) every session on an Intel host: verify_native.py reads the log only to count
        amdgpu's submission line"""
        server = "".join(line + "\n" for line in in_run(session)).encode() if session != "no-window" and not intel else b""
        if nvidia:
            return verify_native_nvidia(bound(session, "console").stdout, server)
        return verify_native(bound(session, "console").stdout, server, "Intel" if intel else "AMD")

    def in_run(session: str) -> list[str]:
        """R6-A5: the lines of the session's server log stamped after its console started (CLOCK_REALTIME): a line
        before it is of an earlier run of the instance and says nothing of this one"""
        begun = bound(session, "console").t0_real
        return [line for ns, line in journal_lines(bound(session, "server-log").out) if ns >= begun]

    def published(session: str):
        try:
            return run(session)
        except (Missing, Unparseable, Unbound) as exc:
            return None, None, str(exc)

    def native_verdict() -> Outcome:
        rc, report, err = run("native")
        failed = [k for k, v in (report or {}).get("checks", {}).items() if not v]
        ok = rc == 0 and report is not None and report.get("verdict") == "PASS"
        if intel:   # allgpu: every check but the amdgpu log count, which host-submissions replaces with i915's requests
            ok = report is not None and bool(report.get("checks")) and set(failed) <= {NATIVE_SUBMISSIONS} \
                and rc == (1 if failed else 0)
            err = f"(Intel: {NATIVE_SUBMISSIONS} reads amdgpu's log line, host-submissions i915's requests) {err}"
        return ok, f"verify_native.py exit {rc}, verdict {(report or {}).get('verdict')}, failed checks {failed} {err}"

    def radeonsi() -> Outcome:
        m = re.search(r"^GL renderer: (.*)$", bound("native", "console").out, re.M)
        name = m.group(1) if m else ""
        return "radeonsi" in name and not any(s in name.lower() for s in SOFTWARE), f"GL renderer {name!r}"

    def iris() -> Outcome:
        """allgpu: native-iris, an Intel run's native-radeonsi: render-check's GL renderer and the GL readback probe's start
        with IRIS_RENDERER, the probe's GL vendor is Intel, and neither names a software renderer"""
        console = bound("native", "console").out
        m = re.search(r"^GL renderer: (.*)$", console, re.M)
        probe = re.search(r"^GLPROBE egl \S+ vendor='([^']*)' renderer='([^']*)' version=", console, re.M)
        name, (vendor, probe_name) = m.group(1) if m else "", probe.groups() if probe else ("", "")
        hardware = all(n.startswith(IRIS_RENDERER) and not any(s in n.lower() for s in SOFTWARE) for n in (name, probe_name))
        return hardware and vendor == "Intel", f"GL renderer {name!r}; GL readback probe: vendor {vendor!r}, renderer {probe_name!r}"

    def i915_session(session: str) -> tuple[list, list, int]:
        """allgpu: the i915 requests traced while the session's console ran (desktop.i915_requests): those of its server's
        main process (desktop.server_pid, read before the console), those of no process tracefs could name, and the pid"""
        console = bound(session, "console")
        pid = server_pid(data, f"{session}/", (window(session)[0], console.t0))
        requests = i915_requests(data, f"{session}/", (console.t0, console.t1))
        return [r for r in requests if r[1] == pid], [r for r in requests if r[1] is None], pid

    def i915_submissions() -> Outcome:
        """allgpu: host-submissions on an Intel host: at least two i915 requests of the app's own server process while the
        native console ran (its unit is the app's: server_of)"""
        bound("native", "server-xid"), bound("native", "server-uuid"), bound("native", "server-unit")
        context("server_unit")
        own, unnamed, pid = i915_session("native")
        app_server = server_of(data, "native/", flags.get("app"))
        return (len(own) >= 2 and app_server[0],
                f"{len(own)} i915 requests of the app's server (pid {pid}) while the console ran, {len(unnamed)} of no named "
                f"process; {app_server[1]}")

    def pixels() -> Outcome:
        got, want = readback(bound("native", "console").out), kvm_pattern_rgba(0x123456)
        if got is None or len(got) != len(want):
            return False, f"readback {'missing or undecodable' if got is None else f'{len(got)} bytes'}, expected {len(want)}"
        wrong = sum(got[i:i + 4] != want[i:i + 4] for i in range(0, len(want), 4))
        return wrong == 0, f"{wrong} of 32768 RGBA pixels differ from pattern.h (marker 0x123456, alpha 0xff)"

    def zink_nvk() -> Outcome:
        console = bound("native", "console").out
        m = re.search(r"^GL renderer: (.*)$", console, re.M)
        probe = re.search(r"^GLPROBE egl \S+ vendor='([^']*)' renderer='([^']*)' version=", console, re.M)
        name, (vendor, probe_name) = m.group(1) if m else "", probe.groups() if probe else ("", "")
        hardware = is_zink_nvk(name) and is_zink_nvk(probe_name)
        capset = NOUVEAU_CAPSET_WORDS.search(console) is not None
        bad_video = nouveau_video_violations(console)
        other_wire1 = OTHER_WIRE1_DRIVERS.search(console) is not None
        return hardware and vendor == ZINK_VENDOR and capset and not bad_video and not other_wire1, (
            f"GL renderer {name!r}; GL readback probe: vendor {vendor!r}, renderer {probe_name!r}; "
            f"nouveau capset wire v1: {capset}; other wire-1 driver: {other_wire1}; forbidden video lines: {bad_video[:2]}")

    def submissions() -> Outcome:
        bound("native", "server-xid"), bound("native", "server-uuid")
        context("server_unit")
        unit = dict(l.split("=", 1) for l in bound("native", "server-unit").out.splitlines() if "=" in l)
        log = bound("native", "server-log")
        scoped = f"_SYSTEMD_INVOCATION_ID={unit.get('InvocationID', '?')}" in log.argv
        pattern = submit_pattern(rep.vendor)
        driver_label = "nouveau" if nvidia else "amdgpu"
        run_lines = in_run("native")
        count = sum(1 for line in run_lines if pattern.search(line))
        earlier = sum(1 for _, line in journal_lines(log.out) if pattern.search(line)) - count
        bad_video = nouveau_video_violations("\n".join(run_lines)) if nvidia else []
        app_server = server_of(data, "native/", flags.get("app"))
        return (scoped and count >= 2 and not bad_video and app_server[0],
                f"{count} accepted {driver_label} submissions after the console started, {earlier} before it; log scoped to the "
                f"instance: {scoped}; forbidden video lines: {bad_video[:2]}; {app_server[1]}")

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
        context("server_unit")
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
        software, shown = software_shown(console) if session == "software" else (True, "")
        ok = rc == 1 and (report or {}).get("verdict") == "FAIL" and booted and not hardware and not missing and windowless
        ok = ok and software   # R6-R45
        return ok, (f"{session}: verify_native.py exit {rc}, verdict {(report or {}).get('verdict')}, booted and finished {booted}, "
                    f"hardware-path checks not failed {hardware}, device or pixel checks not passed {missing}"
                    + (f", no host-visible region {windowless}" if session == "no-window" else "") + shown + f" {err}".rstrip())

    def software_shown(console: str) -> Outcome:
        """R6-R45, R6-R80 (qa round 6): the software control rendered in software, shown rather than inferred from a
        missing line: render-check's `GL renderer:` line, between the capset probe's result and render-check's own, names
        llvmpipe; and the server log of the session's own GPU server shows no accepted amdgpu submission (SUBMIT) in the
        whole run. Its own server: the app's renderer instance, which server_of() finds from the session's server-uuid and
        server-xid, as the native session's is, and whose journal the log is (bound: the InvocationID that the session's
        server-unit showed, read after its console ended); that InvocationID is not empty, so the unit ran (review 5b). The whole run: the log was read from a start time at or before
        the console's CLOCK_REALTIME start. The control renders inside the guest with Mesa's llvmpipe (R6-R34's
        environment), so the GPU server need not serve it, and nothing in the log has to show the renderer serving it.
        allgpu: on an Intel host, the session's i915 trace in place of the log: no request of that server, or of a process
        tracefs could not name, while the console ran."""
        block = re.search(r"^SMOKE_RESULT capset_probe=.*?\n(.*?)^SMOKE_RESULT native_render_check=", console, re.M | re.S)
        renderer = re.search(r"^GL renderer: (.*)$", block.group(1), re.M) if block else None
        named = renderer is not None and "llvmpipe" in renderer.group(1).lower()
        bound("software", "server-xid"), bound("software", "server-uuid")
        context("server_unit")
        own = server_of(data, "software/", qube("software"))
        unit = dict(l.split("=", 1) for l in bound("software", "server-unit").out.splitlines() if "=" in l)
        ran = bool(unit.get("InvocationID"))   # review 5b F1: an InvocationID, so the unit ran and its journal is its own
        if intel:   # allgpu: i915 logs no submission: the requests of the session's server, and of no named process, count,
            # from a trace whose marks bracket the console (desktop.i915_requests); the server log is not read
            mine, unnamed, _ = i915_session("software")
            accepted = len(mine) + len(unnamed)
            covers, log = True, f"{accepted} i915 requests of its server while the console ran"
        else:
            start = since_ns(bound("software", "server-log").argv[3])
            covers = start <= bound("software", "console").t0_real
            pattern = submit_pattern(rep.vendor)
            accepted = sum(1 for line in in_run("software") if pattern.search(line))
            driver_label = "nouveau" if nvidia else "amdgpu"
            log = (f"its server log read from {start} ns, {'at or before' if covers else 'after'} the console's start, "
                   f"with {accepted} accepted {driver_label} submissions")
        software = named and own[0] and ran and covers and accepted == 0
        return software, (f", render-check's renderer {renderer.group(1) if renderer else None!r}, {own[1]}, InvocationID "
                          f"{unit.get('InvocationID')!r}, {log}")

    def no_passthrough() -> Outcome:
        """`xl pci-list` of the app's own domain exited 0 and listed no device"""
        rec = bound("native", "pci-list")
        rows = [l for l in rec.out.splitlines() if l.strip() and not l.startswith("Vdev")]
        listed = rec.rc == 0
        mine = rec.argv == ["xl", "pci-list", flags.get("app")]
        return listed and mine and not rows, f"{' '.join(rec.argv)} exit {rec.rc}, devices: {rows}"

    rep.check("native-verdict", native_verdict)
    if intel:
        rep.check("native-iris", iris)
    elif nvidia:
        rep.check("native-zink-nvk", zink_nvk)
    else:
        rep.check("native-radeonsi", radeonsi)
    rep.check("shader-rgba", lambda: (re.search(r"^RGBA8: ff0000ff 00ff00ff$", bound("native", "console").out, re.M) is not None,
                                      "native RGBA8 line is ff0000ff 00ff00ff"))
    rep.check("readback-pixels", pixels)
    rep.check("host-submissions", i915_submissions if intel else submissions)
    rep.check("no-passthrough", no_passthrough)
    rep.check("no-window-control-rejected", lambda: rejected("no-window"))
    rep.check("software-control-rejected", lambda: rejected("software"))
    rep.check("no-added-privcmd-relaxation", lambda: no_added_privcmd_relaxation(BoundRecords(record), list(SESSIONS)))
    # r10 (COMPAT H6): a query that the allow-list refused shows even when Mesa copes with it
    with data.unjudged("information: the queries the native session's server answered EINVAL; no verdict reads them"):
        try:
            refused = sum(1 for line in in_run("native") if REFUSED_QUERY.search(line))
        except (Missing, Unparseable, Unbound) as exc:   # review 3: printed, never read as none refused
            refused, unread = None, f"no {exc.rel}" if isinstance(exc, Missing) else str(exc)
    if refused is None:
        rep.notes.append(("INFO", f"native/server-log: the queries answered EINVAL were not counted ({unread}), "
                                  "information only"))
    elif refused:
        rep.notes.append(("INFO", f"native/server-log: {refused} queries answered EINVAL (`ioctl error: ... r: -22`) "
                                  "while the console ran, information only"))
    with data.unjudged("verify-native.json and controls.json publish verify_native.py's runs, which the checks judge"):
        rep.publish("verify-native.json", json.dumps(published("native")[1], indent=1) + "\n")
        rep.publish("controls.json", json.dumps({s: {"exit": published(s)[0], "verdict": (published(s)[1] or {}).get("verdict"),
                                                     "failed": sorted(k for k, v in (published(s)[1] or {}).get("checks", {}).items() if not v)}
                                                 for s in SESSIONS[1:]}, indent=1) + "\n")
