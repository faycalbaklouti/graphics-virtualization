#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#include <drm/drm.h>
#include <drm/nouveau_drm.h>
#include <drm/virtgpu_drm.h>

#define CAPSET_DRM 6u
#define VIRTGPU_DRM_CONTEXT_NOUVEAU 7u
#define NOUVEAU_WIRE_FORMAT_VERSION 1u
#define NOUVEAU_VM_BIND_MAX_OPS 256u
#define NOUVEAU_EXEC_MAX_PUSH 1024u
#define NOUVEAU_MAX_CHANNELS 62u
#define NOUVEAU_SHMEM_SIZE 16384u
#define NOUVEAU_PUSH_LEN_MAX 0x7fffffu
#define VA_USER_END ((1ULL << 40) - (1ULL << 39))

enum nouveau_ccmd {
    NOUVEAU_CCMD_GETPARAM = 1,
    NOUVEAU_CCMD_GEM_NEW = 2,
    NOUVEAU_CCMD_GEM_INFO = 3,
    NOUVEAU_CCMD_VM_BIND = 4,
    NOUVEAU_CCMD_CHANNEL_ALLOC = 5,
    NOUVEAU_CCMD_CHANNEL_FREE = 6,
    NOUVEAU_CCMD_EXEC = 7,
};

struct vdrm_shmem {
    uint32_t seqno;
    uint32_t rsp_mem_offset;
};

struct nouveau_shmem {
    struct vdrm_shmem base;
    uint32_t async_error;
    uint32_t pad;
    uint64_t chan_dead_mask;
    uint64_t sysmem_used;
};

struct vdrm_ccmd_req {
    uint32_t cmd;
    uint32_t len;
    uint32_t seqno;
    uint32_t rsp_off;
};

struct vdrm_ccmd_rsp {
    uint32_t len;
};

struct nouveau_ccmd_rsp {
    struct vdrm_ccmd_rsp base;
    int32_t ret;
};

struct nouveau_ccmd_getparam_req {
    struct vdrm_ccmd_req hdr;
    uint32_t param;
    uint32_t pad;
};

struct nouveau_ccmd_getparam_rsp {
    struct nouveau_ccmd_rsp hdr;
    uint64_t value;
};

struct nouveau_ccmd_gem_new_req {
    struct vdrm_ccmd_req hdr;
    uint64_t size;
    uint32_t blob_id;
    uint32_t align;
    uint32_t domain;
    uint32_t tile_mode;
    uint32_t tile_flags;
    uint32_t pad;
};

struct nouveau_ccmd_gem_info_req {
    struct vdrm_ccmd_req hdr;
    uint32_t res_id;
    uint32_t pad;
};

struct nouveau_ccmd_vm_bind_op {
    uint32_t op;
    uint32_t flags;
    uint32_t res_id;
    uint32_t pad;
    uint64_t addr;
    uint64_t bo_offset;
    uint64_t range;
};

struct nouveau_ccmd_vm_bind_req {
    struct vdrm_ccmd_req hdr;
    uint32_t flags;
    uint32_t op_count;
};

struct nouveau_ccmd_channel_alloc_req {
    struct vdrm_ccmd_req hdr;
    uint32_t engines;
    uint32_t pad;
};

struct nouveau_ccmd_channel_alloc_rsp {
    struct nouveau_ccmd_rsp hdr;
    uint32_t chan_id;
    uint32_t ring_idx;
};

struct nouveau_ccmd_channel_free_req {
    struct vdrm_ccmd_req hdr;
    uint32_t chan_id;
    uint32_t pad;
};

struct nouveau_ccmd_exec_push {
    uint64_t va;
    uint32_t va_len;
    uint32_t flags;
};

struct nouveau_ccmd_exec_req {
    struct vdrm_ccmd_req hdr;
    uint32_t chan_id;
    uint32_t push_count;
};

struct capset_nouveau_head {
    uint32_t wire_format_version;
    uint32_t version_major;
    uint32_t version_minor;
    uint32_t version_patchlevel;
    uint32_t context_type;
    uint32_t pad;
    uint32_t chipset;
    uint32_t pci_vendor_id;
    uint32_t pci_device_id;
    uint32_t pci_subvendor_id;
    uint32_t pci_subdevice_id;
    uint32_t pci_revision_id;
    uint32_t graph_units;
    uint32_t exec_push_max;
    uint32_t exec_inflight_max;
    uint32_t max_channels;
    uint32_t has_vma_tilemode;
    uint32_t has_vram;
    uint32_t has_zcull_info;
    uint32_t has_transfer_channel;
    uint32_t cls_copy;
    uint32_t cls_eng2d;
    uint32_t cls_eng3d;
    uint32_t cls_m2mf;
    uint32_t cls_compute;
    uint32_t pad2;
    uint64_t vram_size;
    uint64_t sysmem_limit;
    uint64_t va_user_end;
};

