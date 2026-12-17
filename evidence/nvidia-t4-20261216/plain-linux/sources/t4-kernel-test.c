/* SPDX-License-Identifier: MIT */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/sync_file.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/time.h>
#include <unistd.h>
#include <xf86drm.h>

#include "drm.h"
#include "nouveau_drm.h"
#include "virglrenderer.h"
#include "drm_hw.h"
#include "nouveau_proto.h"

#define VA_KERNEL_SIZE (1ULL << 39)
#define VA_USER_END    ((1ULL << 40) - VA_KERNEL_SIZE)

static int g_pass = 0;
static int g_fail = 0;

static void check(bool ok, const char *name, const char *detail)
{
   if (ok) {
      g_pass++;
      printf("CHECK %-42s PASS %s\n", name, detail ? detail : "");
   } else {
      g_fail++;
      printf("CHECK %-42s FAIL %s\n", name, detail ? detail : "");
   }
   fflush(stdout);
}

static int xioctl(int fd, unsigned long req, void *arg)
{
   int r;
   do {
      r = ioctl(fd, req, arg);
   } while (r == -1 && errno == EINTR);
   return r == 0 ? 0 : -errno;
}

static int getparam(int fd, uint64_t param, uint64_t *val)
{
   struct drm_nouveau_getparam gp = { .param = param, .value = 0 };
   int r = xioctl(fd, DRM_IOCTL_NOUVEAU_GETPARAM, &gp);
   if (r == 0)
      *val = gp.value;
   return r;
}

static int open_vm(const char *node)
{
   int fd = open(node, O_RDWR | O_CLOEXEC);
   if (fd < 0)
      return -errno;
   struct drm_nouveau_vm_init vi = {
      .kernel_managed_addr = VA_USER_END,
      .kernel_managed_size = VA_KERNEL_SIZE,
   };
   int r = xioctl(fd, DRM_IOCTL_NOUVEAU_VM_INIT, &vi);
   if (r < 0) {
      close(fd);
      return r;
   }
   return fd;
}

static int create_gart_bo(int fd, uint64_t size, uint32_t domain, uint32_t *handle, uint64_t *map_handle)
{
   struct drm_nouveau_gem_new gn = {
      .info = {
         .size = size,
         .domain = domain,
         .tile_mode = 0,
         .tile_flags = 0,
      },
      .align = 4096,
   };
   int r = xioctl(fd, DRM_IOCTL_NOUVEAU_GEM_NEW, &gn);
   if (r < 0)
      return r;
   *handle = gn.info.handle;
   if (map_handle)
      *map_handle = gn.info.map_handle;
   return 0;
}

static void close_bo(int fd, uint32_t handle)
{
   struct drm_gem_close c = { .handle = handle };
   (void)xioctl(fd, DRM_IOCTL_GEM_CLOSE, &c);
}

static int vm_bind_one(int fd, uint32_t op, uint32_t flags, uint32_t handle, uint64_t addr, uint64_t range)
{
   struct drm_nouveau_vm_bind_op bop = {
      .op = op,
      .flags = flags,
      .handle = handle,
      .addr = addr,
      .bo_offset = 0,
      .range = range,
   };
   struct drm_nouveau_vm_bind vb = {
      .op_count = 1,
      .op_ptr = (uint64_t)(uintptr_t)&bop,
   };
   return xioctl(fd, DRM_IOCTL_NOUVEAU_VM_BIND, &vb);
}

