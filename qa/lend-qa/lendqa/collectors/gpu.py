from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil

from .. import x11
from ..cases.s02 import SERVICES, SOCKET_DIRS
from ..cases.s03 import BACKEND_LISTING, JOURNAL, LAUNCHER, REFUSAL, console_line
from ..cases.s11 import (BINDING_ORDER, DRI_LIST, FDSTORE, REQUIRED_PATHS, SANDBOX_PROPERTIES, SHOW_BINDING, SHOW_DEVICES,
                         SHOW_MOUNTS, SHOW_RESULT, SHOW_STATE, SHOW_STORE, SHOW_UNIT, SS_INET, SS_UNIX, binding_units,
                         dri_nodes, mount_units, other_dri)
from ..collect import Collector, now
from ..common import PRIVCMD_PARAMS_CMD, trace_setting, trace_stats
from ..desktop import AMDGPU_CLOCK, AMDGPU_MARK, CLIENT, I915_CLOCK, I915_DRIVER, I915_MARK, NOUVEAU_DRIVER
from ..ftrace import AMDGPU_EVENT, I915_EVENT
from .host import gpu_unblocked, stock_control
from .lab import TRACE_BUFFER_KB, TRACEFS, expected_window, probe, save_stats

INVOCATION = re.compile(r"^InvocationID=(\S+)$", re.M)
#: S04 and S11 in dom0 (live-diag4, update r6): the X tools collect runs, and the display and X authority of Qubes
#: R4.3's desktop
X_TOOLS = ("xwd", "xwininfo", "xprop", "xset")
X_DISPLAY = {"DISPLAY": ":0", "XAUTHORITY": "/run/lightdm/user/xauthority"}
SCREEN_SAVER = re.compile(r"^\s*timeout:\s*(\d+)\s+cycle:\s*(\d+)", re.M)
#: R6-R7: how long S11 waits for its sibling probe (live-pre-r6's ran 0.07 s) before it stops the probe's unit
SIBLING_PROBE_SECONDS = 120


class I915Trace:
    """allgpu: an Intel run's i915 requests while the steps inside run (desktop.i915_requests): Linux's
    i915_request_queue (ftrace.I915_EVENT) in collect's own tracefs instance, on CLOCK_MONOTONIC (desktop.I915_CLOCK)
    with each event's process (record-tgid), between a begin and an end mark (desktop.I915_MARK); saved as
    <prefix>i915-trace.txt with its clock and its ring-buffer statistics (T2), then the instance is removed"""

    def __init__(self, col: Collector, prefix: str):
        self.col, self.rel = col, f"{prefix}i915-trace.txt"
        self.inst = TRACEFS / "instances" / "lend-qa-i915"
        self.event = self.inst / "events" / "i915" / I915_EVENT / "enable"

    def __enter__(self) -> "I915Trace":
        if not (TRACEFS / "events" / "i915" / I915_EVENT).is_dir():
            raise SystemExit(f"lend-qa {self.col.case}: dom0's kernel has no {I915_EVENT} event in {TRACEFS}")
        try:
            self.inst.mkdir(exist_ok=True)
            (self.inst / "trace_clock").write_text(f"{I915_CLOCK}\n")
            (self.inst / "trace").write_text("\n")
            (self.inst / "options" / "record-tgid").write_text("1\n")
            (self.inst / "buffer_size_kb").write_text(f"{TRACE_BUFFER_KB}\n")
            self.event.write_text("1\n")
            (self.inst / "tracing_on").write_text("1\n")
            (self.inst / "trace_marker").write_text(f"{I915_MARK} begin\n")
        except BaseException:    # a start that fails part-way leaves no instance (tracefs turns its event off with it)
            if self.inst.exists():
                self.inst.rmdir()
            raise
        return self

    def __exit__(self, *exc) -> None:
        (self.inst / "trace_marker").write_text(f"{I915_MARK} end\n")
        (self.inst / "tracing_on").write_text("0\n")
        target = self.col.private / self.rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.inst / "trace", target)
        shutil.copyfile(self.inst / "trace_clock", self.col.private / trace_setting(self.rel, "clock"))
        save_stats(self.inst, self.col.private / trace_stats(self.rel))
        self.event.write_text("0\n")
        self.inst.rmdir()


