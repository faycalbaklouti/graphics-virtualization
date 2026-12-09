#!/usr/bin/env python3
"""Drain stale client bytes from the nested dom0's virtio-serial ssh port.

The prep's vport-sshd starts one 'sshd -i' per host connection and drains the
port only after killing a hung sshd.  An sshd that exits on a protocol error
leaves the rest of the failed client's bytes in the guest's port queue, and the
next sshd reads them as its client's identification line.  While this script
stays connected and sends nothing, the relay keeps starting sshds; each one
consumes stale bytes and exits.  The queue is empty when the server's banner is
followed by silence: no "Invalid SSH identification string", no KEXINIT.
Usage: drain-ssh-port.py SOCKET [ROUNDS]
"""
import socket, sys, time

BANNER = b'SSH-2.0-OpenSSH_'
sock_path = sys.argv[1]
rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 5
for r in range(1, rounds + 1):
    s = socket.socket(socket.AF_UNIX)
    s.connect(sock_path)
    s.settimeout(1.0)
    data, last = b'', time.monotonic()
    start = last
    while time.monotonic() - start < 60:
        try:
            chunk = s.recv(65536)
        except socket.timeout:
            chunk = None
        if chunk == b'':
            break
        if chunk:
            data += chunk
            last = time.monotonic()
        # Quiet for 8 s after a bare banner: this sshd waits for us.
        tail = data[data.rfind(BANNER):] if BANNER in data else b''
        if tail and tail.endswith(b'\r\n') and tail.count(b'\n') == 1 and time.monotonic() - last > 8:
            break
    s.close()
    sessions = data.count(BANNER)
    invalid = data.count(b'Invalid SSH identification string')
    tail = data[data.rfind(BANNER):] if BANNER in data else b''
    clean = bool(tail) and tail.endswith(b'\r\n') and tail.count(b'\n') == 1
    print('round %d: %d bytes, %d sshd sessions, %d "Invalid SSH identification string", last session %s'
          % (r, len(data), sessions, invalid, 'bare banner (queue empty)' if clean else repr(tail[:60])))
    sys.stdout.flush()
    if clean:
        print('DRAIN DONE')
        sys.exit(0)
    time.sleep(3)
print('DRAIN INCOMPLETE')
sys.exit(1)
