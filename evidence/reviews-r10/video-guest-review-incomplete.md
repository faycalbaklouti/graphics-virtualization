<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

Status: INCOMPLETE. The independent reviewer review stopped on 2026-12-14 at 15:46 UTC with the provider's finish_reason content_filter. Its notes below are kept as found; an independent reviewer review stands in (REVIEW.md).

# Independent Review: workstream (`video-guest` — WP8 Guest `virtio-media` Patches and WP11 Attach Route)

Verdict: PENDING

Independent adversarial review of workstream (`video-guest`) against `<internal-record>` v3.3 (sections 10, 11.2, 12.8, 14.8, 14.11, 14.15–14.17), `<internal-record>` (`R3.3-F1`, `R3.3-F2`, `R3.3-F3`), `<internal-record>`, and `<internal-record>`.

## Scope and checklist status

| Area | Check | Status |
|---|---|---|
| WP8 release contract (`R3.3-F1`, guest half) | Grants end only after host acknowledges release across `STREAMOFF`, `REQBUFS(0)` (including error path), `CLOSE` (answered vs unanswered/reset), and device removal (`virtio_media_remove`) | AUDITED (holds for old-buffer release; `REQBUFS(0)` non-zero host reply gap in F2; empirical check in progress) |
| WP8 host reply and event parsing (KASAN) | Out-of-range sizes, lengths, plane counts, session IDs, buffer indices, and event payloads from host replies/events under KASAN | AUDITED — 4 findings (`VG-F1` to `VG-F4`) identified; live nested-Xen KASAN verification in progress |
| WP8 `R3.3-F3` locking and ioctl invariants | `eventq_work` cancel after `virtio_reset_device`, `events_lock` on session close, `mmap()` locking (`queues_lock` only, `split_page` + `vm_map_pages_zero`), `CREATE_BUFS`/`PREPARE_BUF` rejection | AUDITED (holds for `guest_pages` devices; empirical mutant `RM6` in progress) |
| WP11 frontend device type 48 | Table entry `media` (ID 48, two queues of 1024), 40-byte config space handling, out-of-range config reads, queue size bounds, no memory-lending setup, seccomp/import check | AUDITED (holds; baseline + mutants `RM1`, `RM2` in progress) |
| WP11 libvirt attach route | Opt-in only (`<qubes:video-decode xmlns:qubes="https://qubes-os.org/libvirt/xen/1"/>` matched by URI + local name), no device without opt-in, GPU stays device 0, wrong XML forms refused across all 4 libvirt forms | AUDITED (holds, with documented 2-element libvirt metadata deduplication note; baseline + mutants `RM3`, `RM4` in progress) |
| Section 14.16 & 14.17 checks | `W=1` per commit, `check_ownership.py --diff C`, `guest-unplug` patch-step compatibility, verifier negative controls, J1/N1/U1 records | AUDITED (re-verification in progress) |
| Independent mutation testing | 6 one-site mutants (`RM1`–`RM6`) authored and executed independently across WP11 frontend, WP11 libvirt, and WP8 guest kernel | IN PROGRESS |

## Candidate findings from code audit (empirical verification running)

1. `VG-F1` (MAJOR, `drivers/media/virtio/virtio_media_driver.c:576-651`, `virtio_media_ioctls.c:1637-1660`): `virtio_media_process_dqbuf_event()` does not check that `dqbuf_evt->buffer.index` is currently queued (`V4L2_BUF_FLAG_QUEUED` and not already on `queue->pending_dqbufs`), and copies `dqbuf_evt->buffer` over `dqbuf->buffer` before checking `buffer.length > VIDEO_MAX_PLANES`. A duplicate or unqueued `VIRTIO_MEDIA_EVT_DQBUF` from a faulty or compromised host underflows `queue->queued_bufs` (`0 -> SIZE_MAX`) and double-inserts `dqbuf->list` into `queue->pending_dqbufs` (triggering `CONFIG_LIST_HARDENED` list-add corruption or corrupting `pending_dqbufs` into a self-loop that panics on `LIST_POISON` dereference).
2. `VG-F2` (MAJOR, `drivers/media/virtio/virtio_media_ioctls.c:1032-1122`, WP8 Patch 2): `virtio_media_reqbufs_pages()` does not preserve `b->type` across `virtio_media_send_wr_ioctl(fh, VIDIOC_REQBUFS, b, ...)` or require `b->count == 0` when `REQBUFS(0)` was requested. A host reply that mutates `b->type` from `V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE` (`10`) to `V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE` (`9`) causes `virtio_media_alloc_buffer_pages()` to map `OUTPUT` buffers with `DMA_FROM_DEVICE` (writable Xen grants instead of read-only `DMA_TO_DEVICE` grants) and install them on `session->queues[10]`, mutating `b->type > 14` with `b->count > 32` misdirects `err_release`'s cleanup `REQBUFS(0)`, and returning `b->count > 0` on `REQBUFS(0)` allocates and maps new buffers instead of leaving zero mapped buffers.
3. `VG-F3` (MAJOR, `drivers/media/virtio/virtio_media_ioctls.c:1408-1435, 1525-1563`, host-SHM `!vv->guest_pages` path retained by WP8): `virtio_media_reqbufs()` indexes `session->queues[b->type]` and assigns `queue->allocated_bufs = b->count` using unvalidated host-overwritten `b->type` and `b->count` after allocating `vcalloc(pre_call_count, ...)` (direct KASAN slab-out-of-bounds write on `b->type > 14` and vmalloc-out-of-bounds on `b->count > pre_call_count`), and `virtio_media_create_bufs()` assigns unvalidated `queue->allocated_bufs = b->index + b->count`. (Not reachable on WP11's SHM-less `virtio,device48`, where `vv->guest_pages == true`, but active in the driver code WP8 carries.)
4. `VG-F4` (MINOR, `drivers/media/virtio/virtio_media_ioctls.c:313-317, 405-460`, `scatterlist_builder.c:89-127, 155`): `virtio_media_send_ext_controls_ioctl()` checks `ctrls->count > num_ctrls` before `scatterlist_builder_retrieve_ext_ctrls()` copies `shadow_buf` back into `ctrls` (bypassed when `always_use_shadow_buffer=1`), and the response descriptor loops in `virtio_media_send_buffer_ioctl()` and `virtio_media_send_ext_controls_ioctl()` pass an SG index `i` to `scatterlist_builder_add_descriptor()` (which indexes `builder->descs[desc_index]`), aliasing the second stack page when `sgs[1]` crosses two non-contiguous `VMAP_STACK` pages.

## Six independent one-site mutants

Execution in progress on `<build-host>` (`RM1`, `RM2`) and `<build-host>` (`RM3`–`RM6`).

## Checked and holds

Pending final empirical runs.