class AmdgpuTrace:
    def __init__(self, col: Collector, prefix: str):
        self.col, self.rel = col, f"{prefix}amdgpu-trace.txt"
        self.inst = TRACEFS / "instances" / "lend-qa-amdgpu"
        self.event = self.inst / "events" / "amdgpu" / AMDGPU_EVENT / "enable"

    def __enter__(self) -> "AmdgpuTrace":
        if not (TRACEFS / "events" / "amdgpu" / AMDGPU_EVENT).is_dir():
            raise SystemExit(f"lend-qa {self.col.case}: dom0's kernel has no {AMDGPU_EVENT} event in {TRACEFS}")
        try:
            self.inst.mkdir(exist_ok=True)
            (self.inst / "trace_clock").write_text(f"{AMDGPU_CLOCK}\n")
            (self.inst / "trace").write_text("\n")
            (self.inst / "options" / "record-tgid").write_text("1\n")
            (self.inst / "buffer_size_kb").write_text(f"{TRACE_BUFFER_KB}\n")
            self.event.write_text("1\n")
            (self.inst / "tracing_on").write_text("1\n")
            (self.inst / "trace_marker").write_text(f"{AMDGPU_MARK} begin\n")
        except BaseException:
            if self.inst.exists():
                self.inst.rmdir()
            raise
        return self

    def __exit__(self, *exc) -> None:
        (self.inst / "trace_marker").write_text(f"{AMDGPU_MARK} end\n")
        (self.inst / "tracing_on").write_text("0\n")
        target = self.col.private / self.rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.inst / "trace", target)
        shutil.copyfile(self.inst / "trace_clock", self.col.private / trace_setting(self.rel, "clock"))
        save_stats(self.inst, self.col.private / trace_stats(self.rel))
        self.event.write_text("0\n")
        self.inst.rmdir()


def i915_trace(col: Collector, prefix: str):
    """allgpu: I915Trace on an Intel host; on AMD's, which counts the server's own submission lines, nothing"""
    return I915Trace(col, prefix) if col.vendor == "intel" else contextlib.nullcontext()


def amdgpu_trace(col: Collector, prefix: str):
    return AmdgpuTrace(col, prefix) if col.vendor == "amd" else contextlib.nullcontext()


def client_command(col: Collector) -> str:
    """The client as a run starts it; allgpu: on an Intel host in its mode that refuses every driver but ANV"""
    return col.tool("client") + (f" --driver {I915_DRIVER}" if col.vendor == "intel"
                                 else f" --driver {NOUVEAU_DRIVER}" if col.vendor == "nvidia" else "")


def uuid(col: Collector, obs: str, vm: str) -> str:
    return col.run(obs, ["qvm-prefs", vm, "uuid"]).stdout.decode().strip().lower()


def instance(col: Collector, prefix: str, vm: str) -> dict[str, str]:
    """The values unit and socket templates may use: {name}, {uuid} and {xid} (the qubes lane keys units by XID)."""
    xid = col.run(f"{prefix}xid", ["xl", "domid", vm]).stdout.decode().strip() or "none"
    return {"name": vm, "uuid": uuid(col, f"{prefix}uuid", vm), "xid": xid}


def server(col: Collector, prefix: str, vm: str, record_pid: bool = False) -> str:
    unit = col.cfg["server_unit"].format(**instance(col, f"{prefix}server-", vm))
    shown = col.run(f"{prefix}server-unit", ["systemctl", "show", "-p", "Id,InvocationID", unit]).stdout.decode()
    if col.vendor == "intel" or record_pid:
        col.run(f"{prefix}server-pid", ["systemctl", "show", "-p", "MainPID", unit])
    m = INVOCATION.search(shown)
    return f"_SYSTEMD_INVOCATION_ID={m.group(1) if m else 'unknown'}"


