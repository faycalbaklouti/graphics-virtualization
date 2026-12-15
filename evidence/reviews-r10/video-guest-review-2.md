<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

# Independent review: workstream, video-guest, round 2

Verdict: PASS-WITH-FINDINGS

Round 2's fixes hold under my injections. With duplicate, stray, reordered, out-of-range and late host events during STREAMOFF, REQBUFS(0), CLOSE and device removal, neither the KASAN kernel nor the Qubes VM config kernel panicked, reported a use-after-free, or ended a buffer grant before the device had released it. The DMA direction follows the queue type, and the frontend rebase onto `ac3dca4` keeps device type 48 and round 6's per-device failure isolation, which I also showed at the nested tier against a round 5 control.

My two findings are test gaps, not defects. The lane's matrix never queues a buffer again after STREAMOFF and never refuses a REQBUFS while old buffers exist. Three of my one-site mutants that break round 2's own rules (n1, n4, n5) pass the lane's own flows and are caught only by my new cases. The notes cover a ring grant that dom0 still maps at removal (host side), one unexplained 17-second event delay on the nested bed, and v13 leftovers.

Reviewer: independent reviewer (OmO `unspecified-high`), independent of the lane and of the first review. Read-only on the lane's trees: every run used my own copies in `R2R = <build-workspace>` on <build-host>.

## Test environment (nested tier)

| Part | What I used |
|---|---|
| Beds | two 12-vCPU, 16 GB KVM beds on <build-host> from my copy of the lane's bed image: Xen 4.19.6, dom0 `7.3.7-1.qubes.virtgpulab3.fc41` (`R2R/logs/30-beds.log`) |
| Guests | 2-vCPU PVH, 768 MB, busybox initramfs with my probe `rev2-probe` (`dd4a65a0`, `-Wall -Wextra -Werror`) |
| Kernel tree | pin `d447dae5d` + the shipped `patches/virtio-media/0001-0010` (`SHA256SUMS` OK): `drivers/media/virtio` and the uapi header are byte-equal to the final head `3e27ea8f`; plus the lane's lab diffs (assertions and log lines only) |
| Kernels | KASAN `base` `e3c2da2c`; Qubes VM config `basep` `27d3f6f7` (`config-base`, `config-qubes`, `config-rust`, `guest.config`, driver built in; all four Qubes files equal upstream qubes-linux-kernel `3510738e`). Both set `LIST_HARDENED`, `DEBUG_LIST`, `BUG_ON_DATA_CORRUPTION`, `PANIC_ON_OOPS`, `INIT_ON_FREE_DEFAULT_ON` |
| Frontend | the lane's round 6 release binary `6683cc8f`; my release build of `8a633819` reproduces it byte for byte |
| Backend | the lane's lab backend with the first review's and the lane's injection patches plus mine (`R2R/scripts/rev2-be.py`): `vhost-device-media-rev2` `9ff904de`, and `-rev2b` `c63abc0f` (adds `latebg`) |

My new injection modes: `late` (the last DQBUF event of each buffer replayed while the device handles STREAMOFF, REQBUFS(0) and CLOSE, `VGR_LATE_N` copies), `latebg` (a backend thread keeps re-sending those events for 1.5 s after the CLOSE), `flood` (8 more copies of each event), `rev` (buffers returned last-in first-out), `ldup` (the previous event sent again before each new one), `rq0s` (REQBUFS(0) accepted while streaming) and `rqtype2` (only the second REQBUFS is answered for the OUTPUT queue). New probe modes: `sos`, `cls`, `typek`, `rq0p`, `rmv` (header of `R2R/scripts/rev2-probe.c`).

## Findings

| ID | Severity | Where | Short |
|---|---|---|---|
| R2-F1 | MINOR | lane's injection matrix | no test queues a buffer again after STREAMOFF; mutants n1 and n4 pass the lane's REL flow |
| R2-F2 | MINOR | lane's injection matrix, claim 2 | "the app keeps its old buffers" has no test; mutant n5 passes TYPEC and TYPEO |

