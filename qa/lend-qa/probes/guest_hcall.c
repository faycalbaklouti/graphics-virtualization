#include "guest.h"

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#include "common.h"
#include "uapi/xen-privcmd-lend.h"
#include "xen-abi.h"

/*
 * copy-in hands XENMEM_current_reservation the domid_t at byte 6 of the page: bits 48-63 of pattern word 0, the
 * generation. S08's lender writes generation 0x7ff0 (DOMID_SELF) into every lent page, so a Xen that read a lent page
 * would answer with the borrower's own reservation instead of failing.
 */
enum { LQ_COPY_IN_OFFSET = 6, LQ_EXTENT_PAGES = 512 };
/*
 * The ordinary-RAM extent of decrease, populate and populate-2m: a fixed 2 MiB-aligned address below 2 GiB, free in the
 * static lend-guest and under ASan, so a 2 MiB extent can be one hugetlb page (R6-R59) and the unit test can describe
 * it in a fake pagemap.
 */
#define LQ_RAM_EXTENT ((uintptr_t)0x40000000u)
#define LQ_PFN_MASK ((1ull << 55) - 1)

/*
 * What one hcall did (RAW-FORMAT.md 2.2). rc is the last hypercall's own result: the extent count of a reservation op,
 * the return value of the others, -errno when the ioctl failed. Nothing is folded into another value. A step that
 * failed before any hypercall could be issued is reported as setup, never as a result, and lend-guest then exits 1.
 */
struct lq_hcall {
	const char *setup;	/* open, alloc, mlock, mmap, pagemap or hugepage; NULL when the hypercall was issued */
	int err;		/* the setup step's errno; 0 if no system call failed */
	long rc;
	char steps[48];		/* reservation ops: <call>:<result> for each hypercall, in order */
	int refill;		/* populate-2m on RAM after a short 2 MiB populate: pages populated back one by one; -1 if none */
};

static void setup_failed(struct lq_hcall *h, const char *step, int err)
{
	h->setup = step;
	h->err = err;
}

static long hypercall(int fd, uint64_t op, uint64_t a0, uint64_t a1, uint64_t a2)
{
	struct privcmd_hypercall call = { .op = op, .arg = { a0, a1, a2, 0, 0 } };
	long rc = lq_ioctl(fd, IOCTL_PRIVCMD_HYPERCALL, &call);

	return rc < 0 ? -errno : rc;
}

/*
 * GFN of the first page of [va, va + pages), if every page is present and the frames are one run aligned to its
 * length. Otherwise 0 and a setup failure: pagemap (unreadable, the first page not present, or no frame numbers:
 * pagemap shows them only to CAP_SYS_ADMIN) or hugepage (not one aligned run of present frames).
 */
static uint64_t extent_gfn(struct lq_hcall *h, const char *pagemap, const void *va, unsigned pages)
{
	uint64_t entry[LQ_EXTENT_PAGES], first;
	size_t len = pages * sizeof entry[0];
	int fd = open(pagemap, O_RDONLY | O_CLOEXEC);
	ssize_t got = fd < 0 ? -1 : pread(fd, entry, len, (off_t)((uintptr_t)va / LQ_PAGE * sizeof entry[0]));
	int err = got < 0 ? errno : 0;

	if (fd >= 0)
		close(fd);
	if (got != (ssize_t)len || !(entry[0] >> 63) || !(entry[0] & LQ_PFN_MASK)) {
		setup_failed(h, "pagemap", err);
		return 0;
	}
	first = entry[0] & LQ_PFN_MASK;
	for (unsigned i = 1; i < pages && first; i++)
		if (!(entry[i] >> 63) || (entry[i] & LQ_PFN_MASK) != first + i)
			first = 0;
	if (!first || first % pages) {
		setup_failed(h, "hugepage", 0);
		return 0;
	}
	return first;
}

/* One XENMEM reservation hypercall on one extent of the probe's own domain: extents done (0 or 1), or -errno. */
static long reserve(int fd, int cmd, uint64_t gfn, unsigned order)
{
	uint64_t frame = gfn;
	struct lq_xen_memory_reservation r = { .extent_start = (uintptr_t)&frame, .nr_extents = 1, .extent_order = order,
					       .domid = LQ_DOMID_SELF };

	return hypercall(fd, LQ_HYPERVISOR_memory_op, (uint64_t)cmd, (uintptr_t)&r, 0);
}

