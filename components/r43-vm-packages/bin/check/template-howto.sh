#!/bin/bash
# The template part of HOWTO-VM.md (its "sh template" blocks, verbatim, in one
# shell) in a container made from the root filesystem of the R4.3.2 ISO's
# fedora-44-xfce template: a replica for package transactions, not a Qubes VM.
# No network; the files are where qvm-copy-to-vm puts them. Then the version
# lock against a TEST DOUBLE repository holding an empty mesa-dri-drivers 99.0
# (a stand-in for a later Fedora update): with dnf5, and with libdnf5 set up
# as the Qubes updater's dnf5 path does (lock_probe.py). Control: the same
# queries with the lock file moved away must offer the test double.
set -u
V=26.2.8-1.fc44.amdvirtio1
M="mesa-dri-drivers mesa-filesystem mesa-libEGL mesa-libGL mesa-libgbm mesa-vulkan-drivers"
fail=0; ok() { echo "PASS $1"; }; bad() { echo "FAIL $1"; fail=1; }
step() { local name=$1; shift; echo "\$ $*"; "$@" > "/scratch/$name.out" 2>&1; local rc=$?; cat "/scratch/$name.out"; echo "# exit status $rc"; eval "rc_$name=$rc"; }
mkdir -p /scratch/probe.d
. /etc/os-release; echo "replica: $PRETTY_NAME"; rpm -q dnf5 libdnf5 python3-libdnf5 rpm
rpm -qa --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' | sort > /scratch/qa-before.txt
grep '^mesa-' /scratch/qa-before.txt
echo "== Qubes repository overrides"; cat /etc/dnf/repos.override.d/99-config_manager.repo
awk '/^```sh template$/{f=1; next} /^```$/{f=0} f' /in/HOWTO-VM.md > /scratch/steps.sh
echo "== HOWTO-VM.md template blocks, run verbatim with bash -eu in one shell"; cat /scratch/steps.sh
step howto bash -eu /scratch/steps.sh
[ "$rc_howto" = 0 ] && ok "HOWTO template steps exit 0" || bad "HOWTO template steps rc=$rc_howto"
grep -qx "fingerprint OK" /scratch/howto.out && ok "fingerprint check printed OK" || bad "fingerprint"
grep -q "^483a4c3e8d82ced2ba2a33dde3caca4e34fcb02f Qubes virtio-GPU lab packages" /scratch/howto.out && ok "rpmkeys --list shows the lab key" || bad "key list"
grep -qx "rpm -V clean" /scratch/howto.out && ok "rpm -V of the six packages is clean" || bad "rpm -V"
[ "$(grep -c -E "^mesa-[a-zA-Z-]+-$V\.x86_64  RSA/SHA256, .*, Key ID e3caca4e34fcb02f$" /scratch/howto.out)" = 6 ] && ok "HOWTO 2.5 shows the lab key on all six packages" || bad "signature lines"
rpm -qa --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' | sort > /scratch/qa-after.txt
comm -23 /scratch/qa-before.txt /scratch/qa-after.txt > /scratch/removed.txt; comm -13 /scratch/qa-before.txt /scratch/qa-after.txt > /scratch/added.txt
echo "== rpm -qa: removed"; cat /scratch/removed.txt; echo "== rpm -qa: added"; cat /scratch/added.txt
if [ "$(wc -l < /scratch/removed.txt)" = 6 ] && [ "$(grep -c '^mesa-[a-zA-Z-]*-26\.1\.8-1\.fc44\.x86_64$' /scratch/removed.txt)" = 6 ] \
   && [ "$(wc -l < /scratch/added.txt)" = 7 ] && [ "$(grep -c "^mesa-[a-zA-Z-]*-$V\.x86_64$" /scratch/added.txt)" = 6 ] \
   && [ "$(grep -c '^gpg-pubkey-483a4c3e8d82ced2ba2a33dde3caca4e34fcb02f-' /scratch/added.txt)" = 1 ]; then
  ok "only change in rpm -qa: the six stock Mesa packages became the lab build, plus the lab key's gpg-pubkey entry"; else bad "package set"; fi
grep -qx 'mesa-libGLU-9.0.3-8.fc44.x86_64' /scratch/qa-after.txt && ok "mesa-libGLU unchanged" || bad "mesa-libGLU"
cat /etc/dnf/versionlock.toml
[ "$(grep -c "$V" /etc/dnf/versionlock.toml)" = 6 ] && ok "versionlock.toml holds 6 entries for $V" || bad "versionlock.toml"
printf '[lockprobe]\nname=TEST DOUBLE later Fedora update\nbaseurl=file:///probe\nenabled=1\ngpgcheck=0\nrepo_gpgcheck=0\nskip_if_unavailable=False\n' > /scratch/probe.d/lockprobe.repo
P=(dnf --setopt=reposdir=/scratch/probe.d)
step qlock "${P[@]}" repoquery --upgrades
step uplock "${P[@]}" -y upgrade
step pylock python3 /in/lock_probe.py /scratch/probe.d
mv /etc/dnf/versionlock.toml /scratch/versionlock.toml.aside
step qnolock "${P[@]}" repoquery --upgrades
step pynolock python3 /in/lock_probe.py /scratch/probe.d
mv /scratch/versionlock.toml.aside /etc/dnf/versionlock.toml
grep -q 'mesa-dri-drivers-0:99.0-1.lockprobe' /scratch/qnolock.out && ok "control: without the lock dnf offers the test double 99.0" || bad "control dnf"
grep -q -E "candidates: \['mesa-dri-drivers-(0:)?99.0-1.lockprobe.x86_64'\]" /scratch/pynolock.out && ok "control: without the lock libdnf5 offers the test double 99.0" || bad "control libdnf5"
[ "$rc_qlock" = 0 ] && ! grep -q lockprobe /scratch/qlock.out && ok "with the lock dnf offers no upgrade" || bad "dnf query with lock"
[ "$rc_uplock" = 0 ] && grep -qi "nothing to do" /scratch/uplock.out && [ "$(rpm -q --qf '%{VERSION}-%{RELEASE}' mesa-dri-drivers)" = "$V" ] && ok "with the lock dnf upgrade does nothing" || bad "dnf upgrade with lock"
[ "$rc_pylock" = 0 ] && grep -q "candidates: \[\]" /scratch/pylock.out && grep -q "transaction: \[\]" /scratch/pylock.out && ok "with the lock the libdnf5 upgrade goal changes nothing" || bad "libdnf5 with lock"
[ $fail = 0 ] && echo "RESULT PASS" || echo "RESULT FAIL"
