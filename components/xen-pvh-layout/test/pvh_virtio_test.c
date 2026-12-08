/*
 * Exercise the x86 PVH virtio-mmio code of libxl without Xen.
 *
 * The real libxl code runs: libxl__arch_domain_finalise_hw_description()
 * builds the PVH ACPI tables and calls domain_construct_memmap(), and
 * libxl__device_add() writes a virtio device to xenstore.  The linker's
 * --wrap option replaces only the hypervisor calls and the xenstore
 * transport with the in-memory fakes below.
 *
 * stdout gets a canonical dump of each result followed by CHECK lines.
 * The exit status is 1 if any CHECK failed.
 */
#include "libxl_internal.h"
#include "libxl_arch.h"

#include <ctype.h>
#include <stdarg.h>
#include <xen/features.h>
#include <xen/hvm/e820.h>

#define DOMID           7
#define PAGE            0x1000ULL
#define LAPIC_START     ((uint64_t)LAPIC_BASE_ADDRESS)
#define LAPIC_END       (LAPIC_START + PAGE)
#define SPECIAL_START   ((uint64_t)(X86_HVM_END_SPECIAL_REGION - \
                                    X86_HVM_NR_SPECIAL_PAGES) << XC_PAGE_SHIFT)
#define SPECIAL_END     ((uint64_t)X86_HVM_END_SPECIAL_REGION << XC_PAGE_SHIFT)
/* xen-vhost-frontend 3c14c57 src/supported_devices.rs: ("gpu", 16) */
#define GPU_TYPE        "virtio,device16"
/* xen-vhost-frontend 3c14c57 src/main.rs: BACKEND_PATH */
#define DAEMON_BACKEND_PATH "backend/virtio"
/* linux-qclaptops d447dae5 drivers/virtio/virtio_mmio_xenbus.c */
#define GUEST_XENBUS_ID "virtio-mmio"
#define MAX_DEV         2

static libxl_ctx test_ctx;
static libxl__gc test_gc;
static unsigned int nr_pass, nr_fail;

static void check(const char *scope, const char *what, bool ok,
                  const char *fmt, ...) __attribute__((format(printf, 4, 5)));
static void check(const char *scope, const char *what, bool ok,
                  const char *fmt, ...)
{
    va_list ap;

    printf("CHECK %-26s %-44s %s  ", scope, what, ok ? "PASS" : "FAIL");
    va_start(ap, fmt);
    vprintf(fmt, ap);
    va_end(ap);
    putchar('\n');
    if (ok)
        nr_pass++;
    else
        nr_fail++;
}

/* ---- Hypervisor ---- */

static bool fake_hvm_flag;
static unsigned int fake_max_vcpu_id;
static bool fake_rsdp_unrestricted;
static struct e820entry got_map[E820MAX];
static uint32_t got_map_nr;
static unsigned int got_map_calls;

__typeof__(xc_domain_getinfo_single) __wrap_xc_domain_getinfo_single;
int __wrap_xc_domain_getinfo_single(xc_interface *xch, uint32_t domid,
                                    xc_domaininfo_t *info)
{
    (void)xch;
    memset(info, 0, sizeof(*info));
    info->domain = domid;
    info->flags = fake_hvm_flag ? XEN_DOMINF_hvm_guest : 0;
    info->max_vcpu_id = fake_max_vcpu_id;
    return 0;
}

__typeof__(xc_domain_set_memory_map) __wrap_xc_domain_set_memory_map;
int __wrap_xc_domain_set_memory_map(xc_interface *xch, uint32_t domid,
                                    struct e820entry entries[],
                                    uint32_t nr_entries)
{
    (void)xch;
    (void)domid;
    got_map_calls++;
    if (nr_entries > E820MAX) {
        errno = EINVAL;
        return -1;
    }
    memcpy(got_map, entries, nr_entries * sizeof(*entries));
    got_map_nr = nr_entries;
    return 0;
}

/* The kernel's ELF notes: a Linux PVH kernel. */
__typeof__(xc_dom_guest_os) __wrap_xc_dom_guest_os;
char *__wrap_xc_dom_guest_os(struct xc_dom_image *dom)
{
    static char linux_os[] = "linux";

    (void)dom;
    return linux_os;
}

__typeof__(xc_dom_feature_get) __wrap_xc_dom_feature_get;
bool __wrap_xc_dom_feature_get(struct xc_dom_image *dom, unsigned int nr)
{
    (void)dom;
    return nr == XENFEAT_linux_rsdp_unrestricted && fake_rsdp_unrestricted;
}

/* ---- Xenstore ---- */

struct node {
    char *path;
    char *val;
    unsigned int len;
    struct xs_permissions perms[4];
    unsigned int nperms;
};

#define MAX_NODES 512
static struct node nodes[MAX_NODES];
static unsigned int nr_nodes;

static int node_find(const char *path)
{
    unsigned int i;

    for (i = 0; i < nr_nodes; i++)
        if (nodes[i].path && !strcmp(nodes[i].path, path))
            return i;
    return -1;
}

/* Like xenstored: missing parents are created, new nodes inherit perms. */
static int node_ensure(const char *path)
{
    int i = node_find(path), parent = -1;

    if (i >= 0)
        return i;
    if (path[0] != '/') {
        fprintf(stderr, "relative xenstore path %s\n", path);
        abort();
    }
    if (strcmp(path, "/")) {
        char *p = strdup(path), *slash = strrchr(p, '/');

        if (slash == p)
            slash[1] = '\0';
        else
            *slash = '\0';
        parent = node_ensure(p);
        free(p);
    }
    if (nr_nodes == MAX_NODES)
        abort();
    i = nr_nodes++;
    nodes[i].path = strdup(path);
    nodes[i].val = strdup("");
    nodes[i].len = 0;
    if (parent >= 0) {
        memcpy(nodes[i].perms, nodes[parent].perms, sizeof(nodes[i].perms));
        nodes[i].nperms = nodes[parent].nperms;
    } else {
        nodes[i].perms[0].id = 0;
        nodes[i].perms[0].perms = XS_PERM_NONE;
        nodes[i].nperms = 1;
    }
    return i;
}

static void store_clear(void)
{
    unsigned int i;

    for (i = 0; i < nr_nodes; i++) {
        free(nodes[i].path);
        free(nodes[i].val);
    }
    memset(nodes, 0, sizeof(nodes));
    nr_nodes = 0;
}

