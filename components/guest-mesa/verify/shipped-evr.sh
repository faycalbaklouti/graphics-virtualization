#!/bin/bash
# Whether the round-2 spec changes what was built: in localhost/lending-guest-mesabuild:f44 without
# network, apply /recipe/edit-spec.py to Fedora's spec (the revision-1 SRPM that was rebuilt) and
# compare with /rpmbuild/SPECS/mesa.spec, the round-1 spec that built the shipped RPMs: the EVR,
# the EVR of the 13 shipped RPMs, and the whole spec after macro expansion (rpmspec --parse).
# Exit status 0 only if all three agree, so that the shipped RPMs need no rebuild.
set -euo pipefail
work=$(mktemp -d)
cp /rpmbuild/mesa.spec.fedora "$work/mesa.spec"
python3 /recipe/edit-spec.py "$work/mesa.spec"
diff -u /rpmbuild/SPECS/mesa.spec "$work/mesa.spec" || [ $? -eq 1 ]
new=$(rpmspec -q --srpm --qf '%{EVR}' "$work/mesa.spec")
old=$(rpmspec -q --srpm --qf '%{EVR}' /rpmbuild/SPECS/mesa.spec)
shipped=$(rpm -qp --qf '%{EVR}\n' /mesa/*.rpm | sort -u | tr '\n' ' ')
echo "EVR: round-2 spec $new, round-1 spec $old, shipped RPMs ($(ls /mesa/*.rpm | wc -l)): $shipped"
rpmspec --parse /rpmbuild/SPECS/mesa.spec > "$work/old.parsed" 2> "$work/old.err"
rpmspec --parse "$work/mesa.spec" > "$work/new.parsed" 2> "$work/new.err"
wc -l "$work/old.parsed" "$work/new.parsed"
if [ "$new" = "$old" ] && [ "$shipped" = "$new " ] && cmp "$work/old.parsed" "$work/new.parsed"; then
    echo "ok: same EVR, and the expanded specs are byte-identical; the shipped RPMs need no rebuild"
    echo "SHIPPED_EVR_UNCHANGED"
else
    diff "$work/old.parsed" "$work/new.parsed" | head -n 20 || true
    echo "SHIPPED_EVR_CHANGED"
    exit 1
fi
