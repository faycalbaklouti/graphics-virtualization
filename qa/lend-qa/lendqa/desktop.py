"""The dom0 desktop oracle of S04 and S11: client session, labelled-window crop and border."""
from __future__ import annotations

import colorsys
import re
import shlex
from dataclasses import dataclass

from . import ftrace, images, x11, xwd
from .common import trace_setting, trace_stats
from .probelines import session_out
from .raw import CaseData, Cmd, Event, Unbound, Unparseable
from .verdict import Outcome

CLIENT = "vk-nonce-present"
SUBMIT = re.compile(r"amdgpu_ccmd_cs_submit:\d+: .* -> seqno=\{[^}]*\} r=0\s*$")
NOUVEAU_SUBMIT = re.compile(r"nouveau_ccmd_exec:\d+: chan=\d+ pushes=[1-9]\d* -> r=0\s*$")
#: allgpu (round 10, REVIEW-9 F1; DESIGN-v3.md 7.2-7.3): forbidden nouveau video/JPEG/OFA classes, engine selectors,
#: Vulkan video decode/encode queues, and refused allow-list lines that must never appear in an NVIDIA session
NOUVEAU_FORBIDDEN_VIDEO = re.compile(
    r"(?:"
    r"\b0x0*(?:(?:b8|c4|c6|c7|c9|cd|cf)b0|(?:c4|c7|c9|cf)b7|(?:b8|c4|c9|cd|cf)d1|(?:b8|c6|c7|c9|cd|cf)fa)\b"
    r"|\bNV(?:B8|C4|C6|C7|C9|CD|CF)B0_VIDEO_DECODER\b"
    r"|\bNV(?:C4|C7|C9|CF)B7_VIDEO_ENCODER\b"
    r"|\bNV(?:B8|C4|C9|CD|CF)D1_VIDEO_NVJPG\b"
    r"|\bNV(?:B8|C6|C7|C9|CD|CF)FA_VIDEO_OFA\b"
    r"|\b(?:NV74_BSP|NV74_VP2|NV31_MPEG|G82_MPEG|(?:[A-Z0-9]+_)?(?:MSVLD|MSPDEC|MSPPP))\b"
    r"|\bNOUVEAU_FIFO_ENGINE_(?:NVDEC|VP|PPP|BSP)\b"
    r"|\b(?:selector|tt_ctxdma_handle)\s*=\s*(?:0x0*(?:300|2|4|8)|768)\b"
    r"|\b(?:selector|engine)\s*[:=]\s*(?:NVDEC|VP|PPP|BSP)\b"
    r"|\bNVDEC\b"
    r"|\bVK_QUEUE_VIDEO_(?:DECODE|ENCODE)_BIT_KHR\b"
    r"|\bVK_KHR_video_(?:decode|encode)_queue\b"
    r"|\b(?:refused|rejected|forbidden|disallowed)\s+(?:nouveau\s+)?(?:video\s+)?(?:oclass|class|selector|engine)\b"
    r"|\boclass\s+not\s+in\s+allow-?list\b"
    r")",
    re.IGNORECASE,
)
#: allgpu: what an Intel run counts as an accepted submission, i915's counterpart of SUBMIT: a batch that the qube's own
#: GPU server process submitted, as Linux's i915_request_queue event shows it (ftrace.I915_EVENT). execbuffer2 traces it
#: in the submitting task, and only in eb_submit(), once the batch passed validation and its request took its fences
#: (Linux v7.3.7 drivers/gpu/drm/i915/gem/i915_gem_execbuffer.c:3450-3478, eb_submit() at :2418-2437), so neither a
#: submission i915 refuses nor a request made outside execbuffer2 (i915_request_add's other callers) shows. A batch whose
#: eb_move_to_gpu() or eb_request_submit() failed after it (:2423-2433), or whose context closed meanwhile (:3083-3090),
#: still shows; execbuffer2 returns an error to the server for it. The kernel records it, not the server: virglrenderer's
#: i915 context logs no line for an accepted submission, and the render-node file whose fdinfo counts a context's busy
#: time closes with that context.
I915_MARK = "lend-qa-i915"   # collect's trace_marker lines around an i915 trace (collectors/gpu.I915Trace)
I915_CLOCK = "mono"   # an i915 trace's clock: CLOCK_MONOTONIC, collect's own (collect.now())
AMDGPU_MARK = "lend-qa-amdgpu"
AMDGPU_CLOCK = "mono"
I915_DRIVER = "anv"   # vk-nonce-present's --driver in an Intel run: its mode that refuses every driver but ANV
NOUVEAU_DRIVER = "nvk"
MONO_LINE = re.compile(r"^\[\s*(\d+)\.(\d+)\]\s+\S+\s+\S+?:\s(.*)$")
#: a journal read's start time, CLOCK_REALTIME seconds and microseconds (S03, R6-A5)
SINCE = re.compile(r"--since=@\d+\.\d{6}")
#: what `qvm-prefs <vm> uuid` prints, lower-cased: one UUID (R6-A5: the qubes lane's unit is keyed by XID, so the
#: UUID's own shape is what binds server-uuid's output)
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
WRONG_NONCE_XOR = 0x5A5A5A5A
SIDES = ("left", "right", "bottom")   # the sides a border calibration learns; the window manager's title bar is on top
#: _NET_FRAME_EXTENTS's order of sides (EWMH)
EXTENT_SIDES = ("left", "right", "top", "bottom")
#: how many degrees a frame shade's hue may lie from its label colour's (label_shade): Qubes' two closest label hues,
#: orange (29.6) and yellow (53.7), lie more than twice as far apart, and R4.3's frame shades of orange within 2.2
HUE_BOUND = 10