static long step(struct lq_hcall *h, int fd, int cmd, uint64_t gfn, unsigned order)
{
	size_t n = strlen(h->steps);

	h->rc = reserve(fd, cmd, gfn, order);
	snprintf(h->steps + n, sizeof h->steps - n, "%s%s:%ld", n ? "," : "",
		 cmd == LQ_XENMEM_decrease_reservation ? "decrease" : "populate", h->rc);
	return h->rc;
}

/*
 * The ordinary-RAM control of decrease, populate and populate-2m: hand an extent of this process's own RAM back to Xen
 * first, then populate the same GFNs again, so the domain's tot_pages never exceeds max_pages. Each call should
 * complete its one extent, and populate runs only after the decrease completed.
 */
static void ram_cycle(struct lq_hcall *h, int fd, const char *pagemap, unsigned order, int *unchanged)
{
	size_t len = (size_t)LQ_PAGE << order;
	uint8_t before[64];
	/* R6-R59: a 2 MiB extent is the hugetlb page the borrower reserved at boot (hugepagesz=2M hugepages=1). A
	 * transparent huge page needs a free 2 MiB block at fault time, which a 400 MiB qube may not have. */
	int huge = order ? MAP_HUGETLB | MAP_HUGE_2MB : 0;
	uint8_t *extent = lq_mmap((void *)LQ_RAM_EXTENT, len, PROT_READ | PROT_WRITE,
				  MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE | huge, -1, 0);
	uint64_t gfn;

	if (extent == MAP_FAILED) {
		setup_failed(h, order ? "hugepage" : "mmap", errno);	/* ENOMEM: no free hugetlb page */
		return;
	}
	memset(extent, 0x5a, len);
	memcpy(before, extent, sizeof before);
	if (mlock(extent, len)) {
		setup_failed(h, "mlock", errno);
	} else if ((gfn = extent_gfn(h, pagemap, extent, 1u << order))
		   && step(h, fd, LQ_XENMEM_decrease_reservation, gfn, order) == 1
		   && step(h, fd, LQ_XENMEM_populate_physmap, gfn, order) != 1 && order) {
		/* The extent stays this process's RAM: without a free 2 MiB run, give the frames back one at a time. */
		h->refill = 0;
		for (uint64_t i = 0; i < (1ull << order); i++)
			h->refill += reserve(fd, LQ_XENMEM_populate_physmap, gfn + i, 0) == 1;
	}
	*unchanged = memcmp(before, extent, sizeof before) == 0;
	munlock(extent, len);
	munmap(extent, len);
}

