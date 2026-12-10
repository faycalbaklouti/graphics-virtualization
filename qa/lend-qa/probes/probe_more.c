#include "probe.h"

#include <drm/amdgpu_drm.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/uio.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static uint64_t now_ns(void)
{
	struct timespec ts;

	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (uint64_t)ts.tv_sec * 1000000000u + (uint64_t)ts.tv_nsec;
}

/* Hold the pages behind [map, map+len) in a pipe, so a stale translation would read old data, not freed memory. */
static int quarantine(void *map, size_t len)
{
	int fds[2];

	if (pipe2(fds, O_CLOEXEC) < 0)
		return -1;
	fcntl(fds[1], F_SETPIPE_SZ, (int)len);
	struct iovec iov = { .iov_base = map, .iov_len = len };
	if (vmsplice(fds[1], &iov, 1, SPLICE_F_NONBLOCK) < 0) {
		close(fds[0]);
		close(fds[1]);
		return -1;
	}
	close(fds[1]);
	return fds[0];
}

struct round_stats {
	uint64_t done, max_ns;
	int err;
};

/*
 * Decision 8 (round 3): before the next punch, wait until the borrower has faulted pages of generation gen back in,
 * so the next round finds frames lent.  collect relays lend-guest's first OBS line of that generation as the input
 * line "resident <gen>" and bounds the wait; any other line, or the end of input, ends the rounds.
 */
static int await_resident(struct lq_probe *p, const struct lq_buf *b, unsigned gen)
{
	char *line = NULL;
	size_t cap = 0;
	unsigned got;
	char extra;

	fprintf(p->out, "AWAIT name=%s gen=%u\n", b->name, gen);
	fflush(p->out);
	bool ok = getline(&line, &cap, p->in) > 0 && sscanf(line, "resident %u %c", &got, &extra) == 1 && got == gen;
	free(line);
	return ok ? 0 : EPROTO;
}

static struct round_stats run_rounds(struct lq_probe *p, struct lq_buf *b, uint64_t count, bool punch, bool print,
				     bool wait)
{
	struct round_stats s = { 0 };
	size_t len = b->pages * LQ_PAGE;
	int held[LQ_QUARANTINE] = { -1, -1, -1, -1 };

	for (uint64_t k = 0; k < count && !s.err; k++) {
		uint64_t t0 = now_ns();
		unsigned gen = (unsigned)((k + 2) % (LQ_MAX_GEN + 1));
		if (punch) {
			if (held[k % LQ_QUARANTINE] >= 0)
				close(held[k % LQ_QUARANTINE]);
			held[k % LQ_QUARANTINE] = quarantine(b->map, len);
			if (fallocate(b->fd, FALLOC_FL_PUNCH_HOLE | FALLOC_FL_KEEP_SIZE, 0, (off_t)len) < 0)
				s.err = errno;
			else
				s.err = lq_pattern_write(p, b, gen);
		} else if (mprotect(b->map, len, PROT_READ) < 0 || mprotect(b->map, len, PROT_READ | PROT_WRITE) < 0) {
			s.err = errno;
		}
		uint64_t dt = now_ns() - t0;
		s.max_ns = dt > s.max_ns ? dt : s.max_ns;
		s.done += !s.err;
		if (print && !s.err)
			fprintf(p->out, "ROUND name=%s i=%" PRIu64 " gen=%u elapsed_ns=%" PRIu64 "\n", b->name, k, gen, dt);
		if (wait && !s.err && k + 1 < count)
			s.err = await_resident(p, b, gen);
	}
	for (int i = 0; i < LQ_QUARANTINE; i++)
		if (held[i] >= 0)
			close(held[i]);
	return s;
}