def client_nonces(cmd: Cmd, driver: str | None = None) -> list[int]:
    words = shlex.split(cmd.argv[-1])
    if CLIENT not in words:
        raise Unparseable(f"{cmd.obs}: argv does not run {CLIENT}")
    tail = words[words.index(CLIENT) + 1:]
    if driver is not None:   # allgpu: the client in its --driver mode, as an Intel run starts it
        if tail[:2] != ["--driver", driver]:
            raise Unparseable(f"{cmd.obs}: {CLIENT} is not run with --driver {driver}")
        tail = tail[2:]
    if not tail or not all(w.isdigit() for w in tail):
        raise Unparseable(f"{cmd.obs}: no decimal nonces after {CLIENT}")
    return [int(w) for w in tail]


def presents_and_acks(events: list[Event]) -> list[tuple[str, int, int | None]]:
    seq = []
    for ev in events:
        m = re.fullmatch(r"PRESENTED nonce=(\d+)", ev.text) if ev.stream == "out" else None
        if m:
            seq.append(("PRESENTED", ev.ns, int(m.group(1))))
        elif ev.stream == "in" and ev.text == "ACK":
            seq.append(("ACK", ev.ns, None))
    return seq


def window_id(events: list[Event]) -> int:
    rec = next((r for r in session_out(events, "WINDOW")), None)
    if rec is None or not isinstance(rec.get("id"), int):
        raise Unparseable("client printed no WINDOW id")
    return rec["id"]


def submit_pattern(vendor: str) -> re.Pattern:
    return NOUVEAU_SUBMIT if vendor == "nvidia" else SUBMIT


def nouveau_video_violations(text: str) -> list[str]:
    """allgpu (round 10, REVIEW-9 F1): lines in `text` naming a forbidden nouveau video class, selector, or queue."""
    return [line.strip()[:160] for line in text.splitlines() if NOUVEAU_FORBIDDEN_VIDEO.search(line)]


def accepted_submissions(text: str, vendor: str = "amd") -> list[int]:
    pattern = submit_pattern(vendor)
    out = []
    for line in text.splitlines():
        m = MONO_LINE.match(line)
        if m and pattern.search(m.group(3)):
            out.append(int(m.group(1)) * 1_000_000_000 + int(m.group(2).ljust(9, "0")[:9]))
    return out


