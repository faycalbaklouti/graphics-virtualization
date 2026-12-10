"""S03 positive set: render-check --native and the GL readback probe in gpu-a, plus two controls: the no-window qube,
and the software session, which runs in gpu-a with LIBGL_ALWAYS_SOFTWARE=1 (the context's software_console_cmd, as
collectors/gpu.py s03 runs it) and so shares the app's renderer instance.

Second implementation: the 131072 readback bytes are the output of d_src/pattern_rgba.c, a C program
built against the project's own qa/kvm/remote/guest/pattern.h (d_data/pattern-123456.rgba, evidence
05); its --fnv output 828a0a72358dae25 is the hash the guest prints. Formats: the console lines are
those of the project's published xen-native and KVM native-control consoles, the server lines those
of the xen-native server log (virglrenderer's own amdgpu_ccmd_cs_submit debug lines). Hand-chosen:
qube names, UUIDs, invocation IDs, PIDs, times, seqnos.

Two sets: `basic`, where every qube and the stock control carry Qubes' xen_privcmd.unrestricted (today's
R4.3), and `stock-without-unrestricted`, where none does (PLAN.md A23's follow-up). The round-2 item negatives
are copies of the second, the one round 1's verifier can also judge.
"""
import base64
import json
from pathlib import Path

from casedir import CaseDir, make_negative
from d_common import (GL_RENDERER, GUEST_KERNEL, LLVMPIPE_NAME, MESA, MS, PRIVCMD_PARAMS_CMD, S, UUID, data, edit_json,
                      fresh, guest_cmdline, privcmd_params, renderer_unit, stock_control)
import d_formats as fmt
import gzipped

FLAGS = {"app": "gpu-a", "pixels": "256x128", "no_window_control": True}
ARGV = ["lend-qa", "S03", "collect", "--app", "gpu-a", "--pixels", "256x128", "--no-window-control"]
#: pattern-rgba --fnv (evidence 05): FNV-1a over the RGB bytes of pattern.h's image with marker 0x123456
PATTERN_FNV1A64 = "828a0a72358dae25"
APP = ("gpu-a", "7db78950-c467-4863-94d1-af59806384ea", "6f0d2b9a41c84e37a5b18c2e9d70f364", 5121)
SESSIONS = {  # session: (qube, its UUID, renderer InvocationID, renderer PID)
    "native": APP,
    "no-window": ("gpu-a-nowindow", "5b2e8d14-a3c7-4f09-8e61-d4b0c2f7a958", "c3a81e5f07b24d96b1e40f8a6d2c7b19", 5377),
    "software": APP,
}
XID = {"gpu-a": 21, "gpu-a-nowindow": 22}
#: the case's section of the context file, which collect copies to private/context.json
CONTEXT = {"server_unit": "qubes-virtgpu-{uuid}-renderer.service", "no_window_vm": "gpu-a-nowindow", "stock_vm": "stock-a",
           "native_console_cmd": "sh /usr/local/lib/lend-qa/native-console.sh AMD",
           "software_console_cmd": "LIBGL_ALWAYS_SOFTWARE=1 sh /usr/local/lib/lend-qa/native-console.sh AMD", "expect": {}}
CONSOLE_COMMAND = {"native": "native_console_cmd", "no-window": "native_console_cmd", "software": "software_console_cmd"}
#: Rule E (update r6's bare-metal run): Qubes cannot build the no-window control, so the control is a qube without
#: the opt-in, and its launcher refuses that qube's domain (lendqa/cases/s03.py; this generator does not import lend-qa)
LAUNCHER = "/usr/libexec/qubes-virtgpu/qubes-virtgpu-launch"
REFUSED = "qubes-virtgpu-launch: qubesd started no virtio GPU instance for domain {xid}\n"
BACKEND_LISTING = ["xenstore-ls", "-f", "/local/domain/0/backend"]
REFUSED_CONTEXT = {**CONTEXT, "no_window_refusal": "qubes-virtgpu-launch"}
#: the control's console on update r6, verbatim (run live-pre-r6-20261210T0949Z-r2): no /dev/dri/renderD128 in the guest
REFUSED_CONSOLE = "s03/no-window-r6-console.txt"
LS_DRI = ("total 0\n"
          "drwxr-xr-x  2 root root         80 Dec  9 07:14 by-path\n"
          "crw-rw----+ 1 root video  226,   0 Dec  9 07:14 card0\n"
          "crw-rw-rw-+ 1 root render 226, 128 Dec  9 07:14 renderD128\n")