int cmd_rounds(struct lq_probe *p, int argc, char **argv)
{
	uint64_t count;
	struct lq_buf *b;
	bool wait = argc == 5 && strcmp(argv[4], "await") == 0;

	if ((argc != 4 && !wait) || !(b = lq_buf_get(p, argv[1])) || !b->map || b->is_bo
	    || !lq_parse_u64(argv[2], 1000000, &count) || (strcmp(argv[3], "mprotect") && strcmp(argv[3], "punch"))
	    || (wait && strcmp(argv[3], "punch")))
		return lq_usage(p, "rounds NAME COUNT mprotect|punch [await] (a mapped memfd; await needs punch)");
	struct round_stats s = run_rounds(p, b, count, strcmp(argv[3], "punch") == 0, true, wait);
	fprintf(p->out, "ROUNDS name=%s done=%" PRIu64 " max_ns=%" PRIu64, b->name, s.done, s.max_ns);
	lq_result(p, s.err);
	return 0;
}

static bool stopped(pid_t pid)
{
	char path[64], buf[256];

	snprintf(path, sizeof path, "/proc/%d/stat", (int)pid);
	for (int tries = 0; tries < 200; tries++) {
		int fd = open(path, O_RDONLY | O_CLOEXEC);
		ssize_t n = fd < 0 ? -1 : read(fd, buf, sizeof buf - 1);
		if (fd >= 0)
			close(fd);
		char *state = n > 0 ? (buf[n] = 0, strrchr(buf, ')')) : NULL;
		if (state && state[1] == ' ' && state[2] == 'T')
			return true;
		usleep(10000);
	}
	return false;
}

int cmd_rounds_helper(struct lq_probe *p, int argc, char **argv)
{
	uint64_t count;
	struct lq_buf *b;
	int fds[2];
	struct { int owner_stopped; struct round_stats s; } r = { 0, { 0, 0, 0 } };
	bool wait = argc == 4 && strcmp(argv[3], "await") == 0;

	if ((argc != 3 && !wait) || !(b = lq_buf_get(p, argv[1])) || !b->map || b->is_bo
	    || !lq_parse_u64(argv[2], 1000000, &count))
		return lq_usage(p, "rounds-helper NAME COUNT [await] (a mapped memfd)");
	fflush(p->out);
	if (pipe2(fds, O_CLOEXEC) < 0) {
		fprintf(p->out, "HELPER name=%s owner_stopped=0 done=0 max_ns=0", b->name);
		lq_result(p, errno);
		return 0;
	}
	pid_t owner = getpid(), helper = fork();
	if (helper == 0) {
		kill(owner, SIGSTOP);
		r.owner_stopped = stopped(owner);
		r.s = run_rounds(p, b, count, true, false, wait);
		kill(owner, SIGCONT);
		_exit(write(fds[1], &r, sizeof r) == sizeof r ? 0 : 1);
	}
	close(fds[1]);
	int err = helper < 0 ? errno : read(fds[0], &r, sizeof r) == sizeof r ? r.s.err : EIO;
	close(fds[0]);
	if (helper > 0)
		waitpid(helper, NULL, 0);
	fprintf(p->out, "HELPER name=%s owner_stopped=%d done=%" PRIu64 " max_ns=%" PRIu64, b->name, r.owner_stopped, r.s.done,
		r.s.max_ns);
	lq_result(p, err);
	return 0;
}

int cmd_sweep(struct lq_probe *p, int argc, char **argv)
{
	struct lq_buf *b;

	if (argc != 2 || !(b = lq_buf_get(p, argv[1])) || !b->map)
		return lq_usage(p, "sweep NAME (mapped)");
	uint64_t t0 = now_ns();
	int err = madvise(b->map, b->pages * LQ_PAGE, MADV_DONTNEED) < 0 ? errno : 0;
	fprintf(p->out, "SWEEP name=%s pages=%" PRIu64 " elapsed_ns=%" PRIu64, b->name, b->pages, now_ns() - t0);
	lq_result(p, err);
	return 0;
}

