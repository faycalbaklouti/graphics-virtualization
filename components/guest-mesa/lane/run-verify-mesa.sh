#!/bin/bash
# Mesa checks of the guest lane; each step's output and exit status go to evidence/ through logged.sh.
set -uo pipefail
L=/srv/qubes-lab/runs/lending.QfgOPc8i/guest
BASE=registry.fedoraproject.org/fedora@sha256:fda4ca1ebd3e2a3eee136d17aa711198bb38c33283c23cdba0c5ec55a39a38c1
cd "$L"
rc=0
work/logged.sh evidence/mesa-build-config.txt podman run --rm --name lending-guest-mesa-config --network=none --cpus 2 --memory 4g \
    -v "$L/work/mesa/rpmbuild:/rpmbuild:ro" -v "$L/logs:/logs:ro" -v "$L/mesa:/mesa:ro" -v "$L/mesa/verify:/verify:ro" \
    localhost/lending-guest-mesabuild:f44 bash /verify/build-config.sh || rc=1
for stage in fresh upgrade; do
    work/logged.sh "evidence/mesa-install-$stage.txt" podman run --rm --name "lending-guest-mesa-install-$stage" --cpus 4 --memory 8g \
        -v "$L/mesa:/mesa:ro" -v "$L/mesa/verify:/verify:ro" "$BASE" bash /verify/install.sh "$stage" || rc=1
done
work/logged.sh evidence/mesa-feature-vs-stock.txt podman run --rm --name lending-guest-mesa-feature --cpus 2 --memory 4g \
    -v "$L/mesa:/mesa:ro" -v "$L/mesa/verify:/verify:ro" "$BASE" bash /verify/feature-vs-stock.sh || rc=1
echo "RUN_VERIFY_MESA_DONE rc=$rc"
exit $rc