static int exec_empty_and_wait(int fd, uint32_t chan, int *fence_status)
{
   struct drm_syncobj_create sc = { .flags = 0 };
   int r = xioctl(fd, DRM_IOCTL_SYNCOBJ_CREATE, &sc);
   if (r < 0)
      return r;

   struct drm_nouveau_sync sig = {
      .flags = DRM_NOUVEAU_SYNC_SYNCOBJ,
      .handle = sc.handle,
      .timeline_value = 0,
   };
   struct drm_nouveau_exec ex = {
      .channel = chan,
      .push_count = 0,
      .push_ptr = 0,
      .wait_count = 0,
      .sig_count = 1,
      .sig_ptr = (uint64_t)(uintptr_t)&sig,
   };
   r = xioctl(fd, DRM_IOCTL_NOUVEAU_EXEC, &ex);
   if (r < 0) {
      struct drm_syncobj_destroy sd = { .handle = sc.handle };
      (void)xioctl(fd, DRM_IOCTL_SYNCOBJ_DESTROY, &sd);
      return r;
   }

   struct drm_syncobj_handle sh = {
      .handle = sc.handle,
      .flags = DRM_SYNCOBJ_HANDLE_TO_FD_FLAGS_EXPORT_SYNC_FILE,
      .fd = -1,
   };
   r = xioctl(fd, DRM_IOCTL_SYNCOBJ_HANDLE_TO_FD, &sh);
   struct drm_syncobj_destroy sd = { .handle = sc.handle };
   (void)xioctl(fd, DRM_IOCTL_SYNCOBJ_DESTROY, &sd);
   if (r < 0)
      return r;

   struct pollfd pfd = { .fd = sh.fd, .events = POLLIN };
   int pr = poll(&pfd, 1, 5000);
   if (pr <= 0) {
      close(sh.fd);
      return pr == 0 ? -ETIMEDOUT : -errno;
   }

   struct sync_file_info sfi = { 0 };
   r = xioctl(sh.fd, SYNC_IOC_FILE_INFO, &sfi);
   close(sh.fd);
   if (r < 0)
      return r;
   if (fence_status)
      *fence_status = sfi.status;
   return 0;
}

