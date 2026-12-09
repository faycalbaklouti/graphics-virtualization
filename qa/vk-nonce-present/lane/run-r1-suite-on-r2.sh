#!/bin/bash
# The round-1 checks again, on the round-2 outputs; evidence goes to evidence/r2/ through logged.sh.
# Client: build-and-expect.sh, then present-checks.sh on lavapipe and on the host iGPU, in the
# round-1 images. Kernel: bundle.sh's verify stage and kernel-requirements.sh on the unchanged
# bundle. Mesa: the round-1 checks on the unchanged RPMs. Build IDs of the delivered binaries.
set -uo pipefail
L=/srv/qubes-lab/runs/lending.QfgOPc8i/guest
BASE=registry.fedoraproject.org/fedora@sha256:fda4ca1ebd3e2a3eee136d17aa711198bb38c33283c23cdba0c5ec55a39a38c1
E=$L/evidence/r2
cd "$L"
rc=0

echo "client source revision: $(git -C client rev-parse HEAD)" > "$E/client.revision"
mkdir -p work/r2/client-final work/r2/client-tests-final/lavapipe work/r2/client-tests-final/gpu
work/logged.sh "$E/client-build-and-expect.txt" podman run --rm --name lending-guest-r2-client-build --network=none --cpus 2 --memory 4g \
    -v "$L/client/src:/src:ro" -v "$L/work/r2/client-final:/build" localhost/lending-guest-clientbuild:f44 bash /src/tests/build-and-expect.sh || rc=1
install -m 0755 work/r2/client-final/release/vk-nonce-present client/vk-nonce-present || rc=1
sha256sum client/vk-nonce-present work/r2/build/r2/release/vk-nonce-present | tee -a "$E/client.revision"
work/logged.sh "$E/client-present-lavapipe.txt" podman run --rm --name lending-guest-r2-present-lavapipe --network=none --cpus 4 --memory 8g \
    -v "$L/client/src:/src:ro" -v "$L/work/r2/client-final:/build:ro" -v "$L/work/client-prefix:/prefix:ro" \
    -v "$L/work/r2/client-tests-final/lavapipe:/out" localhost/lending-guest-clienttest:f44 bash /src/tests/present-checks.sh lavapipe || rc=1
work/logged.sh "$E/client-present-radv-host-igpu.txt" podman run --rm --name lending-guest-r2-present-gpu --network=none --cpus 4 --memory 8g \
    --device /dev/dri/renderD128 --group-add keep-groups \
    -v "$L/client/src:/src:ro" -v "$L/work/r2/client-final:/build:ro" -v "$L/work/client-prefix:/prefix:ro" \
    -v "$L/work/r2/client-tests-final/gpu:/out" localhost/lending-guest-clienttest:f44 bash /src/tests/present-checks.sh gpu || rc=1
work/logged.sh "$E/build-ids.txt" podman run --rm --name lending-guest-r2-build-ids --network=none -v "$L/mesa:/mesa:ro" -v "$L/client:/client:ro" \
    -v "$L/work/build-ids.sh:/b.sh:ro" localhost/lending-guest-mesabuild:f44 bash /b.sh || rc=1

[ -e work/kbundle/logs/verify.r1.log ] || cp -p work/kbundle/logs/verify.log work/kbundle/logs/verify.r1.log
(
    cd recipe/guest-kernel &&
    WORK=$L/work/kbuild BUNDLE=$L/work/kbundle ISO=/srv/qubes-lab/qubes-iso/Qubes-R4.3.2-x86_64.iso PATH=$L/work/hostbin:$PATH \
        "$L/work/logged.sh" "$E/kernel-bundle-verify.txt" ./bundle.sh verify
) || rc=1
k=7.4.0-rc4-next-20261127-virtgpu-guest
work/logged.sh "$E/kernel-delivered-equals-verified.txt" bash -c "for f in \$(ls kernel/$k); do cmp kernel/$k/\$f work/kbundle/out/$k/\$f && echo \"same \$f\"; done && cmp kernel/$k.SHA256SUMS work/kbundle/out/$k.SHA256SUMS && echo 'same manifest' && cd kernel && sha256sum -c $k.SHA256SUMS" || rc=1
work/logged.sh "$E/kernel-guest-requirements.txt" podman run --rm --name lending-guest-r2-kernel-reqs --network=none --cpus 2 --memory 2g \
    -v "$L/work/kbuild/out:/out:ro" -v "$L/work/kbundle/out:/bundle:ro" -v "$L/work/kbuild/build/linux:/tree:ro" -v "$L/kernel/verify:/verify:ro" \
    localhost/guest-kernel-toolchain:893f7eeffce8 bash /verify/kernel-requirements.sh || rc=1

work/logged.sh "$E/mesa-build-config.txt" podman run --rm --name lending-guest-r2-mesa-config --network=none --cpus 2 --memory 4g \
    -v "$L/work/mesa/rpmbuild:/rpmbuild:ro" -v "$L/logs:/logs:ro" -v "$L/mesa:/mesa:ro" -v "$L/mesa/verify:/verify:ro" \
    localhost/lending-guest-mesabuild:f44 bash /verify/build-config.sh || rc=1
for stage in fresh upgrade; do
    work/logged.sh "$E/mesa-install-$stage.txt" podman run --rm --name "lending-guest-r2-mesa-install-$stage" --cpus 4 --memory 8g \
        -v "$L/mesa:/mesa:ro" -v "$L/mesa/verify:/verify:ro" "$BASE" bash /verify/install.sh "$stage" || rc=1
done
work/logged.sh "$E/mesa-feature-vs-stock.txt" podman run --rm --name lending-guest-r2-mesa-feature --cpus 2 --memory 4g \
    -v "$L/mesa:/mesa:ro" -v "$L/mesa/verify:/verify:ro" "$BASE" bash /verify/feature-vs-stock.sh || rc=1
(cd mesa && sha256sum -c --quiet SHA256SUMS) && echo "mesa/SHA256SUMS: all files match" | tee "$E/mesa-sha256sums-check.txt" || rc=1
echo "RUN_R1_SUITE_ON_R2_DONE rc=$rc"
exit $rc
