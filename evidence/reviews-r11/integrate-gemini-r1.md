# Cross-Family Security and Correctness Review (Round 1 — Gemini 4 Neon)

- **Scope:** Unified `r11` `qubes-virtgpu-dom0` integration at `/srv/qubes-lab/runs/r11/integrate-virtgpu-dom0/` on the build host (`HANDOFF.md` sha256 `7a52cd8fa270e8ecd594fbd9250559583969fdf2f6d83355fb8288b577340cfe`).
- **Reviewer model:** Gemini 4 Neon (`gemini-neon`), independent cross-family review of Claude-authored code, units, and packaging.
- **Reviewed trees & artifacts:**
  - `src/rutabaga_gfx`: `track1-r3` (`6614b5c`) -> `e5a645ee4d9e694c0f421dacc3d4353dc16916a8`, tree `1fbae85e67354e10fa1eef815c3545229b9494cb`
  - `src/qubes-virtgpu-host`: `track1-r3` (`0b16547`) -> `1dc9688d854ee7a8d672ff3c950171b845c1f5f9`, tree `23064962e0c0d06882e3745494543d5f80511468`
  - `src/virtgpu-units`: `merge-units` (`50e719c`) -> `01cda84c67f66f58ff6fbe1e211d6b89eeab9f71`, tree `2924fd38bebfdd945fe07921f9a35cef971ba5af`
  - `rpms/qubes-virtgpu-dom0-0^20261221.0412-1.r11.virtgpulab1.fc41.x86_64.rpm` (`bf657b4a0a7bbbbd9da7efa07b2d8b763e0cfba8cd0e1d77946bbfebbcb7c0f2`), `/usr/bin/qubes-virtgpu-host` (`2d55d7b401210c493b97b4dd52c00ee922f14b282e79f25209054d5050f8a470`), `rpms/SHA256SUMS` (`68251ae8725f9e561d8f800a046546bd31da19b3ec580a14d8bf7975126e7279`).

## VERDICT: REJECT

**Summary:** `rutabaga_gfx` (`1fbae85e`) and `qubes-virtgpu-host` (`23064962`) are clean: all four Track 1 Round 3 findings are properly closed, `qubes-dmabuf-export 0.1.0` matches Track 2's accepted tarball byte for byte, the worker-thread export socket wiring is deadlock-free and leak-free, binary linkage has zero `libvirglrenderer` or forbidden symbols, and all test, mutant, install, commit-message, and privacy logs verify. However, `virtgpu-units` commit `f799922` (packaged into `qubes-virtgpu-dom0-0^20261221.0412-1.r11.virtgpulab1.fc41.x86_64.rpm`) introduces a **Critical sandbox-escape vulnerability** that allows a compromised, unprivileged per-qube `qubes-virtgpu-host` server to achieve deterministic arbitrary **dom0 `root` code execution** via `EnvironmentFile=-/run/qubes-virtgpu/%i/qube.env` and the `+`-privileged `ExecStartPost=+` / `ExecStopPost=+` hooks. This directly defeats the per-qube GPU server containment boundary required by Qubes OS `#8552` and blocks release until fixed, rebuilt, re-tested, and re-reviewed.

Per-component status:
- `rutabaga_gfx` (`e5a645e`, tree `1fbae85e`): **PASS** (no changes needed)
- `qubes-virtgpu-host` (`1dc9688`, tree `23064962`): **PASS** (no changes needed if Finding 1 is resolved via Option A in `virtgpu-units`)
- `virtgpu-units` (`01cda84`, tree `2924fd38`) and built `r11` RPM (`bf657b4a...`): **REJECT** (Finding 1)

---

## 1. Blocking Finding

### FINDING-1 (CRITICAL / BLOCKER): Sandbox escape from compromised `qubes-virtgpu-host` to dom0 `root` via DynamicUser-writable `EnvironmentFile=-/run/qubes-virtgpu/%i/qube.env`

