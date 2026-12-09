#!/bin/bash
# Review finding m1 (guest round 2): the source RPM in mesa/srpm must be the one that built the
# RPMs in mesa/ and mesa/debuginfo/, and the spec patch series must give exactly its spec. rpm
# keeps no link from a binary RPM to the source RPM file, so the link is the build record: the
# logged output of r43-vm/r3/rpmbuild-r3.sh, which lists the sha256 of the source RPM it rebuilt
# and of every RPM that rebuild wrote. Runs in localhost/lending-guest-mesabuild:f44 without
# network:
#   /mesa            the export's mesa/ directory, read-only
#   /spec/mesa.spec  mesa.spec at the head of the spec series (work/mesa-spec), read-only
#   /recipe          mesa/recipe (edit-spec.py), read-only
#   /record          the build record, read-only
# Prints one "ok:" or "NOT OK:" line per check, then SRPM_PROVENANCE_PASS or
# SRPM_PROVENANCE_FAIL; the exit status is 0 only for PASS.
set -euo pipefail
shopt -s nullglob
bad=0
check() {
    local what=$1
    shift
    if "$@"; then echo "ok: $what"; else echo "NOT OK: $what"; bad=1; fi
}
tmp=$(mktemp -d)
srpms=(/mesa/srpm/*.src.rpm)
if [ "${#srpms[@]}" -ne 1 ]; then
    echo "NOT OK: mesa/srpm holds ${#srpms[@]} source RPMs, not 1"
    echo SRPM_PROVENANCE_FAIL
    exit 1
fi
srpm=${srpms[0]}
name=$(basename "$srpm")
srpm_sum=$(sha256sum < "$srpm" | cut -c1-64)
echo "source RPM: $name, sha256 $srpm_sum"
rpm2cpio "$srpm" | cpio -i --quiet --to-stdout '*mesa.spec' > "$tmp/srpm.spec"
grep -n '^Release:' "$tmp/srpm.spec"
check "the spec inside $name equals mesa.spec at the head of the spec series" cmp -s "$tmp/srpm.spec" /spec/mesa.spec
fedora=/srpm/mesa-26.2.8-1.fc44.src.rpm
rpmkeys --checksig "$fedora"
mkdir "$tmp/top"
rpm -i --define "_topdir $tmp/top" "$fedora"
python3 /recipe/edit-spec.py "$tmp/top/SPECS/mesa.spec"
check "edit-spec.py on Fedora's spec gives that mesa.spec too" cmp -s "$tmp/top/SPECS/mesa.spec" /spec/mesa.spec
check "the build record rebuilt this source RPM" grep -qx "rebuilding /r3/out/srpm/$name" /record
check "the build record lists this source RPM's sha256" grep -qx "$srpm_sum  /r3/out/srpm/$name" /record
evr=$(rpm -qp --nosignature --qf '%{VERSION}-%{RELEASE}' "$srpm")
n=0
for f in /mesa/*.rpm /mesa/debuginfo/*.rpm; do
    n=$((n + 1))
    base=$(basename "$f")
    sum=$(sha256sum < "$f" | cut -c1-64)
    got=$(rpm -qp --nosignature --qf '%{SOURCERPM} %{VERSION}-%{RELEASE}' "$f")
    check "$base names $name and has its version-release $evr" [ "$got" = "$name $evr" ]
    check "$base is the file that rebuild wrote" grep -qx "$sum  /r3/bintop/RPMS/x86_64/$base" /record
done
written=$(grep -c '  /r3/bintop/RPMS/x86_64/.*\.rpm$' /record || true)
check "the export holds every RPM the rebuild wrote ($n here, $written written)" [ "$n" -eq "$written" ]
if [ "$bad" -eq 0 ]; then echo SRPM_PROVENANCE_PASS; else echo SRPM_PROVENANCE_FAIL; exit 1; fi
