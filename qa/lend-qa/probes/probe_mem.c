#include "probe.h"

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

#ifndef MADV_PAGEOUT
#define MADV_PAGEOUT 21
#endif
#define LQ_MPOL_MF_MOVE (1 << 1)

static struct lq_buf *mapped(struct lq_probe *p, const char *name)
{
	struct lq_buf *b = lq_buf_get(p, name);
	return b && b->map ? b : NULL;
}

int cmd_memfd(struct lq_probe *p, int argc, char **argv)
{
	uint64_t pages;

	if (argc != 3 || !lq_parse_name(argv[1]) || lq_buf_get(p, argv[1]) || p->nbufs == LQ_MAX_BUFS
	    || !lq_parse_u64(argv[2], LQ_MAX_PAGES, &pages) || pages == 0)
		return lq_usage(p, "memfd NAME PAGES (new name, 1..262144 pages)");
	int fd = memfd_create(argv[1], MFD_CLOEXEC);
	int err = fd < 0 ? errno : ftruncate(fd, (off_t)(pages * LQ_PAGE)) < 0 ? errno : 0;
	if (!err) {
		struct lq_buf *b = &p->bufs[p->nbufs++];
		*b = (struct lq_buf){ .fd = fd, .pages = pages };
		strcpy(b->name, argv[1]);
	}
	fprintf(p->out, "MEMFD name=%s pages=%" PRIu64, argv[1], pages);
	lq_result(p, err);
	return 0;
}

void lq_print_mapping(struct lq_probe *p, const struct lq_buf *b)
{
	fprintf(p->out, " addr=0x%" PRIxPTR " len=%" PRIu64 " tag=%u", (uintptr_t)b->map, b->pages * LQ_PAGE, b->tag);
}

/* allgpu (review 5 F1): each mapping gets the next generation tag, so that a buffer unmapped and mapped again, even at
 * the same address, has another; a tag is a pattern generation too (`pattern NAME`), so there are at most LQ_MAX_GEN */
int cmd_mmap(struct lq_probe *p, int argc, char **argv)
{
	struct lq_buf *b;

	if (argc != 3 || !(b = lq_buf_get(p, argv[1])) || b->map || (strcmp(argv[2], "ro") && strcmp(argv[2], "rw"))
	    || p->maps == LQ_MAX_GEN)
		return lq_usage(p, "mmap NAME ro|rw (NAME not mapped yet, at most 65535 mappings)");
	int prot = strcmp(argv[2], "rw") == 0 ? PROT_READ | PROT_WRITE : PROT_READ;
	void *map = mmap(NULL, b->pages * LQ_PAGE, prot, MAP_SHARED, b->fd, (off_t)b->map_offset);
	int err = map == MAP_FAILED ? errno : 0;
	b->map = err ? NULL : map;
	b->tag = err ? 0 : ++p->maps;
	fprintf(p->out, "MMAP name=%s prot=%s", b->name, argv[2]);
	if (!err)
		lq_print_mapping(p, b);
	lq_result(p, err);
	return 0;
}

int lq_pattern_write(struct lq_probe *p, struct lq_buf *b, unsigned gen)
{
	uint64_t page[LQ_PAGE_WORDS], base = lq_buf_window_page(p, b);

	for (uint64_t i = 0; i < b->pages; i++) {
		lq_fill_page(page, gen, base + i);
		if (b->is_bo)
			memcpy((char *)b->map + i * LQ_PAGE, page, LQ_PAGE);
		else if (pwrite(b->fd, page, LQ_PAGE, (off_t)(i * LQ_PAGE)) != LQ_PAGE)
			return errno ? errno : EIO;
	}
	return 0;
}

/* allgpu (review 5 F1): GEN as given, or without one the tag of NAME's mapping, which it must have */
static bool generation(int argc, char **argv, const struct lq_buf *b, uint64_t *gen)
{
	if (argc == 2 && b->map)
		*gen = b->tag;
	return argc == 2 ? b->map != NULL : argc == 3 && lq_parse_u64(argv[2], LQ_MAX_GEN, gen);
}

int cmd_pattern(struct lq_probe *p, int argc, char **argv)
{
	uint64_t gen;
	struct lq_buf *b;

	if (argc < 2 || !(b = lq_buf_get(p, argv[1])) || !generation(argc, argv, b, &gen) || (b->is_bo && !b->map))
		return lq_usage(p, "pattern NAME [GEN] (a BO must be mapped; no GEN: the mapping's tag)");
	int err = lq_pattern_write(p, b, (unsigned)gen);
	fprintf(p->out, "PATTERN name=%s gen=%" PRIu64 " pages=%" PRIu64, b->name, gen, b->pages);
	if (b->map)
		lq_print_mapping(p, b);
	lq_result(p, err);
	return 0;
}

