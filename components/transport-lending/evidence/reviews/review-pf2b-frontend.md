<!-- Published copy of the PF-2 frontend fix's round-2 review (PF-2b) review-pf2b-frontend.md (sha256 fee6ccfbc5af1d9a62fe4e2f99e5efc2582ceda5db24a4abd25e0671b3c33096): copy as written; nothing replaced; nothing else is changed. -->
VERDICT: REJECT

### F1 [BLOCKER] src/frontend.rs:167-180, 323-335, 378-394, 415-417, 471-483 and src/xs.rs:462-472
A stale `Guests::unclosed` entry can write `Closed (6)` over a newly re-added live device `(fe_domid, dev_id)` in `InitWait (2)` or `Connected (4)`, unplugging this frontend's own newly connected device, closing another backend instance's live device (reintroducing round 1 F2-A), or closing a re-added device whose new `Guest` failed to release its IOREQ server (reintroducing round 1 F3). `forget()` removes `dev_id` from `guest.devices` (and `fe_domid` from `guests.by_domid` when empty) and pushes `(fe_domid, dev_id, guest)` to `guests.unclosed` (even on `remove_device()` after the toolstack deleted the directory) before dropping `self.guests` at line 345, while `reserve()` ignores `guests.unclosed` and `XsHandle::close_device()` matches `InitWait | Connected | Closing` instead of only `Closing`.

Failing sequence A (remove and re-add race, no XenStore error needed):
1. Domain 5 has a taken device `(5, 0)` under guest `G1` (in `serve_all()` at `State::Up` or `State::SettingUp { taken: true }`, or in `serve_domain()` at `State::SettingUp { taken: true }` inside `connect_dom()` at `src/xs.rs:428`). Re-adding `(fe_domid, dev_id)` is an explicit supported path (`src/device.rs:429`, `src/main.rs:297-302, 354-362`).
2. The toolstack removes `/local/domain/0/backend/virtio/5/0` and recreates `/local/domain/0/backend/virtio/5/0` at `state = 1` (`Initialising`).
3. Thread 1 runs `forget(5, 0)` (from `remove_device(5, 0)` in `serve_all()`, or from `connect_dom() -> Err(DeviceClosed) -> settle()` in `serve_domain()` after `serve_domain()` removes `0` from `devices` at `src/main.rs:360`): it removes `0` from `guest.devices` and `5` from `by_domid`, pushes `(5, 0, G1)` to `guests.unclosed`, unlocks `self.guests` at line 345, and enters `self.platform.exit_guest(&G1)` at line 349.
4. Before Thread 1 re-locks `self.guests` in `close_taken()` at line 378, either another backend instance (Frontend B) claims the new `/local/domain/0/backend/virtio/5/0` (`1 -> 2 -> 4`), or this frontend receives `DeviceEvent::Added(5, 0)` and spawns Thread 2 (`add_device(5, 0)`), whose `reserve(5, 0)` succeeds and whose `claim(5, 0)` moves the new backend state to `2` (and `4`, `State::Up`, once the guest connects).
5. Thread 1 enters `close_taken(5, 0, &G1, Some(true))` (`closable == true`) and calls `write_closed(5, 0)`, which matches `state == 2` or `4` and overwrites the new device's state with `6` (`Closed`).

