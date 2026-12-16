# r10 artifact provenance and source-checkout loss accounting (2026-12-15)

This note documents what r10 artifacts are verified and preserved, and states plainly which build-host source checkouts and source RPMs were lost during a cloud build-account outage on 2026-12-15 before they could be exported to this repository.

## What was lost (2026-12-15 ~20:05 UTC)

At approximately 20:05 UTC on 2026-12-15, the secondary cloud build account hosting four build and nested-test virtual machines began returning `HTTP 401 AuthFailure` across all regions and became unreachable over SSH.

The following raw build-host artifacts lived only on those four VMs and could not be exported to this repository before the outage:

- Raw upstream patch-series git checkouts and source RPMs (`.src.rpm`) for the post-r9 components:
  - GPU hang blame and blocking (`qubes-virtgpu-observer`, virglrenderer/server/core-admin patches);
  - Upstream-synced frontend sandbox and first-connection timeout (`qubes-vhost-frontend` rebase and unit hardening);
  - Guest `virtio-gpu` device removal fixes (`qubes-virtgpu-vm-kernel` release 4/5 guest kernel patches);
  - GPU-capable in-qube Wayland agent (`qubes-gui-agent-wayland` `0.0.1-8` patches and nested-Qubes harness);
  - Validated hardware video decode crates and packaging (`virtio-media`, `vhost-device`, `qubes-video-host`, `qubes-video-va-radeonsi`, guest `virtio-media` driver patches);
  - NVIDIA `nouveau` native context (`virglrenderer` `src/drm/nouveau`, Mesa `nvkmd` virtio backend, dom0 `kernel-latest` `virtgpulab4` `0111`-`0121` nouveau patches);
  - `r10-rc5` packaging repository and install/revert test harness scripts;
  - Harness Round 10 NVIDIA runtime review outputs and Round 6 synthetic Intel fixture generator files (`d_intel.py`, `m_s06_intel.py`, `S03/intel-synthetic`).

All pre-existing r9 component patch series, build recipes, and receipts published up to commit `9fa84e1` (including `components/xen-lending/`, `components/privcmd-lending/`, `components/gntdev-restrict/`, `components/transport-lending/`, `components/qubes-lending/`, `components/xen-pvh-layout/`, `components/pvh-config/`, `components/guest-kernel/`, `components/guest-mesa/`, `components/media-engines/`, `components/r43-dom0-packages/`, and `components/r43-vm-packages/`) remain intact in this repository.

## What remains verified and intact

Before the outage, all signed release bundles, release verification checks, independent review records, bare-metal test records, and the accepted harness kit were already signed and preserved on the primary archive host (separate account, unaffected by the outage) and reconstructed/verified on the secondary build host:

