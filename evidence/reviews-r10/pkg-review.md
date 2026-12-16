<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

Verdict: PASS-WITH-FINDINGS

The reconstructed `qubes-virtgpu-dom0` recipe (`150ac634`, `13a610db`) and the signed `r10-rc2` package (`qubes-virtgpu-dom0-0^20261213.1915-1.r10rc2.virtgpulab1.fc41`) reproduce `r9` bit for bit on every shipped binary and debug file, add only the 21 reviewed patches of lanes `sechost` (round 2) and `secnative` (revised), pass all 15 product checks, sort above `r9` and `r10-rc1`, and verify cleanly with only the `r9` lab key (`7406F76088480BD9E8FA7D24BFE778D7F4520614`), with zero private-key copies left outside `<archive-host>`'s `r9` key directory. Withdrawn `r10-rc1` was also checked independently and differs from `r9-rebuild` only by `sechost`'s four round-1 patches.

The `r10-rc2` RPMs do not need to be rebuilt for the bare-metal test on `<amd-host>`. Five script and tooling findings (two Medium, three Low) were reproduced on `<build-host>` and `<archive-host>`:
1. In `dom0/`, `install-rc.sh` suppresses `set -e` throughout automatic rollback (`elif (revert_to_r9 ...)`), `require_no_gpu_units` misses `activating` and `deactivating` GPU units, `SIGTERM`/`SIGINT`/`SIGHUP` bypasses `trap finish EXIT`, and `revert_to_r9` does not restore subpackages added or removed relative to `state-before.txt`.
2. `LIVE-REQUEST.md` pipes `install-rc.sh` and `revert-r9.sh` into `tee` without `pipefail` (masking exit `1` as `0`), and four lane gate scripts (`18-key-scan.sh`, `35-product-check.sh`, `15-dom0-test.sh`, `36-source-diff.sh`) always exit `0` on `FAIL`.
3. `recipe/compare.py` skips 100% of `debugsource` file comparisons (`0 of 0 equal`) whenever `Version` or `Release` differs between two builds.
4. `dom0/rc-common.sh:check_repo()` runs `rpmkeys -K` against dom0's system RPM database instead of an isolated `--dbpath` holding only the lab key before `dnf` runs.
5. `dom0/install-rc.sh` ignores `WITHDRAWN.txt`, and `<build-host>`'s copy of `allgpu-pkg-rc1` lacks `WITHDRAWN.txt`.

For the phase-1 bare-metal test on `<amd-host>`, the orchestrator can run `allgpu-pkg-r10-rc2` safely as-is if it adds `set -o pipefail;` to the remote `ssh <amd-host>` pipelines in `LIVE-REQUEST.md` Steps 2 and 4 and checks `systemctl list-units --all 'xen-vhost-frontend@*' 'qubes-virtgpu-host@*' 'qubes-virtgpu-xenstore@*'` before swapping. Fix F1 to F5 before packaging `r10-rc3` or final `r10`.

All independent verification commands and container fault-injection runs executed in `<build-workspace>` on `<build-host>` (`boot_id` `f5499e3c-8777-430a-b19c-e05bdad32330`) and `<archive-host>` (`boot_id` `4dbd51d9-8c1c-46a5-88a0-5e36cbfc7725`), plus a read-only hash check on `<build-host>` (`<build-workspace>`). Pre/post snapshots confirmed zero modifications to `<build-workspace>` on `<archive-host>` (`<archive-host>-pkg-before.sha256 == <archive-host>-pkg-after.sha256`, `dbb40f1b91b269f3...`) and zero modified files in `<build-workspace>` on `<build-host>`.

## Findings

### F1 (Medium): `dom0/install-rc.sh`, `revert-r9.sh`, and `rc-common.sh` can leave dom0 half-reverted or leak `/root/e2e/LOCK` on rollback failures, transitioning GPU units, fatal signals, or subpackage drift

Locations:
- `dom0/install-rc.sh:22-37` (`take_lock`, `finish()`, `trap finish EXIT`)
- `dom0/revert-r9.sh:16-20` (`adopt_lock`, `trap finish EXIT`)
- `dom0/rc-common.sh:57-72, 143-195` (`installed_names`, `take_lock`, `verify_installed`, `reload_units`, `require_no_gpu_units`, `revert_to_r9`)