static void test_kernel_direct(const char *node)
{
   char buf[256];
   int fd = open(node, O_RDWR | O_CLOEXEC);
   check(fd >= 0, "k01_open_render_node", node);
   if (fd < 0)
      return;

   drmVersionPtr v = drmGetVersion(fd);
   snprintf(buf, sizeof(buf), "driver=%s %d.%d.%d",
            v ? v->name : "?", v ? v->version_major : -1,
            v ? v->version_minor : -1, v ? v->version_patchlevel : -1);
   check(v && strcmp(v->name, "nouveau") == 0 && v->version_major == 1 && v->version_minor == 4,
         "k02_drm_version_nouveau", buf);
   if (v) drmFreeVersion(v);

   uint64_t vendor = 0, dev = 0, chip = 0, gsp = 0, hard = 0, pmax = 0, tile = 0, t1 = 0, t2 = 0, vram_used = 0;
   int rv = getparam(fd, NOUVEAU_GETPARAM_PCI_VENDOR, &vendor);
   int rd = getparam(fd, NOUVEAU_GETPARAM_PCI_DEVICE, &dev);
   int rc = getparam(fd, NOUVEAU_GETPARAM_CHIPSET_ID, &chip);
   snprintf(buf, sizeof(buf), "vendor=0x%" PRIx64 " dev=0x%" PRIx64 " chipset=0x%" PRIx64, vendor, dev, chip);
   check(rv == 0 && rd == 0 && rc == 0 && vendor == 0x10de && dev == 0x1eb8 && chip == 0x164,
         "k03_getparam_t4_ids", buf);

   int rg = getparam(fd, NOUVEAU_GETPARAM_GSP_RM, &gsp);
   snprintf(buf, sizeof(buf), "r=%d val=%" PRIu64, rg, gsp);
   check(rg == 0 && gsp == 1, "k04_kp5_getparam_gsp_rm", buf);

   int rh = getparam(fd, NOUVEAU_GETPARAM_VIRTGPU_HARDENING, &hard);
   snprintf(buf, sizeof(buf), "r=%d val=0x%" PRIx64 " expect=0x%x", rh, hard, NOUVEAU_VIRTGPU_HARDENING_REVISION);
   check(rh == 0 && hard == NOUVEAU_VIRTGPU_HARDENING_REVISION, "k05_kp6_getparam_hardening", buf);

   uint64_t dummy = 0;
   int ru = getparam(fd, 0x51554299, &dummy);
   snprintf(buf, sizeof(buf), "r=%d (expect -22)", ru);
   check(ru == -EINVAL, "k06_getparam_unknown_einval", buf);

   int rpm = getparam(fd, NOUVEAU_GETPARAM_EXEC_PUSH_MAX, &pmax);
   int rtm = getparam(fd, NOUVEAU_GETPARAM_HAS_VMA_TILEMODE, &tile);
   int rt1 = getparam(fd, NOUVEAU_GETPARAM_PTIMER_TIME, &t1);
   usleep(1000);
   int rt2 = getparam(fd, NOUVEAU_GETPARAM_PTIMER_TIME, &t2);
   int rvu = getparam(fd, NOUVEAU_GETPARAM_VRAM_USED, &vram_used);
   snprintf(buf, sizeof(buf), "push_max=%" PRIu64 " tile=%" PRIu64 " dt=%" PRIu64 "ns vram_used=%" PRIu64,
            pmax, tile, t2 - t1, vram_used);
   check(rpm == 0 && pmax > 0 && rtm == 0 && rt1 == 0 && rt2 == 0 && t2 > t1 && rvu == 0,
         "k07_getparam_timer_and_caps", buf);
   close(fd);

   /* VM_INIT + BO + KP7 kind checks + KP4 sync unmap */
   fd = open_vm(node);
   check(fd >= 0, "k08_vm_init", fd >= 0 ? "ok" : strerror(-fd));
   if (fd < 0)
      return;

   uint32_t h_map = 0, h_noshare = 0;
   uint64_t map_off = 0;
   int r1 = create_gart_bo(fd, 65536, NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_MAPPABLE, &h_map, &map_off);
   struct drm_nouveau_gem_info gi = { .handle = h_map };
   int rgi = (r1 == 0) ? xioctl(fd, DRM_IOCTL_NOUVEAU_GEM_INFO, &gi) : r1;
   bool mmap_ok = false;
   if (r1 == 0 && rgi == 0) {
      uint32_t *p = mmap(NULL, 65536, PROT_READ | PROT_WRITE, MAP_SHARED, fd, (off_t)map_off);
      if (p != MAP_FAILED) {
         p[0] = 0xdeadbeefU;
         p[16383] = 0xcafebabeU;
         mmap_ok = (p[0] == 0xdeadbeefU && p[16383] == 0xcafebabeU);
         munmap(p, 65536);
      }
   }
   int prime_fd = -1;
   int rprime = (r1 == 0) ? drmPrimeHandleToFD(fd, h_map, DRM_CLOEXEC | DRM_RDWR, &prime_fd) : -1;
   if (prime_fd >= 0) close(prime_fd);
   snprintf(buf, sizeof(buf), "new=%d info=%d domain=0x%x size=%" PRIu64 " mmap=%d prime=%d",
            r1, rgi, gi.domain, (uint64_t)gi.size, mmap_ok, rprime);
   check(r1 == 0 && rgi == 0 && (gi.domain & NOUVEAU_GEM_DOMAIN_GART) && !(gi.domain & NOUVEAU_GEM_DOMAIN_VRAM) &&
         gi.size == 65536 && mmap_ok && rprime == 0,
         "k09_gart_mappable_bo_and_prime", buf);

   int rns = create_gart_bo(fd, 4096, NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_NO_SHARE, &h_noshare, NULL);
   int ns_prime_fd = -1;
   int rns_prime = (rns == 0) ? drmPrimeHandleToFD(fd, h_noshare, DRM_CLOEXEC, &ns_prime_fd) : 0;
   int rns_err = (rns_prime < 0) ? -errno : 0;
   if (ns_prime_fd >= 0) close(ns_prime_fd);
   snprintf(buf, sizeof(buf), "new=%d prime_ret=%d err=%d", rns, rns_prime, rns_err);
   check(rns == 0 && rns_prime < 0 && (rns_err == -EINVAL || rns_err == -EPERM), "k10_noshare_prime_refused", buf);

   /* KP7: VM_BIND kind checks on GART buffer */
   uint64_t va_base = 0x10000000ULL;
   int rb0 = vm_bind_one(fd, DRM_NOUVEAU_VM_BIND_OP_MAP, 0x00, h_map, va_base, 65536);
   int ru0 = vm_bind_one(fd, DRM_NOUVEAU_VM_BIND_OP_UNMAP, 0x00, 0, va_base, 65536);
   snprintf(buf, sizeof(buf), "map_k0=%d unmap_k0=%d", rb0, ru0);
   check(rb0 == 0 && ru0 == 0, "k11_vm_bind_kind0_ok", buf);

   int rb6 = vm_bind_one(fd, DRM_NOUVEAU_VM_BIND_OP_MAP, 0x06, h_map, va_base, 65536);
   int ru6 = (rb6 == 0) ? vm_bind_one(fd, DRM_NOUVEAU_VM_BIND_OP_UNMAP, 0x00, 0, va_base, 65536) : 0;
   snprintf(buf, sizeof(buf), "map_k06=%d unmap_k06=%d", rb6, ru6);
   check(rb6 == 0 && ru6 == 0, "k12_vm_bind_uncompressed_k06_ok", buf);

   int rbff = vm_bind_one(fd, DRM_NOUVEAU_VM_BIND_OP_MAP, 0xff, h_map, va_base, 65536);
   snprintf(buf, sizeof(buf), "map_kff=%d (expect -22)", rbff);
   check(rbff == -EINVAL, "k13_kp7_invalid_kind_0xff_refused", buf);

   /* Sweep kinds 0..255 on GART BO to verify compressed kinds (e.g. TU102 0x08/0x09/0xfe) are rejected at ioctl */
   int accepted_kinds = 0, rejected_einval = 0, other_err = 0;
   int first_accepted[16], n_acc = 0;
   int compressed_08 = -999, compressed_fe = -999;
   for (unsigned k = 0; k < 256; k++) {
      int rk = vm_bind_one(fd, DRM_NOUVEAU_VM_BIND_OP_MAP, k, h_map, va_base, 65536);
      if (k == 0x08) compressed_08 = rk;
      if (k == 0xfe) compressed_fe = rk;
      if (rk == 0) {
         accepted_kinds++;
         if (n_acc < 16) first_accepted[n_acc++] = (int)k;
         (void)vm_bind_one(fd, DRM_NOUVEAU_VM_BIND_OP_UNMAP, 0, 0, va_base, 65536);
      } else if (rk == -EINVAL) {
         rejected_einval++;
      } else {
         other_err++;
      }
   }
   snprintf(buf, sizeof(buf), "accepted=%d rejected_einval=%d other=%d k08=%d kfe=%d",
            accepted_kinds, rejected_einval, other_err, compressed_08, compressed_fe);
   check(accepted_kinds >= 2 && accepted_kinds <= 16 && rejected_einval >= 240 && other_err == 0 &&
         compressed_08 == -EINVAL,
         "k14_kp7_kind_sweep_gart_no_compressed", buf);
   printf("  accepted_gart_kinds:");
   for (int i = 0; i < n_acc; i++) printf(" 0x%02x", first_accepted[i]);
   printf("\n");

   close_bo(fd, h_map);
   close_bo(fd, h_noshare);

   /* KP4: 500 rounds of create + bind + close + sync unmap */
   int kp4_fail = 0;
   for (int i = 0; i < 500; i++) {
      uint32_t h = 0;
      if (create_gart_bo(fd, 4096, NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_NO_SHARE, &h, NULL) != 0) {
         kp4_fail++; break;
      }
      if (vm_bind_one(fd, DRM_NOUVEAU_VM_BIND_OP_MAP, 0, h, va_base, 4096) != 0) {
         close_bo(fd, h); kp4_fail++; break;
      }
      close_bo(fd, h);
      if (vm_bind_one(fd, DRM_NOUVEAU_VM_BIND_OP_UNMAP, 0, 0, va_base, 4096) != 0) {
         kp4_fail++; break;
      }
   }
   snprintf(buf, sizeof(buf), "rounds=500 fail=%d", kp4_fail);
   check(kp4_fail == 0, "k15_kp4_sync_unbind_500_rounds", buf);

   /* KP2 & KP3: channels, fences, two clients, reuse, system CPU time */
   int fd_b = open_vm(node);
   check(fd_b >= 0, "k16_second_client_vm_init", fd_b >= 0 ? "ok" : strerror(-fd_b));

   struct rusage ru_start, ru_end;
   getrusage(RUSAGE_SELF, &ru_start);

   struct drm_nouveau_channel_alloc ca_a = { .fb_ctxdma_handle = ~0u, .tt_ctxdma_handle = NOUVEAU_FIFO_ENGINE_GR };
   struct drm_nouveau_channel_alloc ca_ce = { .fb_ctxdma_handle = ~0u, .tt_ctxdma_handle = NOUVEAU_FIFO_ENGINE_CE };
   struct drm_nouveau_channel_alloc ca_b = { .fb_ctxdma_handle = ~0u, .tt_ctxdma_handle = NOUVEAU_FIFO_ENGINE_GR };
   int ra = xioctl(fd, DRM_IOCTL_NOUVEAU_CHANNEL_ALLOC, &ca_a);
   int rce = xioctl(fd, DRM_IOCTL_NOUVEAU_CHANNEL_ALLOC, &ca_ce);
   int rb = (fd_b >= 0) ? xioctl(fd_b, DRM_IOCTL_NOUVEAU_CHANNEL_ALLOC, &ca_b) : -1;
   snprintf(buf, sizeof(buf), "gr_a=%d(ch=%u) ce_a=%d(ch=%u) gr_b=%d(ch=%u)",
            ra, ca_a.channel, rce, ca_ce.channel, rb, ca_b.channel);
   check(ra == 0 && rce == 0 && rb == 0, "k17_channel_alloc_gr_ce_two_clients", buf);

   int exec_errs = 0, bad_status = 0;
   for (int i = 0; i < 16; i++) {
      int st = 0;
      if (exec_empty_and_wait(fd, ca_a.channel, &st) != 0) exec_errs++; else if (st != 1) bad_status++;
      if (exec_empty_and_wait(fd, ca_ce.channel, &st) != 0) exec_errs++; else if (st != 1) bad_status++;
      if (exec_empty_and_wait(fd_b, ca_b.channel, &st) != 0) exec_errs++; else if (st != 1) bad_status++;
   }
   snprintf(buf, sizeof(buf), "jobs=48 exec_errs=%d bad_status=%d", exec_errs, bad_status);
   check(exec_errs == 0 && bad_status == 0, "k18_exec_syncobj_fences_48_jobs", buf);

   /* Channel free & reuse test (KP2 carried sequence) */
   struct drm_nouveau_channel_free cf_a = { .channel = ca_a.channel };
   struct drm_nouveau_channel_free cf_ce = { .channel = ca_ce.channel };
   struct drm_nouveau_channel_free cf_b = { .channel = ca_b.channel };
   int rfa = xioctl(fd, DRM_IOCTL_NOUVEAU_CHANNEL_FREE, &cf_a);
   int rfce = xioctl(fd, DRM_IOCTL_NOUVEAU_CHANNEL_FREE, &cf_ce);
   int rfb = xioctl(fd_b, DRM_IOCTL_NOUVEAU_CHANNEL_FREE, &cf_b);

   int reuse_errs = 0;
   for (int i = 0; i < 16; i++) {
      struct drm_nouveau_channel_alloc ca2 = { .fb_ctxdma_handle = ~0u, .tt_ctxdma_handle = NOUVEAU_FIFO_ENGINE_GR };
      int st = 0;
      if (xioctl(fd, DRM_IOCTL_NOUVEAU_CHANNEL_ALLOC, &ca2) != 0) { reuse_errs++; break; }
      if (exec_empty_and_wait(fd, ca2.channel, &st) != 0 || st != 1) reuse_errs++;
      struct drm_nouveau_channel_free cf2 = { .channel = ca2.channel };
      if (xioctl(fd, DRM_IOCTL_NOUVEAU_CHANNEL_FREE, &cf2) != 0) reuse_errs++;
   }
   getrusage(RUSAGE_SELF, &ru_end);
   double sys_s = (ru_end.ru_stime.tv_sec - ru_start.ru_stime.tv_sec) +
                  (ru_end.ru_stime.tv_usec - ru_start.ru_stime.tv_usec) / 1e6;
   snprintf(buf, sizeof(buf), "free=%d,%d,%d reuse_errs=%d sys_cpu=%.4fs", rfa, rfce, rfb, reuse_errs, sys_s);
   check(rfa == 0 && rfce == 0 && rfb == 0 && reuse_errs == 0 && sys_s < 0.5,
         "k19_kp2_kp3_channel_reuse_and_teardown", buf);

   close(fd_b);
   close(fd);
}

