#!/usr/bin/python3
"""TEST DOUBLE of the nested machine for tests/test-nested-runner.sh: it
stands in for qemu-system-x86_64, listens on the e2e.exec console socket and
answers each step the way a dom0 would, with the exit status that
FAKE_RC_<STEP> names (default 0). It runs nothing it receives.

FAKE_SPLIT_RC=1 sends each step's exit status only after the driver has
read the marker before it, FAKE_NO_LOGS=1 leaves the logs out of COLLECT's
output, FAKE_TRACE names a file that gets each step's label and POWEROFF,
and FAKE_SCRIPTS a directory that gets each step's script as received
(<LABEL>.sh)."""

import base64
import fcntl
import io
import os
import re
import socket
import struct
import sys
import tarfile
import termios
import time


def trace(word):
    if os.environ.get("FAKE_TRACE"):
        with open(os.environ["FAKE_TRACE"], "a", encoding="ascii") as f:
            f.write(word + "\n")


def drained(conn):
    """Wait, 5 s at most, until the driver has read all that was sent
    (SIOCOUTQ, the bytes it has not read yet, is 0)"""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if struct.unpack("i", fcntl.ioctl(conn.fileno(), termios.TIOCOUTQ, b"\0" * 4))[0] == 0:
            return
        time.sleep(0.01)

args = sys.argv[1:]
path = next(
    re.search(r"path=([^,]+)", a).group(1) for a in args if a.startswith("socket,id=ch1,")
)
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
srv.bind(path)
srv.listen(1)
conn, _ = srv.accept()
if os.environ.get("FAKE_NO_READY") != "1":
    conn.sendall(b"booting\nE2E_DOM0_READY\n")

INTEG_LOG = os.environ.get(
    "FAKE_INTEG_LOG",
    "test_000 (qubes.tests.integ.virtio_gpu.TC_00_VirtioGPU_t) ... ok\n"
    "\n----------------------------------------------------------------------\n"
    "Ran 9 tests in 412.1s\n\nOK\n",
)
buf = b""
while True:
    chunk = conn.recv(65536)
    if not chunk:
        break
    buf += chunk
    while b"\n" in buf:
        line, buf = buf.split(b"\n", 1)
        text = line.decode()
        if text.startswith("qvm-shutdown --all"):
            trace("POWEROFF")
            conn.close()
            sys.exit(0)
        m = re.match(r"printf '%s' '([A-Za-z0-9+/=]*)' \| base64 -d > /tmp/vgci_([A-Z]+)\.sh", text)
        if not m:
            conn.sendall(b"unexpected command\n")
            continue
        script, label = base64.b64decode(m.group(1)).decode(), m.group(2)
        trace(label)
        if os.environ.get("FAKE_SCRIPTS"):
            with open(os.path.join(os.environ["FAKE_SCRIPTS"], label + ".sh"), "w", encoding="utf-8") as f:
                f.write(script)
        out = "fake {} ({} script bytes)\n".format(label, len(script))
        if label == "COLLECT" and os.environ.get("FAKE_NO_LOGS") != "1":
            blob = io.BytesIO()
            with tarfile.open(fileobj=blob, mode="w:gz") as tar:
                data = INTEG_LOG.encode()
                info = tarfile.TarInfo("integ.log")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            out += "__VGCI_LOGS_BEGIN__\n{}\n__VGCI_LOGS_END__\n".format(
                base64.encodebytes(blob.getvalue()).decode()
            )
        rc = int(os.environ.get("FAKE_RC_" + label, "0"))
        done = "__VGCI_DONE_{}__:".format(label)
        if os.environ.get("FAKE_SPLIT_RC") == "1":
            conn.sendall((out + done).encode())
            drained(conn)
            conn.sendall("{}\n".format(rc).encode())
        else:
            conn.sendall((out + done + "{}\n".format(rc)).encode())
