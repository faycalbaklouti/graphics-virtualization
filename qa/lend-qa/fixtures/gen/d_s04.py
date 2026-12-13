"""S04 positive set: vk-nonce-present in gpu-a presents two nonces; dom0 captures its desktop.

Second implementations: the 256x128 nonce images are vk-nonce-present --expect output of the guest
lane's client built from its own source (d_data/nonce-*.ppm, evidence 03-04); the captures are XWD
files of d_xwd.py, checked against a real xwd of Xvfb (evidence 08). Hand-chosen: nonces, window IDs,
positions, labels, PIDs, invocation IDs, times. The client's lines follow vk-nonce-present.c's printf
formats and the guest lane's real RADV run; xwininfo and xprop lines follow real output (evidence 08).
The border calibration (PLAN.md A29) is the same client in gpu-a with nonce 1414213562 (the S11 nonce,
whose --expect image is in d_data), collected 300 s before the run at another position with earlier
window IDs. Variant inner-outline: a hand-made theme with a dark 1-pixel line between the client area
and a 2-pixel label band, in the calibration and the run alike, so the calibrated frame is that line
and two lines of the label colour. Variant r43-desktop: Qubes R4.3.2's own dom0 desktop records (R43:
the calibration's and both markers' xwd, xwininfo -tree and xprop output and the nonces they show,
verbatim from a provisional live run, PROVENANCE.md); every other record is basic's, for those nonces.
"""
import colorsys
import gzip
import json
import lzma
import struct
from pathlib import Path

from casedir import CaseDir, make_negative
from d_common import (LLVMPIPE_NAME, MESA, MS, NONCE_S04, NONCE_S11, RADV_NAME, S, UUID, data, edit_json,
                      fresh, renderer_unit)
import d_desktop
import d_formats as fmt
from d_xwd import xwd

FLAGS = {"app": "gpu-a", "api": "vulkan-xcb", "wsi": "sw", "markers": 2}
ARGV = ["lend-qa", "S04", "collect", "--app", "gpu-a", "--api", "vulkan-xcb", "--wsi", "sw", "--markers", "2"]
ROOT_WINDOW = "0x3c9"
LVP_ICD = "/usr/share/vulkan/icd.d/lvp_icd.x86_64.json"
#: the case's section of the context file, which collect copies to private/context.json
CONTEXT = {"server_unit": "qubes-virtgpu-{uuid}-renderer.service", "lavapipe_icd": LVP_ICD, "expect": {}}
#: per qube: label, the client's own window ID in the qube, dom0 frame and client windows, client
#: area position, renderer PID and InvocationID
APPS = {
    "gpu-a": {"label": "purple", "vm_window": 0x01600000, "frame": "0x1a0000b", "client": "0x2c00005",
              "client_xy": (72, 60), "pid": 4711, "invocation": "1e7c5a9b03d64f28a8b2c40e6f91d357"},
    "gpu-b": {"label": "blue", "vm_window": 0x01400000, "frame": "0x1a0001c", "client": "0x2e00005",
              "client_xy": (110, 130), "pid": 4891, "invocation": "8d3f61b2a94c4e07b5d2e1c3a6f08b74"},
}
#: the border calibration's window: gpu-a's client of an earlier run, so earlier guest and dom0 window IDs
CALIBRATION = dict(APPS["gpu-a"], vm_window=0x01200000, frame="0x1a00009", client="0x2c00003", client_xy=(96, 84))
INNER_OUTLINE = (0x2E, 0x34, 0x36)
#: Qubes R4.3.2's dom0 desktop as live-pre r6's S04 run r4 recorded it (2026-12-10, PROVISIONAL), verbatim in
#: d_data/r43-s04: per stage, gpu-a's client window (label orange; its dom0 name is the bare title) and its nonces
R43 = {"calibration/": dict(APPS["gpu-a"], label="orange", vm_window=0xA00000, client="0x3e00195", client_xy=(384, 345),
                            nonces=(2579352969,)),
       "": dict(APPS["gpu-a"], label="orange", vm_window=0xA00000, client="0x3e00198", client_xy=(384, 345),
                nonces=(3415084269, 1667897467))}
