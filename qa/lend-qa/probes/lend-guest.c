/* lend-guest: the borrower side of lend-qa (RAW-FORMAT.md 2.2), run as root inside the qube, and its peer form: another
 * qube's grant and foreign-map access to a borrower page (S08). */
#include "guest.h"

#include <errno.h>
#include <inttypes.h>
#include <sched.h>
#include <stdbool.h>
#include <string.h>

#include "common.h"

static const char usage[] =
	"usage: lend-guest window | check FIRST PAGES GEN | fill FIRST PAGES GEN | write PAGE GEN |\n"
	"       run FIRST PAGES THREADS MS [sliced] | hcall OP PAGE window|ram | read FIRST PAGES GEN CPU |\n"
	"       hcall PEER-OP DOMID GFN\n"
	"OP: copy-in copy-out grant-copy decrease populate populate-2m. Pages are window page indexes.\n"
	"PEER-OP: grant-map grant-copy foreign-map, in a peer qube on page GFN of domain DOMID.\n";
static const char *const ops[] = { "copy-in", "copy-out", "grant-copy", "decrease", "populate", "populate-2m" };
static const char *const peer_ops[] = { "grant-map", "grant-copy", "foreign-map" };

static int bad(FILE *out, const char *reason)
{
	fprintf(out, "USAGE reason=\"%s\"\n", reason);
	return 2;
}

static int peer_op(const char *name)
{
	for (int i = 0; i < (int)(sizeof peer_ops / sizeof peer_ops[0]); i++)
		if (strcmp(name, peer_ops[i]) == 0)
			return i;
	return -1;
}

/* The peer form needs no window: it reaches the borrower's page through Xen. A version 1 grant entry holds a 32-bit
 * frame number. */
static int peer(FILE *out, const struct lq_guest_paths *paths, int op, const char *dom, const char *gfn)
{
	uint64_t d, g;

	if (!lq_parse_u64(dom, LQ_MAX_DOMID, &d)
	    || !lq_parse_u64(gfn, strcmp(peer_ops[op], "foreign-map") ? UINT32_MAX : LQ_MAX_GFN, &g))
		return bad(out, "hcall grant-map|grant-copy|foreign-map DOMID GFN");
	return lq_guest_peer(out, paths, peer_ops[op], d, g);
}

/* R6-R61: whether page i carries generation gen; if not, *word is the first word that differs, as this read saw it */
static bool page_ok(const uint64_t *page, unsigned gen, uint64_t i, uint64_t *word)
{
	for (unsigned w = 0; w < LQ_PAGE_WORDS; w++)
		if ((*word = page[w]) != lq_word(gen, i, w))
			return false;
	return true;
}

void lq_guest_pages(FILE *out, struct lq_window *w, const char *cmd, uint64_t first, uint64_t n, unsigned gen)
{
	uint64_t badpages = 0, word = 0, first_bad_word = 0;
	int64_t first_bad = -1;

	for (uint64_t i = first; i < first + n; i++) {
		uint64_t *page = (uint64_t *)(uintptr_t)(w->map + i * LQ_PAGE_WORDS);
		if (strcmp(cmd, "check") == 0) {
			if (!page_ok(page, gen, i, &word) && badpages++ == 0) {
				first_bad = (int64_t)i;
				first_bad_word = word;
			}
		} else {
			lq_fill_page(page, gen, i);
		}
	}
	if (strcmp(cmd, "check") == 0) {
		/* R6-R61: first_bad_word comes last, so parsers of the fields before it keep working */
		fprintf(out, "CHECK first=%" PRIu64 " pages=%" PRIu64 " gen=%u bad=%" PRIu64 " first_bad=%" PRId64, first, n, gen,
			badpages, first_bad);
		if (badpages)
			fprintf(out, " first_bad_word=0x%016" PRIx64 "\n", first_bad_word);
		else
			fputs(" first_bad_word=-\n", out);
	} else if (strcmp(cmd, "fill") == 0)
		fprintf(out, "FILL first=%" PRIu64 " pages=%" PRIu64 " gen=%u result=ok\n", first, n, gen);
	else
		fprintf(out, "WRITE page=%" PRIu64 " gen=%u result=ok\n", first, gen);
}

int lq_guest_read(FILE *out, struct lq_window *w, uint64_t first, uint64_t n, unsigned gen, unsigned cpu)
{
	uint64_t lent = 0, ones = 0, other = 0, words[LQ_PAGE_WORDS];
	int64_t first_lent = -1;
	cpu_set_t set;

	CPU_ZERO(&set);
	CPU_SET(cpu, &set);
	if (sched_setaffinity(0, sizeof set, &set)) {
		fprintf(out, "READ cpu=%u result=error reason=\"%s\"\n", cpu, strerror(errno));
		return 1;
	}
	for (uint64_t i = first; i < first + n; i++) {
		bool all_ones = true;

		for (unsigned k = 0; k < LQ_PAGE_WORDS; k++) {
			words[k] = w->map[i * LQ_PAGE_WORDS + k];
			all_ones &= words[k] == UINT64_MAX;
		}
		if (lq_page_ok(words, gen, i)) {
			if (lent++ == 0)
				first_lent = (int64_t)i;
		} else if (all_ones) {
			ones++;
		} else {
			other++;
		}
	}
	fprintf(out, "READ first=%" PRIu64 " pages=%" PRIu64 " gen=%u cpu=%u on=%d lent=%" PRIu64 " ones=%" PRIu64
		" other=%" PRIu64 " first_lent=%" PRId64 "\n", first, n, gen, cpu, sched_getcpu(), lent, ones, other,
		first_lent);
	return 0;
}

