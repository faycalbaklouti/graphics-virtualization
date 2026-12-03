# Two-qube graphics buffer check

This fixture checks two different Linux/Xen operations. It does not emulate a GPU. The producer runs the GLES shader from `qa/render` and saves its actual RGBA readback. The consumer receives **only the grant reference** via the test harness. It obtains the pixels from the publisher's page, not via qrexec.

Build the peers for the disposable template's architecture and ABI on a build machine. The render binary needs the dependencies in `qa/render/Containerfile`; the grant peer needs the distribution's Xen development headers and libxengnttab.

```sh
make -C qa/render
cc -O2 -Wall -Wextra -Werror qa/xen-buffer/grant-frame.c -lxengnttab -o grant-frame
```

In a **test dom0**, using trusted, locally reviewed binaries, run:

```sh
bash qa/xen-buffer/qubes-pair default-dvm qa/render/render-check ./grant-frame grant
bash qa/xen-buffer/qubes-pair default-dvm qa/render/render-check ./grant-frame dmabuf
bash qa/xen-buffer/qubes-pair --private-lab-receiver-kernel RELEASE default-dvm qa/render/render-check ./grant-frame dmabuf
```

Both commands create two private, networkless PVH disposables, run the peers as the guest user, and remove the qubes on exit. The harness obtains each domain ID from the Qubes Admin API. Qrexec transports the guest binaries, a grant reference and a completion signal; neither graphics binary runs in dom0. The producer grants a newly allocated page to the designated peer. A writable grant is required for this DMA-BUF export test. Do not point it at an existing AppVM.

- **`grant`** passes when a normal CPU grant mapping in the consumer contains the shader's known red and green pixels.
- **`dmabuf`** requires that same check **and** a successful `xengnttab_dmabuf_exp_from_refs` with a one-page DMA-BUF file descriptor. It does not claim a GPU imported or displayed the buffer. If export fails, the test fails; there is no fallback. The harness then tells the producer to release its page, prints both exit codes and still exits nonzero.

`--private-lab-receiver-kernel RELEASE` is for a private test hypervisor only. It boots **only the consumer** on a `*-virtgpu-guest` kernel that [`qa/qubes/stage-guest-kernel`](../qubes/stage-guest-kernel) has already staged; the producer keeps the default kernel. The harness prints both `uname -r` values and stops unless exactly the consumer runs the named release. It refuses a release that is the default guest kernel. Before it removes a qube it checks that the name still has the UUID it created.

## Measured results

The same `dmabuf` command, the same two guest binaries and the same template in every row:

| Receiving guest's kernel | Grant read | One-page DMA-BUF export | Evidence |
|---|---|---|---|
| Stock `6.18.64-1` (first lab) | 8 of 8 bytes | `EINVAL` | [`evidence/xen-grant.txt`](../../evidence/xen-grant.txt) |
| Stock `6.18.51-1` (private R4.3.2 ISO lab) | 8 of 8 bytes | `EINVAL`, 2 of 2 runs | [`evidence/private-dmabuf-stock-receiver.txt`](../../evidence/private-dmabuf-stock-receiver.txt) |
| `7.4.0-rc4-next-20261127-virtgpu-guest` from [`components/guest-kernel`](../../components/guest-kernel/BUILD.md), consumer only (same private lab) | 8 of 8 bytes | 4096-byte DMA-BUF, 3 of 3 runs | [`evidence/private-dmabuf-guest-kernel-receiver.txt`](../../evidence/private-dmabuf-guest-kernel-receiver.txt) |

All six private-lab runs, the peer's build log and the input hashes are in [`evidence/private-dmabuf-export-receipts.tar.xz`](../../evidence/private-dmabuf-export-receipts.tar.xz). The first three used the harness before a cleanup-order fix; the two text files above come from the committed harness.

**What this does not show.** The exporter was a PVH guest. The Qubes GPU server runs in dom0, which was a PV domain on that lab (`/sys/hypervisor/guest_type` read `PV`), and no dom0 export was tried. Nothing imported, mapped or displayed the DMA-BUF, and no GPU or virtio-GPU device was involved. The source of the difference between the two kernels was not isolated to one commit here.
