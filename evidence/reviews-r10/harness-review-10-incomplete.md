<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

Verdict: INCOMPLETE

Independent review of harness round 10 (`allgpu/harness` `126bbed5..7b226b55d0b35649a9f78c6c07613d22f804f7cb`, tree `7244e0d106a4f586efd4ccf2485246b02686f731`, 7 commits on Round 9, 50 on `ff1dd577`) was cut off mid-run when cloud build account `<cloud-account-cred>` began returning HTTP 401 `AuthFailure` across all regions and all four hosts on that account (`<build-host>`, `<build-host>`, `<build-host>`, `<build-host>`) became unreachable on port 22 (~19:56 UTC, 2026-12-15). All repository, export, replay, trailer, privacy, untouched-baseline, C-probe build/sanitizer/mutant, kernel `amdgpu_cs.c` inspection, `r10-rc5` RPM unit extraction, external pin, and static code-audit checks completed and passed before the outage; all Python runtime suites, adversarial record replays, real `live-r10` S07/S11 tarball runs, real `systemd 256.17` captures, registered/fresh Python mutant runs, and the 12-record AMD r9 replay were in flight and remain unverified.

## Verified before the outage

1. Repository, trailers, exports, replay, privacy, and untouched baselines (tier: export / static):
   - `<build-host>` (`boot_id` `5e6384ad-944f-4e81-9cb6-f6743021a317`): `<build-workspace>` on branch `allgpu/harness` at `7b226b55d0b35649a9f78c6c07613d22f804f7cb`, tree `7244e0d106a4f586efd4ccf2485246b02686f731`, `dirty=0`, 50 commits on `ff1dd577d5a87ed15ff868c152f1d573994a841c` and 7 commits on Round 9 `126bbed569a3cd964e68af9978bbc4fa7631062b` (`d2ee86ef`, `98715356`, `ce7c2211`, `4b9d4c0e`, `9165594a`, `cb05d6bb`, `7b226b55`).
   - Across all 50 commits `ff1dd577..HEAD`: 0 `Signed-off-by`, 50/50 `Co-authored-by: sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com>`, single author `faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>`.
   - `patches/SHA256SUMS` (`e0540bcf5ddede227401af32613fd89cd178a9eb366f22b2c78d8f949c7284ea`, 54 entries including `context.nvidia.template.json` `6936d0289208fbd484d922ff5b16b680dfc6b48ae094c8838106b81189b42d36`) passed `sha256sum -c` and was identical on `<build-host>`, `<build-host>` (`boot_id` `eabbd401-4f94-406b-8682-6afc77350be9`), and `<build-host>` (`boot_id` `b09c74d7-8e85-44e6-8f77-eae7f8c6831a`). `patches/context.nvidia.template.json` matched `evidence/context.nvidia.template.json` byte for byte. `allgpu-harness-round10-code.diff` (`a23a23af36714e5fc0e78eea9050303de6c6f63257aaa2793cb076dd502e8ec7`) and `allgpu-harness-code.diff` matched `git diff` over non-fixture paths byte for byte. `<build-host>` (`boot_id` `f5499e3c-8777-430a-b19c-e05bdad32330`) held `allgpu-harness.bundle` (`db11139fc28ef2b93446a5c848f62aad9192c7ee485d616435242f7f06281ddb`).
   - Plain `git am` of all 50 patches onto `ff1dd577` reproduced tree `7244e0d106a4f586efd4ccf2485246b02686f731` (`EQUAL`); 49-patch negative control produced `e373e1ce5a1fd7e631520e88f202fe7079fc2b3c` (`DIFFERS`). `git bundle verify` passed and `git pull --ff-only` onto `ff1dd577` reproduced exact commit `7b226b55...` and tree `7244e0d1...`.
   - Privacy scan of `0044..0050.patch` and `context.nvidia.template.json`: 0 real hits (the 50 dotted-quad matches were all `conformance=1.4.5.3` Vulkan conformance strings).
   - Untouched baselines confirmed before outage: `<build-workspace>` remained at `4c5905a8cf61b1c5ab45b481e231622f056ee042` (`dirty=0`, `SHA256SUMS` `dc35cba3cb38446913d377ea8dfb9d37dafe0c5929b7c2a86d9c321af70c63ba`) on `<build-host>`, `<build-host>`, `<build-host>`, and `<build-host>`; `<build-workspace>` remained at `126bbed569a3cd964e68af9978bbc4fa7631062b` (`dirty=0`, `SHA256SUMS` `ddb3b1b183e6f7715528e22edbfe0a10e142cf0dccf417e19ee344ca0d9f2051`) on `<build-host>`, `<build-host>`, and `<build-host>`.

