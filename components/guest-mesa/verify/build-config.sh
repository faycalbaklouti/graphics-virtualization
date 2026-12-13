#!/bin/bash
# Build configuration of the rebuilt Mesa: Fedora's source package, the one spec change, the meson
# options of the actual build, the compiled AMD and Intel virtio sources and the delivered binary RPMs.
# Runs in localhost/lending-guest-mesabuild:f44 without network. Mounts: /rpmbuild (the rpmbuild
# tree), /logs (the lane's logs), /mesa (the delivered RPMs); all read only.
set -euo pipefail
top=/rpmbuild/BUILD/mesa-26.2.8-build/mesa-26.2.8
build=$top/redhat-linux-build
fail() { echo "FAIL: $*"; exit 1; }

echo "== Fedora 44's own mesa source package, as dnf downloaded it into the build image"
srpm=$(ls /srpm/mesa-*.src.rpm)
rpmkeys --checksig -v "$srpm"
rpm -qp --qf 'NEVR %{NEVR}\nbuildhost %{BUILDHOST}\nbuildtime %{BUILDTIME:date}\n' "$srpm"
sha256sum "$srpm"

echo "== the only change to its spec (diff -u Fedora's mesa.spec, the built mesa.spec)"
cat /rpmbuild/mesa-spec.diff

echo "== meson options of the build (meson-logs/meson-log.txt, Build Options)"
grep -m1 '^Build Options:' "$build/meson-logs/meson-log.txt" | tr ' ' '\n' |
    grep -E '^-D(amdgpu-virtio|intel-virtio-experimental|vulkan-drivers|gallium-drivers|platforms)='
grep -m1 '^Build Options:' "$build/meson-logs/meson-log.txt" | grep -q -- ' -Damdgpu-virtio=true ' ||
    fail "Build Options lack -Damdgpu-virtio=true"
grep -m1 '^Build Options:' "$build/meson-logs/meson-log.txt" | grep -q -- ' -Dintel-virtio-experimental=true ' ||
    fail "Build Options lack -Dintel-virtio-experimental=true"
echo "== meson summary in the rpmbuild log"
grep -n -E 'amdgpu-virtio +: ' /logs/mesa-rpmbuild.log
grep -qE 'amdgpu-virtio +: true' /logs/mesa-rpmbuild.log || fail "the summary does not say amdgpu-virtio : true"
grep -n '^EXIT=' /logs/mesa-rpmbuild.log

echo "== configured values (meson-info/intro-buildoptions.json)"
python3 - "$build" <<'EOF'
import json, sys
opts = {o["name"]: o["value"] for o in json.load(open(sys.argv[1] + "/meson-info/intro-buildoptions.json"))}
for name in ("amdgpu-virtio", "intel-virtio-experimental", "vulkan-drivers", "gallium-drivers"):
    print(name, "=", opts[name])
sys.exit(0 if opts["amdgpu-virtio"] is True and "amd" in opts["vulkan-drivers"]
         and "radeonsi" in opts["gallium-drivers"]
         and opts["intel-virtio-experimental"] is True and "intel" in opts["vulkan-drivers"]
         and "iris" in opts["gallium-drivers"] else 1)
EOF

echo "== AMD virtio sources in the build (compile_commands.json), each compiled with -DHAVE_AMDGPU_VIRTIO"
python3 - "$build" <<'EOF'
import json, sys
cmds = json.load(open(sys.argv[1] + "/compile_commands.json"))
virtio = sorted(c["file"] for c in cmds if "src/amd/common/virtio/" in c["file"])
flagged = [c["file"] for c in cmds if "src/amd/common/virtio/" in c["file"] and "-DHAVE_AMDGPU_VIRTIO" in c["command"]]
for f in virtio:
    print(f, "HAVE_AMDGPU_VIRTIO" if f in flagged else "WITHOUT HAVE_AMDGPU_VIRTIO")
radv = [c for c in cmds if "/src/amd/vulkan/" in c["file"]]
radv_flagged = [c for c in radv if "-DHAVE_AMDGPU_VIRTIO" in c["command"]]
print("RADV sources: %d, compiled with -DHAVE_AMDGPU_VIRTIO: %d" % (len(radv), len(radv_flagged)))
sys.exit(0 if len(virtio) >= 3 and len(flagged) == len(virtio) and radv and len(radv_flagged) == len(radv) else 1)
EOF

echo "== Intel virtio sources in the build (compile_commands.json), each compiled with -DHAVE_INTEL_VIRTIO"
python3 - "$build" <<'EOF'
import json, sys
cmds = json.load(open(sys.argv[1] + "/compile_commands.json"))
virtio = sorted(c["file"] for c in cmds if "src/intel/dev/virtio/" in c["file"])
flagged = [c["file"] for c in cmds if "src/intel/dev/virtio/" in c["file"] and "-DHAVE_INTEL_VIRTIO" in c["command"]]
for f in virtio:
    print(f, "HAVE_INTEL_VIRTIO" if f in flagged else "WITHOUT HAVE_INTEL_VIRTIO")
ok = len(virtio) >= 4 and len(flagged) == len(virtio)
for name, part in (("iris", "/src/gallium/drivers/iris/"), ("crocus", "/src/gallium/drivers/crocus/"),
                   ("ANV", "/src/intel/vulkan/")):
    srcs = [c for c in cmds if part in c["file"]]
    with_flag = [c for c in srcs if "-DHAVE_INTEL_VIRTIO" in c["command"]]
    print("%s sources: %d, compiled with -DHAVE_INTEL_VIRTIO: %d" % (name, len(srcs), len(with_flag)))
    ok = ok and srcs and len(with_flag) == len(srcs)
sys.exit(0 if ok else 1)
EOF

echo "== libdrm: Mesa's minimum for amdgpu, what meson found, the build root's package"
grep -n "_drm_amdgpu_ver = " "$top/meson.build"
grep -m1 'Run-time dependency libdrm_amdgpu found' "$build/meson-logs/meson-log.txt"
rpm -q libdrm-devel

echo "== delivered binary RPMs (/mesa/*.rpm): NEVRA and sha256"
for f in /mesa/*.rpm; do
    printf '%s  %s\n' "$(rpm -qp --qf '%{NEVRA}' "$f")" "$(sha256sum < "$f" | cut -c1-64)"
done
releases=$(for f in /mesa/*.rpm; do rpm -qp --qf '%{VERSION}-%{RELEASE}\n' "$f"; done | sort -u)
echo "version-release of every binary RPM: $releases"
[ "$releases" = 26.2.8-1.fc44.gpuvirtio3 ] || fail "mixed or unexpected releases"
[ "$(ls /mesa/*.rpm | wc -l)" -eq 13 ] || fail "expected the 13 binary subpackages of Fedora's spec"

echo "== AMD and Intel driver files in the two driver packages"
rpm -qlp /mesa/mesa-vulkan-drivers-*.rpm | grep -E 'radeon|intel'
rpm -qlp /mesa/mesa-dri-drivers-*.rpm | grep -E 'radeonsi|iris|crocus|libgallium'
echo "== libdrm and Mesa requirements of the two driver packages"
rpm -qRp /mesa/mesa-vulkan-drivers-*.rpm /mesa/mesa-dri-drivers-*.rpm | grep -E 'libdrm|mesa' | sort -u
echo "MESA_BUILD_CONFIG_PASS"
