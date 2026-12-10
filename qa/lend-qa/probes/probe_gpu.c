/* gpu-use: the lender's own GPU work on a BO. amdgpu validates every BO a submission names into its preferred
 * domain, so a BO that was evicted from VRAM moves back there (RAW-FORMAT.md 2.1, S06). */
#include "probe.h"

#include <drm/amdgpu_drm.h>
#include <errno.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>

enum { LQ_IB_DWORDS = 16 };
#define LQ_IB_VA 0x100000000ull		/* above AMDGPU_VA_RESERVED_BOTTOM, below the GMC hole */
#define LQ_PKT3_NOP(count) ((3u << 30) | (((count) & 0x3fffu) << 16) | (0x10u << 8))

void lq_gfx_nop_ib(uint32_t *ib, unsigned dwords)
{
	ib[0] = LQ_PKT3_NOP(dwords - 2);
	memset(ib + 1, 0, (dwords - 1) * sizeof *ib);
}

static int gpu_ioctl(struct lq_probe *p, unsigned long request, void *arg)
{
	return lq_ioctl(p->render_fd, request, arg) < 0 ? errno : 0;
}

static int ib_create(struct lq_probe *p, uint32_t *handle)
{
	union drm_amdgpu_gem_create create = { .in = { .bo_size = LQ_PAGE, .alignment = LQ_PAGE,
		.domains = AMDGPU_GEM_DOMAIN_GTT, .domain_flags = AMDGPU_GEM_CREATE_CPU_ACCESS_REQUIRED } };
	int err = gpu_ioctl(p, DRM_IOCTL_AMDGPU_GEM_CREATE, &create);
	if (err)
		return err;
	*handle = create.out.handle;
	union drm_amdgpu_gem_mmap map = { .in = { .handle = *handle } };
	err = gpu_ioctl(p, DRM_IOCTL_AMDGPU_GEM_MMAP, &map);
	void *cpu = err ? MAP_FAILED : mmap(NULL, LQ_PAGE, PROT_WRITE, MAP_SHARED, p->render_fd, (off_t)map.out.addr_ptr);
	if (!err && cpu == MAP_FAILED)
		err = errno;
	if (!err) {
		lq_gfx_nop_ib(cpu, LQ_IB_DWORDS);
		munmap(cpu, LQ_PAGE);
	}
	return err;
}

static int submit(struct lq_probe *p, uint32_t ctx, uint32_t ib_handle, uint32_t bo_handle)
{
	struct drm_amdgpu_cs_chunk_ib ib = { .ip_type = AMDGPU_HW_IP_GFX, .va_start = LQ_IB_VA, .ib_bytes = LQ_IB_DWORDS * 4 };
	struct drm_amdgpu_bo_list_entry list[2] = { { .bo_handle = ib_handle }, { .bo_handle = bo_handle } };
	struct drm_amdgpu_bo_list_in bos = { .bo_number = 2, .bo_info_size = sizeof list[0], .bo_info_ptr = (uintptr_t)list };
	struct drm_amdgpu_cs_chunk chunks[2] = {
		{ .chunk_id = AMDGPU_CHUNK_ID_IB, .length_dw = sizeof ib / 4, .chunk_data = (uintptr_t)&ib },
		{ .chunk_id = AMDGPU_CHUNK_ID_BO_HANDLES, .length_dw = sizeof bos / 4, .chunk_data = (uintptr_t)&bos } };
	uint64_t chunk_ptrs[2] = { (uintptr_t)&chunks[0], (uintptr_t)&chunks[1] };
	union drm_amdgpu_cs cs = { .in = { .ctx_id = ctx, .num_chunks = 2, .chunks = (uintptr_t)chunk_ptrs } };
	int err = gpu_ioctl(p, DRM_IOCTL_AMDGPU_CS, &cs);
	if (err)
		return err;
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	union drm_amdgpu_wait_cs wait = { .in = { .handle = cs.out.handle, .ip_type = AMDGPU_HW_IP_GFX, .ctx_id = ctx,
		.timeout = (uint64_t)now.tv_sec * 1000000000u + (uint64_t)now.tv_nsec + 5000000000u } };
	err = gpu_ioctl(p, DRM_IOCTL_AMDGPU_WAIT_CS, &wait);
	return err ? err : wait.out.status ? ETIMEDOUT : 0;
}

static int submit_mapped(struct lq_probe *p, uint32_t ctx, uint32_t ib_handle, uint32_t bo_handle)
{
	struct drm_amdgpu_gem_va va = { .handle = ib_handle, .operation = AMDGPU_VA_OP_MAP,
		.flags = AMDGPU_VM_PAGE_READABLE | AMDGPU_VM_PAGE_EXECUTABLE, .va_address = LQ_IB_VA, .map_size = LQ_PAGE };
	int err = gpu_ioctl(p, DRM_IOCTL_AMDGPU_GEM_VA, &va);
	if (err)
		return err;
	err = submit(p, ctx, ib_handle, bo_handle);
	va.operation = AMDGPU_VA_OP_UNMAP;
	int unmap = gpu_ioctl(p, DRM_IOCTL_AMDGPU_GEM_VA, &va);
	return err ? err : unmap;
}

int cmd_gpu_use(struct lq_probe *p, int argc, char **argv)
{
	struct lq_buf *b;

	if (argc != 2 || !(b = lq_buf_get(p, argv[1])) || !b->is_bo)
		return lq_usage(p, "gpu-use NAME (a BO)");
	union drm_amdgpu_ctx ctx = { .in = { .op = AMDGPU_CTX_OP_ALLOC_CTX } };
	int err = gpu_ioctl(p, DRM_IOCTL_AMDGPU_CTX, &ctx);
	if (!err) {
		uint32_t id = ctx.out.alloc.ctx_id, ib = 0;
		err = ib_create(p, &ib);
		if (!err)
			err = submit_mapped(p, id, ib, b->handle);
		if (ib) {
			struct drm_gem_close close = { .handle = ib };
			int closed = gpu_ioctl(p, DRM_IOCTL_GEM_CLOSE, &close);
			err = err ? err : closed;
		}
		union drm_amdgpu_ctx done = { .in = { .op = AMDGPU_CTX_OP_FREE_CTX, .ctx_id = id } };
		int freed = gpu_ioctl(p, DRM_IOCTL_AMDGPU_CTX, &done);
		err = err ? err : freed;
	}
	fprintf(p->out, "GPU_USE name=%s handle=%u", b->name, b->handle);
	lq_result(p, err);
	return 0;
}
