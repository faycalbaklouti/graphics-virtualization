#!/bin/bash
# The UpdateVM half of qubes-dom0-update, replayed in a Fedora 44 container
# (dnf5, as in the R4.3.2 default Fedora 44 templates):
#  1. dom0 side, qubes-dom0-update 4.3.23 lines 302-307: dom0's repo files
#     (qubes-release 4.3-6 from the ISO, plus virtgpu-lab.repo with its baseurl
#     filled in) and /etc/pki/rpm-gpg/RPM-GPG-KEY-* land in
#     /var/lib/qubes/dom0-updates, then the script's sed rewrites gpgkey=.
#  2. dom0's rpmdb, which holds the lab key (HOWTO-INSTALL.md imports it first).
#  3. The UpdateVM script itself, qubes-download-dom0-updates.sh from the
#     signed qubes-core-agent-dom0-updates 4.3.48 package, run with the
#     arguments qubes-dom0-update builds for
#       qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab xen-licenses
#       qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=download xen-hypervisor kernel-latest
# Test doubles, not Qubes components: `fakeroot` is a pass-through shim (the
# container runs as root) and /usr/lib/qubes/qrexec-client-vm copies the
# packages it would send to dom0 into /scratch/received.
# No network: dom0's own Qubes and Fedora repositories are in reposdir, so a
# run fails if --disablerepo='*' does not disable them.
# Negative control: the install without the lab key in dom0 must fail.
# mounts: /home/user/QubesIncoming/dom0/dom0-fc41 (repo, ro), /in (repo file, key,
#         qubes-release tree), /agent (extracted agent package)
set -u
R=/var/lib/qubes/dom0-updates
REPO=/home/user/QubesIncoming/dom0/dom0-fc41
mkdir -p /scratch/bin /usr/lib/qubes
printf '#!/bin/sh\n# test double for fakeroot: pass-through\nexec "$@"\n' > /scratch/bin/fakeroot
printf '#!/bin/sh\n# test double for qrexec-client-vm: keep what would go to dom0\nshift 3\nmkdir -p /scratch/received\ncp -- "$@" /scratch/received/\n' > /usr/lib/qubes/qrexec-client-vm
chmod +x /scratch/bin/fakeroot /usr/lib/qubes/qrexec-client-vm
export PATH=/scratch/bin:$PATH
rpm -q dnf5 rpm
setup() {  # yes|no: lab key installed and imported in dom0
  rm -rf "$R" /scratch/received
  mkdir -p "$R/etc/yum.repos.d" "$R/etc/pki/rpm-gpg"
  cp /in/qubes-release/etc/yum.repos.d/*.repo "$R/etc/yum.repos.d/"
  cp /in/qubes-release/etc/pki/rpm-gpg/RPM-GPG-KEY-* "$R/etc/pki/rpm-gpg/"
  sed "s|@UPDATEVM_REPO_DIR@|$REPO|" /in/virtgpu-lab.repo > "$R/etc/yum.repos.d/virtgpu-lab.repo"
  rpmdb --root "$R" --initdb
  if [ "$1" = yes ]; then
    cp /in/RPM-GPG-KEY-virtgpu-lab "$R/etc/pki/rpm-gpg/"
    rpmkeys --root "$R" --import "$R/etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab"
  fi
  sed -Ei 's,^([[:space:]]*gpgkey[[:space:]]*=[[:space:]]*file://)(/etc/pki/rpm-gpg/RPM-GPG-KEY-),\1/var/lib/qubes/dom0-updates\2,' "$R/etc/yum.repos.d"/*.repo
}
updatevm() {  # NAME ARGS...: the command line qvm-run runs in the UpdateVM
  local name=$1; shift
  echo "\$ /usr/lib/qubes/qubes-download-dom0-updates.sh $*"
  bash /agent/usr/lib/qubes/qubes-download-dom0-updates.sh "$@" > "/scratch/$name.out" 2>&1; local rc=$?
  cat "/scratch/$name.out"; echo "# exit status $rc"
  eval "rc_$name=$rc"
}
same_as_repo() {  # PATTERN...: received files are byte-identical copies of the published ones
  local p f n=0
  for p in "$@"; do
    f=$(ls /scratch/received/$p 2>/dev/null | head -1)
    [ -n "$f" ] && [ "$(sha256sum < "$f")" = "$(sha256sum < "$REPO/$(basename "$f")")" ] && n=$((n+1)) && echo "received $(basename "$f"), identical to the published file"
  done
  [ "$n" = "$#" ] && [ "$(ls /scratch/received | wc -l)" = "$#" ]
}
setup yes
echo "== gpgkey lines after the qubes-dom0-update rewrite"; grep -H '^gpgkey' "$R/etc/yum.repos.d"/*.repo
updatevm install --doit --nogui '--exclude=qubes-template-*' '--disablerepo=*' '--enablerepo=virtgpu-lab' xen-licenses
same_as_repo 'xen-licenses-*.rpm' && got_install=yes || got_install=no
setup yes
updatevm download --doit --nogui '--exclude=qubes-template-*' '--disablerepo=*' '--enablerepo=virtgpu-lab' '--action=download' xen-hypervisor kernel-latest
same_as_repo 'xen-hypervisor-*.rpm' 'kernel-latest-7*.rpm' && got_download=yes || got_download=no
echo "== negative control: the lab key is not installed in dom0"
setup no
updatevm nokey --doit --nogui '--exclude=qubes-template-*' '--disablerepo=*' '--enablerepo=virtgpu-lab' xen-licenses
nokey_received=$(ls /scratch/received 2>/dev/null | wc -l)
echo "summary: install rc=$rc_install received=$got_install; download rc=$rc_download received=$got_download; without key rc=$rc_nokey received files=$nokey_received"
if [ "$rc_install" = 0 ] && [ "$got_install" = yes ] && [ "$rc_download" = 0 ] && [ "$got_download" = yes ] \
   && [ "$rc_nokey" != 0 ] && [ "$nokey_received" = 0 ]; then echo "RESULT PASS"; else echo "RESULT FAIL"; fi