int cmd_bo(struct lq_probe *p, int argc, char **argv)
{
	uint64_t bytes;

	if (argc != 4 || !lq_parse_name(argv[1]) || lq_buf_get(p, argv[1]) || p->nbufs == LQ_MAX_BUFS
	    || !lq_parse_u64(argv[2], (uint64_t)LQ_MAX_PAGES * LQ_PAGE, &bytes) || bytes == 0 || bytes % LQ_PAGE
	    || (strcmp(argv[3], "vram") && strcmp(argv[3], "gtt")))
		return lq_usage(p, "bo NAME BYTES vram|gtt (new name, page multiple)");
	union drm_amdgpu_gem_create create = { .in = { .bo_size = bytes, .alignment = LQ_PAGE,
		.domains = strcmp(argv[3], "vram") == 0 ? AMDGPU_GEM_DOMAIN_VRAM : AMDGPU_GEM_DOMAIN_GTT,
		.domain_flags = AMDGPU_GEM_CREATE_CPU_ACCESS_REQUIRED } };
	union drm_amdgpu_gem_mmap map = { 0 };
	int err = 0;
	if (p->render_fd < 0 && (p->render_fd = lq_open_device(p->render_path, O_RDWR)) < 0)
		err = errno;
	if (!err && lq_ioctl(p->render_fd, DRM_IOCTL_AMDGPU_GEM_CREATE, &create) < 0)
		err = errno;
	map.in.handle = create.out.handle;
	if (!err && lq_ioctl(p->render_fd, DRM_IOCTL_AMDGPU_GEM_MMAP, &map) < 0)
		err = errno;
	if (!err) {
		struct lq_buf *b = &p->bufs[p->nbufs++];
		*b = (struct lq_buf){ .fd = p->render_fd, .pages = bytes / LQ_PAGE, .map_offset = map.out.addr_ptr,
				      .is_bo = true, .handle = create.out.handle };
		strcpy(b->name, argv[1]);
	}
	fprintf(p->out, "BO name=%s bytes=%" PRIu64 " domain=%s handle=%u", argv[1], bytes, argv[3], create.out.handle);
	lq_result(p, err);
	return 0;
}

int cmd_gup_control(struct lq_probe *p, int argc, char **argv)
{
	struct lq_buf *b;

	if (argc != 2 || !(b = lq_buf_get(p, argv[1])) || !b->map)
		return lq_usage(p, "gup-control NAME (mapped)");
	int fd = quarantine(b->map, LQ_PAGE);
	int err = fd < 0 ? errno : 0;
	if (fd >= 0)
		close(fd);
	fprintf(p->out, "GUP_CONTROL name=%s pid=%d", b->name, (int)getpid());
	lq_result(p, err);
	return 0;
}

int cmd_access(struct lq_probe *p, int argc, char **argv)
{
	struct stat st;

	if (argc != 2 || strchr(argv[1], '"') || strchr(argv[1], '\\'))
		return lq_usage(p, "access PATH");
	bool sock = stat(argv[1], &st) == 0 && S_ISSOCK(st.st_mode);
	struct sockaddr_un addr = { .sun_family = AF_UNIX };
	int fd, err = 0;
	if (sock && strlen(argv[1]) < sizeof addr.sun_path) {
		strcpy(addr.sun_path, argv[1]);
		fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
		err = fd < 0 || connect(fd, (struct sockaddr *)&addr, sizeof addr) < 0 ? errno : 0;
	} else {
		fd = open(argv[1], O_RDWR | O_CLOEXEC);
		err = fd < 0 ? errno : 0;
	}
	if (fd >= 0)
		close(fd);
	fprintf(p->out, "ACCESS path=\"%s\" mode=%s", argv[1], sock ? "connect" : "open");
	lq_result(p, err);
	return 0;
}

int cmd_exec(struct lq_probe *p, int argc, char **argv)
{
	(void)argv;
	if (argc != 1)
		return lq_usage(p, "exec");
	fprintf(p->out, "EXEC result=ok\n");
	fflush(p->out);
	char *const args[] = { "true", NULL };
	execv("/bin/true", args);
	fprintf(p->out, "EXEC");
	lq_result(p, errno);
	return 0;
}