int lq_guest_hcall(FILE *out, const struct lq_guest_paths *paths, struct lq_window *w, const char *op, uint64_t page,
		   int ram)
{
	int fd = open(paths->privcmd, O_RDWR | O_CLOEXEC), open_err = errno;
	uint8_t *scratch = aligned_alloc(LQ_PAGE, 2 * LQ_PAGE), before[64];
	/* The window is never loaded from or stored to here: a CPU access would fault a revoked page back in. */
	uint8_t *window = (uint8_t *)(uintptr_t)(w->map + page * LQ_PAGE_WORDS), *target = ram ? scratch : window;
	uint64_t window_gfn = w->base / LQ_PAGE + page;
	struct lq_hcall h = { .refill = -1 };
	int grant = strcmp(op, "grant-copy") == 0;
	int unchanged = 1, copy = grant || strcmp(op, "copy-out") == 0 || strcmp(op, "copy-in") == 0;
	int16_t status = 0;

	if (fd < 0) {
		setup_failed(&h, "open", open_err);
	} else if (!scratch) {
		setup_failed(&h, "alloc", ENOMEM);
	} else if (mlock(scratch, 2 * LQ_PAGE)) {
		setup_failed(&h, "mlock", errno);
	} else {
		memset(scratch, 0x5a, 2 * LQ_PAGE);
		*(uint16_t *)(scratch + LQ_COPY_IN_OFFSET) = LQ_DOMID_SELF;
		memcpy(before, scratch, sizeof before);
		if (strcmp(op, "copy-out") == 0) {
			h.rc = hypercall(fd, LQ_HYPERVISOR_xen_version, LQ_XENVER_extraversion, (uintptr_t)target, 0);
		} else if (strcmp(op, "copy-in") == 0) {
			/* The domain's tot_pages on success (xen/common/memory.c XENMEM_current_reservation), printed as is. */
			h.rc = hypercall(fd, LQ_HYPERVISOR_memory_op, LQ_XENMEM_current_reservation,
					 (uintptr_t)(target + LQ_COPY_IN_OFFSET), 0);
		} else if (grant) {
			struct lq_gnttab_copy gc = { .source = { .domid = LQ_DOMID_SELF },
						     .dest = { .domid = LQ_DOMID_SELF }, .len = 64 };

			gc.source.gmfn = ram ? extent_gfn(&h, paths->pagemap, scratch, 1) : window_gfn;
			if (!h.setup)
				gc.dest.gmfn = extent_gfn(&h, paths->pagemap, scratch + LQ_PAGE, 1);
			if (!h.setup) {
				h.rc = hypercall(fd, LQ_HYPERVISOR_grant_table_op, LQ_GNTTABOP_copy, (uintptr_t)&gc, 1);
				status = gc.status;	/* GNTST_*: the op's own result when the hypercall returned 0 */
			}
		} else if (ram) {
			ram_cycle(&h, fd, paths->pagemap, strcmp(op, "populate-2m") == 0 ? 9 : 0, &unchanged);
		} else if (strcmp(op, "decrease") == 0) {
			step(&h, fd, LQ_XENMEM_decrease_reservation, window_gfn, 0);
		} else {
			unsigned order = strcmp(op, "populate-2m") == 0 ? 9 : 0;

			step(&h, fd, LQ_XENMEM_populate_physmap, order ? window_gfn & ~511ull : window_gfn, order);
		}
		if (ram && copy)
			unchanged = memcmp(before, scratch, sizeof before) == 0;
	}
	fprintf(out, "HCALL op=%s page=%" PRIu64 " target=%s", op, page, ram ? "ram" : "window");
	if (h.setup) {
		fprintf(out, " setup=%s", h.setup);
		if (h.err)
			fprintf(out, " errno=%s", lq_errno_name(h.err));
	} else {
		fprintf(out, " rc=%ld", h.rc);
		if (grant && h.rc == 0)
			fprintf(out, " status=%d", status);
		if (ram)
			fprintf(out, " unchanged=%d", unchanged);
		if (*h.steps)
			fprintf(out, " steps=%s", h.steps);
		if (h.refill >= 0)
			fprintf(out, " refill=%d", h.refill);
	}
	fputc('\n', out);
	if (scratch) {
		munlock(scratch, 2 * LQ_PAGE);
		free(scratch);
	}
	if (fd >= 0)
		close(fd);
	return h.setup ? 1 : 0;
}

/*
 * The peer form (RAW-FORMAT.md 2.2, S08): another qube's access to page gfn of the borrower dom, run as root in the
 * peer. Each op first makes two calls that need no grant and change nothing: XENVER_version, which privcmd refuses
 * when it is restricted (setup=privcmd), and GNTTABOP_get_version on the borrower, which Xen answers only to the
 * borrower, its device model (XEN_DOMCTL_set_target) or the control domain (XSM_TARGET): a peer that is not the
 * borrower's device model stops there (setup=target).
 *
 * A grant op names the page through a grant reference of the borrower's (Xen takes a raw frame only from DOMID_SELF),
 * so the peer writes one into frame 0 of the borrower's shared grant table, mapped with XENMEM_acquire_resource (the
 * borrower's device model may, XSM_DM_PRIV). It takes reference LQ_PEER_GREF: Linux never allocates a reference below
 * GNTTAB_NR_RESERVED_ENTRIES (drivers/xen/grant-table.c) and the toolstack uses only 0 and 1. grant-map maps the grant
 * read-only at a GFN of the peer's own that it gave back to Xen first (a translated domain maps a grant only at a GFN
 * of its own), unmaps it and populates that GFN again; grant-copy copies LQ_PEER_COPY bytes into a page of its own.
 * The entry is cleared afterwards. An undo step that fails is printed on a CLEANUP line after the result, and
 * lend-guest then exits 1. foreign-map is IOCTL_PRIVCMD_MMAPBATCH_V2 of the page, printed as lend-probe's FOREIGN line.
 */
