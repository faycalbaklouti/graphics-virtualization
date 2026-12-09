#!/usr/bin/env python3
"""Round-3 Expose check for review finding M1: after PRESENTED, the window shows exactly the
announced frame until the ACK. Runs vk-nonce-present with the TEST DOUBLE expose-gate.so on the
X display in $DISPLAY, makes the X server send Expose events with expose-poke, captures the
window with xwd | xwdtopnm, and compares it with nonce_oracle.py's image.

  expose_check.py MODE OUTDIR CLIENT NONCE1 NONCE2
  after-clear    after PRESENTED NONCE1: ClearArea of the window with exposures
  after-overlap  after PRESENTED NONCE1: an overlapping window mapped and unmapped
  before-first   both, while the client waits before Vulkan setup, so the Expose events are
                 queued before the first present

expose-gate.so holds every present until this script releases it, and the window is captured
while a present is held:
- a present between a PRESENTED line and its ACK is a repaint: no pixel may have the sentinel
  colour;
- the first present of a frame must find all pixels in the sentinel colour, which shows that the
  capture sees the sentinel;
- once the client waits for the ACK again, the window must equal the frame's image.
after-*: the client must repaint after the Expose. before-first: exactly one present per frame.
stdout must be DEVICE, DRIVER, WINDOW and one PRESENTED line per nonce, and the exit status 0.
Environment: GATE_PRELOAD, the LD_PRELOAD list for the client only.
Prints "ok:" or "NOT OK:" per check and EXPOSE_CHECK_PASS or EXPOSE_CHECK_FAIL; exit status 0
only for PASS.
"""

import os
import select
import subprocess
import sys
import time

import nonce_oracle

SENTINEL = bytes((0xFF, 0x00, 0xFF))
PIXELS = nonce_oracle.WIDTH * nonce_oracle.HEIGHT
TIMEOUT = 90
REPAINT_TIMEOUT = 15


class Lines:
    def __init__(self, fd):
        self.fd = fd
        self.buf = b""
        self.eof = False
        os.set_blocking(fd, False)

    def read(self):
        try:
            data = os.read(self.fd, 65536)
        except BlockingIOError:
            return []
        if not data:
            self.eof = True
            return []
        self.buf += data
        *lines, self.buf = self.buf.split(b"\n")
        return [line.decode() for line in lines]


