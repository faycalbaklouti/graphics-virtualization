#!/bin/bash
# Sign RPMs with the lab key and publish them as a dnf repository for dom0,
# with qubes-builderv2's own commands:
#   plugins/sign_rpm/scripts/sign-rpm  rpmsign --digest-algo=sha256 --rpmv3 --addsign,
#                                      skipped for an RPM that already has a valid lab signature
#   plugins/publish_rpm                createrepo_c, then gpg --detach-sign --armor of
#                                      repodata/repomd.xml into repodata/repomd.xml.asc
# The private key stays in keys/gnupg of the pkg lane on this host; the
# container has no network.
# usage: publish-repo.sh OUT_DIR RPM_DIR...
#   OUT_DIR is emptied of RPMs and metadata, then receives every binary RPM
#   found as */rpms/*.rpm under the RPM_DIRs (source RPMs are not published).
set -euo pipefail
. "$(dirname "$0")/lib.sh"
[ "$#" -ge 2 ] && [ -n "$1" ] || { echo "usage: $0 OUT_DIR RPM_DIR..." >&2; exit 2; }
out=$1; shift
K=$RUN_DIR/pkg/keys
fpr=$(cat "$K/fingerprint")
mkdir -p "$out"
rm -rf -- "$out/repodata"
find "$out" -maxdepth 1 -name '*.rpm' -delete
find "$@" -path '*/rpms/*.rpm' ! -name '*.src.rpm' -exec cp -t "$out" -- {} +
log "publishing $(find "$out" -maxdepth 1 -name '*.rpm' | wc -l) RPMs into $out, key $fpr"
prun --network=none -v "$K:/keys" -v "$out:/repo" -v "$QB/qubesbuilder/plugins:/plugins:ro" \
  -e GNUPGHOME=/keys/gnupg "$IMG" bash -euo pipefail -c '
    fpr=$1
    printf "%%_gpg_name %s\n%%_gpg_path /keys/gnupg\n" "$fpr" > /root/.rpmmacros
    db=$(mktemp -d)
    rpmkeys --dbpath="$db" --import /keys/RPM-GPG-KEY-virtgpu-lab
    for rpm in /repo/*.rpm; do
      /plugins/sign_rpm/scripts/sign-rpm --sign-key "$fpr" --db-path "$db" --rpm "$rpm"
    done
    cd /repo
    createrepo_c .
    gpg --batch --no-tty --yes --detach-sign --armor -u "$fpr" repodata/repomd.xml > repodata/repomd.xml.asc
    gpgconf --kill all
  ' _ "$fpr"
(cd "$out" && sha256sum -- *.rpm repodata/repomd.xml repodata/repomd.xml.asc)
