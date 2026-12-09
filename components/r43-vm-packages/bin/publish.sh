#!/bin/bash
# Sign and publish this lane's two repositories with the pkg lane's
# publish-repo.sh, which uses the lab key in place in pkg/keys (never copied):
#   repo/dom0-fc41-vm  the VM-kernel RPM from build/rpms
#   repo/vm-fc44       the 13 Mesa RPMs from inputs/guest/mesa/rpms
# Then add the public key (from the pkg lane's published copy) and list hashes.
set -euo pipefail
. "$(dirname "$0")/lib.sh"
PUB=$RUN_DIR/pkg/builder/bin/publish-repo.sh
ev publish-dom0-fc41-vm "$PUB" "$L/repo/dom0-fc41-vm" "$L/build"
ev publish-vm-fc44 "$PUB" "$L/repo/vm-fc44" "$L/inputs/guest/mesa"
cp "$L/inputs/pkg/repo/RPM-GPG-KEY-virtgpu-lab" "$L/repo/RPM-GPG-KEY-virtgpu-lab"
chmod 0644 "$L/repo/RPM-GPG-KEY-virtgpu-lab"
cmp "$L/repo/RPM-GPG-KEY-virtgpu-lab" "$RUN_DIR/pkg/repo/RPM-GPG-KEY-virtgpu-lab"
[ "$(ls "$L"/repo/dom0-fc41-vm/*.rpm | wc -l)" = 1 ] && [ "$(ls "$L"/repo/vm-fc44/*.rpm | wc -l)" = 13 ]
(cd "$L/repo" && find . -type f -printf '%P\n' | sort | xargs -d '\n' sha256sum > ../repo.SHA256SUMS)
cat "$L/repo.SHA256SUMS"