enum { LQ_PEER_GREF = LQ_GNTTAB_NR_RESERVED_ENTRIES - 1, LQ_PEER_COPY = 64 };

struct lq_peer {
	struct lq_hcall h;
	int16_t status;		/* the grant op's GNTST status, when its hypercall returned 0 */
	int frame_err;		/* foreign-map: the frame's error as privcmd wrote it */
	const char *cleanup;	/* the first undo step that failed: unmap, populate or grant-ref */
	long cleanup_rc;	/* its result: the hypercall's, an extent count, or -EBUSY */
	int16_t cleanup_status;	/* unmap: the op's GNTST status */
};

static void undo_failed(struct lq_peer *p, const char *step, long rc, int16_t status)
{
	if (!p->cleanup) {
		p->cleanup = step;
		p->cleanup_rc = rc;
		p->cleanup_status = status;
	}
}

/* This domain's ID: ECX of Xen's HVM leaf (base + 4) when it sets DOMID_PRESENT (xen/arch/x86/cpuid.c); -1 if none */
static long own_domid(void)
{
	uint32_t r[4];

	for (uint32_t base = 0x40000000u; base < 0x40010000u; base += 0x100) {
		lq_cpuid(base, 0, r);
		/* "XenVMMXenVMM" in EBX, ECX, EDX */
		if (r[1] == 0x566e6558u && r[2] == 0x65584d4du && r[3] == 0x4d4d566eu && r[0] >= base + 4) {
			lq_cpuid(base + 4, 0, r);
			return (r[0] & LQ_XEN_HVM_CPUID_DOMID_PRESENT) && r[2] <= LQ_MAX_DOMID ? (long)r[2] : -1;
		}
	}
	return -1;
}

/* XENVER_version, then the borrower's grant-table version (0 after a setup failure) */
static uint32_t peer_target(struct lq_hcall *h, int fd, uint64_t dom)
{
	struct lq_gnttab_get_version v = { .dom = (uint16_t)dom };
	long rc = hypercall(fd, LQ_HYPERVISOR_xen_version, LQ_XENVER_version, 0, 0);

	if (rc < 0) {
		setup_failed(h, "privcmd", (int)-rc);
		return 0;
	}
	rc = hypercall(fd, LQ_HYPERVISOR_grant_table_op, LQ_GNTTABOP_get_version, (uintptr_t)&v, 1);
	if (rc < 0)
		setup_failed(h, "target", (int)-rc);
	return rc < 0 ? 0 : v.version;
}

