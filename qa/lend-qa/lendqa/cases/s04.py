"""S04: normal desktop presentation, judged from dom0 captures against independently computed images."""
from __future__ import annotations

import json
import re
import shlex
from typing import NamedTuple

from .. import desktop, images, x11
from ..probelines import session_out
from ..raw import CaseData, Cmd, Event, Missing, Unbound, Unparseable
from ..verdict import Outcome, Report, all_ok

VK_DRIVER_ID_MESA_RADV = 3
#: allgpu: ANV's VkDriverId and Intel's PCI vendor ID, which an Intel run's client reports
VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA = 6
INTEL_VENDOR_ID = 0x8086
VK_DRIVER_ID_MESA_NVK = 24
NVIDIA_VENDOR_ID = 0x10de
SOFTWARE_ICD = ("llvmpipe", "softpipe", "swrast", "lavapipe", "venus", "swiftshader")
#: the dom0 commands of a marker's records (collectors/gpu.py capture); xprop's last word is the window it asks about
FRAME_COMMANDS = {"capture": ["xwd", "-root", "-silent"], "tree": ["xwininfo", "-root", "-tree"], "xprop": ["xprop", "-id"]}
#: vk-nonce-present's refusal of every driver but RADV (qa/kvm/remote/guest), which the software ICD control must print
REFUSAL = re.compile(r"^vk-nonce-present: no Vulkan device has driverID VK_DRIVER_ID_MESA_RADV\b")
#: allgpu: the same refusal in the client's ANV-only mode (--driver anv), which an Intel run's software control prints
INTEL_REFUSAL = re.compile(r"^vk-nonce-present: no Vulkan device has driverID VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA\b")
NVIDIA_REFUSAL = re.compile(r"^vk-nonce-present: no Vulkan device has driverID VK_DRIVER_ID_MESA_NVK\b")
END_OF_TIME = 2 ** 63


