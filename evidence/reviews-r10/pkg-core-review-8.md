<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

Verdict: PASS-WITH-FINDINGS

Lane `pkg-core` Round 8 (`allgpu/pkg-core-integration` at `63e2c55d1204b7f32dbfd0424684a0b89dd50dd6`, 2 commits past `ec6e6a4`, exported as `integration-r8.bundle` sha256 `35857edcf20a714ebabd3dd77d4950b8eec976c925333afe99664abf490546fc`, paired with `allgpu/pkg-core` at `6ad4828`) closes all of `REVIEW-7.md` `F1`, `F2`, `F3`, and Note `1`. Independent execution of all 14 `15-dom0-test.sh` runs (`core`, `nocore`, and all 12 `FAULTS=1` groups across `core` and `nocore`) passed `11,125` of `11,125` checks (`0 FAIL`), direct adversarial re-testing closed all 14 `REVIEW-7.md` `F1`/`F2` probes (`ATTACK_R1A..R1D`, `ATTACK_R2`, `ATTACK_R3` on `revert-r9.sh` and `install-rc.sh`, `ATTACK_L1`..`ATTACK_L4`, `ATTACK_R4E`, `TMPDIR`/`TMPFILE` uid-65534, and `LC_ALL=C`), all 5 previously surviving `cm7` mutants (`cm7-1`..`cm7-4`, `cm7-6`) and all 4 fresh 1-site mutants strictly on Round 8's newly changed lines (`fmut8-1`..`fmut8-4`) died by named checks (`9/9` killed, `0` survived), `120/120` mutant definitions in `54-dom0-test-core.sh` applied cleanly with valid syntax and 1-to-1 registrations, `integration-r8.bundle` merged cleanly onto `r10-assembly` `e3ae6ba0`, and containerized `shellcheck 0.12.0` (`-S warning`, both without and with `-x`) reported `0` warnings across all `dom0` and `pkg-core` scripts.

No High or Medium findings remain. Fresh adversarial edge probes against Round 8's new lock-ordering, post-release baseline cleanup, and `revert-r9.sh` `SIGPIPE` paths reproduced two Low residual hardening findings (`F1` and `F2`). Neither triggers during controlled single-operator live runs where `revert-r9.sh` stdout is not truncated by an early-closing pipe and `install-rc.sh` / `revert-r9.sh` are not raced against each other at sub-millisecond startup boundaries, so `63e2c55` does not block merging into `r10-assembly` for `r10-rc3` testing.

All verification ran read-only against product directories in `<build-workspace>` on `<build-host>` (`boot_id` `eabbd401-4f94-406b-8682-6afc77350be9`, `<= 14` concurrent `rev8-*` containers, `load <= 60.96` against the `96.0` gate, `>= 205G` free disk), with read-only sync confirmation on `<build-host>` (`boot_id` `f5499e3c-8777-430a-b19c-e05bdad32330`). Post-run checks confirmed `0` remaining `rev8-*` containers, `0` `.rpm` files in the review directory, `18-key-scan.sh` `key material found: 0`, and zero added, removed, or modified product files on `<build-host>` (`79,863` entries before and after, `dirty=0` at `63e2c55`) and `<build-host>` (`43,374` entries before and after, `dirty=0` at `6ad4828`).

---

## Findings

### F1 (Low): Delayed `SIGPIPE` in `revert-r9.sh` inside `release_lock()` exits `141` after releasing `/root/e2e/LOCK` and leaves unbound `$STATE/r9-baseline.*` that a subsequent `take_lock()` `SIGKILL` causes `revert-r9.sh` to trust

Locations:
- `dom0/revert-r9.sh:39, 46, 85-87` and `dom0/rc-common.sh:291-295, 320-327` (at `63e2c55`)