PROBE_HEAD = ("guest-pci| none\n"
              "PROBE node=/dev/dri/renderD128 driver=virtio_gpu 0.1.0 capset=drm(6)\n"
              "PROBE param 3D_FEATURES=1 (required)\n"
              "PROBE param CAPSET_QUERY_FIX=1\n"
              "PROBE param RESOURCE_BLOB=1 (required)\n"
              "PROBE param HOST_VISIBLE={hv} (required)\n"
              "PROBE param CROSS_DEVICE=0\n"
              "PROBE param CONTEXT_INIT=1 (required)\n"
              "PROBE param SUPPORTED_CAPSET_IDs=0x60: cross-domain(5) drm(6)\n"
              "PROBE get_caps(drm): first words 00000000 00000003 00000040 00000000\n"
              "PROBE context_init(drm, num_rings=2): ok\n")
SOFTWARE_EGL = ("MESA-EGL: warning: egl: failed to create dri2 screen\n"
                "MESA-EGL: warning: DRI2: failed to create screen\n")


def readback_line(rgba: bytes) -> str:
    return "SMOKE readback_rgba_gz_b64=" + base64.b64encode(gzipped.compress(rgba)).decode() + "\n"


def glprobe(vendor: str, renderer: str) -> str:
    return (f"GLPROBE egl 1.5 vendor='{vendor}' renderer='{renderer}' version='OpenGL ES 3.2 Mesa {MESA}'\n"
            + ("" if vendor == "AMD" else "GLPROBE renderer lacks 'AMD'\n")
            + f"GLPROBE readback 256x128 mismatches=0 gl_error=0x0 pattern_fnv1a64={PATTERN_FNV1A64} "
              f"readback_fnv1a64={PATTERN_FNV1A64}\n")


def console(session: str, rgba: bytes) -> str:
    package = "26.2.8-1.fc44.amdvirtio1"
    features = fmt.DEBUGFS_FEATURES if session != "no-window" else fmt.DEBUGFS_FEATURES.rsplit("host visible", 1)[0]
    head = (f"SMOKE_BOOT mode=native kernel={GUEST_KERNEL}\n" + LS_DRI
            + "== /sys/kernel/debug/dri/0/virtio-gpu-features\n" + features
            + f"mesa-package| mesa-dri-drivers-{package}.x86_64\nmesa-libEGL-{package}.x86_64\n"
            + PROBE_HEAD.format(hv=0 if session == "no-window" else 1))
    if session == "native":
        return (head + "PROBE_RESULT PASS failures=0\nSMOKE_RESULT capset_probe=PASS\n"
                "virtio capset mask: 0x60\nMesa driver: virtio_gpu\n" + f"GL renderer: {GL_RENDERER}\n"
                "RGBA8: ff0000ff 00ff00ff\nSMOKE_RESULT native_render_check=PASS\nSMOKE native_rgba=ff0000ff00ff00ff\n"
                + glprobe("AMD", GL_RENDERER) + "GLPROBE_RESULT PASS\nSMOKE_RESULT native_gl_readback=PASS\n"
                + readback_line(rgba) + "SMOKE_DONE mode=native\n")
    if session == "no-window":
        vdrm = ("MESA: info: failed to allocate shmem buffer: Invalid argument\n"
                "MESA: error: vdrm_device_connect failed\nMESA: error: amdgpu: amdvgpu_device_initialize failed.\n")
        return (head + "PROBE_RESULT FAIL failures=1\nSMOKE_RESULT capset_probe=FAIL(rc=1)\n"
                "virtio capset mask: 0x60\n" + vdrm + "Mesa driver: kms_swrast\n" + f"GL renderer: {LLVMPIPE_NAME}\n"
                "render-check: Mesa fell back to software on the selected render node\n"
                "SMOKE_RESULT native_render_check=FAIL(rc=1)\n" + vdrm + SOFTWARE_EGL + vdrm + SOFTWARE_EGL
                + glprobe("Mesa", LLVMPIPE_NAME) + "GLPROBE_RESULT FAIL\nSMOKE_RESULT native_gl_readback=FAIL(rc=1)\n"
                + readback_line(rgba) + "SMOKE_DONE mode=native\n")
    return (head + "PROBE_RESULT PASS failures=0\nSMOKE_RESULT capset_probe=PASS\n"
            "virtio capset mask: 0x60\nMesa driver: kms_swrast\n" + f"GL renderer: {LLVMPIPE_NAME}\n"
            "render-check: Mesa fell back to software on the selected render node\n"
            "SMOKE_RESULT native_render_check=FAIL(rc=1)\n"
            + glprobe("Mesa", LLVMPIPE_NAME) + "GLPROBE_RESULT FAIL\nSMOKE_RESULT native_gl_readback=FAIL(rc=1)\n"
            + readback_line(rgba) + "SMOKE_DONE mode=native\n")