class Taken(NamedTuple):
    """When a record was taken (CLOCK_MONOTONIC), for checks that judge that alone (raw.CaseData.clock)"""
    t0: int
    t1: int


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    app, markers = flags["app"], int(flags["markers"])
    intel, nvidia = rep.vendor == "intel", rep.vendor == "nvidia"
    client_driver = desktop.I915_DRIVER if intel else desktop.NOUVEAU_DRIVER if nvidia else None

    def client_session(prefix: str) -> tuple[Cmd, list[Event]]:
        """A client session (the run's `client`, or `calibration/client`) bound to it (D2): `qvm-run -p <app>
        'MESA_VK_WSI_DEBUG=sw <client> <nonces>'` in the app, exit 0, with the client's own output"""
        cmd, events = data.session(f"{prefix}client")
        words = shlex.split(cmd.argv[-1]) if len(cmd.argv) == 4 and cmd.argv[:3] == ["qvm-run", "-p", app] else []
        if words[:1] != ["MESA_VK_WSI_DEBUG=sw"] or cmd.where != f"vm:{app}":
            raise Unbound(f"{prefix}client: {cmd.argv} on {cmd.where}, not the client with MESA_VK_WSI_DEBUG=sw in {app}")
        if cmd.rc != 0:
            raise Unbound(f"{prefix}client: exit {cmd.rc}")
        if not any(e.stream == "out" for e in events):
            raise Unbound(f"{prefix}client printed nothing")
        # R6-A6: its stdout is its session's out lines, and every line of the session came while it ran
        desktop.client_output(prefix, cmd, events)
        return cmd, events

    session = data.memo(lambda: client_session(""))
    nonces = data.memo(lambda: desktop.client_nonces(session()[0], client_driver))

    @data.memo
    def label() -> str:
        """The app's label: `qvm-prefs <app> label` in dom0, exit 0, printing one of Qubes' label names (D2)"""
        c = data.cmd("label")
        if c.argv != ["qvm-prefs", app, "label"] or c.where != "dom0":
            raise Unbound(f"label: {c.argv} on {c.where}, not qvm-prefs {app} label in dom0")
        if c.rc != 0:
            raise Unbound(f"label: exit {c.rc}")
        if c.out.strip() not in x11.LABEL_COLOURS:
            raise Unbound(f"label printed {c.out.strip()!r}, no Qubes label")
        return c.out.strip()

    def on_screen(prefix: str, i: int) -> tuple[int, int]:
        """When marker i was on screen: from its PRESENTED line to the ACK after it (the session's dom0 clock)"""
        cmd, events = client_session(prefix)
        wanted = desktop.client_nonces(cmd, client_driver)
        nonce = wanted[i - 1] if i <= len(wanted) else None
        seq = desktop.presents_and_acks(events)
        shown = next((ns for kind, ns, n in seq if kind == "PRESENTED" and n == nonce), None)
        ack = next((ns for kind, ns, _ in seq if kind == "ACK" and shown is not None and ns > shown), None)
        if shown is None or ack is None:
            raise Unbound(f"{prefix}client did not present and acknowledge marker {i} (nonce {nonce})")
        return shown, ack

    def frame_records(prefix: str, i: int) -> None:
        """Marker i's capture, tree and xprop records bound to it (D2): their dom0 commands (FRAME_COMMANDS), exit 0, xprop
        printing the window's properties, taken while the marker was on screen: the run's, and the calibration's on its
        own client's clock (R6-A6). border-calibration's order rule puts the calibration's before the run."""
        for name, want in FRAME_COMMANDS.items():
            c = data.cmd(f"{prefix}{name}-{i}")
            if c.argv[:len(want)] != want or len(c.argv) != len(want) + (name == "xprop") or c.where != "dom0":
                raise Unbound(f"{prefix}{name}-{i}: {c.argv} on {c.where}, not {want} in dom0")
            if c.rc != 0:
                raise Unbound(f"{prefix}{name}-{i}: exit {c.rc}")
            if name == "xprop" and not x11.parse_xprop(c.out):
                raise Unbound(f"{prefix}xprop-{i} printed no window properties")
            shown, ack = on_screen(prefix, i)
            if not shown <= c.t0 <= c.t1 <= ack:
                raise Unbound(f"{prefix}{name}-{i} [{c.t0}, {c.t1}] was not taken while marker {i} was on screen "
                              f"({shown} to {ack})")

    @data.memo
    def frame(i: int) -> desktop.Frame:
        frame_records("", i)
        return desktop.frame(data, "", i, app, label(), desktop.window_id(session()[1]), nonces()[i - 1])

    def server(name: str) -> Cmd:
        """A server record bound to the run (desktop.server_record): the unit's records after the label was read and
        before the client started, the journal after the client ended"""
        client = session()[0]
        window = (client.t1, END_OF_TIME) if name == "server-log" else (data.clock("label")[1], client.t0)
        return desktop.server_record(data, "", name, window, "short-monotonic")

    def expected(i: int) -> Cmd:
        """expect-i bound to marker i (D2): `qvm-run -p --no-gui <app> '<client> --expect <nonce i>'` in the app,
        exit 0"""
        c = data.cmd(f"expect-{i}")
        words = shlex.split(c.argv[-1]) if len(c.argv) == 5 and c.argv[:4] == ["qvm-run", "-p", "--no-gui", app] else []
        if words[-2:] != ["--expect", str(nonces()[i - 1])] or c.where != f"vm:{app}":
            raise Unbound(f"expect-{i}: {c.argv} on {c.where}, not the client's --expect {nonces()[i - 1]} in {app}")
        if c.rc != 0:
            raise Unbound(f"expect-{i}: exit {c.rc}")
        return c

    def software_session() -> tuple[Cmd, list[Event]]:
        """The software ICD control bound to it (D2): the client in the app with the context's lavapipe ICD
        (VK_DRIVER_FILES), MESA_VK_WSI_DEBUG=sw and the run's first nonce, which printed the client's refusal of every
        driver but RADV (its exit status the check judges)"""
        cmd, events = data.session("software/client")
        icd = data.json("context.json").get("lavapipe_icd")
        words = shlex.split(cmd.argv[-1]) if len(cmd.argv) == 4 and cmd.argv[:3] == ["qvm-run", "-p", app] else []
        if not {f"VK_DRIVER_FILES={icd}", "MESA_VK_WSI_DEBUG=sw"} <= set(words) or words[-1:] != [str(nonces()[0])] \
                or client_driver is not None and words[-3:-1] != ["--driver", client_driver] \
                or not isinstance(icd, str) or cmd.where != f"vm:{app}":
            raise Unbound(f"software/client: {cmd.argv} on {cmd.where}, not the client with the lavapipe ICD {icd!r} and "
                          f"nonce {nonces()[0]} in {app}")
        refusal = INTEL_REFUSAL if intel else NVIDIA_REFUSAL if nvidia else REFUSAL
        want_driver = "ANV" if intel else "NVK" if nvidia else "RADV"
        if not any(e.stream == "err" and refusal.search(e.text) for e in events):
            raise Unbound(f"software/client printed no refusal of every driver but {want_driver}")
        return cmd, events

    def label_rgb() -> tuple[int, int, int] | None:
        colour = x11.LABEL_COLOURS.get(label())
        return None if colour is None else (colour >> 16 & 0xFF, colour >> 8 & 0xFF, colour & 0xFF)

    @data.memo
    def calibrated() -> tuple[dict | None, str]:
        """PLAN.md A29: the frame shades (desktop.calibrate_frame) around a calibration window that collect's
        `calibration` stage captured on the real dom0 desktop before the run. Times are CLOCK_REALTIME of the collecting
        host, since the stage is an earlier collect run, possibly in an earlier boot."""
        cmd, events = client_session("calibration/")
        frame_records("calibration/", 1)
        cal = desktop.frame(data, "calibration/", 1, app, label(), desktop.window_id(events),
                            desktop.client_nonces(cmd, client_driver)[0])
        problems = [detail for ok, detail in (cal.identity, cal.geometry, cal.pixels) if not ok]
        ended = max(data.json(f"calibration/{name}-1.cmd.json")["t1_real_ns"] for name in FRAME_COMMANDS)
        started = session()[0].t0_real
        if started is None:
            raise Unbound("client has no CLOCK_REALTIME start")
        if ended >= started:
            problems.append(f"calibration/capture-1, tree-1 and xprop-1 ended at {ended} ns, not before the run's client "
                            f"started at {started} ns")
        rgb = label_rgb()
        extents = desktop.frame_extents(x11.parse_xprop(data.cmd("calibration/xprop-1").out))
        shades = (desktop.calibrate_frame(cal.capture, cal.window, extents, rgb) if cal.window and rgb
                  else "no usable calibration window")
        if isinstance(shades, str):
            problems.append(f"calibration: {shades}")
        return (None, "; ".join(problems)) if problems else (
            shades, f"frame shades from calibration/capture-1 (_NET_FRAME_EXTENTS {extents}), each side with a shade "
                    f"of the label {label()}: {desktop.frame_text(shades)}")

    def border() -> Outcome:
        shades, why = calibrated()
        if shades is None:
            return False, f"no usable border calibration: {why}"
        results = []
        for i in range(1, markers + 1):
            f = frame(i)
            if f.window is None:
                results.append((False, f"capture-{i}: no client area"))
                continue
            off, total = desktop.frame_mismatch(f.capture, f.window, shades)
            results.append((off == 0, f"capture-{i}: {off} of {total} pixels of the calibrated frame are not their "
                                      f"line's shade"))
        return all_ok(results)

    def native() -> Outcome:
        """client-native-radv: the client reports RADV on an AMD device; allgpu: client-native-anv on an Intel host, ANV on
        an Intel device. Neither name may be a software ICD's."""
        driver = next(iter(session_out(session()[1], "DRIVER")), {})
        device = next(iter(session_out(session()[1], "DEVICE")), {})
        names = f"{driver.get('name', '')} {device.get('name', '')}".lower()
        want = ((VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA, INTEL_VENDOR_ID) if intel
                else (VK_DRIVER_ID_MESA_NVK, NVIDIA_VENDOR_ID) if nvidia
                else (VK_DRIVER_ID_MESA_RADV, 0x1002))
        cmd = session()[0]
        bad_video = desktop.nouveau_video_violations(cmd.out + "\n" + cmd.err) if nvidia else []
        ok = (driver.get("id"), device.get("vendorID")) == want and not any(s in names for s in SOFTWARE_ICD) and not bad_video
        return ok, (f"DRIVER id={driver.get('id')} name={driver.get('name')!r}, DEVICE vendorID={device.get('vendorID')!r} "
                    f"name={device.get('name')!r}; forbidden video lines: {bad_video[:2]}")

    def order() -> Outcome:
        seq = desktop.presents_and_acks(session()[1])
        want = [x for n in nonces() for x in (("PRESENTED", n), ("ACK", None))]
        got = [(kind, nonce) for kind, _, nonce in seq]
        return got == want and len(nonces()) == markers, f"session {got}, argv nonces {nonces()}, markers {markers}"

    def after_present() -> Outcome:
        seq = desktop.presents_and_acks(session()[1])
        results = []
        for i, nonce in enumerate(nonces(), 1):
            shown = next((ns for kind, ns, n in seq if kind == "PRESENTED" and n == nonce), None)
            ack = next((ns for kind, ns, _ in seq if kind == "ACK" and shown is not None and ns > shown), None)
            cap = Taken(*data.clock(f"capture-{i}")[:2])
            ok = shown is not None and ack is not None and shown <= cap.t0 and cap.t1 < ack
            results.append((ok, f"capture-{i} [{cap.t0}, {cap.t1}] vs PRESENTED {shown} and ACK {ack}"))
        return all_ok(results)

    def submissions() -> Outcome:
        server("server-xid"), server("server-uuid")
        unit = dict(l.split("=", 1) for l in server("server-unit").out.splitlines() if "=" in l)
        log = server("server-log")
        scoped = f"_SYSTEMD_INVOCATION_ID={unit.get('InvocationID', '?')}" in log.argv
        counts = per_capture(desktop.accepted_submissions(log.out, rep.vendor))
        bad_video = desktop.nouveau_video_violations(log.out) if nvidia else []
        app_server = desktop.server_of(data, "", app)
        return (scoped and all(c >= 1 for c in counts) and not bad_video and app_server[0],
                f"accepted submissions before each capture: {counts}; scoped {scoped}; forbidden video lines: {bad_video[:2]}; {app_server[1]}")

    def per_capture(times: list[int]) -> list[int]:
        """How many of the times (dom0 CLOCK_MONOTONIC) came before each capture, from the client's start or the end of
        the capture before it"""
        taken = {i: Taken(*data.clock(f"capture-{i}")[:2]) for i in range(1, markers + 1)}
        bounds = [session()[0].t0] + [taken[i].t1 for i in range(1, markers)]
        return [sum(1 for t in times if lo <= t < taken[i].t0) for i, lo in enumerate(bounds, 1)]

    def i915_submissions() -> Outcome:
        """allgpu: new-submissions-per-marker on an Intel host: before each capture, at least one i915 request of the app's
        own server process (desktop.server_pid, read before the client started; desktop.i915_requests over its run)"""
        server("server-xid"), server("server-uuid"), server("server-unit")
        client = session()[0]
        pid = desktop.server_pid(data, "", (data.clock("label")[1], client.t0))
        counts = per_capture([ns for ns, tgid, _ in desktop.i915_requests(data, "", (client.t0, client.t1)) if tgid == pid])
        app_server = desktop.server_of(data, "", app)
        return (all(c >= 1 for c in counts) and app_server[0],
                f"i915 requests of the app's server (pid {pid}) before each capture: {counts}; {app_server[1]}")

    def crosscheck() -> Outcome:
        results = []
        for i, nonce in enumerate(nonces(), 1):
            w, h, pixels = images.parse_ppm(expected(i).stdout)
            ok = (w, h) == (images.WIDTH, images.HEIGHT) and pixels == images.nonce_image(nonce)
            results.append((ok, f"expect-{i}: client --expect {w}x{h} {'equals' if ok else 'differs from'} lend-qa's image of {nonce}"))
        return all_ok(results)

    def distinct() -> Outcome:
        repeats = [n for a, n in zip(nonces(), nonces()[1:]) if a == n]
        return not repeats and len(nonces()) == markers, f"harness nonces {nonces()}: consecutive repeats {repeats}"

    def changed() -> Outcome:
        results = []
        for i in range(2, markers + 1):
            crop, previous = frame(i).crop, frame(i - 1).crop
            old_image = bool(crop) and images.count_rgb_diff(crop, images.nonce_image(nonces()[i - 2])) == 0
            ok = bool(crop) and crop != previous and not old_image
            results.append((ok, f"capture-{i}: crop present {bool(crop)}, equal to capture-{i - 1} {crop == previous}, "
                                f"shows the previous nonce's image {old_image}"))
        return all_ok(results)

    def software() -> Outcome:
        sw_cmd, sw_events = software_session()
        presented = [e for e in sw_events if e.stream == "out" and e.text.startswith("PRESENTED")]
        return sw_cmd.rc == 3 and not presented, f"software ICD client exit {sw_cmd.rc}, {len(presented)} PRESENTED lines"

    per_frame = lambda attr: lambda: all_ok([getattr(frame(i), attr) for i in range(1, markers + 1)])
    rep.check("client-native-anv" if intel else "client-native-nvk" if nvidia else "client-native-radv", native)
    rep.check("wsi-sw", lambda: (re.search(r"MESA_VK_WSI_DEBUG=sw\b", session()[0].err) is not None, "client stderr names MESA_VK_WSI_DEBUG=sw"))
    rep.check("distinct-nonces", distinct)
    rep.check("presented-in-order", order)
    rep.check("capture-after-present", after_present)
    rep.check("window-identity", per_frame("identity"))
    rep.check("client-area-geometry", per_frame("geometry"))
    rep.check("expect-crosscheck", crosscheck)
    rep.check("desktop-pixels", per_frame("pixels"))
    rep.check("content-changed", changed)
    rep.check("border-calibration", lambda: (calibrated()[0] is not None, calibrated()[1]))
    rep.check("label-border", border)
    rep.check("new-submissions-per-marker", i915_submissions if intel else submissions)
    rep.check("wrong-nonce-control", per_frame("wrong_nonce"))
    rep.check("software-icd-control", software)
    with data.unjudged("desktop-<i>.png and window-tree.txt show the captures the checks judged"):
        for i in range(1, markers + 1):
            try:
                png = frame(i).png
            except (Missing, Unparseable, Unbound):
                png = b""
            if png:
                rep.publish(f"desktop-{i}.png", png)
        if data.exists("tree-1.stdout"):
            rep.publish("window-tree.txt", data.cmd("tree-1").out)
    rep.publish("present.json", json.dumps({"checks": {c["id"]: c["ok"] for c in rep.checks}}, indent=1) + "\n")
