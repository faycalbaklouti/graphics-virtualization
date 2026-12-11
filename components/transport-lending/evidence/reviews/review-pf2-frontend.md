<!-- Published copy of the PF-2 frontend fix's round-1 review review-pf2-frontend.md (sha256 d3e8d7a7de5e916991efbd959f17e37cc530eed0fc686f760df83b8792d7f69f): copy as written; nothing replaced; nothing else is changed. -->
VERDICT: REJECT

### F1 [BLOCKER] src/frontend.rs:221-227, 260-284, 294-297, 316-331
forget() removes (fe_domid, dev_id) from guests.by_domid before XenStore reaches Closed (6), while guests.releasing stores only Vec<Arc<P::Guest>> with no device IDs and exit_guests() collects unserved only from guests.by_domid. This leaves two paths where the backend stays unclosed at exit and libxl still waits 10 s and fails with rc -9:

Failing sequence A (close_device racing SIGTERM):
1. libxl writes /local/domain/0/backend/virtio/5/0/state = 5 (Closing).
2. The event thread runs close_device(5, 0) -> take_down(5, 0) -> forget(5, 0), which removes dev_id 0 and domain 5 from guests.by_domid, pushes guest to guests.releasing, unlocks self.guests, and enters self.platform.exit_guest(&guest) (up to PATIENCE = 1 s) before line 296 (XsHandle::close_device) writes state = 6.
3. The GPU server stops or dies during shutdown so systemd (BindsTo=) sends SIGTERM. The termination thread enters exit_guests(), locks self.guests, finds guests.by_domid empty (unserved is empty), waits on guests.releasing while still holding self.guests (blocking forget() at line 279), returns true, and exit_on_termination (src/main.rs:217) calls process::exit(0) before line 296 runs. Backend state stays 5 (Closing). (The same race hits a multi-device guest if SIGTERM arrives between forget(5, 0) and line 296 while device 1 is still in by_domid.)

Failing sequence B (set_up error after connect_dom moved state to InitWait = 2):
1. connect_dom(0, 5) (src/frontend.rs:172, src/xs.rs:399) switches backend state from 1 (Initialising) to 2 (InitWait).
2. A later step in set_up fails (read_int(&fe, "event-channel") at src/frontend.rs:173, just_bind at src/device.rs:275, set_ioeventfds at src/device.rs:299, or map_io_range_to_ioreq_server at src/device.rs:322).
3. settle() (src/frontend.rs:221-227) calls forget(5, 0), removing (5, 0) from guests.by_domid without touching XenStore. Neither settle() nor a later exit_guests() closes (5, 0), leaving backend state at 2 (InitWait), the guest driver bound, and libxl timing out after 10 s.

Smallest fix: keep a BTreeSet<(u16, u32)> of taken-but-not-yet-XenStore-closed devices on Guests (inserted when a taken device leaves guest.devices in forget() for close_device or failed settle(), and removed only after XsHandle::close_device or close_unserved completes); call close_unserved after forget() on a failed settle() of a taken device, and drain that set alongside by_domid in exit_guests().

### F2 [BLOCKER] src/frontend.rs:154-156, 325 and src/xs.rs:473-479, 666-668
exit_guests() and close_unserved() can close devices owned by another xen-vhost-frontend instance or still owned by the toolstack. reserve() records (fe_domid, dev_id) in guest.devices before checking DeviceConfig / SUPPORTED_DEVICES and before connect_dom() atomically claims Initialising (1) -> InitWait (2), while close_unserved() transitions from any state other than Closing (5) or Closed (6), including Initialising (1).

Failing sequence A (closing another frontend instance's live Connected device):
1. Frontend A already serves /local/domain/0/backend/virtio/5/1 at state = 4 (Connected).
2. Frontend B runs (either in upstream serve_all() mode watching /local/domain/0/backend/virtio for another vhost-user socket, or serve_domain(5) where 5/0 belongs to B and 5/1 belongs to A) and calls reserve(5, 1), inserting 1 -> State::SettingUp into B's guest.devices.
3. Frontend B calls exit_guests() before forget(5, 1) acquires self.guests (for example, deterministically in serve_domain(5) when thread 0 fails host_side() so src/main.rs:346 returns Err and run() immediately calls frontend.exit_guests() at src/main.rs:279 while thread 1 is still in set_up(5, 1), or on SIGTERM during host_side() or right after connect_dom() saw state == 4 != 1 and returned Err(XBInvalidState)).
4. Frontend B's exit_guests() calls close_unserved(5, 1), which matches state == 4 and writes 5 -> 6, unplugging Frontend A's live device.

Failing sequence B (closing a toolstack-owned Initialising = 1 device):
1. Toolstack creates /local/domain/0/backend/virtio/5/0 with state = 1 (Initialising) for Frontend A (gpu). In serve_all(), Frontend B (fs) also receives DeviceEvent::Added(5, 0) and calls reserve(5, 0).
2. Frontend B receives SIGTERM before forget(5, 0) runs. Its close_unserved(5, 0) matches state == 1 (!= 5 && != 6) and writes 5 -> 6, causing Frontend A's connect_dom() to fail with XBInvalidState. (Likewise, if the toolstack force-removed an old 5/0 and recreated 5/0 at state = 1 before exit_guests() ran, close_unserved() overwrites the new state = 1 with 5 -> 6.)

Smallest fix: record taken: bool on State::SettingUp, set it to true only once switch_state(&be, Initialising, InitWait) returns Ok(true) (performing that switch right after host_side() succeeds and before host_ready() sends READY=1), pass only taken devices to close_unserved(), and restrict close_unserved()'s first predicate in src/xs.rs:475-477 to state == xenbus_state_XenbusStateInitWait || state == xenbus_state_XenbusStateConnected (updating src/xs.rs:668 so state = 1 is asserted untouched).

### F3 [MAJOR] src/frontend.rs:321-325
exit_guests() pushes guest.devices into unserved and calls close_unserved() even when self.platform.exit_guest(&guest.guest) returned false, actively poking the guest kernel to perform unplug MMIO writes into an un-disabled IOREQ server whose serving thread has already exited.

Failing sequence:
1. Guest 5 has a connected device (5, 0) at state = 4 with no vCPU currently in MMIO.
2. exit_guests() calls self.platform.exit_guest(&guest.guest) -> stop_serving() (src/guest.rs:321-339). server.disable() fails, while stop_thread() and thread.join() stop the guest-serving thread; exit_guest() returns false and self.unreleased is set to true.
3. Because the IOREQ server remains enabled in Xen with no thread answering it, any new guest access to [addr, addr + 0x200) will block that vCPU forever in wait_for_io().
4. Line 325 still appends (5, 0) to unserved, and line 335 calls close_unserved(5, 0) (writing 5 -> 6). The guest's virtio_mmio_xen_backend_changed runs virtio_mmio_remove(), writing 0 to VIRTIO_MMIO_STATUS and hanging a running guest vCPU (fatal in upstream deployments without Qubes' ExecStopPost= destroy hook, and contradicting the commit subject and src/frontend.rs:306-307, 332).

