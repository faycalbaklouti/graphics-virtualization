#!/bin/bash
# dnf install of the VM-kernel RPM from the signed repository in a fresh
# Fedora 41 container with no network, through the shipped .repo file and the
# lab key as HOWTO-VM.md installs them in dom0.
# qubes-core-dom0 cannot exist in a container: a labelled TEST DOUBLE package
# provides that name, the vm-kernels directory and stub qubes-prefs and qvm-ls
# whose answers come from /etc/testdouble/*. It stands in for dom0; it is not
# Qubes. Checks:
#  - without a qubes-core-dom0 provider dnf refuses (dnf has no --nodeps);
#  - with the test double, the install succeeds, and the only filesystem
#    changes are the kernel directory and rpm/dnf state;
#  - HOWTO-VM.md's "dom0-check" block, run verbatim, shows the lab key,
#    "rpm -V clean" and five manifest lines "OK";
#  - %preun refuses removal while a qube uses the kernel and while it is the
#    default kernel, allows a reinstall while in use, and allows removal when
#    only another kernel (same prefix) is in use.
# mounts: repo at its baseurl, /in/{virtgpu-lab-vmkernel.repo,HOWTO-VM.md}, /key, /td
set -u
K=7.4.0-rc4-next-20261127-virtgpu-guest; D=/var/lib/qubes/vm-kernels/$K; id=virtgpu-lab-vmkernel; N=qubes-virtgpu-vm-kernel
fail=0; ok() { echo "PASS $1"; }; bad() { echo "FAIL $1"; fail=1; }
step() { local name=$1; shift; echo "\$ $*"; "$@" > "/scratch/$name.out" 2>&1; local rc=$?; cat "/scratch/$name.out"; echo "# exit status $rc"; eval "rc_$name=$rc"; }
mkdir -p /scratch
install -m 0644 /key/RPM-GPG-KEY-virtgpu-lab /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
rpmkeys --import /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
install -m 0644 /in/$id.repo /etc/yum.repos.d/$id.repo
rpm -q rpm dnf5
DNF=(dnf -y "--repo=$id")
step nodeps "${DNF[@]}" install $N
[ "$rc_nodeps" != 0 ] && grep -q "qubes-core-dom0" /scratch/nodeps.out && ok "without a qubes-core-dom0 provider dnf refuses the install" || bad "nodeps"
step td rpm -i /td/qubes-core-dom0-testdouble-0-1.noarch.rpm
snap() { find / -xdev \( -path /proc -o -path /sys -o -path /dev -o -path /scratch -o -path /tmp -o -path /run \) -prune -o -printf '%p\t%y\t%s\t%C@\n' 2>/dev/null | sort; }
changed() { comm -3 "$1" "$2" | sed 's/^\t//' | cut -f1 | sort -u; }
allow="^($D(/.*)?|/var/lib/qubes/vm-kernels|/usr/lib/sysimage/rpm(/.*)?|/usr/lib/sysimage/libdnf5(/.*)?|/var/cache/libdnf5(/.*)?|/var/lib/dnf(/.*)?|/var/log(/dnf5\.log.*)?|/var/cache(/ldconfig.*)?|/usr/lib/sysimage|/var/lib/rpm(/.*)?|/var|/var/tmp)$"
# /var and /var/tmp are allowed as directory entries only: rpm writes and then
# deletes its transaction scratch files in /var/tmp. Any file left under
# /var/tmp/ is still reported.
snap > /scratch/s1.txt; mkdir /etc/r43vm-selftest; echo probe > /etc/r43vm-selftest/probe; snap > /scratch/s2.txt; rm -rf /etc/r43vm-selftest
changed /scratch/s1.txt /scratch/s2.txt | grep -v -E "$allow" > /scratch/selftest.txt
echo "detector self-test, reported paths:"; cat /scratch/selftest.txt
grep -qx /etc/r43vm-selftest/probe /scratch/selftest.txt && ok "detector self-test: a file written outside the allowed paths is reported" || bad "change detector cannot fail"
snap > /scratch/before.txt
step install "${DNF[@]}" install $N
snap > /scratch/after.txt
[ "$rc_install" = 0 ] && ok "dnf install from the signed repository (gpgcheck=1, repo_gpgcheck=1)" || bad "install rc=$rc_install"
changed /scratch/before.txt /scratch/after.txt > /scratch/changed.txt
echo "changed paths: $(wc -l < /scratch/changed.txt); in the kernel directory:"
grep -E "^$D" /scratch/changed.txt | tee /scratch/kdir.txt
echo "outside the kernel directory and rpm/dnf state:"
grep -v -E "$allow" /scratch/changed.txt | tee /scratch/unexpected.txt
[ "$(wc -l < /scratch/kdir.txt)" = 6 ] && [ ! -s /scratch/unexpected.txt ] && ok "the transaction changed the kernel directory (6 paths) and otherwise only rpm/dnf state" || bad "changed paths"
ls -la /var/lib/qubes/vm-kernels; ls -la $D
[ "$(find $D -type f | wc -l)" = 5 ] && ok "5 files in $D" || bad "file count"
awk '/^```sh dom0-check$/{f=1; next} /^```$/{f=0} f' /in/HOWTO-VM.md > /scratch/dom0-check.sh
echo "== HOWTO-VM.md dom0-check block"; cat /scratch/dom0-check.sh
step howtocheck bash -eu /scratch/dom0-check.sh
[ "$rc_howtocheck" = 0 ] && grep -q "Key ID e3caca4e34fcb02f" /scratch/howtocheck.out && grep -qx "rpm -V clean" /scratch/howtocheck.out \
  && [ "$(grep -c ': OK$' /scratch/howtocheck.out)" = 5 ] && ok "HOWTO dom0-check: lab key, rpm -V clean, 5 hashes OK" || bad "HOWTO dom0-check"
