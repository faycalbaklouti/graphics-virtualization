<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

# Independent Design Review 3: Nouveau DRM Native Context (`<internal-record>`)

Verdict: PASS-WITH-FINDINGS

`DESIGN-v3.md` resolves the blocking protocol, file-scope, kernel-gate, and teardown defects from `DESIGN-REVIEW-2.md` (`NF1` to `NF7`) and `IMPL-REVIEW.md` (`IF1` to `IF8`), and its four rejected sub-claims are backed by the pinned kernel, `virglrenderer`, and `gpuhang` sources. Six new source-level findings (`R3-F1` to `R3-F6`: three medium, three low) remain in the kernel patches, the guest format-feature check, and the test/server wiring, but none of them changes the frozen wire header (`nouveau_proto.h`), any cross-lane contract, or a single path in the locked `23 + 29 + 20` file scopes, so `nv-host`, `nv-guest`, and `nv-kernel` are cleared to start implementation while applying `R3-F1` to `R3-F6`.

Reviewed document: `<internal-record>` (287,682 bytes, 2,059 lines, SHA-256 `0f2a55b6cd5a9e5673c2e52fac168ce006e6d15fa309110a09cd476b4a442bbc`, byte-identical on `<build-host>`), checked against `DESIGN-REVIEW-2.md`, `IMPL-REVIEW.md`, `ORCH-DECISIONS.md`, `HANDOFF.md` ("Design v3"), `GOAL.md` (`C3` and bar items 1 to 13), `gpuhang` Round 3 (`ad254169`, rebased onto `secnative` Round 4 at `c7d2aae0`), and `gpuhang/REVIEW-3.md`.
Source aliases match `DESIGN-v3.md` section 2: `V` virglrenderer `9dd172116e79`, `M` Mesa `dbfb907dbf0d` (plus Fedora 44 `mesa-26.2.8-1.fc44` in `intel/src/mesa-26.2.8`), `K` Linux `7.3.7`, `L` Linux master `e1a93c191830`, `Q` `qubes-linux-kernel` `44b9a3c532aa`, `G` `graphics-virtualization` `0d40d34`, and `R` `gpuhang` Round 3 (`virglrenderer` `ad254169`, `units` `36cc032`, `server` `9063338`, `qubes-core-admin` `1f4b0f2c`). Short prefixes match `DESIGN-v3.md` (`K:nv/` = `K:drivers/gpu/drm/nouveau/`, `M:ws/` = `M:src/nouveau/winsys/`, `M:nvk/` = `M:src/nouveau/vulkan/`, `M:kmd/` = `M:src/nouveau/vulkan/nvkmd/nouveau/`). Review logs live in `<build-host>:<build-workspace>` (`boot_id` `b09c74d7-8e85-44e6-8f77-eae7f8c6831a`); no lane directory was modified and nothing ran on an NVIDIA GPU.

## Independent re-run of `nv/v3/scripts/verify.sh`

`nv/v3/scripts/verify.sh` was re-run on `<build-host>` inside an isolated read-only mirror (`nv3-review/nv-sandbox/v3/logs/verify-20261213T215937Z.txt`) so `nv/v3/` stayed untouched, alongside the workstation check of `G` references:

| Step | Check | Result |
|---|---|---|
| 0 | Build 16 one-line negative-control copies (`make_negatives.py`) | `rc=0` |
| 1 | `V`, `M`, `K`, `Q` `file:line` references and 23 `nvif/class.h` rows (`check_refs.py` unchanged) + out-of-range control | `903` refs, `23` classes, `0` failures (`rc=0`); control `rc=1` |
| 1b | `G` `file:line` references on workstation (`check_refs.py G=<workstation-path>`) | `39` refs, `0` failures (`rc=0`) |
| 2 | `H`, `L`, `R` `file:line` references (`check_refs_v3.py`, 1-line regex diff from `check_refs.py`) + out-of-range control | `45` refs, `0` failures (`rc=0`); control `rc=1` |
| 3 | Review-2 and implementation-review findings table (`check_findings_v3.py`) + 4 negative controls | `15` of `15` rows, `0` failures (`rc=0`); 4/4 controls `rc=1` |
| 4 | Review-1 findings table (`check_findings_review1.py`) + dropped-row control | `12` rows, `0` failures (`rc=0`); control `rc=1` |
| 5 | Disjointness of `nv-host`, `nv-guest`, `nv-kernel` file scopes (`check_scopes.py`) + overlap control | `23 + 29 + 20` entries across `6` repos, `0` failures (`rc=0`); control `rc=1` |
| 6 | Frozen `nouveau_proto.h` + capset compilation (`gcc -std=c11 -Wall -Wextra -Werror -Wpadded`) + offset mutant | `15` structs, `97` `_Static_assert`s pass (`rc=0`); mutant fails static assert (`rc=1`) |
| 7 | Malformed Set F group/total arithmetic (`check_setf.py`) + wrong-total control | `10` groups, `108` cases, `0` failures (`rc=0`); control `rc=1` |
| 8 | Version-1 design invariants (`check_design.py` unchanged) | `rc=0` |
| 9 | Exact 23-pair `(engine, oclass)` allow-list (`check_classes.py`) + 5 copy-row mutants | `23` of `23` pairs (`rc=0`); 5/5 mutants `rc=1` (old `check_design.py` missed 4 of 5) |
| 10 | Internal section cross-references, 31 stale-phrase patterns, and test definitions (`check_xrefs_v3.py`) + 2 controls | `269` refs, `0` unknown, `0` stale, `42` defined tests (`rc=0`); 2/2 controls `rc=1` |

Final script output: `VERDICT PASS` (`rc=0`). These checks prove document, header-layout, and citation consistency (`tier: design/header verification`), not implementation or GPU behavior.

## Verification of `NF1` to `NF7` and `IF1` to `IF8` resolutions and rejections