Scenarios:
1. `set -e` disabled during automatic rollback (`install-rc.sh:29`, `rc-common.sh:166-195`): `install-rc.sh:29` invokes rollback as `elif (revert_to_r9 "$STATE/repo-r9"); then`. In Bash, testing a subshell in `if` or `elif` disables `errexit` (`set -e`) inside the entire subshell and every function it calls. Inside `revert_to_r9`, the final step `reload_units()` (`rc-common.sh:166-171`) runs `systemctl daemon-reload` without `|| die`, followed by `echo "systemctl daemon-reload: done"`. When `systemctl daemon-reload` fails (`exit 1`), `reload_units` ignores the error, prints `"systemctl daemon-reload: done"`, and returns `0`; `finish()` then logs `"r9 restored with rpm -V clean"` and releases `/root/e2e/LOCK` while systemd PID 1 still caches the candidate's unit definition in memory. Unchecked `mkdir`, `cat`, and `echo` writes in `dnf_from` and `swaplog` likewise lose `set -e` protection during rollback.
2. Transitioning GPU units missed (`rc-common.sh:173-178`): `require_no_gpu_units()` passes `--state=active` to `systemctl list-units`. In systemd, `--state=active` excludes units in `activating`, `deactivating`, and `reloading` states (for example, a unit running `ExecStartPre=+/usr/libexec/qubes-virtgpu/qubes-virtgpu-launch`, waiting on `RestartSec=`, or shutting down right after `qvm-shutdown`). While a GPU unit is `activating` or `deactivating`, `require_no_gpu_units` prints `"active GPU units: none"` and proceeds to overwrite `/usr/bin/qubes-virtgpu-host`, `/usr/bin/xen-vhost-frontend`, and unit files underneath the running process.
3. Unhandled `SIGTERM`/`SIGINT`/`SIGHUP` and pre-trap lock window (`install-rc.sh:22-37`, `rc-common.sh:65-72`): `take_lock` creates `/root/e2e/LOCK` (`mkdir "$LOCK"`) before `trap finish EXIT` is registered at `install-rc.sh:37`, and neither `install-rc.sh` nor `revert-r9.sh` traps `INT`, `TERM`, or `HUP`. In Fedora 41's Bash 5.2, an unhandled fatal signal (`SIGTERM`, `SIGINT`, `SIGHUP`, such as an SSH disconnect or command timeout) terminates the shell without running the `EXIT` trap. If killed before `changed=1`, `/root/e2e/LOCK` is leaked with no `ABORT` record; if killed after `dnf upgrade` (`changed=1`) before `reload_units` and `verify_installed` complete, automatic rollback never runs and dom0 is left with `r10-rc2` installed on disk while systemd still holds `r9`'s unit state.
4. Subpackage additions or removals ignored on revert (`rc-common.sh:57-62, 160-165, 180-195`): `record before` writes the pre-install package list (`sha256header=` lines) to `/var/lib/allgpu-pkg/state-before.txt`, and `revert_to_r9` strips those lines (`grep -v -e '^#' -e 'sha256header='`) and loops only over currently installed packages (`$(installed_names)`). If `qubes-virtgpu-dom0-debuginfo` or `-debugsource` was installed before `install-rc.sh` and removed during testing, `revert-r9.sh` skips reinstalling it, prints `PASS`, and releases `/root/e2e/LOCK`. Conversely, if `-debuginfo` was absent before `install-rc.sh` and installed from `/var/lib/allgpu-pkg/repo-r10-rc2` during crash debugging, `revert-r9.sh` downgrades it to `r9` instead of erasing it, leaving an extra package installed on the shared dom0 host. (Note: we also tested a simulated interrupted `rpm` transaction with both `r9` and `r10-rc2` in rpmdb; `dnf5 downgrade` exited `0` as a no-op, and `verify_installed` caught the duplicate EVR and kept `/root/e2e/LOCK` held.)

