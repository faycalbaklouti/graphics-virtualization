<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

Verdict: PASS-WITH-FINDINGS

Lane `sechost` round 3 fixes the bare-metal `SIGSYS` crash at startup by adding `pread64` (`17`) to `xen-vhost-frontend@.service`, reproduces the exact loader crash of `r10-rc2` in a Fedora 41 dom0-parity container and in a nested Qubes R4.3.2 VM, and is approved for the bare-metal GPU test (`LIVE-REQUEST.md` on `<amd-host>`). Three non-blocking `MINOR` defects in the unit comment, loader static-analysis helpers, and lane verification scripts are recorded below for cleanup before upstream submission.

All independent verification runs, disassembly checks, adversarial container probes, and `git am` patch replays were executed on `<build-host>` (`boot_id` `f5499e3c-8777-430a-b19c-e05bdad32330`) under `<build-workspace>`. A full directory snapshot before and after the review (`logs/lane-before-mtimes.txt` vs `logs/lane-after-mtimes.txt`, `3636` entries) and `git --no-optional-locks status --short` across `frontend`, `vhost`, `server`, and `units` confirmed zero file or ref modifications in `<build-workspace>`.

## Findings

### Finding 1 [MINOR]: `xen-vhost-frontend@.service` comment, `filter-report.py`, `ldso-callers.sh`, and `ldso-scan.sh` miss tail-call `jmp` callers (`open_path` -> `__GI___stat64` -> `newfstatat`) and register-indirect `%eax` writes (`__thread_gscope_wait`)

Code sites:
- `units` commit `d8a546e`, `xen-vhost-frontend@.service:126-128` (`out/patches/units/0003-units-Allow-the-frontend-s-dynamic-loader-to-read-pr.patch:28-38`)
- `<build-workspace>`
- `<build-workspace>`
- `<build-workspace>`

Scenario:
1. `ldso-callers.sh:7` searches `objdump -d` only for `call` instructions (`index($0, "call") && index($0, t)`), missing tail-call `jmp` branches. In `glibc-2.40-28.fc41`'s `/usr/lib64/ld-linux-x86-64.so.2`, `__GI___stat64` (`0x241c1: jmp 240d0 <__GI___fstatat>`) and `__GI___lstat64` (`0x24144: jmp 240d0 <__GI___fstatat>`) tail-jump into `__GI___fstatat` (`newfstatat`, syscall `262`). `__GI___stat64` is called by `open_path` (`_dl_map_object` -> `open_path`) whenever `ld.so` searches a library directory path rather than resolving every library from `/etc/ld.so.cache`: after `openat` returns `ENOENT` on `<dir>/glibc-hwcaps/x86-64-v4/libgcc_s.so.1`, `open_path` calls `__stat64("<dir>/glibc-hwcaps/x86-64-v4/", &st)` (`newfstatat`, syscall `262`) to mark the directory nonexistent.
2. As a result, `xen-vhost-frontend@.service:127` (and commit `d8a546e` and `filter-report.py:22`) is wrong in stating that `newfstatat` is only reached for "libraries found through a relative path" (`__fstatat <- __getcwd`). If `LD_LIBRARY_PATH` is ever set via a drop-in (as `qubes-virtgpu-host@.service` uses in lab drop-ins), or if `/etc/ld.so.cache` is missing or lacks an entry during a package update, `xen-vhost-frontend` is killed with `SIGSYS` at `syscall=262` before `main()`. On standard Qubes R4.3.2 dom0 (`/etc/ld.so.cache` populated by `ldconfig`, no `DT_RUNPATH` on `xen-vhost-frontend`, no `LD_LIBRARY_PATH` in `xen-vhost-frontend@.service`), `open_path` is not called, so this does not block `live3`. Note also that `xen-vhost-frontend@.service` already allows `statx` (`332`) and `fstat` (`5`), so forbidding `newfstatat` (`262`) adds no filesystem-stat restriction.
3. In `ldso-scan.sh:6-13`, `nr` is updated on `mov $0x...,%[er]ax`, `mov %edx,%eax`, and `xor %eax,%eax`, and is never reset to `"?"` when another instruction writes `%eax`/`%rax`. In `<__thread_gscope_wait>` (`0x11f79` and `0x12019`), `0x11ee5: xor %eax,%eax` sets `nr=0`, `0x11f14: mov $0xca,%ebx` loads `202` (`futex`), and `0x11f77: mov %ebx,%eax; syscall` invokes `futex` (`202`), which `ldso-scan.sh` misattributes in `report.txt` as `LOADER 0 read __thread_gscope_wait`. Independent disassembly of all 57 `syscall` sites in `ld-linux-x86-64.so.2` (and `0` `syscall`/`sysenter`/`int $0x80` sites in `libgcc_s.so.1`) confirmed no unallowed syscall was hidden (`futex` `202` is allowed).

