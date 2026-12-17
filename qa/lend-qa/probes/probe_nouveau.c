/* allgpu (round 9, updated round 10 REVIEW-9 F4): S06's nouveau N4 commands. `bo-nouveau` and `hold-nouveau`
 * allocate only buffers that the host may map under DESIGN-v3.md N4: GART-only, mappable, exportable (no NO_SHARE),
 * PTE kind 0 and tile mode 0, after VM_INIT on the render fd (RAW-FORMAT.md 2.1, S06). Output lines report the
 * kernel-returned req.info fields, verify req.info.size == bytes, and close the GEM handle on size mismatch or mmap
 * failure. */
#include "probe.h"

#include <drm/drm.h>
#include <drm/nouveau_drm.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#define LQ_NOUVEAU_VA_USER_END (1ull << 39)
#define LQ_NOUVEAU_VA_KERNEL_SIZE (1ull << 39)
#define LQ_NOUVEAU_N4_DOMAIN (NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_MAPPABLE)

static void nouveau_gem_close(int fd, uint32_t handle)
{
	if (fd >= 0 && handle != 0) {
		struct drm_gem_close close_req = { .handle = handle };
		(void)lq_ioctl(fd, DRM_IOCTL_GEM_CLOSE, &close_req);
	}
}

static const char *nouveau_domain_name(uint32_t domain)
{
	uint32_t mem = domain & (NOUVEAU_GEM_DOMAIN_VRAM | NOUVEAU_GEM_DOMAIN_GART);
	if (mem == NOUVEAU_GEM_DOMAIN_GART)
		return "gart";
	if (mem == NOUVEAU_GEM_DOMAIN_VRAM)
		return "vram";
	if (mem == (NOUVEAU_GEM_DOMAIN_VRAM | NOUVEAU_GEM_DOMAIN_GART))
		return "vram+gart";
	return "none";
}

static void nouveau_print_attrs(FILE *out, const struct drm_nouveau_gem_info *info)
{
	const char *domain = nouveau_domain_name(info->domain);
	unsigned kind = (info->tile_flags >> 8) & 0xffu;
	unsigned tile_mode = info->tile_mode;
	int exportable = (info->domain && !(info->domain & NOUVEAU_GEM_DOMAIN_NO_SHARE)) ? 1 : 0;
	fprintf(out, " domain=%s kind=%u tile_mode=%u exportable=%d", domain, kind, tile_mode, exportable);
}

static int nouveau_open_vm(struct lq_probe *p)
{
	if (p->render_fd < 0 && (p->render_fd = lq_open_device(p->render_path, O_RDWR)) < 0)
		return errno;
	if (!p->nouveau_vm_init) {
		struct drm_nouveau_vm_init vm = {
			.kernel_managed_addr = LQ_NOUVEAU_VA_USER_END,
			.kernel_managed_size = LQ_NOUVEAU_VA_KERNEL_SIZE,
		};
		if (lq_ioctl(p->render_fd, DRM_IOCTL_NOUVEAU_VM_INIT, &vm) < 0)
			return errno;
		p->nouveau_vm_init = true;
	}
	return 0;
}

static int nouveau_bo_n4(int fd, uint64_t bytes, struct drm_nouveau_gem_info *out)
{
	struct drm_nouveau_gem_new req = {
		.info = {
			.size = bytes,
			.domain = LQ_NOUVEAU_N4_DOMAIN,
			.tile_mode = 0,
			.tile_flags = 0,
		},
		.channel_hint = 0,
		.align = LQ_PAGE,
	};

	memset(out, 0, sizeof *out);
	if (lq_ioctl(fd, DRM_IOCTL_NOUVEAU_GEM_NEW, &req) < 0)
		return errno;
	*out = req.info;
	if (req.info.size != bytes) {
		nouveau_gem_close(fd, req.info.handle);
		out->handle = 0;
		return EIO;
	}
	return 0;
}

int cmd_bo_nouveau(struct lq_probe *p, int argc, char **argv)
{
	uint64_t size;
	struct drm_nouveau_gem_info info;
	int err = 0;

	if (argc != 3 || !lq_parse_name(argv[1]) || lq_buf_get(p, argv[1]) || p->nbufs == LQ_MAX_BUFS
	    || !lq_parse_u64(argv[2], (uint64_t)LQ_MAX_PAGES * LQ_PAGE, &size) || size == 0 || size % LQ_PAGE)
		return lq_usage(p, "bo-nouveau NAME BYTES (new name, page multiple)");
	memset(&info, 0, sizeof info);
	err = nouveau_open_vm(p);
	if (!err)
		err = nouveau_bo_n4(p->render_fd, size, &info);
	if (!err) {
		struct lq_buf *b = &p->bufs[p->nbufs++];
		*b = (struct lq_buf){ .fd = p->render_fd, .pages = size / LQ_PAGE, .map_offset = info.map_handle,
				      .is_bo = true, .handle = info.handle };
		strcpy(b->name, argv[1]);
	}
	fprintf(p->out, "BO name=%s bytes=%" PRIu64, argv[1], (uint64_t)(info.size ? info.size : size));
	nouveau_print_attrs(p->out, &info);
	fprintf(p->out, " handle=%u fd=%d", info.handle, p->render_fd);
	lq_result(p, err);
	return 0;
}

/* Allocates one N4-compliant GART-only untiled exportable nouveau buffer of PAGES pages, maps it
 * MAP_SHARED, touches every page so TTM populates its RAM pages, and holds the mapping and GEM
 * handle until the probe exits. */
int cmd_hold_nouveau(struct lq_probe *p, int argc, char **argv)
{
	uint64_t pages, bytes, held = 0, len = 0;
	struct drm_nouveau_gem_info info;
	uintptr_t addr = 0;

	if (argc != 2 || !lq_parse_u64(argv[1], LQ_MAX_PAGES, &pages) || pages == 0)
		return lq_usage(p, "hold-nouveau PAGES");
	bytes = pages * LQ_PAGE;
	memset(&info, 0, sizeof info);
	int err = nouveau_open_vm(p);
	if (!err)
		err = nouveau_bo_n4(p->render_fd, bytes, &info);
	if (!err) {
		uint8_t *cpu = lq_mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, p->render_fd, (off_t)info.map_handle);
		if (cpu == MAP_FAILED) {
			err = errno;
			nouveau_gem_close(p->render_fd, info.handle);
		} else {
			for (uint64_t i = 0; i < pages; i++)
				*(volatile uint32_t *)(cpu + i * LQ_PAGE) = (uint32_t)i;
			held = pages;
			addr = (uintptr_t)cpu;
			len = bytes;
		}
	}
	fprintf(p->out, "HOLD pages=%" PRIu64 " held=%" PRIu64, pages, held);
	nouveau_print_attrs(p->out, &info);
	fprintf(p->out, " addr=0x%" PRIxPTR " len=%" PRIu64, addr, len);
	lq_result(p, err);
	return 0;
}
