/* Unit tests of lend-guest's argument validation, E820 and XenStore readers, the page pattern and hcall.
 * The sysfs tree is a temporary directory, xenstored is a TEST DOUBLE thread on a socketpair, and hcall's
 * hypercalls reach the TEST DOUBLE ioctl (no hypervisor). */
#include <fcntl.h>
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

/* One hcall through the TEST DOUBLE ioctl, whose hypercalls return results[] in order: lend-guest's exit status, and
 * its output line in line[]. */
static int hcall_line(const char *op, int ram, const char *privcmd, const char *pagemap, const int *results,
		      unsigned n, char *line, size_t cap)
{
	const struct lq_guest_paths paths = { "/nonexistent", "/nonexistent", "/nonexistent", privcmd, pagemap };
	void *map = mmap(NULL, 16 * LQ_PAGE, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	struct lq_window w = { .base = 0x140000000, .size = 0x40000000, .map = map };
	char *text = NULL;
	size_t len = 0;
	FILE *out = open_memstream(&text, &len);
	int rc = -1;

	memset(&lq_double, 0, sizeof lq_double);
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
	expect("usage-hcall-op", guest("hcall copy 0 window") == 2);
	expect("usage-hcall-target", guest("hcall copy-in 0 rom") == 2);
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
	unlink(pagemap);
	printf("%s: %d failure(s)\n", failures ? "FAIL" : "PASS", failures);
	return failures ? 1 : 0;
}
