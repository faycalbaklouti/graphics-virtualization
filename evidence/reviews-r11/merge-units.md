# Cross-Family Security and Correctness Review: r11 `merge-units` & `qubes-virtgpu-driver-domain` 1.0-2 (Round 1)

- **Reviewer:** Gemini 4 Carbon (`gemini/gemini-4-carbon`, strictly read-only cross-family review)
- **Author under review:** Claude Opus 5.5
- **Date:** 2026-12-21
- **Run directory:** `/srv/qubes-lab/runs/r11/merge-units/`
- **Reviewed artifacts and verified digests:**
  - `HANDOFF.md`: SHA-256 `8a9a1bda381eadde3d9793702b33d924806704d910cd17cade156e18acd7bba6`
  - `src/virtgpu-units`: HEAD `50e719c1e6a3d97db811b799864075103b50e831`, tree `3437b3053593f7b89db0f2aecaff365c3f49c897` (12 commits, clean working tree)
  - `src/qubes-virtgpu-driver-domain`: HEAD `590d6b710802a5df42d25b5ef72937528d90d053`, tree `e3ca3784f5e2adbb406b61eeae31a4d911220047` (6 commits, clean working tree)
  - `dom0-units/MANIFEST.tsv`: SHA-256 `60618db8e20db6d5e8b0b51d6fa7a91d0eb32e8ce742b179995c37f5b3e9f771`
  - `dom0-units/SHA256SUMS`: SHA-256 `afed79e7dc627deb4c77de992e77d08d67ad26fb0037c972cda5c9ed781212b6` (all 15 files + manifest verified bit-identical to `virtgpu-units` `50e719c` contents and modes)
  - `rpms/qubes-virtgpu-driver-domain-1.0-2.fc44.noarch.rpm`: SHA-256 `c226680c88833d756b11044ac9ba00f27ff2cd0dacb18d5d469dd4d913c72aab`
  - `rpms/qubes-virtgpu-driver-domain-1.0-2.fc44.src.rpm`: SHA-256 `562becd92e1acb9f192366b4d73be6b8c690e4d2ddb4c90fcbf31602b4cce18c`

VERDICT: ACCEPT

---

## 1. Three-Way Merge Integrity, Mode Preservation, and Moved Tests

### 1.1 Provenance of Base and Carry Commits
Independent blob and tree comparison against the upstream reviewed directories confirmed exact carry integrity before the merge:
- `c383a57` (`r10-rc5` tag in `virtgpu-units`) matches the 8 carried files of `ref/r10rc5-carried`.
- `7299f04` (`track4` branch) matches all 8 unit/source entries in `/srv/qubes-lab/runs/r11/track4-gpuhang-zero-framing/units/SHA256SUMS` and all 70 Track 4 test files.
- `f7e1d2e` (`track3` branch) matches all 6 files of `/srv/qubes-lab/runs/r11/track3-sys-gpu/driver-domain/src/virtgpu-units` commit `7d8050c` by git blob hash and file mode, altering no other path.
- In `src/qubes-virtgpu-driver-domain`, carry commits `1010c87` and `09e57f3` match the reviewed Track 3 trees `ac27784` (`353e1e6e...`) and `16403a3` (`5e4ab070...`) identically.

### 1.2 AST Definition Audit (`verify-merge.txt` and top-level non-def AST nodes)
Re-running `scripts/verify_merge.py` independently against `c383a57` (base), `7299f04` (ours / Track 4), `f7e1d2e` (theirs / Track 3), and `5e099bb` (merged) exited `0` with:
- 104 definitions changed by Track 4 only, preserved verbatim
- 19 definitions removed by Track 4, absent in merged
- 41 definitions changed by Track 3 only, preserved verbatim
- 2 definitions removed by Track 3, absent in merged
- 76 definitions identical on both sides, preserved verbatim
- 10 hand-resolved definitions, 0 unexpected differences