static int g_fd = -1;
static struct nouveau_shmem *g_sh = NULL;
static uint32_t g_seq = 0;
static uint32_t g_shmem_bo = 0;
static int g_total = 0;
static int g_pass = 0;
static int g_fail = 0;

static struct nouveau_ccmd_rsp *rsp_at(uint32_t off)
{
    return (struct nouveau_ccmd_rsp *)((uint8_t *)g_sh + g_sh->base.rsp_mem_offset + off);
}

static int exec_sync(void *buf, uint32_t size)
{
    struct drm_virtgpu_execbuffer eb;
    memset(&eb, 0, sizeof(eb));
    eb.flags = VIRTGPU_EXECBUF_RING_IDX;
    eb.size = size;
    eb.command = (uint64_t)(uintptr_t)buf;
    eb.bo_handles = (uint64_t)(uintptr_t)&g_shmem_bo;
    eb.num_bo_handles = 1;
    eb.ring_idx = 0;

    int rc = ioctl(g_fd, DRM_IOCTL_VIRTGPU_EXECBUFFER, &eb);
    if (rc != 0)
        return -errno;

    struct drm_virtgpu_3d_wait w;
    memset(&w, 0, sizeof(w));
    w.handle = g_shmem_bo;
    (void)ioctl(g_fd, DRM_IOCTL_VIRTGPU_WAIT, &w);
    return 0;
}

static void wait_seqno(uint32_t want)
{
    for (int i = 0; i < 400; i++) {
        uint32_t cur = __atomic_load_n(&g_sh->base.seqno, __ATOMIC_ACQUIRE);
        if ((int32_t)(cur - want) >= 0)
            return;
        struct timespec ts = { .tv_sec = 0, .tv_nsec = 1000000 };
        nanosleep(&ts, NULL);
    }
}

static int ping_chipset(uint64_t *out_val)
{
    struct nouveau_ccmd_getparam_req req;
    memset(&req, 0, sizeof(req));
    req.hdr.cmd = NOUVEAU_CCMD_GETPARAM;
    req.hdr.len = sizeof(req);
    req.hdr.seqno = ++g_seq;
    req.hdr.rsp_off = 0;
    req.param = NOUVEAU_GETPARAM_PTIMER_TIME;

    struct nouveau_ccmd_getparam_rsp *rsp = (struct nouveau_ccmd_getparam_rsp *)rsp_at(0);
    memset(rsp, 0, sizeof(*rsp));
    rsp->hdr.base.len = sizeof(*rsp);
    rsp->hdr.ret = -EIO;

    int sr = exec_sync(&req, sizeof(req));
    if (sr != 0)
        return sr;
    wait_seqno(req.hdr.seqno);
    if (rsp->hdr.ret != 0)
        return rsp->hdr.ret;
    *out_val = rsp->value;
    return 0;
}

static void record(const char *name, bool ok, const char *detail)
{
    g_total++;
    if (ok) {
        g_pass++;
    } else {
        g_fail++;
        printf("FUZZ_FAIL [%03d] %-44s %s\n", g_total, name, detail ? detail : "");
        fflush(stdout);
    }
}

static void expect_reject(const char *name, void *buf, uint32_t total_bytes,
                          uint32_t cmd, uint32_t hdr_len, uint32_t rsp_off,
                          int32_t want_ret)
{
    struct vdrm_ccmd_req *hdr = (struct vdrm_ccmd_req *)buf;
    hdr->cmd = cmd;
    hdr->len = hdr_len;
    hdr->seqno = ++g_seq;
    hdr->rsp_off = rsp_off;

    uint32_t avail = NOUVEAU_SHMEM_SIZE - g_sh->base.rsp_mem_offset;
    bool valid_off = (rsp_off + 64u <= avail) && ((rsp_off & 7u) == 0);
    if (valid_off) {
        struct nouveau_ccmd_rsp *rsp = rsp_at(rsp_off);
        memset(rsp, 0, 64);
        rsp->base.len = 64;
        rsp->ret = 0x7fffffff;
    }

    uint32_t seq_before = __atomic_load_n(&g_sh->base.seqno, __ATOMIC_ACQUIRE);
    int sr = exec_sync(buf, total_bytes);
    if (sr == 0)
        wait_seqno(hdr->seqno);
    int32_t rret = valid_off ? rsp_at(rsp_off)->ret : -9999;
    uint32_t seq_after = __atomic_load_n(&g_sh->base.seqno, __ATOMIC_ACQUIRE);

    bool rejected = false;
    if (sr != 0) {
        rejected = true;
    } else if (valid_off && rret < 0 && rret != 0x7fffffff) {
        if (want_ret == 0 || rret == want_ret)
            rejected = true;
    } else if (rret == 0x7fffffff && seq_after == seq_before) {
        rejected = true;
    } else if (!valid_off && seq_after == seq_before) {
        rejected = true;
    }

    char d[128];
    snprintf(d, sizeof(d), "ioctl=%d rsp.ret=%d seq=%u->%u want=%d",
             sr, rret, seq_before, seq_after, want_ret);
    record(name, rejected, d);
}

