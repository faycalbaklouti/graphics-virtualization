#!/usr/bin/env python3
"""Check a native-mode guest console log outside the guest.

Usage: verify_native.py CONSOLE_LOG VENDOR > verify-native.json

The guest must have offered the DRM capset and no legacy capset, used Mesa's virtio_gpu driver
with a GL renderer naming VENDOR and not llvmpipe, read back render-check's two shader pixels
(red at x=0, green at x=1), and read back the 256x128 image of guest/pattern.h: the FNV-1a hash
it printed over the pixels it read must equal the hash recomputed here from verify_capture.pattern.
Exit 0 only if every check passes.
"""
import json
import re
import sys

from verify_capture import H, W, pattern

EXPECTED_RGBA = "ff0000ff00ff00ff"
MARKER_A = (0x12, 0x34, 0x56)
CAPSET_DRM = 1 << 6
CAPSET_LEGACY = 1 << 1 | 1 << 2 | 1 << 3 | 1 << 4  # virgl, virgl2, gfxstream, venus


def expected_fnv1a64() -> str:
    value = 0xCBF29CE484222325
    for y in range(H):
        for x in range(W):
            for byte in pattern(x, y, MARKER_A):
                value = ((value ^ byte) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return f"{value:016x}"


def only(lines: list[str], regex: str) -> re.Match | None:
    found = [m for m in map(re.compile(regex).search, lines) if m]
    return found[0] if len(found) == 1 else None


def main() -> int:
    if len(sys.argv) != 3:
        sys.exit("usage: verify_native.py CONSOLE_LOG VENDOR")
    with open(sys.argv[1], encoding="utf-8", errors="replace") as log:
        lines = [line.rstrip("\r\n").replace("\r", "") for line in log]
    vendor = sys.argv[2].lower()

    mask = only(lines, r"^virtio capset mask: 0x([0-9a-f]+)$")
    mask_value = int(mask.group(1), 16) if mask else None
    renderer = only(lines, r"^GL renderer: (.*)$")
    rgba = only(lines, r"^RGBA8: ([0-9a-f]{8}) ([0-9a-f]{8})$")
    probe_renderer = only(lines, r"^GLPROBE egl .* renderer='(.*)' version=")
    readback = only(
        lines,
        r"^GLPROBE readback (\d+)x(\d+) mismatches=(\d+) gl_error=0x([0-9a-f]+) "
        r"pattern_fnv1a64=([0-9a-f]{16}) readback_fnv1a64=([0-9a-f]{16})$",
    )
    want_hash = expected_fnv1a64()

    checks = {
        "capset_drm_without_legacy": mask_value is not None
        and bool(mask_value & CAPSET_DRM)
        and not mask_value & CAPSET_LEGACY,
        "mesa_driver_virtio_gpu": "Mesa driver: virtio_gpu" in lines,
        "renderer_names_vendor": bool(renderer)
        and vendor in renderer.group(1).lower()
        and "llvmpipe" not in renderer.group(1).lower(),
        "shader_pixels_match": bool(rgba) and rgba.group(1) + rgba.group(2) == EXPECTED_RGBA,
        "probe_renderer_names_vendor": bool(probe_renderer)
        and vendor in probe_renderer.group(1).lower()
        and "llvmpipe" not in probe_renderer.group(1).lower(),
        "readback_size": bool(readback) and (int(readback.group(1)), int(readback.group(2))) == (W, H),
        "readback_gl_error_none": bool(readback) and int(readback.group(4), 16) == 0,
        "readback_hash_matches": bool(readback) and readback.group(6) == want_hash,
    }
    report = {
        "console": sys.argv[1],
        "vendor": sys.argv[2],
        "capset_mask": f"0x{mask_value:x}" if mask_value is not None else None,
        "gl_renderer": renderer.group(1) if renderer else None,
        "shader_rgba": rgba.group(1) + rgba.group(2) if rgba else None,
        "expected_shader_rgba": EXPECTED_RGBA,
        "guest_mismatches": int(readback.group(3)) if readback else None,
        "readback_fnv1a64": readback.group(6) if readback else None,
        "expected_fnv1a64": want_hash,
        "checks": checks,
        "verdict": "PASS" if all(checks.values()) else "FAIL",
    }
    json.dump(report, sys.stdout, indent=2)
    print()
    return 0 if report["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
