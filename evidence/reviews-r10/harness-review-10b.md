<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

Verdict: PASS-WITH-FINDINGS

Independent review of harness round 10b (`allgpu/harness` `base-4c5905a8..e62405dfa4cf34672c40e0d5612f36eace260cc9`, tree `9490a24d7864405ebcaaad459a46cd71bc929b1e`, built on secondary build host `<secondary-build-host>` and mirrored to `<archive-host>:<build-workspace>`). Zero blocking, HIGH, or MEDIUM defects were found: all three bare-metal AMD/Intel fixes are minimal, sound, and verified on every real bare-metal record, adversarial mutation, verifier fixture, ablation, and registered mutant. Four LOW test-coverage gaps (`F1`-`F4`) surfaced under fresh one-site mutation testing; all four invariants were verified enforced at runtime by the shipped code, so Round 10b is safe to use for AMD `r10-rc5` live verification as shipped.

## 1. Checksums, parity, git hygiene, and patch replay (tier: export / static)

- `<archive-host>:<build-workspace>` (`83908d40eea9113039235e28de92483cd35bdcfa70c2ea8edaff0367945a38fc`, 5 entries) verified 5/5 OK via `sha256sum -c` on `<archive-host>` (`boot_id` `4dbd51d9-8c1c-46a5-88a0-5e36cbfc7725`) and matched `<secondary-build-host>:<build-workspace>` (`boot_id` `e8ad5338-df7d-4ce8-b79d-67546ebeb636`) byte for byte (5/5 OK).
- `<secondary-build-host>:<build-workspace>`: branch `allgpu/harness`, base `base-4c5905a8` (`851188d1e9454320894e97b1fed33ba6eee7f36e`), HEAD `e62405dfa4cf34672c40e0d5612f36eace260cc9`, tree `9490a24d7864405ebcaaad459a46cd71bc929b1e`, `dirty=0`, 3 commits (`d47bb916`, `1a50c66f`, `e62405df`), single author `faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>`, 0 `Signed-off-by`, 3/3 `Co-authored-by: sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com>`.
- `patches/allgpu-harness-r10b.diff` matched `git diff base-4c5905a8..HEAD` byte for byte (`DIFF_EXACT=EQUAL`). Privacy regex scan across `patches/` found 0 hits. `lend-qa-r10b.tar` has 126 entries (vs 125 in `lend-qa-4c5905a8.tar`), 0 `.git` entries, and 0 `__pycache__`/`.pyc` entries.
- Clean `git am` of `patches/0001..0003.patch` onto freshly unpacked `lend-qa-4c5905a8.tar` (verified SHA-256 `e9ef16e9595f21f6b8ad3dea0b914d485eaee10601433b87c52874202fe4462c` against `<archive-host>:<build-workspace>`) exited 0 and produced tree `9490a24d7864405ebcaaad459a46cd71bc929b1e`, matching unpacked `lend-qa-r10b.tar` with 0 lines of `diff -ruN --exclude=.git`. Negative controls: raw base tree `81d2072c...` (`DIFFERS`) and 2-patch replay `0001..0002` tree `4a966b5f...` (`DIFFERS`).
- Extracted real `r10-rc5` RPM units directly from `<archive-host>:<build-workspace>` (`qubes-virtgpu-dom0-0^20261215.1100-1.r10rc5.virtgpulab1.fc41.x86_64.rpm` `29bdfdbc...`, `qubes-video-host-0^20261215.0800-1.r10rc4.virtgpulab1.fc41.x86_64.rpm` `64e012ec...`) and verified `xen-vhost-frontend@.service` carries `qubes-video-host@%i.service` in both `After=` and `PropagatesStopTo=`, `qubes-video-host@.service` carries `After=qubes-virtgpu-xenstore@%i.service`, and `qubes-virtgpu-host@.service`, `qubes-virtgpu-xenstore@.service`, and `qubes-virtgpu-observer.service` add no other unit edges.

## 2. Real bare-metal records and real S07.tar mutations (tier: archived bare-metal Qubes R4.3.2 evidence)

All five archives and both `S11*-redacted.tar` archives matched `<archive-host>` SHA-256 byte for byte before verification with unpacked `lend-qa-4c5905a8.tar` (base) and unpacked `lend-qa-r10b.tar` (r10b).

