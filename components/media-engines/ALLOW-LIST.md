# Info-query allow-lists of the native contexts

virglrenderer forwards to the kernel only the info queries, firmware types, i915 parameters and i915 query items that Mesa 26.2.8 sends through a native context. Anything else gets EINVAL before the kernel sees it, with `-Ddrm-media-engines` off and on. Patches 0009 (amdgpu, `7ac49451`) and 0010 (i915, `d4a6cac1`) make the lists; patch 0011 (`35de3f34`) changes the answer to one allowed i915 parameter (HAS_CONTEXT_FREQ_HINT, below).

## How the lists were made

- Source: the Mesa 26.2.8 release tarball (sha256 `58878dbad3a4bf7e…`), checked equal to the `mesa-26.2.8` tag checkout in the 8 directories that hold the guest drivers (`diff -rq`: 0 differences each). The listing script and its output are not published.
- Every `AMDGPU_INFO_*`, `I915_PARAM_*` and `DRM_I915_QUERY_*` name outside the uapi headers was followed to its call path. An ID is on a list only when a guest driver sends it through the native context.
- amdgpu route: the `ac_drm_*` functions call `amdvgpu_query_info()` when `dev->is_virtio` (`src/amd/common/ac_linux_drm.c:561-563` and the same three lines in each function), which sends `AMDGPU_CCMD_QUERY_INFO` (`src/amd/common/virtio/amdgpu_virtio.c:25-47`).
- Intel route: `intel_ioctl()` always calls `intel_virtio_ioctl()` (`src/intel/common/intel_gem.h:82-90`), which turns GETPARAM and QUERY into ccmds (`src/intel/dev/virtio/i915_virtio_ccmd.c:778-784`) for file descriptors registered with `intel_virtio_init_fd()`; iris (`iris_screen.c:681`), crocus (`crocus_screen.c:555`) and ANV (`anv_physical_device.c:2840`) register theirs, hasvk does not.

Paths below are under `src/amd/` or `src/intel/` unless they start with `src/`.

## amdgpu: DRM_AMDGPU_INFO queries (18)

| Query | ID | Where Mesa 26.2.8 sends it |
|---|---|---|
| HW_IP_INFO | 0x02 | common/ac_linux_drm.c:614; common/virtio/amdgpu_virtio_device.c:163 |
| HW_IP_COUNT | 0x03 | common/ac_linux_drm.c:596 |
| TIMESTAMP | 0x05 | vulkan/winsys/amdgpu/radv_amdgpu_winsys.c:40; src/gallium/winsys/amdgpu/drm/amdgpu_winsys.c:212 |
| FW_VERSION | 0x0e | common/ac_linux_drm.c:635 |
| NUM_BYTES_MOVED | 0x0f | radv_amdgpu_winsys.c:43; amdgpu_winsys.c:223 |
| VRAM_USAGE | 0x10 | common/ac_linux_drm.c:782 |
| GTT_USAGE | 0x11 | common/ac_linux_drm.c:791 |
| VRAM_GTT | 0x14 | common/ac_linux_drm.c:763 |
| READ_MMR_REG | 0x15 | common/ac_linux_drm.c:576 (GB_ADDR_CONFIG at init, ac_linux_drm.c:730) |
| DEV_INFO | 0x16 | common/ac_gpu_info.c:1493; common/virtio/amdgpu_virtio_device.c:151 |
| VIS_VRAM_USAGE | 0x17 | common/ac_linux_drm.c:779 |
| NUM_EVICTIONS | 0x18 | radv_amdgpu_winsys.c:46; amdgpu_winsys.c:226 |
| MEMORY | 0x19 | common/ac_gpu_info.c:1581 |
| SENSOR | 0x1D | common/ac_linux_drm.c:810 |
| NUM_VRAM_CPU_PAGE_FAULTS | 0x1E | radv_amdgpu_winsys.c:49; amdgpu_winsys.c:229 |
| VIDEO_CAPS | 0x21 | common/ac_linux_drm.c:827 |
| MAX_IBS | 0x22 | common/ac_gpu_info.c:1673 |
| GPUVM_FAULT | 0x23 | common/ac_linux_drm.c:844 |

Firmware types of FW_VERSION (6): GFX_ME 0x04 (`common/ac_gpu_info.c:1521`), GFX_MEC 0x08 (`:1528`), GFX_PFP 0x05 (`:1535`), VCN 0x0e (`:1543`), VCE 0x01 (`:1555`), UVD 0x02 (`:1564`). VCN, VCE and UVD stay hidden from the guest unless built with the media option, as before. Every other type, including the unassigned 0x00 and 0x09, gets -EINVAL.

Named by Mesa but not sent through the native context, so refused: ACCEL_WORKING (RADV sends it to the primary node, `vulkan/radv_physical_device.c:2626-2631`) and UQ_FW_AREAS (`common/ac_linux_drm.c:654-674` has no virtio branch; it calls `drm_ioctl_write()` on the device fd). Also refused: CRTC_FROM_ID, GDS_CONFIG, VCE_CLOCK_TABLE, VBIOS, NUM_HANDLES, VRAM_LOST_COUNTER, RAS_ENABLED_FEATURES, the gaps and anything above 0x24.

