# Independent Adversarial Security & Code Review — r11 Tracks 6, 7, and 8b (Round 1)

- Reviewer model family: Gemini (`gemini-neon`, independent cross-family review of Claude Opus 5.5 author lane)
- Scope: `/srv/qubes-lab/runs/r11/tracks678-ci-supplychain-mgr/` (`HANDOFF.md`, `repo-changes.patch`, `repo-overlay/`, `supply-chain/`, `manager-1.0-6/`, `ci/rpms/`, `rpms/`, and test/build logs)
- Mode: strictly read-only on all source files, RPMs, and git history; only this review report file was written.

## Verdict: REJECT

Summary of findings: **1 BLOCKER, 3 HIGH, 6 MEDIUM, 4 LOW, 4 NIT**.

The core architecture across Tracks 6, 7, and 8b is well-structured, the RPM non-installation guards on `qubes-virtgpu-ci-llvmpipe` are solid, the pure-Python RPM EVR comparator matched real Fedora 41 `rpm.ver()` on 56/56 tested cases, Track 8b's Round 2 and GTK alarm fixes work as verified under Xvfb, and zero secrets, host IPs, or internal host aliases leaked into `repo-changes.patch` or any staged RPM.

However, the submission cannot ship in its current state due to a guaranteed runtime startup failure in `qubes-virtgpu-host@.service` (`BLOCKER-1`), shell command injection and missing redirect handling in `openqa_virtio_gpu.pm` (`HIGH-1`), a chunk-boundary parser bug and false-green skip bypasses in `nested-ci-driver.py` (`HIGH-2`), stale r10.2 RPM pins in `repack-r11.sh` (`HIGH-3`), and six `MEDIUM` issues covering systemd stop propagation, CI frontend concurrency/fail-open checks, ISO CI-package guard bypasses, `privacy-scan.py` IPv4 false-negative bypasses, defense-in-depth XML/decompression/path-traversal gaps in `upstream-security-sync.py`, transient `check-upstream` failures erasing cached held-back security alerts, and the red `lend-qa` CI job.

---

## Findings

### BLOCKER

#### BLOCKER-1 (Track 6): `qubes-virtgpu-host@.service` mount namespace and device cgroup block its own `ExecStartPre=+` check — guaranteed 100% failure on any real Qubes dom0
- **Location:**
  - `components/qubes-ci/units/qubes-virtgpu-host@.service:21,40-41,49-50` (packaged in `ci/rpms/qubes-virtgpu-ci-llvmpipe-1.0-1.fc41.x86_64.rpm`)
  - `components/qubes-ci/qubes-virtgpu-ci-check:34-43,49-52`
