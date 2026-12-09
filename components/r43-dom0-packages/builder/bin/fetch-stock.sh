#!/bin/bash
# Download the stock Qubes R4.3 dom0 packages that the lane rebuilds, from the
# signed Qubes repositories (repo_gpgcheck=1), and check their package
# signatures against the Qubes R4.3 key in a scratch rpmdb.
set -euo pipefail
. "$(dirname "$0")/lib.sh"
S=$L/stock; mkdir -p "$S/rpms"
prun -v "$S:/stock" -v "$B/bin:/lane-bin:ro" "$IMG" bash -euo pipefail -c '
  q() { dnf -y -q repoquery --repo="$1" --qf "%{name} %{epoch} %{version} %{release} %{arch} %{sourcerpm} %{repoid}\n" "*"; }
  q qubes-dom0-current-testing > /tmp/ct.txt
  q qubes-dom0-current > /tmp/c.txt
  { awk "\$6==\"xen-4.19.6-7.fc41.src.rpm\" || \$6==\"kernel-latest-7.3.7-1.qubes.fc41.src.rpm\"" /tmp/ct.txt
    awk "\$6==\"libvirt-10.5.0-3.fc41.src.rpm\" || \$6==\"libvirt-python-10.5.0-3.fc41.src.rpm\" || \$6==\"qubes-core-dom0-4.3.53-1.fc41.src.rpm\"" /tmp/c.txt
  } | sort -u > /stock/stock-packages.txt
  echo "# name epoch version release arch sourcerpm repo"; cat /stock/stock-packages.txt
  echo "# xen-hypervisor and kernel-latest in each repo:"
  grep -h -E "^(xen-hypervisor|kernel-latest) " /tmp/c.txt /tmp/ct.txt | sort -u
  while read -r n e v r a s repo; do
    dnf -y -q download --repo="$repo" --destdir=/stock/rpms "$n-$e:$v-$r.$a"
  done < /stock/stock-packages.txt
  mkdir -p /tmp/rpmdb
  rpmkeys --root /tmp/rpmdb --import /etc/pki/rpm-gpg/RPM-GPG-KEY-qubes-4.3-primary
  echo "\$ rpmkeys --root <scratch> --import RPM-GPG-KEY-qubes-4.3-primary; rpmkeys --root <scratch> -K --define=_pkgverify_level all /stock/rpms/*.rpm"
  rpmkeys --root /tmp/rpmdb -K --define="_pkgverify_level all" /stock/rpms/*.rpm
  cd /stock/rpms && sha256sum -- *.rpm > /stock/SHA256SUMS
'
