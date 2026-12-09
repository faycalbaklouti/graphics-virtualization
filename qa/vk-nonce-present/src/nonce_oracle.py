#!/usr/bin/env python3
"""Independent CPU oracle for vk-nonce-present's test image, written separately from the C code.

  nonce_oracle.py expect NONCE > expected.ppm    the 256x128 image of NONCE as a binary PPM
  nonce_oracle.py compare NONCE capture.ppm      count pixels of a 256x128 PPM that differ;
                                                 exit status 0 only if none does

Pixel (x, y), row 0 at the top: h = mix32(mix32((y << 8) | x) ^ nonce), R = h & 0xff,
G = (h >> 8) & 0xff, B = (h >> 16) & 0xff, with 32-bit wrapping arithmetic.
"""
import sys

WIDTH, HEIGHT = 256, 128
MASK = 0xFFFFFFFF


def mix32(v):
    v ^= v >> 16
    v = (v * 0x7FEB352D) & MASK
    v ^= v >> 15
    v = (v * 0x846CA68B) & MASK
    v ^= v >> 16
    return v


def rgb(nonce):
    """The image as WIDTH * HEIGHT * 3 bytes, rows top to bottom."""
    if not 0 <= nonce <= MASK:
        raise ValueError("nonce out of range")
    out = bytearray(WIDTH * HEIGHT * 3)
    i = 0
    for y in range(HEIGHT):
        for x in range(WIDTH):
            h = mix32(mix32((y << 8) | x) ^ nonce)
            out[i] = h & 0xFF
            out[i + 1] = (h >> 8) & 0xFF
            out[i + 2] = (h >> 16) & 0xFF
            i += 3
    return bytes(out)


def ppm(nonce):
    return b"P6\n%d %d\n255\n" % (WIDTH, HEIGHT) + rgb(nonce)


def parse_ppm(data):
    """RGB bytes of a binary PPM with maxval 255; raises ValueError for anything else."""
    fields = []
    pos = 0
    while len(fields) < 4:
        while pos < len(data) and data[pos : pos + 1].isspace():
            pos += 1
        if data[pos : pos + 1] == b"#":
            pos = data.index(b"\n", pos) + 1
            continue
        start = pos
        while pos < len(data) and not data[pos : pos + 1].isspace():
            pos += 1
        fields.append(data[start:pos])
    magic, width, height, maxval = fields[0], int(fields[1]), int(fields[2]), int(fields[3])
    pixels = data[pos + 1 :]
    if magic != b"P6" or maxval != 255 or len(pixels) != width * height * 3:
        raise ValueError("not a binary PPM with maxval 255: %r %d %d %d" % (magic, width, height, maxval))
    if (width, height) != (WIDTH, HEIGHT):
        raise ValueError("image is %dx%d, not %dx%d" % (width, height, WIDTH, HEIGHT))
    return pixels


def differ(a, b):
    """Number of pixels whose RGB triples differ."""
    return sum(a[i : i + 3] != b[i : i + 3] for i in range(0, WIDTH * HEIGHT * 3, 3))


def main(argv):
    if len(argv) == 3 and argv[1] == "expect":
        sys.stdout.buffer.write(ppm(int(argv[2])))
        return 0
    if len(argv) == 4 and argv[1] == "compare":
        with open(argv[3], "rb") as f:
            n = differ(parse_ppm(f.read()), rgb(int(argv[2])))
        print("%d of %d pixels differ from nonce %s" % (n, WIDTH * HEIGHT, argv[2]))
        return 0 if n == 0 else 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