#: the desktop's colour around R4.3's frame, and the frame's width on the left, right and bottom (_NET_FRAME_EXTENTS)
R43_DESKTOP, R43_BORDER = (0x43, 0x4B, 0x53), 4
#: dom0 CLOCK_MONOTONIC 2000 s is 07:33:20 UTC on 2026-12-09 (the server's own log stamps)
REAL_AT_2000S = 7 * 3600 + 33 * 60 + 20


def client_events(vm: str, nonces: list[int], t0: int, shown: list[int], acks: list[int], win: dict | None = None) -> list:
    window = (win or APPS[vm])["vm_window"]
    events = [
        (t0 + 180 * MS, "err", f'vk-nonce-present: device 0: "{RADV_NAME}" driverID 3 "radv": selected'),
        (t0 + 181 * MS, "err", f'vk-nonce-present: device 1: "{LLVMPIPE_NAME}" driverID 13 "llvmpipe": rejected'),
        (t0 + 182 * MS, "out", f'DEVICE name="{RADV_NAME}" vendorID=0x1002 deviceID=0x13c0 apiVersion=1.4.354 '
                               "driverVersion=0x06802008"),
        (t0 + 182 * MS + 41_000, "out", f'DRIVER id=3 name="radv" info="Mesa {MESA}" conformance=1.4.5.3'),
        (t0 + 183 * MS, "err", "vk-nonce-present: MESA_VK_WSI_DEBUG=sw"),
        (t0 + 420 * MS, "err", "vk-nonce-present: swapchain of 4 images, VkFormat 44, FIFO"),
        (t0 + 431 * MS, "out", f"WINDOW id=0x{window:08x} width=256 height=128"),
    ]
    for nonce, at, ack in zip(nonces, shown, acks):
        events += [(t0 + at, "err", f"vk-nonce-present: the window shows the image of nonce {nonce}, "
                                    f"{5.4 + (nonce % 7) / 10:.1f} ms after the GPU finished"),
                   (t0 + at + 1 * MS, "out", f"PRESENTED nonce={nonce}"),
                   (t0 + ack, "in", "ACK")]
    return events


def client(cd: CaseDir, obs: str, vm: str, nonces: list[int], t0: int, shown: list[int], acks: list[int],
           win: dict | None = None) -> None:
    argv = ["qvm-run", "-p", vm, "MESA_VK_WSI_DEBUG=sw vk-nonce-present " + " ".join(map(str, nonces))]
    cd.session(obs, argv, f"vm:{vm}", 0, client_events(vm, nonces, t0, shown, acks, win), t0, t0 + acks[-1] + 150 * MS)


def desktop_xwd(vm: str, nonce: int, win: dict | None = None, inner: tuple[int, int, int] | None = None) -> bytes:
    app = win or APPS[vm]
    rgb = d_desktop.compose(*app["client_xy"], app["label"], d_desktop.ppm_pixels(data(f"nonce-{nonce}.ppm")), inner)
    return xwd(d_desktop.ROOT_W, d_desktop.ROOT_H, rgb)


def tree_text(vm: str, win: dict | None = None) -> str:
    app = win or APPS[vm]
    fx, fy, fw, fh = d_desktop.frame_geometry(*app["client_xy"])
    cls = f'"{vm}:vk-nonce-present" "{vm}:vk-nonce-present"'
    return fmt.xwininfo_tree(ROOT_WINDOW, [
        (app["frame"], "(has no name)", "", (fw, fh, fx, fy),
         (app["client"], f'"[{vm}] vk-nonce-present"', cls, (256, 128, d_desktop.BORDER, d_desktop.TITLE))),
        ("0x1e00004", '"Desktop"', '"xfdesktop" "Xfdesktop"', (400, 300, 0, 0), None),
        ("0x1a00003", '"xfwm4"', '"xfwm4" "Xfwm4"', (10, 10, -100, -100), None)])


