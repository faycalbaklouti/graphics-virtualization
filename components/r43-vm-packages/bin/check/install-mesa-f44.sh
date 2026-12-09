#!/bin/bash
# Install transaction in a fresh Fedora 44 container: Fedora's stock builds of
# the 13 Mesa packages first (network; repositories fedora and updates), then
# the lab builds over them from the signed repository through the shipped
# .repo file and key, with no other repository; rpm -V of all 13. Then the
# version lock: before it, a distro-sync against Fedora's repositories would
# replace the lab builds; after `dnf versionlock add` it leaves them.
# mounts: repo at its baseurl, /in/virtgpu-lab-vm.repo, /key
set -u
V=26.2.8-1.fc44.amdvirtio1; id=virtgpu-lab-vm
P="mesa-dri-drivers mesa-dxil-devel mesa-filesystem mesa-libEGL mesa-libEGL-devel mesa-libGL mesa-libGL-devel mesa-libOpenCL mesa-libOpenCL-devel mesa-libTeflon mesa-libgbm mesa-libgbm-devel mesa-vulkan-drivers"
LAB=$(for p in $P; do echo "$p-$V"; done)
fail=0; ok() { echo "PASS $1"; }; bad() { echo "FAIL $1"; fail=1; }
step() { local name=$1; shift; echo "\$ $*"; "$@" > "/scratch/$name.out" 2>&1; local rc=$?; cat "/scratch/$name.out"; echo "# exit status $rc"; eval "rc_$name=$rc"; }
mkdir -p /scratch; rpm -q rpm dnf5
step stock dnf -y --repo=fedora --repo=updates install $P
rpm -q --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' $P | tee /scratch/stock.txt
[ "$rc_stock" = 0 ] && [ "$(grep -c amdvirtio /scratch/stock.txt)" = 0 ] && [ "$(wc -l < /scratch/stock.txt)" = 13 ] && ok "13 stock Fedora Mesa packages installed" || bad "stock"
install -m 0644 /key/RPM-GPG-KEY-virtgpu-lab /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
rpmkeys --import /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
install -m 0644 /in/$id.repo /etc/yum.repos.d/$id.repo
step lab dnf -y "--repo=$id" install $LAB
rpm -q --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' $P | tee /scratch/lab.txt
[ "$rc_lab" = 0 ] && [ "$(grep -c "\-$V\.x86_64$" /scratch/lab.txt)" = 13 ] && ok "13 lab packages replaced the stock ones" || bad "lab"
step verify rpm -V $P
[ "$rc_verify" = 0 ] && [ ! -s /scratch/verify.out ] && ok "rpm -V of all 13: no differences" || bad "rpm -V"
rpm -qi mesa-vulkan-drivers | grep -i -E '^(Release|Signature)'
rpm -q --qf '%{NAME} %{SIGPGP:pgpsig}\n' mesa-vulkan-drivers
step syncbefore dnf --assumeno --repo=fedora --repo=updates distro-sync $P
nb=$(grep -c -E '^ *mesa-' /scratch/syncbefore.out || true)
[ "$nb" -ge 13 ] && grep -qi downgrad /scratch/syncbefore.out && ok "control: without a lock, distro-sync against Fedora would replace the lab builds ($nb package lines)" || bad "control"
step lock dnf "--repo=$id" versionlock add $LAB
step locklist dnf "--repo=$id" versionlock list
cat /etc/dnf/versionlock.toml
[ "$rc_lock" = 0 ] && [ "$(grep -c "$V" /etc/dnf/versionlock.toml)" -ge 13 ] && ok "versionlock add for 13 packages" || bad "lock"
step syncafter dnf -y --repo=fedora --repo=updates distro-sync $P
rpm -q --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' $P > /scratch/after.txt
[ "$rc_syncafter" = 0 ] && [ "$(cat /scratch/lab.txt)" = "$(cat /scratch/after.txt)" ] && grep -qi "nothing to do" /scratch/syncafter.out && ok "with the lock, distro-sync against Fedora changes nothing" || bad "lock effect"
[ $fail = 0 ] && echo "RESULT PASS" || echo "RESULT FAIL"
