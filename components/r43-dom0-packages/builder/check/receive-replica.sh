#!/bin/bash
# Replays the acceptance steps of dom0's qubes-receive-updates (R4.3.2 ISO,
# qubes-core-dom0-linux 4.3.23, lines 41 and 99-127) on every published RPM:
# the file-name regex, rpmcanon --allow-old-pkgs, then rpmkeys -K with
# _pkgverify_level all and _pkgverify_flags 0x0; the output must be exactly
# "<path>: digests signatures OK". Both tools use the system rpmdb, as in dom0,
# so the lab key is imported into this throwaway container's rpmdb the way
# HOWTO-INSTALL.md imports it into dom0's.
# This replays those lines in a Fedora 41 container with Qubes' rpmcanon; it
# is not the dom0 script itself and not a dom0 run.
# Negative controls: every published RPM is rejected before the key import,
# and the unsigned build outputs are rejected after it.
# mounts: /repo, /unsigned, /key/RPM-GPG-KEY-virtgpu-lab
set -u
mkdir -p /scratch/canon
echo "\$ rpm -q qubes-rpm-oxide rpm"; rpm -q qubes-rpm-oxide rpm
re='^[A-Za-z0-9][A-Za-z0-9._+^~-]{0,255}\.rpm$'
accept() {
  local f=$1 b out
  b=$(basename "$f")
  [[ $b =~ $re ]] || { echo "REJECT name $b"; return 1; }
  rm -f -- "/scratch/canon/$b"
  out=$(rpmcanon --allow-old-pkgs -- "$f" "/scratch/canon/$b" 2>&1) || { echo "REJECT rpmcanon $b: $out"; return 1; }
  out=$(cd / && LC_ALL=C rpmkeys -K --define='_pkgverify_level all' --define='_pkgverify_flags 0x0' -- "/scratch/canon/$b" 2>&1)
  [ "$out" = "/scratch/canon/$b: digests signatures OK" ] || { echo "REJECT signature $b: $out"; return 1; }
  echo "ACCEPT $b"
}
n=0 nokey=0
for f in /repo/*.rpm; do
  n=$((n+1))
  if accept "$f" > /tmp/r.txt; then cat /tmp/r.txt; else nokey=$((nokey+1)); [ "$nokey" = 1 ] && echo "negative sample, key not imported: $(cat /tmp/r.txt)"; fi
done
echo "\$ rpmkeys --import /key/RPM-GPG-KEY-virtgpu-lab"
rpmkeys --import /key/RPM-GPG-KEY-virtgpu-lab; echo "# exit status $?"
ok=0
for f in /repo/*.rpm; do accept "$f" && ok=$((ok+1)); done
u=0 rej=0
for f in /unsigned/*/*/rpms/*.rpm; do
  u=$((u+1))
  if accept "$f" > /tmp/r.txt; then cat /tmp/r.txt; else rej=$((rej+1)); [ "$rej" = 1 ] && echo "negative sample, unsigned: $(cat /tmp/r.txt)"; fi
done
echo "negative control, published RPMs rejected before the key import: $nokey of $n"
echo "published RPMs accepted after the key import: $ok of $n"
echo "negative control, unsigned build outputs rejected: $rej of $u"
if [ "$n" -gt 0 ] && [ "$nokey" = "$n" ] && [ "$ok" = "$n" ] && [ "$u" = "$n" ] && [ "$rej" = "$u" ]; then echo "RESULT PASS"; else echo "RESULT FAIL"; fi