def xprop_text(vm: str, win: dict | None = None) -> str:
    app = win or APPS[vm]
    return fmt.xprop_qubes_window(vm, f"[{vm}] vk-nonce-present", d_desktop.LABEL_INDEX[app["label"]],
                                  d_desktop.LABEL_RGB[app["label"]], app["vm_window"])


def marker_observations(cd: CaseDir, prefix: str, vm: str, i: int, nonce: int, t: int, win: dict | None = None,
                        inner: tuple[int, int, int] | None = None, real: bool = False) -> int:
    """capture-<i>, tree-<i> and xprop-<i>, starting at t; returns the end of the last one. With real, the R4.3
    desktop's own records of that stage and marker (R43)"""
    if real:
        stem = "r43-s04/" + prefix.replace("/", "-")
        capture = lzma.decompress(data(f"{stem}capture-{i}.xwd.xz"))
        tree, prop = data(f"{stem}tree-{i}.txt").decode(), data(f"{stem}xprop-{i}.txt").decode()
    else:
        capture, tree, prop = desktop_xwd(vm, nonce, win, inner), tree_text(vm, win), xprop_text(vm, win)
    cd.cmd(f"{prefix}capture-{i}", ["xwd", "-root", "-silent"], "dom0", 0, capture, "", t, t + 90 * MS, compress=True)
    cd.cmd(f"{prefix}tree-{i}", ["xwininfo", "-root", "-tree"], "dom0", 0, tree, "", t + 100 * MS, t + 130 * MS)
    cd.cmd(f"{prefix}xprop-{i}", ["xprop", "-id", (win or APPS[vm])["client"]], "dom0", 0, prop, "",
           t + 140 * MS, t + 160 * MS)
    return t + 160 * MS


def stamp(t: int) -> str:
    seconds = REAL_AT_2000S + (t - 2000 * S) // S
    return f"2026-12-09T{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}Z"


def journal(vm: str, started: int, submits: list[tuple[int, int, int]], ctx: int) -> str:
    """the renderer's journal (short-monotonic) from its start; submits are (mono ns, ring, seqno)"""
    pid, ident = APPS[vm]["pid"], "qubes-virtgpu-host"
    dev, vr = "qubes_virtgpu_host::device", "rutabaga_gfx::virgl_renderer"
    nul = f"[{ctx}|Err(data provided is not nul terminated)]"
    entries = [(started, "systemd", 1, f"Started {renderer_unit(UUID[vm])} - virtio-GPU renderer of qube {vm}."),
               (started + 21 * MS, ident, pid, f"[{stamp(started)} INFO  qubes_virtgpu_host] Starting backend"),
               (started + 22 * MS, ident, pid, f"[{stamp(started)} INFO  {dev}] GpuBackend using capsets: cross-domain, drm"),
               (started + 3 * S, ident, pid, f"[{stamp(started + 3 * S)} DEBUG {dev}] process_gpu_command: GetCapsetInfo"),
               (started + 3 * S + 1 * MS, ident, pid, f"[{stamp(started + 3 * S)} DEBUG {dev}] process_gpu_command: GetCapset")]
    for t, ring, seqno in submits:
        entries += [(t, ident, pid, f"[{stamp(t)} DEBUG {vr}] drm: amdgpu_ccmd_cs_submit:1026: {nul}: Set last fd ring_idx: {ring}: {27 + ring}"),
                    (t + 40_000, ident, pid, f"[{stamp(t)} DEBUG {vr}] drm: amdgpu_ccmd_cs_submit:1058: {nul}: ctx: {ctx} -> "
                                             f"seqno={{v={seqno} a=1}} r=0")]
    return fmt.journal_short_monotonic(sorted(entries))


