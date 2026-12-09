#!/usr/bin/env python3
"""Power the nested VM down over QMP when dom0 is unreachable: ACPI power
button first (system_powerdown), and only if no SHUTDOWN event arrives within
90 s, a hard reset (system_reset), after which the VM boots its default entry.
Usage: qmp-recover.py QMP_SOCKET"""
import json, socket, sys, time
s = socket.socket(socket.AF_UNIX)
s.connect(sys.argv[1])
buf = b''


def readline(deadline):
    global buf
    while b'\n' not in buf:
        left = deadline - time.monotonic()
        if left <= 0:
            return None
        s.settimeout(min(1.0, left))
        try:
            chunk = s.recv(65536)
        except socket.timeout:
            continue
        if not chunk:
            return None
        buf += chunk
    line, buf = buf.split(b'\n', 1)
    return json.loads(line)


def send(c):
    s.sendall((json.dumps({'execute': c}) + '\n').encode())


def wait(names, seconds):
    deadline = time.monotonic() + seconds
    while True:
        m = readline(deadline)
        if m is None or m.get('event') in names or ('return' in m and 'return' in names):
            return m


readline(time.monotonic() + 10)            # greeting
send('qmp_capabilities')
wait(('return',), 10)
send('system_powerdown')
print('qmp: system_powerdown sent')
m = wait(('SHUTDOWN',), 90)
if m:
    print('qmp: SHUTDOWN after the power button:', json.dumps(m, sort_keys=True))
    sys.exit(0)
print('qmp: no SHUTDOWN within 90 s; system_reset')
send('system_reset')
m = wait(('RESET',), 10)
print('qmp: RESET event:', json.dumps(m, sort_keys=True) if m else 'none seen')
sys.exit(10)
