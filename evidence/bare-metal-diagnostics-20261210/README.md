# Bare-metal diagnostic runs on the candidate Qubes R4.3.2 - DIAGNOSTIC, NOT EVIDENCE

These are the orchestrator's diagnostic runs of 2026-12-10 on the AMD GPU host, booted into the candidate Qubes R4.3.2 (Xen 4.19.6, dom0 kernel 7.3.7-1.qubes.virtgpulab3, qubes-virtgpu-dom0 0^20261209.2203-1.virtgpulab1, VM kernel 7.4.0-rc4-next-20261127-virtgpu-guest). Each run is labelled DIAGNOSTIC, NOT EVIDENCE, as its own record is. None of them is acceptance evidence for S01-S12: they found what fails, and what to fix before the acceptance runs.

Each run changed only runtime state (runtime drop-ins, which it removed) and left the host in the candidate Qubes. The unit changes they tried are round 5 of [qubes-lending](../../components/qubes-lending/README.md). The Vulkan fixes are in [guest-mesa](../../components/guest-mesa/README.md) and [transport-lending](../../components/transport-lending/README.md). The hang that diag5 found is a known issue of transport-lending and qubes-lending; its fix is under review.

| Run (UTC) | What it showed | What it does not show | Records |
|---|---|---|---|
| diag2, 03:08-03:28 | With runtime drop-ins that let the units' launcher open `/dev/xen/privcmd` and `/dev/xen/hypercall`, the three units of an opted-in qube started. The frontend then failed device setup with `EOPNOTSUPP` (`Operation not supported`); `qvm-start` exited 0 and the qube kept running without a GPU. The dom0 kernel has `# CONFIG_XEN_VIRTIO is not set`. The GPU server logged `Invalid ring_idx value: 10` at start and kept running. | That the failing call is privcmd's ioeventfd ioctl: this run read that from the source, and diag3 confirmed it. No device reached the guest, and nothing was drawn. | [README](diag2-20261210T0308Z/README.md), [`04-start-1.txt`](diag2-20261210T0308Z/records/04-start-1.txt) |
| diag3, 03:34-03:41 | With `--userspace-queue-notify` added to the frontend, device setup succeeded (XenStore state 4 on both ends). In the qube, `virtio_gpu` initialized with one capset (id 6), and `render-check --native` drew its image on the AMD GPU through radeonsi and the virtio-GPU native context, exit 0, reading back `RGBA8: ff0000ff 00ff00ff`: the first native AMD image drawn in a qube. | An independent check of those pixels (the S03 harness does that later), a packaged unit (the flag was a runtime `ExecStart=` override), or any Vulkan or display path. | [README](diag3-20261210T0333Z/README.md), [`03-start.txt`](diag3-20261210T0333Z/records/03-start.txt), [`04-render.txt`](diag3-20261210T0333Z/records/04-render.txt) |
| diag4, 03:54-04:12 | The Vulkan client selected RADV, then failed at `vkCreateSwapchainKHR` with VkResult -5: the GPU server could not export the buffer as a dma-buf (`Operation not permitted`), and Mesa returned `VK_ERROR_MEMORY_MAP_FAILED`. No frame, and no window of the qube in dom0. dom0 has an X session that S04 can use, but it lacks `xwd` and `xwininfo`, and its screensaver was active. | Why the export failed: that was traced from source afterwards. No capture was taken. | [README](diag4-20261210T0353Z/README.md), [`05b-client.txt`](diag4-20261210T0353Z/records/05b-client.txt) |
| diag5, 04:36-06:12 | A dry run of the memory cases S05-S10 with lend-qa ee19d00. The stop rule did not fire. Nothing on the lending path pinned a page, and no borrower, dom0 or hypercall access reached a lent page (provisional verdicts). Two product findings: the candidate Xen is built without `CONFIG_TRACEBUFFER`, so every Xen-trace check failed; and stopping a running qube's frontend hung the qube. Its README lists the harness findings. | Any S05-S10 verdict: every case failed, on the missing Xen trace, on harness bugs or on setup gaps, and lend-qa's verifiers were still being tightened. S10's lender death and XID reuse, and S08's IOMMU part, did not run. | [README](diag5-20261210T0420Z/README.md), [`09-confirm-mask.txt`](diag5-20261210T0420Z/records/09-confirm-mask.txt) |
| vk, 06:29-06:33 | With round 1 of the Vulkan export fix (a patched RADV in the qube and a patched GPU server through a runtime drop-in), the client created its swapchain, opened its 256x128 window and presented both nonces, and the guest got no error response. 4 of 5 verdicts passed: the server still logged 5 failed dma-buf exports. | Which buffers failed: ck3 found that. Pixels were not judged, the run is not S04's capture, and the binaries were diagnostic builds, not packages. | [README](vk-20261210T0629Z/README.md), [`05-live-run.txt`](vk-20261210T0629Z/records/05-live-run.txt), [`08-verdicts.txt`](vk-20261210T0629Z/records/08-verdicts.txt) |
| ck3, 06:51-06:54 | All 5 failed exports were rutabaga's own export at the creation of blobs that the guest can neither map nor share: 128 KiB VRAM objects with `NO_CPU_ACCESS`, `VM_ALWAYS_VALID` and `EXPLICIT_SYNC`, and `blob_flags=0x0`. The server refused no export. The client again presented both nonces and exited 0. | The rutabaga fix that followed (round 2 of the Vulkan export fix): it has not run on a GPU. | [README](vk-ck3-20261210T0651Z/README.md), [`summary.txt`](vk-ck3-20261210T0651Z/records/summary.txt) |

## How the copies were made

The records were copied from the orchestrator's workstation. A copy is unchanged unless a marker line at its top says what was replaced, with the SHA-256 of the original:

- the AMD host's alias, which names its provider, is `<build host>`; the alias of the second build host is `<second build host>`, and `second-build-host` in file names;
- workstation paths are `<workstation backups>`, `<workstation home>` or `<workstation ssh control socket>`;
- in diag2's `04-start-1.txt`, the 22 kernel audit lines, among them the ssh session records with the client's address and the host-key fingerprints, are `[audit line removed]`;
- in ck3's records, the Vulkan conformance version, which looks like an IPv4 address, is `<ipv4-masked>`, as in the 06:29 run's own records.

The render-check binary that diag2 staged (sha256 `71fcf8cbed1e891f04406596f47714286261884343a11f361a5c2c1e5b21658e`) is not published. diag5's per-case archives stay on the second build host; its `dom0/` copies (without files over 2 MB) are in the receipt. `receipt.tar.xz: NOT-IN-RECEIPT.txt` lists what is published here instead, and what is left out.

## Receipt

[`receipt.tar.xz`](receipt.tar.xz) holds every other file of the six runs at its run path: the scripts, the other records and diag5's `dom0/` copies, with the same replacements. It is optional and not needed for review.

```sh
sha256sum -c SHA256SUMS
mkdir receipt && tar -xJf receipt.tar.xz -C receipt
(cd receipt && sha256sum -c ../receipt.SHA256SUMS)
```
