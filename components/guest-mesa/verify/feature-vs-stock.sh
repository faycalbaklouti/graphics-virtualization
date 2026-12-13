#!/bin/bash
# The AMD and Intel virtio code is in the rebuilt driver libraries and absent from Fedora 44's own
# build (the negative control). Runs in a fresh Fedora 44 container with network, to download
# Fedora's packages; /mesa (the delivered RPMs) is read only. The markers are string literals that
# occur only in src/amd/common/virtio/*.c (AMD) and src/intel/dev/virtio/*.c (Intel) of Mesa 26.2.8.
set -euo pipefail
dnf -y -q install --setopt=install_weak_deps=False cpio binutils
mkdir -p /tmp/stock/x /tmp/ours/x
dnf -q download --destdir /tmp/stock mesa-vulkan-drivers.x86_64 mesa-dri-drivers.x86_64
echo "== Fedora 44's own packages (negative control)"
rpmkeys --import /etc/pki/rpm-gpg/RPM-GPG-KEY-fedora-44-primary
rpmkeys --checksig /tmp/stock/*.rpm
rpm -qp --qf '%{NEVRA} %{BUILDHOST}\n' /tmp/stock/*.rpm
echo "== rebuilt packages"
rpm -qp --qf '%{NEVRA} %{BUILDHOST}\n' /mesa/mesa-vulkan-drivers-*.rpm /mesa/mesa-dri-drivers-*.rpm
for f in /tmp/stock/*.rpm; do (cd /tmp/stock/x && rpm2cpio "$f" | cpio -idm --quiet); done
for f in /mesa/mesa-vulkan-drivers-*.rpm /mesa/mesa-dri-drivers-*.rpm; do (cd /tmp/ours/x && rpm2cpio "$f" | cpio -idm --quiet); done
amd_markers=("MULTIPLE_AMDGPU_CTX" "Unhandled chunk_id" "vdrm_device_connect failed")
intel_markers=("unsupported number of query items" "unsupported vm extension" "unsupported vm flags"
               "INTEL_VIRTIO_FORCE_VTEST")
ok=1
printf '%-6s %-28s %-36s %s\n' tree library marker occurrences
check() {
    local lib=$1 tree path m n
    shift
    for tree in stock ours; do
        path=$(ls /tmp/$tree/x/usr/lib64/$lib)
        for m in "$@"; do
            n=$(grep -a -o -F "$m" "$path" | wc -l || true)
            printf '%-6s %-28s %-36s %s\n' "$tree" "${path##*/}" "$m" "$n"
            if [ "$m" != "vdrm_device_connect failed" ]; then
                if [ "$tree" = ours ] && [ "$n" -eq 0 ]; then ok=0; fi
                if [ "$tree" = stock ] && [ "$n" -ne 0 ]; then ok=0; fi
            fi
        done
    done
}
for lib in 'libvulkan_radeon.so' 'libgallium-*.so'; do check "$lib" "${amd_markers[@]}"; done
for lib in 'libvulkan_intel.so' 'libgallium-*.so'; do check "$lib" "${intel_markers[@]}"; done
[ "$ok" -eq 1 ] || { echo "FAIL: the AMD and Intel virtio markers are not exactly in the rebuilt libraries"; exit 1; }
echo "MESA_FEATURE_VS_STOCK_PASS"
