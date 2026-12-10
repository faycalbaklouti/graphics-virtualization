"""Read `xwd -root` dumps (X11 XWDFileHeader, ZPixmap, 24 or 32 bits per pixel) in pure Python."""
from __future__ import annotations

import struct
from dataclasses import dataclass

from .raw import Unparseable

HEADER_FIELDS = 25
ZPIXMAP = 2
LSB_FIRST = 0


@dataclass(frozen=True)
class XwdImage:
    width: int
    height: int
    rgb: bytes

    def pixel(self, x: int, y: int) -> tuple[int, int, int]:
        i = (y * self.width + x) * 3
        return self.rgb[i], self.rgb[i + 1], self.rgb[i + 2]

    def crop(self, x: int, y: int, w: int, h: int) -> bytes:
        if x < 0 or y < 0 or x + w > self.width or y + h > self.height:
            raise Unparseable(f"crop {w}x{h}+{x}+{y} outside the {self.width}x{self.height} capture")
        stride = self.width * 3
        return b"".join(self.rgb[(y + r) * stride + x * 3:(y + r) * stride + (x + w) * 3] for r in range(h))


def _channel(mask: int) -> tuple[int, int]:
    if mask == 0:
        raise Unparseable("XWD colour mask is zero")
    shift = (mask & -mask).bit_length() - 1
    return shift, (mask >> shift)


def parse(data: bytes) -> XwdImage:
    if len(data) < HEADER_FIELDS * 4:
        raise Unparseable("XWD shorter than its header")
    h = struct.unpack_from(">25I", data, 0)
    (header_size, version, fmt, depth, width, height, _xoff, byte_order, _unit, _bit_order, _pad,
     bpp, bpl, _vclass, rmask, gmask, bmask, _bits_rgb, _cmap_entries, ncolors) = h[:20]
    if version != 7 or fmt != ZPIXMAP:
        raise Unparseable(f"XWD version {version} format {fmt}; need version 7 ZPixmap")
    if bpp not in (24, 32) or depth not in (24, 32):
        raise Unparseable(f"XWD {bpp} bits per pixel, depth {depth}; need 24 or 32")
    if bpl < width * bpp // 8:
        raise Unparseable(f"XWD bytes_per_line {bpl} too small for width {width}")
    start = header_size + ncolors * 12
    if len(data) < start + bpl * height:
        raise Unparseable(f"XWD pixel data truncated: {len(data) - start} of {bpl * height} bytes")
    channels = [_channel(m) for m in (rmask, gmask, bmask)]
    order = "little" if byte_order == LSB_FIRST else "big"
    step = bpp // 8
    out = bytearray(width * height * 3)
    fast = channels == [(16, 255), (8, 255), (0, 255)]
    for y in range(height):
        row = data[start + y * bpl:start + y * bpl + width * step]
        o = y * width * 3
        if fast and order == "little":
            out[o:o + width * 3:3], out[o + 1:o + width * 3:3], out[o + 2:o + width * 3:3] = row[2::step], row[1::step], row[0::step]
        elif fast and order == "big":
            off = step - 3
            out[o:o + width * 3:3], out[o + 1:o + width * 3:3], out[o + 2:o + width * 3:3] = row[off::step], row[off + 1::step], row[off + 2::step]
        else:
            for x in range(width):
                v = int.from_bytes(row[x * step:(x + 1) * step], order)
                out[o + 3 * x:o + 3 * x + 3] = bytes(((v >> s) & m) * 255 // m for s, m in channels)
    return XwdImage(width, height, bytes(out))
