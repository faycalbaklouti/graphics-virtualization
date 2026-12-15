#include "probe.h"

#include <errno.h>
#include <inttypes.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

#include "uapi/xen-privcmd-lend.h"

static int call(int fd, unsigned long request, void *arg)
{
	return lq_ioctl(fd, request, arg) < 0 ? errno : 0;
}

int cmd_restrict(struct lq_probe *p, int argc, char **argv)
{
	uint64_t dom;

	if (argc != 2 || !lq_parse_u64(argv[1], 0xffff, &dom))
		return lq_usage(p, "restrict DOMID");
	lq_domid_t d = (lq_domid_t)dom;
	fprintf(p->out, "RESTRICT dom=%" PRIu64, dom);
	lq_result(p, lq_privcmd(p) < 0 ? errno : call(p->privcmd_fd, IOCTL_PRIVCMD_RESTRICT, &d));
	return 0;
}

int cmd_open(struct lq_probe *p, int argc, char **argv)
{
	uint64_t dom, first, nr;

	if (argc != 4 || !lq_parse_u64(argv[1], 0xffff, &dom) || !lq_parse_u64(argv[2], UINT64_MAX, &first)
	    || !lq_parse_u64(argv[3], UINT32_MAX, &nr))
		return lq_usage(p, "open DOMID FIRST_GFN NR");
	struct privcmd_lend_open arg = { .dom = (__u16)dom, .flags = 0, .reserved = 0, .first_gfn = first, .nr = nr };
	int fd = lq_privcmd(p) < 0 ? -1 : lq_ioctl(p->privcmd_fd, IOCTL_PRIVCMD_LEND_OPEN, &arg);
	fprintf(p->out, "OPEN dom=%" PRIu64 " first_gfn=0x%" PRIx64 " nr=%" PRIu64, dom, first, nr);
	if (fd < 0) {
		lq_result(p, errno);
		return 0;
	}
	p->lend_fd = fd;
	p->have_window = true;
	p->window_first_gfn = first;
	fprintf(p->out, " result=ok fd=%d\n", fd);
	return 0;
}

static int add(struct lq_probe *p, uint32_t id, struct lq_buf *b, uint64_t gfn, uint64_t nr, uint64_t addr, uint32_t flags)
{
	struct privcmd_lend_slot arg = { .op = PRIVCMD_LEND_SLOT_ADD, .slot = id, .flags = flags, .reserved = 0,
					 .gfn = gfn, .nr = nr, .userspace_addr = addr };
	int err = call(p->lend_fd, IOCTL_PRIVCMD_LEND_SLOT, &arg);

	for (int i = 0; !err && i < LQ_MAX_SLOTS; i++) {
		if (!p->slots[i].used) {
			p->slots[i] = (struct lq_slot){ .used = true, .id = id, .buf = (int)(b - p->bufs), .gfn = gfn };
			break;
		}
	}
	return err;
}

/* allgpu (review 5 F1): where the lent range begins and the tag of the mapping it lies in, as a SLOT add line shows them */
static void print_lent(struct lq_probe *p, const struct lq_buf *b, uint64_t addr)
{
	fprintf(p->out, " addr=0x%" PRIx64 " tag=%u", addr, b->tag);
}

static int parse_slot(char **argv, uint64_t *id, struct lq_probe *p, struct lq_buf **b, uint64_t *gfn)
{
	*b = lq_buf_get(p, argv[2]);
	return lq_parse_dec(argv[1], UINT32_MAX, id) && *b && (*b)->map && lq_parse_u64(argv[3], UINT64_MAX, gfn);
}

int cmd_slot_add(struct lq_probe *p, int argc, char **argv)
{
	uint64_t id, gfn, pages;
	struct lq_buf *b;

	if (argc != 6 || !parse_slot(argv, &id, p, &b, &gfn) || !lq_parse_u64(argv[4], LQ_MAX_PAGES, &pages) || pages == 0
	    || (strcmp(argv[5], "ro") && strcmp(argv[5], "rw")))
		return lq_usage(p, "slot-add SLOT NAME GFN PAGES ro|rw (SLOT in decimal, NAME mapped)");
	bool rw = strcmp(argv[5], "rw") == 0;
	fprintf(p->out, "SLOT op=add slot=%" PRIu64 " gfn=0x%" PRIx64 " nr=%" PRIu64 " prot=%s", id, gfn, pages, argv[5]);
	print_lent(p, b, (uintptr_t)b->map);
	lq_result(p, add(p, (uint32_t)id, b, gfn, pages, (uintptr_t)b->map, rw ? PRIVCMD_LEND_F_WRITE : 0));
	return 0;
}

int cmd_slot_add_raw(struct lq_probe *p, int argc, char **argv)
{
	uint64_t id, gfn, pages, offset, flags;
	struct lq_buf *b;

	if (argc != 7 || !lq_parse_dec(argv[1], UINT32_MAX, &id) || !(b = lq_buf_get(p, argv[2])) || !b->map
	    || !lq_parse_u64(argv[3], b->pages * LQ_PAGE, &offset) || !lq_parse_u64(argv[4], UINT64_MAX, &gfn)
	    || !lq_parse_u64(argv[5], UINT64_MAX, &pages) || !lq_parse_u64(argv[6], UINT32_MAX, &flags))
		return lq_usage(p, "slot-add-raw SLOT NAME BYTE_OFFSET GFN PAGES FLAGS (SLOT in decimal, NAME mapped)");
	fprintf(p->out, "SLOT op=add slot=%" PRIu64 " gfn=0x%" PRIx64 " nr=%" PRIu64 " prot=%s flags=0x%" PRIx64, id, gfn,
		pages, flags & PRIVCMD_LEND_F_WRITE ? "rw" : "ro", flags);
	print_lent(p, b, (uintptr_t)b->map + offset);
	lq_result(p, add(p, (uint32_t)id, b, gfn, pages, (uintptr_t)b->map + offset, (uint32_t)flags));
	return 0;
}