static bool child_name(const char *dir, const char *path, const char **name)
{
    size_t n = strcmp(dir, "/") ? strlen(dir) : 0;

    if (strncmp(path, dir, n) || path[n] != '/' || !path[n + 1] ||
        strchr(path + n + 1, '/'))
        return false;
    *name = path + n + 1;
    return true;
}

__typeof__(xs_read) __wrap_xs_read;
void *__wrap_xs_read(struct xs_handle *h, xs_transaction_t t,
                     const char *path, unsigned int *len)
{
    int i = node_find(path);
    char *ret;

    (void)h;
    (void)t;
    if (i < 0) {
        errno = ENOENT;
        return NULL;
    }
    ret = malloc(nodes[i].len + 1);
    memcpy(ret, nodes[i].val, nodes[i].len);
    ret[nodes[i].len] = '\0';
    if (len)
        *len = nodes[i].len;
    return ret;
}

__typeof__(xs_write) __wrap_xs_write;
bool __wrap_xs_write(struct xs_handle *h, xs_transaction_t t,
                     const char *path, const void *data, unsigned int len)
{
    int i = node_ensure(path);

    (void)h;
    (void)t;
    free(nodes[i].val);
    nodes[i].val = malloc(len + 1);
    memcpy(nodes[i].val, data, len);
    nodes[i].val[len] = '\0';
    nodes[i].len = len;
    return true;
}

__typeof__(xs_mkdir) __wrap_xs_mkdir;
bool __wrap_xs_mkdir(struct xs_handle *h, xs_transaction_t t,
                     const char *path)
{
    (void)h;
    (void)t;
    node_ensure(path);
    return true;
}

__typeof__(xs_rm) __wrap_xs_rm;
bool __wrap_xs_rm(struct xs_handle *h, xs_transaction_t t, const char *path)
{
    size_t n = strlen(path);
    unsigned int i;

    (void)h;
    (void)t;
    if (node_find(path) < 0) {
        errno = ENOENT;
        return false;
    }
    for (i = 0; i < nr_nodes; i++)
        if (nodes[i].path &&
            !strncmp(nodes[i].path, path, n) &&
            (nodes[i].path[n] == '\0' || nodes[i].path[n] == '/')) {
            free(nodes[i].path);
            free(nodes[i].val);
            nodes[i].path = nodes[i].val = NULL;
        }
    return true;
}

__typeof__(xs_directory) __wrap_xs_directory;
char **__wrap_xs_directory(struct xs_handle *h, xs_transaction_t t,
                           const char *path, unsigned int *num)
{
    unsigned int i, n = 0;
    size_t size = 0;
    const char *name;
    char **ret, *s;

    (void)h;
    (void)t;
    if (node_find(path) < 0) {
        errno = ENOENT;
        return NULL;
    }
    for (i = 0; i < nr_nodes; i++)
        if (nodes[i].path && child_name(path, nodes[i].path, &name)) {
            n++;
            size += strlen(name) + 1;
        }
    ret = malloc(n * sizeof(*ret) + size + 1);
    s = (char *)(ret + n);
    n = 0;
    for (i = 0; i < nr_nodes; i++)
        if (nodes[i].path && child_name(path, nodes[i].path, &name)) {
            ret[n++] = s;
            strcpy(s, name);
            s += strlen(name) + 1;
        }
    *num = n;
    return ret;
}

__typeof__(xs_set_permissions) __wrap_xs_set_permissions;
bool __wrap_xs_set_permissions(struct xs_handle *h, xs_transaction_t t,
                               const char *path, struct xs_permissions *perms,
                               unsigned int num_perms)
{
    int i = node_find(path);

    (void)h;
    (void)t;
    if (i < 0) {
        errno = ENOENT;
        return false;
    }
    if (num_perms > ARRAY_SIZE(nodes[i].perms)) {
        errno = E2BIG;
        return false;
    }
    memcpy(nodes[i].perms, perms, num_perms * sizeof(*perms));
    nodes[i].nperms = num_perms;
    return true;
}

__typeof__(xs_transaction_start) __wrap_xs_transaction_start;
xs_transaction_t __wrap_xs_transaction_start(struct xs_handle *h)
{
    (void)h;
    return 42;
}

__typeof__(xs_transaction_end) __wrap_xs_transaction_end;
bool __wrap_xs_transaction_end(struct xs_handle *h, xs_transaction_t t,
                               bool abort_tx)
{
    (void)h;
    (void)t;
    (void)abort_tx;
    return true;
}

__typeof__(xs_get_domain_path) __wrap_xs_get_domain_path;
char *__wrap_xs_get_domain_path(struct xs_handle *h, unsigned int domid)
{
    char *p;

    (void)h;
    return asprintf(&p, "/local/domain/%u", domid) < 0 ? NULL : p;
}

static const char *xs_val(const char *path)
{
    int i = node_find(path);

    return i < 0 ? NULL : nodes[i].val;
}

static const char *perms_str(const char *path)
{
    static char buf[64];
    int i = node_find(path);
    unsigned int j;
    size_t off = 0;

    buf[0] = '\0';
    if (i < 0)
        return "-";
    for (j = 0; j < nodes[i].nperms; j++) {
        char c = "nrwb"[nodes[i].perms[j].perms & 3];

        off += snprintf(buf + off, sizeof(buf) - off, "%c%u", c,
                        nodes[i].perms[j].id);
    }
    return buf;
}

static int cmp_node(const void *a, const void *b)
{
    return strcmp(nodes[*(const int *)a].path, nodes[*(const int *)b].path);
}

static void dump_store(void)
{
    int idx[MAX_NODES];
    unsigned int i, n = 0;

    for (i = 0; i < nr_nodes; i++)
        if (nodes[i].path && strcmp(nodes[i].path, "/"))
            idx[n++] = i;
    qsort(idx, n, sizeof(idx[0]), cmp_node);
    for (i = 0; i < n; i++)
        printf("  xs %s = \"%s\" (%s)\n", nodes[idx[i]].path,
               nodes[idx[i]].val, perms_str(nodes[idx[i]].path));
}

/* ---- Shared memory windows ---- */

