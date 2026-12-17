#define _GNU_SOURCE
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <vulkan/vulkan.h>

#include "nv_vk_shader_spv.h"

#define WIDTH 256u
#define HEIGHT 128u
#define PIXELS (WIDTH * HEIGHT)

static void die(const char *msg, VkResult r)
{
    fprintf(stderr, "nv-vk-verify FAIL: %s (VkResult=%d)\n", msg, (int)r);
    exit(1);
}

static uint32_t expected_pixel(uint32_t x, uint32_t y, uint32_t nonce)
{
    uint32_t r = (x ^ (nonce & 0xffu)) & 0xffu;
    uint32_t g = (y ^ ((nonce >> 8) & 0xffu)) & 0xffu;
    uint32_t b = ((x + y) ^ ((nonce >> 16) & 0xffu)) & 0xffu;
    uint32_t a = 0xffu;
    return r | (g << 8) | (b << 16) | (a << 24);
}

static uint64_t fnv1a64(const void *data, size_t n)
{
    const uint8_t *p = (const uint8_t *)data;
    uint64_t h = 0xcbf29ce484222325ULL;
    for (size_t i = 0; i < n; i++) {
        h ^= p[i];
        h *= 0x100000001b3ULL;
    }
    return h;
}

static uint32_t find_mem_type(const VkPhysicalDeviceMemoryProperties *mp, uint32_t bits, VkMemoryPropertyFlags req)
{
    for (uint32_t i = 0; i < mp->memoryTypeCount; i++) {
        if ((bits & (1u << i)) && ((mp->memoryTypes[i].propertyFlags & req) == req))
            return i;
    }
    fprintf(stderr, "nv-vk-verify FAIL: no memory type matching flags=0x%x\n", req);
    exit(1);
}