Scenarios (reproduced in `localhost/allgpu-pkg-dom0test:r9-core` on `<build-host>`, container tier):
1. Delayed stdout pipe closure in `revert-r9.sh` after `mv -T -- "$LOCK" "$gone"` (`Probe EDGE_E2`, unmodified `revert-r9.sh`):
   Unlike `install-rc.sh` (which calls `release_lock()` only inside `finish()` after `trap '' HUP INT TERM PIPE`), `revert-r9.sh` calls `release_lock()` at line 86 while `trap 'exit 141' PIPE` (`:39`) is still active. Inside `release_lock()` (`rc-common.sh:320-327`), `/root/e2e/LOCK` is renamed to `$gone` (`:320`), `LOCKED=0` is set (`:322`), and `swaplog "LOCK released"` (`:325`) runs `echo "SWAP.log: LOCK released" 2> /dev/null || :`. Because `|| :` does not prevent `SIGPIPE` delivery when `PIPE` is trapped rather than ignored, closing stdout right after line 85 (`SWAP.log: REVERTED to r9...`) causes `revert-r9.sh` to invoke `trap 'exit 141' PIPE` at line 325:
   - `revert-r9.sh` exits `141` without printing `PASS revert-r9.sh` even though r9 packages are already restored and `/root/e2e/LOCK` is already released (`rerun_rev_rc=1`, `"/root/e2e/LOCK is not held by these scripts"`).
   - Lines 326-327 are skipped, leaving `/var/lib/allgpu-pkg/r9-baseline.{txt,sha256}` (`state_bl=LEFT_BEHIND`) and `/root/e2e/LOCK.released.*` (`released_dir=LEFT_BEHIND`) on disk while no lock is held.
2. Stale `$STATE/r9-baseline.{txt,sha256}` survives `SIGKILL` in `take_lock()` after `$LOCK/holder` is written (`Probes EDGE_E3A`, `EDGE_E3B`):
   In Round 8, `take_lock()` writes `$LOCK/holder` (`rc-common.sh:291`) and sets `LOCKED=1` (`:292`) before `remove "$STATE/$BASELINE" "$STATE/r9-baseline.sha256"` (`:295`), while `release_lock()` (`:326`) treats post-`mv` baseline deletion failure as a non-fatal note. Unlike `state-before.txt` (which records `# lock: $holder` on line 2), `$STATE/r9-baseline.txt` has no binding to `$LOCK/holder`. When a stale `$STATE/r9-baseline.{txt,sha256}` remains from an earlier run (via `EDGE_E2` or a `:326` `rm` failure) and the next `install-rc.sh` receives `SIGKILL` between lines 291 and 295, `revert-r9.sh:46` (`if [ -f "$STATE/$BASELINE" ]; then check_baseline "$STATE"`) validates the stale `$STATE/r9-baseline.txt` instead of `$B/r9-baseline.txt`, either refusing to release `/root/e2e/LOCK` on an unchanged dom0 (`EDGE_E3A`: `rev_rc=1`) or releasing `/root/e2e/LOCK` with an extra key listed only in the stale baseline (`EDGE_E3B`: `rev_rc=0, rogue_foreign_key_left=1`).

Verbatim evidence (`<build-host>:<build-workspace>`):
```text
EDGE_E2_REVERT_DELAYED_SIGPIPE_IN_RELEASE_LOCK rev_rc=141 pass=0 lock=none state_bl=LEFT_BEHIND released_dir=LEFT_BEHIND rerun_rev_rc=1
EDGE_E3A_STALE_BL_TAKELOCK_SIGKILL_WEDGES_REVERT kill_rc=137 lock_after_kill=allgpu-pkg-r10-rc3pre rev_rc=1 lock_after_rev=allgpu-pkg-r10-rc3pre
EDGE_E3B_STALE_BL_TAKELOCK_SIGKILL_ACCEPTS_ROGUE_KEY clean_inst_rc=1 kill_rc=137 rev_rc=0 rev_pass=1 lock_after=none rogue_foreign_key_left=1
```

Fix:
In `dom0/revert-r9.sh`, add `trap '' HUP INT TERM PIPE` right before `release_lock` at line 86 (redirecting to `$E2E/revert-r9-finish.log` or `/dev/null` on `EPIPE`), and in `dom0/rc-common.sh` `take_lock()`, run `remove "$STATE/state-before.txt"` and `remove "$STATE/$BASELINE" "$STATE/r9-baseline.sha256"` while `LOCK_CREATED=1` before writing `$LOCK/holder` (so `finish()`'s `drop_created_lock` cleans up `$LOCK` on `remove` error without ever leaving a valid `$LOCK/holder` paired with an earlier run's `$STATE/r9-baseline.txt`).

---

### F2 (Low): Sub-millisecond startup signal/race windows in `take_lock()` (`mkdir "$LOCK"` before `LOCK_CREATED=1`) and `adopt_lock()` (path-based `$LOCK/holder` read after unlinked-inode `flock`)

