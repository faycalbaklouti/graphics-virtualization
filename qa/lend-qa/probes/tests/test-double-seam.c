/* TEST DOUBLE of lq_open_device, lq_ioctl and lq_mmap: records each ioctl's bytes; no device, hypervisor or hugetlb
 * page is touched. */
#include <drm/i915_drm.h>
#include <drm/nouveau_drm.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/ioctl.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#include "../common.h"
#include "../uapi/xen-privcmd-lend.h"
#include "../xen-abi.h"
#include "test-double.h"

struct lq_double lq_double;

int lq_open_device(const char *path, int flags)
{
	(void)path;
	if (lq_double.open_errno) {
		errno = lq_double.open_errno;
		lq_double.open_errno = 0;
		return -1;
	}
	return open(lq_double.device ? lq_double.device : "/dev/null", flags | O_CLOEXEC);
}

/* The TEST DOUBLE's Xen for a grant-table op (see test-double.h) */
static void grant_op(const struct privcmd_hypercall *call)
{
	void *op = (void *)(uintptr_t)call->arg[1];
	uint32_t ref;

	if (call->op != LQ_HYPERVISOR_grant_table_op)
		return;
	if (call->arg[0] == LQ_GNTTABOP_get_version) {
		((struct lq_gnttab_get_version *)op)->version = lq_double.gnt_version;
		return;
	}
	if (call->arg[0] == LQ_GNTTABOP_unmap_grant_ref) {
		memcpy(lq_double.gnt_ops[1], op, sizeof(struct lq_gnttab_unmap_grant_ref));
		((struct lq_gnttab_unmap_grant_ref *)op)->status = 0;
		return;
	}
	if (call->arg[0] == LQ_GNTTABOP_map_grant_ref) {
		struct lq_gnttab_map_grant_ref *m = op;

		memcpy(lq_double.gnt_ops[0], m, sizeof *m);
		m->status = lq_double.gnt_status;
		m->handle = 42;
		ref = m->ref;
	} else if (call->arg[0] == LQ_GNTTABOP_copy) {
		struct lq_gnttab_copy *c = op;

		memcpy(lq_double.gnt_ops[2], c, sizeof *c);
		c->status = lq_double.gnt_status;
		ref = (uint32_t)c->source.gmfn;
	} else {
		return;
	}
	if (lq_double.resource_addr && ref < 4096 / sizeof(struct lq_grant_entry_v1)) {
		uint8_t *entry = lq_double.resource_addr + ref * sizeof(struct lq_grant_entry_v1);

		memcpy(lq_double.gnt_entry, entry, sizeof lq_double.gnt_entry);
		if (lq_double.gnt_leave_reading)
			((struct lq_grant_entry_v1 *)(void *)entry)->flags |= LQ_GTF_reading;
	}
}

void lq_cpuid(uint32_t leaf, uint32_t subleaf, uint32_t regs[4])
{
	(void)subleaf;
	memset(regs, 0, 4 * sizeof regs[0]);
	if (lq_double.cpuid_base && leaf == lq_double.cpuid_base) {
		regs[0] = leaf + 5;
		regs[1] = 0x566e6558u;	/* "XenVMMXenVMM" */
		regs[2] = 0x65584d4du;
		regs[3] = 0x4d4d566eu;
	} else if (lq_double.cpuid_base && leaf == lq_double.cpuid_base + 4) {
		regs[0] = lq_double.cpuid_flags;
		regs[2] = lq_double.cpuid_domid;
	}
}

int lq_ioctl(int fd, unsigned long request, void *arg)
{
	size_t size = _IOC_SIZE(request);

	lq_double.calls++;
	lq_double.last_request = request;
	memset(lq_double.last_arg, 0, sizeof lq_double.last_arg);
	memcpy(lq_double.last_arg, arg, size < sizeof lq_double.last_arg ? size : sizeof lq_double.last_arg);
	if (lq_double.calls <= LQ_DOUBLE_HISTORY) {
		lq_double.requests[lq_double.calls - 1] = request;
		memcpy(lq_double.args[lq_double.calls - 1], lq_double.last_arg, sizeof lq_double.last_arg);
		lq_double.fds[lq_double.calls - 1] = fd;
	}
	if (fd < 0) {
		errno = EBADF;
		return -1;
	}
	if (lq_double.fail_errno) {
		errno = lq_double.fail_errno;
		lq_double.fail_errno = 0;
		return -1;
	}
	if (lq_double.fail_call && lq_double.calls == lq_double.fail_call) {
		errno = lq_double.fail_call_errno;
		return -1;
	}
	if (request == IOCTL_PRIVCMD_MMAP_RESOURCE) {
		lq_double.resource_addr = (uint8_t *)(uintptr_t)((struct privcmd_mmap_resource *)arg)->addr;
		if (lq_double.resource)
			memcpy(lq_double.resource_addr, lq_double.resource, 4096);
	}
	if (request == IOCTL_PRIVCMD_MMAPBATCH_V2)
		lq_double.batch_frame = *((struct privcmd_mmapbatch_v2 *)arg)->arr;
	if (request == IOCTL_PRIVCMD_MMAPBATCH_V2 && lq_double.frame_err)
		*((struct privcmd_mmapbatch_v2 *)arg)->err = lq_double.frame_err;
	if (request == IOCTL_PRIVCMD_HYPERCALL)
		grant_op(arg);
	if (request == DRM_IOCTL_I915_GEM_CREATE)
		((struct drm_i915_gem_create *)arg)->handle = lq_double.calls;
	if (request == DRM_IOCTL_NOUVEAU_GEM_NEW) {
		struct drm_nouveau_gem_new *n = arg;
		n->info.handle = lq_double.calls;
		n->info.map_handle = 0;
		if (lq_double.nouveau_override) {
			if (lq_double.nouveau_ret_size)
				n->info.size = lq_double.nouveau_ret_size;
			n->info.domain = lq_double.nouveau_ret_domain;
			n->info.tile_mode = lq_double.nouveau_ret_tile_mode;
			n->info.tile_flags = lq_double.nouveau_ret_tile_flags;
		}
	}
	if (request == DRM_IOCTL_I915_GEM_EXECBUFFER2)
		memcpy(lq_double.exec_object, (void *)(uintptr_t)((struct drm_i915_gem_execbuffer2 *)arg)->buffers_ptr,
		       sizeof(struct drm_i915_gem_exec_object2));
	if (request == IOCTL_PRIVCMD_HYPERCALL && lq_double.next_result < lq_double.nr_results)
		return lq_double.results[lq_double.next_result++];
	return request == IOCTL_PRIVCMD_LEND_OPEN ? open("/dev/null", O_RDWR | O_CLOEXEC) : 0;
}

/* Records the flags; a test container has no hugetlb pages, so the mapping is ordinary memory, whose frames the test's
 * fake pagemap describes. */
void *lq_mmap(void *addr, size_t len, int prot, int flags, int fd, off_t off)
{
	lq_double.mmap_flags = flags;
	if (lq_double.mmap_errno) {
		errno = lq_double.mmap_errno;
		lq_double.mmap_errno = 0;
		return MAP_FAILED;
	}
	return mmap(addr, len, prot, flags & ~(MAP_HUGETLB | MAP_HUGE_2MB), fd, off);
}