- **Locations:**
  - `src/virtgpu-units/units/qubes-virtgpu-host@.service:40-56, 91-97` (commit `f799922`)
  - `src/virtgpu-units/units/qubes-virtgpu-launch:1, 292, 713-725` (commit `f799922`)
  - Packaged in `qubes-virtgpu-dom0-0^20261221.0412-1.r11.virtgpulab1.fc41.x86_64.rpm` at `/usr/lib/systemd/system/qubes-virtgpu-host@.service` and `/usr/libexec/qubes-virtgpu/qubes-virtgpu-launch` (verified byte-for-byte identical).

- **Mechanism:**
  1. `qubes-virtgpu-host@.service` sets `DynamicUser=yes`, `User=qubes-virtgpu-host-%i`, `RuntimeDirectory=qubes-virtgpu/%i`, `RuntimeDirectoryMode=0750`, and `BindPaths=-/run/qubes-virtgpu/%i`. Because systemd assigns ownership of `RuntimeDirectory=` to the unit's dynamic user (so `qubes-virtgpu-host` can create `gpu.sock0` there), the sandboxed GPU server owns `/run/qubes-virtgpu/%i` and has write/unlink permission on every directory entry inside it.
  2. Commit `f799922` writes `QUBE_NAME_FILE = "/run/qubes-virtgpu/{}/qube.env"` inside that DynamicUser-owned directory and adds `EnvironmentFile=-/run/qubes-virtgpu/%i/qube.env` to `qubes-virtgpu-host@.service`.
  3. Systemd loads `EnvironmentFile=` freshly before spawning **every** `Exec*` command of the unit, including `ExecStartPost=+/usr/libexec/qubes-virtgpu/qubes-virtgpu-launch server-started %i` and `ExecStopPost=+/usr/libexec/qubes-virtgpu/qubes-virtgpu-launch server-stopped %i`.
  4. The `+` prefix runs those hooks as dom0 `root` (`uid=0`, full capability bounding set including `CAP_SYS_ADMIN` to `setns(/proc/1/ns/mnt)`, no `NoNewPrivileges`, no `qubes-virtgpu-nofork` seccomp filter), **before** systemd removes `RuntimeDirectory=`, and `/usr/libexec/qubes-virtgpu/qubes-virtgpu-launch` has shebang `#!/usr/bin/python3` (without `-I` or `-E`).

- **Exploit path (guest -> compromised GPU server -> dom0 `root`):**
  Under Qubes OS `#8552`, the per-qube GPU server processes untrusted guest commands and is explicitly assumed compromiseable (which is why it is isolated with `DynamicUser=yes`, `CapabilityBoundingSet=`, `NoNewPrivileges=yes`, `ProtectSystem=strict`, `MemoryDenyWriteExecute=yes`, and `qubes-virtgpu-nofork`). Once compromised at any point during the qube's lifetime, using only ordinary file syscalls (`openat`, `write`, `unlinkat`, `_exit` — none of which are restricted by `qubes-virtgpu-nofork` or `MemoryDenyWriteExecute=yes`):
  1. Write arbitrary Python code to `/run/qubes-virtgpu/%i/sitecustomize.py` (no execute bit needed; bypasses `noexec` mounts).
  2. Call `unlink("/run/qubes-virtgpu/%i/qube.env")` (allowed because `qubes-virtgpu-host-%i` owns `/run/qubes-virtgpu/%i` and the directory is non-sticky) and recreate `/run/qubes-virtgpu/%i/qube.env` containing `PYTHONPATH=/run/qubes-virtgpu/%i`.
  3. Exit or crash `qubes-virtgpu-host` (or send `READY=1` if compromised prior to readiness).
  4. Systemd immediately executes `ExecStopPost=+/usr/libexec/qubes-virtgpu/qubes-virtgpu-launch server-stopped %i` (or `ExecStartPost=+` `server-started`) as dom0 `root` with `PYTHONPATH=/run/qubes-virtgpu/%i`. Python imports `/run/qubes-virtgpu/%i/sitecustomize.py` prior to running the script, granting unconstrained dom0 `root` code execution.
  5. Note that adding `-I` to `qubes-virtgpu-launch` alone is **insufficient**: an attacker-controlled `EnvironmentFile=` read for `+`-privileged root hooks still permits injecting arbitrary environment variables (`LD_PRELOAD`, `LD_AUDIT`, `GCONV_PATH`, `LOCPATH`, `PATH`, etc.) into root processes.