| Artifact | Verification state | Digest / Count |
|---|---|---|
| Signed `r10-rc5` dom0 bundle (`allgpu-pkg-r10-rc5-amd2`) | Signed at 2026-12-15 15:40 UTC with lab key `7406 F760 8848 0BD9 E8FA 7D24 BFE7 78D7 F452 0614`; verified offline in `--network=none` container (`VERIFY_ALL_OK`, 0 key material) | `SHA256SUMS` `ad25dfefdf2d49e081937abd1d179eac4094e135de3ebfc27762d5d4b1f780b1` (21 `r10-rc5` RPMs + 19 `r9` RPMs + 2 GPG-signed repodatas; includes `qubes-virtgpu-dom0-debugsource` and `kernel-latest-devel`) |
| Signed `r10-rc5` VM bundle (`allgpu-vm-r10-rc5`) | Same signing and offline public-key verification | `SHA256SUMS` `16ece81c7aa2330c839f76cf8ae607a5e170c6b5a30dc7aa78afb3755c112355` (14 `vm-fc44` RPMs + 1 `dom0-vmkernel` RPM + 2 GPG-signed repodatas + 7 Fedora-signed deps) |
| Total signed `r10-rc5` RPMs across both bundles | `VERIFY_ALL_OK lab_signed_rpms=55 repodatas_gpg=4 fedora_deps=7` | 55 lab-signed RPMs + 4 GPG-signed repodatas + 7 Fedora-signed deps |
| Test release archive [`qubes-virtgpu-test-r10.tar`](https://github.com/faycalbaklouti/graphics-virtualization/releases/tag/virtgpu-test-r10) | Rebuilt at 2026-12-15 22:53 UTC with multi-vendor `vk-nonce-present` (`394954dd...`); `VERIFY_RELEASE_PASS` (49/49 lab RPMs `digests signatures OK`, 0/49 empty-keyring negative, 7/7 Fedora key `6d9f90a6` OK, 0/7 cross-key negative); privacy scan 0 leaks across all 56 RPMs | SHA-256 `9113b6a46dc71e6bedd60a7d3e3aef3473132d36fe6a9ae96e7ae0453af47920` (35 dom0 + 14 VM + 7 Fedora deps = 56 RPMs) |
| Acceptance harness `lend-qa` Round 10b | Rebuilt on preserved Round 8 `4c5905a8`, independently reviewed (`PASS-WITH-FINDINGS`, 4 Low notes), staged in [`qa/lend-qa/`](../qa/lend-qa/README.md) | `e62405dfa4cf`, tree `9490a24d7864`, tarball `a9e97c1e9608d539c217c7b39521eff1dc10b842106609c840bf483bad48ab92` |
| Independent review records | All 27 final passing reviews and 3 documented `INCOMPLETE` records preserved and redacted in [`evidence/reviews-r10/`](../evidence/reviews-r10/README.md) | 30 review records (`SHA256SUMS` verified) |
| Bare-metal test records | Preserved on archive host and staged in [`evidence/live-r10-rc5-amd-20261216/`](../evidence/live-r10-rc5-amd-20261216/README.md), [`evidence/replay-amd-20261216/`](../evidence/replay-amd-20261216/REPLAY.md), [`evidence/intel-gen95-20261215/`](../evidence/intel-gen95-20261215/README.md), [`evidence/video-c4b-amd-20261215/`](../evidence/video-c4b-amd-20261215/README.md), and [`evidence/live-r10-rc3-amd-20261215/`](../evidence/live-r10-rc3-amd-20261215/README.md) | Final AMD `r10-rc5` (91 checksummed files), AMD guide replay (23 files, 4 PNGs), Intel Gen9.5 (`r10-rc5`), AMD C4(b) (`r7` 48/48), AMD `r10-rc3` |
| Build-host `S12` regression (`s12-r10-20261216T004352Z`) | Verified under Round 10b (`e62405df`) comparing baseline `d5ebc231` to staged r10 tree `e975648e`; `VERDICT S12 PASS failed=-` (6/6 checks, 10/10 required items green, 0 privacy hits) | Staged in [`qa/lend-qa/evidence/s12-r10-20261216T004352Z/`](../qa/lend-qa/evidence/s12-r10-20261216T004352Z/README.md) (7 files including redacted `receipt.tar.xz` `b8324bb7...`) |

## Release `qubes-virtgpu-test-r10.tar` signed package inventory (56 RPMs)

All 56 packages below passed signature verification (`VERIFY_RELEASE_PASS 2026-12-15T22:53:56Z`) and the header, script, changelog, key-material, and unpacked payload privacy scan (`0` host addresses, cloud/server IDs, private keys, or credentials found; 0 `/srv/qubes-lab` hits).

| Path in release | NEVRA | RPM header SHA-256 (prefix) | Signature |
|---|---|---|---|
| `dom0-fc41/kernel-latest-7.3.7-1.qubes.virtgpulab4.fc41.x86_64.rpm` | `1000:7.3.7-1.qubes.virtgpulab4.fc41.x86_64` | `7bf9d014814557c1...` | Lab key (`f4520614`) |
| `dom0-fc41/kernel-latest-devel-7.3.7-1.qubes.virtgpulab4.fc41.x86_64.rpm` | `1000:7.3.7-1.qubes.virtgpulab4.fc41.x86_64` | `ea57a0b38bf4183e...` | Lab key (`f4520614`) |
| `dom0-fc41/kernel-latest-modules-7.3.7-1.qubes.virtgpulab4.fc41.x86_64.rpm` | `1000:7.3.7-1.qubes.virtgpulab4.fc41.x86_64` | `fd5162ca6de15d45...` | Lab key (`f4520614`) |
| `dom0-fc41/libvirt-client-10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64.rpm` | `1000:10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64` | `9268449531fcf4c9...` | Lab key (`f4520614`) |
| `dom0-fc41/libvirt-daemon-10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64.rpm` | `1000:10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64` | `8f0c4f90e5c67db2...` | Lab key (`f4520614`) |
| `dom0-fc41/libvirt-daemon-common-10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64.rpm` | `1000:10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64` | `ca6b6f2604f0ec6a...` | Lab key (`f4520614`) |
| `dom0-fc41/libvirt-daemon-driver-interface-10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64.rpm` | `1000:10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64` | `714e4301010da034...` | Lab key (`f4520614`) |
| `dom0-fc41/libvirt-daemon-driver-libxl-10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64.rpm` | `1000:10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64` | `2db81b992fcd2579...` | Lab key (`f4520614`) |
| `dom0-fc41/libvirt-daemon-driver-nodedev-10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64.rpm` | `1000:10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64` | `17c041e6c1068f50...` | Lab key (`f4520614`) |
| `dom0-fc41/libvirt-daemon-lock-10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64.rpm` | `1000:10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64` | `39984246c82f1778...` | Lab key (`f4520614`) |
| `dom0-fc41/libvirt-daemon-plugin-lockd-10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64.rpm` | `1000:10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64` | `2bc1f753c10a02af...` | Lab key (`f4520614`) |
| `dom0-fc41/libvirt-daemon-proxy-10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64.rpm` | `1000:10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64` | `51ed23a8d9dd49dd...` | Lab key (`f4520614`) |
| `dom0-fc41/libvirt-daemon-xen-10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64.rpm` | `1000:10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64` | `3f06c1739ea03484...` | Lab key (`f4520614`) |
| `dom0-fc41/libvirt-libs-10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64.rpm` | `1000:10.5.0-3.virtgpulab2~r10rc4.fc41.x86_64` | `951036429bd96f92...` | Lab key (`f4520614`) |
| `dom0-fc41/python3-xen-4.19.6-7.virtgpulab3.fc41.x86_64.rpm` | `2001:4.19.6-7.virtgpulab3.fc41.x86_64` | `75e44c3c269d3c98...` | Lab key (`f4520614`) |
| `dom0-fc41/python3-xen-debuginfo-4.19.6-7.virtgpulab3.fc41.x86_64.rpm` | `2001:4.19.6-7.virtgpulab3.fc41.x86_64` | `aaa54e2ad28a9736...` | Lab key (`f4520614`) |
| `dom0-fc41/qubes-core-dom0-4.3.53-1.virtgpulab3~r10rc4.fc41.noarch.rpm` | `0:4.3.53-1.virtgpulab3~r10rc4.fc41.noarch` | `043f65bb97245075...` | Lab key (`f4520614`) |
| `dom0-fc41/qubes-video-host-0^20261215.0800-1.r10rc4.virtgpulab1.fc41.x86_64.rpm` | `0:0^20261215.0800-1.r10rc4.virtgpulab1.fc41.x86_64` | `3afad2d59a0b42a1...` | Lab key (`f4520614`) |
| `dom0-fc41/qubes-video-va-radeonsi-25.0.7-1.fc41.x86_64.rpm` | `0:25.0.7-1.fc41.x86_64` | `0029a4dc4eec37cf...` | Lab key (`f4520614`) |
| `dom0-fc41/qubes-virtgpu-dom0-0^20261215.1100-1.r10rc5.virtgpulab1.fc41.x86_64.rpm` | `0:0^20261215.1100-1.r10rc5.virtgpulab1.fc41.x86_64` | `07b2724cb7e05f2f...` | Lab key (`f4520614`) |
| `dom0-fc41/qubes-virtgpu-dom0-debuginfo-0^20261215.1100-1.r10rc5.virtgpulab1.fc41.x86_64.rpm` | `0:0^20261215.1100-1.r10rc5.virtgpulab1.fc41.x86_64` | `879b0822250374dd...` | Lab key (`f4520614`) |
| `dom0-fc41/qubes-virtgpu-dom0-debugsource-0^20261215.1100-1.r10rc5.virtgpulab1.fc41.x86_64.rpm` | `0:0^20261215.1100-1.r10rc5.virtgpulab1.fc41.x86_64` | `57ae374411591151...` | Lab key (`f4520614`) |
| `dom0-fc41/qubes-virtgpu-vm-kernel-7.4.0~rc4^next20261127-5.virtgpulab1.fc41.x86_64.rpm` | `0:7.4.0~rc4^next20261127-5.virtgpulab1.fc41.x86_64` | `f9d92fceab6f98f2...` | Lab key (`f4520614`) |
| `dom0-fc41/xen-4.19.6-7.virtgpulab3.fc41.x86_64.rpm` | `2001:4.19.6-7.virtgpulab3.fc41.x86_64` | `a72ab83271f76f8a...` | Lab key (`f4520614`) |
| `dom0-fc41/xen-debuginfo-4.19.6-7.virtgpulab3.fc41.x86_64.rpm` | `2001:4.19.6-7.virtgpulab3.fc41.x86_64` | `1fd666168d62806f...` | Lab key (`f4520614`) |
| `dom0-fc41/xen-debugsource-4.19.6-7.virtgpulab3.fc41.x86_64.rpm` | `2001:4.19.6-7.virtgpulab3.fc41.x86_64` | `637d114ffea2c3a9...` | Lab key (`f4520614`) |
| `dom0-fc41/xen-devel-4.19.6-7.virtgpulab3.fc41.x86_64.rpm` | `2001:4.19.6-7.virtgpulab3.fc41.x86_64` | `e557e665aa567921...` | Lab key (`f4520614`) |
| `dom0-fc41/xen-doc-4.19.6-7.virtgpulab3.fc41.noarch.rpm` | `2001:4.19.6-7.virtgpulab3.fc41.noarch` | `aa38ce0074c6e50e...` | Lab key (`f4520614`) |
| `dom0-fc41/xen-hypervisor-4.19.6-7.virtgpulab3.fc41.x86_64.rpm` | `2001:4.19.6-7.virtgpulab3.fc41.x86_64` | `5400ebb67527a92a...` | Lab key (`f4520614`) |
| `dom0-fc41/xen-hypervisor-debug-4.19.6-7.virtgpulab3.fc41.x86_64.rpm` | `2001:4.19.6-7.virtgpulab3.fc41.x86_64` | `029b5e578d97ee68...` | Lab key (`f4520614`) |
| `dom0-fc41/xen-libs-4.19.6-7.virtgpulab3.fc41.x86_64.rpm` | `2001:4.19.6-7.virtgpulab3.fc41.x86_64` | `2c822b3bd1b76d08...` | Lab key (`f4520614`) |
| `dom0-fc41/xen-libs-debuginfo-4.19.6-7.virtgpulab3.fc41.x86_64.rpm` | `2001:4.19.6-7.virtgpulab3.fc41.x86_64` | `0961eac0ec26f658...` | Lab key (`f4520614`) |
| `dom0-fc41/xen-licenses-4.19.6-7.virtgpulab3.fc41.x86_64.rpm` | `2001:4.19.6-7.virtgpulab3.fc41.x86_64` | `40595b40c56fd7fa...` | Lab key (`f4520614`) |
| `dom0-fc41/xen-runtime-4.19.6-7.virtgpulab3.fc41.x86_64.rpm` | `2001:4.19.6-7.virtgpulab3.fc41.x86_64` | `d42f6827e0478d79...` | Lab key (`f4520614`) |
| `dom0-fc41/xen-runtime-debuginfo-4.19.6-7.virtgpulab3.fc41.x86_64.rpm` | `2001:4.19.6-7.virtgpulab3.fc41.x86_64` | `93afb217fd7c57c3...` | Lab key (`f4520614`) |
| `vm-fc44/mesa-dri-drivers-26.2.8-1.fc44.gpuvirtio4.x86_64.rpm` | `0:26.2.8-1.fc44.gpuvirtio4.x86_64` | `56c23c1a577f3108...` | Lab key (`f4520614`) |
| `vm-fc44/mesa-dxil-devel-26.2.8-1.fc44.gpuvirtio4.x86_64.rpm` | `0:26.2.8-1.fc44.gpuvirtio4.x86_64` | `63db842f8a27a38f...` | Lab key (`f4520614`) |
| `vm-fc44/mesa-filesystem-26.2.8-1.fc44.gpuvirtio4.x86_64.rpm` | `0:26.2.8-1.fc44.gpuvirtio4.x86_64` | `ddc1e261d3f67b19...` | Lab key (`f4520614`) |
| `vm-fc44/mesa-libEGL-26.2.8-1.fc44.gpuvirtio4.x86_64.rpm` | `0:26.2.8-1.fc44.gpuvirtio4.x86_64` | `2b47766f31dc3a8a...` | Lab key (`f4520614`) |
| `vm-fc44/mesa-libEGL-devel-26.2.8-1.fc44.gpuvirtio4.x86_64.rpm` | `0:26.2.8-1.fc44.gpuvirtio4.x86_64` | `9ca41de0b0c561e2...` | Lab key (`f4520614`) |
| `vm-fc44/mesa-libGL-26.2.8-1.fc44.gpuvirtio4.x86_64.rpm` | `0:26.2.8-1.fc44.gpuvirtio4.x86_64` | `0e5f4da54e12027c...` | Lab key (`f4520614`) |
| `vm-fc44/mesa-libGL-devel-26.2.8-1.fc44.gpuvirtio4.x86_64.rpm` | `0:26.2.8-1.fc44.gpuvirtio4.x86_64` | `31e0e7b888aceba0...` | Lab key (`f4520614`) |
| `vm-fc44/mesa-libOpenCL-26.2.8-1.fc44.gpuvirtio4.x86_64.rpm` | `0:26.2.8-1.fc44.gpuvirtio4.x86_64` | `fe7fd1292a24cc6a...` | Lab key (`f4520614`) |
| `vm-fc44/mesa-libOpenCL-devel-26.2.8-1.fc44.gpuvirtio4.x86_64.rpm` | `0:26.2.8-1.fc44.gpuvirtio4.x86_64` | `8a18974cfe8e7ad6...` | Lab key (`f4520614`) |
| `vm-fc44/mesa-libTeflon-26.2.8-1.fc44.gpuvirtio4.x86_64.rpm` | `0:26.2.8-1.fc44.gpuvirtio4.x86_64` | `4aa2973be26d56de...` | Lab key (`f4520614`) |
| `vm-fc44/mesa-libgbm-26.2.8-1.fc44.gpuvirtio4.x86_64.rpm` | `0:26.2.8-1.fc44.gpuvirtio4.x86_64` | `626d8a24946774f6...` | Lab key (`f4520614`) |
| `vm-fc44/mesa-libgbm-devel-26.2.8-1.fc44.gpuvirtio4.x86_64.rpm` | `0:26.2.8-1.fc44.gpuvirtio4.x86_64` | `24d4bc6dc6bceb71...` | Lab key (`f4520614`) |
| `vm-fc44/mesa-vulkan-drivers-26.2.8-1.fc44.gpuvirtio4.x86_64.rpm` | `0:26.2.8-1.fc44.gpuvirtio4.x86_64` | `fc8ddb12cda319d9...` | Lab key (`f4520614`) |
| `vm-fc44/qubes-gui-agent-wayland-0.0.1-8.allgpu.fc44.x86_64.rpm` | `0:0.0.1-8.allgpu.fc44.x86_64` | `9b7771569c541d6c...` | Lab key (`f4520614`) |
| `fedora-fc44-agent-deps/libei-1.6.0-2.fc44.x86_64.rpm` | `0:1.6.0-2.fc44.x86_64` | `1828917d4ac0ee63...` | Fedora 44 (`6d9f90a6`) |
| `fedora-fc44-agent-deps/libliftoff-0.5.0-5.fc44.x86_64.rpm` | `0:0.5.0-5.fc44.x86_64` | `913d6de1dea3a52c...` | Fedora 44 (`6d9f90a6`) |
| `fedora-fc44-agent-deps/liboeffis-1.6.0-2.fc44.x86_64.rpm` | `0:1.6.0-2.fc44.x86_64` | `be91e5f3f2ac7068...` | Fedora 44 (`6d9f90a6`) |
| `fedora-fc44-agent-deps/libseat-0.9.3-1.fc44.x86_64.rpm` | `0:0.9.3-1.fc44.x86_64` | `b56ed521bf7c2bdb...` | Fedora 44 (`6d9f90a6`) |
| `fedora-fc44-agent-deps/wlroots-0.20.2-1.fc44.x86_64.rpm` | `0:0.20.2-1.fc44.x86_64` | `a4cfdbbe603cb190...` | Fedora 44 (`6d9f90a6`) |
| `fedora-fc44-agent-deps/xcb-util-errors-1.0.1-7.fc44.x86_64.rpm` | `0:1.0.1-7.fc44.x86_64` | `1bbc3b25d5f880fb...` | Fedora 44 (`6d9f90a6`) |
| `fedora-fc44-agent-deps/xorg-x11-server-Xwayland-24.1.15-1.fc44.x86_64.rpm` | `0:24.1.15-1.fc44.x86_64` | `ef0e98daaddbd36f...` | Fedora 44 (`6d9f90a6`) |