2. C probes (`REVIEW-9` F4, `probes/probe_nouveau.c`) build, sanitizers, unit checks, and C mutants (tier: container / unit on `<build-host>`):
   - `make clean && make && make sanitize && make check` inside `localhost/allgpu-harness-probes:f41` (`5e88aa969987`, `-Wall -Wextra -Werror`, ASan/UBSan) passed (`PASS: 0 failure(s)`).
   - `LEND_QA_PROBE_IMAGE=localhost/allgpu-harness-probes:f41 bash tests/mutants.sh` passed 103/103 (`0` fail, `PROBE MUTANTS PASS`), including all 6 new `r10-nouveau-*` mutants (`hardcode-domain`, `hardcode-kind`, `hardcode-tile-mode`, `hardcode-exportable`, `size-mismatch-unchecked`, `hold-mmap-no-close`).
   - Rebuilt `probes/lend-probe` binary SHA-256 readback (`b40965d6...`) had not yet been reported when SSH dropped.

3. Kernel `amdgpu_cs_ioctl` source inspection (tier: code inspection on `<build-host>`):
   - Inspected `<build-host>:<build-workspace>,1444-1510` and `amdgpu_trace.h:168-190`.
   - Confirmed `trace_amdgpu_cs_ioctl(p->jobs[i])` at `amdgpu_cs.c:1387` runs synchronously in the `DRM_IOCTL_AMDGPU_CS` ioctl caller's process (`tgid`) only after `amdgpu_cs_parser_init`, `pass1`, `pass2`, `parser_bos`, `patch_jobs`, `vm_handling`, `sync_rings`, and the `-EAGAIN` check at `:1346-1350` succeed, immediately before `drm_sched_entity_push_job(&p->jobs[i]->base)` (`:1388`) and `return 0;` (`:1395`).
   - Confirmed `amdgpu_trace.h:187-189` format `"timeline=%s, fence=%llu:%llu, ring_name=%s, num_ibs=%u"` matches `ftrace.AMDGPU_SUBMISSION`.

4. Real `r10-rc5` RPM units and `LIVE-REQUEST.md` Part C pin checks (tier: archive / static inspection on `<build-host>` and `<build-host>`):
   - Extracted units from `<build-host>:<build-workspace>` (`qubes-virtgpu-dom0-0^20261215.1100-1.r10rc5.virtgpulab1.fc41.x86_64.rpm`, `qubes-video-host-0^20261215.0800-1.r10rc4.virtgpulab1.fc41.x86_64.rpm`): `xen-vhost-frontend@.service` carries `qubes-video-host@%i.service` in both `After=` and `PropagatesStopTo=`, and `qubes-video-host@.service` carries `After=qubes-virtgpu-xenstore@%i.service`.
   - Verified `r10-rc5` (`964a749e`, tree `53a0e7d5`, dom0 bundle `d856f939`, template bundle `2337a848`) and `nv-kernel`/`nv-host`/`nv-guest` pins on `<build-host>` (`ed22a4dae13b`, `7f20e2ff7945`, `0538e7cf7d57`, `bb6a92d0698f`, `2c6794acd69b`, `461c65afdc4a`, `4bb3a53b5882`, `fa543471da75`, `3c068d3bcda7`, and `SHA256SUMS` `733b3f8a`, `523211a3`, `dfc513bf`).
   - Confirmed `LIVE-REQUEST.md` Part C explicitly marks NVIDIA `S04` and `S11` blocked until `vk-nonce-present --driver nvk` lands, documents the NVIDIA `S11` `RUST_LOG` vs AMD/Intel zero-drop-in distinction, pins `localhost/allgpu-harness-probes:f41` and `context.nvidia.template.json` (`6936d028...`, inside `patches/SHA256SUMS`), and documents `S06.expect.render_node`.

5. Full static code review of the Round 10 diff (24 non-fixture files, +1,288/-168; code reading only, not runtime proof):
   - Reviewed `probe_nouveau.c`, `desktop.py`, `ftrace.py`, `collectors/gpu.py`, `collectors/lab.py`, `collectors/memory.py`, `raw.py`, `ablate.py`, `s03.py`, `s04.py`, `s06.py`, `s07.py`, `s11.py`, `order.py`, `xentrace.py`, `guest/native-console.sh`, `probes/tests/*`, `tests/test_*.py`, `fixtures/gen/*`, `context.nvidia.template.json`, and the 62 added/modified mutant entries (`1,536 -> 1,575`, 39 added, 23 changed, 0 removed).
   - Confirmed `lender_probe()` delegates to `probe()` (`lab.py:631`), `S03-nvidia-one-submission/NEGATIVE.json` lists `["host-submissions", "native-verdict"]`, dead `held["len"] == held["held"] * 4096` was removed from `s06.py`, `test_pin_trace_adds_nouveau_pins_for_nvidia` uses literal symbol names, and `s11.py:905-907` enters `amd_trace` if any of the four trace/pid files exists (preventing single-file deletion fallback to `server-log`).

## Static code-audit observations to check when runtime review resumes

These are static readings only (none were runtime-tested before the outage):