/* Requested window size per device and, for xenstore, the window base. */
struct shm_spec {
    uint64_t size[MAX_DEV];
    uint64_t base[MAX_DEV];
};

/*
 * A tree without LIBXL_HAVE_DEVICE_VIRTIO_SHM has no windows.  There the
 * request is dropped, so that the same window checks run and fail instead of
 * the build.
 */
static void set_shm(libxl_device_virtio *v, uint64_t base, uint64_t size)
{
#ifdef LIBXL_HAVE_DEVICE_VIRTIO_SHM
    v->shm_base = base;
    v->shm_size = size;
#else
    (void)v;
    (void)base;
    (void)size;
#endif
}

static uint64_t get_shm_base(const libxl_device_virtio *v)
{
#ifdef LIBXL_HAVE_DEVICE_VIRTIO_SHM
    return v->shm_base;
#else
    (void)v;
    return 0;
#endif
}

static uint64_t get_shm_size(const libxl_device_virtio *v)
{
#ifdef LIBXL_HAVE_DEVICE_VIRTIO_SHM
    return v->shm_size;
#else
    (void)v;
    return 0;
#endif
}

/* ---- Memory map ---- */

struct rdm_spec {
    uint64_t start, size;
};

struct memmap_case {
    const char *name;
    libxl_domain_type type;
    uint64_t mem_mb;
    unsigned int vcpus;
    bool rsdp_unrestricted;
    unsigned int nr_mmio;            /* virtio devices with transport mmio */
    bool unset_transport;            /* and one more without a transport */
    unsigned int nr_rdms;
    struct rdm_spec rdms[4];
};

struct memmap_result {
    int rc;
    unsigned int map_calls;
    bool guest_map_matches;
    uint32_t nr;
    struct e820entry map[E820MAX];
    uint64_t mmio_start, lowmem_end, highmem_end;
    unsigned int nr_mmio;
    uint64_t base[MAX_DEV];
    unsigned int nr_dev;                /* all virtio devices */
    uint64_t shm_size[MAX_DEV], shm_base[MAX_DEV];
};

/* name, type, memory, vcpus, RSDP above 1MB, mmio devices, unset device */
#define CASE(n, t, m, v, rsdp, mmio, unset)                                 \
    { .name = (n), .type = LIBXL_DOMAIN_TYPE_##t, .mem_mb = (m),           \
      .vcpus = (v), .rsdp_unrestricted = (rsdp), .nr_mmio = (mmio),        \
      .unset_transport = (unset) }

static bool overlaps(uint64_t a, uint64_t a_size, uint64_t b, uint64_t b_size)
{
    return a < b + b_size && b < a + a_size;
}

static const char *e820_name(uint32_t type)
{
    switch (type) {
    case E820_RAM: return "RAM";
    case E820_RESERVED: return "Reserved";
    case E820_ACPI: return "ACPI";
    default: return "?";
    }
}

static void run_memmap(const struct memmap_case *c, const struct shm_spec *shm,
                       struct memmap_result *r)
{
    libxl__gc *gc = &test_gc;
    static struct xc_dom_arch arch = { .page_shift = XC_PAGE_SHIFT };
    libxl_domain_config dc;
    struct xc_dom_image *dom = calloc(1, sizeof(*dom));
    bool device_model = c->type == LIBXL_DOMAIN_TYPE_HVM;
    uint64_t mem_size = c->mem_mb << 20;
    unsigned int i;

    memset(r, 0, sizeof(*r));
    libxl_domain_config_init(&dc);
    dc.c_info.type = c->type;
    libxl_domain_build_info_init_type(&dc.b_info, c->type);
    dc.b_info.max_vcpus = c->vcpus;
    if (libxl_bitmap_alloc(CTX, &dc.b_info.avail_vcpus, c->vcpus))
        abort();
    for (i = 0; i < c->vcpus; i++)
        libxl_bitmap_set(&dc.b_info.avail_vcpus, i);
    libxl_defbool_set(&dc.b_info.apic, true);
    dc.b_info.max_memkb = dc.b_info.target_memkb = c->mem_mb * 1024;

    dc.num_virtios = c->nr_mmio + c->unset_transport;
    dc.virtios = dc.num_virtios ? calloc(dc.num_virtios, sizeof(*dc.virtios))
                                : NULL;
    for (i = 0; i < (unsigned int)dc.num_virtios; i++) {
        libxl_device_virtio_init(&dc.virtios[i]);
        dc.virtios[i].type = strdup(GPU_TYPE);
        dc.virtios[i].transport = i < c->nr_mmio ?
            LIBXL_VIRTIO_TRANSPORT_MMIO : LIBXL_VIRTIO_TRANSPORT_UNKNOWN;
        if (shm)
            set_shm(&dc.virtios[i], 0, shm->size[i]);
    }
    dc.num_rdms = c->nr_rdms;
    dc.rdms = c->nr_rdms ? calloc(c->nr_rdms, sizeof(*dc.rdms)) : NULL;
    for (i = 0; i < c->nr_rdms; i++) {
        dc.rdms[i].start = c->rdms[i].start;
        dc.rdms[i].size = c->rdms[i].size;
        dc.rdms[i].policy = LIBXL_RDM_RESERVE_POLICY_STRICT;
    }

    /* As libxl__build_hvm() sets it up before libxl__build_dom(). */
    dom->guest_domid = DOMID;
    dom->arch_hooks = &arch;
    dom->container_type = XC_DOM_HVM_CONTAINER;
    dom->device_model = device_model;
    dom->max_vcpus = c->vcpus;
    if (device_model) {
        dom->mmio_size = HVM_BELOW_4G_MMIO_LENGTH;
    } else {
        uint64_t start = SPECIAL_START;

        if (start > LAPIC_START)
            start = LAPIC_START;
        if (start > ACPI_INFO_PHYSICAL_ADDRESS)
            start = ACPI_INFO_PHYSICAL_ADDRESS;
        dom->mmio_size = GB(4) - start;
    }
    dom->mmio_start = GB(4) - dom->mmio_size;
    dom->lowmem_end = mem_size;
    dom->highmem_end = 0;
    if (dom->lowmem_end > dom->mmio_start) {
        dom->highmem_end = GB(4) + (dom->lowmem_end - dom->mmio_start);
        dom->lowmem_end = dom->mmio_start;
    }
    r->mmio_start = dom->mmio_start;
    r->lowmem_end = dom->lowmem_end;
    r->highmem_end = dom->highmem_end;

