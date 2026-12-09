/*
 * Exercise the x86 PVH virtio-mmio code of libxl without Xen.
 *
 * The real libxl code runs: libxl__arch_domain_finalise_hw_description()
 * builds the PVH ACPI tables and calls domain_construct_memmap(),
 * libxl__device_add() writes a virtio device to xenstore,
 * libxl__domain_config_setdefault() checks a configuration, and the public
 * save, suspend, Remus, restore and soft reset calls run on a real
 * libxl_ctx in a child process (run_api()).  The linker's --wrap option
 * replaces only the hypervisor calls and the xenstore transport with the
 * in-memory fakes below.
 *
 * stdout gets a canonical dump of each result followed by CHECK lines.
 * The exit status is 1 if any CHECK failed.
 */
#include "libxl_internal.h"
#include "libxl_arch.h"

#include <ctype.h>
#include <fcntl.h>
#include <stdarg.h>
#include <sys/wait.h>
#include <unistd.h>
#include <xen/features.h>
#include <xen/hvm/e820.h>
#include <xen/lib/x86/cpu-policy.h>

#include "pvh_virtio_api.h"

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

/*
 * In a child process of run_api(), the first call that would change the guest
 * or xenstore, or that only a started save or domain creation makes, reports
 * itself on api_fd and ends the child: code that does not refuse the call
 * gets no further.
 */
static int api_fd = -1;

