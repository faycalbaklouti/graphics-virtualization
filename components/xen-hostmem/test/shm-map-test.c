// Maps a patterned memfd into another domain with IOCTL_PRIVCMD_MAP_TO_DOMAIN, rewrites it
// while it is mapped, and unmaps it again. Each step prints one line "STEP name rc=N errno=E";
// the domain reads the frames itself, so this program only reports what the ioctl returned.
// While the pattern is mapped, it also sends requests that privcmd v2 refuses (read-only and
// write-sealed memfds, an unmap that names an fd, a restriction while mapped into the domain),
// and a second privcmd file maps [GFN-1, GFN+2), which Xen refuses at GFN: the domain's reads
// after the ROLLBACK_PROBE line show whether the failed map's rollback left GFN mapped.
//   shm-map-test DOMID GFN PAGES HOLD_SECONDS
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

// Copies of definitions in include/uapi/xen/privcmd.h.
struct privcmd_map_to_domain {
    uint64_t offset;
    uint64_t num;
    uint64_t gfn;
    uint32_t fd;
    uint32_t flags;
    uint16_t dom;
    uint8_t pad[6];
};
#define PRIVCMD_MAP_TO_DOMAIN_FLAG_UNMAP (1 << 0)
#define IOCTL_PRIVCMD_MAP_TO_DOMAIN _IOW('P', 11, struct privcmd_map_to_domain)
#define IOCTL_PRIVCMD_RESTRICT _IOC(_IOC_NONE, 'P', 6, sizeof(uint16_t))
_Static_assert(sizeof(struct privcmd_map_to_domain) == 40, "UAPI layout");

#define PAGE 4096UL
#define TAG_FIRST 0x5845534d4d415031ULL
#define TAG_LIVE_UPDATE 0x5845534d4d415032ULL

static int report(const char *name, int rc)
{
    int err = rc ? errno : 0;
    printf("STEP %s rc=%d errno=%s\n", name, rc, err ? strerrorname_np(err) : "0");
    fflush(stdout);
    return err;
}

static int step(int privcmd, const char *name, struct privcmd_map_to_domain req)
{
    return report(name, ioctl(privcmd, IOCTL_PRIVCMD_MAP_TO_DOMAIN, &req));
}

// The unmap of req's range, with fd and offset 0 as privcmd v2 requires.
static struct privcmd_map_to_domain unmap_of(struct privcmd_map_to_domain req)
{
    req.flags = PRIVCMD_MAP_TO_DOMAIN_FLAG_UNMAP;
    req.fd = 0;
    req.offset = 0;
    return req;
}

static void show_pattern(const uint8_t *mem, uint64_t tag)
{
    printf("PATTERN tag=%016" PRIx64 " first_words=%016" PRIx64 " %016" PRIx64 "\n", tag,
           ((const uint64_t *)mem)[0], ((const uint64_t *)mem)[1]);
    fflush(stdout);
}

static void fill(uint8_t *mem, unsigned long pages, uint64_t tag)
{
    for (unsigned long i = 0; i < pages; i++) {
        uint64_t *words = (uint64_t *)(mem + i * PAGE);
        for (unsigned long w = 0; w < PAGE / sizeof(*words); w++)
            words[w] = tag ^ (i << 32) ^ w;
    }
    show_pattern(mem, tag);
}

static int open_privcmd(void)
{
    int fd = open("/dev/xen/privcmd", O_RDWR | O_CLOEXEC);
    if (fd < 0) {
        perror("open /dev/xen/privcmd");
        exit(2);
    }
    return fd;
}

// The same memfd, opened again read-only.
static int reopen_readonly(int memfd)
{
    char path[32];
    snprintf(path, sizeof(path), "/proc/self/fd/%d", memfd);
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        perror(path);
        exit(2);
    }
    return fd;
}

