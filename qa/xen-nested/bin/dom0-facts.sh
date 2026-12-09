#!/bin/bash
# Record what the running nested dom0 reports, one evidence file per query.
# Usage: bin/dom0-facts.sh OUTDIR
set -euo pipefail
D=$(cd "$(dirname "$0")/.." && pwd)
out=$1
mkdir -p "$out"
exec </dev/null  # vm-ssh.sh would otherwise read this script's stdin
q() { "$D/bin/rec" "$out/$1.txt" "$D/vm-ssh.sh" "$2"; }
q dom0-xl-info 'xl info'
q dom0-uname 'uname -r; uname -a; cat /proc/cmdline; cat /proc/xen/capabilities'
q dom0-xl-list 'xl list'
q dom0-numa 'numactl -H; echo "--- /sys/devices/system/node"; ls /sys/devices/system/node; echo "online: $(cat /sys/devices/system/node/online)"; echo "possible: $(cat /sys/devices/system/node/possible)"; dmesg | grep -i numa'
q xl-info-numa 'xl info -n'
q dom0-services 'systemctl is-active xenstored.service xenconsoled.service xen-init-dom0.service xendomains.service xen-watchdog.service vport-sshd.service; systemctl --failed --no-legend; echo "--- swap"; swapon --show; free -m; echo "--- xen devices and modules"; ls -l /dev/xen; lsmod | grep -E "^xen|^xenfs"; echo "--- listening sockets"; ss -lntu; echo "--- root password field"; getent shadow root | cut -d: -f2'