int main(int argc, char **argv)
{
    const char *node = (argc > 1) ? argv[1] : "/dev/dri/renderD128";
    g_fd = open(node, O_RDWR | O_CLOEXEC);
    if (g_fd < 0) {
        fprintf(stderr, "open(%s) failed: %s\n", node, strerror(errno));
        return 2;
    }

    struct drm_virtgpu_get_caps gc;
    uint8_t capbuf[1024];
    memset(&gc, 0, sizeof(gc));
    memset(capbuf, 0, sizeof(capbuf));
    gc.cap_set_id = CAPSET_DRM;
    gc.cap_set_ver = 0;
    gc.addr = (uint64_t)(uintptr_t)capbuf;
    gc.size = sizeof(capbuf);
    if (ioctl(g_fd, DRM_IOCTL_VIRTGPU_GET_CAPS, &gc) != 0) {
        fprintf(stderr, "GET_CAPS failed: %s\n", strerror(errno));
        return 2;
    }
    const struct capset_nouveau_head *c = (const struct capset_nouveau_head *)capbuf;
    printf("CAPSET wire=%u ctx_type=%u chipset=0x%x vendor=0x%x dev=0x%x has_vram=%u vram_size=%" PRIu64 " sysmem_limit=%" PRIu64 " max_ch=%u\n",
           c->wire_format_version, c->context_type, c->chipset,
           c->pci_vendor_id, c->pci_device_id, c->has_vram,
           c->vram_size, c->sysmem_limit, c->max_channels);
    if (c->context_type != VIRTGPU_DRM_CONTEXT_NOUVEAU || c->wire_format_version != NOUVEAU_WIRE_FORMAT_VERSION) {
        fprintf(stderr, "Unexpected capset ctx_type=%u wire=%u\n", c->context_type, c->wire_format_version);
        return 2;
    }
    if (c->has_vram != ~0u || c->vram_size != 0) {
        fprintf(stderr, "Policy violation: has_vram=%u vram_size=%" PRIu64 "\n", c->has_vram, c->vram_size);
        return 2;
    }

    struct drm_virtgpu_context_set_param params[3] = {
        { .param = VIRTGPU_CONTEXT_PARAM_CAPSET_ID, .value = CAPSET_DRM },
        { .param = VIRTGPU_CONTEXT_PARAM_NUM_RINGS, .value = 64 },
        { .param = VIRTGPU_CONTEXT_PARAM_POLL_RINGS_MASK, .value = 1 },
    };
    struct drm_virtgpu_context_init ci;
    memset(&ci, 0, sizeof(ci));
    ci.num_params = 3;
    ci.ctx_set_params = (uint64_t)(uintptr_t)params;
    if (ioctl(g_fd, DRM_IOCTL_VIRTGPU_CONTEXT_INIT, &ci) != 0) {
        fprintf(stderr, "CONTEXT_INIT failed: %s\n", strerror(errno));
        return 2;
    }

    struct drm_virtgpu_resource_create_blob rcb;
    memset(&rcb, 0, sizeof(rcb));
    rcb.blob_mem = VIRTGPU_BLOB_MEM_HOST3D;
    rcb.blob_flags = VIRTGPU_BLOB_FLAG_USE_MAPPABLE;
    rcb.blob_id = 0;
    rcb.size = NOUVEAU_SHMEM_SIZE;
    if (ioctl(g_fd, DRM_IOCTL_VIRTGPU_RESOURCE_CREATE_BLOB, &rcb) != 0) {
        fprintf(stderr, "CREATE_BLOB shmem failed: %s\n", strerror(errno));
        return 2;
    }
    g_shmem_bo = rcb.bo_handle;

    struct drm_virtgpu_map mp;
    memset(&mp, 0, sizeof(mp));
    mp.handle = g_shmem_bo;
    if (ioctl(g_fd, DRM_IOCTL_VIRTGPU_MAP, &mp) != 0) {
        fprintf(stderr, "VIRTGPU_MAP failed: %s\n", strerror(errno));
        return 2;
    }
    g_sh = mmap(NULL, NOUVEAU_SHMEM_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, g_fd, (off_t)mp.offset);
    if (g_sh == MAP_FAILED) {
        fprintf(stderr, "mmap shmem failed: %s\n", strerror(errno));
        return 2;
    }
    printf("SHMEM rsp_mem_offset=%u sysmem_used=%" PRIu64 "\n", g_sh->base.rsp_mem_offset, g_sh->sysmem_used);

    uint64_t t0 = 0;
    int pr = ping_chipset(&t0);
    printf("PRE_FUZZ_PING rc=%d ptimer=%" PRIu64 "\n", pr, t0);
    if (pr != 0 || t0 == 0) {
        fprintf(stderr, "PRE_FUZZ_PING failed\n");
        return 2;
    }

    uint8_t buf[16384];

    uint32_t bad_cmds[] = { 0, 8, 9, 15, 64, 255, 0x1000, 0xdeadbeef, 0xffffffff };
    for (size_t i = 0; i < sizeof(bad_cmds) / sizeof(bad_cmds[0]); i++) {
        char nm[64];
        memset(buf, 0, 64);
        snprintf(nm, sizeof(nm), "bad-cmd-0x%x", bad_cmds[i]);
        expect_reject(nm, buf, 24, bad_cmds[i], 24, 0, 0);
    }
    uint32_t bad_lens[] = { 0, 4, 8, 12, 16, 20, 22, 1000, 0xffffffff };
    for (size_t i = 0; i < sizeof(bad_lens) / sizeof(bad_lens[0]); i++) {
        char nm[64];
        memset(buf, 0, 64);
        snprintf(nm, sizeof(nm), "bad-len-%u", bad_lens[i]);
        expect_reject(nm, buf, 24, NOUVEAU_CCMD_GETPARAM, bad_lens[i], 0, 0);
    }

    uint32_t bad_offs[] = { 1, 3, 4, 7, 16384, 16380, 0x10000, 0xffffffff };
    for (size_t i = 0; i < sizeof(bad_offs) / sizeof(bad_offs[0]); i++) {
        char nm[64];
        memset(buf, 0, 64);
        struct nouveau_ccmd_getparam_req *r = (struct nouveau_ccmd_getparam_req *)buf;
        r->param = NOUVEAU_GETPARAM_PTIMER_TIME;
        snprintf(nm, sizeof(nm), "bad-rsp-off-0x%x", bad_offs[i]);
        expect_reject(nm, buf, sizeof(*r), NOUVEAU_CCMD_GETPARAM, sizeof(*r), bad_offs[i], 0);
    }

    uint32_t bad_params[] = { 0, 1, 2, 7, 13, 99, 0x100, 0xdead, 0xffffffff };
    for (size_t i = 0; i < sizeof(bad_params) / sizeof(bad_params[0]); i++) {
        char nm[64];
        memset(buf, 0, 64);
        struct nouveau_ccmd_getparam_req *r = (struct nouveau_ccmd_getparam_req *)buf;
        r->param = bad_params[i];
        snprintf(nm, sizeof(nm), "getparam-unknown-0x%x", bad_params[i]);
        expect_reject(nm, buf, sizeof(*r), NOUVEAU_CCMD_GETPARAM, sizeof(*r), 0, 0);
    }
    {
        memset(buf, 0, 64);
        struct nouveau_ccmd_getparam_req *r = (struct nouveau_ccmd_getparam_req *)buf;
        r->param = NOUVEAU_GETPARAM_PTIMER_TIME;
        r->pad = 1;
        expect_reject("getparam-nonzero-pad", buf, sizeof(*r), NOUVEAU_CCMD_GETPARAM, sizeof(*r), 0, -EINVAL);
        memset(buf, 0, 64);
        r->param = NOUVEAU_GETPARAM_PTIMER_TIME;
        expect_reject("getparam-oversize-len", buf, 32, NOUVEAU_CCMD_GETPARAM, 32, 0, 0);
        memset(buf, 0, 64);
        r->param = NOUVEAU_GETPARAM_PTIMER_TIME;
        expect_reject("getparam-short-len", buf, 20, NOUVEAU_CCMD_GETPARAM, 20, 0, 0);
    }

    {
        struct nouveau_ccmd_gem_new_req *r = (struct nouveau_ccmd_gem_new_req *)buf;
        uint32_t bad_domains[] = {
            0, NOUVEAU_GEM_DOMAIN_VRAM, NOUVEAU_GEM_DOMAIN_VRAM | NOUVEAU_GEM_DOMAIN_GART,
            NOUVEAU_GEM_DOMAIN_CPU, 0x10, 0x80, 0x80000000u, 0xffffffffu
        };
        for (size_t i = 0; i < sizeof(bad_domains) / sizeof(bad_domains[0]); i++) {
            char nm[64];
            memset(buf, 0, 64);
            r->size = 4096;
            r->blob_id = 100 + (uint32_t)i;
            r->align = 4096;
            r->domain = bad_domains[i];
            snprintf(nm, sizeof(nm), "gem-new-domain-0x%x", bad_domains[i]);
            expect_reject(nm, buf, sizeof(*r), NOUVEAU_CCMD_GEM_NEW, sizeof(*r), 0, 0);
        }
        uint64_t bad_sizes[] = { 0, 1, 4095, c->sysmem_limit + 4096, 1ULL << 40, 1ULL << 62, UINT64_MAX };
        for (size_t i = 0; i < sizeof(bad_sizes) / sizeof(bad_sizes[0]); i++) {
            char nm[64];
            memset(buf, 0, 64);
            r->size = bad_sizes[i];
            r->blob_id = 200 + (uint32_t)i;
            r->align = 4096;
            r->domain = NOUVEAU_GEM_DOMAIN_GART;
            snprintf(nm, sizeof(nm), "gem-new-size-%zu", i);
            expect_reject(nm, buf, sizeof(*r), NOUVEAU_CCMD_GEM_NEW, sizeof(*r), 0, 0);
        }
        uint32_t bad_aligns[] = { 3, 4097, 0x400000, 0x80000000u };
        for (size_t i = 0; i < sizeof(bad_aligns) / sizeof(bad_aligns[0]); i++) {
            char nm[64];
            memset(buf, 0, 64);
            r->size = 4096;
            r->blob_id = 300 + (uint32_t)i;
            r->align = bad_aligns[i];
            r->domain = NOUVEAU_GEM_DOMAIN_GART;
            snprintf(nm, sizeof(nm), "gem-new-align-0x%x", bad_aligns[i]);
            expect_reject(nm, buf, sizeof(*r), NOUVEAU_CCMD_GEM_NEW, sizeof(*r), 0, 0);
        }
        memset(buf, 0, 64);
        r->size = 4096; r->blob_id = 0; r->align = 4096; r->domain = NOUVEAU_GEM_DOMAIN_GART;
        expect_reject("gem-new-blob-id-zero", buf, sizeof(*r), NOUVEAU_CCMD_GEM_NEW, sizeof(*r), 0, 0);
        memset(buf, 0, 64);
        r->size = 4096; r->blob_id = 401; r->align = 4096; r->domain = NOUVEAU_GEM_DOMAIN_GART; r->pad = 1;
        expect_reject("gem-new-nonzero-pad", buf, sizeof(*r), NOUVEAU_CCMD_GEM_NEW, sizeof(*r), 0, 0);
        memset(buf, 0, 64);
        r->size = 4096; r->blob_id = 402; r->align = 4096; r->domain = NOUVEAU_GEM_DOMAIN_GART; r->tile_flags = 0xfe00;
        expect_reject("gem-new-bad-tile-flags", buf, sizeof(*r), NOUVEAU_CCMD_GEM_NEW, sizeof(*r), 0, 0);
    }

    {
        uint32_t bad_ids[] = { 0, 1, 2, 999999, 0xdeadbeef, 0xffffffff };
        for (size_t i = 0; i < sizeof(bad_ids) / sizeof(bad_ids[0]); i++) {
            char nm[64];
            memset(buf, 0, 64);
            struct nouveau_ccmd_gem_info_req *r = (struct nouveau_ccmd_gem_info_req *)buf;
            r->res_id = bad_ids[i];
            snprintf(nm, sizeof(nm), "gem-info-bad-res-0x%x", bad_ids[i]);
            expect_reject(nm, buf, sizeof(*r), NOUVEAU_CCMD_GEM_INFO, sizeof(*r), 0, 0);
        }
        memset(buf, 0, 64);
        struct nouveau_ccmd_gem_info_req *r = (struct nouveau_ccmd_gem_info_req *)buf;
        r->res_id = 1; r->pad = 7;
        expect_reject("gem-info-nonzero-pad", buf, sizeof(*r), NOUVEAU_CCMD_GEM_INFO, sizeof(*r), 0, 0);
        memset(buf, 0, 64);
        expect_reject("gem-info-short-len", buf, 20, NOUVEAU_CCMD_GEM_INFO, 20, 0, 0);
    }

    {
        struct nouveau_ccmd_vm_bind_req *r = (struct nouveau_ccmd_vm_bind_req *)buf;
        struct nouveau_ccmd_vm_bind_op *op = (struct nouveau_ccmd_vm_bind_op *)(buf + sizeof(*r));

        memset(buf, 0, 128);
        r->op_count = 0;
        expect_reject("vm-bind-zero-ops", buf, sizeof(*r), NOUVEAU_CCMD_VM_BIND, sizeof(*r), 0, 0);

        memset(buf, 0, 128);
        r->op_count = NOUVEAU_VM_BIND_MAX_OPS + 1;
        expect_reject("vm-bind-too-many-ops", buf, sizeof(*r), NOUVEAU_CCMD_VM_BIND, sizeof(*r), 0, 0);

        memset(buf, 0, 128);
        r->op_count = 0xffffffffu;
        expect_reject("vm-bind-opcount-u32max", buf, sizeof(*r), NOUVEAU_CCMD_VM_BIND, sizeof(*r), 0, 0);

        uint32_t bad_flags[] = { 1, 2, 4, 0x80000000u, 0xffffffffu };
        for (size_t i = 0; i < sizeof(bad_flags) / sizeof(bad_flags[0]); i++) {
            char nm[64];
            memset(buf, 0, 128);
            r->flags = bad_flags[i];
            r->op_count = 1;
            op->op = DRM_NOUVEAU_VM_BIND_OP_UNMAP;
            op->addr = 0x100000;
            op->range = 4096;
            snprintf(nm, sizeof(nm), "vm-bind-flags-0x%x", bad_flags[i]);
            expect_reject(nm, buf, sizeof(*r) + sizeof(*op), NOUVEAU_CCMD_VM_BIND, sizeof(*r) + sizeof(*op), 0, 0);
        }

        uint32_t bad_ops[] = { 2, 3, 99, 0xffffffffu };
        for (size_t i = 0; i < sizeof(bad_ops) / sizeof(bad_ops[0]); i++) {
            char nm[64];
            memset(buf, 0, 128);
            r->op_count = 1;
            op->op = bad_ops[i];
            op->addr = 0x100000;
            op->range = 4096;
            snprintf(nm, sizeof(nm), "vm-bind-bad-op-0x%x", bad_ops[i]);
            expect_reject(nm, buf, sizeof(*r) + sizeof(*op), NOUVEAU_CCMD_VM_BIND, sizeof(*r) + sizeof(*op), 0, 0);
        }

        uint32_t bad_kinds[] = { 0x08, 0x09, 0x10, 0x7f, 0xfe, 0xff };
        for (size_t i = 0; i < sizeof(bad_kinds) / sizeof(bad_kinds[0]); i++) {
            char nm[64];
            memset(buf, 0, 128);
            r->op_count = 1;
            op->op = DRM_NOUVEAU_VM_BIND_OP_MAP;
            op->flags = bad_kinds[i];
            op->res_id = 1;
            op->addr = 0x200000;
            op->range = 4096;
            snprintf(nm, sizeof(nm), "vm-bind-kp7-kind-0x%x", bad_kinds[i]);
            expect_reject(nm, buf, sizeof(*r) + sizeof(*op), NOUVEAU_CCMD_VM_BIND, sizeof(*r) + sizeof(*op), 0, 0);
        }

        memset(buf, 0, 128);
        r->op_count = 1; op->op = DRM_NOUVEAU_VM_BIND_OP_MAP; op->res_id = 99999; op->addr = 0x200000; op->range = 4096;
        expect_reject("vm-bind-unknown-res", buf, sizeof(*r) + sizeof(*op), NOUVEAU_CCMD_VM_BIND, sizeof(*r) + sizeof(*op), 0, 0);

        memset(buf, 0, 128);
        r->op_count = 1; op->op = DRM_NOUVEAU_VM_BIND_OP_UNMAP; op->addr = 0x200001; op->range = 4096;
        expect_reject("vm-bind-unaligned-addr", buf, sizeof(*r) + sizeof(*op), NOUVEAU_CCMD_VM_BIND, sizeof(*r) + sizeof(*op), 0, 0);

        memset(buf, 0, 128);
        r->op_count = 1; op->op = DRM_NOUVEAU_VM_BIND_OP_UNMAP; op->addr = 0x200000; op->range = 0;
        expect_reject("vm-bind-zero-range", buf, sizeof(*r) + sizeof(*op), NOUVEAU_CCMD_VM_BIND, sizeof(*r) + sizeof(*op), 0, 0);

        memset(buf, 0, 128);
        r->op_count = 1; op->op = DRM_NOUVEAU_VM_BIND_OP_UNMAP; op->addr = VA_USER_END; op->range = 4096;
        expect_reject("vm-bind-past-va-end", buf, sizeof(*r) + sizeof(*op), NOUVEAU_CCMD_VM_BIND, sizeof(*r) + sizeof(*op), 0, 0);

        memset(buf, 0, 128);
        r->op_count = 1; op->op = DRM_NOUVEAU_VM_BIND_OP_UNMAP; op->addr = UINT64_MAX - 4095; op->range = 8192;
        expect_reject("vm-bind-va-overflow", buf, sizeof(*r) + sizeof(*op), NOUVEAU_CCMD_VM_BIND, sizeof(*r) + sizeof(*op), 0, 0);

        memset(buf, 0, 128);
        r->op_count = 1; op->op = DRM_NOUVEAU_VM_BIND_OP_UNMAP; op->pad = 1; op->addr = 0x200000; op->range = 4096;
        expect_reject("vm-bind-op-nonzero-pad", buf, sizeof(*r) + sizeof(*op), NOUVEAU_CCMD_VM_BIND, sizeof(*r) + sizeof(*op), 0, 0);
    }

    {
        uint32_t bad_eng[] = {
            0, (1u << 5), (1u << 6), (1u << 5) | (1u << 6),
            (1u << 2) | (1u << 6), (1u << 7), (1u << 8), (1u << 16),
            (1u << 31), 0x20, 0x40, 0xffffffffu
        };
        for (size_t i = 0; i < sizeof(bad_eng) / sizeof(bad_eng[0]); i++) {
            char nm[64];
            memset(buf, 0, 64);
            struct nouveau_ccmd_channel_alloc_req *r = (struct nouveau_ccmd_channel_alloc_req *)buf;
            r->engines = bad_eng[i];
            snprintf(nm, sizeof(nm), "chan-alloc-eng-0x%x", bad_eng[i]);
            expect_reject(nm, buf, sizeof(*r), NOUVEAU_CCMD_CHANNEL_ALLOC, sizeof(*r), 0, 0);
        }
        memset(buf, 0, 64);
        struct nouveau_ccmd_channel_alloc_req *r = (struct nouveau_ccmd_channel_alloc_req *)buf;
        r->engines = 1u; r->pad = 1;
        expect_reject("chan-alloc-nonzero-pad", buf, sizeof(*r), NOUVEAU_CCMD_CHANNEL_ALLOC, sizeof(*r), 0, 0);
        memset(buf, 0, 64);
        expect_reject("chan-alloc-short-len", buf, 20, NOUVEAU_CCMD_CHANNEL_ALLOC, 20, 0, 0);
    }

    {
        uint32_t bad_ch[] = { 0, 1, 61, 62, 63, 1000, 0xffffffffu };
        for (size_t i = 0; i < sizeof(bad_ch) / sizeof(bad_ch[0]); i++) {
            char nm[64];
            memset(buf, 0, 64);
            struct nouveau_ccmd_channel_free_req *r = (struct nouveau_ccmd_channel_free_req *)buf;
            r->chan_id = bad_ch[i];
            snprintf(nm, sizeof(nm), "chan-free-bad-%u", bad_ch[i]);
            expect_reject(nm, buf, sizeof(*r), NOUVEAU_CCMD_CHANNEL_FREE, sizeof(*r), 0, 0);
        }
        memset(buf, 0, 64);
        struct nouveau_ccmd_channel_free_req *r = (struct nouveau_ccmd_channel_free_req *)buf;
        r->chan_id = 0; r->pad = 1;
        expect_reject("chan-free-nonzero-pad", buf, sizeof(*r), NOUVEAU_CCMD_CHANNEL_FREE, sizeof(*r), 0, 0);
    }

    {
        struct nouveau_ccmd_exec_req *r = (struct nouveau_ccmd_exec_req *)buf;
        struct nouveau_ccmd_exec_push *p = (struct nouveau_ccmd_exec_push *)(buf + sizeof(*r));

        uint32_t bad_ch[] = { 0, 61, 62, 63, 0xffffffffu };
        for (size_t i = 0; i < sizeof(bad_ch) / sizeof(bad_ch[0]); i++) {
            char nm[64];
            memset(buf, 0, 128);
            r->chan_id = bad_ch[i];
            r->push_count = 0;
            snprintf(nm, sizeof(nm), "exec-bad-chan-%u", bad_ch[i]);
            expect_reject(nm, buf, sizeof(*r), NOUVEAU_CCMD_EXEC, sizeof(*r), 0, 0);
        }

        uint32_t bad_pc[] = { NOUVEAU_EXEC_MAX_PUSH + 1, 2048, 0xffff, 0xffffffffu };
        for (size_t i = 0; i < sizeof(bad_pc) / sizeof(bad_pc[0]); i++) {
            char nm[64];
            memset(buf, 0, 128);
            r->chan_id = 0;
            r->push_count = bad_pc[i];
            snprintf(nm, sizeof(nm), "exec-bad-pushcount-0x%x", bad_pc[i]);
            expect_reject(nm, buf, sizeof(*r), NOUVEAU_CCMD_EXEC, sizeof(*r), 0, 0);
        }

        memset(buf, 0, 64);
        struct nouveau_ccmd_channel_alloc_req *ca = (struct nouveau_ccmd_channel_alloc_req *)buf;
        ca->hdr.cmd = NOUVEAU_CCMD_CHANNEL_ALLOC;
        ca->hdr.len = sizeof(*ca);
        ca->hdr.seqno = ++g_seq;
        ca->hdr.rsp_off = 0;
        ca->engines = (1u << 0) | (1u << 2);
        struct nouveau_ccmd_channel_alloc_rsp *car = (struct nouveau_ccmd_channel_alloc_rsp *)rsp_at(0);
        memset(car, 0, sizeof(*car));
        car->hdr.base.len = sizeof(*car);
        car->hdr.ret = -EIO;
        int cr = exec_sync(ca, sizeof(*ca));
        if (cr == 0) wait_seqno(ca->hdr.seqno);
        uint32_t valid_ch = (cr == 0 && car->hdr.ret == 0) ? car->chan_id : 0;
        printf("VALID_CHAN alloc rc=%d ret=%d chan_id=%u\n", cr, car->hdr.ret, valid_ch);

        memset(buf, 0, 128);
        r->chan_id = valid_ch; r->push_count = 1;
        p->va = 0x100000; p->va_len = NOUVEAU_PUSH_LEN_MAX + 4; p->flags = 0;
        expect_reject("exec-push-len-too-big", buf, sizeof(*r) + sizeof(*p), NOUVEAU_CCMD_EXEC, sizeof(*r) + sizeof(*p), 0, 0);

        memset(buf, 0, 128);
        r->chan_id = valid_ch; r->push_count = 1;
        p->va = 0x100001; p->va_len = 16; p->flags = 0;
        expect_reject("exec-push-unaligned-va", buf, sizeof(*r) + sizeof(*p), NOUVEAU_CCMD_EXEC, sizeof(*r) + sizeof(*p), 0, 0);

        memset(buf, 0, 128);
        r->chan_id = valid_ch; r->push_count = 1;
        p->va = 0x100000; p->va_len = 6; p->flags = 0;
        expect_reject("exec-push-unaligned-len", buf, sizeof(*r) + sizeof(*p), NOUVEAU_CCMD_EXEC, sizeof(*r) + sizeof(*p), 0, 0);

        memset(buf, 0, 128);
        r->chan_id = valid_ch; r->push_count = 1;
        p->va = VA_USER_END; p->va_len = 16; p->flags = 0;
        expect_reject("exec-push-past-va-end", buf, sizeof(*r) + sizeof(*p), NOUVEAU_CCMD_EXEC, sizeof(*r) + sizeof(*p), 0, 0);

        memset(buf, 0, 128);
        r->chan_id = valid_ch; r->push_count = 1;
        p->va = 0x100000; p->va_len = 16; p->flags = 0x80000000u;
        expect_reject("exec-push-bad-flags", buf, sizeof(*r) + sizeof(*p), NOUVEAU_CCMD_EXEC, sizeof(*r) + sizeof(*p), 0, 0);

        memset(buf, 0, 128);
        r->chan_id = valid_ch; r->push_count = 2;
        expect_reject("exec-truncated-pushes", buf, sizeof(*r) + sizeof(*p), NOUVEAU_CCMD_EXEC, sizeof(*r) + sizeof(*p), 0, 0);

        memset(buf, 0, 128);
        r->chan_id = valid_ch; r->push_count = 1;
        p->va = UINT64_MAX - 8; p->va_len = 16; p->flags = 0;
        expect_reject("exec-push-va-overflow", buf, sizeof(*r) + sizeof(*p), NOUVEAU_CCMD_EXEC, sizeof(*r) + sizeof(*p), 0, 0);

        if (cr == 0 && car->hdr.ret == 0) {
            memset(buf, 0, 64);
            struct nouveau_ccmd_channel_free_req *cf = (struct nouveau_ccmd_channel_free_req *)buf;
            cf->hdr.cmd = NOUVEAU_CCMD_CHANNEL_FREE;
            cf->hdr.len = sizeof(*cf);
            cf->hdr.seqno = ++g_seq;
            cf->hdr.rsp_off = 0;
            cf->chan_id = valid_ch;
            (void)exec_sync(cf, sizeof(*cf));
            wait_seqno(cf->hdr.seqno);
        }
    }

    uint64_t t1 = 0;
    int pr2 = ping_chipset(&t1);
    printf("POST_FUZZ_PING rc=%d ptimer=%" PRIu64 " delta=%" PRIu64 "\n", pr2, t1, (t1 >= t0) ? (t1 - t0) : 0);
    printf("GUEST_NCTX_FUZZ_SUMMARY total=%d pass=%d fail=%d\n", g_total, g_pass, g_fail);
    if (g_fail != 0 || g_total < 100 || pr2 != 0 || t1 < t0)
        return 1;
    printf("GUEST_NCTX_FUZZ_PASS\n");
    return 0;
}
