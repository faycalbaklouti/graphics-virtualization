# Independent Adversarial Security & Code Review — r11 Tracks 6, 7, and 8b (Round 2)

- Reviewer model family: Gemini (`gemini-neon`, independent cross-family re-review of Claude Opus 5.5 author lane)
- Scope: `/srv/qubes-lab/runs/r11/tracks678-ci-supplychain-mgr/` (`HANDOFF.md`, `REVIEW-gemini-r1.md`, `repo-changes.patch`, `repo-applytree/`, `repo-merged/`, `ci-workflow/`, `supply-chain/`, all 5 rebuilt RPMs, and Round 2 logs)
- Mode: strictly read-only on all source files, RPMs, and git history; only this review report file was written.

## Verdict: REJECT

Summary of Round 2 findings: **0 BLOCKER, 2 HIGH, 1 MEDIUM, 3 LOW, 3 NIT** (16 of 18 Round 1 findings fully resolved; 2 Round 1 findings partially resolved/open due to `openqa_virtio_gpu.pm` + `curl_via_netvm` bugs and stale `supply-chain/iso/repack-r11.patch`).

Round 2 made substantial, high-quality progress. Every rebuilt RPM (`qubes-virtgpu-ci-llvmpipe-1.0-1`, `qubes-virtgpu-manager-1.0-6`, `qubes-virtgpu-lab-repo-1.0-{15,16}`, `qubes-virtgpu-lab-vm-repo-1.0-4`) matches its Round 2 sources byte-for-byte, passes all real systemd 256.17 unit/CUSE/mutant tests (18/18), manager tests (40/40), ops tests (7/7), `lend-qa` unit tests (418/418, 0 failures, 1 pre-existing skip) + mutant kill + verifier, signing/tamper tests (27/27), CI-package guard tests (8/8), and privacy scan across all 2,806 tracked files (0 findings; 0 secrets/host aliases in `repo-changes.patch` and all 5 RPMs). **None of the 5 RPMs require rebuilding for Round 3.**

