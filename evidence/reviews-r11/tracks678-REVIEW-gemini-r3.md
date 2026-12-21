# Independent Adversarial Security & Code Review — r11 Tracks 6, 7, and 8b (Round 3)

- Reviewer model family: Gemini (`gemini-neon`, independent cross-family re-review of Claude Opus 5.5 author lane)
- Scope: `/srv/qubes-lab/runs/r11/tracks678-ci-supplychain-mgr/` (`HANDOFF.md`, `REVIEW-gemini-r2.md`, `repo-changes.patch`, `repo-applytree/`, `repo-merged/`, `ci-workflow/`, `supply-chain/iso/repack-r11.{sh,patch}`, all 5 RPMs, and `logs/r3/`)
- Mode: strictly read-only on all source files, RPMs, and git history; only this review report file was written.

## Verdict: ACCEPT

Summary of Round 3 findings: **0 BLOCKER, 0 HIGH, 0 MEDIUM, 0 LOW, 0 NIT**.

All 9 findings from Round 2 (`HIGH-R2-1`, `HIGH-R2-2`, `MEDIUM-R2-1`, `LOW-R2-1`..`LOW-R2-3`, `NIT-R2-1`..`NIT-R2-3`), all 18 findings from Round 1, and the additional fail-closed `files=0` guard in `qa/ci/python-syntax.py` are verified resolved directly against the Round 3 files, patches, and independent test runs. All 5 RPMs remain byte-for-byte identical to Round 2, `repo-changes.patch` (`81320c23...`) applies cleanly to local `HEAD` (tree `dd166cfa`) and matches `repo-applytree` and `repo-merged` exactly, and zero regressions or privacy leaks were introduced.

---

## Round 2 Closure Table (9 Findings + Bonus Check)