def server(cd: CaseDir, prefix: str, vm: str, t: int, submits: list, ctx: int, unit_record: bool = True) -> None:
    invocation = APPS[vm]["invocation"]
    if unit_record:
        unit = renderer_unit(UUID[vm])
        cd.cmd(prefix + "server-unit", ["systemctl", "show", "-p", "Id,InvocationID", unit], "dom0", 0,
               fmt.systemctl_show({"Id": unit, "InvocationID": invocation}), "", t, t + 30 * MS)
    cd.cmd(prefix + "server-log", ["journalctl", "-o", "short-monotonic", f"_SYSTEMD_INVOCATION_ID={invocation}"],
           "dom0", 0, journal(vm, 1800 * S + 102_455_000 if vm == "gpu-a" else 1830 * S + 88_210_000, submits, ctx),
           "", t + 50 * MS, t + 210 * MS)


def build(fixtures: Path) -> Path:
    write(fixtures, "inner-outline", INNER_OUTLINE)
    write(fixtures, "r43-desktop", real=True)
    return write(fixtures, "basic")


def write(fixtures: Path, name: str, inner: tuple[int, int, int] | None = None, real: bool = False) -> Path:
    root = fresh(fixtures / "positive" / "S04" / name)
    cd = CaseDir(root, "S04", FLAGS, ARGV)
    cd.expect({})
    cd.file("context.json", json.dumps(CONTEXT, indent=1) + "\n")
    cal_win, run_win = (R43["calibration/"], R43[""]) if real else (CALIBRATION, None)
    cal_nonce, nonces = (cal_win["nonces"][0], run_win["nonces"]) if real else (NONCE_S11, NONCE_S04)
    label = (run_win or APPS["gpu-a"])["label"]
    t0 = 2000 * S
    tc = t0 - 300 * S   # the border calibration, LEND_QA_STAGE=calibration
    cd.cmd("calibration/start", ["qvm-start", "--skip-if-running", "gpu-a"], "dom0", 0, "", "", tc - 3 * S, tc - 3 * S + 40 * MS)
    client(cd, "calibration/client", "gpu-a", [cal_nonce], tc, [512 * MS], [800 * MS], cal_win)
    marker_observations(cd, "calibration/", "gpu-a", 1, cal_nonce, tc + 600 * MS, cal_win, inner, real)
    # the run, in collectors/gpu.py s04's order: label, start, the server unit's records, expect-<i>, the client with its
    # captures, the server log, the software ICD control
    cd.cmd("label", ["qvm-prefs", "gpu-a", "label"], "dom0", 0, label + "\n", "", t0 - 40 * S, t0 - 40 * S + 280 * MS)
    cd.cmd("start", ["qvm-start", "--skip-if-running", "gpu-a"], "dom0", 0, "", "", t0 - 39 * S, t0 - 39 * S + 40 * MS)
    cd.cmd("server-xid", ["xl", "domid", "gpu-a"], "dom0", 0, "12\n", "", t0 - 38 * S, t0 - 38 * S + 20 * MS)
    cd.cmd("server-uuid", ["qvm-prefs", "gpu-a", "uuid"], "dom0", 0, UUID["gpu-a"] + "\n", "", t0 - 37950 * MS, t0 - 37900 * MS)
    unit = renderer_unit(UUID["gpu-a"])
    cd.cmd("server-unit", ["systemctl", "show", "-p", "Id,InvocationID", unit], "dom0", 0,
           fmt.systemctl_show({"Id": unit, "InvocationID": APPS["gpu-a"]["invocation"]}), "", t0 - 37800 * MS, t0 - 37770 * MS)
    for i, nonce in enumerate(nonces, 1):
        cd.cmd(f"expect-{i}", ["qvm-run", "-p", "--no-gui", "gpu-a", f"vk-nonce-present --expect {nonce}"], "vm:gpu-a", 0,
               data(f"nonce-{nonce}.ppm"), "", t0 - (30 - 5 * i) * S, t0 - (30 - 5 * i) * S + 210 * MS)
    shown, acks = [512 * MS, 861 * MS], [800 * MS, 1200 * MS]
    client(cd, "client", "gpu-a", list(nonces), t0, shown, acks, run_win)
    marker_observations(cd, "", "gpu-a", 1, nonces[0], t0 + 600 * MS, run_win, inner, real)
    marker_observations(cd, "", "gpu-a", 2, nonces[1], t0 + 950 * MS, run_win, inner, real)
    submits = [(t0 + 300 * MS, 1, 12), (t0 + 310 * MS, 1, 13), (t0 + 870 * MS, 1, 14), (t0 + 880 * MS, 1, 15)]
    server(cd, "", "gpu-a", t0 + 2 * S, submits, 3, unit_record=False)
    ts = t0 + 100 * S
    events = [(ts + 160 * MS, "err", f'vk-nonce-present: device 0: "{LLVMPIPE_NAME}" driverID 13 "llvmpipe": rejected'),
              (ts + 161 * MS, "err", 'vk-nonce-present: no Vulkan device has driverID VK_DRIVER_ID_MESA_RADV and a name '
                                     'without "llvmpipe" or "lavapipe"; refusing every other driver')]
    cd.session("software/client", ["qvm-run", "-p", "gpu-a", f"VK_DRIVER_FILES={LVP_ICD} MESA_VK_WSI_DEBUG=sw "
                                                               f"vk-nonce-present {nonces[0]}"],
               "vm:gpu-a", 3, events, ts, ts + 190 * MS)
    return root