int cmd_slot_add_child(struct lq_probe *p, int argc, char **argv)
{
	uint64_t id, gfn, pages;
	struct lq_buf *b;
	int pipefd[2], err = 0, status;

	if (argc != 6 || !parse_slot(argv, &id, p, &b, &gfn) || !lq_parse_u64(argv[4], LQ_MAX_PAGES, &pages) || pages == 0
	    || strcmp(argv[5], "rw"))
		return lq_usage(p, "slot-add-child SLOT NAME GFN PAGES rw (SLOT in decimal, NAME mapped)");
	fprintf(p->out, "SLOT op=add slot=%" PRIu64 " gfn=0x%" PRIx64 " nr=%" PRIu64 " prot=rw mm=child", id, gfn, pages);
	print_lent(p, b, (uintptr_t)b->map);
	fflush(p->out);
	if (pipe(pipefd) < 0) {
		lq_result(p, errno);
		return 0;
	}
	pid_t child = fork();
	if (child == 0) {
		struct privcmd_lend_slot arg = { .op = PRIVCMD_LEND_SLOT_ADD, .slot = (uint32_t)id, .flags = PRIVCMD_LEND_F_WRITE,
						 .gfn = gfn, .nr = pages, .userspace_addr = (uintptr_t)b->map };
		int child_err = call(p->lend_fd, IOCTL_PRIVCMD_LEND_SLOT, &arg);
		_exit(write(pipefd[1], &child_err, sizeof child_err) == sizeof child_err ? 0 : 1);
	}
	close(pipefd[1]);
	if (child < 0 || read(pipefd[0], &err, sizeof err) != sizeof err)
		err = child < 0 ? errno : EIO;
	close(pipefd[0]);
	if (child > 0)
		waitpid(child, &status, 0);
	lq_result(p, err);
	return 0;
}

int cmd_slot_del(struct lq_probe *p, int argc, char **argv)
{
	uint64_t id;

	if (argc != 2 || !lq_parse_dec(argv[1], UINT32_MAX, &id))
		return lq_usage(p, "slot-del SLOT (in decimal)");
	struct privcmd_lend_slot arg = { .op = PRIVCMD_LEND_SLOT_DELETE, .slot = (uint32_t)id };
	int err = call(p->lend_fd, IOCTL_PRIVCMD_LEND_SLOT, &arg);
	for (int i = 0; !err && i < LQ_MAX_SLOTS; i++)
		if (p->slots[i].used && p->slots[i].id == id)
			p->slots[i].used = false;
	fprintf(p->out, "SLOT op=del slot=%" PRIu64, id);
	lq_result(p, err);
	return 0;
}

int cmd_foreign_map(struct lq_probe *p, int argc, char **argv)
{
	uint64_t dom, gfn;
	int err = 0;

	if (argc != 3 || !lq_parse_u64(argv[1], 0xffff, &dom) || !lq_parse_u64(argv[2], UINT64_MAX, &gfn))
		return lq_usage(p, "foreign-map DOMID GFN");
	fprintf(p->out, "FOREIGN dom=%" PRIu64 " gfn=0x%" PRIx64, dom, gfn);
	/* A step that failed before IOCTL_PRIVCMD_MMAPBATCH_V2 is named: no frame was asked for. */
	if (lq_privcmd(p) < 0) {
		err = errno;
		fprintf(p->out, " setup=open");
		lq_result(p, err);
		return 0;
	}
	void *va = mmap(NULL, LQ_PAGE, PROT_READ, MAP_SHARED, p->privcmd_fd, 0);
	if (va == MAP_FAILED) {
		err = errno;
		fprintf(p->out, " setup=mmap");
		lq_result(p, err);
		return 0;
	}
	unsigned long frame = (unsigned long)gfn;
	int page_err = 0;
	struct privcmd_mmapbatch_v2 batch = { .num = 1, .dom = (lq_domid_t)dom, .addr = (uintptr_t)va, .arr = &frame,
					      .err = &page_err };
	err = call(p->privcmd_fd, IOCTL_PRIVCMD_MMAPBATCH_V2, &batch);
	munmap(va, LQ_PAGE);
	/* The ioctl's own result (-errno) and the frame's error as privcmd wrote it: an ioctl that failed on its own
	 * reached no frame, and a frame error is the hypercall's -errno for that frame (version 2). */
	fprintf(p->out, " rc=%d frame_err=%d", -err, page_err);
	lq_result(p, page_err ? -page_err : err);
	return 0;
}

int cmd_close_lending(struct lq_probe *p, int argc, char **argv)
{
	(void)argv;
	if (argc != 1)
		return lq_usage(p, "close-lending");
	int err = close(p->lend_fd) < 0 ? errno : 0;
	p->lend_fd = -1;
	fprintf(p->out, "CLOSE_LENDING");
	lq_result(p, err);
	return 0;
}
