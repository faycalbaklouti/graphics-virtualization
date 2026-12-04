# xen-vhost-frontend: interrupt x86_64 guests through their event channel

Six small patches for [QubesOS/xen-vhost-frontend](https://github.com/QubesOS/xen-vhost-frontend/tree/xenbus) at `3c14c57`:

- [`0001-interrupt-Notify-the-event-channel-from-userspace-on.patch`](0001-interrupt-Notify-the-event-channel-from-userspace-on.patch): on x86_64, the daemon interrupts the guest by notifying the event channel that the guest's driver set up for the device, using a call that upstream Linux has had for years. Before, it relied on a Xen operation that only exists in a patched hypervisor.
- [`0002-mmio-Add-opt-in-userspace-queue-notifications.patch`](0002-mmio-Add-opt-in-userspace-queue-notifications.patch): a new flag, `--userspace-queue-notify`, makes the daemon pass the guest's queue notifications to the backend itself instead of relying on the kernel's ioeventfd support. Without the flag nothing changes.
- [`0003-mmio-Ignore-queue-registers-of-a-queue-that-does-not.patch`](0003-mmio-Ignore-queue-registers-of-a-queue-that-does-not.patch): the guest chooses which queue its register accesses refer to. Upstream indexes the queue list with that choice before it looks at the register, so a guest that selected a queue the device does not have, then read or wrote any register, made the daemon panic in the thread that serves that guest. Now the queue registers of a missing queue read 0, as `QueueNumMax` already does for a queue the device does not offer, and writes to them are ignored. [Results](fixes-results.txt): the new test panics with `index out of bounds` on the code before the fix and passes after; clippy and rustfmt report the same findings as before; the aarch64 build checks.
- [`0004-interrupt-Do-not-block-on-a-call-eventfd-that-the-ba.patch`](0004-interrupt-Do-not-block-on-a-call-eventfd-that-the-ba.patch): the forwarder of 0001 reads the call eventfd after epoll reports it readable. That eventfd is blocking, and the backend process holds the same open file, so a backend that read it first left the forwarder blocked in `read()`, and removing the device then waited for it while holding the lock on all guests. The forwarder now reads with `preadv2(..., RWF_NOWAIT)`, which eventfd honours in Linux 5.15 and 6.18, and skips the notification when nothing was pending. [Results](fixes-results.txt): the new test times out after 5 s with the old read and passes with the new one, 50 of 50 repeated runs pass, and clippy and rustfmt report the same findings as before.
- [`0005-device-Do-not-recreate-the-backend-directory-on-remo.patch`](0005-device-Do-not-recreate-the-backend-directory-on-remo.patch): the daemon removes a device only after the toolstack has deleted its backend directory, and it then wrote `state` = Closed into that directory, which created it again. Stopping a qube with a virtio GPU therefore left `backend/virtio/<domid>/0/state = 6` in XenStore. The daemon now only unmaps the device's MMIO range. Found in the [first lifecycle run](../../evidence/private-backend-lifecycle-run1.txt); nothing was left in the [second](../../evidence/private-backend-lifecycle.txt).
- [`0006-frontend-Do-not-panic-on-a-device-that-was-never-set.patch`](0006-frontend-Do-not-panic-on-a-device-that-was-never-set.patch): when a device fails to set up, for example because the toolstack refused to start its domain, only the setup thread panics. When the toolstack then deleted the backend directory, the removal did not find the device and panicked while it held the lock on all guests, so every later device of every domain failed to set up until the daemon restarted. Removing a device that was never set up is now ignored, and an empty guest is still removed.

**Why:** at `3c14c57`, every interrupt for an x86_64 guest goes through a kernel irqfd that asks Xen to run device-model operation 21, `XEN_DMOP_evtchn_send`. The pinned rust-vmm-xen commit `008c3b6` adds that operation with the note "this DMOP is not upstreamed yet". Upstream Xen defines operations only up to 20, and x86 `dm_op()` rejects higher numbers with `-EOPNOTSUPP`, while Linux privcmd's irqfd only logs the failure. So, reading the sources, a guest on an unpatched Xen would never be interrupted. This was not observed live.

The maintainer's newer guest driver (`valpackett/linux-qclaptops@0afa5730a6`, xenbus type `virtio-mmio`) allocates one event channel per device and publishes it as `event-channel`; `3c14c57` already reads and binds it. Her kernel commit `79357df6f8a7` forwards an eventfd to such a channel inside the kernel, through a new `/dev/xen/evtchn` ioctl (`IOCTL_EVTCHN_EVENTFD`) that upstream Linux does not have. Patch 0001 does the same forwarding in the daemon with the existing `IOCTL_EVTCHN_NOTIFY`. It needs no hypervisor patch and no new kernel interface, at the cost of one extra trip through the daemon per interrupt.

## What changes

- **x86_64 interrupts:** each device gets a thread, named `irq <domid> - <devid>`. It waits for the backend to signal the call eventfd, reads the eventfd (which collects every signal so far), then notifies the guest's port once. A signal sent before the thread starts is delivered too. Interrupts need only `/dev/xen/evtchn`; `IOCTL_PRIVCMD_IRQFD` is no longer used on x86_64.
- **Teardown:** when a device is removed, `XenInterrupt::exit()` stops and joins that thread before the backend is reset, as the irqfd was removed before. The thread owns its copy of the call eventfd, its stop eventfd and its epoll descriptor, and closes them on exit. It also holds the device that owns the event-channel handle, so the port cannot be unbound while it might still be notified.
- **Arm and other architectures:** unchanged; they still use the irqfd. Those lines are kept as they were, now compiled only when not building for x86_64.
- **Queue notifications (guest to backend):** unchanged by default; the kernel's ioeventfds still carry them. With `--userspace-queue-notify`, the daemon writes to the queue's kick eventfd itself, as it did before upstream commit `82b1e8c`, with two differences. Only the low 16 bits of the written value select the queue, as in the kernel. A notification for a queue that does not exist is ignored instead of indexing past the end of the queue list. Before patch 0003, the register write that carries the notification still panicked first, because the handler indexed the queue list with `QueueSel` before reaching that code.

## Usage

    xen-vhost-frontend --socket-path /run/vhost/ --userspace-queue-notify

With the [per-domain socket patch](../xen-routing/) applied as well:

    xen-vhost-frontend --socket-path /run/vhost --per-domain-sockets --userspace-queue-notify

Here a GPU device (Xenstore `type` `virtio,device16`) with device ID 0 in domain 5 connects to `/run/vhost/5/gpu.sock0`. `--socket-path` is required; the other options are flags that default to off. The daemon reads its command line only when it sets up the first device, so `--help`, a typo or a missing `--socket-path` shows up then, not at start.

## Results (build host without Xen)

Ordinary eventfds stood in for the event channel. No Xen device was opened and nothing ran on a Qubes system.

| Check | Result | Log |
|---|---|---|
| 3 tests of the forwarding thread: one notification per signal, 1000 times in a row, with the signal consumed first; 3 signals sent before start give exactly 1 notification; stopping the thread finishes within the 5 s limit, releases the notify target, and later signals are not forwarded | 3 passed; with 0002, 4 of 4 passed in 200 of 200 repeated runs | `results.log` |
| `--userspace-queue-notify` kick: only the named queue is kicked, also with data above the low 16 bits, and an unknown queue kicks nothing | passed | `results.log` |
| Leaks: `strace` of each test in its own process; `valgrind` memcheck with `--track-fds=yes` | every created fd closed and every thread exited; 0 bytes lost, 0 errors, only the 3 inherited fds open at exit | `results.log` |
| Tests can fail: 4 one-line breakages (no eventfd read, no stop signal, no notify, no 16-bit mask) | each turns 1 to 3 tests red | `results.log` |
| Linked code in the x86_64 daemon (`nm`, link level only) | before: irqfd functions present; after: none, forwarding thread present | `results.log` |
| Compiler, clippy and rustfmt findings, before vs. after, x86_64 and aarch64 | nothing new. On x86_64, 3 old warnings disappear: the never-read `xec` field, which the thread now reads, and 2 casts that are now compiled only for other architectures. The aarch64 lists are identical | `results.log` |
| `git am` of both patches onto `3c14c57` | same tree as the tested branch | `results.log` |
| With the routing patch, in either order | applies cleanly, same tree, 7 of 7 tests pass. This was checked with the earlier routing patch (`7f5d8a4e...`); the current routing export (`db6e141f...`) adds three test lines and gives one tree in both orders as well ([log](../xen-routing/README.md#source-pin)) | `results.log` |

**Patches 0005 and 0006** (scripts and logs in [`../gpu-lifecycle/receipt.tar.xz`](../gpu-lifecycle/receipt.tar.xz), `frontend/`):

| Check | Result |
|---|---|
| New test `removing_a_device_that_was_not_set_up_keeps_the_frontend_usable` on 0005, before 0006 | fails: the removal panics at `src/frontend.rs:47` |
| The same test after 0006 | 7 of 7 tests pass. The test covers a domain without a guest entry; a guest entry without the device, the case of the live run, has no unit test |
| Routing patch plus 0001 to 0006, in either order, Fedora 41 | one tree, `eba5769d`; 10 of 10 tests pass |
| clippy and rustfmt, 0004 compared with 0006 | the same finding kinds, the same count per file, and the same 3 files for rustfmt |
| 0005 live, private lab: [run 1](../../evidence/private-backend-lifecycle-run1.txt) with routing plus 0001 to 0004, [run 2](../../evidence/private-backend-lifecycle.txt) with 0001 to 0006, every other input the same | run 1 left `backend/virtio/31` behind after the qube stopped; run 2 left no entry for any of its five domains. 0005 has no unit test |
| 0006 live, run 2 | the setup thread of the refused domain 35 still panicked; the same daemon process then set up the next qube's GPU ([journal](../../evidence/private-backend-lifecycle-journal.txt)). The daemon logs nothing when it ignores a removal, so the run does not show that this removal reached it. No live run before 0006 reached this case |

## What this does not show

- **The queue-kick requirement is separate from this interrupt fix.** Without `--userspace-queue-notify`, the daemon still registers an ioeventfd per virtqueue with `IOCTL_PRIVCMD_IOEVENTFD`, as upstream `mmio.rs` has done since `82b1e8c`, so patch 0001 alone does not make queue kicks work on a stock kernel. In upstream Linux (`d06ce6f1eb5e`), privcmd's `alloc_ioreq()` reads the ioreq mapping's `vm_private_data` as an array of pages. On a PV dom0, such as Qubes dom0, `privcmd_ioctl_mmap_resource()` stores the `PRIV_VMA_LOCKED` marker there instead. This comes from reading the source; it was deliberately not run, because it is a known crash scenario. On a stock PV dom0, use `--userspace-queue-notify` or fix the kernel.
- **Run on Xen only in the private lab.** The [frame runs](../../qa/xen-frame/README.md) used 0001 and 0002, and the [lifecycle run](../gpu-lifecycle/README.md) used 0001 to 0006. In both, the guest's DRM queries or Wayland frames completed through the device. Arm and an updated Qubes installation were not tested.
- **Other prerequisites are unchanged and were not checked here:**
  - Xen must pass the PVH guest's accesses to the device's MMIO range to the daemon's ioreq server.
  - The toolstack must write the Xenstore entries that both sides read: backend `type`, `base`, `size`, `frontend` and `state`.
  - For this Qubes integration, guest memory must be shared through grants. Do not use `--foreign-mapping` as a substitute.
  - A vhost-user backend must be listening on the socket.
- **Cost:** one thread per device, and one extra trip through the daemon per interrupt, and per queue notification with the flag.
- **Arm at `3c14c57`:** the xenbus commit binds the guest's event channel on every architecture and hands that port number to the irqfd as an interrupt number. This is left as it was.
- **Seen but not changed:**
  - `init_vq` panics when the guest enables a queue whose descriptor, available or used address is 0.
  - An error from `io_event` leaves the request unanswered.
  - The daemon does not answer the XenBus close handshake. On every stop of an opted-in qube in the lifecycle runs, libxl waited 10 s, logged `unable to remove device ... rc -9`, and then removed the backend directory itself.
  - If a device's removal is handled before its failed setup finishes, the guest created for that setup is kept until the daemon restarts.
  - Upstream builds with compiler warnings, so `-D warnings` fails. clippy fails on `mut_from_ref` in `src/xfm.rs`, and rustfmt flags 3 files. All of this is the same before and after these patches.
- The upstream README sentence "accepts two arguments" becomes "three" with the routing patch, and should say four with the routing patch and 0002. These patches leave it alone so that the two series do not touch the same lines.
- Every upstream commit carries a DCO `Signed-off-by`; whoever submits these must add their own. These are lab patches, not patches submitted to or accepted by Qubes.

## Lab handoff binary (not in this repository)

A stripped release build of the combined series (routing patch, then 0001, then 0002; tree `51fcc9f`; built before patch 0003, which it does not contain) is kept on the AWS build host in `/srv/qubes-lab/runs/virtgpu.9xi0drYu/xen-events/bin/handoff-fc41/`, with `BUILDINFO.txt` and `SHA256SUMS`.

- `xen-vhost-frontend`: 1365464 bytes, SHA-256 `9352f0c7a6a21d9a9750c65a43070d2163acc437bcd078ebebb9b2bdce27cfc6`. The unstripped build is kept next to it.
- **Build:** Fedora 41 with rustc/cargo 1.91.1 and glibc 2.40, `cargo build --locked --release`, then `strip`. All 7 tests pass with the same toolchain.
- **Needs:** x86-64 Linux, `libc.so.6` with glibc 2.34 or later (highest symbol version `GLIBC_2.34`), `libgcc_s.so.1` and `/lib64/ld-linux-x86-64.so.2`. It loads and starts in clean Fedora 41 and Fedora 44 containers, where it stops with `XenIoctlError(... NotFound ...)` because there is no Xen.
- **Opens at run time** (from the source, not observed): `/var/run/xenstored/socket`, `/dev/xen/privcmd`, `/dev/xen/hypercall` and `/dev/xen/evtchn`, plus `/dev/xen/gntdev` unless `--foreign-mapping` is given.
- The Fedora 44 debug builds used for the tests need the same glibc 2.34 or later.

## Source pins

| | |
|---|---|
| Upstream | `https://github.com/QubesOS/xen-vhost-frontend`, branch `xenbus`; base `3c14c57b16212d9c722d40b24cc9ad788ed2be03`, the branch head on 2026-12-03 |
| Commits | `0a3db7efb7020e29060ee783926a1654a3631c13`, `0e3d712af908796214c9422518551cab296f4c8b`, `61e17031389401d7f934302d6e55125f6443f3a2`, `b62b555d3bc3d00ca1d5c90a97e19c748b12565c`, `2834a2ab05b89589cac330a11c4f2a5717387d61`, `8b7313426250af12d702176cc0cd0daac93b271c` on branch `fix/security-hardening` of the AWS checkout `/srv/qubes-lab/runs/virtgpu.9xi0drYu/xen-events/src`, not pushed |
| Patch SHA-256 | 0001 `c8370ec0b3ee2213e5dd4488d58b6e73bc17292a33f114f847770df149b4392f`, 0002 `33f68a4b2dfed47e0af43e3985e129b26fb5b01f7e0ddb77f5323df08d9d1507`, 0003 `d09f2d570eee45db62e3b5acefdcd612e245c6e52974b1c7b1358379502d47ea`, 0004 `0a9712c44305e0d92484e6918161ad34700c2887f26118d9146228ed2bb94f8d`, 0005 `f891c6a40963bb1611e9a3834b70685ff9d2586e7a3a538556b4191710f773a0`, 0006 `254e5e4565e9e8cfa88a69ccb305cb8b36ca3ebdcaab9e7e429f842bb108a4e2`. Each pair was exported when it was added, so the subject lines count `1/2`, `2/2`, `3/4`, `4/4`, `5/6` and `6/6`; a fresh export of all six differs only in those counters. `git am` of the six files onto `3c14c57` gives the branch tree `8dbbf01e` |
| Locked dependencies | `QubesOS/rust-vmm-xen` `008c3b6f42c5dd341bb44757dead0739f5f43b42`, `valpackett/vhost` `800061f7496f3792a3bf6f3f1be6622192216899`; Cargo.lock unchanged |
| Guest and kernel references | `valpackett/linux-qclaptops` `0afa5730a6f662178556109e268afb3c2d9d8411` and `79357df6f8a720c5c6ad8a0ad0d056271e661335` |
| Upstream sources read | Linux `d06ce6f1eb5eeffd4ebcfde345dc34a98131d106` (`drivers/xen/evtchn.c`, `privcmd.c`); Xen master `d1c9dda4eb59f41c5a3fed4c26a6bcd9a43ecd0c` and stable-4.19 `b359f28d3d42204f21f3daad1badcae39dc78ce3` (`dm_op.h`, `x86/hvm/dm.c`) |
| Toolchains | Fedora 44 rustc/cargo 1.100.0, clippy 0.1.100, rustfmt 1.11.0; aarch64 check with rustup rustc 1.100.0; handoff build with Fedora 41 rustc/cargo 1.91.1; all `--locked`, in rootless podman limited to 2 CPUs and 3 GiB. 0005 and 0006: the same Fedora 44 builder image, and the lab build (routing plus 0001 to 0006, binary `24c886f3...`) with Fedora 41 rustc/cargo 1.91.1, limited to 8 CPUs and 8 GiB |

`receipt.tar.xz` is optional and not needed for review. It keeps the raw logs and `strace` traces, the scripts and Containerfiles that produced them, the scratch probes, both commit messages, the hashes of every upstream file read, and `BUILDINFO.txt` for the handoff binary. The scripts and logs for 0005 and 0006 are in [`../gpu-lifecycle/receipt.tar.xz`](../gpu-lifecycle/receipt.tar.xz).
