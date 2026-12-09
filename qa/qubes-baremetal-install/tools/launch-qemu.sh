#!/bin/bash
# QEMU launcher for the Qubes install target. Run as root in a transient unit:
#   systemd-run --unit=lending-install-qemu-<phase> -p Type=exec \
#       /srv/qubes-lab/runs/lending.QfgOPc8i/install/tools/launch-qemu.sh <install|firstboot>
# It repeats the target checks immediately before starting QEMU, refuses to start unless the
# udev quarantine lock is held, opens only the disk selected by serial, and drops QEMU to user
# debian after setup. No network listener is opened to the world: serial and QMP are unix sockets
# in vm/ (0700, root-owned sockets); the first boot forwards dom0 SSH to 127.0.0.1 only.
# The serial number never reaches a file: logged text passes through a redaction filter. QEMU's own
# -drive argument still names the by-id link, so the serial is in QEMU's argv while it runs.
set -euo pipefail
PHASE=${1:-}
case "$PHASE" in install|firstboot) ;; *) echo "usage: $0 install|firstboot"; exit 2 ;; esac
L=/srv/qubes-lab/runs/lending.QfgOPc8i/install
RUN=/srv/qubes-lab/runs/lending.QfgOPc8i
VM=$L/vm
LOGS=$L/logs
EV=$L/evidence
ISO=/srv/qubes-lab/qubes-iso/Qubes-R4.3.2-x86_64.iso
SSH_PORT=22422
[ "$(id -u)" = 0 ] || { echo "run as root: QEMU must open the target block device"; exit 1; }
ts=$(date -u +%Y%m%dT%H%M%SZ)
rec=$EV/launcher-$PHASE-$ts.txt
serial=$(tr -d '[:space:]' < "$RUN/recovery/TARGET_SERIAL")
[ -n "$serial" ]
# The filter reads the serial from the file itself, so the serial is never in a process's argv
# (ps); a sed -e "s/<serial>/..." filter exposed it for the whole QEMU run.
redact() { SERIAL_FILE="$RUN/recovery/TARGET_SERIAL" perl -pe 'BEGIN { open(my $f, "<", $ENV{SERIAL_FILE}) or die "TARGET_SERIAL: $!"; local $/; ($s = <$f>) =~ s/\s+//g; die "empty TARGET_SERIAL\n" unless length $s; $| = 1 } s/\Q$s\E/<serial>/g'; }
log() { printf '%s\n' "$*" | redact | tee -a "$rec"; }
install -o debian -g debian -m 0644 /dev/null "$rec"

log "# launcher $PHASE started $(date -u +%FT%TZ)"
# 1. repeat the target checks immediately before starting QEMU
if ! check=$("$L/tools/target-check.sh" 2>&1); then
    log "$check"; log "REFUSED: target check failed"; exit 1
fi
log "$check"
dev=$(sed -n 's/^target_dev=//p' <<< "$check")
shopt -s nullglob
links=(/dev/disk/by-id/nvme-*_"$serial")
[ "${#links[@]}" -eq 1 ] || { log "REFUSED: ${#links[@]} by-id links match the serial"; exit 1; }
link=${links[0]}
[ "$(readlink -f -- "$link")" = "$dev" ] || { log "REFUSED: the by-id link no longer resolves to $dev"; exit 1; }

# 2. the udev quarantine lock must be held on that disk
lockpid=$(systemctl show -p MainPID --value lending-install-disklock.service)
ino=$(stat -c %i -- "$dev")
if ! awk -v p="$lockpid" -v i="$ino" '$2 == "FLOCK" && $4 == "WRITE" && $5 == p && $6 ~ (":" i "$") {f = 1} END {exit !f}' /proc/locks; then
    log "REFUSED: lending-install-disklock.service (pid $lockpid) does not hold LOCK_EX on $dev"; exit 1
fi
log "udev quarantine: pid $lockpid holds LOCK_EX on $dev"
[ -f "$VM/OVMF_VARS.fd" ] || { log "REFUSED: private $VM/OVMF_VARS.fd missing"; exit 1; }
lbs=$(cat "/sys/block/${dev#/dev/}/queue/logical_block_size")
pbs=$(cat "/sys/block/${dev#/dev/}/queue/physical_block_size")

args=(
    -name "lending-install-$PHASE" -no-user-config -nodefaults
    -machine q35,accel=kvm -cpu host -smp 8 -m 16G
    # Without S3, OVMF does not mark 8-9 MiB as ACPI NVS; that range lies inside the PV dom0
    # kernel placement (2-64 MiB), and Linux halts with "Xen hypervisor allocated kernel memory
    # conflicts with E820 map".
    -global ICH9-LPC.disable_s3=1
    -drive if=pflash,format=raw,unit=0,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd
    -drive "if=pflash,format=raw,unit=1,file=$VM/OVMF_VARS.fd"
    -drive "file=$link,format=raw,if=none,id=t,cache=none"
    -device "nvme,drive=t,serial=qubestarget,logical_block_size=$lbs,physical_block_size=$pbs"
    -vga std -display none
    -chardev "socket,id=ser0,path=$VM/serial-$PHASE.sock,server=on,wait=off,logfile=$LOGS/serial-$PHASE.log,logappend=on"
    -serial chardev:ser0
    -qmp "unix:$VM/qmp-$PHASE.sock,server=on,wait=off"
    -pidfile "$VM/qemu-$PHASE.pid"
    -run-with user=debian
)
# With a QEMU boot order, OVMF connects only the listed devices: the CD-ROM needs a bootindex
# (after the kickstart disk) or GRUB on the kickstart disk cannot find the ISO volume.
if [ "$PHASE" = install ]; then
    args+=(
        -drive "file=$ISO,format=raw,if=none,id=cd,media=cdrom,readonly=on" -device ide-cd,drive=cd,bus=ide.1,bootindex=2
        -drive "file=$VM/oemdrv.img,format=raw,if=none,id=ks,readonly=on" -device virtio-blk-pci,drive=ks,bootindex=1
        -nic user,model=igb
    )
else
    args+=( -nic "user,model=igb,hostfwd=tcp:127.0.0.1:$SSH_PORT-:22" )
fi
log "qemu command (serial redacted):"
log "qemu-system-x86_64 ${args[*]}"
install -o debian -g debian -m 0644 /dev/null "$LOGS/serial-$PHASE.log.new" && mv -n "$LOGS/serial-$PHASE.log.new" "$LOGS/serial-$PHASE.log" || rm -f "$LOGS/serial-$PHASE.log.new"
qemu-system-x86_64 "${args[@]}" 2> >(redact >> "$LOGS/qemu-$PHASE.stderr.log") &
qpid=$!

# 3. record which block devices and images QEMU holds open (bounded wait for QEMU to open the target)
for _ in $(seq 120); do
    if ls -l "/proc/$qpid/fd" 2>/dev/null | grep -q " -> $dev\$"; then break; fi
    kill -0 "$qpid" 2>/dev/null || break
    sleep 0.5
done
log "files QEMU (pid $qpid) holds open, block devices and images:"
log "$(ls -l "/proc/$qpid/fd" 2>/dev/null | awk '{print $NF}' | grep -E '^/dev/(nvme|md|sd|vd|dm-|loop)|\.(iso|img|fd)$' | sort | uniq -c)"
log "process user after setup: $(ps -o user= -p "$qpid" 2>/dev/null || echo exited)"

set +e
wait "$qpid"
rc=$?
set -e
log "qemu exited rc=$rc at $(date -u +%FT%TZ)"
exit "$rc"