Evidence (`<build-host>:<build-workspace>` and `run_buildhost_check2b.sh` in `localhost/allgpu-pkg-dom0test:r9`):
```text
=== CASE 1: set -e disabled inside elif (revert_to_r9 ...) in install-rc.sh finish() ===
SIMULATED daemon-reload failure
systemctl daemon-reload: done
SWAP.log: FAILED after a package change (exit 1); r9 restored with rpm -V clean
SWAP.log: LOCK released
c1 lock dir exists after failed daemon-reload in revert: NO_RELEASED

=== CASE 2a: debuginfo installed before install-rc.sh, erased during live test ===
before install-rc: qubes-virtgpu-dom0-0^20261210.1319-1.virtgpulab1.fc41.x86_64 qubes-virtgpu-dom0-debuginfo-0^20261210.1319-1.virtgpulab1.fc41.x86_64
c2a revert-r9.sh exit=0
PASS revert-r9.sh: qubes-virtgpu-dom0-0^20261210.1319-1.virtgpulab1.fc41.x86_64
c2a packages after revert-r9.sh: qubes-virtgpu-dom0-0^20261210.1319-1.virtgpulab1.fc41.x86_64
c2a lock after revert-r9.sh: released

=== CASE 2b: debuginfo NOT installed before install-rc.sh, installed during live test ===
before install-rc: qubes-virtgpu-dom0-0^20261210.1319-1.virtgpulab1.fc41.x86_64
c2b revert-r9.sh exit=0
c2b packages after revert-r9.sh: qubes-virtgpu-dom0-0^20261210.1319-1.virtgpulab1.fc41.x86_64 qubes-virtgpu-dom0-debuginfo-0^20261210.1319-1.virtgpulab1.fc41.x86_64

=== CASE 3: require_no_gpu_units misses activating / deactivating GPU units ===
unit ActiveState=activating SubState=start
c3 install-rc.sh with activating GPU unit exit=0
active GPU units: none
PASS install-rc.sh: qubes-virtgpu-dom0-0^20261213.1915-1.r10rc2.virtgpulab1.fc41.x86_64

=== CASE 6a/6b: SIGTERM during install-rc.sh ===
c6a after SIGTERM (before package change): lock_exists=YES_LEAKED swaplog_tail=2026-12-13T19:49:59Z allgpu-pkg-r10-rc2 LOCK taken by install-rc.sh
c6b after SIGTERM (after dnf upgrade): installed=qubes-virtgpu-dom0-0^20261213.1915-1.r10rc2.virtgpulab1.fc41.x86_64 systemd_filter_words=102 lock_exists=yes
```

Fix:
1. In `rc-common.sh:reload_units()`, add `|| die "systemctl daemon-reload failed"` directly to `systemctl daemon-reload` (and guard `mkdir`/`cat` in `dnf_from`), and in `install-rc.sh:finish()`, run `revert_to_r9` via a separate script invocation `bash -euo pipefail -c '. "$1/rc-common.sh"; STATE=$2; R9_EVR=$3; revert_to_r9 "$STATE/repo-r9"' _ "$B" "$STATE" "$R9_EVR"` so `set -e` stays active throughout rollback.
2. In `rc-common.sh:require_no_gpu_units()`, pass `--state=active,activating,deactivating,reloading` to `systemctl list-units`.
3. Register `trap finish EXIT` and `trap 'exit 130' INT; trap 'exit 143' TERM; trap 'exit 129' HUP` before calling `take_lock` (tracking `lock_held=0/1` so `finish` releases `/root/e2e/LOCK` only when this process created it).
4. Record the pre-install package names in `$STATE/pkgs-before.txt` during `record before`, and in `revert_to_r9` reinstall any missing package from `pkgs-before.txt`, erase any extra `PKGS` entry absent from `pkgs-before.txt`, and verify `$(installed_names)` equals `pkgs-before.txt`. Also add `\n` to `evr()` (`rpm -q --qf '%{VERSION}-%{RELEASE}\n' "$1"`).

---

### F2 (Medium): `LIVE-REQUEST.md` pipes `install-rc.sh` and `revert-r9.sh` into `tee` without `pipefail`, and four lane gate scripts (`18-key-scan.sh`, `35-product-check.sh`, `15-dom0-test.sh`, `36-source-diff.sh`) exit `0` on `FAIL`

Locations:
- `LIVE-REQUEST.md:40, 44, 49, 64`
- `scripts/18-key-scan.sh:6-17` and `scripts/14-sign-on-<archive-host>.sh:75-76`
- `scripts/35-product-check.sh:38-41`
- `scripts/15-dom0-test.sh:27-30, 182-183`
- `scripts/36-source-diff.sh:5, 16-22, 42`

