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
 * static lend-guest and under ASan, so a 2 MiB extent can be one transparent huge page and the unit test can describe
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
	uint8_t *extent = mmap((void *)LQ_RAM_EXTENT, len, PROT_READ | PROT_WRITE,
			       MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
	uint64_t gfn;

	if (extent == MAP_FAILED) {
		setup_failed(h, "mmap", errno);
		return;
	}
	if (order)
		madvise(extent, len, MADV_HUGEPAGE);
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
