/* SPDX-License-Identifier: MIT */
/*
 * privcmd memory-lending UAPI for lend-qa's probes (RAW-FORMAT.md 2.3).
 *
 * Origin: PLAN.md section 2 as amended by A11 and A22 (2026-12-09); the lending definitions equal
 * the privcmd lane's include/uapi/xen/privcmd.h (branch lending, commit 6ced75c76b17), which
 * `./check contract` compares. The ioctl numbers are a draft, not allocated upstream.
 *
 * The structures are repeated here, together with the existing privcmd ones from Linux's
 * include/uapi/xen/privcmd.h (MIT licence terms), because Fedora's kernel-headers lack
 * <xen/interface/xen.h>, which that header includes.
 */
#ifndef LEND_QA_XEN_PRIVCMD_LEND_H
#define LEND_QA_XEN_PRIVCMD_LEND_H

#include <stddef.h>
#include <linux/ioctl.h>
#include <linux/types.h>

typedef __u16 lq_domid_t;

struct privcmd_hypercall {
	__u64 op;
	__u64 arg[5];
};

struct privcmd_mmapbatch_v2 {
	unsigned int num;
	lq_domid_t dom;
	__u64 addr;
	const unsigned long *arr;
	int *err;
};

/* XENMEM_acquire_resource through privcmd: map frames idx.. of resource type/id of domain dom at addr, a mapping of
 * this privcmd file (upstream include/uapi/xen/privcmd.h) */
struct privcmd_mmap_resource {
	lq_domid_t dom;
	__u32 type;
	__u32 id;
	__u32 idx;
	__u64 num;
	__u64 addr;
};

#define IOCTL_PRIVCMD_HYPERCALL _IOC(_IOC_NONE, 'P', 0, sizeof(struct privcmd_hypercall))
#define IOCTL_PRIVCMD_MMAPBATCH_V2 _IOC(_IOC_NONE, 'P', 4, sizeof(struct privcmd_mmapbatch_v2))
#define IOCTL_PRIVCMD_RESTRICT _IOC(_IOC_NONE, 'P', 6, sizeof(lq_domid_t))
#define IOCTL_PRIVCMD_MMAP_RESOURCE _IOC(_IOC_NONE, 'P', 7, sizeof(struct privcmd_mmap_resource))
_Static_assert(sizeof(struct privcmd_mmap_resource) == 32, "privcmd_mmap_resource is 32 bytes");
_Static_assert(offsetof(struct privcmd_mmap_resource, num) == 16, "num at 16");

struct privcmd_lend_open {
	__u16 dom;
	__u16 flags;		/* must be 0 */
	__u32 reserved;		/* must be 0 */
	__aligned_u64 first_gfn;
	__aligned_u64 nr;
};

#define PRIVCMD_LEND_SLOT_ADD    1
#define PRIVCMD_LEND_SLOT_DELETE 2
#define PRIVCMD_LEND_F_WRITE     (1U << 0)

struct privcmd_lend_slot {
	__u32 op;		/* PRIVCMD_LEND_SLOT_ADD or _DELETE */
	__u32 slot;		/* caller-chosen id */
	__u32 flags;		/* PRIVCMD_LEND_F_WRITE; a DELETE passes 0 here and in gfn, nr, userspace_addr */
	__u32 reserved;		/* must be 0 */
	__aligned_u64 gfn;
	__aligned_u64 nr;
	__aligned_u64 userspace_addr;
};

#define IOCTL_PRIVCMD_LEND_OPEN _IOW('P', 11, struct privcmd_lend_open)
#define IOCTL_PRIVCMD_LEND_SLOT _IOW('P', 12, struct privcmd_lend_slot)

_Static_assert(sizeof(struct privcmd_lend_open) == 24, "privcmd_lend_open is 24 bytes");
_Static_assert(offsetof(struct privcmd_lend_open, first_gfn) == 8, "first_gfn at 8");
_Static_assert(offsetof(struct privcmd_lend_open, nr) == 16, "nr at 16");
_Static_assert(sizeof(struct privcmd_lend_slot) == 40, "privcmd_lend_slot is 40 bytes");
_Static_assert(offsetof(struct privcmd_lend_slot, gfn) == 16, "gfn at 16");
_Static_assert(offsetof(struct privcmd_lend_slot, userspace_addr) == 32, "userspace_addr at 32");

#endif