Because `verify_merge.py` inspects `FunctionDef`, `ClassDef`, `Assign`/`AnnAssign`, and `Import`/`ImportFrom` nodes, top-level `Expr` (module docstring), `Try` (`try: import xen.lowlevel.xc, xen.lowlevel.xs except ImportError: xen = None`), and `If` (`if __name__ == "__main__":`) nodes were also audited directly across `c383a57`, `7299f04`, `f7e1d2e`, `5e099bb`, and `50e719c`:
- The optional `xen` import block from Track 3 is intact, and `check_mode(driver_domain)` still fails closed in dom0 mode when `xen is None`, and fails closed in `--driver-domain` mode when `/proc/xen/capabilities` is unreadable or contains `control_d`.
- The merged module docstring accurately combines Track 4's kernel-owner zero-framing attribution rules and Track 3's `--driver-domain` contract.
- At final HEAD `50e719c`, re-running `verify_merge.py` confirms that the only further definition changes after `5e099bb` are `frontend_gone` and `queue` (the Finding 1 and `--job-mode=fail` fixes; comment-only edit on `RENDER_NODE`).

### 1.3 Audit of the 10 Hand-Resolved Definitions and Mode Isolation
Every hand-resolved definition in `qubes-virtgpu-launch` was audited line by line for cross-mode interference and privilege/framing regressions:
1. `server_started(xid, env, driver_domain=False)`: Keeps Track 4's full readiness, readable hang-source coverage (`render_sources() & set(unreadable)`), `unit_process(unit, started, pid)` pidfd validation, `DYNAMIC_UIDS` check, and cgroup-reuse refusal (`cgroups_seen()`), while replacing `if domain_uuid(xid) != qube:` with `check_qube(xid, qube, driver_domain)`. Default `driver_domain=False` preserves dom0 Xen UUID verification; `--driver-domain` trusts `qubes.VirtGPUControl`'s canonical UUID record and logs that fact.
2. `server_stopped(xid, env, driver_domain=False)`: Keeps Track 4's lock and monotonic exit recording; logs `"which a driver domain cannot block"` when `run["verdict"] and driver_domain`, and `"asked qubesd to block"` in dom0.
3. `systemctl(*args, timeout=QUBESD_TIMEOUT)`: Combines Track 3's configurable `timeout=` parameter (required by `frontend_gone()`'s bounded `HOOK_STEPS = (4, 7)` retry budget) with Track 4's `except subprocess.TimeoutExpired: raise LaunchError(...)`, which `retried()` catches cleanly alongside `SubprocessError`.
4. `Observer.__init__(self, driver_domain=False)`: Preserves all Track 4 state (`ignored`, `handled`, `cleared`, `failures`, `next_try`, `said`, `unreadable`, `is_ready`, `pruned`, `history`) and adds `self.driver_domain`.
5. `Observer.request(self, dest, feature, value, kind=None)`: Single choke point for all observer qubesd requests. In dom0 (`driver_domain=False`), returns `new_request(dest, feature, value, kind)`. In a driver domain (`driver_domain=True`), logs `<1>qubes-virtgpu-launch: a driver domain cannot set features: dom0 would set {feature} of {dest} to {value}` and returns `None`.
6. `Observer.attribute()`: Calls `self.request(...)` instead of `new_request(...)` under `runs_locked()`. In a driver domain, `run["verdict"]` is still recorded, `run["request"]` is `None`, `kill_run(started, run)` still SIGKILLs the blamed server, and `self.blamed()` still tracks multi-qube hang windows.
7. `Observer.alarm()`: Logs the `<1>` alert line to stderr, calls `self.request("dom0", "gpu-hang-alarm", ...)`, and returns immediately when `request is None` so no file is written to `PENDING_DIR` in a driver domain. All four `self.alarm(...)` call sites in `Observer` (unreadable coverage source, two-qubes window, unattributed hang threshold, and undelivered block) route through `Observer.alarm()` -> `Observer.request()`.
8. `Observer.flush()`: Unchanged from Track 4. Because `run["request"]` is `None` and `PENDING_DIR` receives no files in a driver domain, `self.requests()` is always empty in `--driver-domain` mode and `send_request()` / `qubesd_call()` is never invoked (even across `Observer.migrate()` of any older record, which sets `request=None`).
9. `Observer.blame()`: Cleanly deleted (Track 4 replaced r10-rc5's PID/worker-thread `blame()` with kernel-owner `attribute()`).
10. `observe(sock, ticks=None, driver_domain=False)`: Instantiates `Observer(driver_domain)` while keeping Track 4's `scan()`, `ready()`, and `notify(b"READY=1")` sequence. `main()` passes `driver_domain=driver_domain` to `observe()` and `driver_domain` to all hooks and `launch()`.

### 1.4 Replacement of the 3 Obsolete r10-rc5 Driver-Domain Tests
- The 3 tests dropped from `units/test_qubes_virtgpu_launch_driver_domain.py` in `5e099bb` (`test_server_started_records_the_run_by_dom0s_record`, `test_the_observer_kills_the_server_and_sets_no_feature`, `test_dom0s_observer_still_sets_the_features`) directly mocked or called removed r10-rc5 internals (`/proc/<pid>/task` `vring_worker` threads, `Observer.blame()`, and `observer.pending`).
- Commit `d5c4277` adds 5 unit tests in `tests/test_observer.py` (`test_d01_a_blamed_server_is_killed_and_nothing_is_sent`, `test_d02_an_alarm_is_not_kept_for_qubesd`, `test_d03_observe_runs_the_observer_of_its_mode`, `test_s14_a_driver_domain_takes_the_qube_from_dom0s_record`, and `test_s15_dom0_refuses_a_domain_that_xen_names_another_qube`) and 5 matching one-site mutants in `tests/mutants.py` (`driver-domain-requests`, `driver-domain-alarm-kept`, `observe-mode-dropped`, `server-started-asks-xen`, `server-started-trusts-records-in-dom0`). Coverage is strictly stronger than before because `test_d01` also advances `world.now += RETRY_MAX` and steps the observer again to verify nothing is sent on later ticks, and `test_s15` closes a previously untested dom0 `server_started` UUID-mismatch path.

---

## 2. Track 3 R5 Finding 1 Fix, Real-systemd-259 Race Matrix, and `--job-mode=fail` Analysis

### 2.1 Root Cause and Why `--job-mode=fail` Was Needed Beyond R5 Finding 1
In Track 3 Round 5, `qubes-virtgpu-frontend-ended@.service` had no ordering dependency against `xen-vhost-frontend@%i.service`, and `frontend_gone()` checked `stopped_by_dom0(xid)` only once at entry. When `qubes.VirtGPUControl` ran `stop_units()` (touching `/run/qubes-virtgpu-control/<xid>.stopping`, then running `systemctl stop -- ... xen-vhost-frontend@<xid>.service qubes-virtgpu-frontend-ended@<xid>.service`):
- **Scenario A** (frontend dies just before dom0 touches `<xid>.stopping`; hook passes first check, then dom0 marks and stops): Without a recheck, the hook queued `start` of `ENDED_UNIT`.
- **Scenario B2** (hook passes the second `stopped_by_dom0(xid)` check inside `report()`, and in the micro-window before `systemctl --no-block start` reaches PID 1, dom0 touches `<xid>.stopping` and queues `systemctl stop` of both units): With `Before=xen-vhost-frontend@%i.service` added (`0df3417`), systemd orders the stop job of `ENDED_UNIT` *after* the stop job of `xen-vhost-frontend@%i.service` (because reverse ordering applies to stops). Therefore, while `ExecStopPost=` (`frontend-stopped`) is still running, `ENDED_UNIT`'s stop job is sitting queued/waiting in systemd's transaction queue! Under `systemctl start`'s default `--job-mode=replace`, the hook's `systemctl --no-block start qubes-virtgpu-frontend-ended@<xid>.service` **cancels and replaces** dom0's waiting stop job (`Job for qubes-virtgpu-frontend-ended@18.service canceled`, making dom0's `systemctl stop` fail with `rc=1` and leaving the report service active!).