def client_output(prefix: str, cmd: Cmd, events: list[Event]) -> None:
    """A client run bound to its session (S04's R6-A6, S11's R6-R8): its stdout is the out lines of its session, and every
    line of the session came while it ran; raw.Unbound otherwise"""
    if "".join(e.text + "\n" for e in events if e.stream == "out") != cmd.out:
        raise Unbound(f"{prefix}client: its stdout is not the out lines of its session")
    if not all(cmd.t0 <= e.ns <= cmd.t1 for e in events):
        raise Unbound(f"{prefix}client: a line of its session lies outside its run [{cmd.t0}, {cmd.t1}]")


def server_of(data: CaseData, prefix: str, app: str | None) -> Outcome:
    """The GPU server unit whose journal a case counts is the app's own instance: the run's context template
    (`server_unit`) filled with the app's name and the UUID and XID that `<prefix>server-uuid` and `<prefix>server-xid`
    read for the app (collect's gpu.server()), and systemctl showed that unit"""
    template = data.json("context.json").get("server_unit")
    uuid, xid, unit = (data.cmd(f"{prefix}server-{name}") for name in ("uuid", "xid", "unit"))
    try:
        if uuid.argv != ["qvm-prefs", app, "uuid"] or uuid.rc != 0 or xid.argv != ["xl", "domid", app] \
                or not UUID.fullmatch(uuid.out.strip().lower()):
            raise ValueError("no UUID and XID read for the app")
        want = str(template).format(name=app, uuid=uuid.out.strip().lower(), xid=xid.out.strip() or "none")
    except (KeyError, IndexError, ValueError) as exc:
        return False, f"no unit of {app} from the context's server_unit {template!r}: {exc}"
    shown = dict(line.split("=", 1) for line in unit.out.splitlines() if "=" in line).get("Id")
    return unit.argv[-1:] == [want] and shown == want, f"server unit {unit.argv[-1:]} (Id {shown}), {app}'s is {want}"


def server_pid(data: CaseData, prefix: str, window: tuple[int, int]) -> int:
    """allgpu: the main process of the unit <prefix>server-unit names (server_of judges whose unit that is):
    <prefix>server-pid, `systemctl show -p MainPID <that unit>` in dom0, exit 0, taken within window, printing one
    process ID. An Intel run counts the i915 requests of that process."""
    unit = data.cmd(f"{prefix}server-unit").argv[-1:]
    c, want = data.cmd(f"{prefix}server-pid"), ["systemctl", "show", "-p", "MainPID", *unit]
    if c.argv != want or c.where != "dom0" or c.rc != 0:
        raise Unbound(f"{prefix}server-pid: {c.argv} on {c.where} exit {c.rc}, not {want} in dom0 with exit 0")
    pid = re.fullmatch(r"MainPID=([1-9]\d*)\n?", c.out)
    if pid is None:
        raise Unbound(f"{prefix}server-pid printed {c.out.strip()!r}, no main process")
    if c.t0 < window[0] or c.t1 > window[1] or c.t1 < c.t0:
        raise Unbound(f"{prefix}server-pid [{c.t0}, {c.t1}] was not taken within [{window[0]}, {window[1]}]")
    return int(pid[1])


def i915_requests(data: CaseData, prefix: str, window: tuple[int, int]) -> list[tuple[int, int | None, int]]:
    """allgpu: the i915 requests traced within a run's window (dom0 CLOCK_MONOTONIC) as (ns, tgid, engine class), from
    <prefix>i915-trace.txt (collectors/gpu.I915Trace): a tracefs snapshot that kept every event (ftrace.complete), traced
    on CLOCK_MONOTONIC (<prefix>i915-trace-clock.txt) with each event's process, and whose one begin and one end mark
    (I915_MARK) bracket the window. tracefs prints times rounded to the microsecond, so the window's ends are compared
    rounded the same way (ftrace.as_printed): rounding keeps every order, and an event less than 500 ns outside an end
    may count as inside it."""
    rel = f"{prefix}i915-trace.txt"
    clock = ftrace.selected_clock(data.text(trace_setting(rel, "clock")))
    if clock != I915_CLOCK:
        raise Unbound(f"{rel}: traced on clock {clock}, not {I915_CLOCK}, the clock of the records")
    text = data.text(rel)
    ftrace.complete(text, data.text(trace_stats(rel)), trace_stats(rel))
    marks, requests = ftrace.i915_requests(text)
    lo, hi = ftrace.as_printed(window[0]), ftrace.as_printed(window[1])
    begin, end = ([ns for ns, mark in marks if mark == f"{I915_MARK} {kind}"] for kind in ("begin", "end"))
    if len(begin) != 1 or len(end) != 1 or not begin[0] <= lo <= hi <= end[0]:
        raise Unbound(f"{rel}: its marks (begin {begin}, end {end}) do not bracket the run [{window[0]}, {window[1]}]")
    return [r for r in requests if lo <= r[0] <= hi]