### R2-F1: no test restarts a stream after STREAMOFF

Patch 0010 makes QBUF refuse a buffer that is marked QUEUED or DONE. Since then, STREAMOFF's `__virtio_media_clear_queue()` is what makes buffers queueable again: it unlinks the waiting buffers and zeroes their flags. Every lane flow ends with STREAMOFF, REQBUFS(0) and close, so none depends on that.

Two one-site mutants show the gap. n1 drops the `list_del()` in `__virtio_media_clear_queue()`, and n4 drops the `virtio_media_clear_queue()` call in STREAMOFF. Both pass the lane's REL flow (`dq,relchk` + `cap 4`; runs REL-n1-1 and REL-n4-1). My LSO case kills both: STREAMOFF while both buffers wait to be dequeued, queue both again, stream 4 rounds.

| Kernel | LSO result |
|---|---|
| n1 | after the second STREAMON, DQBUF hits `list_del corruption. prev->next should be ...` and `kernel BUG at lib/list_debug.c:62!` in `virtio_media_dqbuf+0x353`, then a panic (LSO-n1-2) |
| n4 | QUERYBUF shows `flags=0x2004` (DONE) after STREAMOFF, QBUF returns `-EINVAL`, the stream stalls (LSO-n4-2) |
| shipped code | 3 of 3 PASS (2 KASAN, 1 Qubes config), with late events replayed during each STREAMOFF, REQBUFS(0) and CLOSE |

Suggested fix: add LSO to the matrix (`sos` probe mode; the `late` backend mode is optional).

### R2-F2: "the app keeps its old buffers" is untested

Claim 2 says a REQBUFS reply for another queue is refused "and the app keeps its old buffers". The lane's TYPEC (`rqtype` + `rq`) and TYPEO (`outq,rqtypec` + `rqo`) inject the wrong type into the first REQBUFS of a session, when no old buffers exist, so only the refusal is tested.

Mutant n5 turns the refusal into `ret = -EINVAL; goto err_release`: the device is told REQBUFS(0), and the old buffers are unmapped and freed. It still returns `-EINVAL` and passes both lane flows (TYPEC-n5-1, TYPEO-n5-1). My TYPEK case answers a first REQBUFS(2) normally, maps the buffers, writes a pattern into buffer 0, and then has the second REQBUFS(2) answered for the OUTPUT queue. It kills n5 (`QUERYBUF-AFTER rc=-22`, no capture rounds, TYPEK-n5-2). It passes on the shipped code with both kernels: `REQBUFS2 rc=-22 type=1`, `QUERYBUF-AFTER rc=0`, `PATTERN-AFTER bad=0`, then 4 capture rounds through the kept buffers.

Suggested fix: add TYPEK to the matrix (`rqtype2` backend mode, `typek` probe mode).

## Mutants

Seven kernel mutants and one frontend mutant, each a one-site change (diffs in `R2R/logs/10-kbuild.log`; every kernel build names its changed object in `R2R/logs/11-build-*.out`).

