#!/bin/bash
# dnf against the published repository in a fresh Fedora 41 container, with
# gpgcheck and repo_gpgcheck on and no other repository (reposdir is empty).
# skip_if_unavailable=0 as in repo/virtgpu-lab.repo: dnf5 otherwise skips a
# repository whose metadata it refuses and still exits 0.
# Positive: repoquery lists exactly the published RPMs; a package installs.
# Negative controls: a copy of the metadata with a modified repomd.xml (its
# unmodified copy must still work), and the repository with a wrong key, must
# be refused; an unsigned package must be refused by the same dnf signature
# check (localpkg_gpgcheck) that accepts the signed one.
# mounts: /repo (ro), /key/RPM-GPG-KEY-virtgpu-lab, /unsigned (ro)
set -u
fresh() { rm -rf /var/cache/libdnf5 /var/cache/dnf; }
step() {  # NAME CMD... : run, keep output in /scratch/NAME.out, print it with the command and status
  local name=$1; shift
  fresh
  echo "\$ $*"
  "$@" > "/scratch/$name.out" 2>&1; local rc=$?
  cat "/scratch/$name.out"; echo "# exit status $rc"
  eval "rc_$name=$rc"
}
mkdir -p /scratch/repos.d /scratch/tampered /scratch/copy
repo() {  # PATH KEYFILE
  echo dnf -y --setopt=reposdir=/scratch/repos.d "--repofrompath=virtgpu-lab,file://$1" \
    --setopt=virtgpu-lab.gpgcheck=1 --setopt=virtgpu-lab.repo_gpgcheck=1 "--setopt=virtgpu-lab.gpgkey=file://$2" \
    --setopt=virtgpu-lab.skip_if_unavailable=0
}
K=/key/RPM-GPG-KEY-virtgpu-lab
rpm -q dnf5 rpm librepo
step info $(repo /repo $K) repo info virtgpu-lab
step query $(repo /repo $K) repoquery --repo=virtgpu-lab
sed -E 's/-[0-9]+:/-/' /scratch/query.out | grep -E '\.(x86_64|noarch)$' | sort > /scratch/query.nvra
(cd /repo && ls *.rpm | sed 's/\.rpm$//' | sort) > /scratch/files.nvra
if [ "$(cat /scratch/query.nvra)" = "$(cat /scratch/files.nvra)" ]; then query_match=yes; else query_match=no; comm -3 /scratch/files.nvra /scratch/query.nvra | head; fi
echo "repoquery lists $(wc -l < /scratch/query.nvra) packages; published RPM files $(wc -l < /scratch/files.nvra); identical sets: $query_match"
cp -a /repo/repodata /scratch/copy/
cp -a /repo/repodata /scratch/tampered/
sed -i 's|</repomd>|<!-- modified --></repomd>|' /scratch/tampered/repodata/repomd.xml
step copy $(repo /scratch/copy $K) repoquery --repo=virtgpu-lab
step tampered $(repo /scratch/tampered $K) repoquery --repo=virtgpu-lab
wrong=$(ls /etc/pki/rpm-gpg/RPM-GPG-KEY-fedora-41-primary 2>/dev/null || ls /etc/pki/rpm-gpg/RPM-GPG-KEY-* | head -1)
step wrongkey $(repo /repo "$wrong") repoquery --repo=virtgpu-lab
step install $(repo /repo $K) install xen-licenses
rpm -q gpg-pubkey --qf '%{NAME}-%{VERSION}-%{RELEASE} %{SUMMARY}\n'
step remove dnf -y --setopt=reposdir=/scratch/repos.d remove xen-licenses
unsigned_rpm=$(ls /unsigned/*/*/rpms/xen-licenses-*.rpm | head -1)
step unsignedlocal dnf -y --setopt=reposdir=/scratch/repos.d --setopt=localpkg_gpgcheck=1 install "$unsigned_rpm"
step signedlocal dnf -y --setopt=reposdir=/scratch/repos.d --setopt=localpkg_gpgcheck=1 install /repo/xen-licenses-*.rpm
grep -qi 'signature' /scratch/tampered.out && tampered_sig=yes || tampered_sig=no
echo "summary: query rc=$rc_query sets-identical=$query_match; copy rc=$rc_copy; tampered rc=$rc_tampered (mentions signature: $tampered_sig);"
echo "summary: wrong key rc=$rc_wrongkey; install rc=$rc_install; unsigned local rc=$rc_unsignedlocal; signed local rc=$rc_signedlocal"
if [ "$rc_query" = 0 ] && [ "$query_match" = yes ] && [ "$rc_copy" = 0 ] && [ "$rc_tampered" != 0 ] && [ "$tampered_sig" = yes ] \
   && [ "$rc_wrongkey" != 0 ] && [ "$rc_install" = 0 ] && [ "$rc_unsignedlocal" != 0 ] && [ "$rc_signedlocal" = 0 ]; then
  echo "RESULT PASS"; else echo "RESULT FAIL"; fi
