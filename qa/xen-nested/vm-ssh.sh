#!/bin/bash
# Run a command as root in the nested dom0 and exit with its exit status.
# stdin, stdout and stderr pass through byte for byte (no pty).
# Usage: vm-ssh.sh COMMAND [ARG...]
#   The arguments are joined with spaces and run by root's shell in dom0, as
#   with ssh. Copy a file in: vm-ssh.sh 'cat > /path' < file
# Transport: SSH over the VM's virtio-serial port; its host end is the
# owner-only unix socket run/ssh.sock. The first call starts a multiplexing
# master connection that later calls share. VM_SSH_DIRECT=1 closes the master
# and uses a connection of its own (stop-vm.sh does this for the poweroff).
set -euo pipefail
D=$(cd "$(dirname "$0")" && pwd)
RUN=$D/run
if [ $# -eq 0 ]; then
  echo "usage: $0 COMMAND [ARG...]" >&2
  exit 2
fi
opts=(-F none -o BatchMode=yes -o IdentitiesOnly=yes -i "$D/keys/id_ed25519"
  -o UserKnownHostsFile="$D/keys/known_hosts" -o GlobalKnownHostsFile=/dev/null
  -o StrictHostKeyChecking=yes -o HostKeyAlias=nested-dom0
  -o ProxyCommand="socat - UNIX-CONNECT:$RUN/ssh.sock"
  -o ControlPath="$RUN/ssh-control" -o ServerAliveInterval=10 -o ServerAliveCountMax=3
  -o LogLevel=ERROR)
# QEMU serves one connection on run/ssh.sock at a time; the lock orders callers.
exec 9>"$RUN/ssh.lock"
flock 9
if [ "${VM_SSH_DIRECT:-0}" = 1 ]; then
  ssh "${opts[@]}" -O exit root@nested-dom0 2>/dev/null || true
  rm -f "$RUN/ssh-control"
  exec ssh "${opts[@]}" -o ControlMaster=no -o ControlPath=none -T root@nested-dom0 -- "$@"
fi
if ! ssh "${opts[@]}" -O check root@nested-dom0 2>/dev/null; then
  rm -f "$RUN/ssh-control"
  if ! ssh "${opts[@]}" -o ControlMaster=yes -o ControlPersist=yes -f -N root@nested-dom0 \
      </dev/null >/dev/null 2>>"$RUN/ssh-master.log" 9>&-; then
    echo "vm-ssh: cannot connect; last lines of run/ssh-master.log:" >&2
    tail -n 5 "$RUN/ssh-master.log" >&2
    exit 255
  fi
fi
exec 9>&-
exec ssh "${opts[@]}" -o ControlMaster=no -T root@nested-dom0 -- "$@"
