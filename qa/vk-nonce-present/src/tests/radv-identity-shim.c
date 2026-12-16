/*
 * TEST DOUBLE: never shipped, and nothing run with it is evidence of a hardware GPU or driver.
 *
 * LD_PRELOAD shim for vk-nonce-present's software checks in a container without a GPU. By default
 * every physical device reports driverID VK_DRIVER_ID_MESA_RADV, vendorID 0x1002 and a device name
 * without "llvmpipe" or "lavapipe", so that the unmodified client's render, present and read-back
 * path runs on lavapipe. Optional environment overrides (VK_SHIM_DRIVER_ID, VK_SHIM_VENDOR_ID,
 * VK_SHIM_DEVICE_NAME) let multi-vendor test scripts exercise ANV, NVK, RADV, cross-driver,
 * mismatched-vendorID and software-name rejection paths. The driverName and driverInfo strings stay
 * the driver's own, so the client's DRIVER line still names llvmpipe.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <vulkan/vulkan.h>

static const char default_shim_name[] = "TEST DOUBLE renamed software device";

static void *next_symbol(const char *name)
{
    void *f = dlsym(RTLD_NEXT, name);

    if (!f) {
        fprintf(stderr, "radv-identity-shim: %s not found\n", name);
        abort();
    }
    return f;
}

static const char *shim_device_name(void)
{
    const char *env = getenv("VK_SHIM_DEVICE_NAME");
    return (env && *env) ? env : default_shim_name;
}

static uint32_t shim_vendor_id(void)
{
    const char *env = getenv("VK_SHIM_VENDOR_ID");
    if (!env || !*env)
        return 0x1002u;
    return (uint32_t)strtoul(env, NULL, 0);
}

static VkDriverId shim_driver_id(void)
{
    const char *env = getenv("VK_SHIM_DRIVER_ID");
    if (!env || !*env)
        return VK_DRIVER_ID_MESA_RADV;
    return (VkDriverId)strtol(env, NULL, 0);
}

VKAPI_ATTR void VKAPI_CALL vkGetPhysicalDeviceProperties(VkPhysicalDevice pd, VkPhysicalDeviceProperties *props)
{
    PFN_vkGetPhysicalDeviceProperties real =
        (PFN_vkGetPhysicalDeviceProperties)next_symbol("vkGetPhysicalDeviceProperties");

    real(pd, props);
    props->vendorID = shim_vendor_id();
    snprintf(props->deviceName, sizeof props->deviceName, "%s", shim_device_name());
}

VKAPI_ATTR void VKAPI_CALL vkGetPhysicalDeviceProperties2(VkPhysicalDevice pd, VkPhysicalDeviceProperties2 *props)
{
    PFN_vkGetPhysicalDeviceProperties2 real =
        (PFN_vkGetPhysicalDeviceProperties2)next_symbol("vkGetPhysicalDeviceProperties2");

    real(pd, props);
    props->properties.vendorID = shim_vendor_id();
    snprintf(props->properties.deviceName, sizeof props->properties.deviceName, "%s", shim_device_name());
    for (VkBaseOutStructure *s = props->pNext; s; s = s->pNext)
        if (s->sType == VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES)
            ((VkPhysicalDeviceDriverProperties *)s)->driverID = shim_driver_id();
}