int cmd_readback(struct lq_probe *p, int argc, char **argv)
{
	uint64_t gen, page[LQ_PAGE_WORDS], pages, bad = 0;
	int64_t first_bad = -1;
	struct lq_buf *b;

	if (argc < 2 || !(b = lq_buf_get(p, argv[1])) || !generation(argc, argv, b, &gen) || (b->is_bo && !b->map))
		return lq_usage(p, "readback NAME [GEN] (a BO must be mapped; no GEN: the mapping's tag)");
	pages = b->pages;	/* a page the file lost reads as zeroes, so it counts as bad */
	uint64_t base = lq_buf_window_page(p, b);
	for (uint64_t i = 0; i < pages; i++) {
		if (b->is_bo)
			memcpy(page, (char *)b->map + i * LQ_PAGE, LQ_PAGE);
		else if (pread(b->fd, page, LQ_PAGE, (off_t)(i * LQ_PAGE)) != LQ_PAGE)
			memset(page, 0, sizeof page);
		if (!lq_page_ok(page, (unsigned)gen, base + i) && bad++ == 0)
			first_bad = (int64_t)(base + i);
	}
	fprintf(p->out, "READBACK name=%s gen=%" PRIu64 " pages=%" PRIu64 " bad=%" PRIu64 " first_bad=%" PRId64, b->name, gen,
		pages, bad, first_bad);
	if (b->map)
		lq_print_mapping(p, b);
	fputc('\n', p->out);
	return 0;
}

int cmd_residency(struct lq_probe *p, int argc, char **argv)
{
	struct lq_buf *b;

	if (argc != 2 || !(b = mapped(p, argv[1])))
		return lq_usage(p, "residency NAME (mapped)");
	unsigned char *vec = calloc(b->pages, 1);
	char *hex = calloc(b->pages / 4 + 2, 1);
	if (!vec || !hex || mincore(b->map, b->pages * LQ_PAGE, vec) < 0) {
		int err = errno;
		free(vec);
		free(hex);
		fprintf(p->out, "RESIDENCY name=%s pages=%" PRIu64, b->name, b->pages);
		lq_result(p, err ? err : ENOMEM);
		return 0;
	}
	uint64_t resident = 0, digits = (b->pages + 3) / 4;
	for (uint64_t i = 0; i < b->pages; i++)
		resident += vec[i] & 1;
	for (uint64_t d = 0; d < digits; d++) {
		unsigned nibble = 0;
		for (unsigned bit = 0; bit < 4; bit++) {
			uint64_t page = (digits - 1 - d) * 4 + bit;
			nibble |= (page < b->pages && (vec[page] & 1)) ? 1u << bit : 0;
		}
		hex[d] = "0123456789abcdef"[nibble];
	}
	fprintf(p->out, "RESIDENCY name=%s pages=%" PRIu64 " resident=%" PRIu64 " map=0x%s\n", b->name, b->pages, resident, hex);
	free(vec);
	free(hex);
	return 0;
}

int cmd_pageout(struct lq_probe *p, int argc, char **argv)
{
	struct lq_buf *b;

	if (argc != 2 || !(b = mapped(p, argv[1])))
		return lq_usage(p, "pageout NAME (mapped)");
	fprintf(p->out, "PAGEOUT name=%s", b->name);
	lq_result(p, madvise(b->map, b->pages * LQ_PAGE, MADV_PAGEOUT) < 0 ? errno : 0);
	return 0;
}

static int move(struct lq_buf *b, const int *nodes, int *status)
{
	void **addrs = calloc(b->pages, sizeof *addrs);

	if (!addrs)
		return ENOMEM;
	for (uint64_t i = 0; i < b->pages; i++)
		addrs[i] = (char *)b->map + i * LQ_PAGE;
	long rc = syscall(SYS_move_pages, 0, (unsigned long)b->pages, addrs, nodes, status, nodes ? LQ_MPOL_MF_MOVE : 0);
	int err = rc < 0 ? errno : 0;
	free(addrs);
	return err;
}

