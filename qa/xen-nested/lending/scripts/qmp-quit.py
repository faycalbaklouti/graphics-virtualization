#!/usr/bin/env python3
"""Stop QEMU over QMP ('quit') when dom0 cannot be reached for a clean poweroff.
Only for an overlay that is discarded afterwards (run-vm.sh --fresh).
Usage: qmp-quit.py QMP_SOCKET QEMU_PID"""
import json, os, socket, sys, time
s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.settimeout(10)
f = s.makefile('rw')
json.loads(f.readline())
for c in ('qmp_capabilities', 'quit'):
    f.write(json.dumps({'execute': c}) + '\n'); f.flush()
pid = int(sys.argv[2])
for _ in range(100):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        print('qmp-quit: QEMU pid %d exited' % pid)
        sys.exit(0)
    time.sleep(0.1)
print('qmp-quit: QEMU pid %d still running' % pid)
sys.exit(1)