| Record | SHA-256 | Base `4c5905a8` | Round 10b (`lend-qa-r10b.tar`) |
|---|---|---|---|
| `live-r10-20261215T1025Z-S07.tar` (AMD, 8 `kcompactd0` pre-sweep) | `31b2e964...` | `VERDICT S07 FAIL failed=sweep-bound` (23/24) | `VERDICT S07 PASS failed=-` (24/24; sweep span `38.057 ms`, cb sum `38.091 ms`, `262144/262144` refs) |
| `live-r10-20261215T1025Z-S07-r2.tar` (AMD, 140 `kcompactd0` pre-sweep) | `a041774f...` | `VERDICT S07 FAIL failed=sweep-bound` (23/24) | `VERDICT S07 PASS failed=-` (24/24; sweep span `40.638 ms`, cb sum `41.067 ms`, `262144/262144` refs) |
| `intel-live-20261215-evidence.tar.gz` `S11` (Intel Gen9.5 `r10-rc5`, no `qubes-video-host`) | `8da27461...` | `VERDICT S11 FAIL failed=frontend-binding` | `VERDICT S11 PASS failed=-` |
| `live-r10-20261215T1025Z-S11.tar` + `*-S11-redacted.tar` (`f520f3aa...`, with `90-lab-rustlog.conf`) | `545aea7c...` | `VERDICT S11 FAIL` (`frontend-binding`) | Recombined: `VERDICT S11 FAIL failed=frontend-binding`; standalone: `FAIL` incl. `frontend-binding` (missing `inet-init.stdout`) |
| `live-r10-20261215T1025Z-S11-no-rustlog.tar` + `*-redacted.tar` (`0dcac5f3...`, legacy r8, 0 drop-ins) | `9b4de303...` | `VERDICT S11 FAIL` (`other-keeps-rendering`) | Recombined: `VERDICT S11 FAIL failed=other-keeps-rendering` (`frontend-binding` PASS); standalone: `FAIL` incl. `other-keeps-rendering` |

Independent mutations applied directly to the real 48 MB `sweep/` of `live-r10-20261215T1025Z-S07.tar` and evaluated through `lendqa.cases.s07` `sweep-bound` (keeping `ftrace.complete()` and `trace_gaps()` clean so each mutation hit its exact intended clause):

| Mutation on real `S07.tar` `sweep/` | Result | Observed `sweep-bound` detail |
|---|---|---|
| Unmodified control | PASS | `sweep span 38057000 ns, cb sum 38091000 ns`, `total put 262144 of 262144` |
| Drop 1 `REF_PUT` in fresh chunk `w18 epoch 9` (`256 -> 255`) | FAIL (refused) | `not every fresh frame put ['w18 epoch 9']`, `total put 262143 of 262144` |
| Add 1-GFN gap in `w18 epoch 9` (`nr=255`, `last_gfn-1`, `put=255`, matching Linux `nr=255`) | FAIL (refused) | `gaps at ['0x1000ff']`, `total put 262143 of 262144` |
| Stretch sweep callback > 5 s (`+6 s`, stats `now ts` `+7 s`) | FAIL (refused) | `sweep span 6038057000 ns, cb sum 6038091000 ns` |
| Stretch pre-sweep `kcompactd0` callback > 10 ms (`+15 ms`) | FAIL (refused) | `8 pre-sweep within 10000000 ns: False` |
| Set `outside > 0` (hide `LEAF_CLEAR` on `w18 epoch 9` while leaving `REF_PUT`) | FAIL (refused) | `256 frames put by epochs that did not clear` |
| Short `LEAF_CLEAR` (`last_gfn - 1` on `w18 epoch 9`) | FAIL (refused) | `not cleared to their end ['w18 epoch 9']` |
| Double-put on overlapping chunk `w18 epoch 962` (`count + 1`) | FAIL (refused) | `double-put overlaps ['w18 epoch 962']`, `total put 262145 of 262144` |
| Prepend failed `OPEN result=error` 6 s before real `OPEN result=ok` | PASS | `sweep_t0` unaffected by failed `OPEN` |

## 3. Adversarial `S11` checks (tier: synthetic / real-record mutation on `<secondary-build-host>`)

Every adversarial check was executed against unpacked `lend-qa-r10b.tar` via `lendqa.ablate.judge_in_place("S11", ...)` (0 crashes, 0 bypasses):