Locations:
- `dom0/rc-common.sh:279-286, 298-308` (at `63e2c55`)

Scenarios (reproduced in `localhost/allgpu-pkg-dom0test:r9-core` on `<build-host>`, container tier):
1. Catchable signal during external `mkdir "$LOCK"` before `LOCK_CREATED=1` (`Probe EDGE_E1`, unmodified `install-rc.sh`):
   At `rc-common.sh:279-280`, `mkdir "$LOCK"` forks `/usr/bin/mkdir` before `LOCK_CREATED=1` executes. When `SIGTERM`, `SIGHUP`, or `SIGINT` arrives at `install-rc.sh` after `mkdir(2)` creates `/root/e2e/LOCK` and before `/usr/bin/mkdir` returns `0` to Bash, Bash fires the pending signal trap immediately upon reaping `mkdir`, before running line 280 `LOCK_CREATED=1`. `finish()` sees `lock_created` false and exits without calling `drop_created_lock()`, leaving an empty `/root/e2e/LOCK` (`BROKEN_NO_HOLDER`) that causes subsequent `install-rc.sh` and `revert-r9.sh` runs to refuse (`rc=1`).
2. Three-process startup interleaving between `take_lock()`'s `rmdir "$LOCK"` and `adopt_lock()`'s path-based `$LOCK/holder` read (`Probe EDGE_E4B`):
   Because `adopt_lock()` (`:300-303`) now opens and `flock`s `$LOCK` before reading `$LOCK/holder`, if `revert-r9.sh` (`rev1`) acquires `flock -n 8 && lock_held` on `install-rc.sh` #1's newly created empty `$LOCK` (inode `I1`) before `install-rc.sh` #1 reaches `flock -n 8`, `install-rc.sh` #1 fails `flock -n 8` and executes `rmdir "$LOCK"` (`:285`), unlinking `I1` while `rev1` holds `flock` on `I1`. If `install-rc.sh` #2 then creates `/root/e2e/LOCK` (inode `I2`), flocks `I2`, writes `I2/holder`, and upgrades dom0 before `rev1` executes line 303 (`IFS= read -r holder 2> /dev/null < "$LOCK/holder"`), `rev1` reads `I2/holder` by path instead of `/proc/$BASHPID/fd/8/holder` and runs `dnf downgrade` concurrently underneath `install-rc.sh` #2. Round 8's new `lock_held` check in `release_lock()` (`:315`) prevents `rev1` from deleting `I2` (`rev1_rc=1`), and `install-rc.sh` #2 detects the version mismatch during post-upgrade verification, completes rollback to r9, and releases `I2` (`inst2_rc=1, final_lock=none`).

Verbatim evidence (`<build-host>:<build-workspace>,03b-sigint-execd}.log`):
```text
EDGE_E1_SIG_DURING_MKDIR_BEFORE_LOCK_CREATED sig=TERM rc=143 lock=BROKEN_NO_HOLDER retry_install_rc=1 retry_revert_rc=1
EDGE_E1_SIG_DURING_MKDIR_BEFORE_LOCK_CREATED sig=HUP rc=129 lock=BROKEN_NO_HOLDER retry_install_rc=1 retry_revert_rc=1
EDGE_E1_EXECD sig=INT rc=130 lock=BROKEN_NO_HOLDER retry_install_rc=1 retry_revert_rc=1
EDGE_E4B_STARTUP_RACE_CONCURRENT_DNF inst1_rc=1 lock_after_inst1=none pkgs_at_inst2_pause=[qubes-virtgpu-dom0-0^20261214.1430-1.r10pre3.virtgpulab1.fc41.x86_64 qubes-core-dom0-4.3.53-1.virtgpulab3~r10pre3.fc41.noarch] rev1_rc=1 rev1_ran_downgrade=1 pkgs_under_live_inst2=[qubes-virtgpu-dom0-0^20261210.1319-1.virtgpulab1.fc41.x86_64 qubes-core-dom0-4.3.53-1.virtgpulab2.fc41.noarch] inst2_rc=1 final_lock=none
```

Fix:
In `take_lock()`, defer `HUP INT TERM` (`trap '' HUP INT TERM`) across `mkdir "$LOCK"` + `LOCK_CREATED=1` before restoring `trap 'exit ...'` (and avoid `rmdir "$LOCK"` when `flock -n 8` fails because another process holds the lock); in `adopt_lock()`, read `/proc/$BASHPID/fd/8/holder` (or re-verify `lock_held` after reading `$LOCK/holder`).

