#!/bin/bash
# Runs in dom0 (vm-ssh.sh 'bash -s' < this file): print what is running now.
set -uo pipefail
KVER=7.4.0-rc6-privcmd-lending-gde92b31720a6
xl info | grep -E '^(xen_changeset|build_id|xen_commandline)'
echo "uname_r $(uname -r)"
echo "kernel_notes_hex $(od -An -v -tx1 /sys/kernel/notes | tr -d ' \n')"
echo "privcmd_build_id $(od -An -v -tx1 /sys/module/xen_privcmd/notes/.note.gnu.build-id | tr -d ' \n' | cut -c33-72)"
echo "privcmd_path $(modinfo -n xen-privcmd)"
sha256sum /boot/lab/xen.gz /boot/lab/vmlinuz /boot/lab/initrd.img "/lib/modules/$KVER/kernel/drivers/xen/xen-privcmd.ko" 2>&1
xl dmesg | grep -a -m2 -E 'build-id|Latest ChangeSet' || true
