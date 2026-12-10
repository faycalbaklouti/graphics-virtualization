#!/usr/bin/env python3
"""One-off cross-check of fixtures/gen/d_xwd.py and d_desktop.py against real X tools.

Runs in localhost/lending-qa-xvfb (Fedora 44: Xvfb, xwd, xwininfo, xprop, python3-xlib) without
network, with fixtures/gen at /gen, a vk-nonce-present --expect image at /in/nonce.ppm and an
output directory at /out. It draws d_desktop's background, a label-coloured frame window and a
client window holding the nonce image into a 400x300x24 Xvfb, then
  1. compares the real `xwd -root -silent` file with d_xwd.xwd(d_desktop.compose(...)) byte for
     byte, except the pad byte of the 256 colour entries, which xwd leaves uninitialised,
  2. decodes the real file on its own (header fields, colour masks, LSBFirst 32-bit pixels) and
     compares the client crop with the PPM's pixels,
  3. saves `xwininfo -root -tree` and `xprop -id <client>` as format samples.
Exit status 0 only if 1 and 2 hold.
"""
import json
import os
import struct
import subprocess
import sys

sys.path.insert(0, "/gen")
import d_desktop  # noqa: E402
import d_xwd  # noqa: E402
from Xlib import X, Xatom, display  # noqa: E402

CLIENT_X, CLIENT_Y, LABEL, VMNAME, VMWINDOWID = 72, 60, "purple", "gpu-a", 0x01600000
ROWS_PER_REQUEST = 32


def start_xvfb():
    """Start Xvfb and return it with its display name once it accepts connections"""
    ready_r, ready_w = os.pipe()
    proc = subprocess.Popen(["Xvfb", "-displayfd", str(ready_w), "-screen", "0", "400x300x24",
                             "-nolisten", "tcp"], pass_fds=(ready_w,))
    os.close(ready_w)
    number = b""
    while not number.endswith(b"\n"):
        chunk = os.read(ready_r, 16)
        if not chunk:
            sys.exit("Xvfb exited before it was ready")
        number += chunk
    os.close(ready_r)
    return proc, ":" + number.decode().strip()


def pixmap(root, width, height, rgb):
    """A depth-24 pixmap holding RGB bytes, sent as LSBFirst 32-bit ZPixmap rows"""
    pm = root.create_pixmap(width, height, 24)
    gc = pm.create_gc()
    data = bytearray(width * height * 4)
    data[0::4], data[1::4], data[2::4] = rgb[2::3], rgb[1::3], rgb[0::3]
    for y in range(0, height, ROWS_PER_REQUEST):
        n = min(ROWS_PER_REQUEST, height - y)
        pm.put_image(gc, 0, y, width, n, X.ZPixmap, 24, 0, bytes(data[y * width * 4:(y + n) * width * 4]))
    gc.free()
    return pm


def decode_xwd(data):
    """Header fields, window name and RGB pixels of an XWD file, decoded independently of d_xwd"""
    names = ("header_size file_version pixmap_format pixmap_depth pixmap_width pixmap_height "
             "xoffset byte_order bitmap_unit bitmap_bit_order bitmap_pad bits_per_pixel "
             "bytes_per_line visual_class red_mask green_mask blue_mask bits_per_rgb "
             "colormap_entries ncolors window_width window_height window_x window_y "
             "window_bdrwidth").split()
    h = dict(zip(names, struct.unpack(">25I", data[:100])))
    name = data[100:h["header_size"]]
    offset = h["header_size"] + 12 * h["ncolors"]
    colours = [struct.unpack(">IHHHBB", data[h["header_size"] + 12 * i:h["header_size"] + 12 * i + 12])
               for i in (0, 1, 255)]
    rgb = bytearray()
    for y in range(h["pixmap_height"]):
        row = data[offset + y * h["bytes_per_line"]:offset + (y + 1) * h["bytes_per_line"]]
        for x in range(h["pixmap_width"]):
            v = int.from_bytes(row[4 * x:4 * x + 4], "little" if h["byte_order"] == 0 else "big")
            for mask in (h["red_mask"], h["green_mask"], h["blue_mask"]):
                rgb.append((v & mask) >> ((mask & -mask).bit_length() - 1))
    return h, name, colours, bytes(rgb), len(data) - offset


