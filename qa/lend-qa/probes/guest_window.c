#include "guest.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#include "common.h"

static int read_small(const char *dir, const char *entry, const char *name, char *buf, size_t cap)
{
	char path[512];

	snprintf(path, sizeof path, "%s/%s/%s", dir, entry, name);
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	ssize_t n = fd < 0 ? -1 : read(fd, buf, cap - 1);
	if (fd >= 0)
		close(fd);
	if (n <= 0)
		return -1;
	buf[n] = 0;
	buf[strcspn(buf, "\n")] = 0;
	return 0;
}

int lq_e820_find(const char *memmap, uint64_t base, uint64_t size, uint64_t *start, uint64_t *len)
{
	DIR *dir = opendir(memmap);
	struct dirent *e;
	int found = -1;

	if (!dir)
		return -1;
	while (found < 0 && (e = readdir(dir))) {
		char type[64], s[32], t[32];
		uint64_t first, last;
		if (e->d_name[0] == '.' || read_small(memmap, e->d_name, "type", type, sizeof type)
		    || read_small(memmap, e->d_name, "start", s, sizeof s) || read_small(memmap, e->d_name, "end", t, sizeof t)
		    || !lq_parse_u64(s, UINT64_MAX, &first) || !lq_parse_u64(t, UINT64_MAX, &last))
			continue;
		if (strcmp(type, "Reserved") == 0 && size && first <= base && base + size - 1 <= last) {
			*start = first;
			*len = last - first + 1;
			found = 0;
		}
	}
	closedir(dir);
	return found;
}

static int full(int fd, void *buf, size_t n, int writing)
{
	for (size_t done = 0; done < n;) {
		ssize_t r = writing ? write(fd, (char *)buf + done, n - done) : read(fd, (char *)buf + done, n - done);
		if (r <= 0)
			return -1;
		done += (size_t)r;
	}
	return 0;
}

int lq_xs_request(int fd, uint32_t type, const char *path, char *reply, size_t cap, size_t *len)
{
	uint32_t hdr[4] = { type, 0, 0, (uint32_t)strlen(path) + 1 };

	if (full(fd, hdr, sizeof hdr, 1) || full(fd, (void *)path, hdr[3], 1) || full(fd, hdr, sizeof hdr, 0)
	    || hdr[3] >= cap || full(fd, reply, hdr[3], 0))
		return -1;
	reply[hdr[3]] = 0;
	*len = hdr[3];
	return hdr[0] == LQ_XS_ERROR ? -1 : 0;
}

static int xs_number(int fd, const char *dir, const char *key, uint64_t *out)
{
	char path[256], value[64];
	size_t n;

	snprintf(path, sizeof path, "%s/%s", dir, key);
	return lq_xs_request(fd, LQ_XS_READ, path, value, sizeof value, &n) == 0 && lq_parse_u64(value, UINT64_MAX, out) ? 0 : -1;
}

int lq_xenstore_window(int fd, uint64_t *base, uint64_t *size, char *why, size_t n)
{
	char list[512], path[128], backend[256];
	size_t len, blen;

	if (lq_xs_request(fd, LQ_XS_DIRECTORY, "device/virtio-mmio", list, sizeof list, &len)) {
		snprintf(why, n, "XenStore has no device/virtio-mmio");
		return -1;
	}
	for (size_t off = 0; off < len && list[off]; off += strlen(list + off) + 1) {
		snprintf(path, sizeof path, "device/virtio-mmio/%s/backend", list + off);
		if (lq_xs_request(fd, LQ_XS_READ, path, backend, sizeof backend, &blen) == 0
		    && xs_number(fd, backend, "shm_base", base) == 0 && xs_number(fd, backend, "shm_size", size) == 0)
			return 0;
	}
	snprintf(why, n, "no virtio-mmio backend has shm_base and shm_size");
	return -1;
}

int lq_window_open(const struct lq_guest_paths *paths, struct lq_window *w, char *why, size_t n)
{
	int fd = open(paths->xenbus, O_RDWR | O_CLOEXEC);

	if (fd < 0) {
		snprintf(why, n, "cannot open %s: %s", paths->xenbus, lq_errno_name(errno));
		return -1;
	}
	int rc = lq_xenstore_window(fd, &w->base, &w->size, why, n);
	close(fd);
	if (rc)
		return -1;
	if (lq_e820_find(paths->memmap, w->base, w->size, &w->e820_start, &w->e820_len)) {
		snprintf(why, n, "no E820 Reserved range holds XenStore's window 0x%" PRIx64 "+0x%" PRIx64, w->base, w->size);
		return -1;
	}
	int mem = open(paths->devmem, O_RDWR | O_SYNC | O_CLOEXEC);
	void *map = mem < 0 ? MAP_FAILED : mmap(NULL, w->size, PROT_READ | PROT_WRITE, MAP_SHARED, mem, (off_t)w->base);
	if (mem >= 0)
		close(mem);
	if (map == MAP_FAILED) {
		snprintf(why, n, "cannot map %s at the window: %s", paths->devmem, lq_errno_name(errno));
		return -1;
	}
	w->map = map;
	return 0;
}
