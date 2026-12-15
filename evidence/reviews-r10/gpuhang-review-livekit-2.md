<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

Verdict: PASS-WITH-FINDINGS

Live-kit round 2 (`<build-host>:<build-workspace>` and `livekit/r2/`, documented in `<internal-record>` section "Live-kit fix round 2 (r9)" and `LIVE-REQUEST.md`) closes all four `REVIEW-LIVEKIT.md` findings (`F1` `HIGH`, `F2` `MEDIUM`, `F3` `LOW`, and `F4` `LOW`) plus `REVIEW-7.md` `F2` without touching any committed product or test-suite code in the five accepted `allgpu/gpuhang-r9` repositories.

No `HIGH` or `MEDIUM` defect was found, and we could not refute the round-2 fixes on any real or target-representative workload:
1. Check 1 (`allgpu/gpuhang-r9` invariance): across all five repositories (`virglrenderer`, `server`, `units`, `qubes-core-admin`, `rutabaga_gfx`), `HEAD`, `refs/tags/allgpu/gpuhang-r9`, and `HEAD^{tree}` are byte-identical to `REVIEW-9.md` with `dirty=0`, and all exported patch and live-kit `SHA256SUMS` files pass `sha256sum -c`.
2. Check 2 (`F1`, `cap-bounded` and `<amd-host>` direct reference proof): `cap_bounded()` passes on the real bare-metal rehearsal journal (`livekit/cap-rerun-server.journal`, where round 1's `cap-waited` fails), on `t4-cap-wait.journal` and `t7-sequential-48.journal`, and on `<amd-host>`'s direct `libvirglrenderer.so` (`2718011d`) traces (`ctx4x12.vlog`, `ctx4x12-noflush.vlog`, `ctx1x24-noflush.vlog`), while failing on all `10` lane negative controls and our additional refusal/truncation controls (`8/8` one-site mutants killed in `mutants.sh`). On `<amd-host>` (Debian `6.12`, reference tier), `cap-direct.c` + `close-timer.c` + `spare-fd-shim.c` prove that `close(spare_fd)` in `amdgpu_renderer.c:1404-1407` triggers `amdgpu_flush()` on every submission (`300.479 ms` of `300.576 ms`), and shimming `spare_fd` to `/dev/null` reaches `DRM_RENDERER_MAX_JOBS = 16` (`32` waits in `4x12`, `8` waits in `1x24`, `0` timeouts, `0` resets).
3. Check 3 (`F2`, context budget): `gpu-hang-live-r9.sh` passes `VK_DRIVER_FILES=/usr/share/vulkan/icd.d/radeon_icd.x86_64.json` (verified against Fedora 44 `mesa-vulkan-drivers` `26.2.8`, suppressing the other `11` installed ICDs) and runs `4` staggered processes (`sleep 0.1`, `0.101 s` measured spacing, `vk-flood 12 411522 12`), keeping worst-case simultaneous `live + closing` native contexts `<= 10 < 16` even if zero idle probe contexts were reaped (`7 < 16` with `< 1 ms` `drm-closer` reaping across the `0.1 s` stagger).
4. Check 4 (`F3`, `inflight()` accounting): `inflight()` accurately accounts for fast-signaling `fence_id = 0` jobs both before and after `Set last fd` (`t1`, `t2`, plus `16` real `(0)` fence signals in `par10d2-debug.log` matched with `0` unmatched), records peak reserved in-flight jobs during held submissions (`at most 3` on `cap-rerun-server.journal` vs round 1's `2`), and separates cap waits from kernel-held submissions (`t4`).
5. Check 5 (`F4`, cleanup, exit status, `observer-active`, `all_active`, static checks): `gpu-hang-live-r9.sh` exits `1` whenever any check fails, clears `$A`'s `gpu-blocked` in `leave_clean()` on normal and interrupted (`SIGINT`/`SIGTERM`/`SIGHUP`) exits, checks `observer-active` after `qvm-start` (ordered via `qubes-virtgpu-host@.service`'s `Wants=` and `After=qubes-virtgpu-observer.service`), checks every unit individually via `all_active()`, and passes `bash -n` (`rc=0`) and `shellcheck -S warning` (`0` warnings).

Two non-blocking `LOW` edge cases found during adversarial testing (`F1` on `cap_bounded()` short-circuiting before `$REFUSED` / `most <= 16` / `unmatched == 0` when a cap-wait line is present, and `F2` on `inflight()` incrementing `total` before `drm_renderer_reserve_job()` at `N = 16` and clearing `unfenced` across non-Mesa unfenced `CS_SUBMIT` sequences) cannot trigger false verdicts on `<amd-host>` `r10` and are documented below. `gpu-hang-live-r9.sh` (`7280eb978e2a0aaa...`) is ready for the `r10` acceptance window.

Reviewed artifacts and read-only invariance:
- `<internal-record>` (`6,369` bytes `<= 8` KB, SHA-256 `d023fd3a43625e5f871bbd7c8b6c4be0e7bf1f04c2a2d116a3afa9421eddbaec`, matching `<build-host>:<build-workspace>`), `LIVEKIT-FIX-R2-BRIEF.md`, `REVIEW-LIVEKIT.md`, `REVIEW-9.md`, `LIVE-REQUEST.md` (`8,940` bytes, SHA-256 `54160178f2f5bc8b...`), and `REVIEW-REQUEST.md` (`3,166` bytes, SHA-256 `07efd258e3fd1c3f...`).
- `<build-host>:<build-workspace>` (`SHA256SUMS` SHA-256 `842b670b5ecf3d4e1d0c5cf10260ba69179f64d5684ad2a2de74795b412bff16`, `gpu-hang-live-r9.sh` `7280eb978e2a0aaaa522137a2124512f249e066764caedd61abda1870e749bcb`, `vk-flood` `afffe6ee13401e25...`, `vk-flood.c` `560dbc6342480336...`, `../hang-probe` `f004ccb474d8a43a...`, `../r6/busy.spv` `08f1aa0966e9aba9...`), `livekit/r2/` (`before/gpu-hang-live-r9.sh` `4ac00a0505c154cd...`, `parser-tests.sh`, `make-traces.sh`, `mutants.sh`, `final-checks.sh`, `stub-run.sh`, `<amd-host>/{cap-direct.c,cap-direct.sh,close-timer.c,close-timer.sh,spare-fd-shim.c}`), `livekit/stub/`, and `livekit/records/<amd-host>/r2/`.
- Verification environments and read-only invariance:
  - `<build-host>` (`host-sha: 49b356c9b75b`, `boot_id: b09c74d7-8e85-44e6-8f77-eae7f8c6831a`, `loadavg 9.56..12.21 <= 48`, `50..51` GB free `>= 40` GB), isolated review scratch `<build-workspace>`: `<build-workspace>` (`src`, `patches`, `live`, `livekit`, `1,322` non-`.git` files) manifest SHA-256 `ada07443efdde680b00d3aff88e12906920f75f80d31d2c46681a19cd31474c2` identical before and after all checks, `dirty=0` across all `5` source git trees.
  - `<build-host>` (`host-sha: 468adb138460`, `boot_id: eabbd401-4f94-406b-8682-6afc77350be9`): all `5` source trees in `<build-workspace>` checked read-only (`dirty=0`, `HEAD` and `tree` hashes identical to `<build-host>` and `REVIEW-9.md`).
  - `<amd-host>` (`host-sha: f5833caa158f`, `boot_id: f31a35a0-db45-4183-b7db-53c5ab0910be`, `loadavg 0.00`): `/home/debian/allgpu-gpuhang/livekit/r2/` (`cap-direct.c` `1ac4138eae50d82e...`, `close-timer.c` `a7b7ec729b7a03ef...`, `spare-fd-shim.c` `67090cf098ed50e5...`, `gpu-hang-live-r9.sh` `7280eb978e2a0aaa...`), `runs/20261214T21*`, and `localhost/gpuhang-<amd-host>-r9-vk` (`2d102e5da7565f73`) inspected strictly read-only.
  - Privacy check: `0` IPv4 addresses, cloud provider instance IDs, or unmasked hostnames across `live/r9/`, `livekit/r2/`, `HANDOFF.md`, `LIVE-REQUEST.md`, and `REVIEW-REQUEST.md`.

## Summary of findings

| ID | Severity | Target / scope | Location | Short summary |
|---|---|---|---|---|
| F1 | LOW | `cap_bounded()` cap-wait short-circuit order | `live/r9/gpu-hang-live-r9.sh:111-120`; `LIVE-REQUEST.md:88-94` | `cap_bounded()` returns `0` on `'a job waited until one of 16 earlier ones ended'` at line `112` before checking `$REFUSED`, `unmatched = 0`, `subs >= 1`, or `most <= 16`; unreachable on `<amd-host>` `r10` (`0` cap-wait lines due to `close(spare_fd)` flush), but would mask a concurrent context/job refusal or `>16` peak if a future round removes the `spare_fd` flush. |
| F2 | LOW | `inflight()` pre-`reserve_job` race at `N = 16` and non-Mesa unfenced `CS_SUBMIT` | `live/r9/gpu-hang-live-r9.sh:70-75, 83, 93-95`; `drm_context.c:106`; `amdgpu_renderer.c:1361` | `inflight()` increments `at = ++total` at `CS_SUBMIT: hdr=` before `drm_renderer_reserve_job()` (overcounting `most = 17` if `16` jobs drop to `15` during chunk parsing with `0` cap-wait lines) and clears `unfenced` on the next `drm_context_submit_cmd_dispatch` (affecting only non-Mesa unfenced `CS_SUBMIT`s; Mesa `vdrm` always fences `CS_SUBMIT`). |

## Findings (ordered by severity)

### F1 [LOW] `cap_bounded()` returns `0` on `'a job waited until one of 16 earlier ones ended'` before checking `$REFUSED`, `most <= 16`, or `unmatched = 0`

Location:
- `<build-host>:<build-workspace>`
- `<internal-record>`

Scenario and evidence:
`cap_bounded()` (`gpu-hang-live-r9.sh:111-120`) checks for the cap-wait line before checking for refusals or trace bounds:
```bash
cap_bounded() {
  grep -q 'a job waited until one of 16 earlier ones ended' "$1" && return 0
  if grep -q -i -E "$REFUSED" "$1"; then
    return 1
  fi
  local most subs ended held unmatched
  read -r most subs ended held unmatched <<< "$(inflight "$1" counts)"
  [ "$unmatched" = 0 ] && [ "$subs" -ge 1 ] && [ "$most" -le 16 ] && { [ "$held" -ge 1 ] || [ "$ended" -ge "$2" ]; }
}
```
This implements `LIVEKIT-FIX-R2-BRIEF.md`'s literal `EITHER ... OR ...` wording, and on `<amd-host>` `r10` (where `close(spare_fd)` runs `amdgpu_flush()` and keeps in-flight jobs `<= 3`, logging `0` cap-wait lines) execution always proceeds through lines `113-119`, while `cap-radv` and `cap-every-job-right` independently verify all `4 * 12 = 48` guest jobs succeed. However, if `'a job waited until one of 16 earlier ones ended'` is present (for example in a future round that replaces `spare_fd` with `/dev/null` as `HANDOFF.md` suggests), line `112` short-circuits `PASS` even when the same journal contains a context/job refusal, `>16` jobs in flight, or dropped journal lines (`gpuhang-review-lk2/adv/`):
- `adv_wait_plus_refusal` (`a job waited...` + `refused a native context: 16 live or closing ones already`, `counts = 0 0 0 0 0`): `cap_bounded` returns `PASS` (whereas `LIVE-REQUEST.md:89` states `contexts or jobs refused above 0` fails `cap-bounded`).
- `adv_wait_plus_17_inflight` (`t5-17-in-flight.journal` + one `a job waited...` line, `counts = 17 17 17 1 0`): `cap_bounded` returns `PASS`.
- `adv_wait_plus_unmatched` (`t6-signal-of-no-submission.journal` + one `a job waited...` line, `counts = 1 1 1 0 1`): `cap_bounded` returns `PASS`.

Note also that `$REFUSED` (`refus(ed|ing) a ((native|gpu|gem) context|job|submission|batch)`) matches all `7` budget/ring refusal messages in `virglrenderer`, while other submission error strings (`amdgpu_renderer.c:1245` `Refusing to allocate multiple BO lists`, `:1436` `command submission failed`, `device.rs:840` `GpuCommand ... is refused`) are not matched by `$REFUSED` and are instead caught by `cap-every-job-right` on guest failure.

Smallest fix:
Check `! grep -q -i -E "$REFUSED" "$1"`, `[ "$unmatched" = 0 ]`, `[ "$subs" -ge 1 ]`, and `[ "$most" -le 16 ]` unconditionally first, then require `{ grep -q 'a job waited until one of 16 earlier ones ended' "$1" || [ "$held" -ge 1 ] || [ "$ended" -ge "$2" ]; }` (note: in `stub/bin/stub`'s `cap_lines()`, `most=3, subs=3, unmatched=0, refused=0`, so `after-stub-cap-line` continues to pass unchanged).

---

### F2 [LOW] `inflight()` increments `total` at `CS_SUBMIT: hdr=` before `drm_renderer_reserve_job()` (off-by-1 at `N = 16` pre-reserve race) and clears `unfenced` across non-Mesa unfenced `CS_SUBMIT` sequences

Location:
- `<build-host>:<build-workspace>, 83, 93-95`
- `virglrenderer` (`2718011d`): `src/drm/drm_context.c:106`, `src/drm/amdgpu/amdgpu_renderer.c:1150-1361`, `src/drm/drm_renderer.c:327-345`

Scenario and evidence:
Two low-impact parser modeling approximations were verified in `gpuhang-review-lk2/adv/`:
1. Pre-`reserve_job` signal window at `N = 16`: `drm_context_submit_cmd_dispatch()` logs `CS_SUBMIT: hdr=` at `drm_context.c:106` before `amdgpu_ccmd_cs_submit()` parses chunks and calls `drm_timeline_reserve()` -> `drm_renderer_reserve_job()` at `amdgpu_renderer.c:1361`. `inflight()` sets `at = ++total` at `CS_SUBMIT: hdr=` (`:74`) and only lowers `at = total` if `: a job waited until one of [0-9]+ earlier ones ended` is logged (`:79`). If `16` jobs are running when a 17th logs `CS_SUBMIT: hdr=` and `1` earlier fence signals on `thread_sync` *before* `vring_worker` reaches `drm_renderer_reserve_job()`, C's `renderer.jobs` transitions `16 -> 15 -> 16` (`waited = false`, so no cap-wait line is logged and `renderer.jobs` never exceeds `16`), whereas `inflight()` records `at = 17` (`most = 17`) and `cap_bounded()` fails (`adv_race_16_to_15_before_reserve: cap_bounded=FAIL counts=(17 48 48 32 0)`). On `<amd-host>` `r10`, `close(spare_fd)` bounds `renderer.jobs` to `<= 3 << 16`, so `most` cannot approach `16` there.
2. Unfenced `CS_SUBMIT` followed by another ccmd: line `72` resets `unfenced = ""` on every `drm_context_submit_cmd_dispatch`. If a raw client submits `CS_SUBMIT` *without* `VIRTIO_GPU_FLAG_FENCE` (so `drm_timeline_submit_fence()` is never called and the fence stays at `fence_id = 0`) and sends another ccmd (`QUERY_INFO`) before that job's `(0)` fence signals, `inflight()` reports `unmatched = 1` (`adv_unfenced_cs_then_query: counts=(1 1 0 0 1)`). Under Mesa `vdrm` (`RADV` / `radeonsi`), every `CS_SUBMIT` goes through `vdrm_execbuf` with `VIRTIO_GPU_FLAG_FENCE` set (`0` unfenced `CS_SUBMIT`s across all `52` submissions in `cap-rerun-server.journal` and all `34` submissions in `par10d2-debug.log`), so `vk-flood` and Mesa clients are unaffected.

Smallest fix:
None required for `r10`. If `spare_fd` serialization is later removed, cap `at` by `if (seen && at > total + 1)` only when no fence signaled prior to `reserve_job` (or log a debug line inside `drm_renderer_reserve_job()`), and keep a FIFO queue of unfenced `CS_SUBMIT` contexts rather than clearing a single `unfenced` scalar at `drm_context_submit_cmd_dispatch`.

---

## Checked and holds

1. Check 1: Accepted tag `allgpu/gpuhang-r9` in all 5 source trees is 100% untouched (`REVIEW-9.md` match, `dirty=0`):
   - Verified on `<build-host>:<build-workspace>` (`host-sha: 49b356c9b75b`, `boot_id: b09c74d7-8e85-44e6-8f77-eae7f8c6831a`) that in all `5` repositories `HEAD == refs/tags/allgpu/gpuhang-r9 == refs/tags/allgpu/gpuhang-r9^{commit}`, `dirty=0` (`git status --porcelain --untracked-files=all`), and commit + tree hashes match `REVIEW-9.md` byte-for-byte:
     - `virglrenderer`: commit `2718011d338ae356cf3a71db0c026b0be29a61fa`, tree `a8cb9647b106009b6291e55b8ceebcf086b3b1b1`, `dirty=0`.
     - `server`: commit `b29b5d46a0f3e7a59f0393cf10bae39f30100d1b`, tree `9a36ffc3e893d20d6c64308a8f9afcf36d4266f3`, `dirty=0`.
     - `units`: commit `def3c263d402d7133361f5692767b80cd9606101`, tree `8e2a8339e564abe46e18b96f0ae65d5592f0e85f`, `dirty=0`.
     - `qubes-core-admin`: commit `e886f63c7ae6b52638844bf00f670877e0ecfa10`, tree `0f7a1905e9f9f67dcfde6a34f64e988df3124f7a`, `dirty=0`.
     - `rutabaga_gfx`: commit `1e7f9fd67053ba0868e8548d8040415fb2d4776e`, tree `c05ca81b1c1b7e85d33dc8dac595549a5f4cd0ee`, `dirty=0`.
   - Verified on `<build-host>:<build-workspace>` (`host-sha: 468adb138460`, `boot_id: eabbd401-4f94-406b-8682-6afc77350be9`) that all `5` checkouts have identical `HEAD` and `tree` hashes with `dirty=0`.
   - `patches/SHA256SUMS` (`02d9969db958931e033c4ca0c13b5f984ca62f3f617649365542a85d7b6494c4`, `11/11` OK), `r9/harness-patch/SHA256SUMS` (`95a4828f6312dbed5d5d4c78eeca20b7a2e09327b150eec56b78b59fdf38f84a`, `3/3` OK), and `live/r9/SHA256SUMS` (`842b670b5ecf3d4e1d0c5cf10260ba69179f64d5684ad2a2de74795b412bff16`, `5/5` OK; only `gpu-hang-live-r9.sh` changed from round 1's `4ac00a0505c154cd...` to `7280eb978e2a0aaa...`) all verify cleanly.

2. Check 2 (`F1`, `cap-bounded` positive/negative verification and `<amd-host>` direct `libvirglrenderer` reference proof):
   - Independently re-ran `livekit/r2/parser-tests.sh` (`34/34` checks `PASS`, `rc=0`) and `livekit/r2/mutants.sh` (`8/8` one-site mutants `KILLED` by their named checks, `rc=0`), plus our own adversarial journal checks (`gpuhang-review-lk2/run_adv.sh`):
     - Real rehearsal journal (`livekit/cap-rerun-server.journal`, SHA-256 `a206da02080668c2...`): round 1 `cap-waited` `FAIL`s; round 2 `cap_bounded "$J" 48` `PASS`es (`counts = 3 52 52 47 0`, `2` benign `Refusing context priority` lines rightly ignored by `$REFUSED`).
     - Positive traces: `t4-cap-wait.journal` (`1` cap wait, `most=16`), `t7-sequential-48.journal` (`48` sequential jobs, `most=1, held=0`), `<amd-host>` `ctx4x12.vlog` (`most=1, ended=48`), `ctx4x12-noflush.vlog` (`most=16, 32` cap waits, `ended=48`), and `ctx1x24-noflush.vlog` (`most=16, 8` cap waits, `ended=24`) all `PASS` `cap_bounded` (`ctx1x24.vlog` with `24` sequential jobs and `0` held rightly `FAIL`s `cap_bounded ... 48` and `PASS`es `cap_bounded ... 24`).
     - Adversarial negative journals: `0`-byte empty journal (`FAIL`), `-- No entries --` (`FAIL`), `0` submits (`zero-submits.journal` up to line before first `CS_SUBMIT`, `FAIL`), truncated mid-flood journal (`from-mid-flood.journal` from 20th `CS_SUBMIT`, `unmatched=2`, `FAIL`), all `7` `virglrenderer` context/job/submission/batch refusal strings (`refused a native context`, `Refusing a GPU context`, `Refused a job on a new ring`, `Refused a submission on ring 1: Operation canceled`, `Refused a submission on ring 1: no file descriptor for its fence`, `refused a GEM context`, `refused a batch on ring 1`, each appended to a passing 48-job trace -> all `7` `FAIL`), `>16` in-flight without cap wait (`t5-17-in-flight.journal`, `most=17, held=1`, `FAIL`), unmatched fence signal (`t6-signal-of-no-submission.journal`, `unmatched=1`, `FAIL`), and `47` sequential jobs with `0` held (`t7-sequential-47.journal`, `FAIL`).
   - Audited `livekit/r2/<amd-host>/{cap-direct.c,close-timer.c,spare-fd-shim.c}` and verified provenance and records on `<amd-host>` (`20261214T214345Z-direct`, `20261214T214356Z-close`, `libvirglrenderer.so.1.11.0` `c7d97fe6da9c41d4...`, `391/391` source files matching `allgpu/gpuhang-r9`, `-Wall -Wextra -Werror` `0` warnings): `close(spare_fd)` in `amdgpu_renderer.c:1407` accounts for `300.479 ms` of `300.576 ms` on a 300 ms GPU wait (`amdgpu_flush()`), and shimming `spare_fd` `F_DUPFD_CLOEXEC` to `/dev/null` exercises `DRM_RENDERER_MAX_JOBS = 16` directly on the physical AMD GPU (`16` peak in-flight, `32` and `8` cap waits, `48/48` and `24/24` marks right, `0` kernel timeouts or resets). Also verified `cap-server.journal` capture (`gpu-hang-live-r9.sh:275-277`) now records `journal_cap` *before* `qvm-start "$B"` so the server's entire lifetime is captured (`unmatched = 0`).

3. Check 3 (`F2`, context budget and `VK_DRIVER_FILES`):
   - `gpu-hang-live-r9.sh:31-32, 279-281` sets `CAP_CLIENTS=4 CAP_JOBS=12 CAP_DEPTH=12`, `CAP_ICD=/usr/share/vulkan/icd.d/radeon_icd.x86_64.json`, passes `VK_DRIVER_FILES=$CAP_ICD` to every `vk-flood` process, and staggers launches by `sleep 0.1`.
   - Verified inside Fedora 44 (`localhost/gpuhang-<amd-host>-r9-vk` `/usr/share/vulkan/icd.d/`) that `radeon_icd.x86_64.json` is the exact RADV ICD filename and suppresses `11` other installed ICDs (`asahi`, `virtio`, `panfrost`, `freedreno`, `intel`, `nouveau`, `lvp`, `dzn`, `broadcom`, `powervr`, `intel_hasvk`).
   - Verified in `cap-rerun-server.journal` (`lines 16, 740, 1248, 2857, 7243`) that `hang-innocent` maintains `2` concurrent background contexts (`fd=22` and `fd=98`, the latter closing before `fd=100` opens at `18:41:50Z`), and `vk-flood`'s `0`-job probe context (`line 740`, `fd=36`) is reaped by `drm-closer` in `< 1 ms` before `VkDevice` opens (`line 1248`, reusing `fd=36`). Across `4` staggered `vk-flood` processes (`0.101 s` measured spacing in `stub-independent.out`), even if zero probe contexts were reaped, total contexts created (`2` background + `4` probe + `4` `VkDevice`) is `10 <= 10 < 16` (`DRM_RENDERER_MAX_CONTEXTS = 16`), and with `< 1 ms` idle probe reaping across `100 ms` steps peak simultaneous `live + closing` contexts is `7 < 16`.
   - Verified against `src/server/vhost-device-gpu/src/device.rs:117` that `COMMAND_BUDGET = 60 s` per guest command (`~400x` above `~0.15 s` per held submission).

4. Check 4 (`F3`, `inflight()` fast-signaling `fence_id = 0` and held-submission peak accounting):
   - Verified against `drm_fence.c:65-77, 148-182` (`fence_mutex` held across both `fence->fence_id = fence_id` + `drm_dbg("fence: %p (%llu)")` and `drm_dbg("fence signaled: %p (%llu)")`) and `amdgpu_renderer.c:1361, 1422-1423, 1611`:
     - Fast-signaling `fence_id = 0` after `Set last fd` (`t1-early-signal-after-submit.journal`): `unfenced` matches the `(0)` signal and decrements `own[2]` back to `0` (`1 of them with 0 of their own in flight`, `counts = 2 3 3 1 0`, vs round 1's leaked `1`).
     - Fast-signaling `fence_id = 0` before `Set last fd` (`t2-own-early-signal.journal`): `open && !early` matches the `(0)` signal without setting `seen` or leaking `own[2]` (`counts = 1 2 2 0 0`, vs round 1's false `1 of 2 submissions held`).
     - Real multi-process RADV debug trace (`livekit/records/<amd-host>/runs/20261214T201619Z-debug10/par10d2-debug.log`, containing `16` real `fence signaled: ... (0)` lines): round 2 `inflight()` matches all `16` early `(0)` signals cleanly (`counts = 2 34 34 1 0`, `0` unmatched).
     - Held-submission peak accounting (`t3-held-at-2.journal` and `cap-rerun-server.journal`): `inflight()` reports `at most 3 jobs in flight` (`counts = 3 3 3 1 0` and `3 52 52 47 0`, fixing round 1's off-by-1 `at most 2`), separates cap waits from kernel holds (`t4-cap-wait.journal`: `most = 16, held = 0, capped = 1`), and extracts `[ctx|` via `match($0, /: \[[0-9]+\|/)` rather than greedy `sub(/.*\[/, "", c)`.

5. Check 5 (`F4`, cleanup, exit status, `observer-active` order, `all_active`, `bash -n`, and `shellcheck`):
   - Independently re-ran `livekit/stub/run-stub-tests.sh` (`35/35` checks `PASS`, `rc=0`) plus a separate `bad-vk-flood` mid-run failure container test (`gpuhang-review-lk2/extra-f4.out`, `rc=0`) in isolated rootless Fedora 44 containers (`--rm --network=none`, `:ro` mounts) on `<build-host>`:
     - Non-zero exit on failed check: `gpu-hang-live-r9.sh:315` (`[ "$failed" -eq 0 ]`) exits `1` whenever `$failed > 0` (`after-no-entries` `exit 1`, `after-innocent-frontend-down` `exit 1`, `after-guilty-frontend-down` `exit 1`, and `bad-vk-flood` `failed checks: 2` -> `exit 1`, vs round 1's `exit 0`), preserving `rc=1` across the `EXIT` trap.
     - `leave_clean()` clearing `gpu-blocked`: `gpu-hang-live-r9.sh:148` runs `qvm-features "$A" gpu-blocked '' 2> /dev/null` inside `leave_clean()`; verified under `SIGINT` during blocked-start (`after-int-in-blocked-start`: `exit 130`, `hang-guilty gpu-blocked no`, vs round 1's `hang-guilty gpu-blocked yes`), `SIGINT` during masked-observer failed-start (`exit 130`, observer unmasked and active), and `SIGTERM`/`SIGHUP` during the cap flood (`exit 143`/`129`, cap drop-in removed, `0` running qubes).
     - `observer-active` after `qvm-start`: `gpu-hang-live-r9.sh:165` checks `observer-active` after the `qvm-start --skip-if-running "$q"` loop (`:156-163`); verified in `src/units/qubes-virtgpu-host@.service:16-17` (`Wants=qubes-virtgpu-observer.service`, `After=qubes-virtgpu-xenstore@%i.service qubes-virtgpu-observer.service`) and in `after-observer-off` (`PASS`, `exit 0`, vs round 1's `observer-active FAIL`).
     - `all_active()`: `gpu-hang-live-r9.sh:46-51, 205, 231` loops over all `3` units individually, failing `innocent-units-active` and `unblocked-units-active` (`exit 1`) when only `xen-vhost-frontend@` is down (where round 1 falsely passed).
     - Static and pipeline checks (`<build-host>`, Bash `5.2.21`, ShellCheck `0.9.0`): `bash -n gpu-hang-live-r9.sh` exits `0` (`0` bytes), `shellcheck -S warning gpu-hang-live-r9.sh` exits `0` with `0` warnings (`0` bytes; only the single pre-existing `SC2086 (info)` on `$XA` at line `201`), and `0` `| grep -q`, `| grep -m`, or `| head` pipelines exist under `set -uo pipefail`.
