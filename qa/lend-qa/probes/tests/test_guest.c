/* Unit tests of lend-guest's argument validation, E820 and XenStore readers, the page pattern and hcall.
 * The sysfs tree is a temporary directory, xenstored is a TEST DOUBLE thread on a socketpair, and hcall's
 * hypercalls reach the TEST DOUBLE ioctl (no hypervisor). */
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#include "../common.h"
#include "../guest.h"
#include "../uapi/xen-privcmd-lend.h"
#include "../xen-abi.h"
#include "test-double.h"

static int failures;

static void expect(const char *name, int ok)
{
	printf("%s %s\n", ok ? "PASS" : "FAIL", name);
	failures += !ok;
}

static int guest(const char *args)
{
	char buf[256], *argv[8];
	int argc = 0;
	static const struct lq_guest_paths none = { "/nonexistent", "/nonexistent", "/nonexistent", "/nonexistent", "/nonexistent" };

	snprintf(buf, sizeof buf, "lend-guest %s", args);
	for (char *t = strtok(buf, " "); t && argc < 8; t = strtok(NULL, " "))
		argv[argc++] = t;
	FILE *out = fopen("/dev/null", "w");
	int rc = lq_guest_main(argc, argv, out, &none);
	fclose(out);
	return rc;
}

static void entry(const char *dir, int n, const char *type, const char *start, const char *end)
{
	char path[256];

	snprintf(path, sizeof path, "%s/%d", dir, n);
	mkdir(path, 0700);
	const char *names[] = { "type", "start", "end" }, *values[] = { type, start, end };
	for (int i = 0; i < 3; i++) {
		snprintf(path, sizeof path, "%s/%d/%s", dir, n, names[i]);
		FILE *f = fopen(path, "w");
		fprintf(f, "%s\n", values[i]);
		fclose(f);
	}
}

static void *xenstored_double(void *arg)
{
	static const char *const table[][2] = {
		{ "device/virtio-mmio", "0" },
		{ "device/virtio-mmio/0/backend", "/local/domain/0/backend/virtio/7/0" },
		{ "/local/domain/0/backend/virtio/7/0/shm_base", "0x140000000" },
		{ "/local/domain/0/backend/virtio/7/0/shm_size", "0x40000000" },
	};
	int fd = *(int *)arg;
	uint32_t hdr[4];
	char path[256];

	while (read(fd, hdr, sizeof hdr) == sizeof hdr && hdr[3] < sizeof path && read(fd, path, hdr[3]) == (ssize_t)hdr[3]) {
		const char *reply = "ENOENT";
		uint32_t type = LQ_XS_ERROR;
		for (size_t i = 0; i < sizeof table / sizeof table[0]; i++)
			if (strcmp(table[i][0], path) == 0)
				reply = table[i][1], type = hdr[0];
		uint32_t rhdr[4] = { type, hdr[1], 0, (uint32_t)strlen(reply) + (type == LQ_XS_DIRECTORY) };
		if (write(fd, rhdr, sizeof rhdr) != sizeof rhdr || write(fd, reply, rhdr[3]) != (ssize_t)rhdr[3])
			break;
	}
	return NULL;
}

/* hcall on the window: the window is PROT_NONE here, so a CPU load or store through it kills the child (or makes ASan
 * exit 1). The child exits 10 plus hcall's status: 10 issued, 11 a setup step failed before the hypercall (grant-copy
 * finds no frame numbers in the absent pagemap). */
