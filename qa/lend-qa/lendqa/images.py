"""Independently computed test images, PPM reading and PNG writing.

nonce_image() is lend-qa's own implementation of vk-nonce-present's formula (guest client source,
read 2026-12-09): pixel (x, y), row 0 at the top, h = mix32(mix32((y << 8) | x) ^ nonce),
R = h & 0xff, G = (h >> 8) & 0xff, B = (h >> 16) & 0xff.
kvm_pattern_rgba() is lend-qa's own rendition of qa/kvm/remote/guest/pattern.h for S03.
"""
from __future__ import annotations

import re
import struct
import zlib

from .raw import Unparseable

WIDTH, HEIGHT = 256, 128
MASK32 = 0xFFFFFFFF


def mix32(v: int) -> int:
    v ^= v >> 16
    v = (v * 0x7FEB352D) & MASK32
    v ^= v >> 15
    v = (v * 0x846CA68B) & MASK32
    return v ^ (v >> 16)


def nonce_image(nonce: int) -> bytes:
    out = bytearray(WIDTH * HEIGHT * 3)
    i = 0
    for y in range(HEIGHT):
        for x in range(WIDTH):
            h = mix32(mix32((y << 8) | x) ^ nonce)
            out[i:i + 3] = bytes((h & 0xFF, (h >> 8) & 0xFF, (h >> 16) & 0xFF))
            i += 3
    return bytes(out)


def kvm_pattern_rgba(marker: int = 0x123456) -> bytes:
    bands = (0xFF0000, 0x00FF00, 0x0000FF)
    out = bytearray()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            if x < 16 and y < 16:
                px = marker
            elif y // 32 < 3:
                px = bands[y // 32]
            else:
                px = x << 16 | (255 - x) << 8 | 0x80
            out += bytes((px >> 16 & 0xFF, px >> 8 & 0xFF, px & 0xFF, 0xFF))
    return bytes(out)


def parse_ppm(data: bytes) -> tuple[int, int, bytes]:
    m = re.match(rb"P6(?:\s+|#[^\n]*\n)+(\d+)(?:\s+|#[^\n]*\n)+(\d+)(?:\s+|#[^\n]*\n)+(\d+)\s", data)
    if not m or int(m.group(3)) != 255:
        raise Unparseable("not a binary 8-bit PPM (P6, maxval 255)")
    w, h = int(m.group(1)), int(m.group(2))
    pixels = data[m.end():]
    if len(pixels) != w * h * 3:
        raise Unparseable(f"PPM has {len(pixels)} pixel bytes, expected {w * h * 3}")
    return w, h, pixels


def count_rgb_diff(a: bytes, b: bytes) -> int:
    return sum(a[i:i + 3] != b[i:i + 3] for i in range(0, min(len(a), len(b)), 3)) + abs(len(a) - len(b)) // 3


def png(width: int, height: int, rgb: bytes) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    stride = width * 3
    raw = b"".join(b"\0" + rgb[y * stride:(y + 1) * stride] for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