Evidence:
- Disassembly of `/usr/lib64/ld-linux-x86-64.so.2` (`glibc-2.40-28.fc41.x86_64`, `sechost-review3/logs/ldso.dis`):
```text
00000000000241b0 <__GI___stat64>:
   241b0: endbr64
   241b4: mov %rsi,%rdx
   241b7: xor %ecx,%ecx
   241b9: mov %rdi,%rsi
   241bc: mov $0xffffff9c,%edi
   241c1: jmp 240d0 <__GI___fstatat>
```
- Live container-tier reproduction under systemd PID 1 (`sechost-review3/logs/parity-rev3-adv-ldpath.log`, round-3 unit `d8a546e` + `Environment=LD_LIBRARY_PATH=/run/qubes-virtgpu`):
```text
PARITY-RESULT label=rev3-adv-ldpath result=core-dump code=3 status=31 seccomp_lines=1 syscall=262
      1 comm="xen-vhost-front" exe="/usr/bin/xen-vhost-frontend" sig=31 arch=c000003e syscall=262
PARITY-VERDICT PASS label=rev3-adv-ldpath expect=sys:262 2026-12-13T22:10:20Z
```
- `strace` without `/etc/ld.so.cache` in `localhost/allgpu-sechost-parity:rc2`:
```text
openat(AT_FDCWD, "/etc/ld.so.cache", O_RDONLY|O_CLOEXEC) = -1 ENOENT
openat(AT_FDCWD, "/lib64/glibc-hwcaps/x86-64-v4/libgcc_s.so.1", O_RDONLY|O_CLOEXEC) = -1 ENOENT
newfstatat(AT_FDCWD, "/lib64/glibc-hwcaps/x86-64-v4/", 0x7ffe4262fc20, 0) = -1 ENOENT
```

Smallest fix (non-blocking follow-up):
1. Either allow `newfstatat` alongside `fstat` and `statx` in `xen-vhost-frontend@.service` (eliminating `/etc/ld.so.cache` / `LD_LIBRARY_PATH` loader fragility at zero added kernel surface beyond `statx`), or update `xen-vhost-frontend@.service:126-128` and `filter-report.py:22` to state that `newfstatat` is also called by `open_path` whenever `/etc/ld.so.cache` misses or `LD_LIBRARY_PATH` is set.
2. In `ldso-callers.sh:7`, match `jmp` / conditional-branch symbol references to `<target>` in addition to `call`.
3. In `ldso-scan.sh:6-13`, reset `nr = "?"` on any unrecognized write to `%eax`/`%rax` (or `call`) so register-indirect syscall numbers fail closed in `filter-report.py`.

---

### Finding 2 [MINOR]: `17-filter-check.sh` discards `podman run`'s exit status and always exits `0`, and `inside.sh` drops `@default`'s nested `@sandbox` subgroup

Code sites:
- `<build-workspace>,41-49`
- `<build-workspace>`

