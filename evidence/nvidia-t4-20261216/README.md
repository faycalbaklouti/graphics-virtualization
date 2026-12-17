# NVIDIA Tesla T4 on bare-metal Qubes OS R4.3.2, with a plain-Linux reference (2026-12-16)

On bare-metal Qubes OS R4.3.2 with the signed `r10-rc5` packages, an opted-in qube drew OpenGL and Vulkan frames on an NVIDIA Tesla T4 through the `nouveau` native context. A qube without the opt-in got no GPU, the lending cases `S05` to `S08` passed (`S08` on its second attempt), and all 130 malformed commands sent from the qube to dom0's GPU server were refused. A separate qube that owned a second T4 through PCI passthrough ran `nvdriver` with NVIDIA's own userspace and rendered the Vulkan test images correctly, while dom0 loaded no NVIDIA module. A plain-Linux run on another T4, without Xen, checked the same host stack first.

## Where it ran

| Run | Machine | Software | KSM |
|---|---|---|---|
| Bare-metal Qubes R4.3.2 ([`qubes-r432/`](qubes-r432/)) | Amazon EC2 `g4dn.metal`: 8 Tesla T4 (`10de:1eb8`, Turing TU104), 48 CPUs with one thread per core, 2 NUMA nodes, 384 GiB, Intel VT-d. No monitor: the screenshots are root-window captures of dom0's X display `:0` | Qubes R4.3.2 with the signed `r10-rc5` dom0 packages of [`virtgpu-test-r10`](https://github.com/faycalbaklouti/graphics-virtualization/releases/tag/virtgpu-test-r10) (`qubes-virtgpu-test-r10.tar`, SHA-256 `9113b6a46dc71e6bedd60a7d3e3aef3473132d36fe6a9ae96e7ae0453af47920`), without the AMD-only video packages. T4 `0000:18:00.0` on dom0's `nouveau` (GSP-RM 570.144), the other seven T4s hidden with `xen-pciback` | off (`ksm_run=0`) |
| Plain Linux, reference only ([`plain-linux/`](plain-linux/)) | Amazon EC2 `g4dn.xlarge`: 1 Tesla T4 | Fedora 41 (stock kernel `6.17.10-100.fc41`) booted on the release's dom0 kernel `7.3.7-1.qubes.virtgpulab4` with its `libvirglrenderer.so.1.11.0`. No Xen, no Qubes: the guest-side Mesa ran in a Fedora 44 container without `/dev/dri` and reached the GPU only through virglrenderer's `vtest` socket | not recorded |

The Qubes run used `vk-nonce-present` `842468838717916b8853b8d98a32b4870bb956981acd6f493ef06f6cba32ce2c` (`--driver anv|nvk|radv`, `--wayland`, [`qa/vk-nonce-present/`](../../qa/vk-nonce-present/README.md)) and the lending harness [`lend-qa`](../../qa/lend-qa/README.md) Round 10c, both reviewed in [`evidence/reviews-r10/`](../reviews-r10/README.md).

## Bare-metal Qubes R4.3.2: the `nouveau` native context

