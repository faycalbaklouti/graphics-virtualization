#!/bin/bash
# Round 3 inputs: copy the xen lane's round-3 hypervisor (art/debug-y, branch
# lending at 4de49e4944dc, PASS XEN-R3) and the privcmd lane's round-3 dom0
# kernel (art, branch lending-r3 = de92b31720a6, PASS PRIVCMD-R3) into inputs/,
# 0444, each pinned by the sha256 its lane names (xen/HANDOFF.md "Round 3",
# art/SHA256SUMS-and-build-ids.txt; privcmd/HANDOFF.md "Round 3"). Then check
# that tools-r3 is the libxl lane's round 3 and still equals its own sums.
# Usage: scripts/copy-inputs-r3.sh
set -euo pipefail
L=/srv/qubes-lab/runs/lending.QfgOPc8i
N=$L/nested
X=$N/inputs/xen-r3
K=$N/inputs/privcmd-r3
V=7.4.0-rc6-privcmd-lending-gde92b31720a6
mkdir -p "$X" "$K"
copy() { # SRC DST SHA256
  rm -f "$2"
  install -m 0444 "$1" "$2"
  local have
  have=$(sha256sum "$2" | cut -d' ' -f1)
  if [ "$have" != "$3" ]; then echo "MISMATCH $2: have $have, want $3"; exit 1; fi
  echo "OK $have  ${2#$N/}  <- ${1#$L/}"
}
echo "--- xen round 3 (debug=y), branch lending at $(git -C $L/xen/xen rev-parse lending)"
test "$(git -C $L/xen/xen rev-parse lending)" = 4de49e4944dc9d17f983ae4d2c7702280830f449
copy $L/xen/art/debug-y/xen.gz   $X/xen.gz   a58f7d70a589f86483c647b857c268b0e054a9e0056ece5aa07899cd4c572b8e
copy $L/xen/art/debug-y/xen-syms $X/xen-syms 476e57ecd055ea01777f62b82308ea469d887da28dc8987ab1db4931681c8aff
copy $L/xen/art/debug-y/xen      $X/xen      68e188c9efee9adc1d4f98273bb59fa19d59f3c018ffc61c2f0a0f733dcb403d
copy $L/xen/art/debug-y/config   $X/config   4b11c86d87dca3c3846e2310518354d2ec8ddeaba5a8d461a6b47b1415f268a8
cp $L/xen/art/SHA256SUMS-and-build-ids.txt $X/
cmp <(zcat $X/xen.gz) $X/xen
echo "gunzip(xen.gz) == xen"
b=$(readelf -n $X/xen-syms | awk '/Build ID/ {print $3}')
echo "xen-syms build ID: $b (want 4f54da2ec60db41a3465a8e233db845324719421)"
test "$b" = 4f54da2ec60db41a3465a8e233db845324719421
echo "xen build ID:      $(readelf -n $X/xen | awk '/Build ID/ {print $3}')"
echo "changeset strings in xen: $(grep -a -o 'git:4de49e4944[0-9a-f]*' $X/xen | sort -u | tr '\n' ' ')"
grep -E '^CONFIG_(DEBUG|MEM_LENDING|HVM|IOREQ_SERVER|TRACEBUFFER)=' $X/config
echo "--- privcmd round 3, release $V (lending-r3 = $(git -C $L/privcmd/linux rev-parse lending-r3))"
test "$(git -C $L/privcmd/linux rev-parse lending-r3)" = de92b31720a6628c2a275dbb89212c2134835c94
copy $L/privcmd/art/bzImage-$V        $K/bzImage-$V        b90516d9bfe2858e0193efbba82e69310d5e029b62003606961f7afea54be40a
copy $L/privcmd/art/modules-$V.tar.xz $K/modules-$V.tar.xz 8efce02230df8258240a0b9bb60831d96a5495eb8cd4d6add8f18cd9f6da9d6c
copy $L/privcmd/art/config-$V         $K/config-$V         3e3c630f4ad3e7702b9a227da06d908f6c9882523b4908cedf8c05626d777245
copy $L/privcmd/art/System.map-$V     $K/System.map-$V     f6e560b20c8c44176f7983cdcc6889a6380b12a38e7097da1f05bf302939c53a
copy $L/privcmd/art/BUILD-INFO        $K/BUILD-INFO        0c4d1115fa351f644a6ff0d23b043a26c7b08c94831bc97d6ee2f21f37b9275e
echo "--- privcmd kernel config: options the test bed and the tests need"
for o in XEN_PV XEN_DOM0 HVC_XEN BLK_DEV_INITRD RD_ZSTD EXT4_FS VIRTIO_PCI VIRTIO_BLK VIRTIO_CONSOLE \
         XEN_DEV_EVTCHN XEN_GNTDEV XEN_PRIVCMD XEN_PRIVCMD_LEND XENFS SWAP COMPACTION MIGRATION \
         MEMFD_CREATE FTRACE EVENT_TRACING MMU_NOTIFIER HMM_MIRROR; do
  line=$(grep -E "^CONFIG_$o=(y|m)$" "$K/config-$V") || { echo "MISSING CONFIG_$o"; exit 1; }
  echo "$line"
