# Upstream note: let the host say when mappable RADV memory must stay exportable

Design only. Nothing here is implemented or tested.

## The problem in short

Some VMMs map a host blob into the guest by exporting its GPU object as a dma-buf. Qubes' GPU server does this, as do Xen and any VMM whose GPU device runs in another process. amdgpu never exports an object created with `AMDGPU_GEM_CREATE_VM_ALWAYS_VALID`. RADV creates its CPU-visible private memory that way whenever the host offers VM_ALWAYS_VALID. So on such a VMM, `vkMapMemory` fails and a swapchain cannot be created.

The Qubes guest patch fixes this with an unconditional rule: with virtio, CPU-visible memory is not made VM_ALWAYS_VALID. It stays in the winsys' global BO list for its whole life instead.

## Why upstream will want a capability bit

An in-process VMM does not need the rule. It maps VM_ALWAYS_VALID objects directly, through `DRM_AMDGPU_GEM_MMAP` in `virgl_renderer_resource_map()`. That is why virglrenderer started advertising `has_vm_always_valid`. For such a VMM, the unconditional rule only adds cost: every submission then carries and validates the global BO list. Maintainers raised this objection in virglrenderer issue 665.

Only the host knows how it maps blobs. So the host should say so, and the guest should apply the rule only then.

## Proposed design

### Wire format: one bit in the amdgpu capset

`struct virgl_renderer_capset_drm`, `u.amdgpu`, today:

```
uint32_t address32_hi;
uint32_t has_vm_always_valid : 1;
uint32_t __pad : 31;
```

Proposed: take one pad bit.

```
uint32_t address32_hi;
uint32_t has_vm_always_valid : 1;
uint32_t mappable_bos_need_export : 1;
uint32_t __pad : 30;
```

- Meaning: the host maps a host blob only from a dma-buf export of its object. Memory that the guest maps must therefore stay exportable.
- Size and offsets do not change.
- An old host sends 0: virglrenderer keeps the capset in a zero-initialised static (`src/drm/drm_renderer.c:41`) and clears it when a probe fails.
- The header exists twice and both copies change together: virglrenderer `src/drm_hw.h` and Mesa `src/virtio/virtio-gpu/drm_hw.h`.

### virglrenderer: the VMM sets the bit

virglrenderer cannot tell how its embedder maps blobs, so the VMM must say so.

- `src/virglrenderer.h`: a new init flag, for example `VIRGL_RENDERER_MAP_NEEDS_EXPORT`. `(1 << 15)` is the next free bit in the tree read (`VIRGL_RENDERER_USE_GUEST_VRAM` is `1 << 14`).
- `src/virglrenderer.c`: `virgl_renderer_init()` passes the flag on when it calls `drm_renderer_init()`. Today that function takes only the fd (`src/drm/drm_renderer.c:92`), so it gains a flags argument or reads the flag from the renderer state.
- `src/drm/amdgpu/amdgpu_renderer.c`: `amdgpu_renderer_probe()` already sets `capset->u.amdgpu.has_vm_always_valid = 1`. It also sets `mappable_bos_need_export` when the flag is on.

### rutabaga_gfx: a builder option

- `rutabaga_utils.rs`: `VirglRendererFlags` gets a setter for the new flag, next to `use_drm()` and `use_external_blob()`.
- `rutabaga_core.rs`: `RutabagaBuilder` gets a setter, next to `set_use_egl()` and the others, that VMMs call.
- `generated/virgl_renderer_bindings.rs`: the new constant.
- Rutabaga does not parse the capset. It passes it through.

### Qubes GPU server

- `vhost-device-gpu/src/renderer.rs`: the `RutabagaBuilder` call sets the new option. The server always maps host blobs from an export (patch 0050).

### Mesa

- `src/amd/common/virtio/amdgpu_virtio.c`: a getter next to `amdvgpu_has_vm_always_valid()`, returning `dev->vdev->caps.u.amdgpu.mappable_bos_need_export`.
- `src/amd/common/ac_gpu_info.h`: a new `struct radeon_info` field next to `has_vm_always_valid`, for example `virtio_mappable_bos_need_export`. It is false on bare metal.
- `src/amd/common/ac_linux_drm.c`: `ac_drm_query_has_vm_always_valid()` also fills the new field for virtio devices.
- `src/amd/common/ac_gpu_info.c`: `ac_print_gpu_info()` prints it, as it prints `has_vm_always_valid`.
- `src/amd/vulkan/winsys/amdgpu/radv_amdgpu_bo.c`: in `radv_amdgpu_winsys_bo_create()`, the demotion tests the new field instead of `ws->info.is_virtio`. The rest of the Qubes patch stays as it is: the `always_in_global_list` flag, the global-list add with its failure path, and the `buffer_make_resident()` guard.
- radeonsi needs nothing. It uses no VM_ALWAYS_VALID without user queues (`src/gallium/winsys/amdgpu/drm/amdgpu_winsys.c:74-76`).

## Old and new hosts and guests

| Guest | Host | What happens |
|---|---|---|
| new | new, bit set (exporting VMM) | CPU-visible memory stays exportable, so mapping works. Memory without CPU access stays VM_ALWAYS_VALID. |
| new | new or old, bit clear (in-process VMM) | Behaviour as today: all private memory is VM_ALWAYS_VALID, mapped in process. No added cost. |
| new | old exporting VMM (no bit) | Behaviour as today, so `vkMapMemory` still fails. The host must be updated. |
| old | new, bit set | The old guest ignores the bit, so `vkMapMemory` still fails. The guest must be updated. |

The host side and the guest side are both needed, as with the Qubes patches today. Server patch 0050 is independent of this design. It lets the server create blobs of objects it cannot export, and it maps only blobs created with USE_MAPPABLE.

## For Qubes R4.3

Keep the unconditional `ws->info.is_virtio` rule in the Qubes guest Mesa package. Every Qubes GPU server maps through an export, and the rule needs no change to the wire format. Switch to the capability bit once virglrenderer, rutabaga and Mesa accept it, and once the Qubes server sets it.

## Open questions for upstream

- The bit could sit in the common part of the drm capset instead of `u.amdgpu`, if other native contexts (msm, i915) meet the same export rule.
- Mesa could trust the bit only from a known host version: the drm capset carries `version_major` and `version_minor`.