Commit `866cfff` changes `queue()` to pass `--job-mode=fail` whenever `job == "start"`, and `0df3417` adds `Before=xen-vhost-frontend@%i.service` to `qubes-virtgpu-frontend-ended@.service`:
- In Scenario B2, systemd now rejects the hook's `start` with `rc=4` (`Transaction for qubes-virtgpu-frontend-ended@21.service/start is destructive (qubes-virtgpu-frontend-ended@21.service has 'stop' job queued, but 'start' is included in transaction)`).
- `queue()` raises `LaunchError("systemctl start failed (4)")`, `retried()` sleeps `HOOK_PAUSE` (1 s, well within the 4 s step-1 budget), and the second try enters `report()`, sees `stopped_by_dom0(xid) == True` (`<xid>.stopping` is present), appends `xid` to `stopping`, returns `None` (step succeeded!), logs `dom0 stops it, nothing to tell` without `<1>`, and leaves dom0's stop job undisturbed (`stop_rc=0`, `report=inactive`).
- As the 5-variant x 3-scenario matrix on real systemd 259 (`logs/ordering-race.out`, `logs/ordering-race-last.out`, `logs/race/journal.txt`) demonstrates, **all three mechanisms** (`Before=`, the second `stopped_by_dom0()` recheck, and `--job-mode=fail`) are jointly required; dropping any one of the three fails either A or B2.