def amdgpu_submissions(data: CaseData, prefix: str, window: tuple[int, int]) -> list[tuple[int, int | None, int]]:
    rel = f"{prefix}amdgpu-trace.txt"
    clock = ftrace.selected_clock(data.text(trace_setting(rel, "clock")))
    if clock != AMDGPU_CLOCK:
        raise Unbound(f"{rel}: traced on clock {clock}, not {AMDGPU_CLOCK}, the clock of the records")
    text = data.text(rel)
    ftrace.complete(text, data.text(trace_stats(rel)), trace_stats(rel))
    marks, subs = ftrace.amdgpu_submissions(text)
    lo, hi = ftrace.as_printed(window[0]), ftrace.as_printed(window[1])
    begin, end = ([ns for ns, mark in marks if mark == f"{AMDGPU_MARK} {kind}"] for kind in ("begin", "end"))
    if len(begin) != 1 or len(end) != 1 or not begin[0] <= lo <= hi <= end[0]:
        raise Unbound(f"{rel}: its marks (begin {begin}, end {end}) do not bracket the run [{window[0]}, {window[1]}]")
    return [s for s in subs if lo <= s[0] <= hi]


def server_record(data: CaseData, prefix: str, name: str, window: tuple[int, int], journal: str,
                  since: bool = False) -> Cmd:
    """A record of collect's gpu.server() or of the journal read after it (<prefix>server-xid, -uuid, -unit, -log)
    bound to its run (D2): taken within window (dom0 CLOCK_MONOTONIC); server-xid, -unit and -log exited 0, server-xid
    printed one domain ID, and server-log is `journalctl -o <journal>` of the InvocationID that <prefix>server-unit
    showed, read from a start time (`--since=@<seconds>.<microseconds>`) where `since` asks for one (S03, R6-A5).
    Which unit is the app's, and server-uuid's command and exit status, server_of judges."""
    c = data.cmd(f"{prefix}{name}")
    if name == "server-log":
        unit = data.cmd(f"{prefix}server-unit")
        invocation = dict(line.split("=", 1) for line in unit.out.splitlines() if "=" in line).get("InvocationID", "?")
        start = [c.argv[3] if len(c.argv) == 5 and SINCE.fullmatch(c.argv[3]) else "--since=@<s>.<us>"] if since else []
        want = ["journalctl", "-o", journal, *start, f"_SYSTEMD_INVOCATION_ID={invocation}"]
        if c.argv != want or c.where != "dom0":
            raise Unbound(f"{prefix}server-log: {c.argv} on {c.where}, not {want} in dom0")
    if name != "server-uuid" and c.rc != 0:
        raise Unbound(f"{prefix}{name}: {c.argv} exit {c.rc}")
    if name == "server-xid" and not c.out.strip().isdigit():
        raise Unbound(f"{prefix}server-xid printed {c.out.strip()!r}, no domain ID")
    if not window[0] <= c.t0 <= c.t1 <= window[1]:
        raise Unbound(f"{prefix}{name} [{c.t0}, {c.t1}] was not taken within [{window[0]}, {window[1]}]")
    return c


@dataclass
class Frame:
    identity: Outcome
    geometry: Outcome
    pixels: Outcome
    wrong_nonce: Outcome
    png: bytes
    crop: bytes
    capture: xwd.XwdImage
    window: x11.Window | None   # the client area, None when its geometry is unusable


