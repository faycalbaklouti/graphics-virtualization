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

## Kernel options

The bundle's `default-kernelopts-common.txt` is Qubes' stock VM kernel line plus `virtio_gpu.modeset=1`:

```
root=/dev/mapper/dmroot ro nomodeset console=hvc0 rd_NO_PLYMOUTH rd.plymouth.enable=0 plymouth.enable=0 clocksource=tsc xen_privcmd.unrestricted xen_scrub_pages=0 virtio_gpu.modeset=1
```

It keeps Qubes' `xen_privcmd.unrestricted` on purpose. The memory-lending plan decided this on 2026-12-09 (amendment A23), after the guest review asked for the option to go:

- Qubes adds the option to every VM kernel: qubes-linux-kernel `ca0fa03aa2b5bb0f2c0cf3e9e1fe33701b416bc1` (2026-03-25), "Enable xen_privcmd.unrestricted for inter-vm communication to work", written after XSA-482 restricted `/dev/xen/privcmd`. The same change is on the stable branches and in the pin `3510738e` this bundle was built from.
- Without it, privcmd in a qube with no Xen target blocks every hypercall. Qubes vchan then cannot call `xc_evtchn_status()` (qubes-core-vchan-xen `vchan/io.c:267`), every vchan looks disconnected, and qrexec and the GUI agent stop. Linux's `/dev/xen/evtchn` has no status call yet.
- The rule for an opted-in qube: its privcmd-related kernel options equal those of a stock qube on Qubes' VM kernel. The GPU opt-in relaxes nothing.
- A follow-up outside this work: once Linux has an event-channel status interface that vchan can use without privcmd, Qubes can drop the option for every qube.

[The source reading and the commit message](../../evidence/guest-kernel-unrestricted-provenance.txt) back the first two points. Nothing was booted with or without the option, so the breakage without it was not observed live.

## A rebuild for the memory-lending work

On 2026-12-09 this recipe built the same release again on the AMD build host. It was unchanged: its files equal this directory's at `d5ebc231022834d7284e49d01b135507cbc72780` ([blob IDs](../../evidence/guest-kernel-lending-recipe-provenance.txt)). The options file is byte-identical to the [first bundle's](../../evidence/private-guest-bundle.sha256); the other files differ, because every build signs its modules with a new key.

| File | SHA-256 |
|---|---|
| `vmlinuz` (vmlinux GNU build ID `5477fb7bfdb2b56dc4077dd55f90e231ea2ce733`) | `29118d16db22fb8fa17e64e83fbbc8269ee88a2b6de28d64baf12a7022b64105` |
| `initramfs` | `3506c52ea14eda3db14fe6639f3c0d086fa9b02d8d1e1971035ab25f418e94ad` |
| `modules.img` (5,124 modules) | `108e29af814137e16fc3e734c98c51a3cd301f16d695a542f8ab14c54db13f4e` |
| `default-kernelopts-common.txt` | `5762d3a06b5ef7775d2dbe7e8ace9c2785c52004f275ff4a4f725e4762b20b51` |
| `memory-hotplug-supported` (empty) | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |

| Check | Result | Evidence |
|---|---|---|
| `./bundle.sh verify` | `VERIFIED 7.4.0-rc4-next-20261127-virtgpu-guest` | [`guest-kernel-lending-bundle-verify.txt`](../../evidence/guest-kernel-lending-bundle-verify.txt) |
| The delivered files equal the verified bundle | 5 of 5 `OK`; manifest [`guest-kernel-lending-bundle.sha256`](../../evidence/guest-kernel-lending-bundle.sha256) | [`guest-kernel-lending-delivered.txt`](../../evidence/guest-kernel-lending-delivered.txt) |
| The guest's kernel requirements in the built configuration | `KERNEL_GUEST_REQUIREMENTS_PASS` | [`guest-kernel-lending-requirements.txt`](../../evidence/guest-kernel-lending-requirements.txt) |

This rebuild has not booted in a qube. Its `vmlinuz` booted as a PVH borrower with a busybox initrd under unpatched Xen staging in the [nested test bed](../../qa/xen-nested/README.md); its virtio drivers were not loaded there. The kernel and bundle files are not published here; [r43-vm-packages](../r43-vm-packages/README.md) packages them for dom0 as an extra VM kernel.

## The kernel options check (round 3)

Finding m2 of the round-2 review: the check enforced only `virtio_gpu.modeset=1`. The rule, as the orchestrator confirmed it: the bundle's `default-kernelopts-common.txt` must equal Qubes' stock VM kernel options plus exactly `virtio_gpu.modeset=1`, so the GPU qube keeps the stock `xen_privcmd.unrestricted` (see "Kernel options"). [`verify/kernel-requirements.sh`](verify/kernel-requirements.sh) now checks the SHA-256 of the stock package (`kernel-latest-qubes-vm-7.3.7-1.qubes.fc41.x86_64.rpm`, `d73694776afe97ec48008c760aa54a65694efb9ad7087939fb17c70b1dc2f03c`), reads its options and compares them with the bundle's as multisets. It needs a read-only mount, `/stock`, that holds the stock package. Round 2's version is `receipt.tar.xz: verify-round2/kernel-requirements.sh`.

| Check | Result | Evidence |
|---|---|---|
| 6 planted command lines and the delivered bundle, with round 2's and round 3's check | Round 2's check meets the rule in 2 of 7 cases, round 3's in 7 of 7. Round 3's check refuses `lockdown=none`, an added privcmd option, an option that Qubes' stock VM kernel does not have (`loglevel=7`), and a missing `xen_scrub_pages=0` or `xen_privcmd.unrestricted`. It passes the stock options plus `virtio_gpu.modeset=1`, and the delivered bundle | [`evidence/r3/m2-round2.txt`](evidence/r3/m2-round2.txt), [`evidence/r3/m2-round3.txt`](evidence/r3/m2-round3.txt), [`evidence/r3/m2-variants.txt`](evidence/r3/m2-variants.txt) |

The bundle and its options are unchanged, and the bundle was not booted in round 3. The `qubes-virtgpu-vm-kernel` package was rebuilt from release 2's spec with 0 differences (`receipt.tar.xz: evidence/r3/vmkernel-r3-compare.txt`, where "round 1" means the repository's release 2 and "round 3" the rebuild). The check reads files only: nothing of it ran on Xen or in a qube. The guest lane's handoff is `../../qa/vk-nonce-present/receipt.tar.xz: HANDOFF.md`, section "m2: the kernel options rule (PLAN.md A23)".