### 2.2 Verification That `--job-mode=fail` Has No Unwanted Side Effects on Normal Frontend Crash Reporting
All call sites of `queue()` and all lifecycle states of `qubes-virtgpu-frontend-ended@%i.service` were traced to check whether `--job-mode=fail` can ever suppress or break legitimate crash reporting:
1. **Scope of `queue()`:** `queue()` is called exclusively inside `frontend_gone()`, for two steps: `queue(left, "start", ended_unit)` (gets `--job-mode=fail`) and `queue(left, "stop", *others)` (`mode` is `()`, unchanged).
2. **Dependencies of `qubes-virtgpu-frontend-ended@%i.service`:** Its `[Unit]` section has only `After=qubes-qrexec-agent.service qubes-db.service` and `Before=xen-vhost-frontend@%i.service`. It has **no** `Requires=`, `BindsTo=`, `PartOf=`, `Wants=`, or `Conflicts=`. Under systemd's `JOB_FAIL` semantics, a `start` transaction only fails if a conflicting job (specifically a `stop` or `restart` job on `qubes-virtgpu-frontend-ended@%i.service` itself, since it pulls in no other jobs) is currently queued in PID 1.
   - `After=qubes-qrexec-agent.service qubes-db.service` is pure ordering (`After=`), not a requirement dependency, so it queues no jobs on `qubes-qrexec-agent` or `qubes-db`.
   - `Before=xen-vhost-frontend@%i.service` is pure ordering, and `xen-vhost-frontend@%i.service`'s `PropagatesStopTo=` lists only `xenstore`, `host`, and `video` — **not** `frontend-ended`. Thus an unexpected crash/exit of `xen-vhost-frontend@%i.service` never queues a stop job on `frontend-ended`.
3. **Case-by-case lifecycle check during a genuine unexpected frontend death:**
   - *Normal case (`ENDED_UNIT` is `inactive` or `failed`, no job queued):* `systemctl --no-block start --job-mode=fail` succeeds (`rc=0`) and starts the report unit (verified in Scenario N on systemd 259, `rc=0`, `report=active`).
   - *`ENDED_UNIT` is already `active` or `activating` from an earlier start (no stop job queued):* `systemctl start --job-mode=fail` on an already-started or already-starting unit is idempotent in systemd (`rc=0`).
   - *`ENDED_UNIT` has a `stop` job queued because dom0 (`qubes.VirtGPUControl`) is stopping or rolling back `<xid>`:* `qubes.VirtGPUControl` is the only actor that stops `ENDED_UNIT` (`stop_units()` during `stop`, stale-unit cleanup at the beginning of `start`, or `start` failure rollback), and it always holds `stops_of_dom0(xid)` (`<xid>.stopping`) around `systemctl stop` and leaves `<xid>.stopped` after a confirmed `stop`. Refusing the start here is the exact desired behavior, and the 1 s retry sees the mark.
   - *`ENDED_UNIT` has a `stop` job queued because the entire driver domain (`sys-gpu`) is shutting down:* During system shutdown, `shutdown.target` queues stop jobs across active units; refusing to start `ENDED_UNIT` matches the documented limitation in `README.md` (systemd starts no new report unit while the driver domain itself shuts down, and dom0 destroys/stops dependent qubes when a driver domain stops).
   - *Hypothetical transient `stop` job on `ENDED_UNIT` without a dom0 mark (e.g., manual operator `systemctl stop qubes-virtgpu-frontend-ended@X` racing the crash):* Because `ENDED_UNIT` has `Type=exec` and no custom stop delay, its stop completes in milliseconds; `retried()` retries every `HOOK_PAUSE = 1` s up to `HOOK_STEPS[0] = 4` s, so the next retry within the 4 s window starts `ENDED_UNIT` cleanly once the transient stop finishes, and even if `start` failed for all 4 s, Step 2 (`stop` of `xenstore`, `server`, `video`) still executes unconditionally (`for (what, step), until in zip(steps, HOOK_STEPS)` does not abort early) and the `<1>` alert line is still logged before `frontend_gone()` raises `LaunchError`.

