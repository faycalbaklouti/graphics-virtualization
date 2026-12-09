Name:      qubes-core-dom0-testdouble
Version:   0
Release:   1
Summary:   TEST DOUBLE of qubes-core-dom0 for the r43-vm container tests, not Qubes
License:   MIT
BuildArch: noarch
Provides:  qubes-core-dom0

%description
TEST DOUBLE. Provides the name qubes-core-dom0, the directory
/var/lib/qubes/vm-kernels, and stub qubes-prefs and qvm-ls commands whose
answers come from /etc/testdouble/default-kernel and
/etc/testdouble/qvm-ls-kernel. It stands in for a Qubes dom0 in a container.

%install
install -d %{buildroot}/usr/bin %{buildroot}/var/lib/qubes/vm-kernels %{buildroot}/etc/testdouble
cat > %{buildroot}/usr/bin/qubes-prefs <<'EOF'
#!/bin/sh
# TEST DOUBLE of qubes-prefs: answers only "[-g] default-kernel".
[ "$1" = -g ] && shift
[ "$1" = default-kernel ] || exit 2
cat /etc/testdouble/default-kernel 2>/dev/null
exit 0
EOF
cat > %{buildroot}/usr/bin/qvm-ls <<'EOF'
#!/bin/sh
# TEST DOUBLE of qvm-ls: a header line, then /etc/testdouble/qvm-ls-kernel.
echo "NAME  STATE  CLASS  LABEL  TEMPLATE  NETVM  KERNEL"
cat /etc/testdouble/qvm-ls-kernel 2>/dev/null
exit 0
EOF

%files
%attr(0755,root,root) /usr/bin/qubes-prefs
%attr(0755,root,root) /usr/bin/qvm-ls
%dir /var/lib/qubes
%dir /var/lib/qubes/vm-kernels
%dir /etc/testdouble