Scenarios:
1. `LIVE-REQUEST.md:40` and `44` run `ssh <amd-host> 'bash /root/allgpu-pkg-r10-rc2/install-rc.sh ... 2>&1 | tee /root/allgpu-pkg-install.log'` and `ssh <amd-host> 'bash /root/allgpu-pkg-r10-rc2/revert-r9.sh r10-rc2 2>&1 | tee /root/allgpu-pkg-revert.log'`, and define PASS by `"Install: exit status 0"` / `"Restore: exit status 0"`. Without `set -o pipefail;` inside the remote shell string, `ssh` returns `tee`'s exit status (`0`) even when `install-rc.sh` or `revert-r9.sh` exits `1`.
2. `scripts/18-key-scan.sh` counts armored private keys, `gpg-agent` s-expressions, and keyrings, prints the counts, and always exits `0` (and does not check unarmored binary OpenPGP secret-key packets via `gpg --list-packets`). Consequently, `scripts/14-sign-on-<archive-host>.sh:76` (`bash "$A/scripts/18-key-scan.sh" "$A"` under `set -euo pipefail`) does not abort signing if private-key material remains anywhere in `$A` outside `$K` (and line 75 `[ "$(key_dir_state)" = "$before" ] && echo yes || echo NO` likewise prints `NO` without exiting `1`).
3. `scripts/35-product-check.sh:38-41` writes `SUMMARY PASS|FAIL` to `$W/check.txt` and ends with `grep ... | cut -c1-230`, exiting `0` even on `SUMMARY FAIL` or `SETUP-ERROR`.
4. `scripts/15-dom0-test.sh:183` prints `SUMMARY $pass PASS, $fail FAIL` and exits `0` even when `$fail > 0`.
5. `scripts/36-source-diff.sh` runs under `set -uo pipefail` (no `-e`), sets `bad=1` on sha256 mismatch without returning non-zero, and exits `0` even when patch sums, applied trees, or changed-file lists fail.

Evidence (`<archive-host>:<build-workspace>`, `<build-host>` `dom0-edge-cases.log`, and `run_buildhost_check2b.sh`):
```text
c8 exit status of 'bash install-rc.sh wrong-cand 2>&1 | tee ...': 0 (log: ... FAIL: this bundle holds r10-rc2, not wrong-cand)

18-key-scan.sh on dir with armored private key + private-keys-v1.d: exit=0
<build-workspace> armored private key blocks 1, gpg-agent private-key files 0, key directories or keyrings 1

35-product-check.sh r9 (failing control): exit=0
SUMMARY FAIL passed=6 failed=9 setup-errors=0
```

Fix:
- Prefix the remote commands in `LIVE-REQUEST.md` Steps 2 and 4 with `set -o pipefail; `.
- In `scripts/18-key-scan.sh`, accumulate `found=$((found + a + s + k))` (plus a `gpg --batch --list-packets` check for `secret key packet` / `secret subkey packet`) and end with `[ "$found" = 0 ]`; in `scripts/14-sign-on-<archive-host>.sh:75`, assert `[ "$(key_dir_state)" = "$before" ] || { echo "FAIL r9 keys dir changed"; exit 1; }`.
- End `scripts/35-product-check.sh` with `[ "$f" = 0 ] && [ "$e" = 0 ] && [ "$p" = 15 ]`, end `scripts/15-dom0-test.sh` with `[ "$fail" = 0 ]`, and propagate failures in `scripts/36-source-diff.sh` with a non-zero exit code.

---

### F3 (Low): `recipe/compare.py` skips 100% of `debugsource` file comparisons (`0 of 0 equal`) when comparing builds with different EVRs

Locations:
- `recipe/compare.py:99-115`
- `evidence/compare-r9-vs-rc1.txt:275-287`
- `evidence/compare-r9-vs-rc2.txt:275-287`

