# qa/ - test harnesses, one platform each

## OVERVIEW
Harnesses that each prove one narrow fact on one platform; the README next to each states its scope.
Own file: score 8 (53 files, 123 ctags symbols, 27 path references from outside `qa/`); distinct domain: where each test may run and what its pass means.

## WHERE TO LOOK
| Harness | Runs in | A pass means | It does not show |
|---|---|---|---|
| `render/` image (`render-check --llvmpipe`) | Fedora 44 container, `--network=none` | GLES readback matches all 8 RGBA bytes of 2 pixels | any virtual device |
| `render/vtest.sh` | same image | renderer reports virgl and llvmpipe, then the same pixel check | a virtqueue, the Qubes server, Xen |
| `render-check --native NODE` | guest that already has a native-context virtio GPU | right kernel driver, DRM capset without legacy capsets, EGL on that GBM device, no software fallback | the physical GPU |
| `render-check --cross-domain-info NODE` | qube on the cross-domain-only server | node offers exactly CROSS_DOMAIN; caps fetched through DRM | drawing |
| `render-check --cross-domain-hold-blob NODE` | same | creates one guest-memory buffer in a CROSS_DOMAIN context and holds it until stdin ends | anything about the host |
| `render-check --virgl NODE` | guest on the CI-only virgl server (virtgpu-host patch 0004) | node offers exactly VIRGL2; Mesa's `virtio_gpu` driver; renderer names virgl and llvmpipe; same 8-byte draw and readback | a GPU: the host draws with llvmpipe |
| `xen-frame/lab-frame --private-lab SHARE SERVER DVM KERNEL {--hold-only\|--frames C1 C2}` | private test dom0, after `xen-frame/lab-toolstack apply` | a probe with the server's sandbox (minus the vhost socket directory) reaches only Weston's socket and `/dev/xen/gntdev` of its list; server keeps a guest buffer mapped (`--hold-only` exits 3 if not); two guest Wayland surfaces reach a headless Weston through the device; captures printed as base64; full cleanup | GPU rendering or shared buffers: Weston draws the pixels; endpoints outside the probe's list |
| `xen-frame/verify_frames.py LOG C1 C2` | outside the lab | each capture matches its hash and is one 256x128 rectangle of that colour on one other colour | how the pixels were drawn |
| `xen-frame/lab-virgl --private-lab SHARE DVM KERNEL` | private test dom0, after `xen-frame/lab-toolstack apply` | an opted-in disposable draws the 2-pixel image with `render-check --virgl` on the CI server (dom0 llvmpipe), then with its own llvmpipe and `/dev/dri` hidden; both printed as base64; the server opened no DRM device; full cleanup | a GPU, native contexts, an opted-out control (`lab-frame` has one), automatic lifecycle |
| `xen-frame/verify_virgl.py LOG` | outside the lab | device frame from a VIRGL2-only `virtio_gpu` node with a host llvmpipe renderer, CPU frame with `/dev/dri` hidden, both `ff0000ff00ff00ff` | how the server was sandboxed |
| `qubes/disposable-control DVM < render-check` | test dom0 | stock disposable lists no virtio GPU; the shader still renders in software | - |
| `qubes/selection-control DVM SELECTION_SCRIPT` | test dom0 | UUID-bound opt-in rejects copied values | attachment |
| `qubes/guest-inventory present [PROBE] \| absent` | inside a throwaway PVH guest | `present`: exactly one virtio GPU (ID 16) bound to `virtio_gpu` with its render node; with PROBE, `--cross-domain-info` on that node. `absent`: zero virtio GPUs | rendering |
| `qubes/paused-layout --private-lab /run/<dir>` | isolated test dom0 | patched libxl XenStore layout of a paused PVH domain, then full cleanup | guest driver, Qubes opt-in |
| `qubes/stage-guest-kernel --private-lab PARENT RELEASE` | private test dom0 | a checked guest-only bundle is staged, never selected | a boot |
| `qubes/disposable-attachment {--private-lab\|--private-lab-control} ...` | private attachment hypervisor | full: the opted-out control first, then XenStore `virtio,device16`, `grant_usage=1`, both states 4, an event channel, and `guest-inventory present` with the probe; `-control`: only the opted-out guest (no libvirt virtio video model, no XenBus frontend, no virtio GPU) | a frame |
| `qubes/backend-lifecycle --private-lab SHARE DVM KERNEL` | private test dom0, after `xen-frame/lab-toolstack apply` | qubesd with the gpu-lifecycle extension starts a server only for the opted-in qube, before its domain runs; llvmpipe draws the 2-pixel image in that qube with `/dev/dri` hidden (bytes printed as base64); after shutdown and kill no server unit, socket directory or XenStore entry is left; a native start the server cannot provide is refused; full cleanup | drawing; the frontend's own lifecycle |
| `qubes/verify_software_frame.py LOG` | outside the lab | exactly one software frame, after the `/dev/dri` empty line, equal to `ff0000ff00ff00ff` | how the bytes were drawn |
| `xen-buffer/qubes-pair [--private-lab-receiver-kernel RELEASE] DVM RENDER GRANT {grant\|dmabuf}` | test dom0, two new networkless PVH disposables | peer reads the shader pixels through a grant; `dmabuf` also exports a 1-page DMA-BUF; with the option only the consumer boots the staged guest kernel and both `uname -r` values are checked | a GPU import |
| `vk-nonce-present N1 N2 ...` and `vk-nonce-present/src/present_capture.py OUTDIR CLIENT NONCE...` | built for Fedora 44; so far only in containers under Xvfb on the build host: lavapipe through the TEST DOUBLE `radv-identity-shim.so`, or RADV on the host's own AMD GPU (reference only) | each `PRESENTED` frame read back from the window equals the nonce's image, after the magenta sentinel; the capture harness compares capture i with its own i-th nonce; round 2: 26 of 26 verdicts as expected | Xen, Qubes, a virtio GPU, DRI3, a Qubes X server with Composite |
| `qubes-baremetal-install/` (`tools/target-check.sh`, `tools/disk-lock.sh`, `tools/launch-qemu.sh install\|firstboot`, `tools/offline-check.sh`) | the AMD build host as root, with Debian running and the spare NVMe disk selected by serial; the install runs in QEMU/KVM | Qubes R4.3.2 installed unattended from the kickstart, first boot, setup, one reboot and a clean power-off in QEMU; offline check 6 PASS from Debian | a boot on the bare metal, the physical NIC, the provider's boot and serial paths, any graphics test |
| `kvm/run-kvm-smoke.sh [STAGE...]` | local driver; work on `ssh aws` (or `SMOKE_HOST`) with podman and `/dev/kvm`; `MODES=native` and `native-control` also need a host render node bound to `i915` or `amdgpu` | Track 1: the Qubes server carried guest frames to Weston pixel-exact. Track 3 (`native`): through the native profile, the guest's vendor driver drew on the host GPU; `kvm/remote/verify_native.py` checked outside the guest the device, capsets, driver and renderer, every exported readback pixel, and the GPU's accepted submissions in the server log; `native-control`: with Fedora's Mesa both native checks refused the same device | Xen, dmabuf, a sandbox |
| `kvm/tests/harness-negative.sh` | local, fake `ssh` and `podman` | harness control flow (42 checks) | - |
| `xen-native/run.sh WORK RUN_ID native\|control` | a Debian 13 lab host booted into Xen 4.20, as root, with an AMD GPU bound to `amdgpu` in dom0 | records one PVH guest started by `xl`, with (`native`) or without (`control`) the virtio GPU; `native` ends with `kvm/remote/verify_native.py`'s verdict in a `CHECK verify-native` line: PASS only with `SHM_SIZE` set and the xen-hostmem patches in Xen, privcmd, libxl (`XEN_TOOLS`) and the frontend (`FRONTEND`), FAIL without host-visible memory; `traced-native.sh` adds kprobe counts of the privcmd memfd and DMA-BUF paths; `RUNNER status` covers only startup and cleanup | Qubes (no qubesd or opt-in), the Qubes sandbox |

