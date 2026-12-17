# NVIDIA GPUs through a dedicated GPU qube with nvdriver (tested once, on a Tesla T4)

**Status: tested once.** On 2026-12-16 this path ran on bare-metal Qubes R4.3.2 with an NVIDIA Tesla T4 ([record](../evidence/nvidia-t4-20261216/README.md#a-dedicated-gpu-qube-with-nvdriver-not-part-of-the-release)). PT1 below is partly met, because `vulkaninfo --summary` does not complete, and the `lsmod` half of PT2 passed. This page describes the second NVIDIA path of the GPU work, what would decide it, and a provenance question to settle first.

## The path

One qube owns the NVIDIA GPU through Qubes' standard PCI passthrough (`qvm-pci`, as Qubes' own documentation for PCI devices describes). Inside that qube, the nvdriver kernel modules (`nvidia_rs.ko`, with its modeset, DRM and peermem modules) take the place of NVIDIA's proprietary kernel module, and NVIDIA's own userspace libraries (Vulkan, OpenGL, CUDA) run on top of them.

nvdriver never runs in dom0. In dom0 the device stays with `pciback`, and no nvdriver or NVIDIA module is installed or loaded. Like every GPU path here, the qube gets the device only by an explicit per-qube choice. This project does not ship nvdriver or NVIDIA's libraries.

## Why this is not a native context

A native context runs the real userspace driver in the qube and forwards its kernel calls to the host. That can't work with this stack, for three reasons:

- NVIDIA's userspace is closed, so no one outside NVIDIA can add the hook that forwarding needs.
- Mesa's open NVK driver has that hook, but it accepts only the nouveau kernel driver and nouveau's `VM_BIND` interface (`drm_fd_is_nouveau()` in Mesa's `src/util/drm_is_nouveau.h`, called from `src/nouveau/vulkan/nvkmd/nouveau/nvkmd_nouveau_pdev.c`).
- nvdriver's DRM node offers NVIDIA's 24 display, memory and fence ioctls, none for channels, address spaces or command submission. Submission goes through NVIDIA's resource manager interface instead; nvdriver's README counts 2,096 of its controls (an inference from that count, not a code reading). Forwarding that would put a large surface into the host, the opposite of the small one that native contexts exist for.

So nvdriver can only serve a qube that owns the whole GPU. The native-context path for NVIDIA GPUs is a separate design for nouveau and NVK.

## Provenance caveat

nvdriver describes itself as a clean-room Rust reimplementation of NVIDIA's 580.178.04 kernel driver, under the MIT license. Its own repository points the other way:

- The top-level `Makefile`'s maintainer check runs against an extraction of NVIDIA's closed 580.178.04 binary.
- Commit messages describe the layout rules of named routines in that binary (commits `5b7fbe92942f916314a0d455be43aa2f06a45313` and `7c7b76092d3f4bbebc4ea477c23049762630e17b`).
- Press reports say that the repository's `AGENTS.md` asks contributors to disassemble each function of that driver before reimplementing it.

A press report cites section 2.2 of NVIDIA's Linux driver license, which forbids reverse engineering the binary. Whether nvdriver counts as clean-room in law is disputed. This project draws no legal conclusion. For Qubes it is a due-diligence question to settle before anyone ships or recommends nvdriver.

Maturity, by the project's own account: version 0.1.0 was tagged on 2026-11-29. Its verification matrix marks only Volta (Tesla V100 and similar) as fully verified on silicon, the RTX 20, 30 and 40 series as partly verified, and Blackwell at 25 to 50 percent. That matrix and its benchmarks are the author's own. The repository changes quickly: more than a dozen commits arrived within about an hour on 2026-12-12.

Everything in this section was read on 2026-12-13 from `github.com/nvdriver/nvdriver` (also served as `QuixiAI/nvdriver`), when its newest commit was `c1121e078279c175d18726fef2dbaa60e727ce1a`. It is a reading of the repository, its README and press reports, not a test.

## What would decide it

| Check | What passes | State |
|---|---|---|
| PT1 | In the GPU qube, the nvdriver modules are loaded, `vulkaninfo` reports the NVIDIA device with a driver ID that is not a Mesa driver, and the Vulkan nonce client renders offscreen with 0 wrong pixels. In dom0, `qvm-pci` lists the device as attached, and its dom0 driver is `pciback`. | partly met on a Tesla T4 (2026-12-16): the modules loaded, and NVIDIA's Vulkan driver (`driverID=4`, 580.178.04) rendered both nonces offscreen with 0 of 32,768 pixels wrong. `vulkaninfo --summary` does not complete (SIGSEGV under Xvfb). The device was attached with `qvm-pci` and hidden from dom0 with `xen-pciback`, but no `qvm-pci` listing was recorded |
| PT2 | In dom0, no nvdriver or NVIDIA module is loaded or installed (`lsmod`, `rpm -qa`), before and after PT1. | `lsmod` half passed (2026-12-16): 0 NVIDIA modules in dom0 before and after. The `rpm -qa` half was not recorded |
| PT3 | The caveat above is in this guide and in the [security ledger](security-compliance.md). | done (documentation) |

PT1 checks offscreen rendering only. How the qube's windows then reach the screen is not covered. On a host with one NVIDIA GPU, PT1 and the nouveau tests need different boots: the GPU is either bound to nouveau in dom0 or assigned to the GPU qube. The test host had eight T4s, so one stayed on nouveau in dom0 while another went to the GPU qube.

## The run of 2026-12-16

The GPU qube ran its own Fedora 44 kernel (`7.3.9-200.fc44`) with nvdriver commit `0e631d9d03485ec314521499e1ba3658e03f1496`, built with rustc 1.100.0. That commit is newer than the one read for the caveat above. NVIDIA's 580.178.04 userspace ran through a mount-namespace launcher that gives NVIDIA's libraries nvdriver's device nodes. `nvidia-smi` listed the T4, and a Vulkan nonce check on NVIDIA's driver passed. dom0 loaded no NVIDIA module before or after. The commands and outputs are in the [record](../evidence/nvidia-t4-20261216/README.md#a-dedicated-gpu-qube-with-nvdriver-not-part-of-the-release).

## What this page does not show

Any GPU but one Tesla T4 (Turing), a working `vulkaninfo`, or how the qube's windows would reach the screen. nvdriver's claims about which GPUs work are its own.
