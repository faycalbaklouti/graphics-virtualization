#!/bin/bash
# Runs in localhost/lending-qa-f41fmt (Fedora 41, rpm 4.20, dnf5) without network. Records the real
# output of RAW-FORMAT S01's `rpm -q --qf ... %{SIGPGP:pgpsig}` (also for packages that are not
# installed) and of `dnf history info last`, with two empty packages signed by a throwaway key made
# here and discarded with the container.
set -euo pipefail
export HOME=/tmp/home GNUPGHOME=/tmp/home/.gnupg
mkdir -p "$GNUPGHOME"
chmod 700 "$GNUPGHOME"
. /etc/os-release
echo "== $PRETTY_NAME; $(rpm --version); $(dnf --version | head -n 1)"
gpg --batch --pinentry-mode loopback --passphrase '' \
    --quick-gen-key 'lend-qa format sample, throwaway <format-sample@invalid>' rsa3072 sign never 2>/dev/null
fpr=$(gpg --list-keys --with-colons | awk -F: '/^fpr:/ {print $10; exit}')
echo "throwaway key fingerprint $fpr, key ID ${fpr: -16}"
gpg --export --armor "$fpr" > /tmp/key.asc
top=/tmp/rpmbuild
mkdir -p "$top/SPECS"
for rel in 6.fc41 6.lend1.fc41; do
    cat > "$top/SPECS/xen-hypervisor-$rel.spec" <<EOF
Name: xen-hypervisor
Epoch: 2001
Version: 4.19.6
Release: $rel
Summary: Empty package for a format sample
License: GPL-2.0-only
%description
Empty package: only its header is used, to record real rpm and dnf output formats.
%files
EOF
    rpmbuild --quiet --define "_topdir $top" -bb "$top/SPECS/xen-hypervisor-$rel.spec"
done
rpmsign --define "_gpg_name $fpr" --define '_gpg_sign_cmd_extra_args --pinentry-mode loopback' \
    --addsign "$top"/RPMS/x86_64/*.rpm
rpm --import /tmp/key.asc
rpm -i "$top/RPMS/x86_64/xen-hypervisor-4.19.6-6.fc41.x86_64.rpm"
dnf -y --disable-repo='*' install "$top/RPMS/x86_64/xen-hypervisor-4.19.6-6.lend1.fc41.x86_64.rpm"
show() {
    local rc=0
    printf '$'
    printf ' %q' "$@"
    printf '\n'
    "$@" || rc=$?
    echo "exit status $rc"
}
show dnf history info last
show rpm -q --qf '%{NAME} %{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH} %{SIGPGP:pgpsig}\n' \
    xen-hypervisor rpm qubes-virtgpu-host xen-vhost-frontend
show rpm -q --qf '%{NAME} %{RSAHEADER:pgpsig}\n' xen-hypervisor rpm
show rpmkeys -Kv "$top/RPMS/x86_64/xen-hypervisor-4.19.6-6.lend1.fc41.x86_64.rpm"