## CONVENTIONS
- Private-lab scripts refuse to run without `--private-lab` (or `--private-lab-control`) and validate arguments first (`/run/*` tool directory, `*-virtgpu-guest` release names).
- Guest binaries arrive as files or on stdin, built by an administrator for the template's ABI; they run only in disposables the harness creates and removes.
- KVM work dirs carry `.qa-kvm-owner` (`qa-kvm-` plus 8 hex digits); image, container and label names derive from it. Both KVM scripts refuse unowned dirs, reused `RUN_ID`s, relative paths, `..` and characters outside `A-Za-z0-9._/-`.
- Verdicts are machine lines: `SMOKE_RESULT key=value` from the guest, `RUNNER mode=... status=0` closing `kvm/evidence/<RUN_ID>/<mode>/summary.txt`. Evidence is written on every exit path.
- Each KVM client draws a different marker colour (`123456`, `c0ffee`) and the host checks the one the guest reported, so a stale frame cannot pass. `kvm/remote/guest/pattern.h` and `kvm/remote/verify_capture.py` define the same image, and `kvm/remote/verify_native.py` builds `pattern.h`'s image from it to compare a native run's exported pixels: change them together.
- `virtio_gpu` registers its DRM device on the virtio-mmio parent, not on the virtio child: `guest-inventory` accepts that parent only when the GPU is its sole virtio child and the character device numbers match sysfs.
- `kvm/remote/` runs only on the build host or in its containers; `kvm/run-kvm-smoke.sh` is the only local entry point. `kvm/remote/guest/init` is the guest's PID 1 and has no `set -e`.

## ANTI-PATTERNS
- Never run `vtest.sh` or `virgl_test_server` in dom0 or expose it to a VM.
- Run `lab-virgl`'s CI server only in a private test dom0: it hands the guest's OpenGL stream to virglrenderer's OpenGL renderer and runs without `MemoryDenyWriteExecute`.
- Never use the software-control image for `--native`. `--native` refuses a software fallback and `dmabuf` mode has none: keep both strict.
- Never point `qubes-pair` at an existing AppVM; it grants a freshly allocated writable page.
- Never execute a guest binary in dom0.
- `qubes-baremetal-install/tools/` write a whole disk: run them only with the target selected by serial and the disk lock held, never against a disk holding md members, and never publish the serial, the raw serial logs or the real kickstart.
- Never run two `run-kvm-smoke.sh` invocations in one work dir at once.
- Run `xen-native/run.sh` only on a lab host booted into Xen for that purpose: it starts the frontend as root and gives the server container the host's render node.
- KVM Track 2 (crosvm `--gpu`, virgl and Venus on llvmpipe) is not the Qubes backend; never cite it for Qubes or native contexts.
- `kvm/evidence/20261203T152252Z-final/` predates the harness review fixes; `crossdomain/reverify-pillow.txt` rechecks its captures. Keep it as captured; a new run gets a new `RUN_ID`.