- AMD `amdgpu-trace` checks on `S11/r10-rc5-amdgpu-trace` (unmodified control PASS): wrong `tgid`, unnamed `tgid` `(-------)`, submission before `cmd.t0` (stats-consistent -> `0 amdgpu_cs_ioctl submissions`), submission inside `[cmd.t0, cmd.t1]` before `killed.t1` (stats-consistent -> `0 amdgpu_cs_ioctl submissions`), submission after `cmd.t1` before `end` mark (stats-consistent -> `0 amdgpu_cs_ioctl submissions`), `CPU:0 [LOST 3 EVENTS]` marker, `overrun: 1` in stats, wrong clocks (`local`, `global`, `boot`), missing `begin` mark, missing `end` mark, late `begin` mark, early `end` mark, 0 submissions between valid marks (stats-consistent -> `0 amdgpu_cs_ioctl submissions`), malformed `amdgpu_cs_ioctl` fields, deleting `amdgpu-trace.txt` alone or deleting all three `amdgpu-trace*` files while leaving `server-pid` with forged `server-log` (no fallback to `server-log`), and early `server-pid` read before `cmd.t1` -> all 21 cases REFUSED (`other-keeps-rendering` FAIL).
- `r10-rc5` `qubes-video-host@%i.service` and drop-in checks, run on both `S11/r10-rc5-amdgpu-trace` and the real bare-metal `intel-live` `S11` record (both controls PASS, plus real `intel-live` with `filter Before=qubes-video-host@10.service` PASS): one-sided `After=` only, one-sided `PropagatesStopTo=` only, `Requires=`, `Wants=`, and `BindsTo=` with `qubes-video-host`, unrelated `evil.service` in frontend `After=`+`PropagatesStopTo=` or filter `Before=`, `rc3` frontend with `filter Before=qubes-video-host`, wrong XID (`qubes-video-host@999.service`), `qubes-video-host` on `renderer`, `qubes-video-host` in `filter` `After=`/`Requires=`/`PropagatesStopTo=`, `/run` drop-in on `renderer` (`90-lab-rustlog.conf`) or `frontend`, and `/etc` drop-in on `observer` -> all 29 cases REFUSED (`frontend-binding` FAIL).

## 4. Automated suites, registered mutants, and fresh one-site mutants (tier: unit / container / synthetic on `<secondary-build-host>`)

- `./check unit` on host Python 3.12.3 and inside Fedora 41 `localhost/rcca-f41:latest` (with `LEND_QA_PROJECT=.../project-ref/project-ref` and `fixtures-work`): 406/408 PASS identically in both environments. The 2 failures are confirmed environment/fixture misses unrelated to Round 10b (`test_xwd_of_an_xwud_window_equals_the_source` needs `xwud`; `test_intel_software_control_reads_no_server_log` needs Round 6 `fixtures/positive/S03/intel-synthetic` from unreachable `<cloud-account-cred>`).
- `./check verifier --all-cases --negative-fixtures` (with `LEND_QA_PROJECT`): `PASS ORACLES` (`rc=0`, 865 fixtures S01-S12).
- `./check ablate`: 3/3 `ABLATE PASS` (`S07/kcompactd-pre-sweep`, `S11/r10-observer-unblocked`, `S11/r10-rc5-amdgpu-trace`).
- `tests/mutants.json`: 1,508 lines, 1,506/1,506 unique anchors (`BAD_ANCHORS=0`).
- `./check mutants --all-cases --only` across all 22 runnable new and re-anchored mutants (17 new + 5 re-anchored): 22/22 `MUTANTS PASS`, every mutant killed by its named fixture or unit test (verified in log, not relying on the 2 pre-existing unit misses). The 3 remaining re-anchored Round 6 Intel mutants (`allgpu-i915-marks`, `allgpu-s11-request-pid`, `allgpu-s11-pid-after-client`) have unique anchors (`count == 1`) and could not run without the Round 6 Intel fixtures on unreachable `<cloud-account-cred>`.
- Eight fresh one-site mutants on changed Round 10b lines (each `1 file changed, 1 insertion(+), 1 deletion(-)`, tested against `./check verifier --case S07|S11 --negative-fixtures` and targeted unit tests `test_r10b`, `test_s11`, `test_vendor.AmdgpuTraceTests`, `test_vendor.I915WindowTests`, `test_collectors.S11*` with a green unmodified control):
  - `fresh-m1-s07-double-put-unchecked` (`lendqa/cases/s07.py`: `if put > fresh:` -> `if False:`): KILLED by `negative S07-sweep-chunks-overlap`.
  - `fresh-m3-s07-reverse-epoch-order` (`lendqa/cases/s07.py`: `sorted(..., reverse=True)`): KILLED by `positive S07/kcompactd-pre-sweep` and `test_failed_open_before_ok_open_does_not_shift_sweep_t0`.
  - `fresh-m6-ftrace-amdgpu-pid-not-tgid` (`lendqa/ftrace.py`: `int(m["pid"])` instead of `tgid`): KILLED by `negative S11-amdgpu-trace-wrong-tgid`, `test_amdgpu_marks_bracket_window_as_printed`, and `test_amdgpu_submissions_reads_marks_and_processes`.
  - `fresh-m8-s11-rc5-video-on-renderer` (`lendqa/cases/s11.py`: `kind in ("frontend", "renderer")`): KILLED by `positive S11/r10-rc5-amdgpu-trace`.
  - Four survived the Round 10b suite (`F1`-`F4` below); every one of the four invariants was confirmed enforced at runtime by the shipped code.