    fake_hvm_flag = c->type != LIBXL_DOMAIN_TYPE_PV;
    fake_max_vcpu_id = c->vcpus - 1;
    fake_rsdp_unrestricted = c->rsdp_unrestricted;
    got_map_calls = 0;
    got_map_nr = 0;

    r->rc = libxl__arch_domain_finalise_hw_description(gc, DOMID, &dc, dom);

    r->map_calls = got_map_calls;
    r->nr = got_map_nr;
    memcpy(r->map, got_map, sizeof(got_map));
    /* What xc_dom_x86.c copies into the PVH start_info memmap. */
    r->guest_map_matches = got_map_calls == 1 &&
        dom->e820_entries == got_map_nr &&
        !memcmp(dom->e820, got_map, got_map_nr * sizeof(*got_map));
    r->nr_mmio = c->nr_mmio;
    for (i = 0; i < c->nr_mmio; i++)
        r->base[i] = dc.virtios[i].base;
    r->nr_dev = dc.num_virtios;
    for (i = 0; i < r->nr_dev; i++) {
        r->shm_size[i] = shm ? shm->size[i] : 0;
        r->shm_base[i] = get_shm_base(&dc.virtios[i]);
    }

    printf("memmap %s: type=%s mem=%"PRIu64"M vcpus=%u rc=%d "
           "set_memory_map_calls=%u\n", c->name,
           libxl_domain_type_to_string(c->type), c->mem_mb, c->vcpus,
           r->rc, r->map_calls);
    printf("  layout mmio_start=%#"PRIx64" lowmem_end=%#"PRIx64
           " highmem_end=%#"PRIx64"\n",
           r->mmio_start, r->lowmem_end, r->highmem_end);
    for (i = 0; i < c->nr_rdms; i++)
        printf("  rdm %#"PRIx64"-%#"PRIx64"\n", c->rdms[i].start,
               c->rdms[i].start + c->rdms[i].size);
    for (i = 0; i < r->nr; i++)
        printf("  e820[%u] %#012"PRIx64"-%#012"PRIx64" %s\n", i,
               (uint64_t)r->map[i].addr,
               (uint64_t)(r->map[i].addr + r->map[i].size),
               e820_name(r->map[i].type));
    for (i = 0; i < (unsigned int)dc.num_virtios; i++)
        printf("  virtio[%u] transport=%s base=%#"PRIx64" irq=%u\n", i,
               libxl_virtio_transport_to_string(dc.virtios[i].transport),
               dc.virtios[i].base, dc.virtios[i].irq);
    for (i = 0; shm && i < r->nr_dev; i++)
        printf("  virtio[%u] shm_size=%#"PRIx64" shm_base=%#"PRIx64"\n", i,
               r->shm_size[i], r->shm_base[i]);

    libxl_domain_config_dispose(&dc);
    free(dom);
}

/* First page above the ACPI modules that libxl put in the MMIO hole. */
static uint64_t acpi_end(const struct memmap_result *r)
{
    uint64_t end = 0;
    unsigned int i;

    for (i = 0; i < r->nr; i++)
        if (r->map[i].type == E820_ACPI && r->map[i].addr >= r->mmio_start &&
            r->map[i].addr + r->map[i].size > end)
            end = r->map[i].addr + r->map[i].size;
    return (end + PAGE - 1) & ~(PAGE - 1);
}

static void check_memmap(const char *name, const struct memmap_result *r,
                         const uint64_t *expect)
{
    unsigned int i, j, k;

    check(name, "domain build succeeded", r->rc == 0, "rc=%d", r->rc);
    check(name, "memory map set once, same map for guest",
          r->map_calls == 1 && r->guest_map_matches, "calls=%u",
          r->map_calls);
    for (i = 0; i < r->nr_mmio; i++) {
        uint64_t b = r->base[i];
        unsigned int same = 0, clash = 0;

        check(name, "base in MMIO hole, page aligned, below 4G",
              b && !(b % PAGE) && b >= r->mmio_start && b + PAGE <= GB(4),
              "device %u base=%#"PRIx64" hole=[%#"PRIx64",4G)", i, b,
              r->mmio_start);
        check(name, "base is first free page expected", b == expect[i],
              "device %u base=%#"PRIx64" expected=%#"PRIx64, i, b,
              expect[i]);
        for (j = 0; j < r->nr; j++) {
            const struct e820entry *e = &r->map[j];

            if (e->addr == b && e->size == PAGE && e->type == E820_RESERVED)
                same++;
            else if (overlaps(b, PAGE, e->addr, e->size))
                clash++;
        }
        check(name, "page is one E820 Reserved entry", same == 1,
              "device %u matching entries=%u", i, same);
        check(name, "page overlaps no RAM/RDM/ACPI/special entry",
              clash == 0, "device %u overlapping entries=%u", i, clash);
        check(name, "page avoids local APIC and RAM",
              !overlaps(b, PAGE, LAPIC_START, PAGE) &&
              !overlaps(b, PAGE, 0, r->lowmem_end) &&
              !(r->highmem_end && overlaps(b, PAGE, GB(4),
                                          r->highmem_end - GB(4))),
              "device %u", i);
        for (k = 0; k < i; k++)
            check(name, "devices get distinct pages", r->base[k] != b,
                  "device %u=%#"PRIx64" device %u=%#"PRIx64, k, r->base[k],
                  i, b);
    }
}

/*
 * A guest with shared memory windows has the memory map of the same guest
 * without them (plain) plus one Reserved entry per window.  expect[i] is
 * where the window of device i must start, or 0 if it asks for none.
 */
