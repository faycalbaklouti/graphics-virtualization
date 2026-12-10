#!/bin/bash
# Runs in localhost/lending-qa-f41fmt without network: does rpm 4.20 fill %{SIGPGP:pgpsig} for a
# package signed with rpmsign --rpmv3 (RPMv3 header+payload signature)? Throwaway key, discarded.
set -euo pipefail
export HOME=/tmp/home GNUPGHOME=/tmp/home/.gnupg
mkdir -p "$GNUPGHOME"
chmod 700 "$GNUPGHOME"
gpg --batch --pinentry-mode loopback --passphrase '' \
    --quick-gen-key 'lend-qa format sample, throwaway <format-sample@invalid>' rsa3072 sign never 2>/dev/null
fpr=$(gpg --list-keys --with-colons | awk -F: '/^fpr:/ {print $10; exit}')
echo "throwaway key ID ${fpr: -16}"
top=/tmp/rpmbuild
mkdir -p "$top/SPECS"
cat > "$top/SPECS/xen-hypervisor.spec" <<'EOF'
Name: xen-hypervisor
Epoch: 2001
Version: 4.19.6
Release: 6.lend1.fc41
Summary: Empty package for a format sample
License: GPL-2.0-only
%description
Empty package: only its header is used, to record real rpm output formats.
%files
EOF
rpmbuild --quiet --define "_topdir $top" -bb "$top/SPECS/xen-hypervisor.spec" 2>/dev/null
rpmsign --digest-algo=sha256 --rpmv3 --define "_gpg_name $fpr" --define '_gpg_sign_cmd_extra_args --pinentry-mode loopback' \
    --addsign "$top"/RPMS/x86_64/*.rpm 2>&1 | grep -v GPG_TTY
gpg --export --armor "$fpr" > /tmp/key.asc
rpm --import /tmp/key.asc
rpm -i "$top/RPMS/x86_64/xen-hypervisor-4.19.6-6.lend1.fc41.x86_64.rpm"
printf '$ %s\n' "rpm -q --qf '%{NAME} %{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH} %{SIGPGP:pgpsig}\n' xen-hypervisor"
rpm -q --qf '%{NAME} %{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH} %{SIGPGP:pgpsig}\n' xen-hypervisor
echo "LANG=${LANG:-unset} LC_ALL=${LC_ALL:-unset}"
printf '$ %s\n' "LC_ALL=C.UTF-8 rpm -q --qf '%{SIGPGP:pgpsig}\n' xen-hypervisor"
LC_ALL=C.UTF-8 rpm -q --qf '%{SIGPGP:pgpsig}\n' xen-hypervisor
rpmkeys -Kv "$top/RPMS/x86_64/xen-hypervisor-4.19.6-6.lend1.fc41.x86_64.rpm"