1. `S07` `SWEEP_LIMIT_NS` remains `5_000_000_000` (5 s), unchanged from `ff1dd577` and `126bbed5`, whereas `R10-BRIEF.md` Part B.1 and `REVIEW-10-BRIEF.md` item 2(c) mention 1 s. Once runtime testing resumes, confirm whether 5 s stays the intended limit (matching `S07-sweep-split-over-limit`).
2. `s07.py:309` selects `open_out = [ev.ns for ev in pevs if ev.stream == "out" and ev.text.startswith("OPEN ")]` without requiring `result=ok` (unlike `sessions()`). Test whether an earlier failed `OPEN ... result=error` in `sweep/probe.session.tsv` can shift `sweep_t0` forward.
3. `s07.py:266` requires `LEAF_CLEAR.last_gfn + 1 == lo + nr` on every cleared sweep epoch. Confirm on real traces and Xen code whether a pre-sweep `kcompactd0` eviction of a chunk's last GFN (`lo + 255`) would make Xen log `last_gfn = lo + 254` and trigger a false failure (not a bypass).
4. `lab.py:636` reads `cfg.get("render_node") or cfg.get("expect", {}).get("render_node")` while `s06.py:194` reads only `expect.get("render_node")`. `context.nvidia.template.json` sets `S06.expect.render_node` so both agree, but top-level `S06.render_node` alone would mismatch.
5. `s03.py` scans `native/console.stdout` and `native/server-log.stdout` (`in_run`) with `nouveau_video_violations()`, not `native/console.stderr`; verify whether `native-console.sh` or `s03.py` should also check `console.stderr`.

## Incomplete checks (unverified due to `<cloud-account-cred>` cutoff)

Every check below was launched or queued on `<build-host>`, `<build-host>`, or `<build-host>` and had no retrieved final log when `<cloud-account-cred>` went unreachable:

| Check | Intended host / script | Status at cutoff |
|---|---|---|
| `./check unit` (Fedora 41 and Debian 13) | `<build-host>` (`04c_g5_unit_ver.sh`) | In flight; unverified |
| `./check verifier --all-cases --negative-fixtures` | `<build-host>` (`04c_g5_unit_ver.sh`) | In flight; unverified |
| `probes/lend-probe` rebuilt binary SHA-256 readback | `<build-host>` (`04c_g5_unit_ver.sh`) | Unread |
| 62 added/changed mutants (`39` added, `23` changed) with `--all-cases` | `<build-host>` (`04_g6_mutants.sh`, 4 chunks) | Running (`Up 7 minutes`); unverified |
| `REVIEW-9.md` F1-F4 runtime closure (13 adversarial records, 13 extra hostile records, 5 surviving F3 Python mutants, Part C CLI check) | `<build-host>` (`05_review9_closure.py`) | In flight; unverified |
| `S07 sweep-bound` on unmodified real `live-r10` tarballs (`S07.tar` `31b2e964...`, `S07-r2.tar` `a041774f...`, verified byte-exact on `<build-host>` before launch) + adversarial mutations (a)-(h) | `<build-host>` (`06_s07_audit.py`) | In flight; unverified |
| `S11` AMD real `live-r10` tarballs (`S11.tar` `545aea7c...`, `S11-no-rustlog.tar` `9b4de303...`) + 20 adversarial S11 records | `<build-host>` (`07_s11_audit.py`) | In flight; unverified |
| Real Fedora 41 `systemd 256.17` on extracted `r10-rc5` RPM units (11 cases) + 97 Round 8 captures | `<build-host>` (`07b_s11_systemd256.sh`) | In flight; unverified |
| Fresh one-site Python mutants on new `s07.py`, `s11.py`, `desktop.py` lines (2 controls + 8 fresh mutants) | `<build-host>` (`08_fresh_mutants.py`) | In flight; unverified |
| All 12 published `r9` AMD live records vs `rv-final-ff1dd577.out` | `<build-host>` (`04c_a4_live12.sh`) | SSH closed mid-run; unverified |

## Preserved artifacts and cleanup

- No verification logs from the interrupted runtime jobs were pulled locally or to `<archive-host>` before `<cloud-account-cred>` went unreachable.
- Preserved the byte-verified Round 10 code diff (`allgpu-harness-round10-code.diff`, SHA-256 `a23a23af...`), `context.nvidia.template.json` (`6936d028...`), the 9 copied Round 10 source files (`probe_nouveau.c`, `desktop.py`, `ftrace.py`, `gpu.py`, `s03.py`, `s04.py`, `s06.py`, `s07.py`, `s11.py`), and the 5 syntax-checked review scripts (`05_review9_closure.py`, `06_s07_audit.py`, `07_s11_audit.py`, `07b_s11_systemd256.sh`, `08_fresh_mutants.py`) to `<archive-host>:<build-workspace>` (~520 KB) so a resumed review can reuse them without rewriting.
- Removed `<local-scratch>` locally and `01_aws.sh` on `<archive-host>`.
- All local background monitors and bash sessions were killed (0 active).
- Scratch directories `<build-workspace>` and any in-flight review containers on `<build-host>`, `<build-host>`, `<build-host>`, and `<build-host>` could not be cleaned up because all four `<cloud-account-cred>` hosts are unreachable.