def capture(col: Collector, prefix: str, i: int, app: str) -> None:
    col.run(f"{prefix}capture-{i}", ["xwd", "-root", "-silent"])
    tree = col.run(f"{prefix}tree-{i}", ["xwininfo", "-root", "-tree"]).stdout.decode(errors="replace")
    ids = x11.client_window_ids(tree, app, CLIENT)
    col.run(f"{prefix}xprop-{i}", ["xprop", "-id", ids[0] if ids else "0x0"])


def present(col: Collector, prefix: str, app: str, nonces: list[int], before_capture=None) -> None:
    s = col.session(f"{prefix}client", ["qvm-run", "-p", app, f"MESA_VK_WSI_DEBUG=sw {client_command(col)} "
                                        + " ".join(map(str, nonces))], where=f"vm:{app}")
    for i, nonce in enumerate(nonces, 1):
        if s.expect(rf"^PRESENTED nonce={nonce}$", timeout=180) is None:
            break
        if before_capture:
            before_capture(i)
        capture(col, prefix, i, app)
        s.send("ACK")
    s.close(timeout=120)


def s03(col: Collector) -> None:
    app, cfg = col.flags["app"], col.cfg
    sessions = {"native": (app, cfg["native_console_cmd"]), "no-window": (cfg["no_window_vm"], cfg["native_console_cmd"]),
                "software": (app, cfg["software_console_cmd"])}
    refusal = cfg.get("no_window_refusal")
    if refusal not in (None, REFUSAL):
        raise SystemExit(f"lend-qa S03: the context's no_window_refusal {refusal!r} is not {REFUSAL!r}")
    gpu_unblocked(col, [app])
    for name, (vm, command) in sessions.items():
        col.run(f"{name}/start", ["qvm-start", "--skip-if-running", vm])
        refused = name == "no-window" and refusal is not None
        if refused:   # rule E (update r6): the launcher is asked only about a qube without the opt-in
            feature = col.run(f"{name}/feature", ["qvm-features", vm, "virtio-gpu"])
            if feature is None or feature.returncode != 1 or feature.stdout or feature.stderr:
                raise SystemExit(f"lend-qa S03: {vm} has the virtio-gpu feature, or qvm-features failed: the refused "
                                 "control needs a qube without the opt-in")
        scope = server(col, f"{name}/", vm)
        if refused:
            col.run(f"{name}/refusal", [LAUNCHER, "server", col.out(f"{name}/server-xid").strip()])
            col.run(f"{name}/backend", BACKEND_LISTING)
        # R6-A5: the console prints its run's nonce first, and the server log is read from a CLOCK_REALTIME taken right
        # before the console, each line with its timestamp
        since = now()[1] // 1000
        with i915_trace(col, f"{name}/") if name != "no-window" else contextlib.nullcontext():
            col.vm(f"{name}/console", vm, console_line(secrets.token_hex(8), command), user="root")
        col.run(f"{name}/server-log", ["journalctl", "-o", JOURNAL, f"--since=@{since // 1_000_000}.{since % 1_000_000:06d}",
                                       scope])
        col.run(f"{name}/pci-list", ["xl", "pci-list", vm])
        col.vm(f"{name}/cmdline", vm, "cat /proc/cmdline")
        col.vm(f"{name}/privcmd-params", vm, PRIVCMD_PARAMS_CMD, user="root")
    stock_control(col)


def x_display(col: Collector, case: str, obs: str) -> str:
    """Before a case that captures dom0's desktop changes anything: dom0 has the X tools, and `xset q`, recorded as
    `obs`, reaches the desktop's display (DISPLAY and XAUTHORITY default to Qubes R4.3's). Returns what it showed"""
    missing = [tool for tool in X_TOOLS if shutil.which(tool) is None]
    if missing:
        raise SystemExit(f"lend-qa {case}: dom0 has no {', '.join(missing)}")
    for name, value in X_DISPLAY.items():
        os.environ.setdefault(name, value)
    shown = col.run(obs, ["xset", "q"])
    if shown is None or shown.returncode != 0:
        raise SystemExit(f"lend-qa {case}: no X display at {os.environ['DISPLAY']}")
    return shown.stdout.decode(errors="replace")