---

## Checked and holds

### 1. Repo, bundle, `r10-assembly` merge, `shellcheck 0.12.0`, and key/privacy hygiene (`logs/{01-hygiene,01c-shellcheck-exact,07b-post-verify}.log`)

| Check | Result | Tier |
|---|---|---|
| `<build-host>:L/integration/repo` (`allgpu/pkg-core-integration`) | `HEAD` `63e2c55d1204b7f32dbfd0424684a0b89dd50dd6` (tree `846c2fcf4ff712d31df99cba8484a21aaa146958`), 2 commits (`d2db7e2`, `63e2c55`) over `ec6e6a4`, `dirty=0`, unpushed (`origin` points to local `r7/integration.bundle`), `0` `Signed-off-by`, `2/2` commits carry `Author: faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>` and `Co-authored-by: sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com>` | static |
| `<build-host>:L/r8/integration-r8.bundle` | `SHA256SUMS` OK, sha256 `35857edcf20a714ebabd3dd77d4950b8eec976c925333afe99664abf490546fc`, `git bundle verify` OK (complete history), unbundles in an isolated clone to exact `63e2c55d1204b7f32dbfd0424684a0b89dd50dd6` / tree `846c2fcf4ff712d31df99cba8484a21aaa146958` | static |
| Scratch merge onto `r10-assembly` `e3ae6ba0` | `git merge --no-commit --no-ff` from `integration-r8.bundle` onto `e3ae6ba0b1d950b1f5bc1d53324eac37893843e3` exited `0` (`0` unmerged files, `9` modified paths: `dom0/{install-rc,rc-common,record-r9-baseline,revert-r9}.sh`, `scripts/{15-dom0-test,15-dom0-unit,40-make-bundle,51-rebundle,54-dom0-test-core}.sh`); `bash -n` passed on all `dom0/*.sh` and `scripts/*.sh` | static |
| `shellcheck 0.12.0` (`docker.io/koalaman/shellcheck:stable`, `-S warning` without and with `-x`) | `0` warnings (`rc=0`) across all 13 `dom0/*.sh` and `pkg-core` scripts in `integration/repo` (`63e2c55`), `0` warnings (`rc=0`) across all `scripts/*.sh` in `pkg-core/repo` (`6ad4828`), and `0` warnings (`rc=0`) across all `dom0/*.sh` and `pkg-core` scripts in the merged `r10-assembly` tree (only the 4 untouched `pkg` scripts `13`, `32`, `35-in-builder`, `35-in-dom0` retain their pre-existing warnings) | static |
| `54-dom0-test-core.sh` mutant dry-check | `120/120` `mutant` `sed` definitions apply cleanly to `63e2c55` `dom0/*.sh`, modify non-zero lines, pass `bash -n`, and match `120` unique `m` registrations (`ok=120, reg=120, bad=0`) | static |
| Key scan, privacy scan, and `HANDOFF.md` sync | `18-key-scan.sh` across `L/integration/repo`, `L/r8`, and `pkg-core-review-8`: `key material found: 0`, `0` throwaway `.rpm` files; `HANDOFF.md` is `7,519` bytes (`<= 8,192`) and byte-identical (`d9cec1edda8d43b9755e390aa5b6652d96b24198ffa29766554a7beef459f531`) across workstation, `<build-host>`, and `<build-host>`; privacy regex scan found `0` IP addresses, instance IDs, or private hostnames | static |

### 2. Direct adversarial re-test of all `REVIEW-7.md` `F1` & `F2` attacks plus additional edge checks (`logs/{03-attacks,03b-sigint-execd}.log`, container tier)

