#!/usr/bin/env python3
"""Check the screenshots printed by qa/xen-frame/lab-frame, outside the guest and dom0.

Usage: verify_frames.py LOG RRGGBB [RRGGBB ...] > verdict.json

For each colour, the log must contain exactly one base64 capture whose size and SHA-256 match
its CAPTURE line. The image must show exactly one 256x128 rectangle of that colour, every pixel
outside it the same single other colour, and no third colour. Exit status 0 only if all pass.
The colours are arguments: the checker does not take them from the log it checks.
"""
import base64
import hashlib
import json
import re
import sys
from io import BytesIO

from PIL import Image

W, H = 256, 128


def check(png: bytes, rgb: tuple[int, int, int]) -> dict:
    with Image.open(BytesIO(png)) as img:
        if img.format != "PNG":
            return {"verdict": "FAIL", "reason": f"not a PNG: {img.format}"}
        pixels = img.convert("RGB")
    width, height = pixels.size
    data = pixels.load()
    inside = [(x, y) for y in range(height) for x in range(width) if data[x, y] == rgb]
    report = {"capture_size": [width, height], "matching_pixels": len(inside)}
    if not inside:
        return report | {"verdict": "FAIL", "reason": "colour not present"}
    xs, ys = [p[0] for p in inside], [p[1] for p in inside]
    box = (min(xs), min(ys), max(xs) + 1, max(ys) + 1)
    report["rectangle"] = list(box)
    if (box[2] - box[0], box[3] - box[1]) != (W, H) or len(inside) != W * H:
        return report | {"verdict": "FAIL", "reason": "colour is not exactly one 256x128 rectangle"}
    outside = {data[x, y] for y in range(height) for x in range(width)
               if not (box[0] <= x < box[2] and box[1] <= y < box[3])}
    report["outside_colours"] = sorted("%02x%02x%02x" % c for c in outside)
    if len(outside) != 1:
        return report | {"verdict": "FAIL", "reason": "background is not a single other colour"}
    return report | {"verdict": "PASS"}


def main() -> int:
    if len(sys.argv) < 3 or not all(re.fullmatch(r"[0-9a-f]{6}", c) for c in sys.argv[2:]):
        print(__doc__, file=sys.stderr)
        return 2
    log = open(sys.argv[1], encoding="utf-8", errors="replace").read().replace("\r", "")
    results, ok = [], True
    for colour in sys.argv[2:]:
        rgb = tuple(int(colour[i:i + 2], 16) for i in (0, 2, 4))
        meta = re.findall(rf"^CAPTURE color={colour} bytes=(\d+) sha256=([0-9a-f]{{64}})$", log, re.M)
        blocks = re.findall(rf"^BEGIN_PNG_BASE64 {colour}\n(.*?)^END_PNG_BASE64 {colour}$", log, re.M | re.S)
        result = {"colour": colour}
        if len(meta) != 1 or len(blocks) != 1:
            result |= {"verdict": "FAIL", "reason": f"{len(meta)} capture lines, {len(blocks)} images"}
        else:
            png = base64.b64decode("".join(blocks[0].split()), validate=True)
            digest = hashlib.sha256(png).hexdigest()
            result |= {"capture_bytes": len(png), "capture_sha256": digest}
            if len(png) != int(meta[0][0]) or digest != meta[0][1]:
                result |= {"verdict": "FAIL", "reason": "decoded image does not match its CAPTURE line"}
            else:
                result |= check(png, rgb)
        ok = ok and result["verdict"] == "PASS"
        results.append(result)
    json.dump({"captures": results, "verdict": "PASS" if ok else "FAIL"}, sys.stdout, indent=2)
    print()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