static void check_shm(const char *name, const struct memmap_result *r,
                      const struct memmap_result *plain,
                      const uint64_t *expect)
{
    unsigned int i, j, k, windows = 0, kept = 0;

    check(name, "domain build succeeded", r->rc == 0, "rc=%d", r->rc);
    check(name, "memory map set once, same map for guest",
          r->map_calls == 1 && r->guest_map_matches, "calls=%u",
          r->map_calls);
    for (i = 0; i < r->nr_dev; i++) {
        uint64_t b = r->shm_base[i], s = r->shm_size[i];
        unsigned int same = 0, clash = 0;

        if (!expect[i]) {
            check(name, "no window without shm_size", b == 0,
                  "device %u shm_base=%#"PRIx64, i, b);
            continue;
        }
        windows++;
        check(name, "window base as expected", b == expect[i],
              "device %u shm_base=%#"PRIx64" expected=%#"PRIx64, i, b,
              expect[i]);
        check(name, "window at or above 4G, 1G aligned",
              b >= GB(4) && !(b % GB(1)), "device %u shm_base=%#"PRIx64,
              i, b);
        for (j = 0; j < r->nr; j++) {
            const struct e820entry *e = &r->map[j];

            if (e->addr == b && e->size == s && e->type == E820_RESERVED)
                same++;
            else if (overlaps(b, s, e->addr, e->size))
                clash++;
        }
        check(name, "window is one E820 Reserved entry", same == 1,
              "device %u matching entries=%u", i, same);
        check(name, "window overlaps no other entry", clash == 0,
              "device %u overlapping entries=%u", i, clash);
        for (k = 0; k < i; k++)
            if (expect[k])
                check(name, "window above the previous window",
                      b >= r->shm_base[k] + r->shm_size[k],
                      "device %u=%#"PRIx64" device %u ends %#"PRIx64,
                      i, b, k, r->shm_base[k] + r->shm_size[k]);
    }
    /* The entries of the map without windows, unchanged and in order */
    for (j = 0; j < r->nr && kept < plain->nr; j++)
        if (!memcmp(&r->map[j], &plain->map[kept], sizeof(r->map[j])))
            kept++;
    check(name, "map = map without windows + windows",
          kept == plain->nr && r->nr == plain->nr + windows,
          "entries=%u without windows=%u kept=%u windows=%u", r->nr,
          plain->nr, kept, windows);
    for (i = 0; i < r->nr_mmio; i++)
        check(name, "virtio-mmio page as without windows",
              r->base[i] == plain->base[i],
              "device %u base=%#"PRIx64" without=%#"PRIx64, i, r->base[i],
              plain->base[i]);
}

/* A window libxl must refuse: the build fails before any map is set. */
static void check_shm_rejected(const char *name,
                               const struct memmap_result *r)
{
    unsigned int i;

    check(name, "build fails with ERROR_INVAL", r->rc == ERROR_INVAL,
          "rc=%d", r->rc);
    check(name, "no memory map handed to Xen", r->map_calls == 0,
          "calls=%u", r->map_calls);
    for (i = 0; i < r->nr_dev; i++)
        check(name, "no window recorded", r->shm_base[i] == 0,
              "device %u shm_base=%#"PRIx64, i, r->shm_base[i]);
}

/* ---- Xenstore ---- */

/* Linux memparse(), as used by the guest driver for "size". */
static unsigned long long memparse(const char *s)
{
    char *end;
    unsigned long long v = strtoull(s, &end, 0);

    switch (*end) {
    case 'G': case 'g':
        v <<= 10;
        __attribute__((fallthrough));
    case 'M': case 'm':
        v <<= 10;
        __attribute__((fallthrough));
    case 'K': case 'k':
        v <<= 10;
        break;
    default:
        break;
    }
    return v;
}

/* xen-vhost-frontend 3c14c57 XsHandle::read_int(): u32, "0x" means hex. */
static bool daemon_read_u32(const char *s, uint64_t *out)
{
    const char *p = s;
    int base = 10;
    unsigned long long v;
    char *end;

    if (!s)
        return false;
    if (!strncmp(s, "0x", 2)) {
        p = s + 2;
        base = 16;
    }
    if (!*p)
        return false;
    for (end = (char *)p; *end; end++)
        if (base == 16 ? !isxdigit((unsigned char)*end)
                       : !isdigit((unsigned char)*end))
            return false;
    errno = 0;
    v = strtoull(p, &end, base);
    if (errno || v > UINT32_MAX)
        return false;
    *out = v;
    return true;
}

struct xs_case {
    const char *name;
    libxl_domain_type type;
    libxl_virtio_transport transport;
    unsigned int ndev;
    uint64_t base[MAX_DEV];
    bool expect_mmio;
};

