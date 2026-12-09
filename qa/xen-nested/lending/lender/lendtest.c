// SPDX-License-Identifier: MIT
/*
 * lendtest - dom0 lender test for the nested memory-lending run.
 *
 * Built with -Wall -Wextra -Werror -fsanitize=address,undefined against the
 * privcmd lane's UAPI header (include/uapi/xen/privcmd.h at 6ced75c76b17,
 * processed by that tree's scripts/headers_install.sh; see lender/build.sh).
 * The borrower runs reader/lendread, which prints the window words it reads on
 * its console; this program follows the console log that xenconsoled writes
 * (XENCONSOLED_TRACE=guest) and checks every line it sees.
 *
 * Usage: lendtest SCENARIO DOMID NAME CONSOLE-LOG [ARG]
 *   main      positive run, live rewrite, movement, ordering slots, negative
 *             cases, FAIL policy (borrower 1); ARG "interim" replaces the
 *             FAIL step by a teardown with the borrower paused
 *   teardown  xl destroy while lent, revokes after death (borrower 2)
 *   rofault   guest write to a read-only slot (borrower 3)
 *   f1        first lend on a hypervisor that is expected to refuse the map
 *   negative  UAPI negative cases and foreign maps on a paused borrower
 *   control   LEND_OPEN and LEND_SLOT on a control boot; ARG is "open-fails"
 *             or "enotty"
 *   asan-probe, ubsan-probe   prove the sanitizers are live (they abort)
 * The driver (scripts/dom0/lend-run.sh) creates the borrower paused, pins this
 * process to CPU 0.
 * Every observable is one "LT ..." line; checks print "LT CHECK ... PASS|FAIL"
 * and the last line is "LT RESULT PASS|FAIL".
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <immintrin.h>
#include <inttypes.h>
#include <poll.h>
#include <sched.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/inotify.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include <xen/privcmd.h>

#define PG 4096UL
#define LENDCMD_MAGIC 0x21444d43444e454cULL /* "LENDCMD!", see reader/lendread.c */
#define GUEST_WRITE_VAL 0x4c57524954455321ULL
#define RO_WRITE_VAL 0x4c524f5752495445ULL
#define LEND_MAX_SLOTS 4096 /* drivers/xen/privcmd-lend.c */

/* Window layout, in frames from the window's first GFN. */
#define W_CTL 0x0UL
#define W_A 0x10UL /* 16 pages, read-only slot */
#define W_B 0x20UL /* 16 pages, writable slot */
#define W_E 0x1000UL /* 128 slots of 128 pages, read-only */
#define W_F 0x8000UL /* one 64 MiB slot, read-only */
#define W_PROBE 0x20000UL /* frames for the "nothing changed" probes */
#define W_HOLE 0x30000UL /* a window frame that never has a slot */
#define NA 16UL
#define NB 16UL
#define E_SLOTS 128UL
#define E_PAGES 128UL
#define F_PAGES 16384UL
/* Window byte offsets the guest reads every period (lendread defaults). */
#define A_WORD 0x13018UL
#define B_WORD 0x25020UL

enum { S_CTL = 0, S_A = 1, S_B = 2, S_E = 10, S_F = 200 };
enum { OP_TOUCH = 1, OP_WRITE = 2, OP_READ = 3, OP_SETA = 4, OP_SETB = 5, OP_PERIOD = 6 };

struct region {
	const char *name;
	int fd;
	uint8_t *p;
	size_t len;
	uint64_t first; /* window frame of the first page */
	uint32_t tag;
};

struct wexp {
	bool on;
	uint64_t cur, prev, strict_from, good, bad;
};

static int domid;
static char dom_s[16];
static const char *conpath;
static uint64_t first_gfn, nr_gfn;
static int ncheck, nfail, marker_fd = -1;
static struct region ctl;
static uint64_t ctl_id;

static struct {
	int fd, ifd;
	char buf[1 << 16];
	size_t len;
	uint64_t last_seq, lines, last_cmd_id;
	char last_cmd[512];
	struct wexp a, b;
} con;

