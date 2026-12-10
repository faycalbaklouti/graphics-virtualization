"""Synthetic dom0 desktops for the S04 and S11 fixtures.

A 400x300 root with a gradient background and one Qubes window framed the way dom0's window
manager draws it: a title bar and a 3-pixel border on the left, right and bottom, in the qube's
label colour, around the 256x128 client area. The client area holds an image written by the guest
lane's own vk-nonce-present --expect (fixtures/gen/d_data); nothing here computes a nonce image.
With `inner`, a hand-made theme draws a 1-pixel line of that colour between the client area and the
border on the left, right and bottom (S04's variant inner-outline; no real dom0 was seen drawing it).
"""

ROOT_W, ROOT_H = 400, 300
CLIENT_W, CLIENT_H = 256, 128
BORDER, TITLE = 3, 20
#: core-admin qubes/app.py label colours, and _QUBES_LABEL's index of each label
LABEL_RGB = {"red": 0xCC0000, "orange": 0xF57900, "yellow": 0xEDD400, "green": 0x73D216,
             "gray": 0x555555, "blue": 0x3465A4, "purple": 0x75507B, "black": 0x000000}
LABEL_INDEX = {"red": 1, "orange": 2, "yellow": 3, "green": 4, "gray": 5, "blue": 6, "purple": 7,
               "black": 8}
PPM_HEADER = b"P6\n256 128\n255\n"


def ppm_pixels(ppm: bytes) -> bytes:
    """The RGB bytes of a 256x128 binary PPM as vk-nonce-present --expect writes it"""
    if not ppm.startswith(PPM_HEADER) or len(ppm) != len(PPM_HEADER) + CLIENT_W * CLIENT_H * 3:
        raise ValueError("not a 256x128 P6 image")
    return ppm[len(PPM_HEADER):]


def rgb_tuple(value: int) -> tuple[int, int, int]:
    return value >> 16 & 0xFF, value >> 8 & 0xFF, value & 0xFF


def background(x: int, y: int) -> tuple[int, int, int]:
    return 0x1F + x * 0x40 // ROOT_W, 0x2A + y * 0x40 // ROOT_H, 0x3C


def frame_geometry(client_x: int, client_y: int) -> tuple[int, int, int, int]:
    """x, y, width, height of the frame around a client area at absolute client_x, client_y"""
    return client_x - BORDER, client_y - TITLE, CLIENT_W + 2 * BORDER, CLIENT_H + TITLE + BORDER


def frame_pixel(fx: int, fy: int, label: str, inner: tuple[int, int, int] | None = None) -> tuple[int, int, int]:
    """A frame pixel at fx, fy from the frame's origin: label colour, a light title block, and the optional inner line"""
    if 5 <= fy < 14 and 8 <= fx < 140:
        return 0xEE, 0xEE, 0xEC
    left, right, bottom = BORDER - 1, BORDER + CLIENT_W, TITLE + CLIENT_H
    if inner and (fx in (left, right) and TITLE <= fy <= bottom or fy == bottom and left <= fx <= right):
        return inner
    return rgb_tuple(LABEL_RGB[label])


def frame_rgb(label: str) -> bytes:
    """The frame window's own pixels (its client area is covered by the client window)"""
    _, _, w, h = frame_geometry(0, 0)
    return bytes(c for fy in range(h) for fx in range(w) for c in frame_pixel(fx, fy, label))


def background_rgb() -> bytes:
    return bytes(c for y in range(ROOT_H) for x in range(ROOT_W) for c in background(x, y))


def compose(client_x: int, client_y: int, label: str, client_rgb: bytes, inner: tuple[int, int, int] | None = None) -> bytes:
    """RGB bytes of the whole root, rows from the top"""
    out = bytearray(background_rgb())
    fx0, fy0, fw, fh = frame_geometry(client_x, client_y)
    for fy in range(fh):
        for fx in range(fw):
            i = ((fy0 + fy) * ROOT_W + fx0 + fx) * 3
            out[i:i + 3] = bytes(frame_pixel(fx, fy, label, inner))
    for y in range(CLIENT_H):
        i = ((client_y + y) * ROOT_W + client_x) * 3
        out[i:i + CLIENT_W * 3] = client_rgb[y * CLIENT_W * 3:(y + 1) * CLIENT_W * 3]
    return bytes(out)