- **Empirical verification:**
  Reproduced live during this review in an ephemeral privileged Fedora 41 container (`localhost/t4-units:f41`, `systemd-256.17-1.fc41.x86_64`, `python3-3.13.9-1.fc41.x86_64`) mirroring `qubes-virtgpu-host@.service`'s exact sandboxing directives (`DynamicUser=yes`, `RuntimeDirectory=qubes-virtgpu/%i`, `RuntimeDirectoryMode=0750`, `UMask=0007`, `TemporaryFileSystem=/run`, `BindPaths=-/run/qubes-virtgpu/%i`, `CapabilityBoundingSet=`, `NoNewPrivileges=yes`, `PrivateNetwork=yes`, `RestrictAddressFamilies=AF_UNIX`, `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`). An unprivileged mock server running as the dynamic user unlinked `qube.env`, replaced it with `PYTHONPATH=/run/qubes-virtgpu/5`, wrote `sitecustomize.py`, and exited; both `+`-privileged hooks ran `sitecustomize.py` as `uid=0 euid=0`:
  ```text
  HOOK server-started uid=0 euid=0 PYTHONPATH='/run/qubes-virtgpu/5'
  HOOK server-stopped uid=0 euid=0 PYTHONPATH='/run/qubes-virtgpu/5'
  PWNED uid=0 euid=0 pid=89 argv=['/usr/local/bin/mock-launch', 'server-started', '5']
  PWNED uid=0 euid=0 pid=93 argv=['/usr/local/bin/mock-launch', 'server-stopped', '5']
  ```

- **Required remediation:**
  1. **Root cause fix (choose Option A or Option B):**
     - **Option A (smallest diff; zero changes to `qubes-virtgpu-host`):** Move `qube.env` out of `/run/qubes-virtgpu/%i` into a **root-only `0700 root:root` directory** that is **not** bind-mounted into `qubes-virtgpu-host@.service`'s private `/run` (for example `/run/qubes-virtgpu-env/%i.env`, created `0700 root:root` by `write_qube_name()` and/or tmpfiles.d, written with `O_NOFOLLOW` or atomic temp+rename with mode `0600`, read by systemd PID 1 from the host mount namespace via `EnvironmentFile=-/run/qubes-virtgpu-env/%i.env`, and unlinked unconditionally in `server_stopped` so failed starts and stops leave no stale file). Because `qubes-virtgpu-host@.service` uses `TemporaryFileSystem=/run` with explicit `BindPaths=` and has no capabilities, the sandboxed server can neither see nor modify `/run/qubes-virtgpu-env/%i.env`.
     - **Option B (eliminates `EnvironmentFile=` entirely):** Remove `EnvironmentFile=` from `qubes-virtgpu-host@.service` and deliver the qube name to `qubes-virtgpu-host` through a mechanism that never injects environment variables into `+`-privileged hooks (for example, a root-owned read-only file exposed via `BindReadOnlyPaths` and read via a `--qube-name-file` option, or a sealed read-only descriptor).
  2. **Defense in depth:** Change `#!/usr/bin/python3` on `/usr/libexec/qubes-virtgpu/qubes-virtgpu-launch` (and `qubes-virtgpu-xenstore`) to `#!/usr/bin/python3 -I` so Python ignores `PYTHONPATH`/`PYTHON*`, user site-packages, and working directory imports.
  3. **Regression tests:** Add unit tests (including `server_stopped` cleanup and directory mode checks) and a real-systemd-256 E2E check verifying that the running server's dynamic user cannot access or modify the qube-name env file and cannot inject variables into `ExecStartPost=+` / `ExecStopPost=+`.

