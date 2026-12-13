"""Negative sets of the desktop cases. Each is a copy of its positive twin with exactly one file
changed or removed (casedir.make_negative checks that). A negative that changes a session's events
changes only its .session.tsv, the event list with stream and time; the .stdout/.stderr copies keep the
twin's bytes.
"""
import base64
import gzip
from pathlib import Path

from casedir import make_negative
from d_common import GUEST_KERNEL, NONCE_S04, S, edit_json, read_maybe_gz, write_gz
import d_formats as fmt
import d_s11
import gzipped

XWD_PIXELS = 107 + 256 * 12  # header with "xwdump\0", then 256 colour entries
ROOT_W = 400
#: the round-2 item negatives copy these sets, which round 1's verifier can judge too
NO_OPTION, ONE_RENDER_FD, RED_BASELINE = "stock-without-unrestricted", "single-render-fd", "baseline-red"


def replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    if text.count(old) != 1:
        raise SystemExit(f"{path}: expected exactly one {old!r}, found {text.count(old)}")
    path.write_text(text.replace(old, new))


def drop_lines(path: Path, keep) -> None:
    lines = path.read_text().splitlines(keepends=True)
    kept = [line for line in lines if keep(line)]
    if len(kept) == len(lines):
        raise SystemExit(f"{path}: no line removed")
    path.write_text("".join(kept))


def set_xwd_pixel(path: Path, x: int, y: int, rgb: tuple[int, int, int]) -> None:
    raw = bytearray(read_maybe_gz(path))
    i = XWD_PIXELS + (y * ROOT_W + x) * 4
    raw[i:i + 3] = bytes((rgb[2], rgb[1], rgb[0]))
    write_gz(path, bytes(raw))


def change_readback(path: Path, change) -> None:
    lines = path.read_text().splitlines(keepends=True)
    prefix = "SMOKE readback_rgba_gz_b64="
    index = next(i for i, line in enumerate(lines) if line.startswith(prefix))
    rgba = bytearray(gzip.decompress(base64.b64decode(lines[index][len(prefix):].strip())))
    change(rgba)
    lines[index] = prefix + base64.b64encode(gzipped.compress(bytes(rgba))).decode() + "\n"
    path.write_text("".join(lines))


def session_time(path: Path, text: str) -> int:
    return next(int(line.split("\t")[0]) for line in path.read_text().splitlines() if line.split("\t")[2] == text)


def no_left_band(d: Path) -> None:
    """One pixel off the label colour in each of the three label columns left of the calibration window (x 96)"""
    for x in (93, 94, 95):
        set_xwd_pixel(d / "private/calibration/capture-1.stdout.gz", x, 84 + 10, (0x75, 0x50, 0x7C))


def add_kernel_option(path: Path, option: str) -> None:
    """Append an option to a one-line /proc/cmdline, where kernelopts would put it"""
    text = path.read_text()
    if text.count("\n") != 1 or not text.endswith("\n"):
        raise SystemExit(f"{path}: not a one-line /proc/cmdline")
    path.write_text(text[:-1] + " " + option + "\n")


def equal_nonces(d: Path) -> None:
    first, second = NONCE_S04

    def change(record: dict) -> None:
        old = f"vk-nonce-present {first} {second}"
        if not record["argv"][-1].endswith(old):
            raise SystemExit(f"client argv does not end with {old!r}")
        record["argv"][-1] = record["argv"][-1][:-len(old)] + f"vk-nonce-present {first} {first}"
    edit_json(d / "private/client.cmd.json", change)


def flip(byte_index: int):
    def change(rgba: bytearray) -> None:
        rgba[byte_index] ^= 0x01
    return change


def stale_capture(d: Path) -> None:
    presented = session_time(d / "private/client.session.tsv", "PRESENTED nonce=2718281828")

    def change(record: dict) -> None:
        shift = record["t0_mono_ns"] - (presented - 200_000_000)
        record["t0_mono_ns"] -= shift
        record["t0_real_ns"] -= shift
    edit_json(d / "private/capture-1.cmd.json", change)


