<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

# Independent Implementation Review 4: Nouveau DRM Native Context (`nv-kernel` Round 3, `nv-host` Round 3)

Verdict: PASS-WITH-FINDINGS

Round 3 of `nv-kernel` (`linux` `7f20e2ff79`, `linux-737` `0538e7cf7d`, `qubes-linux-kernel` `ed22a4dae1`, optional observer patch `bb6a92d069`) and Round 3 of `nv-host` (`virglrenderer` `2c6794ac`, `qubes-virtgpu-host` `461c65af`, `graphics-virtualization` `97e1915`), tested against accepted `nv-guest` Round 2 (`4bb3a53b5882` / `fa543471da75`), close every `IMPL-REVIEW-3.md` finding (`K3-F1`, `K3-F2`, `H3-F1`, `H3-F2`, and `H3-F3`):
1. `K3-F1` and `K3-F2` hold: in QEMU KUnit, ahead-sequence forgery (`POC_K3_1`) fails `4` expectations on Round 2 (`08e8729b7772`) and passes on Round 3 (`126e97e273fa`), latching `fctx->forged` in `nv84_fence_read()` and killing the channel with `-ENODEV` (`"fence page ahead"`) in `nv84_fence_emit()`. `KP9` emits a `dev_coredumpv()` hang record carrying `CLOCK_MONOTONIC` (`ktime_get_ts64()`) and submitter `TGID` (`task_tgid_nr(current)`) across GSP-RM `"channel error"`, `"job timeout"`, KP8 `"job push failed"` (both sites), `"idle failed"`, and `"fence page ahead"`, and the optional `qubes-virtgpu-launch` patch (`bb6a92d069`) parses the fresh QEMU KUnit dump bytes cleanly (`(1234.00056789, 'process', 4242)`, `190/190` `pytest` pass, `7/7` new checks fail on Round 9). `r3k_m06` is killed by `uvmm_bind_sync_drops_its_reference`, and `nouveau_abi16_ioctl_gpuobj_free()` routes through `nouveau_abi16_chan_idle()` (verified with a live notifier entry across `-ENOMEM` and `-EBUSY`).
2. `H3-F1`, `H3-F2`, and `H3-F3` hold: `nouveau_channel_idle_on_host()` prevents `vring_worker` from calling `drm_timeline_fini()` while `thread_sync` still waits on an unexported job's syncobj fence (`POC_H3_1`); `nouveau_qube.files` bounds retained open `drm_file`s across `drm_closer` and `nouveau-reaper` strictly to `<= 16` (`POC_H3_2`, verified across `40` context create/destroy cycles while `nouveau-reaper` is held: `accepted=16, refused=24, max_open_drm_files=16`); `nouveau_reaper_close_file()` folds pending per-channel frees into `reap->frees` under `reaper->mutex` before queueing `reap->close` (`r3h_m06` killed); and `I1` passes `23/23` checks (`oracle=0`, `sanitizer=0`) against accepted `nv-guest` Round 2 (`4bb3a53b5882`), including `VK_EXT_map_memory_placed` over `PROT_NONE` and remap after `VK_MEMORY_UNMAP_RESERVE_BIT_EXT` (failing as expected with `r=-5` on `nv-guest` Round 1 `43aade585b`).

Three non-blocking findings (`1` `MEDIUM` blame-completeness edge case within the already-disclosed non-privileged GPFIFO hardware limit `Risk K8`, and `2` `LOW` unit-test-coverage survivors out of `6` new independent one-site mutants where the product code itself is right) are recorded below for follow-up when NVIDIA hardware or observer integration lands.

## Scope, environment, and read-only verification