Scenario:
1. `17-filter-check.sh` uses `set -uo pipefail` (without `-e`), runs `podman run ... bash /f/inside.sh > "$O/run.log" 2>&1`, prints `echo "run exit=$?"` without storing `$?`, removes its temporary git worktrees, and ends with `echo "FILTER_CHECK_DONE ..."` (exit status `0`). When `cargo test` fails on a `SIGSYS` (`run exit=101` on mutant `no-epoll_wait@.service`) or when `inside.sh:11-13` rejects a non-identifier `SystemCallFilter=` token (`run exit=1`), `17-filter-check.sh` still returns `0` to any caller or CI script.
2. In `inside.sh:17`, `systemd-analyze syscall-filter @default | sed -n 's/^ \([a-z0-9_]*\)$/\1/p'` drops ` @sandbox` because it starts with `@`. That omits `@sandbox`'s 4 syscalls (`landlock_add_rule`, `landlock_create_ruleset`, `landlock_restrict_self`, `seccomp`), so `inside.sh` resolves `101` names / `83` x86_64 syscalls instead of systemd's actual `103` names / `86` x86_64 syscalls (`unit-allowed.txt`). Testing 83 instead of 86 errs on the stricter side, so it does not weaken the check, though expanding `@default` recursively keeps `17-filter-check.sh` consistent with `filter-analysis.sh`.

Evidence:
- Scratch mutant run (`sechost-review3/logs/rerun.out` and `logs/filter-check-rev3-mut.log`):
```text
mut-epoll exit=0 (want non-zero):
...
run exit=101
systemd 256 (256.17-1.fc41)
ALLOWED names=100 numbers=82 fstatfs=1 lseek=1
test result: FAILED. 5 passed; 1 failed; 0 ignored; 0 measured; 122 filtered out; finished in 0.11s
...
FILTER-CHECK mmio::tests::filter_check::server_killed FAIL killed by SIGSYS, Some("TRAPPED-SYSCALL 0232")
```

Smallest fix:
1. Capture `rc=$?` right after `podman run` in `17-filter-check.sh:44` and `exit "$rc"` after removing the worktrees.
2. Expand nested `@group` entries from `systemd-analyze syscall-filter @default` in `inside.sh` (or read `systemctl show -p SystemCallFilter`).

---

### Finding 3 [MINOR]: Minor timezone/pipeline hygiene in `parity-check.sh` and `sechost-live.sh` (plus carried-over `IOCTL_GNTDEV_RESTRICT_DOMID` upstream follow-up)

Code sites:
- `<build-workspace>` and `parity-inside.sh:26,29`
- `<build-workspace>,79-80`
- Carried over from `REVIEW-2.md` Finding 1: `components/gntdev-restrict` patch `0002` (`gntdev_ioctl_restrict_domid` returning `-EACCES` rather than `IOCTL_PRIVCMD_RESTRICT` domain-check semantics; non-blocking on `r9` dom0 kernel).

Scenario and evidence:
1. `parity-inside.sh:26,29` records UTC timestamps (`date -u +%FT%TZ`), while `parity-check.sh:59` strips `Z` (`--since "${start%Z}" --until "$(date -u -d "${end%Z} 2 seconds" +%FT%T)"`), causing `journalctl` to parse the UTC clock strings in the host's local timezone. On `<build-host>` (`UTC:+0000`), local time is UTC so the audit window matched accurately; on a non-UTC host, `journalctl` would scan a shifted window. Passing `UTC` explicitly (`--since "${start%Z} UTC"` or `+00:00`) removes the host-timezone assumption.
2. `HANDOFF.md` reports `sechost-live.sh` as "`shellcheck` clean". `shellcheck -S warning` passes (`rc=0`), whereas default `shellcheck` exits `1` on `SC2012 (info)` (`line 34`) and `SC2094 (info)` (`lines 79-80`, reading and `>>`-appending `$dir/$1.txt` in the same pipeline). Capturing the `sed` line in a local variable before appending avoids `SC2094`.

Smallest fix:
1. Keep `+00:00` or `UTC` in `parity-check.sh`'s `journalctl --since` and `--until` arguments.
2. Store the `sed` summary line in a variable in `sechost-live.sh:79-80` before `>> "$dir/$1.txt"`.

---

## Checked and holds

Every check requested for round 3 and Claims 1 to 8 of `REVIEW-REQUEST.md` were audited and independently re-run in `<build-workspace>`.

