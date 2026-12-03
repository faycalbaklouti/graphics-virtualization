#!/bin/bash
# Rebuild and retest components/pvh-config from pinned, signature-checked sources.
# Needs git, curl, gpg, python3 and rootless podman on a Linux build host. Every build
# and test runs offline in a container limited to 2 CPUs and 4 GiB of memory.
# usage: verify.sh WORKDIR     (WORKDIR must not exist; takes about 45 minutes)
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
pc=$(dirname "$here")
layout_patch=$(dirname "$pc")/xen-pvh-layout/0001-tools-libxl-Set-up-virtio-mmio-devices-for-x86-PVH-g.patch
[ -n "${1:-}" ] && [ ! -e "$1" ] || { echo "usage: verify.sh NEW-WORKDIR" >&2; exit 2; }
mkdir -p "$1"/src/build "$1"/logs "$1"/image "$1"/gnupg
W=$(cd "$1" && pwd)
chmod 700 "$W/gnupg"
export GNUPGHOME=$W/gnupg GIT_AUTHOR_NAME=verify GIT_AUTHOR_EMAIL=verify@invalid \
    GIT_COMMITTER_NAME=verify GIT_COMMITTER_EMAIL=verify@invalid
IMG=localhost/pvh-config-verify:$(basename "$W" | tr -c 'A-Za-z0-9_.\n-' '_')

GH=https://github.com/QubesOS
CORE_ADMIN=afb194637fe579a7dd7802dd99d2202230ebbac5        # main, 2026-11-30
CORE_ADMIN_ISO=1f407676892387a5113eec9dd663a945d395a223    # v4.3.51, qubes-core-dom0 in the R4.3.2 ISO
CORE_QREXEC=662cbf08f7433633470d34b5cd05676b035c609f
CORE_LIBVIRT_128=7f449469129cf52cea946e9bde23bd582232e9fd  # version 12.8.0-2 (main)
CORE_LIBVIRT_105=6075db6be6e742790b767891ac7233937d904a87  # v10.5.0-3 (release4.3, the ISO's libvirt)
LIBVIRT_128_SHA=0cd46a8f3a2b9b63c35c6e6f42a6c2989183ef3b3d1499ee92b4876db35e6fe9
LIBVIRT_105_SHA=8e853a9c91c9029b9019cf5fdf2b5fea36d501d563e43254efc20e12c00557e8
LIBVIRT_KEY_FPR=453B65310595562855471199CA68BE8010084C9C   # Jiri Denemark, the release signer
QUBES_KEY_FPR=F3FA3F99D6281F7B3A3E5E871C3D9B627F3FADA4     # Qubes OS Release 4.3 Signing Key
XEN_RPMS=https://yum.qubes-os.org/r4.3/security-testing/host/fc41/rpm
XEN=4.19.6-6.fc41.x86_64
LAYOUT_PATCH_SHA=65b4b9740fd3d9fb8317c02f7b398031c707314413952e8cd57066444ebbf9b5
CAP_HEADER_SHA=f50c995dd06b3ab7f795bb07e859762f7139cf69bdc4bc3d578fc9d149e85a6e

fetch() { curl -fsSL -o "$2" "$1"; }
sha() { echo "$1  $2" | sha256sum -c --quiet - || { echo "checksum mismatch: $2" >&2; exit 1; }; }
run() {  # Record failures as well as successes for the before/after comparison.
    local rc=0
    podman run --rm --network=none --cpus 2 --memory 4g --memory-swap 4g -v "$W/src:/work" \
        -w "$2" -e QUBES_TEST_SKIP_DEP=1 "$IMG" bash -o pipefail -c "$3" > "$W/logs/$1.log" 2>&1 || rc=$?
    printf '%d\n' "$rc" >"$W/logs/$1.rc"
}
clone() {
    git clone -q "$GH/$1.git" "$2"
    git -C "$2" checkout -q --detach "$3"
    [ "$(git -C "$2" rev-parse HEAD)" = "$3" ]
}

