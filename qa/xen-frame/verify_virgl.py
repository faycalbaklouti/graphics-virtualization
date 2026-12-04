#!/usr/bin/env python3
"""Check the two frames printed by qa/xen-frame/lab-virgl, outside the guest and dom0.

Usage: verify_virgl.py LOG > verdict.json

The device frame must come from render-check --virgl on a virtio_gpu render node whose host
renderer is llvmpipe; the CPU frame from the guest's own llvmpipe with /dev/dri hidden. Both must
be the two RGBA8 pixels of render-check's shader: red at x=0, green at x=1. Exit 0 only if both
match.
"""
import base64
import binascii
import json
import sys

EXPECTED = bytes((255, 0, 0, 255, 0, 255, 0, 255))
DEVICE = "guest| Device frame RGBA (base64): "
CPU = "guest| CPU frame RGBA (base64): "


def frame(lines, prefix):
    found = [i for i, line in enumerate(lines) if line.startswith(prefix)]
    if len(found) != 1:
        return None, len(found)
    try:
        return base64.b64decode(lines[found[0]][len(prefix):], validate=True), 1
    except binascii.Error:
        return b"", 1


def section(lines, start, end):
    try:
        a = lines.index(start)
    except ValueError:
        return []
    b = lines.index(end, a) if end in lines[a:] else len(lines)
    return lines[a:b]


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: verify_virgl.py LOG")
    with open(sys.argv[1], encoding="utf-8") as log:
        lines = log.read().splitlines()
    device_part = section(lines, "== virgl through the device", "== CPU control in the same guest, device hidden")
    cpu_part = section(lines, "== CPU control in the same guest, device hidden", "== server commands")
    device, n_device = frame(device_part, DEVICE)
    cpu, n_cpu = frame(cpu_part, CPU)
    verdict = {
        "device_frames": n_device,
        "cpu_frames": n_cpu,
        "device_bytes": device.hex() if device is not None else None,
        "cpu_bytes": cpu.hex() if cpu is not None else None,
        "device_capset_virgl2_only": "guest| virtio capset mask: 0x4" in device_part,
        "device_driver_virtio_gpu": "guest| Mesa driver: virtio_gpu" in device_part,
        "device_renderer_virgl_llvmpipe": any(
            line.startswith("guest| GL renderer: virgl (") and "LLVMPIPE" in line for line in device_part
        ),
        "cpu_dri_hidden": "guest| /dev/dri in this namespace: empty" in cpu_part,
        "cpu_driver_swrast": "guest| Mesa driver: swrast" in cpu_part,
    }
    verdict["match"] = (
        device == EXPECTED
        and cpu == EXPECTED
        and all(v for k, v in verdict.items() if k.startswith(("device_capset", "device_driver", "device_renderer", "cpu_dri", "cpu_driver")))
    )
    print(json.dumps(verdict, sort_keys=True))
    sys.exit(0 if verdict["match"] else 1)


if __name__ == "__main__":
    main()
