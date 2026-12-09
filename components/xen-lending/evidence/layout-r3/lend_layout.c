/*
 * Frozen memory lending layouts (PLAN.md A17).  Compile-only: every
 * _Static_assert must hold for -m64 and -m32.  -DNEGATIVE_CONTROL adds an
 * assertion that is false, to show that a wrong layout fails the build.
 */
#include <stddef.h>
#include <stdint.h>
#include <xen/xen.h>
#include <xen/memory.h>
#include <xen/trace.h>
#include <xen/hvm/dm_op.h>
#include <xen/hvm/ioreq.h>

#define SIZE(t, n)    _Static_assert(sizeof(t) == (n), "sizeof " #t)
#define OFF(t, f, n)  _Static_assert(offsetof(t, f) == (n), "offsetof " #t "." #f)
#define VAL(x, n)     _Static_assert((x) == (n), #x)

SIZE(struct xen_dm_op_create_ioreq_server, 6);
OFF(struct xen_dm_op_create_ioreq_server, handle_bufioreq, 0);
OFF(struct xen_dm_op_create_ioreq_server, flags, 1);
OFF(struct xen_dm_op_create_ioreq_server, pad, 2);
OFF(struct xen_dm_op_create_ioreq_server, id, 4);
SIZE(((struct xen_dm_op_create_ioreq_server *)0)->pad, 2);

SIZE(struct xen_dm_op_lend_revoke, 24);
OFF(struct xen_dm_op_lend_revoke, id, 0);
OFF(struct xen_dm_op_lend_revoke, pad, 2);
OFF(struct xen_dm_op_lend_revoke, nr, 4);
OFF(struct xen_dm_op_lend_revoke, first_gfn, 8);
OFF(struct xen_dm_op_lend_revoke, epoch, 16);

SIZE(struct xen_dm_op_ioreq_server_range, 24);
OFF(struct xen_dm_op_ioreq_server_range, type, 4);
OFF(struct xen_dm_op_ioreq_server_range, start, 8);
OFF(struct xen_dm_op_ioreq_server_range, end, 16);

SIZE(union xen_add_to_physmap_batch_extra, 2);
OFF(struct xen_add_to_physmap_batch, u, 6);
OFF(struct xen_add_to_physmap_batch, u.lend_flags, 6);

SIZE(struct ioreq, 32);

VAL(XEN_DMOP_create_ioreq_server, 1);
VAL(XEN_DMOP_IOREQ_SERVER_LENDING, 1);
VAL(XEN_DMOP_map_io_range_to_ioreq_server, 3);
VAL(XEN_DMOP_unmap_io_range_from_ioreq_server, 4);
VAL(XEN_DMOP_IO_RANGE_LEND, 3);
VAL(XEN_DMOP_lend_revoke, 21);
VAL(XENMEM_add_to_physmap_batch, 23);
VAL(XENMAPSPACE_lend, 6);
VAL(XEN_LEND_F_WRITABLE, 1);
VAL(XEN_LEND_F_CACHE_MASK, 6);
VAL(XEN_LEND_F_CACHE_WB, 0);
VAL(XEN_LEND_F_CACHE_WC, 2);
VAL(XEN_LEND_F_CACHE_UC, 4);
VAL(IOREQ_TYPE_FAULT, 9);
VAL(IOREQ_FAULT_INVALID, 0);
VAL(IOREQ_FAULT_RETRY, 1);
VAL(IOREQ_FAULT_FAIL, 2);
VAL(TRC_MEM_LEND_OPEN, 0x0010f020);
VAL(TRC_MEM_LEND_FAULT_DONE, 0x0010f029);

#ifdef NEGATIVE_CONTROL
SIZE(struct xen_dm_op_lend_revoke, 48);
#endif

int lend_layout_checked;
