#!/bin/bash
# Client checks of the guest lane; each step's output and exit status go to evidence/ through logged.sh.
set -uo pipefail
L=/srv/qubes-lab/runs/lending.QfgOPc8i/guest
BASE=registry.fedoraproject.org/fedora@sha256:fda4ca1ebd3e2a3eee136d17aa711198bb38c33283c23cdba0c5ec55a39a38c1
cd "$L"
rc=0
mkdir -p work/client-build-r2 work/client-tests/lavapipe work/client-tests/gpu
echo "client source revision: $(git -C client rev-parse HEAD)" > evidence/client-build-and-expect-r2.revision
work/logged.sh evidence/client-build-and-expect-r2.txt podman run --rm --name lending-guest-client-build-r2 --network=none --cpus 2 --memory 4g \
    -v "$L/client/src:/src:ro" -v "$L/work/client-build-r2:/build" localhost/lending-guest-clientbuild:f44 bash /src/tests/build-and-expect.sh || rc=1
install -m 0755 work/client-build-r2/release/vk-nonce-present client/vk-nonce-present || rc=1
(cd client && podman build --cpu-period=100000 --cpu-quota=400000 --memory=8g -v "$L/mesa:/rpms:ro" --build-arg BASE="$BASE" \
    -f Containerfile.test -t localhost/lending-guest-clienttest:f44 .) > logs/clienttest-image.log 2>&1 || rc=1
echo "EXIT(clienttest image)=$? $(tail -1 logs/clienttest-image.log)"
work/logged.sh evidence/client-present-lavapipe.txt podman run --rm --name lending-guest-present-lavapipe --network=none --cpus 4 --memory 8g \
    -v "$L/client/src:/src:ro" -v "$L/work/client-build-r2:/build:ro" -v "$L/work/client-prefix:/prefix:ro" \
    -v "$L/work/client-tests/lavapipe:/out" localhost/lending-guest-clienttest:f44 bash /src/tests/present-checks.sh lavapipe || rc=1
work/logged.sh evidence/client-present-radv-host-igpu.txt podman run --rm --name lending-guest-present-gpu --network=none --cpus 4 --memory 8g \
    --device /dev/dri/renderD128 --group-add keep-groups \
    -v "$L/client/src:/src:ro" -v "$L/work/client-build-r2:/build:ro" -v "$L/work/client-prefix:/prefix:ro" \
    -v "$L/work/client-tests/gpu:/out" localhost/lending-guest-clienttest:f44 bash /src/tests/present-checks.sh gpu || rc=1
echo "RUN_VERIFY_CLIENT_DONE rc=$rc"
exit $rc