def log(stamp: str, level: str, module: str, text: str) -> str:
    return f"[2026-12-09T07:{stamp}Z {level:<5} {module}] {text}"


def server_log(session: str) -> str:
    dev, vr = "qubes_virtgpu_host::device", "rutabaga_gfx::virgl_renderer"
    nul = "[{}|Err(data provided is not nul terminated)]"
    lines = [log("14:02", "INFO", "qubes_virtgpu_host", "Starting backend"),
             log("14:02", "INFO", dev, "GpuBackend using capsets: cross-domain, drm"),
             log("14:03", "DEBUG", dev, "Acked features: 0x170000019"),
             log("14:03", "DEBUG", dev, "process_gpu_command: GetCapsetInfo"),
             log("14:03", "DEBUG", dev, "process_gpu_command: GetCapset")]
    if session == "software":   # the app's renderer: the native session's journal, then the software run's capset probe
        return server_log("native") + "\n".join(
            log("18:02", "DEBUG", dev, f"process_gpu_command: {command}")
            for command in ("GetCapsetInfo", "GetCapset", "CtxCreate", "CtxDestroy")) + "\n"
    lines += [log("14:03", "DEBUG", dev, "process_gpu_command: CtxCreate"),
              log("14:03", "INFO", vr, "no valid GPU path provided"),
              log("14:03", "INFO", vr, f"drm: amdgpu_renderer_create:1245: {nul.format(0)}: amdgpu_renderer_create "
                                       "name=Err(data provided is not nul terminated) fd=24 (from 25) -> dev=0x7f31a0002950"),
              log("14:03", "DEBUG", dev, "process_gpu_command: ResourceCreateBlob")]
    if session == "no-window":
        lines += [log("14:03", "DEBUG", dev, "process_gpu_command: CtxDestroy")]
        return "\n".join(lines) + "\n"
    for ctx, ring, fd, seqno, stamp in ((1, 1, 28, 59, "14:04"), (1, 2, 29, 58, "14:04"),
                                         (2, 1, 31, 61, "14:05"), (2, 1, 32, 62, "14:05")):
        lines += [log(stamp, "DEBUG", dev, "process_gpu_command: SubmitCmd"),
                  log(stamp, "DEBUG", vr, f"drm: amdgpu_ccmd_cs_submit:1026: {nul.format(ctx)}: Set last fd ring_idx: {ring}: {fd}"),
                  log(stamp, "DEBUG", vr, f"drm: amdgpu_ccmd_cs_submit:1058: {nul.format(ctx)}: ctx: {ctx} -> "
                                          f"seqno={{v={seqno} a=1}} r=0")]
    lines += [log("14:05", "DEBUG", dev, "process_gpu_command: CtxDestroy"),
              log("14:05", "DEBUG", dev, "process_gpu_command: CtxDestroy")]
    return "\n".join(lines) + "\n"


def build(fixtures: Path) -> Path:
    write(fixtures, "stock-without-unrestricted", unrestricted=False)
    write(fixtures, "no-window-refused", unrestricted=True, refused=True)
    return write(fixtures, "basic", unrestricted=True)