def side_line(win: x11.Window, side: str, d: int) -> list[tuple[int, int]]:
    """The pixels of the line d pixels outside a client area on one side, along that side (corners excluded)"""
    x, y, w, h = win.abs_x, win.abs_y, win.width, win.height
    if side == "left":
        return [(x - 1 - d, yy) for yy in range(y, y + h)]
    if side == "right":
        return [(x + w + d, yy) for yy in range(y, y + h)]
    return [(xx, y + h + d) for xx in range(x, x + w)]


def off_colour(capture: xwd.XwdImage, pixels: list[tuple[int, int]], rgb: tuple[int, int, int]) -> list[tuple[int, int]]:
    """The pixels outside the capture or not of colour rgb"""
    return [(px, py) for px, py in pixels
            if not (0 <= px < capture.width and 0 <= py < capture.height) or capture.pixel(px, py) != rgb]


def hexes(colours) -> str:
    return " ".join(f"{r:02x}{g:02x}{b:02x}" for r, g, b in colours)


def frame_text(frame: dict[str, list[tuple[int, int, int]]]) -> str:
    return ", ".join(f"{side} {hexes(shades)}" for side, shades in frame.items())


def line_colours(capture: xwd.XwdImage, win: x11.Window, side: str, d: int) -> set[tuple[int, int, int]] | None:
    """The colours of side_line(win, side, d) in a capture; None when the line leaves the capture"""
    pixels = side_line(win, side, d)
    if not all(0 <= px < capture.width and 0 <= py < capture.height for px, py in pixels):
        return None
    return {capture.pixel(px, py) for px, py in pixels}


def frame_extents(props: dict[str, str | int]) -> dict[str, int] | None:
    """A window's _NET_FRAME_EXTENTS (the frame its window manager drew) per side; None unless xprop printed all four"""
    words = str(props.get("_NET_FRAME_EXTENTS", "")).split(", ")
    return dict(zip(EXTENT_SIDES, map(int, words))) if len(words) == 4 and all(w.isdigit() for w in words) else None


def label_shade(rgb: tuple[int, int, int], label: tuple[int, int, int]) -> bool:
    """Whether a colour is a shade of a label colour: in HSV, a hue within HUE_BOUND degrees of the label's and at least
    half its saturation. A label without hue (gray, black) has no shades."""
    (hue, sat, _), (label_hue, label_sat, _) = (colorsys.rgb_to_hsv(*(c / 255 for c in col)) for col in (rgb, label))
    turn = abs(hue - label_hue)
    return label_sat > 0 and sat >= label_sat / 2 and min(turn, 1 - turn) * 360 <= HUE_BOUND


def calibrate_frame(capture: xwd.XwdImage, win: x11.Window, extents: dict[str, int] | None,
                    label: tuple[int, int, int]) -> dict[str, list[tuple[int, int, int]]] | str:
    """PLAN.md A29: the frame that dom0's window manager drew around a calibration window, learned on each side of
    SIDES, to each of which the window's _NET_FRAME_EXTENTS must give a frame (R6-A6): per line of the frame, from the
    client area outward, its one colour (its shade). A reason instead when the window has no frame extents or no frame
    on one of those sides, a frame line is not of one colour, a side's shades show on the line beyond its frame (the
    desktop) or on the client area's own outermost line, or a side has no shade of the label colour (label_shade)"""
    if extents is None:
        return "the calibration window's xprop shows no _NET_FRAME_EXTENTS"
    frame = {}
    for side in SIDES:
        if not extents[side]:
            return f"the window manager gives the calibration window no frame on the {side} (_NET_FRAME_EXTENTS {extents})"
        edge, *lines, beyond = (line_colours(capture, win, side, d) for d in range(-1, extents[side] + 1))
        if None in (edge, beyond, *lines):
            return f"the {side} frame and the line beyond it do not fit in the capture"
        if any(len(colours) != 1 for colours in lines):
            return f"the {side} frame's lines have {[len(c) for c in lines]} colours, not one each"
        shades = [next(iter(colours)) for colours in lines]
        if beyond & set(shades):
            return f"the {side} frame's shades {hexes(shades)} show on the line beyond the frame (the desktop)"
        if edge & set(shades):
            return f"the {side} frame's shades {hexes(shades)} show on the client area's own outermost line"
        if not any(label_shade(shade, label) for shade in shades):
            return f"the {side} frame's shades {hexes(shades)} hold no shade of the label colour {hexes([label])}"
        frame[side] = shades
    return frame