| Check | Result | Evidence |
|---|---|---|
| Stock baseline | Qubes release 4.3.2 with stock Xen 4.19.5 (`hvm_directio`), VT-d on, T4 `0000:18:00.0` on `nouveau` with GSP-RM 570.144, the other seven T4s on `pciback`, `ksm_run=0`. The host could also boot back to its own Fedora system | [`phaseA-stock/03-baremetal-qubes-stock-baseline.txt`](qubes-r432/phaseA-stock/03-baremetal-qubes-stock-baseline.txt), [`05-fedora-return-proof.txt`](qubes-r432/phaseA-stock/05-fedora-return-proof.txt) |
| Release installed | After the reboot: `uname -r` `7.3.7-1.qubes.virtgpulab4.fc41.x86_64`, Xen 4.19.6 (`xen-hypervisor-4.19.6-7.virtgpulab3`), `qubes-core-dom0-4.3.53-1.virtgpulab3~r10rc4`, `qubes-virtgpu-dom0-0^20261215.1100-1.r10rc5.virtgpulab1`, `qubes-virtgpu-vm-kernel-7.4.0~rc4^next20261127-5.virtgpulab1`, and `/dev/dri/qubes-virtgpu-render -> renderD128` | [`phaseA-stock/04-r10-dom0-install.txt`](qubes-r432/phaseA-stock/04-r10-dom0-install.txt), [`phaseB/05-r10-dom0-boot-verify.txt`](qubes-r432/phaseB/05-r10-dom0-boot-verify.txt) |
| Template | `fedora-44-gpu` got the release's `render-check` (`71fcf8cb...`) and `vk-nonce-present` `84246883...`. Its Mesa step changed nothing; see the limits below | [`06-setup-fedora44-gpu.txt`](qubes-r432/06-setup-fedora44-gpu.txt) |
| Qube without the opt-in | `ctrl-nv`: no `/dev/dri`, no virtio GPU, and no GPU server or frontend unit for it in dom0 | [`01-control-qube.log`](qubes-r432/phaseB/phaseB-direct/01-control-qube.log) |
| Opted-in qube | `gpu-nv` on the guest kernel `7.4.0-rc4-next-20261127-virtgpu-guest`: its GPU server and frontend are active, and it has `card0` and `renderD128` | [`02-gpu-nv-boot.log`](qubes-r432/phaseB/phaseB-direct/02-gpu-nv-boot.log) |
| OpenGL | `render-check --native /dev/dri/renderD128`: capset mask `0x40`, Mesa driver `virtio_gpu`, renderer `zink Vulkan 1.4(Tesla T4 (NVK TU104) (MESA_NVK))`, `RGBA8: ff0000ff 00ff00ff`, and 13 GPU submissions in the server's log | [`03-render-check-native.log`](qubes-r432/phaseB/phaseB-direct/03-render-check-native.log), [`03-render-check-server.log`](qubes-r432/phaseB/phaseB-direct/03-render-check-server.log) |
| Vulkan frames on dom0's screen | `MESA_VK_WSI_DEBUG=sw vk-nonce-present --driver nvk 11223344 55667788`: `DRIVER id=24 name="NVK" info="Mesa 26.2.8"`, both nonces presented. dom0 root-window captures cut to the window have 0 of 32,768 pixels wrong for each nonce, and the two frames differ in 32,768 of 32,768. The server's log has 50 GPU submissions | [`04-vk-nonce-present.log`](qubes-r432/phaseB/phaseB-direct/04-vk-nonce-present.log), [`04-vk-nonce-server.log`](qubes-r432/phaseB/phaseB-direct/04-vk-nonce-server.log), the screenshots below |
| Guest memory | `vk-nvk-probe`: one heap of 1,024 MiB host memory and no VRAM heap. A GPU copy through the device-only memory type and a `vkCmdFillBuffer` both have 0 of 32,768 words wrong | [`05-vk-nvk-probe.log`](qubes-r432/phaseB/phaseB-direct/05-vk-nvk-probe.log) |
| Video refused | `vainfo` exits 3 ("resource allocation failed") in all three variants, and Vulkan lists 0 video queues | [`06-vainfo-refused.log`](qubes-r432/phaseB/phaseB-direct/06-vainfo-refused.log), [`05-vk-nvk-probe.log`](qubes-r432/phaseB/phaseB-direct/05-vk-nvk-probe.log) |
| Malformed commands | [`guest-nctx-fuzz`](qubes-r432/sources/guest-nctx-fuzz.c), run in the qube against dom0's GPU server: 130 of 130 refused. The server keeps its PID (`9850`), renders `ff0000ff00ff00ff` afterwards, and dom0's kernel logs 0 new lines | [`07-malformed-fuzz.log`](qubes-r432/phaseB/phaseB-direct/07-malformed-fuzz.log) |
| Lending `S05` | PASS: 12 checks pass. `move-distinct-nodes` is not applicable, because dom0 had only NUMA node 0 online | [`08-lendqa-s05-s08.log`](qubes-r432/phaseB/lendqa/08-lendqa-s05-s08.log), [`...-S05.tar.gz`](qubes-r432/phaseB/lendqa/lendqa-tars/nv-c3-bm-20261216T224649Z-S05.tar.gz) |
| Lending `S06` | PASS: 14 of 14, with a `nouveau` buffer moved out by TTM swap-out and its host-visible memory kept in RAM | [`08-lendqa-s05-s08.log`](qubes-r432/phaseB/lendqa/08-lendqa-s05-s08.log), [`...-S06.tar.gz`](qubes-r432/phaseB/lendqa/lendqa-tars/nv-c3-bm-20261216T224649Z-S06.tar.gz) |
| Lending `S07` | PASS: 24 of 24, including `sweep-bound` | [`08-lendqa-s05-s08.log`](qubes-r432/phaseB/lendqa/08-lendqa-s05-s08.log), [`...-S07.tar.gz`](qubes-r432/phaseB/lendqa/lendqa-tars/nv-c3-bm-20261216T224649Z-S07.tar.gz) |
| Lending `S08` | The first attempt failed 6 of 19 checks: both 2 MiB RAM control cells exited with status 1 in the borrower. The rerun passed 19 of 19 | first: [`08-lendqa-s05-s08.log`](qubes-r432/phaseB/lendqa/08-lendqa-s05-s08.log); rerun: [`08b-lendqa-s08.log`](qubes-r432/phaseB/lendqa/08b-lendqa-s08.log), [`...-S08.tar.gz`](qubes-r432/phaseB/lendqa/lendqa-tars/nv-c3-bm-20261216T224649Z-S08.tar.gz) |
| Final harness | The run used Round 10c at `b603fbf9`. Under the accepted head `e9e5f398`, `S05`, `S06` and `S08` pass again. Its only runtime change is `lendqa/cases/s06.py`, and `s07.py` is the same blob in both | [`r10c-final-verify.txt`](qubes-r432/r10c-final-verify.txt) |