class Check:
    def __init__(self, mode, outdir, client, nonces):
        self.mode, self.outdir, self.client, self.nonces = mode, outdir, client, nonces
        self.failed = False
        self.stdout = []
        self.window = None
        self.presented = 0
        self.acked = 0
        self.presents = 0
        self.since_ack = 0
        self.presents_at_presented = 0
        self.repaints = [0] * len(nonces)
        self.poke_due = False
        self.poked_at = None
        self.captures = 0

    def check(self, ok, what):
        print(("ok: " if ok else "NOT OK: ") + what, flush=True)
        if not ok:
            self.failed = True

    def capture(self, label):
        self.captures += 1
        xwd = subprocess.run(["xwd", "-silent", "-id", self.window], capture_output=True, check=True, timeout=30).stdout
        pnm = subprocess.run(["xwdtopnm"], input=xwd, capture_output=True, check=True, timeout=30).stdout
        name = "capture-%02d-%s.ppm" % (self.captures, label)
        with open(os.path.join(self.outdir, name), "wb") as f:
            f.write(pnm)
        pixels = nonce_oracle.parse_ppm(pnm)
        sentinel = sum(pixels[i : i + 3] == SENTINEL for i in range(0, len(pixels), 3))
        return name, pixels, sentinel

    def poke(self, what):
        r = subprocess.run(["expose-poke", what, self.window], capture_output=True, text=True, timeout=30)
        print("expose-poke %s %s: exit status %d %s%s" % (what, self.window, r.returncode, r.stdout, r.stderr), end="")
        self.check(r.returncode == 0, "expose-poke %s ran" % what)

    def on_stdout(self, line):
        print("client: " + line, flush=True)
        self.stdout.append(line)
        if line.startswith("WINDOW id="):
            self.window = line.split()[1][len("id=") :]
        if line.startswith("PRESENTED nonce="):
            self.presented += 1
            self.presents_at_presented = self.presents
            if self.mode.startswith("after-") and self.presented == 1:
                self.poke_due = True

    def on_present(self, n):
        self.presents = n
        frame = self.acked
        if self.presented == self.acked + 1:
            self.repaints[frame] += 1
            name, pixels, sentinel = self.capture("repaint-%d" % n)
            damaged = nonce_oracle.differ(pixels, nonce_oracle.rgb(self.nonces[frame]))
            self.check(sentinel == 0, "present %d repaints nonce %d after PRESENTED: %d of %d pixels have the sentinel colour while it is held, %d differ from the frame (%s)" % (n, self.nonces[frame], sentinel, PIXELS, damaged, name))
        elif self.since_ack == 0:
            name, _, sentinel = self.capture("frame-start-%d" % n)
            self.check(sentinel == PIXELS, "present %d starts nonce %d: %d of %d pixels have the sentinel colour while it is held (%s)" % (n, self.nonces[frame], sentinel, PIXELS, name))
        else:
            print("present %d presents nonce %d again before PRESENTED" % (n, self.nonces[frame]))
        self.since_ack += 1

    def settled(self, n):
        if self.presented != self.acked + 1 or n != self.presents:
            return False
        if self.mode.startswith("after-") and self.presented == 1:
            return n > self.presents_at_presented
        return True

    def acknowledge(self, proc):
        frame = self.acked
        name, pixels, _ = self.capture("settled-%d" % self.presents)
        wrong = nonce_oracle.differ(pixels, nonce_oracle.rgb(self.nonces[frame]))
        self.check(wrong == 0, "the window shows nonce %d while the client waits for the ACK: %d of %d pixels wrong (%s)" % (self.nonces[frame], wrong, PIXELS, name))
        proc.stdin.write(b"ACK\n")
        proc.stdin.flush()
        self.acked += 1
        self.since_ack = 0

    def run(self):
        os.makedirs(self.outdir, exist_ok=True)
        report_path = os.path.join(self.outdir, "gate-report")
        control_path = os.path.join(self.outdir, "gate-control")
        for p in (report_path, control_path):
            os.mkfifo(p)
        report_fd = os.open(report_path, os.O_RDWR)
        control_fd = os.open(control_path, os.O_RDWR)
        env = dict(os.environ, LD_PRELOAD=os.environ["GATE_PRELOAD"], EXPOSE_GATE_REPORT=report_path, EXPOSE_GATE_CONTROL=control_path)
        if self.mode == "before-first":
            env["EXPOSE_GATE_HOLD_SURFACE"] = "1"
        err = open(os.path.join(self.outdir, "client.err"), "wb")
        proc = subprocess.Popen([self.client] + [str(n) for n in self.nonces], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, env=env)
        out = Lines(proc.stdout.fileno())
        rep = Lines(report_fd)
        deadline = time.monotonic() + TIMEOUT
        try:
            while self.acked < len(self.nonces):
                if self.poke_due:
                    self.poke_due = False
                    self.poke(self.mode[len("after-") :])
                    self.poked_at = time.monotonic()
                now = time.monotonic()
                if now > deadline:
                    self.check(False, "the client finished within %d s" % TIMEOUT)
                    break
                if self.poked_at and self.acked == 0 and now - self.poked_at > REPAINT_TIMEOUT:
                    self.check(False, "the client repainted and waited for the ACK within %d s of the Expose" % REPAINT_TIMEOUT)
                    break
                ready, _, _ = select.select([out.fd, rep.fd], [], [], 1.0)
                if out.fd in ready:
                    for line in out.read():
                        self.on_stdout(line)
                    if out.eof:
                        self.check(False, "the client kept stdout open until the last ACK")
                        break
                if rep.fd in ready:
                    for line in rep.read():
                        print("gate: " + line, flush=True)
                        word, _, rest = line.partition(" ")
                        if word == "SURFACE":
                            self.window = rest.split("=", 1)[1]
                            self.poke("both")
                            os.write(control_fd, b"R")
                        elif word == "PRESENT":
                            for l in out.read():
                                self.on_stdout(l)
                            self.on_present(int(rest))
                            os.write(control_fd, b"R")
                        elif word == "WAIT":
                            if self.settled(int(rest.split()[0])):
                                self.acknowledge(proc)
                        elif word == "PUT-MISSING":
                            self.check(False, "the WSI issued a PutImage for present %s within 5 s" % rest)
            try:
                rc = proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                rc = None
            for line in out.read():
                self.on_stdout(line)
            self.check(rc == 0, "the client exited with status 0 (got %s)" % rc)
        finally:
            if proc.poll() is None:
                os.write(control_fd, b"R" * 16)
                proc.kill()
                proc.wait()
            err.close()
        want = ["DEVICE ", "DRIVER ", "WINDOW id="]
        protocol = len(self.stdout) == 3 + len(self.nonces) and all(self.stdout[i].startswith(w) for i, w in enumerate(want))
        protocol = protocol and self.stdout[3:] == ["PRESENTED nonce=%d" % n for n in self.nonces]
        self.check(protocol, "stdout is DEVICE, DRIVER, WINDOW and one PRESENTED line per nonce (%d lines)" % len(self.stdout))
        if self.mode.startswith("after-"):
            self.check(self.repaints[0] >= 1, "the Expose after PRESENTED nonce=%d made the client repaint (%d presents)" % (self.nonces[0], self.repaints[0]))
        else:
            self.check(self.presents == len(self.nonces), "the Expose events queued before the first present caused no extra present: %d presents for %d frames" % (self.presents, len(self.nonces)))
        print("EXPOSE_CHECK_FAIL" if self.failed else "EXPOSE_CHECK_PASS")
        return 1 if self.failed else 0


def main(argv):
    if len(argv) != 6 or argv[1] not in ("after-clear", "after-overlap", "before-first"):
        print(__doc__, file=sys.stderr)
        return 2
    nonces = [int(argv[4]), int(argv[5])]
    return Check(argv[1], argv[2], argv[3], nonces).run()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