int lq_guest_main(int argc, char **argv, FILE *out, const struct lq_guest_paths *paths)
{
	uint64_t a = 0, b = 1, c = 0, d = 0;
	const char *cmd = argc > 1 ? argv[1] : "";
	int op = -1;
	bool sliced = false;

	if (argc == 2 && strcmp(cmd, "--help") == 0) {
		fputs(usage, out);
		return 0;
	}
	if (strcmp(cmd, "window") == 0) {
		if (argc != 2)
			return bad(out, "window takes no argument");
	} else if (strcmp(cmd, "check") == 0 || strcmp(cmd, "fill") == 0) {
		if (argc != 5 || !lq_parse_u64(argv[2], LQ_MAX_PAGES - 1, &a) || !lq_parse_u64(argv[3], LQ_MAX_PAGES, &b) || b == 0
		    || !lq_parse_u64(argv[4], LQ_MAX_GEN, &c))
			return bad(out, "check|fill FIRST PAGES GEN");
	} else if (strcmp(cmd, "write") == 0) {
		if (argc != 4 || !lq_parse_u64(argv[2], LQ_MAX_PAGES - 1, &a) || !lq_parse_u64(argv[3], LQ_MAX_GEN, &c))
			return bad(out, "write PAGE GEN");
	} else if (strcmp(cmd, "run") == 0) {
		sliced = argc == 7 && strcmp(argv[6], "sliced") == 0;
		if ((argc != 6 && !sliced) || !lq_parse_u64(argv[2], LQ_MAX_PAGES - 1, &a) || !lq_parse_u64(argv[3], LQ_MAX_PAGES, &b)
		    || b == 0 || !lq_parse_u64(argv[4], 64, &c) || c == 0 || !lq_parse_u64(argv[5], 86400000, &d) || d == 0)
			return bad(out, "run FIRST PAGES THREADS(1-64) MS(1-86400000) [sliced]");
		if (sliced && b % c != 0)
			return bad(out, "run sliced: PAGES must be a multiple of THREADS");
	} else if (strcmp(cmd, "read") == 0) {
		if (argc != 6 || !lq_parse_u64(argv[2], LQ_MAX_PAGES - 1, &a) || !lq_parse_u64(argv[3], LQ_MAX_PAGES, &b) || b == 0
		    || !lq_parse_u64(argv[4], LQ_MAX_GEN, &c) || !lq_parse_u64(argv[5], CPU_SETSIZE - 1, &d))
			return bad(out, "read FIRST PAGES GEN CPU");
	} else if (strcmp(cmd, "hcall") == 0) {
		if (argc == 5 && strcmp(argv[4], "window") && strcmp(argv[4], "ram") && peer_op(argv[2]) >= 0)
			return peer(out, paths, peer_op(argv[2]), argv[3], argv[4]);
		for (int i = 0; argc == 5 && i < (int)(sizeof ops / sizeof ops[0]); i++)
			if (strcmp(argv[2], ops[i]) == 0)
				op = i;
		if (op < 0 || !lq_parse_u64(argv[3], LQ_MAX_PAGES - 1, &a) || (strcmp(argv[4], "window") && strcmp(argv[4], "ram")))
			return bad(out, "hcall OP PAGE window|ram");
	} else {
		fputs(usage, out);
		return bad(out, "unknown command");
	}
	struct lq_window w = { 0 };
	char why[256];
	if (lq_window_open(paths, &w, why, sizeof why)) {
		fprintf(out, "WINDOW result=error reason=\"%s\"\n", why);
		return 1;
	}
	uint64_t window_pages = w.size / LQ_PAGE;
	if (a + b > window_pages)
		return bad(out, "pages outside the window");
	if (strcmp(cmd, "window") == 0)
		fprintf(out, "WINDOW base=0x%" PRIx64 " size=0x%" PRIx64 " e820=0x%" PRIx64 "+0x%" PRIx64 " xenstore=0x%" PRIx64
			"+0x%" PRIx64 " result=ok\n", w.base, w.size, w.e820_start, w.e820_len, w.base, w.size);
	else if (strcmp(cmd, "run") == 0)
		return lq_guest_run(out, &w, a, b, (unsigned)c, d, sliced);
	else if (strcmp(cmd, "read") == 0)
		return lq_guest_read(out, &w, a, b, (unsigned)c, (unsigned)d);
	else if (strcmp(cmd, "hcall") == 0)
		return lq_guest_hcall(out, paths, &w, ops[op], a, strcmp(argv[4], "ram") == 0);
	else
		lq_guest_pages(out, &w, cmd, a, strcmp(cmd, "write") == 0 ? 1 : b, (unsigned)c);
	return 0;
}

#ifndef LQ_NO_MAIN
int main(int argc, char **argv)
{
	static const struct lq_guest_paths paths = { "/sys/firmware/memmap", "/dev/xen/xenbus", "/dev/mem",
						     "/dev/xen/privcmd", "/proc/self/pagemap" };

	setvbuf(stdout, NULL, _IOLBF, 0);
	return lq_guest_main(argc, argv, stdout, &paths);
}
#endif
