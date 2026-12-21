# Cross-Family Security and Correctness Review (Round 2 — Gemini 4 Neon)

- **Scope:** Round 2 of the unified `r11` `qubes-virtgpu-dom0` integration at `/srv/qubes-lab/runs/r11/integrate-virtgpu-dom0/` on the build host (`HANDOFF.md` sha256 `f2d023548a2d0af6775492183c3af9ff8ead907ba1ba77786bc183934752db08`).
- **Reviewer model:** Gemini 4 Neon (`gemini-neon`), independent cross-family verification of Claude Opus 5.5's Round 2 changes against Round 1 (`r11-integrate-r1`).
- **Reviewed trees & artifacts:**
  - `src/rutabaga_gfx`: unchanged from Round 1 (`e5a645ee4d9e694c0f421dacc3d4353dc16916a8`, tree `1fbae85e67354e10fa1eef815c3545229b9494cb`, already `PASS`).
  - `src/virtgpu-units`: `r11-integrate-r1` (`01cda84`) -> `838fe1ff7a850eeb4dc8b21c9cf9138cabde9012`, tree `edd0f7525b0d027894fe44b96768a348a1e1fbdb` (`f20e673`, `92b7e64`, `838fe1f`).
  - `src/qubes-virtgpu-host`: `r11-integrate-r1` (`1dc9688`) -> `dec68d7ca3db487254849c867096947dddcb356c`, tree `92de8573385bb8070c507b1e446ce8d0acc45c67` (`2234f97`, `d0d5a74`, `63b368e`, `8ecf274`, `74c349c`, `dec68d7`).
  - `rpms/qubes-virtgpu-dom0-0^20261221.0728-1.r11.virtgpulab1.fc41.x86_64.rpm` (`48129e59ca9fd2b18c890a2e364410c516f17b1b29e791736b6ed0e1236c0233`), `/usr/bin/qubes-virtgpu-host` (`06254626f3d58a5fdaad3efa73996581661567f5e3468aa7a09eaba72a17c911`), `rpms/SHA256SUMS` (`86762b302726f661645d2ace90ff7c449d23ebe92a2ec4ef49c467a2970493f5`).

## VERDICT: ACCEPT

**Summary:** Every Round 1 blocking and non-blocking finding from both Gemini 4 Neon and GPT 6.3 Astra is cleanly resolved on the exact built trees and packaged RPM. The Critical sandbox-escape vulnerability (`FINDING-1`) is eliminated at its root cause by moving the `EnvironmentFile=` into a root-only `0700` directory completely outside the server's private `/run` mount namespace, with `python3 -I` added as defense in depth across all three unit Python scripts and proven under real PID-1 `systemd 256.17-1.fc41` with working positive and negative exploit controls (Cases F, G, H). All three GPT R1 server/crate/harness fixes (`Buffer::OnDemand` export ordering + sync-file reuse, `accept4(SOCK_CLOEXEC | SOCK_NONBLOCK)`, level-triggered bounded accept batching, and test-scoped TSan race matching) are sound and verified. The rebuilt RPM (`48129e59...`) has zero `libvirglrenderer` linkage or forbidden symbols, passes every test, mutant, install, systemd-256 E2E, commit-message, and privacy gate, and is approved to advance to live Xen / bare-metal GPU testing.

Per-component status:
- `rutabaga_gfx` (`e5a645e`, tree `1fbae85e`): **ACCEPT** (unchanged since Round 1)
- `qubes-virtgpu-host` (`dec68d7`, tree `92de8573`): **ACCEPT**
- `virtgpu-units` (`838fe1f`, tree `edd0f752`) and built `r11` RPM (`48129e59...`): **ACCEPT**

---

## 1. Verification of Critical `FINDING-1` Closure (`virtgpu-units` `r11-integrate-r1..838fe1f`)

All elements of the remediation are verified in source, unit tests, mutants, extracted RPM files, and PID-1 `systemd-256` E2E output:

1. **Root-cause fix (`f20e673`):**
   - `QUBE_NAME_FILE` moved from `/run/qubes-virtgpu/{}/qube.env` (DynamicUser-owned `RuntimeDirectory`) to `/run/qubes-virtgpu-launch/qube-{}.env`.
   - `write_qube_name(xid)` enters the host mount namespace (`enter_host_namespace()`), validates the XenStore domain name (`[A-Za-z][A-Za-z0-9_.-]{0,30}`), creates `/run/qubes-virtgpu-launch` with `0o700` and enforces `os.chmod(directory, 0o700)` on every run, then opens the env file with `O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW | O_CLOEXEC` and mode `0o600`.
   - `qubes-virtgpu-host@.service` reads `EnvironmentFile=-/run/qubes-virtgpu-launch/qube-%i.env`. Its mount namespace uses `TemporaryFileSystem=/run` with explicit binds only for `/run/qubes-virtgpu/%i`, `/run/systemd/notify`, and `/run/qubes-virtio-gpu/%i`. Combined with `DynamicUser=yes`, `CapabilityBoundingSet=`, `NoNewPrivileges=yes`, `ProtectProc=invisible`, and `RestrictNamespaces=yes`, `/run/qubes-virtgpu-launch` is completely absent inside the server's sandbox and `root:root 0700` on the host.
   - `server_stopped()` calls `enter_host_namespace()` and `remove_qube_name(xid)` first, before `invocation(env)` or any step that can raise. `launch()` tracks `named = True` and removes the file in `except BaseException:` if `store(fds)` or a later step fails after `write_qube_name()`.
   - Unit test `test_the_servers_unit_reads_the_name_where_the_server_cannot_see_it` parses `qubes-virtgpu-host@.service` and enforces that no `RuntimeDirectory`, `BindPaths`, or `BindReadOnlyPaths` overlaps `os.path.dirname(QUBE_NAME_FILE)`.
   - Driver-domain mode remains unaffected (`if role == "server" and not driver_domain:`).

2. **Defense in depth (`92b7e64`):**
   - `units/qubes-virtgpu-launch`, `units/qubes-virtgpu-xenstore`, and `units/qubes-virtgpu-notify` all carry `#!/usr/bin/python3 -I` (verified both in git `838fe1f` and directly in the extracted RPM files).

