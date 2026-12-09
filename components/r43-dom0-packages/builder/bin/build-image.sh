#!/bin/bash
# Build the lane's Fedora 41 build root image (network: Fedora mirrors).
set -euo pipefail
. "$(dirname "$0")/lib.sh"
cd "$B"
podman build --pull=never --cpu-period=100000 --cpu-quota=$((CPUS*100000)) --memory "$MEM" \
  -t "$IMG" -f Containerfile .
podman image inspect "$IMG" --format 'image {{.Id}} created {{.Created}}'
podman run --rm --network=none "$IMG" rpm -qa --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' | sort > "$L/evidence/builder-image-rpm-qa.txt"
# gcc is deliberately absent: like mock's @buildsys-build root, each spec must BuildRequire it.
podman run --rm --network=none "$IMG" sh -c 'rpm --eval "dist=%{dist} fedora=%{fedora}"; rpm -q rpm-build binutils glibc dnf5 dnf5-plugins createrepo_c rpm-sign sequoia-sqv sequoia-sq gnupg2 rpmdevtools git-core; ! rpm -q gcc'
