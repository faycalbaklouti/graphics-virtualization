#!/bin/bash
# Container image of the root filesystem of the R4.3.2 ISO's default Fedora 44
# template, made without mounting anything: xorriso extracts the template RPM,
# rpm2cpio unpacks it, root.img is reassembled as the RPM's install step does,
# and debugfs copies the root partition's files (owner, mode and times kept,
# extended attributes not) inside a rootless container. It is a replica for
# package-transaction tests only, not a Qubes VM.
set -euo pipefail
. "$(dirname "$0")/lib.sh"
ISO=/srv/qubes-lab/qubes-iso/Qubes-R4.3.2-x86_64.iso
T=qubes-template-fedora-44-xfce-4.3.0-202609140233.noarch.rpm
W=$L/work/template
mkdir -p "$W"
log "tools image"
podman build --pull=never --cpu-period=100000 --cpu-quota=600000 --memory 12g -t "$TOOLS_IMG:f44" -f "$L/work/tools/Containerfile" "$L/work/tools"
podman image inspect "$TOOLS_IMG:f44" --format 'tools image {{.Id}}'
log "extract $T from the ISO"
rm -f "$W/$T"
xorriso -osirrox on -indev "$ISO" -extract "/Packages/$T" "$W/$T" 2>&1 | tail -n 2
sha256sum "$W/$T"
log "signature, scripts and file list of the template RPM"
podman run --rm --network=none "${CAPS[@]}" -v "$W:/w" -v /srv/qubes-lab/qubes-iso/qubes-release-4.3-signing-key.asc:/k:ro "$TOOLS_IMG:f44" bash -euo pipefail -c '
  db=$(mktemp -d); rpmkeys --dbpath=$db --import /k
  rpmkeys --dbpath=$db -Kv /w/'"$T"'
  rpm -qp --scripts /w/'"$T"' | head -60
  rpm -qlpv /w/'"$T"' | head -40'
log "unpack and reassemble root.img"
podman run --rm --network=none "${CAPS[@]}" -v "$W:/w" "$TOOLS_IMG:f44" bash -euo pipefail -c '
  rm -rf /w/x; mkdir -p /w/x; cd /w/x
  rpm2cpio /w/'"$T"' | cpio -idm --quiet
  d=$(dirname "$(find . -name "root.img.part.*" | sort | head -n 1)")
  ls -la "$d"
  rm -rf /w/t; mkdir /w/t
  if file -b "$d"/root.img.part.00 | grep -q tar; then cat "$d"/root.img.part.* | tar -xSf - -C /w/t; else cat "$d"/root.img.part.* > /w/t/root.img; fi
  img=$(find /w/t -name root.img -type f); echo "root.img member: ${img#/w/t/}"
  mv "$img" /w/root.img
  rm -rf /w/x /w/t
  ls -lsh /w/root.img; sfdisk -d /w/root.img'
start=$(podman run --rm --network=none -v "$W:/w" "$TOOLS_IMG:f44" sfdisk -J /w/root.img |
  python3 -c 'import json,sys; p=json.load(sys.stdin)["partitiontable"]["partitions"]; print(max(p, key=lambda x: x["size"])["start"])')
echo "root partition start sector $start"
log "copy the root partition and import it"
podman image rm -f "$TMPL_IMG:fedora-44-xfce" >/dev/null 2>&1 || true
podman run --rm --network=none "${CAPS[@]}" -e START="$start" -v "$W:/w:ro" "$TOOLS_IMG:f44" bash -euo pipefail -c '
  img="/w/root.img?offset=$((START*512))"
  debugfs -R stats "$img" 2>/dev/null | grep -E "^(Filesystem volume name|Block count|Free blocks|Inode count|Free inodes):" >&2 || true
  mkdir /rootfs
  names=$(debugfs -R "ls -p /" "$img" 2>/dev/null | awk -F/ '"'"'NF>5 && $6!="." && $6!=".." && $6!="lost+found" {printf "/%s ", $6}'"'"')
  echo "top level: $names" >&2
  debugfs -R "rdump $names /rootfs" "$img" >/dev/null 2>/tmp/rdump.err || { tail -n 20 /tmp/rdump.err >&2; exit 1; }
  echo "debugfs messages: $(grep -v -c "^debugfs" /tmp/rdump.err || true)" >&2
  tar -C /rootfs --numeric-owner -cf - .' | podman import --change 'CMD ["/bin/bash"]' - "$TMPL_IMG:fedora-44-xfce"
podman image inspect "$TMPL_IMG:fedora-44-xfce" --format 'template image {{.Id}} size {{.Size}}'
log "template facts"
podman run --rm --network=none "$TMPL_IMG:fedora-44-xfce" bash -c '
  . /etc/os-release; echo "os: $PRETTY_NAME"
  rpm -q dnf5 libdnf5 python3-libdnf5 python3-dnf rpm vulkan-loader libdrm qubes-core-agent 2>&1
  echo "== mesa packages"; rpm -qa "mesa-*" | sort
  echo "== repo ids"; grep -h "^\[" /etc/yum.repos.d/*.repo | tr -d "[]" | sort
  ls -la /etc/dnf/ 2>&1 | head -20'
rm -f "$W/root.img"
echo DONE