def s12_new_failure(d: Path) -> None:
    path = d / "private/final/kvm-harness-negative.stdout"
    replace_once(path, "ok   native evidence fetched\n", "FAIL native evidence fetched\n")
    replace_once(path, "0 failure(s)\n", "1 failure(s)\n")


def drop_argv(path: Path, *values: str) -> None:
    def change(record: dict) -> None:
        if any(record["argv"].count(v) != 1 for v in values):
            raise SystemExit(f"{path}: argv does not hold each of {values} once")
        record["argv"] = [a for a in record["argv"] if a not in values]
    edit_json(path, change)


def set_rc(path: Path, rc: int) -> None:
    def change(record: dict) -> None:
        record["rc"] = rc
    edit_json(path, change)


def s11_frontend_row(peer: int) -> str:
    """gpu-a's frontend's connection to its renderer, in its own namespace's ss table, with the given peer inode"""
    return d_s11.ss_row("u_str", "ESTAB", "*", d_s11.base_inode("gpu-a") + 83, peer, d_s11.owner("gpu-a", "frontend", 7))


def s11_renderer_accepted(peer: int) -> str:
    """gpu-a's renderer's accepted connection, in its own namespace's ss table, with the given peer inode"""
    return d_s11.ss_row("u_str", "ESTAB", d_s11.socket_path(d_s11.XID["gpu-a"]), d_s11.base_inode("gpu-a") + 84, peer,
                        d_s11.owner("gpu-a", "renderer", 8))


def s11_xenstore_stream(peer: int) -> str:
    """gpu-a's frontend's XenStore stream, in dom0's init namespace (its launcher made it), with the given peer"""
    b = d_s11.base_inode("gpu-a")
    return d_s11.ss_row("u_str", "ESTAB", "*", b + 72, peer, d_s11.owner("gpu-a", "frontend", 6))


def s11_renderer_socket(inode: int):
    """gpu-a's renderer (basic: its descriptors end at 9) also holds the socket with that inode, as fd 10"""
    return lambda d: add_line(d / "private/gpu-a/fds-0.stdout",
                              f"lrwx------ 1 qubes-virtgpu-host-12 qubes-virtgpu 64 Dec  9 07:50 10 -> socket:[{inode}]\n")


def add_line(path: Path, line: str) -> None:
    path.write_text(path.read_text() + line)


def pvh_config_new_failure(d: Path) -> None:
    path = d / "private/final/pvh-config-verify.stdout"
    replace_once(path, "PASS core-admin-black: process exit: got 0, expected 0\n",
                 "FAIL core-admin-black: process exit: got 1, expected 0\n")
    replace_once(path, "\n6 check(s) failed\n", "\n7 check(s) failed\n")



def nonce_of(path: Path) -> bytes:
    """R6-A5: a console's first line, the LEND_QA_RUN nonce line that collect's command echoed first"""
    return path.read_bytes().split(b"\n", 1)[0] + b"\n"


def body_of(path: Path) -> bytes:
    """a console without its nonce line"""
    return path.read_bytes().split(b"\n", 1)[1]


def keep_nonce(path: Path) -> None:
    """a console that holds only its nonce line: collect ran the command, which printed nothing else"""
    path.write_bytes(nonce_of(path))