Scenario:
`compare_package()` builds `common = sorted(set(fo) & set(fn))` over full RPM paths. Every file in `-debugsource` lives under `/usr/src/debug/qubes-virtgpu-dom0-%{VERSION}-%{RELEASE}.%{ARCH}/` (and `.debug`/`.dwz` paths in `-debuginfo` carry build IDs and EVRs). For same-EVR comparisons (`r9` vs `r9-rebuild`), `common` contains all `1,307` paths and compares every file. For cross-EVR comparisons (`r9` vs `r10-rc1` or `r9` vs `r10-rc2`), `common` is empty (`[]`), `not differ` evaluates to `True`, and `compare.py` prints `SAME debugsource file digest 0 of 0 equal` while skipping the `content differs:` and `mtime differs:` checks altogether.

Evidence (`<internal-record>`):
```text
DIFF debugsource file list 1307 vs 1300 paths; only old ['/usr/src/debug/qubes-virtgpu-dom0-0^20261210.1319-1.virtgpulab1.fc41.x86_64', ...]
SAME debugsource file mode 0 of 0 equal
...
SAME debugsource file digest 0 of 0 equal
```

Fix:
In `recipe/compare.py`, normalize `-debugsource` paths by stripping the leading `/usr/src/debug/qubes-virtgpu-dom0-<evr>.<arch>` prefix before computing `file list` differences and `common`.

---

### F4 (Low): `dom0/rc-common.sh:check_repo()` checks RPM signatures against dom0's global RPM database instead of an isolated lab-key `--dbpath` before `dnf` runs

Locations:
- `dom0/rc-common.sh:99-111` (`check_repo`)
- `dom0/install-rc.sh:50-51, 62-68`
- `dom0/revert-r9.sh:27-29`

Scenario:
`check_repo()` verifies `repomd.xml.asc` in a temporary GPG homedir containing only `$2` (`RPM-GPG-KEY-virtgpu-lab`), then runs `rpmkeys -K "$f"` without `--dbpath`. Unlike `scripts/46-verify-in-container.sh:4-13`, `rpmkeys -K` without `--dbpath` accepts an RPM signed by any key imported in dom0's `/var/lib/rpm`. `install-rc.sh:67` checks `Key ID bfe778d7f4520614$` only after `dnf upgrade` has already installed the RPM and executed its `%pre` and `%post` scriptlets as root (`revert-r9.sh` relies on `check_r9_files`'s pinned `R9_SHA256`). Because `repomd.xml.asc` is checked against `$KEY_FPR` before `dnf` and pins `primary.xml`'s package sha256s, this is a defense-in-depth gap rather than an unassisted bypass.

Evidence (`<build-host>` `run_buildhost_check2b.sh` Case 4):
```text
other_fpr=E412FA220C406B9F6872791E7F76365C8D1344AF
system rpmdb rpmkeys -K: /w/other.rpm: digests signatures OK
other.rpm pgpsig tag: RSA/SHA256, Sun Dec 13 19:52:59 2026, Key ID 7f76365c8d1344af
isolated --dbpath rpmkeys -K: rc=1 out=/w/other.rpm: digests SIGNATURES NOT OK
```

Fix:
In `dom0/rc-common.sh:check_repo()`, create `local db; db=$(mktemp -d)`, run `rpmkeys --dbpath="$db" --import "$2"`, run `rpmkeys --dbpath="$db" -K "$f"`, and remove `$db` before returning.

---

### F5 (Low): `dom0/install-rc.sh` ignores `WITHDRAWN.txt`, and `<build-host>`'s copy of `allgpu-pkg-rc1` lacks `WITHDRAWN.txt`

Locations:
- `dom0/install-rc.sh:16-20`
- `<build-host>:<build-workspace>`

Scenario:
On `<archive-host>`, `r10-rc1` was withdrawn by writing `WITHDRAWN.txt` into `repo-rc1/` and `allgpu-pkg-rc1/`. Because `(cd "$B" && sha256sum -c --quiet SHA256SUMS)` checks only the files listed in `SHA256SUMS` and ignores extra unlisted files, `install-rc.sh` still installs a bundle that contains `WITHDRAWN.txt`. On `<build-host>`, `<build-workspace>` has no `WITHDRAWN.txt` at all (only `repo-rc1/PROVISIONAL.txt`).

Evidence (`<build-host>` `dom0-edge-cases.log` Case 7 and `check1.log`):
```text
=== Check WITHDRAWN.txt presence on <build-host> ===
<build-workspace>
<build-workspace>

c7 install-rc.sh on bundle containing WITHDRAWN.txt: exit=0 (PASS install-rc.sh: qubes-virtgpu-dom0-0^20261213.1915-1.r10rc2.virtgpulab1.fc41.x86_64)
```

