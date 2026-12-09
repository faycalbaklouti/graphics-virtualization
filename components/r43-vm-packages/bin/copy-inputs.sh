#!/bin/bash
# Copy this lane's read-only inputs into inputs/. Each copy must have the same
# sha256 as its source; the kernel bundle and the Mesa RPMs must also match the
# guest lane's manifests, and the stock RPM the pkg lane's stock/SHA256SUMS.
set -euo pipefail
. "$(dirname "$0")/lib.sh"
I=$L/inputs G=$RUN_DIR/guest P=$RUN_DIR/pkg Q=$RUN_DIR/qubes
: > "$I/SOURCES.txt"
cpv() { # cpv SRC DST(relative to inputs/)
  local s=$1 d=$I/$2 a b
  mkdir -p "$(dirname "$d")"
  cp -- "$s" "$d"; chmod a-w "$d"
  a=$(sha256sum < "$s" | cut -d' ' -f1); b=$(sha256sum < "$d" | cut -d' ' -f1)
  [ "$a" = "$b" ] || { echo "MISMATCH $s"; return 1; }
  printf '%s  %s  <-  %s\n' "$b" "$2" "$s" | tee -a "$I/SOURCES.txt"
}
cpv "$G/HANDOFF.md" guest/HANDOFF.md
cpv "$G/payload.json" guest/payload.json
cpv "$G/kernel/$KVER.SHA256SUMS" "guest/kernel/$KVER.SHA256SUMS"
for f in vmlinuz initramfs modules.img default-kernelopts-common.txt memory-hotplug-supported; do
  cpv "$G/kernel/$KVER/$f" "guest/kernel/$KVER/$f"
done
[ "$(ls "$G/kernel/$KVER" | wc -l)" = 5 ] || { echo "bundle has other files"; exit 1; }
cpv "$G/mesa/SHA256SUMS" guest/mesa/SHA256SUMS
for f in "$G"/mesa/*.rpm; do cpv "$f" "guest/mesa/rpms/$(basename "$f")"; done
cpv "$P/HANDOFF.md" pkg/HANDOFF.md
cpv "$P/HOWTO-INSTALL.md" pkg/HOWTO-INSTALL.md
cpv "$P/builder/README.md" pkg/builder/README.md
for f in "$P"/builder/bin/*.sh; do cpv "$f" "pkg/builder/bin/$(basename "$f")"; done
cpv "$P/stock/SHA256SUMS" pkg/stock/SHA256SUMS
cpv "$P/stock/rpms/kernel-latest-qubes-vm-7.3.7-1.qubes.fc41.x86_64.rpm" pkg/stock/kernel-latest-qubes-vm-7.3.7-1.qubes.fc41.x86_64.rpm
cpv "$P/repo/RPM-GPG-KEY-virtgpu-lab" pkg/repo/RPM-GPG-KEY-virtgpu-lab
cpv "$P/repo/RPM-GPG-KEY-virtgpu-lab.fingerprint" pkg/repo/RPM-GPG-KEY-virtgpu-lab.fingerprint
cpv "$Q/HANDOFF.md" qubes/HANDOFF.md
echo "== guest kernel manifest"
(cd "$I/guest/kernel" && sha256sum -c "$KVER.SHA256SUMS")
echo "== guest Mesa manifest, the 13 binary RPMs"
n=$(grep -c -v -e ' debuginfo/' -e ' srpm/' "$I/guest/mesa/SHA256SUMS")
[ "$n" = 13 ] && [ "$(ls "$I/guest/mesa/rpms" | wc -l)" = 13 ]
(cd "$I/guest/mesa/rpms" && grep -v -e ' debuginfo/' -e ' srpm/' ../SHA256SUMS | sha256sum -c)
echo "== stock RPM against pkg/stock/SHA256SUMS"
(cd "$I/pkg/stock" && grep ' kernel-latest-qubes-vm-7.3.7-1.qubes.fc41.x86_64.rpm$' SHA256SUMS | sha256sum -c)
echo "== public lab key fingerprint"
podman run --rm --network=none -v "$I/pkg/repo/RPM-GPG-KEY-virtgpu-lab:/k:ro" "$PKG_IMG" \
  sh -c 'GNUPGHOME=$(mktemp -d) gpg --batch --with-colons --show-keys /k 2>/dev/null | awk -F: '"'"'$1=="fpr"{print $10}'"'"'' > "$I/key-fpr.txt"
cat "$I/key-fpr.txt"; [ "$(cat "$I/key-fpr.txt")" = "$LAB_FPR" ]
(cd "$I" && find . -type f ! -name SHA256SUMS ! -name SOURCES.txt ! -name key-fpr.txt -printf '%P\n' | sort | xargs -d '\n' sha256sum > SHA256SUMS)
echo "inputs: $(wc -l < "$I/SHA256SUMS") files"
