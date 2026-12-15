/* allgpu (PLAN A3): S06's i915 commands. `bo-i915` makes an i915 GEM object in system memory with a write-back CPU
 * mapping; `gpu-batch` is the lender's GPU work between S06's two moves on an Intel host: one batch that writes
 * nothing, from a BO of its own on a render fd of its own; `hold-i915` is the displacement's part that takes order-0
 * reclaimable pages (RAW-FORMAT.md 2.1, S06). */
#include "probe.h"

#include <drm/i915_drm.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#define LQ_MI_NOOP 0u
#define LQ_MI_BATCH_BUFFER_END (0x0au << 23)	/* MI_INSTR(0x0a, 0), Linux gt/intel_gpu_commands.h */

void lq_i915_batch(uint32_t batch[2])
{
	batch[0] = LQ_MI_BATCH_BUFFER_END;
	batch[1] = LQ_MI_NOOP;
}

static int i915_bo(int fd, uint64_t bytes, uint32_t *handle, uint64_t *offset)
{
	struct drm_i915_gem_create create = { .size = bytes };

	if (lq_ioctl(fd, DRM_IOCTL_I915_GEM_CREATE, &create) < 0)
		return errno;
	*handle = create.handle;
	struct drm_i915_gem_mmap_offset map = { .handle = create.handle, .flags = I915_MMAP_OFFSET_WB };
	if (lq_ioctl(fd, DRM_IOCTL_I915_GEM_MMAP_OFFSET, &map) < 0)
		return errno;
	*offset = map.offset;
	return 0;
}

int cmd_bo_i915(struct lq_probe *p, int argc, char **argv)
{
	uint64_t bytes, offset = 0;
	uint32_t handle = 0;
	int err = 0;

	if (argc != 3 || !lq_parse_name(argv[1]) || lq_buf_get(p, argv[1]) || p->nbufs == LQ_MAX_BUFS
	    || !lq_parse_u64(argv[2], (uint64_t)LQ_MAX_PAGES * LQ_PAGE, &bytes) || bytes == 0 || bytes % LQ_PAGE)
		return lq_usage(p, "bo-i915 NAME BYTES (new name, page multiple)");
	if (p->render_fd < 0 && (p->render_fd = lq_open_device(p->render_path, O_RDWR)) < 0)
		err = errno;
	if (!err)
		err = i915_bo(p->render_fd, bytes, &handle, &offset);
	if (!err) {
		struct lq_buf *b = &p->bufs[p->nbufs++];
		*b = (struct lq_buf){ .fd = p->render_fd, .pages = bytes / LQ_PAGE, .map_offset = offset, .is_bo = true,
				      .handle = handle };
		strcpy(b->name, argv[1]);
	}
	fprintf(p->out, "BO name=%s bytes=%" PRIu64 " domain=system handle=%u fd=%d", argv[1], bytes, handle,
		p->render_fd);
	lq_result(p, err);
	return 0;
}

/* allgpu (review 3 F1): PAGES i915 objects of one page each on the render fd, each mapped write-back and written once so
 * that i915 gives it its page, and all kept until the probe exits. i915 makes its objects on its huge=within_size mount
 * (Linux v7.3.7 gem/i915_gem_shmem.c:672-676), where an object of one page gets an order-0 page with the mapping's
 * GFP_HIGHUSER | __GFP_RECLAIMABLE (:566), as a lent BO's refault does, while a larger object gets huge folios, which
 * never come from that per-CPU list. */
int cmd_hold_i915(struct lq_probe *p, int argc, char **argv)
{
	uint64_t pages, held = 0;
	int err = 0;

	if (argc != 2 || !lq_parse_u64(argv[1], LQ_MAX_PAGES, &pages) || pages == 0)
		return lq_usage(p, "hold-i915 PAGES");
	if (p->render_fd < 0 && (p->render_fd = lq_open_device(p->render_path, O_RDWR)) < 0)
		err = errno;
	while (!err && held < pages) {
		uint64_t offset = 0;
		uint32_t handle = 0;

		err = i915_bo(p->render_fd, LQ_PAGE, &handle, &offset);
		if (err)
			break;
		uint32_t *cpu = lq_mmap(NULL, LQ_PAGE, PROT_READ | PROT_WRITE, MAP_SHARED, p->render_fd, (off_t)offset);
		if (cpu == MAP_FAILED) {
			err = errno;
			break;
		}
		*(volatile uint32_t *)cpu = (uint32_t)held;
		munmap(cpu, LQ_PAGE);
		held++;
	}
	fprintf(p->out, "HOLD pages=%" PRIu64 " held=%" PRIu64, pages, held);
	lq_result(p, err);
	return 0;
}

static int batch_submit(int fd, uint32_t handle)
{
	struct drm_i915_gem_exec_object2 obj = { .handle = handle };
	struct drm_i915_gem_execbuffer2 eb = { .buffers_ptr = (uintptr_t)&obj, .buffer_count = 1,
		.batch_len = 2 * sizeof(uint32_t), .flags = I915_EXEC_RENDER };

	if (lq_ioctl(fd, DRM_IOCTL_I915_GEM_EXECBUFFER2, &eb) < 0)
		return errno;
	struct drm_i915_gem_wait wait = { .bo_handle = handle, .timeout_ns = 5000000000 };
	return lq_ioctl(fd, DRM_IOCTL_I915_GEM_WAIT, &wait) < 0 ? errno : 0;
}

int cmd_gpu_batch(struct lq_probe *p, int argc, char **argv)
{
	uint64_t offset = 0;
	uint32_t handle = 0;

	(void)argv;
	if (argc != 1)
		return lq_usage(p, "gpu-batch");
	/* Its own fd: a context and page tables made on the lent BO's fd would count in that fd's fdinfo, which S06 reads
	 * for the lent BO alone (Linux i915_drm_client.c show_meminfo()) */
	int fd = lq_open_device(p->render_path, O_RDWR);
	int err = fd < 0 ? errno : i915_bo(fd, LQ_PAGE, &handle, &offset);
	if (!err) {
		uint32_t *cpu = mmap(NULL, LQ_PAGE, PROT_WRITE, MAP_SHARED, fd, (off_t)offset);
		if (cpu == MAP_FAILED) {
			err = errno;
		} else {
			lq_i915_batch(cpu);
			munmap(cpu, LQ_PAGE);
		}
	}
	if (!err)
		err = batch_submit(fd, handle);
	if (handle) {
		struct drm_gem_close gem_close = { .handle = handle };
		int closed = lq_ioctl(fd, DRM_IOCTL_GEM_CLOSE, &gem_close) < 0 ? errno : 0;
		err = err ? err : closed;
	}
	if (fd >= 0)
		close(fd);
	fprintf(p->out, "GPU_BATCH handle=%u", handle);
	lq_result(p, err);
	return 0;
}
