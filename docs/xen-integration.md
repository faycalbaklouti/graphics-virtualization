# What is missing between a Qubes PVH guest and the GPU server?

The maintainer's target is a guest with Linux `virtio_gpu`, a Xen transport that shares only granted pages, and a separate Qubes device server. The server uses rutabaga and Mesa's native drivers. GPU access should be an administrator's choice **for each qube**, not a global setting. A successful shader in llvmpipe and a `qvm-features` value are not device attachment.

## Source pins and boundaries

| Component | Source examined | Contract |
|---|---|---|
| Device server | [`QubesOS/qubes-virtgpu-host` `b81683f9`](https://github.com/QubesOS/qubes-virtgpu-host/tree/b81683f9b12d2e6aa3713da060af6aea92660d7b) | `CROSS_DOMAIN` for desktop communication, `DRM` for native GPU commands. No scanout, legacy 3D, or virtual display monitor. |
| Xen vhost frontend | [`QubesOS/xen-vhost-frontend` `3c14c57b`](https://github.com/QubesOS/xen-vhost-frontend/tree/3c14c57b16212d9c722d40b24cc9ad788ed2be03) | Watches XenStore, publishes the virtio MMIO device, and connects to the backend. Its `src/mmio.rs` returns all ones for the shared-memory length registers: there is **no host-visible window**. |
| Linux PVH guest | [Qubes maintainer development tree `d447dae5`](https://github.com/valpackett/linux-qclaptops/tree/d447dae5dbb4ef57367fc843dbd6a6ac09d78db6) | `drivers/virtio/virtio_mmio_xenbus.c` binds `virtio-mmio`, reads `base` and `size`, allocates an event channel and registers a platform device. This is not what an ordinary unmodified guest kernel does. |
| Buffer export | [rust-vmm guest memory export proposal #181](https://github.com/rust-vmm/rust-vmm/pull/181), [rutabaga #66](https://github.com/magma-gpu/rutabaga_gfx/issues/66) and [#81](https://github.com/magma-gpu/rutabaga_gfx/pull/81) | Exporting **guest-owned** granted pages as a DMA-BUF and importing a **host-owned** GPU buffer into a guest are different operations. One does not implement the other. |

## Do not start the prototype in an ordinary dom0

The Xen frontend and current guest development tree are from different stages of the work. They differ in device naming and interrupt delivery. The published Xen frontend uses kernel `ioeventfd` for queue notifications; the maintainer's [privcmd fix](https://lore.kernel.org/all/20260708082934.16038-1-val@invisiblethingslab.com/) is a prerequisite in configurations affected by the PV dom0 bug. **Do not launch the daemon to test whether dom0 has the bug.** Check package provenance instead. Do not enable foreign-memory mode, hardcode an MMIO base, or give the rendering process a privileged Xen control device as a substitute.

To attach a device, the x86 toolstack must own a nonoverlapping MMIO reservation, both ends must agree on the XenStore device and event transport, and the guest must use grants for virtio DMA. To draw and present native GPU buffers, the two domains must also implement a compatible buffer lifetime and mapping contract. Upstream's [November 2026 protocol proposal](https://lore.kernel.org/all/20261124211931.809982-1-val@invisiblethingslab.com/) changed the naming and negotiation of shareable guest blobs. Treat dated feature drafts as versioned ABIs, not interchangeable numeric flags.

This lab includes an [opt-in socket routing patch](../components/xen-routing/README.md) keyed by domain and device, plus [userspace event and queue forwarding patches](../components/xen-events/README.md). The combined Fedora 41 build passed seven tests using ordinary eventfds; this is not proof that a live guest received interrupts.

On the **private Xen 4.19.5-2 lab**, a side-by-side `xl`/libxenlight build (libxl patch commit `efbf600e`, Xen 4.19.6 + Qubes R4.3 source) created a fresh **paused** PVH domain. The [original trace](../evidence/private-paused-layout.txt) shows both XenStore pointers, `type=virtio,device16`, `transport=mmio`, `grant_usage=1`, and a 4 KiB region starting at `0xfc007000`. The address is an observation, not a value to configure. With no backend daemon, libxl logged an error during removal; the [test](../qa/qubes/paused-layout) separately verified that the domain and its frontend, backend and libxl records were gone. This was an `xl` domain, not a `qvm-start` or an opt-in test. Its guest driver never ran and no graphics commands or pixels were observed.

The [no-device inventory on private Xen](../evidence/private-guest-inventory.txt) and the [software rendering baseline](../evidence/qubes-disposable.txt) are separate from this source analysis. No stock-Qubes installation procedure follows from the source table.

The experimental guest kernel was subsequently booted in a [networkless PVH control with its opt-in removed](../evidence/private-built-kernel-control.txt). Unlike the stock control, it had the same grant and driver configuration intended for the opted-in guest. `qa/qubes/disposable-attachment --private-lab-control` checks that negative case only. The full fixture additionally requires an initialized Xen event channel, matching render node and a CROSS_DOMAIN-only DRM query; passing the control alone does not satisfy those checks.

For native hardware, [`--gpu-device` is not a strict device selector](../components/gpu-selection/README.md) at the source pins examined. The proposed selector patch was withdrawn, and no GPU was provisioned for this lab. A capset listing is not evidence that a particular vendor's hardware rendered a frame.