echo "== build image: Fedora 41 with Qubes Xen $XEN development files"
cd "$W/image"
fetch https://raw.githubusercontent.com/QubesOS/qubes-secpack/main/keys/release-keys/qubes-release-4.3-signing-key.asc \
    qubes-release-4.3-signing-key.asc
gpg --show-keys --with-colons qubes-release-4.3-signing-key.asc | grep -q "^fpr:::::::::$QUBES_KEY_FPR:"
for p in xen-devel xen-libs xen-licenses; do fetch "$XEN_RPMS/$p-$XEN.rpm" "$p-$XEN.rpm"; done
sha d1ac2b49ce5cdf732115a8b1a5848ee065661932706875b1e772b9ea467c2893 "xen-devel-$XEN.rpm"
sha 9a80c41177158f44b568395d10690a02d6bf9d7aba00131aec8d0615e63f8be5 "xen-libs-$XEN.rpm"
sha 549b1785760738bd15742dcbc1a0cf1d64b6bad22e3f28a7a6445af6d262ad7b "xen-licenses-$XEN.rpm"
cp "$here/Containerfile" .
podman build --cpu-period 100000 --cpu-quota 200000 --memory 4g --memory-swap 4g -t "$IMG" . \
    > "$W/logs/image.log" 2>&1

echo "== sources"
cd "$W/src"
clone qubes-core-admin qubes-core-admin "$CORE_ADMIN"
clone qubes-core-admin qubes-core-admin-4.3.51 "$CORE_ADMIN_ISO"
clone qubes-core-qrexec qubes-core-qrexec "$CORE_QREXEC"
clone qubes-core-libvirt core-libvirt-12.8.0 "$CORE_LIBVIRT_128"
clone qubes-core-libvirt core-libvirt-10.5.0 "$CORE_LIBVIRT_105"
libvirt_tree() {  # version tarball-sha256 our-patch: tarball, then the Qubes series, then ours
    local v=$1 t=libvirt-$1
    fetch "https://download.libvirt.org/libvirt-$v.tar.xz" "libvirt-$v.tar.xz"
    fetch "https://download.libvirt.org/libvirt-$v.tar.xz.asc" "libvirt-$v.tar.xz.asc"
    sha "$2" "libvirt-$v.tar.xz"
    gpg -q --import core-libvirt-"$v"/redhat-*-key.asc 2>/dev/null
    gpg --status-fd 1 --verify "libvirt-$v.tar.xz.asc" "libvirt-$v.tar.xz" 2>/dev/null |
        grep -q "VALIDSIG $LIBVIRT_KEY_FPR"
    mkdir "$t" && tar -xJf "libvirt-$v.tar.xz" -C "$t" --strip-components=1
    git -C "$t" init -q -b main && git -C "$t" add -A && git -C "$t" commit -q -m "libvirt $v"
    for p in $(awk '/^Patch[0-9]+:/ {print $2}' core-libvirt-"$v"/libvirt.spec.in); do
        git -C "$t" am -q "$W/src/core-libvirt-$v/$p"
    done
    git -C "$t" tag qubes-base
    git -C "$t" am -q "$3"
}
libvirt_tree 12.8.0 "$LIBVIRT_128_SHA" "$pc/0021-libxl-add-a-virtio-GPU-to-PVH-domains.patch"
libvirt_tree 10.5.0 "$LIBVIRT_105_SHA" "$pc/10.5.0-3/0020-libxl-add-a-virtio-GPU-to-PVH-domains.patch"
git -C qubes-core-admin am -q "$pc/0001-templates-add-a-virtio-GPU-only-for-an-explicitly-op.patch"

echo "== libxl.h with LIBXL_HAVE_PVH_VIRTIO_MMIO, from the xen-pvh-layout patch"
sha "$LAYOUT_PATCH_SHA" "$layout_patch"
mkdir -p xen-cap/tools/include xen-cap/include
podman run --rm --network=none "$IMG" cat /usr/include/libxl.h > xen-cap/tools/include/libxl.h
(cd xen-cap && git apply --include=tools/include/libxl.h "$layout_patch")
mv xen-cap/tools/include/libxl.h xen-cap/include/libxl.h
sha "$CAP_HEADER_SHA" xen-cap/include/libxl.h