1. Bare-metal `SIGSYS` at syscall 17 (`pread64`) genuinely reproduced in tier (a) and fixed by `units` `d8a546e` (Claim 1 and Claim 3):
   - On bare-metal `<amd-host>` (`live2` `S03-r10-seccomp-audit.txt` and `frontend-cores.txt`), all 9 starts of `xen-vhost-frontend` (`0cc5373c` from `qubes-virtgpu-dom0-0^20261213.1915-1.r10rc2.virtgpulab1.fc41.x86_64`) under round-2 unit `bb4fc97c` died with `sig=31 arch=c000003e syscall=17 compat=0 ip=0x...36e code=0x80000000` at `#0 __GI___pread64_nocancel (/usr/lib64/ld-linux-x86-64.so.2 + 0x2436e)` <- `open_verify` <- `_dl_map_object` <- `_dl_map_object_deps` <- `dl_main` <- `_start`.
   - In `localhost/allgpu-sechost-parity:rc2` (`Fedora 41` `@sha256:893f7eef...`, `glibc-2.40-28.fc41.x86_64`, `libgcc-14.3.1-4.fc41.x86_64`, `systemd-256.17-1.fc41.x86_64`, `xen-libs-4.19.6-7.virtgpulab3.fc41`, and `qubes-virtgpu-dom0-0^20261213.1915-1.r10rc2.virtgpulab1.fc41` with verified lab RPM signatures), `libc.so.6` has 14 ELF program headers ending at byte `848` (`64 + 14 * 56`), exceeding `open_verify()`'s 832-byte `FILEBUF_SIZE` read and triggering two `pread64(3, ..., 784, 64)` calls.
   - Independent scratch re-runs of `parity-check.sh` (`sechost-review3/logs/parity-rev3-*.log`):
     - `rev3-rc2` (`xen-vhost-frontend` `0cc5373cbc55e81a` + `rc2` unit `bb4fc97c6a82d549`, 7 `SystemCallFilter=` lines): `result=core-dump code=3 status=31 seccomp_lines=1 syscall=17`, host kernel audit `comm="xen-vhost-front" exe="/usr/bin/xen-vhost-frontend" sig=31 arch=c000003e syscall=17 compat=0 ip=0x7e4464c2236e code=0x80000000`. The instruction page offset `+0x36e` matches `__GI___pread64_nocancel`'s `syscall` at `0x2436c` (`+2 = 0x2436e`) and matches bare-metal `<amd-host>` byte-for-byte.
     - `rev3-r3` (same binary `0cc5373cbc55e81a` + round-3 unit `d8a546e` / `b56f276700f4a25d`, 8 `SystemCallFilter=` lines): passes `ld.so`, enters `main()`, prints `Error: XenIoctlError(Os { code: 2, kind: NotFound, message: "No such file or directory" })`, exits with `code=1 status=1` and `seccomp_lines=0`, with all 41 `systemctl show` lines (37 compared `[Service]` properties) identical between the template unit file and the transient unit (`PARITY-VERDICT PASS`).
     - `rev3-probe-rc2` and `rev3-probe-r3` (`sechost-probe` `aff1b4e0c7393db8`): dies in `ld.so` at `syscall=17` under `rc2`'s unit (`PARITY-VERDICT PASS`), and under round 3's unit passes `ld.so`, verifies the device/socket denials, and dies at `mkdirat` `syscall=258` (`PARITY-VERDICT PASS`).

