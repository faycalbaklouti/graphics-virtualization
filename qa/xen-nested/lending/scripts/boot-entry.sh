#!/bin/bash
# Boot the nested VM once into GRUB entry ID and prove which entry ran.
# The control entry's files and the GRUB menu must equal the prep's record
# (image/customize-record.txt). VM control comes from scripts/vmlib.sh: the
# poweroff goes through the existing ssh master, and a boot whose first ssh
# contact fails is retried once after a QMP restart.
# Usage: scripts/boot-entry.sh ID   (ID "lab" is the default entry)
set -euo pipefail
cd /srv/qubes-lab/runs/lending.QfgOPc8i/nested
. scripts/vmlib.sh
id=$1
want='320910a380b8b7344542d5ce62caf0b839c897478060ff2ae7aa8482dd52185a  /boot/grub/grub.cfg
9005d384d7f01033c9bfff22362961fce597974cc8955d1cc08b96b3fa48de31  /boot/control/xen.gz
1d041a799fbe403db42d6f7f5b446bf8f8ae61266b7884690fab0d84dcb144b0  /boot/control/vmlinuz
9d094e4bceae5db4d78f5fe9e659f1a26a7cd92c5bf9f8f1181adeb9a0e03221  /boot/control/initrd.img'
got=
for attempt in 1 2; do
  contact
  have=$(timeout 120 ./vm-ssh.sh 'sha256sum /boot/grub/grub.cfg /boot/control/xen.gz /boot/control/vmlinuz /boot/control/initrd.img')
  echo "$have"
  if [ "$have" != "$want" ]; then echo "the control entry or the GRUB menu differs from the prep's record"; exit 1; fi
  echo "control entry files and GRUB menu equal the prep's record"
  if [ "$id" != lab ]; then timeout 120 ./vm-ssh.sh "grub-reboot $id && grep next_entry /boot/grub/grubenv"; fi
  stop_vm || true
  ./run-vm.sh --wait
  got=$(grep -a -m1 'nested-prep: GRUB entry' run/serial.log | tr -d '\r')
  echo "serial: $got"
  if timeout 60 ./vm-ssh.sh true; then echo "ssh contact on the new boot (attempt $attempt)"; break; fi
  echo "no ssh contact on the new boot (attempt $attempt)"
  restart_vm
  got=
done
test "$got" = "nested-prep: GRUB entry $id"
timeout 120 ./vm-ssh.sh 'echo "grubenv: $(grep next_entry /boot/grub/grubenv)"; xl info | grep -E "xen_changeset|xen_commandline"; uname -r; sha256sum /boot/lab/xen.gz'
echo "BOOT ENTRY $id PASS"