Conclusion: `--job-mode=fail` introduces **no** unwanted side effects on normal frontend crash reporting.

---

## 3. Track 2 `qubes-virtgpu-dmabuf@.socket`, `tmpfiles.d`, and 3-Step Dom0 Wiring Note

### 3.1 Socket and tmpfiles Unit Security & Correctness
Cross-checked `units/qubes-virtgpu-dmabuf@.socket` and `units/qubes-virtgpu-dmabuf.conf` (`01cc66e`) against Track 2 (`DESIGN.md` section 4, `HANDOFF.md` section 7, and `qubes-gui-daemon-0001-...` patch):
- **Path & directory ownership:** `d /run/qubes-virtgpu-dmabuf 0755 root root -` matches `QUBES_DMABUF_SOCKET_DIR` (`"/run/qubes-virtgpu-dmabuf"`) and `snprintf(..., "/%d.sock", g->target_domid)`. Because `/run/qubes-virtgpu-dmabuf` is `0755 root:root` and `qubes-virtgpu-host@.service` runs with `DynamicUser=yes` and `TemporaryFileSystem=/run` (without `/run/qubes-virtgpu-dmabuf` bound in), a compromised per-qube GPU server cannot create, unlink, or squat another domain's `<domid>.sock`.
- **Socket type & permissions:** `ListenSequentialPacket=/run/qubes-virtgpu-dmabuf/%i.sock` creates an `AF_UNIX`, `SOCK_SEQPACKET` socket matching `qubes_dmabuf_connect()`. `SocketMode=0660` and `SocketGroup=qubes` grant connect access to `qubes-guid` (which runs in group `qubes`) while excluding every per-qube server (`Group=qubes-virtgpu`, `SupplementaryGroups=render`, never `qubes`) and every frontend (`SupplementaryGroups=qubes-virtgpu`).
- **Lifecycle & no spurious activation:** `Service=qubes-virtgpu-host@%i.service`, `FileDescriptorName=dmabuf-export`, `RemoveOnStop=yes`, and `[Unit] BindsTo=qubes-virtgpu-host@%i.service` without `[Install]` ensure the socket stops and unlinks `/run/qubes-virtgpu-dmabuf/%i.sock` whenever the GPU server stops or fails, preventing `qubes-guid` from socket-activating a GPU server for a dead or non-GPU domain.
- **Omitted from driver domain:** Correctly excluded from `qubes-virtgpu-driver-domain`, as `qubes-guid` runs in dom0 (or GuiVM), not inside `sys-gpu`, and DMA-BUF file descriptors cannot cross VM boundaries over vchan/qrexec.

### 3.2 Verification of the 3-Step Handoff Wiring Note for `integrate-virtgpu-dom0`
Cross-checked against `/srv/qubes-lab/runs/r11/track1-rust-drm-native/src/qubes-virtgpu-host/vhost-device-gpu/src/listen_fds.rs` and `main.rs`:
- **Why leaving the socket unwired now is essential:** Track 1's `listen_fds::take("gntdev")` currently checks `if names != [name]` and returns `Err(ListenFdsError::Names(names, "gntdev"))`, causing `main()` to `exit(1)` if `LISTEN_FDNAMES` has anything other than `["gntdev"]`. Meanwhile, Track 2's `offer_gpu_buffers()` in `qubes-gui-daemon` gracefully falls back to `max_buffers = 0` (shared-memory windows) when `/run/qubes-virtgpu-dmabuf/<domid>.sock` is absent (`ENOENT`). Leaving `Sockets=` out of `qubes-virtgpu-host@.service` in `merge-units` prevents breaking every GPU qube before Track 1 adds the export server.
- **Accuracy of Steps 1-3:**
  1. In systemd, socket-activation fds are always passed starting at fd 3 (`SD_LISTEN_FDS_START`) *before* `FDSTORE=1` fds stored by `ExecStartPre=+`, so `LISTEN_FDNAMES` will indeed be `dmabuf-export:gntdev` (fd 3 = `dmabuf-export`, fd 4 = `gntdev`). Updating `listen_fds` to look up descriptors by name handles both standalone and socket-activated runs cleanly.
  2. Serving `ExportServer::from_listener()` on the `dmabuf-export` fd matches Track 2's `qubes-dmabuf-export` API.
  3. Adding `Sockets=qubes-virtgpu-dmabuf@%i.socket` to `qubes-virtgpu-host@.service` adds the implicit `Wants=` and `After=` ordering so systemd creates and binds `%i.sock` before starting the server.
