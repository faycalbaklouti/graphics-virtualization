/*
 * SPDX-License-Identifier: MIT
 *
 * LD_PRELOAD guard at the amdgpu ioctl boundary. It counts the command
 * submissions that reach the kernel, and stops (EPERM, never passed on) every
 * submission or fence wait that names an engine other than graphics, compute
 * or DMA, so that a test of the unpatched native context never feeds a media
 * engine. Everything else goes to the real kernel.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/ioctl.h>

#include "drm.h"
#include "amdgpu_drm.h"

unsigned long boundary_cs_calls;
unsigned long boundary_media_calls;
unsigned long boundary_media_waits;

static bool
media_ip(uint32_t ip_type)
{
   return ip_type != AMDGPU_HW_IP_GFX && ip_type != AMDGPU_HW_IP_COMPUTE &&
          ip_type != AMDGPU_HW_IP_DMA;
}

static int
cs_media_ip(const union drm_amdgpu_cs *cs)
{
   const uint64_t *chunk_ptrs = (const uint64_t *)(uintptr_t)cs->in.chunks;

   for (uint32_t i = 0; i < cs->in.num_chunks; i++) {
      const struct drm_amdgpu_cs_chunk *chunk = (const void *)(uintptr_t)chunk_ptrs[i];

      if (chunk->chunk_id == AMDGPU_CHUNK_ID_IB) {
         const struct drm_amdgpu_cs_chunk_ib *ib = (const void *)(uintptr_t)chunk->chunk_data;
         if (media_ip(ib->ip_type))
            return (int)ib->ip_type;
      } else if (chunk->chunk_id == AMDGPU_CHUNK_ID_DEPENDENCIES) {
         const struct drm_amdgpu_cs_chunk_dep *deps = (const void *)(uintptr_t)chunk->chunk_data;
         for (uint32_t j = 0; j < chunk->length_dw * 4 / sizeof(*deps); j++) {
            if (media_ip(deps[j].ip_type))
               return (int)deps[j].ip_type;
         }
      }
   }
   return -1;
}

int
ioctl(int fd, unsigned long request, ...)
{
   static int (*real_ioctl)(int, unsigned long, ...);
   va_list ap;

   va_start(ap, request);
   void *arg = va_arg(ap, void *);
   va_end(ap);

   if (!real_ioctl)
      real_ioctl = (int (*)(int, unsigned long, ...))dlsym(RTLD_NEXT, "ioctl");

   if (request == DRM_IOCTL_AMDGPU_CS) {
      int ip_type = cs_media_ip(arg);

      boundary_cs_calls++;
      if (ip_type >= 0) {
         boundary_media_calls++;
         fprintf(stderr, "BOUNDARY amdgpu: a submission naming IP type %d reached the kernel "
                         "boundary; stopped there\n", ip_type);
         errno = EPERM;
         return -1;
      }
   } else if (request == DRM_IOCTL_AMDGPU_WAIT_CS) {
      const union drm_amdgpu_wait_cs *wait = arg;

      if (media_ip(wait->in.ip_type)) {
         boundary_media_waits++;
         fprintf(stderr, "BOUNDARY amdgpu: a fence wait on IP type %u reached the kernel "
                         "boundary; stopped there\n", wait->in.ip_type);
         errno = EPERM;
         return -1;
      }
   }

   return real_ioctl(fd, request, arg);
}
