#!/bin/bash
# Build the VM-kernel RPM from spec/ and the verified bundle in inputs/, in the
# pkg lane's Fedora 41 builder image with no network, as the unprivileged
# mockbuild user (as mock does). Output: build/rpms/*.rpm (unsigned).
set -euo pipefail
. "$(dirname "$0")/lib.sh"
B=$L/build
rm -rf "$B"; mkdir -p "$B/rpms"
podman image inspect "$PKG_IMG" --format 'builder image {{.Id}}'
podman run --rm --network=none "${CAPS[@]}" -e KVER="$KVER" -e DIST_TAG="$DIST_TAG" \
  -v "$L/spec:/spec:ro" -v "$L/inputs/guest/kernel:/bundle:ro" -v "$B:/out" "$PKG_IMG" bash -euo pipefail -c '
    top=/home/mockbuild/rpmbuild
    install -d -o mockbuild -g mockbuild $top $top/SOURCES
    cp -p /bundle/$KVER/* /bundle/$KVER.SHA256SUMS $top/SOURCES/
    chown -R mockbuild:mockbuild $top
    rpm -q rpm-build; rpm --eval "dist .$DIST_TAG; nproc $(nproc)"
    echo "+ rpmbuild -bb --define \"dist .$DIST_TAG\" /spec/qubes-virtgpu-vm-kernel.spec"
    runuser -u mockbuild -- rpmbuild -bb --define "_topdir $top" --define "dist .$DIST_TAG" /spec/qubes-virtgpu-vm-kernel.spec
    cp $top/RPMS/x86_64/*.rpm /out/rpms/
    cd /out/rpms && sha256sum -- *.rpm'
