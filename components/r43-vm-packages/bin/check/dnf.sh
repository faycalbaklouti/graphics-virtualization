#!/bin/bash
# dnf against a published repository in a fresh container with no network,
# through the shipped .repo file (gpgcheck=1, repo_gpgcheck=1,
# skip_if_unavailable=False) in an otherwise empty reposdir, the repository
# mounted at its baseurl path and the lab key where gpgkey points (adapted from
# the pkg lane's builder/check/dnf-f41.sh).
# Positive: repoquery lists exactly the published RPMs; an unmodified copy of
# the metadata works too. Negative controls: a copy with a modified repomd.xml,
# and the repository with a wrong key, must be refused.
# usage: dnf.sh REPO_ID   mounts: /in/REPO_ID.repo, /key/RPM-GPG-KEY-virtgpu-lab, the repo at its baseurl
set -u
id=$1
mkdir -p /scratch/repos.d /scratch/tampered /scratch/copy
cp "/in/$id.repo" /scratch/repos.d/
install -m 0644 /key/RPM-GPG-KEY-virtgpu-lab /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
base=$(sed -n 's|^baseurl=file://||p' "/in/$id.repo")
fresh() { rm -rf /var/cache/libdnf5 /var/cache/dnf; }
step() { local name=$1; shift; fresh; echo "\$ $*"; "$@" > "/scratch/$name.out" 2>&1; local rc=$?; cat "/scratch/$name.out"; echo "# exit status $rc"; eval "rc_$name=$rc"; }
D=(dnf -y --setopt=reposdir=/scratch/repos.d "--repo=$id")
rpm -q dnf5 rpm librepo
cat "/scratch/repos.d/$id.repo"
step info "${D[@]}" repo info "$id"
step query "${D[@]}" repoquery
sed -E 's/-[0-9]+:/-/' /scratch/query.out | grep -E '\.(x86_64|noarch)$' | sort > /scratch/query.nvra
(cd "$base" && ls *.rpm | sed 's/\.rpm$//' | sort) > /scratch/files.nvra
if [ -s /scratch/files.nvra ] && [ "$(cat /scratch/query.nvra)" = "$(cat /scratch/files.nvra)" ]; then match=yes; else match=no; comm -3 /scratch/files.nvra /scratch/query.nvra | head; fi
echo "repoquery lists $(wc -l < /scratch/query.nvra) packages; published RPM files $(wc -l < /scratch/files.nvra); identical sets: $match"
cp -a "$base/repodata" /scratch/copy/; cp -a "$base/repodata" /scratch/tampered/
sed -i 's|</repomd>|<!-- modified --></repomd>|' /scratch/tampered/repodata/repomd.xml
step copy "${D[@]}" "--setopt=$id.baseurl=file:///scratch/copy" repoquery
step tampered "${D[@]}" "--setopt=$id.baseurl=file:///scratch/tampered" repoquery
wrong=$(ls /etc/pki/rpm-gpg/RPM-GPG-KEY-fedora-*-primary | head -1)
step wrongkey "${D[@]}" "--setopt=$id.gpgkey=file://$wrong" repoquery
grep -qi signature /scratch/tampered.out && tsig=yes || tsig=no
echo "summary: info rc=$rc_info; query rc=$rc_query identical=$match; copy rc=$rc_copy; tampered rc=$rc_tampered (mentions signature: $tsig); wrong key rc=$rc_wrongkey"
if [ "$rc_info" = 0 ] && [ "$rc_query" = 0 ] && [ "$match" = yes ] && [ "$rc_copy" = 0 ] && [ "$rc_tampered" != 0 ] && [ "$tsig" = yes ] && [ "$rc_wrongkey" != 0 ]; then
  echo "RESULT PASS"; else echo "RESULT FAIL"; fi