def screen_awake(col: Collector, prefix: str) -> list[str]:
    """Before S04 changes anything: x_display(); then the screen saver and DPMS are off for the stage. Returns the xset
    command that restores what `xset q` showed"""
    shown = x_display(col, "S04", f"{prefix}x/xset-before")
    saver = SCREEN_SAVER.search(shown)
    if not saver:
        raise SystemExit("lend-qa S04: xset q shows no screen saver timeout")
    dpms = "DPMS is Enabled" in shown
    awake = col.run(f"{prefix}x/screen-awake", ["xset", "s", "off"] + (["-dpms"] if dpms else []))
    if awake is None or awake.returncode != 0:
        raise SystemExit("lend-qa S04: xset could not turn off the screen saver and DPMS")
    return ["xset", "s", saver.group(1), saver.group(2)] + (["+dpms"] if dpms else [])


def s04(col: Collector) -> None:
    stage = os.environ.get("LEND_QA_STAGE", "")
    if stage not in ("", "calibration"):
        raise SystemExit("lend-qa S04: set LEND_QA_STAGE to calibration for the border calibration, or unset it for the run")
    prefix = "calibration/" if stage == "calibration" else ""
    gpu_unblocked(col, [col.flags["app"]], prefix)
    restore = screen_awake(col, prefix)
    try:
        s04_stage(col, stage)
    finally:   # the undo of screen_awake(), whatever the stage did
        col.run(f"{prefix}x/restore", restore)
        col.run(f"{prefix}x/xset-after", ["xset", "q"])


def s04_stage(col: Collector, stage: str) -> None:
    app, markers = col.flags["app"], int(col.flags["markers"])
    if stage == "calibration":   # PLAN.md A29: one window of the app on the real dom0 desktop, collected before the run
        col.run("calibration/start", ["qvm-start", "--skip-if-running", app])
        present(col, "calibration/", app, [secrets.randbits(32)])
        return
    nonces = [secrets.randbits(32)]
    while len(nonces) < markers:
        nonce = secrets.randbits(32)
        if nonce != nonces[-1]:
            nonces.append(nonce)
    col.run("label", ["qvm-prefs", app, "label"])
    col.run("start", ["qvm-start", "--skip-if-running", app])
    scope = server(col, "", app)
    for i, nonce in enumerate(nonces, 1):
        col.vm(f"expect-{i}", app, f"{col.tool('client')} --expect {nonce}")
    with i915_trace(col, ""):
        present(col, "", app, nonces)
    col.run("server-log", ["journalctl", "-o", "short-monotonic", scope])
    s = col.session("software/client", ["qvm-run", "-p", app, f"VK_DRIVER_FILES={col.cfg['lavapipe_icd']} "
                                        f"MESA_VK_WSI_DEBUG=sw {client_command(col)} {nonces[0]}"], where=f"vm:{app}")
    if s.expect(r"^PRESENTED", timeout=60):
        s.send("ACK")
    s.close(timeout=60)


def s11(col: Collector) -> None:
    apps = col.flags["apps"].split(",")
    gpu_unblocked(col, apps)
    x_display(col, "S11", "x/xset-q")   # its after-kill capture runs on dom0's desktop (update r6's r5 had no DISPLAY)
    restore = screen_awake(col, "")   # R6-B10: and no screen saver or DPMS blanks that capture
    try:
        s11_run(col)
    finally:   # the undo of screen_awake(), whatever the run did
        # r10 (round 8, gpuhang r9 BLAME-DESIGN.md v3.1): confirm the killed renderer's qube stays unblocked (only the
        # observer sets gpu-blocked on a real kernel hang record), with no fake unblock command
        col.run("final-blocked", ["qvm-features", apps[0], "gpu-blocked"])
        col.run("x/restore", restore)
        col.run("x/xset-after", ["xset", "q"])


