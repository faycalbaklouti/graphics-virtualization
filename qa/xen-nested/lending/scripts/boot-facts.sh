#!/bin/bash
# Record what the running nested dom0 booted: entry, hypervisor, kernel, tools.
set -euo pipefail
cd /srv/qubes-lab/runs/lending.QfgOPc8i/nested
grep -a -m1 'nested-prep: GRUB entry' run/serial.log | tr -d '\r' || true
grep -a -m1 'nested-prep: dom0 ready' run/serial.log | tr -d '\r'
./vm-ssh.sh 'xl info; echo; uname -a; echo; xl list; echo; echo "xen-privcmd: $(modinfo -n xen-privcmd), running module build ID $(od -An -v -tx1 /sys/module/xen_privcmd/notes/.note.gnu.build-id | tr -d " \n" | cut -c33-72)"; lsmod | grep -E "^xen_" ; echo; sha256sum /usr/lib/x86_64-linux-gnu/libxenlight.so.4.23.0 /usr/sbin/xl /boot/lab/* /boot/control/*; echo; free -m; swapon --show; numactl -H | head -3; ls -d /sys/kernel/tracing/events/*privcmd* 2>&1; cat /sys/fs/cgroup/cgroup.subtree_control'
