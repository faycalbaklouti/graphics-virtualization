/* TEST DOUBLE of the device seam (common.h): no /dev/xen, no GPU, no hypervisor. */
#ifndef LEND_QA_TEST_DOUBLE_H
#define LEND_QA_TEST_DOUBLE_H

#include <stdint.h>

enum { LQ_DOUBLE_HISTORY = 32 };

struct lq_double {
	unsigned long last_request;
	uint8_t last_arg[64];
	unsigned calls;
	int fail_errno;		/* the next lq_ioctl fails with this errno, then it is cleared */
	unsigned long requests[LQ_DOUBLE_HISTORY];	/* calls 1..LQ_DOUBLE_HISTORY since the last memset */
	uint8_t args[LQ_DOUBLE_HISTORY][64];
	int results[LQ_DOUBLE_HISTORY];	/* IOCTL_PRIVCMD_HYPERCALL calls 1..nr_results return these, later ones 0 */
	unsigned nr_results, next_result;
	int open_errno;		/* the next lq_open_device fails with this errno, then it is cleared */
	const char *device;	/* what lq_open_device opens instead of /dev/null (which cannot be mapped), if set */
	int frame_err;		/* what IOCTL_PRIVCMD_MMAPBATCH_V2 writes as the first frame's error, if not 0 */
	unsigned long batch_frame;	/* and the frame it was asked for */
	unsigned fail_call;	/* lq_ioctl call number fail_call (1-based) fails with fail_call_errno, if set */
	int fail_call_errno;
	/* The peer form's Xen: GNTTABOP_get_version answers gnt_version; map and copy answer gnt_status (a map handle
	 * 42); unmap answers 0. gnt_ops holds the last map, unmap and copy as issued, gnt_entry the grant entry the
	 * last map or copy named, as it was then. IOCTL_PRIVCMD_MMAP_RESOURCE fills its page from resource. */
	uint32_t gnt_version;
	int16_t gnt_status;
	int gnt_leave_reading;	/* map and copy leave GTF_reading set in the entry they named, as a Xen still using it */
	uint8_t gnt_ops[3][40];
	uint8_t gnt_entry[8];
	const void *resource;
	uint8_t *resource_addr;
	uint32_t cpuid_base, cpuid_flags, cpuid_domid;	/* lq_cpuid: Xen's leaves at cpuid_base, if set */
	int mmap_flags;		/* lq_mmap: the flags of the last call */
	int mmap_errno;		/* the next lq_mmap fails with this errno, then it is cleared */
	/* allgpu: the fd of calls 1..LQ_DOUBLE_HISTORY; DRM_IOCTL_I915_GEM_CREATE answers the call's number as the handle;
	 * DRM_IOCTL_I915_GEM_EXECBUFFER2 keeps the first exec object it names, as issued */
	int fds[LQ_DOUBLE_HISTORY];
	uint8_t exec_object[64];
	int nouveau_override;
	uint64_t nouveau_ret_size;
	uint32_t nouveau_ret_domain, nouveau_ret_tile_mode, nouveau_ret_tile_flags;
};

extern struct lq_double lq_double;

#endif
