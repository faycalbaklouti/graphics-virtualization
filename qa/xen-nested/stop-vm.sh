#!/bin/bash
# Power the nested-prep VM off from inside: 'systemctl poweroff' in dom0, then
# wait for QEMU's SHUTDOWN event (up to 300 s) and for QEMU to exit (60 s).
set -euo pipefail
D=$(cd "$(dirname "$0")" && pwd)
exec python3 - "$D" <<'EOF'
import json, os, socket, subprocess, sys, time

D = sys.argv[1]
RUN = os.path.join(D, "run")
pid = int(open(os.path.join(RUN, "qemu.pid")).read())
os.kill(pid, 0)
qmp = socket.socket(socket.AF_UNIX)
qmp.connect(os.path.join(RUN, "qmp.sock"))
qmp.settimeout(300)
f = qmp.makefile("rw")
json.loads(f.readline())  # greeting
f.write('{"execute": "qmp_capabilities"}\n')
f.flush()
while "return" not in json.loads(f.readline()):
    pass
r = subprocess.run([os.path.join(D, "vm-ssh.sh"), "systemctl poweroff"],
                   env={**os.environ, "VM_SSH_DIRECT": "1"})
print(f"stop-vm: 'systemctl poweroff' in dom0 returned {r.returncode}")
for line in f:
    msg = json.loads(line)
    if msg.get("event") == "SHUTDOWN":
        print("stop-vm: QMP", json.dumps(msg, sort_keys=True))
        break
else:
    sys.exit("stop-vm: QMP closed without a SHUTDOWN event")
deadline = time.monotonic() + 60
while True:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        break
    if time.monotonic() > deadline:
        sys.exit(f"stop-vm: QEMU pid {pid} still running 60 s after SHUTDOWN")
    time.sleep(0.5)
print(f"stop-vm: QEMU pid {pid} exited")
EOF
