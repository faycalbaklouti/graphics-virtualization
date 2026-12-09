#!/bin/bash
set -uo pipefail
W=/srv/qubes-lab/runs/lending.QfgOPc8i
X=$W/xen
O=$W/orch/verify-xen-r3
MUT=$W/orch/verify-xen-r3.mutants
rm -rf "$O"; mkdir -p "$O"
cd "$X/patches" && echo "patch SUMS: $(sha256sum -c series-sha256.txt 2>&1 | grep -c ': OK$') OK, $(sha256sum -c series-sha256.txt 2>&1 | grep -vc ': OK$') not OK"
git clone -q --shared "$W/src/xen-staging" "$O/xen"
git -C "$O/xen" -c advice.detachedHead=false checkout -q 2886b63d36d2f51884bd70c3d6af10740657988f
git -C "$O/xen" -c user.name=orch -c user.email=orch@invalid am -q $(ls "$X"/patches/0*.patch | grep -v '/0000-') && echo AM_OK
a=$(git -C "$O/xen" rev-parse 'HEAD^{tree}'); b=$(git -C "$X/xen" rev-parse 'lending^{tree}')
[ "$a" = "$b" ] && echo "trees EQUAL ($(git -C "$X/xen" rev-parse --short=12 lending))" || echo "trees DIFFER"
echo "lane tracked changes: $(git -C "$X/xen" status --porcelain --untracked-files=no | wc -l)"
echo "lending-r2 kept: $(git -C "$X/xen" rev-parse -q --verify --short=12 lending-r2)"
echo "layout-r3: $(ls "$X/evidence/layout-r3" 2>/dev/null | wc -l) files; CORRECTION.txt in layout/: $(ls "$X/evidence/layout/CORRECTION.txt" 2>/dev/null | wc -l)"
echo "final xen.gz sha256: $(sha256sum "$X/art/debug-y/xen.gz" | cut -c1-64)"
"$X/work/build-xen.sh" "$O/xen" "$O/build-y" y "$O/build-y.log" > /dev/null 2>&1
echo "debug=y build rc=$? warnings=$(grep -c 'warning:' "$O/build-y.log") mem_lending.o=$(test -f "$O/build-y/arch/x86/mm/mem_lending.o" && echo yes || echo no)"
cp -r "$X/work/tests/harness" "$O/harness"
rm -rf "$O"/harness/out-*
bash "$O/harness/build.sh" "$O/build-y" - orch-post > "$O/harness-post.log" 2>&1
echo "harness rc=$?"; grep -E 'RESULT|checks' "$O/harness-post.log" | tail -2
n=0
while IFS=$'\t' read -r name file expr; do
    case "$name" in '' | '#'*) continue ;; esac
    n=$((n + 1))
    f=$O/xen/$file
    before=$(md5sum < "$f")
    sed -i "$expr" "$f"
    [ "$(md5sum < "$f")" != "$before" ] || { echo "mutant $name: sed changed nothing (expression did not match)"; continue; }
    echo "== mutant $name: $(git -C "$O/xen" diff --numstat | awk '{print $1"+/"$2"-", $3}')"
    "$X/work/build-xen.sh" "$O/xen" "$O/build-y" y "$O/build-mut-$name.log" > /dev/null 2>&1
    echo "   build rc=$?"
    bash "$O/harness/build.sh" "$O/build-y" - "orch-mut-$name" > "$O/harness-mut-$name.log" 2>&1
    echo "   harness rc=$? (want non-zero)"
    grep -E 'FAIL|RESULT' "$O/harness-mut-$name.log" | head -4 | cut -c1-150 | sed 's/^/   /'
    git -C "$O/xen" checkout -q -- "$file"
done < "$MUT"
echo "mutants run: $n; restored, dirty entries: $(git -C "$O/xen" status --porcelain | wc -l)"
echo VERIFY_XEN_R3_DONE
