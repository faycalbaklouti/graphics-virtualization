#!/bin/bash
# rpm -K of every published RPM with the lab public key in a scratch rpmdb, in
# a fresh container (adapted from the pkg lane's builder/check/rpmk.sh; the -Kv
# pattern also accepts rpm 6's wording). Predicate of dom0's
# qubes-receive-updates: rpmkeys -K with _pkgverify_level all and
# _pkgverify_flags 0x0 prints exactly "<path>: digests signatures OK".
# Negative controls: every published RPM with an empty rpmdb (no key), and
# every unsigned original with the lab key, must fail that predicate.
# usage: rpmk.sh FINGERPRINT   mounts: /repo, /unsigned (*.rpm), /key/RPM-GPG-KEY-virtgpu-lab
set -u
fpr=$1
keyid=$(printf '%s' "$fpr" | tail -c 16 | tr 'A-F' 'a-f'); short=${keyid:8}
fprl=$(printf '%s' "$fpr" | tr 'A-F' 'a-f')
verdict() { LC_ALL=C rpmkeys --root "$1" -K --define='_pkgverify_level all' --define='_pkgverify_flags 0x0' -- "$2" 2>&1; }
accepted() { [ "$(verdict "$1" "$2")" = "$2: digests signatures OK" ]; }
mkdir -p /scratch/db /scratch/nokey
rpmdb --root /scratch/nokey --initdb
echo "\$ rpm --version"; rpm --version
echo "\$ rpmkeys --root /scratch/db --import /key/RPM-GPG-KEY-virtgpu-lab"
rpmkeys --root /scratch/db --import /key/RPM-GPG-KEY-virtgpu-lab; echo "# exit status $?"
echo "\$ rpm --root /scratch/db -Kv --define='_pkgverify_level all' /repo/*.rpm"
LC_ALL=C rpm --root /scratch/db -Kv --define='_pkgverify_level all' /repo/*.rpm; echo "# exit status $?"
n=0 good=0 named=0 nokey=0
for f in /repo/*.rpm; do
  n=$((n+1))
  accepted /scratch/db "$f" && good=$((good+1))
  LC_ALL=C rpm --root /scratch/db -Kv "$f" 2>&1 | grep -q -E "Header (OpenPGP )?V4 RSA/SHA256 [Ss]ignature, key (ID ($short|$keyid)|fingerprint: $fprl): OK" && named=$((named+1))
  accepted /scratch/nokey "$f" || nokey=$((nokey+1))
done
u=0 unsigned=0
for f in /unsigned/*.rpm; do u=$((u+1)); accepted /scratch/db "$f" || unsigned=$((unsigned+1)); done
first=$(ls /repo/*.rpm | head -1); first_u=$(ls /unsigned/*.rpm | head -1)
echo "sample verdict, lab key:             $(verdict /scratch/db "$first")"
echo "sample verdict, no key (negative):   $(verdict /scratch/nokey "$first")"
echo "sample verdict, unsigned (negative): $(verdict /scratch/db "$first_u")"
echo "published RPMs: $n; accepted with the lab key: $good; rpm -Kv names the lab key: $named"
echo "negative control, empty rpmdb: $nokey of $n rejected"
echo "negative control, unsigned originals with the lab key: $unsigned of $u rejected"
if [ "$n" -gt 0 ] && [ "$good" = "$n" ] && [ "$named" = "$n" ] && [ "$nokey" = "$n" ] && [ "$u" = "$n" ] && [ "$unsigned" = "$u" ]; then echo "RESULT PASS"; else echo "RESULT FAIL"; fi
