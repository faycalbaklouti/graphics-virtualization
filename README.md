# Qubes graphics virtualization integration lab

This repository exercises the Qubes project's **opt-in virtio-GPU native context** design. It is not a GPU driver, a dom0 installer, or evidence that stock Qubes R4.3.2 can accelerate a guest. Keep software rendering, a working virtual device, and hardware acceleration as separate results.

| Platform | What actually worked | What that does not establish |
|---|---|---|
| **Qubes 4.3.2 / Xen** | An opted-in disposable's Wayland client [showed two frames on a host compositor through the virtio-GPU device](qa/xen-frame/README.md); [a checker outside the lab](evidence/private-xen-frame-verify.json) matched each 256x128 colour rectangle in all 32768 pixels. [A disposable with the opt-in removed](evidence/private-xen-frame-control.txt) got no device. This needed [a server fix](components/virtgpu-host/0003-keep-guest-memory-mapped.patch): [without it the server unmapped guest buffers it still used](evidence/private-xen-frame-before-0003.txt). [A later run with the final fix](evidence/private-xen-frame-final.txt) gave the server only Weston's socket and the grant device among the dom0 endpoints it probed; the first runs had also let it reach qubesd ([correction](qa/xen-frame/README.md#what-this-does-not-show)). | Weston drew the pixels on the CPU; the guest sent only Wayland requests. No GPU, native context or shared buffer was involved. The backend was started by hand for that guest, not by an automatic lifecycle. |
| **Qubes 4.3.2 / Xen: CI fake backend** | For [Qubes issue 8554](https://github.com/QubesOS/qubes-issues/issues/8554): an opted-in disposable [drew the two-pixel reference image through the virtio-GPU device](qa/xen-frame/README.md#a-frame-drawn-by-host-llvmpipe-through-the-device) with Mesa's `virtio_gpu` driver. dom0's llvmpipe rendered it inside the sandboxed server, built with a [CI-only profile](components/virtgpu-host/README.md#ci-only-virgl-profile-patch-0004), and [a checker outside the lab](evidence/private-xen-virgl-frame-verify.json) matched all 8 bytes. | CPU rendering, not hardware and not native contexts. A virgl context hands the guest's OpenGL stream to the host's OpenGL driver, so this profile is for CI only. One run, started by hand; not wired into Qubes CI. |
| **Xen 4.20 on a real AMD GPU (not Qubes)** | On a rented server with Debian 13 as dom0, a PVH guest [got the virtio-GPU device through Xen](qa/xen-native/README.md), served by the native profile of the Qubes server on the host's AMD Radeon GPU. With [host-visible memory](components/xen-hostmem/README.md) on the device, the "Map" primitive the maintainers asked Xen for, the guest's Mesa drew a frame on that GPU: a checker outside the guest found 0 of 32,768 pixels different and 3 GPU submissions accepted. Without it, the same guest stopped at its first buffer and fell back to software, as the [source record](evidence/native-context-host-visible.txt) predicted. A guest without the device had no GPU. | Not Qubes (`xl` created the guests). The hypervisor, the dom0 privcmd module, libxl and the frontend are lab builds of patches not submitted upstream. No sandbox for the device processes, one integrated GPU, and a test frame rather than an application. |
| **Memory lending, in progress (nested Xen, not Qubes)** | Lending works end to end in [nested Xen inside KVM on the AMD build host](qa/xen-nested/README.md): with the Xen lending series round 2, the [privcmd lending series](components/privcmd-lending/README.md) round 2 in a PV dom0 and libxl round 3, a PVH guest read and wrote memory that dom0 lent to it from memfds. [65,541 guest faults were resolved](qa/xen-nested/evidence/lending/r2-20261209T1150Z/main/lendtrace-report.txt) by lending the frame, a page swapped out while lent came back with the right bytes, 193 revokes kept the XSA-535 order, a destroyed guest and a FAIL reply were handled as designed, and dom0's foreign maps of lent frames were refused. The Linux series are final: [privcmd lending](components/privcmd-lending/README.md) round 3 (KUnit 25 of 25 with test doubles, 19 mutants killed, Gemini review ACCEPT) and [gntdev domain restriction](components/gntdev-restrict/README.md) round 4 (KUnit 17 of 17, 37 mutants killed, only the lane's own Gemini review). Also built and checked offline: [libxl's virtio window for PVH guests](components/xen-pvh-layout/staging/README.md) on Xen staging (477 harness checks and 58 mutants, after two independent reviews), a [Vulkan client whose frames can be checked from outside the guest](qa/vk-nonce-present/README.md), the [guest Mesa with the AMD virtio backend](components/guest-mesa/README.md), signed [Qubes R4.3 guest packages](components/r43-vm-packages/README.md) and [stock dom0 rebuilds](components/r43-dom0-packages/README.md), and an [unattended Qubes R4.3.2 install](qa/qubes-baremetal-install/README.md) for the AMD host. | Nothing has run in Qubes or on bare metal. No GPU memory has been lent, no GPU frame drawn, and no acceptance criterion (S01-S12) has run. [Revoke timing in the nested run misses S07](qa/xen-nested/README.md#revoke-order-and-timing): its bound is 250 ms per callback, the longest took 901.5 ms, and revoking a 64 MiB slot took 0.9 s to 3.10 s; the Xen lane's round 3 is investigating a 30x slowdown between two round-2 builds. privcmd's round-3 changes have not run on Xen. The client ran only in containers; the Qubes install ran in QEMU and has not booted on the hardware. |
| **KVM / crosvm reference only** | [Qubes' device server conveyed two real Wayland frames to host Weston](qa/kvm/README.md); both captures matched 32,768 pixels. A separate virgl run rendered with host llvmpipe. On a rented host with an AMD GPU, [the server's native profile let a guest's AMD driver draw on that GPU](qa/kvm/README.md#track-3-native-contexts-on-a-real-amd-gpu-passes-reference-only): a checker outside the guest compared every pixel the guest read back and found the GPU's accepted submissions in the server log, and the same guest with Fedora's Mesa was refused. | Not a Xen transport test or a reason to enable virgl in Qubes. The native run relied on crosvm's host-visible memory, which the Xen device has only with the [xen-hostmem](components/xen-hostmem/README.md) lab patches, ran without a sandbox, and failed on the host's 6.12 kernel. |

## Run a graphics check without a GPU

From this checkout on a Linux build machine:

```sh
podman build -t qubes-render-check qa/render
podman run --rm --network=none qubes-render-check
```

The program draws a GLES triangle to a two-pixel offscreen framebuffer. Its fragment shader writes red and green to different pixels. It reads both pixels back, compares **all eight RGBA bytes**, and reports the Mesa driver and GL renderer. `--llvmpipe` requires the local software driver. This checks the workload, not a virtual device or a host-side mock native GPU.

To move the rendering into **another process**, run the same image with:

```sh
podman run --rm --network=none qubes-render-check sh ./vtest.sh
```

This uses upstream Mesa's `virpipe` client, virglrenderer's `virgl_test_server` and a server-side llvmpipe context. The renderer must report **both** virgl and llvmpipe before the pixel comparison runs. The private Unix socket and server last only for the test. This is a **non-native CI comparison**: it exercises a virtual graphics command stream, but not a kernel virtqueue, Qubes’ own server, native vendor commands, or Xen. Do not expose vtest to a VM or run it in dom0.

Inside a test guest that **already has a native-context virtio GPU**, build and select its actual render node instead:

```sh
make -C qa/render
qa/render/render-check --native /dev/dri/renderD128
```

This requires the development headers for EGL, GLES, GBM, libdrm, and the Linux virtio GPU UAPI; recent Mesa is the intended guest stack. The native check opens the named DRM render node, checks the kernel driver and guest-advertised capsets, and creates an EGL display from that GBM device. It refuses the wrong node, missing DRM capset, extra legacy capsets, or a reported Mesa software fallback. It is a **guest observation**, not attestation about the physical device on the other side. Do not run the software-control container, which forces software rendering, for the native test.

For a qube deliberately configured with the **cross-domain-only** server, use `qa/render/render-check --cross-domain-info /dev/dri/renderD128`. It requires the `virtio_gpu` render node to offer exactly CROSS_DOMAIN and fetches its capability data through DRM. It does not require a host-visible blob window, create a rendering context or draw pixels; this is a discovery check.

For a qube on the [CI-only virgl server](components/virtgpu-host/README.md#ci-only-virgl-profile-patch-0004), use `qa/render/render-check --virgl /dev/dri/renderD128`. It requires the VIRGL2 capset alone, Mesa's `virtio_gpu` driver and a renderer string naming virgl and llvmpipe, then draws and compares the same eight bytes. The host draws them with llvmpipe: this checks the device path for CI, not a GPU.

## Upstream owns the implementation

- [Qubes roadmap #8552](https://github.com/QubesOS/qubes-issues/issues/8552): native contexts, Wayland buffer sharing, per-qube control, hardening, testing and recovery are separate pieces.
- [Qubes CI issue #8554](https://github.com/QubesOS/qubes-issues/issues/8554) requests a **fake backend** backed by llvmpipe. Running Mesa in a guest or container is not that backend; the [CI-only profile of the Qubes server](components/virtgpu-host/README.md#ci-only-virgl-profile-patch-0004) is.
- [Qubes virtio-GPU server](https://github.com/QubesOS/qubes-virtgpu-host/tree/b81683f9b12d2e6aa3713da060af6aea92660d7b) already integrates rust-vmm, Rutabaga and virglrenderer. Use it instead of reimplementing virtqueues, GPU command parsing or vendor-specific kernel interfaces here.
- [Qubes Xen vhost frontend](https://github.com/QubesOS/xen-vhost-frontend/tree/xenbus) and the Linux virtio GPU driver own the transport. Do not replace grant mappings with unrestricted access to guest RAM.

Measured results and the exact scope of each run are in [`evidence/`](evidence/). Nothing here changes a qube's devices by default.

The [roadmap comparison](docs/roadmap-status.md) separates the requirements covered by live Xen tests from the rendering, buffer-sharing and frontend-lifecycle requirements that are not implemented.

**Server lifecycle:** a qubesd extension [starts each opted-in qube's server while its domain is paused and stops it with the domain](components/gpu-lifecycle/README.md). A [live run](evidence/private-backend-lifecycle.txt) covered an opted-out control, three starts of an opted-in qube with three domain IDs, and a refused native start. The frontend is still started by hand.

**Open blockers**, each tracked where it is documented: a client that renders its own buffer and shares it through the device ([guest-blob](components/guest-blob/STATUS.md)); a frontend that starts as a service and answers the XenBus close handshake ([gpu-lifecycle](components/gpu-lifecycle/README.md#what-this-does-not-show)); native contexts on more GPU hardware under Xen (one AMD integrated GPU drew under Xen 4.20 with lab patches, outside Qubes; the rented Intel server's GPU was switched off in its firmware; NVIDIA has no native context in virglrenderer, with NVIDIA's driver or [nvdriver](https://github.com/QuixiAI/nvdriver) alike, and the server then [offers only CROSS_DOMAIN](docs/security-compliance.md#the-native-profile-on-an-unsupported-gpu)); a guest Mesa built with native-context support ([Fedora 44 and Debian 13 build theirs without it](evidence/guest-mesa-native-context-options.txt); the KVM harness rebuilds Mesa with it); host-visible memory on the Xen device upstream, which every native context needs for its first buffer: the [xen-hostmem](components/xen-hostmem/README.md) patches to Xen, Linux privcmd, libxl and the frontend provide it in the lab but are not submitted (their Xen and privcmd parts, [ported to Qubes R4.3's Xen 4.19.6 and dom0 kernel 6.18.51](components/xen-hostmem/README.md#on-qubes-r43-xen-4196-and-dom0-kernel-61851), pass the map test in a nested Qubes dom0 without a GPU), and without them a native context [stops there](qa/xen-native/README.md), as the [source record](evidence/native-context-host-visible.txt) predicted; the [security requirements still open](docs/security-compliance.md), among them restricting the grant device to one domain, filtering GPU media engines, and filtering Wayland on the host side; defects found by review in upstream rutabaga ([list](docs/security-compliance.md#defects-found-by-review-not-fixed-yet)); and the six strict libvirt gates upstream already fails ([pvh-config](components/pvh-config/README.md)).

## Reproduce the backend build and the Qubes control

```sh
podman build -t qubes-virtgpu-xen components/virtgpu-host
podman run --rm --network=none qubes-virtgpu-xen --help
```

This builds the pinned upstream server with its own `Cargo.lock`, tests, and `--features xen`. A [control-queue compatibility patch](components/virtgpu-host/0001-optional-backend-channel.patch) lets a frontend discover capsets without negotiating a host-memory mapping channel; it does **not** add host-visible memory to Xen. For a cross-domain-only binary, build with `--build-arg PROFILE=cross-domain`: native contexts are compiled out and the runtime needs no virglrenderer library. The default `native` profile builds virglrenderer from source with only the DRM native contexts, without the OpenGL renderer, Venus or video decoding, and the build fails if legacy renderer code reaches the library ([record](evidence/native-only-virglrenderer.txt)); it was built and unit-tested, and its `TRANSPORT=kvm` build ran on a real AMD GPU only in the KVM reference harness. Pass `--build-arg TRANSPORT=kvm` only for a non-Xen build. These are build/test artifacts; neither mode attaches a virtual device on its own.

In a **test dom0**, to repeat the no-device control with a trusted binary built for the disposable template:

```sh
sh qa/qubes/disposable-control default-dvm < render-check
```

The script uses Qubes' existing `qvm-run --dispvm` lifecycle. It inventories virtio device IDs, then runs the shader in the disposable. A GPU on the bus is a failure even if Mesa chose to ignore it. The reference run and teardown are recorded in `evidence/qubes-disposable.txt`.

For a real cross-qube buffer test, see [`qa/xen-buffer`](qa/xen-buffer/README.md). With stock guest kernels, shared-page pixel readback passed and export of the page as a DMA-BUF failed. With this repository's [guest-only kernel](components/guest-kernel/BUILD.md) on the receiving disposable alone, the same export returned a one-page DMA-BUF; nothing imported or displayed it. [The integration notes](docs/xen-integration.md) explain which upstream contracts are still needed for native acceleration.
