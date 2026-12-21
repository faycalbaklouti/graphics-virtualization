#!/usr/bin/env bash
# Tests of the three units of qubes-virtgpu-ci-llvmpipe under a real systemd
# (Fedora 41, as in Qubes R4.3 dom0): a container with systemd as PID 1 and
# the package installed, run by rootful podman, because only root can load the
# BPF programs of a device cgroup. TEST DOUBLES stand in for Xen:
# tests/fake-xenstore-cuse.py serves /dev/xen/xenbus and /dev/xen/gntdev as
# CUSE devices, and a drop-in replaces the frontend's binary where a case
# needs it running. Needs root (sudo) and /dev/cuse on the host.
# usage: test-units-systemd.sh CI.rpm
# Prints one PASS or FAIL line per case and UNITS_SYSTEMD_TESTS pass=N fail=M;
# exits 0 only if every case passed.
set -euo pipefail
[ $# -eq 1 ] && [ -f "$1" ] || { echo 'usage: test-units-systemd.sh CI.rpm' >&2; exit 2; }
here=$(dirname "$(realpath "$0")")
rpm=$(realpath "$1")
[ "$(id -u)" -eq 0 ] && SUDO='' || SUDO='sudo -n'
name=vgci-units-$(od -An -N4 -tx4 /dev/urandom | tr -d ' ')
ctx=$(mktemp -d /tmp/vgci-units.XXXXXX)
cleanup() {
    $SUDO podman rm -f "$name" > /dev/null 2>&1 || :
    $SUDO podman rmi -f "localhost/$name" > /dev/null 2>&1 || :
    rm -rf "$ctx"
}
trap cleanup EXIT
cp "$rpm" "$ctx/ci.rpm"
cp "$here/fake-xenstore-cuse.py" "$here/units-inner.sh" "$ctx/"
cat > "$ctx/Containerfile" << 'EOF'
FROM registry.fedoraproject.org/fedora:41
RUN dnf -y install --setopt=install_weak_deps=False systemd acl shadow-utils libepoxy mesa-dri-drivers \
        mesa-libEGL mesa-libgbm xen-runtime python3 procps-ng util-linux && dnf clean all
RUN systemctl mask xenstored.service xenconsoled.service && groupadd -r qubes && \
        mkdir -p /etc/qubes-virtgpu-ci && touch /etc/qubes-virtgpu-ci/ci-machine
COPY ci.rpm /tmp/ci.rpm
RUN rpm -i --nodeps /tmp/ci.rpm && rm /tmp/ci.rpm
COPY fake-xenstore-cuse.py units-inner.sh /usr/local/libexec/vgci-test/
EOF
$SUDO podman build -t "localhost/$name" "$ctx" > "$ctx/build.log" 2>&1 || { tail -n 20 "$ctx/build.log"; exit 1; }
$SUDO podman run -d --name "$name" --privileged --systemd=always "localhost/$name" /sbin/init > /dev/null
rc=0
$SUDO podman exec "$name" bash /usr/local/libexec/vgci-test/units-inner.sh || rc=$?
exit "$rc"