| Mutant | One site | My test | Result | Lane's flow on the same kernel |
|---|---|---|---|---|
| n1 | `__virtio_media_clear_queue()`: `list_del(&dqbuf->list)` removed | LSO | killed (R2-F1) | REL passes |
| n2 | `virtio_media_device_close()`: `virtio_media_unmap_session_buffers()` added before the CLOSE | CLS: close with buffers allocated and queued, host read at CLOSE | killed: `ok=1 fail=5` (CLS-n2-2); shipped `ok=6 fail=0` | not run |
| n3 | `virtio_media_device_close()`: session removed without `events_lock` | LCL, LCB: late events during CLOSE | survived 7 of 7 (LCL ×3, LCB ×4); killed 1 of 3 with the lab race widener below: `BUG: KASAN: slab-use-after-free in mutex_lock`, write by `kworker/1:1` in `virtio_media_process_dqbuf_event+0xc1` (LCB-n3w-3) | not run |
| n4 | `virtio_media_streamoff()`: `virtio_media_clear_queue()` removed | LSO | killed (R2-F1) | REL passes |
| n5 | `virtio_media_reqbufs_pages()`: other-queue refusal does `goto err_release` | TYPEK | killed (R2-F2) | TYPEC and TYPEO pass |
| n6 | `virtio_media_alloc_buffer_pages()`: `mem->dir = DMA_BIDIRECTIONAL` | DIR | killed: the device writes OUTPUT pages, `write ok=4 fail=0` (DIR-n6-2) | not run (the lane's mdir is the swapped variant) |
| n7 | `virtio_media_remove()`: `virtio_media_fail()` removed | RMV0: unbind while streaming | killed: `LAB ASSERT` (buffers still mapped), oops, panic (RMV0-n7-2) | not run |
| f1 | frontend: media `num_queues: 2` changed to `1` | lane's unit test | killed: `a_media_device_has_two_queues_and_forty_bytes_of_configuration` fails at `src/mmio.rs:1681` | |

The race widener for n3 is lab only (`R2R/scripts/rev2-labw.py`). In `virtio_media_process_dqbuf_event()` it adds `if (READ_ONCE(session->closed)) mdelay(5);` before the first lock, so the worker holds a closing session's pointer for 5 ms. The shipped code with the same widener stays clean (LCB-basew-1 and -2, no KASAN), because the last close waits for `events_lock`.

My first build of n1 to n7 was stale and is not counted. I created the mutant trees before the base build, so `make` found each mutated source older than the base object that was copied with the build directory, and only relinked. The 9 runs on those kernels passed: LSO-n1-1, CLS-n2-1, LCL-n3-1 to -3, LSO-n4-1, TYPEK-n5-1, DIR-n6-1 and RMV0-n7-1. The rebuild touched each mutated file and staged a kernel only with an `OBJ-DIFF` line.

## Checked and holds

### Host events at the shipped driver

Runs passed per kernel (KASAN `base`, Qubes VM config `basep`); records in `R2R/records/runs-bed{A,B}.tgz`, verdicts in `verdicts-bed{A,B}.txt`.

| Test | Backend modes | Probe | `base` | `basep` | What it shows |
|---|---|---|---|---|---|
| LSO | `dq,late,relchk` | `sos 4` | 2/2 | 1/1 | late events at STREAMOFF refused (9-10 "not queued" on `base`); buffers queue again; every host read at STREAMOFF and REQBUFS(0) succeeds |
| LCL | `dq,late`, 32 or 64 copies at CLOSE | `cls 4` | 2/2 | 2/2 | at most 16 events per burst (the guest posts 16 event buffers); host reads at CLOSE `ok=5-7 fail=0` |
| LCB | `dq,late,latebg` | `cls 4` | 2/2 | 1/1 | up to 306 events after the session's removal, each "cannot find session" |
| LRQ | `dq,late,rq0s,relchk` | `rq0p 4` | 2/2 | 1/1 | REQBUFS(0) while streaming with both buffers waiting returns 0; new buffers stream; reads at REQBUFS(0) succeed |
| FLD | `dq,flood,unq,oob` | `cap 8` | 1/1 | 1/1 | 54 refusals per run (duplicates, a stray buffer, out-of-range index and type); pattern intact |
| DUP, QFL | `dq,dup`, `dq,dup,qflag` (the lane's) | `cap 8` | 3/3 | 4/5 | duplicates refused; one stalled run (note N2) |
| REV | `dq,rev` | `cap 8` | 1/1 | 1/1 | reordered returns handled |
| LDUP | `dq,ldup` | `cap 8` | 1/1 | 1/1 | stale previous events refused or taken as a completion; the app only gets buffers it queued |
| RMV, RMV0 | `dq,flood,unq`; `dq` | `rmv 400` | 3/3 | 3/3 | unbind while the app streams: no KASAN, list, BUG or WARN; `LAB remove done, 0 buffers mapped`; the stream ends with `-EIO`/`-ENODEV`; CLOSE returns 0; no buffer grant alert (one ring alert, note N1) |
| TYPEK | `dq,rqtype2` | `typek 4` | 1/1 | 1/1 | R2-F2 |
| DIR | `outq` | `rqo` | 1/1 | 1/1 | DMA direction, below |
| TYPEO, TYPEC, REL, CLS | the lane's modes, `dq,relchk` | `rqo`, `rq`, `cap 4`, `cls 4` | 4/4 | | as the lane claims |

In total, 41 runs on the shipped code: 40 PASS, and 1 FAIL that is the stall in note N2. Two more runs with the race widener also passed. Across all of them there was no KASAN report, list corruption, kernel BUG, WARN splat, lab assertion or buffer grant alert, and every host-side read during STREAMOFF, REQBUFS(0) and CLOSE succeeded (0 failed reads).

### DMA direction (R-C2)

By code: `virtio_media_reqbufs_pages()` keeps the request's type, refuses a reply for another queue before anything is unmapped, and passes the request's type to QUERYBUF and to `virtio_media_alloc_buffer_pages()`, which sets `mem->dir` from it. At run time, DIR on both kernels: the device reads every page-list entry of both OUTPUT buffers and every write is refused (`base`: `read ok=4 fail=0 write ok=0 fail=4` for each buffer; `basep`: 4 and 2 entries, all reads ok, all writes refused). TYPEO is refused before anything reaches the device, and TYPEK keeps the old buffers. n6 shows that DIR can fail.

### Frontend rebase (WP11 on `ac3dca4`)

| Check | Result | Tier |
|---|---|---|
| `allgpu/video-wp11` | `8a633819`, parent `ac3dca47`; changes only `src/mmio.rs` (+84) and the media line of `src/vhost_user_frontend.rs` (id 48, 2 queues, 1024 entries); `src/main.rs`, `src/frontend.rs`, `src/device.rs`, `src/guest.rs` unchanged | git |
| Tests | 153 pass, 0 build warnings; round 6's isolation tests among them | unit, container |
| Binary | my release build is byte-equal to `6683cc8f`, so J1 and all my nested runs used this tree | container |
| Device 48 | every guest that booted in my runs saw `id=0x0030 driver=virtio-media` | nested |
| Isolation, device 1's backend missing | round 6: the frontend logs `Closed device 34 / 1, whose setup failed`, device 0 stays Connected (4), device 1 Closed (6), and the guest runs 4 capture rounds after a 75 s wait; PASS on `base` (ISO-r6-1) and `basep` (ISO-r6-3) | nested |
| Isolation, device 0's backend missing | round 6: `Closed device 49 / 0, whose setup failed`, device 0 Closed (6), device 1 Connected (4), 4 capture rounds on device 1; PASS on `base` (ISO-r6-4) and `basep` (ISO-r6-5); an earlier attempt, ISO-r6-2, had no result (4 boot stalls) | nested |
| Control: round 5's binary `96d44537` | after the failed setup the frontend exits, the served device stops answering, and the probe never ends; FAIL both ways (ISO-r5-1, ISO-r5-2) | nested |
| Both backends served | both devices Connected, capture works (ISO-both-1) | nested |

Round 6's unit isolation tests make every device a GPU (`BackendPlatform::host_side()` creates `VhostUserDevice::new(socket, 2, 256, exit, 16, "gpu")`), so no unit test mixes device kinds. The nested runs above are the first with device 48 next to a failing device.

### The lane's records and build identity

- `L/records/r2/injection-verdicts.txt` has 75 runs: round 2 passes 42 of 42 (32 KASAN, 10 plain), as claimed. Round 1's 5 passes (CNT, DIR, OOB, REL, RQF) are cases that round 1's code already met, and mq2 survives DUP as the handoff says.
- The `.text` of `virtio_media_ioctls.o`, `virtio_media_driver.o` and `scatterlist_builder.o` from my final-tree KASAN build equals the lane's tested-tree (`02539174`) build: `7dfac425`, `14c300ed`, `3bc114d2`. The kernel-doc fix changed no code.

### By code reading

- The event path holds `queues_lock` from the index check to the list insertion; it takes only a buffer marked QUEUED, checks the planes before the copy, and clears QUEUED after it.
- QBUF checks and marks under `queues_lock` and rolls back only if the buffer is still QUEUED. DQBUF clears DONE under the lock and reads the buffer afterwards; that is safe because no event can take an unmarked buffer and `vlock` serializes the ioctls.
- `virtio_media_install_buffers()` clears the queue for REQBUFS(0) and resets the pending list for REQBUFS(N) before it frees the old array.
- The event worker holds `events_lock` from the session lookup to the end of processing, and the last close removes the session under it. n3 with the widener shows this lock is what prevents the use-after-free.

## Notes outside the asked checks

N1 (host side): a guest-side unbind leaves one ring grant mapped. Each of the 6 removal runs logged `xen:grant_table: WARNING: g.e. 0x8 still in use!` and `LAB grant alert in xen_grant_dma_free` when `del_vqs` freed a ring after the guest's reset. Every buffer was unmapped before that ("0 buffers mapped"). This is the ring alert that J1 allows in F2, now also on a guest-side unbind. Because grant DMA marks the device broken after the alert, binding the driver again fails (`Xen grant DMA data is already created`, bind returns -12). For the frontend or transport lane: once the guest's reset is acknowledged, nothing in dom0 should still map the rings.

N2 (not root-caused): one stalled stream. In DUP-basep-1 the backend sent 4 events at 19:30:39, and the guest handled them 17 s later, after the session was closed ("cannot find session 0" four times), right when the case script typed on the guest console. The STREAMOFF, REQBUFS(0) and CLOSE replies in between did not make them visible, although the frontend reports `VIRTIO_MMIO_INT_VRING` in every InterruptStatus read. It happened in 1 of 4 DUP runs on the Qubes VM config, 0 of 3 on KASAN, and in none of the other streaming runs. The driver's event loop uses the standard `virtqueue_enable_cb()` pattern; the bed logged Xen clocksource watchdog timeouts during that run, and the frontend forwards interrupts from userspace on this bed ("the kernel cannot signal the event channel, forwarding"). The late events were refused, so there is no memory effect. Worth a look by the transport lane if it shows up on bare metal.

N3 (v13 code, not round 2's): an ERROR event makes the worker send a CLOSE while holding `events_lock`, without checking `closed`. The non-guest-page `virtio_media_reqbufs()` frees `queue->buffers` outside `queues_lock`, which device 48 never reaches because it has no shared memory region. `virtio_media_install_buffers()` with a non-zero count resets the pending list but not `queued_bufs`, so a device that accepts REQBUFS(N) over queued buffers leaves poll()'s count high (WP8 code, no memory effect). `virtio_media.h` ends with a blank line (`git am`: "new blank line at EOF", from v13 patch 0001).

## How to re-run

On <build-host>, in `R2R/scripts/`: `01-setup.sh` (copies, tree, config check); `10-kbuild.sh`, then `11-kbuild-mutants.sh` (requires `OBJ-DIFF`) and `12-kbuild-w.sh` (race widener); `20-backend.sh`, `21-backend-b.sh`; `30-beds.sh` (beds and the first matrix); then batches C to H through `46-iso.sh`, `47-restage.sh`, `48-stage-e.sh`, `49-stage-f.sh` and `batch-{c..h}.sh`; `45-collect.sh` judges with `rev2-judge.py` into `R2R/records/`. Frontend: `40-fe.sh`.