Failing sequence B (failed close followed by re-add and failed release, hanging a guest vCPU):
1. `close_device(5, 0)` releases `G1` (`true`) and fails `write_closed(5, 0)` (`XenStoreBusy`, as in `src/frontend.rs:767-783`), leaving `(5, 0, G1)` in `guests.unclosed` with `5` removed from `by_domid`.
2. The toolstack force-removes `(5, 0)` and re-adds `(5, 0)`. This frontend sets `(5, 0)` up under a new guest `G2` to `State::Up` (`state = 4`), and at shutdown `exit_guest(&G2)` returns `false` (leaving `G2`'s IOREQ server enabled in Xen with no serving thread).
3. `exit_guests()` skips `(5, 0, G2)` (`outcomes` has `(G2, false)`), then visits `(5, 0, G1)` from `guests.unclosed`: `outcomes` has no entry for `G1`, line 478 calls `self.platform.exit_guest(&G1)` returning cached `true`, and line 481 calls `self.write_closed(5, 0)`, writing `state = 6` while `G2`'s un-disabled IOREQ server is still mapped to `(5, 0)`.

Smallest fix: do not push to `guests.unclosed` from `remove_device()`, and purge any `(fe_domid, dev_id, ..)` from `guests.unclosed` when `remove_device()` runs; store the allowed source states on each `unclosed` item (`Closing` only for `close_device()`, `InitWait | Closing` for failed `settle()`, and `InitWait | Connected | Closing` only for live taken devices collected in `exit_guests()`); retire or reject any lingering `unclosed` entry for `(fe_domid, dev_id)` in `reserve()`; and in `close_taken()` / `exit_guests()`, skip `write_closed()` if `guests.by_domid` has a different or unreleased guest for `(fe_domid, dev_id)`.

### F2 [MAJOR] src/frontend.rs:193-196, 241-252, 304, 323-333, 421-423 and src/main.rs:342-349
`set_up()` calls `host_ready()` before `self.claim()`, and `close_device()` no longer answers `Closing (5) -> Closed (6)` when `Closing` arrives before `claim()`, leaving two paths where libxl still waits 10 s (`LIBXL_DESTROY_TIMEOUT`, `rc = -9`) and causing `serve_domain()` to report `READY=1` even when `claim()` fails. In `libxl_device.c:1130-1146`, `libxl__initiate_device_generic_remove()` writes `state = 5` and waits 10 s for `state = 6` whenever `state != 6`, including `Initialising (1)`.

Failing sequence A (`SIGTERM` or `claim()` failure right after `READY=1`):
1. In `serve_domain()` (`--domid 5`), `host_side()` finishes at `src/frontend.rs:193` and line 194 calls `host_ready()`, so `serve_domain()` calls `notify_ready()` (`READY=1`) at `src/main.rs:348` before the setup thread executes `self.claim(&xsh, 5, 0)` at `src/frontend.rs:196` (`state == 1`, `taken == false`).
2. If the GPU server dies right after startup so systemd (`BindsTo=`) sends `SIGTERM` before line 196 runs, `exit_guests()` sets `exiting = true`, releases guest 5, sees `state.taken() == false` (`src/frontend.rs:456`), and exits `0` with backend `state == 1`; libxl later writes `1 -> 5` and waits 10 s (`rc = -9`). If `claim()` fails at line 196 instead, `serve_domain()` has already sent `READY=1` to systemd instead of failing startup at `src/main.rs:346`.

Failing sequence B (regression against `567c894` when `Closing = 5` arrives before `claim()`):
1. While `add_device(5, 0)` is in `host_side()` (or between `host_ready()` and `claim()`), libxl destroys domain 5, writing `/local/domain/0/backend/virtio/5/0/state = 5` (`Closing`) and waiting 10 s for `state = 6`.
2. `DeviceEvent::Closing(5, 0)` calls `frontend.close_device(5, 0)` -> `take_down(5, 0)`, which sets `State::SettingUp { close: true, taken: false }` (`src/frontend.rs:304`).
3. `host_side()` finishes (`config.compatible` matched this frontend), `claim(5, 0)` returns `Err(DeviceClosed)` with `taken == false` (`src/frontend.rs:241-252`), `forget(5, 0)` sees `taken == false` and writes nothing (`src/frontend.rs:328`), and `take_down(5, 0)` returns. Unlike baseline `567c894` (`src/frontend.rs:294-297`), where `close_device()` then switched `Closing -> Closed`, backend state stays `5` and libxl times out after 10 s.

Smallest fix: call `self.claim(&xsh, fe_domid, dev_id)?;` immediately after `self.platform.host_side(guest, &config)?;` and before `host_ready();` in `set_up()`; and if `claim()` sees `close: true` set by `close_device()` after `host_side()` succeeded, mark `*taken = true` (with `Closing` as the allowed source state) before returning `Err(Error::DeviceClosed(fe_domid, dev_id))` so `forget()` answers `5 -> 6`.

### F3 [MAJOR] src/frontend.rs:97-102, 228-252, 378-394, 440
`claim()` and `close_taken()` hold `self.guests` across synchronous XenStore socket round-trips and `self.platform.exit_guest()`, blocking `exit_guests()` from disabling guest IOREQ servers if the XenStore socket stalls, stalling all other domains for up to `PATIENCE` (1 s) during concurrent teardown, and leaking `Arc<P::Guest>` in `Guests::unclosed` when release fails.

Failing sequence A (stalled XenStore socket blocks `SIGTERM` IOREQ release):
1. A setup or teardown thread enters `claim()` (`src/frontend.rs:228, 245`) or `close_taken()` (`src/frontend.rs:378, 391`) and blocks on a stalled XenStore socket (`qubes-virtgpu-xenstore` or `xenstored` hung without closing the fd) while holding `self.guests`.
2. `SIGTERM` arrives. The termination thread enters `exit_guests()` (`src/frontend.rs:440`) and blocks on `lock(&self.guests)` before it can call `self.platform.exit_guest()` for any served guest, until the service manager sends `SIGKILL` with the guests' IOREQ servers still enabled.

Failing sequence B (multi-device teardown holds `self.guests` in `exit_guest()` and leaks `Arc<XenGuest>` on failed release):
1. Domain 5 has devices `(5, 0)` and `(5, 1)`. Thread A's `forget(5, 0)` sees `last == false` (`released = None`) and drops `self.guests` at line 345. Thread B's `forget(5, 1)` removes domain 5 from `by_domid` (line 337), pushes `G` to `guests.releasing`, and drops `self.guests` at line 345.
2. Thread A enters `close_taken(5, 0, &G, None)`, locks `self.guests` (line 378), sees `served == false`, and calls `self.platform.exit_guest(G)` at line 390 while holding `self.guests` (violating `src/frontend.rs:97-99` and stalling all domains for up to `PATIENCE = 1 s`).
3. When `G` fails to release (`closable == false`), lines 391-393 skip `guests.unclosed.swap_remove(i)`, permanently leaking `(fe_domid, dev_id, Arc<P::Guest>)` (and its open `XenGuest` descriptors and mappings) in `guests.unclosed` across the lifetime of `serve_all()`.

Smallest fix: in `close_taken()`, when `!served && released.is_none()`, drop `guests`, run `exit_guest(guest)` (recording `self.unreleased` on failure) outside `self.guests`, then re-lock `self.guests` and re-lookup the `unclosed` index; call `guests.unclosed.swap_remove(i)` immediately when `!closable`; and record intermediate claiming/closing states under `self.guests` so `XsHandle` transactions run outside `self.guests`.

### F4 [MINOR] src/frontend.rs:291-301, 396-398, 419-423 and src/main.rs:303, 364-368
`frontend.close_device()` never retries a previously forgotten entry in `Guests::unclosed` after a transient close failure, contradicting `write_closed()`'s doc comment (`"Returns false if that failed, so that it can be tried again"`, `src/frontend.rs:397`) and regressing against baseline `567c894` while the frontend process remains running.

Failing sequence:
1. In `serve_all()` (or `serve_domain(5)` while domain 5 still has device `1`), `frontend.close_device(5, 0)` runs `take_down(5, 0)` -> `forget(5, 0)`, which removes `0` from `guest.devices` (`src/frontend.rs:325`), tears down the device, and fails `write_closed(5, 0)` (`XenStoreBusy`), leaving `(5, 0, guest)` in `guests.unclosed` and backend `state = 5`.
2. A subsequent `DeviceEvent::Closing(5, 0)` (`src/main.rs:303` or `src/main.rs:366`, where `devices.contains(&0)` is still `true`) calls `frontend.close_device(5, 0)` again.
3. Unlike `567c894:src/frontend.rs:294-297`, `close_device(5, 0)` calls only `self.take_down(5, 0)`, which hits `None => return` at `src/frontend.rs:300` without retrying `guests.unclosed`, leaving `state = 5` until the whole frontend process exits.

Smallest fix: after `self.take_down(fe_domid, dev_id)` in `close_device()`, look up any remaining `(fe_domid, dev_id, guest)` in `guests.unclosed` and call `self.close_taken(fe_domid, dev_id, &guest, None)`.