def xwd_layout(raw: bytes) -> tuple[int, int, int]:
    """Where an XWD record's pixels start, and its bytes per line and per pixel; only LSB-first pixels with masks ff0000,
    ff00 and ff, as Qubes R4.3's xwd and d_xwd.py write them"""
    f = struct.unpack_from(">25I", raw)
    if f[7] != 0 or f[11] not in (24, 32) or f[14:17] != (0xFF0000, 0xFF00, 0xFF):
        raise SystemExit("an XWD record that is not LSB-first with masks ff0000, ff00 and ff")
    return f[0] + f[19] * 12, f[12], f[11] // 8


def recolour_xwd(path: Path, change) -> None:
    """Rewrite a gzip'd XWD record with the colours change(pixel) returns, {(x, y): (r, g, b)}; pixel(x, y) reads the
    record's own colours"""
    raw = bytearray(gzip.decompress(path.read_bytes()))
    start, stride, step = xwd_layout(raw)

    def at(x: int, y: int) -> int:
        return start + y * stride + x * step

    def pixel(x: int, y: int) -> tuple[int, int, int]:
        return raw[at(x, y) + 2], raw[at(x, y) + 1], raw[at(x, y)]
    for (x, y), (r, g, b) in change(pixel).items():
        raw[at(x, y):at(x, y) + 3] = bytes((b, g, r))
    path.write_bytes(gzip.compress(bytes(raw), mtime=0))


def r43_line(side: str, d: int) -> list[tuple[int, int]]:
    """The pixels of R4.3's frame line d pixels outside the real client area on one side, along that side"""
    x, y = R43[""]["client_xy"]
    if side == "left":
        return [(x - 1 - d, yy) for yy in range(y, y + 128)]
    if side == "right":
        return [(x + 256 + d, yy) for yy in range(y, y + 128)]
    return [(xx, y + 128 + d) for xx in range(x, x + 256)]


def hsv_changed(hue: float | None = None, saturation: float = 1.0):
    """A colour change in HSV: the hue set (0 to 1) or kept, the saturation multiplied"""
    def colour(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
        h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
        return tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h if hue is None else hue, s * saturation, v))
    return colour


