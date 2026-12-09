/*
 * TEST DOUBLE: never shipped, and nothing run with it is evidence of a WSI, an X server or a GPU.
 *
 * LD_PRELOAD shim for vk-nonce-present's stale-window check: a window that already shows the
 * expected image, and a present path that never updates the window.
 * - vkCreateXcbSurfaceKHR first paints the binary PPM named by STALE_WINDOW_PPM (256x128, maxval
 *   255, as nonce_oracle.py writes it) into the surface's window over a connection of its own,
 *   then lets the real call create the surface.
 * - vkQueuePresentKHR presents nothing: an empty submission waits for the present's semaphores,
 *   and the call returns VK_SUCCESS.
 * A correct client must time out instead of confirming a frame that never reached the window.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <xcb/xcb.h>
#define VK_USE_PLATFORM_XCB_KHR
#include <vulkan/vulkan.h>

#define W 256u
#define H 128u

static void fail(const char *what)
{
    fprintf(stderr, "stale-window-shim: %s\n", what);
    abort();
}

static void *next_symbol(const char *name)
{
    void *f = dlsym(RTLD_NEXT, name);

    if (!f)
        fail(name);
    return f;
}

static void paint(xcb_window_t window)
{
    static const char header[] = "P6\n256 128\n255\n";
    static uint8_t rgb[W * H * 3];
    static uint32_t pixels[W * H];
    char got[sizeof header - 1];
    const char *path = getenv("STALE_WINDOW_PPM");
    FILE *f = path ? fopen(path, "rb") : NULL;

    if (!f || fread(got, 1, sizeof got, f) != sizeof got || memcmp(got, header, sizeof got) != 0 ||
        fread(rgb, 1, sizeof rgb, f) != sizeof rgb)
        fail("STALE_WINDOW_PPM must name a 256x128 binary PPM with maxval 255");
    fclose(f);

    xcb_connection_t *c = xcb_connect(NULL, NULL);
    if (xcb_connection_has_error(c))
        fail("cannot connect to the X server");
    const xcb_setup_t *setup = xcb_get_setup(c);
    const xcb_screen_t *s = xcb_setup_roots_iterator(setup).data;
    const xcb_visualtype_t *v = NULL;
    for (xcb_depth_iterator_t d = xcb_screen_allowed_depths_iterator(s); d.rem && !v; xcb_depth_next(&d))
        for (xcb_visualtype_iterator_t vi = xcb_depth_visuals_iterator(d.data); vi.rem && !v; xcb_visualtype_next(&vi))
            if (vi.data->visual_id == s->root_visual)
                v = vi.data;
    if (!v || setup->image_byte_order != XCB_IMAGE_ORDER_LSB_FIRST)
        fail("needs the root visual and LSB-first images");
    const uint32_t masks[3] = { v->red_mask, v->green_mask, v->blue_mask };
    for (uint32_t i = 0; i < W * H; i++) {
        pixels[i] = 0;
        for (int ch = 0; ch < 3; ch++)
            pixels[i] |= (uint32_t)rgb[i * 3 + ch] << __builtin_ctz(masks[ch]);
    }
    xcb_gcontext_t gc = xcb_generate_id(c);
    xcb_create_gc(c, gc, window, 0, NULL);
    xcb_void_cookie_t put = xcb_put_image_checked(c, XCB_IMAGE_FORMAT_Z_PIXMAP, window, gc, W, H, 0, 0, 0,
                                                  s->root_depth, sizeof pixels, (const uint8_t *)pixels);
    xcb_generic_error_t *e = xcb_request_check(c, put);
    if (e)
        fail("PutImage failed");
    xcb_free_gc(c, gc);
    xcb_disconnect(c);
    fprintf(stderr, "stale-window-shim: painted %s into window 0x%08x\n", path, window);
}

VKAPI_ATTR VkResult VKAPI_CALL vkCreateXcbSurfaceKHR(VkInstance instance, const VkXcbSurfaceCreateInfoKHR *ci,
                                                     const VkAllocationCallbacks *alloc, VkSurfaceKHR *surface)
{
    PFN_vkCreateXcbSurfaceKHR real = (PFN_vkCreateXcbSurfaceKHR)next_symbol("vkCreateXcbSurfaceKHR");

    paint(ci->window);
    return real(instance, ci, alloc, surface);
}

VKAPI_ATTR VkResult VKAPI_CALL vkQueuePresentKHR(VkQueue queue, const VkPresentInfoKHR *pi)
{
    PFN_vkQueueSubmit submit = (PFN_vkQueueSubmit)next_symbol("vkQueueSubmit");
    VkPipelineStageFlags stages[8];

    if (pi->waitSemaphoreCount > 8 || pi->swapchainCount != 1)
        fail("unexpected present");
    for (uint32_t i = 0; i < pi->waitSemaphoreCount; i++)
        stages[i] = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
    VkSubmitInfo si = {
        .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
        .waitSemaphoreCount = pi->waitSemaphoreCount,
        .pWaitSemaphores = pi->pWaitSemaphores,
        .pWaitDstStageMask = stages,
    };
    VkResult r = submit(queue, 1, &si, VK_NULL_HANDLE);
    fprintf(stderr, "stale-window-shim: dropped the present of swapchain image %u\n", pi->pImageIndices[0]);
    return r;
}
