#!/bin/bash
# Hold an exclusive BSD lock (flock LOCK_EX) on the install target for the whole
# install / first-boot / offline-check window. systemd-udevd does not re-read the partition
# table of, and defers events for, a whole disk that another process holds LOCK_EX on
# (systemd "block device locking"). So while QEMU writes the disk, the host never re-reads
# the new partition table, never auto-activates the new LVM volume group (host lvm2 runs
# with event_activation=1 and an accept-all filter) and never runs mdadm --incremental on it.
# Run as root in a transient unit:  systemd-run --unit=lending-install-disklock -p Type=exec <this>
# Stop the unit to release the lock.
set -euo pipefail
L=/srv/qubes-lab/runs/lending.QfgOPc8i/install
out=$("$L/tools/target-check.sh") || { echo "$out"; exit 1; }
echo "$out"
dev=$(sed -n 's/^target_dev=//p' <<< "$out")
echo "holding LOCK_EX on $dev until this unit stops"
exec flock --exclusive --nonblock "$dev" sleep infinity
