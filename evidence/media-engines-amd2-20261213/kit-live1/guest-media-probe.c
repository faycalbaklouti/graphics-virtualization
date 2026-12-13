/*
 * SPDX-License-Identifier: MIT
 *
 * Runs in an opted-in qube. Opens an amdgpu native context through the
 * guest's virtio-gpu render node, as Mesa's amdgpu virtio backend does, asks
 * the host about the media engines, and sends one command submission with an
 * IB for the VCN decoder. Where that submission stops is visible only on the
 * host: in the GPU server's log (virglrenderer refuses it) or at the ioctl
 * guard that the live request preloads into the server (it reached the kernel
 * boundary). Prints OBS and CHECK lines; the CHECK lines expect the media
 * engines to be hidden.
 */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#include "drm.h"
#include "virtgpu_drm.h"
#include "amdgpu_drm.h"

#define CAPSET_DRM 6
#define SHMEM_SIZE 0x10000
#define CCMD_QUERY_INFO 1
#define CCMD_CS_SUBMIT 4
#define CCMD_CREATE_CTX 7

struct ccmd_hdr {
   uint32_t cmd, len, seqno, rsp_off;
};

static int fd;
static uint8_t *shmem;
static uint32_t rsp_mem_offset, seqno;
static int failed;

static void
check(const char *name, bool ok, const char *detail)
{
   printf("CHECK %s %s%s%s\n", name, ok ? "PASS" : "FAIL", detail ? " " : "", detail ? detail : "");
   failed += !ok;
}

static void
die(const char *what)
{
   printf("SETUP-ERROR %s: %s\n", what, strerror(errno));
   exit(2);
}

/* Sends one request on ring 'ring' and waits for its fence, so that the
 * host has handled the request when this returns.
 */
static int
send(void *req, uint32_t cmd, uint32_t len, uint32_t ring, uint32_t rsp_len)
{
   struct ccmd_hdr *hdr = req;
   hdr->cmd = cmd;
   hdr->len = len;
   hdr->seqno = ++seqno;
   hdr->rsp_off = 0;
   if (rsp_len) {
      memset(shmem + rsp_mem_offset, 0xee, rsp_len);
      *(uint32_t *)(shmem + rsp_mem_offset) = rsp_len;
   }
   struct drm_virtgpu_execbuffer eb = {
      .flags = VIRTGPU_EXECBUF_RING_IDX | VIRTGPU_EXECBUF_FENCE_FD_OUT,
      .size = len,
      .command = (uintptr_t)req,
      .fence_fd = -1,
      .ring_idx = ring,
   };
   if (ioctl(fd, DRM_IOCTL_VIRTGPU_EXECBUFFER, &eb))
      return -errno;
   struct pollfd p = {.fd = eb.fence_fd, .events = POLLIN};
   int r = poll(&p, 1, 5000);
   close(eb.fence_fd);
   return r == 1 ? 0 : -ETIMEDOUT;
}

static int
query(uint32_t query, uint32_t arg, void *out, uint32_t size)
{
   struct {
      struct ccmd_hdr hdr;
      struct drm_amdgpu_info info;
   } req;
   memset(&req, 0, sizeof(req));
   req.info.query = query;
   req.info.return_size = size;
   if (query == AMDGPU_INFO_VIDEO_CAPS)
      req.info.video_cap.type = arg;
   else
      req.info.query_hw_ip.type = arg;
   if (send(&req, CCMD_QUERY_INFO, sizeof(req), 0, 8 + size))
      die("QUERY_INFO");
   memcpy(out, shmem + rsp_mem_offset + 8, size);
   return *(int32_t *)(shmem + rsp_mem_offset + 4);
}