The four lending records are the harness's raw records, with each case's `private/` observations, so that `lend-qa` can judge them again. The run's context file is [`context.nvidia.json`](qubes-r432/phaseB/lendqa/context.nvidia.json).

![Full-screen dom0 capture: the gpu-nv qube's Vulkan window showing nonce 11223344](qubes-r432/phaseB/phaseB-direct/nv-nonce-11223344-fullscreen.png)

![Full-screen dom0 capture: the gpu-nv qube's Vulkan window showing nonce 55667788](qubes-r432/phaseB/phaseB-direct/nv-nonce-55667788-fullscreen.png)

Both PNGs are full 1920x1080 captures of dom0's `:0` root window, with no metadata chunks.

## A dedicated GPU qube with `nvdriver` (not part of the release)

This is the second NVIDIA path described in [`docs/nvidia-passthrough-qube.md`](../../docs/nvidia-passthrough-qube.md). The project does not ship `nvdriver` or NVIDIA's libraries, and the provenance question on that page is unchanged.

| Check | Result | Evidence |
|---|---|---|
| dom0 | 0 `nvidia` modules loaded, before and after | [`dom0-lsmod-before.txt`](qubes-r432/phaseC/dom0-lsmod-before.txt), [`dom0-lsmod-after.txt`](qubes-r432/phaseC/dom0-lsmod-after.txt) |
| GPU qube | `nv-passthrough`, without the virtio GPU opt-in, on its own Fedora 44 kernel `7.3.9-200.fc44`, with T4 #2 attached through `qvm-pci`; it sees the T4 at `0000:00:05.0` | [`02c-install-kdevel-and-boot.txt`](qubes-r432/phaseC/02c-install-kdevel-and-boot.txt), [`04-nvdriver-final-capture.txt`](qubes-r432/phaseC/04-nvdriver-final-capture.txt) |
| `nvdriver` | Commit `0e631d9d03485ec314521499e1ba3658e03f1496`, built with rustc 1.100.0. `nvidia_rs`, `nvidia_rs_modeset` and `nvidia_rs_drm` load, GSP-RM comes up after 460 ms, and the BAR1 check passes | [`03-nvdriver-build-load-vulkan.txt`](qubes-r432/phaseC/03-nvdriver-build-load-vulkan.txt), [`nvdriver-build.log`](qubes-r432/phaseC/nvdriver-build.log), [`nv-passthrough-lsmod.txt`](qubes-r432/phaseC/nv-passthrough-lsmod.txt), [`nv-passthrough-dmesg.txt`](qubes-r432/phaseC/nv-passthrough-dmesg.txt) |
| NVIDIA userspace | Run through a mount-namespace launcher that gives NVIDIA's libraries `nvdriver`'s device nodes. `nvidia-smi` 580.178.04 lists the Tesla T4 with 15,360 MiB. [`nv-vk-verify`](qubes-r432/sources/nv-vk-verify.c), on NVIDIA's 580.178.04 Vulkan driver (`driverID=4`), draws both nonces with 0 of 32,768 pixels wrong | [`04-nvdriver-final-capture.txt`](qubes-r432/phaseC/04-nvdriver-final-capture.txt) |
| `vulkaninfo --summary` | Does not complete. Without a display it stops after its DISPLAY warning; under Xvfb it exits with status 139 (SIGSEGV) | [`04-nvdriver-final-capture.txt`](qubes-r432/phaseC/04-nvdriver-final-capture.txt), [`05-vulkaninfo-xvfb.txt`](qubes-r432/phaseC/05-vulkaninfo-xvfb.txt) |

## Plain Linux on one T4 (reference only)

| Check | Result | Evidence |
|---|---|---|
| Release and GPU | `qubes-virtgpu-test-r10.tar` SHA-256 `9113b6a4...` matches; T4 at `00:1e.0` (`10de:1eb8`) | [`logs/01-hw-and-bundle.log`](plain-linux/logs/01-hw-and-bundle.log) |
| Kernel | Booted `7.3.7-1.qubes.virtgpulab4.fc41.x86_64` with `nouveau` bound to the T4 and `/dev/dri/qubes-virtgpu-render -> renderD128` | [`logs/03-post-reboot.log`](plain-linux/logs/03-post-reboot.log), [`logs/03-dmesg-full.log`](plain-linux/logs/03-dmesg-full.log) |
| Patched `nouveau` interface | `t4-kernel-test`: 30 of 30 checks. Among them: `nouveau 1.4.3`, the hardening parameter reads `0x51554231`, export of a `NO_SHARE` buffer is refused, and only the 7 uncompressed memory kinds are accepted (249 others refused) | [`logs/04-kernel-and-libvr-test.log`](plain-linux/logs/04-kernel-and-libvr-test.log), [`sources/t4-kernel-test.c`](plain-linux/sources/t4-kernel-test.c) |
| OpenGL through `vtest` | Zink on NVK in a container without `/dev/dri`: `RGBA8: ff0000ff 00ff00ff`, the 256x128 pattern with 0 of 32,768 wrong, and 8 accepted non-empty submissions | [`logs/07-gl-zink-nvk.log`](plain-linux/logs/07-gl-zink-nvk.log), [`vtest-server-logs/07-gl-server.log`](plain-linux/vtest-server-logs/07-gl-server.log) |
| Vulkan memory | One heap of 1,024 MiB host memory; GPU copy and fill with 0 of 32,768 words wrong | [`logs/08-vk-nvk-probe.log`](plain-linux/logs/08-vk-nvk-probe.log) |
| Vulkan frames | `vk-nonce-present --driver nvk` under Xvfb: 2 of 2 frames match, 0 of 32,768 pixels differ for each nonce | [`logs/09-vk-nonce-present.log`](plain-linux/logs/09-vk-nonce-present.log) |
| Video refused | 0 video queues; `vainfo` exits 1 | [`logs/10-vainfo.log`](plain-linux/logs/10-vainfo.log) |
| Malformed commands | `t4-nctx-fuzz`: 117 of 117 refused. The `vtest` server survives a malformed client and renders pixel-exact for the next one, and the kernel logs nothing new | [`logs/11-malformed-fuzz.log`](plain-linux/logs/11-malformed-fuzz.log), [`logs/11-dmesg-after-fuzz.log`](plain-linux/logs/11-dmesg-after-fuzz.log), [`vtest-server-logs/11-post-fuzz-server.log`](plain-linux/vtest-server-logs/11-post-fuzz-server.log) |

## What this does not show

- Any NVIDIA GPU but one Tesla T4 model (Turing TU104), in one cloud server type with no monitor.
- Xen or Qubes in the plain-Linux run: there the guest-side Mesa reached the GPU through virglrenderer's `vtest` socket, not through a virtual device.
- The rest of the acceptance suite on NVIDIA. The harness ran `S05` to `S08`; `S01` to `S04` and `S09` to `S12` did not run as harness cases (the OpenGL and Vulkan checks above ran directly), nor did the Wayland GUI agent, GPU hang blame, guest GPU unplug or the video service, which is AMD only.
- VRAM for guests: memory lending gives the qube host memory only, a single 1 GiB heap.
- Why the first `S08` attempt failed. Both of its 2 MiB RAM control cells exited with status 1 in the borrower; the rerun on the same host passed.
- A record of the template's Mesa install. [`06-setup-fedora44-gpu.txt`](qubes-r432/06-setup-fedora44-gpu.txt) ends with Fedora's Mesa 26.1.8: its install step found that version present and did nothing. Every later guest result reports Mesa 26.2.8 and drives NVK through the virtio native context, which only this release's Mesa build (`26.2.8-1.fc44.gpuvirtio4`) provides here, but the step that installed it is not in these records.
- Anything about `nvdriver` beyond the checks above: `vulkaninfo` does not complete, and how the qube's windows would reach the screen was not tested.

## Records and their provenance

`plain-linux/` and `qubes-r432/` each have a `SHA256SUMS`. All files are copies of the runs' archived records, which passed their own checksum checks (31 of 31 and 63 of 63) before this selection was made.

This publication replaced one value: the plain-Linux instance's network MAC address.

| File | Replaced | SHA-256 as recorded | SHA-256 here |
|---|---|---|---|
| `plain-linux/logs/03-dmesg-full.log` | 1 MAC address, as `<mac>` | `76b30fb80fc428b8894379c1ee76715dfa7db4adf4e8fb867b277c03d47217c1` | `227c75ab884d981985e8f9d53b4aa85a690c0918e1caec870957f977204944f2` |
| `plain-linux/logs/03-post-reboot.log` | 2 MAC addresses, as `<mac>` | `0acd1dfc526c695094180c06b4e71a1a2f79c6e9095da18d123fb552908bfddb` | `ce16fd298abf7e55e3fd3969f9980c2863e0097ffd11776d32daffdcb71d29d0` |

The bare-metal run replaced addresses itself before archiving, so these files already carry placeholders: `<ipv4>` 299 times in `phaseA-stock/bm-qubes-stock-console.txt` and `<redacted>` 650 times in `phaseC/dom0-dmesg-final.txt` (both mostly the address fields of sshd audit records), and `<mac>` once each in `phaseA-stock/03-baremetal-qubes-stock-baseline.txt` and `phaseB/05-r10-dom0-boot-verify.txt`. Its address filter also caught libvirt's version number, so `phaseA-stock/04-r10-dom0-install.txt` (50 times) and `phaseB/05-r10-dom0-boot-verify.txt` (once) show libvirt `10.5.0-3` as `<priv-ipv4>-3`.

Not published: the bare-metal host's inventory, its install-image check and the serial logs of its installer and console (they describe the cloud machine), the raw `xwd` root-window dumps, the prebuilt probe binaries, the plain-Linux `.ppm` captures (their SHA-256 values are in `logs/09-vk-nonce-present.log`), and the runs' own scripts and notes. The withheld bare-metal records:

| Record | SHA-256 |
|---|---|
| `phaseA-preboot/c3-records/01-host-inventory.txt` | `bcecedd324e8cf1f1ffd2f0ad6ef22c98ed13681c71a424cdb91ec5a0bccca8d` |
| `phaseA-preboot/c3-records/02-iso-verify.txt` | `d9aff85cdd6f91450b12b9b69035910d03f8f48543c06765118e0805fbd68c0f` |
| `phaseA-preboot/serial-console-login-proof.txt` | `a363267a498a3b90460784ae95e42c8effff401fd8e5b2d68a7a0c2247c1da14` |
| `phaseA-preboot/c3-qubes/logs/serial-install.log` | `0e34ccff3da533e19cfb44d4525c189c6b8216dff9f42e0ca4b5f7ba207fb4f5` |
| `phaseA-preboot/c3-qubes/logs/serial-firstboot.log` | `29cf715523aeb958ae29f4c5a18697d7197aaf6d0022f96bca89deb1e8f50f16` |

To judge a lending record again from this checkout (here `S06`; `verify` writes its reports into the record, so work on a copy):

```sh
mkdir -p /tmp/nv-s06
tar -xzf evidence/nvidia-t4-20261216/qubes-r432/phaseB/lendqa/lendqa-tars/nv-c3-bm-20261216T224649Z-S06.tar.gz -C /tmp/nv-s06
cd qa/lend-qa && LEND_QA_SALT_FILE=/tmp/nv-s06/S06.salt ./lend-qa S06 verify /tmp/nv-s06/S06
```

The last line it prints is `VERDICT S06 PASS failed=-`.