int cmd_nodes(struct lq_probe *p, int argc, char **argv)
{
	struct lq_buf *b;

	if (argc != 2 || !(b = mapped(p, argv[1])))
		return lq_usage(p, "nodes NAME (mapped)");
	int *status = calloc(b->pages, sizeof *status);
	int err = status ? move(b, NULL, status) : ENOMEM;
	for (uint64_t i = 0; !err && i < b->pages; i++)
		fprintf(p->out, "NODE name=%s page=%" PRIu64 " node=%d\n", b->name, i, status[i]);
	if (err) {
		fprintf(p->out, "NODE name=%s", b->name);
		lq_result(p, err);
	}
	free(status);
	return 0;
}

int cmd_move_pages(struct lq_probe *p, int argc, char **argv)
{
	uint64_t node, moved = 0;
	struct lq_buf *b;

	if (argc != 3 || !(b = mapped(p, argv[1])) || !lq_parse_u64(argv[2], 1023, &node))
		return lq_usage(p, "move-pages NAME NODE (mapped)");
	int *nodes = calloc(b->pages, sizeof *nodes), *status = calloc(b->pages, sizeof *status);
	for (uint64_t i = 0; nodes && i < b->pages; i++)
		nodes[i] = (int)node;
	int err = nodes && status ? move(b, nodes, status) : ENOMEM;
	for (uint64_t i = 0; !err && i < b->pages; i++) {
		fprintf(p->out, "MOVE name=%s page=%" PRIu64 " status=%d\n", b->name, i, status[i]);
		moved += status[i] == (int)node;
	}
	fprintf(p->out, "MOVED name=%s node=%" PRIu64 " moved=%" PRIu64 " pages=%" PRIu64, b->name, node, moved, b->pages);
	lq_result(p, err);
	free(nodes);
	free(status);
	return 0;
}

int cmd_mprotect(struct lq_probe *p, int argc, char **argv)
{
	struct lq_buf *b;

	if (argc != 3 || !(b = mapped(p, argv[1])) || (strcmp(argv[2], "ro") && strcmp(argv[2], "rw")))
		return lq_usage(p, "mprotect NAME ro|rw (mapped)");
	int prot = strcmp(argv[2], "rw") == 0 ? PROT_READ | PROT_WRITE : PROT_READ;
	fprintf(p->out, "MPROTECT name=%s prot=%s", b->name, argv[2]);
	lq_result(p, mprotect(b->map, b->pages * LQ_PAGE, prot) < 0 ? errno : 0);
	return 0;
}

int cmd_punch(struct lq_probe *p, int argc, char **argv)
{
	uint64_t first, pages;
	struct lq_buf *b;

	if (argc != 4 || !(b = lq_buf_get(p, argv[1])) || b->is_bo || !lq_parse_u64(argv[2], LQ_MAX_PAGES, &first)
	    || !lq_parse_u64(argv[3], LQ_MAX_PAGES, &pages))
		return lq_usage(p, "punch NAME FIRST_PAGE PAGES (a memfd)");
	int rc = fallocate(b->fd, FALLOC_FL_PUNCH_HOLE | FALLOC_FL_KEEP_SIZE, (off_t)(first * LQ_PAGE), (off_t)(pages * LQ_PAGE));
	fprintf(p->out, "PUNCH name=%s first=%" PRIu64 " pages=%" PRIu64, b->name, first, pages);
	lq_result(p, rc < 0 ? errno : 0);
	return 0;
}

int cmd_truncate(struct lq_probe *p, int argc, char **argv)
{
	uint64_t pages;
	struct lq_buf *b;

	if (argc != 3 || !(b = lq_buf_get(p, argv[1])) || b->is_bo || !lq_parse_u64(argv[2], LQ_MAX_PAGES, &pages))
		return lq_usage(p, "truncate NAME PAGES (a memfd)");
	fprintf(p->out, "TRUNCATE name=%s pages=%" PRIu64, b->name, pages);
	lq_result(p, ftruncate(b->fd, (off_t)(pages * LQ_PAGE)) < 0 ? errno : 0);
	return 0;
}

int cmd_munmap(struct lq_probe *p, int argc, char **argv)
{
	struct lq_buf *b;

	if (argc != 2 || !(b = mapped(p, argv[1])))
		return lq_usage(p, "munmap NAME (mapped)");
	int err = munmap(b->map, b->pages * LQ_PAGE) < 0 ? errno : 0;
	if (!err)
		b->map = NULL;
	fprintf(p->out, "MUNMAP name=%s", b->name);
	lq_result(p, err);
	return 0;
}