installed() { rpm -q $N > /dev/null 2>&1; }
printf 'gpu-a  Halted  AppVM  red  fedora-44-xfce  -  %s\n' "$K" > /etc/testdouble/qvm-ls-kernel; : > /etc/testdouble/default-kernel
step inuse dnf -y remove $N
installed && [ -f $D/vmlinuz ] && grep -q "used by at least one VM, cannot remove" /scratch/inuse.out && ok "%preun refuses removal while a qube uses the kernel (dnf rc=$rc_inuse)" || bad "inuse"
: > /etc/testdouble/qvm-ls-kernel; echo "$K" > /etc/testdouble/default-kernel
step isdefault dnf -y remove $N
installed && grep -q "set as default VM kernel, cannot remove" /scratch/isdefault.out && ok "%preun refuses removal while it is the default VM kernel (dnf rc=$rc_isdefault)" || bad "isdefault"
printf 'gpu-a  Halted  AppVM  red  fedora-44-xfce  -  %s\n' "$K" > /etc/testdouble/qvm-ls-kernel; : > /etc/testdouble/default-kernel
step reinstall "${DNF[@]}" reinstall $N
[ "$rc_reinstall" = 0 ] && [ "$(rpm -q $N | wc -l)" = 1 ] && (cd /var/lib/qubes/vm-kernels && sha256sum -c --quiet /in/manifest) && ok "reinstall while in use succeeds; one instance, files intact" || bad "reinstall"
printf 'gpu-b  Halted  AppVM  red  fedora-44-xfce  -  %s2\n' "$K" > /etc/testdouble/qvm-ls-kernel
step otherkernel dnf -y remove $N
[ "$rc_otherkernel" = 0 ] && ! installed && [ ! -e $D ] && [ -d /var/lib/qubes/vm-kernels ] && ok "removal allowed when only ${K}2 is in use; directory gone" || bad "otherkernel"
[ $fail = 0 ] && echo "RESULT PASS" || echo "RESULT FAIL"
