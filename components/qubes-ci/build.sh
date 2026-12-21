#!/usr/bin/env bash
# Build qubes-virtgpu-ci-llvmpipe on the build host, in rootless podman:
#   backend  the CI server (components/virtgpu-host/Containerfile, PROFILE=ci-virgl,
#            FEDORA=41: qubes-virtgpu-host b81683f9 with patches 0001-0004, its cargo
#            tests run with llvmpipe) and the frontend (Containerfile.frontend);
#            binaries and BUILDINFO.txt go to WORK/artifacts
#   rpm      the RPM from WORK/artifacts, its package checks and a test install,
#            into WORK/rpms (unsigned on purpose: no machine that trusts the lab
#            key may accept a CI-only package)
# usage: build.sh REPO WORK [backend|rpm|all]
set -euo pipefail
umask 022
[ $# -ge 2 ] && [ $# -le 3 ] || { echo 'usage: build.sh REPO WORK [backend|rpm|all]' >&2; exit 2; }
REPO=$(realpath "$1")
WORK=$2
STAGE=${3:-all}
[[ $WORK == /* ]] || { echo 'WORK must be an absolute path' >&2; exit 2; }
CI=$REPO/components/qubes-ci
A=$WORK/artifacts
L=$WORK/logs
SIMG=localhost/qubes-virtgpu-ci-server:f41
FIMG=localhost/qubes-virtgpu-ci-frontend:f41
RIMG=localhost/qubes-virtgpu-ci-rpm:f41
NAME=qubes-virtgpu-ci-llvmpipe
VERSION=$(awk '$1 == "Version:" {print $2}' "$CI/$NAME.spec")
mkdir -p "$L"

backend() {
    local ctx=$WORK/ctx-frontend i=2 p src=0 frc=0 cid lib
    rm -rf "$A" "$ctx"
    mkdir -p "$A" "$ctx"
    cp "$CI/Containerfile.frontend" "$ctx/Containerfile"
    cp "$REPO"/components/xen-routing/0001-*.patch "$ctx/p01-routing-0001.patch"
    for p in "$REPO"/components/xen-events/000[1-6]-*.patch; do
        cp "$p" "$ctx/p0$i-events-$(basename "$p" | cut -c1-4).patch"
        i=$((i + 1))
    done
    cp "$CI"/frontend/0001-*.patch "$ctx/p08-ci-0001.patch"
    [ "$(ls "$ctx"/p0*.patch | wc -l)" -eq 8 ]
    # No layer cache: the cargo tests run in the image build, and BUILDINFO.txt
    # must record their results.
    podman build --no-cache --cpu-quota 800000 --memory 12g --build-arg FEDORA=41 --build-arg PROFILE=ci-virgl \
        --build-arg TRANSPORT=xen -t "$SIMG" "$REPO/components/virtgpu-host" > "$L/server-image.log" 2>&1 &
    local sp=$!
    podman build --no-cache --cpu-quota 400000 --memory 6g --build-arg FEDORA=41 -t "$FIMG" "$ctx" \
        > "$L/frontend-image.log" 2>&1 &
    local fp=$!
    wait "$sp" || src=$?
    wait "$fp" || frc=$?
    echo "STEP server-image rc=$src"
    echo "STEP frontend-image rc=$frc"
    [ "$src" -eq 0 ] && [ "$frc" -eq 0 ] || { tail -n 25 "$L/server-image.log" "$L/frontend-image.log"; return 1; }
    for log in server-image frontend-image; do
        grep -q '^test result: ok\. [1-9]' "$L/$log.log" || { echo "no passing test run in $log.log"; return 1; }
        if grep -E '^test result' "$L/$log.log" | grep -vq ' 0 failed'; then echo "failed tests in $log.log"; return 1; fi
    done
    grep -q '^test a_virgl_clear_reaches_the_guest_backing \.\.\. ok$' "$L/server-image.log" ||
        { echo 'the ci_virgl pixel test did not pass'; return 1; }
    cid=$(podman create "$SIMG")
    podman cp "$cid:/usr/local/bin/qubes-virtgpu-host" "$A/qubes-virtgpu-host-ci-llvmpipe"
    lib=$(podman run --rm --network=none --entrypoint /bin/sh "$SIMG" -c 'cd /usr/lib64 && ls libvirglrenderer.so.1.*.*')
    podman cp "$cid:/usr/lib64/$lib" "$A/$lib"
    podman rm -f "$cid" > /dev/null
    cid=$(podman create "$FIMG")
    podman cp "$cid:/usr/local/bin/xen-vhost-frontend" "$A/xen-vhost-frontend-ci"
    podman rm -f "$cid" > /dev/null
    {
        echo "# $NAME backend build, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
        echo "server_image $(podman image inspect --format '{{.Id}}' "$SIMG" | cut -c1-12) context sha256 $(cd "$REPO/components/virtgpu-host" && cat Containerfile 000*.patch | sha256sum | cut -c1-64)"
        echo "frontend_image $(podman image inspect --format '{{.Id}}' "$FIMG" | cut -c1-12) context sha256 $(cd "$ctx" && cat Containerfile p0*.patch | sha256sum | cut -c1-64)"
        echo "server_tests $(grep -E '^test result' "$L/server-image.log" | awk '{print $4 "/" $6}' | paste -sd' ')"
        echo "frontend_tests $(grep -E '^test result' "$L/frontend-image.log" | awk '{print $4 "/" $6}' | paste -sd' ')"
        grep -E '^test [a-z_:]*virgl[a-z_:]* \.\.\. ' "$L/server-image.log" | sed 's/^/server_ci_test /' || :
        (cd "$A" && sha256sum ./* | sed 's#  \./#  #')
    } > "$WORK/BUILDINFO.txt"
    mv "$WORK/BUILDINFO.txt" "$A/BUILDINFO.txt"
    cat "$A/BUILDINFO.txt"
}

rpm_stage() {
    local top=$WORK/rpmbuild src=$WORK/src/$NAME-$VERSION
    rm -rf "$WORK/src" "$top" "$WORK/rpms"
    mkdir -p "$src/units" "$top/SOURCES" "$top/SPECS" "$WORK/rpms"
    cp -a "$A"/qubes-virtgpu-host-ci-llvmpipe "$A"/xen-vhost-frontend-ci "$A"/libvirglrenderer.so.1.*.* "$A/BUILDINFO.txt" "$src/"
    cp -a "$CI/qubes-virtgpu-ci-check" "$CI/qubes_tests_integ_virtio_gpu.py" "$CI/README.md" "$src/"
    cp -a "$CI"/units/*.service "$src/units/"
    tar -C "$WORK/src" --owner=0 --group=0 --mtime=@0 --sort=name -cf "$top/SOURCES/$NAME-$VERSION.tar" "$NAME-$VERSION"
    cp "$CI/qubes-virtgpu-ci.sysusers" "$top/SOURCES/"
    cp "$CI/$NAME.spec" "$top/SPECS/"
    podman build -t "$RIMG" -f "$CI/Containerfile.rpm" "$CI" > "$L/rpm-image.log" 2>&1
    podman run --rm --network=none -v "$top:/top:rw" -v "$WORK/rpms:/out:rw" "$RIMG" bash -euo pipefail -c '
        rpmbuild --define "_topdir /top" --define "_buildhost reproducible" --define "dist .fc41" -bb /top/SPECS/'"$NAME"'.spec
        cp /top/RPMS/x86_64/*.rpm /out/' > "$L/rpmbuild.log" 2>&1 || { tail -n 30 "$L/rpmbuild.log"; return 1; }
    local rpm
    rpm=$(cd "$WORK/rpms" && ls "$NAME"-"$VERSION"-*.fc41.x86_64.rpm)
    podman run --rm --network=none -v "$WORK/rpms:/r:ro" -v "$A:/a:ro" -v "$CI:/ci:ro" "$RIMG" bash -euo pipefail -c '
        r=/r/'"$rpm"'
        digest() { rpm -qp --qf "[%{FILENAMES} %{FILEDIGESTS}\n]" "$r" | awk -v p="$1" "\$1 == p {print \$2}"; }
        for f in qubes-virtgpu-host-ci-llvmpipe xen-vhost-frontend-ci; do
            [ "$(digest /usr/libexec/qubes-virtgpu-ci/$f)" = "$(sha256sum < /a/$f | cut -c1-64)" ]
        done
        lib=$(cd /a && ls libvirglrenderer.so.1.*.*)
        [ "$(digest /usr/lib64/qubes-virtgpu-ci/$lib)" = "$(sha256sum < /a/$lib | cut -c1-64)" ]
        echo "CHECK payload: server, frontend and library byte-identical to the build artifacts"
        fail() { echo "FAIL $*"; exit 1; }
        if rpm -qp --provides "$r" | grep -q libvirglrenderer; then fail "provides libvirglrenderer"; fi
        if rpm -qp --requires "$r" | grep -q libvirglrenderer; then fail "requires libvirglrenderer"; fi
        rpm -qp --requires "$r" | grep -qx mesa-dri-drivers
        echo "CHECK dependencies: the private libvirglrenderer is neither provided nor required"
        [ "$(rpm -qp --conflicts "$r")" = qubes-virtgpu-dom0 ]
        echo "CHECK conflicts: qubes-virtgpu-dom0"
        rpm -qp --qf "%{SUMMARY}\n" "$r" | grep -q "^CI ONLY:"
        [ "$(rpm -qp --qf "%{SIGPGP:pgpsig}%{RSAHEADER:pgpsig}" "$r")" = "(none)(none)" ]
        echo "CHECK label and signature: summary starts with CI ONLY, package unsigned"
        if strings "/a/$lib" | grep -q "vrend OpenGL renderer is not compiled in"; then fail "native-only library"; fi
        echo "CHECK library: built with the OpenGL renderer (no native-only marker)"
        if rpm -i --nodeps "$r" > /tmp/no-marker.log 2>&1; then echo "installed without the CI marker"; exit 1; fi
        grep -q "for CI test machines only" /tmp/no-marker.log
        if rpm -q '"$NAME"' > /dev/null; then fail "installed although %pre refused"; fi
        echo "CHECK install without /etc/qubes-virtgpu-ci/ci-machine: refused"
        mkdir -p /etc/qubes-virtgpu-ci && touch /etc/qubes-virtgpu-ci/ci-machine
        rpm -i --nodeps "$r"
        getent group qubes-virtgpu-ci > /dev/null
        for u in qubes-virtgpu-xenstore@7 qubes-virtgpu-host@7 xen-vhost-frontend@7; do
            systemd-analyze verify --man=no "$u.service" > /tmp/verify-$u.log 2>&1 || { cat /tmp/verify-$u.log; exit 1; }
        done
        echo "CHECK install with the marker: group created, systemd-analyze verify of the 3 units rc 0"
        python3 -B -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" /usr/lib/python3*/site-packages/qubes/tests/integ/virtio_gpu.py
        rpm -e '"$NAME"'
        echo "CHECK erase: rc 0"
    ' > "$L/rpm-checks.log" 2>&1 || { cat "$L/rpm-checks.log"; return 1; }
    cat "$L/rpm-checks.log"
    (cd "$WORK/rpms" && sha256sum "$rpm")
}

case $STAGE in
    backend) backend ;;
    rpm) rpm_stage ;;
    all) backend && rpm_stage ;;
    *) echo "unknown stage $STAGE" >&2; exit 2 ;;
esac
echo "QUBES_CI_BUILD_$STAGE=OK"