However, Round 2 cannot ship due to two `HIGH` issues in `components/qubes-ci/openqa_virtio_gpu.pm` (a Round 2 regression switching stdout redirection to `curl -o` under `curl_via_netvm`, which writes the RPM inside `sys-net` instead of dom0 and guarantees 100% failure in real Qubes openQA, plus unquoted shell command injection in `sys-net` and arbitrary dom0 file read via `@` through `curl_via_netvm`'s `curl()` wrapper) and one `MEDIUM` issue (`supply-chain/iso/repack-r11.patch` was never regenerated and still contains the broken Round 1 r10.2 pins and `/liverpms` path).

---

## Round 1 Closure Table (18 Findings)

| Finding | Round 1 Severity | Round 2 Status | Verification Evidence |
|---|---|---|---|
| BLOCKER-1 | BLOCKER | **RESOLVED** | `qubes-virtgpu-host@.service:51,66` adds `BindReadOnlyPaths=/run/qubes-virtio-gpu/%i` and `DeviceAllow=/dev/xen/xenbus rw`, packaged verbatim into `qubes-virtgpu-ci-llvmpipe-1.0-1.fc41.x86_64.rpm` (`0e915d68...`). Verified under real Fedora 41 systemd 256.17 enforcing `DevicePolicy=closed` with CUSE `/dev/xen/xenbus` (`0660 root:qubes`) and `/dev/xen/gntdev`: Round 1 fails, Round 2 starts, dynamic user cannot open `xenbus` and opens `gntdev`, and mutants `no-record-bind` and `no-xenbus-allow` are both killed (`logs/r2/units-systemd-r1.out`, `logs/r2/final/ci.out`). |
| HIGH-1 | HIGH | **OPEN** (partial fix + regression) | Dom0 single-quote breakout, `TEST_TEMPLATES` validation, and `-L`/`--proto =https --proto-redir =https` were added, **but** Round 2 introduced `HIGH-R2-1` (`-o` breaks `curl_via_netvm` 100% on real openQA) and left `HIGH-R2-2` (`;`, `&`, `$(...)`, `@` in `VIRTGPU_CI_RPM_URL` execute unquoted in `sys-net` / trigger `<$inputfile` dom0 file read in `curl_via_netvm`). |
| HIGH-2 | HIGH | **RESOLVED** | `nested-ci-driver.py:127` matches full `MARKER:(\d+)\r?\n`; `verdict()` (`:141-145`) and `openqa_virtio_gpu.pm:74-75` require `Ran N tests` (`N > 0`) and bare `^OK$` (rejecting any `skipped=`); `COLLECT` runs after failures, preserves first failing `rc`, guards `os.path.isfile(integ)`, extracts with `filter="data"`, sends `poweroff` in `finally:`, and validates + `shlex.quote()`s `template`. Independently ran `test-nested-runner.sh`: 16/16 pass. |
| HIGH-3 | HIGH | **OPEN** (partial fix) | `supply-chain/iso/repack-r11.sh` updated to r11 packages (`manager-1.0-6`, `lab-repo-1.0-15`, `lab-repo-1.0-16`), `repack-dnf5-gate-r11.txt`, `--check-inputs`, and mounted-only scan paths (`logs/r2/final/r2-repack-inputs.out`), **but** `supply-chain/iso/repack-r11.patch` was not updated (still Round 1 with `lab-repo-1.0-11` / r10.2 / `/liverpms`, see `MEDIUM-R2-1`), and `qubes-video-va-radeonsi-*.rpm` is omitted from `SCAN_RPMS` (`LOW-R2-3`). |
| MEDIUM-1 | MEDIUM | **RESOLVED** | 3-way `PropagatesStopTo=` added across `xen-vhost-frontend@.service`, `qubes-virtgpu-host@.service`, and `qubes-virtgpu-xenstore@.service` (handling systemd v256 anchor-only propagation); `qubes-virtgpu-ci-check:58-61` captures `systemctl` output fail-closed and checks `--state=active,activating,reloading,deactivating` (systemd marks activating before `ExecStartPre`, preventing two concurrent frontends). Verified in real systemd 256.17 (all stop/death cases + 4 mutants killed, `logs/r2/final/ci.out`) and `test-ci-check.sh` (23/23). |
| MEDIUM-2 | MEDIUM | **RESOLVED** | `supply-chain/iso/refuse-ci-packages.sh:11-29` scans all `*.rpm` files/symlinks, fails closed on `rpm -qp` errors, and rejects on filename `qubes-virtgpu-ci-*`, `%{NAME}` `qubes-virtgpu-ci*`, or `%{SUMMARY}` `CI ONLY*`. Verified in `logs/r2/final/r2-guard-tests.out` (8/8 pass vs 4/8 Round 1 bypasses). |
| MEDIUM-3 | MEDIUM | **RESOLVED** (minor newline edge case in `LOW-R2-2`) | `qa/ci/privacy-scan.py:57-70` narrows `is_version()` to strict NEVR (`-` or dependency op + numeric release) or adjacent `conformance|version|section|§|virtio X.Y,`. All 9 previously missed address forms now fail (`test_privacy_scan.py` 5/5 pass). Verified all 4 entries in `privacy-scan-exceptions.txt` by SHA-256 and exact file line (Vulkan `1.4.5.3`, dnf5 `5.2.17.0`, corrupted Xen `4.19.6.6`); confirmed exceptions cannot suppress secrets/keys/denylist. Independently ran scan on `repo-merged`: 2,806 files, 0 findings. See `LOW-R2-2` for `$` vs `\Z`. |
| MEDIUM-4 | MEDIUM | **RESOLVED** | `ops/upstream-security-sync.py` adds expat `refuse_doctype()` (`:63-82`), `MAX_XML = 512 MiB` bounded decompression for `.zst`/`.gz`/`.xz` (`:119-146`), `LOCATION`/`EPOCH`/`VERSION` validation and `None` checks (`:157-180`), and `path.resolve().parent == root` check (`:218-219`). Independently ran `ops/tests` with `-W error`: 7/7 pass. See `NIT-R2-3`. |
| MEDIUM-5 | MEDIUM | **RESOLVED** | `qubes-virtgpu-ctl:99` persists `upstream.merge(upstream.load(), check)` so transient check failures preserve prior `ok=True` `checked` timestamp and `updates` while recording `last_attempt` and `error`; `held_back()` (`upstream.py:299-313`) checks against the newest installed base EVR across both lab and official builds (clearing installonly `kernel-latest` once an official kernel is co-installed); `security_status()` keeps known held-back updates at `ERROR` at any age while recomputing against live installed RPMs on every refresh. Independently ran manager tests with `-W error`: 40/40 pass. |
| MEDIUM-6 | MEDIUM | **RESOLVED** (stale copy in `RUN/ci-workflow/ci.yml`, see `LOW-R2-1`) | `qa/lend-qa/tests/test_vendor.py:309-362` builds a self-contained temp Intel S03 `CaseData` fixture from generated `S03/basic`, verifies `software/i915-trace.txt` is read and `software/server-log` is not; `logs/r2/lendqa/` confirms 418 run, 0 failures, 1 pre-existing skip (`S06/nvidia-synthetic`), mutant `allgpu-s03-intel-software-log-read` killed by this test, and verifier `PASS ORACLES`. `repo-changes.patch`'s `.github/workflows/ci.yml:49-53` adds `id: verifier` and `if: ${{ success() || steps.verifier.outcome == 'failure' }}`. |
| LOW-1 | LOW | **RESOLVED** | `supply-chain/labrepo/virtgpu-lab-vm.repo:27-35` sets `skip_if_unavailable=0` on `[virtgpu-lab-agent-deps]` and clarifies multi-key trust in comment; packaged identically in `lab-repo-1.0-{15,16}` and `lab-vm-repo-1.0-4`. `logs/r2/sign-r2.out` confirms `NEW_TAMPERED_AS_SHIPPED` and `NEW_UNSIGNED_AS_SHIPPED` now exit `1`. |
| LOW-2 | LOW | **RESOLVED** | `LC_ALL=C` added to `sign-release.sh:13` and `verify-release-signatures.sh:10`; `$ISO` validated on `verify-release-signatures.sh:14`; exact part match uses `awk` (`$2 == f` + 64-hex check, `:33`). `logs/r2/sign-r2.out` confirms lookalike part and 3 hostile ISO names refused (27/27 pass). |
| LOW-3 | LOW | **RESOLVED** | `upstream.py:254-278` validates all cached `UpstreamCheck` and `Update` fields against `FIELDS` and `TIMESTAMP` (guaranteeing `split_evr()` cannot raise `ValueError`); `run_check()` (`:217-222`) sets `timeout=CHECK_TIMEOUT` (1200s) and catches `subprocess.TimeoutExpired`. |
| LOW-4 | LOW | **RESOLVED** | `%config(noreplace)` retained; `%posttrans` warning added to `qubes-virtgpu-lab-repo.spec:48-51` and `qubes-virtgpu-lab-vm-repo.spec:20-23` (verified via `rpm -qp --scripts` and `logs/r2/final/build.out` `UPGRADE_PASS`); `README.txt:26-31` documents `.rpmnew` merge steps. |
| NIT-1 | NIT | **RESOLVED** | `qubes_tests_integ_virtio_gpu.py:281` asserts `server.isdigit() and int(server) > 0`; `run-nested-ci-llvmpipe.sh:34,81` supports `OVMF_CODE` override and 30s bounded `SIGTERM` before `SIGKILL`; `core-admin/0001-*.patch` regenerated and verified byte-equal (332/332 lines, `logs/r2/integ-load.log`). |
| NIT-2 | NIT | **RESOLVED** | Extracted `qa/ci/shell-syntax.sh:12` including `#!/usr/bin/env sh*`; verified 149 scripts, 0 bad on `repo-merged`. |
| NIT-3 | NIT | **RESOLVED** | `bin/qubes-virtgpu-ctl:94` prints the remediation command once (inside `security.message`). |
| NIT-4 | NIT | **RESOLVED** | `upstream.py:33-38,316-325` upgrades each held-back family's full `includepkgs` pattern set (1-to-1 match with `virtgpu-lab.repo:13`), `shlex.quote()`d. |

---

## Round 2 Findings (New & Remaining)

### HIGH

#### HIGH-R2-1 (Track 6 — Regression): `openqa_virtio_gpu.pm` passes `-o` to `curl_via_netvm`, writing the RPM inside `sys-net` instead of dom0 (100% failure in real openQA)
- **Location:** `components/qubes-ci/openqa_virtio_gpu.pm:50,55-56`
- **Attack / failure scenario:**
  Line 50 loads Qubes openQA's `curl_via_netvm` (`QubesOS/openqa-tests-qubesos/lib/networking.pm:89-103`), which replaces `curl` in dom0's shell with:
  ```bash
  curl() {
      local allargs="$*"
      ...
      qvm-run --no-gui -p sys-net "curl $allargs"
  }
  ```
  Round 1 redirected stdout in dom0 (`curl -sSf '$rpm_url' > qubes-virtgpu-ci-llvmpipe.rpm`), so `qvm-run -p`'s stdout landed in dom0's `qubes-virtgpu-ci-llvmpipe.rpm`. Round 2 changed line 55 to `curl --proto =https --proto-redir =https -fsSL -o qubes-virtgpu-ci-llvmpipe.rpm '$rpm_url'`. Under `curl_via_netvm`, `-o qubes-virtgpu-ci-llvmpipe.rpm` executes inside `sys-net`, saving the file in `sys-net` and producing no file in dom0. Line 56 (`sha256sum --strict -c`) then fails 100% of the time in real Qubes openQA with `No such file or directory`. `test-openqa-module.sh:38` mocked `curl_via_netvm` as a no-op and therefore missed the regression.
- **Exact fix requirement:**
  Restore stdout redirection in dom0:
  `assert_script_run("curl --proto =https --proto-redir =https -fsSL '$rpm_url' > qubes-virtgpu-ci-llvmpipe.rpm", timeout => 300);`
  and assert stdout redirection (and absence of `-o`) in `test-openqa-module.sh`.

#### HIGH-R2-2 (Track 6 — Incomplete `HIGH-1` fix): `VIRTGPU_CI_RPM_URL` allowlist still permits shell command injection in `sys-net` and arbitrary dom0 file read via `@` through `curl_via_netvm`
- **Location:** `components/qubes-ci/openqa_virtio_gpu.pm:40,50,55`
- **Attack / failure scenario:**
  Dom0's bash strips the single quotes around `'$rpm_url'` on line 55 before invoking the `curl()` bash function installed by `curl_via_netvm`. Inside `curl()` (`networking.pm:89-103`), `allargs="$*"` is interpolated **unquoted** into `qvm-run --no-gui -p sys-net "curl $allargs"`, and any `@` triggers dom0 stdin redirection:
  ```bash
  if [[ "$allargs" = *"@"* ]]; then
      inputfile=${allargs#*@}
      inputfile=${inputfile%% *}
      allargs=${allargs/\@$inputfile/\@-}
  fi
  if [ -n "$inputfile" ]; then
      qvm-run --no-gui -p sys-net "curl $allargs" <$inputfile
  ```
  Line 40 currently allows `m{\Ahttps://[A-Za-z0-9._~:/?#\[\]\@!\$&()*+,;=%-]+\z}`, which accepts:
  1. `;`, `&`, `$`, `(`, `)`: arbitrary shell command execution inside `sys-net` (e.g., `https://example.org/x.rpm;id` or `https://example.org/$(id)`), and breaks unquoted `&` query strings.
  2. `@`: causes dom0 to open `<$inputfile` and stream an arbitrary dom0 file to `sys-net` (e.g., `https://example.org/@/etc/passwd`).
  3. `#`, `?`, `*`, `[`, `]`, `~`: shell comment truncation and glob/tilde expansion in `sys-net`.
- **Exact fix requirement:**
  Restrict `$rpm_url` on line 40 to characters that are inert under unquoted `/bin/sh` expansion in `sys-net` and exclude `@`:
  `m{\Ahttps://[A-Za-z0-9._:/=,+%-]+\z}`
  (covers GitHub release asset URLs, Radicle HTTP mirrors, and percent-encoded paths while rejecting `;`, `&`, `$`, `(`, `)`, `@`, `#`, `?`, `*`, `[`, `]`, `!`, `~`, `'`, `"`, whitespace, and control chars). Add negative test cases in `test-openqa-module.sh` for `;`, `$(...)`, `@/etc/passwd`, `&`, and `#` in `VIRTGPU_CI_RPM_URL`.

---

### MEDIUM

#### MEDIUM-R2-1 (Track 7 — Incomplete `HIGH-3` fix): `supply-chain/iso/repack-r11.patch` was not regenerated and still ships Round 1's stale r10.2 pins and broken `/liverpms` check
- **Location:** `supply-chain/iso/repack-r11.patch` (byte-for-byte identical to `r1-snapshot/supply-chain/iso/repack-r11.patch`)
- **Attack / failure scenario:**
  Round 1 `HIGH-3` explicitly required updating both `supply-chain/iso/repack-r11.sh` and `supply-chain/iso/repack-r11.patch`. Only `repack-r11.sh` was updated. `repack-r11.patch:26` still references `qubes-virtgpu-lab-repo-1.0-11.fc41.noarch.rpm` and leaves r10.2 `qubes-virtgpu-manager-1.0-5`, `repack-dnf5-gate-r10.2.txt`, and the unmounted `/liverpms/qubes-virtgpu-lab-repo-1.0-12` scan check intact. Applying `repack-r11.patch` to `repack-r102-v5.sh` reproduces the broken Round 1 script instead of the Round 2 `repack-r11.sh`.
- **Exact fix requirement:**
  Regenerate `supply-chain/iso/repack-r11.patch` from `repack-r102-v5.sh` vs the updated `supply-chain/iso/repack-r11.sh` (or remove `repack-r11.patch` if unused, updating `HANDOFF.md`), and verify `patch --dry-run` produces exact byte equality with `repack-r11.sh`.

---

### LOW

#### LOW-R2-1 (Track 6): `RUN/ci-workflow/ci.yml` deliverable is stale (Round 1 copy)
- **Location:** `/srv/qubes-lab/runs/r11/tracks678-ci-supplychain-mgr/ci-workflow/ci.yml` (mtime `10:41:52 UTC` vs `repo-applytree/.github/workflows/ci.yml` at `12:33:18 UTC`)
- **Details:** `HANDOFF.md` lists `ci-workflow/ci.yml` under Deliverables as matching `repo-overlay/.github/workflows/ci.yml`, but `ci-workflow/ci.yml` is still the Round 1 version (inline shell loop missing `#!/usr/bin/env sh`, missing `id: verifier` and still using `if: ${{ !cancelled() }}`, missing `test-openqa-module.sh`, and missing `qa/ci/tests`). Sync `ci-workflow/ci.yml` from `repo-overlay/.github/workflows/ci.yml` (note `repo-changes.patch` already carries the Round 2 version).

#### LOW-R2-2 (Track 6): `qa/ci/privacy-scan.py` uses `$` instead of `\Z` in `DEPENDENCY` and `VERSION_MARKER`
- **Location:** `qa/ci/privacy-scan.py:58,60`
- **Details:** In Python `re`, `$` matches before a trailing `\n`. Empirically tested against Round 2 `privacy-scan.py`: both `b"version:\n203.0.113.10\n"` and `b"foo = \n203.0.113.10-1\n"` return `0` findings because `before` ends with `\n`. Replace trailing `$` with `\Z` in `DEPENDENCY` and `VERSION_MARKER` and add a newline-separated IPv4 test case to `test_privacy_scan.py`.

#### LOW-R2-3 (Track 7): `supply-chain/iso/repack-r11.sh` copies `qubes-video-va-radeonsi-*.rpm` onto the ISO without scanning it in `SCAN_RPMS`
- **Location:** `supply-chain/iso/repack-r11.sh:25-28,31,54`
- **Details:** Line 31 checks `qubes-video-va-radeonsi-*.rpm` in `--check-inputs` and line 54 installs it into `$WORK/iso-tree/Packages/`, but `SCAN_RPMS` (lines 25-28) lists only `qubes-video-host-*.rpm` and `qubes-video-va-intel-*.rpm`, skipping signature verification and privacy scanning for `qubes-video-va-radeonsi-*.rpm`. Add `/newdom0/qubes-video-va-radeonsi-*.rpm` to `SCAN_RPMS` (and drop the duplicate entry on line 31).

---

### NIT

#### NIT-R2-1 (Track 6): `qa/ci/privacy-scan.py:81` formats `None:<line>` on default exceptions error
- **Location:** `qa/ci/privacy-scan.py:72-82`
- **Details:** Assign `path = path or EXCEPTIONS` before `open(path, ...)` so malformed default exceptions report the actual filename instead of `None:<line>`.

#### NIT-R2-2 (Track 6): `qa/ci/shell-syntax.sh:18-20` exits 0 if `git ls-files -z` fails
- **Location:** `qa/ci/shell-syntax.sh:18-20`
- **Details:** Process substitution `< <(git ls-files -z)` discards `git`'s exit code, so running outside a git checkout prints `SHELL_SYNTAX files=0 bad=0` and exits `0`. Require `[ "$n" -gt 0 ]` (or verify `git rev-parse --git-dir` first).

#### NIT-R2-3 (Track 7): `ops/upstream-security-sync.py` `LOCATION` allows `repodata/..` and `queue_items()` runs outside `try/except`
- **Location:** `ops/upstream-security-sync.py:50,268`
- **Details:** `LOCATION = re.compile(r"repodata/[A-Za-z0-9._-]+")` matches `repodata/.` and `repodata/..` (blocked as directories by `urlopen`, so no file traversal occurs, but explicitly rejecting `Path(href).name in (".", "..")` is cleaner). Moving `queue_items()` inside the `try/except (SyncError, ..., OSError)` block ensures a clean exit-1 error message instead of a traceback if `queue_dir` has a symlink escape or write error.

---

## Verified Good Artifacts & Independent Checks Performed

- **Deliverable SHA-256 & patch integrity:** Confirmed all 6 SHA-256 digests match `HANDOFF.md` (`repo-changes.patch` `a628b53d...`, CI RPM `0e915d68...`, manager RPM `81eead70...`, lab-repo `1.0-15` `92791ac5...`, lab-repo `1.0-16` `a566d570...`, vm-repo `1.0-4` `a85e502a...`). Confirmed `repo-changes.patch` applies cleanly (`git apply --check`) against both local `graphics-virtualization` `HEAD` (tree `dd166cfa`) and `<lab-host>`, matches `repo-applytree` and `repo-merged` byte-for-byte, and `core-admin/0001-*.patch` matches `qubes_tests_integ_virtio_gpu.py` (332/332 lines).
- **All 5 RPM payloads & scriptlets:** Extracted all 5 RPMs and diffed payloads against Round 2 sources (100% match; expected Fedora `#!/usr/bin/sh` shebang mangle on `qubes-virtgpu-ci-check`). Verified `rpm -qp --scripts` and `--triggers`: CI package unsigned with `Conflicts: qubes-virtgpu-dom0`, non-install `%pre` guard, private `libvirglrenderer` excluded from Provides/Requires; manager `1.0-6` has timer preset and `< 1.0-6` `%triggerpostun`; repo packages have `%posttrans` `.rpmnew` warnings. **No RPM rebuild is needed for Round 3.**
- **Independent test & privacy-scan execution on `<lab-host>`:**
  - `repo-merged`: `shell-syntax.sh` (149 files, 0 bad), `python-syntax.py` (145 files, 0 bad), `privacy-scan.py` (2,806 files, 0 findings).
  - `repo-applytree` (`python3 -B -W error`): manager 40/40, ops 7/7, privacy-scan tests 5/5, `test-ci-check.sh` 23/23, `test-nested-runner.sh` 16/16, `test-openqa-module.sh` 15/15.
  - Verified logs: systemd 256.17 CUSE units + 6 mutants (`18/18`, `logs/r2/final/ci.out`), `lend-qa` (`418` run, `0` failures, `1` pre-existing skip, mutant `allgpu-s03-intel-software-log-read` killed, verifier `PASS ORACLES`, `logs/r2/lendqa/`), signing/tamper (`27/27`, `logs/r2/sign-r2.out`), CI guard (`8/8`, `logs/r2/final/r2-guard-tests.out`).
  - Independent secret/identifier scan of `repo-changes.patch` and all 5 extracted RPM payloads: **0 leaks**.