## i915: GETPARAM parameters (18)

| Parameter | ID | Where Mesa 26.2.8 asks for it |
|---|---|---|
| HAS_EXECBUF2 | 9 | vulkan/i915/anv_device.c:81 |
| HAS_WAIT_TIMEOUT | 19 | vulkan/i915/anv_device.c:75 |
| MMAP_VERSION | 30 | vulkan/i915/anv_device.c:88 |
| REVISION | 32 | dev/i915/intel_device_info.c:574 |
| EU_TOTAL | 34 | dev/i915/intel_device_info.c:275 |
| HAS_EXEC_SOFTPIN | 37 | vulkan/i915/anv_device.c:94 |
| MMAP_GTT_VERSION | 40 | dev/i915/intel_device_info.c:624 |
| HAS_EXEC_ASYNC | 43 | vulkan/i915/anv_device.c:106 |
| HAS_EXEC_CAPTURE | 45 | vulkan/i915/anv_device.c:112 |
| SLICE_MASK | 46 | dev/i915/intel_device_info.c:271 |
| SUBSLICE_MASK | 47 | dev/i915/intel_device_info.c:279 |
| HAS_EXEC_FENCE_ARRAY | 49 | vulkan/i915/anv_device.c:100 |
| HAS_CONTEXT_ISOLATION | 50 | dev/i915/intel_device_info.c:630 |
| CS_TIMESTAMP_FREQUENCY | 51 | dev/i915/intel_device_info.c:567 |
| HAS_EXEC_TIMELINE_FENCES | 55 | vulkan/i915/anv_device.c:118 |
| HAS_USERPTR_PROBE | 56 | dev/i915/intel_device_info.c:628 |
| PXP_STATUS | 58 | common/i915/intel_gem.c:281; src/gallium/drivers/iris/i915/iris_batch.c:108, 186 |
| HAS_CONTEXT_FREQ_HINT | 59 | dev/i915/intel_device_info.c:632 (the guest gets 0, see below) |

SLICE_MASK, SUBSLICE_MASK and EU_TOTAL are the fallback when TOPOLOGY_INFO fails (`dev/i915/intel_device_info.c:268-292`).

HAS_CONTEXT_FREQ_HINT reaches the kernel, but since `35de3f34` the guest gets the value 0, the answer of a kernel whose GPU takes no frequency hints (a kernel that does not know the parameter still answers EINVAL). With 1 and the drirc option `force_guc_low_latency` on, ANV adds `I915_CONTEXT_PARAM_LOW_LATENCY` to its contexts (`vulkan/i915/anv_queue.c:68-70`), which neither guest Mesa's virtio layer (`dev/virtio/i915_virtio_ccmd.c:283-285`) nor the native context passes on, so `vkCreateDevice` failed. Refusing the parameter would give Mesa the same answer, but Mesa asks for it at every iris, crocus and ANV start, and a refused parameter is logged at error level.

Named by Mesa but not sent through the native context, so refused: CHIPSET_ID (ANV asks the primary node, `vulkan/anv_physical_device.c:3080`; otherwise hasvk, i915g and tools), PERF_REVISION (only from `i915_oa_metrics_available()`, which `perf/intel_perf.c:757` skips on virtio), CMD_PARSER_VERSION (hasvk), HAS_EXEC_FENCE (a tool). HAS_EXEC_NO_RELOC, HAS_EXEC_HANDLE_LUT and HAS_EXEC_BATCH_FIRST appear only in a comment (`src/gallium/drivers/iris/iris_screen.c:693-700`), and HAS_BSD, HAS_BSD2, HAS_VEBOX, HAS_BLT and HUC_STATUS only in the noop DRM shim or not at all.

## i915: QUERY items (6)

| Item | ID | Where Mesa 26.2.8 asks for it |
|---|---|---|
| TOPOLOGY_INFO | 1 | dev/i915/intel_device_info.c:301 |
| ENGINE_INFO | 2 | common/i915/intel_engine.c:72 |
| MEMORY_REGIONS | 4 | dev/i915/intel_device_info.c:333 |
| HWCONFIG_BLOB | 5 | dev/i915/intel_device_info.c:558 |
| GEOMETRY_SUBSLICES | 6 | dev/i915/intel_device_info.c:307 |
| GUC_SUBMISSION_VERSION | 7 | common/i915/intel_engine.c:104 |

Refused: PERF_CONFIG (3, only in the noop DRM shim), 0, and anything from 8 up.

## Native contexts' own needs

None beyond these lists. The guest layers' own queries (DEV_INFO and HW_IP_INFO in `amdgpu_virtio_device.c:151, 163`) are on the amdgpu list, the Intel layer asks virtio-gpu parameters with its own ioctl, and virglrenderer's own capset queries use its file descriptor directly, not the ccmd path.

## Not covered

- Sub-types of allowed queries: SENSOR types (Mesa asks only GPU_TEMP, GFX_SCLK and GFX_MCLK; the kernel also offers load and power readings), READ_MMR_REG register offsets (the kernel's own per-ASIC list decides), and i915 query flags.
- The list is checked against Mesa 26.2.8 by code reading. Real Mesa guests have not run against this build; a bare-metal run would show it.
