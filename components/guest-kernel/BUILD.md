# Build the experimental PVH **guest** kernel

Do not install this kernel as dom0 or use it as the default for other qubes. It intentionally enables `CONFIG_XEN_VIRTIO_FORCE_GRANT`, which on this x86 development branch grants virtio buffers to dom0. It is not a GPU isolation or production-kernel result.

On a separate build host with rootless Podman, from this directory:

```sh
export WORK=$(mktemp -d)
./build.sh
```

`out/` below that work directory gets `vmlinuz`, the signed module archive, the public signing certificate, the config, their hashes, and `INVENTORY.txt`. `./build.sh inventory` with the same `WORK` rechecks them without rebuilding. The build has a 3-CPU, 6-GiB container limit; keep it off the small local qube. It generates a new signing key per build, so the hashes identify **one build**, not a promise of identical binaries on a rebuild.

The recipe uses Qubes' `gen-config`, its Fedora/Rust configurations and its existing bindgen patch. The kernel is the maintainer's pinned `linux-qclaptops` tree; `pins.env` and `stack.txt` identify it. The `DEBUG_WX` symbol no longer exists in this kernel: the Qubes override requested it off, and the recipe separately requires `STRICT_KERNEL_RWX` and `STRICT_MODULE_RWX`. The [88 differences against requested Fedora base settings](../../evidence/guest-kernel-config-drift.txt) include compiler capabilities and options removed or changed between trees. This is not a byte-for-byte stock Qubes configuration.

The [build receipt](../../evidence/guest-kernel-inventory.txt) records a PVH entry note in `vmlinux` and 5,124 modules. The inventory checked the release and SHA-512 signature of `virtio_mmio_xenbus`, `virtio_mmio`, and `virtio_gpu` against the build certificate using Linux's own `extract-module-sig.pl` and OpenSSL. Their aliases match the XenBus frontend, platform transport and virtio GPU respectively. Neither a signature nor an alias proves that a running guest probed the device.

## Package the completed kernel using Qubes' tools

On the build host, keep `WORK` pointing to the completed build. Supply a fresh output directory and the Qubes R4.3.2 installation ISO:

```sh
export BUNDLE=$(mktemp -d)
export ISO=/path/to/Qubes-R4.3.2-x86_64.iso
./bundle.sh
```

This stage does not compile Linux or change the build host's kernel. It verifies the ISO digest and package inputs, then uses the ISO's `qubes-prepare-vm-kernel` and `qubes-vm-simple` dracut module inside an offline Fedora 41 container. It produces `BUNDLE/out/<guest-release>/` plus a sibling SHA-256 manifest. The guest-only kernel options retain the stock line and add `virtio_gpu.modeset=1`.

In the recorded run, `e2fsck -fn` accepted `modules.img`; its 5,124 modules and depmod indexes matched the input module tree byte-for-byte. The test also checked the initramfs `/init` against Qubes' own script and resolved its boot drivers. The [manifest](../../evidence/private-guest-bundle.sha256) identifies the exact five-file bundle used for the boot below, not a promise that a fresh filesystem image will have an identical hash.

**Live boot, without an attached GPU:** a [networkless Qubes PVH disposable](../../evidence/private-built-kernel-control.txt) booted this release with Qubes' generated `initramfs` and `modules.img`. The fixture set and then removed that guest's own graphics feature before boot. `uname -r` matched the new release, sysfs reported zero virtio GPUs, the qube was removed, and the lab's default guest kernel remained `6.18.51-1.fc41`. This validates a bootable guest and the negative control; it is not the positive device test.