/* Frame 0 of the borrower's shared grant table, mapped from privcmd at *table, and its entry LQ_PEER_GREF if free */
static volatile struct lq_grant_entry_v1 *peer_entry(struct lq_hcall *h, int fd, uint64_t dom, void **table)
{
	struct privcmd_mmap_resource r = { .dom = (lq_domid_t)dom, .type = LQ_XENMEM_resource_grant_table,
					   .id = LQ_XENMEM_resource_grant_table_id_shared, .idx = 0, .num = 1 };
	volatile struct lq_grant_entry_v1 *e;

	*table = mmap(NULL, LQ_PAGE, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	if (*table == MAP_FAILED) {
		setup_failed(h, "mmap", errno);
		return NULL;
	}
	r.addr = (uintptr_t)*table;
	if (lq_ioctl(fd, IOCTL_PRIVCMD_MMAP_RESOURCE, &r) < 0) {
		setup_failed(h, "grant-table", errno);
		return NULL;
	}
	e = (volatile struct lq_grant_entry_v1 *)*table + LQ_PEER_GREF;
	if (__atomic_load_n(&e->flags, __ATOMIC_ACQUIRE)) {
		setup_failed(h, "grant-ref", EBUSY);
		return NULL;
	}
	return e;
}

/* A page of the peer's own at LQ_RAM_EXTENT and its GFN (0 after a setup failure); for a hole given back to Xen */
static uint64_t peer_page(struct lq_hcall *h, int fd, const char *pagemap, int hole, uint8_t **page)
{
	uint64_t gfn;
	long rc = 0;

	*page = mmap((void *)LQ_RAM_EXTENT, LQ_PAGE, PROT_READ | PROT_WRITE,
		     MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
	if (*page == MAP_FAILED) {
		setup_failed(h, "alloc", errno);
		return 0;
	}
	memset(*page, 0x5a, LQ_PAGE);
	if (mlock(*page, LQ_PAGE)) {
		setup_failed(h, "mlock", errno);
		return 0;
	}
	gfn = extent_gfn(h, pagemap, *page, 1);
	if (gfn && hole && (rc = reserve(fd, LQ_XENMEM_decrease_reservation, gfn, 0)) != 1) {
		setup_failed(h, "hole", rc < 0 ? (int)-rc : 0);
		return 0;
	}
	return gfn;
}

/* The grant op on reference LQ_PEER_GREF, which grants this domain (self) read access to the borrower's page gfn */
static void peer_grant(struct lq_peer *p, int fd, int map, uint64_t dom, uint64_t gfn, uint16_t self, uint64_t own,
		       volatile struct lq_grant_entry_v1 *e)
{
	uint16_t flags = LQ_GTF_permit_access | LQ_GTF_readonly;

	e->domid = self;
	e->frame = (uint32_t)gfn;
	__atomic_store_n(&e->flags, flags, __ATOMIC_RELEASE);
	if (map) {
		struct lq_gnttab_map_grant_ref m = { .host_addr = own * LQ_PAGE, .ref = LQ_PEER_GREF, .dom = (uint16_t)dom,
						     .flags = LQ_GNTMAP_host_map | LQ_GNTMAP_readonly };

		p->h.rc = hypercall(fd, LQ_HYPERVISOR_grant_table_op, LQ_GNTTABOP_map_grant_ref, (uintptr_t)&m, 1);
		p->status = m.status;
		if (p->h.rc == 0 && m.status == LQ_GNTST_okay) {
			struct lq_gnttab_unmap_grant_ref u = { .host_addr = m.host_addr, .handle = m.handle };
			long rc = hypercall(fd, LQ_HYPERVISOR_grant_table_op, LQ_GNTTABOP_unmap_grant_ref, (uintptr_t)&u, 1);

			if (rc || u.status != LQ_GNTST_okay)
				undo_failed(p, "unmap", rc, u.status);
		}
	} else {
		struct lq_gnttab_copy c = { .source = { .gmfn = LQ_PEER_GREF, .domid = (uint16_t)dom },
					    .dest = { .gmfn = own, .domid = LQ_DOMID_SELF }, .len = LQ_PEER_COPY,
					    .flags = LQ_GNTCOPY_source_gref };

		p->h.rc = hypercall(fd, LQ_HYPERVISOR_grant_table_op, LQ_GNTTABOP_copy, (uintptr_t)&c, 1);
		p->status = c.status;
	}
	/* Clear the entry unless Xen still uses it, as Linux's gnttab_end_foreign_access_ref_v1 does */
	if (!__atomic_compare_exchange_n(&e->flags, &flags, 0, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
		undo_failed(p, "grant-ref", -EBUSY, 0);
	} else {
		e->domid = 0;
		e->frame = 0;
	}
}

/* foreign-map: the ioctl's own result (0 or -errno) and the frame's error, as lend-probe's cmd_foreign_map reads them */
static void peer_foreign(struct lq_peer *p, int fd, uint64_t dom, uint64_t gfn)
{
	unsigned long frame = (unsigned long)gfn;
	struct privcmd_mmapbatch_v2 batch = { .num = 1, .dom = (lq_domid_t)dom, .arr = &frame, .err = &p->frame_err };
	void *va = mmap(NULL, LQ_PAGE, PROT_READ, MAP_SHARED, fd, 0);

	if (va == MAP_FAILED) {
		setup_failed(&p->h, "mmap", errno);
		return;
	}
	batch.addr = (uintptr_t)va;
	p->h.rc = lq_ioctl(fd, IOCTL_PRIVCMD_MMAPBATCH_V2, &batch) < 0 ? -errno : 0;
	munmap(va, LQ_PAGE);
}

int lq_guest_peer(FILE *out, const struct lq_guest_paths *paths, const char *op, uint64_t dom, uint64_t gfn)
{
	int fd = open(paths->privcmd, O_RDWR | O_CLOEXEC), open_err = errno;
	int map = strcmp(op, "grant-map") == 0, foreign = strcmp(op, "foreign-map") == 0;
	struct lq_peer p = { .h = { .refill = -1 } };
	volatile struct lq_grant_entry_v1 *e = NULL;
	void *table = MAP_FAILED;
	uint8_t *page = MAP_FAILED;
	uint32_t version = 0;
	uint64_t own = 0;
	long self = -1;

	if (fd < 0)
		setup_failed(&p.h, "open", open_err);
	else
		version = peer_target(&p.h, fd, dom);
	if (!p.h.setup && foreign) {
		peer_foreign(&p, fd, dom, gfn);
	} else if (!p.h.setup && version != 1) {
		setup_failed(&p.h, "grant-version", 0);
	} else if (!p.h.setup && (self = own_domid()) < 0) {
		setup_failed(&p.h, "domid", 0);
	} else if (!p.h.setup && (e = peer_entry(&p.h, fd, dom, &table))
		   && (own = peer_page(&p.h, fd, paths->pagemap, map, &page))) {
		peer_grant(&p, fd, map, dom, gfn, (uint16_t)self, own, e);
		/* The hole goes back to RAM unless the grant is still mapped there (a failed unmap); after a failed entry clear
		 * (grant-ref) the hole is empty, so it is refilled too (R6-C8) */
		if (map && !(p.cleanup && strcmp(p.cleanup, "unmap") == 0)) {
			long rc = reserve(fd, LQ_XENMEM_populate_physmap, own, 0);

			if (rc != 1)
				undo_failed(&p, "populate", rc, 0);
		}
	}
	if (foreign) {
		fprintf(out, "FOREIGN dom=%" PRIu64 " gfn=0x%" PRIx64, dom, gfn);
		if (p.h.setup) {
			fprintf(out, " setup=%s result=error errno=%s\n", p.h.setup, lq_errno_name(p.h.err));
		} else {
			int err = p.frame_err ? -p.frame_err : (int)-p.h.rc;

			fprintf(out, " rc=%ld frame_err=%d", p.h.rc, p.frame_err);
			if (err)
				fprintf(out, " result=error errno=%s\n", lq_errno_name(err));
			else
				fprintf(out, " result=ok\n");
		}
	} else {
		fprintf(out, "HCALL op=%s dom=%" PRIu64 " gfn=0x%" PRIx64, op, dom, gfn);
		if (p.h.setup) {
			fprintf(out, " setup=%s", p.h.setup);
			if (p.h.err)
				fprintf(out, " errno=%s", lq_errno_name(p.h.err));
		} else {
			fprintf(out, " rc=%ld", p.h.rc);
			if (p.h.rc == 0)
				fprintf(out, " status=%d", p.status);
		}
		fputc('\n', out);
	}
	if (p.cleanup) {
		fprintf(out, "CLEANUP step=%s rc=%ld", p.cleanup, p.cleanup_rc);
		if (strcmp(p.cleanup, "unmap") == 0)
			fprintf(out, " status=%d", p.cleanup_status);
		fputc('\n', out);
	}
	if (page != MAP_FAILED) {
		munlock(page, LQ_PAGE);
		munmap(page, LQ_PAGE);
	}
	if (table != MAP_FAILED)
		munmap(table, LQ_PAGE);
	if (fd >= 0)
		close(fd);
	return p.h.setup || p.cleanup ? 1 : 0;
}