## 5. Findings (4 LOW, 0 MEDIUM, 0 HIGH)

1. F1 (LOW, test-coverage gap, `lendqa/desktop.py:162`): Mutating `return [s for s in subs if lo <= s[0] <= hi]` to `return list(subs)` (`fresh-m4-desktop-amdgpu-no-window-filter`) survived both `S11` negative fixtures and `AmdgpuTraceTests`. `s11.py:977` enforces the lower bound `ns >= max(killed.t1, cmd.t0)` independently, but relies solely on `desktop.amdgpu_submissions()` for the upper bound `s[0] <= hi` (`cmd.t1`). Runtime enforcement is confirmed (`m4_runtime_sub_after_cmd_t1` -> FAIL `other-keeps-rendering`, `0 amdgpu_cs_ioctl submissions`), so shipped code is sound; add an out-of-window submission check to `test_amdgpu_marks_bracket_window_as_printed` (mirroring `test_i915_requests_at_the_window_ends_as_tracefs_prints_them`).
2. F2 (LOW, test-coverage gap, `lendqa/cases/s11.py:975`): Mutating `pid = desktop.server_pid(data, prefix, (cmd.t1, 2 ** 63))` in the `elif amd_trace:` branch to `(0, 2 ** 63)` (`fresh-m5-s11-amdgpu-pid-read-early`) survived `S11` negative fixtures and unit tests. Runtime enforcement is confirmed (`A11_early_server_pid` -> FAIL `other-keeps-rendering`); add an AMD counterpart to `S11-intel-pid-read-during-client`.
3. F3 (LOW, test-coverage gap, `lendqa/cases/s11.py:370`): Mutating `extra_allow = optional if prop == "Before" else set()` to `extra_allow = optional` (`fresh-m7-s11-filter-optional-all-props`) survived `S11` negative fixtures and `test_s11.py`. Runtime enforcement is confirmed (`qubes-video-host@12.service` in `filter` `After=`, `Requires=`, or `PropagatesStopTo=` all FAIL `frontend-binding`); add one non-`Before` filter case to `test_s11_r10_rc5_video_host_binding`.
4. F4 (LOW, test-coverage gap, `lendqa/cases/s07.py:418`): Mutating `if not (gfns.start <= lo and lo + nr <= gfns.stop):` to `if False:` (`fresh-m2-s07-out-of-range-unchecked`) survived `S07` negative fixtures and unit tests. Shipped code enforces `in_range = not out_of_range` at runtime; add a unit or negative fixture case if `S07` fixtures are next updated.

Informational notes (not findings):
- In real `S07-r2.tar` (140 `kcompactd0` evictions across 1,024 chunks), 0 evictions landed on a 256-page chunk's final GFN (`lo + 255`); if a future bare-metal run has `kcompactd0` evict `lo + 255` and Xen logs `last_gfn == lo + 254`, `cleared_spans()` will fail closed rather than bypass.
- `lendqa/cases/s11.py:375` formats extra-dependency diagnostics as `which rc3's units do not` even when `rc5_video` is true (cosmetic only; check still fails).

## 6. Cleanup

- Removed `<build-workspace>` on `<secondary-build-host>` (`REVIEW_DIR_EXISTS=NO`, `REVIEW_PROCS=0`, `REVIEW_CONTAINERS=0`) and `<local-scratch>` locally (`exists=False`).
- Re-verified `<secondary-build-host>:<build-workspace>` after cleanup (5/5 OK); never touched `<build-host>`/`<build-host>`/`<build-host>`/`<build-host>` or foreign directories.
- All background monitors and eval cells stopped cleanly.
