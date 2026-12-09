#!/bin/bash
# rpm -K of every published RPM with the lab public key in a scratch rpmdb.
# Predicate, the one dom0's qubes-receive-updates applies (R4.3.2 ISO,
# qubes-core-dom0-linux 4.3.23, lines 112-127): rpmkeys -K with
# _pkgverify_level all and _pkgverify_flags 0x0 prints exactly
# "<path>: digests signatures OK"; rpm -Kv also names the lab key.
# Negative controls: the same RPMs with an empty rpmdb (no key), and the
# unsigned build outputs with the lab key imported, must fail the predicate.
# usage (fresh Fedora 41 container): rpmk.sh FINGERPRINT
# mounts: /repo (published RPMs), /unsigned (build outputs), /key/RPM-GPG-KEY-virtgpu-lab
set -u
fpr=$1
keyid=$(printf '%s' "$fpr" | tail -c 8 | tr 'A-F' 'a-f')
verdict() { LC_ALL=C rpmkeys --root "$1" -K --define='_pkgverify_level all' --define='_pkgverify_flags 0x0' -- "$2" 2>&1; }
accepted() { [ "$(verdict "$1" "$2")" = "$2: digests signatures OK" ]; }
mkdir -p /scratch/db /scratch/nokey
rpmdb --root /scratch/nokey --initdb
echo "\$ rpm --version"; rpm --version
echo "\$ rpmkeys --root /scratch/db --import /key/RPM-GPG-KEY-virtgpu-lab"
rpmkeys --root /scratch/db --import /key/RPM-GPG-KEY-virtgpu-lab; echo "# exit status $?"
echo "\$ rpm --root /scratch/db -q gpg-pubkey --qf '%{NAME}-%{VERSION}-%{RELEASE} %{SUMMARY}\n'"
rpm --root /scratch/db -q gpg-pubkey --qf '%{NAME}-%{VERSION}-%{RELEASE} %{SUMMARY}\n'; echo "# exit status $?"
echo "\$ rpm --root /scratch/db -Kv --define='_pkgverify_level all' /repo/*.rpm"
LC_ALL=C rpm --root /scratch/db -Kv --define='_pkgverify_level all' /repo/*.rpm; echo "# exit status $?"
n=0 good=0 named=0 nokey=0
for f in /repo/*.rpm; do
  n=$((n+1))
  accepted /scratch/db "$f" && good=$((good+1))
  LC_ALL=C rpm --root /scratch/db -Kv "$f" 2>&1 | grep -q "Header V4 RSA/SHA256 Signature, key ID $keyid: OK" && named=$((named+1))
  accepted /scratch/nokey "$f" || nokey=$((nokey+1))
done
u=0 unsigned=0 first_unsigned=
while IFS= read -r f; do
  u=$((u+1)); : "${first_unsigned:=$f}"
  accepted /scratch/db "$f" || unsigned=$((unsigned+1))
done < <(ls /unsigned/*/*/rpms/*.rpm)
first=$(ls /repo/*.rpm | head -1)
echo "sample verdict, lab key:              $(verdict /scratch/db "$first")"
echo "sample verdict, no key (negative):    $(verdict /scratch/nokey "$first")"
echo "sample verdict, unsigned (negative):  $(verdict /scratch/db "$first_unsigned")"
echo "published RPMs: $n"
echo "accepted by the qubes-receive-updates predicate with the lab key: $good of $n"
echo "rpm -Kv header signature by key ID $keyid OK: $named of $n"
echo "negative control, empty rpmdb: $nokey of $n rejected"
echo "negative control, unsigned build outputs with the lab key: $unsigned of $u rejected"
if [ "$n" -gt 0 ] && [ "$good" = "$n" ] && [ "$named" = "$n" ] && [ "$nokey" = "$n" ] \
   && [ "$u" = "$n" ] && [ "$unsigned" = "$u" ]; then echo "RESULT PASS"; else echo "RESULT FAIL"; fi
