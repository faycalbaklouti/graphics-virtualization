#!/usr/bin/env python3
"""Run vk-nonce-present on the X display in $DISPLAY, capture its window with xwd | xwdtopnm after
each PRESENTED line, compare every pixel with nonce_oracle.py, then answer ACK.

  present_capture.py OUTDIR CLIENT NONCE...

Capture i is compared with the i-th NONCE given here, never with the nonce that the client
printed. PASS needs, for every capture, a WINDOW line before it, the printed nonce equal to the
expected one, 0 of 32768 pixels differing from the oracle of the expected nonce and at least one
differing from the oracle of nonce+1 (a wrong marker must be rejected); one capture per nonce;
and client exit status 0. Captures are kept in OUTDIR.
"""
import hashlib
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nonce_oracle  # noqa: E402


def main(argv):
    outdir, client, nonces = argv[1], argv[2], [int(n) for n in argv[3:]]
    os.makedirs(outdir, exist_ok=True)
    proc = subprocess.Popen([client] + [str(n) for n in nonces], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    window = None
    results = []
    try:
        for line in proc.stdout:
            line = line.rstrip("\n")
            print("client: " + line, flush=True)
            if line.startswith("WINDOW id="):
                window = line.split()[1].split("=", 1)[1]
            elif line.startswith("PRESENTED nonce="):
                index = len(results)
                if window is None or index >= len(nonces):
                    print("capture %d: PRESENTED %s; FAIL" % (index, "before any WINDOW line" if window is None
                                                              else "beyond the %d nonces given" % len(nonces)), flush=True)
                    results.append(False)
                    break
                printed, expected = line.split("=", 1)[1], nonces[index]
                xwd = subprocess.run(["xwd", "-silent", "-id", window], capture_output=True, check=True).stdout
                pnm = subprocess.run(["xwdtopnm"], input=xwd, capture_output=True, check=True).stdout
                path = os.path.join(outdir, "capture-%d-nonce-%d.ppm" % (index, expected))
                with open(path, "wb") as f:
                    f.write(pnm)
                pixels = nonce_oracle.parse_ppm(pnm)
                right = nonce_oracle.differ(pixels, nonce_oracle.rgb(expected))
                wrong_nonce = (expected + 1) & nonce_oracle.MASK
                wrong = nonce_oracle.differ(pixels, nonce_oracle.rgb(wrong_nonce))
                print("capture %d: expected nonce %d, client printed %s, sha256=%s: %d of 32768 pixels differ from "
                      "the oracle of nonce %d; %d differ from the oracle of the wrong nonce %d"
                      % (index, expected, printed, hashlib.sha256(pnm).hexdigest(), right, expected, wrong, wrong_nonce),
                      flush=True)
                results.append(printed == str(expected) and right == 0 and wrong > 0)
                proc.stdin.write("ACK\n")
                proc.stdin.flush()
        proc.stdin.close()
        rc = proc.wait(timeout=60)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    ok = rc == 0 and len(results) == len(nonces) and all(results)
    print("client exit status %d; %d of %d frames matched; %s" % (rc, sum(results), len(nonces), "PASS" if ok else "FAIL"))
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main(sys.argv))