| Finding | Round 2 Severity | Round 3 Status | Verification Evidence |
|---|---|---|---|
| HIGH-R2-1 | HIGH | **RESOLVED** | `components/qubes-ci/openqa_virtio_gpu.pm:59` restores dom0 stdout redirection (`curl --proto =https --proto-redir =https -fsSL '$rpm_url' > qubes-virtgpu-ci-llvmpipe.rpm`). `test-openqa-module.sh` rejects `-o`/`--output` and runs the download + checksum commands in bash behind a verbatim copy of upstream `curl_via_netvm`'s `curl()` (`networking.pm` `a897df0ee6e66fada5ad83959b2931d9c5a190ec`, `logs/r3/wrapper-check.log`) with a `qvm-run` double executing `sh -c` in a separate `sys-net` directory: RPM lands in dom0, `sys-net` keeps no file, and `curl` receives the exact unchanged URL. |
| HIGH-R2-2 | HIGH | **RESOLVED** | `components/qubes-ci/openqa_virtio_gpu.pm:42` restricts `$rpm_url` to `m{\Ahttps://[A-Za-z0-9._:/=,+%-]+\z}`, rejecting all shell metacharacters and `@` before any console action. `test-openqa-module.sh` records all console/testapi actions and verifies all 17 hostile URL forms (`;`, `$(...)`, backticks, `@/etc/passwd`, `&`, `|`, `#`, `?`, `*`, `[x]`, `~root`, `!`, `>`, `\`, space, `\t`, `"`) plus single-quote, newline, and `http://` fail with `untouched => 1`. Independently ran `test-openqa-module.sh`: **33/33 pass**. |
| MEDIUM-R2-1 | MEDIUM | **RESOLVED** | `supply-chain/iso/repack-r11.patch` (`a73a6aa861f9999bf2bdda009ac5ccf44c97ff0cf7d7699850bd77bad2bfef97`, 6 hunks, +57/-26 lines) regenerated from `repack-r102-v5.sh` (`8667b559...`) to Round 3 `repack-r11.sh`: zero stale r10.2 / `1.0-11` / `1.0-5` / `1.0-12` / `/liverpms` added lines; `patch --dry-run` and `patch` exit 0, result equals `repack-r11.sh` byte-for-byte, `bash -n` OK (`logs/r3/repack-patch.log`). |
| LOW-R2-1 | LOW | **RESOLVED** | `ci-workflow/ci.yml` and `ci-workflow/upstream-security-sync.yml` match `repo-applytree/.github/workflows/` byte-for-byte (`CI_YML_MATCH=YES`, `SYNC_YML_MATCH=YES`); `scripts/r2-make-patch.sh` now syncs and verifies both (`logs/r3/make-patch.log`). |
| LOW-R2-2 | LOW | **RESOLVED** | `qa/ci/privacy-scan.py:59,61` replaces trailing `$` with `\Z` in `DEPENDENCY` and `VERSION_MARKER`. `test_privacy_scan.py:77-82` tests 4 newline-separated forms (`version:\n<ip>`, `libfoo = \n<ip>-1`, `§\n<ip>`, `(virtio 1.3,\n<ip>)`) as findings. Independently ran `qa/ci/tests` (`-W error`): **6/6 pass**; `privacy-scan.py` on `repo-merged`: **2,806 files, 0 findings**. |
| LOW-R2-3 | LOW | **RESOLVED** | `supply-chain/iso/repack-r11.sh:26,31` adds `/newdom0/qubes-video-va-radeonsi-*.rpm` to `SCAN_RPMS` and drops the duplicate check on line 31. `logs/r3/radeonsi-scan.log` confirms `rpmkeys rc=0` (`digests signatures OK`) and 0 hits across both payload files; `logs/r3/repack-inputs.log` passes. |
| NIT-R2-1 | NIT | **RESOLVED** | `qa/ci/privacy-scan.py:75` sets `path = path or EXCEPTIONS` before `open(path, ...)`; `test_privacy_scan.py:107` verifies the actual exceptions path appears in the error message. |
| NIT-R2-2 | NIT | **RESOLVED** | `qa/ci/shell-syntax.sh:8-10,24` writes `git ls-files -z` to a temp file (exiting `2` if `git` fails) and requires `[ "$n" -gt 0 ] && [ "$bad" -eq 0 ]` (exiting `1` if zero scripts are checked). Independently verified exit `2` outside a checkout, exit `1` in an empty repo, and exit `0` (`149 files, 0 bad`) on `repo-merged`. |
| NIT-R2-3 | NIT | **RESOLVED** | `ops/upstream-security-sync.py:50` tightens `LOCATION` to `r"repodata/[A-Za-z0-9][A-Za-z0-9._-]*"` (rejecting `repodata/.` and `repodata/..`) and lines 259-260 move `compare()` and `queue_items()` inside `try/except (SyncError, ..., OSError)`. `ops/tests/test_upstream_security_sync.py:172-206` covers `repodata/..`, `repodata/.`, queue-is-a-file, and symlink-outside-queue. Independently ran `ops/tests` (`-W error`): **9/9 pass**. |
| Bonus (`python-syntax.py`) | — | **VERIFIED** | `qa/ci/python-syntax.py:29` changes exit expression to `1 if bad or not n else 0`, matching `shell-syntax.sh`'s fail-closed `files=0` guard. Independently verified non-zero exit outside a checkout and in an empty repo, and exit `0` (`145 files, 0 bad`) on `repo-merged`. |

---

## Independent Verification Summary

- **Deliverable SHA-256 verification:**
  - `repo-changes.patch`: `81320c233095a8af419b7d297a880316e513dc9ff98c30ad05b8d08faaa8c060` (47 files, +4855/-16; `git apply --check` passes cleanly against local `graphics-virtualization` `HEAD` tree `dd166cfa` and `<lab-host>`; exact match with `repo-applytree` and `repo-merged`).
  - `supply-chain/iso/repack-r11.patch`: `a73a6aa861f9999bf2bdda009ac5ccf44c97ff0cf7d7699850bd77bad2bfef97`.
  - All 5 RPMs byte-identical to Round 2:
    - `ci/rpms/qubes-virtgpu-ci-llvmpipe-1.0-1.fc41.x86_64.rpm`: `0e915d68faad30c186d61a038f0e3c48764940b58b134081ea7e81fe16795d48`
    - `rpms/dom0/qubes-virtgpu-manager-1.0-6.fc41.noarch.rpm`: `81eead7023a14a8d6ab9e762fd4ec754d241f6bced5d991266fa28e4a3cf14c0`
    - `rpms/dom0/qubes-virtgpu-lab-repo-1.0-15.fc41.noarch.rpm`: `92791ac5b2d2df77d7c095089b8d535078b36fe49f86d2360f0f1016f369f3d7`
    - `rpms/dom0/qubes-virtgpu-lab-repo-1.0-16.fc41.noarch.rpm`: `a566d5706097e367d8412436879cdc3398bcd944911cf14303244e2f9a74d01c`
    - `rpms/vm/qubes-virtgpu-lab-vm-repo-1.0-4.fc44.noarch.rpm`: `a85e502a72ad420b8999431214d069be342624f84684d51b45eed3c1fbf6bd23`
- **Scope of Round 3 edits:** Diffing `r2-snapshot/` against Round 3 confirmed only the expected 10 repo files (`openqa_virtio_gpu.pm`, `test-openqa-module.sh`, `components/qubes-ci/README.md`, `privacy-scan.py`, `test_privacy_scan.py`, `shell-syntax.sh`, `python-syntax.py`, `upstream-security-sync.py`, `test_upstream_security_sync.py`, `upstream-security-sync.md`) plus `supply-chain/iso/repack-r11.{sh,patch}` and `ci-workflow/ci.yml` changed.
- **Independent test & leak checks on `<lab-host>` (`python3 -B -W error`):**
  - `repo-merged`: `shell-syntax.sh` 149 files / 0 bad, `python-syntax.py` 145 files / 0 bad, `privacy-scan.py` 2,806 files / 0 findings.
  - `repo-applytree`: manager 40/40, ops 9/9, privacy tests 6/6, `test-ci-check.sh` 23/23, `test-nested-runner.sh` 16/16, `test-openqa-module.sh` 33/33.
  - Independent secret/identifier regex scan of `repo-changes.patch`: **0 leaks**.
- **Previously verified Round 2 gates (unchanged binaries/tests):** real systemd 256.17 CUSE unit + mutant suite (18/18), `lend-qa` unit (418 run, 0 failures, 1 pre-existing skip) + mutant kill + verifier, signing/tamper suite (27/27), CI-package guard (8/8), and Fedora 41 RPM build/dnf5/upgrade tests.

## New Findings

None. Tracks 6, 7, and 8b are ready to commit/stage per the documented scope and caveats in `HANDOFF.md`.
