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
/* The peer form (guest_hcall.c, lq_guest_peer): xen/include/public/{version,grant_table,memory}.h and
 * arch-x86/cpuid.h */
#define LQ_XENVER_version 0
#define LQ_GNTTABOP_map_grant_ref 0
#define LQ_GNTTABOP_unmap_grant_ref 1
#define LQ_GNTTABOP_get_version 10
#define LQ_GNTCOPY_source_gref (1u << 0)
#define LQ_GNTMAP_host_map (1u << 1)
#define LQ_GNTMAP_readonly (1u << 2)
#define LQ_GTF_permit_access (1u << 0)
#define LQ_GTF_readonly (1u << 2)
#define LQ_GTF_reading (1u << 3)
#define LQ_GTF_writing (1u << 4)
#define LQ_GNTST_okay 0
#define LQ_GNTTAB_NR_RESERVED_ENTRIES 8
#define LQ_XENMEM_resource_grant_table 1
#define LQ_XENMEM_resource_grant_table_id_shared 0
#define LQ_XEN_HVM_CPUID_DOMID_PRESENT (1u << 4)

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

struct lq_gnttab_map_grant_ref {
	uint64_t host_addr;
	uint32_t flags;		/* GNTMAP_* */
	uint32_t ref;
	uint16_t dom;
	int16_t status;
	uint32_t handle;
	uint64_t dev_bus_addr;
};

struct lq_gnttab_unmap_grant_ref {
	uint64_t host_addr;
	uint64_t dev_bus_addr;
	uint32_t handle;
	int16_t status;
};

struct lq_gnttab_get_version {
	uint16_t dom;
	uint16_t pad;
	uint32_t version;
};

/* One entry of a version 1 grant table */
struct lq_grant_entry_v1 {
	uint16_t flags;		/* GTF_* */
	uint16_t domid;		/* the domain the grant is for */
	uint32_t frame;
};

_Static_assert(sizeof(struct lq_xen_memory_reservation) == 32, "xen_memory_reservation is 32 bytes");
_Static_assert(sizeof(struct lq_gnttab_map_grant_ref) == 32, "gnttab_map_grant_ref is 32 bytes");
_Static_assert(sizeof(struct lq_gnttab_unmap_grant_ref) == 24, "gnttab_unmap_grant_ref is 24 bytes");
_Static_assert(sizeof(struct lq_gnttab_get_version) == 8, "gnttab_get_version is 8 bytes");
_Static_assert(sizeof(struct lq_grant_entry_v1) == 8, "grant_entry_v1 is 8 bytes");
_Static_assert(sizeof(struct lq_gnttab_copy) == 40, "gnttab_copy is 40 bytes");

#endif