static void run_xs(const struct xs_case *c, const struct shm_spec *shm)
{
    libxl__gc *gc = &test_gc;
    unsigned int i;
    int devid[MAX_DEV];

    store_clear();
    node_ensure("/");
    xs_write(test_ctx.xsh, XBT_NULL, GCSPRINTF("/libxl/%u/type", DOMID),
             libxl_domain_type_to_string(c->type),
             strlen(libxl_domain_type_to_string(c->type)));
    fake_hvm_flag = c->type != LIBXL_DOMAIN_TYPE_PV;

    for (i = 0; i < c->ndev; i++) {
        libxl_device_virtio v;
        int rc;

        libxl_device_virtio_init(&v);
        v.backend_domid = 0;
        v.type = strdup(GPU_TYPE);
        v.transport = c->transport;
        v.base = c->base[i];
        if (shm)
            set_shm(&v, shm->base[i], shm->size[i]);
        rc = libxl__device_add(gc, DOMID, &libxl__virtio_devtype, &v);
        devid[i] = v.devid;
        check(c->name, "libxl__device_add succeeded", rc == 0,
              "device %u rc=%d devid=%d", i, rc, v.devid);
        libxl_device_virtio_dispose(&v);
    }

    printf("xenstore %s: type=%s transport=%s devices=%u\n", c->name,
           libxl_domain_type_to_string(c->type),
           libxl_virtio_transport_to_string(c->transport), c->ndev);
    dump_store();

    for (i = 0; i < c->ndev; i++) {
        const char *fe = GCSPRINTF("/local/domain/%u/device/%s/%d", DOMID,
                                   c->expect_mmio ? "virtio-mmio" : "virtio",
                                   devid[i]);
        const char *be = GCSPRINTF("/local/domain/0/%s/%u/%d",
                                   DAEMON_BACKEND_PATH, DOMID, devid[i]);
        const char *lp = GCSPRINTF("/libxl/%u/device/%s/%d", DOMID,
                                   c->expect_mmio ? "virtio_mmio" : "virtio",
                                   devid[i]);
        const char *v;
        unsigned long long gbase = 0, size;
        uint64_t dbase = 0;
        char xenbus_type[32] = "";

        check(c->name, "devid", devid[i] == (int)i, "device %u devid=%d", i,
              devid[i]);

        /* Frontend: what the guest's xenbus driver binds and reads. */
        check(c->name, "FRONTEND dir exists", node_find(fe) >= 0, "%s", fe);
        /* The frontend libxl actually wrote, as the backend points to it. */
        v = xs_val(GCSPRINTF("%s/frontend", be));
        if (v)
            sscanf(v, "/local/domain/%*u/device/%31[^/]/", xenbus_type);
        if (c->expect_mmio)
            check(c->name, "FRONTEND xenbus type = guest driver id",
                  !strcmp(xenbus_type, GUEST_XENBUS_ID), "%s",
                  xenbus_type);
        v = xs_val(GCSPRINTF("%s/backend", fe));
        check(c->name, "FRONTEND backend -> backend dir",
              v && !strcmp(v, be), "%s", v ? v : "(missing)");
        v = xs_val(GCSPRINTF("%s/backend-id", fe));
        check(c->name, "FRONTEND backend-id", v && !strcmp(v, "0"), "%s",
              v ? v : "(missing)");
        v = xs_val(GCSPRINTF("%s/state", fe));
        check(c->name, "FRONTEND state Initialising", v && !strcmp(v, "1"),
              "%s", v ? v : "(missing)");
        check(c->name, "FRONTEND guest owns it, backend reads",
              !strcmp(perms_str(fe), GCSPRINTF("n%ur0", DOMID)), "%s",
              perms_str(fe));
        check(c->name, "FRONTEND event-channel left to the guest",
              !xs_val(GCSPRINTF("%s/event-channel", fe)), "absent");
        if (c->expect_mmio)
            check(c->name, "FRONTEND no Arm-style device/virtio dir",
                  node_find(GCSPRINTF("/local/domain/%u/device/virtio",
                                      DOMID)) < 0, "absent");

        /* Backend: what xen-vhost-frontend watches and reads. */
        check(c->name, "BACKEND dir under backend/virtio",
              node_find(be) >= 0, "%s", be);
        v = xs_val(GCSPRINTF("%s/frontend", be));
        check(c->name, "BACKEND frontend -> frontend dir",
              v && !strcmp(v, fe), "%s", v ? v : "(missing)");
        v = xs_val(GCSPRINTF("%s/frontend-id", be));
        check(c->name, "BACKEND frontend-id",
              v && !strcmp(v, GCSPRINTF("%u", DOMID)), "%s",
              v ? v : "(missing)");
        v = xs_val(GCSPRINTF("%s/state", be));
        check(c->name, "BACKEND state Initialising (daemon)",
              v && !strcmp(v, "1"), "%s", v ? v : "(missing)");
        v = xs_val(GCSPRINTF("%s/online", be));
        check(c->name, "BACKEND online", v && !strcmp(v, "1"), "%s",
              v ? v : "(missing)");
        v = xs_val(GCSPRINTF("%s/type", be));
        check(c->name, "BACKEND type in daemon table",
              v && !strcmp(v, GPU_TYPE), "%s", v ? v : "(missing)");
        v = xs_val(GCSPRINTF("%s/transport", be));
        check(c->name, "BACKEND transport as configured",
              v && !strcmp(v, libxl_virtio_transport_to_string(c->transport)),
              "%s", v ? v : "(missing)");
        v = xs_val(GCSPRINTF("%s/irq", be));
        check(c->name, "BACKEND irq 0 (no wired interrupt)",
              v && !strcmp(v, "0"), "%s", v ? v : "(missing)");
        check(c->name, "BACKEND toolstack owns it, guest reads",
              !strcmp(perms_str(be), GCSPRINTF("n0r%u", DOMID)), "%s",
              perms_str(be));

        v = xs_val(GCSPRINTF("%s/base", be));
        if (c->expect_mmio) {
            bool guest_ok = v && sscanf(v, "0x%llx", &gbase) == 1;
            bool daemon_ok = daemon_read_u32(v, &dbase);

            check(c->name, "BACKEND base parsed by guest (0x%llx)",
                  guest_ok && gbase == c->base[i], "\"%s\" -> %#llx",
                  v ? v : "", gbase);
            check(c->name, "BACKEND base parsed by daemon (u32)",
                  daemon_ok && dbase && dbase == c->base[i],
                  "\"%s\" -> %#"PRIx64,
                  v ? v : "", dbase);
            v = xs_val(GCSPRINTF("%s/size", be));
            size = v ? memparse(v) : 0;
            check(c->name, "BACKEND size page aligned (guest)",
                  v && size == PAGE, "\"%s\" -> %#llx",
                  v ? v : "(missing)", size);
        } else {
            check(c->name, "BACKEND no size key (unchanged)",
                  !xs_val(GCSPRINTF("%s/size", be)), "absent");
        }
        if (shm && shm->size[i]) {
            v = xs_val(GCSPRINTF("%s/shm_base", be));
            check(c->name, "BACKEND shm_base = window base (hex)",
                  v && !strcmp(v, GCSPRINTF("0x%"PRIx64, shm->base[i])),
                  "device %u: %s", i, v ? v : "(missing)");
            v = xs_val(GCSPRINTF("%s/shm_size", be));
            check(c->name, "BACKEND shm_size = window size (hex)",
                  v && !strcmp(v, GCSPRINTF("0x%"PRIx64, shm->size[i])),
                  "device %u: %s", i, v ? v : "(missing)");
        } else if (shm) {
            check(c->name, "BACKEND no shm keys without shm_size",
                  !xs_val(GCSPRINTF("%s/shm_base", be)) &&
                  !xs_val(GCSPRINTF("%s/shm_size", be)), "device %u", i);
        }

        /* libxl's own record, used to remove the device again. */
        v = xs_val(GCSPRINTF("%s/frontend", lp));
        check(c->name, "LIBXL record -> frontend dir",
              v && !strcmp(v, fe), "%s: %s", lp, v ? v : "(missing)");
        v = xs_val(GCSPRINTF("%s/backend", lp));
        check(c->name, "LIBXL record -> backend dir",
              v && !strcmp(v, be), "%s", v ? v : "(missing)");
    }
}