| Finding | Status in v3 | Source verification |
|---|---|---|
| `NF1` (HIGH): unchecked and compressed PTE kinds in `VM_BIND` | Resolved, with `R3-F2` / `R3-F3` adjustments | Forwarding uncompressed non-zero PTE kinds from the host while rejecting invalid and GART-compressed kinds in `KP7` (`K:nv/nouveau_uvmm.c:1063-1082`, `K:nv/nvkm/subdev/mmu/vmmgp100.c:468-488`, `vmmgh100.c:240-276`) preserves tiled GART images (`G8`) and stops compressed system-memory PTEs. Apply `R3-F3` (`op->op == OP_MAP` NULL-BO guard and `NVKM_VMM_PAGE_COMP` / 64 KiB page check) and `R3-F2` (drop dead `run_ret`). |
| `NF2` (HIGH): second `read_get` site and `drm->sched_wq` spin | Resolved | Verified against `K:nv/nvif/chan.c:14-19, 36-46, 80-90, 116-159` and `K:nv/nouveau_exec.c:136-157, 186-187`: checking `get > push->hw.max` at both `:125` and `:135` keeps `push->bgn/cur/end` inside `[map, map + hw.max - post_size]` for every concurrent `chan->sema` write while keeping the valid wrap value `get == push->hw.max` (`16384`, where `PUSH_KICK` at `:132` is a safe no-op when `cur == bgn` per `K:nv/include/nvif/push.h:64`). `KP8` kills the channel on wait or fence failure, and `job_error_is_hang` blames any `error < 0 && error != -ECANCELED`. |
| `NF3` (HIGH): missing `nv-guest` Mesa files and broken `vtest` paths | Resolved, with `R3-F5` runner env var | All five Mesa files (`nvk_device_memory.c`, `src/virtio/vtest/vtest_protocol.h`, `nvk_instance.c`, `nvk_physical_device.h`, `src/gallium/targets/dril/meson.build`) are in `nv-guest`'s scope and verified present in both `Mesa 27.0` and Fedora 44 `mesa-26.2.8`. Answering `res_id = 0` on refused vtest-5 blobs matches `M:src/virtio/vdrm/vdrm_vpipe.c:425-448`, and refusing `import_dma_buf` on vtest while scoping `G8` to `T4` avoids `UNREACHABLE` at `vdrm_vpipe.c:378`. Set `VK_DRIVER_FILES` in `T2` `G1` per `R3-F5`. |
| `NF4` (MAJOR): detached-blob handle ABA, cross-context `res_id`, `u64` wrap | Resolved | Verified against `V:src/virglrenderer.c:192-205, 1401-1408` and `V:src/virgl_resource.c:90-112, 239-248`: refusing `virgl_resource_lookup(res_id) != NULL` at the top of `get_blob`, indexing waiting detached-exported records in one process-wide table by `res_id` (releasing any waiting record immediately on `get_blob` reuse), and checking `size > sysmem_limit \|\| sysmem_used > sysmem_limit - size` eliminate all three bugs. |
| `NF5` (MAJOR): 45 s destroy wait vs `gpuhang` timeouts | Resolved | Verified against `R:virglrenderer/src/drm/drm_fence.c:87-96, 216-240`, `R:units/qubes-virtgpu-host@.service:45`, `R:units/qubes-virtgpu-launch:108-111, 370-393`, and `R:qubes-core-admin/qubes/ext/virtio_gpu.py:89`: dropping the custom 45 s loop, setting `exec_inflight_max = 2` (`<= 20 s` legal drain), and waiting via `drm_timeline_fini()` (which breaks immediately on `GUILTY`) fits inside `TimeoutStopSec=30` and `STOP_TIMEOUT=60` unchanged, while `units` `36cc032` blocks on any abnormal exit (`stop-timeout` included). |
| `NF6` (MAJOR): `KP2` word-0 init, `nvc0` GPU sync, `KP6` gate collision | Resolved (rejection of point 2 confirmed; see `R3-F1`) | Writing `fctx->base.sequence` to word 0 of `fctx->bo` fixes wraparound past `2^31`; `NOUVEAU_GETPARAM_VIRTGPU_HARDENING = 0x51554201` returning `0x51554231` plus `NOUVEAU_GETPARAM_GSP_RM = 21 == 1` cannot collide with sequential upstream parameters. Rejecting `NF6.2` as an accepted cost (`K19`, noted in the cover letter) rather than a defect for NVK/`EXEC` holds because guest `EXEC` carries zero wait entries. |
| `NF7` (MINOR): modifier `HOST_TRANSFER`, T0 libdrm hooks, `KP4` `kref`, `vk_sync` | Resolved, with `R3-F4` file correction | T0 stand-in wrapping `drmOpenWithType`/`drmGetVersion`/`drmFreeVersion`, `KP4` dropping its extra `kref` on `err_job_fini`, and mid-split bind failure signaling via NVK's `vk_sync` provider all hold. Move the non-linear modifier `HOST_IMAGE_TRANSFER` check from `nvk_format.c` to `nvk_image.c:111-112` per `R3-F4`. |
| `IF1` (HIGH): no implementation in the three lanes | Confirmed (gate) | By the orchestrator's ruling, implementation starts once Design Review 3 approves v3. |
| `IF2` (HIGH): `done_fence` use-after-free after `KP4` wait | Resolved (rejection of uninterruptible wait confirmed; see `R3-F2`) | v3 accurately notes the UAF is a race (because `uvmm`'s `dma_resv` at `K:nv/nouveau_uvmm.c:1519` can briefly retain `done_fence`) and removes the `done_fence` read. Rejecting `wait_for_completion()` in favor of `wait_for_completion_killable()` holds: a killable wait exits early only on a fatal signal, where `do_exit -> drm_release -> nouveau_cli_fini` calls `nouveau_sched_fini(cli->sched)` (`K:nv/nouveau_sched.c:502`), waiting for `bind_job->complete` before `nouveau_uvmm_fini()` runs. Drop dead `run_ret` per `R3-F2`. |
| `IF3` (HIGH): post-ioctl `EMFILE` / OOM leaving `EXEC` untracked | Resolved (rejection of NULL-deref sub-claim confirmed) | Verified `R:virglrenderer/src/drm/drm_fence.c:242-291`: `drm_timeline_set_last_fence_fd()` sets `last_fence_fd = fd` only after `timeline->last_fence` is non-NULL (blaming `GUILTY` and closing `fd` on OOM), so `drm_timeline_submit_fence()` never dereferences NULL on `ad254169`. Pre-reserving the inflight node, `drm_timeline_reserve()`, and two `os_dupfd_cloexec()` fds before `DRM_IOCTL_NOUVEAU_EXEC` (and blaming `GUILTY` if post-ioctl export still fails) closes `IF3`. |
| `IF4` (HIGH): superseded `gpuhang` commits and `9dd17211` base drift | Resolved | Verified diff between `gpuhang` (`7b0f9d6a` base) and `V` (`9dd17211`): `VIRTGPU_DRM_CONTEXT_NOUVEAU = 7` avoids `PANTHOR = 6` on both bases, and `vtest_protocol.h`, `vtest_renderer.c`, `src/mesa/meson.build`, and `tests/fuzzer/` have zero diff between `7b0f9d6a` and `9dd17211`. Building `nv-host` on `gpuhang`'s reviewed branch matches `qubes-virtgpu-dom0`. |
| `IF5` (MAJOR): udev rule `amdgpu`-only and launcher CLI assumption | Resolved, with `R3-F6.1` `setenv` ordering | `70-qubes-virtgpu-render.rules` gains `nouveau` (single GPU per host in v1), `render_node.rs` uses a driver allow-list shared with `intel`, and `qubes-virtgpu-host` computes `min(1 GiB, dom0_ram / 4)` via `sysinfo()` and `256` channels when CLI flags are omitted (`GpuConfig` and `start_backend` live in `lib.rs`, so `nv-host`'s 4 server files are complete). Apply `R3-F6.1` for single-threaded `setenv`. |
| `IF6` (MAJOR): `vdrm_alloc_rsp` wraparound and host Outcome 2/3 return | Resolved (host clarification confirmed) | `vdrm_reserve_rsp()` carving 8 bytes off the end of `vdev->rsp_mem_len` (`16352 -> 16344`, still within the host's `dctx->rsp_mem_sz = 16352` at `R:virglrenderer/src/drm/drm_context.c:69-76, 460`) prevents unwaited `VM_BIND`/`CHANNEL_FREE`/`EXEC` traffic from advancing `next_rsp_off`, and presetting `ret = -EIO` prevents stale `0` reads. Explicit `return 0` for Outcomes 2/3 is tested in `U2`/`U8`. |
| `IF7` (MAJOR): Mesa 26.2.8 drift, `KP2` per-`cli` hazards, `sparse_ranges` leak, `map_info` | Resolved (32 KiB size correction confirmed) | Verified `K:nv/nvkm/subdev/gsp/rm/r535/fifo.c:465` (`2,048` GSP channel IDs -> `32 KiB` per `cli`); keeping RCU-safe per-channel 4 KiB pages avoids `&drm->client` init ordering and per-context RAM amplification. All 27 existing Mesa paths in `nv-guest`'s scope exist in Fedora 44 `mesa-26.2.8`; per-context `sparse_ranges` teardown subtraction, pre-ioctl map / post-ioctl unmap batch accounting, and `blob->map_info = 0` on non-host-visible blobs close the remaining gaps. |
| `IF8` (MEDIUM): allow-list check was a 4-substring deny-list | Resolved | Verified `v3/scripts/check_classes.py` in `verify.sh` step 9 (`5/5` copy-row mutants killed) and `U3`'s exhaustive `0x0000..0xffff` sweep. |

## Findings (ordered by severity; all fixable within the locked v3 file scopes)

### R3-F1 [MEDIUM]: Guest self-fence forgery on `KP2`'s writable per-channel fence page (`fctx->bo`) can stall `nouveau_channel_idle` (`KP3`) for `15 s` of `TASK_UNINTERRUPTIBLE` sleep per channel and return `0` from `CHANNEL_FREE` unblamed

Location:
- `<internal-record>` (Section 9.2), `:1308` (`KP3`), `:1336-1340` (`KP2` rationale), `:1647` (Risk `K8`)
- `K:drivers/gpu/drm/nouveau/nv84_fence.c:86-93, 105-110, 146-148`
- `K:drivers/gpu/drm/nouveau/nouveau_fence.c:124-140, 208-242, 323-338, 458-472`
- `K:drivers/gpu/drm/nouveau/nouveau_chan.c:66-86, 308` and `K:drivers/gpu/drm/nouveau/nvif/chan506f.c:15-27`
- `K:drivers/gpu/drm/nouveau/nouveau_abi16.c:181-182, 224-226, 440, 545-559`
- `K:drivers/gpu/drm/scheduler/sched_main.c:163-189, 198-205, 1056-1065`

Scenario:
`DESIGN-v3.md:1336` states that after `KP2`, *"Forging one's own fence gains nothing that the client could not do by unmapping its own buffer while a job runs"*. For buffer memory safety that is true (TTM unmaps GPU PTEs and flushes TLBs before freeing pages), and v3 is also right that `priv = 1` PTEs cannot write-protect `fctx->bo` because `BIT(9)` in `nvif_chan506f_gpfifo_push()` (`K:nv/nvif/chan506f.c:24`) is `GP_ENTRY1_LEVEL` rather than privilege while the whole user channel runs with `args->priv = false` (`K:nv/nouveau_abi16.c:440`). However, forging `fctx->bo` still affects hang detection and dom0 channel teardown in two ways:
1. Suppose a guest allocates `N` channels (`1 <= N <= 256`) and on each channel submits `EXEC 1` whose pushbuffer first writes `seqno = 1` (`NVC36F_SEM_EXECUTE = RELEASE`) plus `NVC36F_NON_STALL_INTERRUPT` (`K:nv/gv100_fence.c:25-40`) to its own `fctx->vma->addr` in `[1<<39, 1<<40)` and then enters an infinite or 30-second compute/copy loop touching only mapped memory. Within milliseconds, `nouveau_fence_update()` (`K:nv/nouveau_fence.c:128-135`) reads `1` from `fctx->bo` and signals `EXEC 1`'s hardware `nouveau_fence` with `error == 0`. `drm_sched_job_done_cb()` (`K:drivers/gpu/drm/scheduler/sched_main.c:184-189`) marks `s_fence->finished` complete and empties `sched->pending_list`, so the 10-second `work_tdr` timeout (`nouveau_exec_job_timeout`) never fires.
2. On the host, `reap()` sees `chan->inflight` empty (`0` unfinished jobs). When the guest sends `NOUVEAU_CCMD_CHANNEL_FREE` (or closes/exits), `atomic_read(&chan->killed)` is still `0`, so `nouveau_channel_idle()` (`K:nv/nouveau_chan.c:68-77`) emits `seqno = 2` behind the wedged shader and, under `KP3` (`lazy = true`), enters `dma_fence_wait_timeout(&fence->base, false, 15 * HZ)` (`K:nv/nouveau_fence.c:331`), an uninterruptible (`TASK_UNINTERRUPTIBLE`) 15-second sleep per channel:
   - On 1 channel (`15 s < TimeoutStopSec=30`), `nouveau_channel_idle()` times out with `-EBUSY`, `nouveau_abi16_chan_fini()` (`K:nv/nouveau_abi16.c:182`) and `nouveau_abi16_ioctl_channel_free()` (`:557-558`) ignore that return value and return `0` without killing the channel, and `qubes-virtgpu-host` can exit cleanly with status `0` (`gpu-blocked` unset).
   - Across `N >= 3` channels (`45 s > TimeoutStopSec=30`, or up to `256` channels = `3,840 s` = `64 minutes` inside `do_exit -> nouveau_abi16_fini` after `SIGKILL`), the dom0 server process sits in uninterruptible `D` state for `15 s * N`.
   - If the guest instead writes `0x40000000` (`seq > fctx->base.sequence`), `(int)(seq - 2) >= 0` makes `nouveau_channel_idle()`'s `seqno = 2` appear immediately signaled as well (`K:nv/nouveau_fence.c:131, 468`).

Evidence:
Verified in `K:nv/nouveau_chan.c:66-86`, `K:nv/nouveau_fence.c:124-136, 323-338`, `K:nv/nouveau_abi16.c:181-182, 224-226, 545-559`, and `K:drivers/gpu/drm/scheduler/sched_main.c:163-205, 1056-1065` (`nv3-review/logs/audit-kernel.txt`, `audit-priv-sched.txt`, `audit-remaining.txt`).

Fix (within `nv-kernel` and `nv-host`'s existing file scopes):
1. In `KP2` (`K:nv/nv84_fence.c:105-110`), if the value read from `fctx->bo` is ahead of the highest sequence emitted on that channel (`(int)(val - READ_ONCE(fctx->base.sequence)) > 0`), kill the channel (`nouveau_channel_kill(chan)`) so pre-writing future sequence numbers immediately fails Pending/future fences with `-ENODEV` instead of satisfying `nouveau_channel_idle()`.
2. In `KP3` (`K:nv/nouveau_chan.c:66-86`, plus `K:nv/nouveau_abi16.c:181-182, 224-226, 545-559`, both already in `nv-kernel`'s scope): when `nouveau_fence_wait()` in `nouveau_channel_idle()` fails (`ret < 0`, e.g. `-EBUSY`), call `nouveau_channel_kill(chan)`; propagate any `nouveau_channel_idle()` failure from `nouveau_abi16_ioctl_channel_free()` (`src/drm/nouveau` treats a negative `CHANNEL_FREE` ioctl return as a channel fault and calls `drm_context_report_reset(..., GUILTY)`); and in `nouveau_abi16_fini()` (`:224-226`), if one channel fails `nouveau_channel_idle()`, mark the remaining channels of that `abi16` killed before tearing them down so `postclose` sleeps at most one idle timeout (`<= 15 s`, or `<= 2 s` if tightened) per `drm_file` rather than `15 s * 256`.
3. Note in `DESIGN-v3.md` section 9.3 / Risk `K8` that while a guest keeps a channel open and spoofs the exact `seq == fctx->base.sequence` before an in-bounds infinite shader loop, `drm_gpu_scheduler`'s 10-second `work_tdr` does not fire until teardown (`CHANNEL_FREE` or qube shutdown) or a GSP robust-channel fault.

---

### R3-F2 [MEDIUM]: `KP4`'s `job->run_ret` and `nv-bind-sync-release` case 3 (plus `nv-bind-kind`'s stock `"bind job failed"` log check) misread `nouveau_uvmm.c:844-936`, where `nouveau_uvmm_sm()` always returns `0`, and failing `VM_BIND` after `submit()` committed `uvmm->base` would desynchronize `sysmem_used`

Location:
- `<internal-record>` (`NF1`), `:23` (`IF2`), `:403-407` (Section 6.5.4), `:892` (Section 8.5), `:1310-1317` (`KP4`), `:1349-1353` (`nv-bind-sync-release` case 3 and `nv-bind-kind`), `:1575` (Section 12.8)
- `K:drivers/gpu/drm/nouveau/nouveau_uvmm.c:698-706, 772-777, 844-894, 896-936, 1458-1475, 1524-1556, 1728-1746`

Scenario:
`DESIGN-v3.md:1310-1317` adds `int run_ret;` to `struct nouveau_uvmm_bind_job` in `KP4` so `nouveau_uvmm_vm_bind()` returns the result of `nouveau_uvmm_bind_job_run()`, tests it in `nv-bind-sync-release` case 3 via *"fault injection for the page-table allocation, makes a synchronous bind fail inside its job"* (`:1349`, expecting stock `7.3.7` to return `0`), and states for `nv-bind-kind` (`:1352, 1575`) that on stock `7.3.7` *"both binds return 0 and the log shows `bind job failed`"*.

Reading `K:nv/nouveau_uvmm.c:679-936` and `:1458-1556` refutes both test assumptions and exposes an accounting trap:
1. Page-table allocation (`nouveau_uvmm_vmm_get()`, `:699, 772`) runs synchronously inside `nouveau_uvmm_sm_prepare()` during `nouveau_uvmm_bind_job_submit()`, which unwinds `uvmm->base` (`:1479-1512`) and already returns `-ENOMEM` on stock `7.3.7`.
2. Inside `nouveau_uvmm_bind_job_run()` (`:1525-1556`), `nouveau_uvmm_sm_map()` and `nouveau_uvmm_sm_unmap()` both call `nouveau_uvmm_sm()` (`:897-920`), where `op_map()` (`:845-853`), `op_unmap()` (`:856-864`), and `op_remap()` (`:879-894`) are `void` helpers that discard the `int` return value of `nouveau_uvma_map()`/`nouveau_uvma_unmap()`, and line `919` unconditionally returns `0`. Thus `ret` in `nouveau_uvmm_bind_job_run()` is always `0`: stock `7.3.7` never prints `"bind job failed"` when `kind = 0xff` fails `gp100_vmm_valid` (`VMM_DEBUG` at `vmmgp100.c:464` is off by default), and `job->run_ret` in `KP4` is unreachable dead code.
3. Worse, if `nv-kernel` modifies `op_map()`/`nouveau_uvmm_sm()` to propagate errors out of `nouveau_uvmm_bind_job_run()` in order to make `nv-bind-sync-release` case 3 fail inside `run()`, `nouveau_uvmm_bind_job_submit()` has already irreversibly linked the new `nouveau_uvma` entries (each holding `nouveau_uvma_gem_get()` on `op->gem.obj`, `:663`) into `uvmm->base` with no unwind path (`:1458-1460`). Returning `< 0` from `DRM_IOCTL_NOUVEAU_VM_BIND` after `submit()` committed `uvmm->base` causes `src/drm/nouveau` (`DESIGN-v3.md:892`: *"If the ioctl fails, the set is not changed"*) to leave `rec->intervals == 0` while `uvmm->base` keeps `obj` pinned in dom0 RAM until context destroy, creating a `sysmem_limit` (`F3`) bypass.

Evidence:
```c
/* K:drivers/gpu/drm/nouveau/nouveau_uvmm.c:845-853, 897-920 */
static void
op_map(struct nouveau_uvma *uvma)
{
	struct nouveau_bo *nvbo = nouveau_gem_object(uvma->va.gem.obj);
	if (drm_gpuva_invalidated(&uvma->va))
		return;
	nouveau_uvma_map(uvma, nouveau_mem(nvbo->bo.resource));
}
...
	return 0;
```

Fix (within `nv-kernel`'s existing scope):
Keep `nouveau_uvmm_bind_job_run()` infallible as upstream designed (`nouveau_uvmm.c:1458-1460`) and omit `job->run_ret` from `KP4`: `KP4` needs only `bool sync = job->base.sync;`, `if (sync) nouveau_uvmm_bind_job_get(job);` before `nouveau_job_submit()`, `wait_for_completion_killable(&job->complete)` when `sync`, and `if (sync) nouveau_uvmm_bind_job_put(job);` on both normal return and `err_job_fini`. Drop case 3 from `nv-bind-sync-release` (cases 1 and 2 already fail on stock `7.3.7` and pass with `KP4`), and in `nv-bind-kind` judge the stock-kernel negative by `VM_BIND` returning `0` instead of `-EINVAL` rather than grepping `dmesg` for `"bind job failed"`.

---

### R3-F3 [MEDIUM]: `KP7` must guard `op->op == OP_MAP` (`op->gem.obj == NULL` on sparse/unmap ops) in `bind_validate_op` and reject compressed PTE kinds on `< 64 KiB` (`!NVKM_VMM_PAGE_COMP`) VRAM mappings

Location:
- `<internal-record>` (`KP7` and `KP7t`), `:811-817` (Section 8.2 option 1), `:1607` (Section 13.1)
- `K:drivers/gpu/drm/nouveau/nouveau_uvmm.c:468-511, 1063-1082, 1278-1298, 1629-1658`
- `K:drivers/gpu/drm/nouveau/nvkm/subdev/mmu/vmmgp100.c:113-129, 468-488`, `vmmtu102.c:61-68`, `vmmgh100.c:240-296`, `uvmm.c:390-400`

Scenario:
1. In `nouveau_uvmm_bind_job_submit()` (`K:nv/nouveau_uvmm.c:1278-1298`), `op->gem.obj` is looked up only when `op->op == OP_MAP`, while `bind_validate_op(job, op)` (`:1064-1082`) is called for every operation (`OP_MAP`, `OP_MAP_SPARSE`, `OP_UNMAP`, `OP_UNMAP_SPARSE`) and `bind_job_op_from_uop()` (`:1652`) copies `op->flags = uop->flags` unconditionally. If `KP7` dereferences `nouveau_gem_object(op->gem.obj)` outside `if (op->op == OP_MAP)`, any sparse or unmap `VM_BIND` dereferences `NULL`; and non-zero `op->flags & 0xff` on non-`OP_MAP` operations should be rejected with `-EINVAL` so raw `VM_BIND` callers match the proxy's rule.
2. `DESIGN-v3.md:1323` specifies that `KP7` rejects a compressed kind *"for a buffer that may be placed in system memory"* in `bind_validate_op()` and *"when the aperture is not VRAM"* in `gp100_vmm_valid()` and `gh100_vmm_valid()`. For v1 guests (`N3`, all guest BOs have `NOUVEAU_GEM_DOMAIN_GART`), that blocks all compressed kinds. However, for `KP7` to stand on its own upstream (`Section 13.1`) and remain safe if `has_vram` is later enabled (`Section 8.2` option 1), a VRAM-only buffer mapped at 4 KiB alignment or length (`shift == 12`, `NVKM_VMM_PAGE_SVHx` at `vmmgh100.c:294` and `vmmtu102.c:67`, which lacks `NVKM_VMM_PAGE_COMP`) still passes an aperture-only check and computes `gp100_vmm_pte_comptagline_incr(4096) == 0` (`vmmgp100.c:115, 481`). (Note: `KP7` rightly omits `map->no_comp`, because `nvkm_uvmm_mthd_raw_map()` sets `vma.no_comp = true` unconditionally at `uvmm.c:399`.)

Evidence:
Verified in `K:nv/nouveau_uvmm.c:468-511, 1063-1082, 1278-1298`, `K:nv/nvkm/subdev/mmu/uvmm.c:390-400`, `vmmgp100.c:113-129, 468-488`, and `vmmgh100.c:240-296` (`nv3-review/logs/audit-kernel.txt`, `audit-remaining.txt`).

Fix (within `nv-kernel`'s existing scope):
1. In `bind_validate_op()` (`K:nv/nouveau_uvmm.c:1070`), reject `(op->flags & 0xff) != 0` with `-EINVAL` when `op->op != OP_MAP`; inside `if (op->op == OP_MAP)`, check `nvif_mmu_kind_valid(&job->cli->mmu, kind)` and, when `job->cli->mmu.kind[kind] != kind`, reject unless `(nvbo->valid_domains & ~NOUVEAU_GEM_DOMAIN_VRAM) == 0`, `nvbo->page >= 16`, and `((op->va.addr | op->va.range | op->gem.offset) & ((1ULL << 16) - 1)) == 0`. Add the 4 KiB VRAM compressed-kind case and non-`OP_MAP` kind case to `KP7t` (`nouveau_uvmm_kind`).
2. In `gp100_vmm_valid()` (`K:nv/nvkm/subdev/mmu/vmmgp100.c:469`) and `gh100_vmm_valid()` (`K:nv/nvkm/subdev/mmu/vmmgh100.c:245`), reject compressed kinds (`kindm[kind] != kind`) with `-EINVAL` when either the target/aperture is not VRAM or `!(map->page->type & NVKM_VMM_PAGE_COMP)` (do not check `map->no_comp`).

---

### R3-F4 [LOW]: `DESIGN-v3.md` assigns the `NF7.1` non-linear modifier `HOST_IMAGE_TRANSFER` check to `M:nvk/nvk_format.c` instead of `M:nvk/nvk_image.c:111-112`, leaving `vkGetPhysicalDeviceImageFormatProperties2` accepting images with `memoryTypeBits == 0`

Location:
- `<internal-record>` (Section 14.1 `nv-guest` table: `M:src/nouveau/vulkan/nvk_format.c`) and `<internal-record>`
- `M:src/nouveau/vulkan/nvk_format.c:214-253`
- `M:src/nouveau/vulkan/nvk_image.c:42-126, 201-275, 550-556, 1362-1380` (same layout in Fedora 44 `mesa-26.2.8`)

Scenario:
`VK_FORMAT_FEATURE_2_HOST_IMAGE_TRANSFER_BIT_EXT` is set in `nvk_get_image_plane_format_features()` at `M:nvk/nvk_image.c:111-112`, not in `nvk_format.c`. `nvk_GetPhysicalDeviceImageFormatProperties2()` (`M:nvk/nvk_image.c:550-555`) calls `nvk_get_image_format_features()` in `nvk_image.c:129` directly without calling any function in `nvk_format.c`. If `nv-guest` strips `VK_FORMAT_FEATURE_2_HOST_IMAGE_TRANSFER_BIT_EXT` only inside `nvk_format.c`, `vkGetPhysicalDeviceImageFormatProperties2` still returns `VK_SUCCESS` for a non-linear DRM modifier image with `VK_IMAGE_USAGE_HOST_TRANSFER_BIT_EXT`, `vkCreateImage` succeeds, and `nvk_get_image_memory_requirements()` (`M:nvk/nvk_image.c:1362-1380`) strips both Type 0 and Type 1, returning invalid `memoryTypeBits == 0` and failing `UG1`.

Evidence:
```c
/* M:src/nouveau/vulkan/nvk_image.c:111-112 */
if (!vk_format_is_depth_or_stencil(vk_format))
   features |= VK_FORMAT_FEATURE_2_HOST_IMAGE_TRANSFER_BIT_EXT;
```

Fix (within `nv-guest`'s existing scope):
Gate `VK_FORMAT_FEATURE_2_HOST_IMAGE_TRANSFER_BIT_EXT` directly at `M:nvk/nvk_image.c:111-112` (already in `nv-guest`'s scope at `DESIGN-v3.md:1757`) on `pdev->nvkmd->kmd_info.has_mappable_tiled_mem || tiling != VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT || drm_format_mod == DRM_FORMAT_MOD_LINEAR`, which covers both `nvk_get_drm_format_modifier_properties_list()` (`nvk_image.c:201`) and `nvk_GetPhysicalDeviceImageFormatProperties2()` (`nvk_image.c:550`). Leave `nvk_format.c` untouched, and test both `vkGetPhysicalDeviceFormatProperties2` and `vkGetPhysicalDeviceImageFormatProperties2` in `UG1`.

---

### R3-F5 [LOW]: `G1` at `T2` (`surfaceless` EGL + `MESA_LOADER_DRIVER_OVERRIDE=zink` + `NVK_FORCE_VPIPE=1`) falls back to `llvmpipe` whenever another Vulkan ICD (such as `lavapipe`) is installed unless `VK_DRIVER_FILES` is set

Location:
- `<internal-record>` (Section 12.5 `G1 render-check over Zink` at `T2`)
- `M:src/egl/drivers/dri2/platform_surfaceless.c:245-302, 343-396`
- `M:src/gallium/drivers/zink/zink_screen.c:1798-1819, 1864-1917, 4269-4315`

Scenario:
On the `T2` NVIDIA Linux host, `/dev/dri/renderD128` (`nouveau`) exists. `surfaceless_probe_device()` (`platform_surfaceless.c:245-298`) opens `/dev/dri/renderD128`, applies `MESA_LOADER_DRIVER_OVERRIDE=zink`, and calls `zink_drm_create_screen(fd)` (`zink_screen.c:4304-4312`), passing `/dev/dri/renderD128`'s `(dev_major, dev_minor)` into `choose_pdev()` (`:1864`). Because `NVK_FORCE_VPIPE=1` creates the NVK physical device over `vdrm_device_connect(-1, 7)` with no DRM render node (`renderMajor = 0, renderMinor = 0`), `zink_get_display_device()` (`:1799-1818`) returns `idx = -1`. Zink's single-device fallback at `zink_screen.c:1906-1907` (`if (idx == -1 && !adapter_luid && !cpu && pdev_count == 1) idx = 0;`) runs only when `pdev_count == 1`. Because `lavapipe` (`lvp`) is installed alongside NVK (and required by `G4` and Fedora's `mesa-vulkan-drivers`), `vkEnumeratePhysicalDevices` sees `pdev_count >= 2`, `choose_pdev()` leaves `screen->pdev == NULL`, `zink_drm_create_screen()` fails, and `dri2_initialize_surfaceless()` falls back to `surfaceless_probe_device_sw()` (`platform_surfaceless.c:357`), which loads `swrast` (`llvmpipe`) and fails `G1`'s renderer-string check.

Evidence:
```c
/* M:src/gallium/drivers/zink/zink_screen.c:1906-1907 */
if (idx == -1 && !adapter_luid && !cpu && pdev_count == 1)
   idx = 0;
```

Fix (within `nv-guest`'s `qa/nouveau-guest/**` scope):
In `qa/nouveau-guest/`'s `T2` `G1` runner, export `VK_DRIVER_FILES` pointing strictly to the built `nouveau_icd.*.json` file alongside `MESA_LOADER_DRIVER_OVERRIDE=zink` and `NVK_FORCE_VPIPE=1`, so `vkEnumeratePhysicalDevices` enumerates `pdev_count == 1` (the vtest NVK physical device) and `zink_screen.c:1906` selects it deterministically.

---

### R3-F6 [LOW]: Single-threaded `setenv` ordering in `qubes-virtgpu-host`, `gpuhang` Round 4 `guest_wait_ns` signature alignment, and stale `0111 to 0117` patch range in Section 11.4

Location:
- `<internal-record>` (Section 8.6), `:1045-1053` (Section 9.1), `:1367` (Section 11.4) vs `:1803` (Section 14.1)
- `R:server/vhost-device-gpu/src/lib.rs:349-367`
- `<internal-record>` (`F2`)

Scenario and evidence:
1. Single-threaded environment mutation in `qubes-virtgpu-host`: Section 8.6 specifies setting `VIRGL_NOUVEAU_SYSMEM_LIMIT_MB` and `VIRGL_NOUVEAU_CHANNELS` (and clearing inherited copies) *"before it starts the renderer"*. In `R:server/vhost-device-gpu/src/lib.rs`, `VhostUserDaemon::new()` runs at line `355` (before `backend.start_renderer()` at line `365`). Calling `std::env::set_var` or `std::env::remove_var` after `VhostUserDaemon::new()` has spawned worker threads is undefined behavior in Rust/libc, as is mutating environment variables in-process across Rust's multithreaded test runner in `tests/nouveau.rs` (`U11`).
2. `gpuhang` Round 4 watch: as of this review, `<internal-record>` is still at Round 3 (`ad254169`, rebased onto `secnative` Round 4 at `c7d2aae0` on `<build-host>`), while `<internal-record>` (`Verdict: FAIL` on `i915` `F1`-`F4`) asks Round 4 to replace `drm_renderer_guest_wait_ns(timeout_ns)` (`R:virglrenderer/src/drm/drm_renderer.c:207`) with a per-`SUBMIT_3D` deadline helper `drm_context_guest_wait_ns(dctx, timeout_ns)` and to flush `drm_context_query_reset(dctx)` inside `drm_timeline_reserve()`. `DESIGN-v3.md` is already semantically compatible with both changes (because `virgl_context_take_in_fence_fd()` can wait at most once per `SUBMIT_3D` and `nouveau`'s `job_error_is_hang` raises `GUILTY` directly on `thread_sync`), so only the helper call signature in `src/drm/nouveau` may change when `gpuhang` Round 4 lands.
3. Stale patch numbering in Section 11.4: `DESIGN-v3.md:1367` ("The R4.3 backport") still reads *"The nouveau series takes `0111` to `0117`"* (from v2's 7-patch series), whereas v3 has 10 kernel patches and Section 14.1 (`:1803`) assigns `0111-*.patch` to `0120-*.patch`. Also note for `nv-kernel` / `packaging` that `qubes-linux-kernel`'s `%autopatch` applies `PatchNN:` entries from `Q:kernel.spec.in` (`G:components/privcmd-lending/evidence/r43/patch-order.txt`), while `Q:series.conf` is kept in sync as metadata.

Fix:
1. In `nv-host` (`vhost-device-gpu/src/lib.rs`), apply/clear `VIRGL_NOUVEAU_SYSMEM_LIMIT_MB` and `VIRGL_NOUVEAU_CHANNELS` at the entry of `start_backend()` (`lib.rs:351`, next to `block_sigterm()`, before `VhostUserDaemon::new()`), and run environment-inheritance checks in `vhost-device-gpu/tests/nouveau.rs` via child processes (`std::process::Command`).
2. In `nv-host`, base on `gpuhang`'s reviewed Round 4 head once its `HANDOFF.md` and review pass, adapting the `drm_*_guest_wait_ns` call signature if renamed.
3. In `nv-kernel`, export `0111-*.patch` through `0120-*.patch` as Section 14.1 specifies and add all ten `PatchNN:` lines to `Q:kernel.spec.in` as well as `Q:series.conf`.

## Checked and holds

All seven prompt criteria were checked against the pinned repositories and hold outside `R3-F1` to `R3-F6`:

1. Guest-controlled values reaching `nouveau.ko`:
   - Wire framing and dispatch: `drm_context_submit_cmd()` (`R:virglrenderer/src/drm/drm_context.c:180-226`) enforces 8-byte alignment and exact command boundaries, handlers check exact struct/array sizes without overflow (`24 + 40 * op_count` with `1 <= op_count <= 256`; `24 + 16 * push_count` with `0 <= push_count <= min(exec_push_max, 1024)`), non-zero `pad` or unknown flags fail as Outcome 1 (`-EINVAL`), and `drm_context_rsp()` (`:353-371`) validates `rsp_off` before any ioctl and writes through a zeroed shadow buffer.
   - Object classes, selectors, channel IDs, GEM handles, and syncobjs: none of these is guest-addressed. `VM_INIT` (`[0, 1<<39)` user, `[1<<39, 1<<40)` kernel), `NVIF` cookies (`((n + 1) << 8) | e`), engine handles, `notifier_handle` close (`K:nv/nouveau_abi16.c:519-521`), and per-channel `chan->syncobj` are owned exclusively by the host; selectors are derived from the 5-bit `engines` mask (`GR` `0x01`, `CE` `0x30` only), and the 23 allowed `(engine, oclass)` pairs in Section 7.3 exclude every video, NVENC, NVJPG, OFA, cipher, display, and SW class (`K:nv/include/nvif/class.h`).
   - Buffer, VA, and push bounds: `GEM_NEW` requires non-zero 4096-multiple `size`, subtraction-form `sysmem_limit` check, power-of-two `align <= 2 MiB`, `GART` set and no `VRAM`/`COHERENT`/unknown domain bits, `tile_mode <= 0xffff`, and `tile_flags & ~0xff00 == 0`; `GEM_INFO` strips `offset` and `map_handle`; `VM_BIND` checks 4096 alignment, overflow-safe `[0, 1<<39)` bounds, `bo_offset + range <= obj->size`, zero `res_id`/`bo_offset` on sparse/unmap, and PTE kinds via `KP7` (`R3-F3`); `EXEC` checks 4-byte alignment, `0 < va_len <= 0x7fffff`, overflow-safe `[0, 1<<39)` push bounds, and `KP1`/`KP8` GET-pointer bounds; `KP2` isolates per-channel fence pages (`R3-F1`).

2. VRAM refusal and host-visible memory in system RAM only:
   - Confirmed Decision 1 (`N3` and `N4`): `has_vram` is false, `vram_size` is `0`, `GEM_NEW` requires `NOUVEAU_GEM_DOMAIN_GART` and rejects `VRAM` and `COHERENT`, and a GART-only buffer never migrates to VRAM (`K:nv/nouveau_gem.c:280-287`, `K:nv/nouveau_bo.c:887-902`).
   - Tiled GART buffers (`tile_flags != 0` or `tile_mode != 0`) are excluded from `host_visible` (`N4`), cannot be created `USE_MAPPABLE`, and receive `blob->map_info = 0`, preventing `nouveau_bo_Fault` / BAR1 `is_iomem = true` mappings (`K:nv/nouveau_bo.c:1279-1290`) from ever reaching `qubes-virtgpu-host` (`R:server/vhost-device-gpu/src/renderer.rs:927-937`, `:1009-1013`) or `privcmd-lending`. TTM zeroes newly allocated and pooled system pages, unmaps CPU PTEs before swapout (`ttm_bo_unmap_virtual`, triggering `privcmd-lending`'s MMU notifier synchronously), and `G1`, `G2`, and `S06` assert `privcmd_lend_resolve` `iomem == 0` with a failing negative fixture.

3. Teardown and blame rules against `gpuhang` Round 3 (and upcoming Round 4):
   - `EXEC` pre-reserves its inflight slot, `drm_timeline_reserve()`, and two file descriptors before `DRM_IOCTL_NOUVEAU_EXEC`, and blames `GUILTY` if post-ioctl sync-file export still fails, matching `R:virglrenderer/src/drm/amdgpu/amdgpu_renderer.c:1209, 1246-1272`.
   - `exec_inflight_max = 2` (with zero kernel wait syncobjs and 10 s per-job `NOUVEAU_SCHED_JOB_TIMEOUT_MS`) bounds legal channel drain to `<= 20 s` in parallel across all contexts when `qubes-virtgpu-host` stops, inside `TimeoutStopSec=30` (`R:units/qubes-virtgpu-host@.service:45`) and `qubesd`'s `STOP_TIMEOUT = 60` (`R:qubes-core-admin/qubes/ext/virtio_gpu.py:89`).
   - `nouveau_renderer_destroy()` delegates waiting to `drm_timeline_fini()` (`R:virglrenderer/src/drm/drm_fence.c:216-240`), which breaks immediately once `reset_status == GUILTY`, reaps final job errors, and lets `start_backend()` (`R:server/vhost-device-gpu/src/lib.rs:382-385`) exit with `EXIT_GPU_HANG = 3` (`gpu-hang`); any hang or stall that outlives `30 s` is killed by systemd and blocked by `qubes-virtgpu-launch server-stopped` (`36cc032`) as `stop-timeout`.
   - `qubes-virtgpu-host` (`R:server/vhost-device-gpu/src/device.rs:817-829`) handles negative returns from `submit_fence` (`-EBUSY`, `-ENOMEM`, `-ECANCELED`) cleanly by returning the virtio descriptor immediately with an error rather than wedging the guest virtqueue.

4. Upstream shape of the 10 kernel patches:
   - `KP1`, `KP1t`, `KP2`, `KP3`, `KP4` (simplified per `R3-F2`), `KP5`, `KP7` (completed per `R3-F3`), `KP7t`, and `KP8` are minimal, single-purpose fixes (~200 code lines + two KUnit suites) that apply cleanly to both Linux master `e1a93c191830` and `qubes-linux-kernel` `7.3.7` (18 of 23 cited files byte-identical, the remaining 5 differing by 1 to 6 lines), follow `drivers/gpu/drm/nouveau/` conventions, and carry `checkpatch.pl`, `W=1`, and `sparse` gates plus Decision 3's commit identity (`Co-authored-by` only, no pseudonym `Signed-off-by`, cover-note handoff).
   - `KP6` (`NOUVEAU_GETPARAM_VIRTGPU_HARDENING = 0x51554201` -> `0x51554231`) is explicitly and honestly documented in Sections 11.4 and 13.1 as a downstream fail-closed probe guard required under Decision 3 ("Publication only") to prevent collision with sequential upstream `GETPARAM` numbers, to be replaced by a normal upstream `DRIVER_PATCHLEVEL` bump if upstream merges the series.

5. Disjointness and completeness of the three lanes' file scopes:
   - Re-verified `23` (`nv-host`), `29` (`nv-guest`), and `20` (`nv-kernel`, 19 table rows with `0111-*.patch` and `0120-*.patch` counted as 2 spans) entries across 6 repositories (`virglrenderer`, `qubes-virtgpu-host`, `mesa`, `linux`, `qubes-linux-kernel`, `graphics-virtualization`): zero path or directory-prefix overlap.
   - Verified every file against `gpuhang` virglrenderer (`7b0f9d6a`), `V` (`9dd17211`), `qubes-virtgpu-host` (`lib.rs`, `main.rs`, `render_node.rs`), `Mesa 27.0`, Fedora 44 `mesa-26.2.8` (including `intel`'s `.gpuvirtio3` `mesa.spec`, which already enables `nouveau` NVK and `zink`), Linux master, and `qubes-linux-kernel`. All fixes in `R3-F1` to `R3-F6` fit inside these exact tables without adding or moving any file.

6. Honesty of the non-hardware test plan (`T0` / `TK` / guest unit) vs hardware-only claims:
   - Sections 12.9 and 12.10 draw a strict, honest boundary: `T0` (`U1`-`U11` with ASan/UBSan and TSan on `U6`, `I1` over vtest v5, 1-hour 12-core libFuzzer `Z1`, one-site mutants killed by named tests), `TK` (QEMU KUnit `nouveau_nvif_chan` and `nouveau_uvmm_kind` with one-site mutants, `W=1`, `sparse`, `checkpatch.pl`), and guest unit tests (`UG1`-`UG4` on both `Mesa main` and Fedora 44 `mesa-26.2.8`) prove only conformance of the implementation to the design and stand-in model.
   - Section 12.10 explicitly lists every claim that remains unverified until an NVIDIA Turing+ host exists (stand-in fidelity against real `nouveau.ko`, GSP startup under a Xen PV dom0, `E1` VRAM reuse, `E2` graphics-to-video runlist isolation, `E3` GART performance, the 7 `T1` kernel selftests, rendered pixel accuracy in `G1`-`G9`, real `10 s` / `20 s` / `30 s` hardware timeouts, and Qubes `S05`-`S08`), keeping `C3` explicitly `BLOCKED` rather than narrowed if no NVIDIA hardware is available.