2. Allow-list minimality, real systemd deny-groups, and exclusion of privileged / mount / module / raw-io / ptrace / bpf syscalls (Claim 2 and Claim 4):
   - `xen-vhost-frontend@.service` (`d8a546e`) specifies 54 unique x86_64 syscall names across 8 `SystemCallFilter=` lines (round 2's 53 plus `pread64`). Combined with Fedora 41 `systemd-256.17`'s automatic `@default` set (65 libseccomp-resolvable names, 48 x86_64 syscalls, 16 overlapping the explicit list), systemd allows 103 names / 86 x86_64 syscalls (compared with 280 x86_64 syscalls under `@system-service ~@privileged @resources`, keeping `io_uring_*`, `keyctl`/`add_key`, `process_vm_*`, SysV/POSIX IPC, `unshare`/`setns`/`fork`/`execveat`, and filesystem mutation syscalls blocked).
   - Every one of the 54 explicit syscalls was cross-checked against `xen-vhost-frontend`, `libc.so.6`, and `ld-linux-x86-64.so.2` and maps to a concrete call site; `pread64` (`17`) grants no capability beyond already-allowed `lseek` (`8`) + `read` (`0`) and `preadv2` (`327`).
   - Independent recursive expansion of all 30 groups reported by `systemd-analyze syscall-filter` in `localhost/allgpu-sechost-parity:rc2` (`sechost-review3/logs/systemd-analyze-all.txt`) matches the 22 `systemctl show` deny-group expansions from `filter-analysis.sh` across every x86_64 syscall and confirms **0** allowed syscalls in `@privileged` (53 members, including `bpf` `321`), `@mount` (12), `@module` (3), `@raw-io` (7), `@reboot` (3), `@swap` (2), `@debug` (7, including `ptrace` `101` and `perf_event_open` `298`), `@obsolete` (27), `@cpu-emulation` (5), `@resources` (13), `@chown` (7), `@clock` (6), `@setuid` (14), `@keyring` (3), `@ipc` (28), `@aio` (10), `@memlock` (5), `@pkey` (3), `@sync` (7), and `@timer` (16).
   - Scratch re-runs of `filter-analysis.sh` + `filter-report.py`: `rc2` unit fails (`exit=1`, `LOADER 17 pread64 __GI___pread64_nocancel: NOT-ALLOWED`, `REPORT FAIL`); round-3 unit passes (`exit=0`, `REPORT PASS`).
   - Scratch re-runs of `17-filter-check.sh` (`sechost-review3/logs/filter-check-rev3-{new,mut}.log`): with `d8a546e`, all 6 tests (`lend_dmabuf`, `lend_memfd`, `panic_in_a_thread`, `reconnect`, `termination_signal`, and the new multi-thread `SECCOMP_FILTER_FLAG_TSYNC` `mmio::tests::filter_check::server_killed` case) pass (`run exit=0`, `6 passed; 0 failed`); with mutant `no-epoll_wait@.service`, 5 pass and `server_killed` fails with `SIGSYS` at `TRAPPED-SYSCALL 0232` (`epoll_wait`).

3. Nested Qubes R4.3.2 serving-state verification with `0` `SECCOMP` audit lines (Claim 5):
   - In the nested Qubes R4.3.2 dom0 (`boot_id` `e7eb0f2d-19c8-42b3-b8e9-023a6b94bd95`, `qubes-core-dom0-4.3.51-1.fc41`, `glibc-2.40-28.fc41`, `systemd-256.17-1.fc41`, `kernel-latest-7.3.7-1.qubes.virtgpulab3`, `xen-hypervisor-4.19.6-7.virtgpulab3`), `repack-rc.sh` repacked `qubes-virtgpu-dom0-0^20261213.1915-1.r10rc2.virtgpulab1.fc41.x86_64.rpm` into `.sechost3.fc41`, keeping all 24 other payload files (including `/usr/bin/xen-vhost-frontend` `0cc5373cbc55e81a...` and `/usr/libexec/qubes-virtgpu/qubes-virtgpu-launch` `18bb5ca2b68d7b40...`) and RPM scriptlets unchanged while replacing only `/usr/lib/systemd/system/xen-vhost-frontend@.service` (`b56f276700f4a25d...`, commit `d8a546e`, 8 `SystemCallFilter=` lines, no drop-ins on `xen-vhost-frontend@.service`).
   - Because the nested KVM VM has no AMD GPU, `rc2` as shipped failed in `qubes-virtgpu-host@1.service` on missing `/dev/dri/qubes-virtgpu-render` (`nested/tierc/rc2.log`). With the disclosed `90-lab-no-gpu.conf` stand-in server (`a78f171d...`, `--capset cross-domain`) and `rc2`'s unit (`rc2b`), `xen-vhost-frontend@2.service` died with `status=31/SYS` (`syscall=17`, `ip=0x7c0910c5736e`) and `qubes-virtgpu-launch` destroyed domain 2.
   - After upgrading to `.sechost3.fc41` (`nested/tierc/r3*`), `qvm-start sechost-gpu` succeeded (`rc=0`, `xid=3`), all three units ran with `ActiveState=active SubState=running NRestarts=0`, `xen-vhost-frontend@3.service` logged `Host side of domain 3 ready` (`sd_notify` `READY=1`) and `Created device 3 / 0`, all 9 frontend threads ran under `Uid: 65430`, `CapEff: 0`, `NoNewPrivs: 1`, `Seccomp: 2` (`Seccomp_filters: 31`), the PVH guest (`7.4.0-rc4-next-20261127-virtgpu-guest`) initialized `virtio_gpu` with `cap set 0: id 5` and `/dev/dri/renderD128`, and `journalctl _TRANSPORT=audit` recorded **0** `SECCOMP` lines (`r3-seccomp.txt` empty; `r3-collect.log` 2m29s later still 0).

4. `sechost-live.sh` compatibility with Qubes R4.3.2 dom0 tools and `gpuhang` stop hook (Claim 7):
   - `sechost-live.sh:25-26` replaces `qvm-prop --get` (missing in R4.3.2 dom0) with `qvm-prefs "$gpu" xid` and `qvm-prefs "$otherq" xid`; `LIVE-REQUEST.md` Step 7 replaces `qvm-remove -y` with `qvm-remove -f`; and `95-lab-unrestricted.conf` (`sechost-live.sh:95-102`) resets `ExecStopPost=` to empty so a combined candidate carrying `gpuhang`'s `server-stopped` hook does not block `gpu-a` when the unrestricted-gntdev test expects `qubes-virtgpu-host` to exit `1` (`mkprobeunit.py:38` likewise strips `ExecStopPost=` from both generated probe units).
   - Every command used by `sechost-live.sh` (`qvm-prefs`, `qvm-check`, `xenstore-read`, `systemctl show -P`, `journalctl`, `python3`, `rpm`, `sha256sum`, `install`, `timeout`) exists in R4.3.2 dom0 and executed end to end in `nested/live-nested1/case.log`, including clean `SIGTERM` stop of `xen-vhost-frontend@3.service` (`ended (exited 0) by itself`) and full cleanup of temporary files. Independent re-run of `python3 live/10-verdict.py r3/nested/live-nested1 new live` (`sechost-review3/logs/verdict-live-nested1.txt`) passed all 85 `CHECK` lines (`VERDICT live-nested1 new PASS (0 failed)`).

5. Patch export replay, `units` test suite, and `Invalid ring_idx value: 7` explanation (Claim 6 and Claim 8):
   - Verified `out/patches/SHA256SUMS` (`11/11 OK`, matching `LIVE-REQUEST.md`) and `live/SHA256SUMS` (`5/5 OK`). Replaying all 11 patches onto clean `r9` clones with `git am` reproduces the exact branch trees (`frontend` `7e779be9b1ab884251e77305d0a64b6c662de517`, `vhost` `d82dd8462d1fdbfc697e46d0b671ae25465293cd`, `server` `152bf800fe3232624572701c462ecd6473fb2d7d`, `units` `5d0ff54b9161e11cd6499ea7bad61986825e5396`), with `0` `Signed-off-by:` lines and `Co-authored-by: sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com>` on all 11 patches; `units` `0001` and `0002` differ from round 2 only in `[PATCH n/3]`. `pytest -q -p no:cacheprovider` on `units` `d8a546e` passes (`462 passed in 0.47s`).
   - `Invalid ring_idx value: 7 (must be in [0, 6] range)` is confirmed unrelated to `sechost`. In `server` commit `5c7cb4c6aa81` ("Check a request's fence before its command runs", ancestor of `r9`), `count_rings()` (`vhost-device-gpu/src/renderer.rs:203-224`) creates scratch context `1` named `"ring count"` at server startup (before the frontend starts) and probes `rutabaga.create_fence()` for `ring_idx` `0..64` until one fails; AMD's native context has rings `0..=6`, so `amdgpu_renderer_submit_fence()` rejects `7` and logs `[1|ring count]: Invalid ring_idx value: 7 (must be in [0, 6] range)`. The `live2` `r9` baseline run (`<build-host>:<build-workspace>` at `20:09:05Z`) logs the exact same `[1|ring count]` line (and `[3|Err(data provided is not nul terminated)]` on line 5).