/*
 * The virtio device type lists /libxl/<domid>/device/virtio, but libxl keeps
 * the record of a PVH virtio-mmio device under device/virtio_mmio.
 */
static int virtio_mmio_records(libxl__gc *gc, uint32_t domid, char **path)
{
    *path = GCSPRINTF("/libxl/%u/device/virtio_mmio", domid);
    return 0;
}

/*
 * Read the PVH devices of the last run_xs() back as libxl's device list does:
 * libxl__device_list() with the virtio type's from_xenstore().  Each device
 * must come back with the base and the window it was added with.
 */
static void check_read_back(const char *name, const struct xs_case *c,
                            const struct shm_spec *shm)
{
    libxl__gc *gc = &test_gc;
    libxl__device_type dt = libxl__virtio_devtype;
    libxl_device_virtio *list;
    unsigned int i;
    int num;

    dt.get_path = virtio_mmio_records;
    list = libxl__device_list(gc, &dt, DOMID, &num);
    printf("xenstore %s: read back %d of %u devices\n", name, num, c->ndev);
    for (i = 0; (int)i < num; i++)
        printf("  virtio[%u] devid=%d base=%#"PRIx64" shm_base=%#"PRIx64
               " shm_size=%#"PRIx64"\n", i, list[i].devid, list[i].base,
               get_shm_base(&list[i]), get_shm_size(&list[i]));
    check(name, "device list returns every device", num == (int)c->ndev,
          "devices=%d", num);
    for (i = 0; i < c->ndev; i++) {
        const libxl_device_virtio *v = (int)i < num ? &list[i] : NULL;
        uint64_t base = v ? get_shm_base(v) : 0;
        uint64_t size = v ? get_shm_size(v) : 0;

        check(name, "read back devid and base",
              v && v->devid == (int)i && v->base == c->base[i],
              "device %u base=%#"PRIx64, i, v ? v->base : 0);
        check(name, "read back shm_base", v && base == shm->base[i],
              "device %u shm_base=%#"PRIx64" expected=%#"PRIx64, i, base,
              shm->base[i]);
        check(name, "read back shm_size", v && size == shm->size[i],
              "device %u shm_size=%#"PRIx64" expected=%#"PRIx64, i, size,
              shm->size[i]);
    }
    libxl__device_list_free(&dt, list, num);
}

