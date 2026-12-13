#!/bin/bash
# Lane secnative's live test in dom0 of amd2-qubes (bare-metal Qubes R4.3.2, r9 installed), as root:
#   secnative-live.sh install before|after   drop-in for qubes-virtgpu-host@.service: always the
#                                            guard boundary-amdgpu.so; "after" also runs the
#                                            patched server and libvirglrenderer from $D
#   secnative-live.sh run QUBE before|after  starts the opted-in, halted QUBE, runs the media probe
#                                            and vainfo in it, reads the server's journal, shuts
#                                            QUBE down, prints CHECK lines and a VERDICT
#   secnative-live.sh remove                 removes the drop-in and $D, checks rpm -V
# The guard stops at the ioctl boundary every submission that names an engine other than GFX,
# COMPUTE or DMA, so no media engine runs in either case; "run" refuses to start the probe when
# the guard is not mapped in the server.
set -uo pipefail
T=$(cd "$(dirname "$0")" && pwd)
D=/usr/local/lib/qubes-virtgpu-secnative
DROP=/run/systemd/system/qubes-virtgpu-host@.service.d
UNITFILE=/usr/lib/systemd/system/qubes-virtgpu-host@.service
R9LIB=/usr/lib64/qubes-virtgpu/libvirglrenderer.so.1.11.0

[ "$(id -u)" = 0 ] || { echo "SETUP-ERROR run as root in dom0"; exit 2; }

install_mode() {
  local mode=$1
  (cd "$T" && sha256sum -c --quiet SHA256SUMS) || { echo "SETUP-ERROR tool checksums"; exit 2; }
  [ -e "$DROP/50-secnative.conf" ] && { echo "SETUP-ERROR a secnative drop-in is installed; run remove first"; exit 2; }
  install -d -m 0755 "$D" "$DROP"
  install -m 0755 "$T/boundary-amdgpu.so" "$D/"
  {
    echo '[Service]'
    echo "Environment=LD_PRELOAD=$D/boundary-amdgpu.so"
    if [ "$mode" = after ]; then
      install -m 0755 "$T/qubes-virtgpu-host" "$T/libvirglrenderer.so.1.11.0" "$D/"
      ln -sf libvirglrenderer.so.1.11.0 "$D/libvirglrenderer.so.1"
      local exec_line
      exec_line=$(grep -E '^ExecStart=/usr/bin/qubes-virtgpu-host ' "$UNITFILE")
      [ "$(printf '%s\n' "$exec_line" | grep -c .)" = 1 ] || { echo "SETUP-ERROR no single r9 ExecStart line"; exit 2; }
      echo "Environment=LD_LIBRARY_PATH=$D"
      echo 'ExecStart='
      echo "${exec_line/\/usr\/bin\/qubes-virtgpu-host/$D/qubes-virtgpu-host}"
    fi
  } > "$DROP/50-secnative.conf"
  echo "$mode" > "$D/MODE"
  systemctl daemon-reload
  echo "installed $mode:"; cat "$DROP/50-secnative.conf"
}

remove_all() {
  rm -f "$DROP/50-secnative.conf"
  rmdir --ignore-fail-on-non-empty "$DROP" 2>/dev/null
  rm -rf "$D"
  systemctl daemon-reload
  local clean=1 left
  if rpm -V qubes-virtgpu-dom0; then echo "rpm -V qubes-virtgpu-dom0: clean"; else echo "rpm -V qubes-virtgpu-dom0: CHANGED"; clean=0; fi
  left=$(systemctl cat qubes-virtgpu-host@.service | grep -c 'secnative')
  echo "secnative lines left in the unit: $left"
  [ "$clean" = 1 ] && [ "$left" = 0 ]
}

failed=0
check() {
  local name=$1 ok=$2 detail=$3
  if [ "$ok" = 1 ]; then echo "CHECK $name PASS $detail"; else echo "CHECK $name FAIL $detail"; failed=$((failed + 1)); fi
}

