#!/bin/bash
# dnf install ./*.rpm of the rebuilt Mesa in a fresh container of the template's Fedora release,
# with network for the dependencies from Fedora's repositories. /mesa is read only.
#   install.sh fresh     no Mesa package installed before
#   install.sh upgrade   Fedora's own Mesa runtime packages installed first, as in a template
set -euo pipefail
cat /etc/fedora-release
case $1 in
fresh) echo "Mesa packages installed before: $(rpm -qa 'mesa-*' | wc -l)" ;;
upgrade)
    echo "== Fedora's own Mesa runtime packages first"
    dnf -y install --setopt=install_weak_deps=False mesa-dri-drivers mesa-vulkan-drivers mesa-libEGL mesa-libGL mesa-libgbm
    rpm -qa 'mesa-*' --qf '%{NEVRA}\n' | sort
    ;;
*) echo "usage: install.sh fresh|upgrade" >&2; exit 2 ;;
esac
cd /mesa
echo "== dnf install ./*.rpm (in /mesa)"
dnf -y install ./*.rpm
echo "== installed Mesa packages"
rpm -qa 'mesa-*' --qf '%{NEVRA}\n' | sort | tee /tmp/installed
all=$(wc -l < /tmp/installed)
ours=$(grep -c '\.gpuvirtio3\.' /tmp/installed || true)
echo "$ours of $all installed mesa-* packages are rebuilt ones; mesa/ has $(ls ./*.rpm | wc -l) binary RPMs"
[ "$all" -eq "$ours" ] && [ "$ours" -eq "$(ls ./*.rpm | wc -l)" ]
echo "== rpm -V of every installed Mesa package"
rpm -V $(cat /tmp/installed)
echo "rpm -V: no differences"
echo "== RADV and ANV ICDs and libdrm"
cat /usr/share/vulkan/icd.d/radeon_icd.x86_64.json /usr/share/vulkan/icd.d/intel_icd.x86_64.json
rpm -q libdrm
echo "MESA_INSTALL_PASS $1"
