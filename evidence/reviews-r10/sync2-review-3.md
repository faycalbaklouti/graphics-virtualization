<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

Verdict: PASS

Ports `0020` to `0023` (`06de268..51831b3` on `QubesOS/qubes-vhost-frontend` `890f0694`, tree `6adc9833c98eb32dd97f338a5a24aa6ceb1e99c9`) close all four findings `R2-F1` to `R2-F4` from `REVIEW-2.md` without altering round 2's memory-lending reset sequence.

In an isolated scratch replay on `<build-host>` (`boot_id` `b09c74d7-8e85-44e6-8f77-eae7f8c6831a`) under `<build-workspace>` (`R` below), all 23 frontend patches and 8 `rust-vmm-xen` patches apply cleanly with `git am` to exact branch trees (`6adc9833c98eb32dd97f338a5a24aa6ceb1e99c9` and `5f49694236bc6df5d1114e578d16d2e8cb79cf74`), all 116 frontend unit tests and 6 `rust-vmm-xen` tests pass offline on Fedora 41 `rustc 1.91.1`, `cargo fmt --check` is clean, `clippy` adds zero warnings beyond upstream's 3 retained baseline warnings, all 3 new/extended `mmio` tests fail on their parent commits without their fixes, 6 independent custom mutants (`rev3-m1` to `rev3-m6`, distinct from `sync2`'s 38 mutants) are killed by named tests, and two multi-state/multi-path adversarial probes pass. `<build-workspace>` (`L` below) remained untouched throughout (`fe_dirty=0`, `rvx_dirty=0`, `31/31` patch SHA-256 checksums intact).

---

## Findings

None. Zero runtime, ordering, or specification defects were found in `0020` to `0023`.

Two non-blocking unit-test coverage observations are worth folding in if `0021` and `0022` are squashed into `0016` and `0018` before upstream submission (production code already handles both cases properly, as verified by `rev3_probe_reset_paths_grants_and_lending_order` and `rev3_probe_missing_queues_inert_in_every_state` in `R/logs/06-adversarial-probes.txt`):

1. In `mmio::tests::a_reset_that_the_backend_fails_fails_the_device` (`src/mmio.rs:1397-1425`), all three loop iterations negotiate `RESET_DEVICE` and `FakeGpu` closes the socket when refusing `SET_VRING_ENABLE 0` or `GET_VRING_BASE`. Mutating `VhostUserDevice::stop_rings()` (`src/vhost_user_frontend.rs:780`) to drop `stopped` (`let _ = stopped; Ok(())`) survives the 116-test suite because `backend.reset_device()` subsequently fails with `EPIPE` on the closed socket (`FULL_SUITE_STOP_RINGS_SWALLOW rc=0` in `R/logs/06-adversarial-probes.txt`). Adding `assert_eq!(gpu.names().contains(&"RESET_DEVICE"), request == "RESET_DEVICE");` inside that loop (or running a `GET_VRING_BASE` refusal without `RESET_DEVICE` offered) kills that mutant as well.
2. In `mmio::tests::a_queue_that_the_device_does_not_have_reads_0_and_takes_no_write` (`src/mmio.rs:1139-1208`), `QueueSel = 2` is exercised after `FEATURES_OK` and after `DRIVER_OK`, not before `FEATURES_OK`. Production code in `write_queue_ready` (`src/mmio.rs:560-573`) checks `let Some(vq) = self.vq.get_mut(sel as usize) else { return Ok(()); };` ahead of `if !features_ok { self.fail(dev); }`, so missing-queue writes before `FEATURES_OK` are inert, while moving `if ready && !features_ok` ahead of `self.vq.get_mut` survives the current 116-test suite (`FULL_SUITE_PRE_FEATURES_OK_MISSING_Q rc=0` in `R/logs/06-adversarial-probes.txt`).

---

## Checked and holds

### 1. R2-F1 closed: grants are unmapped on every reset path (`0020` `06de268`)

- Audited frontend grant mappings (`XenMmio.regions: Vec<GuestRegion>`):
  - `XenMmio::activate_device()` (`src/mmio.rs:668-693`) drains `self.regions` via `self.mem()` (`line 686`) and passes `mem` by value to `VhostUserDevice::activate()` (`src/vhost_user_frontend.rs:677-750`), which drops `mem` (`MmapXenGrant::drop()`) before returning.
  - Partial activation failures before `self.mem()` clear `self.regions` in `XenMmio::write_status()` (`src/mmio.rs:536`), and `XenMmio::reset()` (`src/mmio.rs:656`) clears `self.regions` unconditionally even when `backend_reset` returns an error.