int main(void)
{
    xentoollog_logger_stdiostream *lg =
        xtl_createlogger_stdiostream(stderr, XTL_DEBUG, 0);
    pthread_mutexattr_t attr;
    struct memmap_result r, none, two, gpu2g, gpu8g;
    uint64_t expect[MAX_DEV];
    unsigned int i;
    uint64_t free0;

    test_ctx.lg = (xentoollog_logger *)lg;
    /* Never dereferenced: every xs_* call it reaches is wrapped. */
    test_ctx.xsh = (struct xs_handle *)&test_ctx;
    LIBXL_INIT_GC(test_ctx.nogc_gc, &test_ctx);
    test_ctx.nogc_gc.alloc_maxsize = -1;
    pthread_mutexattr_init(&attr);
    pthread_mutexattr_settype(&attr, PTHREAD_MUTEX_RECURSIVE);
    pthread_mutex_init(&test_ctx.lock, &attr);
    LIBXL_INIT_GC(test_gc, &test_ctx);

    /* No virtio device: must be identical before and after the patch. */
    {
        static const struct memmap_case nodev[] = {
            CASE("pvh-2g-none", PVH, 2048, 2, true, 0, false),
            CASE("pvh-8g-none", PVH, 8192, 4, true, 0, false),
            CASE("pvh-2g-transport-unset", PVH, 2048, 2, true, 0, true),
            CASE("hvm-2g-gpu", HVM, 2048, 2, true, 1, false),
            CASE("hvm-8g-none", HVM, 8192, 4, true, 0, false),
            CASE("pv-2g-gpu", PV, 2048, 2, true, 1, false),
        };

        for (i = 0; i < ARRAY_SIZE(nodev); i++) {
            run_memmap(&nodev[i], NULL, &r);
            if (i == 0)
                none = r;
        }
    }

    /* One GPU, as a normal opt-in PVH guest would have. */
    {
        static const struct memmap_case one[] = {
            CASE("pvh-2g-gpu", PVH, 2048, 2, true, 1, false),
            CASE("pvh-2g-gpu-rsdp-below-1m", PVH, 2048, 2, false, 1, false),
            CASE("pvh-8g-gpu", PVH, 8192, 4, true, 1, false),
        };

        for (i = 0; i < ARRAY_SIZE(one); i++) {
            run_memmap(&one[i], NULL, &r);
            expect[0] = acpi_end(&r);
            check_memmap(one[i].name, &r, expect);
            if (i == 0) {
                struct xs_case xc = { "pvh-gpu", LIBXL_DOMAIN_TYPE_PVH,
                                      LIBXL_VIRTIO_TRANSPORT_MMIO, 1,
                                      { r.base[0] }, true };

                gpu2g = r;
                run_xs(&xc, NULL);
            }
            if (i == 2)                 /* pvh-8g-gpu */
                gpu8g = r;
        }
    }

    /* Overlapping candidates: the allocator must step over each of them. */
    free0 = acpi_end(&none);
    {
        struct memmap_case c = CASE("pvh-2g-two-devices", PVH, 2048, 2,
                                    true, 2, false);

        run_memmap(&c, NULL, &two);
        expect[0] = free0;
        expect[1] = free0 + PAGE;
        check_memmap(c.name, &two, expect);
    }
    {
        struct memmap_case c[] = {
            { "pvh-rdm-over-first-pages", LIBXL_DOMAIN_TYPE_PVH, 2048, 2,
              true, 1, false, 1, { { free0, 3 * PAGE } } },
            { "pvh-rdm-unaligned", LIBXL_DOMAIN_TYPE_PVH, 2048, 2, true, 1,
              false, 1, { { free0 + 0x800, 0x10 } } },
            { "pvh-rdm-up-to-lapic", LIBXL_DOMAIN_TYPE_PVH, 2048, 2, true, 1,
              false, 1, { { free0, LAPIC_START - free0 } } },
            { "pvh-rdm-up-to-special", LIBXL_DOMAIN_TYPE_PVH, 2048, 2, true,
              1, false, 2, { { free0, LAPIC_START - free0 },
                             { LAPIC_END, SPECIAL_START - LAPIC_END } } },
        };
        const uint64_t want[] = { free0 + 3 * PAGE, free0 + PAGE, LAPIC_END,
                                  SPECIAL_END };

        for (i = 0; i < ARRAY_SIZE(c); i++) {
            run_memmap(&c[i], NULL, &r);
            expect[0] = want[i];
            check_memmap(c[i].name, &r, expect);
        }
    }
    {
        struct memmap_case c = { "pvh-hole-full", LIBXL_DOMAIN_TYPE_PVH,
                                 2048, 2, true, 1, false, 3,
                                 { { free0, LAPIC_START - free0 },
                                   { LAPIC_END, SPECIAL_START - LAPIC_END },
                                   { SPECIAL_END, GB(4) - SPECIAL_END } } };

        run_memmap(&c, NULL, &r);
        check(c.name, "build fails when the hole is full", r.rc != 0,
              "rc=%d", r.rc);
        check(c.name, "no memory map handed to Xen", r.map_calls == 0,
              "calls=%u", r.map_calls);
        check(c.name, "no base recorded", r.base[0] == 0, "base=%#"PRIx64,
              r.base[0]);
    }

    /* Xenstore: two devices, then the unchanged HVM/PV/unset cases. */
    {
        struct xs_case xc[] = {
            { "pvh-two-devices", LIBXL_DOMAIN_TYPE_PVH,
              LIBXL_VIRTIO_TRANSPORT_MMIO, 2, { two.base[0], two.base[1] },
              true },
            { "hvm-gpu", LIBXL_DOMAIN_TYPE_HVM, LIBXL_VIRTIO_TRANSPORT_MMIO,
              1, { 0 }, false },
            { "pv-gpu", LIBXL_DOMAIN_TYPE_PV, LIBXL_VIRTIO_TRANSPORT_MMIO, 1,
              { 0 }, false },
            { "pvh-transport-unset", LIBXL_DOMAIN_TYPE_PVH,
              LIBXL_VIRTIO_TRANSPORT_UNKNOWN, 1, { 0 }, false },
        };

        for (i = 0; i < ARRAY_SIZE(xc); i++)
            run_xs(&xc[i], NULL);
    }

    /* Shared memory windows: above RAM, 1G aligned, one after the other. */
    {
        const struct {
            struct memmap_case guest;
            struct shm_spec shm;
            const struct memmap_result *plain;
            uint64_t expect[MAX_DEV];
        } c[] = {
            { CASE("pvh-2g-shm", PVH, 2048, 2, true, 1, false),
              { .size = { GB(1) } }, &gpu2g, { GB(4) } },
            { CASE("pvh-8g-shm", PVH, 8192, 4, true, 1, false),
              { .size = { GB(1) } }, &gpu8g, { GB(9) } },
            { CASE("pvh-2g-two-shm", PVH, 2048, 2, true, 2, false),
              { .size = { GB(1) + MB(2), MB(2) } }, &two,
              { GB(4), GB(6) } },
            { CASE("pvh-2g-shm-and-plain", PVH, 2048, 2, true, 2, false),
              { .size = { GB(1), 0 } }, &two, { GB(4), 0 } },
        };

        for (i = 0; i < ARRAY_SIZE(c); i++) {
            run_memmap(&c[i].guest, &c[i].shm, &r);
            check_shm(c[i].guest.name, &r, c[i].plain, c[i].expect);
        }
    }

    /* Windows libxl must refuse: size, room, guest type and transport. */
    {
        const struct {
            struct memmap_case guest;
            struct shm_spec shm;
        } c[] = {
            { CASE("pvh-2g-shm-3m", PVH, 2048, 2, true, 1, false),
              { .size = { MB(3) } } },
            { CASE("pvh-2g-shm-too-large", PVH, 2048, 2, true, 1, false),
              { .size = { ~(GB(4) - 1) } } },
            /* An RDM page ends in the last 1G of the address space. */
            { { .name = "pvh-2g-shm-top-rdm", .type = LIBXL_DOMAIN_TYPE_PVH,
                .mem_mb = 2048, .vcpus = 2, .rsdp_unrestricted = true,
                .nr_mmio = 1, .nr_rdms = 1,
                .rdms = { { ~(GB(1) - 1), PAGE } } },
              { .size = { GB(1) } } },
            { CASE("hvm-2g-shm", HVM, 2048, 2, true, 1, false),
              { .size = { GB(1) } } },
            { CASE("pv-2g-shm", PV, 2048, 2, true, 1, false),
              { .size = { GB(1) } } },
            { CASE("pvh-2g-unset-shm", PVH, 2048, 2, true, 0, true),
              { .size = { GB(1) } } },
        };

        for (i = 0; i < ARRAY_SIZE(c); i++) {
            run_memmap(&c[i].guest, &c[i].shm, &r);
            check_shm_rejected(c[i].guest.name, &r);
        }
    }

    /* Xenstore: the window keys, on a device with and one without a window */
    {
        const struct shm_spec one_window = { .size = { GB(1) },
                                             .base = { GB(4) } };
        const struct shm_spec first_only = { .size = { GB(1), 0 },
                                             .base = { GB(4), 0 } };
        struct xs_case xc[] = {
            { "pvh-shm", LIBXL_DOMAIN_TYPE_PVH, LIBXL_VIRTIO_TRANSPORT_MMIO,
              1, { gpu2g.base[0] }, true },
            { "pvh-shm-and-plain", LIBXL_DOMAIN_TYPE_PVH,
              LIBXL_VIRTIO_TRANSPORT_MMIO, 2, { two.base[0], two.base[1] },
              true },
        };

        run_xs(&xc[0], &one_window);
        check_read_back("pvh-shm-read-back", &xc[0], &one_window);
        run_xs(&xc[1], &first_only);
    }

    store_clear();
    libxl__free_all(&test_gc);
    pthread_mutex_destroy(&test_ctx.lock);
    pthread_mutexattr_destroy(&attr);
    xtl_logger_destroy((xentoollog_logger *)lg);
    printf("SUMMARY pass=%u fail=%u\n", nr_pass, nr_fail);
    return nr_fail ? 1 : 0;
}