def border_negatives(fixtures: Path) -> list[Path]:
    """Round 5's V2 (finding F of live-pre r6, PLAN.md A29): R4.3's calibration window with its frame removed, in another
    label's shades, greyed, with a shade of the desktop or of the client area, or without frame extents; another
    qube's window of the client's bare title; and basic's calibration on a desktop of the label colour itself"""
    cal, both = "private/calibration/capture-1.stdout.gz", ["border-calibration", "label-border"]
    cx, cy = R43[""]["client_xy"]
    red_hue = colorsys.rgb_to_hsv(*(c / 255 for c in d_desktop.rgb_tuple(d_desktop.LABEL_RGB["red"])))[0]

    def frame_lines(change):
        return lambda pixel: {p: change(pixel(*p)) for side in ("left", "right", "bottom") for d in range(R43_BORDER)
                              for p in r43_line(side, d)}

    def r43(defect, description, must_fail, change):
        return make_negative(fixtures, "S04", "r43-desktop", defect, description, must_fail,
                             lambda d: recolour_xwd(d / cal, change))

    def r43_text(defect, description, must_fail, obs, changes):
        def mutate(d: Path) -> None:
            text = (d / obs).read_text()
            for old, new in changes:
                if text.count(old) != 1:
                    raise SystemExit(f"S04-{defect}: {old!r} is not once in {obs}")
                text = text.replace(old, new)
            (d / obs).write_text(text)
        return make_negative(fixtures, "S04", "r43-desktop", defect, description, must_fail, mutate)
    fx, fy, fw, fh = d_desktop.frame_geometry(*CALIBRATION["client_xy"])
    label = d_desktop.rgb_tuple(d_desktop.LABEL_RGB[CALIBRATION["label"]])
    return [r43("r43-frame-removed", "R4.3's calibration capture with its window's frame (title bar and borders, 264x156 "
                "at +380+321) painted the desktop's colour 434b53: a window without its frame shows no label", both,
                lambda pixel: {(x, y): R43_DESKTOP for x in range(cx - 4, cx + 260) for y in range(cy - 24, cy + 132)
                               if not (cx <= x < cx + 256 and cy <= y < cy + 128)}),
            r43("r43-frame-red", "R4.3's calibration window's frame lines in a red label's shades (each colour's hue turned "
                "to red's, 0 degrees): the orange qube's window does not wear them", both,
                frame_lines(hsv_changed(hue=red_hue))),
            r43("r43-frame-grey", "R4.3's calibration window's frame lines at a fifth of their saturation: greys tinted "
                "orange are no shade of the orange label", both, frame_lines(hsv_changed(saturation=0.2))),
            r43("r43-frame-outer-desktop", "the outermost line of R4.3's calibration frame on the left painted the "
                "desktop's colour: a shade that the desktop beyond the frame shows tells the frame from nothing", both,
                lambda pixel: {p: R43_DESKTOP for p in r43_line("left", R43_BORDER - 1)}),
            r43("r43-frame-client-colour", "the line of R4.3's calibration frame on the left next to the client area painted "
                "the colour of the client area's own pixel beside it (+384+345): a shade that the client area shows tells "
                "the frame from nothing", both, lambda pixel: {p: pixel(cx, cy) for p in r43_line("left", 0)}),
            r43_text("r43-frameless", "R4.3's calibration window's _NET_FRAME_EXTENTS are 0, 0, 0, 0: its window manager "
                     "gives it no frame, so the calibration learns nothing", both, "private/calibration/xprop-1.stdout",
                     [("_NET_FRAME_EXTENTS(CARDINAL) = 4, 4, 24, 4\n", "_NET_FRAME_EXTENTS(CARDINAL) = 0, 0, 0, 0\n")]),
            r43_text("r43-window-of-other-qube", "xprop-1 shows a window of the client's bare title, as R4.3 names it, "
                     "whose _QUBES_VMNAME is gpu-b; its class, label colour and guest window ID are gpu-a's (R5 D3, qa "
                     "round 6: the class names the app, so only _QUBES_VMNAME tells the qube)", ["window-identity"],
                     "private/xprop-1.stdout", [('_QUBES_VMNAME(STRING) = "gpu-a"\n', '_QUBES_VMNAME(STRING) = "gpu-b"\n')]),
            make_negative(fixtures, "S04", "basic", "calibration-desktop-label-colour", "the desktop around the border "
                          "calibration's window is the label colour itself, so no frame can be told from it (round 4 "
                          "measured a 16-line label band there)", both,
                          lambda d: recolour_xwd(d / cal, lambda pixel: {
                              (x, y): label for x in range(d_desktop.ROOT_W) for y in range(d_desktop.ROOT_H)
                              if not (fx <= x < fx + fw and fy <= y < fy + fh)}))]