/* Direct shipped libvirglrenderer.so.1.11.0 native-context probe + VRAM/video refusal */
static const char *g_render_node = "/dev/dri/renderD128";
static uint64_t g_last_fence = 0;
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

static struct nouveau_ccmd_rsp *rsp_ptr(struct nouveau_shmem *shmem, uint32_t rsp_off)
{
   return (struct nouveau_ccmd_rsp *)((uint8_t *)shmem + shmem->base.rsp_mem_offset + rsp_off);
}

static int submit_ccmd(uint32_t ctx_id, struct nouveau_shmem *shmem, void *req, uint32_t len, uint32_t cmd, uint32_t *seq_io, uint32_t rsp_off, uint32_t rsp_len)
{
   struct vdrm_ccmd_req *hdr = (struct vdrm_ccmd_req *)req;
   hdr->cmd = cmd;
   hdr->len = len;
   hdr->seqno = ++(*seq_io);
   hdr->rsp_off = rsp_off;
   struct nouveau_ccmd_rsp *rsp = rsp_ptr(shmem, rsp_off);
   memset(rsp, 0, rsp_len);
   rsp->base.len = rsp_len;
   rsp->ret = -EIO;
   return virgl_renderer_submit_cmd(req, (int)ctx_id, (int)(len / 4));
}