echo "== core-admin: rendered libvirt XML, before and after the template change"
names="qubes.tests.vm.qubesvm/TC_90_QubesVM/test_600_libvirt_xml_pvh_virtgpu"
names+=" qubes.tests.vm.dispvm/TC_00_DispVM/test_040_virtgpu_opt_in_names_own_uuid"
git -C qubes-core-admin show HEAD~1:templates/libvirt/xen.xml > qubes-core-admin/templates/libvirt/xen.xml
run core-admin-prefix /work/qubes-core-admin "./run-tests $names"
git -C qubes-core-admin checkout -q HEAD -- templates/libvirt/xen.xml
run core-admin-postfix /work/qubes-core-admin "./run-tests qubes.tests.vm.qubesvm/ qubes.tests.vm.dispvm/"
run core-admin-black /work/qubes-core-admin "black -l80 --check qubes/tests/vm/qubesvm.py qubes/tests/vm/dispvm.py"

echo "== core-admin 4.3.51 (ISO): lab override $pc/lab/xen-user.xml"
mkdir -p lab-overlay/libvirt verify
cp "$pc/lab/xen-user.xml" lab-overlay/libvirt/ && cp "$here/lab_override_test.py" verify/
run core-admin-4.3.51-lab-override /work/qubes-core-admin-4.3.51 \
    "python3 setup.py -q egg_info --egg-base test-packages >/dev/null 2>&1
     PYTHONPATH=.:test-packages:../qubes-core-qrexec:/work/verify QUBES_TEST=1 \
         python3 -m unittest -v lab_override_test -k test_override"

echo "== libvirt: XML to libxl JSON, before and after the driver change, with and without the capability"
cat > build/asan-preload.sh <<'EOF'
#!/bin/sh
# meson test wrapper: preload the test's own ASan runtime ahead of libvirt's libxl mock,
# so that ASan's link-order check passes without being disabled.
asan=$(ldd "$1" | awk '/libasan\.so/ { print $3; exit }')
[ -n "$asan" ] || { echo "no libasan in $1" >&2; exit 1; }
LD_PRELOAD="$asan:$abs_builddir/libxlmock.so" exec "$@"
EOF
chmod +x build/asan-preload.sh
for tree in 12.8.0 10.5.0; do
    for state in cap nocap; do
        case $state in
            cap) cargs="-Dc_args=-I/work/xen-cap/include" ;;
            nocap) cargs= ;;
        esac
        B=/work/build/libvirt-$tree-$state
        build="set -e; [ -f $B/build.ninja ] || meson setup $B /work/libvirt-$tree -Dauto_features=disabled \
            -Ddriver_libxl=enabled -Ddriver_remote=enabled -Ddriver_libvirtd=enabled -Dtests=enabled \
            -Ddocs=disabled -Dwerror=true -Db_sanitize=address,undefined -Db_lundef=false $cargs
            ninja -C $B -j2 tests/libxlxml2domconfigtest tests/xlconfigtest tests/xmconfigtest tests/libxlmock.so"
        test="suite=0; single=0; meson test -C $B --no-rebuild --print-errorlogs --wrapper /work/build/asan-preload.sh \
                libxlxml2domconfigtest xlconfigtest xmconfigtest || suite=\$?
            echo '===== libxlxml2domconfigtest, VIR_TEST_DEBUG=1 ====='
            abs_builddir=$B/tests VIR_TEST_DEBUG=1 /work/build/asan-preload.sh $B/tests/libxlxml2domconfigtest || single=\$?
            echo \"strict suite=\$suite xml-to-libxl=\$single\"; [ \"\$suite\" = 0 ] && [ \"\$single\" = 0 ]"
        git -C "libvirt-$tree" show qubes-base:src/libxl/libxl_conf.c > "libvirt-$tree/src/libxl/libxl_conf.c"
        for phase in prefix postfix; do
            if [ "$phase" = postfix ]; then git -C "libvirt-$tree" checkout -q HEAD -- src/libxl/libxl_conf.c; fi
            label=libvirt-$tree-$state-$phase
            run "$label-build" /work "$build"
            if [ "$(<"$W/logs/$label-build.rc")" = 0 ]; then run "$label" /work "$test"; fi
        done
    done