def bound_negatives(fixtures: Path) -> list[Path]:
    """R6-A6 (review F6 of qa round 5 stage 2, slice A): basic with a cropped window of another qube's class, a calibration
    window framed on one side alone, a client stdout or session line from outside the client's run, and calibration
    records from outside its frame's time on screen or after the run started"""
    first, both = NONCE_S04[0], ["border-calibration", "label-border"]
    session = ["client-native-radv", "wsi-sw", "distinct-nonces", "presented-in-order", "capture-after-present",
               "window-identity", "client-area-geometry", "expect-crosscheck", "desktop-pixels", "content-changed",
               "border-calibration", "label-border", "new-submissions-per-marker", "wrong-nonce-control",
               "software-icd-control"]

    def swap(obs, old, new):
        def mutate(d: Path) -> None:
            path = d / "private" / obs
            if path.read_text().count(old) != 1:
                raise SystemExit(f"{path}: {old!r} is not once in it")
            path.write_text(path.read_text().replace(old, new))
        return mutate

    def client_t0(d: Path, clock: str) -> int:
        return json.loads((d / "private/client.cmd.json").read_text())[clock]

    def event_before_run(d: Path) -> None:
        path = d / "private/client.session.tsv"
        line = next(l for l in path.read_text().splitlines(keepends=True) if "\tout\tDEVICE " in l)
        path.write_text(path.read_text().replace(line, f"{client_t0(d, 't0_mono_ns') - 10 * MS}\t" + line.split("\t", 1)[1]))

    def xprop_after_run(d: Path) -> None:
        start = client_t0(d, "t0_real_ns")
        edit_json(d / "private/calibration/xprop-1.cmd.json",
                  lambda r: r.update(t0_real_ns=start + 10 * MS, t1_real_ns=start + 30 * MS))
    cls = '"gpu-{q}:vk-nonce-present" "gpu-{q}:vk-nonce-present"'
    prop = 'WM_CLASS(STRING) = "gpu-{q}:vk-nonce-present", "gpu-{q}:vk-nonce-present"'
    return [make_negative(fixtures, "S04", "basic", defect, description, must_fail, mutate) for defect, description, must_fail, mutate in (
        ("tree-class-other-qube", "tree-1 gives the cropped window gpu-b's class, gpu-b:vk-nonce-present (review F6)",
         ["window-identity"], swap("tree-1.stdout", f"({cls.format(q='a')})", f"({cls.format(q='b')})")),
        ("xprop-class-other-qube", "xprop-1 gives the cropped window gpu-b's WM_CLASS (review F6)", ["window-identity"],
         swap("xprop-1.stdout", prop.format(q="a"), prop.format(q="b"))),
        ("calibration-left-side-only", "the calibration window's _NET_FRAME_EXTENTS give it a frame on the left alone "
         "(3, 0, 20, 0), so the calibration learns one side of the three (review F6)", both,
         swap("calibration/xprop-1.stdout", "_NET_FRAME_EXTENTS(CARDINAL) = 3, 3, 20, 3", "_NET_FRAME_EXTENTS(CARDINAL) = 3, 0, 20, 0")),
        ("client-stdout-other-run", f"the client's stdout says it presented nonce 3141592653, not {first}: another run's "
         "stdout, not its session's out lines (review F6)", session,
         swap("client.stdout", f"PRESENTED nonce={first}\n", "PRESENTED nonce=3141592653\n")),
        ("client-event-before-run", "the client's DEVICE line is stamped 10 ms before the client started (review F6)",
         session, event_before_run),
        ("calibration-capture-before-present", "calibration/capture-1 was taken 200 ms earlier, before the calibration "
         "client presented its frame (review F6)", both,
         lambda d: edit_json(d / "private/calibration/capture-1.cmd.json", lambda r: r.update(
             {k: r[k] - 200 * MS for k in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns")}))),
        ("calibration-xprop-after-run", "calibration/xprop-1 is stamped (CLOCK_REALTIME) after the run's client started "
         "(review F6)", both, xprop_after_run))]


def negatives(fixtures: Path) -> list[Path]:
    """Round 4's sweep (W53): a copy of basic whose counted server unit is another qube's; round 5 (D2): records whose
    content round 4 judges alone, but whose command ran elsewhere or otherwise than S04 runs it; round 5's V2
    (border_negatives); round 6's R6-A6 (bound_negatives)"""
    unit, other = "private/server-unit", renderer_unit(UUID["gpu-b"])

    def argv(defect, description, must_fail, obs, change, where=None):
        def mutate(d: Path) -> None:
            edit_json(d / f"private/{obs}.cmd.json", lambda r: r.update(argv=change(r["argv"]), **({"where": where} if where else {})))
        return make_negative(fixtures, "S04", "basic", defect, description, must_fail, mutate)
    return border_negatives(fixtures) + bound_negatives(fixtures) + [
            make_negative(fixtures, "S04", "basic", "server-of-other-qube", "the server unit whose journal is counted is "
                          "gpu-b's renderer, not the app's", ["new-submissions-per-marker"],
                          lambda d: (edit_json(d / f"{unit}.cmd.json", lambda r: r.update(argv=r["argv"][:-1] + [other])),
                                     (d / f"{unit}.stdout").write_text((d / f"{unit}.stdout").read_text().replace(
                                         renderer_unit(UUID["gpu-a"]), other))),
                          [f"{unit}.cmd.json", f"{unit}.stdout"]),
            argv("client-default-wsi", "the client ran without MESA_VK_WSI_DEBUG=sw: the window system's default "
                 "presentation path, not the software WSI S04 names", ["wsi-sw"], "client",
                 lambda a: a[:-1] + [a[-1].replace("MESA_VK_WSI_DEBUG=sw ", "")]),
            argv("capture-of-window", "capture-1 is xwd of the client's own window, not of the root window dom0 "
                 "composes", ["desktop-pixels"], "capture-1", lambda a: ["xwd", "-silent", "-id", APPS["gpu-a"]["client"]]),
            argv("label-of-other-qube", "the label record read gpu-b's label, not the app's", ["window-identity"], "label",
                 lambda a: ["qvm-prefs", "gpu-b", "label"]),
            argv("expect-other-qube", "expect-1 ran the client in gpu-b, not in the app", ["expect-crosscheck"], "expect-1",
                 lambda a: a[:3] + ["gpu-b"] + a[4:], where="vm:gpu-b"),
            argv("software-other-icd", "the software ICD control ran with RADV's ICD file, not the lavapipe ICD the context "
                 "names", ["software-icd-control"], "software/client",
                 lambda a: a[:-1] + [a[-1].replace(LVP_ICD, "/usr/share/vulkan/icd.d/radeon_icd.x86_64.json")]),
            make_negative(fixtures, "S04", "basic", "capture-failed", "xwd exited 1 after writing capture-1's image: "
                          "a failed capture's pixels are no evidence", ["desktop-pixels"],
                          lambda d: edit_json(d / "private/capture-1.cmd.json", lambda r: r.update(rc=1)))]
