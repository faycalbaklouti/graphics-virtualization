# Settings shared by the r43-vm lane scripts. Source it from bash scripts that
# already run with `set -euo pipefail`.
RUN_DIR=/srv/qubes-lab/runs/lending.QfgOPc8i
L=$RUN_DIR/r43-vm
# Round-1 evidence stays unchanged in evidence/; round 2 writes to evidence/r2.
EV=$L/evidence/r2
KVER=7.4.0-rc4-next-20261127-virtgpu-guest
DIST_TAG=virtgpulab1.fc41
NAME=qubes-virtgpu-vm-kernel
# The pkg lane's Fedora 41 builder image (rpm-build, rpm-sign, createrepo_c).
PKG_IMG=localhost/lending-pkg-rpmbuild
# Fresh-container images: Fedora 41 pinned as in the pkg lane, Fedora 44 by local image id.
F41=registry.fedoraproject.org/fedora@sha256:893f7eeffce8e3e2bb2bc62786ba5603fb1e0bd6ba07091acb892266b95bafdf
F44=registry.fedoraproject.org/fedora:44
TOOLS_IMG=localhost/lending-r43-vm-tools
TMPL_IMG=localhost/lending-r43-vm-template
LAB_FPR=483A4C3E8D82CED2BA2A33DDE3CACA4E34FCB02F
LAB_KEY=$L/repo/RPM-GPG-KEY-virtgpu-lab
CAPS=(--cpus 6 --memory 12g)

log() { printf '[%s] %s\n' "$(date -u +%FT%TZ)" "$*"; }

# ev NAME CMD...: run CMD; evidence/NAME.txt gets the time, the exact command
# line, its full output and its exit status. Returns CMD's status.
ev() {
  local name=$1; shift
  local f=$EV/$name.txt rc=0
  mkdir -p "$(dirname "$f")"
  printf '# %s\n# command: %s\n' "$(date -u +%FT%TZ)" "$(printf '%q ' "$@")" > "$f"
  "$@" >> "$f" 2>&1 || rc=$?
  printf '# exit status %s\n' "$rc" >> "$f"
  printf '%s exit=%s %s\n' "$name" "$rc" "${f#"$L"/}"
  return "$rc"
}