All builds, QEMU KUnit runs, `virglrenderer` ASan/UBSan and TSan runs, Rust server tests, `I1` integration runs, independent one-site mutant runs, and PoCs executed on isolated read-only copies under `<build-workspace>` at `nice -n 19` with at most `4` workers (`--cpus=4`, `--jobs=4`, `NINJAFLAGS=-j4`, `CARGO_BUILD_JOBS=4`) on:
- `<build-host>` (`host_sha=a6b5214b1b00`, `boot_id=5e6384ad-944f-4e81-9cb6-f6743021a317`, `loadavg 0.00..0.92 <= 48`, `216.3 GB` free), and
- `<build-host>` (`host_sha=7dd83d0c8a0d`, `boot_id=eabbd401-4f94-406b-8682-6afc77350be9`, `loadavg 4.41..21.58 <= 96`, `273.5 GB` free).

Zero bytes were written to `<build-host>` or `<build-host>`, and zero files in `nv-kernel`, `nv-host`, `nv-guest`, or `gpuhang` were modified on any host. Pre- and post-review SHA-256 manifests covering every repository `HEAD`, `HEAD^{tree}`, `git status --porcelain`, and exported patch SHA-256 matched byte for byte across all four hosts:
- `<build-host>` (`host_sha=a824ba87fbd0`, `boot_id=b09c74d7-8e85-44e6-8f77-eae7f8c6831a`, `80` entries): `5b444e2cb5da4a770325a939e5e6ca4420f243dda2b7c59481e55b6876c073f6`
- `<build-host>` (`1` entry): `1fc023b9739e62d5473d723fed4d5f6e6a4c36011be3fed56fc8c404dc7aee96`
- `<build-host>` (`20` entries): `0c348608ec19474d209bcdcee7848eff08c9dd221497bf036cd8b1931804dbe0`
- `<build-host>` (`21` entries): `200116a34dc153aedf54f7b0826facd4e8b75366dff07626ca6c1dfb3af8e7d0`

Nothing ran on NVIDIA hardware (`tier: TK, T0, unit, build, script`).

| Artifact / Lane | Repository & branch | Base -> Head (`commits`) | Exported `git am` tree check |
|---|---|---|---|
| `nv-kernel` | `linux` (`allgpu/nv-kernel`) | `e1a93c1918..7f20e2ff79` (`11`) | `PASS` (`tree=126e97e273fa`, `11` patches) |
| `nv-kernel` (R4.3) | `linux-737` (`allgpu/nv-kernel`) | `3f96775568..0538e7cf7d` (`11`) | `PASS` (`tree=1c4709b36b1b`, `11` patches) |
| `nv-kernel` | `qubes-linux-kernel` (`allgpu/nv-kernel`) | `44b9a3c532..ed22a4dae1` (`1`) | `PASS` (`0111..0121`, `kernel.spec.in`, `series.conf`) |
| `nv-kernel` (opt.) | `observer/units` (`allgpu/nv-kernel-observer`) | `def3c263..bb6a92d069` (`1`) | `PASS` (`tree=71ecb384c390`, `1` patch) |
| `nv-kernel` | `graphics-virtualization` (`allgpu/nv-kernel`) | `0d40d34..e6dd36f67f` (`3`) | `PASS` (`tree=16b5a254cb0d`, unchanged) |
| `nv-host` | `virglrenderer` (`allgpu/nv-host`) | `baafcb51..2c6794ac` (`9`) | `PASS` (`tree=08b7fd93472e`, `9` patches) |
| `nv-host` | `qubes-virtgpu-host` (`allgpu/nv-host`) | `b29b5d46..461c65af` (`3`) | `PASS` (`tree=cea139bd6c7f`, `3` patches) |
| `nv-host` | `graphics-virtualization` (`allgpu/nv-host`) | `0d40d34..97e1915d` (`6`) | `PASS` (`tree=60a72cd9c159`, `6` patches) |
| `nv-guest` (accepted) | `mesa` (`allgpu/nv-guest`) | `dbfb907dbf0d..4bb3a53b5882` (`13`) | `PASS` (`tree=d1513bd6c94c`, `nouveau_proto.h` `f8eb0b96...`) |

## Summary of findings