int main(void)
{
    VkApplicationInfo app = {
        .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .pApplicationName = "nv-vk-verify",
        .apiVersion = VK_API_VERSION_1_2,
    };
    VkInstanceCreateInfo ici = {
        .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
        .pApplicationInfo = &app,
    };
    VkInstance inst = VK_NULL_HANDLE;
    VkResult vr = vkCreateInstance(&ici, NULL, &inst);
    if (vr != VK_SUCCESS) die("vkCreateInstance", vr);

    uint32_t count = 0;
    vkEnumeratePhysicalDevices(inst, &count, NULL);
    if (count == 0) die("no Vulkan physical devices", VK_ERROR_INITIALIZATION_FAILED);
    VkPhysicalDevice *devs = calloc(count, sizeof(*devs));
    vkEnumeratePhysicalDevices(inst, &count, devs);

    VkPhysicalDevice pdev = VK_NULL_HANDLE;
    VkPhysicalDeviceDriverProperties dprop;
    VkPhysicalDeviceProperties2 p2;
    for (uint32_t i = 0; i < count; i++) {
        memset(&dprop, 0, sizeof(dprop));
        dprop.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES;
        memset(&p2, 0, sizeof(p2));
        p2.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2;
        p2.pNext = &dprop;
        vkGetPhysicalDeviceProperties2(devs[i], &p2);
        printf("DEVICE[%u] name='%s' vendor=0x%04x device=0x%04x type=%u driverID=%u driverName='%s' driverInfo='%s'\n",
               i, p2.properties.deviceName, p2.properties.vendorID, p2.properties.deviceID,
               p2.properties.deviceType, dprop.driverID, dprop.driverName, dprop.driverInfo);
        if (p2.properties.vendorID == 0x10de &&
            dprop.driverID == VK_DRIVER_ID_NVIDIA_PROPRIETARY &&
            p2.properties.deviceType == VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU) {
            pdev = devs[i];
            break;
        }
    }
    free(devs);
    if (pdev == VK_NULL_HANDLE)
        die("no NVIDIA proprietary discrete GPU (vendor=0x10de, driverID=1) found", VK_ERROR_FEATURE_NOT_PRESENT);

    uint32_t qcount = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(pdev, &qcount, NULL);
    VkQueueFamilyProperties *qps = calloc(qcount, sizeof(*qps));
    vkGetPhysicalDeviceQueueFamilyProperties(pdev, &qcount, qps);
    uint32_t qfam = UINT32_MAX;
    for (uint32_t i = 0; i < qcount; i++) {
        if (qps[i].queueFlags & VK_QUEUE_COMPUTE_BIT) {
            qfam = i;
            break;
        }
    }
    free(qps);
    if (qfam == UINT32_MAX) die("no compute queue family", VK_ERROR_FEATURE_NOT_PRESENT);

    float prio = 1.0f;
    VkDeviceQueueCreateInfo qci = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
        .queueFamilyIndex = qfam,
        .queueCount = 1,
        .pQueuePriorities = &prio,
    };
    VkDeviceCreateInfo dci = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
        .queueCreateInfoCount = 1,
        .pQueueCreateInfos = &qci,
    };
    VkDevice dev = VK_NULL_HANDLE;
    vr = vkCreateDevice(pdev, &dci, NULL, &dev);
    if (vr != VK_SUCCESS) die("vkCreateDevice", vr);
    VkQueue queue = VK_NULL_HANDLE;
    vkGetDeviceQueue(dev, qfam, 0, &queue);

    VkPhysicalDeviceMemoryProperties mp;
    vkGetPhysicalDeviceMemoryProperties(pdev, &mp);

    VkDeviceSize buf_bytes = (VkDeviceSize)PIXELS * sizeof(uint32_t);
    VkBuffer dev_buf = VK_NULL_HANDLE, host_buf = VK_NULL_HANDLE;
    VkDeviceMemory dev_mem = VK_NULL_HANDLE, host_mem = VK_NULL_HANDLE;

    VkBufferCreateInfo bci_dev = {
        .sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
        .size = buf_bytes,
        .usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_SRC_BIT,
        .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
    };
    vr = vkCreateBuffer(dev, &bci_dev, NULL, &dev_buf);
    if (vr != VK_SUCCESS) die("vkCreateBuffer dev", vr);
    VkMemoryRequirements mr;
    vkGetBufferMemoryRequirements(dev, dev_buf, &mr);
    VkMemoryAllocateInfo mai = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .allocationSize = mr.size,
        .memoryTypeIndex = find_mem_type(&mp, mr.memoryTypeBits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT),
    };
    vr = vkAllocateMemory(dev, &mai, NULL, &dev_mem);
    if (vr != VK_SUCCESS) die("vkAllocateMemory dev", vr);
    vr = vkBindBufferMemory(dev, dev_buf, dev_mem, 0);
    if (vr != VK_SUCCESS) die("vkBindBufferMemory dev", vr);

    VkBufferCreateInfo bci_host = {
        .sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
        .size = buf_bytes,
        .usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT,
        .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
    };
    vr = vkCreateBuffer(dev, &bci_host, NULL, &host_buf);
    if (vr != VK_SUCCESS) die("vkCreateBuffer host", vr);
    vkGetBufferMemoryRequirements(dev, host_buf, &mr);
    mai.allocationSize = mr.size;
    mai.memoryTypeIndex = find_mem_type(&mp, mr.memoryTypeBits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    vr = vkAllocateMemory(dev, &mai, NULL, &host_mem);
    if (vr != VK_SUCCESS) die("vkAllocateMemory host", vr);
    vr = vkBindBufferMemory(dev, host_buf, host_mem, 0);
    if (vr != VK_SUCCESS) die("vkBindBufferMemory host", vr);

    VkDescriptorSetLayoutBinding bind = {
        .binding = 0,
        .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
        .descriptorCount = 1,
        .stageFlags = VK_SHADER_STAGE_COMPUTE_BIT,
    };
    VkDescriptorSetLayoutCreateInfo dslci = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,
        .bindingCount = 1,
        .pBindings = &bind,
    };
    VkDescriptorSetLayout dsl = VK_NULL_HANDLE;
    vr = vkCreateDescriptorSetLayout(dev, &dslci, NULL, &dsl);
    if (vr != VK_SUCCESS) die("vkCreateDescriptorSetLayout", vr);

    VkPushConstantRange pcr = {
        .stageFlags = VK_SHADER_STAGE_COMPUTE_BIT,
        .offset = 0,
        .size = sizeof(uint32_t),
    };
    VkPipelineLayoutCreateInfo plci = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,
        .setLayoutCount = 1,
        .pSetLayouts = &dsl,
        .pushConstantRangeCount = 1,
        .pPushConstantRanges = &pcr,
    };
    VkPipelineLayout pl = VK_NULL_HANDLE;
    vr = vkCreatePipelineLayout(dev, &plci, NULL, &pl);
    if (vr != VK_SUCCESS) die("vkCreatePipelineLayout", vr);

    VkShaderModuleCreateInfo smci = {
        .sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
        .codeSize = sizeof(nv_vk_shader_spv),
        .pCode = nv_vk_shader_spv,
    };
    VkShaderModule sm = VK_NULL_HANDLE;
    vr = vkCreateShaderModule(dev, &smci, NULL, &sm);
    if (vr != VK_SUCCESS) die("vkCreateShaderModule", vr);

    VkComputePipelineCreateInfo cpci = {
        .sType = VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
        .stage = {
            .sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
            .stage = VK_SHADER_STAGE_COMPUTE_BIT,
            .module = sm,
            .pName = "main",
        },
        .layout = pl,
    };
    VkPipeline pipe = VK_NULL_HANDLE;
    vr = vkCreateComputePipelines(dev, VK_NULL_HANDLE, 1, &cpci, NULL, &pipe);
    if (vr != VK_SUCCESS) die("vkCreateComputePipelines", vr);

    VkDescriptorPoolSize dps = { .type = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, .descriptorCount = 1 };
    VkDescriptorPoolCreateInfo dpci = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,
        .maxSets = 1,
        .poolSizeCount = 1,
        .pPoolSizes = &dps,
    };
    VkDescriptorPool dp = VK_NULL_HANDLE;
    vr = vkCreateDescriptorPool(dev, &dpci, NULL, &dp);
    if (vr != VK_SUCCESS) die("vkCreateDescriptorPool", vr);

    VkDescriptorSetAllocateInfo dsai = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,
        .descriptorPool = dp,
        .descriptorSetCount = 1,
        .pSetLayouts = &dsl,
    };
    VkDescriptorSet ds = VK_NULL_HANDLE;
    vr = vkAllocateDescriptorSets(dev, &dsai, &ds);
    if (vr != VK_SUCCESS) die("vkAllocateDescriptorSets", vr);

    VkDescriptorBufferInfo dbi = { .buffer = dev_buf, .offset = 0, .range = buf_bytes };
    VkWriteDescriptorSet wds = {
        .sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,
        .dstSet = ds,
        .dstBinding = 0,
        .descriptorCount = 1,
        .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
        .pBufferInfo = &dbi,
    };
    vkUpdateDescriptorSets(dev, 1, &wds, 0, NULL);

    VkCommandPoolCreateInfo cmdpci = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
        .flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,
        .queueFamilyIndex = qfam,
    };
    VkCommandPool cmdp = VK_NULL_HANDLE;
    vr = vkCreateCommandPool(dev, &cmdpci, NULL, &cmdp);
    if (vr != VK_SUCCESS) die("vkCreateCommandPool", vr);

    VkCommandBufferAllocateInfo cbai = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
        .commandPool = cmdp,
        .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
        .commandBufferCount = 1,
    };
    VkCommandBuffer cb = VK_NULL_HANDLE;
    vr = vkAllocateCommandBuffers(dev, &cbai, &cb);
    if (vr != VK_SUCCESS) die("vkAllocateCommandBuffers", vr);

    uint32_t *mapped = NULL;
    vr = vkMapMemory(dev, host_mem, 0, buf_bytes, 0, (void **)&mapped);
    if (vr != VK_SUCCESS) die("vkMapMemory", vr);

    uint32_t nonces[2] = { 0x11223344u, 0x55667788u };
    uint32_t *frame0 = calloc(PIXELS, sizeof(uint32_t));
    for (int n = 0; n < 2; n++) {
        uint32_t nonce = nonces[n];
        memset(mapped, 0xa5, buf_bytes);

        VkCommandBufferBeginInfo cbbi = { .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO };
        vkResetCommandBuffer(cb, 0);
        vkBeginCommandBuffer(cb, &cbbi);
        vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, pipe);
        vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_COMPUTE, pl, 0, 1, &ds, 0, NULL);
        vkCmdPushConstants(cb, pl, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(nonce), &nonce);
        vkCmdDispatch(cb, WIDTH / 16u, HEIGHT / 16u, 1);

        VkBufferMemoryBarrier bmb = {
            .sType = VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER,
            .srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT,
            .dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT,
            .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
            .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
            .buffer = dev_buf,
            .offset = 0,
            .size = buf_bytes,
        };
        vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
                             0, 0, NULL, 1, &bmb, 0, NULL);

        VkBufferCopy cp = { .srcOffset = 0, .dstOffset = 0, .size = buf_bytes };
        vkCmdCopyBuffer(cb, dev_buf, host_buf, 1, &cp);
        vr = vkEndCommandBuffer(cb);
        if (vr != VK_SUCCESS) die("vkEndCommandBuffer", vr);

        VkSubmitInfo si = {
            .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
            .commandBufferCount = 1,
            .pCommandBuffers = &cb,
        };
        vr = vkQueueSubmit(queue, 1, &si, VK_NULL_HANDLE);
        if (vr != VK_SUCCESS) die("vkQueueSubmit", vr);
        vr = vkQueueWaitIdle(queue);
        if (vr != VK_SUCCESS) die("vkQueueWaitIdle", vr);

        uint32_t wrong = 0;
        for (uint32_t y = 0; y < HEIGHT; y++) {
            for (uint32_t x = 0; x < WIDTH; x++) {
                uint32_t got = mapped[y * WIDTH + x];
                uint32_t exp = expected_pixel(x, y, nonce);
                if (got != exp) wrong++;
            }
        }
        uint64_t h = fnv1a64(mapped, buf_bytes);
        printf("NONCE 0x%08x wrong=%u of %u fnv1a64=0x%016" PRIx64 "\n", nonce, wrong, PIXELS, h);
        if (wrong != 0) die("pixel mismatch", VK_ERROR_UNKNOWN);
        if (n == 0) {
            memcpy(frame0, mapped, buf_bytes);
        } else {
            uint32_t diff = 0;
            for (uint32_t i = 0; i < PIXELS; i++) {
                if (frame0[i] != mapped[i]) diff++;
            }
            printf("NONCE_DIFF frame0_vs_frame1=%u of %u\n", diff, PIXELS);
            if (diff != PIXELS) die("frames did not change with nonce", VK_ERROR_UNKNOWN);
        }
    }
    free(frame0);
    vkUnmapMemory(dev, host_mem);
    vkDestroyCommandPool(dev, cmdp, NULL);
    vkDestroyDescriptorPool(dev, dp, NULL);
    vkDestroyPipeline(dev, pipe, NULL);
    vkDestroyShaderModule(dev, sm, NULL);
    vkDestroyPipelineLayout(dev, pl, NULL);
    vkDestroyDescriptorSetLayout(dev, dsl, NULL);
    vkDestroyBuffer(dev, host_buf, NULL);
    vkFreeMemory(dev, host_mem, NULL);
    vkDestroyBuffer(dev, dev_buf, NULL);
    vkFreeMemory(dev, dev_mem, NULL);
    vkDestroyDevice(dev, NULL);
    vkDestroyInstance(inst, NULL);
    printf("NV_VK_VERIFY_PASS\n");
    return 0;
}
