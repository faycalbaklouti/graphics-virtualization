/*
 * TEST DOUBLE: never shipped, and nothing run with it is evidence of RADV or of a GPU.
 *
 * LD_PRELOAD shim for vk-nonce-present's software checks in a container without a GPU. Every
 * physical device reports driverID VK_DRIVER_ID_MESA_RADV and a device name without "llvmpipe" or
 * "lavapipe", so that the unmodified client's render, present and read-back path runs on lavapipe.
 * The driver name and info strings stay the driver's own, so the client's DRIVER line still names
 * llvmpipe.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <vulkan/vulkan.h>

static const char shim_name[] = "TEST DOUBLE renamed software device";

static void *next_symbol(const char *name)
{
    void *f = dlsym(RTLD_NEXT, name);

    if (!f) {
        fprintf(stderr, "radv-identity-shim: %s not found\n", name);
        abort();
    }
    return f;
}

VKAPI_ATTR void VKAPI_CALL vkGetPhysicalDeviceProperties(VkPhysicalDevice pd, VkPhysicalDeviceProperties *props)
{
    PFN_vkGetPhysicalDeviceProperties real =
        (PFN_vkGetPhysicalDeviceProperties)next_symbol("vkGetPhysicalDeviceProperties");

    real(pd, props);
    snprintf(props->deviceName, sizeof props->deviceName, "%s", shim_name);
}

VKAPI_ATTR void VKAPI_CALL vkGetPhysicalDeviceProperties2(VkPhysicalDevice pd, VkPhysicalDeviceProperties2 *props)
{
    PFN_vkGetPhysicalDeviceProperties2 real =
        (PFN_vkGetPhysicalDeviceProperties2)next_symbol("vkGetPhysicalDeviceProperties2");

    real(pd, props);
    snprintf(props->properties.deviceName, sizeof props->properties.deviceName, "%s", shim_name);
    for (VkBaseOutStructure *s = props->pNext; s; s = s->pNext)
        if (s->sType == VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES)
            ((VkPhysicalDeviceDriverProperties *)s)->driverID = VK_DRIVER_ID_MESA_RADV;
}