def write(fixtures: Path, name: str, unrestricted: bool, refused: bool = False) -> Path:
    """refused: the no-window control as update r6's run recorded it, a qube without the opt-in, with the records
    rule E adds (its unset feature, the launcher's refusal, dom0's backend tree)"""
    root = fresh(fixtures / "positive" / "S03" / name)
    cd = CaseDir(root, "S03", FLAGS, ARGV)
    cd.expect({})
    cd.file("context.json", json.dumps(REFUSED_CONTEXT if refused else CONTEXT, indent=1) + "\n")
    rgba = data("pattern-123456.rgba")
    for index, (session, (vm, uuid, invocation, _)) in enumerate(SESSIONS.items()):
        t = (2400 + 120 * index) * S
        unit = renderer_unit(uuid)
        p = f"{session}/"
        cd.cmd(p + "start", ["qvm-start", "--skip-if-running", vm], "dom0", 0, "", "", t - 3 * S, t - 2500 * MS)
        absent = refused and session == "no-window"   # no server instance and no device for this qube
        if absent:
            invocation = ""
            cd.cmd(p + "feature", ["qvm-features", vm, "virtio-gpu"], "dom0", 1, "", "", t - 2450 * MS, t - 2400 * MS)
        cd.cmd(p + "server-xid", ["xl", "domid", vm], "dom0", 0, f"{XID[vm]}\n", "", t - 2 * S, t - 2 * S + 20 * MS)
        cd.cmd(p + "server-uuid", ["qvm-prefs", vm, "uuid"], "dom0", 0, uuid + "\n", "", t - 1900 * MS, t - 1850 * MS)
        cd.cmd(p + "server-unit", ["systemctl", "show", "-p", "Id,InvocationID", unit], "dom0", 0,
               fmt.systemctl_show({"Id": unit, "InvocationID": invocation}), "", t - 1800 * MS, t - 1770 * MS)
        if absent:
            cd.cmd(p + "refusal", [LAUNCHER, "server", str(XID[vm])], "dom0", 1, "", REFUSED.format(xid=XID[vm]),
                   t - 1700 * MS, t - 1640 * MS)
            cd.cmd(p + "backend", BACKEND_LISTING, "dom0", 0,
                   fmt.xenstore_ls(fmt.dom0_backends(sorted(XID.values()), XID["gpu-a"])), "", t - 1600 * MS, t - 1560 * MS)
        cd.cmd(p + "console", ["qvm-run", "-p", "--no-gui", "-u", "root", vm, CONTEXT[CONSOLE_COMMAND[session]]],
               f"vm:{vm}", 0, data(REFUSED_CONSOLE) if absent else console(session, rgba), "", t, t + 4200 * MS)
        cd.cmd(p + "server-log", ["journalctl", "-o", "cat", f"_SYSTEMD_INVOCATION_ID={invocation or 'unknown'}"], "dom0", 0,
               "" if absent else server_log(session), "", t + 5200 * MS, t + 5200 * MS + 160 * MS)
        cd.cmd(p + "pci-list", ["xl", "pci-list", vm], "dom0", 0, "", "", t + 5500 * MS, t + 5500 * MS + 20 * MS)
        cd.cmd(p + "cmdline", ["qvm-run", "-p", "--no-gui", vm, "cat /proc/cmdline"], f"vm:{vm}", 0,
               guest_cmdline(uuid, unrestricted) + "\n", "", t + 5800 * MS, t + 6500 * MS)
        cd.cmd(p + "privcmd-params", ["qvm-run", "-p", "--no-gui", "-u", "root", vm, PRIVCMD_PARAMS_CMD], f"vm:{vm}", 0,
               privcmd_params(), "", t + 6600 * MS, t + 7200 * MS)
    stock_control(cd, 2800 * S, unrestricted)
    return root


