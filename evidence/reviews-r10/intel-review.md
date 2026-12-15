<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

Verdict: PASS-WITH-FINDINGS

Lane intel's guest Mesa recipe (`613c5b6`, `1485c62`, `5dcc239` on `0d40d34`), rebuilt Fedora 44 RPMs (`26.2.8-1.fc44.gpuvirtio3`), wire-format compatibility claim against `virglrenderer` `7b0f9d6a`, hardened-server compatibility across `secnative` (`d727f05c` and round-3 `d4a6cac1`) and `gpuhang` (`d04036cd`), and Gen9.5 support claims all hold for normal OpenGL (`iris`, `crocus`) and Vulkan (`ANV`) rendering. All verify scripts (`build-config.sh`, `feature-vs-stock.sh`, `release-order.sh`) and their negative controls were re-run independently and passed.

Three low-severity issues were found:
1. `I915_PARAM_HAS_CONTEXT_FREQ_HINT` (`59`), forwarded by `7b0f9d6a` and `gpuhang` and allow-listed in `secnative` round 3 (`d4a6cac1`), sets `devinfo->supports_low_latency_hint = true` in guest Mesa (`intel_device_info.c:632-633`); if a user or drirc override enables `force_guc_low_latency=true` (off by default), `ANV` attaches `I915_CONTEXT_PARAM_LOW_LATENCY` to `GEM_CONTEXT_CREATE_EXT`, which both guest `i915_virtio_ccmd.c:267-286` and host `i915_ccmd.c` reject with `EINVAL`, failing `vkCreateDevice`.
2. `verify/release-order.sh:50-51` (and the committed `release-order-{after,before}.txt` evidence files) prints `%autorelease -e gpuvirtio3 would give: 26.2.8-1.gpuvirtio3.fc44 > 26.2.8-1.fc44 (exit 11), below stock, so it is not used`, contradicting its own `>` (`exit 11`) output because `'g' > 'f'` lexicographically (unlike `'a' < 'f'` for `amdvirtio2`).
3. `evidence/intel-virtio/wire-format.txt:30` describes `struct virgl_renderer_capset_drm` as `identical`, omitting that `#ifdef ENABLE_DRM_AMDGPU` inside `u.amdgpu` makes the struct `160` bytes in Mesa's Intel/pipe-loader translation units vs `592` bytes in `libvdrm` and the dual-backend host server (safe at runtime due to tail placement in `struct vdrm_device` and `GET_CAPS` truncation).

`L` below is `<build-host>:<build-workspace>`, and `R` is `<build-host>:<build-workspace>` (`boot_id` `b09c74d7-8e85-44e6-8f77-eae7f8c6831a`). `L` was mounted read-only in every container and left clean (`git -C L/gv --no-optional-locks status --porcelain` empty; no file content changes in `L`).

## Findings

### F1 (Low): Forwarding `I915_PARAM_HAS_CONTEXT_FREQ_HINT` exposes an unimplemented `I915_CONTEXT_PARAM_LOW_LATENCY` failure path in ANV when `force_guc_low_latency=true`

Location:
- Guest Mesa (`L/src/mesa-26.2.8`): `src/intel/dev/i915/intel_device_info.c:632-633`, `src/intel/vulkan/anv_drirc_gen.py:207-209`, `src/intel/vulkan/i915/anv_queue.c:68-78`, `src/intel/common/i915/intel_gem.c:142-146, 176-180`, `src/intel/dev/virtio/i915_virtio_ccmd.c:267-286`
- Host `virglrenderer`: `secnative` `d4a6cac1` `src/drm/i915/i915_ccmd.c:159` (`i915_getparam_allowed`) and `7b0f9d6a` `src/drm/i915/i915_ccmd.c:421-462` (`i915_ccmd_gem_context_create`)

Scenario:
`intel_device_info_i915_get_info_from_fd()` queries `I915_PARAM_HAS_CONTEXT_FREQ_HINT` (`59`) and sets `devinfo->supports_low_latency_hint = (val == 1)`. Both `7b0f9d6a`/`gpuhang` and `secnative` round 3 (`d4a6cac1`) forward this parameter to the host kernel. In default operation `instance->drirc.perf.guc_low_latency` (`force_guc_low_latency`) is `false` and has no application overrides in `00-mesa-defaults.conf`, so normal Vulkan clients work. However, if a user or drirc config sets `force_guc_low_latency=true` on a host kernel that returns `1` for `HAS_CONTEXT_FREQ_HINT`, `anv_i915_create_engine()` sets `INTEL_GEM_CREATE_CONTEXT_EXT_LOW_LATENCY_FLAG`, and `i915_gem_create_context_engines()` appends `I915_CONTEXT_PARAM_LOW_LATENCY` (`0xe`) to `DRM_IOCTL_I915_GEM_CONTEXT_CREATE_EXT`. Neither guest `i915_virtio_gem_context_create_ext()` nor host `i915_ccmd_gem_context_create()` handles `I915_CONTEXT_PARAM_LOW_LATENCY`; the guest logs `unsupported context param` and returns `EINVAL`, aborting `vkCreateDevice` with `VK_ERROR_INITIALIZATION_FAILED ("engine creation failed")`. Allowing a qube to request GuC frequency hints is also undesirable on a shared host GPU.

