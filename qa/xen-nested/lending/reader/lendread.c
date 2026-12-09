// SPDX-License-Identifier: MIT
/*
 * lendread - borrower-side probe for the nested memory-lending run.
 *
 * Runs in the PVH borrower's busybox initrd, started by reader/init.  It reads
 * the lending window through /dev/mem: the guest kernel does not claim the
 * window in /proc/iomem, so CONFIG_STRICT_DEVMEM and CONFIG_IO_STRICT_DEVMEM
 * allow the mapping.  The start lines record whether open and mmap worked.
 *
 * Kernel command line (xl.cfg extra=):
 *   lend.base=ADDR  physical base of the window          (default 0x100000000)
 *   lend.ctl=OFF    window offset of the control page    (default 0)
 *   lend.a=OFF      window offset of word A, or "none"   (default 0x13018)
 *   lend.b=OFF      window offset of word B, or "none"   (default 0x25020)
 *   lend.period=MS  read period                          (default 1000)
 *
 * Every period it prints one line, "LR seq=N a=0x... b=0x...", then reads the
 * control block at lend.ctl (64-bit words: 0 magic "LENDCMD!", 1 id, 2 op,
 * 3-5 arguments).  A new id runs the command once and prints "LR cmd id=...".
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define PG 4096ULL
#define LENDCMD_MAGIC 0x21444d43444e454cULL /* "LENDCMD!" in memory order */
#define NONE UINT64_MAX

enum { OP_TOUCH = 1, OP_WRITE = 2, OP_READ = 3, OP_SETA = 4, OP_SETB = 5, OP_PERIOD = 6 };

struct map {
	void *base;
	size_t len;
	volatile uint64_t *p;
};

static uint64_t win_base = 0x100000000ULL;
static uint64_t off_ctl, off_a = 0x13018, off_b = 0x25020;
static uint64_t period_ms = 1000;
static int fd_ro = -1;

static void say(const char *fmt, ...)
{
	va_list ap;

	va_start(ap, fmt);
	vprintf(fmt, ap);
	va_end(ap);
	putchar('\n');
	fflush(stdout);
}

static uint64_t parse_u64(const char *s)
{
	return strcmp(s, "none") ? strtoull(s, NULL, 0) : NONE;
}

static void parse_cmdline(void)
{
	char buf[4096], *tok, *save = NULL;
	FILE *f = fopen("/proc/cmdline", "r");

	if (!f) {
		say("LR cmdline unreadable errno=%d", errno);
		return;
	}
	if (!fgets(buf, sizeof(buf), f))
		buf[0] = 0;
	fclose(f);
	for (tok = strtok_r(buf, " \n", &save); tok; tok = strtok_r(NULL, " \n", &save)) {
		if (!strncmp(tok, "lend.base=", 10))
			win_base = parse_u64(tok + 10);
		else if (!strncmp(tok, "lend.ctl=", 9))
			off_ctl = parse_u64(tok + 9);
		else if (!strncmp(tok, "lend.a=", 7))
			off_a = parse_u64(tok + 7);
		else if (!strncmp(tok, "lend.b=", 7))
			off_b = parse_u64(tok + 7);
		else if (!strncmp(tok, "lend.period=", 12))
			period_ms = parse_u64(tok + 12);
	}
}

/* Map LEN bytes at window offset OFF (rounded out to pages); 0 on success. */
static int map_window(struct map *m, uint64_t off, uint64_t len, int writable)
{
	uint64_t phys = win_base + off;
	uint64_t pg = phys & ~(PG - 1);
	uint64_t end = (phys + len + PG - 1) & ~(PG - 1);
	int fd = fd_ro;
	void *v;

	if (writable) {
		fd = open("/dev/mem", O_RDWR | O_CLOEXEC);
		if (fd < 0) {
			say("LR open /dev/mem O_RDWR failed errno=%d (%s)", errno, strerror(errno));
			return -1;
		}
	}
	v = mmap(NULL, (size_t)(end - pg), writable ? PROT_READ | PROT_WRITE : PROT_READ,
		 MAP_SHARED, fd, (off_t)pg);
	if (writable)
		close(fd);
	if (v == MAP_FAILED) {
		say("LR mmap /dev/mem phys=0x%" PRIx64 " len=0x%" PRIx64 " failed errno=%d (%s)",
		    pg, end - pg, errno, strerror(errno));
		return -1;
	}
	m->base = v;
	m->len = (size_t)(end - pg);
	m->p = (volatile uint64_t *)((char *)v + (phys - pg));
	return 0;
}

static void unmap(struct map *m)
{
	if (m->base)
		munmap(m->base, m->len);
	memset(m, 0, sizeof(*m));
}

/* Record the memory type the kernel chose for the window mappings. */
static void print_memtypes(void)
{
	char line[256];
	FILE *f = fopen("/sys/kernel/debug/x86/pat_memtype_list", "r");

	if (!f) {
		say("LR pat_memtype_list unavailable errno=%d (%s)", errno, strerror(errno));
		return;
	}
	while (fgets(line, sizeof(line), f)) {
		unsigned long long s, e;

		if (sscanf(line, "PAT: [mem 0x%llx-0x%llx]", &s, &e) == 2 &&
		    s >= win_base && s < win_base + (1ULL << 30)) {
			line[strcspn(line, "\n")] = 0;
			say("LR memtype %s", line);
		}
	}
	fclose(f);
}