| ID | Severity | Lane | Location | Summary |
|---|---|---|---|---|
| `K4-F1` | MEDIUM | `nv-kernel` | `drivers/gpu/drm/nouveau/nouveau_chan.c:91-100, 111, 224-228`; `nouveau_exec.c:196, 393`; `nouveau_abi16.c:195, 205-210, 234` | Unsubmitted channel `c0` has `c0->tgid == 0` while sharing `cli->uvmm`, and `nouveau_channel_kill(..., NULL)` sets `chan->killed = 1` with `dump.reason == NULL` while `nouveau_channel_killed()` and `nouveau_exec_job_timeout()` check `if (!atomic_read(&chan->killed))`, letting a failed idle/ahead check on `c0` (or a racing `NULL` kill) emit only a `tgid: 0` dump and suppress sibling `c1`'s submitter-`TGID` dump (`POC_K4_1`). |
| `K4-F2` | LOW | `nv-kernel` | `drivers/gpu/drm/nouveau/nouveau_exec.c:393`; `tests/nouveau_exec_test.c:206-234` | `1` of `3` new independent `nv-kernel` Round 3 one-site mutants survives (`r4k_m01_exec_records_tid_not_tgid`: `task_tgid_nr(current)` -> `task_pid_nr(current)` passes `84/84` KUnit tests because the KUnit `kthread` has `pid == tgid`). |
| `H4-F1` | LOW | `nv-host` | `src/drm/nouveau/nouveau_renderer.c:536`; `tests/nouveau/test_nouveau_teardown.c:66-70, 424-426` | `1` of `3` new independent `nv-host` Round 3 one-site mutants survives (`r4h_m02_create_skips_reaper_collect`: removing `nouveau_reaper_collect()` in `nouveau_renderer_create()` passes `11/11` suites because `test_nouveau_teardown` calls `nt_settle()` before `nt_ctx_try_create()`). |

---

## Findings

### K4-F1 [MEDIUM]: Unsubmitted sibling channel `tgid == 0` and `!atomic_read(&chan->killed)` guards in `nouveau_channel_killed()` / `nouveau_exec_job_timeout()` allow a `NULL`-reason kill to suppress the submitter-`TGID` `dev_coredumpv()` record (`POC_K4_1`)

Location:
- `nv-kernel` (`linux` `7f20e2ff79` and `linux-737` `0538e7cf7d`):
  - `drivers/gpu/drm/nouveau/nouveau_chan.c:91-100, 111, 224-228`
  - `drivers/gpu/drm/nouveau/nouveau_exec.c:196, 393`
  - `drivers/gpu/drm/nouveau/nouveau_abi16.c:195, 205-210, 234`

Scenario:
`KP9` records a channel's submitter `TGID` only in `nouveau_exec_ioctl_exec()` (`WRITE_ONCE(chan->tgid, task_tgid_nr(current))` at `nouveau_exec.c:393`), leaving `chan->tgid == 0` on any user channel allocated via `DRM_IOCTL_NOUVEAU_CHANNEL_ALLOC` that has not yet called `DRM_IOCTL_NOUVEAU_EXEC`, even though all channels on the `drm_file` share one `cli->uvmm` where `c0`'s fence page (`fctx->bo`, `NOUVEAU_VA_USER_END + 0x11000`) is mapped read-write. At the same time, `nouveau_channel_killed()` (`nouveau_chan.c:111`) and `nouveau_exec_job_timeout()` (`nouveau_exec.c:196`) guard `nouveau_channel_kill(chan, reason)` with `if (unlikely(!atomic_read(&chan->killed)))`, whereas `nouveau_abi16_chan_idle()` (`nouveau_abi16.c:195, 208`) and `nouveau_abi16_chan_fini()` (`:234`) call `nouveau_channel_kill(..., NULL)`, setting `chan->killed = 1` while leaving `chan->dump.reason == NULL`.