NEGATIVES = [  # case, defect, description, must_fail, mutate(dir)
    ("S01", "stock-open-succeeded", "the stock boot's lending OPEN succeeded", ["stock-open-unavailable"],
     lambda d: replace_once(d / "private/stock/probe.session.tsv", "result=error errno=ENOTTY", "result=ok fd=4")),
    ("S01", "stock-has-window", "stock/probe-window-xenstore.stdout lists the probe qube's virtio GPU backend with "
     "shm_base/shm_size: the stock stage already ran the candidate's libxl", ["stage-window"],
     lambda d: (d / "private/stock/probe-window-xenstore.stdout").write_text(
         fmt.xenstore_ls(fmt.dom0_backends([1, 2, 3, 7], 7)))),
    ("S01", "candidate-open-nominal", "candidate/probe.session.tsv: the OPEN named 256 frames, not the probe qube's "
     "window of 262144", ["stage-window"],
     lambda d: (replace_once(d / "private/candidate/probe.session.tsv", "open 7 0x140000 262144", "open 7 0x140000 256"),
                replace_once(d / "private/candidate/probe.session.tsv", "nr=262144 result=ok", "nr=256 result=ok"))),
    ("S01", "gpu-vfio", "candidate dom0 has 1002:13c0 bound to vfio-pci, not amdgpu", ["amd-gpu-amdgpu"],
     lambda d: replace_once(d / "private/candidate/lspci.stdout", "\tKernel driver in use: amdgpu\n",
                            "\tKernel driver in use: vfio-pci\n")),
    ("S02", "disp-copy-device", "the DispVM with a copied value got a virtio GPU", ["disp-copy-no-device"],
     lambda d: replace_once(d / "private/disp-copy/inventory.stdout", "virtio GPU devices: 0\n",
                            "virtio GPU devices: 1\nvirtio device: virtio0; driver: virtio_gpu; "
                            "render node: /dev/dri/renderD128\n")),
    ("S02", "app-no-filter-unit", "the app's XenStore filter unit is not listed, only its server and frontend",
     ["app-units-automatic"],
     lambda d: drop_lines(d / "private/app/units.stdout", lambda line: "qubes-virtgpu-xenstore@" not in line)),
    ("S02", "added-privcmd-option", "the app qube's kernel command line has lockdown=none; the stock control's has not",
     ["no-added-privcmd-relaxation"], lambda d: add_kernel_option(d / "private/app/cmdline.stdout", "lockdown=none")),
    ("S02", "privcmd-option-value", "the app qube sets xen_privcmd.unrestricted=0 where the stock control has the bare option",
     ["no-added-privcmd-relaxation"],
     lambda d: replace_once(d / "private/app/cmdline.stdout", "xen_privcmd.unrestricted ", "xen_privcmd.unrestricted=0 ")),
    ("S02", "stock-guest-kernel", "the stock control runs the guest bundle's kernel, not Qubes' default VM kernel",
     ["no-added-privcmd-relaxation"], lambda d: (d / "private/stock/kernel.stdout").write_text(GUEST_KERNEL + "\n")),
    ("S02", "missing-lockdown", "the stock control's kernel command line has lockdown=integrity; no subject's has it",
     ["no-added-privcmd-relaxation"], lambda d: add_kernel_option(d / "private/stock/cmdline.stdout", "lockdown=integrity")),
    ("S02", "cmdline-from-prefs", "the app qube's cmdline record ran qvm-prefs gpu-a kernelopts in dom0 (the configured "
     "options, not the running kernel's /proc/cmdline); its output is unchanged", ["no-added-privcmd-relaxation"],
     lambda d: edit_json(d / "private/app/cmdline.cmd.json",
                         lambda r: r.update(argv=["qvm-prefs", "gpu-a", "kernelopts"], where="dom0"))),
    ("S02", "sockets-one-tree", "the control's socket search left out the XenStore filter's socket tree",
     ["control-no-sockets"], lambda d: drop_argv(d / "private/control/sockets.cmd.json", "/run/qubes-virtgpu-xs/13")),
    ("S02", "units-two-names", "the control's unit listing did not ask for its XenStore filter unit",
     ["control-no-units"], lambda d: drop_argv(d / "private/control/units.cmd.json", "qubes-virtgpu-xenstore@13.service")),
    ("S03", "wrong-alpha", "one alpha byte of the exported readback is 0xfe", ["readback-pixels", "native-verdict"],
     lambda d: change_readback(d / "private/native/console.stdout", flip(3))),
    ("S03", "wrong-pixel", "one green byte of the exported readback differs; the guest's printed hashes do not",
     ["readback-pixels", "native-verdict"],
     lambda d: change_readback(d / "private/native/console.stdout", flip((100 * 256 + 200) * 4 + 1))),
    ("S03", "missing-submission", "the native server log has one accepted submission", ["host-submissions", "native-verdict"],
     lambda d: drop_lines(d / "private/native/server-log.stdout",
                          lambda line: not any(f"seqno={{v={v} " in line for v in (58, 61, 62)))),
    ("S03", "added-privcmd-option", "the native qube's kernel command line has xen_privcmd.dm_op_buf_max_size=1048576; "
     "the stock control's has not", ["no-added-privcmd-relaxation"],
     lambda d: add_kernel_option(d / "private/native/cmdline.stdout", "xen_privcmd.dm_op_buf_max_size=1048576"), NO_OPTION),
    ("S03", "hyphen-unrestricted", "the native qube's kernel command line has xen-privcmd.unrestricted=1 (hyphen); "
     "the stock control's has no such option", ["no-added-privcmd-relaxation"],
     lambda d: add_kernel_option(d / "private/native/cmdline.stdout", "xen-privcmd.unrestricted=1"), NO_OPTION),
    ("S03", "sysfs-unrestricted", "the native qube's xen_privcmd exposes unrestricted=Y in sysfs; the stock kernel has no such file",
     ["no-added-privcmd-relaxation"],
     lambda d: add_line(d / "private/native/privcmd-params.stdout", "/sys/module/xen_privcmd/parameters/unrestricted:Y\n")),
    ("S03", "privcmd-param-value", "the native qube's xen_privcmd has dm_op_buf_max_size 1048576, the stock control's 4096",
     ["no-added-privcmd-relaxation"],
     lambda d: replace_once(d / "private/native/privcmd-params.stdout", "dm_op_buf_max_size:4096\n", "dm_op_buf_max_size:1048576\n")),
    ("S03", "missing-privcmd-option", "the native qube's kernel command line lacks xen_privcmd.unrestricted, which the "
     "stock control's has", ["no-added-privcmd-relaxation"],
     lambda d: replace_once(d / "private/native/cmdline.stdout", " xen_privcmd.unrestricted ", " ")),
    ("S03", "stock-cmdline-other-qube", "the stock control's /proc/cmdline was read in gpu-a, not in stock-a, whose kernel "
     "was checked", ["no-added-privcmd-relaxation"],
     lambda d: edit_json(d / "private/stock/cmdline.cmd.json",
                         lambda r: r.update(argv=["qvm-run", "-p", "--no-gui", "gpu-a", "cat /proc/cmdline"], where="vm:gpu-a"))),
    ("S03", "no-window-not-booted", "the no-window control's console is empty: the control never ran",
     ["no-window-control-rejected"], lambda d: keep_nonce(d / "private/no-window/console.stdout"), NO_OPTION),
    ("S03", "no-window-unfinished", "the no-window control's console has no SMOKE_DONE line: its workload did not finish",
     ["no-window-control-rejected"],
     lambda d: drop_lines(d / "private/no-window/console.stdout", lambda line: line != "SMOKE_DONE mode=native\n")),
    ("S03", "no-window-has-window", "the no-window control's guest reports a host-visible region", ["no-window-control-rejected"],
     lambda d: replace_once(d / "private/no-window/console.stdout", "PROBE param HOST_VISIBLE=0 (required)\n",
                            "PROBE param HOST_VISIBLE=1 (required)\n")),
    ("S03", "software-wrong-readback", "one byte of the software control's read-back differs: its pixels do not match",
     ["software-control-rejected"], lambda d: change_readback(d / "private/software/console.stdout", flip(1))),
    ("S03", "software-was-hardware", "the software control ran on radeonsi; verify_native.py, which judges a control "
     "without its server log, rejected it only for the missing host submissions", ["software-control-rejected"],
     lambda d: (d / "private/software/console.stdout").write_bytes(
         nonce_of(d / "private/software/console.stdout") + body_of(d / "private/native/console.stdout"))),
    ("S04", "wrong-pixel", "one pixel of capture-1's client area differs", ["desktop-pixels"],
     lambda d: set_xwd_pixel(d / "private/capture-1.stdout.gz", 72 + 100, 60 + 50, (0, 0, 0))),
    ("S04", "software-icd", "the client's DRIVER line reports lavapipe (VK_DRIVER_ID_MESA_LLVMPIPE)",
     ["client-native-radv"],
     lambda d: replace_once(d / "private/client.session.tsv", 'DRIVER id=3 name="radv" info="Mesa 26.2.8" conformance=1.4.5.3',
                            'DRIVER id=13 name="llvmpipe" info="Mesa 26.2.8 (LLVM 22.1.8)" conformance=1.3.1.1')),
    ("S04", "stale-screenshot", "capture-1 started before the PRESENTED line of its nonce", ["capture-after-present"],
     stale_capture),
    ("S04", "window-incarnation", "xprop-1's _QUBES_VMWINDOWID is not the client's WINDOW id", ["window-identity"],
     lambda d: replace_once(d / "private/xprop-1.stdout", "window id # 0x1600000", "window id # 0x1600006")),
    ("S04", "border-colour", "one pixel of the ring left of capture-1's client area is not the label colour",
     ["label-border"], lambda d: set_xwd_pixel(d / "private/capture-1.stdout.gz", 71, 124, (0x75, 0x50, 0x7C))),
    ("S04", "missing-submission", "no accepted submission between capture-1 and capture-2", ["new-submissions-per-marker"],
     lambda d: drop_lines(d / "private/server-log.stdout",
                          lambda line: "seqno={v=14 " not in line and "seqno={v=15 " not in line)),
    ("S04", "equal-nonces", "the client's argv lists the first nonce twice", ["distinct-nonces"], equal_nonces),
    ("S04", "repeated-nonce", "the client's second PRESENTED line prints the first nonce again", ["presented-in-order"],
     lambda d: replace_once(d / "private/client.session.tsv", f"\tout\tPRESENTED nonce={NONCE_S04[1]}\n",
                            f"\tout\tPRESENTED nonce={NONCE_S04[0]}\n")),
    ("S04", "stale-capture", "capture-2 is byte-identical to capture-1: the window still shows the first marker",
     ["content-changed"],
     lambda d: (d / "private/capture-2.stdout.gz").write_bytes((d / "private/capture-1.stdout.gz").read_bytes())),
    ("S04", "calibration-missing", "the border calibration has no capture", ["border-calibration", "label-border"],
     lambda d: (d / "private/calibration/capture-1.stdout.gz").unlink()),
    ("S04", "calibration-after-run", "the border calibration's capture ended after the run's client started (all its "
     "times 600 s later)", ["border-calibration", "label-border"],
     lambda d: edit_json(d / "private/calibration/capture-1.cmd.json",
                         lambda r: r.update({k: v + 600 * S for k, v in r.items() if k.endswith("_ns")}))),
    ("S04", "calibration-other-label", "the calibration window's xprop shows label blue, not the run's purple",
     ["border-calibration", "label-border"],
     lambda d: replace_once(d / "private/calibration/xprop-1.stdout", "_QUBES_LABEL(CARDINAL) = 7\n_QUBES_LABEL_COLOR(CARDINAL) = 7688315\n",
                            "_QUBES_LABEL(CARDINAL) = 6\n_QUBES_LABEL_COLOR(CARDINAL) = 3433892\n")),
    ("S04", "calibration-no-left-band", "on the calibration capture, each of the three label columns left of the client "
     "area has one pixel of another colour", ["border-calibration", "label-border"], no_left_band),
    ("S04", "border-outer-band", "one pixel of capture-1's left label band, 3 pixels from the client area, is not the "
     "label colour: inside the calibrated band, outside round 3's 1-pixel ring", ["label-border"],
     lambda d: set_xwd_pixel(d / "private/capture-1.stdout.gz", 72 - 3, 124, (0x75, 0x50, 0x7C))),
    ("S11", "capeff", "gpu-a's renderer has CAP_SYS_ADMIN in CapEff", ["sandbox-capeff"],
     lambda d: [replace_once(d / "private/gpu-a/status-0.stdout", f"{cap}:\t0000000000000000\n",
                             f"{cap}:\t0000000000200000\n") for cap in ("CapPrm", "CapEff")]),
    ("S11", "stale-socket", "connecting to the killed renderer's socket succeeded", ["stale-socket-rejected"],
     lambda d: replace_once(d / "private/stale-connect.stdout", "result=error errno=ENOENT", "result=ok")),
    ("S11", "filter-capeff", "gpu-a's XenStore filter has CAP_SYS_ADMIN in CapEff", ["sandbox-capeff"],
     lambda d: [replace_once(d / "private/gpu-a/status-1.stdout", f"{cap}:\t0000000000000000\n",
                             f"{cap}:\t0000000000200000\n") for cap in ("CapPrm", "CapEff")], ONE_RENDER_FD),
    ("S11", "extra-dri-node", "gpu-a's renderer also holds /dev/dri/card0", ["sandbox-fds"],
     lambda d: add_line(d / "private/gpu-a/fds-0.stdout",
                        "lrwx------ 1 qubes-virtgpu-host-12 qubes-virtgpu 64 Dec  9 07:50 9 -> /dev/dri/card0\n"), ONE_RENDER_FD),
    ("S11", "frontend-xenbus", "gpu-a's frontend holds dom0's /dev/xen/xenbus instead of its filter connection", ["sandbox-fds"],
     lambda d: replace_once(d / "private/gpu-a/fds-2.stdout", " 6 -> socket:[53617]\n", " 6 -> /dev/xen/xenbus\n"),
     ONE_RENDER_FD),
    ("S11", "sibling-properties", "sibling-probe ran without the renderer's TemporaryFileSystem=/run", ["sibling-properties"],
     lambda d: drop_argv(d / "private/sibling-probe.cmd.json", "--property=TemporaryFileSystem=/run"), ONE_RENDER_FD),
    ("S11", "no-filter-unit", "gpu-a lists only its server and frontend units, no XenStore filter", ["services-per-app"],
     lambda d: drop_lines(d / "private/gpu-a/units.stdout", lambda line: "qubes-virtgpu-xenstore@" not in line), ONE_RENDER_FD),
    ("S11", "final-sockets-one-tree", "the final socket search left out both XenStore filter socket trees", ["clean-after-stop"],
     lambda d: drop_argv(d / "private/final-sockets.cmd.json", "/run/qubes-virtgpu-xs/12", "/run/qubes-virtgpu-xs/21"),
     ONE_RENDER_FD),
    ("S11", "xenstored-socket", "gpu-a's frontend's XenStore stream is connected to xenstored's socket, not its filter's",
     ["sandbox-sockets-dom0"],
     lambda d: replace_once(d / "private/unix-init.stdout", s11_xenstore_stream(d_s11.base_inode("gpu-a") + 73),
                            s11_xenstore_stream(d_s11.XENSTORED_ACCEPTED))),
    ("S11", "other-qube-socket", "gpu-a's frontend is connected to gpu-b's renderer socket", ["sandbox-sockets-dom0"],
     lambda d: replace_once(d / "private/gpu-a/unix-2.stdout", s11_frontend_row(d_s11.base_inode("gpu-a") + 84),
                            s11_frontend_row(d_s11.base_inode("gpu-b") + 84))),
    ("S11", "journal-stdout-fd", "gpu-a's renderer also holds its journald stdout stream as fd 10, a copy of fd 1",
     ["sandbox-sockets-stdout-fds"], s11_renderer_socket(d_s11.journal_client("gpu-a", "renderer"))),
    ("S11", "stdio-own-tree", "gpu-a's frontend's fd 1 is its connection to its renderer's socket, not journald's stream",
     ["sandbox-sockets-stdio"],
     lambda d: replace_once(d / "private/gpu-a/fds-2.stdout", f" 1 -> socket:[{d_s11.journal_client('gpu-a', 'frontend')}]\n",
                            f" 1 -> socket:[{d_s11.base_inode('gpu-a') + 83}]\n")),
    ("S11", "journal-native", "gpu-a's renderer holds a socket connected to journald's native socket",
     ["sandbox-sockets-journal-native"], s11_renderer_socket(d_s11.NATIVE_CLIENT)),
    ("S11", "dev-log", "gpu-a's renderer holds a socket connected to /dev/log (journald's dev-log)",
     ["sandbox-sockets-journal-native"], s11_renderer_socket(d_s11.DEVLOG_CLIENT)),
    ("S11", "qubesd-socket", "gpu-a's renderer holds a connection to qubesd.sock", ["sandbox-sockets-dom0"],
     s11_renderer_socket(d_s11.QUBESD_CLIENT)),
    ("S11", "inet-socket", "gpu-a's renderer holds a loopback UDP socket", ["sandbox-sockets-inet"],
     s11_renderer_socket(d_s11.INET_SPARE)),
    ("S11", "socket-unlisted", "gpu-a's frontend holds a socket (a netlink one, say) that no unix listing has",
     ["sandbox-sockets"],
     lambda d: replace_once(d / "private/gpu-a/fds-2.stdout", f" 7 -> socket:[{d_s11.base_inode('gpu-a') + 83}]\n",
                            " 7 -> socket:[99991]\n")),
    ("S11", "peer-unlisted", "the peer of gpu-a's renderer's accepted socket is in no recorded namespace",
     ["sandbox-sockets"],
     lambda d: replace_once(d / "private/gpu-a/unix-0.stdout", s11_renderer_accepted(d_s11.base_inode("gpu-a") + 83),
                            s11_renderer_accepted(99992))),
    ("S11", "unix-table-failed", "listing the unix sockets of gpu-a's filter's namespace exited 1", ["sandbox-sockets"],
     lambda d: set_rc(d / "private/gpu-a/unix-1.cmd.json", 1)),
    ("S11", "fds-rc", "listing gpu-a's filter's descriptors exited 2", ["sandbox-fds"],
     lambda d: set_rc(d / "private/gpu-a/fds-1.cmd.json", 2)),
    ("S11", "fds-empty", "listing gpu-a's filter's descriptors printed nothing", ["sandbox-fds"],
     lambda d: (d / "private/gpu-a/fds-1.stdout").write_text("")),
    ("S11", "render-node-intel", "the render node's PCI vendor is Intel (0x8086), not AMD", ["render-node-amd"],
     lambda d: replace_once(d / "private/render-vendor.stdout", "0x1002\n", "0x8086\n")),
    ("S12", "new-failure", "kvm-harness-negative, green in baseline, has a failed check in final", ["no-new-failures"],
     s12_new_failure),
    ("S12", "required-red-in-both", "kvm-harness-negative fails the same check in final as in baseline", ["required-green"],
     s12_new_failure, RED_BASELINE),
    ("S12", "replay-empty", "the final xen-native-replay printed nothing and exited 0", ["required-green"],
     lambda d: (d / "private/final/xen-native-replay.stdout").write_text("")),
    ("S12", "pvh-config-extra-failure", "pvh-config fails a seventh check in final, not one of the six historical ones",
     ["required-green", "no-new-failures"], pvh_config_new_failure),
    ("S12", "missing-final", "the final stage has no command record of render-vtest", ["items-complete"],
     lambda d: (d / "private/final/render-vtest.cmd.json").unlink()),
]


def build(fixtures: Path) -> list[Path]:
    return [make_negative(fixtures, case, twin[0] if twin else "basic", defect, description, must_fail, mutate)
            for case, defect, description, must_fail, mutate, *twin in NEGATIVES]