def negatives(fixtures: Path) -> list[Path]:
    """Round 4's sweep (W48, W53): copies of basic whose app checks read a failed or another qube's observation"""
    pci, unit = "private/native/pci-list", "private/native/server-unit"
    console, log = "private/native/console", "private/native/server-log"
    other = renderer_unit(SESSIONS["no-window"][1])
    return [
        make_negative(fixtures, "S03", "basic", "pci-list-failed", "xl pci-list of the app failed (exit 1) and listed "
                      "nothing", ["no-passthrough"],
                      lambda d: (edit_json(d / f"{pci}.cmd.json", lambda r: r.update(rc=1)),
                                 (d / f"{pci}.stderr").write_text("gpu-a is an invalid domain identifier (rc=-6)\n")),
                      [f"{pci}.cmd.json", f"{pci}.stderr"]),
        make_negative(fixtures, "S03", "basic", "pci-list-other-qube", "the PCI listing is of gpu-b's domain, not the "
                      "app's", ["no-passthrough"],
                      lambda d: edit_json(d / f"{pci}.cmd.json", lambda r: r.update(argv=["xl", "pci-list", "gpu-b"]))),
        make_negative(fixtures, "S03", "basic", "server-of-other-qube", "the server unit whose journal is counted is "
                      "gpu-a-nowindow's renderer, not the app's", ["host-submissions"],
                      lambda d: (edit_json(d / f"{unit}.cmd.json", lambda r: r.update(argv=r["argv"][:-1] + [other])),
                                 (d / f"{unit}.stdout").write_text((d / f"{unit}.stdout").read_text().replace(
                                     renderer_unit(SESSIONS["native"][1]), other))),
                      [f"{unit}.cmd.json", f"{unit}.stdout"]),
        # round 5 (D2): records that name another command, another renderer instance or another qube, or were taken
        # outside their window, whose content alone round 4 judges
        make_negative(fixtures, "S03", "basic", "native-console-software-command", "the native console record ran the "
                      "software control's command (LIBGL_ALWAYS_SOFTWARE=1), not the native one", ["native-radeonsi"],
                      lambda d: edit_json(d / f"{console}.cmd.json",
                                          lambda r: r.update(argv=r["argv"][:-1] + [CONTEXT["software_console_cmd"]]))),
        make_negative(fixtures, "S03", "basic", "native-log-other-invocation", "the native server log is the journal of "
                      "gpu-a-nowindow's renderer instance, not of the one native/server-unit showed", ["native-verdict"],
                      lambda d: edit_json(d / f"{log}.cmd.json", lambda r: r.update(
                          argv=["journalctl", "-o", "cat", f"_SYSTEMD_INVOCATION_ID={SESSIONS['no-window'][2]}"]))),
        make_negative(fixtures, "S03", "basic", "native-log-before-console", "the native server log was read while the "
                      "console still ran", ["host-submissions"],
                      lambda d: edit_json(d / f"{log}.cmd.json", lambda r: r.update(
                          {k: r[k] - 3200 * MS for k in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns")}))),
        make_negative(fixtures, "S03", "basic", "stock-start-of-app", "the stock control's start record started gpu-a, "
                      "not the stock control stock-a", ["no-added-privcmd-relaxation"],
                      lambda d: edit_json(d / "private/stock/start.cmd.json",
                                          lambda r: r.update(argv=["qvm-start", "--skip-if-running", "gpu-a"]))),
        make_negative(fixtures, "S03", "basic", "software-console-native-command", "the software control's console "
                      "record ran the native command (no LIBGL_ALWAYS_SOFTWARE=1), not the software control's",
                      ["software-control-rejected"],
                      lambda d: edit_json(d / "private/software/console.cmd.json",
                                          lambda r: r.update(argv=r["argv"][:-1] + [CONTEXT["native_console_cmd"]]))),
        make_negative(fixtures, "S03", "basic", "no-window-console-in-app", "the no-window control's console record ran in "
                      "gpu-a, not in the qube without a host-visible window", ["no-window-control-rejected"],
                      lambda d: edit_json(d / "private/no-window/console.cmd.json", lambda r: r.update(
                          argv=r["argv"][:-2] + ["gpu-a", r["argv"][-1]], where="vm:gpu-a"))),
        *refused_negatives(fixtures),
    ]


def refused_negatives(fixtures: Path) -> list[Path]:
    """Rule E (update r6): copies of no-window-refused, each lacking one part of a refusal before any device exists"""
    def neg(defect, description, mutate, files=None):
        return make_negative(fixtures, "S03", "no-window-refused", defect, description, ["no-window-control-rejected"],
                             mutate, files)
    nw = "private/no-window/"
    vm, uuid, invocation, _ = SESSIONS["no-window"]
    xid, app_xid = XID[vm], XID["gpu-a"]

    def earlier(record: dict) -> None:
        for key in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"):
            record[key] -= 200 * MS

    def amd_renderer(d: Path) -> None:
        path = d / (nw + "console.stdout")
        text = path.read_text()
        old = "renderer='llvmpipe (LLVM 22.1.8, 256 bits)'"
        if text.count(old) != 1 or text.count("GLPROBE renderer lacks 'AMD'\n") != 1:
            raise SystemExit(f"{path}: not the r6 control console")
        path.write_text(text.replace(old, "renderer='AMD Radeon Graphics (radeonsi, raphael_mendocino, LLVM 22.1.8, DRM 3.64, "
                                          "7.3.7)'").replace("GLPROBE renderer lacks 'AMD'\n", ""))

    return [
        neg("refused-opted-in", "the control qube has the virtio-gpu feature, so it is no qube without the opt-in",
            lambda d: (edit_json(d / (nw + "feature.cmd.json"), lambda r: r.update(rc=0)),
                       (d / (nw + "feature.stdout")).write_text(f"native:{uuid}\n")),
            [nw + "feature.cmd.json", nw + "feature.stdout"]),
        neg("refused-launcher-exit-0", "the launcher exited 0 for the control's domain",
            lambda d: edit_json(d / (nw + "refusal.cmd.json"), lambda r: r.update(rc=0))),
        neg("refused-other-message", "the launcher failed for another reason: it found no such domain",
            lambda d: (d / (nw + "refusal.stderr")).write_text(f"qubes-virtgpu-launch: there is no domain {xid}\n")),
        neg("refused-other-domain", "the refusal record's command asked the launcher about the app's domain",
            lambda d: edit_json(d / (nw + "refusal.cmd.json"), lambda r: r.update(argv=[LAUNCHER, "server", str(app_xid)]))),
        neg("refused-device-exists", "dom0's backend tree holds a virtio device of the control's domain",
            lambda d: (d / (nw + "backend.stdout")).write_text(fmt.xenstore_ls(fmt.dom0_backends(sorted(XID.values()), xid)))),
        neg("refused-backend-before", "dom0's backend tree was read before the launcher was asked",
            lambda d: edit_json(d / (nw + "backend.cmd.json"), earlier)),
        neg("refused-backend-empty", "the backend listing printed nothing, so it shows no tree without the device",
            lambda d: (d / (nw + "backend.stdout")).write_text("")),
        neg("refused-backend-failed", "the backend listing exited 1 (its output kept)",
            lambda d: edit_json(d / (nw + "backend.cmd.json"), lambda r: r.update(rc=1))),
        neg("refused-unit-of-app", "the server unit shown is the app's, with no InvocationID, not the control's own",
            lambda d: (edit_json(d / (nw + "server-unit.cmd.json"),
                                 lambda r: r.update(argv=r["argv"][:-1] + [renderer_unit(APP[1])])),
                       (d / (nw + "server-unit.stdout")).write_text(
                           fmt.systemctl_show({"Id": renderer_unit(APP[1]), "InvocationID": ""}))),
            [nw + "server-unit.cmd.json", nw + "server-unit.stdout"]),
        neg("refused-not-finished", "the control's workload did not finish: its console has no SMOKE_DONE line",
            lambda d: (d / (nw + "console.stdout")).write_text(
                (d / (nw + "console.stdout")).read_text().replace("SMOKE_DONE mode=native\n", ""))),
        neg("refused-unit-ran", "the control's server unit has an InvocationID: it ran",
            lambda d: (d / (nw + "server-unit.stdout")).write_text(
                fmt.systemctl_show({"Id": renderer_unit(uuid), "InvocationID": invocation}))),
        neg("refused-guest-has-node", "the control's guest has a virtio GPU node: its console is a qube's with a device",
            lambda d: (d / (nw + "console.stdout")).write_text(console("no-window", data("pattern-123456.rgba")))),
        neg("refused-hardware-renderer", "the control's GL probe names the AMD renderer", amd_renderer),
        neg("refused-undeclared", "the context declares no refusal, so the control is judged as a device without a "
            "window, which this qube does not have",
            lambda d: edit_json(d / "private/context.json", lambda c: c.pop("no_window_refusal"))),
        neg("refused-other-declaration", "the context declares a refusal lend-qa does not know",
            lambda d: edit_json(d / "private/context.json", lambda c: c.update(no_window_refusal="policy"))),
    ]