done

echo "== libxl module for the ISO's libvirt 10.5.0-3: Qubes' spec plus 0020, only that module built"
LV=https://yum.qubes-os.org/r4.3/current/host/fc41/rpm
mkdir -p "$W/image-runtime" "$W/image-buildroot" rpmbuild/SOURCES rpmbuild/SPECS
for p in libvirt-libs libvirt-daemon libvirt-daemon-common libvirt-daemon-driver-libxl; do
    fetch "$LV/$p-10.5.0-3.fc41.x86_64.rpm" "$W/image-runtime/$p-10.5.0-3.fc41.x86_64.rpm"
done
sha 92b65f69bd162328e031b14f2fb8469143b7f0e37f578f4f44a44662915c9e59 "$W/image-runtime/libvirt-libs-10.5.0-3.fc41.x86_64.rpm"
sha 7c8c3e72d2918889d0f2a64251dfd7181c3bfff3d760aa7afeb8d82ea96407bd "$W/image-runtime/libvirt-daemon-10.5.0-3.fc41.x86_64.rpm"
sha f7706bdf21ddb4f7b9a3bd0320836a22f9490e0d9e0ec19c645701c9e4debd8d "$W/image-runtime/libvirt-daemon-common-10.5.0-3.fc41.x86_64.rpm"
sha fc02d51ea78d46f8ec8eff89c874b6bd1383a870b0d5ba6b645e9d4f6cfbaef9 "$W/image-runtime/libvirt-daemon-driver-libxl-10.5.0-3.fc41.x86_64.rpm"
cat > "$W/image-runtime/Containerfile" <<EOF
FROM $IMG
COPY *.rpm /tmp/lv/
RUN rpmkeys -K /tmp/lv/*.rpm | tee /signatures.txt \\
    && test "\$(grep -c ': digests signatures OK\$' /signatures.txt)" = 4 \\
    && dnf -y --setopt=install_weak_deps=False install /tmp/lv/*.rpm binutils && dnf clean all
EOF
podman build --cpu-period 100000 --cpu-quota 200000 --memory 4g --memory-swap 4g -t "$IMG-runtime" \
    "$W/image-runtime" > "$W/logs/image-runtime.log" 2>&1
cp libvirt-10.5.0.tar.xz core-libvirt-10.5.0/00*.patch "$pc/10.5.0-3/0020-libxl-add-a-virtio-GPU-to-PVH-domains.patch" \
    rpmbuild/SOURCES/
python3 - core-libvirt-10.5.0/libvirt.spec.in rpmbuild/SPECS/libvirt.spec <<'PY'
import sys
src = open(sys.argv[1]).read()
anchor = "Patch0019: 0019-PCI-detect-root-bus-via-sysfs-for-Arrow-Lake.patch\n"
assert src.count(anchor) == 1
log = ("* Thu Dec 03 2026 sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com> - 10.5.0-3.virtgpu1\n"
       "- Lab build of Qubes libvirt 10.5.0-3 plus 0020-libxl-add-a-virtio-GPU-to-PVH-domains.patch\n")
open(sys.argv[2], "w").write(
    src.replace("@VERSION@", "10.5.0").replace("@REL@", "3.virtgpu1").replace("@CHANGELOG@", log)
    .replace(anchor, anchor + "Patch0020: 0020-libxl-add-a-virtio-GPU-to-PVH-domains.patch\n"))
PY
cp rpmbuild/SPECS/libvirt.spec "$W/image-buildroot/"
cat > "$W/image-buildroot/Containerfile" <<EOF
FROM $IMG
COPY libvirt.spec /tmp/libvirt.spec
RUN dnf -y --setopt=install_weak_deps=False install rpm-build dnf-plugins-core \\
    && dnf -y --setopt=install_weak_deps=False builddep /tmp/libvirt.spec && dnf clean all
EOF
podman build --cpu-period 100000 --cpu-quota 200000 --memory 4g --memory-swap 4g -t "$IMG-buildroot" \
    "$W/image-buildroot" > "$W/logs/image-buildroot.log" 2>&1
loadtest() {  # label module-path|official: Qubes' libvirtd 10.5.0-3 with only the libxl module swapped
    podman run --rm --network=none --cpus 2 --memory 2g --memory-swap 2g -v "$W/src:/work:ro" "$IMG-runtime" bash -ec '
        mkdir -p /tmp/drv /run/libvirt /var/lib/libvirt /var/cache/libvirt /var/log/libvirt
        for f in /usr/lib64/libvirt/connection-driver/*.so; do ln -s "$f" /tmp/drv/; done
        [ "$1" = official ] || ln -sfn "$1" /tmp/drv/libvirt_driver_libxl.so
        m=$(readlink -f /tmp/drv/libvirt_driver_libxl.so)
        echo "module $(sha256sum "$m")"
        echo "virtio-strings $(grep -c -a -F virtio,device16 "$m")"
        readelf -V "$m" | grep -o "Name: LIBVIRT_PRIVATE_[0-9.]*" | sort -u
        python3 -c "import ctypes, os; lv = ctypes.CDLL(\"libvirt.so.0\", mode=os.RTLD_GLOBAL); print(\"virInitialize ->\", lv.virInitialize()); print(\"libxlRegister ->\", ctypes.CDLL(\"/tmp/drv/libvirt_driver_libxl.so\", mode=os.RTLD_NOW).libxlRegister())"
        LIBVIRT_DRIVER_DIR=/tmp/drv LIBVIRT_LOG_FILTERS="1:driver 1:util.module 1:libxl 3:*" LIBVIRT_LOG_OUTPUTS="1:stderr" \
            timeout 30 /usr/sbin/libvirtd --timeout 5 2>&1 | grep -E "libxl|module file"' _ "$2" > "$W/logs/$1.log" 2>&1
}
loadtest module-official-load official
for state in cap nocap; do
    rm -rf "rpmbuild-$state" && mkdir "rpmbuild-$state" && cp -a rpmbuild/SOURCES rpmbuild/SPECS "rpmbuild-$state/"
    header=(); [ "$state" = cap ] && header=(-v "$W/src/xen-cap/include/libxl.h:/usr/include/libxl.h:ro")
    podman run --rm --network=none --cpus 2 --memory 4g --memory-swap 4g -v "$W/src:/work" "${header[@]}" \
        -w /work "$IMG-buildroot" bash -ec 'echo "libxl.h $(sha256sum /usr/include/libxl.h)"
            rpmbuild -bc --define "_topdir /work/rpmbuild-$1" --define "_smp_build_ncpus 2" \
                --define "meson_build ninja -C %{_vpath_builddir} -j 2 src/libvirt_driver_libxl.so tests/libxlxml2domconfigtest tests/xlconfigtest tests/xmconfigtest tests/libxlmock.so" \
                /work/rpmbuild-$1/SPECS/libvirt.spec' _ "$state" > "$W/logs/module-$state-build.log" 2>&1
    loadtest "module-$state-load" \
        "/work/rpmbuild-$state/BUILD/libvirt-10.5.0-build/libvirt-10.5.0/redhat-linux-build/src/libvirt_driver_libxl.so"
    podman run --rm --network=none --cpus 2 --memory 3g -v "$W/src:/work" -v "$here:/checks:ro" \
        -v "$W/logs:/logs" "${header[@]}" "$IMG-buildroot" bash /checks/rpm-test-variants.sh \
        "/work/rpmbuild-$state" /logs/rpm-tests "$state"
done

echo "== results"
python3 "$here/check.py" "$W/logs" | tee "$W/summary.txt"