Evidence (`R/logs/probe7.out`, `R/logs/probe8.out`):

```text
src/intel/dev/i915/intel_device_info.c:632: if (getparam(fd, I915_PARAM_HAS_CONTEXT_FREQ_HINT, &val))
src/intel/dev/i915/intel_device_info.c:633: devinfo->supports_low_latency_hint = val == 1;
src/intel/vulkan/i915/anv_queue.c:68: if (device->physical->instance->drirc.perf.guc_low_latency &&
src/intel/vulkan/i915/anv_queue.c:69: physical->info.supports_low_latency_hint)
src/intel/vulkan/i915/anv_queue.c:70: flags |= INTEL_GEM_CREATE_CONTEXT_EXT_LOW_LATENCY_FLAG;
src/intel/common/i915/intel_gem.c:143: .param = I915_CONTEXT_PARAM_LOW_LATENCY,
src/intel/dev/virtio/i915_virtio_ccmd.c:283: default:
src/intel/dev/virtio/i915_virtio_ccmd.c:284: mesa_loge("unsupported context param");
src/intel/dev/virtio/i915_virtio_ccmd.c:285: return EINVAL;
```

Smallest fix:
Drop `I915_PARAM_HAS_CONTEXT_FREQ_HINT` from `i915_getparam_allowed()` in `secnative` `src/drm/i915/i915_ccmd.c:159` so the host answers `EINVAL` and `devinfo->supports_low_latency_hint` stays `false` in guest Mesa (or gate `supports_low_latency_hint` on `!devinfo->is_virtio` in guest Mesa).

### F2 (Low): `verify/release-order.sh` reference line claims `26.2.8-1.gpuvirtio3.fc44` sorts below `26.2.8-1.fc44` while printing `>` (`exit 11`)

Location:
- `L/gv/components/guest-mesa/verify/release-order.sh:50-51` (commit `1485c62`)
- `L/gv/components/guest-mesa/evidence/intel-virtio/release-order-after.txt:15` (commit `5dcc239`)
- `L/gv/components/guest-mesa/evidence/intel-virtio/release-order-before.txt:15` (commit `5dcc239`)

Scenario:
Commit `1485c62` replaced `amdvirtio2` with `gpuvirtio3` in the trailing unasserted reference note of `verify/release-order.sh`. With `amdvirtio2`, `26.2.8-1.amdvirtio2.fc44 < 26.2.8-1.fc44` (`exit 12`) because `'a' < 'f'`. With `gpuvirtio3`, `'g' > 'f'`, so `rpmdev-vercmp` prints `26.2.8-1.gpuvirtio3.fc44 > 26.2.8-1.fc44` and exits `11`, directly contradicting the hardcoded suffix `, below stock, so it is not used` on the same line. Using `Release: %{autorelease}.gpuvirtio3` in `edit-spec.py` is still the right choice because `%autorelease -e <tag>` puts `<tag>` before `.fc44`, making version order depend on whether `<tag>` sorts before or after `fc44`.

Evidence (`R/logs/verify/release-order-after.txt`):

```text
for reference, not checked:
  a rebuild of revision 1 against a stock revision 2: 26.2.8-1.fc44.gpuvirtio3 < 26.2.8-2.fc44 (exit 12); a newer Fedora build replaces it
  %autorelease -e gpuvirtio3 would give: 26.2.8-1.gpuvirtio3.fc44 > 26.2.8-1.fc44 (exit 11), below stock, so it is not used
RELEASE_ORDER_PASS
```

Smallest fix:
Keep the `amdvirtio2` example on line 50 (or print both `amdvirtio2` exit `12` and `gpuvirtio3` exit `11`) and explain that `%autorelease -e <tag>` puts `<tag>` before `.fc44`, so any tag sorting before `fc44` falls below stock.

### F3 (Low): `evidence/intel-virtio/wire-format.txt` calls `struct virgl_renderer_capset_drm` identical despite a `160`-byte vs `592`-byte `#ifdef ENABLE_DRM_AMDGPU` size split

Location:
- `L/gv/components/guest-mesa/evidence/intel-virtio/wire-format.txt:30` (commit `5dcc239`)
- Guest Mesa: `src/virtio/virtio-gpu/drm_hw.h:58-62`, `src/virtio/vdrm/meson.build:7-9`, `src/virtio/vdrm/vdrm.h:75-78`, `src/intel/dev/virtio/intel_virtio_device.c:50-55`, `src/gallium/auxiliary/pipe-loader/pipe_loader_drm.c:106-116, 160`
- Host `virglrenderer` (`7b0f9d6a`): `src/drm_hw.h:60-64`, `meson.build:129`