Fix:
Add `[ ! -e "$B/WITHDRAWN.txt" ] && [ ! -e "$B/$REPO/WITHDRAWN.txt" ] || die "candidate $CANDIDATE is WITHDRAWN"` near the top of `dom0/install-rc.sh`, and copy `WITHDRAWN.txt` into (or remove) `<build-host>:<build-workspace>`.

---

## Checked and holds

Every focus item and claim (C1 to C7) in `REVIEW-REQUEST.md` and every task-prompt check was independently verified:

1. Recipe structure and git hygiene (`<build-host>:<build-workspace>`, commits `150ac634` and `13a610db`, `recipe/qubes-virtgpu-dom0.spec.in`, `recipe/build-rc.py`, `recipe/make-manifests.py`):
   - Branch `allgpu/pkg` is clean (`git --no-optional-locks status --porcelain` empty), authored by `faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>`, carries `Co-authored-by: sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com>`, has `0` `Signed-off-by:` trailers, and matches `L/{recipe,dom0}` and all tracked files in `L/scripts`.
   - Sources are pristine upstream (`7` `git archive | gzip -n -9` tarballs, `rutabaga_gfx-0.1.85.crate`, two deterministic `mtime=@0` `cargo vendor --locked --versioned-dirs` tarballs, `9` unit/test files, and `Source21` manifest). `%autopatch -p1 -m <base> -M <base+999>` runs with Fedora 41's `%{_default_patch_fuzz} = 0`, `cmp units/qubes-virtgpu.sysusers %{SOURCE36}` guards `%pre` sysusers consistency, and `rpmbuild --rebuild` runs as unprivileged `mockbuild` under `--network=none`.
   - Private library isolation holds: `__provides_exclude_from ^%{_libdir}/qubes-virtgpu/.*$` and `__requires_exclude ^libvirglrenderer\\.so.*$` keep `libvirglrenderer.so.1` out of RPM `Provides` and `Requires`, while `/usr/bin/qubes-virtgpu-host` carries `RUNPATH [/usr/lib64/qubes-virtgpu]` (`--enable-new-dtags`) and `FDO_PACKAGING_METADATA`.
   - Maintainer notes for future upstream packaging: `LICENSE.dependencies` intentionally uses mode `0664` (`build-rc.py:254`) solely to match `r9` bit for bit (switch to `0644` when upstreaming), and `%check` exercises the `server` workspace (product features and `--features xen`), `frontend`, and `units` `pytest`, while `virglrenderer` builds with `-Dtests=false` (avoiding extra Mesa/epoxy build dependencies in the dom0 build root) and `rutabaga_gfx`'s internal `#[test]` unit test is covered in lane `secnative`'s suite rather than workspace `cargo test`.

2. Claim C1 (`r9` equivalence, recipe 1 and recipe 2; `check1.log` via `audit_rpms.py`):
   - Reference `r9/rpms/*.rpm` hashes match `r9`'s pinned bundle digests (`0058ea79...`, `658a25b0...`, `ad2438f6...`).
   - Direct `rpm2cpio | cpio` extraction and hashing of every filesystem entry across `r9`, `builds/r9-rebuild-recipe1/RPMS`, and `builds/r9-rebuild/RPMS` (recipe 2) confirmed:
     - `reb1` and `reb2` extracted trees are 100% identical across `main` (`37` entries), `debuginfo` (`22` entries), and `debugsource` (`1,310` entries).
     - In `main`, `36` of `37` entries are byte- and mode-identical to `r9`, including `/usr/bin/qubes-virtgpu-host` (Build ID `a1e0c5b6cc5e94d1d2b1b54c6007a2a2eb81e4bc`), `/usr/bin/xen-vhost-frontend` (Build ID `19b5f559799eb76c034c1bd416f30a876646701a`), `/usr/lib64/qubes-virtgpu/libvirglrenderer.so.1.11.0` (Build ID `6b7e4e828abebfb1a9eb8c121c8cc0ee97d897e4`), and all units, helpers, udev rules, and sysusers files. Only `LICENSE.dependencies` differs, and `diff -u` confirmed all `199` crate rows are identical and only the `# Base sources` comment URLs/tarball reference differ as documented.
     - In `debuginfo`, `22` of `22` entries (`0` differing bytes) match `r9`.
     - In `debugsource`, `1,309` of `1,310` entries are byte-identical to `r9`; `diff -u` on `rust-vmm-xen/xen-store/src/xs.rs` confirmed the difference is confined to `#[cfg(test)]` byte-escape spelling (`\04` vs `\x004`, `\01` vs `\x001`) and a 3-line `rustfmt` reflow.

