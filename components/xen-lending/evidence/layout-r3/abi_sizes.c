/*
 * ABI size probe: each object's size is a layout value, read back with
 * nm -S so that -m32 objects need not be run.  Existing structures must
 * have the same values on the unpatched and the patched tree.
 */
#include <stddef.h>
#include <stdint.h>
#include <xen/xen.h>
#include <xen/memory.h>
#include <xen/hvm/dm_op.h>
#include <xen/hvm/ioreq.h>

#define V(name, v) const char name[(v) + 1];

V(sz_xen_dm_op, sizeof(struct xen_dm_op))
V(off_xen_dm_op_u, offsetof(struct xen_dm_op, u))
V(sz_create_ioreq_server, sizeof(struct xen_dm_op_create_ioreq_server))
V(off_create_ioreq_server_id, offsetof(struct xen_dm_op_create_ioreq_server, id))
V(sz_ioreq_server_range, sizeof(struct xen_dm_op_ioreq_server_range))
V(sz_add_to_physmap_batch, sizeof(struct xen_add_to_physmap_batch))
V(off_add_to_physmap_batch_u, offsetof(struct xen_add_to_physmap_batch, u))
V(off_add_to_physmap_batch_idxs, offsetof(struct xen_add_to_physmap_batch, idxs))
V(off_add_to_physmap_batch_errs, offsetof(struct xen_add_to_physmap_batch, errs))
V(sz_add_to_physmap_batch_extra, sizeof(union xen_add_to_physmap_batch_extra))
V(sz_ioreq, sizeof(struct ioreq))
V(sz_shared_iopage, sizeof(struct shared_iopage))
