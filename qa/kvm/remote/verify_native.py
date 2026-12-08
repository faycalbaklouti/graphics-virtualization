#!/usr/bin/env python3
"""Check a native-mode guest console log outside the guest.

Usage: verify_native.py CONSOLE_LOG BACKEND_LOG VENDOR > verify-native.json

VENDOR is AMD or Intel. The guest must have exactly the virtio GPU's two DRM nodes and no
display-class PCI device other than virtio. The device must offer the DRM capset with at most
CROSS_DOMAIN beside it. Mesa must use its virtio_gpu driver, with GL_VENDOR equal to VENDOR and
a GL renderer naming VENDOR and no software rasterizer. The guest must read back render-check's
two shader pixels (red at x=0, green at x=1) and export the RGBA bytes of the 256x128 test image
it read back. This script decodes those bytes and compares every pixel with the image of
guest/pattern.h (verify_capture.pattern), alpha included, and checks that the FNV-1a hashes the
guest printed agree. The guest's own verdict lines must all pass. On the host side, the server's
log must show the GPU driver accepting at least two command submissions, one from each program.
Exit 0 only if every check passes.
"""
import base64
import binascii
import gzip
import json
import re
import sys
import zlib

from verify_capture import H, W, pattern

EXPECTED_RGBA = "ff0000ff00ff00ff"
MARKER_A = (0x12, 0x34, 0x56)
CAPSET_CROSS_DOMAIN = 1 << 5
CAPSET_DRM = 1 << 6
SOFTWARE_RENDERERS = ("llvmpipe", "softpipe", "swrast", "lavapipe")
VENDORS = {"amd": "amd", "intel": "intel"}
# A command submission the host GPU driver accepted, as virglrenderer's native context logs it.
# Only amdgpu has been run; i915's log line is not known, so Intel runs fail this check.
HOST_SUBMIT = {"amd": re.compile(r"amdgpu_ccmd_cs_submit:\d+: .* -> seqno=\{[^}]*\} r=0\s*$")}