3. **PID-1 `systemd-256.17-1.fc41` verification (`logs/r2/systemd-e2e.out`, 79/79 PASS):**
   - `e2e/standin-launch.py` installs with the packaged launcher's first line (`#!/usr/bin/python3 -I`) and dynamically imports and executes the packaged launcher's own `write_qube_name()` and `server_stopped()`.
   - **Case F (shipped unit + `attacker-server.py` as dynamic user):** `read`, `read-through-proc` (`/proc/1/root/run/qubes-virtgpu-launch/qube-5.env`), `unlink`, and `replace` all return `ENOENT`; `mkdir` returns `EACCES`. Both `+`-privileged hooks (`server-started`, `server-stopped`) run with `uid=0 isolated=1 QUBE_NAME=work-gpu PYTHONPATH=None INJECTED=None`, `F_PWNED 0`, and `name=absent` after stop.
   - **Case G (control: Round 1 `EnvironmentFile=` via drop-in, `-I` kept):** Planted `qube.env` reaches both root hooks (`QUBE_NAME=attacker PYTHONPATH=/run/qubes-virtgpu/5 INJECTED=yes`), while `isolated=1` prevents `sitecustomize.py` from executing (`G_PWNED 0`).
   - **Case H (control: Round 1 `EnvironmentFile=`, `-I` removed):** Reproduces Round 1's root code execution in both hooks (`H_PWNED 2`), proving the test harness genuinely exercises the exploit path.
   - **Case C & Case D lifecycle:** Stale file overwritten (`-rw------- root:root` in `drwx------ root:root`); removed cleanly on normal stop, `SIGKILL`, and post-write launcher failure; two successive starts of domain 5 with rename (`work-gpu` -> `personal`) remove the file in between and deliver matching `HELLO`s to Track 2's unchanged `dmabuf.c`.
   - **Units tests & mutants:** Track 3 573/573 on Fedora 44 and 41 (11 of 12 new tests confirmed failing on Round 1's `01cda84`), 69/69 unit mutants killed (including `L54`-`L64`), 131/131 control tests, 43/43 control mutants, Track 4 113/113 tests and 107/107 mutants; each of the 3 units commits passes both suites individually.

*Minor hygiene note (non-blocking):* In `write_qube_name()`, `os.open(path, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW | O_CLOEXEC, 0o600)` sets mode `0o600` on creation only; if a pre-existing file somehow had wider permissions, `os.fchmod(fd, 0o600)` would also tighten it. Because the parent directory is enforced `0o700 root:root` on every start and the file is unlinked on every stop, this has no security impact.

---

## 2. Verification of GPT R1's 3 Fixes (`qubes-virtgpu-host` `r11-integrate-r1..dec68d7` & `scripts/mutants.py`)

### 2.1 `Buffer::OnDemand` Export Ordering & Sync-File Reuse (`2234f97`, `63b368e`, `8ecf274`, `dec68d7`)
- `qubes-dmabuf-export` bumped cleanly to `0.2.0` (`bundled(crate(qubes-dmabuf-export)) = 0.2.0` reflected in RPM `Provides`). Verified independently that `patches/qubes-dmabuf-export/0001..0003` apply cleanly via `git am` onto Track 2's unchanged `0.1.0` tarball (`217dc7ff...`) and reproduce `src/qubes-virtgpu-host/qubes-dmabuf-export/` byte for byte (`CRATE_PATCH_MATCH=YES`).
- In `qubes-dmabuf-export/src/server.rs:export()`, the sequence is now strictly:
  1. `layout_end(req)?` (request shape/overflow check)
  2. `table.lookup(req.resource_id)` -> returns recorded `(size, blob_flags)` and a lazy `Buffer::OnDemand(Box<dyn FnOnce() -> io::Result<Exported> + 'a>)` closure without invoking the renderer
  3. `is_shareable_blob(resource.blob_flags)` -> `Status::NotShareable` (0 exports)
  4. `validate_layout(req, resource.size)` -> `Status::BadLayout` (0 exports)
  5. Only now invoke `export()`, then verify actual `sys::file_size(dmabuf)` against `validate_layout(req, size)` and check `sys::is_read_only(dmabuf)`.
  6. When `REQUEST_FLAG_SYNC_FILE` is set, reuse `Exported.sync_file` from `rutabaga.export_dmabuf()` instead of issuing a second `DMA_BUF_IOCTL_EXPORT_SYNC_FILE` ioctl; when not requested, `Option<OwnedFd>` drops cleanly with no FD leak.
- The Round 1 `/dev/null` placeholder (`no_buffer: File`) and `OnceCell<OwnedFd>` in `export.rs` are cleanly removed.
- Tests verified: `only_blobs_that_the_guest_created_shareable_are_exported` asserts `blobs.exports.get() == 2` (oversized resource 5 triggers `Status::BadLayout` with 0 additional exports), `a_buffer_smaller_than_its_blob_is_refused_after_its_export` verifies actual-size rejection after export, `the_sync_file_of_the_export_is_sent_only_when_asked` confirms reuse of the returned sync file (a `memfd`, which would fail `DMA_BUF_IOCTL_EXPORT_SYNC_FILE` if re-queried) and omission when unrequested, and crate tests `an_export_on_demand_runs_only_for_a_request_that_fits` / `the_sync_file_of_an_export_on_demand_is_sent_when_asked` cover the crate API directly.
- Note on "read-only" qualification: RPM description, `r11` changelog, and `export.rs` comments now accurately qualify read-only ("read-only, unless the guest made a buffer mappable as well").

### 2.2 Non-Blocking `accept4` Before `HELLO` (`d0d5a74`)
- `qubes-dmabuf-export/src/sys.rs:accept()` now calls `libc::accept4(..., libc::SOCK_CLOEXEC | libc::SOCK_NONBLOCK)`. Thus `conn.send_hello(&self.hello)` inside `ExportServer::accept()` executes on an already non-blocking socket, eliminating any reliance on default kernel `SO_SNDBUF` space, and `Export::accept()` no longer needs a post-accept `set_nonblocking()` call.
- `qubes-dmabuf-exportd` already polls connections via `wait_or_signal(conn.as_fd(), ...)` before `serve_one()`, so making accepted connections non-blocking does not break the standalone daemon (`qubes-dmabuf-export` tests 31/31 pass with `/dev/udmabuf`).
- Verified by `accepted_connections_are_non_blocking` in both the crate and `vhost-device-gpu/src/export.rs` (`F_GETFL & O_NONBLOCK != 0`) and mutant `s3`.

### 2.3 Level-Triggered Bounded Accept (`74c349c`) and Explicit `EMFILE` Tradeoff Evaluation
- `device.rs:serve_exports()` registers the export listener with `EventSet::IN` (level-triggered, replacing `EventSet::IN | EventSet::EDGE_TRIGGERED`). `Export::accept()` loops `for _ in 0..ACCEPTS_PER_EVENT` (`16`). Per-peer errors (`failed_for_one_peer`, including over-`MAX_CONNECTIONS` and policy refusals) consume one of the 16 slots and `continue`; `WouldBlock` and system errors (`EMFILE`, `ENFILE`, `ENOMEM`) `break` out of the batch.
- Under normal operation and connection floods from dom0 peers, this strictly improves fairness over Round 1: a flood of 35+ peers is drained in batches of 16 interleaved with virtqueue events (`a_flood_of_peers_is_taken_a_batch_per_event`, `every_peer_of_a_flood_gets_an_answer`), and no edge can be permanently lost if an accept batch exits early on a transient error.
- **Explicit evaluation of the `EMFILE` / `ENFILE` tradeoff (`HANDOFF.md` Section 9):**
  - *Exact mechanism:* `qubes-virtgpu-host@.service` sets `LimitNOFILE=65536`, while `renderer.rs` sets `MAX_RESOURCES = 65536` (`1 << 16`). A malicious guest can create ~65,500 `VIRTIO_GPU_BLOB_MEM_HOST3D` blobs with `USE_MAPPABLE` or `USE_SHAREABLE`: each non-shareable mappable blob retains an exported `RutabagaHandle` FD in `VirtioGpuResource.export` (`renderer.rs:917`), and each shareable blob retains an `Arc<RutabagaHandle>` FD in `RutabagaResource.handle` (`rutabaga_core.rs:1171`), letting a guest deliberately exhaust the server's `LimitNOFILE=65536` FD table.
  - *What happens on `EMFILE` under level-triggered epoll:* If a dom0 peer (`qubes-guid` or another `qubes`-group client) connects while the server's FD table is full, the listener stays readable in the kernel listen queue, `accept4()` fails with `EMFILE`, `Export::accept()` logs a warning and returns `Ok(())` without consuming the queued connection, and `VringEpollHandler::run()` immediately wakes again on `EXPORT_EVENT`. Because `accept_exports()` returns quickly each iteration, `Watchdog` (`COMMAND_BUDGET = 60 s` per single event) is reset on every turn and does **not** kill the server. The worker thread spins at 100% of one dom0 CPU core emitting `warn!()` (rate-limited by journald) until either `qubes-guid` times out (`QUBES_DMABUF_SERVER_TIMEOUT_MS`) and closes its connecting socket (note: on Linux `AF_UNIX`, a pending unaccepted connection remains in the accept queue even after the client closes it, so `accept4()` still returns `EMFILE` until an FD is freed!) or the guest frees a resource / the qube is stopped. Virtqueue commands continue to be interleaved in the same `epoll_wait` batch so the qube does not deadlock, and other qubes' GPU servers are isolated in their own processes, but the spinning thread consumes a dom0 core.
  - *Severity & disposition (**NON-BLOCKING LOW**, tracked with the existing `LimitNOFILE` follow-up):*
    1. Triggering the spin requires a guest to create ~65,500 live host GPU blobs (near `MAX_RESOURCES`, already subject to GPU VRAM/GTT limits) *and* a dom0 `qubes`-group peer to connect to the export socket at that moment; in normal Qubes lifecycle `qubes-guid` connects once at qube startup (`offer_gpu_buffers()` in `xside.c:4711`) before guest apps allocate tens of thousands of blobs.
    2. Raising `LimitNOFILE` in `qubes-virtgpu-host@.service` above `MAX_RESOURCES` + headroom (for example `131072` or `262144`, already an open item since `merge-units` because of Track 1's 140,000-FD test) eliminates guest-triggered `EMFILE` entirely without adding backoff complexity to `Export::accept()`.
    3. Switching back to edge-triggered would lose `EMFILE` recovery once FDs free up and reintroduce batch-boundary wake hazards; keeping level-triggered + `ACCEPTS_PER_EVENT = 16` is the right design for `r11`, with raising `LimitNOFILE` (or adding an `EMFILE` throttle/listener-pause if `LimitNOFILE` stays at `65536`) as a clean follow-up.

### 2.4 TSan Test-Scoped Race Matcher (`scripts/mutants.py`)
- Inspected `scripts/mutants.py:780-818`: `running_test(log)` tracks `TEST_LINE` (`^test (\S+) \.\.\.(?: (.*))?$`) and `RESULT` (`(ok|FAILED|ignored)\b`) line by line up to the start offset of each `WARNING: ThreadSanitizer: data race` report, and `races()` accepts a report only when `running_test(text[:start]) == test` (and still requires the `SUMMARY`, two distinct threads, two access sections, and exact `#N <function> ` frames in each).
- Verified `logs/races-selftest-r2.out` (12/12 PASS, including GPT's case where the intended test finished `ok` and another test started before the race report), `logs/r2/old-matcher.txt` (Round 1 matcher `True` -> Round 2 matcher `False`), `logs/r2/mutants-check.log` (`CHECK 128/128 apply`), and `logs/mutants/selected-20261221T073301Z-b680d58d/ledger.json` (`c11-shmem-plain-stores-unlocked` killed with `rc=66`, `race_names_both_accesses=True`).

---

## 3. Independent Verification of Rebuilt RPM, Linkage, Tests, Commits, and Privacy

All Round 2 deliverables and logs were verified directly on the build host:

| Check | Independent Verification Result | Status |
|---|---|---|
| RPM & binary checksums | `rpms/SHA256SUMS` (`86762b30...`) `sha256sum -c`: 4/4 OK. `qubes-virtgpu-dom0-0^20261221.0728-1.r11.virtgpulab1.fc41.x86_64.rpm` (`48129e59...`). Extracted `/usr/bin/qubes-virtgpu-host`: 3,197,248 bytes, sha256 `06254626f3d58a5fdaad3efa73996581661567f5e3468aa7a09eaba72a17c911`; `qubes-virtgpu-launch`: `f0f3c8a7...`; `qubes-virtgpu-nofork`: `ac55809f...`; `qubes-vhost-frontend`: `65691ea2...`. All modified unit/script files in the RPM match git `838fe1f` byte for byte (`cmp -s`). | **PASS** |
| Binary linkage & forbidden symbols | `readelf -d`: `NEEDED` = `[libgcc_s.so.1, libc.so.6, ld-linux-x86-64.so.2]`, zero `RPATH`/`RUNPATH`. `nm -D`: **0** matches; `nm -C` debuginfo: 6,013 total symbols, 226 `drm_native`, **0** matches; `strings` on stripped binary: **0** matches for `libvirglrenderer\|virgl_renderer\|vrend_\|virgl_video\|::venus::\|::cross_domain::`. `rpm-verify.out`: 28/28 PASS. | **PASS** |
| RPM `%check`, `Provides`, & `%changelog` | `logs/rpmbuild.log` `%check`: 51 passed (`48 + 1 + 2`), 0 failed, 16 ignored (GPU), built offline in Fedora 41 (`_buildhost reproducible`). `rpm -qp --provides`: `bundled(crate(qubes-dmabuf-export)) = 0.2.0`. `rpm -qp --changelog`: `r11` entry reflects Round 2 commits (`dec68d7ca3db`, `838fe1ff7a85`), read-only qualification, root-only env dir, and `python3 -I`; all historical preview entries (`r11pre3`, `r11pre2`, `r11pre1`, `r10rc5`..) remain intact. | **PASS** |
| Rust tests, clippy, & mutants | `logs/verify-srv/status`: shipped 51 passed / 16 ignored, default 140 passed / 19 ignored on rustc 1.100.1 and Fedora 41 1.91.1; `qubes-dmabuf-export` 31/31 with `/dev/udmabuf`; each of the 6 Round 2 server commits builds and passes standalone (182..191 passed). `cargo fmt --check` clean; `clippy-blame.txt` 0 findings on lines from this lane; crate clippy clean (`-D warnings`). Mutants: 28/28 server mutants killed (`f4c9ccd3`) + `c11` TSan killed (`b680d58d`); `128/128` edits apply. | **PASS** |
| Units suites & install check | `logs/jobs/r2-units.log`: Track 3 573/573 (F44 & F41), 69/69 unit mutants, 131/131 control tests, 43/43 control mutants, r10-rc5 regressions identical, 13 pre-fix failure controls verified; Track 4 113/113 tests, 107/107 mutants, 13/13 contract, nofork ok; all 3 units commits pass individually. `logs/r2/install-check.out`: 39/39 PASS (fresh install, `rpm -V`, `systemd-analyze verify` 0 lines on all 6 units, removal, upgrades from `r10rc5` and `r11pre3`). | **PASS** |
| Systemd 256 E2E | `logs/r2/systemd-e2e.out`: 79/79 PASS on `systemd 256 (256.17-1.fc41)`, covering socket activation, lifecycle, Track 2 `dmabuf.c` (`guid-hello`), rename across starts, and Finding 1 positive/negative controls (Cases F, G, H). | **PASS** |
| Commit messages & patches | `logs/commits.txt`: 19/19 commits `0 failures, 0 warnings` in `style-check --kind commit-msg`, author/committer `faycalbaklouti`, 0 trailers. `patches/SHA256SUMS` (`a4541d4b...`): 22/22 OK; all four patch series apply cleanly and reproduce their target trees. | **PASS** |
| Privacy scan | `logs/jobs/r2-privacy.log` (`rc=0`), `logs/r2/privacy-handoff.out`, `logs/r2/privacy-tail.out`: **0 findings** across 1,246 files, 8 RPMs (Round 1 + Round 2), 1,114 RPM payload files, 16,880 unpacked archive files (92/92 crates.io archives matched byte for byte against `Cargo.lock` checksums), and uncompressed DWARF debuginfo; 5/5 controls behave; 0 deliverables name the earlier tool identity; 0 co-author trailers. | **PASS** |

---

## 4. Non-Blocking Follow-Up Note (For Live Integration)

1. **`INFO-1` (`LimitNOFILE=65536` vs. `MAX_RESOURCES=65536` + level-triggered `EMFILE`):** As analyzed in Section 2.3 and already open since `merge-units`, raising `LimitNOFILE=` in `qubes-virtgpu-host@.service` above `MAX_RESOURCES` + per-context/runtime headroom (e.g., `131072` or `262144`) both unblocks Track 1's 140,000-FD headroom test and prevents a guest from pushing the server into `EMFILE` on the level-triggered export listener.
2. **Scope reminder:** As `HANDOFF.md` states, no test here ran on Xen or on real GPU hardware (`Buffer::OnDemand` with a real native-context DMA-BUF, `qubes-guid` with a real X server, and the ignored AMD startup test remain to be exercised in the live bare-metal Qubes R4.3 test window).
