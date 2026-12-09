#!/bin/bash
# Provenance of the Qubes scripts HOWTO-INSTALL.md follows, and a test of its
# key fingerprint check.
#  - The ISO packages were copied from the read-only mounted R4.3.2 ISO
#    (evidence/iso-provenance.txt); the agent package comes from the R4.3 VM
#    repository. All are checked against the Qubes R4.3 key here.
#  - The scripts are extracted again and compared with the copies in work/.
#  - The fingerprint check must accept the lab key and reject another key and
#    a file holding two keys.
# mounts: /iso-rpms, /extract (work/iso-extract), /agent-rpm, /agentx, /key (lab key)
set -u
EXPECTED=483A4C3E8D82CED2BA2A33DDE3CACA4E34FCB02F
check_fpr() {  # the HOWTO-INSTALL.md step, verbatim apart from the file name
  got=$(GNUPGHOME=$(mktemp -d) gpg --batch --with-colons --show-keys "$1" 2>/dev/null | awk -F: '$1=="fpr" {print $10}')
  if [ "$got" = "$EXPECTED" ]; then echo "fingerprint OK"; else echo "fingerprint MISMATCH: $got"; fi
}
mkdir -p /scratch/db /scratch/x /scratch/a
echo "\$ sha256sum /iso-rpms/*.rpm /agent-rpm/*.rpm"; sha256sum /iso-rpms/*.rpm /agent-rpm/*.rpm
rpmkeys --root /scratch/db --import /etc/pki/rpm-gpg/RPM-GPG-KEY-qubes-4.3-primary
echo "\$ rpmkeys --root <scratch with the Qubes R4.3 key> -K --define='_pkgverify_level all' /iso-rpms/*.rpm /agent-rpm/*.rpm"
LC_ALL=C rpmkeys --root /scratch/db -K --define='_pkgverify_level all' /iso-rpms/*.rpm /agent-rpm/*.rpm; sig_rc=$?
echo "# exit status $sig_rc"
files_dom0="./usr/bin/qubes-dom0-update ./usr/bin/qvm-copy-to-vm ./usr/libexec/qubes/qubes-receive-updates ./usr/share/dnf5/libdnf.conf.d/20-qubes-dom0.conf ./etc/yum.real.repos.d/qubes-cached.repo"
(cd /scratch/x && rpm2cpio /iso-rpms/qubes-core-dom0-linux-4.3.23-1.fc41.x86_64.rpm | cpio -idm --quiet $files_dom0)
(cd /scratch/a && rpm2cpio /agent-rpm/qubes-core-agent-dom0-updates-4.3.48-1.fc44.noarch.rpm | cpio -idm --quiet ./usr/lib/qubes/qubes-download-dom0-updates.sh)
same=0 total=0
for f in $files_dom0; do
  total=$((total+1)); sha256sum "/scratch/x/$f"
  cmp -s "/scratch/x/$f" "/extract/qubes-core-dom0-linux/$f" && same=$((same+1)) || echo "DIFFERS from work/iso-extract: $f"
done
total=$((total+1)); sha256sum /scratch/a/usr/lib/qubes/qubes-download-dom0-updates.sh
cmp -s /scratch/a/usr/lib/qubes/qubes-download-dom0-updates.sh /agentx/usr/lib/qubes/qubes-download-dom0-updates.sh && same=$((same+1)) || echo "DIFFERS from work/updatevm-agent/x"
echo "re-extracted files identical to the copies used: $same of $total"
cat /key/RPM-GPG-KEY-virtgpu-lab /etc/pki/rpm-gpg/RPM-GPG-KEY-qubes-4.3-primary > /scratch/two-keys.asc
lab=$(check_fpr /key/RPM-GPG-KEY-virtgpu-lab); other=$(check_fpr /etc/pki/rpm-gpg/RPM-GPG-KEY-qubes-4.3-primary); two=$(check_fpr /scratch/two-keys.asc)
echo "fingerprint check, lab key: $lab"
echo "fingerprint check, Qubes R4.3 key (negative): $other"
echo "fingerprint check, two keys in one file (negative): $two"
if [ "$sig_rc" = 0 ] && [ "$same" = "$total" ] && [ "$lab" = "fingerprint OK" ] && [ "${other%%:*}" = "fingerprint MISMATCH" ] \
   && [ "${two%%:*}" = "fingerprint MISMATCH" ]; then echo "RESULT PASS"; else echo "RESULT FAIL"; fi