- Audited backend `SET_MEM_TABLE` grant mappings across all reset and failure paths:
  - `VhostUserDevice::negotiate_features()` (`src/vhost_user_frontend.rs:417-421`) now always requests `VhostUserProtocolFeatures::RESET_DEVICE`, while `XenMmio::negotiate_features()` (`src/mmio.rs:590, 600`) still requires `acked.contains(lending_features())` when `dev.lending().is_some()` (mutant `m07` remains killed).
  - For every backend offering `RESET_DEVICE` (including `qubes-virtgpu-host` in `native`, `cross-domain`, and `ci-virgl` modes, with or without `shm_base`/`shm_size`), `VhostUserDevice::reset_device()` (`src/vhost_user_frontend.rs:786-795`) sends `RESET_DEVICE` and awaits `REPLY_ACK` (`vhost-0.18.1` `src/vhost_user/frontend.rs:481-487`) on active resets, `DEVICE_NEEDS_RESET` recovery resets, and post-`FEATURES_OK` resets, triggering `vhost-user-backend` (`server-vhost` `0005`) and `qubes-virtgpu-host` (`server` `0024`) to drop `atomic_mem`, `mappings`, and `inner.mem`.
  - When any request during `activate()` (after `SET_MEM_TABLE`) or during `reset()` (`0021`) fails or hits `REPLY_DEADLINE`, `XenMmio` returns `Err(Error::VhostUser(_))`, `XenGuest::io_event()` signals `dead_evt`, and `XenFrontend::device_died()` runs `XenDevice::exit()` and drops `VhostUserDevice` (closing both `sock_fd` and `Deadlines`'s duplicated `connection` fd after joining `worker` and `watcher`), so the backend receives socket EOF and unmaps its grants.
  - Scope note: as `06de268` documents and tests, non-lending devices still permit upstream `vhost-device-*` backends that do not offer `RESET_DEVICE` (`vhost-user-backend::reset_owner` in `rust-vmm/vhost` does not drop `atomic_mem`); those legacy backends release `SET_MEM_TABLE` mappings only upon receiving a new `SET_MEM_TABLE` or closing the connection.
- Independent verification (`R/logs/05-verify-and-mutants.txt`):
  - Before-fix failure: splicing `a_reset_resets_the_backend_whenever_it_can_also_without_lending` onto parent `996d8f6` fails (`rc=101`).
  - Killed custom mutant `rev3-m1-f1-reset-only-with-backend-req` (`src/vhost_user_frontend.rs:787`, gating `self.fe.reset_device()` on `self.backend_req.is_some()` so lending resets still send `RESET_DEVICE` while non-lending resets skip it; diff `1/1`, `control_ok=True`): `KILLED by mmio::tests::a_reset_resets_the_backend_whenever_it_can_also_without_lending` while `a_reset_takes_everything_back_and_the_device_works_again_on_the_same_connection` passed.

### 2. R2-F2 closed: a failed reset ends the device (`0021` `4e5b364`)

- Verified end-to-end error propagation and teardown:
  - `XenMmio::io_write` (`src/mmio.rs:447`) propagates `0 => self.reset(dev)?`.
  - `XenMmio::reset` (`src/mmio.rs:629-658`) runs `lending.refuse()`, `backend.stop_rings()`, `lending.stop()`, and `let backend_reset = stopped.and_then(|()| backend.reset_device());`, clears `self.vq`, all MMIO selector/feature/interrupt registers, and `self.regions`, and returns `backend_reset.map_err(Error::VhostUser)`.
  - Returning `Err(Error::VhostUser(_))` reaches the exact same kernel `eventfd` as writing `VhostUserDevice.exit_evt` (`exit_evt` is `dead_evt.try_clone()?` at `src/device.rs:166`): `XenGuest::io_event()` (`src/guest.rs:228-233`) writes `1` to `dev.dead_evt` while `serve()` (`src/guest.rs:36-60`) still marks the guest vCPU's `ioreq` `STATE_IORESP_READY` and notifies its event channel so the vCPU never hangs.
  - `"guest <domid>"` then wakes on `dead_evt` and `on_death` (`src/main.rs:312-322`) spawns `"frontend <domid> - <dev_id> died"` to run `XenFrontend::device_died()` (`src/frontend.rs:292-320`): `XenDevice::exit()` detaches the device without re-sending ring stop requests (`self.queue_indexes` was already drained by `drain(..)` in `reset_vhost_user()`), transitions XenBus `Connected -> Closed`, and forgets the device (stopping guest serving if it was the last device).
  - Verified in `src/fake_vu.rs:185-188, 249-250` that `FakeGpu` now consults `self.answer(...)` in `reset_device` and `get_vring_base`, and `a_reset_that_the_backend_fails_fails_the_device` asserts `gpu.names().contains(&request)` for all three refused requests (`SET_VRING_ENABLE 0`, `GET_VRING_BASE`, `RESET_DEVICE`).
- Independent verification (`R/logs/05-verify-and-mutants.txt` and `R/logs/06-adversarial-probes.txt`):
  - Before-fix failure: splicing `0021`'s test and `fake_vu.rs` onto parent `06de268` fails (`rc=101`).
  - Executable probe `rev3_probe_reset_paths_grants_and_lending_order`: tested all 5 failed-reset combinations (`SET_VRING_ENABLE 0`, `GET_VRING_BASE`, and `RESET_DEVICE` with `RESET_DEVICE` negotiated, plus `SET_VRING_ENABLE 0` and `GET_VRING_BASE` without `RESET_DEVICE` negotiated) through `serve()` + `Error::VhostUser` -> `dead_evt`; all 5 answered `STATE_IORESP_READY`, signalled `dead_evt`, reset `status` to `0`, and left `mapped_grants() == 0`.
  - Killed custom mutant `rev3-m2-f2-swallow-reset-device-err` (`src/vhost_user_frontend.rs:792`, replacing `self.fe.reset_device().map_err(Error::Vhost)?;` with `let _ = self.fe.reset_device();`; diff `1/1`, `control_ok=True`): `KILLED by mmio::tests::a_reset_that_the_backend_fails_fails_the_device` while `a_reset_resets_the_backend_whenever_it_can_also_without_lending` passed.

### 3. R2-F3 closed: missing queues stay inert in every state (`0022` `9325078`)

- Verified `XenMmio::io_read` (`src/mmio.rs:349-403`), `XenMmio::io_write` (`src/mmio.rs:405-491`), and `XenMmio::write_queue_ready` (`src/mmio.rs:556-582`):
  - Adding `&& self.vq.get(self.queue_sel as usize).is_some()` to the post-`DRIVER_OK` queue-write guard (`src/mmio.rs:415-417`) prevents post-`DRIVER_OK` writes to missing queues from calling `self.fail(dev)` while preserving the shared `set(...)` (`vq = None`) and `write_queue_ready` (`None => return Ok(())`) paths so `rev2-m8` remains reachable and killed.
  - `FakeGpu::set_vring_num` (`src/fake_vu.rs:211-215`) now records `num` instead of `index`, and `a_queue_that_the_device_does_not_have_reads_0_and_takes_no_write` activates the device and verifies `sizes == [64, 64]`, post-`DRIVER_OK` `Status == DRIVER_OK`, and `dev.configs() == 0`.
- Independent verification (`R/logs/05-verify-and-mutants.txt` and `R/logs/06-adversarial-probes.txt`):
  - Before-fix failure: splicing `0022`'s test and `fake_vu.rs` onto parent `4e5b364` fails (`rc=101`, `Status` `79` instead of `15`).
  - Executable probe `rev3_probe_missing_queues_inert_in_every_state`: exercised `QueueSel` in `[2, 3, 0xffff, u32::MAX]` across all 6 device states (`Status == 0`, `ACKNOWLEDGE | DRIVER` before `FEATURES_OK`, `FEATURES_OK` before `DRIVER_OK`, `DRIVER_OK`, `DRIVER_OK | FAILED`, and `NEEDS_RESET` entered with `QueueSel = 2`), verifying all queue reads return `0`, all writes to `QUEUE_DESC/AVAIL/USED`, `QUEUE_NUM`, `QUEUE_READY` (`0` and `1`), and `QUEUE_NOTIFY` return `Ok(())` without setting `NEEDS_RESET` or raising config notifications, and queues `0` and `1` keep their ring addresses and `QUEUE_READY == 1` (`REV3_PROBE1_ALL_STATES_MISSING_QUEUES_OK`). (When `NEEDS_RESET` is already set with a valid queue selected, `io_write` intentionally ignores `QUEUE_SEL` along with all other non-reset, non-ack writes per port `0013`.)
  - Killed custom mutant `rev3-m3-f3-driver-ok-off-by-one-queue-bound` (`src/mmio.rs:417`, off-by-one `(self.queue_sel as usize) <= self.vq.len()`; diff `1/1`, `control_ok=True`): `KILLED by mmio::tests::a_queue_that_the_device_does_not_have_reads_0_and_takes_no_write`.
  - Killed custom mutant `rev3-m4-f3-missing-queue-ready-errors` (`src/mmio.rs:560`, returning `Err(Error::InvalidQueue(sel))` on missing-queue `write_queue_ready`; diff `1/1`, `control_ok=True`): `KILLED by mmio::tests::a_queue_that_the_device_does_not_have_reads_0_and_takes_no_write`.

### 4. R2-F4 closed: leaving the IOREQ server to Xen is tested (`0023` `51831b3`)

- Verified `src/xdm.rs:66-68, 138-162`: `a_device_set_up_after_the_server_is_gone_fails_and_the_rest_has_nothing_to_undo` now starts with `id: Some(1)` on `/dev/null` and calls `xdm.leave_ioreq_server()`, verifying that `map_io_range_to_ioreq_server` returns `ENOENT` (rather than `/dev/null`'s `ENOTTY`), `set_ioreq_server_state(1)` fails, and `ummap_io_range_from_ioreq_server`, `set_ioreq_server_state(0)`, `destroy_ioreq_server()`, and `Drop` perform zero ioctls.
- Killed custom mutant `rev3-m5-f4-leave-sets-dummy-some-id` (`src/xdm.rs:67`, `self.id = Some(0);` instead of `self.id = None;`; diff `1/1`, `control_ok=True`): `KILLED by xdm::tests::a_device_set_up_after_the_server_is_gone_fails_and_the_rest_has_nothing_to_undo`.

### 5. Round 2 memory-lending reset order is unchanged

- Verified `git diff 996d8f6..51831b3`: zero changes to `src/shmem.rs`, `src/backend_req.rs`, `src/device.rs`, `src/guest.rs`, `src/frontend.rs`, or `src/main.rs` (`R3_TOUCHED_FILES ['src/fake_vu.rs', 'src/mmio.rs', 'src/vhost_user_frontend.rs', 'src/xdm.rs']`).
- On the lending path (`dev.lending().is_some()`), `avail_protocol_features` is bitwise identical to round 2 (`lending_features()` already included `RESET_DEVICE`), and `XenMmio::reset` executes the identical 5-step sequence:
  1. `lending.refuse()` sets `ShmemHandler.stopped` (`AtomicBool`, `Ordering::SeqCst`) lock-free.
  2. `backend.stop_rings()` runs `SET_VRING_ENABLE(0)` and `GET_VRING_BASE` on each active queue while `run_worker` still answers `backend_req` with `-ENODEV` (`FrontendInternalError`), then shuts down `backend_req` and joins `worker` within `REPLY_DEADLINE`.
  3. `lending.stop()` acquires `ShmemHandler.state` and unlends every slot (`PRIVCMD_LEND_SLOT_DELETE` before `munmap`).
  4. `backend.reset_device()` sends `RESET_DEVICE` and waits for `REPLY_ACK`.
  5. MMIO queue/register state and `self.regions` are cleared before returning `backend_reset.map_err(Error::VhostUser)`.
- Verified experimentally in `rev3_probe_reset_paths_grants_and_lending_order` (`R/logs/06-adversarial-probes.txt`): post-activation wire sequence with an in-flight `SHMEM_MAP` during ring stop is `[("SET_VRING_ENABLE 0", 0, 1), ("GET_VRING_BASE", 0, 1), ("SHMEM_MAP", 0, 1), ("SET_VRING_ENABLE 0", 1, 1), ("GET_VRING_BASE", 1, 1), ("RESET_DEVICE", 0, 0)]` (`live_slots == 0` when `RESET_DEVICE` arrives), followed by a back-to-back second `Status = 0`, reprobe + re-lend on the same connection, and a `DEVICE_NEEDS_RESET` -> `Status = 0` recovery reset (`REV3_PROBE2_RESET_PATHS_AND_ORDER_OK`).
- Killed custom mutant `rev3-m6-order-unlend-after-reset-device` (`src/mmio.rs:638-641`, moving `lending.stop()` after `backend.reset_device()`; diff `2/2`, `control_ok=True`): `KILLED by mmio::tests::a_reset_takes_everything_back_and_the_device_works_again_on_the_same_connection`.

### 6. Build, binary, and nested Xen record consistency (`L` read-only audit)

- Verified `L/bin/qubes-vhost-frontend-51831b3-r9style` and `L/live/bin/qubes-vhost-frontend` both match SHA-256 `754b9e02eae9c05aa22ff38ccc7678abb2630f0dc67b92cf54877d07f1ed6d86`, `L/live/SHA256SUMS.all` passes (`11/11 OK`), `L/patches/SHA256SUMS` passes (`31/31 OK`, `0` `Signed-off-by:`, `31/31` `Co-authored-by:`), and `L/records/port-51831b3-t1/case.log` confirms `/proc/12412/exe` (`754b9e02...`) passed `18/18` checks (`VERDICT variant=port run=port-51831b3-t1 result=PASS fails=0`).
