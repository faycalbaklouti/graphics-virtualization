#!/bin/bash
# live-final dom0, DIAGNOSTIC PF-2 (qa-r6-rulings "FOLLOW-UP PF-2"), outside lend-qa: gpu-a's shutdown time with its GPU server
# alive (control) and after `systemctl kill --signal=SIGKILL` of qubes-virtgpu-host@<xid> (test). Per run: each step's timestamp,
# the virtio backend's XenStore state just before the shutdown, gpu-a's new libxl log lines and the three units' journal for the run.
# gpu-a starts halted and ends halted. usage: d0-diag-pf2.sh
set -uo pipefail
. "$(dirname "$0")/d0-lib.sh"
VM=gpu-a; LOG=/var/log/libvirt/libxl/$VM.log
O=$R/diag/pf2-$(date -u +%H%M%S); mkdir -p "$O"
ts() { date -u +%H:%M:%S.%3N; }
units() { echo "host=$(systemctl is-active "qubes-virtgpu-host@$1.service") frontend=$(systemctl is-active "xen-vhost-frontend@$1.service") xenstore=$(systemctl is-active "qubes-virtgpu-xenstore@$1.service")"; }
echo "PF2_START $(ts) out=$O"
qvm-check --running -q "$VM" 2>/dev/null && gate "$VM is running"
[ "$(qvm-features "$VM" virtio-gpu)" = "native:$(qvm-prefs "$VM" uuid)" ] || gate "$VM is not opted in"
one() {
	local run=$1 t0 n0 xid i s0 s1 rc
	t0=$(date +%s); n0=$(wc -l < "$LOG" 2>/dev/null || echo 0)
	echo "== $run: qvm-start $VM at $(ts)"
	run qvm-start "$VM" || gate "$run: qvm-start"
	xid=$(xl domid "$VM")
	for i in $(seq 1 60); do
		[ "$(systemctl is-active "qubes-virtgpu-host@$xid.service")" = active ] && [ "$(systemctl is-active "xen-vhost-frontend@$xid.service")" = active ] && break
		sleep 1
	done
	echo "$run: xid=$xid at $(ts) after ${i} s: $(units "$xid")"
	[ "$(systemctl is-active "qubes-virtgpu-host@$xid.service")" = active ] && [ "$(systemctl is-active "xen-vhost-frontend@$xid.service")" = active ] || { qvm-shutdown --wait "$VM"; gate "$run: units not active"; }
	if [ "$run" = test ]; then
		echo "$run: systemctl kill --signal=SIGKILL qubes-virtgpu-host@$xid.service at $(ts)"
		systemctl kill --signal=SIGKILL "qubes-virtgpu-host@$xid.service"; echo "exit=$?"
		sleep 2
		echo "$run: 2 s later at $(ts): $(units "$xid")"
	fi
	echo "$run: before the shutdown at $(ts): /local/domain/0/backend/virtio/$xid/0/state = $(xenstore-read "/local/domain/0/backend/virtio/$xid/0/state" 2>&1); /local/domain/$xid/device/virtio/0/state = $(xenstore-read "/local/domain/$xid/device/virtio/0/state" 2>&1)"
	xenstore-ls -f "/local/domain/0/backend/virtio/$xid" > "$O/$run-backend-xenstore.txt" 2>&1
	s0=$(date +%s.%N); echo "$run: qvm-shutdown --wait $VM at $(ts)"
	TIMEFORMAT="$run: time real %3R s"
	time { timeout 300 qvm-shutdown --wait "$VM"; rc=$?; }
	s1=$(date +%s.%N)
	echo "$run: shutdown rc=$rc in $(awk -v a="$s0" -v b="$s1" 'BEGIN {printf "%.3f", b - a}') s, returned $(ts); $VM $(qvm-check --running -q "$VM" 2>/dev/null && echo running || echo halted); $(units "$xid")"
	sleep 2
	tail -n +$((n0 + 1)) "$LOG" > "$O/$run-libxl.log" 2>&1
	journalctl -o short-iso-precise --no-pager --since "@$t0" -u "xen-vhost-frontend@$xid.service" -u "qubes-virtgpu-host@$xid.service" -u "qubes-virtgpu-xenstore@$xid.service" > "$O/$run-journal.txt" 2>&1
	journalctl -o short-iso-precise --no-pager --since "@$t0" -u "xen-vhost-frontend@$xid.service" > "$O/$run-frontend-journal.txt" 2>&1
	echo "$run: libxl new lines $(wc -l < "$O/$run-libxl.log"), matching device_backend_callback|unable to remove|error: $(grep -c -E 'device_backend_callback|unable to remove|error' "$O/$run-libxl.log")"
	grep -E 'device_backend_callback|unable to remove|error' "$O/$run-libxl.log" | cut -c1-230 | head -n 5
	echo "$run: journal lines $(wc -l < "$O/$run-journal.txt"); the frontend's last:"
	tail -n 4 "$O/$run-frontend-journal.txt" | cut -c1-230
}
one control
one test
if qvm-check --running -q "$VM" 2>/dev/null; then run qvm-kill "$VM"; echo "WARN $VM was still running and was killed"; fi
echo "PF2_END $(ts) $VM $(qvm-check --running -q "$VM" 2>/dev/null && echo running || echo halted)"
finish 0