static void sleep_ms(uint64_t ms)
{
	struct timespec ts = { (time_t)(ms / 1000), (long)(ms % 1000) * 1000000L };

	while (nanosleep(&ts, &ts) && errno == EINTR)
		;
}

static void retarget(struct map *m, uint64_t *off, uint64_t to, const char *name, uint64_t id)
{
	unmap(m);
	*off = to;
	if (to != NONE && map_window(m, to, 8, 0))
		*off = NONE;
	say("LR cmd id=%" PRIu64 " op=set%s off=0x%" PRIx64 " done", id, name, *off);
}

static void run_cmd(uint64_t id, uint64_t op, uint64_t a0, uint64_t a1, struct map *ma, struct map *mb)
{
	struct map m = { 0 };
	uint64_t o, x = 0, n = 0, last = 0;

	switch (op) {
	case OP_TOUCH: /* a0 offset, a1 length: read word 0 of every page */
		if (map_window(&m, a0, a1, 0)) {
			say("LR cmd id=%" PRIu64 " op=touch failed", id);
			return;
		}
		for (o = 0; o < a1; o += PG) {
			last = m.p[o / 8];
			x ^= last;
			n++;
		}
		unmap(&m);
		say("LR cmd id=%" PRIu64 " op=touch off=0x%" PRIx64 " len=0x%" PRIx64 " pages=%" PRIu64
		    " xor=0x%016" PRIx64 " last=0x%016" PRIx64 " done", id, a0, a1, n, x, last);
		return;
	case OP_WRITE: /* a0 offset, a1 value */
		if (map_window(&m, a0, 8, 1)) {
			say("LR cmd id=%" PRIu64 " op=write failed", id);
			return;
		}
		say("LR cmd id=%" PRIu64 " op=write off=0x%" PRIx64 " val=0x%016" PRIx64 " begin", id, a0, a1);
		*m.p = a1;
		say("LR cmd id=%" PRIu64 " op=write off=0x%" PRIx64 " readback=0x%016" PRIx64 " done", id, a0, *m.p);
		unmap(&m);
		return;
	case OP_READ:
		if (map_window(&m, a0, 8, 0)) {
			say("LR cmd id=%" PRIu64 " op=read failed", id);
			return;
		}
		say("LR cmd id=%" PRIu64 " op=read off=0x%" PRIx64 " begin", id, a0);
		say("LR cmd id=%" PRIu64 " op=read off=0x%" PRIx64 " val=0x%016" PRIx64 " done", id, a0, *m.p);
		unmap(&m);
		return;
	case OP_SETA:
		retarget(ma, &off_a, a0, "a", id);
		return;
	case OP_SETB:
		retarget(mb, &off_b, a0, "b", id);
		return;
	case OP_PERIOD:
		period_ms = a0;
		say("LR cmd id=%" PRIu64 " op=period ms=%" PRIu64 " done", id, a0);
		return;
	default:
		say("LR cmd id=%" PRIu64 " op=%" PRIu64 " unknown", id, op);
	}
}

static void word(char *out, size_t sz, struct map *m)
{
	if (m->p)
		snprintf(out, sz, "0x%016" PRIx64, *m->p);
	else
		snprintf(out, sz, "none");
}

int main(void)
{
	struct map mc = { 0 }, ma = { 0 }, mb = { 0 };
	uint64_t seq, last_id = 0;
	char a[24], b[24];

	parse_cmdline();
	say("LR start base=0x%" PRIx64 " ctl=0x%" PRIx64 " a=0x%" PRIx64 " b=0x%" PRIx64 " period=%" PRIu64,
	    win_base, off_ctl, off_a, off_b, period_ms);
	fd_ro = open("/dev/mem", O_RDONLY | O_CLOEXEC);
	if (fd_ro < 0) {
		say("LR devmem open failed errno=%d (%s)", errno, strerror(errno));
		return 1;
	}
	say("LR devmem open ok");
	if (map_window(&mc, off_ctl, 48, 0) ||
	    (off_a != NONE && map_window(&ma, off_a, 8, 0)) ||
	    (off_b != NONE && map_window(&mb, off_b, 8, 0)))
		return 1;
	say("LR devmem mmap ok: /dev/mem maps the unclaimed window under STRICT_DEVMEM");
	print_memtypes();
	for (seq = 1;; seq++) {
		word(a, sizeof(a), &ma);
		word(b, sizeof(b), &mb);
		say("LR seq=%" PRIu64 " a=%s b=%s", seq, a, b);
		if (mc.p[0] == LENDCMD_MAGIC) {
			uint64_t id = mc.p[1];

			if (id != last_id) {
				run_cmd(id, mc.p[2], mc.p[3], mc.p[4], &ma, &mb);
				last_id = id;
			}
		}
		sleep_ms(period_ms);
	}
}