3. Task-prompt check 2 and Claim C2 (`debugsource` and `%prep` diffs for withdrawn `r10-rc1` and active `r10-rc2`; `check1.log` and `run_buildhost_check1b.sh`):
   - `server-vendor.tar.gz` (`e2a501ff53216c20...`) and `frontend-vendor.tar.gz` (`b9b68f81f04dfdb5...`) are byte-identical across `r9-rebuild`, `r10-rc1`, and `r10-rc2` (`0` crate changes).
   - Withdrawn `r10-rc1` (4 `sechost` round-1 patches): applying the 4 patches with `patch -p1 --fuzz=0` onto `r9-rebuild`'s `%prep` tree yields a tree 100% identical to `builds/r10-rc1/bp/tree` (`9` changed files == the `9` files named by the 4 patches). Normalized `debugsource` diff (`reb2` vs `rc1`, `1,306` entries each, `0` added/removed) shows exactly the `6` non-test Rust source files touched by the 3 Rust patches (`units/xen-vhost-frontend@.service` and 2 test files are not DWARF compilation units).
   - Active `r10-rc2` (21 patches: `10` from `sechost` round 2, `11` from `secnative` revised): applying the 21 patches with `patch -p1 --fuzz=0` onto `r9-rebuild`'s `%prep` tree yields a tree 100% identical to `builds/r10-rc2/bp/tree` (`34` changed files == the `34` files named by the 21 patches). Normalized `debugsource` diff (`1,306` entries in `reb2` vs `1,299` in `rc2`) shows `0` unexpected additions, `7` removed entries (`rutabaga_gfx/src/cross_domain` and its 6 `.rs` files, confirming DWARF absence of `cross_domain` in the product binary), and `19` changed C/Rust source files, every one accounted for by the 21 patches.

4. Claim C3 and server patch `0055` merge decision (`run_buildhost_check1b.sh` and `<build-host>` check):
   - Verified `<build-host>:<build-workspace>` (`a7326a01...`, 10 patches) and `<build-host>:<build-workspace>` (`18ff8ac03eb4089607a034cc219780f011d5ec13c3b0502a17fc19ff0ff93634`, matching the 10 unchanged `virglrenderer` and `rutabaga_gfx` patches in `r10-rc2.manifest`).
   - Line-by-line hunk-normalized diff between `secnative`'s `qubes-virtgpu-host/0001-Make-cross-domain-support-a-default-on-build-feature.patch` (`767963f6...`, 22 `+#[cfg(feature = "cross-domain")]` lines) and `inputs/pkg-rebased-r2/server/0001-Make-cross-domain-support-a-default-on-build-feature.patch` (`4dddcd30...`, 26 `+#[cfg(feature = "cross-domain")]` lines) confirmed the rebase adds only the 4 `#[cfg(feature = "cross-domain")]` attributes on `sechost`'s `with_grant_device_double` helper and 3 new grant-device startup tests in `vhost-device-gpu/tests/startup.rs`.
   - `builds/r10-rc2/logs/rpmbuild.log` confirmed `%check` passed both server runs (`23+1+2 = 26` passed under `--no-default-features --features native-contexts,xen`, including `a_native_only_build_refuses_the_cross_domain_capset`; `72+2+1+6+13+9+14 = 117` passed under `--features xen`, including all 5 grant-device startup tests), `122` `frontend` tests, and `462` `units` `pytest` tests.

