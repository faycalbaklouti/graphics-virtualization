#!/usr/bin/env python3
"""Check that a host screenshot contains the exact guest test image from guest/pattern.h.

Usage: verify_capture.py [--marker RRGGBB] CAPTURE.png > verify.json
(exit 0 only on a pixel-exact match of the pattern carrying that marker colour)
"""

import argparse
import hashlib
import json
import os
import sys

W, H, BAND, MARKER = 256, 128, 32, 16


def pattern(x: int, y: int, marker_rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    if x < MARKER and y < MARKER:
        return marker_rgb
    band = y // BAND
    if band < 3:
        return ((255, 0, 0), (0, 255, 0), (0, 0, 255))[band]
    return (x, 255 - x, 0x80)


def main() -> int:
    from PIL import Image

    parser = argparse.ArgumentParser()
    parser.add_argument("--marker", default="123456")
    parser.add_argument("capture")
    args = parser.parse_args()
    marker = int(args.marker, 16)
    marker_rgb = (marker >> 16 & 0xFF, marker >> 8 & 0xFF, marker & 0xFF)

    with Image.open(args.capture) as img:
        capture = img.convert("RGB")
    width, height = capture.size
    px = capture.load()
    origin = next(
        ((x, y) for y in range(height) for x in range(width) if px[x, y] == marker_rgb), None
    )

    mismatches, samples = W * H, []
    if origin and origin[0] + W <= width and origin[1] + H <= height:
        ox, oy = origin
        mismatches = 0
        for y in range(H):
            for x in range(W):
                got, want = px[ox + x, oy + y], pattern(x, y, marker_rgb)
                if got != want:
                    mismatches += 1
                    if len(samples) < 5:
                        samples.append({"x": x, "y": y, "got": got, "want": want})

    with open(args.capture, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    report = {
        "capture": os.path.basename(args.capture),
        "capture_bytes": os.path.getsize(args.capture),
        "capture_sha256": digest,
        "capture_size": [width, height],
        "pattern_size": [W, H],
        "marker": f"{marker:06x}",
        "pattern_origin_in_capture": origin,
        "pixels_compared": W * H,
        "mismatches": mismatches,
        "first_mismatches": samples,
        "verdict": "PASS" if mismatches == 0 else "FAIL",
    }
    json.dump(report, sys.stdout, indent=2)
    print()
    return 0 if mismatches == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
