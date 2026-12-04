#!/usr/bin/env python3
"""Check the software frame of a backend-lifecycle log outside the lab.

The log must hold exactly one "Software frame RGBA (base64):" line from the opted-in qube, after
a line saying its /dev/dri was empty, and the decoded bytes must be the two RGBA8 pixels that
render-check's shader writes: red at x=0, green at x=1. Prints one JSON verdict; exit 0 only if
the frame matches.
"""
import base64
import binascii
import json
import sys

EXPECTED = bytes((255, 0, 0, 255, 0, 255, 0, 255))
FRAME = "guest| Software frame RGBA (base64): "
HIDDEN = "guest| /dev/dri in this namespace: empty"


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: verify_software_frame.py LOG")
    with open(sys.argv[1], encoding="utf-8") as log:
        lines = log.read().splitlines()
    frames = [i for i, line in enumerate(lines) if line.startswith(FRAME)]
    verdict = {"frames": len(frames)}
    if len(frames) == 1:
        i = frames[0]
        verdict["dri_hidden_before"] = HIDDEN in lines[:i]
        try:
            data = base64.b64decode(lines[i][len(FRAME):], validate=True)
        except binascii.Error:
            data = b""
        verdict["bytes"] = data.hex()
        verdict["match"] = data == EXPECTED and verdict["dri_hidden_before"]
    else:
        verdict["match"] = False
    print(json.dumps(verdict, sort_keys=True))
    sys.exit(0 if verdict["match"] else 1)


if __name__ == "__main__":
    main()