def frame_mismatch(capture: xwd.XwdImage, win: x11.Window, frame: dict[str, list[tuple[int, int, int]]]) -> tuple[int, int]:
    """How many pixels of a calibrated frame around a client area are not their line's shade, of how many"""
    off = total = 0
    for side, shades in frame.items():
        for d, shade in enumerate(shades):
            pixels = side_line(win, side, d)
            off, total = off + len(off_colour(capture, pixels, shade)), total + len(pixels)
    return off, total


def frame(data: CaseData, prefix: str, i: int, app: str, label: str, guest_window: int, nonce: int) -> Frame:
    capture = xwd.parse(data.cmd(f"{prefix}capture-{i}").stdout)
    tree = x11.parse_tree(data.cmd(f"{prefix}tree-{i}").out)
    xprop_cmd = data.cmd(f"{prefix}xprop-{i}")
    props, wid = x11.parse_xprop(xprop_cmd.out), x11.xprop_window_id(xprop_cmd.argv)
    colour = x11.LABEL_COLOURS.get(label)
    # R6-A6: the cropped window's class, in tree-<i> and xprop-<i>, is the one qubes-guid gives the app's client window
    win, qube_class = tree.get(wid), f"{app}:{CLIENT}"
    tree_class, prop_class = (win.cls if win else None), x11.wm_class(xprop_cmd.out)
    identity = (props.get("_QUBES_VMNAME") == app and props.get("WM_NAME") in (f"[{app}] {CLIENT}", CLIENT)
                and props.get("_QUBES_VMWINDOWID") == guest_window and colour is not None
                and props.get("_QUBES_LABEL_COLOR") == colour
                and tree_class == f'"{qube_class}" "{qube_class}"' and prop_class == (qube_class, qube_class),
                f"{prefix}capture-{i}: window {wid:#x} name {props.get('WM_NAME')!r} vm {props.get('_QUBES_VMNAME')!r} "
                f"guest window {props.get('_QUBES_VMWINDOWID')!r} vs {guest_window:#x}, label colour "
                f"{props.get('_QUBES_LABEL_COLOR')!r} vs {label}={colour!r}, class {prop_class} and in the tree "
                f"{tree_class} vs {qube_class!r}")
    inside = win is not None and win.abs_x >= 1 and win.abs_y >= 0 and win.abs_x + win.width + 1 <= capture.width \
        and win.abs_y + win.height + 1 <= capture.height
    geometry = (win is not None and (win.width, win.height) == (images.WIDTH, images.HEIGHT) and inside,
                f"{prefix}capture-{i}: window {wid:#x} " + (f"{win.width}x{win.height}+{win.abs_x}+{win.abs_y}" if win else "not in the tree"))
    if not geometry[0]:
        miss = (False, "window geometry unusable")
        return Frame(identity, geometry, miss, miss, b"", b"", capture, None)
    crop = capture.crop(win.abs_x, win.abs_y, images.WIDTH, images.HEIGHT)
    wrong = images.count_rgb_diff(crop, images.nonce_image(nonce))
    control = images.count_rgb_diff(crop, images.nonce_image(nonce ^ WRONG_NONCE_XOR))
    return Frame(identity, geometry,
                 (wrong == 0, f"{prefix}capture-{i}: {wrong} of 32768 pixels differ from nonce {nonce}"),
                 (control > 0, f"{prefix}capture-{i}: {control} of 32768 pixels differ from the wrong nonce"),
                 images.png(capture.width, capture.height, capture.rgb), crop, capture, win)
