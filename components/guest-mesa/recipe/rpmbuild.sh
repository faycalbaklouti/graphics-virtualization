#!/bin/bash
# Rebuild Fedora 44's own mesa source package with -Damdgpu-virtio=true added to its %meson call;
# every other option stays Fedora's. Runs in localhost/lending-guest-mesabuild:f44 without network.
set -euo pipefail
top=/root/rpmbuild
srpm=$(ls /srpm/mesa-*.src.rpm)
rpmkeys --checksig "$srpm"
sha256sum "$srpm"
rm -rf "$top/SPECS" "$top/SOURCES"
rpm -i --define "_topdir $top" "$srpm"
cp /recipe/0001-radv-amdgpu-keep-CPU-visible-BOs-exportable-with-vir.patch "$top/SOURCES/"
spec=$top/SPECS/mesa.spec
cp "$spec" "$top/mesa.spec.fedora"
python3 /recipe/edit-spec.py "$spec"
diff -u "$top/mesa.spec.fedora" "$spec" > "$top/mesa-spec.diff" || [ $? -eq 1 ]
cat "$top/mesa-spec.diff"
echo "building $(rpmspec -q --srpm --qf '%{NEVR}' "$spec")"
rpmbuild -ba --noclean --define "_topdir $top" --define "_smp_build_ncpus 6" "$spec"
