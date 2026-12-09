#!/bin/bash
# Build the two labelled TEST DOUBLE packages used by the container checks, in
# the pkg lane's Fedora 41 builder image with no network:
#  - qubes-core-dom0-testdouble: stands in for dom0's qubes-core-dom0;
#  - mesa-dri-drivers-99.0-1.lockprobe: an empty, higher-EVR stand-in for a
#    later Fedora update, published unsigned as work/testdoubles/lockprobe.
set -euo pipefail
. "$(dirname "$0")/lib.sh"
T=$L/work/testdoubles
rm -rf "$T/rpms" "$T/lockprobe"; mkdir -p "$T/rpms" "$T/lockprobe"
podman run --rm --network=none "${CAPS[@]}" -v "$T/specs:/specs:ro" -v "$T:/out" "$PKG_IMG" bash -euo pipefail -c '
  top=/home/mockbuild/rpmbuild; install -d -o mockbuild -g mockbuild $top
  for s in /specs/*.spec; do runuser -u mockbuild -- rpmbuild -bb --define "_topdir $top" $s; done
  cp $top/RPMS/noarch/qubes-core-dom0-testdouble-*.rpm /out/rpms/
  cp $top/RPMS/x86_64/mesa-dri-drivers-99.0-1.lockprobe.x86_64.rpm /out/lockprobe/
  createrepo_c -q /out/lockprobe
  cd /out && sha256sum rpms/*.rpm lockprobe/*.rpm'
