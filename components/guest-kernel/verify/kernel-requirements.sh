#!/bin/bash
# Guest requirements of the lane brief, checked on the built kernel: the grant-forcing option, the
# virtio GPU host-visible shared-memory path in the shipped modules, and the bundle's command line:
# Qubes' stock VM kernel options plus exactly virtio_gpu.modeset=1 (PLAN.md A23). Runs in
# localhost/guest-kernel-toolchain:893f7eeffce8 without network. Mounts, read only: /out
# (build.sh's out/), /bundle (bundle.sh's out/), /tree (the built Linux tree), /stock (the pinned
# stock VM kernel package kernel-latest-qubes-vm-7.3.7-1.qubes.fc41.x86_64.rpm).
set -euo pipefail
rel=$(cat /out/kernelrelease)
fail() { echo "FAIL: $*"; exit 1; }
echo "kernel release: $rel"
echo "== built config"
grep -E '^CONFIG_(XEN_VIRTIO|XEN_VIRTIO_FORCE_GRANT|XEN_GRANT_DMA_OPS|DRM_VIRTIO_GPU|DRM_VIRTIO_GPU_KMS|VIRTIO_MMIO|VIRTIO_MMIO_XENBUS|XEN_PVH)=' /out/config
grep -qx 'CONFIG_XEN_VIRTIO_FORCE_GRANT=y' /out/config || fail "CONFIG_XEN_VIRTIO_FORCE_GRANT is not y"
echo "== host-visible shared memory in the source of this build"
grep -n -A1 'virtio_get_shm_region(vgdev->vdev, &vgdev->host_visible_region' /tree/drivers/gpu/drm/virtio/virtgpu_kms.c
grep -n 'VIRTIO_MMIO_SHM_SEL\|static bool vm_get_shm_region\|\.get_shm_region' /tree/drivers/virtio/virtio_mmio.c
grep -n 'platform_device\|virtio-mmio\|virtio_mmio' /tree/drivers/virtio/virtio_mmio_xenbus.c | head -12
echo "== the same code in the shipped modules (modules.tar.zst of this build)"
probe=$(mktemp -d)
mods=lib/modules/$rel/kernel/drivers
tar --zstd -xf /out/modules.tar.zst -C "$probe" "$mods/virtio/virtio_mmio.ko" "$mods/virtio/virtio_mmio_xenbus.ko" "$mods/gpu/drm/virtio/virtio-gpu.ko"
nm "$probe/$mods/virtio/virtio_mmio.ko" | grep -w vm_get_shm_region || fail "virtio_mmio.ko lacks vm_get_shm_region"
n=$(grep -a -c 'Host memory window' "$probe/$mods/gpu/drm/virtio/virtio-gpu.ko" || true)
echo "virtio-gpu.ko: 'Host memory window' occurs on $n line(s)"
[ "$n" -ge 1 ] || fail "virtio-gpu.ko lacks the host-visible window code"
nm "$probe/$mods/gpu/drm/virtio/virtio-gpu.ko" | grep -E ' (virtio_gpu_vram_create|virtio_gpu_vram_mmap|virtio_gpu_cmd_map)$' || fail "virtio-gpu.ko lacks the VRAM (host-visible blob) functions"
modinfo -F depends "$probe/$mods/virtio/virtio_mmio_xenbus.ko" | sed 's/^/virtio_mmio_xenbus depends: /'
modinfo -F parm "$probe/$mods/gpu/drm/virtio/virtio-gpu.ko" | sed 's/^/virtio-gpu parm: /'
echo "== modeset=1 overrides nomodeset for virtio_gpu (source of this build)"
grep -n -B2 -A3 'drm_firmware_drivers_only()' /tree/drivers/gpu/drm/virtio/virtgpu_drv.c
echo "== bundle command line: Qubes' stock VM kernel options plus exactly virtio_gpu.modeset=1 (PLAN.md A23)"
stock=/stock/kernel-latest-qubes-vm-7.3.7-1.qubes.fc41.x86_64.rpm
echo "d73694776afe97ec48008c760aa54a65694efb9ad7087939fb17c70b1dc2f03c  $stock" | sha256sum -c - ||
    fail "the stock VM kernel package is not the pinned kernel-latest-qubes-vm 7.3.7-1.qubes.fc41"
rpm2cpio "$stock" | cpio -i --quiet --to-stdout ./var/lib/qubes/vm-kernels/7.3.7-1.fc41/default-kernelopts-common.txt \
    > "$probe/stock-kernelopts.txt"
echo "stock:  $(cat "$probe/stock-kernelopts.txt")"
echo "bundle: $(cat "/bundle/$rel/default-kernelopts-common.txt")"
read -r -d '' -a stock_opts < "$probe/stock-kernelopts.txt" || true
read -r -d '' -a bundle_opts < "/bundle/$rel/default-kernelopts-common.txt" || true
[ "${#stock_opts[@]}" -gt 0 ] || fail "no options in the stock VM kernel package"
# count[o] > 0: o is missing from the bundle; count[o] < 0: the bundle adds o.
modeset=virtio_gpu.modeset=1
declare -A count=([$modeset]=1)
for o in "${stock_opts[@]}"; do count[$o]=$((${count[$o]:-0} + 1)); done
for o in "${bundle_opts[@]}"; do count[$o]=$((${count[$o]:-0} - 1)); done
bad=0
for o in "${!count[@]}"; do
    c=${count[$o]}
    for ((n = c; n > 0; n--)); do
        if [ "$o" = "$modeset" ]; then echo "FAIL: $modeset missing"; else echo "FAIL: removed stock option: $o"; fi
        bad=1
    done
    for ((n = c; n < 0; n++)); do
        case $o in
        lockdown | lockdown=*) echo "FAIL: added lockdown relaxation: $o" ;;
        xen_privcmd.* | privcmd.*) echo "FAIL: added privcmd option: $o" ;;
        *) echo "FAIL: added option that Qubes' stock VM kernel does not have: $o" ;;
        esac
        bad=1
    done
done
[ "$bad" -eq 0 ] || fail "the bundle's options must be Qubes' stock VM kernel options plus exactly $modeset (PLAN.md A23)"
echo "the bundle's options are the stock VM kernel options plus exactly $modeset"
echo "== vmlinux build ID"
readelf -n /tree/vmlinux | grep 'Build ID'
echo "KERNEL_GUEST_REQUIREMENTS_PASS"