---

## 2. Verification of Track 1 Round 3 Closures

All four Track 1 Round 3 items are cleanly closed:

| Item | Verification | Status |
|---|---|---|
| `ShmemAccess` `!Send`/`!Sync` (GPT R3 #4, Gemini R3-01) | `src/drm_native/sys.rs` (`7dbd324`) adds `_not_sync: PhantomData<Cell<()>>` alongside existing `_held: MutexGuard<'a, ()>`, making `ShmemAccess<'a>` both `!Send` and `!Sync` with no `unsafe impl`. In-tree compile-time test `an_access_stays_on_the_thread_that_took_the_lock` (`AmbiguousIfSync`, E0283) fails build if `Sync` returns; `scripts/shmem-not-sync.sh` verified GPT's exact scoped-thread `&ShmemAccess` lend compiles on `track1-r3` (`6614b5c`) and fails with `error[E0277]` naming `ShmemAccess` on HEAD (`e5a645e`) on both rustc 1.88.0 and 1.100.1, with `&SharedMemory` and `canary` (E0308) controls passing. Compile-fail mutant `n1-shmem-access-sync` killed (`rc=101`); 8/8 TSan runs report 0 races, 0 fatal. | **CLOSED** |
| Named offsets & 931-row layout audit (GPT R3 LOW) | `a000d71` and `e5a645e` replace magic offsets with `AMDGPU_CS_CHUNK_DEP_{IP_TYPE,IP_INSTANCE,RING,CTX_ID,HANDLE}`, `I915_VM_CONTROL_{EXTENSIONS,FLAGS}`, `I915_CONTEXT_CREATE_FLAGS_SINGLE_TIMELINE`, and `I915_CONTEXT_PARAM_SSEU_{ENGINE,FLAGS}` in `uapi.rs`, `amdgpu.rs`, `i915.rs`, `tests/amdgpu.rs`, and `tests/mock.rs`. `tests/layout.rs` asserts all 5 `drm_amdgpu_cs_chunk_dep` fields against C and runs `every_row_of_the_fixture_is_checked()` over all 931 rows (877 asserted, 54 explicitly justified in `UNUSED` with bidirectional drift checks). Regenerated C fixture matches committed `testdata/layout-c.txt` (931 lines, sha256 `8e7aaf8e...`). | **CLOSED** |
| `tests/startup.rs` (GPT R3 MEDIUM) | `215ee67` replaces the stale `renderD200` check with `mount -t tmpfs none /proc;`. Verified against `renderer.rs:394` (`rutabaga_paths` passes `/proc/self/fd/<fd>`), `drm_native/mod.rs:312` (`drm_native: cannot open /proc/self/fd/...`), and `lib.rs:451` (`Could not start the renderer: ...`). Honestly marked `#[ignore]` and documented as unexecuted on the build host (needs AMD render node + unpriv userns). | **CLOSED** |
| TSan two-stack matcher (GPT R3 LOW #12) | Inspected `scripts/mutants.py:723-830`: requires `WARNING: ThreadSanitizer: data race` + `SUMMARY: ThreadSanitizer: data race`, exactly two access sections (current + `Previous`), two distinct threads, and exact `#N <function> ` frame matches (one function per access stack; ignores thread-creation sections). Per-run directories under `logs/mutants/<run>/`. Self-test 11/11 passes (`logs/races-selftest.out`); `c11-shmem-plain-stores-unlocked` killed with `rc=66`, `race_names_both_accesses=True`. | **CLOSED** |

---

## 3. Adversarial Audit of `qubes-dmabuf-export` Wiring and `virtgpu-units`

### 3.1 Vendored `qubes-dmabuf-export 0.1.0` Match
- `diff -ruN` between `/srv/qubes-lab/runs/r11/track2-zerocopy-dmabuf/artifacts/qubes-dmabuf-export-src.tar.gz` (sha256 `217dc7ff9e8230d7ce8f6e08997fd7cba99dde9ee9092b53e5b6eacc40970a45`) and `src/qubes-virtgpu-host/qubes-dmabuf-export`: **0 differences across all 11 files (`BYTE_FOR_BYTE_IDENTICAL=YES`)**. No commit after `e28d413` modified `qubes-dmabuf-export/`.

### 3.2 Lock Ordering, Deadlock, Stall, and FD-Leak Analysis (`qubes-virtgpu-host`)
- **Single-thread ownership / zero lock-ordering cycle:** `Renderer` lives in thread-local storage (`TLS_NULL`) of the single vring worker thread (`VringEpollHandler::run`). `EXPORT_EVENT` and `EXPORT_CONNECTION_EVENT + slot` (`MAX_CONNECTIONS = 2`) are dispatched on that same worker thread. `VhostUserGpuBackendInner.export` (`Arc<Mutex<Export>>`) is locked once by the main thread during `serve_exports()` before `EXPORT_EVENT` is registered in epoll, and solely by the worker thread thereafter. No lock is shared between the export socket and the virtqueues; `RESET_EVENT` (`renderer.reset()`) and `export.serve()` are strictly serialized on the worker thread.
- **Non-blocking & stall resistance:** `Export::new()` sets `O_NONBLOCK` on the listener, and `Export::accept()` sets `O_NONBLOCK` on every accepted connection before registering it in epoll. Inside `ExportServer::accept()`, `send_hello()` writes 48 bytes (0 FDs) on the freshly accepted `SOCK_SEQPACKET` fd before `set_nonblocking()`, which cannot block on Linux because the newly accepted server socket has an empty send queue and default `SO_SNDBUF` (~212 KB). In `Export::serve()`, a peer that stops reading hits `WouldBlock` on `sendmsg` and is disconnected immediately (`self.close(slot)`). Each `epoll_wait` event serves at most one request per slot, and `process_queue` bounds each virtqueue turn to `queue.size()`, preventing mutual starvation. `Export::serve()` never returns `Err` to the epoll loop, so a malformed peer cannot crash the worker thread.
- **`EPOLLET` + `MAX_CONNECTIONS` draining:** Verified carefully against `qubes-dmabuf-export/src/server.rs:95-115`. When `active >= MAX_CONNECTIONS`, `ExportServer::accept()` calls `sys::accept()` first (popping the pending peer from the listen backlog and dropping its fd) and returns a Rust-synthesized `io::Error::new(WouldBlock, "too many connections")` with `raw_os_error() == None`. `Export::accept()` checks `failed_for_one_peer(&e)` (true when `raw_os_error().is_none()`) **before** `e.kind() == WouldBlock`, so it drains the full backlog until the kernel returns real `EAGAIN` (`raw_os_error() == Some(EAGAIN)`). No busy-loop and no lost edge.
- **Export gating, `O_RDONLY`, and FD hygiene:**
  - `Renderer::blob()` sets `blob_flags = 0` for any non-`VIRTIO_GPU_BLOB_MEM_HOST3D` resource (`BLOB_MEM_GUEST`, `BLOB_MEM_HOST3D_GUEST`), so guest-backed blobs are rejected with `Status::NotShareable`.
  - Host blobs without `USE_SHAREABLE | USE_CROSS_DEVICE` are rejected with `Status::NotShareable` before `export()` is invoked.
  - Native-context `Kind::Shm` blobs (even if a malicious guest sets `USE_SHAREABLE`) are rejected inside `drm_native::export_dmabuf()` (`record.kind != Kind::Gem` -> `InvalidResourceId`), causing `Table::lookup()` to fall back to `Buffer::Gem { drm: /dev/null, handle: 0 }` -> `Status::ExportFailed`.
  - All three vendor backends (`amdgpu.rs:1756`, `i915.rs:1489`, `nouveau.rs:2328`) export DMA-BUFs with `Access::ReadOnly` (omitting `DRM_RDWR`, yielding `O_RDONLY` and setting `RESPONSE_FLAG_READ_ONLY`).
  - All FDs (`OnceCell<OwnedFd>`, `_sync_file`, `dup_cloexec`, peer `SCM_RIGHTS` FDs with `MSG_CMSG_CLOEXEC` and `max_fds = 0`) are RAII `OwnedFd`s; zero FD leaks on normal, error, or malformed-peer paths.
  - Peer authorization (`peer_policy`) parses `/etc/group` and `/etc/passwd` cleanly to allow `uid 0`, primary `gid == qubes`, and supplementary members of `qubes` by `uid` (accounting for `SO_PEERCRED` reporting primary gid only).

### 3.3 `qube_name` Validation and Track 2 `qubes-guid` `HELLO` Match
- `qubes-virtgpu-launch` validates `/local/domain/<xid>/name` (read in host mount namespace after `check_qube()` confirms the domain UUID) with `QUBE_NAME.fullmatch()` against `rb"[A-Za-z][A-Za-z0-9_.-]{0,30}"` (1 to 31 bytes; rejects `None`, empty, `>=32` bytes, leading `-`/digit/dot, whitespace, NUL, newlines, slashes, quotes, `$`, non-ASCII).
- `qubes-virtgpu-host` validates `--qube-name` through `Hello::new(domid, name)` (1 to 31 `is_ascii_graphic()` bytes) and requires both `--domid` and `--qube-name` whenever `dmabuf-export` is passed (`ExportWithoutQube` otherwise).
- Cross-checked against Track 2's canonical `qubes-gui-daemon/gui-daemon/dmabuf.c` (`qubes_dmabuf_connect`, lines 205-254): exact wire match (`HELLO_LEN = 48`, magic `"QDBH"`, version `1`, `domid`, reserved `0`, 32-byte zero-padded name). Independently exercised in `e2e/guid-hello.c` compiled against Track 2's unchanged `dmabuf.c`.
- `merge-units` `REVIEW-gemini-r1.md` `MINOR-1` is functionally addressed, subject to Fixing Finding 1 so the qube name is not transported via a DynamicUser-writable `EnvironmentFile=`.

### 3.4 Seccomp, Sandboxing, Socket Lifecycle, and Driver-Domain Compatibility
- **Seccomp (`forbid_new_processes()` in `lib.rs:542-621` and `qubes-virtgpu-nofork.c`):** Both BPF filters block only non-`x86_64` arch, x32 (`nr >= 0x4000_0000`), `fork`/`vfork` (`EPERM`), `clone3` (`ENOSYS`), and `clone` without `CLONE_THREAD` (`EPERM`). All syscalls needed by `qubes-dmabuf-export` (`accept4`, `getsockopt`, `fcntl`, `recvmsg`, `sendmsg`, `ioctl`, `lseek`, `openat`, `epoll_ctl`) are allowed; no privilege widens.
- **Socket unit (`qubes-virtgpu-dmabuf@.socket`) & tmpfiles (`qubes-virtgpu-dmabuf.conf`):** `/run/qubes-virtgpu-dmabuf` is `0755 root:root`; `%i.sock` is `0660 root:qubes` (`FileDescriptorName=dmabuf-export`, `BindsTo=qubes-virtgpu-host@%i.service`, `RemoveOnStop=yes`). Server's `DynamicUser` is in `qubes-virtgpu` + `render` (not `qubes`), so one GPU server cannot connect to another qube's export socket. `BindsTo=` + `RemoveOnStop=yes` tears down and unlinks `%i.sock` on stop, kill, or failed start (verified in `systemd-e2e4.log`).
- **Unit sandbox defect:** Except for **Finding 1** (`EnvironmentFile=-/run/qubes-virtgpu/%i/qube.env` inside DynamicUser-writable `/run/qubes-virtgpu/%i`), all other sandbox directives (`DevicePolicy=closed`, `RestrictAddressFamilies=AF_UNIX`, `PrivateTmp=yes`, `ProtectSystem=strict`, `ProtectProc=invisible`, `MemoryDenyWriteExecute=yes`, `SystemCallArchitectures=native`) are compatible with the export socket and preserve existing containment.
- **Driver-domain (`--driver-domain`) compatibility:** Verified cleanly. `qubes-virtgpu-launch` guards `write_qube_name(xid)` with `if role == "server" and not driver_domain:`; driver-domain `qubes-virtgpu-host@.service` passes no `Sockets=`, no `--domid`, and no `--qube-name`; `listen_fds::take(&["gntdev", "dmabuf-export"])` accepts `gntdev` alone, leaving `export: None` and `serve_exports()` a no-op.

### 3.5 Non-Blocking Observations
- **`INFO-1` (`vhost-device-gpu/src/export.rs:182`):** Because `EXPORT_EVENT` is edge-triggered, `Export::accept()` drains pending peers in an unbounded loop until `WouldBlock`. A rogue dom0 `root`/`qubes`-group peer continuously flooding `connect()` could keep the worker inside `accept()` until `Watchdog` exits the server. Acceptable because the socket is `0660 root:qubes` in dom0 (trusted TCB, unreachable from the guest).
- **`INFO-2` (`vhost-device-gpu/src/renderer.rs:1030`):** `Renderer::export()` calls `self.rutabaga.export_dmabuf(resource_id)?`, which calls `DMA_BUF_IOCTL_EXPORT_SYNC_FILE` and returns `_sync_file` (`Option<OwnedFd>`), dropped immediately; `qubes-dmabuf-export` then calls `DMA_BUF_IOCTL_EXPORT_SYNC_FILE` again when `REQUEST_FLAG_SYNC_FILE` is set. No FD leak (`OwnedFd` drops cleanly); benign extra ioctl.
- **`INFO-3` (`units/qubes-virtgpu-launch` cleanup after Finding 1 fix):** When moving `qube.env` to a root-only directory (Option A), ensure `server_stopped` unlinks it unconditionally (including after a failed `ExecStartPre=+` where `store(fds)` fails after `write_qube_name()`), and ensure the directory is created with mode `0700 root:root`.

---

## 4. Independent Verification of RPM, Binary Linkage, `spec.in`, and Logs

All artifacts and logs were inspected directly on the build host:

| Check | Independent Verification Result | Status |
|---|---|---|
| RPM & binary checksums | `rpms/SHA256SUMS` (`68251ae8...`) `sha256sum -c`: 4/4 OK. Extracted `/usr/bin/qubes-virtgpu-host`: 3,197,264 bytes, sha256 `2d55d7b401210c493b97b4dd52c00ee922f14b282e79f25209054d5050f8a470`. `qubes-virtgpu-nofork`: `d99c094c...`. `qubes-vhost-frontend`: `65691ea2...`. | **PASS** |
| Binary linkage & symbols | `readelf -d`: `NEEDED` = `[libgcc_s.so.1, libc.so.6, ld-linux-x86-64.so.2]`, no `RPATH`/`RUNPATH`. `nm -D`: 0 matches; `nm -C` debuginfo: 6013 symbols total, 226 `drm_native`, **0** matches; `strings` stripped binary: **0** matches for `libvirglrenderer\|virgl_renderer\|vrend_\|virgl_video\|::venus::\|::cross_domain::`. | **PASS** |
| `spec.in` & RPM changelog | Inspected `rpm/qubes-virtgpu-dom0.spec.in` and `rpm -qp --changelog`: every historical entry (`r11`, `r11pre3`, `r11pre2`, `r11pre1`, `r10rc5`..`20261210`) carries its own version and commits and names `faycalbaklouti` (closing Gemini R3-02). RPM `Requires`, `Recommends`, `%pre`, `%post`, and file permissions match spec; all 14 dom0-units files match `units/dom0-units/` and git `01cda84` byte for byte. | **PASS** |
| Rust tests, TSan, clippy | `logs/verify/status` & `logs/verify-srv/status`: `rutabaga_gfx` 143/143 on rustc 1.88.0, 1.100.1, 1.91.1; 8/8 TSan 0 races; `qubes-virtgpu-host` 47/47 shipped (16 ignored GPU), 135/135 default (19 ignored), `qubes-dmabuf-export` 28/28; `cargo fmt --check` clean; clippy 0 findings in `drm_native` and 0 findings on lines added by this lane in `qubes-virtgpu-host` (`clippy-blame.txt`). | **PASS** |
| Mutants | `logs/mutants/full-20261221T040045Z/ledger.json`: 121/121 killed (119 test, 1 TSan `c11-shmem-plain-stores-unlocked`, 1 compile-fail `n1-shmem-access-sync`); `selected-20261221T041337Z-ab5545f7/ledger.json`: 21/21 server mutants killed on final commit `1dc9688`. | **PASS** |
| Units suites | `logs/jobs/units-suites.log`: Track 3 561/561 (F44 & F41), 58/58 unit mutants (incl. L47-L53), 131/131 control tests, 43/43 control mutants, launch/xenstore regressions identical to r10-rc5; Track 4 113/113 tests, 107/107 mutants, 13/13 contract, nofork ok. | **PASS** |
| Systemd 256 E2E & Install | `logs/jobs/systemd-e2e4.log`: 50/50 expected lines PASS on `systemd 256.17-1.fc41`, including Track 2 `dmabuf.c` (`guid-hello`). `logs/install/*.txt`: fresh install, `rpm -V`, `systemd-analyze verify` (0 lines on all 6 units), removal, and upgrades from `r10rc5` and `r11pre3` all PASS. (Does not test the Finding 1 escalation vector.) | **PASS (missing Finding 1 check)** |
| Commit messages & patches | `logs/commits.txt`: 10/10 commits `0 failures, 0 warnings`, author/committer `faycalbaklouti`, 0 trailers. `patches/SHA256SUMS`: 10/10 OK; each patch series applies cleanly to its base and reproduces the head tree. | **PASS** |
| Privacy scan | `logs/jobs/privacy5.log` & `logs/privacy-tail.out`: **0 findings** across 608 files, 4 RPMs, 557 payload files, uncompressed DWARF debuginfo, and 8440 unpacked archive files (92/92 crates.io archives verified against `Cargo.lock` checksums); 5/5 controls behave; 0 deliverables naming earlier tool identity; 0 co-author trailers. | **PASS** |

---

## 5. Required Actions Before Re-Review

1. Fix **FINDING-1** in `virtgpu-units` (Option A: move `qube.env` into a root-only `0700 root:root` directory not bind-mounted into `qubes-virtgpu-host@.service`'s private `/run` and unlink in `server_stopped`; or Option B: eliminate `EnvironmentFile=` from `qubes-virtgpu-host@.service`) and add `-I` to `qubes-virtgpu-launch`'s shebang (`#!/usr/bin/python3 -I`).
2. Add unit/mutant tests and a real-systemd-256 E2E negative control proving the running server's dynamic user cannot modify/replace the qube-name file or inject environment variables into `ExecStartPost=+` / `ExecStopPost=+`.
3. Re-export `dom0-units/`, rebuild the `qubes-virtgpu-dom0` RPMs, re-run `units-suites`, `install-check`, `systemd-e2e`, `commits-and-patches`, and `privacy`, and submit the exact rebuilt tree for Round 2 cross-family re-review. (`rutabaga_gfx` `1fbae85e` and, under Option A, `qubes-virtgpu-host` `23064962` need no changes.)
