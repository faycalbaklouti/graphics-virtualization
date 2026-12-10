/*
 * The part of Xen's public ABI that lend-guest's hcall command uses, x86_64 layouts, from
 * xen/include/public/{xen,version,memory,grant_table}.h of Xen staging 2886b63d.
 */
#ifndef LEND_QA_XEN_ABI_H
#define LEND_QA_XEN_ABI_H

#include <stdint.h>

#define LQ_HYPERVISOR_memory_op 12
#define LQ_HYPERVISOR_xen_version 17
#define LQ_HYPERVISOR_grant_table_op 20
#define LQ_DOMID_SELF 0x7FF0u
#define LQ_XENVER_extraversion 1
#define LQ_XENMEM_decrease_reservation 1
#define LQ_XENMEM_current_reservation 3
#define LQ_XENMEM_populate_physmap 6
#define LQ_GNTTABOP_copy 5

struct lq_xen_memory_reservation {
	uint64_t extent_start;	/* guest handle of xen_pfn_t */
	uint64_t nr_extents;
	uint32_t extent_order;
	uint32_t mem_flags;
	uint16_t domid;
};

struct lq_gnttab_copy_ptr {
	uint64_t gmfn;		/* union with grant_ref_t ref */
	uint16_t domid;
	uint16_t offset;
};

struct lq_gnttab_copy {
	struct lq_gnttab_copy_ptr source, dest;
	uint16_t len;
	uint16_t flags;		/* 0: both sides are GMFNs */
	int16_t status;
};

_Static_assert(sizeof(struct lq_xen_memory_reservation) == 32, "xen_memory_reservation is 32 bytes");
_Static_assert(sizeof(struct lq_gnttab_copy) == 40, "gnttab_copy is 40 bytes");

#endif