- **Advisory integration note (`MINOR-1`, non-blocking for `merge-units`):** Track 2's `qubes_dmabuf_connect(path, g->target_domid, g->vmname, ...)` validates the 48-byte `HELLO` frame from `ExportServer::from_listener(listener, Hello::new(domid, &qube_name), policy)` against **both** `domid` (`%i`) and `vmname` (the qube's name, 1..31 ASCII graphic bytes). Currently `qubes-virtgpu-host@.service`'s `ExecStart=` passes `--socket-path /run/qubes-virtgpu/%i/gpu.sock0 --capset drm --gpu-device /dev/dri/qubes-virtgpu-render`, and `/run/qubes-virtio-gpu/%i` contains only the qube's canonical UUID (not its name or domid CLI flag). When `integrate-virtgpu-dom0` performs Steps 1-3, it will also need to supply `--domid %i` and the qube's name (or relax/align `HELLO` identity to UUID/domid) so `Hello::new()` matches `qubes-guid`'s expectation.

---

## 4. Verification of All Test, Mutant, Systemd, RPM, Style, and Privacy Logs

Every claimed log and artifact under `$OUT` was inspected directly on the build host:

| Verification Area | Claimed | Verified in Logs / Artifacts | Status |
|---|---|---|---|
| Track 4 unit tests (F41, Python 3.13.9) | 113/113 pass, 0 skipped; r10-rc5 baseline F01-F06 fail (framed), G01-G07 skip | `logs/t4-last/run-tests.out`, `tests-new.log` (`Ran 113 tests in 1.544s`, 0 skipped; rc5 baseline 6/6 framed, 7 skipped) | PASS |
| Track 4 one-site mutants | 107/107 killed, 0 check errors | `logs/t4-last/mutants.log`, `src/virtgpu-units/tests/mutants.py` (107 entries, control passes first, `in_body` assertion check, 107 `killed` lines) | PASS |
| Track 4 contract, `nofork`, modprobe | 13/13 contract; 5/5 `nofork` + 4/4 control + status 2 relative path; `enforce_isolation=1` | `logs/t4-last/contract.out` (13/13), `nofork.out` (`fork`/`clone(SIGCHLD)` `EPERM`, `clone3` `ENOSYS`, `posix_spawn` `EPERM`, threads `ok`), `qubes-virtgpu-amdgpu.conf` | PASS |
| Track 3 units pytest (F44 & F41) | 545/545 on F44 and F41 | `logs/t3-last/units-f44.log` (`545 passed in 0.80s`), `units-f41.log` (`545 passed in 0.80s`) | PASS |
| Track 3 units mutants & pre-fix arms | 51/51 killed; both Finding 1 tests fail pre-fix (`bffdd73`, `122b13d`) | `logs/t3-last/mutants-units.log` (`CONTROL units rc=0 tests=545 expected=545`, `killed=51 survived=0 missed=0 invalid=0 of 51`); `arm-*.log` both fail on expected assertions | PASS |
| Dom0 regression (r10-rc5 vs merged) | 57 launcher + 381 xenstore pass identically on both | `logs/t3-last/regress-launch-*.log` (57/57), `regress-xenstore-*.log` (381/381) | PASS |
| `qubes.VirtGPUControl` tests & mutants | 131/131 pass (standalone & `%check`); 43/43 mutants killed | `logs/t3-last/control.log` (131 passed), `mutants-control.log` (`killed=43 survived=0 missed=0 invalid=0 of 43`), `logs/rpm/rpmbuild-first.log` | PASS |
| Real systemd-259 ordering-race matrix | 15/15 runs across 5 variants x 3 scenarios, reproducible | `logs/ordering-race.out`, `logs/ordering-race-last.out` (identical 15/15 results), `logs/race/journal.txt` | PASS |
| `systemd-analyze verify` (dom0 F41 sd-256 & DD F44 sd-259) | All system/user units, desktop, tmpfiles, sysusers, udev rules pass; negative controls refused | `logs/verify-dom0.out` (`status=0`, 5 system units + 1 user unit + desktop + tmpfiles `755 root root` + sysusers + 2 negative controls); `logs/check-dd.out` (`status=0`, 1.0-1 -> 1.0-2 upgrade, `rpm -V`, 6 units, `udevadm verify`, `Before=` grep, 1 negative control, clean removal, fresh install) | PASS |
| Reproducible offline RPMs & SRPM match | Byte-identical across two `--network=none` F44 builds; unsigned; SRPM = `HEAD` | `build/first` and `build/second` binary & source RPM SHA-256s match (`c226680c...`, `562becd9...`); unpacked binary RPM (11 regular files) and SRPM tarball (13 files) verified bit-identical to `590d6b7` | PASS |
| Commit hygiene & `style-check` | 18/18 `0 failures, 0 warnings`; author `faycalbaklouti`; no `Co-authored-by` / tool identity at HEAD | All 18 `logs/reword/msg-<sha>.txt` verified byte-identical to live git commit messages; all 18 `.check` files report `result: 0 failures, 0 warnings`; 0 `sisyphus` or `Co-authored-by` in HEAD trees, commit messages, or RPMs | PASS |
| Privacy scan | 0 findings over 402 files, 2 RPMs, 13 payload files; clean & seeded controls pass | `logs/privacy-summary.txt`, `work/privacy/scan.out` (clean control `rc=0`, seeded control `rc=1` with 3 findings; 32 host-name hashes; 0 findings; exact narrow regexes for 4 vendored `qvm-firewall` example IPs and 391 `started <ns> ns` fixture timestamps) | PASS |