static void lt(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void lt(const char *fmt, ...)
{
	struct timespec ts;
	va_list ap;

	clock_gettime(CLOCK_MONOTONIC, &ts);
	printf("LT [%ld.%06ld] ", (long)ts.tv_sec, ts.tv_nsec / 1000);
	va_start(ap, fmt);
	vprintf(fmt, ap);
	va_end(ap);
	putchar('\n');
	fflush(stdout);
}

static bool check(bool ok, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
static bool check(bool ok, const char *fmt, ...)
{
	char buf[640];
	va_list ap;

	va_start(ap, fmt);
	vsnprintf(buf, sizeof(buf), fmt, ap);
	va_end(ap);
	ncheck++;
	if (!ok)
		nfail++;
	lt("CHECK %s %s", buf, ok ? "PASS" : "FAIL");
	return ok;
}

static __attribute__((noreturn)) void finish(void)
{
	lt("guest lines: a good=%" PRIu64 " bad=%" PRIu64 ", b good=%" PRIu64 " bad=%" PRIu64,
	   con.a.good, con.a.bad, con.b.good, con.b.bad);
	lt("RESULT %s (%d checks, %d failed)", nfail ? "FAIL" : "PASS", ncheck, nfail);
	exit(nfail ? 1 : 0);
}

static __attribute__((noreturn)) void die(const char *what)
{
	lt("FATAL %s: errno=%d (%s)", what, errno, strerror(errno));
	nfail++;
	finish();
}

static const char *ename(int e)
{
	const char *n = e ? strerrorname_np(e) : "0";

	return n ? n : "E?";
}

static uint64_t now_ns(void)
{
	struct timespec ts;

	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static void sleep_ms(long ms)
{
	struct timespec ts = { ms / 1000, (ms % 1000) * 1000000L };

	while (nanosleep(&ts, &ts) && errno == EINTR)
		;
}

/* A line in the ftrace buffer of this CPU, next to the privcmd tracepoints. */
static void marker(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void marker(const char *fmt, ...)
{
	char buf[256];
	va_list ap;

	va_start(ap, fmt);
	vsnprintf(buf, sizeof(buf), fmt, ap);
	va_end(ap);
	lt("MARK lendtest: %s", buf);
	if (marker_fd >= 0 && dprintf(marker_fd, "lendtest: %s\n", buf) < 0)
		lt("trace_marker write failed: errno=%d", errno);
}

/*
 * Run ARGV, wait for it, and return its exit status (-1 if it did not exit).
 * Combined stdout and stderr go to OUT (if given, NUL-terminated) and, unless
 * QUIET, to the log as "LT | " lines.
 */
static int run(const char *const argv[], char *out, size_t outsz, bool quiet)
{
	char buf[8192], *all = NULL, *s, *nl;
	size_t used = 0, cap = 0;
	int p[2], st, i;
	ssize_t n;
	pid_t pid;

	if (pipe2(p, O_CLOEXEC))
		die("pipe2");
	pid = fork();
	if (pid < 0)
		die("fork");
	if (pid == 0) {
		dup2(p[1], 1);
		dup2(p[1], 2);
		execvp(argv[0], (char *const *)argv);
		_exit(127);
	}
	close(p[1]);
	while ((n = read(p[0], buf, sizeof(buf))) != 0) {
		if (n < 0) {
			if (errno == EINTR)
				continue;
			break;
		}
		if (used + (size_t)n + 1 > cap) {
			cap = (used + (size_t)n + 1) * 2;
			all = realloc(all, cap);
			if (!all)
				die("realloc");
		}
		memcpy(all + used, buf, (size_t)n);
		used += (size_t)n;
	}
	close(p[0]);
	if (waitpid(pid, &st, 0) < 0)
		die("waitpid");
	if (!all) {
		all = calloc(1, 1);
		if (!all)
			die("calloc");
	}
	all[used] = 0;
	{
		char cmd[512] = "";
		size_t l = 0;

		for (i = 0; argv[i] && l < sizeof(cmd) - 1; i++)
			l += (size_t)snprintf(cmd + l, sizeof(cmd) - l, "%s%s", i ? " " : "", argv[i]);
		lt("$ %s -> %s %d", cmd, WIFEXITED(st) ? "exit" : "signal",
		   WIFEXITED(st) ? WEXITSTATUS(st) : WTERMSIG(st));
	}
	if (!quiet)
		for (s = all; *s; s = nl + 1) {
			nl = strchr(s, '\n');
			if (!nl) {
				lt("| %s", s);
				break;
			}
			*nl = 0;
			lt("| %s", s);
			*nl = '\n';
		}
	if (out && outsz) {
		snprintf(out, outsz, "%s", all);
	}
	free(all);
	return WIFEXITED(st) ? WEXITSTATUS(st) : -1;
}

static int xl(const char *verb)
{
	const char *argv[] = { "xl", verb, dom_s, NULL };

	return run(argv, NULL, 0, false);
}

/* Print the lines of "xl dmesg" that are new since the last call. */
static char dmesg_prev[1 << 20], dmesg_new[1 << 16];
static size_t dmesg_prev_len;
static int xl_dmesg_new(void)
{
	static char cur[1 << 20];
	const char *argv[] = { "xl", "dmesg", NULL };
	const char *start = cur, *s, *nl;
	size_t len, tail;
	int lines = 0;

	run(argv, cur, sizeof(cur), true);
	len = strlen(cur);
	if (dmesg_prev_len) {
		tail = dmesg_prev_len < 256 ? dmesg_prev_len : 256;
		s = memmem(cur, len, dmesg_prev + dmesg_prev_len - tail, tail);
		if (s)
			start = s + tail;
		else
			lt("xl dmesg: the previous end was not found (ring wrapped?); all lines follow");
	}
	dmesg_new[0] = 0;
	for (s = start; *s; s = nl + 1) {
		nl = strchr(s, '\n');
		if (!nl)
			break;
		lt("xl-dmesg| %.*s", (int)(nl - s), s);
		strncat(dmesg_new, s, (size_t)(nl - s + 1) < sizeof(dmesg_new) - strlen(dmesg_new) - 1 ?
				     (size_t)(nl - s + 1) : sizeof(dmesg_new) - strlen(dmesg_new) - 1);
		lines++;
	}
	memcpy(dmesg_prev, cur, len + 1);
	dmesg_prev_len = len;
	return lines;
}

/* Wait until a new "xl dmesg" line contains PAT; the line is copied to OUT. */
static bool wait_dmesg(const char *pat, int timeout_s, char *out, size_t outsz)
{
	uint64_t deadline = now_ns() + (uint64_t)timeout_s * 1000000000ULL;

	for (;;) {
		if (xl_dmesg_new()) {
			char *m = strstr(dmesg_new, pat);

			if (m) {
				char *b = m, *e = strchr(m, '\n');

				while (b > dmesg_new && b[-1] != '\n')
					b--;
				snprintf(out, outsz, "%.*s", (int)(e ? e - b : (long)strlen(b)), b);
				return true;
			}
		}
		if (now_ns() >= deadline) {
			lt("timeout after %d s waiting for \"%s\" in xl dmesg", timeout_s, pat);
			return false;
		}
		/* The hypervisor log has no change notification; re-read it every 200 ms. */
		sleep_ms(200);
	}
}

/* xl list state of DOMID, or false if it is not listed. */
static bool dom_state(char *state, size_t sz)
{
	static char out[1 << 14];
	const char *argv[] = { "xl", "list", NULL };
	char *s, *nl, name[128], st[32];
	int id;

	run(argv, out, sizeof(out), true);
	for (s = out; *s; s = nl + 1) {
		nl = strchr(s, '\n');
		if (nl)
			*nl = 0;
		if (sscanf(s, "%127s %d %*d %*d %31s", name, &id, st) == 3 && id == domid) {
			lt("xl list: %s", s);
			snprintf(state, sz, "%s", st);
			return true;
		}
		if (!nl)
			break;
	}
	lt("xl list: domain %d not listed", domid);
	return false;
}

static bool xs_exists(void)
{
	char path[64];
	const char *argv[] = { "xenstore-exists", path, NULL };

	snprintf(path, sizeof(path), "/local/domain/%d", domid);
	return run(argv, NULL, 0, true) == 0;
}

static bool wait_gone(int timeout_s)
{
	uint64_t deadline = now_ns() + (uint64_t)timeout_s * 1000000000ULL;
	char st[32];

	while (dom_state(st, sizeof(st))) {
		if (now_ns() >= deadline)
			return false;
		/* No change notification for a dying domain's release here: poll. */
		sleep_ms(200);
	}
	return true;
}

/* ---- console log of the borrower ---- */

static void check_word(char which, struct wexp *e, uint64_t seq, const char *tok)
{
	uint64_t v;

	if (!e->on)
		return;
	if (strncmp(tok, "0x", 2)) {
		e->bad++;
		nfail++;
		lt("CHECK guest-%c seq=%" PRIu64 " value=%.20s want=0x%016" PRIx64 " FAIL", which, seq, tok, e->cur);
		return;
	}
	v = strtoull(tok, NULL, 16);
	if (v == e->cur || (seq < e->strict_from && v == e->prev)) {
		e->good++;
		return;
	}
	e->bad++;
	nfail++;
	lt("CHECK guest-%c seq=%" PRIu64 " value=0x%016" PRIx64 " want=0x%016" PRIx64 " FAIL", which, seq, v, e->cur);
}

static void con_line(char *s)
{
	char *lr = strstr(s, "LR "), *pa, *pb;
	uint64_t seq, id;

	if (!lr)
		return;
	con.lines++;
	lt("< %s", lr);
	if (sscanf(lr, "LR seq=%" SCNu64, &seq) == 1) {
		pa = strstr(lr, " a=");
		pb = strstr(lr, " b=");
		if (pa)
			check_word('a', &con.a, seq, pa + 3);
		if (pb)
			check_word('b', &con.b, seq, pb + 3);
		con.last_seq = seq;
	} else if (sscanf(lr, "LR cmd id=%" SCNu64, &id) == 1 && strstr(lr, " done")) {
		con.last_cmd_id = id;
		snprintf(con.last_cmd, sizeof(con.last_cmd), "%s", lr);
	}
}

static void con_try_open(void)
{
	if (con.fd >= 0)
		return;
	con.fd = open(conpath, O_RDONLY | O_CLOEXEC);
	if (con.fd >= 0)
		lt("console log %s opened", conpath);
	else if (errno != ENOENT)
		die("open console log");
}

/*
 * xenconsoled creates the guest log at the guest's first output, which comes
 * only after the unpause.  A watch on the directory reports the creation and
 * every later write to the log.
 */
static void con_open(void)
{
	char dir[256], *slash;

	con.fd = -1;
	snprintf(dir, sizeof(dir), "%s", conpath);
	slash = strrchr(dir, '/');
	if (!slash)
		die("console log path");
	*slash = 0;
	con.ifd = inotify_init1(IN_CLOEXEC | IN_NONBLOCK);
	if (con.ifd < 0 || inotify_add_watch(con.ifd, dir, IN_CREATE | IN_MODIFY) < 0)
		die("inotify on the console log directory");
	con_try_open();
}

static void con_pump(void)
{
	char ev[4096], *s, *nl;
	ssize_t n;

	while (read(con.ifd, ev, sizeof(ev)) > 0)
		;
	con_try_open();
	if (con.fd < 0)
		return;
	for (;;) {
		n = read(con.fd, con.buf + con.len, sizeof(con.buf) - 1 - con.len);
		if (n < 0 && errno == EINTR)
			continue;
		if (n < 0)
			die("read console log");
		if (n == 0)
			break;
		con.len += (size_t)n;
		s = con.buf;
		while ((nl = memchr(s, '\n', (size_t)(con.buf + con.len - s)))) {
			*nl = 0;
			if (nl > s && nl[-1] == '\r')
				nl[-1] = 0;
			con_line(s);
			s = nl + 1;
		}
		con.len = (size_t)(con.buf + con.len - s);
		memmove(con.buf, s, con.len);
		if (con.len == sizeof(con.buf) - 1)
			con.len = 0;
	}
}

static bool c_seq(uint64_t n) { return con.last_seq >= n; }
static bool c_cmd(uint64_t id) { return con.last_cmd_id >= id; }

/* Wait for the console log to reach a state; inotify wakes us on each write. */
static bool con_wait(bool (*c)(uint64_t), uint64_t arg, int timeout_s, const char *what)
{
	uint64_t deadline = now_ns() + (uint64_t)timeout_s * 1000000000ULL, t;
	struct pollfd p = { .fd = 0, .events = POLLIN };
	int ms;

	for (;;) {
		con_pump();
		if (c(arg))
			return true;
		t = now_ns();
		if (t >= deadline) {
			lt("timeout after %d s waiting for %s", timeout_s, what);
			return false;
		}
		ms = (int)((deadline - t) / 1000000ULL);
		p.fd = con.ifd;
		poll(&p, 1, ms > 1000 ? 1000 : (ms < 1 ? 1 : ms));
	}
}

/* The guest's next lines must show V; the first one may still show the old value. */
static void expect_word(struct wexp *e, uint64_t v)
{
	con_pump();
	e->prev = e->on ? e->cur : v;
	e->cur = v;
	e->on = true;
	e->strict_from = con.last_seq + 2;
}

static bool wait_lines(int n, const char *what)
{
	uint64_t a = con.a.bad, b = con.b.bad;
	bool ok;

	con_pump();
	ok = con_wait(c_seq, con.last_seq + (uint64_t)n, 60, what);
	return check(ok && con.a.bad == a && con.b.bad == b,
		     "%s: %d more guest lines, all words as expected (last seq %" PRIu64 ")", what, n, con.last_seq);
}

/* ---- lent memory ---- */

static uint64_t pat(uint32_t tag, uint64_t i)
{
	return 0x4c00000000000000ULL | ((uint64_t)(tag & 0xffff) << 40) | (i & 0xffffffffffULL);
}

static void flush_range(const void *p, size_t len)
{
	const char *c;

	for (c = p; c < (const char *)p + len; c += 64)
		_mm_clflush(c);
	_mm_mfence();
}

static void fill(struct region *r, uint32_t tag)
{
	uint64_t *w = (uint64_t *)r->p;
	size_t i;

	for (i = 0; i < r->len / 8; i++)
		w[i] = pat(tag, i);
	flush_range(r->p, r->len);
	r->tag = tag;
}

static void region_new(struct region *r, const char *name, uint64_t first, size_t pages, uint32_t tag)
{
	r->name = name;
	r->first = first;
	r->len = pages * PG;
	r->tag = tag;
	r->fd = memfd_create(name, MFD_CLOEXEC);
	if (r->fd < 0)
		die("memfd_create");
	if (ftruncate(r->fd, (off_t)r->len))
		die("ftruncate");
	r->p = mmap(NULL, r->len, PROT_READ | PROT_WRITE, MAP_SHARED, r->fd, 0);
	if (r->p == MAP_FAILED)
		die("mmap memfd");
	if (tag)
		fill(r, tag);
	else
		memset(r->p, 0, r->len);
	lt("region %s: memfd %zu pages mapped shared at %p, window frames 0x%" PRIx64 "-0x%" PRIx64
	   " (gfn 0x%" PRIx64 "), pattern tag 0x%x", name, pages, (void *)r->p, first, first + pages - 1,
	   first_gfn + first, tag);
}

/* Expected word at window byte offset OFF inside region R. */
static uint64_t expect_at(const struct region *r, uint64_t off)
{
	return pat(r->tag, (off - r->first * PG) / 8);
}

static uint64_t touch_xor(const struct region *r)
{
	uint64_t x = 0;
	size_t j;

	for (j = 0; j < r->len / PG; j++)
		x ^= pat(r->tag, j * (PG / 8));
	return x;
}

static int pc_open(int restrict_to)
{
	int fd = open("/dev/xen/privcmd", O_RDWR | O_CLOEXEC);
	domid_t d;

	if (fd < 0)
		die("open /dev/xen/privcmd");
	if (restrict_to >= 0) {
		d = (domid_t)restrict_to;
		if (ioctl(fd, IOCTL_PRIVCMD_RESTRICT, &d))
			die("IOCTL_PRIVCMD_RESTRICT");
	}
	return fd;
}

static int lend_open(int pfd, int dom, uint64_t first, uint64_t nr, uint16_t flags, uint32_t reserved)
{
	struct privcmd_lend_open o = {
		.dom = (domid_t)dom, .flags = flags, .reserved = reserved, .first_gfn = first, .nr = nr,
	};
	int fd = ioctl(pfd, IOCTL_PRIVCMD_LEND_OPEN, &o);

	return fd < 0 ? -errno : fd;
}

static int lend_slot(int lfd, uint32_t op, uint32_t slot, uint32_t flags, uint64_t gfn, uint64_t nr,
		     const void *addr, uint32_t reserved)
{
	struct privcmd_lend_slot s = {
		.op = op, .slot = slot, .flags = flags, .reserved = reserved,
		.gfn = gfn, .nr = nr, .userspace_addr = (uint64_t)(uintptr_t)addr,
	};

	return ioctl(lfd, IOCTL_PRIVCMD_LEND_SLOT, &s) ? -errno : 0;
}

static int add_slot(int lfd, uint32_t slot, const struct region *r, size_t page_off, size_t pages,
		    bool writable, bool quiet)
{
	uint64_t gfn = first_gfn + r->first + page_off;
	int rc = lend_slot(lfd, PRIVCMD_LEND_SLOT_ADD, slot, writable ? PRIVCMD_LEND_F_WRITE : 0, gfn,
			   pages, r->p + page_off * PG, 0);

	if (!quiet || rc)
		lt("LEND_SLOT ADD slot=%u gfn=0x%" PRIx64 " nr=%zu flags=%s uaddr=%p (%s) -> %d %s", slot, gfn,
		   pages, writable ? "PRIVCMD_LEND_F_WRITE" : "0", (void *)(r->p + page_off * PG), r->name,
		   rc, ename(-rc));
	return rc;
}

static int del_slot(int lfd, uint32_t slot)
{
	int rc = lend_slot(lfd, PRIVCMD_LEND_SLOT_DELETE, slot, 0, 0, 0, NULL, 0);

	lt("LEND_SLOT DELETE slot=%u -> %d %s", slot, rc, ename(-rc));
	return rc;
}

static void ctl_init(void)
{
	volatile uint64_t *w = (volatile uint64_t *)ctl.p;

	w[1] = 0;
	w[0] = LENDCMD_MAGIC;
	flush_range(ctl.p, 64);
}

static uint64_t ctl_send(uint64_t op, uint64_t a0, uint64_t a1)
{
	volatile uint64_t *w = (volatile uint64_t *)ctl.p;

	w[2] = op;
	w[3] = a0;
	w[4] = a1;
	w[5] = 0;
	_mm_sfence();
	w[1] = ++ctl_id;
	flush_range(ctl.p, 64);
	lt("ctl send id=%" PRIu64 " op=%" PRIu64 " a0=0x%" PRIx64 " a1=0x%" PRIx64, ctl_id, op, a0, a1);
	return ctl_id;
}

/* Guest TOUCH of a whole region: every page read once, XOR of word 0 of each page. */
static bool guest_touch(const struct region *r, const char *what)
{
	uint64_t id = ctl_send(OP_TOUCH, r->first * PG, r->len), cid, off, len, pages, x;
	bool ok = con_wait(c_cmd, id, 600, what);

	if (ok && (sscanf(con.last_cmd, "LR cmd id=%" SCNu64 " op=touch off=0x%" SCNx64 " len=0x%" SCNx64
			  " pages=%" SCNu64 " xor=0x%" SCNx64, &cid, &off, &len, &pages, &x) != 5 || cid != id))
		ok = false;
	return check(ok && pages == r->len / PG && x == touch_xor(r),
		     "%s: guest read %" PRIu64 " pages of %s, xor 0x%016" PRIx64 " (want %zu pages, 0x%016" PRIx64 ")",
		     what, ok ? pages : 0, r->name, ok ? x : 0, r->len / PG, touch_xor(r));
}

static void window_from_xenstore(void)
{
	char path[128], out[128];
	const char *argv[] = { "xenstore-read", path, NULL };
	uint64_t base, size;

	snprintf(path, sizeof(path), "/local/domain/0/backend/virtio/%d/0/shm_base", domid);
	if (run(argv, out, sizeof(out), false))
		die("xenstore-read shm_base");
	base = strtoull(out, NULL, 0);
	snprintf(path, sizeof(path), "/local/domain/0/backend/virtio/%d/0/shm_size", domid);
	if (run(argv, out, sizeof(out), false))
		die("xenstore-read shm_size");
	size = strtoull(out, NULL, 0);
	first_gfn = base / PG;
	nr_gfn = size / PG;
	check(base == 0x100000000ULL && size == 0x40000000ULL,
	      "window from XenStore: shm_base 0x%" PRIx64 " shm_size 0x%" PRIx64 " -> first gfn 0x%" PRIx64
	      " nr 0x%" PRIx64 " (lendread's lend.base is 0x100000000)", base, size, first_gfn, nr_gfn);
}

/* ---- memory observables of the lender ---- */

static uint64_t pagemap_pfn(const void *va)
{
	uint64_t e = 0;
	int fd = open("/proc/self/pagemap", O_RDONLY | O_CLOEXEC);

	if (fd < 0)
		die("open pagemap");
	if (pread(fd, &e, sizeof(e), (off_t)((uintptr_t)va / PG * sizeof(e))) != (ssize_t)sizeof(e))
		die("pread pagemap");
	close(fd);
	return (e >> 63) ? (e & ((1ULL << 55) - 1)) : 0;
}

static unsigned resident(const struct region *r, char *map, size_t sz)
{
	unsigned char v[64];
	size_t i, n = r->len / PG;
	unsigned c = 0;

	if (n > sizeof(v) || n + 1 > sz)
		die("resident: region too large");
	if (mincore(r->p, r->len, v))
		die("mincore");
	for (i = 0; i < n; i++) {
		map[i] = (v[i] & 1) ? '1' : '0';
		c += v[i] & 1;
	}
	map[n] = 0;
	return c;
}

/* Rss and Swap (kB) of the mapping that starts at P, from /proc/self/smaps. */
static void smaps_of(const void *p, long *rss, long *swap)
{
	char line[256], want[32];
	FILE *f = fopen("/proc/self/smaps", "r");
	bool in = false;

	*rss = *swap = -1;
	if (!f)
		die("open smaps");
	snprintf(want, sizeof(want), "%lx-", (unsigned long)(uintptr_t)p);
	while (fgets(line, sizeof(line), f)) {
		if (strchr(line, '-') && strchr(line, ' ') && strchr(line, '-') < strchr(line, ' ')) {
			if (in)
				break;
			in = !strncmp(line, want, strlen(want));
			if (in)
				lt("smaps| %.*s", (int)strcspn(line, "\n"), line);
			continue;
		}
		if (!in)
			continue;
		if (!strncmp(line, "Rss:", 4) || !strncmp(line, "Swap:", 5) || !strncmp(line, "Shared_", 7) ||
		    !strncmp(line, "Private_", 8))
			lt("smaps| %.*s", (int)strcspn(line, "\n"), line);
		sscanf(line, "Rss: %ld", rss);
		sscanf(line, "Swap: %ld", swap);
	}
	fclose(f);
}

static long vmstat(const char *key)
{
	char line[128], k[64];
	long v, r = -1;
	FILE *f = fopen("/proc/vmstat", "r");

	if (!f)
		die("open vmstat");
	while (fgets(line, sizeof(line), f))
		if (sscanf(line, "%63s %ld", k, &v) == 2 && !strcmp(k, key))
			r = v;
	fclose(f);
	return r;
}

static const char *const vm_keys[] = {
	"pswpin", "pswpout", "pgmigrate_success", "pgmigrate_fail", "compact_migrate_scanned",
	"compact_free_scanned", "compact_isolated", "compact_success", "compact_fail", NULL,
};

static void vm_snap(long *v)
{
	int i;

	for (i = 0; vm_keys[i]; i++)
		v[i] = vmstat(vm_keys[i]);
}

static void vm_delta(const long *v0, const char *what)
{
	char buf[512];
	size_t l = 0;
	int i;

	for (i = 0; vm_keys[i]; i++)
		l += (size_t)snprintf(buf + l, sizeof(buf) - l, " %s+%ld", vm_keys[i], vmstat(vm_keys[i]) - v0[i]);
	lt("vmstat delta over %s:%s", what, buf);
}

/*
 * Proactive reclaim on node 0 (dom0 has one node; the kernel has no memcg)
 * frees the swap-cache copy left by MADV_PAGEOUT once its writeback is done.
 */
#define NODE_RECLAIM "/sys/devices/system/node/node0/reclaim"
static bool reclaim_until_released(const struct region *r, const void *pg, int *passes)
{
	const char *req = "16M swappiness=200";
	unsigned char v = 1;
	char map[64];
	int fd, i;

	for (i = 0; i < 300; i++) {
		if (mincore((void *)pg, PG, &v))
			die("mincore");
		if (!(v & 1))
			break;
		fd = open(NODE_RECLAIM, O_WRONLY | O_CLOEXEC);
		if (fd < 0)
			die("open " NODE_RECLAIM);
		if (write(fd, req, strlen(req)) < 0) {
			if (errno == EINVAL && strcmp(req, "16M")) {
				lt(NODE_RECLAIM ": \"%s\" refused (EINVAL), using \"16M\"", req);
				req = "16M";
			} else if (errno != EAGAIN) {
				lt(NODE_RECLAIM " write: errno=%d %s", errno, ename(errno));
			}
		}
		close(fd);
		/* Swap writeback completes asynchronously; retry in 20 ms steps, 6 s at most. */
		sleep_ms(20);
	}
	*passes = i;
	resident(r, map, sizeof(map));
	lt("after %d node-0 reclaim passes (\"%s\"): mincore %s", i, req, map);
	return !(v & 1);
}

/* dom0 maps one frame of the borrower through an unrestricted privcmd fd. */
static bool foreign_map(const char *what, uint64_t gfn, bool expect_ok)
{
	int fd = pc_open(-1), err = 0, rc, e;
	xen_pfn_t arr = (xen_pfn_t)gfn;
	void *m = mmap(NULL, PG, PROT_READ, MAP_SHARED, fd, 0);
	struct privcmd_mmapbatch_v2 b;
	uint64_t word = 0;

	if (m == MAP_FAILED)
		die("mmap privcmd");
	b = (struct privcmd_mmapbatch_v2){ .num = 1, .dom = (domid_t)domid, .addr = (uint64_t)(uintptr_t)m,
					   .arr = &arr, .err = &err };
	rc = ioctl(fd, IOCTL_PRIVCMD_MMAPBATCH_V2, &b);
	e = rc ? errno : 0;
	if (!rc && !err)
		word = *(volatile uint64_t *)m;
	lt("IOCTL_PRIVCMD_MMAPBATCH_V2 dom%d gfn 0x%" PRIx64 " (%s) -> rc %d errno %s, err[0] %d %s%s", domid, gfn,
	   what, rc, ename(e), err, ename(-err), (!rc && !err) ? ", mapped" : "");
	if (!rc && !err)
		lt("foreign map %s: first word 0x%016" PRIx64, what, word);
	munmap(m, PG);
	close(fd);
	return check(expect_ok ? (!rc && !err) : (rc || err),
		     "neg dom0 foreign map of %s gfn 0x%" PRIx64 ": %s (rc %d %s, err %s)", what, gfn,
		     expect_ok ? "maps (control)" : "refused", rc, ename(e), ename(-err));
}

/* ---- scenario steps ---- */

static int open_window(int *pfd)
{
	int lfd;

	*pfd = pc_open(domid);
	marker("open");
	lfd = lend_open(*pfd, domid, first_gfn, nr_gfn, 0, 0);
	check(lfd >= 0, "LEND_OPEN on a privcmd fd restricted to dom%d, gfn 0x%" PRIx64 " nr 0x%" PRIx64 " -> %d %s",
	      domid, first_gfn, nr_gfn, lfd, lfd < 0 ? ename(-lfd) : "(fd)");
	return lfd;
}

/* ctl (read-only), A (read-only) and B (writable) as in step 2 of the brief. */
static bool add_basic_slots(int lfd, struct region *A, struct region *B, uint32_t ta, uint32_t tb)
{
	bool ok;

	marker("slots");
	region_new(&ctl, "lend-ctl", W_CTL, 1, 0);
	ctl_init();
	region_new(A, "lend-A", W_A, NA, ta);
	region_new(B, "lend-B", W_B, NB, tb);
	ok = check(add_slot(lfd, S_CTL, &ctl, 0, 1, false, false) == 0, "ADD slot %d: control page, read-only", S_CTL);
	ok &= check(add_slot(lfd, S_A, A, 0, NA, false, false) == 0,
		    "ADD slot %d: region A, %lu pages, PRIVCMD_LEND_F_WRITE off", S_A, NA);
	ok &= check(add_slot(lfd, S_B, B, 0, NB, true, false) == 0,
		    "ADD slot %d: region B, %lu pages, PRIVCMD_LEND_F_WRITE", S_B, NB);
	expect_word(&con.a, expect_at(A, A_WORD));
	expect_word(&con.b, expect_at(B, B_WORD));
	return ok;
}

static void step_rewrite(struct region *A, struct region *B)
{
	uint64_t id, got;

	marker("rewrite");
	expect_word(&con.a, pat(0xa2, (A_WORD - W_A * PG) / 8));
	fill(A, 0xa2);
	expect_word(&con.b, pat(0xb2, (B_WORD - W_B * PG) / 8));
	fill(B, 0xb2);
	lt("dom0 rewrote A with tag 0xa2 and B with tag 0xb2 while lent");
	wait_lines(3, "step3 guest sees the live rewrite");
	check(con.a.cur == pat(0xa2, (A_WORD - W_A * PG) / 8), "step3 expected word A is now the 0xa2 pattern");
	marker("guest-write");
	id = ctl_send(OP_WRITE, B_WORD + 8, GUEST_WRITE_VAL);
	con_wait(c_cmd, id, 60, "guest write through the writable slot");
	got = *(volatile uint64_t *)(B->p + (B_WORD + 8 - W_B * PG));
	check(got == GUEST_WRITE_VAL, "step2 guest write through the writable slot reaches the memfd: 0x%016" PRIx64, got);
}

static void step_movement(struct region *A)
{
	uint8_t *pg = A->p + (A_WORD / PG - W_A) * PG;
	uint64_t pfn0, pfn1, pfn2, pfn3;
	long v0[16], rss, swap;
	char map[64];
	int passes, rc;
	void *filler;

	marker("pageout");
	pfn0 = pagemap_pfn(pg);
	lt("step4 word A page: lender pfn 0x%" PRIx64 ", mincore %u/%lu resident", pfn0, resident(A, map, sizeof(map)), NA);
	smaps_of(A->p, &rss, &swap);
	vm_snap(v0);
	xl("pause");
	rc = madvise(A->p, A->len, MADV_PAGEOUT);
	check(rc == 0, "step4 MADV_PAGEOUT on region A (16 lent pages) -> %d %s", rc, rc ? ename(errno) : "");
	lt("after MADV_PAGEOUT: mincore %s", (resident(A, map, sizeof(map)), map));
	check(reclaim_until_released(A, pg, &passes),
	      "step4 backing of the lent page released while lent: mincore 0 after MADV_PAGEOUT and %d reclaim passes",
	      passes);
	smaps_of(A->p, &rss, &swap);
	check(rss == 0 && swap >= (long)(NA * PG / 1024),
	      "step4 smaps of region A while lent: Rss %ld kB, Swap %ld kB (all 16 pages in swap)", rss, swap);
	vm_delta(v0, "pageout");
	check(vmstat("pswpout") > v0[1], "step4 pswpout rose by %ld", vmstat("pswpout") - v0[1]);
	/* Take the freed frames so that the re-fault cannot get the same one back. */
	filler = mmap(NULL, 64UL << 20, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	if (filler == MAP_FAILED)
		die("mmap filler");
	memset(filler, 0x5a, 64UL << 20);
	marker("pageout-unpause");
	xl("unpause");
	wait_lines(3, "step5 guest re-faults word A after the pageout");
	pfn1 = pagemap_pfn(pg);
	lt("step4 after the re-fault: lender pfn 0x%" PRIx64 ", mincore %u/%lu resident, pswpin +%ld", pfn1,
	   resident(A, map, sizeof(map)), NA, vmstat("pswpin") - v0[0]);
	check(pfn1 && pfn1 != pfn0, "step4 the re-faulted page has a different frame: pfn 0x%" PRIx64 " -> 0x%" PRIx64,
	      pfn0, pfn1);
	check(*(volatile uint64_t *)(pg + (A_WORD % PG)) == con.a.cur, "step4 lender's copy of word A intact after swap-in");

	marker("compact");
	vm_snap(v0);
	xl("pause");
	{
		int fd = open("/proc/sys/vm/compact_memory", O_WRONLY | O_CLOEXEC);

		if (fd < 0 || write(fd, "1", 1) != 1)
			die("write compact_memory");
		close(fd);
	}
	vm_delta(v0, "compact_memory");
	pfn2 = pagemap_pfn(pg);
	lt("step4 after compaction: lender pfn 0x%" PRIx64 " (before 0x%" PRIx64 "): %s", pfn2, pfn1,
	   pfn2 == pfn1 ? "not moved" : (pfn2 ? "moved" : "not present"));
	marker("compact-unpause");
	xl("unpause");
	wait_lines(3, "step5 guest reads word A after compaction");
	pfn3 = pagemap_pfn(pg);
	lt("step4 compaction result: pfn 0x%" PRIx64 " -> 0x%" PRIx64 " (%s); see privcmd_lend_resolve frames in the trace",
	   pfn1, pfn3, pfn3 != pfn1 ? "frame changed" : "frame unchanged");
	munmap(filler, 64UL << 20);
}

static void step_ordering(int lfd)
{
	static struct region E, F;
	uint64_t t0, dt, worst = 0, total = 0;
	unsigned k, bad = 0;
	int rc;

	marker("order-add");
	region_new(&E, "lend-E", W_E, E_SLOTS * E_PAGES, 0xe1);
	for (k = 0; k < E_SLOTS; k++)
		bad += add_slot(lfd, S_E + k, &E, k * E_PAGES, E_PAGES, false, true) != 0;
	check(!bad, "order ADD %lu read-only slots of %lu pages each (slots %d-%lu), %u failed", E_SLOTS, E_PAGES, S_E,
	      S_E + E_SLOTS - 1, bad);
	guest_touch(&E, "order fault-in");
	marker("order-sweep-begin");
	for (k = 0; k < E_SLOTS; k++) {
		t0 = now_ns();
		rc = madvise(E.p + (size_t)k * E_PAGES * PG, E_PAGES * PG, MADV_DONTNEED);
		dt = now_ns() - t0;
		bad += rc != 0;
		total += dt;
		worst = dt > worst ? dt : worst;
	}
	marker("order-sweep-end");
	check(!bad, "order MADV_DONTNEED on each of the %lu slots in turn (one invalidate each): slowest %" PRIu64
	      " us, mean %" PRIu64 " us", E_SLOTS, worst / 1000, total / E_SLOTS / 1000);
	guest_touch(&E, "order re-fault after the sweep");

	marker("slot64-add");
	region_new(&F, "lend-F", W_F, F_PAGES, 0xf1);
	check(add_slot(lfd, S_F, &F, 0, F_PAGES, false, false) == 0, "slot64 ADD slot %d: 64 MiB, read-only", S_F);
	guest_touch(&F, "slot64 fault-in of all 16384 pages");
	marker("slot64-revoke-begin");
	t0 = now_ns();
	rc = madvise(F.p, F.len, MADV_DONTNEED);
	dt = now_ns() - t0;
	marker("slot64-revoke-end");
	check(rc == 0, "slot64 MADV_DONTNEED over the fully faulted-in 64 MiB slot returned in %" PRIu64 " us", dt / 1000);
	guest_touch(&F, "slot64 re-fault of all 16384 pages");
	marker("slot64-delete-begin");
	t0 = now_ns();
	rc = del_slot(lfd, S_F);
	dt = now_ns() - t0;
	marker("slot64-delete-end");
	check(rc == 0, "slot64 DELETE of the fully faulted-in 64 MiB slot returned in %" PRIu64 " us", dt / 1000);
	munmap(F.p, F.len);
	close(F.fd);
}

static void step_negatives(int lfd, const struct region *A, bool live)
{
	struct region P;
	void *ro, *anon;
	int fd, e, st;
	pid_t pid;

	marker("neg-begin");
	fd = pc_open(domid + 1);
	e = lend_open(fd, domid, first_gfn, nr_gfn, 0, 0);
	check(e == -EPERM, "neg LEND_OPEN for dom%d on a fd restricted to dom%d -> %s (want EPERM)", domid, domid + 1,
	      e < 0 ? ename(-e) : "fd");
	if (e >= 0)
		close(e);
	close(fd);
	fd = pc_open(-1);
	e = lend_open(fd, domid, first_gfn, nr_gfn, 0, 0);
	check(e == -EPERM, "neg LEND_OPEN on an unrestricted privcmd fd -> %s (want EPERM)", e < 0 ? ename(-e) : "fd");
	if (e >= 0)
		close(e);
	close(fd);
	fd = pc_open(domid);
	e = lend_open(fd, domid, first_gfn, nr_gfn, 1, 0);
	check(e == -EINVAL, "neg LEND_OPEN flags=1 -> %s (want EINVAL)", e < 0 ? ename(-e) : "fd");
	e = lend_open(fd, domid, first_gfn, 0, 0, 0);
	check(e == -EINVAL, "neg LEND_OPEN nr=0 -> %s (want EINVAL)", e < 0 ? ename(-e) : "fd");
	e = lend_open(fd, domid, first_gfn, nr_gfn + 1, 0, 0);
	check(e == -EINVAL, "neg LEND_OPEN of 1 GiB + 1 frame -> %s (want EINVAL)", e < 0 ? ename(-e) : "fd");
	e = lend_open(fd, domid, first_gfn, nr_gfn, 0, 0);
	lt("neg second LEND_OPEN of the same window while the first is open -> %d %s (recorded)", e,
	   e < 0 ? ename(-e) : "fd");
	check(e < 0, "neg a second lending window over the open one is refused (%s)", e < 0 ? ename(-e) : "fd");
	if (e >= 0)
		close(e);
	close(fd);

	/* Probe slot indices start at 1000: the ordering slots use 10-137 and 200. */
	region_new(&P, "lend-probe", W_PROBE, 2, 0xc3);
	e = lend_slot(lfd, PRIVCMD_LEND_SLOT_ADD, S_A, 0, first_gfn + W_PROBE, 1, P.p, 0);
	check(e == -EEXIST, "neg ADD with slot index %d in use -> %s (want EEXIST)", S_A, ename(-e));
	e = lend_slot(lfd, PRIVCMD_LEND_SLOT_ADD, 1050, 0, first_gfn + W_A + 4, 2, P.p, 0);
	check(e == -EEXIST, "neg ADD overlapping slot A's frames -> %s (want EEXIST)", ename(-e));
	e = lend_slot(lfd, PRIVCMD_LEND_SLOT_ADD, 1051, 0, first_gfn + W_PROBE, 1, P.p + 8, 0);
	check(e == -EINVAL, "neg ADD with an unaligned userspace address -> %s (want EINVAL)", ename(-e));
	e = lend_slot(lfd, PRIVCMD_LEND_SLOT_ADD, 1052, 0, first_gfn + nr_gfn, 1, P.p, 0);
	check(e == -EINVAL, "neg ADD past the end of the window -> %s (want EINVAL)", ename(-e));
	e = lend_slot(lfd, PRIVCMD_LEND_SLOT_ADD, 1053, 0, first_gfn + W_PROBE, 0, P.p, 0);
	check(e == -EINVAL, "neg ADD nr=0 -> %s (want EINVAL)", ename(-e));
	e = lend_slot(lfd, PRIVCMD_LEND_SLOT_ADD, 1054, 2, first_gfn + W_PROBE, 1, P.p, 0);
	check(e == -EINVAL, "neg ADD flags=2 -> %s (want EINVAL)", ename(-e));
	e = lend_slot(lfd, PRIVCMD_LEND_SLOT_ADD, 1055, 0, first_gfn + W_PROBE, 1, P.p, 1);
	check(e == -EINVAL, "neg ADD reserved=1 -> %s (want EINVAL)", ename(-e));
	e = lend_slot(lfd, PRIVCMD_LEND_SLOT_ADD, LEND_MAX_SLOTS, 0, first_gfn + W_PROBE, 1, P.p, 0);
	check(e == -EINVAL, "neg ADD slot index %d -> %s (want EINVAL)", LEND_MAX_SLOTS, ename(-e));
	e = lend_slot(lfd, 3, 1056, 0, first_gfn + W_PROBE, 1, P.p, 0);
	lt("neg LEND_SLOT op=3 (unknown) -> %d %s (recorded)", e, ename(-e));
	check(e < 0, "neg LEND_SLOT with an unknown op is refused (%s)", ename(-e));
	ro = mmap(NULL, PG, PROT_READ, MAP_SHARED, P.fd, 0);
	if (ro == MAP_FAILED)
		die("mmap ro");
	e = lend_slot(lfd, PRIVCMD_LEND_SLOT_ADD, 1057, PRIVCMD_LEND_F_WRITE, first_gfn + W_PROBE, 1, ro, 0);
	check(e == -EACCES, "neg writable ADD over a read-only mapping -> %s (want EACCES)", ename(-e));
	munmap(ro, PG);
	anon = mmap(NULL, PG, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	if (anon == MAP_FAILED)
		die("mmap anon");
	memset(anon, 1, PG);
	e = lend_slot(lfd, PRIVCMD_LEND_SLOT_ADD, 1058, 0, first_gfn + W_PROBE, 1, anon, 0);
	check(e == -EOPNOTSUPP, "neg ADD over private anonymous memory -> %s (want EOPNOTSUPP)", ename(-e));
	munmap(anon, PG);
	pid = fork();
	if (pid < 0)
		die("fork");
	if (pid == 0) {
		e = lend_slot(lfd, PRIVCMD_LEND_SLOT_ADD, 1059, 0, first_gfn + W_PROBE, 1, P.p, 0);
		_exit(e == -EPERM ? 0 : (e < 0 ? -e : 200));
	}
	if (waitpid(pid, &st, 0) < 0)
		die("waitpid");
	check(WIFEXITED(st) && WEXITSTATUS(st) == 0,
	      "neg ADD from another process (forked child, other mm) -> EPERM (child status %d)", WEXITSTATUS(st));
	e = lend_slot(lfd, PRIVCMD_LEND_SLOT_DELETE, 1099, 0, 0, 0, NULL, 0);
	lt("neg DELETE of slot 1099 that does not exist -> %d %s (recorded)", e, ename(-e));
	check(e < 0, "neg DELETE of a missing slot is refused (%s)", ename(-e));
	e = lend_slot(lfd, PRIVCMD_LEND_SLOT_DELETE, S_A, 0, first_gfn, 0, NULL, 0);
	check(e == -EINVAL, "neg DELETE with gfn set -> %s (want EINVAL)", ename(-e));
	/* Nothing changed: no partial slot was left behind, and the real slots still work. */
	e = lend_slot(lfd, PRIVCMD_LEND_SLOT_ADD, 1050, 0, first_gfn + W_PROBE, 2, P.p, 0);
	check(e == 0, "neg nothing left behind: slot 1050 and the probe frames are still free (ADD -> %s)", ename(-e));
	if (!e)
		check(del_slot(lfd, 1050) == 0, "neg DELETE of the probe slot 1050");
	if (live)
		wait_lines(3, "neg guest words unchanged after the refused ioctls");

	marker("foreign-map");
	foreign_map("ordinary RAM (control)", 0x1000, true);
	foreign_map("window frame without a slot", first_gfn + W_HOLE, false);
	foreign_map(live ? "lent and present word-A frame" : "word-A frame of a slot (not faulted in)",
		    first_gfn + A_WORD / PG, false);
	check(*(volatile uint64_t *)(A->p + (A_WORD - W_A * PG)) == expect_at(A, A_WORD),
	      "neg lender's copy of word A unchanged after the foreign maps");
	if (live)
		wait_lines(3, "neg guest words unchanged after the foreign maps");
	marker("neg-end");
	munmap(P.p, P.len);
	close(P.fd);
}

/* Delete the slot the guest reads; Xen must crash the borrower (A9, A11). */
static void step_fail_policy(int pfd, int lfd)
{
	char line[512] = "", st[32];
	uint64_t seq;
	int e;

	marker("fail-policy");
	xl_dmesg_new();
	con_pump();
	seq = con.last_seq;
	e = del_slot(lfd, S_A);
	check(e == 0, "fail DELETE slot %d (word A) while the guest reads it every period -> %s", S_A, ename(-e));
	con.a.on = false;
	check(wait_dmesg("crashing domain", 60, line, sizeof(line)),
	      "fail Xen crashed the borrower: \"%s\"", line);
	check(strstr(line, "lender replied 0x2") != NULL, "fail the reason is the lender's IOREQ_FAULT_FAIL (2) reply");
	{
		/* Xen prints the address zero-padded: "lent gpa 0x00000100013018". */
		const char *g = strstr(line, "lent gpa ");
		unsigned long long gpa = 0;

		check(g && sscanf(g, "lent gpa %llx", &gpa) == 1 && gpa / PG == first_gfn + A_WORD / PG,
		      "fail the faulting address 0x%llx is word A's page in the deleted slot (gfn 0x%" PRIx64 ")",
		      gpa, first_gfn + A_WORD / PG);
	}
	con_pump();
	check(con.last_seq <= seq + 1, "fail no guest line after the one in flight (last seq %" PRIu64 ", at delete %" PRIu64 ")",
	      con.last_seq, seq);
	lt("fail after the crash, lending fd still open: listed=%d, /local/domain/%d %s", dom_state(st, sizeof(st)),
	   domid, xs_exists() ? "exists" : "absent");
	close(lfd);
	close(pfd);
	marker("fail-closed");
	check(wait_gone(60), "fail the domain is gone from xl list after the lending fd is closed");
	check(!xs_exists(), "fail /local/domain/%d is gone from XenStore", domid);
}

/*
 * Interim hypervisor (xen round 2 without R1-R4): no FAIL step and no death
 * while lent.  Pause the borrower, delete every slot (revokes with no fault in
 * flight), close the window, then destroy the borrower.
 */
static void step_clean_teardown(int pfd, int lfd)
{
	unsigned k, bad = 0;
	int rc;

	marker("clean-teardown");
	xl("pause");
	bad += del_slot(lfd, S_CTL) != 0;
	bad += del_slot(lfd, S_A) != 0;
	bad += del_slot(lfd, S_B) != 0;
	for (k = 0; k < E_SLOTS; k++)
		bad += lend_slot(lfd, PRIVCMD_LEND_SLOT_DELETE, S_E + k, 0, 0, 0, NULL, 0) != 0;
	check(!bad, "teardown: all %lu slots deleted with the borrower paused (%u failed)", 3 + E_SLOTS, bad);
	close(lfd);
	close(pfd);
	marker("clean-closed");
	rc = xl("destroy");
	check(rc == 0, "teardown: xl destroy after the window is closed -> exit %d", rc);
	check(wait_gone(60), "teardown: the borrower is gone from xl list");
	check(!xs_exists(), "teardown: /local/domain/%d is gone from XenStore", domid);
}

static void scenario_main(const char *mode)
{
	struct region A, B;
	int pfd, lfd;

	window_from_xenstore();
	lfd = open_window(&pfd);
	if (lfd < 0)
		finish();
	if (!add_basic_slots(lfd, &A, &B, 0xa1, 0xb1))
		finish();
	marker("unpause");
	xl("unpause");
	wait_lines(3, "step3 guest reads the lent pattern");
	step_rewrite(&A, &B);
	step_movement(&A);
	step_ordering(lfd);
	step_negatives(lfd, &A, true);
	wait_lines(2, "step5 guest still correct before the last step");
	if (!strcmp(mode, "interim"))
		step_clean_teardown(pfd, lfd);
	else
		step_fail_policy(pfd, lfd);
	xl_dmesg_new();
	finish();
}

static void scenario_teardown(void)
{
	char st[32], line[512];
	struct region A, B;
	int pfd, lfd, e, rc;
	bool listed;

	window_from_xenstore();
	lfd = open_window(&pfd);
	if (lfd < 0 || !add_basic_slots(lfd, &A, &B, 0xc1, 0xc2))
		finish();
	xl("unpause");
	wait_lines(3, "teardown guest reads the lent pattern");
	marker("destroy");
	xl_dmesg_new();
	rc = xl("destroy");
	check(rc == 0, "teardown xl destroy while slots are lent and the lending fd is open -> exit %d", rc);
	listed = dom_state(st, sizeof(st));
	check(listed, "teardown the domain stays listed (dying) while the lending fd is open: state %s",
	      listed ? st : "(not listed)");
	lt("teardown /local/domain/%d %s after xl destroy", domid, xs_exists() ? "exists" : "absent");
	marker("revoke-after-death");
	rc = madvise(A.p, A.len, MADV_DONTNEED);
	check(rc == 0, "teardown revoke of slot A after death (MADV_DONTNEED) returns -> %d", rc);
	rc = madvise(B.p, B.len, MADV_DONTNEED);
	check(rc == 0, "teardown revoke of slot B after death (MADV_DONTNEED) returns -> %d", rc);
	e = del_slot(lfd, S_B);
	check(e == 0, "teardown DELETE slot %d after death -> %s (revoke -ESRCH counts as done)", S_B, ename(-e));
	e = add_slot(lfd, 7, &A, 0, 1, false, false);
	check(e == -ESRCH, "teardown ADD on the dead window -> %s (want ESRCH)", ename(-e));
	xl_dmesg_new();
	check(!strstr(dmesg_new, "WARN") && !strstr(dmesg_new, "BUG") && !strstr(dmesg_new, "Assertion") &&
	      !strstr(dmesg_new, "FATAL") && !strstr(dmesg_new, "rash"),
	      "teardown no warning, assertion or crash in xl dmesg since xl destroy");
	listed = dom_state(st, sizeof(st));
	check(listed, "teardown still dying after the revokes, before the fd is closed: state %s", listed ? st : "-");
	close(lfd);
	close(pfd);
	marker("closed");
	check(wait_gone(60), "teardown the domain is gone from xl list after the lending fd is closed");
	check(!xs_exists(), "teardown /local/domain/%d is gone from XenStore", domid);
	if (xl_dmesg_new())
		check(!strstr(dmesg_new, "WARN") && !strstr(dmesg_new, "rash") && !strstr(dmesg_new, "Assertion"),
		      "teardown no warning after the fd close");
	(void)line;
	finish();
}

static void scenario_rofault(void)
{
	char line[512] = "";
	struct region A, B;
	uint64_t id, before;
	int pfd, lfd;

	window_from_xenstore();
	lfd = open_window(&pfd);
	if (lfd < 0 || !add_basic_slots(lfd, &A, &B, 0xd1, 0xd2))
		finish();
	xl("unpause");
	wait_lines(3, "rofault guest reads the lent pattern");
	marker("ro-write");
	xl_dmesg_new();
	before = *(volatile uint64_t *)(A.p + (A_WORD - W_A * PG));
	id = ctl_send(OP_WRITE, A_WORD, RO_WRITE_VAL);
	con.a.on = false;
	check(wait_dmesg("crashing domain", 60, line, sizeof(line)),
	      "rofault guest write to the read-only slot crashes the borrower: \"%s\"", line);
	con_pump();
	check(con.last_cmd_id < id, "rofault the guest never reported the write done");
	check(*(volatile uint64_t *)(A.p + (A_WORD - W_A * PG)) == before,
	      "rofault the lender's page is unchanged (0x%016" PRIx64 ")", before);
	close(lfd);
	close(pfd);
	check(wait_gone(60), "rofault the domain is gone after the lending fd is closed");
	check(!xs_exists(), "rofault /local/domain/%d is gone from XenStore", domid);
	finish();
}

/* Round-1 hypervisor: record what the first lend does (review finding F1). */
static void scenario_f1(void)
{
	char line[512] = "";
	struct region A, B;
	uint64_t deadline;
	bool crashed = false;
	int pfd, lfd;

	window_from_xenstore();
	lfd = open_window(&pfd);
	if (lfd < 0 || !add_basic_slots(lfd, &A, &B, 0xa1, 0xb1))
		finish();
	xl_dmesg_new();
	marker("f1-unpause");
	xl("unpause");
	deadline = now_ns() + 90ULL * 1000000000ULL;
	while (now_ns() < deadline) {
		con_pump();
		if (con.last_seq >= 3)
			break;
		if (xl_dmesg_new() && strstr(dmesg_new, "crashing domain")) {
			crashed = true;
			snprintf(line, sizeof(line), "%.*s", (int)strcspn(strstr(dmesg_new, "crashing domain") - 0, "\n"),
				 strstr(dmesg_new, "crashing domain"));
			break;
		}
		sleep_ms(200);
	}
	con_pump();
	lt("f1 outcome: guest lines %" PRIu64 " (last seq %" PRIu64 "), borrower crashed: %s", con.lines,
	   con.last_seq, crashed ? "yes" : "no");
	check(crashed && con.last_seq == 0,
	      "f1 the first lend fails: no guest value printed and Xen crashed the borrower (see privcmd_lend_resolve rc in the trace)");
	close(lfd);
	close(pfd);
	check(wait_gone(60), "f1 the domain is gone after the lending fd is closed");
	finish();
}

static void scenario_negative(void)
{
	struct region A, B;
	int pfd, lfd;

	window_from_xenstore();
	lfd = open_window(&pfd);
	if (lfd < 0 || !add_basic_slots(lfd, &A, &B, 0xa1, 0xb1))
		finish();
	con.a.on = con.b.on = false; /* the borrower stays paused */
	step_negatives(lfd, &A, false);
	close(lfd);
	close(pfd);
	finish();
}

static void scenario_control(const char *expect)
{
	uint8_t page[PG] __attribute__((aligned(4096)));
	int fd, e, s;

	window_from_xenstore();
	fd = pc_open(domid);
	e = lend_open(fd, domid, first_gfn, nr_gfn, 0, 0);
	lt("control LEND_OPEN on a fd restricted to dom%d -> %d %s", domid, e, e < 0 ? ename(-e) : "(fd)");
	s = lend_slot(fd, PRIVCMD_LEND_SLOT_ADD, 0, 0, first_gfn, 1, page, 0);
	lt("control LEND_SLOT on the privcmd fd -> %d %s", s, ename(-s));
	if (!strcmp(expect, "enotty")) {
		check(e == -ENOTTY, "control IOCTL_PRIVCMD_LEND_OPEN on the stock kernel -> %s (want ENOTTY)", ename(-e));
		check(s == -ENOTTY, "control IOCTL_PRIVCMD_LEND_SLOT on the stock kernel -> %s (want ENOTTY)", ename(-s));
	} else {
		check(e < 0, "control LEND_OPEN fails on the unpatched hypervisor -> %s", e < 0 ? ename(-e) : "fd");
	}
	if (e >= 0)
		close(e);
	close(fd);
	finish();
}

static char *volatile asan_probe_ptr;

int main(int argc, char **argv)
{
	cpu_set_t cs;
	char cpus[64] = "";
	unsigned i;
	size_t l = 0;

	setvbuf(stdout, NULL, _IOLBF, 0);
	if (argc >= 2 && !strcmp(argv[1], "asan-probe")) {
		/* UBSan checks no use-after-free, and the volatile pointer hides
		 * the free from -Wuse-after-free: only ASan can report this. */
		asan_probe_ptr = malloc(16);
		lt("asan-probe: writing to a 16-byte heap block after free()");
		free(asan_probe_ptr);
		asan_probe_ptr[0] = 1; /* must abort with heap-use-after-free */
		lt("asan-probe: no report: AddressSanitizer is not active");
		return 3;
	}
	if (argc >= 2 && !strcmp(argv[1], "ubsan-probe")) {
		volatile int x = INT32_MAX;

		lt("ubsan-probe: signed overflow");
		x = x + 1; /* must abort: -fno-sanitize-recover */
		lt("ubsan-probe: no report (%d): UBSan is not active", x);
		return 3;
	}
	if (argc < 5) {
		fprintf(stderr, "usage: %s main|teardown|rofault|f1|negative|control DOMID NAME CONSOLE-LOG [ARG]\n", argv[0]);
		return 2;
	}
	domid = atoi(argv[2]);
	snprintf(dom_s, sizeof(dom_s), "%d", domid);
	conpath = argv[4];
	if (!sched_getaffinity(0, sizeof(cs), &cs))
		for (i = 0; i < 64 && l < sizeof(cpus) - 4; i++)
			if (CPU_ISSET(i, &cs))
				l += (size_t)snprintf(cpus + l, sizeof(cpus) - l, "%s%u", l ? "," : "", i);
	lt("lendtest %s dom%d (%s), pid %d, CPU affinity %s", argv[1], domid, argv[3], getpid(), cpus);
	marker_fd = open("/sys/kernel/tracing/trace_marker", O_WRONLY | O_CLOEXEC);
	con_open();
	if (!strcmp(argv[1], "main"))
		scenario_main(argc > 5 ? argv[5] : "final");
	if (!strcmp(argv[1], "teardown"))
		scenario_teardown();
	if (!strcmp(argv[1], "rofault"))
		scenario_rofault();
	if (!strcmp(argv[1], "f1"))
		scenario_f1();
	if (!strcmp(argv[1], "negative"))
		scenario_negative();
	if (!strcmp(argv[1], "control"))
		scenario_control(argc > 5 ? argv[5] : "open-fails");
	fprintf(stderr, "unknown scenario %s\n", argv[1]);
	return 2;
}