Non-vacuous positive controls on `ec6e6a4` (`b-rc3pre-r7`) reproduced `REVIEW-7.md`'s failures (`CTRL_EC6E6A4_R1B rc=1 lock=allgpu-pkg-r10-rc3pre vgpu=qubes-virtgpu-dom0-0^20261214.1430-1.r10pre3...`, `CTRL_EC6E6A4_L4 rc=1 lock=BROKEN_NO_HOLDER`). Running the full `REVIEW-7.md` `F1`/`F2` attack set and strict `listed()` / pre-lock `finish()` probes on `63e2c55` (`b-rc3pre-r8`) closed every `REVIEW-7.md` attack:
- `R8_ATTACK_R1A` (pre-change delayed stdout pipe closure after `finish()`'s initial echo): `rc=1 lock=none swaplog_abort=1 swaplog_rel=1`.
- `R8_ATTACK_R1B` (post-change delayed stdout pipe closure with added `debuginfo` so `del` is non-empty): `rc=1 lock=none pkgs=[r9 r9] di_installed=no swaplog_restored=1 swaplog_rel=1`.
- `R8_ATTACK_R1C` (post-change delayed stdout pipe closure on standard swap): `rc=1 lock=none pkgs=[r9 r9] swaplog_failed=0 swaplog_restored=1 swaplog_rel=1`.
- `R8_ATTACK_R1D` (post-change delayed stdout pipe closure right after `END STATE PASS:`): `rc=1 lock=none pkgs=[r9 r9] swaplog_restored=1 swaplog_released=1`.
- `R8_ATTACK_R2` (early `SIGPIPE` post-upgrade with `/root/e2e/install-rc-finish.log` pre-created as an unwritable directory): `rc=141 lock=none pkgs=[r9 r9] downgrade_ran=1 swaplog_restored=1 swaplog_rel=1`.
- `R8_ATTACK_R3_REVERT` & `R8_ATTACK_R3_INSTALL` (`decoy/x r9-baseline.{txt,sha256}` in `SHA256SUMS`, top-level `r9-baseline.*` omitted): `rev_rc=1 pass=0 lock=allgpu-pkg-r10-rc3pre said_lacks=1` and `inst_rc=1 pass=0 lock=none said_lacks=1`.
- `R8_ATTACK_L1` (`adopt_lock()` unlinked-inode race while `inst2` holds a live `/root/e2e/LOCK` on a new inode): `rev1_rc=0 rev2_rc=1 lock_during_inst2=allgpu-pkg-r10-rc3pre state_before_during_inst2=present pkgs_during_inst2=[r10pre3 r10pre3] inst2_rc=0 inst2_pass=1 final_lock=allgpu-pkg-r10-rc3pre`.
- `R8_ATTACK_L2` (`adopt_lock()` pre-`exec 8<` race against a foreign `other-lane` lock without `flock`): `rev2_rc=1 rev2_pass=0 foreign_after=other-lane holder_after=[other-lane swap since earlier]`.
- `R8_ATTACK_L3` / `R8_ATTACK_L3_EXECD` (`SIGTERM`, `SIGHUP`, and `SIGINT` inside `take_lock()` between `LOCK_CREATED=1` and `LOCKED=1`): `TERM` (`rc=143`), `HUP` (`rc=129`), and `INT` (`rc=130`) all cleaned up `/root/e2e/LOCK` (`lock=none`, `retry_install_rc=0`, `retry_revert_rc=0`).
- `R8_ATTACK_L4` (`EISDIR` on `/var/lib/allgpu-pkg/state-before.txt` on unmodified `install-rc.sh`): `inst_rc=1 lock=none retry_install_rc=0 retry_revert_rc=0`.
- `R8_ATTACK_R4E` (failed `mv -T` in `release_lock()` followed by tampered-baseline bundle `revert-r9.sh`): `first_rev_rc=1 state_bl=KEPT tampered_bundle_rev_rc=1 tampered_pass=0 lock_after_tampered=allgpu-pkg-r10-rc3pre`.
- `TMPDIR`/`TMPFILE` uid-65534 & `LC_ALL=C` (Note 1): sourcing `rc-common.sh` under `LC_ALL=C.UTF-8` exported `LC_ALL=C`, and uid-65534 paths failed closed (`R8_TMPDIR_UID65534 rc=1 TMPD=[]`, `R8_TMPFILE_UID65534 rc=1 TMPF=[]`).
- `EDGE_E5A` & `EDGE_E5B` (fresh strict checks on `listed()` and pre-lock `finish()`): `listed()` rejected binary-mode `*` prefixes, `\`-escaped hashes, `\r` CRLF suffixes, and trailing spaces (`star_rc=1 bslash_rc=1 crlf_rc=1 trail_rc=1`), and pre-lock `SIGPIPE` with `/root/e2e/install-rc-finish.log` as a directory still removed the created lock (`rc=141 lock=none`).

### 3. Independent `15-dom0-test.sh` 14-run suite, `F3` `cm7` mutants, and 4 fresh Round-8 1-site mutants (`logs/suite/summary.txt`, `logs/mutants/summary.txt`, container tier)

- Full 14-run `15-dom0-test.sh` verification on rebundled `r10-rc3pre` (`core`) and `r10-rc2` (`nocore`) at `63e2c55` (`logs/suite/summary.txt`): `14/14` runs passed with `11,125 PASS, 0 FAIL` (`core` `943/0`, `nocore` `897/0`, `core-fm-es-install` `654/0`, `nocore-fm-es-install` `654/0`, `core-fm-es-revert` `582/0`, `nocore-fm-es-revert` `582/0`, `core-fm-es-rollback` `800/0`, `nocore-fm-es-rollback` `800/0`, `core-fm-ir` `1,287/0`, `nocore-fm-ir` `1,287/0`, `core-fm-post` `570/0`, `nocore-fm-post` `535/0`, `core-fm-rev` `767/0`, `nocore-fm-rev` `767/0`).
- All 5 previously surviving `REVIEW-7.md` `F3` mutants (`-1/+1` diffstat verified, `bash -n` clean) were killed by named checks:

| Mutant | Target (`-1/+1`) | Exit / Summary | Killing checks |
|---|---|---|---|
| `cm7-1-revert-listed-no-key` | `revert-r9.sh:30` (drop `RPM-GPG-KEY-virtgpu-lab` from `listed`) | `rc=1` (`543 PASS, 5 FAIL`) | `unlistedkey-revert-refused`, `unlistedkey-revert-said`, `unlistedkey-revert-no-change`, `unlistedkey-revert-lock-kept`, `unlistedkey-revert-again-exit` |
| `cm7-2-state-sums-no-repor9` | `install-rc.sh:93` (drop `repo-r9/*` from `$STATE` sum filter) | `rc=1` (`543 PASS, 5 FAIL`) | `fi-ir-rp-copy-rogue-repor9-rogue-{said,no-pass,refused,no-change,no-lock}` |
| `cm7-3-tmpfile-symlink-ok` | `rc-common.sh:142` (drop `[ ! -L "$out" ]` in `tmpfile()`) | `rc=1` (`136 PASS, 1 FAIL`) | `unit-tmpfile-symlink` |
| `cm7-4-finish-no-sig-ignore` | `install-rc.sh:37` (`trap '' PIPE` without `HUP INT TERM` in `finish()`) | `rc=1` (`545 PASS, 3 FAIL`) | `sig-during-finish-exit`, `sig-during-finish-said-restored`, `sig-during-finish-no-lock` |
| `cm7-6-install-no-sigint-trap` | `install-rc.sh:66` (replace `trap 'exit 130' INT` with `:`) | `rc=1` (`545 PASS, 3 FAIL`) | `sigint-fg-said-restored`, `sigint-fg-version`, `sigint-fg-no-lock` |

- All 4 fresh 1-site mutants strictly on Round 8's newly changed lines (`-1/+1` diffstat verified, `bash -n` clean) were killed by named checks:

| Fresh mutant | Target (`-1/+1`) | Exit / Summary | Killing checks |
|---|---|---|---|
| `fmut8-1-lock-held-ef` | `rc-common.sh:272` (`[ -d "/proc/$BASHPID/fd/8" ]` instead of `-ef "$LOCK"`) | `rc=1` (`136 PASS, 1 FAIL`) | `unit-adopt-lock-unlinked-inode` |
| `fmut8-2-adopt-lock-order` | `rc-common.sh:302` (read/validate `$LOCK/holder` before `flock -n 8 && lock_held`) | `rc=1` (`136 PASS, 1 FAIL`) | `unit-adopt-lock-flock-before-holder` |
| `fmut8-3-listed-anchor` | `rc-common.sh:363` (hash-anchored `^[0-9a-f]{64} .*$name$` without exact filename start anchor) | `rc=1` (`135 PASS, 2 FAIL`) | `unit-listed-decoy-space`, `unit-listed-decoy-subdir` |
| `fmut8-4-finish-set-plus-e` | `install-rc.sh:38` (replace `set +e` with `:` in `finish()`) | `rc=1` (`178 PASS, 10 FAIL`) | `fi-es-rollback-sort-{exit1,exit2,empty,trunc,sig}-{exit,said-kept}` |