*(Note on historical intermediate logs in `logs/`)*: `logs/final-suites.out` and the driver-domain block inside `logs/final-pipeline.out` record earlier mid-lane iterations before the existing tests were updated for `--job-mode=fail` and before `check-dd.sh` switched its `Before=` check from `systemctl show` (which requires a booted D-Bus in a `--rm` container) to `grep -q -x 'Before=xen-vhost-frontend@%i.service'`. The final rerun logs on the exact shipped trees (`50e719c` and `590d6b7`) in `logs/t3-last/`, `logs/t4-last/`, `logs/verify-dom0.out`, `logs/check-dd.out`, `logs/ordering-race-last.out`, `logs/rpm/`, `logs/srpm-check.out`, `logs/reword/`, and `logs/privacy-summary.txt` all exit `0`.

---

## 5. Non-Blocking Observations for Downstream Integration

1. **`MINOR-1` (Downstream `integrate-virtgpu-dom0` Track 2 `HELLO` wiring):** As noted in Section 3.2, Track 2's `qubes-guid` (`qubes_dmabuf_connect`) checks both `domid` and `vmname` in the export socket's `HELLO` packet, whereas `/run/qubes-virtio-gpu/%i` currently stores only the qube's UUID and `qubes-virtgpu-host@.service` passes neither `--domid` nor the qube name on `ExecStart=`. The `integrate-virtgpu-dom0` lane should pass or resolve both when wiring `Sockets=qubes-virtgpu-dmabuf@%i.socket`.
2. **`MINOR-2` (Comment nit in driver-domain `xen-vhost-frontend@.service`):** Lines 69-71 of `qubes-virtgpu-driver-domain/units/xen-vhost-frontend@.service` (inherited from Track 3) still say in a comment *"the launcher writes the QubesDB key of the report to dom0 and queues the start of `qubes-virtgpu-frontend-ended@%i.service`"*, whereas `README.md` and `qubes-virtgpu-launch` correctly state that the stop hook leaves QubesDB untouched and `qubes-virtgpu-frontend-ended@%i.service` writes the QubesDB key. Pure comment text; zero runtime effect.

Neither observation requires any change to `virtgpu-units` `50e719c` or `qubes-virtgpu-driver-domain-1.0-2.fc44.noarch.rpm`. Both trees, the `dom0-units/` bundle, and the `1.0-2` RPMs are approved for `r11` integration and live testing.