run_mode() {
  local qube=$1 mode=$2
  [ "$(cat "$D/MODE" 2>/dev/null)" = "$mode" ] || { echo "SETUP-ERROR install $mode first"; exit 2; }
  [ -n "$(qvm-features "$qube" virtio-gpu 2>/dev/null)" ] || { echo "SETUP-ERROR $qube is not opted in (feature virtio-gpu)"; exit 2; }
  qvm-check --quiet --running "$qube" 2>/dev/null && { echo "SETUP-ERROR $qube is running; shut it down first"; exit 2; }
  local out
  out=/root/secnative-live/$mode-$(date -u +%Y%m%dT%H%M%SZ)
  mkdir -p "$out"
  exec > >(tee "$out/run.log") 2>&1
  local start
  start=$(date -u '+%Y-%m-%d %H:%M:%S')
  echo "host: $(hostname) boot_id: $(cat /proc/sys/kernel/random/boot_id) kernel: $(uname -r)"
  echo "tier: bare-metal Qubes R4.3.2 (amd2-qubes); mode $mode; qube $qube; started $start UTC"
  rpm -q qubes-virtgpu-dom0 xen-hypervisor kernel-latest | paste -sd' '
  cp "$DROP/50-secnative.conf" "$out/"

  qvm-start "$qube" || { echo "SETUP-ERROR qvm-start $qube"; exit 2; }
  local xid unit pid
  xid=$(qvm-prefs "$qube" xid)
  unit=qubes-virtgpu-host@$xid.service
  pid=$(systemctl show -p MainPID --value "$unit")
  echo "server unit $unit pid $pid exe $(readlink "/proc/$pid/exe")"
  grep -E 'boundary-amdgpu|libvirglrenderer' "/proc/$pid/maps" | awk '{print $6}' | sort -u > "$out/server-maps.txt"
  cat "$out/server-maps.txt"
  local guard=0 lib=0 want_lib=$R9LIB
  [ "$mode" = after ] && want_lib=$D/libvirglrenderer.so.1.11.0
  grep -qx "$D/boundary-amdgpu.so" "$out/server-maps.txt" && guard=1
  grep -qx "$want_lib" "$out/server-maps.txt" && lib=1
  check guard-mapped-in-server "$guard" "$D/boundary-amdgpu.so"
  check library-under-test "$lib" "$want_lib"
  if [ "$guard" != 1 ] || [ "$lib" != 1 ]; then
    echo "SETUP-ERROR the probe does not run without the guard and the library under test"
    qvm-shutdown --wait "$qube"; exit 2
  fi

  qvm-run -p "$qube" 'cat > /tmp/guest-media-probe && chmod 0755 /tmp/guest-media-probe' < "$T/guest-media-probe"
  qvm-run -p "$qube" 'readlink -f /sys/class/drm/renderD128/device/driver' > "$out/guest-node.txt" 2>&1
  echo "guest renderD128 driver: $(cat "$out/guest-node.txt")"
  qvm-run -p "$qube" '/tmp/guest-media-probe /dev/dri/renderD128' > "$out/probe.txt" 2>&1
  echo "probe exit $?"; cat "$out/probe.txt"
  qvm-run -p "$qube" 'command -v vainfo && LIBVA_DRIVER_NAME=radeonsi vainfo --display drm --device /dev/dri/renderD128' > "$out/vainfo.txt" 2>&1
  local va_rc=$?
  echo "vainfo exit $va_rc; first lines:"; head -n 8 "$out/vainfo.txt"
  qvm-run -p "$qube" 'command -v glxinfo > /dev/null && DISPLAY=:0 glxinfo -B | grep -E "OpenGL renderer"' > "$out/glxinfo.txt" 2>&1
  echo "OBS guest $(cat "$out/glxinfo.txt")"
  local active
  active=$(systemctl is-active "$unit")
  journalctl --sync
  journalctl -o cat -u "$unit" --since "$start" > "$out/server-journal.txt"
  journalctl -k -o cat --since "$start" | grep -i -E 'amdgpu.*(error|fault|reset|timeout|hang)|ring .* timeout|gpu reset' > "$out/kernel-gpu-errors.txt"
  qvm-shutdown --wait "$qube"

  local vld enc boundary refused gfx hidden caps
  vld=$(grep -c 'VAEntrypointVLD' "$out/vainfo.txt")
  enc=$(grep -c -E 'VAEntrypointEnc' "$out/vainfo.txt")
  boundary=$(grep -c 'BOUNDARY amdgpu: a submission naming IP type 6 ' "$out/server-journal.txt")
  refused=$(grep -c 'IB for IP type 6, which the guest may not use' "$out/server-journal.txt")
  gfx=$(grep -c '^CHECK guest-graphics-engines-visible PASS' "$out/probe.txt")
  hidden=$(grep -c '^CHECK guest-media-engines-hidden PASS' "$out/probe.txt")
  caps=$(grep -c '^CHECK guest-video-caps-empty PASS' "$out/probe.txt")
  echo "OBS vainfo decode entrypoints $vld, encode entrypoints $enc; server journal: boundary lines $boundary, refusal lines $refused"
  check vainfo-ran "$( { grep -q 'vainfo: VA-API version' "$out/vainfo.txt" || grep -q 'vaInitialize failed' "$out/vainfo.txt"; } && echo 1 || echo 0)" "exit $va_rc"
  check guest-graphics-engines-visible "$gfx" "GFX, COMPUTE and DMA rings visible to the guest"
  check server-active-after-probe "$([ "$active" = active ] && echo 1 || echo 0)" "$active"
  check no-kernel-gpu-errors "$([ -s "$out/kernel-gpu-errors.txt" ] && echo 0 || echo 1)" "$(wc -l < "$out/kernel-gpu-errors.txt") lines"
  if [ "$mode" = before ]; then
    check media-engines-visible-before "$([ "$hidden" = 0 ] && echo 1 || echo 0)" "the probe sees VCN rings"
    check video-caps-present-before "$([ "$caps" = 0 ] && echo 1 || echo 0)" "the probe sees decode codecs"
    check vainfo-decode-profiles-before "$([ "$vld" -gt 0 ] && echo 1 || echo 0)" "$vld"
    check vcn-submission-reached-kernel-boundary "$([ "$boundary" -gt 0 ] && echo 1 || echo 0)" "$boundary"
  else
    check media-engines-hidden "$hidden" "the probe sees no media ring"
    check video-caps-empty "$caps" "the probe sees no decode codec"
    check vainfo-no-decode-profile "$([ "$vld" = 0 ] && echo 1 || echo 0)" "$vld"
    check vcn-submission-refused-by-virglrenderer "$([ "$refused" -gt 0 ] && echo 1 || echo 0)" "$refused"
    check vcn-submission-not-at-kernel-boundary "$([ "$boundary" = 0 ] && echo 1 || echo 0)" "$boundary"
  fi
  echo "VERDICT $mode $([ "$failed" = 0 ] && echo PASS || echo FAIL) ($failed failed) record $out"
  [ "$failed" = 0 ]
}

case "${1:-}" in
  install) case "${2:-}" in before|after) install_mode "$2" ;; *) echo "usage: $0 install before|after"; exit 2 ;; esac ;;
  run) case "${3:-}" in before|after) run_mode "$2" "$3" ;; *) echo "usage: $0 run QUBE before|after"; exit 2 ;; esac ;;
  remove) remove_all ;;
  *) echo "usage: $0 install before|after | run QUBE before|after | remove"; exit 2 ;;
esac