def s11_run(col: Collector) -> None:
    cfg, (first_app, second) = col.cfg, col.flags["apps"].split(",")
    expect = cfg["expect"]
    ids = {}
    names = lambda app: [template.format(**ids[app]) for _, template in SERVICES]
    renderer = lambda app: dict(SERVICES)["renderer"].format(**ids[app])
    for app in (first_app, second):
        col.run(f"{app}/start", ["qvm-start", "--skip-if-running", app])
        ids[app] = instance(col, f"{app}/", app)
        units = col.run(f"{app}/units", ["systemctl", "list-units", "--all", "--plain", "--no-legend", "--full"]
                        + names(app)).stdout.decode()
        for n, line in enumerate(l for l in units.splitlines() if l.strip()):
            shown = col.run(f"{app}/unit-{n}", ["systemctl", "show", "-p", "Id,MainPID,InvocationID,ControlGroup",
                                                line.split()[0]]).stdout.decode()
            pid = re.search(r"^MainPID=(\d+)$", shown, re.M)
            pid = pid.group(1) if pid else "0"
            # the unit's processes: verify requires its main process alone, whose records follow (decision F4)
            cgroup = re.search(r"^ControlGroup=(/\S+)$", shown, re.M)
            col.run(f"{app}/procs-{n}", ["cat", f"/sys/fs/cgroup{cgroup.group(1) if cgroup else '/-'}/cgroup.procs"])
            col.run(f"{app}/status-{n}", ["cat", f"/proc/{pid}/status"])
            col.run(f"{app}/fds-{n}", ["ls", "-l", f"/proc/{pid}/fd"])
            col.run(f"{app}/netns-{n}", ["readlink", f"/proc/{pid}/ns/net"])
            col.run(f"{app}/unix-{n}", ["nsenter", "-t", pid, "-n", *SS_UNIX])
            col.run(f"{app}/inet-{n}", ["nsenter", "-t", pid, "-n", *SS_INET])
            # the unit's descriptor store, whose descriptors pid 1 holds as well (finding G of update r6)
            col.run(f"{app}/store-{n}", [*SHOW_STORE, line.split()[0]])
            col.run(f"{app}/fdstore-{n}", [*FDSTORE, line.split()[0]])
            # the unit after its listings (update r6 ruling 1): the invocation, main process and cgroup that unit-<n>
            # showed, so verify matches who holds a socket to a unit by its cgroup's processes (procs-<n>)
            col.run(f"{app}/state-{n}", [*SHOW_STATE, line.split()[0]])
        # R6-B9: what the qube's renderer unit lets it open
        col.run(f"{app}/devices", [*SHOW_DEVICES, renderer(app)])
        # r10 (sechost-sync2 round 4): which of the qube's units its frontend unit is bound to, after and stops; review 4
        # F3: and which units stop the frontend or its XenStore filter; round 6 (review 5 F2): every dependency, mount
        # path and setting of the qube's three units, and the mount units of those paths; round 7 (review 6 F1, F2): and
        # of their slices and the hang observer
        col.run(f"{app}/frontend-deps", [*SHOW_BINDING, *(binding_units(ids[app]["xid"])[kind] for kind in BINDING_ORDER)])
        col.run(f"{app}/frontend-mounts", [*SHOW_MOUNTS, *mount_units(ids[app]["xid"])])
    col.run("init-netns", ["readlink", "/proc/1/ns/net"])
    col.run("unix-init", list(SS_UNIX))
    col.run("inet-init", list(SS_INET))
    col.run("render-vendor", ["cat", f"/sys/class/drm/{expect['render_node'].rsplit('/', 1)[-1]}/device/vendor"])
    # R6-B9: dom0's DRM nodes; the probes try every card and render node but the render node
    dri = other_dri(dri_nodes(col.run("dri-nodes", list(DRI_LIST)).stdout.decode(errors="replace"))[0], expect["render_node"])
    col.run("qubes-group", ["getent", "group", "qubes"])
    # D1 (qa round 5): the probes try every path S11 names, whatever the context lists; the context may only add paths
    listed = list(expect["sensitive_paths"])
    expect["sensitive_paths"] = (listed + [p for p in REQUIRED_PATHS if p not in listed] + [p for p in dri if p not in listed]
                                 + [cfg["socket_path"].format(**ids[first_app])])
    (col.dir / "expect.json").write_text(json.dumps(expect, indent=1) + "\n")
    access = "".join(f"access {p}\n" for p in expect["sensitive_paths"]).encode()
    shown = col.run("renderer-properties", ["systemctl", "show", "-p", ",".join(("Id", "ActiveState") + SANDBOX_PROPERTIES),
                                            renderer(second)]).stdout.decode()
    sandbox = [f"--property={line}" for line in shown.splitlines() if line.split("=", 1)[0] in SANDBOX_PROPERTIES]
    # R6-R7: the probe's transient unit has a name and is unloaded even when it fails (--collect), the wait for it is
    # bounded, and unless it exited 0 the unit is stopped and its failed state reset, so no probe unit stays in dom0
    probe_unit, probed = f"lend-qa-sibling-{secrets.token_hex(8)}.service", None
    try:
        probed = col.run("sibling-probe", ["systemd-run", "--wait", "--pipe", "--quiet", "--collect", f"--unit={probe_unit}"]
                         + sandbox + [col.tool("lend_probe")], stdin=access, timeout=SIBLING_PROBE_SECONDS)
    finally:
        if probed is None or probed.returncode != 0:
            col.run("sibling-probe-stop", ["systemctl", "stop", probe_unit])
            col.run("sibling-probe-reset", ["systemctl", "reset-failed", probe_unit])
    col.run("root-baseline", [col.tool("lend_probe")], stdin=access)
    old_socket = cfg["socket_path"].format(**ids[first_app])
    col.run("second-before", ["systemctl", "show", "-p", "InvocationID,MainPID", renderer(second)])
    # the first renderer dies before the second qube's client runs: verify wants that client's first PRESENTED after
    # the kill (fix 3 of update r6's live run; a kill at the first capture came after it)
    # update r6 ruling 2: the renderer to be killed, read right before the kill (its invocation, main process, cgroup)
    killed = col.run("kill-target", [*SHOW_UNIT, renderer(first_app)]).stdout.decode()
    col.run("kill", ["systemctl", "kill", "--signal=SIGKILL", renderer(first_app)])
    with (i915_trace(col, "after-kill/") if col.vendor == "intel" else amdgpu_trace(col, "after-kill/")):
        present(col, "after-kill/", second, [secrets.randbits(32)])
    col.run("after-kill/label", ["qvm-prefs", second, "label"])
    col.run("after-kill/server-log", ["journalctl", "-o", "short-monotonic",
                                      server(col, "after-kill/", second, record_pid=(col.vendor == "amd"))])
    col.run("stale-connect", [col.tool("lend_probe")], stdin=f"access {old_socket}\n".encode())
    col.run("qubesd-before", ["systemctl", "show", "-p", "InvocationID,MainPID", "qubesd"])
    col.run("restart-qubesd", ["systemctl", "restart", "qubesd"])
    col.run("qubesd-after", ["systemctl", "show", "-p", "InvocationID,MainPID", "qubesd"])
    col.run("second-after", ["systemctl", "show", "-p", "InvocationID,MainPID", renderer(second)])
    xa, first_gfn, nr = expected_window(col, "cross-window", first_app)
    xb = col.run("cross-xid", ["xl", "domid", second]).stdout.decode().strip()
    p = probe(col, "cross-qube", user=cfg.get("frontend_user"))
    p.command(f"restrict {xa}", "RESTRICT")
    p.command(f"open {xb} {first_gfn:#x} {nr}", "OPEN")
    p.close()
    for app in (first_app, second):
        col.run(f"stop-{app}", ["qvm-shutdown", "--wait", app])
    col.run("final-units", ["systemctl", "list-units", "--all", "--plain", "--no-legend", "--full"]
            + [name for app in ids for name in names(app)])
    col.run("final-results", [*SHOW_RESULT] + [name for app in ids for name in names(app)])
    col.run("final-sockets", ["find"] + [template.format(**ids[app]) for app in ids for template in SOCKET_DIRS] + ["-type", "s"])
    # update r6 ruling 2: how the killed renderer ended, and whether its cgroup kept a process
    col.run("final-killed", [*SHOW_STATE, renderer(first_app)])
    killed_cgroup = re.search(r"^ControlGroup=(/\S+)$", killed, re.M)
    col.run("final-killed-procs", ["cat", f"/sys/fs/cgroup{killed_cgroup.group(1) if killed_cgroup else '/-'}/cgroup.procs"])