5. Claim C4 (`r10-rc2` product build checks; `run_buildhost_check2b.sh`):
   - Re-ran the 15 product checks redirected to `<build-workspace>`: `r10-rc2` passed `15` of `15` (`0` `boundary-*.so` files, native-only server cargo features, no `rutabaga_gfx` `cross_domain` feature, no `ci-virgl` feature, `0` `WAYLAND_DISPLAY`/`XDG_RUNTIME_DIR`/cross-domain strings in `qubes-virtgpu-host`, `0` `vrend_`/`vn_`/`venus`/`virgl_video` symbols in `libvirglrenderer.so.1.11.0`, `-Ddrm-media-engines=false` policy active, `--help` offers only `drm`, `--capset cross-domain` and `--capset virgl` exit `2`, non-GPU and missing-GPU `--capset drm` starts exit `1`), while the `r9` negative control failed `9` of `15`.

6. Claim C5 (version ordering and package metadata; `check1.log` and `compare-r9-vs-rc2.txt`):
   - `rpm.vercmp` in Fedora 41 `rpm` returns `1` for `r10-rc2` (`0^20261213.1915-1.r10rc2.virtgpulab1.fc41`) against `r9` (`0^20261210.1319-1.virtgpulab1.fc41`), `r10-rc1` (`0^20261213.1715-1.r10rc1.virtgpulab1.fc41`), and `r10-rc2-preview` (`0^20261213.1900-1.r10rc2preview.virtgpulab1.fc41`), and a final `r10` release without `.r10rc2` sorts above `r10-rc2` (`vercmp('0^20261213.1915-1.virtgpulab1.fc41', '0^20261213.1915-1.r10rc2.virtgpulab1.fc41') = 1`).
   - `r10-rc2` preserves `r9`'s `49` typed `Requires`, `169` `Provides` (differing only in the self-versioned `qubes-virtgpu-dom0` provides), file modes/owners, and `301`-byte scriptlets, and ships the `7` `SystemCallFilter=` lines (`53` syscalls) in `xen-vhost-frontend@.service`.

7. Claim C6 (RPM and repodata signatures with only the lab key, and private-key absence; `<archive-host>-sig-key.log` and `call_5381735175934351991`):
   - Verified `SHA256SUMS` of `<archive-host>:<build-workspace>` (`f5e82443...`, 11 files), `<archive-host>` and `<build-host>` copies of `allgpu-pkg-r10-rc2` (`96ca38ea...`, 27 files, byte-identical), and withdrawn `repo-rc1` / `allgpu-pkg-rc1`.
   - Using an independent Python verifier (`verify_repodata_chain.py`) inside a `--network=none` container with a fresh empty `--dbpath` and empty `GNUPGHOME` importing only `RPM-GPG-KEY-virtgpu-lab` (verified public-only via `gpg --list-packets`, exact fingerprint `7406F76088480BD9E8FA7D24BFE778D7F4520614`), all `9` `r10-rc2`/`r9` RPMs (plus `6` `rc1` RPMs) printed `digests signatures OK` (`key ID f4520614: OK`), all `repomd.xml.asc` signatures produced `VALIDSIG 7406F76088480BD9E8FA7D24BFE778D7F4520614`, every `repomd.xml` -> `primary.xml` -> `.rpm` sha256 chain matched, a signature-stripped control printed `digests OK` (rejected), and a rogue-key control exited `1` with `SIGNATURES NOT OK`.
   - Deep private-key scans (ASCII armor, `gpg-agent` s-expressions, keyring filenames, `podman ps -a`, and `gpg --list-packets` on all key/signature files) across `<archive-host>:<build-workspace>`, `<build-host>:<build-workspace>`, workstation `<local-scratch>`, and `<internal-record>` found `0` private-key copies (`keys-copy` absent; `<archive-host>` `lending-r9-offhost/keys` modes remain `0700`/`0600`). Note F2 on `18-key-scan.sh`'s `0` exit status.

8. Claim C7 (`dom0` install-and-revert happy path and negative controls; subject to F1, F2, F4, and F5):
   - In the Fedora 41 systemd container (`localhost/allgpu-pkg-dom0test:r9`), the happy-path `install-rc.sh r10-rc2 0^20261213.1915-1.r10rc2.virtgpulab1.fc41` upgrade and `revert-r9.sh r10-rc2` downgrade restore `r9`'s exact RPM (`SHA256HEADER` equal, `rpm -V` clean, `7/7` watched unit/helper hashes restored, systemd `SystemCallFilter` restored, `/root/e2e/LOCK` released), and the 16 pre-change negative controls in `15-dom0-test.sh` fail closed before touching `r9`. Edge cases outside those 91 assertions are documented in F1, F4, and F5.
