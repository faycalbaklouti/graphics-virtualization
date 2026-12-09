#!/bin/bash
# Runs inside a builddeps image as container root, --network=none.
# `rpmbuild --rebuild` of one source RPM as the unprivileged mockbuild user
# (as `mock --rebuild` does), then copies the results to /out.
# Mounts: /srpm (ro), /out (rw).
set -euo pipefail
srpm=$1 dist_tag=$2
rpm -qa --qf '%{NAME}-%{EPOCH}:%{VERSION}-%{RELEASE}.%{ARCH}\n' | sed 's/-(none):/-/' | sort > /out/buildroot-rpm-qa.txt
echo "+ rpmbuild --rebuild --define 'dist .$dist_tag' $srpm (nproc $(nproc), smp $(rpm --eval '%{_smp_build_ncpus}'))"
runuser -u mockbuild -- rpmbuild --rebuild --define "dist .$dist_tag" "/srpm/$srpm"
mkdir -p /out/rpms
find /builddir/build/RPMS -name '*.rpm' -exec cp {} /out/rpms/ \;
cd /out/rpms && sha256sum -- *.rpm
