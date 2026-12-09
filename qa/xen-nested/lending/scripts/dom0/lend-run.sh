#!/bin/bash
# Run one lendtest scenario against a fresh borrower (runs in dom0, as root).
# Records xentrace (TRC_MEM class: the lending events TRC_MEM+32..41) and the
# privcmd tracepoints (ftrace, per-CPU buffers, mono clock) when the running
# kernel has them.
# Usage: lend-run.sh SCENARIO NAME OUTDIR [ARG]
set -euo pipefail
sc=$1 name=$2 out=$3 arg=${4:-}
L=/root/lend
T=/sys/kernel/tracing
cfg=$L/lend-borrower.cfg
mkdir -p "$out"
echo "lend-run: scenario $sc, borrower $name, output $out"
if xl domid "$name" >/dev/null 2>&1; then
  echo "lend-run: domain $name exists already" >&2
  exit 1
fi
{
  echo "kernel: $(uname -r)"
  xl info | grep -E '^(xen_version|xen_changeset|xen_commandline|virt_caps|nr_cpus|cpu_mhz|free_memory)'
  echo "xen-privcmd: $(modinfo -n xen-privcmd), running module build ID $(od -An -v -tx1 /sys/module/xen_privcmd/notes/.note.gnu.build-id | tr -d ' \n' | cut -c33-72)"
  sha256sum /usr/sbin/xl /usr/lib/x86_64-linux-gnu/libxenlight.so.4.23.0 /usr/sbin/xentrace \
    $L/lendtest $L/vmlinuz $L/initrd-lend.cpio.gz $cfg /boot/lab/xen.gz /boot/lab/vmlinuz
} > "$out/versions.txt" 2>&1
xl dmesg > "$out/xl-dmesg-before.txt"
dmesg > "$out/dmesg-before.txt"
rm -f "/var/log/xen/console/guest-$name.log"

ev=$(ls -d $T/events/*privcmd* 2>/dev/null | head -1 || true)
if [ -n "$ev" ]; then
  echo 0 > $T/tracing_on
  echo > $T/trace
  echo 32768 > $T/buffer_size_kb
  echo mono > $T/trace_clock
  echo 1 > "$ev/enable"
  echo 1 > $T/tracing_on
  echo "lend-run: ftrace events $(ls "$ev" | grep -v -E '^(enable|filter)$' | tr '\n' ' ')"
else
  echo "lend-run: the running kernel has no privcmd tracepoints"
fi

# 2048 pages per CPU and a 20 ms poll: a window open or close writes ~262144 p2m records in one burst.
xentrace -D -e 0x0010f000 -S 2048 -s 20 "$out/xentrace.bin" < /dev/null > "$out/xentrace.stdout" 2> "$out/xentrace.stderr" &
xt=$!
cleanup() { # also on errors: stop tracing, stop xentrace, remove a leftover borrower
  [ -n "$ev" ] && echo 0 > $T/tracing_on
  if kill -0 $xt 2>/dev/null; then kill -INT $xt; wait $xt || true; fi
  if xl domid "$name" >/dev/null 2>&1; then
    echo "lend-run: $name still exists; destroying it"
    xl destroy "$name" || true
  fi
}
trap cleanup EXIT
# xentrace enables tracing, then maps the buffers through privcmd; wait for the map.
for _ in $(seq 300); do
  grep -q /dev/xen/privcmd /proc/$xt/maps 2>/dev/null && break
  kill -0 $xt 2>/dev/null || { echo "lend-run: xentrace exited"; cat "$out/xentrace.stderr"; exit 1; }
  sleep 0.1
done
grep -q /dev/xen/privcmd /proc/$xt/maps
echo "lend-run: xentrace pid $xt has mapped the trace buffers"

xl create -p "$cfg" "name=\"$name\"" > "$out/xl-create.txt" 2>&1
domid=$(xl domid "$name")
echo "lend-run: $name is domain $domid, created paused"
con=/var/log/xen/console/guest-$name.log
xenstore-ls -f /local/domain/0/backend/virtio/$domid > "$out/xenstore-virtio.txt" 2>&1 || true

rc=0
taskset -c 0 $L/lendtest "$sc" "$domid" "$name" "$con" $arg > "$out/lendtest.log" 2>&1 || rc=$?
echo "lend-run: lendtest exit $rc"
grep -E 'LT RESULT|LT CHECK .* FAIL$' "$out/lendtest.log" || true

cleanup
trap - EXIT
cp "$con" "$out/console.log" 2>/dev/null || echo "lend-run: the borrower printed nothing (no console log)"
xl dmesg > "$out/xl-dmesg-after.txt"
dmesg > "$out/dmesg-after.txt"
xl list > "$out/xl-list-after.txt" 2>&1
if [ -n "$ev" ]; then
  for c in $T/per_cpu/cpu*; do cat "$c/trace" > "$out/ftrace-$(basename "$c").txt"; done
  cat $T/trace > "$out/ftrace-merged.txt"
  cat "$ev"/*/format > "$out/ftrace-formats.txt"
  echo 0 > "$ev/enable"
  echo > $T/trace
fi
ls -la "$out" | tail -n +2
exit $rc
