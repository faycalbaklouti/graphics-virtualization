#!/bin/bash
# Copy the upstream lanes' artifacts into inputs/ (read-only, 0444) and prove
# every copy by sha256 against the value the lane's HANDOFF.md or sum file names.
# Usage: scripts/copy-inputs.sh
set -euo pipefail
L=/srv/qubes-lab/runs/lending.QfgOPc8i
N=$L/nested
X=$N/inputs/xen-r1          # xen lane round 1, final head b8c34285628a, CONFIG_DEBUG=y build
K=$N/inputs/privcmd-r2      # privcmd lane round 2, final head 6ced75c76b17
mkdir -p "$X" "$K"
copy() { # SRC DST SHA256
  rm -f "$2"
  install -m 0444 "$1" "$2"
  local have
  have=$(sha256sum "$2" | cut -d' ' -f1)
  if [ "$have" != "$3" ]; then echo "MISMATCH $2: have $have, want $3"; exit 1; fi
  echo "OK $have  ${2#$N/}  <- ${1#$L/}"
}
copy $L/xen/art/debug-y/xen.gz   $X/xen.gz   61e2622adc5dbff7a33f0963449884af09448d683201f9bfccd418e24af0f4d5
copy $L/xen/art/debug-y/xen-syms $X/xen-syms bce63729e010e90768076bc809b03a56e91b18ad42ae97054db8109aa8f40790
copy $L/xen/art/debug-y/xen      $X/xen      26c6083bef17c094bf4a4dcbba91077e5ce93072c18b0cab22abb1aac627cd08
copy $L/xen/art/debug-y/config   $X/config   4b11c86d87dca3c3846e2310518354d2ec8ddeaba5a8d461a6b47b1415f268a8
V=7.4.0-rc6-privcmd-lending-g6ced75c76b17
copy $L/privcmd/art/bzImage-$V              $K/bzImage-$V              deae20d621efef1781470c8fc917bd1e7326b4601b2acb47109c8d674e58c75f
copy $L/privcmd/art/modules-$V.tar.xz       $K/modules-$V.tar.xz       fd6b476cc7af55e1cbe5e6b0d697676899c78a7dadef957942b07b808ef5f79e
copy $L/privcmd/art/config-$V               $K/config-$V               3e3c630f4ad3e7702b9a227da06d908f6c9882523b4908cedf8c05626d777245
copy $L/privcmd/art/System.map-$V           $K/System.map-$V           f6e560b20c8c44176f7983cdcc6889a6380b12a38e7097da1f05bf302939c53a
copy $L/privcmd/art/BUILD-INFO              $K/BUILD-INFO              9f9d434fb03ad3a0fbdba22a0d04b9ce7f1b41381b66ed16b6607da27b3b8440
echo "--- xen.gz: gunzip equals xen, build IDs"
cmp <(zcat $X/xen.gz) $X/xen && echo "gunzip(xen.gz) == xen"
echo "xen-syms build ID: $(readelf -n $X/xen-syms | awk '/Build ID/ {print $3}') (want 55dfd0443d71abce16fffff29cef1a18d2dd3815)"
echo "xen build ID:      $(readelf -n $X/xen | awk '/Build ID/ {print $3}')"
test "$(readelf -n $X/xen-syms | awk '/Build ID/ {print $3}')" = 55dfd0443d71abce16fffff29cef1a18d2dd3815
grep -E '^CONFIG_(DEBUG|MEM_LENDING|HVM|IOREQ_SERVER|TRACEBUFFER)=' $X/config
echo "--- privcmd kernel config: options the test bed needs"
for o in XEN_PV XEN_DOM0 HVC_XEN BLK_DEV_INITRD RD_ZSTD EXT4_FS VIRTIO_PCI VIRTIO_BLK VIRTIO_CONSOLE \
         XEN_DEV_EVTCHN XEN_GNTDEV XEN_PRIVCMD XEN_PRIVCMD_LEND XENFS SWAP COMPACTION MIGRATION \
         MEMFD_CREATE FTRACE EVENT_TRACING MMU_NOTIFIER HMM_MIRROR; do
  line=$(grep -E "^CONFIG_$o=(y|m)$" "$K/config-$V") || { echo "MISSING CONFIG_$o"; exit 1; }
  echo "$line"
done
echo "--- modules tarball"
tar -tJf "$K/modules-$V.tar.xz" | grep -c '\.ko' | sed 's/^/module files: /'
tar -tJf "$K/modules-$V.tar.xz" | grep -E 'xen-privcmd|xen-evtchn|xen-gntdev|xenfs' 
cat "$K/BUILD-INFO"
(cd $N/inputs && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum) > $N/inputs/SHA256SUMS
echo "COPY INPUTS PASS"