static void api_state(const char *what, const char *path)
{
    if (api_fd < 0)
        return;
    dprintf(api_fd, "STATE %s %s\n", what, path ? path : "-");
    _exit(42);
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

/*
 * The guest's CPUID policy: leaf 0x80000008 reports a physical address width
 * of fake_paddr_bits, or there is no such leaf if that is 0, and EDX of leaf 1
 * is fake_leaf1_edx.  With fake_policy_error the policy cannot be read.  The
 * real xc_cpu_policy_update_cpuid() fills the policy object, as
 * xc_cpu_policy_get_domain() fills it from Xen's reply.
 */
#define CPUID1_EDX_PAE      (1u << 6)
#define CPUID1_EDX_PSE36    (1u << 17)
static unsigned int fake_paddr_bits = 48;
static uint32_t fake_leaf1_edx = CPUID1_EDX_PAE;
static bool fake_policy_error;

__typeof__(xc_cpu_policy_get_size) __wrap_xc_cpu_policy_get_size;
int __wrap_xc_cpu_policy_get_size(xc_interface *xch, uint32_t *nr_leaves,
                                  uint32_t *nr_msrs)
{
    (void)xch;
    *nr_leaves = CPUID_MAX_SERIALISED_LEAVES;
    *nr_msrs = MSR_MAX_SERIALISED_ENTRIES;
    return 0;
}

__typeof__(xc_cpu_policy_get_domain) __wrap_xc_cpu_policy_get_domain;
int __wrap_xc_cpu_policy_get_domain(xc_interface *xch, uint32_t domid,
                                    xc_cpu_policy_t *policy)
{
    const xen_cpuid_leaf_t leaves[] = {
        { .leaf = 0, .subleaf = XEN_CPUID_NO_SUBLEAF, .a = 1 },
        { .leaf = 1, .subleaf = XEN_CPUID_NO_SUBLEAF, .d = fake_leaf1_edx },
        { .leaf = 0x80000000, .subleaf = XEN_CPUID_NO_SUBLEAF,
          .a = fake_paddr_bits ? 0x80000008 : 0x80000004 },
        { .leaf = 0x80000008, .subleaf = XEN_CPUID_NO_SUBLEAF,
          .a = fake_paddr_bits },
    };

    if (domid != DOMID || fake_policy_error) {
        errno = EPERM;
        return -1;
    }
    return xc_cpu_policy_update_cpuid(xch, policy, leaves,
                                      fake_paddr_bits ? 4 : 3);
}

/* The host, as libxl_get_physinfo() sees it: HVM, PV, HAP and shadow. */
__typeof__(xc_physinfo) __wrap_xc_physinfo;
int __wrap_xc_physinfo(xc_interface *xch, xc_physinfo_t *info)
{
    (void)xch;
    memset(info, 0, sizeof(*info));
    info->threads_per_core = 1;
    info->cores_per_socket = 4;
    info->nr_cpus = 4;
    info->max_cpu_id = 3;
    info->nr_nodes = 1;
    info->capabilities = XEN_SYSCTL_PHYSCAP_hvm | XEN_SYSCTL_PHYSCAP_pv |
                         XEN_SYSCTL_PHYSCAP_hap | XEN_SYSCTL_PHYSCAP_shadow;
    return 0;
}

__typeof__(xc_sharing_freed_pages) __wrap_xc_sharing_freed_pages;
long __wrap_xc_sharing_freed_pages(xc_interface *xch)
{
    (void)xch;
    return 0;
}

__typeof__(xc_sharing_used_frames) __wrap_xc_sharing_used_frames;
long __wrap_xc_sharing_used_frames(xc_interface *xch)
{
    (void)xch;
    return 0;
}

/*
 * libxl_ctx_alloc() opens Xen and xenstore with these.  The handles are
 * never dereferenced: every call that the save and restore paths make with
 * them before a state change is wrapped.
 */
static char fake_handle;

__typeof__(xc_interface_open) __wrap_xc_interface_open;
xc_interface *__wrap_xc_interface_open(xentoollog_logger *logger,
                                       xentoollog_logger *dombuild_logger,
                                       unsigned open_flags)
{
    (void)logger;
    (void)dombuild_logger;
    (void)open_flags;
    return (xc_interface *)&fake_handle;
}

__typeof__(xc_interface_close) __wrap_xc_interface_close;
int __wrap_xc_interface_close(xc_interface *xch)
{
    (void)xch;
    return 0;
}

/* Domain creation, which a restore must not reach if it is refused */
__typeof__(xc_domain_create) __wrap_xc_domain_create;
int __wrap_xc_domain_create(xc_interface *xch, uint32_t *pdomid,
                            struct xen_domctl_createdomain *config)
{
    (void)xch;
    (void)pdomid;
    (void)config;
    api_state("xc_domain_create", NULL);
    errno = EPERM;
    return -1;
}

/* A suspend asks for this before it signals the guest. */
__typeof__(xc_hvm_param_get) __wrap_xc_hvm_param_get;
int __wrap_xc_hvm_param_get(xc_interface *handle, uint32_t dom,
                            uint32_t param, uint64_t *value)
{
    (void)handle;
    (void)dom;
    (void)param;
    (void)value;
    api_state("xc_hvm_param_get", NULL);
    errno = EPERM;
    return -1;
}

/* libxl__domain_save() asks for this after it set up the suspend. */
__typeof__(xc_domain_getvnuma) __wrap_xc_domain_getvnuma;
int __wrap_xc_domain_getvnuma(xc_interface *xch, uint32_t domid,
                              uint32_t *nr_vnodes, uint32_t *nr_vmemranges,
                              uint32_t *nr_vcpus, xen_vmemrange_t *vmemrange,
                              unsigned int *vdistance,
                              unsigned int *vcpu_to_vnode)
{
    (void)xch;
    (void)domid;
    (void)nr_vnodes;
    (void)nr_vmemranges;
    (void)nr_vcpus;
    (void)vmemrange;
    (void)vdistance;
    (void)vcpu_to_vnode;
    api_state("xc_domain_getvnuma", NULL);
    errno = EOPNOTSUPP;
    return -1;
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
    int i;

    api_state("xs_write", path);
    i = node_ensure(path);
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
    api_state("xs_mkdir", path);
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
    api_state("xs_rm", path);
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
    api_state("xs_set_permissions", path);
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

__typeof__(xs_open) __wrap_xs_open;
struct xs_handle *__wrap_xs_open(unsigned long flags)
{
    (void)flags;
    return (struct xs_handle *)&fake_handle;
}

__typeof__(xs_close) __wrap_xs_close;
void __wrap_xs_close(struct xs_handle *xsh)
{
    (void)xsh;
}

/* A suspend waits for the guest through a watch. */
__typeof__(xs_watch) __wrap_xs_watch;
bool __wrap_xs_watch(struct xs_handle *h, const char *path, const char *token)
{
    (void)h;
    (void)token;
    api_state("xs_watch", path);
    errno = EPERM;
    return false;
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

/* ---- Logging ---- */

/*
 * Passes every message on, and keeps the number of errors and the first
 * error without its "file:line:function: " prefix.
 */
struct capture {
    xentoollog_logger vtable;
    xentoollog_logger *next;
    unsigned int errors;
    char first[256];
};

static void capture_vmessage(xentoollog_logger *lg, xentoollog_level level,
                             int errnoval, const char *context,
                             const char *format, va_list al)
{
    struct capture *c = (struct capture *)lg;

    if (level >= XTL_ERROR && !c->errors++) {
        char buf[sizeof(c->first)];
        const char *msg;
        va_list ap;

        va_copy(ap, al);
        vsnprintf(buf, sizeof(buf), format, ap);
        va_end(ap);
        msg = strstr(buf, ": ");
        snprintf(c->first, sizeof(c->first), "%s", msg ? msg + 2 : buf);
    }
    c->next->vmessage(c->next, level, errnoval, context, format, al);
}

static void capture_progress(xentoollog_logger *lg, const char *context,
                             const char *doing_what, int percent,
                             unsigned long done, unsigned long total)
{
    struct capture *c = (struct capture *)lg;

    c->next->progress(c->next, context, doing_what, percent, done, total);
}

static void capture_destroy(xentoollog_logger *lg)
{
    (void)lg;
}

static void capture_init(struct capture *c, xentoollog_logger *next)
{
    memset(c, 0, sizeof(*c));
    c->vtable.vmessage = capture_vmessage;
    c->vtable.progress = capture_progress;
    c->vtable.destroy = capture_destroy;
    c->next = next;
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

struct iomem_spec {
    uint64_t gfn, number;               /* pages */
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
    unsigned int nr_iomem;
    struct iomem_spec iomem[2];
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
    unsigned int errors;                /* error messages logged */
    char first_error[256];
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
    case E820_NVS: return "ACPI NVS";
    default: return "?";
    }
}

static void run_memmap(const struct memmap_case *c, const struct shm_spec *shm,
                       struct memmap_result *r)
{
    libxl__gc *gc = &test_gc;
    xentoollog_logger *lg = test_ctx.lg;
    struct capture cap;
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
    dc.b_info.num_iomem = c->nr_iomem;
    dc.b_info.iomem = c->nr_iomem ?
        calloc(c->nr_iomem, sizeof(*dc.b_info.iomem)) : NULL;
    for (i = 0; i < c->nr_iomem; i++) {
        dc.b_info.iomem[i].start = c->iomem[i].gfn;
        dc.b_info.iomem[i].number = c->iomem[i].number;
        dc.b_info.iomem[i].gfn = c->iomem[i].gfn;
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

    capture_init(&cap, lg);
    test_ctx.lg = &cap.vtable;
    r->rc = libxl__arch_domain_finalise_hw_description(gc, DOMID, &dc, dom);
    test_ctx.lg = lg;
    r->errors = cap.errors;
    snprintf(r->first_error, sizeof(r->first_error), "%s", cap.first);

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
    for (i = 0; i < c->nr_iomem; i++)
        printf("  iomem gfn=%#"PRIx64" pages=%#"PRIx64"\n", c->iomem[i].gfn,
               c->iomem[i].number);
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

    /* E820_NVS since Xen staging d6dab805f1, E820_ACPI before. */
    for (i = 0; i < r->nr; i++)
        if ((r->map[i].type == E820_ACPI || r->map[i].type == E820_NVS) &&
            r->map[i].addr >= r->mmio_start &&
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

/*
 * A virtio-mmio page that does not fit below 4GB: the placement logs one
 * error and fails with ERROR_INVAL, and libxl adds its own memory map error.
 */
static void check_no_room(const char *name, const struct memmap_result *r)
{
    check(name, "build fails with ERROR_INVAL", r->rc == ERROR_INVAL,
          "rc=%d", r->rc);
    check(name, "one error from the placement, then libxl's",
          r->errors == 2 &&
          strstr(r->first_error, "No room below 4GB for a virtio-mmio device"),
          "errors=%u first=\"%s\"", r->errors, r->first_error);
    check(name, "no memory map handed to Xen", r->map_calls == 0,
          "calls=%u", r->map_calls);
    check(name, "no base recorded", r->base[0] == 0, "base=%#"PRIx64,
          r->base[0]);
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

static void print_device(unsigned int i, const libxl_device_virtio *v)
{
    const char *t = libxl_virtio_transport_to_string(v->transport);

    printf("  virtio[%u] devid=%d base=%#"PRIx64" shm_base=%#"PRIx64
           " shm_size=%#"PRIx64" irq=%u transport=%s grant_usage=%s type=%s\n",
           i, v->devid, v->base, get_shm_base(v), get_shm_size(v), v->irq,
           t ? t : "?", libxl_defbool_to_string(v->grant_usage),
           v->type ? v->type : "-");
}

/* The other keys of a device of run_xs(), as libxl wrote them. */
static void check_device_keys(const char *name, unsigned int i,
                              const libxl_device_virtio *v,
                              const struct xs_case *c)
{
    check(name, "read back irq", v && v->irq == 0, "device %u irq=%u", i,
          v ? v->irq : 0);
    check(name, "read back transport", v && v->transport == c->transport,
          "device %u transport=%d", i, v ? (int)v->transport : -1);
    check(name, "read back grant_usage",
          v && !libxl_defbool_is_default(v->grant_usage) &&
          !libxl_defbool_val(v->grant_usage),
          "device %u grant_usage=%s", i,
          v ? libxl_defbool_to_string(v->grant_usage) : "-");
    check(name, "read back type", v && v->type && !strcmp(v->type, GPU_TYPE),
          "device %u type=%s", i, v && v->type ? v->type : "-");
}

/*
 * List the devices of the last run_xs() with libxl's own virtio device type,
 * as a caller of libxl__device_list() does: its get_path() must find them,
 * and every key must come from libxl's copy, not from the backend directory.
 */
static void check_list(const char *name, const struct xs_case *c)
{
    libxl__gc *gc = &test_gc;
    libxl_device_virtio *list;
    unsigned int i;
    int num;

    list = libxl__device_list(gc, &libxl__virtio_devtype, DOMID, &num);
    printf("xenstore %s: listed %d of %u devices\n", name, num, c->ndev);
    for (i = 0; (int)i < num; i++)
        print_device(i, &list[i]);
    check(name, "device list finds every device", num == (int)c->ndev,
          "devices=%d", num);
    for (i = 0; i < c->ndev; i++) {
        const libxl_device_virtio *v = (int)i < num ? &list[i] : NULL;

        check(name, "read back devid and base",
              v && v->devid == (int)i && v->base == c->base[i],
              "device %u base=%#"PRIx64, i, v ? v->base : 0);
        check_device_keys(name, i, v, c);
    }
    libxl__device_list_free(&libxl__virtio_devtype, list, num);
}

/*
 * Read the PVH devices of the last run_xs() back with the virtio type's
 * from_xenstore(), through the harness's own path to libxl's copy
 * (virtio_mmio_records()), so that this tests from_xenstore() alone; see
 * check_list() for libxl's get_path().  Each device must come back with the
 * keys, the base and the window it was added with.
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
        print_device(i, &list[i]);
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
        check_device_keys(name, i, v, c);
    }
    libxl__device_list_free(&dt, list, num);
}

/* The backend can write to its directory: overwrite one of its keys. */
static void tamper_backend_key(unsigned int ndev, const char *key,
                               const char *val)
{
    libxl__gc *gc = &test_gc;
    unsigned int i;

    for (i = 0; i < ndev; i++) {
        const char *p = GCSPRINTF("/local/domain/0/%s/%u/%u/%s",
                                  DAEMON_BACKEND_PATH, DOMID, i, key);

        if (node_find(p) >= 0)
            xs_write(test_ctx.xsh, XBT_NULL, p, val, strlen(val));
    }
}

/* Overwrite each key that libxl reads back with another value it accepts. */
static void tamper_backend(unsigned int ndev)
{
    static const char *const keys[][2] = {
        { "base", "0xbad000" }, { "shm_base", "0xbad000" },
        { "shm_size", "0xbad000" }, { "irq", "99" }, { "grant_usage", "1" },
        { "type", "virtio,device1" },
    };
    unsigned int k;

    for (k = 0; k < ARRAY_SIZE(keys); k++)
        tamper_backend_key(ndev, keys[k][0], keys[k][1]);
}

/*
 * A PVH guest with virtio devices of both kinds, added in this order: their
 * backend directories are all in backend/virtio/<domid>, so they must get
 * different device IDs.
 */
static void run_mixed_kinds(void)
{
    libxl__gc *gc = &test_gc;
    const char *name = "pvh-mixed-kinds";
    static const libxl_virtio_transport t[] = {
        LIBXL_VIRTIO_TRANSPORT_MMIO, LIBXL_VIRTIO_TRANSPORT_UNKNOWN,
        LIBXL_VIRTIO_TRANSPORT_MMIO,
    };
    int devid[ARRAY_SIZE(t)];
    unsigned int i;

    store_clear();
    node_ensure("/");
    xs_write(test_ctx.xsh, XBT_NULL, GCSPRINTF("/libxl/%u/type", DOMID),
             "pvh", 3);
    fake_hvm_flag = true;
    for (i = 0; i < ARRAY_SIZE(t); i++) {
        libxl_device_virtio v;
        int rc;

        libxl_device_virtio_init(&v);
        v.backend_domid = 0;
        v.type = strdup(GPU_TYPE);
        v.transport = t[i];
        rc = libxl__device_add(gc, DOMID, &libxl__virtio_devtype, &v);
        devid[i] = v.devid;
        check(name, "libxl__device_add succeeded", rc == 0,
              "device %u rc=%d devid=%d", i, rc, v.devid);
        libxl_device_virtio_dispose(&v);
    }
    printf("xenstore %s: type=pvh transports=mmio,unknown,mmio\n", name);
    dump_store();
    check(name, "device IDs 0, 1 and 2",
          devid[0] == 0 && devid[1] == 1 && devid[2] == 2, "%d %d %d",
          devid[0], devid[1], devid[2]);
    for (i = 0; i < ARRAY_SIZE(t); i++) {
        const char *be = GCSPRINTF("/local/domain/0/%s/%u/%d",
                                   DAEMON_BACKEND_PATH, DOMID, devid[i]);
        const char *fe = GCSPRINTF("/local/domain/%u/device/%s/%d", DOMID,
                                   t[i] == LIBXL_VIRTIO_TRANSPORT_MMIO ?
                                   GUEST_XENBUS_ID : "virtio", devid[i]);
        const char *v = xs_val(GCSPRINTF("%s/frontend", be));

        check(name, "backend dir -> this device's frontend",
              v && !strcmp(v, fe), "device %u: %s", i, v ? v : "(missing)");
        v = xs_val(GCSPRINTF("%s/transport", be));
        check(name, "backend dir has this device's transport",
              v && !strcmp(v, libxl_virtio_transport_to_string(t[i])),
              "device %u: %s", i, v ? v : "(missing)");
    }
}

/*
 * domcreate_complete() saves the configuration of a new guest with what
 * libxl chose for it: device ID, virtio-mmio page and window.
 */
static void run_update_config(void)
{
    libxl__gc *gc = &test_gc;
    const char *name = "pvh-update-config";
    libxl_domain_config saved, built;
    libxl_domain_config *dc[] = { &saved, &built };
    unsigned int i;

    for (i = 0; i < ARRAY_SIZE(dc); i++) {
        libxl_domain_config_init(dc[i]);
        dc[i]->c_info.type = LIBXL_DOMAIN_TYPE_PVH;
        libxl_domain_build_info_init_type(&dc[i]->b_info,
                                          LIBXL_DOMAIN_TYPE_PVH);
        dc[i]->num_virtios = 1;
        dc[i]->virtios = calloc(1, sizeof(*dc[i]->virtios));
        libxl_device_virtio_init(&dc[i]->virtios[0]);
        dc[i]->virtios[0].type = strdup(GPU_TYPE);
        dc[i]->virtios[0].transport = LIBXL_VIRTIO_TRANSPORT_MMIO;
        set_shm(&dc[i]->virtios[0], 0, GB(1));
    }
    /* What the build filled in; libxl__arch_update_domain_config() reads */
    built.virtios[0].devid = 0;
    built.virtios[0].base = 0xfeff0000;
    set_shm(&built.virtios[0], GB(4), GB(1));
    libxl_defbool_set(&built.b_info.arch_x86.msr_relaxed, false);

    libxl__update_domain_configuration(gc, &saved, &built);

    printf("config %s: saved devid=%d base=%#"PRIx64" shm_base=%#"PRIx64"\n",
           name, saved.virtios[0].devid, saved.virtios[0].base,
           get_shm_base(&saved.virtios[0]));
    check(name, "saved configuration: device ID and base",
          saved.virtios[0].devid == 0 && saved.virtios[0].base == 0xfeff0000,
          "devid=%d base=%#"PRIx64, saved.virtios[0].devid,
          saved.virtios[0].base);
    check(name, "saved configuration: shm_base",
          get_shm_base(&saved.virtios[0]) == get_shm_base(&built.virtios[0]),
          "%#"PRIx64" built %#"PRIx64, get_shm_base(&saved.virtios[0]),
          get_shm_base(&built.virtios[0]));
    libxl_domain_config_dispose(&saved);
    libxl_domain_config_dispose(&built);
}

/* ---- Configuration checks: libxl__domain_config_setdefault() ---- */

struct config_case {
    const char *name;
    libxl_domain_type type;
    int hap;                        /* -1: default, else as set */
    unsigned int ndev;
    libxl_virtio_transport transport[MAX_DEV];
    uint64_t shm_size[MAX_DEV];
    uint64_t shadow_memkb;          /* 0: default */
    bool refused;
    uint64_t expect_shadow_memkb;   /* if not refused */
};

/* 2 vCPUs and 2GB, like the guests of the memory map cases */
static void config_build(libxl_domain_config *dc, const struct config_case *c)
{
    libxl__gc *gc = &test_gc;
    unsigned int i;

    libxl_domain_config_init(dc);
    dc->c_info.type = c->type;
    if (c->hap >= 0)
        libxl_defbool_set(&dc->c_info.hap, c->hap);
    libxl_domain_build_info_init_type(&dc->b_info, c->type);
    dc->b_info.max_vcpus = 2;
    if (libxl_bitmap_alloc(CTX, &dc->b_info.avail_vcpus, 2))
        abort();
    libxl_bitmap_set(&dc->b_info.avail_vcpus, 0);
    libxl_bitmap_set(&dc->b_info.avail_vcpus, 1);
    dc->b_info.max_memkb = dc->b_info.target_memkb = 2048 * 1024;
    if (c->shadow_memkb)
        dc->b_info.shadow_memkb = c->shadow_memkb;
    /* There is no qemu to look for on this host. */
    if (c->type == LIBXL_DOMAIN_TYPE_HVM)
        dc->b_info.device_model_version = LIBXL_DEVICE_MODEL_VERSION_QEMU_XEN;
    dc->num_virtios = c->ndev;
    dc->virtios = c->ndev ? calloc(c->ndev, sizeof(*dc->virtios)) : NULL;
    for (i = 0; i < c->ndev; i++) {
        libxl_device_virtio_init(&dc->virtios[i]);
        dc->virtios[i].type = strdup(GPU_TYPE);
        dc->virtios[i].transport = c->transport[i];
        set_shm(&dc->virtios[i], 0, c->shm_size[i]);
    }
}

/* What a fresh libxl_cpupoolid_is_valid() and a guest's type need */
static void store_reset(const char *type)
{
    store_clear();
    node_ensure("/");
    xs_write(test_ctx.xsh, XBT_NULL, "/local/pool/0/name", "Pool-0", 6);
    if (type) {
        char *p;

        if (asprintf(&p, "/libxl/%u/type", DOMID) < 0)
            abort();
        xs_write(test_ctx.xsh, XBT_NULL, p, type, strlen(type));
        free(p);
    }
}

static void run_config(const struct config_case *c)
{
    libxl__gc *gc = &test_gc;
    xentoollog_logger *lg = test_ctx.lg;
    libxl_domain_config dc;
    struct capture cap;
    unsigned int i;
    int rc;

    store_reset(NULL);
    config_build(&dc, c);
    capture_init(&cap, lg);
    test_ctx.lg = &cap.vtable;
    rc = libxl__domain_config_setdefault(gc, &dc, INVALID_DOMID);
    test_ctx.lg = lg;

    printf("config %s: type=%s hap=%s devices=%u rc=%d shadow_memkb=%"PRIu64
           "\n", c->name, libxl_domain_type_to_string(c->type),
           libxl_defbool_to_string(dc.c_info.hap), c->ndev, rc,
           (uint64_t)dc.b_info.shadow_memkb);
    for (i = 0; i < c->ndev; i++)
        printf("  virtio[%u] transport=%s shm_size=%#"PRIx64"\n", i,
               libxl_virtio_transport_to_string(c->transport[i]),
               c->shm_size[i]);
    if (cap.errors)
        printf("  error \"%s\" (%u errors)\n", cap.first, cap.errors);

    if (c->refused) {
        check(c->name, "refused with ERROR_INVAL", rc == ERROR_INVAL,
              "rc=%d", rc);
        check(c->name, "one error, about the virtio device",
              cap.errors == 1 && strstr(cap.first, "virtio device "),
              "errors=%u", cap.errors);
    } else {
        check(c->name, "accepted", rc == 0, "rc=%d", rc);
        check(c->name, "default shadow_memkb",
              dc.b_info.shadow_memkb == c->expect_shadow_memkb,
              "%"PRIu64" expected %"PRIu64, (uint64_t)dc.b_info.shadow_memkb,
              c->expect_shadow_memkb);
    }
    libxl_domain_config_dispose(&dc);
}

/* ---- Save, suspend, Remus, restore and soft reset ---- */

static const char *const api_call_name[] = {
    "libxl_domain_suspend", "libxl_domain_suspend_only",
    "libxl_domain_remus_start", "libxl_domain_create_restore",
    "libxl_domain_soft_reset",
};

struct api_case {
    const char *name;
    enum api_call call;
    bool mmio;              /* the PVH guest has a virtio-mmio device */
    bool refused;           /* else the call must go ahead */
    bool log_checked;       /* refused with one error about virtio-mmio */
};

/* The child: a real libxl_ctx, its log in <name>.stderr */
static void api_child(const struct api_case *c, int fd)
{
    libxl__gc *gc = &test_gc;
    const struct config_case guest = {
        .name = c->name, .type = LIBXL_DOMAIN_TYPE_PVH, .hap = -1,
        .ndev = c->mmio, .transport = { LIBXL_VIRTIO_TRANSPORT_MMIO },
    };
    libxl_domain_config dc;
    struct capture cap;
    xentoollog_logger_stdiostream *lg;
    libxl_ctx *ctx;
    int efd = open(GCSPRINTF("%s.stderr", c->name),
                   O_WRONLY | O_CREAT | O_TRUNC, 0644);
    int rc;

    if (efd < 0 || dup2(efd, 2) < 0)
        _exit(70);
    close(efd);
    alarm(20);              /* only if the call neither ends nor changes */
    api_fd = fd;
    lg = xtl_createlogger_stdiostream(stderr, XTL_DEBUG, 0);
    capture_init(&cap, (xentoollog_logger *)lg);
    if (libxl_ctx_alloc(&ctx, LIBXL_VERSION, 0, &cap.vtable))
        _exit(71);
    config_build(&dc, &guest);
    rc = api_call(ctx, c->call, DOMID, &dc);
    dprintf(fd, "RETURNED rc=%d errors=%u\n", rc, cap.errors);
    if (cap.errors)
        dprintf(fd, "ERROR %s\n", cap.first);
    _exit(0);
}

static void run_api(const struct api_case *c)
{
    libxl__gc *gc = &test_gc;
    char buf[2048], *line, *save;
    bool returned = false, state = false;
    unsigned int errors = 0;
    int p[2], status, rc = 0;
    const char *error = "";
    size_t len = 0;
    ssize_t n;
    pid_t pid;

    /* The running guest, also for a restore: then it is not used */
    store_reset("pvh");
    fake_hvm_flag = true;
    if (c->mmio && c->call != API_RESTORE) {
        libxl_device_virtio v;

        libxl_device_virtio_init(&v);
        v.backend_domid = 0;
        v.type = strdup(GPU_TYPE);
        v.transport = LIBXL_VIRTIO_TRANSPORT_MMIO;
        v.base = 0xfeff0000;
        if (libxl__device_add(gc, DOMID, &libxl__virtio_devtype, &v))
            abort();
        libxl_device_virtio_dispose(&v);
    }

    fflush(NULL);
    if (pipe(p))
        abort();
    pid = fork();
    if (pid < 0)
        abort();
    if (!pid) {
        close(p[0]);
        api_child(c, p[1]);
    }
    close(p[1]);
    while (len < sizeof(buf) - 1 &&
           (n = read(p[0], buf + len, sizeof(buf) - 1 - len)) > 0)
        len += n;
    buf[len] = '\0';
    close(p[0]);
    if (waitpid(pid, &status, 0) != pid)
        abort();

    printf("api %s: %s, PVH guest with %s\n", c->name,
           api_call_name[c->call],
           c->mmio ? "a virtio-mmio device" : "no virtio device");
    if (WIFEXITED(status))
        printf("  child exit=%d\n", WEXITSTATUS(status));
    else
        printf("  child signal=%d\n", WTERMSIG(status));
    for (line = strtok_r(buf, "\n", &save); line;
         line = strtok_r(NULL, "\n", &save)) {
        printf("  %s\n", line);
        if (sscanf(line, "RETURNED rc=%d errors=%u", &rc, &errors) == 2)
            returned = true;
        else if (!strncmp(line, "ERROR ", 6))
            error = line + 6;
        else if (!strncmp(line, "STATE ", 6))
            state = true;
    }

    if (!c->refused) {
        check(c->name, "call goes ahead",
              state && WIFEXITED(status) && WEXITSTATUS(status) == 42,
              "%s", state ? "state change reached" : "no state change");
        return;
    }
    check(c->name, "refused with ERROR_INVAL", returned && rc == ERROR_INVAL,
          "rc=%d", rc);
    check(c->name, "refused before any state change",
          !state && WIFEXITED(status) && !WEXITSTATUS(status), "%s",
          state ? "state changed" : "none");
    if (c->log_checked)
        check(c->name, "one error, about virtio-mmio",
              errors == 1 && strstr(error, "virtio-mmio"), "errors=%u",
              errors);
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
                const struct shm_spec no_window = { .size = { 0 } };

                gpu2g = r;
                run_xs(&xc, NULL);
                /* libxl reads its own copy, not what the backend wrote */
                tamper_backend(1);
                check_read_back("pvh-read-back-trusted", &xc, &no_window);
                /* And with a transport that libxl would refuse */
                tamper_backend_key(1, "transport", "pci");
                check_list("pvh-list-trusted", &xc);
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
              true, 1, false, .nr_rdms = 1,
              .rdms = { { free0, 3 * PAGE } } },
            { "pvh-rdm-unaligned", LIBXL_DOMAIN_TYPE_PVH, 2048, 2, true, 1,
              false, .nr_rdms = 1, .rdms = { { free0 + 0x800, 0x10 } } },
            { "pvh-rdm-up-to-lapic", LIBXL_DOMAIN_TYPE_PVH, 2048, 2, true, 1,
              false, .nr_rdms = 1, .rdms = { { free0, LAPIC_START - free0 } } },
            { "pvh-rdm-up-to-special", LIBXL_DOMAIN_TYPE_PVH, 2048, 2, true,
              1, false, .nr_rdms = 2,
              .rdms = { { free0, LAPIC_START - free0 },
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
                                 2048, 2, true, 1, false, .nr_rdms = 3,
                                 .rdms = {
                                     { free0, LAPIC_START - free0 },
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

    /* iomem ranges are not in the memory map: the page must avoid them. */
    {
        struct memmap_case c = { .name = "pvh-2g-gpu-iomem",
                                 .type = LIBXL_DOMAIN_TYPE_PVH, .mem_mb = 2048,
                                 .vcpus = 2, .rsdp_unrestricted = true,
                                 .nr_mmio = 1, .nr_iomem = 1,
                                 .iomem = { { free0 >> 12, 2 } } };

        run_memmap(&c, NULL, &r);
        expect[0] = free0 + 2 * PAGE;
        check_memmap(c.name, &r, expect);
        check(c.name, "page avoids the iomem range",
              !overlaps(r.base[0], PAGE, free0, 2 * PAGE),
              "base=%#"PRIx64, r.base[0]);
    }
    {
        struct memmap_case c = { .name = "pvh-2g-iomem-wraps",
                                 .type = LIBXL_DOMAIN_TYPE_PVH, .mem_mb = 2048,
                                 .vcpus = 2, .rsdp_unrestricted = true,
                                 .nr_mmio = 1, .nr_iomem = 1,
                                 .iomem = { { (1ULL << 52) - 1, 2 } } };

        run_memmap(&c, NULL, &r);
        check(c.name, "build fails with ERROR_INVAL", r.rc == ERROR_INVAL,
              "rc=%d", r.rc);
        check(c.name, "no memory map handed to Xen", r.map_calls == 0,
              "calls=%u", r.map_calls);
    }
    /*
     * An iomem range from the hole to the end of the address space, which
     * pvh_check_iomem() accepts, and a map entry that ends inside the last
     * page: no page fits below 4GB, and no address may wrap around.
     */
    {
        const uint64_t last_pfn = (1ULL << 52) - 1;
        struct memmap_case c[] = {
            { .name = "pvh-2g-iomem-to-top", .type = LIBXL_DOMAIN_TYPE_PVH,
              .mem_mb = 2048, .vcpus = 2, .rsdp_unrestricted = true,
              .nr_mmio = 1, .nr_iomem = 1,
              .iomem = { { free0 >> 12, last_pfn - (free0 >> 12) } } },
            { .name = "pvh-2g-rdm-to-top", .type = LIBXL_DOMAIN_TYPE_PVH,
              .mem_mb = 2048, .vcpus = 2, .rsdp_unrestricted = true,
              .nr_mmio = 1, .nr_rdms = 1,
              .rdms = { { free0, UINT64_MAX - 0x7ff - free0 } } },
        };

        for (i = 0; i < ARRAY_SIZE(c); i++) {
            run_memmap(&c[i], NULL, &r);
            check_no_room(c[i].name, &r);
        }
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

        for (i = 0; i < ARRAY_SIZE(xc); i++) {
            run_xs(&xc[i], NULL);
            /* libxl's device list finds the devices of other guests too */
            if (xc[i].type == LIBXL_DOMAIN_TYPE_HVM)
                check_list("hvm-list", &xc[i]);
        }
    }
    run_mixed_kinds();

    /* Frontend paths of virtio-mmio devices, by device or by domain */
    {
        libxl__gc *gc = &test_gc;
        const char *want = GCSPRINTF("/local/domain/%u/device/%s/3", DOMID,
                                     GUEST_XENBUS_ID);
#ifdef LIBXL_HAVE_PVH_VIRTIO_MMIO
        const char *got = libxl__domain_device_frontend_path(gc, DOMID, 3,
                                            LIBXL__DEVICE_KIND_VIRTIO_MMIO);
#else
        const char *got = "(no virtio-mmio device kind)";
#endif

        printf("xenstore pvh-frontend-path: %s\n", got);
        check("pvh-frontend-path", "domain_device_frontend_path virtio-mmio",
              !strcmp(got, want), "%s", got);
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
            /* And above iomem ranges, which are not in the memory map */
            { { .name = "pvh-2g-shm-iomem", .type = LIBXL_DOMAIN_TYPE_PVH,
                .mem_mb = 2048, .vcpus = 2, .rsdp_unrestricted = true,
                .nr_mmio = 1, .nr_iomem = 1,
                .iomem = { { GB(4) >> 12, (GB(1) + PAGE) >> 12 } } },
              { .size = { GB(1) } }, &gpu2g, { GB(6) } },
        };

        for (i = 0; i < ARRAY_SIZE(c); i++) {
            run_memmap(&c[i].guest, &c[i].shm, &r);
            check_shm(c[i].guest.name, &r, c[i].plain, c[i].expect);
        }
    }

    /* Windows that do not fit: size and room. */
    {
        const struct {
            struct memmap_case guest;
            struct shm_spec shm;
        } c[] = {
            { CASE("pvh-2g-shm-too-large", PVH, 2048, 2, true, 1, false),
              { .size = { ~(GB(4) - 1) } } },
            /* An iomem range from 4GB to the end of the address space. */
            { { .name = "pvh-2g-shm-iomem-to-top",
                .type = LIBXL_DOMAIN_TYPE_PVH, .mem_mb = 2048, .vcpus = 2,
                .rsdp_unrestricted = true, .nr_mmio = 1, .nr_iomem = 1,
                .iomem = { { GB(4) >> 12,
                             (1ULL << 52) - 1 - (GB(4) >> 12) } } },
              { .size = { GB(1) } } },
            /* An RDM page ends in the last 1G of the address space. */
            { { .name = "pvh-2g-shm-top-rdm", .type = LIBXL_DOMAIN_TYPE_PVH,
                .mem_mb = 2048, .vcpus = 2, .rsdp_unrestricted = true,
                .nr_mmio = 1, .nr_rdms = 1,
                .rdms = { { ~(GB(1) - 1), PAGE } } },
              { .size = { GB(1) } } },
        };

        for (i = 0; i < ARRAY_SIZE(c); i++) {
            run_memmap(&c[i].guest, &c[i].shm, &r);
            check_shm_rejected(c[i].guest.name, &r);
        }
    }

    /*
     * Windows must end within the physical address width of the guest's
     * CPUs: leaf 0x80000008 of its CPUID policy, or without that leaf 36
     * bits with PAE or PSE36 and 32 bits without.  The window of a 2G guest
     * starts at 4G.
     */
    {
        const struct {
            struct memmap_case guest;
            unsigned int paddr_bits;
            uint32_t leaf1_edx;
            struct shm_spec shm;
            uint64_t expect[MAX_DEV];   /* 0: refused */
        } c[] = {
            { CASE("pvh-2g-shm-37bit-fits", PVH, 2048, 2, true, 1, false),
              37, CPUID1_EDX_PAE, { .size = { GB(128) - GB(4) } }, { GB(4) } },
            { CASE("pvh-2g-shm-37bit-over", PVH, 2048, 2, true, 1, false),
              37, CPUID1_EDX_PAE, { .size = { GB(128) - GB(4) + MB(2) } },
              { 0 } },
            { CASE("pvh-2g-shm-no-leaf-fits", PVH, 2048, 2, true, 1, false),
              0, CPUID1_EDX_PAE, { .size = { GB(64) - GB(4) } }, { GB(4) } },
            { CASE("pvh-2g-shm-no-leaf-over", PVH, 2048, 2, true, 1, false),
              0, CPUID1_EDX_PAE, { .size = { GB(64) - GB(4) + MB(2) } },
              { 0 } },
            { CASE("pvh-2g-shm-no-leaf-pse36", PVH, 2048, 2, true, 1, false),
              0, CPUID1_EDX_PSE36, { .size = { GB(64) - GB(4) } }, { GB(4) } },
            { CASE("pvh-2g-shm-no-leaf-no-pae", PVH, 2048, 2, true, 1, false),
              0, 0, { .size = { MB(2) } }, { 0 } },
        };

        for (i = 0; i < ARRAY_SIZE(c); i++) {
            fake_paddr_bits = c[i].paddr_bits;
            fake_leaf1_edx = c[i].leaf1_edx;
            run_memmap(&c[i].guest, &c[i].shm, &r);
            if (c[i].expect[0])
                check_shm(c[i].guest.name, &r, &gpu2g, c[i].expect);
            else
                check_shm_rejected(c[i].guest.name, &r);
        }
        fake_paddr_bits = 48;
        fake_leaf1_edx = CPUID1_EDX_PAE;
    }

    /* The guest's CPUID policy cannot be read: the build fails. */
    {
        struct memmap_case c = CASE("pvh-2g-shm-no-policy", PVH, 2048, 2,
                                    true, 1, false);
        const struct shm_spec shm = { .size = { GB(1) } };

        fake_policy_error = true;
        run_memmap(&c, &shm, &r);
        fake_policy_error = false;
        check(c.name, "build fails with ERROR_FAIL", r.rc == ERROR_FAIL,
              "rc=%d", r.rc);
        check(c.name, "no memory map handed to Xen", r.map_calls == 0,
              "calls=%u", r.map_calls);
        check(c.name, "no window recorded", r.shm_base[0] == 0,
              "shm_base=%#"PRIx64, r.shm_base[0]);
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
        tamper_backend(1);
        check_read_back("pvh-shm-read-back-trusted", &xc[0], &one_window);
        run_xs(&xc[1], &first_only);
    }

    run_update_config();

    /*
     * Configurations: on x86, virtio-mmio devices for PVH guests only, and
     * nothing else for them; windows need HAP and 2M multiples, and grow the
     * default paging pool by their p2m tables.  2 vCPUs and 2G with HAP
     * give 4 * (256 * 2 + 2048) = 10240 KiB without windows.  A 1G window
     * needs 512 + 1 + 1 + 1 = 515 tables (2060 KiB), a 1G + 2M one
     * 513 + 2 + 1 + 1 = 517 and a 2M one 1 + 1 + 1 + 1 = 4.
     */
    {
#define T_MMIO LIBXL_VIRTIO_TRANSPORT_MMIO
#define T_UNSET LIBXL_VIRTIO_TRANSPORT_UNKNOWN
        static const struct config_case c[] = {
            { "config-pvh-gpu", LIBXL_DOMAIN_TYPE_PVH, -1, 1, { T_MMIO },
              { 0 }, 0, false, 10240 },
            { "config-pvh-shm", LIBXL_DOMAIN_TYPE_PVH, -1, 1, { T_MMIO },
              { GB(1) }, 0, false, 10240 + 4 * 515 },
            { "config-pvh-two-shm", LIBXL_DOMAIN_TYPE_PVH, -1, 2,
              { T_MMIO, T_MMIO }, { GB(1) + MB(2), MB(2) }, 0, false,
              10240 + 4 * (517 + 4) },
            { "config-pvh-shm-own-shadow", LIBXL_DOMAIN_TYPE_PVH, -1, 1,
              { T_MMIO }, { GB(1) }, 8192, false, 8192 },
            { "config-pvh-gpu-no-hap", LIBXL_DOMAIN_TYPE_PVH, 0, 1,
              { T_MMIO }, { 0 }, 0, false, 4 * (256 * 2 + 2 * 2048) },
            { "config-hvm-unset", LIBXL_DOMAIN_TYPE_HVM, -1, 1, { T_UNSET },
              { 0 }, 0, false, 10240 },
            { "config-pvh-shm-no-hap", LIBXL_DOMAIN_TYPE_PVH, 0, 1,
              { T_MMIO }, { GB(1) }, 0, true, 0 },
            { "config-pvh-shm-3m", LIBXL_DOMAIN_TYPE_PVH, -1, 1, { T_MMIO },
              { MB(3) }, 0, true, 0 },
            { "config-pvh-unset", LIBXL_DOMAIN_TYPE_PVH, -1, 1, { T_UNSET },
              { 0 }, 0, true, 0 },
            { "config-pvh-mixed", LIBXL_DOMAIN_TYPE_PVH, -1, 2,
              { T_MMIO, T_UNSET }, { 0 }, 0, true, 0 },
            { "config-hvm-mmio", LIBXL_DOMAIN_TYPE_HVM, -1, 1, { T_MMIO },
              { 0 }, 0, true, 0 },
            { "config-pv-mmio", LIBXL_DOMAIN_TYPE_PV, -1, 1, { T_MMIO },
              { 0 }, 0, true, 0 },
            { "config-hvm-unset-shm", LIBXL_DOMAIN_TYPE_HVM, -1, 1,
              { T_UNSET }, { GB(1) }, 0, true, 0 },
        };
#undef T_MMIO
#undef T_UNSET

        for (i = 0; i < ARRAY_SIZE(c); i++)
            run_config(&c[i]);
    }

    /*
     * Save, suspend, Remus and restore of a PVH guest with a virtio-mmio
     * device are refused before anything changes; without such a device
     * they go ahead.  Soft reset is refused for every guest but HVM.
     */
    {
        static const struct api_case c[] = {
            { "api-save-pvh-mmio", API_SAVE, true, true, true },
            { "api-suspend-pvh-mmio", API_SUSPEND, true, true, true },
            { "api-remus-pvh-mmio", API_REMUS, true, true, true },
            { "api-restore-pvh-mmio", API_RESTORE, true, true, true },
            { "api-soft-reset-pvh-mmio", API_SOFT_RESET, true, true, false },
            { "api-save-pvh-plain", API_SAVE, false, false, false },
            { "api-suspend-pvh-plain", API_SUSPEND, false, false, false },
            { "api-restore-pvh-plain", API_RESTORE, false, false, false },
        };

        for (i = 0; i < ARRAY_SIZE(c); i++)
            run_api(&c[i]);
    }

    store_clear();
    libxl__free_all(&test_gc);
    pthread_mutex_destroy(&test_ctx.lock);
    pthread_mutexattr_destroy(&attr);
    xtl_logger_destroy((xentoollog_logger *)lg);
    printf("SUMMARY pass=%u fail=%u\n", nr_pass, nr_fail);
    return nr_fail ? 1 : 0;
}