int
main(int argc, char **argv)
{
   const char *node = argc > 1 ? argv[1] : "/dev/dri/renderD128";
   static const char *const names[] = {"gfx", "compute", "dma", "uvd", "vce", "uvd_enc",
                                       "vcn_dec", "vcn_enc", "vcn_jpeg", "vpe"};

   setvbuf(stdout, NULL, _IOLBF, 0);
   fd = open(node, O_RDWR | O_CLOEXEC);
   if (fd < 0)
      die(node);

   struct drm_virtgpu_context_set_param params[] = {
      {VIRTGPU_CONTEXT_PARAM_CAPSET_ID, CAPSET_DRM},
      {VIRTGPU_CONTEXT_PARAM_NUM_RINGS, 64},
   };
   struct drm_virtgpu_context_init init = {
      .num_params = 2,
      .ctx_set_params = (uintptr_t)params,
   };
   if (ioctl(fd, DRM_IOCTL_VIRTGPU_CONTEXT_INIT, &init))
      die("CONTEXT_INIT");

   struct drm_virtgpu_resource_create_blob blob = {
      .blob_mem = VIRTGPU_BLOB_MEM_HOST3D,
      .blob_flags = VIRTGPU_BLOB_FLAG_USE_MAPPABLE,
      .size = SHMEM_SIZE,
   };
   if (ioctl(fd, DRM_IOCTL_VIRTGPU_RESOURCE_CREATE_BLOB, &blob))
      die("RESOURCE_CREATE_BLOB");
   struct drm_virtgpu_map map = {.handle = blob.bo_handle};
   if (ioctl(fd, DRM_IOCTL_VIRTGPU_MAP, &map))
      die("MAP");
   shmem = mmap(NULL, SHMEM_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, fd, map.offset);
   if (shmem == MAP_FAILED)
      die("mmap");
   rsp_mem_offset = ((uint32_t *)shmem)[1];
   printf("OBS shmem rsp_mem_offset=%u\n", rsp_mem_offset);

   bool hidden = true, graphics = true;
   for (uint32_t t = 0; t < AMDGPU_HW_IP_NUM; t++) {
      struct drm_amdgpu_info_hw_ip ip;
      int ret = query(AMDGPU_INFO_HW_IP_INFO, t, &ip, sizeof(ip));
      printf("OBS hw_ip.%s ret=%d available_rings=0x%x\n", names[t], ret, ip.available_rings);
      if (t <= AMDGPU_HW_IP_DMA)
         graphics &= ip.available_rings != 0;
      else
         hidden &= ip.available_rings == 0;
   }
   struct drm_amdgpu_info_video_caps caps;
   unsigned valid = 0;
   int ret = query(AMDGPU_INFO_VIDEO_CAPS, AMDGPU_INFO_VIDEO_CAPS_DECODE, &caps, sizeof(caps));
   for (unsigned c = 0; c < AMDGPU_INFO_VIDEO_CAPS_CODEC_IDX_COUNT; c++)
      valid += caps.codec_info[c].valid != 0;
   printf("OBS video_caps.decode ret=%d valid_codecs=%u\n", ret, valid);
   check("guest-graphics-engines-visible", graphics, NULL);
   check("guest-media-engines-hidden", hidden, NULL);
   check("guest-video-caps-empty", valid == 0, NULL);

   /* A CS with one IB for the VCN decoder, on the ring index of the
    * graphics ring. The IB address is never mapped: the submission must not
    * get past virglrenderer, and the guard stops it at the kernel boundary
    * if it does.
    */
   struct {
      struct ccmd_hdr hdr;
      int32_t priority;
      uint32_t flags;
   } create = {.priority = 0};
   if (send(&create, CCMD_CREATE_CTX, sizeof(create), 0, 16))
      die("CREATE_CTX");
   uint32_t hw_ctx = *(uint32_t *)(shmem + rsp_mem_offset + 8);
   printf("OBS hardware_context ret=%d id=%u\n", *(int32_t *)(shmem + rsp_mem_offset + 4), hw_ctx);

   struct {
      struct ccmd_hdr hdr;
      uint32_t ctx_id, num_chunks, pad, ring_idx;
      struct {
         uint16_t chunk_id, length_dw;
         uint32_t offset;
      } desc;
      struct drm_amdgpu_cs_chunk_ib ib;
   } cs;
   memset(&cs, 0, sizeof(cs));
   cs.ctx_id = hw_ctx;
   cs.num_chunks = 1;
   cs.ring_idx = 1;
   cs.desc.chunk_id = AMDGPU_CHUNK_ID_IB;
   cs.desc.length_dw = sizeof(cs.ib) / 4;
   cs.ib.va_start = 0x400000;
   cs.ib.ib_bytes = 64;
   cs.ib.ip_type = AMDGPU_HW_IP_VCN_DEC;
   ret = send(&cs, CCMD_CS_SUBMIT, sizeof(cs), 1, 0);
   printf("OBS vcn_submission sent=%d; the host's GPU server log says where it stopped\n", ret);

   printf("SUMMARY %s failed=%d\n", failed ? "FAIL" : "PASS", failed);
   return failed ? 1 : 0;
}