Smallest fix: extend unserved with guest.devices only when self.platform.exit_guest(&guest.guest) returns true, and add a FakeStore test with UNRELEASABLE asserting its backend state stays 4.

### F4 [MAJOR] src/xs.rs:263, 362 (called from src/frontend.rs:333, 335)
exit_guests() calls XsHandle::new(&self.xs) and xsh.close_unserved(), which call conn.watchers.lock().unwrap() (src/xs.rs:263) and self.conn.transaction.lock().unwrap() (src/xs.rs:362). Unlike self.guests and stop_serving(), which use guest::lock() (PoisonError::into_inner) so panic cleanup cannot re-panic, a poisoned XsConnection mutex makes exit_guests() panic after all guests were released, changing process exit status from 1 to UNRELEASED (3).

Failing sequence:
1. A worker or watch thread panics while holding conn.watchers or conn.transaction, poisoning the mutex.
2. release_on_panic() (src/main.rs:230-236) sets PANICKED = true and sends SIGTERM to the termination thread (src/main.rs:214-217), which arms ExitOnUnwind and runs frontend.exit_guests().
3. exit_guests() cleanly disables and destroys every guest's IOREQ server (self.unreleased is false), then panics at src/xs.rs:263 or src/xs.rs:362 on .lock().unwrap().
4. Unwinding skips close_unserved() for all remaining devices/guests and drops ExitOnUnwind (src/main.rs:185), calling process::exit(3) (UNRELEASED) instead of 1, violating TO-ORCH Reason 6 and causing Qubes' ExecStopPost= hook to destroy cleanly released domain(s).

Smallest fix: replace .lock().unwrap() at src/xs.rs:263 and src/xs.rs:362 with crate::guest::lock(...) (unwrap_or_else(PoisonError::into_inner)).

### F5 [MINOR] src/xs.rs:442-446, 471-485 and src/main.rs:731-736
close_unserved() splits -> Closing (5) and Closing (5) -> Closed (6) across two separate transaction locks without waiting between them: real xenstored level-triggered watches coalesce 5 into 6, while the gap between the two transactions can wake this frontend's own backend watch as a spurious DeviceEvent::Closing and leaves state = 5 on partial failure.

Failing sequence:
1. On real xenstored, XS_WATCH_EVENT carries only the path, not past values; when tx2 overwrites "5" with "6" microseconds after tx1, the guest's xenwatch thread reads "6", never "5". If a guest driver only acted on Closing (as src/xs.rs:466, the commit message, and Mutant M2's comment claim), close_unserved() would miss the guest on real Xen; because virtio_mmio_xen_backend_changed acts on Closing or Closed (TO-ORCH line 25), M2 only tests FakeStore::log()'s non-XenStore write history.
2. Meanwhile, while serve_domain() or serve_all() is still watching BACKEND_PATH (during SIGTERM or in stopping_serving_the_guests_then_closes_their_devices), tx1's write of state = 5 fires a watch event to wait_for_event(). If self.state(&be) (src/xs.rs:444) runs before tx2 commits state = 6, wait_for_event() emits DeviceEvent::Closing(d, v) (spawning a thread in serve_all() during shutdown and printing a duplicate "Closed device D / N" via close_device()'s .map(drop)). If tx2 fails after tx1 commits, state remains 5 (still hitting libxl's 10 s timeout). In addition, stopping_serving_the_guests_then_closes_their_devices uses logged() (.position(), first match only) and never asserts final store.read(&state(dev_id)).as_deref() == Some("6").

Smallest fix: switch directly from InitWait | Connected | Closing to Closed in one switch_state_from() transaction (matching Linux's xenbus_dev_remove()), and assert store.read(&state(dev_id)).as_deref() == Some("6") in src/main.rs:736.
