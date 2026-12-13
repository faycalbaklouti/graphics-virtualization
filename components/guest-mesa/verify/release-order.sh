#!/bin/bash
# Release order of the rebuilt Mesa against Fedora's own builds, in
# localhost/lending-guest-mesabuild:f44 without network:
#   release-order.sh EDIT_SPEC
# EDIT_SPEC is a version of edit-spec.py. For Fedora's revision N = 1 (the source package that was
# rebuilt) and a hypothetical N = 2, write Fedora's spec (/rpmbuild/mesa.spec.fedora, unpacked from
# its SRPM by rpmbuild.sh) with rpmautospec's release_number = N, apply EDIT_SPEC, and compare the
# EVR with stock 26.2.8-N.fc44 by rpmdev-vercmp (exit 11: the first is newer). A rebuild of
# revision N must sort above stock N, and the rebuild of revision 1 above the r9 test release's
# 26.2.8-1.fc44.amdvirtio2, so that templates update to it. Exit status 0 only if all three hold.
set -euo pipefail
edit=$1
fedora=/rpmbuild/mesa.spec.fedora
work=$(mktemp -d)
rc=0
echo "edit-spec.py under test: $(sha256sum < "$edit" | cut -c1-64)"
echo "Fedora's spec: $(sha256sum < "$fedora" | cut -c1-64), $(grep -n '^    release_number = 1;$' "$fedora")"
for n in 1 2; do
    sed "s/^    release_number = 1;\$/    release_number = $n;/" "$fedora" > "$work/mesa-$n.spec"
    [ "$(grep -c "^    release_number = $n;\$" "$work/mesa-$n.spec")" -eq 1 ]
    python3 "$edit" "$work/mesa-$n.spec"
    grep '^Release:' "$work/mesa-$n.spec"
    evr=$(rpmspec -q --srpm --define 'dist .fc44' --qf '%{EVR}' "$work/mesa-$n.spec")
    stock=26.2.8-$n.fc44
    vrc=0
    out=$(rpmdev-vercmp "$evr" "$stock") || vrc=$?
    echo "revision $n: $out (rpmdev-vercmp exit $vrc)"
    if [ "$n" -eq 1 ]; then evr1=$evr; fi
    echo "revision $n: first changelog entry: $(rpmspec -q --srpm --define 'dist .fc44' --qf '[%{CHANGELOGNAME}\n]' "$work/mesa-$n.spec" | head -n 1)"
    if [ "$vrc" -eq 11 ]; then
        echo "ok: the rebuild of revision $n sorts above stock $stock"
    else
        echo "NOT OK: the rebuild of revision $n does not sort above stock $stock"
        rc=1
    fi
done
previous=26.2.8-1.fc44.amdvirtio2
vrc=0
out=$(rpmdev-vercmp "$evr1" "$previous") || vrc=$?
echo "revision 1 against the r9 rebuild $previous: $out (rpmdev-vercmp exit $vrc)"
if [ "$vrc" -eq 11 ]; then
    echo "ok: the rebuild of revision 1 sorts above $previous"
else
    echo "NOT OK: the rebuild of revision 1 does not sort above $previous"
    rc=1
fi
echo "for reference, not checked:"
vrc=0; out=$(rpmdev-vercmp 26.2.8-1.fc44.gpuvirtio3 26.2.8-2.fc44) || vrc=$?
echo "  a rebuild of revision 1 against a stock revision 2: $out (exit $vrc); a newer Fedora build replaces it"
echo "  %autorelease -e TAG puts the tag before .fc44, so the order then depends on whether TAG sorts before fc44:"
vrc=0; out=$(rpmdev-vercmp 26.2.8-1.amdvirtio2.fc44 26.2.8-1.fc44) || vrc=$?
echo "    -e amdvirtio2 would give: $out (exit $vrc), below stock"
vrc=0; out=$(rpmdev-vercmp 26.2.8-1.gpuvirtio3.fc44 26.2.8-1.fc44) || vrc=$?
echo "    -e gpuvirtio3 would give: $out (exit $vrc), above stock only because g sorts after f"
echo "  so the recipe appends the tag after .fc44 instead of using -e"
if [ "$rc" -eq 0 ]; then echo "RELEASE_ORDER_PASS"; else echo "RELEASE_ORDER_FAIL"; fi
exit "$rc"
