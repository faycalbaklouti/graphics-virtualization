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
```

Both commands create two private, networkless PVH disposables, run the peers as the guest user, and remove the qubes on exit. The harness obtains each domain ID from the Qubes Admin API. Qrexec transports the guest binaries, a grant reference and a completion signal; neither graphics binary runs in dom0. The producer grants a newly allocated page to the designated peer. A writable grant is required for this DMA-BUF export test. Do not point it at an existing AppVM.

- **`grant`** passes when a normal CPU grant mapping in the consumer contains the shader's known red and green pixels.
- **`dmabuf`** requires that same check **and** a successful `xengnttab_dmabuf_exp_from_refs` with a one-page DMA-BUF file descriptor. It does not claim a GPU imported or displayed the buffer. If export fails, the test fails; there is no fallback.

See `evidence/` at the repository root for the measured distinction on the stock Qubes lab.