def main():
    nonce_rgb = d_desktop.ppm_pixels(open("/in/nonce.ppm", "rb").read())
    proc, name = start_xvfb()
    try:
        dpy = display.Display(name)
        root = dpy.screen().root
        root.change_attributes(background_pixmap=pixmap(root, 400, 300, d_desktop.background_rgb()))
        root.clear_area(0, 0, 0, 0)
        fx, fy, fw, fh = d_desktop.frame_geometry(CLIENT_X, CLIENT_Y)
        frame = root.create_window(fx, fy, fw, fh, 0, 24, X.InputOutput, X.CopyFromParent,
                                   background_pixmap=pixmap(root, fw, fh, d_desktop.frame_rgb(LABEL)),
                                   override_redirect=1)
        client = frame.create_window(d_desktop.BORDER, d_desktop.TITLE, 256, 128, 0, 24, X.InputOutput,
                                     X.CopyFromParent, background_pixmap=pixmap(root, 256, 128, nonce_rgb))
        atom = dpy.intern_atom
        title = f"[{VMNAME}] vk-nonce-present".encode()
        wm_class = f"{VMNAME}:vk-nonce-present".encode()
        hints = [0] * 18
        hints[0] = 1 << 3 | 1 << 4 | 1 << 5
        hints[3] = hints[5] = hints[7] = 256
        hints[4] = hints[6] = hints[8] = 128
        for prop, kind, fmt, data in (
                (atom("_QUBES_VMWINDOWID"), Xatom.WINDOW, 32, [VMWINDOWID]),
                (atom("_QUBES_LABEL_COLOR"), Xatom.CARDINAL, 32, [d_desktop.LABEL_RGB[LABEL]]),
                (atom("_QUBES_LABEL"), Xatom.CARDINAL, 32, [d_desktop.LABEL_INDEX[LABEL]]),
                (atom("_QUBES_VMNAME"), Xatom.STRING, 8, VMNAME.encode()),
                (Xatom.WM_CLASS, Xatom.STRING, 8, wm_class + b"\0" + wm_class + b"\0"),
                (Xatom.WM_NORMAL_HINTS, Xatom.WM_SIZE_HINTS, 32, hints),
                (Xatom.WM_NAME, atom("UTF8_STRING"), 8, title),
                (Xatom.WM_ICON_NAME, atom("UTF8_STRING"), 8, title),
                (atom("_NET_WM_NAME"), atom("UTF8_STRING"), 8, title),
                (atom("WM_STATE"), atom("WM_STATE"), 32, [1, 0]),
                (atom("_NET_WM_DESKTOP"), Xatom.CARDINAL, 32, [0]),
                (atom("_NET_FRAME_EXTENTS"), Xatom.CARDINAL, 32, [3, 3, 20, 3])):
            client.change_property(prop, kind, fmt, data)
        frame.map()
        client.map()
        dpy.sync()
        real = subprocess.run(["xwd", "-root", "-silent", "-display", name], capture_output=True,
                              check=True).stdout
        tree = subprocess.run(["xwininfo", "-root", "-tree", "-display", name], capture_output=True,
                              text=True, check=True).stdout
        props = subprocess.run(["xprop", "-display", name, "-id", f"0x{client.id:x}"],
                               capture_output=True, text=True, check=True).stdout
        visual = subprocess.run(["xdpyinfo", "-display", name], capture_output=True, text=True,
                                check=True).stdout
    finally:
        proc.terminate()
        proc.wait()

    mine = d_xwd.xwd(400, 300, d_desktop.compose(CLIENT_X, CLIENT_Y, LABEL, nonce_rgb))
    for fname, content in (("real-root.xwd", real), ("d_xwd-root.xwd", mine)):
        with open(os.path.join("/out", fname), "wb") as f:
            f.write(content)
    for fname, text in (("xwininfo-root-tree.txt", tree), ("xprop-client.txt", props)):
        with open(os.path.join("/out", fname), "w") as f:
            f.write(text)
    h, wname, colours, rgb, pixel_bytes = decode_xwd(real)
    crop_wrong = sum(
        rgb[((CLIENT_Y + y) * 400 + CLIENT_X + x) * 3:((CLIENT_Y + y) * 400 + CLIENT_X + x) * 3 + 3]
        != nonce_rgb[(y * 256 + x) * 3:(y * 256 + x) * 3 + 3]
        for y in range(128) for x in range(256))
    first_diff = next((i for i, (a, b) in enumerate(zip(real, mine)) if a != b), None)
    pad_offsets = {h_size + 12 * i + 11 for h_size in (107,) for i in range(256)}
    other_diffs = [i for i, (a, b) in enumerate(zip(real, mine)) if a != b and i not in pad_offsets]
    report = {
        "real_bytes": len(real), "d_xwd_bytes": len(mine), "identical": real == mine,
        "first_differing_offset": first_diff,
        "differing_bytes_outside_colour_pad": len(other_diffs) + abs(len(real) - len(mine)),
        "real_colour_pad_values": sorted({real[i] for i in pad_offsets}), "real_header": h,
        "real_window_name": wname.decode("latin-1"),
        "real_colour_entries_0_1_255": colours, "real_pixel_data_bytes": pixel_bytes,
        "real_client_crop_wrong_pixels_vs_expect_ppm": crop_wrong,
        "client_window": f"0x{client.id:x}", "frame_window": f"0x{frame.id:x}",
        "xdpyinfo_visual_lines": [line.strip() for line in visual.splitlines()
                                  if "default visual id" in line or "masks" in line
                                  or "image byte order" in line],
    }
    print(json.dumps(report, indent=1))
    print("== xwininfo -root -tree\n" + tree + "== xprop -id client\n" + props)
    ok = len(real) == len(mine) and not other_diffs and crop_wrong == 0
    print("XWD_CROSSCHECK " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