static int window_untouched(const char *op)
{
	pid_t pid = fork();
	int status = 0;

	if (pid == 0) {
		static const struct lq_guest_paths paths = { "/nonexistent", "/nonexistent", "/nonexistent", "/dev/null",
							     "/nonexistent" };
		void *map = mmap(NULL, 16 * LQ_PAGE, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
		struct lq_window w = { .base = 0x140000000, .size = 0x40000000, .map = map };
		FILE *out = fopen("/dev/null", "w");

		_exit(map == MAP_FAILED || !out ? 2 : 10 + lq_guest_hcall(out, &paths, &w, op, 0, 0));
	}
	return pid > 0 && waitpid(pid, &status, 0) == pid && WIFEXITED(status)
	       && (WEXITSTATUS(status) == 10 || WEXITSTATUS(status) == 11);
}

/* read over a TEST DOUBLE window (anonymous memory, no /dev/mem) of PAGES pages, pinned to CPU: its exit status,
 * and its output line in *line (to free). */
static int read_line(uint64_t *map, uint64_t pages, unsigned cpu, char **line)
{
	size_t len = 0;
	struct lq_window w = { .base = 0x140000000, .size = pages * LQ_PAGE, .map = map };
	FILE *out = open_memstream(line, &len);
	int rc = lq_guest_read(out, &w, 0, pages, 1, cpu);

	fclose(out);
	return rc;
}

/* check of generation 1 over a TEST DOUBLE window of PAGES pages (anonymous memory, no /dev/mem): its output line in
 * *line (to free). */
static void check_line(uint64_t *map, uint64_t pages, char **line)
{
	size_t len = 0;
	struct lq_window w = { .base = 0x140000000, .size = pages * LQ_PAGE, .map = map };
	FILE *out = open_memstream(line, &len);

	lq_guest_pages(out, &w, "check", 0, pages, 1);
	fclose(out);
}

/* One hcall through the TEST DOUBLE ioctl, whose hypercalls return results[] in order, and the TEST DOUBLE lq_mmap,
 * which keeps a failure set in lq_double.mmap_errno: lend-guest's exit status, and its output line in line[]. */
static int hcall_line(const char *op, int ram, const char *privcmd, const char *pagemap, const int *results,
		      unsigned n, char *line, size_t cap)
{
	const struct lq_guest_paths paths = { "/nonexistent", "/nonexistent", "/nonexistent", privcmd, pagemap };
	void *map = mmap(NULL, 16 * LQ_PAGE, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	struct lq_window w = { .base = 0x140000000, .size = 0x40000000, .map = map };
	char *text = NULL;
	size_t len = 0;
	FILE *out = open_memstream(&text, &len);
	int rc = -1, mmap_errno = lq_double.mmap_errno;

	memset(&lq_double, 0, sizeof lq_double);
	lq_double.mmap_errno = mmap_errno;
	for (unsigned i = 0; i < n; i++)
		lq_double.results[i] = results[i];
	lq_double.nr_results = n;
	if (out && map != MAP_FAILED)
		rc = lq_guest_hcall(out, &paths, &w, op, 0, ram);
	if (out)
		fclose(out);
	snprintf(line, cap, "%s", text ? text : "");
	free(text);
	if (map != MAP_FAILED)
		munmap(map, 16 * LQ_PAGE);
	return rc;
}

/* hcall on ordinary RAM gives an extent back before it populates one. The TEST DOUBLE's ioctl returns 0 (no extent
 * done), so the decrease fails and must be the only hypercall. */
static int ram_decrease_first(const char *op, const char *pagemap)
{
	const struct lq_guest_paths paths = { "/nonexistent", "/nonexistent", "/nonexistent", "/dev/null", pagemap };
	void *map = mmap(NULL, 16 * LQ_PAGE, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	struct lq_window w = { .base = 0x140000000, .size = 0x40000000, .map = map };
	FILE *out = fopen("/dev/null", "w");
	uint64_t call[6];
	int rc = -1;

	memset(&lq_double, 0, sizeof lq_double);
	if (out && map != MAP_FAILED)
		rc = lq_guest_hcall(out, &paths, &w, op, 0, 1);
	if (out)
		fclose(out);
	if (map != MAP_FAILED)
		munmap(map, 16 * LQ_PAGE);
	memcpy(call, lq_double.args[0], sizeof call);
	return rc == 0 && lq_double.calls == 1 && lq_double.requests[0] == IOCTL_PRIVCMD_HYPERCALL
	       && call[0] == LQ_HYPERVISOR_memory_op && call[1] == LQ_XENMEM_decrease_reservation;
}

/* The peer form through the TEST DOUBLE (S08): Xen's CPUID names this domain 5, and grant ops answer version and
 * status. */
static void peer_double(uint32_t version, int16_t status)
{
	memset(&lq_double, 0, sizeof lq_double);
	lq_double.gnt_version = version;
	lq_double.gnt_status = status;
	lq_double.cpuid_base = 0x40000000;
	lq_double.cpuid_flags = LQ_XEN_HVM_CPUID_DOMID_PRESENT;
	lq_double.cpuid_domid = 5;
}

/* One peer-form run on borrower domain 7: privcmd is a one-page scratch file that IOCTL_PRIVCMD_MMAP_RESOURCE fills
 * with table[] (the borrower's grant-table frame 0), hypercalls return results[] in order. lend-guest's exit status;
 * its output in text[] and the frame as it was left in left[]. */
static int peer_run(const char *op, uint64_t gfn, const char *pagemap, const uint8_t *table, const int *results,
		    unsigned n, char *text, size_t cap, uint8_t *left)
{
	char privcmd[] = "/tmp/lend-qa-privcmd-XXXXXX";
	int fd = mkstemp(privcmd), rc = -1;
	const struct lq_guest_paths paths = { "/nonexistent", "/nonexistent", "/nonexistent", privcmd, pagemap };
	char *buf = NULL;
	size_t len = 0;
	FILE *out = open_memstream(&buf, &len);

	lq_double.resource = table;
	for (unsigned i = 0; i < n; i++)
		lq_double.results[i] = results[i];
	lq_double.nr_results = n;
	if (fd >= 0 && out && ftruncate(fd, LQ_PAGE) == 0)
		rc = lq_guest_peer(out, &paths, op, 7, gfn);
	if (out)
		fclose(out);
	snprintf(text, cap, "%s", buf ? buf : "");
	free(buf);
	if (fd >= 0) {
		if (pread(fd, left, LQ_PAGE, 0) != LQ_PAGE)
			rc = -1;
		close(fd);
		unlink(privcmd);
	}
	return rc;
}

/* Grant entry 7 of a grant-table frame */
static struct lq_grant_entry_v1 entry7(const uint8_t *frame)
{
	struct lq_grant_entry_v1 e;

	memcpy(&e, frame + 7 * sizeof e, sizeof e);
	return e;
}

/* Whether ioctl call n (1-based) of the TEST DOUBLE was hypercall op with sub-command cmd */
static int called(unsigned n, uint64_t op, uint64_t cmd)
{
	struct privcmd_hypercall h;

	if (n == 0 || n > LQ_DOUBLE_HISTORY || lq_double.requests[n - 1] != IOCTL_PRIVCMD_HYPERCALL)
		return 0;
	memcpy(&h, lq_double.args[n - 1], sizeof h);
	return h.op == op && h.arg[0] == cmd;
}

/* run of THREADS threads over a TEST DOUBLE window (anonymous memory, no /dev/mem) of PAGES pages for 500 ms: its exit
 * status, and its output in *text (to free). */
static int run_text(uint64_t *map, uint64_t pages, unsigned threads, bool sliced, char **text)
{
	size_t len = 0;
	struct lq_window w = { .base = 0x140000000, .size = pages * LQ_PAGE, .map = map };
	FILE *out = open_memstream(text, &len);
	int rc = lq_guest_run(out, &w, 0, pages, threads, 500, sliced);

	fclose(out);
	return rc;
}

/* Counts the OBS lines of run output TEXT (consumed): obs[t] for thread t < n naming PAGE (any page if PAGE is -1)
 * with gen GEN and seq SEQ (any seq if SEQ is -1); every other OBS line in *other. */
static void count_obs(char *text, unsigned n, unsigned *obs, int64_t page, int64_t gen, int64_t seq, unsigned *other)
{
	char *save = NULL;

	for (char *line = text ? strtok_r(text, "\n", &save) : NULL; line; line = strtok_r(NULL, "\n", &save)) {
		unsigned th, cpu;
		uint64_t p, s;
		int64_t g;

		if (sscanf(line, "OBS thread=%u cpu=%u page=%" SCNu64 " gen=%" SCNd64 " seq=%" SCNu64, &th, &cpu, &p, &g, &s) != 5)
			continue;
		if (th < n && cpu == th && (page < 0 || p == (uint64_t)page) && g == gen && (seq < 0 || s == (uint64_t)seq))
			obs[th]++;
		else
			(*other)++;
	}
}

/* R6-R66 (S10): sliced, 4 threads on a 64-page window each print one routine OBS line, for the first page of their own
 * slice (16 * thread), and the page planted with a wrong word prints gen=-1 from the thread whose slice holds it.
 * Unsliced (S07's run), every thread still prints every page. */
static void test_run_sliced_gives_each_thread_its_own_slice(void)
{
	enum { PAGES = 64, THREADS = 4, SPAN = PAGES / THREADS, PLANTED = 37 };
	uint64_t *map = mmap(NULL, PAGES * LQ_PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	unsigned first[THREADS] = { 0 }, planted[THREADS] = { 0 }, every[2] = { 0 }, ok = 1, other = 0, other2 = 0;
	char *text = NULL;
	int rc = 1, rc2 = 1;

	if (map != MAP_FAILED) {
		for (uint64_t p = 0; p < PAGES; p++)
			lq_fill_page(map + p * LQ_PAGE_WORDS, 1, p);
		map[PLANTED * LQ_PAGE_WORDS + 3] ^= 1;
		rc = run_text(map, PAGES, THREADS, true, &text);
		for (unsigned t = 0; t < THREADS; t++) {	/* one routine line each: first read, own slice */
			char *copy = text ? strdup(text) : NULL;
			unsigned one[THREADS] = { 0 }, rest = 0;

			count_obs(copy, THREADS, one, t * SPAN, 1, 0, &rest);
			first[t] = one[t];
			free(copy);
		}
		count_obs(text, THREADS, planted, PLANTED, -1, -1, &other);
		free(text);
		text = NULL;
		rc2 = run_text(map, 8, 2, false, &text);
		count_obs(text, 2, every, -1, 1, -1, &other2);
		free(text);
		munmap(map, PAGES * LQ_PAGE);
	}
	for (unsigned t = 0; t < THREADS; t++)
		ok &= first[t] == 1 && planted[t] == (unsigned)(t == PLANTED / SPAN);
	/* every OBS line other than the planted page's is a thread's first read: other counts exactly those 4 */
	expect("run-sliced-gives-each-thread-its-own-slice", rc == 0 && ok && other == THREADS);
	expect("run-unsliced-every-thread-reads-every-page", rc2 == 0 && every[0] == 8 && every[1] == 8 && other2 == 0);
}

int main(void)
{
	setvbuf(stdout, NULL, _IOLBF, 0);	/* lines already printed survive a test that crashes the process */
	printf("lend-guest unit tests: temporary sysfs tree, a TEST DOUBLE xenstored and a TEST DOUBLE ioctl "
	       "(no hypervisor, no /dev/mem)\n");
	expect("usage-unknown", guest("frobnicate") == 2);
	expect("usage-window-args", guest("window 1") == 2);
	expect("usage-check-pages-zero", guest("check 0 0 1") == 2);
	expect("usage-gen-too-big", guest("fill 0 1 65536") == 2);
	expect("usage-threads-zero", guest("run 0 16 0 100") == 2);
	expect("usage-threads-too-many", guest("run 0 16 65 100") == 2);
	expect("usage-duration-zero", guest("run 0 16 4 0") == 2);
	expect("usage-run-sliced-pages-not-a-multiple-of-threads", guest("run 0 18 4 100 sliced") == 2);
	expect("usage-run-mode-unknown", guest("run 0 16 4 100 slices") == 2);
	expect("valid-sliced-run-args-reach-discovery", guest("run 0 16 4 100 sliced") == 1);
	test_run_sliced_gives_each_thread_its_own_slice();
	expect("usage-hcall-op", guest("hcall copy 0 window") == 2);
	expect("usage-hcall-target", guest("hcall copy-in 0 rom") == 2);
	expect("usage-peer-domid", guest("hcall grant-map 32752 0x140000") == 2);
	expect("usage-peer-gfn-32", guest("hcall grant-copy 7 0x100000000") == 2 && guest("hcall foreign-map 7 0x100000000") == 1);
	expect("usage-peer-op", guest("hcall copy-in 7 0x140000") == 2);
	expect("valid-args-reach-discovery", guest("check 0 1 1") == 1);
	expect("usage-read-cpu-missing", guest("read 0 1 1") == 2);
	expect("usage-read-cpu-too-big", guest("read 0 1 1 1024") == 2);
	expect("valid-read-args-reach-discovery", guest("read 0 1 1 1") == 1);

	char *read_out = NULL;
	uint64_t *pages = mmap(NULL, 5 * LQ_PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	if (pages == MAP_FAILED)
		return 1;
	lq_fill_page(pages, 1, 0);
	memset(pages + LQ_PAGE_WORDS, 0xff, 2 * LQ_PAGE);
	memset(pages + 4 * LQ_PAGE_WORDS, 0xff, LQ_PAGE);
	pages[4 * LQ_PAGE_WORDS + 7] = 0;
	int rc = read_line(pages, 5, 0, &read_out);
	expect("read-classifies-pages", rc == 0 && strcmp(read_out, "READ first=0 pages=5 gen=1 cpu=0 on=0 lent=1 ones=2 other=2 "
						      "first_lent=0\n") == 0);
	free(read_out);
	munmap(pages, 5 * LQ_PAGE);
	uint64_t *none = mmap(NULL, LQ_PAGE, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	rc = read_line(none, 1, CPU_SETSIZE - 1, &read_out);
	expect("read-unpinned-touches-nothing", none != MAP_FAILED && rc == 1 && strstr(read_out, "READ cpu=1023 result=error") == read_out);
	free(read_out);
	munmap(none, LQ_PAGE);
	/* R6-R61: check names the first word that does not hold its generation's pattern, as read (all ones from an
	 * unbacked GFN), or - when every page holds it */
	char *check_out = NULL;
	uint64_t *checked = mmap(NULL, 3 * LQ_PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	if (checked == MAP_FAILED)
		return 1;
	for (unsigned p = 0; p < 3; p++)
		lq_fill_page(checked + p * LQ_PAGE_WORDS, 1, p);
	check_line(checked, 3, &check_out);
	expect("check-no-bad-word", strcmp(check_out, "CHECK first=0 pages=3 gen=1 bad=0 first_bad=-1 first_bad_word=-\n") == 0);
	free(check_out);
	checked[LQ_PAGE_WORDS + 5] = ~0ull;
	memset(checked + 2 * LQ_PAGE_WORDS, 0, LQ_PAGE);
	check_line(checked, 3, &check_out);
	expect("check-first-bad-word", strcmp(check_out, "CHECK first=0 pages=3 gen=1 bad=2 first_bad=1 "
						 "first_bad_word=0xffffffffffffffff\n") == 0);
	free(check_out);
	munmap(checked, 3 * LQ_PAGE);

	char dir[] = "/tmp/lend-qa-memmap-XXXXXX";
	if (!mkdtemp(dir))
		return 1;
	entry(dir, 0, "System RAM", "0x0", "0x13fffffff");
	entry(dir, 1, "Reserved", "0x140000000", "0x17fffffff");
	entry(dir, 2, "System RAM", "0x180000000", "0x1ffffffff");
	uint64_t start = 0, len = 0;
	expect("e820-window-inside-reserved", lq_e820_find(dir, 0x140000000, 0x40000000, &start, &len) == 0
	       && start == 0x140000000 && len == 0x40000000);
	expect("e820-window-crossing-end", lq_e820_find(dir, 0x140000000, 0x40001000, &start, &len) != 0);
	expect("e820-system-ram-is-not-window", lq_e820_find(dir, 0x0, 0x1000, &start, &len) != 0);
	char cmd[128];
	snprintf(cmd, sizeof cmd, "rm -r %s", dir);
	expect("cleanup", system(cmd) == 0);

	int sv[2];
	pthread_t server;
	uint64_t base = 0, size = 0;
	char why[128] = "";
	if (socketpair(AF_UNIX, SOCK_STREAM, 0, sv) || pthread_create(&server, NULL, xenstored_double, &sv[1]))
		return 1;
	expect("xenstore-window", lq_xenstore_window(sv[0], &base, &size, why, sizeof why) == 0 && base == 0x140000000
	       && size == 0x40000000);
	char reply[64];
	size_t n;
	expect("xenstore-error-reply", lq_xs_request(sv[0], LQ_XS_READ, "device/missing", reply, sizeof reply, &n) != 0
	       && strcmp(reply, "ENOENT") == 0);
	close(sv[0]);
	pthread_join(server, NULL);
	close(sv[1]);

	uint64_t page[LQ_PAGE_WORDS];
	lq_fill_page(page, 5, 9);
	expect("pattern-word", page[3] == ((uint64_t)5 << 48 | (uint64_t)9 << 16 | 3));
	expect("pattern-matches", lq_page_ok(page, 5, 9));
	expect("pattern-other-gen", !lq_page_ok(page, 6, 9));
	expect("pattern-other-page", !lq_page_ok(page, 5, 8));
	page[511] ^= 1;
	expect("pattern-one-word-changed", !lq_page_ok(page, 5, 9));

	static const char *const ops[] = { "copy-in", "copy-out", "grant-copy", "decrease", "populate", "populate-2m" };
	for (size_t i = 0; i < sizeof ops / sizeof ops[0]; i++) {
		snprintf(cmd, sizeof cmd, "hcall-window-untouched-%s", ops[i]);
		expect(cmd, window_untouched(ops[i]));
	}
	/* A fake pagemap: the probe's fixed RAM extent at 0x40000000 is present frames 0x80000.. */
	char pagemap[] = "/tmp/lend-qa-pagemap-XXXXXX";
	uint64_t entries[512];
	int fd = mkstemp(pagemap);
	for (unsigned i = 0; i < 512; i++)
		entries[i] = 1ull << 63 | (0x80000 + i);
	int faked = fd >= 0 && pwrite(fd, entries, sizeof entries, 0x40000000 / LQ_PAGE * sizeof entries[0])
				      == (ssize_t)sizeof entries;
	if (fd >= 0)
		close(fd);
	for (size_t i = 3; i < sizeof ops / sizeof ops[0]; i++) {
		snprintf(cmd, sizeof cmd, "hcall-ram-decrease-first-%s", ops[i]);
		expect(cmd, faked && ram_decrease_first(ops[i], pagemap));
	}
	/* The hypercall's own result (S08 decision 1): no count folded into 0 or -EINVAL, a setup failure marked as such. */
	char line[256];
	static const int one_one[] = { 1, 1 }, zero[] = { 0 }, count[] = { 131072 };
	expect("hcall-ram-extents-per-step", faked
	       && hcall_line("populate-2m", 1, "/dev/null", pagemap, one_one, 2, line, sizeof line) == 0
	       && strcmp(line, "HCALL op=populate-2m page=0 target=ram rc=1 unchanged=1 steps=decrease:1,populate:1\n") == 0);
	expect("hcall-window-zero-extents", hcall_line("decrease", 0, "/dev/null", pagemap, zero, 1, line, sizeof line) == 0
	       && strcmp(line, "HCALL op=decrease page=0 target=window rc=0 steps=decrease:0\n") == 0);
	expect("hcall-setup-open-marked", hcall_line("copy-in", 0, "/nonexistent", pagemap, NULL, 0, line, sizeof line) == 1
	       && strcmp(line, "HCALL op=copy-in page=0 target=window setup=open errno=ENOENT\n") == 0);
	expect("hcall-setup-pagemap-marked",
	       hcall_line("decrease", 1, "/dev/null", "/nonexistent", NULL, 0, line, sizeof line) == 1
	       && strcmp(line, "HCALL op=decrease page=0 target=ram setup=pagemap errno=ENOENT\n") == 0);
	expect("hcall-copy-in-ram-count", hcall_line("copy-in", 1, "/dev/null", pagemap, count, 1, line, sizeof line) == 0
	       && strcmp(line, "HCALL op=copy-in page=0 target=ram rc=131072 unchanged=1\n") == 0);
	/* R6-R59: the 2 MiB RAM extent is a hugetlb page the borrower reserved at boot, the 4 KiB one ordinary memory; no
	 * free hugetlb page is a setup failure with mmap's own errno */
	const int fixed = MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE;
	expect("hcall-ram-2m-hugetlb", faked && ram_decrease_first("populate-2m", pagemap)
	       && lq_double.mmap_flags == (fixed | MAP_HUGETLB | MAP_HUGE_2MB));
	expect("hcall-ram-4k-not-hugetlb", faked && ram_decrease_first("populate", pagemap) && lq_double.mmap_flags == fixed);
	lq_double.mmap_errno = ENOMEM;
	expect("hcall-ram-2m-no-hugepage", faked
	       && hcall_line("populate-2m", 1, "/dev/null", pagemap, one_one, 2, line, sizeof line) == 1
	       && strcmp(line, "HCALL op=populate-2m page=0 target=ram setup=hugepage errno=ENOMEM\n") == 0);
	lq_double.mmap_errno = 0;
	/* The peer form (S08): an empty grant-table frame; the hole and the copy page are frame 0x80000 of the fake pagemap */
	static uint8_t peer_table[LQ_PAGE], peer_busy[LQ_PAGE], peer_left[LQ_PAGE];
	static const int map_bad[] = { 0x40013, 0, 1, 0, 1 }, map_ok[] = { 0x40013, 0, 1, 0, 0, 1 },
			 map_unpopulated[] = { 0x40013, 0, 1, 0, 0 }, two_ok[] = { 0x40013, 0 }, copy_ok[] = { 0x40013, 0, 0 };
	char peer_text[512];
	struct lq_grant_entry_v1 pat, pafter, theirs = { LQ_GTF_permit_access, 0, 0x1234 };
	struct lq_gnttab_map_grant_ref pm;
	struct lq_gnttab_unmap_grant_ref pu;
	struct lq_gnttab_copy pc;
	struct privcmd_mmapbatch_v2 pb;
	int prc;

	peer_double(1, -9);
	prc = peer_run("grant-map", 0x140000, pagemap, peer_table, map_bad, 5, peer_text, sizeof peer_text, peer_left);
	memcpy(&pat, lq_double.gnt_entry, sizeof pat);
	memcpy(&pm, lq_double.gnt_ops[0], sizeof pm);
	pafter = entry7(peer_left);
	expect("peer-grant-map-window", faked && prc == 0
	       && strcmp(peer_text, "HCALL op=grant-map dom=7 gfn=0x140000 rc=0 status=-9\n") == 0
	       && pat.flags == (LQ_GTF_permit_access | LQ_GTF_readonly) && pat.domid == 5 && pat.frame == 0x140000
	       && pm.host_addr == 0x80000ull * LQ_PAGE && pm.ref == 7 && pm.dom == 7
	       && pm.flags == (LQ_GNTMAP_host_map | LQ_GNTMAP_readonly) && pafter.flags == 0 && pafter.domid == 0
	       && pafter.frame == 0 && lq_double.calls == 6 && called(4, LQ_HYPERVISOR_memory_op, LQ_XENMEM_decrease_reservation)
	       && called(5, LQ_HYPERVISOR_grant_table_op, LQ_GNTTABOP_map_grant_ref)
	       && called(6, LQ_HYPERVISOR_memory_op, LQ_XENMEM_populate_physmap));
	peer_double(1, 0);
	prc = peer_run("grant-map", 0x8a000, pagemap, peer_table, map_ok, 6, peer_text, sizeof peer_text, peer_left);
	memcpy(&pu, lq_double.gnt_ops[1], sizeof pu);
	expect("peer-grant-map-ram-unmapped", faked && prc == 0
	       && strcmp(peer_text, "HCALL op=grant-map dom=7 gfn=0x8a000 rc=0 status=0\n") == 0
	       && pu.host_addr == 0x80000ull * LQ_PAGE && pu.handle == 42 && lq_double.calls == 7
	       && called(6, LQ_HYPERVISOR_grant_table_op, LQ_GNTTABOP_unmap_grant_ref)
	       && called(7, LQ_HYPERVISOR_memory_op, LQ_XENMEM_populate_physmap) && entry7(peer_left).flags == 0);
	peer_double(1, 0);
	prc = peer_run("grant-copy", 0x8a000, pagemap, peer_table, copy_ok, 3, peer_text, sizeof peer_text, peer_left);
	memcpy(&pat, lq_double.gnt_entry, sizeof pat);
	memcpy(&pc, lq_double.gnt_ops[2], sizeof pc);
	expect("peer-grant-copy", faked && prc == 0
	       && strcmp(peer_text, "HCALL op=grant-copy dom=7 gfn=0x8a000 rc=0 status=0\n") == 0
	       && pc.flags == LQ_GNTCOPY_source_gref && pc.source.gmfn == 7 && pc.source.domid == 7
	       && pc.dest.gmfn == 0x80000 && pc.dest.domid == LQ_DOMID_SELF && pc.len == 64
	       && pat.flags == (LQ_GTF_permit_access | LQ_GTF_readonly) && pat.domid == 5 && pat.frame == 0x8a000
	       && entry7(peer_left).flags == 0 && lq_double.calls == 4);
	peer_double(1, 0);
	lq_double.fail_call = 2;
	lq_double.fail_call_errno = EPERM;
	prc = peer_run("grant-map", 0x140000, pagemap, peer_table, two_ok, 2, peer_text, sizeof peer_text, peer_left);
	expect("peer-no-target", prc == 1 && lq_double.calls == 2
	       && strcmp(peer_text, "HCALL op=grant-map dom=7 gfn=0x140000 setup=target errno=EPERM\n") == 0);
	peer_double(1, 0);
	lq_double.fail_call = 2;
	lq_double.fail_call_errno = EPERM;
	prc = peer_run("foreign-map", 0x140000, pagemap, peer_table, two_ok, 2, peer_text, sizeof peer_text, peer_left);
	expect("peer-no-target-foreign", prc == 1 && lq_double.calls == 2
	       && strcmp(peer_text, "FOREIGN dom=7 gfn=0x140000 setup=target result=error errno=EPERM\n") == 0);
	peer_double(1, 0);
	lq_double.fail_call = 1;
	lq_double.fail_call_errno = EPERM;
	prc = peer_run("grant-copy", 0x8a000, pagemap, peer_table, NULL, 0, peer_text, sizeof peer_text, peer_left);
	expect("peer-privcmd-restricted", prc == 1
	       && strcmp(peer_text, "HCALL op=grant-copy dom=7 gfn=0x8a000 setup=privcmd errno=EPERM\n") == 0);
	memcpy(peer_busy + 7 * sizeof theirs, &theirs, sizeof theirs);
	peer_double(1, 0);
	prc = peer_run("grant-map", 0x140000, pagemap, peer_busy, two_ok, 2, peer_text, sizeof peer_text, peer_left);
	pafter = entry7(peer_left);
	expect("peer-grant-ref-busy", prc == 1 && lq_double.calls == 3 && pafter.flags == LQ_GTF_permit_access
	       && pafter.frame == 0x1234
	       && strcmp(peer_text, "HCALL op=grant-map dom=7 gfn=0x140000 setup=grant-ref errno=EBUSY\n") == 0);
	peer_double(2, 0);
	prc = peer_run("grant-copy", 0x8a000, pagemap, peer_table, two_ok, 2, peer_text, sizeof peer_text, peer_left);
	expect("peer-grant-version", prc == 1
	       && strcmp(peer_text, "HCALL op=grant-copy dom=7 gfn=0x8a000 setup=grant-version\n") == 0);
	peer_double(1, 0);
	lq_double.cpuid_base = 0;
	prc = peer_run("grant-copy", 0x8a000, pagemap, peer_table, two_ok, 2, peer_text, sizeof peer_text, peer_left);
	expect("peer-domid-unknown", prc == 1
	       && strcmp(peer_text, "HCALL op=grant-copy dom=7 gfn=0x8a000 setup=domid\n") == 0);
	peer_double(1, 0);
	lq_double.frame_err = -EINVAL;
	prc = peer_run("foreign-map", 0x140000, pagemap, peer_table, two_ok, 2, peer_text, sizeof peer_text, peer_left);
	memcpy(&pb, lq_double.args[2], sizeof pb);
	expect("peer-foreign-map-window", prc == 0 && lq_double.calls == 3 && lq_double.batch_frame == 0x140000
	       && lq_double.requests[2] == IOCTL_PRIVCMD_MMAPBATCH_V2 && pb.num == 1 && pb.dom == 7
	       && strcmp(peer_text, "FOREIGN dom=7 gfn=0x140000 rc=0 frame_err=-22 result=error errno=EINVAL\n") == 0);
	peer_double(1, 0);
	prc = peer_run("foreign-map", 0x8a000, pagemap, peer_table, two_ok, 2, peer_text, sizeof peer_text, peer_left);
	expect("peer-foreign-map-ram", prc == 0
	       && strcmp(peer_text, "FOREIGN dom=7 gfn=0x8a000 rc=0 frame_err=0 result=ok\n") == 0);
	peer_double(1, -9);
	prc = peer_run("grant-map", 0x140000, pagemap, peer_table, map_unpopulated, 5, peer_text, sizeof peer_text,
		       peer_left);
	expect("peer-populate-undone", faked && prc == 1
	       && strcmp(peer_text, "HCALL op=grant-map dom=7 gfn=0x140000 rc=0 status=-9\nCLEANUP step=populate rc=0\n") == 0);
	peer_double(1, -9);
	lq_double.gnt_leave_reading = 1;
	prc = peer_run("grant-map", 0x140000, pagemap, peer_table, map_bad, 5, peer_text, sizeof peer_text, peer_left);
	expect("peer-hole-refilled-after-busy-entry", faked && prc == 1 && lq_double.calls == 6
	       && called(6, LQ_HYPERVISOR_memory_op, LQ_XENMEM_populate_physmap)
	       && strcmp(peer_text, "HCALL op=grant-map dom=7 gfn=0x140000 rc=0 status=-9\nCLEANUP step=grant-ref rc=-16\n") == 0);
	unlink(pagemap);
	printf("%s: %d failure(s)\n", failures ? "FAIL" : "PASS", failures);
	return failures ? 1 : 0;
}