Scenario:
`wire-format.txt:30` states `struct virgl_renderer_capset_drm: identical; the server also defines context types 4 (asahi) and 5 (panfrost)`. Inside `struct virgl_renderer_capset_drm`, union member `u.amdgpu` wraps `struct amdgpu_buffer_size_alignments` and `struct amdgpu_gpu_info` in `#ifdef ENABLE_DRM_AMDGPU`. On the Qubes GPU server (built with both `amdgpu-experimental` and `i915-experimental`) and in guest Mesa's `libvdrm` (`src/virtio/vdrm/meson.build:8` adds `-DENABLE_DRM_AMDGPU` when `with_amdgpu_virtio` is true), `sizeof(struct virgl_renderer_capset_drm)` is `592` bytes (`sizeof(u.amdgpu) = 568`). In guest Mesa's `intel_virtio_device.c` and `pipe_loader_drm.c`, `ENABLE_DRM_AMDGPU` is undefined, so `sizeof(struct virgl_renderer_capset_drm)` is `160` bytes (`sizeof(u.amdgpu) = 136`).

This does not corrupt memory at runtime: `vdrm.h:75-78` places `caps` at the end of `struct vdrm_device` specifically because its size varies across translation units, `u.intel` sits at offsets `24..48` (`24` bytes) in both builds, `intel_virtio_device.c:55` (`caps = dev->vdrm->caps`) reads only the first `160` bytes of `libvdrm`'s `592`-byte allocation, and `pipe_loader_drm.c:106-116` passes `args.size = 160` to `DRM_IOCTL_VIRTGPU_GET_CAPS` (which Linux's `virtio_gpu_get_caps_ioctl` truncates to `min(160, 592)`). Still, the wire-format record should document this conditional size difference rather than calling the capset struct identical.

Evidence (`R/logs/layout_guest_no_amd.txt` vs `R/logs/layout_host_with_amd.txt` from `R/work/layout_probe.c`):

```text
-STRUCT virgl_renderer_capset_drm size= 160 align= 8
+STRUCT virgl_renderer_capset_drm size= 592 align= 8
   FIELD virgl_renderer_capset_drm.context_type offset= 16 size= 4
   FIELD virgl_renderer_capset_drm.pad offset= 20 size= 4
   FIELD virgl_renderer_capset_drm.u.msm offset= 24 size= 88
- FIELD virgl_renderer_capset_drm.u.amdgpu offset= 24 size= 136
+ FIELD virgl_renderer_capset_drm.u.amdgpu offset= 24 size= 568
   FIELD virgl_renderer_capset_drm.u.intel offset= 24 size= 24
```

Smallest fix:
Update `wire-format.txt:30` to state that the header (`0..24`) and `u.intel` (`24..48`) fields match byte for byte, while total `sizeof(struct virgl_renderer_capset_drm)` is `592` bytes when `ENABLE_DRM_AMDGPU` is defined (`virglrenderer` server and Mesa `libvdrm`) vs `160` bytes where it is undefined (`intel_virtio_device.c`, `pipe_loader_drm.c`), kept safe by tail placement in `vdrm_device` and `VIRTGPU_GET_CAPS` size clamping.

## Protocol Header Comparison (`Mesa 26.2.8` vs `virglrenderer 7b0f9d6a` and `main 9dd17211`)

Verified via `diff -u` and compiled C probes (`R/work/layout_probe.c`, `-Wall -Wextra -Werror -std=c11`) against guest `src/intel/dev/virtio/i915_proto.h` + `src/virtio/virtio-gpu/drm_hw.h` and host `src/drm/i915/i915_proto.h` + `src/drm_hw.h`:

| Area | Guest (`Mesa 26.2.8` `36cc09f44f7b`) | Host (`virglrenderer 7b0f9d6a` / `main 9dd17211`) | Impact |
|---|---|---|---|
| `enum i915_ccmd` (`1..9`) | `IOCTL_SIMPLE=1`, `GETPARAM=2`, `QUERYPARAM=3`, `GEM_CREATE=4`, `GEM_CREATE_EXT=5`, `GEM_CONTEXT_CREATE=6`, `GEM_EXECBUFFER2=7`, `GEM_SET_MMAP_MODE=8`, `GEM_BUSY=9` | Identical values `1..9` | Exact match |
| `enum i915_ccmd` (`10..11`) | Absent | `GEM_EXECBUFFER2_V2=10`, `GEM_EXECBUFFER2_V3=11` (`i915_proto.h:32-33`) | Host-only extensions; guest never reads `wire_format_version` and sends only `7`, which `i915_ccmd.c:741` still serves (`ring_idx = 1 + (flags & I915_EXEC_RING_MASK)` at `:587`) |
| `i915_proto.h` structs (15) | `i915_shmem` (16 B), 9 `*_req` structs, 5 `*_rsp` structs | Byte-identical `sizeof`, `alignof`, and field `offsetof`/`sizeof` (`_V3` appends an implicit `uint32_t ring_idx` inside `payload[]`, unused for `cmd=7`) | Exact match |
| `drm_hw.h` transport structs (3) | `vdrm_shmem` (8 B), `vdrm_ccmd_req` (16 B), `vdrm_ccmd_rsp` (4 B) | Byte-identical | Exact match |
| `VIRTGPU_DRM_CONTEXT_*` macros | `MSM=1`, `AMDGPU=2`, `I915=3` | Adds `ASAHI=4`, `PANFROST=5` (`7b0f9d6a`) and `PANTHOR=6` (`main`) | `I915=3` matches |
| `virgl_renderer_capset_drm` | Header (`0..24`) and `u.intel` (`24..48`, 6 `uint32_t` PCI fields); total size `160` B without `ENABLE_DRM_AMDGPU`, `592` B in `libvdrm` | Header (`0..24`) and `u.intel` (`24..48`) identical; total size `592` B with `ENABLE_DRM_AMDGPU` (`wire_format_version = 3` at `i915_renderer.c:33`) | Safe at runtime (see F3) |
| `include/drm-uapi/i915_drm.h` | `mesa-26.2.8/include/drm-uapi/i915_drm.h` | `virgl-pin/src/drm/drm-uapi/i915_drm.h` (`0` diff lines) | Byte-identical UAPI payloads |

## Hardened Server Compatibility Matrix (`Mesa 26.2.8` vs `secnative` and `gpuhang`)