static void test_shipped_virglrenderer(const char *node)
{
   char buf[256];
   g_render_node = node;
   struct virgl_renderer_callbacks cbs = {
      .version = 3,
      .write_fence = cb_write_fence,
      .get_drm_fd = cb_get_drm_fd,
      .write_context_fence = cb_write_ctx_fence,
   };
   uint32_t flags = VIRGL_RENDERER_DRM | VIRGL_RENDERER_NO_VIRGL |
                    VIRGL_RENDERER_USE_EXTERNAL_BLOB | VIRGL_RENDERER_ASYNC_FENCE_CB;
   int r = virgl_renderer_init(NULL, (int)flags, &cbs);
   snprintf(buf, sizeof(buf), "r=%d", r);
   check(r == 0, "vr01_shipped_virglrenderer_init", buf);
   if (r != 0)
      return;

   uint32_t max_ver = 0, max_size = 0;
   virgl_renderer_get_cap_set(6u /* VIRTGPU_CAPSET_DRM */, &max_ver, &max_size);
   printf("  capset_drm: max_ver=%u max_size=%u sizeof_drm=%zu\n",
          max_ver, max_size, sizeof(struct virgl_renderer_capset_drm));
   size_t cap_alloc = max_size > sizeof(struct virgl_renderer_capset_drm) ? max_size : sizeof(struct virgl_renderer_capset_drm);
   uint8_t *caps_raw = calloc(1, cap_alloc + 256);
   virgl_renderer_fill_caps(6u /* VIRTGPU_CAPSET_DRM */, 0, caps_raw);
   struct virgl_renderer_capset_drm caps;
   memcpy(&caps, caps_raw, sizeof(caps));
   free(caps_raw);
   snprintf(buf, sizeof(buf), "ctx_type=%u wire=%u chip=0x%x ven=0x%x dev=0x%x has_vram=%u sysmem=%" PRIu64 "MiB cls=0x%x/0x%x/0x%x/0x%x",
            caps.context_type, caps.wire_format_version, caps.u.nouveau.chipset,
            caps.u.nouveau.pci_vendor_id, caps.u.nouveau.pci_device_id,
            caps.u.nouveau.has_vram, caps.u.nouveau.sysmem_limit >> 20,
            caps.u.nouveau.cls_copy, caps.u.nouveau.cls_eng2d,
            caps.u.nouveau.cls_eng3d, caps.u.nouveau.cls_compute);
   check(caps.context_type == VIRTGPU_DRM_CONTEXT_NOUVEAU &&
         caps.wire_format_version == 1 &&
         caps.u.nouveau.chipset == 0x164 &&
         caps.u.nouveau.pci_vendor_id == 0x10de &&
         caps.u.nouveau.pci_device_id == 0x1eb8 &&
         caps.u.nouveau.has_vram == (uint32_t)VIRTGPU_CAP_BOOL_FALSE &&
         caps.u.nouveau.cls_copy != 0 && caps.u.nouveau.cls_eng3d != 0 &&
         caps.u.nouveau.cls_compute != 0,
         "vr02_capset_nouveau_t4_no_vram", buf);

   uint32_t ctx_id = 1;
   r = virgl_renderer_context_create_with_flags(ctx_id, 6u /* VIRTGPU_CAPSET_DRM */, 4, "test");
   check(r == 0, "vr03_context_create", r == 0 ? "ok" : strerror(-r));
   if (r != 0) {
      virgl_renderer_cleanup(NULL);
      return;
   }

   /* Create shared page blob 0 */
   struct virgl_renderer_resource_create_blob_args shmem_args = {
      .res_handle = 1,
      .ctx_id = ctx_id,
      .blob_mem = VIRGL_RENDERER_BLOB_MEM_HOST3D,
      .blob_flags = VIRGL_RENDERER_BLOB_FLAG_USE_MAPPABLE,
      .blob_id = 0,
      .size = 16384,
   };
   r = virgl_renderer_resource_create_blob(&shmem_args);
   uint32_t fd_type = 0;
   int shmem_fd = -1;
   int rex = (r == 0) ? virgl_renderer_resource_export_blob(1, &fd_type, &shmem_fd) : r;
   struct nouveau_shmem *shmem = NULL;
   if (r == 0 && rex == 0 && shmem_fd >= 0)
      shmem = mmap(NULL, 16384, PROT_READ | PROT_WRITE, MAP_SHARED, shmem_fd, 0);
   if (shmem_fd >= 0) close(shmem_fd);
   check(r == 0 && rex == 0 && shmem && shmem != MAP_FAILED, "vr04_shmem_blob0_mapped", "");
   if (!shmem || shmem == MAP_FAILED) {
      virgl_renderer_context_destroy(ctx_id);
      virgl_renderer_cleanup(NULL);
      return;
   }

   uint32_t seq = 0;
   const uint32_t rsp_off = 0;

   /* N3: VRAM domain refused */
   struct nouveau_ccmd_gem_new_req gn_vram = {
      .size = 4096, .blob_id = 10, .align = 4096,
      .domain = NOUVEAU_GEM_DOMAIN_VRAM,
   };
   r = submit_ccmd(ctx_id, shmem, &gn_vram, sizeof(gn_vram), NOUVEAU_CCMD_GEM_NEW, &seq, rsp_off, sizeof(struct nouveau_ccmd_rsp));
   int32_t ret_vram = rsp_ptr(shmem, rsp_off)->ret;
   snprintf(buf, sizeof(buf), "submit=%d rsp.ret=%d (expect -22)", r, ret_vram);
   check(r == 0 && ret_vram == -EINVAL, "vr05_n3_vram_domain_refused", buf);

   /* N3: VRAM | GART refused */
   struct nouveau_ccmd_gem_new_req gn_vg = {
      .size = 4096, .blob_id = 11, .align = 4096,
      .domain = NOUVEAU_GEM_DOMAIN_VRAM | NOUVEAU_GEM_DOMAIN_GART,
   };
   r = submit_ccmd(ctx_id, shmem, &gn_vg, sizeof(gn_vg), NOUVEAU_CCMD_GEM_NEW, &seq, rsp_off, sizeof(struct nouveau_ccmd_rsp));
   int32_t ret_vg = rsp_ptr(shmem, rsp_off)->ret;
   snprintf(buf, sizeof(buf), "submit=%d rsp.ret=%d (expect -22)", r, ret_vg);
   check(r == 0 && ret_vg == -EINVAL, "vr06_n3_vram_plus_gart_refused", buf);

   /* N4: GART | MAPPABLE succeeds, map_info == CACHED */
   struct nouveau_ccmd_gem_new_req gn_gart = {
      .size = 4096, .blob_id = 12, .align = 4096,
      .domain = NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_MAPPABLE,
   };
   r = submit_ccmd(ctx_id, shmem, &gn_gart, sizeof(gn_gart), NOUVEAU_CCMD_GEM_NEW, &seq, rsp_off, sizeof(struct nouveau_ccmd_rsp));
   int32_t ret_gart = rsp_ptr(shmem, rsp_off)->ret;
   struct virgl_renderer_resource_create_blob_args bo_args = {
      .res_handle = 2,
      .ctx_id = ctx_id,
      .blob_mem = VIRGL_RENDERER_BLOB_MEM_HOST3D,
      .blob_flags = VIRGL_RENDERER_BLOB_FLAG_USE_MAPPABLE,
      .blob_id = 12,
      .size = 4096,
   };
   int rbo = (ret_gart == 0) ? virgl_renderer_resource_create_blob(&bo_args) : -1;
   uint32_t map_info = 0;
   int rmi = (rbo == 0) ? virgl_renderer_resource_get_map_info(2, &map_info) : -1;
   snprintf(buf, sizeof(buf), "rsp.ret=%d blob=%d map_info=%u (expect 1=CACHED)", ret_gart, rbo, map_info);
   check(r == 0 && ret_gart == 0 && rbo == 0 && rmi == 0 && map_info == VIRGL_RENDERER_MAP_CACHE_CACHED,
         "vr07_n4_gart_mappable_cached", buf);

   /* N5: Video decode engine bit (1<<6) refused with -EPERM */
   struct nouveau_ccmd_channel_alloc_req ca_vid = { .engines = (1u << 6) };
   r = submit_ccmd(ctx_id, shmem, &ca_vid, sizeof(ca_vid), NOUVEAU_CCMD_CHANNEL_ALLOC, &seq, rsp_off, sizeof(struct nouveau_ccmd_channel_alloc_rsp));
   int32_t ret_vid = rsp_ptr(shmem, rsp_off)->ret;
   snprintf(buf, sizeof(buf), "submit=%d rsp.ret=%d (expect -1=EPERM)", r, ret_vid);
   check(r == 0 && ret_vid == -EPERM, "vr08_n5_video_engine_refused_eperm", buf);

   /* Valid CHANNEL_ALLOC + EXEC + fence + CHANNEL_FREE */
   struct nouveau_ccmd_channel_alloc_req ca_ok = {
      .engines = NOUVEAU_ENGINE_COPY | NOUVEAU_ENGINE_2D | NOUVEAU_ENGINE_3D | NOUVEAU_ENGINE_COMPUTE,
   };
   r = submit_ccmd(ctx_id, shmem, &ca_ok, sizeof(ca_ok), NOUVEAU_CCMD_CHANNEL_ALLOC, &seq, rsp_off, sizeof(struct nouveau_ccmd_channel_alloc_rsp));
   struct nouveau_ccmd_channel_alloc_rsp ca_rsp = *(struct nouveau_ccmd_channel_alloc_rsp *)rsp_ptr(shmem, rsp_off);
   snprintf(buf, sizeof(buf), "ret=%d chan_id=%u ring=%u", ca_rsp.hdr.ret, ca_rsp.chan_id, ca_rsp.ring_idx);
   check(r == 0 && ca_rsp.hdr.ret == 0 && ca_rsp.ring_idx == NOUVEAU_RING_CHANNEL(ca_rsp.chan_id),
         "vr09_channel_alloc_ok", buf);

   if (ca_rsp.hdr.ret == 0) {
      struct nouveau_ccmd_exec_req ex = { .chan_id = ca_rsp.chan_id, .push_count = 0 };
      r = submit_ccmd(ctx_id, shmem, &ex, sizeof(ex), NOUVEAU_CCMD_EXEC, &seq, rsp_off, sizeof(struct nouveau_ccmd_rsp));
      int32_t ret_ex = rsp_ptr(shmem, rsp_off)->ret;
      g_last_fence = 0;
      int rf = virgl_renderer_context_create_fence(ctx_id, 0, ca_rsp.ring_idx, 42);
      for (int i = 0; i < 100 && g_last_fence != 42; i++) {
         virgl_renderer_poll();
         usleep(5000);
      }
      snprintf(buf, sizeof(buf), "exec_ret=%d create_fence=%d signaled=%" PRIu64, ret_ex, rf, g_last_fence);
      check(r == 0 && ret_ex == 0 && rf == 0 && g_last_fence == 42, "vr10_exec_and_ring_fence_signaled", buf);

      struct nouveau_ccmd_channel_free_req cf = { .chan_id = ca_rsp.chan_id };
      r = submit_ccmd(ctx_id, shmem, &cf, sizeof(cf), NOUVEAU_CCMD_CHANNEL_FREE, &seq, rsp_off, sizeof(struct nouveau_ccmd_rsp));
      int32_t ret_cf = rsp_ptr(shmem, rsp_off)->ret;
      snprintf(buf, sizeof(buf), "ret=%d", ret_cf);
      check(r == 0 && ret_cf == 0, "vr11_channel_free_ok", buf);
   }

   munmap(shmem, 16384);
   if (rbo == 0) {
      virgl_renderer_ctx_detach_resource((int)ctx_id, 2);
      virgl_renderer_resource_unref(2);
   }
   virgl_renderer_ctx_detach_resource((int)ctx_id, 1);
   virgl_renderer_resource_unref(1);
   virgl_renderer_context_destroy(ctx_id);
   virgl_renderer_drain(5000000000ULL);
   virgl_renderer_cleanup(NULL);
}

int main(void)
{
   printf("=== Plain Linux on AWS g4dn.xlarge, T4 Turing, no Xen ===\n");
   printf("=== Patched nouveau kernel + shipped libvirglrenderer.so.1.11.0 verification ===\n");
   test_kernel_direct("/dev/dri/renderD128");
   test_shipped_virglrenderer("/dev/dri/renderD128");
   printf("SUMMARY pass=%d fail=%d\n", g_pass, g_fail);
   return g_fail == 0 ? 0 : 1;
}