// A one-page memfd with a copy of the pattern's first page and the given seals.
static int sealed_memfd(const uint8_t *mem, unsigned int seals)
{
    int fd = memfd_create("shm-map-test-sealed", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    if (fd < 0 || pwrite(fd, mem, PAGE, 0) != (ssize_t)PAGE || fcntl(fd, F_ADD_SEALS, seals)) {
        perror("sealed memfd");
        exit(2);
    }
    return fd;
}

// Maps req's range from fd and unmaps it again; that unmap finds nothing if the map failed.
static void map_then_unmap(int privcmd, struct privcmd_map_to_domain req, int fd,
                           const char *map_name, const char *unmap_name)
{
    req.fd = (uint32_t)fd;
    step(privcmd, map_name, req);
    step(privcmd, unmap_name, unmap_of(req));
    close(fd);
}

// Requests that privcmd v2 refuses, sent while req is mapped, to one frame above req. An unmap
// that names an fd removes req itself in v1, so req is mapped again at once; in v2 that map
// finds req still there (EBUSY). A privcmd file that maps into the domain and is then
// restricted to another domain could no longer unmap: v2 refuses the restriction (EBUSY).
static void refused_requests(int privcmd, struct privcmd_map_to_domain req, int memfd,
                             const uint8_t *mem)
{
    struct privcmd_map_to_domain above = req;
    above.gfn = req.gfn + req.num + 16;
    above.num = 1;
    map_then_unmap(privcmd, above, reopen_readonly(memfd), "map-readonly-memfd",
                   "unmap-readonly-memfd");
    map_then_unmap(privcmd, above, sealed_memfd(mem, F_SEAL_WRITE), "map-write-sealed",
                   "unmap-write-sealed");
    map_then_unmap(privcmd, above, sealed_memfd(mem, F_SEAL_FUTURE_WRITE),
                   "map-future-write-sealed", "unmap-future-write-sealed");

    struct privcmd_map_to_domain with_fd = unmap_of(req);
    with_fd.fd = req.fd;
    step(privcmd, "unmap-with-fd", with_fd);
    step(privcmd, "remap-after-unmap-with-fd", req);

    int second = open_privcmd();
    step(second, "map-second-fd", above);
    uint16_t other = (uint16_t)(req.dom + 1);
    report("restrict-with-foreign-map", ioctl(second, IOCTL_PRIVCMD_RESTRICT, &other));
    step(second, "unmap-second-fd", unmap_of(above));
    close(second);
}

// While req maps GFN, a second privcmd file maps [GFN-1, GFN+2) from a zeroed memfd: Xen
// refuses GFN, so the map fails. privcmd v1 then removed all three frames, GFN included;
// v2 removes only GFN-1, which it mapped. The domain's reads after ROLLBACK_PROBE show the
// pattern if GFN is still mapped, and all-ones if it is not.
static void rollback_probe(struct privcmd_map_to_domain req, const uint8_t *mem, uint64_t tag)
{
    int other = open_privcmd();
    int probe = memfd_create("shm-map-test-probe", MFD_CLOEXEC);
    if (probe < 0 || ftruncate(probe, (off_t)(3 * PAGE))) {
        perror("probe memfd");
        exit(2);
    }
    char now[16];
    time_t t = time(NULL);
    strftime(now, sizeof(now), "%T", gmtime(&t));
    printf("ROLLBACK_PROBE at %s\n", now);
    fflush(stdout);
    req.gfn -= 1;
    req.num = 3;
    req.fd = (uint32_t)probe;
    step(other, "rollback-keeps-other-fd", req);
    close(other);
    close(probe);
    show_pattern(mem, tag);
}

int main(int argc, char **argv)
{
    if (argc != 5) {
        fprintf(stderr, "usage: shm-map-test DOMID GFN PAGES HOLD_SECONDS\n");
        return 2;
    }
    uint16_t dom = (uint16_t)strtoul(argv[1], NULL, 0);
    uint64_t gfn = strtoull(argv[2], NULL, 0);
    unsigned long pages = strtoul(argv[3], NULL, 0);
    unsigned int hold = (unsigned int)strtoul(argv[4], NULL, 0);
    if (!pages)
        return 2;

    int privcmd = open("/dev/xen/privcmd", O_RDWR | O_CLOEXEC);
    int memfd = memfd_create("shm-map-test", MFD_CLOEXEC);
    if (privcmd < 0 || memfd < 0 || ftruncate(memfd, (off_t)(pages * PAGE))) {
        perror("setup");
        return 2;
    }
    uint8_t *mem = mmap(NULL, pages * PAGE, PROT_READ | PROT_WRITE, MAP_SHARED, memfd, 0);
    if (mem == MAP_FAILED) {
        perror("mmap");
        return 2;
    }
    fill(mem, pages, TAG_FIRST);

    struct privcmd_map_to_domain req = {
        .offset = 0, .num = pages, .gfn = gfn, .fd = (uint32_t)memfd, .dom = dom};
    struct privcmd_map_to_domain bad = req;
    bad.offset = 100;
    step(privcmd, "map-unaligned-offset", bad);
    step(privcmd, "unmap-nothing-mapped", unmap_of(req));

    int err = step(privcmd, "map", req);
    if (!err) {
        bad = req;
        bad.num = 1;
        step(privcmd, "map-overlapping", bad);
        refused_requests(privcmd, req, memfd, mem);
    }
    sleep(hold);
    fill(mem, pages, TAG_LIVE_UPDATE);
    sleep(hold);
    if (!err) {
        rollback_probe(req, mem, TAG_LIVE_UPDATE);
        // At least three of the domain's once-a-second reads before the unmap.
        sleep(hold > 4 ? hold : 4);
        step(privcmd, "unmap", unmap_of(req));
    }
    sleep(hold);
    printf("DONE\n");
    return 0;
}
