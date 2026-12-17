/* SPDX-License-Identifier: MIT */
#define _GNU_SOURCE
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <vulkan/vulkan.h>

static void die(const char *msg, VkResult r)
{
   fprintf(stderr, "vk-nvk-probe: FAIL: %s (VkResult=%d)\n", msg, (int)r);
   exit(EXIT_FAILURE);
}

int main(void)
{
   VkApplicationInfo app = {
      .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
      .pApplicationName = "vk-nvk-probe",
      .apiVersion = VK_API_VERSION_1_3,
   };
   VkInstanceCreateInfo ici = {
      .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
      .pApplicationInfo = &app,
   };
   VkInstance inst = VK_NULL_HANDLE;
   VkResult r = vkCreateInstance(&ici, NULL, &inst);
   if (r != VK_SUCCESS) die("vkCreateInstance", r);

   uint32_t count = 0;
   r = vkEnumeratePhysicalDevices(inst, &count, NULL);
   if (r != VK_SUCCESS || count == 0) die("vkEnumeratePhysicalDevices count", r);
   VkPhysicalDevice *devs = calloc(count, sizeof(*devs));
   r = vkEnumeratePhysicalDevices(inst, &count, devs);
   if (r != VK_SUCCESS) die("vkEnumeratePhysicalDevices list", r);

   printf("PHYSICAL_DEVICE_COUNT=%u\n", count);
   VkPhysicalDevice chosen = VK_NULL_HANDLE;
   for (uint32_t i = 0; i < count; i++) {
      VkPhysicalDeviceDriverProperties dprop = {
         .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES,
      };
      VkPhysicalDeviceProperties2 p2 = {
         .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2,
         .pNext = &dprop,
      };
      vkGetPhysicalDeviceProperties2(devs[i], &p2);
      printf("DEV[%u]: name='%s' vendor=0x%04x device=0x%04x driverID=%u driverName='%s' driverInfo='%s'\n",
             i, p2.properties.deviceName, p2.properties.vendorID, p2.properties.deviceID,
             (unsigned)dprop.driverID, dprop.driverName, dprop.driverInfo);
      if (dprop.driverID == VK_DRIVER_ID_MESA_NVK && p2.properties.vendorID == 0x10de) {
         chosen = devs[i];
      }
   }
   if (chosen == VK_NULL_HANDLE)
      die("No VK_DRIVER_ID_MESA_NVK (27) vendor 0x10de device found", VK_ERROR_INITIALIZATION_FAILED);

   /* Check memory heaps & types (N3/N4: GART-only, no VRAM heap) */
   VkPhysicalDeviceMemoryProperties mp;
   vkGetPhysicalDeviceMemoryProperties(chosen, &mp);
   printf("MEMORY_HEAPS=%u MEMORY_TYPES=%u\n", mp.memoryHeapCount, mp.memoryTypeCount);
   for (uint32_t i = 0; i < mp.memoryHeapCount; i++) {
      printf("  HEAP[%u]: size=%" PRIu64 " MiB flags=0x%x\n",
             i, (uint64_t)(mp.memoryHeaps[i].size >> 20), (unsigned)mp.memoryHeaps[i].flags);
   }
   int host_vis_type = -1;
   int dev_only_type = -1;
   for (uint32_t i = 0; i < mp.memoryTypeCount; i++) {
      VkMemoryPropertyFlags f = mp.memoryTypes[i].propertyFlags;
      printf("  TYPE[%u]: heap=%u flags=0x%x (DEV_LOCAL=%d HOST_VIS=%d HOST_COH=%d HOST_CACHED=%d)\n",
             i, mp.memoryTypes[i].heapIndex, (unsigned)f,
             !!(f & VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT),
             !!(f & VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT),
             !!(f & VK_MEMORY_PROPERTY_HOST_COHERENT_BIT),
             !!(f & VK_MEMORY_PROPERTY_HOST_CACHED_BIT));
      if ((f & VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT) && host_vis_type < 0)
         host_vis_type = (int)i;
      if ((f & VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT) && !(f & VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT) && dev_only_type < 0)
         dev_only_type = (int)i;
   }
   bool gart_only_ok = (mp.memoryHeapCount == 1) && (mp.memoryHeaps[0].size <= (2ULL << 30)) &&
                       (mp.memoryTypeCount == 2) && (dev_only_type == 0) && (host_vis_type == 1);
   printf("CHECK GART_ONLY_HEAPS %s (heaps=%u heap0_MiB=%" PRIu64 " types=%u dev_only=%d host_vis=%d)\n",
          gart_only_ok ? "PASS" : "FAIL",
          mp.memoryHeapCount, (uint64_t)(mp.memoryHeaps[0].size >> 20),
          mp.memoryTypeCount, dev_only_type, host_vis_type);

   /* Check queue families (N5: NO video decode/encode queues) */
   uint32_t qf_count = 0;
   vkGetPhysicalDeviceQueueFamilyProperties(chosen, &qf_count, NULL);
   VkQueueFamilyProperties *qfs = calloc(qf_count, sizeof(*qfs));
   vkGetPhysicalDeviceQueueFamilyProperties(chosen, &qf_count, qfs);
   int gfx_qf = -1;
   int video_qfs = 0;
   for (uint32_t i = 0; i < qf_count; i++) {
      printf("  QF[%u]: count=%u flags=0x%x (GFX=%d COMP=%d XFER=%d VID_DEC=%d VID_ENC=%d)\n",
             i, qfs[i].queueCount, (unsigned)qfs[i].queueFlags,
             !!(qfs[i].queueFlags & VK_QUEUE_GRAPHICS_BIT),
             !!(qfs[i].queueFlags & VK_QUEUE_COMPUTE_BIT),
             !!(qfs[i].queueFlags & VK_QUEUE_TRANSFER_BIT),
             !!(qfs[i].queueFlags & 0x20u),
             !!(qfs[i].queueFlags & 0x40u));
      if ((qfs[i].queueFlags & VK_QUEUE_GRAPHICS_BIT) && gfx_qf < 0)
         gfx_qf = (int)i;
      if (qfs[i].queueFlags & (0x20u | 0x40u))
         video_qfs++;
   }
   printf("CHECK NO_VIDEO_QUEUES %s (video_qfs=%d)\n", video_qfs == 0 ? "PASS" : "FAIL", video_qfs);
   if (!gart_only_ok || video_qfs != 0 || gfx_qf < 0 || host_vis_type < 0 || dev_only_type < 0)
      die("Heap/queue invariants failed", VK_ERROR_FEATURE_NOT_PRESENT);

   /* Create VkDevice and run 3 GPU copy/clear submissions exercising both memory types (unmappable + host-visible GART) */
   float prio = 1.0f;
   VkDeviceQueueCreateInfo qci = {
      .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
      .queueFamilyIndex = (uint32_t)gfx_qf,
      .queueCount = 1,
      .pQueuePriorities = &prio,
   };
   VkDeviceCreateInfo dci = {
      .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
      .queueCreateInfoCount = 1,
      .pQueueCreateInfos = &qci,
   };
   VkDevice dev = VK_NULL_HANDLE;
   r = vkCreateDevice(chosen, &dci, NULL, &dev);
   if (r != VK_SUCCESS) die("vkCreateDevice", r);

   VkQueue queue = VK_NULL_HANDLE;
   vkGetDeviceQueue(dev, (uint32_t)gfx_qf, 0, &queue);

   const VkDeviceSize sz = 256 * 128 * 4;
   VkBufferCreateInfo bci = {
      .sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
      .size = sz,
      .usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT,
      .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
   };
   VkBuffer buf_src, buf_mid, buf_dst;
   if ((r = vkCreateBuffer(dev, &bci, NULL, &buf_src)) != VK_SUCCESS) die("create src", r);
   if ((r = vkCreateBuffer(dev, &bci, NULL, &buf_mid)) != VK_SUCCESS) die("create mid", r);
   if ((r = vkCreateBuffer(dev, &bci, NULL, &buf_dst)) != VK_SUCCESS) die("create dst", r);

   VkMemoryRequirements mr;
   vkGetBufferMemoryRequirements(dev, buf_src, &mr);

   VkMemoryAllocateInfo mai_hv = {
      .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
      .allocationSize = mr.size,
      .memoryTypeIndex = (uint32_t)host_vis_type,
   };
   VkMemoryAllocateInfo mai_dev = {
      .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
      .allocationSize = mr.size,
      .memoryTypeIndex = (uint32_t)dev_only_type,
   };
   VkDeviceMemory mem_src, mem_mid, mem_dst;
   if ((r = vkAllocateMemory(dev, &mai_hv, NULL, &mem_src)) != VK_SUCCESS) die("alloc src", r);
   if ((r = vkAllocateMemory(dev, &mai_dev, NULL, &mem_mid)) != VK_SUCCESS) die("alloc mid (type 0 unmappable)", r);
   if ((r = vkAllocateMemory(dev, &mai_hv, NULL, &mem_dst)) != VK_SUCCESS) die("alloc dst", r);

   if ((r = vkBindBufferMemory(dev, buf_src, mem_src, 0)) != VK_SUCCESS) die("bind src", r);
   if ((r = vkBindBufferMemory(dev, buf_mid, mem_mid, 0)) != VK_SUCCESS) die("bind mid", r);
   if ((r = vkBindBufferMemory(dev, buf_dst, mem_dst, 0)) != VK_SUCCESS) die("bind dst", r);

   uint32_t *psrc = NULL, *pdst = NULL;
   if ((r = vkMapMemory(dev, mem_src, 0, sz, 0, (void **)&psrc)) != VK_SUCCESS) die("map src", r);
   if ((r = vkMapMemory(dev, mem_dst, 0, sz, 0, (void **)&pdst)) != VK_SUCCESS) die("map dst", r);

   for (uint32_t i = 0; i < sz / 4; i++) {
      psrc[i] = 0xA5000000u ^ (i * 0x010101u);
      pdst[i] = 0u;
   }

   VkCommandPoolCreateInfo cpci = {
      .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
      .queueFamilyIndex = (uint32_t)gfx_qf,
      .flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,
   };
   VkCommandPool pool = VK_NULL_HANDLE;
   if ((r = vkCreateCommandPool(dev, &cpci, NULL, &pool)) != VK_SUCCESS) die("create pool", r);

   VkCommandBufferAllocateInfo cbai = {
      .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
      .commandPool = pool,
      .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
      .commandBufferCount = 1,
   };
   VkCommandBuffer cb = VK_NULL_HANDLE;
   if ((r = vkAllocateCommandBuffers(dev, &cbai, &cb)) != VK_SUCCESS) die("alloc cb", r);

   /* Submission 1: GPU copy host-visible src -> unmappable type-0 mid */
   VkCommandBufferBeginInfo bi = { .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO };
   vkBeginCommandBuffer(cb, &bi);
   VkBufferCopy reg = { .srcOffset = 0, .dstOffset = 0, .size = sz };
   vkCmdCopyBuffer(cb, buf_src, buf_mid, 1, &reg);
   vkEndCommandBuffer(cb);
   VkSubmitInfo si = { .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount = 1, .pCommandBuffers = &cb };
   if ((r = vkQueueSubmit(queue, 1, &si, VK_NULL_HANDLE)) != VK_SUCCESS) die("submit 1", r);
   if ((r = vkQueueWaitIdle(queue)) != VK_SUCCESS) die("wait 1", r);

   /* Submission 2: GPU copy unmappable type-0 mid -> host-visible dst */
   vkResetCommandBuffer(cb, 0);
   vkBeginCommandBuffer(cb, &bi);
   vkCmdCopyBuffer(cb, buf_mid, buf_dst, 1, &reg);
   vkEndCommandBuffer(cb);
   if ((r = vkQueueSubmit(queue, 1, &si, VK_NULL_HANDLE)) != VK_SUCCESS) die("submit 2", r);
   if ((r = vkQueueWaitIdle(queue)) != VK_SUCCESS) die("wait 2", r);

   int wrong = 0;
   for (uint32_t i = 0; i < sz / 4; i++) {
      if (pdst[i] != (0xA5000000u ^ (i * 0x010101u)))
         wrong++;
   }
   printf("CHECK GPU_COPY_VIA_UNMAPPABLE_TYPE0 %s (wrong=%d of %u words)\n",
          wrong == 0 ? "PASS" : "FAIL", wrong, (unsigned)(sz / 4));

   /* Submission 3: vkCmdFillBuffer on GPU -> readback verify */
   vkResetCommandBuffer(cb, 0);
   vkBeginCommandBuffer(cb, &bi);
   vkCmdFillBuffer(cb, buf_dst, 0, sz, 0xCAFE1234u);
   vkEndCommandBuffer(cb);
   if ((r = vkQueueSubmit(queue, 1, &si, VK_NULL_HANDLE)) != VK_SUCCESS) die("submit 3", r);
   if ((r = vkQueueWaitIdle(queue)) != VK_SUCCESS) die("wait 3", r);
   int wrong2 = 0;
   for (uint32_t i = 0; i < sz / 4; i++) {
      if (pdst[i] != 0xCAFE1234u)
         wrong2++;
   }
   printf("CHECK GPU_FILL_BUFFER %s (wrong=%d of %u words)\n",
          wrong2 == 0 ? "PASS" : "FAIL", wrong2, (unsigned)(sz / 4));

   vkUnmapMemory(dev, mem_src);
   vkUnmapMemory(dev, mem_dst);
   vkDestroyCommandPool(dev, pool, NULL);
   vkDestroyBuffer(dev, buf_src, NULL);
   vkDestroyBuffer(dev, buf_mid, NULL);
   vkDestroyBuffer(dev, buf_dst, NULL);
   vkFreeMemory(dev, mem_src, NULL);
   vkFreeMemory(dev, mem_mid, NULL);
   vkFreeMemory(dev, mem_dst, NULL);
   vkDestroyDevice(dev, NULL);
   vkDestroyInstance(inst, NULL);
   free(qfs);
   free(devs);

   if (wrong != 0 || wrong2 != 0)
      return EXIT_FAILURE;
   printf("VERDICT VK_NVK_PROBE PASS\n");
   return EXIT_SUCCESS;
}