Every `I915_PARAM_*`, `DRM_I915_QUERY_*`, `I915_CONTEXT_*`, and `I915_EXEC_*` use across `iris`, `crocus`, `ANV`, `src/intel/common/`, `src/intel/dev/`, `src/intel/perf/`, and `src/intel/dev/virtio/` was audited against `secnative` `d727f05c`, `secnative` round 3 `d4a6cac1`, and `gpuhang` `d04036cd` (built with Qubes' product setting `-Ddrm-media-engines=false`).

### 1. `DRM_IOCTL_I915_GETPARAM` (`I915_CCMD_GETPARAM`)

| Parameter (ID) | Guest Mesa 26.2.8 caller (`file:line`) | `secnative d727f05c` | `secnative d4a6cac1` (R3) | `gpuhang d04036cd` |
|---|---|---|---|---|
| `I915_PARAM_HAS_EXECBUF2` (9) | `src/intel/vulkan/i915/anv_device.c:81` | Allowed | Allowed (`i915_ccmd.c:142`) | Allowed |
| `I915_PARAM_HAS_WAIT_TIMEOUT` (19) | `src/intel/vulkan/i915/anv_device.c:75` | Allowed | Allowed (`:143`) | Allowed |
| `I915_PARAM_MMAP_VERSION` (30) | `src/intel/vulkan/i915/anv_device.c:88` | Allowed | Allowed (`:144`) | Allowed |
| `I915_PARAM_REVISION` (32) | `src/intel/dev/i915/intel_device_info.c:574` | Allowed | Allowed (`:145`) | Allowed |
| `I915_PARAM_EU_TOTAL` (34) | `src/intel/dev/i915/intel_device_info.c:275` | Allowed | Allowed (`:146`) | Allowed |
| `I915_PARAM_HAS_EXEC_SOFTPIN` (37) | `src/intel/vulkan/i915/anv_device.c:94` | Allowed | Allowed (`:147`) | Allowed |
| `I915_PARAM_MMAP_GTT_VERSION` (40) | `src/intel/dev/i915/intel_device_info.c:624` | Allowed (clamped `<= 4`) | Allowed (`:148`, clamped `<= 4`) | Allowed (clamped `<= 4`) |
| `I915_PARAM_HAS_EXEC_ASYNC` (43) | `src/intel/vulkan/i915/anv_device.c:106` | Allowed | Allowed (`:149`) | Allowed |
| `I915_PARAM_HAS_EXEC_CAPTURE` (45) | `src/intel/vulkan/i915/anv_device.c:112` | Allowed | Allowed (`:150`) | Allowed |
| `I915_PARAM_SLICE_MASK` (46) | `src/intel/dev/i915/intel_device_info.c:271` | Allowed | Allowed (`:151`) | Allowed |
| `I915_PARAM_SUBSLICE_MASK` (47) | `src/intel/dev/i915/intel_device_info.c:279` | Allowed | Allowed (`:152`) | Allowed |
| `I915_PARAM_HAS_EXEC_FENCE_ARRAY` (49) | `src/intel/vulkan/i915/anv_device.c:100` | Allowed | Allowed (`:153`) | Allowed |
| `I915_PARAM_HAS_CONTEXT_ISOLATION` (50) | `src/intel/dev/i915/intel_device_info.c:630` (checked by `iris_screen.c:702`, `anv_physical_device.c:2884`) | Allowed (masked to `0x13`, bit 0 `RENDER` kept) | Allowed (`:154`, masked to `0x13`) | Allowed |
| `I915_PARAM_CS_TIMESTAMP_FREQUENCY` (51) | `src/intel/dev/i915/intel_device_info.c:567` | Allowed | Allowed (`:155`) | Allowed |
| `I915_PARAM_HAS_EXEC_TIMELINE_FENCES` (55) | `src/intel/vulkan/i915/anv_device.c:118` | Allowed | Allowed (`:156`) | Allowed |
| `I915_PARAM_HAS_USERPTR_PROBE` (56) | `src/intel/dev/i915/intel_device_info.c:628` | Allowed (`USERPTR` ioctl returns `ENODEV` in guest `:850`) | Allowed (`:157`) | Allowed |
| `I915_PARAM_PXP_STATUS` (58) | `src/intel/common/i915/intel_gem.c:281`, `src/gallium/drivers/iris/i915/iris_batch.c:108, 186` | Allowed | Allowed (`:158`) | Allowed |
| `I915_PARAM_HAS_CONTEXT_FREQ_HINT` (59) | `src/intel/dev/i915/intel_device_info.c:632` | Allowed (see F1) | Allowed (`:159`; see F1) | Allowed (see F1) |

Not sent over virtio: `I915_PARAM_CHIPSET_ID` (`4`, `src/intel/common/i915/intel_gem.c:313`, called only on non-virtio `primary_path` `master_fd` at `anv_physical_device.c:3080`) and `I915_PARAM_PERF_REVISION` (`39`, `src/intel/perf/i915/intel_perf.c:99`, skipped when `devinfo->is_virtio` at `src/intel/perf/intel_perf.c:757`).

### 2. `DRM_IOCTL_I915_QUERY` (`I915_CCMD_QUERYPARAM`)

| Query item (ID) | Guest Mesa 26.2.8 caller (`file:line`) | `secnative d727f05c` | `secnative d4a6cac1` (R3) | `gpuhang d04036cd` |
|---|---|---|---|---|
| `DRM_I915_QUERY_TOPOLOGY_INFO` (1) | `src/intel/dev/i915/intel_device_info.c:301` | Allowed | Allowed (`i915_ccmd.c:170`) | Allowed |
| `DRM_I915_QUERY_ENGINE_INFO` (2) | `src/intel/common/i915/intel_engine.c:72` (via `iris_batch.c:155`, `anv_physical_device.c:3088`) | Allowed; hides `VIDEO` and `VIDEO_ENHANCE`, keeps `RENDER`, `COPY`, `COMPUTE` | Allowed (`:171`); hides `VIDEO` and `VIDEO_ENHANCE` | Allowed |
| `DRM_I915_QUERY_MEMORY_REGIONS` (4) | `src/intel/dev/i915/intel_device_info.c:333` | Allowed | Allowed (`:172`) | Allowed |
| `DRM_I915_QUERY_HWCONFIG_BLOB` (5) | `src/intel/dev/i915/intel_device_info.c:558` | Allowed (`MAX_VCS`/`MAX_VECS` in `intel_hwconfig.c:71-72` are debug-name entries only) | Allowed (`:173`) | Allowed |
| `DRM_I915_QUERY_GEOMETRY_SUBSLICES` (6) | `src/intel/dev/i915/intel_device_info.c:307` (`verx10 >= 125`) | Allowed | Allowed (`:174`) | Allowed |
| `DRM_I915_QUERY_GUC_SUBMISSION_VERSION` (7) | `src/intel/common/i915/intel_engine.c:104` | Allowed | Allowed (`:175`) | Allowed |

When `secnative` hides `I915_ENGINE_CLASS_VIDEO` and `I915_ENGINE_CLASS_VIDEO_ENHANCE` from `DRM_I915_QUERY_ENGINE_INFO`, `iris` still gets `RENDER` (plus `COMPUTE` and `COPY` where present, `iris_batch.c:160-177`), `ANV` omits only the optional `VK_QUEUE_VIDEO_*` family (`v_count == 0` at `anv_physical_device.c:2686-2687, 2756`) while keeping its `RENDER` graphics+compute+transfer queue family (`:2721-2732`), and `crocus` does not use `ENGINE_INFO`.

### 3. Context Parameters, Engine-Map Extensions, and 32-Bit Context IDs

| Operation / parameter | Guest Mesa 26.2.8 caller (`file:line`) | `secnative` (`d727f05c` & `d4a6cac1`) | `gpuhang` (`d04036cd`) |
|---|---|---|---|
| `DRM_IOCTL_I915_GEM_CONTEXT_CREATE` (`IOCTL_SIMPLE`) | `src/intel/common/i915/intel_gem.c:38` (`crocus_bufmgr.c:1556`, `iris_batch.c:119` fallback, `anv_device.c:311` fallback) | Allowed (`user_engines = false`) | Allowed |
| `I915_CONTEXT_CREATE_FLAGS_USE_EXTENSIONS` (`GEM_CONTEXT_CREATE`) | `src/intel/common/i915/intel_gem.c:148, 256`, `src/intel/dev/virtio/i915_virtio_ccmd.c:260` | Allowed (`flags <= 3`) | Allowed |
| `I915_CONTEXT_PARAM_ENGINES` (`CREATE_EXT`) | `src/intel/common/i915/intel_gem.c:64, 124` (`iris_batch.c:192`, `anv_queue.c:72, 87`, `anv_device.c:302`), `i915_virtio_ccmd.c:277` | Allowed: `intel_gem.c:64` sets `engines_param.extensions = 0` and requests only classes reported by `ENGINE_INFO` (`RENDER`, `COPY`, `COMPUTE`) | Allowed |
| `I915_CONTEXT_PARAM_RECOVERABLE` (`CREATE_EXT` & `SETPARAM`) | `src/intel/common/i915/intel_gem.c:137, 245`, `iris_batch.c:82`, `crocus_bufmgr.c:1577`, `anv_device.c:244`, `i915_virtio_ccmd.c:275, 335` | Allowed | Allowed |
| `I915_CONTEXT_PARAM_VM` (`CREATE_EXT`, `GETPARAM`, `SETPARAM`) | `src/intel/common/i915/intel_gem.c:152`, `i915/iris_bufmgr.c:66`, `iris_batch.c:92`, `anv_device.c:144`, `i915_virtio_ccmd.c:276, 338` (plus `GEM_VM_CREATE`/`DESTROY` with `flags=0, extensions=0` at `anv_device.c:408, 415`) | Allowed | Allowed |
| `I915_CONTEXT_PARAM_PRIORITY` (`GETPARAM` & `SETPARAM`) | `iris_batch.c:56`, `crocus_bufmgr.c:1587, 1598`, `anv_device.c:64, 257`, `i915_virtio_ccmd.c:273, 336` | Allowed (`<= DEFAULT_PRIORITY`; higher priorities get `EPERM`, capping ANV at `MEDIUM` at `anv_device.c:138-142`) | Allowed (same `EPERM` cap) |
| `I915_CONTEXT_PARAM_GTT_SIZE` (`GETPARAM`) | `src/intel/dev/i915/intel_device_info.c:615`, `i915_virtio_ccmd.c:337` | Allowed (`IOCTL_SIMPLE`) | Allowed |
| `I915_CONTEXT_PARAM_PROTECTED_CONTENT` (`CREATE_EXT` & `GETPARAM`) | `src/intel/common/i915/intel_gem.c:131, 251`, `i915_virtio_ccmd.c:280`; `GETPARAM` at `iris_batch.c:228` | `CREATE_EXT` allowed; `GETPARAM` rejected locally in guest `:341-343` and ignored (`returns false`) | Same |
| `I915_CONTEXT_PARAM_SSEU` | `src/intel/perf/i915/intel_perf.c:107` | Skipped on virtio (`intel_perf.c:757`) | Skipped on virtio |
| `I915_CONTEXT_PARAM_LOW_LATENCY` (`CREATE_EXT`) | `src/intel/common/i915/intel_gem.c:143` via `anv_queue.c:70` | Off by default; rejected if `force_guc_low_latency=true` (F1) | Same (F1) |
| Context IDs & `GEM_CONTEXT_DESTROY` | `uint32_t` non-zero kernel IDs in `iris_batch.c:137-139, 191, 215`, `crocus_batch.c:209-210`, `anv_device.c:306, 311`, `anv_queue.c:76, 85`; zero-padded `destroy` at `intel_gem.c:47-50` | Allowed | Allowed (`1 <= context_id <= UINT32_MAX` at `i915_ccmd.c:595`; `pad == 0` drained and untracked at `:83-107`) |

### 4. `DRM_IOCTL_I915_GEM_EXECBUFFER2` Flags and Extensions (`I915_CCMD_GEM_EXECBUFFER2`)

| Flag / extension | Guest Mesa 26.2.8 caller (`file:line`) | Guest `i915_virtio_ccmd_execbuf.c` | `secnative` (`d727f05c` & `d4a6cac1`) | `gpuhang` (`d04036cd`) |
|---|---|---|---|---|
| Engine-map index (`0..2` in `I915_EXEC_RING_MASK`) | `src/gallium/drivers/iris/i915/iris_batch.c:216`, `src/intel/vulkan/i915/anv_queue.c:60-115`, `src/intel/vulkan/i915/anv_batch_chain.c:534, 561` | Forwarded (`:70, 90, 96`) | Allowed (`user_engines == true` at `i915_ccmd.c:87-88`) | Allowed |
| `I915_EXEC_RENDER` (`1`) | `src/gallium/drivers/crocus/crocus_batch.c:876`, `iris_batch.c:138` (fallback), `anv_queue.c:50` (fallback) | Forwarded (`:70, 90, 96`) | Allowed (`i915_ccmd.c:92`) | Allowed |
| `I915_EXEC_BLT` (`3`) | `iris_batch.c:143` (fallback), `anv_queue.c:47` (fallback) | Forwarded (`:70, 90, 96`) | Allowed (`i915_ccmd.c:93`) | Allowed |
| `I915_EXEC_BSD \| I915_EXEC_BSD_RING1` | `anv_queue.c:54` (dead legacy branch: `engine_info == NULL` exposes no video queue at `anv_physical_device.c:2786-2796`) | Forwarded (`:70, 75`) | Refused (`-Ddrm-media-engines=false`); unreachable in Mesa | Allowed |
| `I915_EXEC_NO_RELOC` | `src/gallium/drivers/iris/i915/iris_kmd_backend.c:387`, `crocus_batch.c:877`, `anv_batch_chain.c:532, 561, 682` | Forwarded (`:73, 90`) | Allowed | Allowed |
| `I915_EXEC_HANDLE_LUT` | `iris_kmd_backend.c:389`, `crocus_batch.c:879`, `anv_batch_chain.c:533, 561, 683, 978` | Forwarded (`:74, 90`) | Allowed | Allowed |
| `I915_EXEC_BATCH_FIRST` | `iris_kmd_backend.c:388`, `crocus_batch.c:878` | Forwarded (`:76, 90`) | Allowed | Allowed |
| `I915_EXEC_FENCE_ARRAY` (`WAIT` / `SIGNAL`) | `iris_kmd_backend.c:394`, `crocus_batch.c:884` (`:349, 533`, `crocus_fence.c:288, 554`), `anv_batch_chain.c:580` (`:257-258`) | Converted to `drm_virtgpu_execbuffer_syncobj` arrays and stripped from `req->flags` (`:79, 90, 137-192`) | Allowed (host adds `FENCE_IN`/`FENCE_OUT`) | Allowed (`drm_fence.c` watches up to 64 unfenced jobs before waiting) |
| `I915_EXEC_USE_EXTENSIONS` + `DRM_I915_GEM_EXECBUFFER_EXT_TIMELINE_FENCES` | `src/intel/vulkan/i915/anv_batch_chain.c:72, 577` | Converted to timeline `in_syncobjs`/`out_syncobjs` and stripped from `req->flags` (`:79, 90, 121-192`) | Allowed | Allowed |

## Checked and holds

- Recipe minimality, AMD/RADV preservation, and release ordering (`613c5b6`, `1485c62`, `5dcc239`): `recipe/edit-spec.py` adds only `-Dintel-virtio-experimental=true` to `%meson`, sets `Release: %{autorelease}.gpuvirtio3`, and updates `%changelog`, while preserving `-Damdgpu-virtio=true` and `Patch10: 0001-radv-amdgpu-keep-CPU-visible-BOs-exportable-with-vir.patch`. Confirmed in `L/mesa/rpmbuild/BUILD/mesa-26.2.8-build/mesa-26.2.8/src/amd/vulkan/winsys/amdgpu/radv_amdgpu_bo.c` (`ws->info.is_virtio` patch applied) and in `L/mesa/rpmbuild/SRPMS/mesa-26.2.8-1.fc44.gpuvirtio3.src.rpm` (embedded `mesa.spec` and `Patch10` are byte-identical to `recipe/`, `R/logs/verify/`). All three commits carry the expected author, commit-subject prefix, and `Co-authored-by` trailer with no `Signed-off-by` and no unmasked hostnames or IP addresses. Every non-LFS entry in `components/guest-mesa/SHA256SUMS` and all 14 entries in `evidence/intel-virtio/rpms-SHA256SUMS.txt` match (`R/logs/gv-sha256sums.txt`, `R/logs/verify/rpms-sha256-check.txt`).
- Built RPMs contain `iris`, `crocus`, and `ANV` compiled and linked with `HAVE_INTEL_VIRTIO` (and keep `radeonsi`/`RADV` with `HAVE_AMDGPU_VIRTIO`): Top-level `meson.build:350-353` appends `-DHAVE_INTEL_VIRTIO` to `pre_args`. Verified in `compile_commands.json` (`4/4` `src/intel/dev/virtio/`, `10/10` `src/intel/dev/`, `19/19` `src/intel/common/`, `63/63` `iris`, `47/47` `crocus`, `172/172` `ANV`, plus `iris_drm_winsys.c`, `crocus_drm_winsys.c`, and `pipe_loader_drm.c`, alongside `3/3` `src/amd/common/virtio/` and `109/109` `RADV` with `-DHAVE_AMDGPU_VIRTIO`). Cross-checked beyond string markers by inspecting `.a` object symbol references and disassembling the stripped RPM binaries against their `-debuginfo` symbol tables (`R/logs/probe3.out`, `R/logs/probe4.out`): in `libgallium-26.2.8.so`, `intel_virtio_init_fd` (`0xd9a280`) is called directly by `iris_screen_create` (`0x177d2b3`) and `crocus_screen_create` (`0x1e2134d`), and `iris_drm_probe_nctx` (`0xe06eb0`) and `crocus_drm_probe_nctx` (`0xfd4850`) are present; in `libvulkan_intel.so`, `intel_virtio_init_fd` (`0x543950`) is called directly by `anv_physical_device_try_create` (`0x5d8f9`); `libvulkan_radeon.so` and `libgallium-26.2.8.so` retain all 25 `amdvgpu_*` functions.
- Re-run of verify scripts and negative controls in `R` (`R/logs/verify/`):
  - `build-config.sh` on `L/mesa/{rpmbuild,rpms}` (read-only): `rc=0`, `MESA_BUILD_CONFIG_PASS`; single-file mutant removing `-DHAVE_INTEL_VIRTIO` from one `crocus` entry in `compile_commands.json` (`R/logs/verify/build-config-mutant-no-crocus-flag.txt`): `rc=1`.
  - `feature-vs-stock.sh` on `L/mesa/rpms` (`gpuvirtio3`, against freshly downloaded signed Fedora 44 `26.2.8-1.fc44` packages): `rc=0`, `MESA_FEATURE_VS_STOCK_PASS`; negative control on `L/r9-mesa` (`amdvirtio2`): `rc=1`, `FAIL: the AMD and Intel virtio markers are not exactly in the rebuilt libraries`.
  - `release-order.sh` on `allgpu/intel`'s `recipe/edit-spec.py`: `rc=0`, `RELEASE_ORDER_PASS` (`26.2.8-1.fc44.gpuvirtio3 > 26.2.8-1.fc44`, `26.2.8-2.fc44.gpuvirtio3 > 26.2.8-2.fc44`, and `26.2.8-1.fc44.gpuvirtio3 > 26.2.8-1.fc44.amdvirtio2`, all `rpmdev-vercmp` exit `11`); negative control on `0d40d34`'s `edit-spec.py`: `rc=1`, `RELEASE_ORDER_FAIL` (`==` against `26.2.8-1.fc44.amdvirtio2`, exit `0`).
- Gen9.5 graphics version and PCI ID tables: Confirmed in host `virglrenderer` (`7b0f9d6a` and `main` `9dd17211`, `src/drm/drm_renderer.c:84, 112` and `src/drm/i915/i915_renderer.c:17-49`: binds by driver name `"i915"` with no generation gate) and guest `Mesa 26.2.8`: `iris_drm_probe_nctx` (`src/gallium/winsys/iris/drm/iris_drm_winsys.c:66`) rejects only `ver < 8 || CHV`, `iris_bufmgr_get_for_fd` (`src/gallium/drivers/iris/iris_bufmgr.c:2661-2673`) rejects only `ver < 9` (`#ifndef INTEL_USE_ELK`), and `anv_physical_device_try_create` (`src/intel/vulkan/anv_physical_device.c:2840-2874`) rejects only `ver < 9` or `ver > 30`. Both `iris` and `ANV` resolve PCI IDs through `src/intel/dev/intel_device_info.c:1539`, which includes `include/pci_ids/iris_pci_ids.h`: Kaby Lake GT2 `0x5912` (`:64`, plus P630 `0x591a`/`0x591d` at `:66, 68`) maps to `intel_device_info_kbl_gt2` (`KBL_CONFIG` -> `GFX9_FEATURES`, `.ver = 9` at `intel_device_info.c:535, 691, 719`), and Coffee Lake GT2 Xeon E-2288G UHD P630 `0x3e94`/`0x3e96`/`0x3e9a` (plus UHD 630 `0x3e91`/`0x3e92`/`0x3e98`/`0x3e9b`, `:85-91`) maps to `intel_device_info_cfl_gt2` (`CFL_CONFIG` -> `GFX9_FEATURES`, `.ver = 9` at `:535, 768, 787`). Upstream's Tiger Lake+ tested-hardware caveat and the Gen9.5 fallback label are stated accurately in `HANDOFF.md`.