done
if cmp -s $K/config-$V $N/inputs/privcmd-r2/config-7.4.0-rc6-privcmd-lending-g6ced75c76b17; then echo "config equals round 2's (as privcmd/HANDOFF.md says)"; else echo "config DIFFERS from round 2's"; fi
echo "--- modules tarball"
tar -tJf "$K/modules-$V.tar.xz" | grep -c '\.ko$' | sed 's/^/module files: /'
tar -tJf "$K/modules-$V.tar.xz" | grep -E 'xen-privcmd|xen-evtchn|xen-gntdev|xenfs'
sed -n '1,12p' "$K/BUILD-INFO"
echo "--- UAPI header: lendtest's copy equals lending-r3's include/uapi/xen/privcmd.h"
a=$(git -C $L/privcmd/linux show de92b31720a6628c2a275dbb89212c2134835c94:include/uapi/xen/privcmd.h | sha256sum | cut -d' ' -f1)
b=$(sha256sum $N/lender/uapi-src/privcmd.h | cut -d' ' -f1)
echo "lending-r3 $a, lender/uapi-src $b"
test "$a" = "$b"
echo "--- tools-r3: built from libxl round 3, unchanged since"
grep '^tools source' $N/tools-r3/BUILD-INFO.txt
grep -q 'xen-r3 5b6baa52f2e4fee4359c6168468456e144606faf tree 927f7561cd032c1dda375da22c21aa174a11df20' $N/tools-r3/BUILD-INFO.txt
echo "libxl lane lending: $(git -C $L/libxl/xen rev-parse lending) tree $(git -C $L/libxl/xen rev-parse 'lending^{tree}')"
test "$(git -C $L/libxl/xen rev-parse lending)" = 5b6baa52f2e4fee4359c6168468456e144606faf
test "$(git -C $L/libxl/xen rev-parse 'lending^{tree}')" = 927f7561cd032c1dda375da22c21aa174a11df20
echo "libxl/HANDOFF.md lines naming the head and tree: $(grep -c -E '5b6baa52f2|927f7561cd032c1dda375da22c21aa174a11df20' $L/libxl/HANDOFF.md)"
echo "libxl/HANDOFF.md's binary sums are of the libxl lane's own Fedora 41 build (/usr/lib64): libxenlight $(grep -o '57f72e5ece1585a7d2fe15dfc68623208a2043534274ff2f429a70e3b0685add' $L/libxl/HANDOFF.md | head -1); a Debian-path build cannot equal them byte for byte"
(cd $N/tools-r3/dist && sha256sum -c --quiet ../dist-SHA256SUMS.txt)
echo "tools-r3/dist equals tools-r3/dist-SHA256SUMS.txt ($(grep -c . $N/tools-r3/dist-SHA256SUMS.txt) files)"
s=$(sha256sum $N/tools-r3/tools-dist.tar.gz | cut -d' ' -f1)
echo "tools-dist.tar.gz $s"
test "$s" = 351bc172c6f09badc2c07ce2ca5f99f7b3e79282e5a5400b05933df9d1f3bd43
(cd $N/inputs && find xen-r3 privcmd-r3 -type f -print0 | sort -z | xargs -0 sha256sum) > $N/inputs/SHA256SUMS-r3
echo "inputs/SHA256SUMS-r3: $(wc -l < $N/inputs/SHA256SUMS-r3) files"
echo "COPY INPUTS R3 PASS"