When a guest context allocates `c0` (no `EXEC`, `c0->tgid == 0`) and `c1` (`EXEC` with `c1->tgid == MainPID`), writes an ahead sequence to `c0`'s fence page from `c1`'s hanging pushbuffer, and frees `c0`:
1. `DRM_IOCTL_NOUVEAU_CHANNEL_FREE` on `c0` hits `nv84_fence_emit()` -> `nouveau_channel_kill(c0, "fence page ahead")`, emitting a `dev_coredumpv()` record with `tgid: 0` (which `parse_nouveau_dump()` maps to `(when, None, None)` -> `no task`, blaming nobody and occupying the device's single unread `devcoredump` slot until freed).
2. `nouveau_abi16_chan_idle()` (`case -ENODEV:`) then kills sibling `c1` via `nouveau_channel_kill(c1, NULL)`, setting `c1->killed = 1` with `c1->dump.reason == NULL`.
3. When `c1`'s 10 s `nouveau_exec_job_timeout()` or GSP-RM's `nouveau_channel_killed()` fires for the hang on `c1`, `!atomic_read(&c1->killed)` is false, so `c1` emits zero `dev_coredumpv()` records. (A single-channel `NULL` kill on `PF_EXITING` or `-EINTR` right before GSP-RM's `nouveau_channel_killed()` arrives before `nvif_event_dtor()` drops `"channel error"` the same way.)

Impact and why this does not block `PASS-WITH-FINDINGS`:
This cannot frame another qube (`BLAME-DESIGN.md` v3.1 `T2` holds; `tgid: 0` maps to no run and increments `gpu-hang-alarm` after three unmapped dumps), cannot block `vring_worker` or extend process exit (`T3` holds), and for an intentionally evasive guest is strictly narrower than single-channel exact-sequence forgery (`Risk K8`, already documented as a hardware limit of non-privileged NVIDIA GPFIFO channels). It matters primarily for blame completeness when multi-channel apps or teardown signals coincide with a real hang.

Evidence (`<build-host>:<build-workspace>`, tier `TK` QEMU KUnit on `126e97e273fa`):
```text
[00:42:31] [PASSED] poc_k4_1_gsp_event_after_null_kill_drops_dump
[00:42:31] [PASSED] poc_k4_1_real_ioctl_sibling_suppresses_tgid_dump
[00:42:32] Testing complete. Ran 86 tests: passed: 86
# poc_k4_1_gsp_event_after_null_kill_drops_dump: POC_K4_1 dumps=1 c1_reason=NULL only_dump_tgid=0
```

Fix:
Initialize `chan->tgid = task_tgid_nr(current)` for client channels (`cli != &cli->drm->client`) in `nouveau_channel_prep()` (keeping the update in `nouveau_exec_ioctl_exec()`), and drop `if (unlikely(!atomic_read(&chan->killed)))` in `nouveau_channel_killed()` and `nouveau_exec_job_timeout()` so `!cmpxchg(&chan->dump.reason, NULL, reason)` inside `nouveau_channel_kill()` records the first real fault reason even after an earlier `NULL`-reason teardown mark.

---

### K4-F2 [LOW]: `1` of `3` new independent `nv-kernel` Round 3 one-site mutants survives (`r4k_m01_exec_records_tid_not_tgid`)

Location:
- `drivers/gpu/drm/nouveau/nouveau_exec.c:393` and `drivers/gpu/drm/nouveau/tests/nouveau_exec_test.c:206-234`

Scenario and evidence (`<build-host>:<build-workspace>`, tier `TK` QEMU KUnit):
Mutating `WRITE_ONCE(chan->tgid, task_tgid_nr(current));` to `WRITE_ONCE(chan->tgid, task_pid_nr(current));` (`+1/-1`, `nouveau_exec.o` SHA-256 `69220bdf20416647 != 72b3d64a3eee65ed`, `rebuilt=True`) passes all `84/84` KUnit tests because `nouveau_exec_ioctl_records_submitter` runs on the single-threaded KUnit `kthread` where `current->pid == current->tgid`. In production `qubes-virtgpu-host`, `DRM_IOCTL_NOUVEAU_EXEC` runs on `vring_worker` (`pid != tgid`), while `qubes-virtgpu-observer` matches `parse_nouveau_dump()`'s `"process"` key exclusively against `run["main_pid"]`. The product code (`task_tgid_nr(current)`) is right; only a test case distinguishing `tgid` from thread `pid` is missing.

---

### H4-F1 [LOW]: `1` of `3` new independent `nv-host` Round 3 one-site mutants survives (`r4h_m02_create_skips_reaper_collect`)

Location:
- `src/drm/nouveau/nouveau_renderer.c:536` and `tests/nouveau/test_nouveau_teardown.c:66-70, 424-426`

Scenario and evidence (`<build-host>:<build-workspace>`, tier `T0` ASan+UBSan across all `11` suites):
Mutating `nouveau_reaper_collect();` at the top of `nouveau_renderer_create()` (`nouveau_renderer.c:536`) to `(void)0;` (`+1/-1`, `libvirglrenderer.so.1.11.0` SHA-256 `5810d76a90fe622c != 642618a075494643`, `rebuilt=True`) passes all `11/11` `virglrenderer` test suites. In `test_nouveau_teardown.c`, both `lifecycle()` and `closing_files_count_against_the_context_cap()` call `nt_settle()` (which calls `nouveau_reaper_collect()`) before calling `nt_ctx_try_create()`. In production, once all `16` contexts of a qube have been destroyed (`0` live contexts remain, so no per-context command or `nouveau_qube_poll()` can run), `nouveau_renderer_create()` is the sole entry point that drains `reaper->done` to decrement `nouveau_qube.files`. The product code is right; `closing_files_count_against_the_context_cap()` need only wait on the reaper thread without calling `nouveau_reaper_collect()` before testing `nt_ctx_try_create(&t) == 0`.

---

## Notes (outside items 1-5)

1. `qa/nouveau-host/README.md:62` (`graphics-virtualization` `97e1915`) describes the new `VK_EXT_map_memory_placed` checks mid-paragraph while retaining the stale closing clause `"and the placed mapping of VK_EXT_map_memory_placed is not checked"`, and `qa/nouveau-host/i1/run-i1.sh:27` copies `$OLD` to `$OUT/nouveau_standin_old.c` without copying a matching Round 1 `nouveau_standin.h` unless the caller pre-populates `$OUT/nouveau_standin.h` as `r3/i1-run-r3.sh` does.
2. On `<build-host>`, `<build-workspace>` working-tree `HEAD` remains checked out at Round 1 (`43aade585bba`), while `r3/i1-mesa-r3.sh` and `r3/i1-run-r3.sh` archive and build accepted Round 2 (`4bb3a53b5882`) on `<build-host>` (`i1/mesa-build-4bb3a53b5882`) to preserve `<build-host>` disk.
3. As disclosed in `nv-host/REVIEW-REQUEST.md` Claim 2, when `16` destroyed contexts wait in `nouveau-reaper` (`renderer.contexts < 16`, `nouveau_qube.files == 16`), a refused 17th `drm_renderer_create()` transiently opens a bare render-node fd in `drm_renderer.c:313` and closes it immediately in `nouveau_renderer_create()` (`fail:`) before `DRM_IOCTL_NOUVEAU_VM_INIT` or `CHANNEL_ALLOC` runs. Retained open `drm_file`s stay strictly `<= 16` after every call.

---

## Independent 6 new one-site mutants and verification summary

All `6` new independent one-site (`+1/-1`) mutants sit strictly on product lines added or modified in Round 3 (`3` in `nv-kernel`, `3` in `nv-host`), are disjoint from the lanes' own mutant tables (`31+47` in `nv-kernel`, `56+3+7` in `nv-host`), and were verified for `+1/-1` diffstat and rebuilt object/library SHA-256 inequality against clean Round 3:

| Mutant ID | Lane & file:line | One-site mutation (`+1/-1`) | Rebuilt SHA-256 (`clean -> mut`) | Outcome |
|---|---|---|---|---|
| `r4k_m01_exec_records_tid_not_tgid` | `nv-kernel` `nouveau_exec.c:393` | `task_tgid_nr(current)` -> `task_pid_nr(current)` | `72b3d64a.. -> 69220bdf..` (`True`) | `SURVIVED` (`84/84` pass; see `K4-F2`) |
| `r4k_m02_fence_emit_ahead_off_by_one` | `nv-kernel` `nv84_fence.c:80` | `(s32)(seq - (fence->base.seqno - 1)) > 0` -> `> 1` | `d2be7535.. -> bf8fb424..` (`True`) | `KILLED` (`nv84_fence_emit_kills_after_page_ahead`) |
| `r4k_m03_fence_read_ahead_off_by_one` | `nv-kernel` `nv84_fence.c:120` | `(s32)(seq - READ_ONCE(fctx->base.sequence)) > 0` -> `> 1` | `d2be7535.. -> 374b565f..` (`True`) | `KILLED` (`4` `nouveau_nv84_fence` tests incl. `..._fails_channel_free`) |
| `r4h_m01_create_files_cap_off_by_one` | `nv-host` `nouveau_renderer.c:537` | `nouveau_qube.files >= DRM_RENDERER_MAX_CONTEXTS` -> `>` | `642618a0.. -> 02cacf08..` (`True`) | `KILLED` (`teardown`: `closing_files_count_against_the_context_cap`) |
| `r4h_m02_create_skips_reaper_collect` | `nv-host` `nouveau_renderer.c:536` | `nouveau_reaper_collect();` -> `(void)0;` | `642618a0.. -> 5810d76a..` (`True`) | `SURVIVED` (`11/11` suites pass; see `H4-F1`) |
| `r4h_m03_idle_on_host_jobs_off_by_one` | `nv-host` `nouveau_channel.c:558` | `chan->timeline.jobs)` -> `chan->timeline.jobs - 1)` | `642618a0.. -> b5b944ae..` (`True`) | `KILLED` (`ccmd` `1` fail + `teardown` `5` fails incl. `POC_H3_1`) |

| Check | Host & environment (`nice -n 19`, `<= 4` workers) | Result | Tier |
|---|---|---|---|
| Exported `SHA256SUMS`, `git am`, commit hygiene, `nouveau_proto.h` | `23` kernel + `18` host patches; `45` commits across `8` branches; `3` `nouveau_proto.h` copies (`<build-host>`, `<build-host>`, `<build-host>`) | `41/41` `SHA256SUMS` & `git am` trees match `100%`; `45/45` author & `Co-authored-by` valid, `0` `Signed-off-by`; `3/3` `nouveau_proto.h` `f8eb0b96...` (`5,085` B) | git / header |
| `K3-F1`: QEMU KUnit baselines + `POC_K3_1` fail-before / pass-after | `linux` `126e97e273fa`, `linux-737` `1c4709b36b1b`, SMP=4, Round 2 `08e8729b7772` (`<build-host>`) | `84/84` pass on master, `7.3.7`, and SMP=4; `POC_K3_1` fails `4` expectations on Round 2 and passes `12/12` on Round 3 | `TK` QEMU |
| `K3-F1`: `dev_coredumpv()` hang record + optional observer patch | fresh QEMU KUnit `test.log` dump bytes + `bb6a92d069` in `localhost/gpuhang-py:latest` (`<build-host>`) | Round 9 `183` pass; `7/7` new nouveau tests fail on Round 9; patched `190/190` pass, `pylint` `9.93/10`; fresh `97`-byte kernel dump parses to `(1234.00056789, 'process', 4242)` | `TK` + `pytest` |
| `K3-F2`: `r3k_m06` mutant + `GPUOBJ_FREE` real-notifier check | `nouveau_uvmm.c` `+1/-1` mutant + `rev4_gpuobj_free_real_notifier_enomem_and_ebusy` (`<build-host>`) | `r3k_m06` `KILLED` (`uvmm_bind_sync_drops_its_reference`); `GPUOBJ_FREE` keeps notifier on `-ENOMEM` and kills channels + frees notifier on `-EBUSY` (`19/19` pass) | `TK` QEMU |
| `H3-F1` & `H3-F2`: `virglrenderer` ASan, TSan, Round 2 fail-before, `POC_H3_2`, `r3h_m06` | isolated `2c6794ac` vs `9068a7cb` (`<build-host>`) | ASan `11/11` pass (`oracle=0`), TSan `5/5` pass (`0` races); Round 2 fails all `4` new teardown checks (`53/57`); `40`-cycle `POC_H3_2_R3` keeps `max_open_drm_files=16` (`accepted=16, refused=24`); `r3h_m06` `KILLED` | `T0` stand-in |
| `nv-host` `qubes-virtgpu-host` Rust + `U11` | isolated `461c65af` `srv-inner.sh` (`<build-host>`) | `128` Rust tests pass (`0` failed), `U11` `3/3` stand-in tests `rc=0` | unit / `T0` |
| `H3-F3`: `I1` loopback against `nv-guest` Round 2 (`4bb3a53b5882`) vs Round 1 (`43aade585b`) | isolated `2c6794ac` `i1-server` + `97e1915` `i1-client` (`<build-host>`) | Round 2 passes `23/23` (`oracle=0, sanitizer=0, I1_STANDIN=0`, incl. `VK_EXT_map_memory_placed` over `PROT_NONE` + remap); Round 1 fails placed map (`r=-5`, `21/22`) | `T0` integration |
| Self-tested multi-host privacy scan | `4/4` synthetic positive self-tests; `1,557` lane/review files + `81` commit messages on `<build-host>`, `<build-host>`, `<build-host>`, `<build-host>`, + `43` `RD` files | `0` private/RFC1918 IPs, `0` `ip-N-N-N-N` cloud hostnames, `0` EC2 instance IDs, `0` raw hostnames | privacy |

## Checked and holds

1. `K3-F1` (`POC_K3_1` ahead-sequence forgery and `dev_coredumpv()` hang record):
   - Re-running `poc_k3_1_page_ahead_is_no_completion` in QEMU KUnit on Round 2 (`08e8729b7772`) fails all `4` expectations (`nouveau_fence_done(job) == true`, `channel_free == 0`, `killed_at_del == 0`, `job->base.error == 0`), and passes on Round 3 (`126e97e273fa`), with both `+1` off-by-one ahead-boundary mutants (`r4k_m02`, `r4k_m03`) killed.
   - `nouveau_channel_kill(chan, reason)` (`nouveau_chan.c:89-101`) records `CLOCK_MONOTONIC` (`ktime_get_ts64(&chan->dump.time)`) and `READ_ONCE(chan->tgid)` on the first non-`NULL` fault reason of a client channel (`"channel error"`, `"job timeout"`, `"job push failed"` at both `nouveau_exec_job_run()` sites, `"idle failed"`, and `"fence page ahead"`), emits the record via `vmalloc()` + `dev_coredumpv(chan->cli->drm->dev->dev, ...)`, flushes `chan->dump.work` in `nouveau_channel_del()` after `nvif_event_dtor(&chan->kill)`, selects `WANT_DEV_COREDUMP` in `Kconfig`, and emits nothing for driver-internal channels or `NULL`-reason teardown kills (outside `K4-F1`'s interaction).
   - The optional observer patch (`0001-units-Read-nouveau-s-dumps-of-killed-channels-in-the.patch`, `bb6a92d069`) cleanly parses the kernel's `97`-byte dump from QEMU KUnit (`time: 1234.000567890`, `tgid: 4242`), blames the matching run's `main_pid` within `in_window(run, when)`, maps `tgid: 0` to `no task` without blaming any qube, frees `devcdN/data` immediately, and keeps `pylint` at `9.93/10`.

2. `K3-F2` (`r3k_m06` sync `VM_BIND` reference drop and `GPUOBJ_FREE`):
   - `r3k_m06_uvmm_vm_bind_ok_leaks_kref` (`+1/-1` in `nouveau_uvmm.c`) is killed by `uvmm_bind_sync_drops_its_reference` (`kref_read(&t->job->kref) == 1` after `nouveau_sched_destroy()`).
   - `nouveau_abi16_ioctl_gpuobj_free()` idles via `nouveau_abi16_chan_idle(abi16, chan)`, returns `-ERESTARTSYS` or `-ENOMEM` before freeing any notifier or killing the channel, and on `-EBUSY`/`-ETIMEDOUT`/`-EIO`/`-ENODEV` kills all channels of `abi16` (`"idle failed"`) before freeing the notifier object.

3. `H3-F1` (`POC_H3_1` non-blocking `CHANNEL_FREE` after post-ioctl sync-file export failure):
   - `nouveau_channel_idle_on_host()` gates `nouveau_channel_release()` in `nouveau_channel_free_guest()`, `nouveau_context_reap()`, and `nouveau_qube_reap_drained()` on `!chan->job_count && (!chan->timeline_live || drm_timeline_jobs_ended(&chan->timeline, chan->timeline.jobs))`. `chan->timeline.jobs` is written exclusively on `vring_worker` (`drm_timeline_set_last_fence_fd()`), and `drm_timeline_jobs_ended()` checks `ended_jobs >= jobs` under `timeline->fence_mutex`, so `drm_timeline_fini()` (`thrd_join(timeline->sync_thread)`) never runs on `vring_worker` while `thread_sync` polls an unsignaled fence (`free_leaves_an_unexported_job_to_the_timeline` fails on Round 2 and passes under ASan+UBSan and TSan on Round 3).

4. `H3-F2` (`POC_H3_2` `<= 16` open `drm_file` bound and `r3h_m06` queue purge under `reaper->mutex`):
   - `nouveau_qube.files` increments on successful `nouveau_renderer_create()` and decrements only when `nouveau_reaper_collect()` processes `reap->close` after `nouveau-reaper` has closed `reap->fd` (or after `drm_context_deinit()` closed `dctx->fd` when `reap->fd < 0`). Across `40` context create/channel-alloc/destroy cycles with `nouveau-reaper` held (`POC_H3_2_R3`), `16` contexts are accepted, `24` are refused, `max_open_drm_files` after every call is `16`, and releasing the reaper returns open files, `nouveau_qube.files`, and `nouveau_qube.channels` to `0`.
   - `nouveau_reaper_close_file()` purges queued per-channel frees (`other->fd == reap->fd`, valid because `reap->fd` is still open) into `reap->frees` under `reaper->mutex` before appending `reap->close`, and `nouveau_reaper_main()` splices `reap->frees` to `reaper->done` after `close(reap->fd)` (`destroy_folds_queued_frees_into_the_close` runs `1` `CHANNEL_FREE` ioctl instead of `3` and kills `r3h_m06`).

5. `H3-F3` (`I1` loopback against accepted `nv-guest` Round 2 `4bb3a53b5882` with `VK_EXT_map_memory_placed`):
   - `qa/nouveau-host/i1/i1-client.c` (`97e1915`) requires `VK_EXT_map_memory_placed` with `memoryMapPlaced` and `memoryUnmapReserve`, maps host-visible memory over a `PROT_NONE` `mmap` reservation via `vkMapMemory2KHR`, verifies writes, unmaps with `VK_MEMORY_UNMAP_RESERVE_BIT_EXT` via `vkUnmapMemory2KHR`, and remaps at the same address, passing `23/23` checks (`oracle=0, sanitizer=0`) on `nv-guest` Round 2 (`4bb3a53b5882`) and failing `a placed map over a PROT_NONE reservation` with `r=-5` on Round 1 (`43aade585b`).

6. Privacy, read-only discipline, and clean teardown:
   - Self-tested scans across `<build-host>`, `<build-host>`, `<build-host>`, `<build-host>`, and `<internal-record>,nv-kernel,nv-host,nv-guest}` (including `IMPL-REVIEW-4.md` and `<build-workspace>`) found `0` private IPs, `0` `ip-N-N-N-N` cloud hostnames, `0` EC2 instance IDs, and `0` raw hostnames; all four hosts' pre/post manifests matched byte for byte, and zero containers or VMs were left running.
