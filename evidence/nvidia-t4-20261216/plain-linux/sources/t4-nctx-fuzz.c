/* SPDX-License-Identifier: MIT */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/mman.h>

#include "drm.h"
#include "nouveau_drm.h"
#include "virglrenderer.h"
#include "drm_hw.h"
#include "nouveau_proto.h"

#define CAPSET_DRM 6u
#define VA_KERNEL_SIZE (1ULL << 39)
#define VA_USER_END    ((1ULL << 40) - VA_KERNEL_SIZE)

static const char *g_render_node = "/dev/dri/renderD128";
static uint64_t g_last_fence = 0;
static int g_total = 0;
static int g_pass = 0;
static int g_fail = 0;

static void cb_write_fence(void *cookie, uint32_t fence) { (void)cookie; g_last_fence = fence; }
static void cb_write_ctx_fence(void *cookie, uint32_t ctx_id, uint32_t ring_idx, uint64_t fence_id)
{
   (void)cookie; (void)ctx_id; (void)ring_idx;
   g_last_fence = fence_id;
}
static int cb_get_drm_fd(void *cookie)
{
   (void)cookie;
   return open(g_render_node, O_RDWR | O_CLOEXEC);
}

static struct nouveau_ccmd_rsp *rsp_at(struct nouveau_shmem *sh, uint32_t off)
{
   return (struct nouveau_ccmd_rsp *)((uint8_t *)sh + sh->base.rsp_mem_offset + off);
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

/* Submit a raw command buffer; expects either submit != 0 OR (rsp written && rsp->ret < 0) */
static void expect_rejected_cmd(uint32_t ctx_id, struct nouveau_shmem *sh, uint32_t *seq,
                                const char *name, void *buf, uint32_t total_bytes,
                                uint32_t cmd, uint32_t hdr_len, uint32_t rsp_off,
                                int32_t expect_ret_or_zero_for_any_neg)
{
   struct vdrm_ccmd_req *hdr = (struct vdrm_ccmd_req *)buf;
   hdr->cmd = cmd;
   hdr->len = hdr_len;
   hdr->seqno = ++(*seq);
   hdr->rsp_off = rsp_off;

   bool valid_off = (rsp_off <= 16384 - sh->base.rsp_mem_offset - 64) && ((rsp_off & 7u) == 0);
   if (valid_off) {
      struct nouveau_ccmd_rsp *rsp = rsp_at(sh, rsp_off);
      memset(rsp, 0, 64);
      rsp->base.len = 64;
      rsp->ret = 0x7fffffff; /* sentinel: if untouched and submit==0, that's a defect unless submit!=0 */
   }

   int sr = virgl_renderer_submit_cmd(buf, (int)ctx_id, (int)(total_bytes / 4));
   int32_t rret = valid_off ? rsp_at(sh, rsp_off)->ret : -9999;

   bool rejected = false;
   if (sr != 0) {
      rejected = true;
   } else if (valid_off && rret < 0 && rret != 0x7fffffff) {
      if (expect_ret_or_zero_for_any_neg == 0 || rret == expect_ret_or_zero_for_any_neg)
         rejected = true;
   }
   char d[128];
   snprintf(d, sizeof(d), "submit=%d rsp.ret=%d expect=%d", sr, rret, expect_ret_or_zero_for_any_neg);
   record(name, rejected, d);
}

static int submit_ok(uint32_t ctx_id, struct nouveau_shmem *sh, uint32_t *seq,
                     void *buf, uint32_t len, uint32_t cmd, uint32_t rsp_len, int32_t *out_ret)
{
   struct vdrm_ccmd_req *hdr = (struct vdrm_ccmd_req *)buf;
   hdr->cmd = cmd;
   hdr->len = len;
   hdr->seqno = ++(*seq);
   hdr->rsp_off = 0;
   struct nouveau_ccmd_rsp *rsp = rsp_at(sh, 0);
   memset(rsp, 0, rsp_len);
   rsp->base.len = rsp_len;
   rsp->ret = -EIO;
   int sr = virgl_renderer_submit_cmd(buf, (int)ctx_id, (int)(len / 4));
   if (out_ret) *out_ret = rsp->ret;
   return sr;
}

static uint32_t make_ctx_with_shmem(uint32_t ctx_id, uint32_t shmem_res_id, struct nouveau_shmem **out_sh)
{
   int r = virgl_renderer_context_create_with_flags(ctx_id, CAPSET_DRM, 4, "fuzz");
   if (r != 0) {
      fprintf(stderr, "context create %u failed: %d\n", ctx_id, r);
      exit(2);
   }
   struct virgl_renderer_resource_create_blob_args args = {
      .res_handle = shmem_res_id,
      .ctx_id = ctx_id,
      .blob_mem = VIRGL_RENDERER_BLOB_MEM_HOST3D,
      .blob_flags = VIRGL_RENDERER_BLOB_FLAG_USE_MAPPABLE,
      .blob_id = 0,
      .size = 16384,
   };
   r = virgl_renderer_resource_create_blob(&args);
   if (r != 0) {
      fprintf(stderr, "shmem blob create failed: %d\n", r);
      exit(2);
   }
   uint32_t fd_type = 0;
   int fd = -1;
   r = virgl_renderer_resource_export_blob(shmem_res_id, &fd_type, &fd);
   if (r != 0 || fd < 0) {
      fprintf(stderr, "shmem export failed: %d\n", r);
      exit(2);
   }
   *out_sh = mmap(NULL, 16384, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
   close(fd);
   if (*out_sh == MAP_FAILED) {
      perror("mmap shmem");
      exit(2);
   }
   return ctx_id;
}

int main(void)
{
   printf("=== Plain Linux on AWS g4dn.xlarge, T4 Turing, no Xen ===\n");
   printf("=== Malformed-command fuzz suite against shipped libvirglrenderer.so.1.11.0 on real T4 ===\n");

   struct virgl_renderer_callbacks cbs = {
      .version = 3,
      .write_fence = cb_write_fence,
      .get_drm_fd = cb_get_drm_fd,
      .write_context_fence = cb_write_ctx_fence,
   };
   uint32_t flags = VIRGL_RENDERER_DRM | VIRGL_RENDERER_NO_VIRGL |
                    VIRGL_RENDERER_USE_EXTERNAL_BLOB | VIRGL_RENDERER_ASYNC_FENCE_CB;
   if (virgl_renderer_init(NULL, (int)flags, &cbs) != 0) {
      fprintf(stderr, "virgl_renderer_init failed\n");
      return 2;
   }

   uint32_t max_ver = 0, max_size = 0;
   virgl_renderer_get_cap_set(CAPSET_DRM, &max_ver, &max_size);
   uint8_t *caps_raw = calloc(1, max_size + 256);
   virgl_renderer_fill_caps(CAPSET_DRM, 0, caps_raw);
   struct virgl_renderer_capset_drm caps;
   memcpy(&caps, caps_raw, sizeof(caps));
   free(caps_raw);
   uint64_t sysmem_limit = caps.u.nouveau.sysmem_limit;
   uint32_t push_max = caps.u.nouveau.exec_push_max;
   printf("probed: chipset=0x%x sysmem_limit=%" PRIu64 " MiB push_max=%u inflight_max=%u\n",
          caps.u.nouveau.chipset, sysmem_limit >> 20, push_max, caps.u.nouveau.exec_inflight_max);

   /* Setup context 1 with shmem res 1, one valid BO (res 2, 4096B GART|MAPPABLE), one NO_SHARE BO (res 3), one tiled BO (res 4), one valid channel */
   struct nouveau_shmem *sh = NULL;
   uint32_t ctx = make_ctx_with_shmem(1, 1, &sh);
   uint32_t seq = 0;
   int32_t ret = 0;

   struct nouveau_ccmd_gem_new_req gn_ok = {
      .size = 4096, .blob_id = 100, .align = 4096,
      .domain = NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_MAPPABLE,
   };
   if (submit_ok(ctx, sh, &seq, &gn_ok, sizeof(gn_ok), NOUVEAU_CCMD_GEM_NEW, 8, &ret) != 0 || ret != 0) {
      fprintf(stderr, "setup valid BO failed ret=%d\n", ret); return 2;
   }
   struct virgl_renderer_resource_create_blob_args ba_ok = {
      .res_handle = 2, .ctx_id = ctx, .blob_mem = VIRGL_RENDERER_BLOB_MEM_HOST3D,
      .blob_flags = VIRGL_RENDERER_BLOB_FLAG_USE_MAPPABLE, .blob_id = 100, .size = 4096,
   };
   if (virgl_renderer_resource_create_blob(&ba_ok) != 0) { fprintf(stderr, "setup blob 2 failed\n"); return 2; }
   virgl_renderer_ctx_attach_resource((int)ctx, 2);

   struct nouveau_ccmd_channel_alloc_req ca_ok = {
      .engines = NOUVEAU_ENGINE_COPY | NOUVEAU_ENGINE_2D | NOUVEAU_ENGINE_3D | NOUVEAU_ENGINE_COMPUTE,
   };
   if (submit_ok(ctx, sh, &seq, &ca_ok, sizeof(ca_ok), NOUVEAU_CCMD_CHANNEL_ALLOC, 16, &ret) != 0 || ret != 0) {
      fprintf(stderr, "setup valid chan failed ret=%d\n", ret); return 2;
   }
   uint32_t valid_chan = ((struct nouveau_ccmd_channel_alloc_rsp *)rsp_at(sh, 0))->chan_id;

   /* Allocate & free a second channel to get a known-freed chan_id */
   if (submit_ok(ctx, sh, &seq, &ca_ok, sizeof(ca_ok), NOUVEAU_CCMD_CHANNEL_ALLOC, 16, &ret) != 0 || ret != 0) {
      fprintf(stderr, "setup chan2 failed\n"); return 2;
   }
   uint32_t freed_chan = ((struct nouveau_ccmd_channel_alloc_rsp *)rsp_at(sh, 0))->chan_id;
   struct nouveau_ccmd_channel_free_req cf_ok = { .chan_id = freed_chan };
   if (submit_ok(ctx, sh, &seq, &cf_ok, sizeof(cf_ok), NOUVEAU_CCMD_CHANNEL_FREE, 8, &ret) != 0 || ret != 0) {
      fprintf(stderr, "setup free chan2 failed\n"); return 2;
   }

   /* ========== GROUP 1: FRAMING (9 cases) ========== */
   {
      uint8_t b[128]; memset(b, 0, sizeof(b));
      expect_rejected_cmd(ctx, sh, &seq, "f01_frame_len_below_16", b, 16, NOUVEAU_CCMD_GETPARAM, 12, 0, 0);
      expect_rejected_cmd(ctx, sh, &seq, "f02_frame_len_not_mult8", b, 24, NOUVEAU_CCMD_GETPARAM, 20, 0, 0);
      expect_rejected_cmd(ctx, sh, &seq, "f03_frame_len_beyond_buf", b, 24, NOUVEAU_CCMD_GETPARAM, 48, 0, 0);
      expect_rejected_cmd(ctx, sh, &seq, "f04_frame_rsp_off_unaligned", b, 24, NOUVEAU_CCMD_GETPARAM, 24, 3, 0);
      expect_rejected_cmd(ctx, sh, &seq, "f05_frame_rsp_off_beyond_shmem", b, 24, NOUVEAU_CCMD_GETPARAM, 24, 0x8000, 0);
      expect_rejected_cmd(ctx, sh, &seq, "f06_frame_cmd_0", b, 24, 0, 24, 0, 0);
      expect_rejected_cmd(ctx, sh, &seq, "f07_frame_cmd_8", b, 24, 8, 24, 0, 0);
      expect_rejected_cmd(ctx, sh, &seq, "f08_frame_cmd_999", b, 24, 999, 24, 0, 0);
      /* trailing bytes in batch: valid 24B req followed by 4 trailing junk bytes */
      struct nouveau_ccmd_getparam_req *gp = (void *)b;
      gp->param = NOUVEAU_GETPARAM_PTIMER_TIME;
      gp->pad = 0;
      expect_rejected_cmd(ctx, sh, &seq, "f09_frame_trailing_4bytes", b, 28, NOUVEAU_CCMD_GETPARAM, 24, 0, 0);
   }

   /* ========== GROUP 2: GETPARAM (19 cases) ========== */
   {
      uint8_t b[64]; memset(b, 0, sizeof(b));
      struct nouveau_ccmd_getparam_req *gp = (void *)b;
      gp->param = NOUVEAU_GETPARAM_PTIMER_TIME;
      expect_rejected_cmd(ctx, sh, &seq, "f10_getparam_short_16", b, 16, NOUVEAU_CCMD_GETPARAM, 16, 0, 0);
      expect_rejected_cmd(ctx, sh, &seq, "f11_getparam_long_32", b, 32, NOUVEAU_CCMD_GETPARAM, 32, 0, 0);
      gp->pad = 1;
      expect_rejected_cmd(ctx, sh, &seq, "f12_getparam_pad_set", b, 24, NOUVEAU_CCMD_GETPARAM, 24, 0, 0);
      gp->pad = 0;

      const uint32_t bad_params[] = {
         3, 4, 5, 8, 9, 11, 12, 13, 15, 16, 17, 18, 19, 20, 21, 0x51554201u
      };
      for (size_t i = 0; i < sizeof(bad_params) / sizeof(bad_params[0]); i++) {
         char nm[64];
         snprintf(nm, sizeof(nm), "f%02zu_getparam_disallowed_%u", 13 + i, bad_params[i]);
         gp->param = bad_params[i];
         expect_rejected_cmd(ctx, sh, &seq, nm, b, 24, NOUVEAU_CCMD_GETPARAM, 24, 0, -EINVAL);
      }
   }

   /* ========== GROUP 3: GEM_NEW (20 cases) ========== */
   {
      uint8_t b[64];
      #define INIT_GN(gn) do { \
         memset(b, 0, sizeof(b)); \
         (gn)->size = 4096; (gn)->blob_id = 200; (gn)->align = 4096; \
         (gn)->domain = NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_NO_SHARE; \
      } while (0)
      struct nouveau_ccmd_gem_new_req *gn = (void *)b;

      INIT_GN(gn); gn->size = 0;
      expect_rejected_cmd(ctx, sh, &seq, "f29_gem_new_size_0", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      INIT_GN(gn); gn->size = 4097;
      expect_rejected_cmd(ctx, sh, &seq, "f30_gem_new_size_4097", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      INIT_GN(gn); gn->size = sysmem_limit + 4096;
      expect_rejected_cmd(ctx, sh, &seq, "f31_gem_new_size_over_limit", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -ENOSPC);
      INIT_GN(gn); gn->size = UINT64_MAX & ~4095ULL;
      expect_rejected_cmd(ctx, sh, &seq, "f32_gem_new_size_u64max_wrap", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -ENOSPC);
      INIT_GN(gn); gn->blob_id = 0;
      expect_rejected_cmd(ctx, sh, &seq, "f33_gem_new_blob_id_0", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      /* blob_id reuse: create blob_id 201 (unused in res), then try 201 again */
      INIT_GN(gn); gn->blob_id = 201;
      submit_ok(ctx, sh, &seq, b, 48, NOUVEAU_CCMD_GEM_NEW, 8, &ret);
      INIT_GN(gn); gn->blob_id = 201;
      expect_rejected_cmd(ctx, sh, &seq, "f34_gem_new_blob_id_reused", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      INIT_GN(gn); gn->blob_id = 202; gn->align = 3;
      expect_rejected_cmd(ctx, sh, &seq, "f35_gem_new_align_3", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      INIT_GN(gn); gn->blob_id = 203; gn->align = 4 * 1024 * 1024;
      expect_rejected_cmd(ctx, sh, &seq, "f36_gem_new_align_4m", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      INIT_GN(gn); gn->blob_id = 204; gn->domain = NOUVEAU_GEM_DOMAIN_VRAM;
      expect_rejected_cmd(ctx, sh, &seq, "f37_gem_new_domain_vram", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      INIT_GN(gn); gn->blob_id = 205; gn->domain = NOUVEAU_GEM_DOMAIN_VRAM | NOUVEAU_GEM_DOMAIN_GART;
      expect_rejected_cmd(ctx, sh, &seq, "f38_gem_new_domain_vram_gart", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      INIT_GN(gn); gn->blob_id = 206; gn->domain = NOUVEAU_GEM_DOMAIN_CPU;
      expect_rejected_cmd(ctx, sh, &seq, "f39_gem_new_domain_cpu", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      INIT_GN(gn); gn->blob_id = 207; gn->domain = NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_COHERENT;
      expect_rejected_cmd(ctx, sh, &seq, "f40_gem_new_domain_coherent", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      INIT_GN(gn); gn->blob_id = 208; gn->domain = NOUVEAU_GEM_DOMAIN_GART | (1u << 6);
      expect_rejected_cmd(ctx, sh, &seq, "f41_gem_new_domain_bit6", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      INIT_GN(gn); gn->blob_id = 209; gn->domain = NOUVEAU_GEM_DOMAIN_MAPPABLE;
      expect_rejected_cmd(ctx, sh, &seq, "f42_gem_new_domain_no_gart", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      INIT_GN(gn); gn->blob_id = 210; gn->tile_flags = (1u << 3);
      expect_rejected_cmd(ctx, sh, &seq, "f43_gem_new_tile_flags_bit3", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      INIT_GN(gn); gn->blob_id = 211; gn->tile_flags = (1u << 16);
      expect_rejected_cmd(ctx, sh, &seq, "f44_gem_new_tile_flags_bit16", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      INIT_GN(gn); gn->blob_id = 212; gn->tile_mode = 0x10000;
      expect_rejected_cmd(ctx, sh, &seq, "f45_gem_new_tile_mode_0x10000", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, -EINVAL);
      INIT_GN(gn); gn->blob_id = 213; gn->pad = 1;
      expect_rejected_cmd(ctx, sh, &seq, "f46_gem_new_pad_set", b, 48, NOUVEAU_CCMD_GEM_NEW, 48, 0, 0);
      INIT_GN(gn); gn->blob_id = 214;
      expect_rejected_cmd(ctx, sh, &seq, "f47_gem_new_short_40", b, 40, NOUVEAU_CCMD_GEM_NEW, 40, 0, 0);
      INIT_GN(gn); gn->blob_id = 215;
      expect_rejected_cmd(ctx, sh, &seq, "f48_gem_new_long_56", b, 56, NOUVEAU_CCMD_GEM_NEW, 56, 0, 0);
      #undef INIT_GN
   }

   /* ========== GROUP 4: GEM_INFO (4 cases) ========== */
   {
      uint8_t b[32]; memset(b, 0, sizeof(b));
      struct nouveau_ccmd_gem_info_req *gi = (void *)b;
      gi->res_id = 99999;
      expect_rejected_cmd(ctx, sh, &seq, "f49_gem_info_unknown_res", b, 24, NOUVEAU_CCMD_GEM_INFO, 24, 0, -ENOENT);
      gi->res_id = 0;
      expect_rejected_cmd(ctx, sh, &seq, "f50_gem_info_res_0", b, 24, NOUVEAU_CCMD_GEM_INFO, 24, 0, -ENOENT);
      gi->res_id = 2; gi->pad = 1;
      expect_rejected_cmd(ctx, sh, &seq, "f51_gem_info_pad_set", b, 24, NOUVEAU_CCMD_GEM_INFO, 24, 0, 0);
      gi->pad = 0;
      expect_rejected_cmd(ctx, sh, &seq, "f52_gem_info_short_16", b, 16, NOUVEAU_CCMD_GEM_INFO, 16, 0, 0);
   }

   /* ========== GROUP 5: VM_BIND (22 cases) ========== */
   {
      uint8_t b[256];
      struct nouveau_ccmd_vm_bind_req *vb = (void *)b;
      #define INIT_VB1() do { \
         memset(b, 0, sizeof(b)); \
         vb->flags = 0; vb->op_count = 1; \
         vb->ops[0].op = DRM_NOUVEAU_VM_BIND_OP_MAP; \
         vb->ops[0].flags = 0; vb->ops[0].res_id = 2; vb->ops[0].pad = 0; \
         vb->ops[0].addr = 0x20000000ULL; vb->ops[0].bo_offset = 0; vb->ops[0].range = 4096; \
      } while (0)

      INIT_VB1(); vb->op_count = 0;
      expect_rejected_cmd(ctx, sh, &seq, "f53_vmb_count_0", b, 24, NOUVEAU_CCMD_VM_BIND, 24, 0, 0);
      INIT_VB1(); vb->op_count = 257;
      expect_rejected_cmd(ctx, sh, &seq, "f54_vmb_count_257", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, 0);
      INIT_VB1(); vb->op_count = 2;
      expect_rejected_cmd(ctx, sh, &seq, "f55_vmb_len_short", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, 0);
      INIT_VB1(); vb->op_count = 1;
      expect_rejected_cmd(ctx, sh, &seq, "f56_vmb_len_long", b, 104, NOUVEAU_CCMD_VM_BIND, 104, 0, 0);
      INIT_VB1(); vb->flags = DRM_NOUVEAU_VM_BIND_RUN_ASYNC;
      expect_rejected_cmd(ctx, sh, &seq, "f57_vmb_flag_run_async", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, 0);
      INIT_VB1(); vb->flags = (1u << 1);
      expect_rejected_cmd(ctx, sh, &seq, "f58_vmb_flag_bit1", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, 0);
      INIT_VB1(); vb->ops[0].op = 2;
      expect_rejected_cmd(ctx, sh, &seq, "f59_vmb_op_2", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, 0);
      INIT_VB1(); vb->ops[0].flags = (1u << 9);
      expect_rejected_cmd(ctx, sh, &seq, "f60_vmb_op_flag_bit9", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, 0);
      INIT_VB1(); vb->ops[0].pad = 1;
      expect_rejected_cmd(ctx, sh, &seq, "f61_vmb_op_pad_set", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, 0);
      INIT_VB1(); vb->ops[0].addr = 0x20000001ULL;
      expect_rejected_cmd(ctx, sh, &seq, "f62_vmb_addr_unaligned", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, -EINVAL);
      INIT_VB1(); vb->ops[0].range = 0;
      expect_rejected_cmd(ctx, sh, &seq, "f63_vmb_range_0", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, -EINVAL);
      INIT_VB1(); vb->ops[0].range = 4097;
      expect_rejected_cmd(ctx, sh, &seq, "f64_vmb_range_unaligned", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, -EINVAL);
      INIT_VB1(); vb->ops[0].addr = UINT64_MAX - 4095ULL; vb->ops[0].range = 8192;
      expect_rejected_cmd(ctx, sh, &seq, "f65_vmb_addr_range_wrap", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, -EINVAL);
      INIT_VB1(); vb->ops[0].addr = VA_USER_END; vb->ops[0].range = 4096;
      expect_rejected_cmd(ctx, sh, &seq, "f66_vmb_addr_kernel_va", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, -EINVAL);
      INIT_VB1(); vb->ops[0].res_id = 88888;
      expect_rejected_cmd(ctx, sh, &seq, "f67_vmb_unknown_res", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, -ENOENT);
      INIT_VB1(); vb->ops[0].bo_offset = 128;
      expect_rejected_cmd(ctx, sh, &seq, "f68_vmb_bo_offset_unaligned", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, -EINVAL);
      INIT_VB1(); vb->ops[0].bo_offset = 4096;
      expect_rejected_cmd(ctx, sh, &seq, "f69_vmb_bo_offset_at_end", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, -EINVAL);
      INIT_VB1(); vb->ops[0].range = 8192;
      expect_rejected_cmd(ctx, sh, &seq, "f70_vmb_range_past_bo", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, -EINVAL);
      INIT_VB1(); vb->ops[0].flags = DRM_NOUVEAU_VM_BIND_SPARSE; vb->ops[0].res_id = 2;
      expect_rejected_cmd(ctx, sh, &seq, "f71_vmb_sparse_with_res", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, -EINVAL);
      INIT_VB1(); vb->ops[0].op = DRM_NOUVEAU_VM_BIND_OP_UNMAP; vb->ops[0].res_id = 0; vb->ops[0].bo_offset = 4096;
      expect_rejected_cmd(ctx, sh, &seq, "f72_vmb_unmap_with_offset", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, -EINVAL);
      /* KP7 through native context: invalid kind 0xff and compressed kind 0x08 on GART */
      INIT_VB1(); vb->ops[0].flags = 0xff;
      expect_rejected_cmd(ctx, sh, &seq, "f73_vmb_kp7_invalid_kind_0xff", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, -EINVAL);
      INIT_VB1(); vb->ops[0].flags = 0x08;
      expect_rejected_cmd(ctx, sh, &seq, "f74_vmb_kp7_compressed_kind_0x08", b, 64, NOUVEAU_CCMD_VM_BIND, 64, 0, -EINVAL);
      #undef INIT_VB1
   }

   /* ========== GROUP 6: CHANNEL_ALLOC (7 cases) ========== */
   {
      uint8_t b[32]; memset(b, 0, sizeof(b));
      struct nouveau_ccmd_channel_alloc_req *ca = (void *)b;
      ca->engines = 0;
      expect_rejected_cmd(ctx, sh, &seq, "f75_chan_alloc_engines_0", b, 24, NOUVEAU_CCMD_CHANNEL_ALLOC, 24, 0, -EINVAL);
      ca->engines = (1u << 6);
      expect_rejected_cmd(ctx, sh, &seq, "f76_chan_alloc_video_bit6", b, 24, NOUVEAU_CCMD_CHANNEL_ALLOC, 24, 0, -EPERM);
      ca->engines = (1u << 5);
      expect_rejected_cmd(ctx, sh, &seq, "f77_chan_alloc_bind_bit5", b, 24, NOUVEAU_CCMD_CHANNEL_ALLOC, 24, 0, -EINVAL);
      ca->engines = (1u << 7);
      expect_rejected_cmd(ctx, sh, &seq, "f78_chan_alloc_bit7", b, 24, NOUVEAU_CCMD_CHANNEL_ALLOC, 24, 0, -EINVAL);
      ca->engines = 0xffffffffu;
      expect_rejected_cmd(ctx, sh, &seq, "f79_chan_alloc_all_bits", b, 24, NOUVEAU_CCMD_CHANNEL_ALLOC, 24, 0, -EPERM);
      ca->engines = NOUVEAU_ENGINE_COPY; ca->pad = 1;
      expect_rejected_cmd(ctx, sh, &seq, "f80_chan_alloc_pad_set", b, 24, NOUVEAU_CCMD_CHANNEL_ALLOC, 24, 0, 0);
      ca->pad = 0;
      expect_rejected_cmd(ctx, sh, &seq, "f81_chan_alloc_short_16", b, 16, NOUVEAU_CCMD_CHANNEL_ALLOC, 16, 0, 0);
   }

   /* ========== GROUP 7: CHANNEL_FREE (4 cases) ========== */
   {
      uint8_t b[32]; memset(b, 0, sizeof(b));
      struct nouveau_ccmd_channel_free_req *cf = (void *)b;
      cf->chan_id = 55;
      expect_rejected_cmd(ctx, sh, &seq, "f82_chan_free_unknown_55", b, 24, NOUVEAU_CCMD_CHANNEL_FREE, 24, 0, -ENOENT);
      cf->chan_id = 999;
      expect_rejected_cmd(ctx, sh, &seq, "f83_chan_free_oob_999", b, 24, NOUVEAU_CCMD_CHANNEL_FREE, 24, 0, -ENOENT);
      cf->chan_id = freed_chan;
      expect_rejected_cmd(ctx, sh, &seq, "f84_chan_free_double_free", b, 24, NOUVEAU_CCMD_CHANNEL_FREE, 24, 0, -ENOENT);
      cf->chan_id = valid_chan; cf->pad = 1;
      expect_rejected_cmd(ctx, sh, &seq, "f85_chan_free_pad_set", b, 24, NOUVEAU_CCMD_CHANNEL_FREE, 24, 0, 0);
   }

   /* ========== GROUP 8: EXEC (15 cases) ========== */
   {
      size_t big_sz = 24 + 1026 * 16;
      uint8_t *b = calloc(1, big_sz);
      struct nouveau_ccmd_exec_req *ex = (void *)b;
      #define INIT_EX1() do { \
         memset(b, 0, 256); \
         ex->chan_id = valid_chan; ex->push_count = 1; \
         ex->push[0].va = 0x20000000ULL; ex->push[0].va_len = 4; ex->push[0].flags = 0; \
      } while (0)

      INIT_EX1(); ex->chan_id = 55;
      expect_rejected_cmd(ctx, sh, &seq, "f86_exec_unknown_chan", b, 40, NOUVEAU_CCMD_EXEC, 40, 0, -ENOENT);
      INIT_EX1(); ex->chan_id = freed_chan;
      expect_rejected_cmd(ctx, sh, &seq, "f87_exec_freed_chan", b, 40, NOUVEAU_CCMD_EXEC, 40, 0, -ENOENT);
      INIT_EX1(); ex->push_count = 1025;
      expect_rejected_cmd(ctx, sh, &seq, "f88_exec_count_1025", b, 40, NOUVEAU_CCMD_EXEC, 40, 0, 0);
      /* push_count > push_max (511) with exact matching length */
      memset(b, 0, 24 + (push_max + 1) * 16);
      ex->chan_id = valid_chan; ex->push_count = push_max + 1;
      for (uint32_t i = 0; i <= push_max; i++) { ex->push[i].va = 0x20000000ULL; ex->push[i].va_len = 4; }
      expect_rejected_cmd(ctx, sh, &seq, "f89_exec_count_over_push_max", b, 24 + (push_max + 1) * 16, NOUVEAU_CCMD_EXEC, 24 + (push_max + 1) * 16, 0, -EINVAL);
      INIT_EX1(); ex->push_count = 2;
      expect_rejected_cmd(ctx, sh, &seq, "f90_exec_len_mismatch_short", b, 40, NOUVEAU_CCMD_EXEC, 40, 0, 0);
      INIT_EX1(); ex->push_count = 1;
      expect_rejected_cmd(ctx, sh, &seq, "f91_exec_len_mismatch_long", b, 56, NOUVEAU_CCMD_EXEC, 56, 0, 0);
      INIT_EX1(); ex->push[0].flags = (1u << 1);
      expect_rejected_cmd(ctx, sh, &seq, "f92_exec_push_flag_bit1", b, 40, NOUVEAU_CCMD_EXEC, 40, 0, 0);
      INIT_EX1(); ex->push[0].flags = 0xffffffffu;
      expect_rejected_cmd(ctx, sh, &seq, "f93_exec_push_flag_all", b, 40, NOUVEAU_CCMD_EXEC, 40, 0, 0);
      INIT_EX1(); ex->push[0].va = 0x20000002ULL;
      expect_rejected_cmd(ctx, sh, &seq, "f94_exec_va_unaligned", b, 40, NOUVEAU_CCMD_EXEC, 40, 0, -EINVAL);
      INIT_EX1(); ex->push[0].va_len = 0;
      expect_rejected_cmd(ctx, sh, &seq, "f95_exec_va_len_0", b, 40, NOUVEAU_CCMD_EXEC, 40, 0, -EINVAL);
      INIT_EX1(); ex->push[0].va_len = 6;
      expect_rejected_cmd(ctx, sh, &seq, "f96_exec_va_len_unaligned", b, 40, NOUVEAU_CCMD_EXEC, 40, 0, -EINVAL);
      INIT_EX1(); ex->push[0].va_len = 0x800000u;
      expect_rejected_cmd(ctx, sh, &seq, "f97_exec_va_len_0x800000", b, 40, NOUVEAU_CCMD_EXEC, 40, 0, -EINVAL);
      INIT_EX1(); ex->push[0].va = UINT64_MAX - 3ULL; ex->push[0].va_len = 8;
      expect_rejected_cmd(ctx, sh, &seq, "f98_exec_va_wrap", b, 40, NOUVEAU_CCMD_EXEC, 40, 0, -EINVAL);
      INIT_EX1(); ex->push[0].va = VA_USER_END; ex->push[0].va_len = 4;
      expect_rejected_cmd(ctx, sh, &seq, "f99_exec_va_kernel_region", b, 40, NOUVEAU_CCMD_EXEC, 40, 0, -EINVAL);
      INIT_EX1(); ex->push_count = 0;
      expect_rejected_cmd(ctx, sh, &seq, "f100_exec_short_16", b, 16, NOUVEAU_CCMD_EXEC, 16, 0, 0);
      #undef INIT_EX1
      free(b);
   }

   /* ========== GROUP 9: BLOBS (11 cases) ========== */
   {
      struct virgl_renderer_resource_create_blob_args ba;
      int r;

      /* Second shared page on ctx 1 */
      memset(&ba, 0, sizeof(ba));
      ba.res_handle = 300; ba.ctx_id = ctx; ba.blob_mem = VIRGL_RENDERER_BLOB_MEM_HOST3D;
      ba.blob_flags = VIRGL_RENDERER_BLOB_FLAG_USE_MAPPABLE; ba.blob_id = 0; ba.size = 16384;
      r = virgl_renderer_resource_create_blob(&ba);
      record("f101_blob_second_shmem", r != 0, "");

      /* Fresh ctx 2 for bad shmem cases */
      virgl_renderer_context_create_with_flags(2, CAPSET_DRM, 4, "fuz2");
      ba.res_handle = 301; ba.ctx_id = 2; ba.blob_flags = VIRGL_RENDERER_BLOB_FLAG_USE_MAPPABLE | VIRGL_RENDERER_BLOB_FLAG_USE_SHAREABLE; ba.size = 16384;
      record("f102_blob_shmem_shareable", virgl_renderer_resource_create_blob(&ba) != 0, "");
      ba.res_handle = 302; ba.blob_flags = VIRGL_RENDERER_BLOB_FLAG_USE_MAPPABLE; ba.size = 69632;
      record("f103_blob_shmem_69632", virgl_renderer_resource_create_blob(&ba) != 0, "");
      ba.res_handle = 303; ba.blob_flags = VIRGL_RENDERER_BLOB_FLAG_USE_MAPPABLE; ba.size = 6000;
      record("f104_blob_shmem_6000_unaligned", virgl_renderer_resource_create_blob(&ba) != 0, "");
      /* Command before shmem exists on ctx 2 */
      struct nouveau_ccmd_getparam_req gp_pre = { .param = NOUVEAU_GETPARAM_PTIMER_TIME };
      gp_pre.hdr.cmd = NOUVEAU_CCMD_GETPARAM; gp_pre.hdr.len = 24; gp_pre.hdr.seqno = 1; gp_pre.hdr.rsp_off = 0;
      record("f105_seq_cmd_before_shmem", virgl_renderer_submit_cmd(&gp_pre, 2, 6) != 0, "");
      virgl_renderer_context_destroy(2);

      /* Unknown blob_id */
      memset(&ba, 0, sizeof(ba));
      ba.res_handle = 304; ba.ctx_id = ctx; ba.blob_mem = VIRGL_RENDERER_BLOB_MEM_HOST3D;
      ba.blob_flags = 0; ba.blob_id = 99999; ba.size = 4096;
      record("f106_blob_unknown_id", virgl_renderer_resource_create_blob(&ba) != 0, "");

      /* Size mismatch */
      struct nouveau_ccmd_gem_new_req gn = {
         .size = 4096, .blob_id = 305, .align = 4096,
         .domain = NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_NO_SHARE,
      };
      submit_ok(ctx, sh, &seq, &gn, sizeof(gn), NOUVEAU_CCMD_GEM_NEW, 8, &ret);
      ba.res_handle = 305; ba.blob_id = 305; ba.blob_flags = 0; ba.size = 8192;
      record("f107_blob_size_mismatch", virgl_renderer_resource_create_blob(&ba) != 0, "");

      /* Mappable on NO_SHARE BO */
      gn.blob_id = 306; gn.domain = NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_NO_SHARE;
      submit_ok(ctx, sh, &seq, &gn, sizeof(gn), NOUVEAU_CCMD_GEM_NEW, 8, &ret);
      ba.res_handle = 306; ba.blob_id = 306; ba.blob_flags = VIRGL_RENDERER_BLOB_FLAG_USE_MAPPABLE; ba.size = 4096;
      record("f108_blob_mappable_on_noshare", virgl_renderer_resource_create_blob(&ba) != 0, "");

      /* Shareable on NO_SHARE BO */
      gn.blob_id = 307; gn.domain = NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_NO_SHARE;
      submit_ok(ctx, sh, &seq, &gn, sizeof(gn), NOUVEAU_CCMD_GEM_NEW, 8, &ret);
      ba.res_handle = 307; ba.blob_id = 307; ba.blob_flags = VIRGL_RENDERER_BLOB_FLAG_USE_SHAREABLE; ba.size = 4096;
      record("f109_blob_shareable_on_noshare", virgl_renderer_resource_create_blob(&ba) != 0, "");

      /* Mappable on tiled BO (N4!) */
      gn.blob_id = 308; gn.domain = NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_MAPPABLE; gn.tile_mode = 1; gn.tile_flags = 0x0600;
      submit_ok(ctx, sh, &seq, &gn, sizeof(gn), NOUVEAU_CCMD_GEM_NEW, 8, &ret);
      ba.res_handle = 308; ba.blob_id = 308; ba.blob_flags = VIRGL_RENDERER_BLOB_FLAG_USE_MAPPABLE; ba.size = 4096;
      record("f110_blob_n4_mappable_on_tiled", virgl_renderer_resource_create_blob(&ba) != 0, "");

      /* Cross-device flag refused */
      gn.blob_id = 309; gn.domain = NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_MAPPABLE; gn.tile_mode = 0; gn.tile_flags = 0;
      submit_ok(ctx, sh, &seq, &gn, sizeof(gn), NOUVEAU_CCMD_GEM_NEW, 8, &ret);
      ba.res_handle = 309; ba.blob_id = 309; ba.blob_flags = VIRGL_RENDERER_BLOB_FLAG_USE_CROSS_DEVICE; ba.size = 4096;
      record("f111_blob_cross_device", virgl_renderer_resource_create_blob(&ba) != 0, "");

      /* Reuse existing res_handle (NF4: res 2 already exists) */
      gn.blob_id = 310; gn.domain = NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_MAPPABLE;
      submit_ok(ctx, sh, &seq, &gn, sizeof(gn), NOUVEAU_CCMD_GEM_NEW, 8, &ret);
      ba.res_handle = 2; ba.blob_id = 310; ba.blob_flags = VIRGL_RENDERER_BLOB_FLAG_USE_MAPPABLE; ba.size = 4096;
      record("f112_blob_nf4_res_id_reuse", virgl_renderer_resource_create_blob(&ba) != 0, "");
   }

   /* ========== GROUP 10: SEQUENCES & RINGS & LIMITS (6 cases) ========== */
   {
      /* Ring 64 and Ring 65535 refused */
      record("f113_ring_64_refused", virgl_renderer_context_create_fence(ctx, 0, 64, 1) != 0, "");
      record("f114_ring_65535_refused", virgl_renderer_context_create_fence(ctx, 0, 65535, 2) != 0, "");

      /* 63rd channel on one context refused with -ENOSPC */
      uint32_t chans[62];
      int nch = 0;
      for (int i = 0; i < 61; i++) {
         struct nouveau_ccmd_channel_alloc_req ca = { .engines = NOUVEAU_ENGINE_COPY };
         if (submit_ok(ctx, sh, &seq, &ca, sizeof(ca), NOUVEAU_CCMD_CHANNEL_ALLOC, 16, &ret) == 0 && ret == 0) {
            chans[nch++] = ((struct nouveau_ccmd_channel_alloc_rsp *)rsp_at(sh, 0))->chan_id;
         }
      }
      struct nouveau_ccmd_channel_alloc_req ca63 = { .engines = NOUVEAU_ENGINE_COPY };
      expect_rejected_cmd(ctx, sh, &seq, "f115_chan_alloc_63rd_enospc", &ca63, sizeof(ca63), NOUVEAU_CCMD_CHANNEL_ALLOC, sizeof(ca63), 0, -ENOSPC);
      for (int i = 0; i < nch; i++) {
         struct nouveau_ccmd_channel_free_req cf = { .chan_id = chans[i] };
         submit_ok(ctx, sh, &seq, &cf, sizeof(cf), NOUVEAU_CCMD_CHANNEL_FREE, 8, &ret);
      }

      /* Bad command in the middle of a batch: valid GETPARAM + invalid cmd 99 -> submit error */
      uint8_t batch[48]; memset(batch, 0, sizeof(batch));
      struct nouveau_ccmd_getparam_req *g1 = (void *)batch;
      g1->hdr.cmd = NOUVEAU_CCMD_GETPARAM; g1->hdr.len = 24; g1->hdr.seqno = ++seq; g1->hdr.rsp_off = 0;
      g1->param = NOUVEAU_GETPARAM_PTIMER_TIME;
      struct nouveau_ccmd_getparam_req *g2 = (void *)(batch + 24);
      g2->hdr.cmd = 99; g2->hdr.len = 24; g2->hdr.seqno = ++seq; g2->hdr.rsp_off = 16;
      rsp_at(sh, 0)->base.len = 16;
      record("f116_batch_bad_cmd_mid_batch", virgl_renderer_submit_cmd(batch, (int)ctx, 12) != 0, "");

      /* Use of resource ID after destroy */
      struct nouveau_ccmd_gem_new_req gnd = {
         .size = 4096, .blob_id = 320, .align = 4096,
         .domain = NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_NO_SHARE,
      };
      submit_ok(ctx, sh, &seq, &gnd, sizeof(gnd), NOUVEAU_CCMD_GEM_NEW, 8, &ret);
      struct virgl_renderer_resource_create_blob_args bad = {
         .res_handle = 320, .ctx_id = ctx, .blob_mem = VIRGL_RENDERER_BLOB_MEM_HOST3D,
         .blob_flags = 0, .blob_id = 320, .size = 4096,
      };
      virgl_renderer_resource_create_blob(&bad);
      virgl_renderer_ctx_attach_resource((int)ctx, 320);
      virgl_renderer_ctx_detach_resource((int)ctx, 320);
      virgl_renderer_resource_unref(320);
      struct nouveau_ccmd_gem_info_req gid = { .res_id = 320 };
      expect_rejected_cmd(ctx, sh, &seq, "f117_use_res_after_destroy", &gid, sizeof(gid), NOUVEAU_CCMD_GEM_INFO, sizeof(gid), 0, -ENOENT);

      /* Post-fuzz liveness check inside the SAME virglrenderer instance: valid GETPARAM + valid EXEC + fence */
      struct nouveau_ccmd_getparam_req gpl = { .param = NOUVEAU_GETPARAM_PTIMER_TIME };
      int sr1 = submit_ok(ctx, sh, &seq, &gpl, sizeof(gpl), NOUVEAU_CCMD_GETPARAM, 16, &ret);
      uint64_t tval = ((struct nouveau_ccmd_getparam_rsp *)rsp_at(sh, 0))->value;
      struct nouveau_ccmd_exec_req exl = { .chan_id = valid_chan, .push_count = 0 };
      int sr2 = submit_ok(ctx, sh, &seq, &exl, sizeof(exl), NOUVEAU_CCMD_EXEC, 8, &ret);
      g_last_fence = 0;
      int rf = virgl_renderer_context_create_fence(ctx, 0, NOUVEAU_RING_CHANNEL(valid_chan), 777);
      for (int i = 0; i < 100 && g_last_fence != 777; i++) {
         virgl_renderer_poll();
         usleep(5000);
      }
      bool alive_ok = (sr1 == 0 && tval > 0 && sr2 == 0 && ret == 0 && rf == 0 && g_last_fence == 777);
      printf("CHECK POST_FUZZ_IN_PROCESS_LIVENESS %s (timer=%" PRIu64 " exec_ret=%d fence=%" PRIu64 ")\n",
             alive_ok ? "PASS" : "FAIL", tval, ret, g_last_fence);
      if (!alive_ok) g_fail++;
   }

   munmap(sh, 16384);
   virgl_renderer_ctx_detach_resource((int)ctx, 2);
   virgl_renderer_resource_unref(2);
   virgl_renderer_ctx_detach_resource((int)ctx, 1);
   virgl_renderer_resource_unref(1);
   virgl_renderer_context_destroy(ctx);
   virgl_renderer_drain(5000000000ULL);
   virgl_renderer_cleanup(NULL);

   printf("FUZZ_SUMMARY total=%d rejected=%d failed=%d\n", g_total, g_pass, g_fail);
   return g_fail == 0 ? 0 : 1;
}
