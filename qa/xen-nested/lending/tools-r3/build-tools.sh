#!/bin/bash
# Build the libxl lane's latest tools (make dist-tools) for the nested Debian 13
# dom0. Runs inside localhost/lending-nested-build:1 (tools-r3/run-build.sh),
# with the configure flags of the prep lane's xen-build/build-xen.sh.
# Outputs in tools-r3/: dist/, tools-dist.tar.gz, BUILD-INFO.txt, dist-SHA256SUMS.txt.
set -euo pipefail
N=/srv/qubes-lab/runs/lending.QfgOPc8i/nested
S=$N/xen-r3
O=$N/tools-r3
J=${J:-6}
CONFIGURE_FLAGS=(
  --prefix=/usr --sysconfdir=/etc --localstatedir=/var
  --libdir=/usr/lib/x86_64-linux-gnu
  --with-sysconfig-leaf-dir=default
  --enable-systemd --with-systemd=/usr/lib/systemd/system
  --with-systemd-modules-load=/usr/lib/modules-load.d
  --with-xenstored=xenstored
  --with-system-qemu=/usr/bin/qemu-system-i386
  --disable-seabios --disable-ipxe --disable-rombios --disable-pvshim
  --disable-ocamltools --disable-golang --disable-pygrub --disable-xsmpolicy
  --disable-docs --disable-stubdom
)
echo "=== tools: $S at $(git -C "$S" rev-parse HEAD) tree $(git -C "$S" rev-parse 'HEAD^{tree}')"
cd "$S"
git clean -xdfq
test -z "$(git status --porcelain)"
./configure "${CONFIGURE_FLAGS[@]}"
make -j"$J" dist-tools
echo "=== packaging"
rm -rf "$O/dist"
mkdir -p "$O/dist"
cp -a "$S/dist/install/." "$O/dist/"
mtime=$(git -C "$S" log -1 --format=%ct)
tar --sort=name --mtime="@$mtime" --owner=0 --group=0 --numeric-owner -C "$O/dist" -cf - . | gzip -n > "$O/tools-dist.tar.gz"
lib=$(find "$O/dist/usr/lib/x86_64-linux-gnu" -maxdepth 1 -type f -name 'libxenlight.so.*')
{
  echo "tools source:      xen-r3 $(git -C "$S" rev-parse HEAD) tree $(git -C "$S" rev-parse 'HEAD^{tree}') (staging 2886b63d + libxl lane round 3)"
  echo "build container:   localhost/lending-nested-build:1 (Debian 13), image ID ${BUILD_IMAGE_ID:-unknown}, make -j$J"
  echo "configure flags:   ${CONFIGURE_FLAGS[*]}"
  echo "libxenlight build id: $(readelf -n "$lib" | awk '/Build ID/ {print $3}') ($(basename "$lib"))"
  echo "xl build id:       $(readelf -n "$O/dist/usr/sbin/xl" | awk '/Build ID/ {print $3}')"
  echo "xentrace build id: $(readelf -n "$O/dist/usr/sbin/xentrace" | awk '/Build ID/ {print $3}')"
  echo "libxl series in the tools: lines with shm_size in libxenlight $(grep -c -a shm_size "$lib"), in xl $(grep -c -a shm_size "$O/dist/usr/sbin/xl")"
  echo "files under boot/: $(find "$O/dist" -path '*/boot/*' -type f | wc -l)"
  echo "--- sha256"
  (cd "$O" && sha256sum tools-dist.tar.gz "${lib#"$O"/}" dist/usr/sbin/xl dist/usr/sbin/xentrace)
} > "$O/BUILD-INFO.txt"
(cd "$O/dist" && find . -type f -print0 | sort -z | xargs -0 sha256sum) > "$O/dist-SHA256SUMS.txt"
cat "$O/BUILD-INFO.txt"
echo "TOOLS BUILD DONE"
