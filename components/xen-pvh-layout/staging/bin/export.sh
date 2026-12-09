#!/bin/bash
# Export the series with git format-patch into $PATCHES (default patches),
# record sha256 sums, and check that the exported files, applied with git am
# to pristine staging, reproduce the tree of the lending branch.
set -u
L=/srv/qubes-lab/runs/lending.QfgOPc8i/libxl
B=2886b63d36d2f51884bd70c3d6af10740657988f
O=$L/${PATCHES:-patches}
st=0
rm -rf "$O"
mkdir -p "$O"
git -C "$L/xen" format-patch -q --base=$B -o "$O" $B..lending || st=1
(cd "$O" && ls 0*.patch > series && sha256sum $(cat series) > series-sha256.txt)
echo "== series"; cat "$O/series"
echo "== series-sha256.txt"; cat "$O/series-sha256.txt"
rm -rf "$L/tmp/export-check"
git -C "$L/xen" worktree add -q --detach "$L/tmp/export-check" $B
for p in $(cat "$O/series"); do
    git -C "$L/tmp/export-check" am -q "$O/$p" || st=1
done
t1=$(git -C "$L/tmp/export-check" rev-parse 'HEAD^{tree}')
t2=$(git -C "$L/xen" rev-parse 'lending^{tree}')
echo "tree after git am of the exported series: $t1"
echo "tree of lending:                           $t2"
if [ "$t1" = "$t2" ]; then echo "EXPORT REPRODUCES LENDING"; else echo "EXPORT DIFFERS"; st=1; fi
git -C "$L/xen" worktree remove --force "$L/tmp/export-check"
echo "== files changed by the series"
git -C "$L/xen" diff --name-only $B lending
echo "== files outside tools/"
git -C "$L/xen" diff --name-only $B lending | grep -v '^tools/' || true
echo "== files under xen/ (hypervisor)"
git -C "$L/xen" diff --name-only $B lending | grep '^xen/' || echo none
echo "== trailers"
git -C "$L/xen" log --format='%h %s%n  author: %an <%ae>%n%(trailers:only)' $B..lending
git -C "$L/xen" log --format=%B $B..lending | grep -c 'Signed-off-by' | sed 's/^/Signed-off-by lines: /'
exit $st