- **Attack / failure scenario:**
  `qubes-virtgpu-host@.service` sets `TemporaryFileSystem=/run` (line 40) with only `BindPaths=/run/qubes-virtgpu/%i` (line 41), and `DevicePolicy=closed` (line 49) with only `DeviceAllow=/dev/xen/gntdev rw` (line 50). In systemd (including Fedora 41 / Qubes R4.3 dom0's systemd 256, already documented in the product units `components/qubes-lending/units/qubes-virtgpu-host@.service:21-25,49-51` and `components/qubes-lending/README.md:87`), `ExecStartPre=+` lifts `User=`, capabilities, and `PrivateDevices=`, but still runs inside the unit's mount namespace and device cgroup.
  Consequently, when `qubesd` starts `qubes-virtgpu-host@<xid>.service`, `ExecStartPre=+/usr/libexec/qubes-virtgpu-ci/qubes-virtgpu-ci-check server %i` will fail 100% of the time on a real Qubes dom0 for two independent reasons:
  1. `binding()` tests `[ -f /run/qubes-virtio-gpu/<xid> ]`, which does not exist in the empty private `/run` tmpfs because `BindReadOnlyPaths=/run/qubes-virtio-gpu/%i` is missing.
  2. Even with `/run/qubes-virtio-gpu/%i` bound in, `binding()` runs `xenstore-read "/local/domain/$xid/vm"`, which requires either `/run/xenstored/socket` (hidden by `TemporaryFileSystem=/run`) or `/dev/xen/xenbus` (denied with `EPERM` by `DevicePolicy=closed`).
  `systemd-analyze verify` only checks syntax, and the nested run was not executed, so this runtime failure was never caught.
- **Exact fix requirement:**
  1. Add `BindReadOnlyPaths=/run/qubes-virtio-gpu/%i` to `components/qubes-ci/units/qubes-virtgpu-host@.service`.
  2. Allow `ExecStartPre=+` to reach XenStore without exposing it to the unprivileged server process: add `DeviceAllow=/dev/xen/xenbus rw` (on Qubes dom0 `/dev/xen/xenbus` is `0660 root:qubes`, so the dynamic user `qubes-virtgpu-ci-host-%i` in group `qubes-virtgpu-ci` with empty `CapabilityBoundingSet=` cannot open it) and confirm `xenstore-read` falls back to `/dev/xen/xenbus` (or bind `/run/xenstored/socket` read-only if root-only `0600`).
  3. Rebuild `qubes-virtgpu-ci-llvmpipe` and verify `qubes-virtgpu-host@<xid>.service` starts cleanly under a live systemd enforcing mount namespaces and `DevicePolicy=closed`.

---

### HIGH

#### HIGH-1 (Track 6): Shell command injection and missing `-L` redirect handling in `openqa_virtio_gpu.pm`
- **Location:** `components/qubes-ci/openqa_virtio_gpu.pm:41,44,48,59`
- **Attack / failure scenario:**
  1. Line 41 reads `VIRTGPU_CI_RPM_URL` without validation and line 48 interpolates it into a single-quoted shell command: `assert_script_run("curl -sSf '$rpm_url' > qubes-virtgpu-ci-llvmpipe.rpm", timeout => 300);`. A single quote `'` in `VIRTGPU_CI_RPM_URL` breaks out of the quotes and executes arbitrary shell commands in dom0. There is also no `--proto =https` restriction. Additionally, omitting `-L` breaks downloads from GitHub release URLs (which issue HTTP 302 redirects to `objects.githubusercontent.com`), causing `curl` to save the 302 body instead of the RPM.
  2. Line 44 reads `TEST_TEMPLATES` without validation and line 59 interpolates it directly into `script_run("sudo env QUBES_TEST_TEMPLATES='$templates' python3 ...")`, allowing single-quote shell breakout as `root` in dom0.
- **Exact fix requirement:**
  - Validate `$rpm_url` against `^https://[A-Za-z0-9._~:/?#\[\]@!$&()*+,;=%-]+$` (HTTPS only, no `'`, whitespace, or control chars) and invoke `curl --proto =https -fsSL`.
  - Validate `$templates` against `^[A-Za-z0-9._ -]+$` (matching Qubes template names and space-separated lists, no quotes or shell metacharacters).

#### HIGH-2 (Track 6): Chunk-boundary read bug, false-green skip bypasses, and lost failure logs in `nested-ci-driver.py` (and skip bypass in `openqa_virtio_gpu.pm`)
- **Location:**
  - `components/qubes-ci/nested-ci-driver.py:54,120-125,141-170`
  - `components/qubes-ci/openqa_virtio_gpu.pm:64`
- **Attack / failure scenario:**
  1. **Broken exit-code read (`nested-ci-driver.py:120-125`):** After `self.read_until(marker.encode() + b":", ...)`, line 122 calls `self.read_until(b"\n", 10)`. Because `read_until()` checks `while needle not in self.buf:` and `self.buf` already contains earlier newlines from step output, line 122 returns immediately without reading past `marker:`. Whenever the socket chunk boundary lands right after `__VGCI_DONE_<LABEL>__:` or mid-number, `re.search` returns `rc = -1` (flaky false failure) or parses a truncated exit status.
  2. **False-green CI on skipped tests (`nested-ci-driver.py:159-163`, `openqa_virtio_gpu.pm:64`):** Both checks only fail on literal `"not a CI machine"` (plus `"no virtio_gpu extension"` in `nested-ci-driver.py`). If `guest_kernel()` returns `None` (0 or >1 `*-virtgpu-guest` kernels installed), all 9 tests skip with `"no single *-virtgpu-guest kernel in /var/lib/qubes/vm-kernels"` and unittest exits 0 with `Ran 9 tests ... OK (skipped=9)` — **both runners report PASS**. Likewise, if `render-check` is absent from the template, `test_020_llvmpipe_draws_through_the_device` skips silently (`OK (skipped=1)`), passing CI without ever testing rendering; in `openqa_virtio_gpu.pm:64`, `Ran 0 tests` also passes.
  3. **Diagnostic loss on failure (`nested-ci-driver.py:148-154,157`):** `if rc != 0: break` skips `COLLECT` whenever `INTEG` fails, discarding `integ.log` and `units.log` (`journalctl`) from the failure archive. If `COLLECT` omits markers while `rc == 0`, line 157 raises an uncaught `FileNotFoundError` before `poweroff` is sent.
  4. **Unquoted template interpolation (`nested-ci-driver.py:54,142`):** When invoked directly (bypassing `run-nested-ci-llvmpipe.sh`), `template` is interpolated raw into `QUBES_TEST_TEMPLATES={template} ...`.
- **Exact fix requirement:**
  - In `nested-ci-driver.py`: read until `re.search(re.escape(marker) + r":\d+\r?\n", ...)` matches in `self.buf` (after `marker:`).
  - In both `nested-ci-driver.py` and `openqa_virtio_gpu.pm`: require `Ran N tests` with `N >= 9` (or `N > 0`) AND exact `^OK$` (reject any `OK (skipped=...)` so missing guest kernel or missing `render-check` fails CI).
  - Run `COLLECT` (with tolerant file list) even when `INTEG` fails, preserve the `INTEG` exit code, guard `os.path.exists(integ)`, send `poweroff` in a `finally:` block, and validate `template` with regex + `shlex.quote(template)` inside `nested-ci-driver.py`.

#### HIGH-3 (Track 7): `supply-chain/iso/repack-r11.sh` still bundles r10.2 `qubes-virtgpu-lab-repo-1.0-11` and `qubes-virtgpu-manager-1.0-5` and fails on unmounted `/liverpms`
- **Location:** `supply-chain/iso/repack-r11.sh:25-26,52-56,100,167-170` (and `supply-chain/iso/repack-r11.patch`)
- **Attack / failure scenario:**
  Lines 25-26 copy the older r10.2 packages `qubes-virtgpu-manager-1.0-5.fc41.noarch.rpm` (missing the alarm visibility fix, Round 2 fixes, and upstream security checker) and `qubes-virtgpu-lab-repo-1.0-11.fc41.noarch.rpm` (missing the narrowed `priority=10` repo split and `repo_gpgcheck=1` on `virtgpu-lab-agent-deps`), and lines 53-54 assert those old versions in `repack-dnf5-gate-r10.2.txt`. Furthermore, line 170 checks `/liverpms/qubes-virtgpu-lab-repo-1.0-12.fc41.noarch.rpm` inside a container that does not mount `/liverpms` (lines 141-145), guaranteeing a scan failure (`MISSING_CUSTOM_RPM`) if executed.
- **Exact fix requirement:**
  Update `repack-r11.sh` and `repack-r11.patch` to stage and gate on `qubes-virtgpu-manager-1.0-6.fc41.noarch.rpm` and `qubes-virtgpu-lab-repo-1.0-15.fc41.noarch.rpm`, update r10.2 gate filenames/labels to r11, and fix or remove the unmounted `/liverpms/qubes-virtgpu-lab-repo-1.0-12` check.

---

### MEDIUM

#### MEDIUM-1 (Track 6): `xen-vhost-frontend@.service` omits `PropagatesStopTo=`; `qubes-virtgpu-ci-check frontend` fails open on `systemctl` error and races concurrent starts
- **Location:**
  - `components/qubes-ci/units/xen-vhost-frontend@.service:9-15`
  - `components/qubes-ci/qubes-virtgpu-ci-check:53-57`
- **Attack / failure scenario:**
  1. `xen-vhost-frontend@.service` lines 9-10 claim *"Stopping or the failure of any one of the three units stops the other two: this unit holds the dependencies."* However, `PropagatesStopTo=qubes-virtgpu-xenstore@%i.service qubes-virtgpu-host@%i.service` (present in the product unit `components/qubes-lending/units/xen-vhost-frontend@.service:18`) was omitted. Because `BindsTo=` is unidirectional, stopping or crashing `xen-vhost-frontend@%i` leaves `qubes-virtgpu-host@%i` and `qubes-virtgpu-xenstore@%i` running; stopping `qubes-virtgpu-host@%i` stops `xen-vhost-frontend@%i` but leaves `qubes-virtgpu-xenstore@%i` active.
  2. In `qubes-virtgpu-ci-check:55`, `active=$(systemctl list-units --state=active --plain --no-legend 'xen-vhost-frontend@*.service' | wc -l)` runs under POSIX `sh` (`set -eu`, no `pipefail`). If `systemctl` fails, `wc -l` outputs `0` with exit 0 (fail-open). Additionally, checking only `--state=active` misses `--state=activating,reloading,deactivating`: two concurrently starting qubes both see `active=0` and start two root `xen-vhost-frontend-ci` daemons against XenStore simultaneously.
- **Exact fix requirement:**
  - Add `PropagatesStopTo=qubes-virtgpu-xenstore@%i.service qubes-virtgpu-host@%i.service` to `components/qubes-ci/units/xen-vhost-frontend@.service`.
  - In `qubes-virtgpu-ci-check`: capture `units=$(systemctl list-units --state=active,activating,reloading,deactivating --plain --no-legend 'xen-vhost-frontend@*.service')` before counting so `set -e` fails closed on `systemctl` error, exclude only `xen-vhost-frontend@${xid}.service`, and serialize concurrent `frontend` starts with `flock` (or check a held lockfile).

#### MEDIUM-2 (Track 6): `supply-chain/iso/refuse-ci-packages.sh` only checks `qubes-*.rpm` and ignores `rpm -qp` errors
- **Location:** `supply-chain/iso/refuse-ci-packages.sh:7-13`
- **Attack / failure scenario:**
  Line 13 searches only `-name 'qubes-*.rpm'`. Any CI-only RPM whose filename does not start with `qubes-` (e.g. `virtgpu-ci-backend-1.0-1.fc41.x86_64.rpm`) bypasses the guard completely even if its RPM `%{NAME}` is `qubes-virtgpu-ci-llvmpipe` and its `%{SUMMARY}` starts with `CI ONLY:`. Moreover, `2> /dev/null` on `rpm -qp` silently treats unreadable/corrupt `.rpm` files as clean.
- **Exact fix requirement:**
  Scan all `*.rpm` files (`find "$1" -type f -name '*.rpm' -print0`), fail closed if `rpm -qp` returns non-zero on any `.rpm` file, and reject any package matching filename `qubes-virtgpu-ci-*`, `%{NAME}` matching `qubes-virtgpu-ci*`, or `%{SUMMARY}` matching `CI ONLY*`.

#### MEDIUM-3 (Track 6): `qa/ci/privacy-scan.py` `is_version()` silently suppresses real IPv4 addresses adjacent to hyphens or on lines mentioning `xen`, `mesa`, `llvm`, or `dnf`
- **Location:** `qa/ci/privacy-scan.py:49-58`
- **Attack / failure scenario:**
  1. Line 55 ignores any IPv4 immediately preceded or followed by `-`. Real leaked addresses in hostnames, filenames, or tags such as `ovh-203.0.113.10`, `aws-203.0.113.10`, `203.0.113.10-ec2`, or `shot-203.0.113.10.png` produce 0 findings.
  2. Line 50 ignores any IPv4 appearing within 48 bytes after case-insensitive `xen`, `mesa`, `llvm`, `dnf`, `virtio`, `vulkan`, or `version` on the same line, so lines like `xen host 203.0.113.10` or `mesa build on 203.0.113.10` are silently skipped.
- **Exact fix requirement:**
  Restrict `is_version()` to strict package NEVR syntax (e.g. `-[0-9]+(?:\.[0-9]+){3}-[0-9]+(?:\.[A-Za-z0-9_]+)*`) and explicit adjacent version/section markers (`(?:conformance|version|section|§)[=:\s]+[0-9]+(?:\.[0-9]+){3}`) without a 48-char gap after generic project words like `xen` or `mesa`. Add negative test cases for `ovh-203.0.113.10` and `xen host 203.0.113.10` to the privacy scan test.

#### MEDIUM-4 (Track 7): `ops/upstream-security-sync.py` lacks XML DTD/entity rejection, decompressed-size limits, `location`/`EVR` sanitization (path traversal), and `None`-element checks
- **Location:** `ops/upstream-security-sync.py:29,50-56,84-94,102-123,157`
- **Attack / failure scenario:**
  Although GPG signature verification precedes XML parsing (strong primary control), defense-in-depth against compromised/malformed metadata has four gaps:
  1. **XML internal entity expansion:** Python's `xml.etree.ElementTree` disables external entities (XXE), but empirically expands internal DTD entities (`<!DOCTYPE r [<!ENTITY x "HELLO">]>` expanded to `'HELLO'` on `<lab-host>`). Rejecting DTD/entity declarations explicitly ensures zero XML entity risk.
  2. **Unbounded decompression (`decompress()`, lines 84-94):** `fetch()` caps only compressed bytes (`MAX_PRIMARY = 256 MiB`); `gzip.decompress`, `lzma.decompress`, and `zstd -dc` buffer unbounded decompressed XML in memory (decompression bomb -> OOM).
  3. **Path traversal / filename injection (`read_repo()` lines 107,111,121 and `queue_items()` line 157):** `location` (`href`) is not constrained to `repodata/<safe-name>` (allowing `..` traversal when `base` is a local directory), and `epoch`/`ver`/`rel` from `primary.xml` are interpolated directly into `{package}-{official}.json` without forbidding `/` or `..` (or verifying `epoch` is numeric before `split_evr()` calls `int()`).
  4. **Unhandled `AttributeError`/`ValueError`:** Missing `<location>`, `<checksum>`, `<version>`, or `None` text raises `AttributeError` (or `ValueError` on non-digit epoch), bypassing the `except` tuple on line 196.
- **Exact fix requirement:**
  - Reject XML containing `<!DOCTYPE` or `<!ENTITY` (or parse via expat with `EntityDeclHandler` / `XmlDeclHandler` raising `SyncError`).
  - Stream-decompress with an explicit decompressed-byte cap (e.g. capped wrapper over `gzip.GzipFile`/`lzma.LZMAFile`/`zstd -dc` stdout passed to `ET.iterparse()`).
  - Validate `location` matches `^repodata/[A-Za-z0-9._-]+$`, check all XML `.find()` results for `None`, validate `epoch` (`^[0-9]+$`), `ver`, and `rel` (`^[A-Za-z0-9._+~^]+$`), and verify `Path(path).resolve().parent == Path(queue_dir).resolve()` in `queue_items()`.

#### MEDIUM-5 (Track 7 / Track 8b): Transient `check-upstream` failures overwrite and erase previously known held-back security updates (plus installonly `kernel-latest` edge case)
- **Location:**
  - `components/qubes-virtgpu-manager/bin/qubes-virtgpu-ctl:99-103`
  - `components/qubes-virtgpu-manager/qubes_virtgpu_manager/upstream.py:197-203,242-253,296-304`
- **Attack / failure scenario:**
  1. On real Qubes OS (`qubes-dom0-update:210-214,257-260`), `qubes-dom0-update --check-only` exits `1` whenever the UpdateVM is halted (`UpdateVM not running`) or another `qubes-dom0-update` holds `/var/run/qubes/qubes-dom0-update.lock`. When the 6-hourly timer runs in that state, `qubes-virtgpu-ctl check-upstream` unconditionally writes `UpstreamCheck(ok=False, updates=[])` to `/var/lib/qubes-virtgpu-manager/upstream-check.json`, erasing any previously detected held-back security updates from 6 hours earlier. The GUI immediately downgrades the red `ERROR` banner naming the specific held-back Xen/kernel update and upgrade command to a generic yellow `WARNING` ("UpdateVM not running"), concealing a known active security exposure.
  2. In `held_back()` (lines 242-253), `lab` filters only `is_lab_build(evr)` installed entries. For installonly `kernel-latest`, if a user installs the newer official kernel while keeping an older lab kernel installed alongside it, `held_back()` continues reporting the update as held back until the next `check-upstream` poll runs.
- **Exact fix requirement:**
  - When `not check.ok`, preserve the previous cached `ok=True` `checked` timestamp and `updates` (recording the transient failure in a separate `last_error` / `last_attempt` field) so known held-back security updates stay shown as `held-back` (`Gtk.MessageType.ERROR`) until a fresh `ok=True` check clears them (and expire to `unknown` only once the last `ok=True` check exceeds `MAX_AGE`).
  - In `held_back()`, skip an update if any installed EVR of `update.name` (lab or official) already has `evr_compare(DIST_TAG.sub("", inst), official) >= 0`.

#### MEDIUM-6 (Track 6): `.github/workflows/ci.yml` `lend-qa` job starts permanently red on `test_intel_software_control_reads_no_server_log`
- **Location:**
  - `.github/workflows/ci.yml:45-65`
  - `qa/lend-qa/tests/test_vendor.py:307-313`
- **Attack / failure scenario:**
  `ci.yml` runs `./check unit` in `lend-qa` on every push and PR, which fails 1 of 418 tests (`test_intel_software_control_reads_no_server_log`: `missing observation: software/console.cmd.json`) because `fixtures/positive/S03/intel-synthetic` is not produced by `fixtures/gen/generate` (`d_intel.py` was lost on 2026-12-15, `qa/lend-qa/README.md:322`). A perpetually failing CI job obscures real regressions. In addition, `if: ${{ !cancelled() }}` on line 64 attempts to run `docker run ... lend-qa-test:deb13` even when image build or receipt extraction failed.
- **Exact fix requirement:**
  Do not delete or skip `test_intel_software_control_reads_no_server_log` (it catches mutant `allgpu-s03-intel-software-log-read` in `qa/lend-qa/tests/mutants.json:1245`). Make the test self-contained in `qa/lend-qa/tests/test_vendor.py` by constructing a minimal temporary S03 Intel `CaseData` fixture in `tempfile.TemporaryDirectory()` (cloning `fixtures/positive/S03/basic`, switching `context.json` to `vendor: "intel"` + Intel `software_console_cmd`, supplying the required `i915-trace*` files, and omitting `software/server-log`), then re-verify both `./check unit` (0 failures) and `./check mutants --only allgpu-s03-intel-software-log-read`. In `.github/workflows/ci.yml`, add `id: verifier` on the verifier step and change line 64 to `if: ${{ success() || steps.verifier.outcome == 'failure' }}`.

---

### LOW

#### LOW-1 (Track 7): `skip_if_unavailable=1` on opt-in `[virtgpu-lab-agent-deps]` silently exits 0 on bad metadata signature
- **Location:** `supply-chain/labrepo/virtgpu-lab-vm.repo:27-35` (packaged in `qubes-virtgpu-lab-repo-1.0-{15,16}` and `qubes-virtgpu-lab-vm-repo-1.0-4`)
- **Failure scenario:** Because `[virtgpu-lab-agent-deps]` has `enabled=0`, it never blocks ordinary template upgrades when unreachable. Leaving `skip_if_unavailable=1` causes `dnf --enablerepo=virtgpu-lab-agent-deps ...` to refuse tampered metadata while still exiting `0` (`logs/sign/agent-deps-dnf.log`: `NEW_TAMPERED_SHIPPED_SKIP refused rc=0 Bad PGP signature`), masking metadata signature failures in scripted runs. Also note comment line 27: DNF does not separate metadata-signing keys from package-signing keys when two keys appear in `gpgkey=`; either listed key can sign either (acceptable because `[virtgpu-lab-vm]` already trusts the lab key, just clarify the comment).
- **Exact fix requirement:** Set `skip_if_unavailable=0` on `[virtgpu-lab-agent-deps]` and clarify line 27's comment.

#### LOW-2 (Track 7): `verify-release-signatures.sh` uses basic regex `grep` for part checks and omits `LC_ALL=C` and `$ISO` validation
- **Location:** `supply-chain/iso/verify-release-signatures.sh:12,30-32,36,39` (and `supply-chain/iso/sign-release.sh:40,42`)
- **Failure scenario:** Line 31 uses `grep -q "  $f\$"` (basic regex where `.` is wildcard, unanchored start) without validating `$ISO`, and `"$ISO".part.*` glob ordering is locale-dependent without `LC_ALL=C`.
- **Exact fix requirement:** Add `export LC_ALL=C` to both scripts, validate `$ISO` in `verify-release-signatures.sh` using the regex from `sign-release.sh:18`, and replace line 31 with `awk -v f="$f" '$1 ~ /^[0-9a-f]{64}$/ && $2 == f {found=1} END {exit !found}' SHA256SUMS.parts`.

#### LOW-3 (Track 8b): `upstream.py` `load()` does not validate cached EVR strings and `run_check()` has no subprocess timeout
- **Location:** `components/qubes-virtgpu-manager/qubes_virtgpu_manager/upstream.py:110-113,184,206-218`
- **Failure scenario:** A malformed `evr` string in `upstream-check.json` (e.g. non-digit epoch) passes `load()` and later raises an uncaught `ValueError` in `split_evr()` during `GPUManagerWindow.refresh()`. Separately, `run_check()` has no `timeout=`, so an interactive `sudo qubes-virtgpu-ctl check-upstream` hangs indefinitely if the UpdateVM stalls.
- **Exact fix requirement:** Validate `Update.evr` against `^(?:[0-9]+:)?[A-Za-z0-9._+~^-]+$` (and `name`/`arch`/`repo` against `CHECK_LINE` patterns) inside `load()`, returning `None` on invalid entries; pass `timeout=1200` and catch `subprocess.TimeoutExpired` in `run_check()`.

#### LOW-4 (Track 7): `%config(noreplace)` on `.repo` files retains old unsplit / unsigned config for users who manually edited `baseurl=` per `README.txt`
- **Location:** `supply-chain/labrepo/qubes-virtgpu-lab-repo.spec:53`, `supply-chain/labrepo/qubes-virtgpu-lab-vm-repo.spec:21`, `supply-chain/labrepo/README.txt:20-23`
- **Failure scenario:** Users who followed `README.txt:20` to edit `/etc/yum.repos.d/virtgpu-lab.repo` in place get `virtgpu-lab.repo.rpmnew` on upgrade to `1.0-16` and keep the old single `priority=10` repo (and similarly for `virtgpu-lab-vm.repo`, keeping `repo_gpgcheck=0` on `virtgpu-lab-agent-deps`).
- **Exact fix requirement:** Keep `%config(noreplace)` (standard RPM hygiene) and add an explicit upgrade note telling users who edited `.repo` files to reconcile `.rpmnew`.

---

### NIT

#### NIT-1 (Track 6): `qubes_tests_integ_virtio_gpu.py` `MainPID` assertion and `run-nested-ci-llvmpipe.sh` OVMF path / `SIGTERM` wait
- **Location:** `components/qubes-ci/qubes_tests_integ_virtio_gpu.py:275-282`, `components/qubes-ci/run-nested-ci-llvmpipe.sh:64,78`
- **Details:** Assert `server.isdigit() and int(server) > 0` before reading `/proc/{server}/fd` so a crashed server produces a clean assertion instead of `FileNotFoundError('/proc/0/fd')`. In `run-nested-ci-llvmpipe.sh`, allow overriding `/usr/share/OVMF/OVMF_CODE_4M.fd` (Debian/Ubuntu path) and bound the `EXIT` trap wait before sending `SIGKILL`.

#### NIT-2 (Track 6): `.github/workflows/ci.yml` shell syntax check skips `#!/usr/bin/env sh` scripts without `.sh`
- **Location:** `.github/workflows/ci.yml:25-29`
- **Details:** Add `'#!/usr/bin/env sh'*` to line 26 alongside `'#!/bin/sh'* | '#!/usr/bin/sh'*`.

#### NIT-3 (Track 8b): `qubes-virtgpu-ctl status` prints the remediation command twice
- **Location:** `components/qubes-virtgpu-manager/bin/qubes-virtgpu-ctl:94-96`
- **Details:** `security.message` already includes the command, and line 96 prints `  Run:             {security.command}` immediately beneath it.

#### NIT-4 (Track 7 / Track 8b): `upgrade_command()` restricts upgrade to representative package names rather than the full pinned family
- **Location:** `components/qubes-virtgpu-manager/qubes_virtgpu_manager/upstream.py:22-27,256-264`
- **Details:** Lockstep Requires pull core runtime subpackages (`xen-libs`, `kernel-latest-modules`), but leaf subpackages (`xen-doc`, `xen-devel`, `kernel-latest-devel`, `libvirt-client`) may stay on older lab builds unless `sudo qubes-dom0-update --disablerepo=virtgpu-lab` (matching `README.txt:18`) or family globs are used.

---

## Verified Good Controls & Checks Performed

- **`qubes-virtgpu-ci-llvmpipe-1.0-1.fc41.x86_64.rpm` non-installation guards:** Verified via `rpm -qp` and `rpm -K` that the RPM is unsigned (`Signature: (none)`), sets `Conflicts: qubes-virtgpu-dom0`, excludes private `libvirglrenderer.so.1*` from Provides/Requires, uses properly quoted/expanded `%pre` (`[ ! -f /etc/qubes-virtgpu-ci/ci-machine ]`) and `%postun` (`"$1"`), and repeats `ConditionPathExists=/etc/qubes-virtgpu-ci/ci-machine` in all three units plus `[ -f ... ]` in `qubes-virtgpu-ci-check`.
- **`virtgpu-lab-agent-deps` signing & narrowed pin split:** Independently verified `supply-chain/agent-deps/signed/repodata/repomd.xml.asc` with `gpgv` (`VALIDSIG DCC9B9590A63C23AA334D414D7C22BBA30E4355C`). Confirmed `virtgpu-lab.repo` and `virtgpu-lab-vm.repo` `includepkgs`/`excludepkgs` are exact complements covering all 29 dom0 stock-overlapping packages in `pin-audit.txt` and `mesa-*` in Fedora 44 templates, and confirmed `qubes-virtgpu-setup-template` does not hardcode `--enablerepo=virtgpu-lab-vm`.
- **EVR comparison parity:** Independently tested `qubes_virtgpu_manager.upstream.evr_compare()` against real Fedora 41 `rpm --eval '%{lua:...rpm.ver()...}'` across 56 comparison pairs (epochs, `~`, `^`, leading zeros, `.virtgpulab`, `.qubes.fc41`): **0 differences**.
- **Track 8b Round 2 + alarm fixes:** Verified `LOW-R2-1` (`child.destroy()` in `bin/qubes-virtgpu-manager:206`), `NIT-R2-1` (`qubesadmin.Qubes()` inside `try:` in `bin/qubes-virtgpu-ctl:72`), GPU hang alarm visibility fix (`set_visible()` + child `.show()` verified in real GTK3 under Xvfb, `logs/gtk-real.out`), staleness banner, `gpu-backend-domain` display, and systemd timer/preset/upgrade trigger (`%triggerpostun -- qubes-virtgpu-manager < 1.0-6`).
- **Privacy, secrets, and patch hygiene:** Independently scanned `repo-changes.patch`, all staged `.repo`/`.spec`/ISO scripts, and all 5 staged RPM headers + extracted file payloads for AWS IDs/keys, private keys, tokens, non-RFC1918/non-Qubes IPv4 addresses, lab host aliases, and internal paths: **0 leaks** (only 3 benign version-example comments in `qa/ci/privacy-scan.py`). Verified `repo-changes.patch` applies cleanly (`git apply --check` exit 0) against local `graphics-virtualization` `HEAD`.