def fnv1a64(data: bytes) -> str:
    value = 0xCBF29CE484222325
    for byte in data:
        value = ((value ^ byte) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return f"{value:016x}"


def expected_image() -> bytes:
    return bytes(c for y in range(H) for x in range(W) for c in (*pattern(x, y, MARKER_A), 0xFF))


def expected_fnv1a64() -> str:
    image = expected_image()
    return fnv1a64(bytes(b for i, b in enumerate(image) if i % 4 != 3))


def only(lines: list[str], regex: str) -> re.Match | None:
    found = [m for m in map(re.compile(regex).search, lines) if m]
    return found[0] if len(found) == 1 else None


def hardware_renderer(match: re.Match | None, vendor: str) -> bool:
    if not match:
        return False
    name = match.group(1).lower()
    return vendor in name and not any(sw in name for sw in SOFTWARE_RENDERERS)


def decode_readback(match: re.Match | None) -> bytes | None:
    if not match:
        return None
    try:
        return gzip.decompress(base64.b64decode(match.group(1), validate=True))
    except (binascii.Error, OSError, EOFError, zlib.error):
        return None


def main() -> int:
    if len(sys.argv) != 4 or sys.argv[3].strip().lower() not in VENDORS:
        sys.exit("usage: verify_native.py CONSOLE_LOG BACKEND_LOG AMD|Intel")
    with open(sys.argv[1], encoding="utf-8", errors="replace") as log:
        lines = [line.rstrip("\r\n").replace("\r", "") for line in log]
    with open(sys.argv[2], encoding="utf-8", errors="replace") as log:
        backend = [line.rstrip("\r\n") for line in log]
    vendor = VENDORS[sys.argv[3].strip().lower()]
    submit = HOST_SUBMIT.get(vendor)
    host_submissions = sum(1 for line in backend if submit and submit.search(line))

    mask = only(lines, r"^virtio capset mask: 0x([0-9a-f]+)$")
    mask_value = int(mask.group(1), 16) if mask else None
    driver = only(lines, r"Mesa driver: (\S+)")
    renderer = only(lines, r"^GL renderer: (.*)$")
    rgba = only(lines, r"^RGBA8: ([0-9a-f]{8}) ([0-9a-f]{8})$")
    probe_renderer = only(lines, r"^GLPROBE egl .* renderer='(.*)' version=")
    probe_vendor = only(lines, r"^GLPROBE egl \S+ vendor='([^']*)' renderer=")
    readback = only(
        lines,
        r"^GLPROBE readback (\d+)x(\d+) mismatches=(\d+) gl_error=0x([0-9a-f]+) "
        r"pattern_fnv1a64=([0-9a-f]{16}) readback_fnv1a64=([0-9a-f]{16})$",
    )
    pixels = decode_readback(only(lines, r"^SMOKE readback_rgba_gz_b64=([A-Za-z0-9+/=]+)$"))
    dri_nodes = sorted(
        m.group(1) for m in map(re.compile(r"^c\S+\s+\d+\s+\S+\s+\S+\s+226,\s+\d+\s+.*\s(card\d+|renderD\d+)$").search, lines) if m
    )
    guest_pci = [m.groups() for m in map(re.compile(r"^guest-pci\| \S+ 0x([0-9a-f]{4}):0x[0-9a-f]{4} class=0x([0-9a-f]{6})$").search, lines) if m]
    no_pci = only(lines, r"^guest-pci\| none$") is not None
    pci_lines = sum(1 for line in lines if line.startswith("guest-pci| "))
    want_hash = expected_fnv1a64()
    want_image = expected_image()
    pixel_mismatches = (
        sum(pixels[i : i + 4] != want_image[i : i + 4] for i in range(0, len(want_image), 4))
        if pixels is not None and len(pixels) == len(want_image)
        else None
    )
    verdicts = ("capset_probe", "native_render_check", "native_gl_readback")

    checks = {
        "guest_dri_nodes_are_the_virtio_gpu": dri_nodes == ["card0", "renderD128"],
        "guest_has_no_other_display_device": (no_pci and pci_lines == 1)
        or (bool(guest_pci) and pci_lines == len(guest_pci)
            and all(cls[:2] != "03" or ven == "1af4" for ven, cls in guest_pci)),
        "capset_drm_without_legacy": mask_value in (CAPSET_DRM, CAPSET_DRM | CAPSET_CROSS_DOMAIN),
        "mesa_driver_virtio_gpu": bool(driver) and driver.group(1) == "virtio_gpu",
        "renderer_names_vendor": hardware_renderer(renderer, vendor),
        "shader_pixels_match": bool(rgba) and rgba.group(1) + rgba.group(2) == EXPECTED_RGBA,
        "probe_renderer_names_vendor": hardware_renderer(probe_renderer, vendor),
        "probe_gl_vendor_is_vendor": bool(probe_vendor) and probe_vendor.group(1).lower() == vendor,
        "readback_reported_clean": bool(readback)
        and (int(readback.group(1)), int(readback.group(2))) == (W, H)
        and int(readback.group(3)) == 0
        and int(readback.group(4), 16) == 0,
        "readback_pixels_exported": pixels is not None and len(pixels) == len(want_image),
        "readback_pixels_match": pixel_mismatches == 0,
        "readback_hashes_agree": bool(readback)
        and readback.group(5) == want_hash
        and readback.group(6) == want_hash
        and pixels is not None
        and fnv1a64(bytes(b for i, b in enumerate(pixels) if i % 4 != 3)) == want_hash,
        "guest_verdicts_pass": only(lines, r"^PROBE_RESULT PASS failures=0$") is not None
        and only(lines, r"^GLPROBE_RESULT PASS$") is not None
        and all(only(lines, rf"^SMOKE_RESULT {name}=PASS$") is not None for name in verdicts)
        and only(lines, r"^SMOKE_DONE mode=native$") is not None,
        "host_accepted_gpu_submissions": host_submissions >= 2,
    }
    report = {
        "console": sys.argv[1],
        "backend_log": sys.argv[2],
        "vendor": sys.argv[3],
        "guest_dri_nodes": dri_nodes,
        "capset_mask": f"0x{mask_value:x}" if mask_value is not None else None,
        "mesa_driver": driver.group(1) if driver else None,
        "gl_renderer": renderer.group(1) if renderer else None,
        "gl_vendor": probe_vendor.group(1) if probe_vendor else None,
        "shader_rgba": rgba.group(1) + rgba.group(2) if rgba else None,
        "expected_shader_rgba": EXPECTED_RGBA,
        "readback_bytes": len(pixels) if pixels is not None else None,
        "readback_pixel_mismatches": pixel_mismatches,
        "readback_fnv1a64": readback.group(6) if readback else None,
        "expected_fnv1a64": want_hash,
        "host_accepted_gpu_submissions": host_submissions,
        "checks": checks,
        "verdict": "PASS" if all(checks.values()) else "FAIL",
    }
    json.dump(report, sys.stdout, indent=2)
    print()
    return 0 if report["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
