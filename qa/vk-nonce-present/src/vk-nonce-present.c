/*
 * vk-nonce-present: draw a nonce-derived 256x128 test image with a selected native Mesa Vulkan
 * driver (RADV by default, or ANV / NVK via --driver) and present it through the Vulkan X11 or
 * Wayland WSI, one nonce at a time.
 *
 *   vk-nonce-present [--driver anv|nvk|radv] [--wayland] NONCE...
 *                                    X11 (default): for each nonce, fill the window with the
 *                                    sentinel colour and wait until GetImage returns it, render on
 *                                    the GPU, present, wait until GetImage returns exactly this
 *                                    nonce's image, print "PRESENTED nonce=N", then wait for a line
 *                                    "ACK" on stdin.
 *                                    Wayland (--wayland): render on the GPU, present to an xdg
 *                                    toplevel, wait for wp_presentation_feedback "presented", print
 *                                    "PRESENTED nonce=N", then wait for "ACK" on stdin.
 *                                    Adjacent nonces must differ.
 *   vk-nonce-present --expect NONCE  write the expected image as a binary PPM to stdout, computed
 *                                    on the CPU with the same formula; uses neither Vulkan nor
 *                                    X11/Wayland
 *
 * Only a physical device whose driverID and vendorID match the selected driver (RADV:
 * VK_DRIVER_ID_MESA_RADV / 0x1002; ANV: VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA / 0x8086; NVK:
 * VK_DRIVER_ID_MESA_NVK / 0x10de) and whose name contains neither "llvmpipe" nor "lavapipe" is
 * used; without one the program exits with status 3. For CPU presentation on X11 run it with
 * MESA_VK_WSI_DEBUG=sw. Pixel (x, y), row 0 at the top, is
 *   h = mix32(mix32((y << 8) | x) ^ nonce); R = h & 0xff, G = (h >> 8) & 0xff, B = (h >> 16) & 0xff
 * nonce.frag computes the same integers on the GPU into an R8G8B8A8_UINT image, which is copied
 * byte for byte into the swapchain image: no float conversion and no CPU upload.
 *
 * On X11 a frame counts as presented once GetImage returns it for the window, after the window
 * showed the sentinel colour, which no nonce's image equals (nonce_image.h). With
 * MESA_VK_WSI_DEBUG=sw the X11 WSI uses MIT-SHM only if the X server has DRI3 and the device
 * VK_EXT_external_memory_host; otherwise it sends PutImage from its own thread and never completes
 * a present wait. Xvfb has no DRI3, and RADV over virtio has no VK_EXT_external_memory_host.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <poll.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <wayland-client.h>
#include <xcb/xcb.h>
#define VK_USE_PLATFORM_XCB_KHR
#define VK_USE_PLATFORM_WAYLAND_KHR
#include <vulkan/vulkan.h>

#include "nonce.frag.h"
#include "nonce.vert.h"
#include "nonce_image.h"
#include "presentation-time-client-protocol.h"
#include "xdg-shell-client-protocol.h"

enum {
    RC_VULKAN = 1,      /* a Vulkan call failed */
    RC_USAGE = 2,
    RC_NO_DRIVER = 3,   /* no matching native Vulkan physical device */
    RC_DISPLAY = 4,     /* X11 or Wayland connection error */
    RC_UNSUPPORTED = 5, /* the device, surface or display server lacks something this program needs */
    RC_STDIN = 6,       /* stdin closed, or input arrived before a PRESENTED line */
    RC_WINDOW = 7,      /* the window was closed or does not have the expected size */
    RC_IO = 8,
    RC_NOT_SHOWN = 9,   /* the window did not show the expected image in time */
};

enum fb_state {
    FB_PENDING = 0,
    FB_PRESENTED = 1,
    FB_DISCARDED = 2,
};

#define TIMEOUT_NS (10ull * 1000 * 1000 * 1000)

static const char prog[] = "vk-nonce-present";

struct driver_spec {
    const char *flag;
    const char *label;
    VkDriverId id;
    const char *id_name;
    uint32_t vendor_id;
};

static const struct driver_spec RADV = {
    .flag = "radv",
    .label = "RADV",
    .id = VK_DRIVER_ID_MESA_RADV,
    .id_name = "VK_DRIVER_ID_MESA_RADV",
    .vendor_id = 0x1002u,
};

static const struct driver_spec ANV = {
    .flag = "anv",
    .label = "ANV",
    .id = VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA,
    .id_name = "VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA",
    .vendor_id = 0x8086u,
};

static const struct driver_spec NVK = {
    .flag = "nvk",
    .label = "NVK",
    .id = VK_DRIVER_ID_MESA_NVK,
    .id_name = "VK_DRIVER_ID_MESA_NVK",
    .vendor_id = 0x10deu,
};

static uint64_t monotonic_ns(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000u + (uint64_t)ts.tv_nsec;
}

__attribute__((noreturn, format(printf, 2, 3)))
static void die(int rc, const char *fmt, ...)
{
    va_list ap;

    fflush(stdout);
    fprintf(stderr, "%s: ", prog);
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
    exit(rc);
}

static const char *vk_result_name(VkResult r)
{
    switch (r) {
#define NAME(x) case x: return #x
    NAME(VK_SUCCESS);
    NAME(VK_NOT_READY);
    NAME(VK_TIMEOUT);
    NAME(VK_INCOMPLETE);
    NAME(VK_SUBOPTIMAL_KHR);
    NAME(VK_ERROR_OUT_OF_HOST_MEMORY);
    NAME(VK_ERROR_OUT_OF_DEVICE_MEMORY);
    NAME(VK_ERROR_INITIALIZATION_FAILED);
    NAME(VK_ERROR_DEVICE_LOST);
    NAME(VK_ERROR_EXTENSION_NOT_PRESENT);
    NAME(VK_ERROR_FEATURE_NOT_PRESENT);
    NAME(VK_ERROR_INCOMPATIBLE_DRIVER);
    NAME(VK_ERROR_SURFACE_LOST_KHR);
    NAME(VK_ERROR_OUT_OF_DATE_KHR);
    NAME(VK_ERROR_NATIVE_WINDOW_IN_USE_KHR);
#undef NAME
    default:
        return "VkResult";
    }
}

#define VK_CHECK(call)                                                                       \
    do {                                                                                     \
        VkResult vr_ = (call);                                                               \
        if (vr_ != VK_SUCCESS)                                                               \
            die(RC_VULKAN, "%s: %s (%d)", #call, vk_result_name(vr_), (int)vr_);             \
    } while (0)

static void *xcalloc(size_t n, size_t size)
{
    void *p = calloc(n ? n : 1, size);

    if (!p)
        die(RC_VULKAN, "out of memory");
    return p;
}

static void write_expected(uint32_t nonce)
{
    static uint8_t rgb[WIDTH * HEIGHT * 3];
    uint8_t *p = rgb;

    for (uint32_t y = 0; y < HEIGHT; y++) {
        for (uint32_t x = 0; x < WIDTH; x++) {
            uint32_t h = pixel_hash(x, y, nonce);

            *p++ = h & 0xff;
            *p++ = (h >> 8) & 0xff;
            *p++ = (h >> 16) & 0xff;
        }
    }
    if (printf("P6\n%u %u\n255\n", WIDTH, HEIGHT) < 0 || fwrite(rgb, 1, sizeof rgb, stdout) != sizeof rgb ||
        fflush(stdout) != 0)
        die(RC_IO, "writing the image to stdout failed: %s", strerror(errno));
}

/* A decimal number from 0 to 4294967295. */
static bool parse_nonce(const char *s, uint32_t *out)
{
    uint64_t v = 0;

    if (!*s)
        return false;
    for (; *s; s++) {
        if (*s < '0' || *s > '9')
            return false;
        v = v * 10 + (uint64_t)(*s - '0');
        if (v > UINT32_MAX)
            return false;
    }
    *out = (uint32_t)v;
    return true;
}

struct gpu {
    VkPhysicalDevice pd;
    VkPhysicalDeviceProperties props;
    VkPhysicalDeviceDriverProperties driver;
};

struct app {
    bool wayland;
    /* X11 state */
    xcb_connection_t *conn;
    xcb_window_t window;
    xcb_gcontext_t sentinel_gc; /* foreground SENTINEL_RGB */
    xcb_atom_t wm_protocols, wm_delete;
    bool msb_first;     /* byte order of the window's 32-bit ZPixmap pixels */
    uint8_t shift[3];   /* bit position of R, G and B in such a pixel */
    /* Wayland state */
    struct wl_display *wl_display;
    struct wl_registry *wl_registry;
    struct wl_compositor *wl_compositor;
    struct xdg_wm_base *xdg_wm_base;
    struct wp_presentation *wp_presentation;
    struct wl_surface *wl_surface;
    struct xdg_surface *xdg_surface;
    struct xdg_toplevel *xdg_toplevel;
    struct wp_presentation_feedback *wl_feedback;
    bool wl_configured;
    enum fb_state wl_fb_state;
    /* Vulkan state */
    VkInstance instance;
    struct gpu gpu;
    VkSurfaceKHR surface;
    uint32_t queue_family;
    VkDevice device;
    VkQueue queue;
    VkSwapchainKHR swapchain;
    uint32_t image_count;
    VkImage *images;
    bool bgra;
    VkImage target;
    VkDeviceMemory target_memory;
    VkImageView target_view;
    VkRenderPass render_pass;
    VkFramebuffer framebuffer;
    VkPipelineLayout layout;
    VkPipeline pipeline;
    VkCommandPool pool;
    VkCommandBuffer cmd;
    VkSemaphore acquired;   /* one frame in flight: render_and_queue() waits for the fence */
    VkSemaphore *rendered;  /* image_count of them, one per swapchain image */
    VkFence done;
    char in[256];
    size_t in_len;
};

static bool has_software_name(const char *name)
{
    return strcasestr(name, "llvmpipe") != NULL || strcasestr(name, "lavapipe") != NULL;
}

/* The only devices this program renders with: the selected native Mesa driver and matching PCI
 * vendorID, never a software rasterizer. */
static bool is_selected_driver(const struct driver_spec *spec, const VkPhysicalDeviceProperties *props,
                               const VkPhysicalDeviceDriverProperties *driver)
{
    return driver->driverID == spec->id && props->vendorID == spec->vendor_id &&
           !has_software_name(props->deviceName);
}

static bool has_device_extension(VkPhysicalDevice pd, const char *name)
{
    uint32_t n = 0;
    bool found = false;

    VK_CHECK(vkEnumerateDeviceExtensionProperties(pd, NULL, &n, NULL));
    VkExtensionProperties *ext = xcalloc(n, sizeof *ext);
    VK_CHECK(vkEnumerateDeviceExtensionProperties(pd, NULL, &n, ext));
    for (uint32_t i = 0; i < n && !found; i++)
        found = strcmp(ext[i].extensionName, name) == 0;
    free(ext);
    return found;
}

static VkInstance create_instance(bool wayland)
{
    const char *ext[] = {
        VK_KHR_SURFACE_EXTENSION_NAME,
        wayland ? VK_KHR_WAYLAND_SURFACE_EXTENSION_NAME : VK_KHR_XCB_SURFACE_EXTENSION_NAME,
    };
    VkApplicationInfo info = {
        .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .pApplicationName = prog,
        .applicationVersion = 1,
        .apiVersion = VK_API_VERSION_1_2,
    };
    VkInstanceCreateInfo ci = {
        .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
        .pApplicationInfo = &info,
        .enabledExtensionCount = 2,
        .ppEnabledExtensionNames = ext,
    };
    VkInstance instance;

    VK_CHECK(vkCreateInstance(&ci, NULL, &instance));
    return instance;
}

static struct gpu select_driver(VkInstance instance, const struct driver_spec *spec)
{
    uint32_t n = 0;
    struct gpu chosen = { 0 };

    VK_CHECK(vkEnumeratePhysicalDevices(instance, &n, NULL));
    VkPhysicalDevice *pds = xcalloc(n, sizeof *pds);
    VK_CHECK(vkEnumeratePhysicalDevices(instance, &n, pds));
    for (uint32_t i = 0; i < n; i++) {
        struct gpu g = { .pd = pds[i], .driver = { .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES } };

        vkGetPhysicalDeviceProperties(pds[i], &g.props);
        bool known = g.props.apiVersion >= VK_API_VERSION_1_2 ||
                     has_device_extension(pds[i], VK_KHR_DRIVER_PROPERTIES_EXTENSION_NAME);
        if (known) {
            VkPhysicalDeviceProperties2 p2 = { .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, .pNext = &g.driver };

            vkGetPhysicalDeviceProperties2(pds[i], &p2);
            g.driver.pNext = NULL;
        }
        bool ok = known && is_selected_driver(spec, &g.props, &g.driver);
        fprintf(stderr, "%s: device %u: \"%s\" driverID %d \"%s\": %s\n", prog, i, g.props.deviceName,
                known ? (int)g.driver.driverID : -1, known ? g.driver.driverName : "",
                !ok ? "rejected" : chosen.pd ? "matching driver, not used" : "selected");
        if (ok && !chosen.pd)
            chosen = g;
    }
    free(pds);
    if (!chosen.pd)
        die(RC_NO_DRIVER, "no Vulkan device has driverID %s, vendorID 0x%04x, and a name without "
                          "\"llvmpipe\" or \"lavapipe\"; refusing every other driver",
            spec->id_name, spec->vendor_id);
    return chosen;
}

static void print_device(const struct gpu *g)
{
    const VkPhysicalDeviceProperties *p = &g->props;
    const VkConformanceVersion *c = &g->driver.conformanceVersion;
    const char *wsi = getenv("MESA_VK_WSI_DEBUG");

    printf("DEVICE name=\"%s\" vendorID=0x%04x deviceID=0x%04x apiVersion=%u.%u.%u driverVersion=0x%08x\n",
           p->deviceName, p->vendorID, p->deviceID, VK_API_VERSION_MAJOR(p->apiVersion),
           VK_API_VERSION_MINOR(p->apiVersion), VK_API_VERSION_PATCH(p->apiVersion), p->driverVersion);
    printf("DRIVER id=%d name=\"%s\" info=\"%s\" conformance=%u.%u.%u.%u\n", (int)g->driver.driverID,
           g->driver.driverName, g->driver.driverInfo, c->major, c->minor, c->subminor, c->patch);
    fprintf(stderr, "%s: MESA_VK_WSI_DEBUG=%s\n", prog, wsi ? wsi : "(unset)");
}

/* ---- Wayland windowing & presentation-time ---- */

static void wl_registry_global(void *data, struct wl_registry *reg, uint32_t name, const char *iface, uint32_t version)
{
    struct app *a = data;

    if (strcmp(iface, wl_compositor_interface.name) == 0 && !a->wl_compositor) {
        uint32_t v = version < 4 ? version : 4;
        a->wl_compositor = wl_registry_bind(reg, name, &wl_compositor_interface, v);
    } else if (strcmp(iface, xdg_wm_base_interface.name) == 0 && !a->xdg_wm_base) {
        uint32_t v = version < 2 ? version : 2;
        a->xdg_wm_base = wl_registry_bind(reg, name, &xdg_wm_base_interface, v);
    } else if (strcmp(iface, wp_presentation_interface.name) == 0 && !a->wp_presentation) {
        a->wp_presentation = wl_registry_bind(reg, name, &wp_presentation_interface, 1);
    }
}

static void wl_registry_global_remove(void *data, struct wl_registry *reg, uint32_t name)
{
    (void)data;
    (void)reg;
    (void)name;
}

static const struct wl_registry_listener registry_listener = {
    .global = wl_registry_global,
    .global_remove = wl_registry_global_remove,
};

static void wm_base_ping(void *data, struct xdg_wm_base *base, uint32_t serial)
{
    (void)data;
    xdg_wm_base_pong(base, serial);
}

static const struct xdg_wm_base_listener wm_base_listener = {
    .ping = wm_base_ping,
};

static void xdg_surface_configure(void *data, struct xdg_surface *surface, uint32_t serial)
{
    struct app *a = data;

    xdg_surface_ack_configure(surface, serial);
    a->wl_configured = true;
}

static const struct xdg_surface_listener xdg_surface_listener = {
    .configure = xdg_surface_configure,
};

static void toplevel_configure(void *data, struct xdg_toplevel *toplevel, int32_t width, int32_t height,
                               struct wl_array *states)
{
    (void)data;
    (void)toplevel;
    (void)states;
    if ((width != 0 && width != (int32_t)WIDTH) || (height != 0 && height != (int32_t)HEIGHT))
        die(RC_WINDOW, "the compositor asked for %dx%d; the window must stay %ux%u", width, height, WIDTH, HEIGHT);
}

static void toplevel_close(void *data, struct xdg_toplevel *toplevel)
{
    (void)data;
    (void)toplevel;
    die(RC_WINDOW, "the window was closed");
}

static const struct xdg_toplevel_listener toplevel_listener = {
    .configure = toplevel_configure,
    .close = toplevel_close,
};

static void feedback_sync_output(void *data, struct wp_presentation_feedback *fb, struct wl_output *output)
{
    (void)data;
    (void)fb;
    (void)output;
}

static void feedback_presented(void *data, struct wp_presentation_feedback *fb, uint32_t tv_sec_hi, uint32_t tv_sec_lo,
                               uint32_t tv_nsec, uint32_t refresh, uint32_t seq_hi, uint32_t seq_lo, uint32_t flags)
{
    struct app *a = data;

    (void)fb;
    (void)tv_sec_hi;
    (void)tv_sec_lo;
    (void)tv_nsec;
    (void)refresh;
    (void)seq_hi;
    (void)seq_lo;
    (void)flags;
    a->wl_fb_state = FB_PRESENTED;
}

static void feedback_discarded(void *data, struct wp_presentation_feedback *fb)
{
    struct app *a = data;

    (void)fb;
    a->wl_fb_state = FB_DISCARDED;
}

static const struct wp_presentation_feedback_listener feedback_listener = {
    .sync_output = feedback_sync_output,
    .presented = feedback_presented,
    .discarded = feedback_discarded,
};

static void wl_dispatch_pending_checked(struct app *a)
{
    if (wl_display_dispatch_pending(a->wl_display) < 0 || wl_display_get_error(a->wl_display) != 0)
        die(RC_DISPLAY, "lost the Wayland connection");
}

static void wl_step_events(struct app *a, int timeout_ms)
{
    wl_dispatch_pending_checked(a);
    while (wl_display_prepare_read(a->wl_display) != 0)
        wl_dispatch_pending_checked(a);
    if (wl_display_flush(a->wl_display) < 0 && errno != EAGAIN) {
        wl_display_cancel_read(a->wl_display);
        die(RC_DISPLAY, "lost the Wayland connection");
    }
    struct pollfd p = { .fd = wl_display_get_fd(a->wl_display), .events = POLLIN };
    int r = poll(&p, 1, timeout_ms);
    if (r > 0 && (p.revents & POLLIN)) {
        if (wl_display_read_events(a->wl_display) < 0)
            die(RC_DISPLAY, "lost the Wayland connection");
        wl_dispatch_pending_checked(a);
    } else {
        wl_display_cancel_read(a->wl_display);
        if (r > 0 && (p.revents & (POLLERR | POLLHUP)))
            die(RC_DISPLAY, "lost the Wayland connection");
    }
    if (wl_display_get_error(a->wl_display) != 0)
        die(RC_DISPLAY, "lost the Wayland connection");
}

static void create_wayland_window(struct app *a)
{
    const char *display = getenv("WAYLAND_DISPLAY");

    a->wl_display = wl_display_connect(NULL);
    if (!a->wl_display)
        die(RC_DISPLAY, "cannot connect to the Wayland compositor (WAYLAND_DISPLAY=%s)", display ? display : "unset");
    a->wl_registry = wl_display_get_registry(a->wl_display);
    wl_registry_add_listener(a->wl_registry, &registry_listener, a);
    if (wl_display_roundtrip(a->wl_display) < 0)
        die(RC_DISPLAY, "lost the Wayland connection");
    if (!a->wl_compositor || !a->xdg_wm_base || !a->wp_presentation)
        die(RC_UNSUPPORTED, "the compositor lacks wl_compositor, xdg_wm_base or wp_presentation");

    xdg_wm_base_add_listener(a->xdg_wm_base, &wm_base_listener, a);
    a->wl_surface = wl_compositor_create_surface(a->wl_compositor);
    a->xdg_surface = xdg_wm_base_get_xdg_surface(a->xdg_wm_base, a->wl_surface);
    xdg_surface_add_listener(a->xdg_surface, &xdg_surface_listener, a);
    a->xdg_toplevel = xdg_surface_get_toplevel(a->xdg_surface);
    xdg_toplevel_add_listener(a->xdg_toplevel, &toplevel_listener, a);
    xdg_toplevel_set_title(a->xdg_toplevel, prog);
    xdg_toplevel_set_app_id(a->xdg_toplevel, prog);
    xdg_toplevel_set_min_size(a->xdg_toplevel, (int32_t)WIDTH, (int32_t)HEIGHT);
    xdg_toplevel_set_max_size(a->xdg_toplevel, (int32_t)WIDTH, (int32_t)HEIGHT);
    wl_surface_commit(a->wl_surface);
    if (wl_display_flush(a->wl_display) < 0 && errno != EAGAIN)
        die(RC_DISPLAY, "lost the Wayland connection");

    const uint64_t start = monotonic_ns();
    while (!a->wl_configured) {
        wl_dispatch_pending_checked(a);
        if (a->wl_configured)
            break;
        if (monotonic_ns() - start > TIMEOUT_NS)
            die(RC_WINDOW, "the compositor did not configure the window within 10 s");
        wl_step_events(a, 50);
    }
}

/* ---- X11 windowing ---- */

static xcb_atom_t intern_atom(xcb_connection_t *conn, const char *name)
{
    xcb_intern_atom_reply_t *r =
        xcb_intern_atom_reply(conn, xcb_intern_atom(conn, 0, (uint16_t)strlen(name), name), NULL);

    if (!r)
        die(RC_DISPLAY, "InternAtom %s failed", name);
    xcb_atom_t atom = r->atom;
    free(r);
    return atom;
}

/* Returns true for the last event of an exposure; exits on a close request or a resize. */
static bool handle_event(struct app *a, xcb_generic_event_t *ev)
{
    bool expose = false;

    switch (ev->response_type & 0x7f) {
    case 0: {
        const xcb_generic_error_t *e = (const xcb_generic_error_t *)ev;

        fprintf(stderr, "%s: X error %u for request %u.%u\n", prog, (unsigned)e->error_code,
                (unsigned)e->major_code, (unsigned)e->minor_code);
        break;
    }
    case XCB_EXPOSE:
        expose = ((const xcb_expose_event_t *)ev)->count == 0;
        break;
    case XCB_CONFIGURE_NOTIFY: {
        const xcb_configure_notify_event_t *c = (const xcb_configure_notify_event_t *)ev;

        if (c->window == a->window && ((uint32_t)c->width != WIDTH || (uint32_t)c->height != HEIGHT))
            die(RC_WINDOW, "the window was resized to %ux%u; it must stay %ux%u", (unsigned)c->width,
                (unsigned)c->height, WIDTH, HEIGHT);
        break;
    }
    case XCB_CLIENT_MESSAGE: {
        const xcb_client_message_event_t *m = (const xcb_client_message_event_t *)ev;

        if (m->type == a->wm_protocols && m->data.data32[0] == a->wm_delete)
            die(RC_WINDOW, "the window was closed");
        break;
    }
    default:
        break;
    }
    free(ev);
    return expose;
}

/* Next X event, waiting at most timeout_ms; NULL when none arrived. */
static xcb_generic_event_t *next_event(struct app *a, int timeout_ms)
{
    xcb_generic_event_t *ev = xcb_poll_for_event(a->conn);
    struct pollfd p = { .fd = xcb_get_file_descriptor(a->conn), .events = POLLIN };

    if (!ev && !xcb_connection_has_error(a->conn) && poll(&p, 1, timeout_ms) >= 0)
        ev = xcb_poll_for_event(a->conn);
    if (xcb_connection_has_error(a->conn))
        die(RC_DISPLAY, "lost the X connection");
    return ev;
}

/* The window gets the root visual. Reading it back needs 8 bits per channel in 32-bit pixels. */
static void read_pixel_format(struct app *a, const xcb_screen_t *s)
{
    const xcb_setup_t *setup = xcb_get_setup(a->conn);
    const xcb_visualtype_t *v = NULL;
    unsigned bpp = 0;

    for (xcb_format_iterator_t f = xcb_setup_pixmap_formats_iterator(setup); f.rem; xcb_format_next(&f))
        if (f.data->depth == s->root_depth)
            bpp = f.data->bits_per_pixel;
    for (xcb_depth_iterator_t d = xcb_screen_allowed_depths_iterator(s); d.rem && !v; xcb_depth_next(&d))
        for (xcb_visualtype_iterator_t vi = xcb_depth_visuals_iterator(d.data); vi.rem && !v; xcb_visualtype_next(&vi))
            if (vi.data->visual_id == s->root_visual)
                v = vi.data;
    if (!v || v->_class != XCB_VISUAL_CLASS_TRUE_COLOR || bpp != 32)
        die(RC_UNSUPPORTED, "the root visual is not TrueColor with 32-bit pixels (depth %u, %u bits per pixel)",
            (unsigned)s->root_depth, bpp);
    const uint32_t masks[3] = { v->red_mask, v->green_mask, v->blue_mask };
    for (int c = 0; c < 3; c++) {
        if (!masks[c] || masks[c] >> __builtin_ctz(masks[c]) != 0xff)
            die(RC_UNSUPPORTED, "the root visual's color masks are 0x%x, 0x%x and 0x%x, not 8 bits each", masks[0],
                masks[1], masks[2]);
        a->shift[c] = (uint8_t)__builtin_ctz(masks[c]);
    }
    a->msb_first = setup->image_byte_order == XCB_IMAGE_ORDER_MSB_FIRST;
}

static void create_x11_window(struct app *a)
{
    static const char title[] = "vk-nonce-present";
    static const char wm_class[] = "vk-nonce-present\0vk-nonce-present";
    int screen_num = 0;
    const char *display = getenv("DISPLAY");

    a->conn = xcb_connect(NULL, &screen_num);
    if (xcb_connection_has_error(a->conn))
        die(RC_DISPLAY, "cannot connect to the X server (DISPLAY=%s)", display ? display : "unset");
    xcb_screen_iterator_t it = xcb_setup_roots_iterator(xcb_get_setup(a->conn));
    for (int i = 0; i < screen_num && it.rem; i++)
        xcb_screen_next(&it);
    if (!it.rem)
        die(RC_DISPLAY, "X screen %d does not exist", screen_num);
    const xcb_screen_t *s = it.data;

    read_pixel_format(a, s);
    a->window = xcb_generate_id(a->conn);
    const uint32_t values[] = { s->black_pixel, XCB_EVENT_MASK_EXPOSURE | XCB_EVENT_MASK_STRUCTURE_NOTIFY };
    xcb_create_window(a->conn, XCB_COPY_FROM_PARENT, a->window, s->root, 0, 0, WIDTH, HEIGHT, 0,
                      XCB_WINDOW_CLASS_INPUT_OUTPUT, s->root_visual, XCB_CW_BACK_PIXEL | XCB_CW_EVENT_MASK, values);
    const uint32_t sentinel_pixel = ((SENTINEL_RGB & 0xffu) << a->shift[0]) |
                                    (((SENTINEL_RGB >> 8) & 0xffu) << a->shift[1]) |
                                    (((SENTINEL_RGB >> 16) & 0xffu) << a->shift[2]);
    a->sentinel_gc = xcb_generate_id(a->conn);
    xcb_create_gc(a->conn, a->sentinel_gc, a->window, XCB_GC_FOREGROUND, &sentinel_pixel);
    xcb_change_property(a->conn, XCB_PROP_MODE_REPLACE, a->window, XCB_ATOM_WM_NAME, XCB_ATOM_STRING, 8,
                        sizeof title - 1, title);
    xcb_change_property(a->conn, XCB_PROP_MODE_REPLACE, a->window, intern_atom(a->conn, "_NET_WM_NAME"),
                        intern_atom(a->conn, "UTF8_STRING"), 8, sizeof title - 1, title);
    xcb_change_property(a->conn, XCB_PROP_MODE_REPLACE, a->window, XCB_ATOM_WM_CLASS, XCB_ATOM_STRING, 8,
                        sizeof wm_class, wm_class);
    /* WM_NORMAL_HINTS with PSize, PMinSize and PMaxSize, all 256x128: window managers keep the size. */
    uint32_t hints[18] = { 0 };
    hints[0] = (1u << 3) | (1u << 4) | (1u << 5);
    hints[3] = hints[5] = hints[7] = WIDTH;
    hints[4] = hints[6] = hints[8] = HEIGHT;
    xcb_change_property(a->conn, XCB_PROP_MODE_REPLACE, a->window, XCB_ATOM_WM_NORMAL_HINTS,
                        XCB_ATOM_WM_SIZE_HINTS, 32, 18, hints);
    a->wm_protocols = intern_atom(a->conn, "WM_PROTOCOLS");
    a->wm_delete = intern_atom(a->conn, "WM_DELETE_WINDOW");
    xcb_change_property(a->conn, XCB_PROP_MODE_REPLACE, a->window, a->wm_protocols, XCB_ATOM_ATOM, 32, 1,
                        &a->wm_delete);
    xcb_map_window(a->conn, a->window);
    xcb_flush(a->conn);

    /* Present only into a mapped and exposed window. The 10 s are measured on the monotonic clock
     * after every event, so neither a burst nor a steady stream of other events moves them. */
    const uint64_t start = monotonic_ns();
    for (;;) {
        xcb_generic_event_t *ev = next_event(a, 100);

        if (ev && handle_event(a, ev))
            break;
        if (monotonic_ns() - start > TIMEOUT_NS)
            die(RC_WINDOW, "the window was not exposed within 10 s of mapping it");
    }
}

/* ---- Vulkan device, swapchain & rendering ---- */

static void create_device(struct app *a)
{
    VkPhysicalDevice pd = a->gpu.pd;
    uint32_t n = 0;

    vkGetPhysicalDeviceQueueFamilyProperties(pd, &n, NULL);
    VkQueueFamilyProperties *q = xcalloc(n, sizeof *q);
    vkGetPhysicalDeviceQueueFamilyProperties(pd, &n, q);
    a->queue_family = UINT32_MAX;
    for (uint32_t i = 0; i < n && a->queue_family == UINT32_MAX; i++) {
        VkBool32 present = VK_FALSE;

        if (!(q[i].queueFlags & VK_QUEUE_GRAPHICS_BIT))
            continue;
        VK_CHECK(vkGetPhysicalDeviceSurfaceSupportKHR(pd, i, a->surface, &present));
        if (present)
            a->queue_family = i;
    }
    free(q);
    if (a->queue_family == UINT32_MAX)
        die(RC_UNSUPPORTED, "no graphics queue of \"%s\" can present to this %s window; on an X server "
                            "without DRI3, Mesa presents only with MESA_VK_WSI_DEBUG=sw",
            a->gpu.props.deviceName, a->wayland ? "Wayland" : "X11");

    const char *ext[] = { VK_KHR_SWAPCHAIN_EXTENSION_NAME };
    if (!has_device_extension(pd, ext[0]))
        die(RC_UNSUPPORTED, "\"%s\" lacks %s", a->gpu.props.deviceName, ext[0]);
    const float priority = 1.0f;
    VkDeviceQueueCreateInfo qci = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
        .queueFamilyIndex = a->queue_family,
        .queueCount = 1,
        .pQueuePriorities = &priority,
    };
    VkDeviceCreateInfo dci = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
        .queueCreateInfoCount = 1,
        .pQueueCreateInfos = &qci,
        .enabledExtensionCount = sizeof ext / sizeof ext[0],
        .ppEnabledExtensionNames = ext,
    };
    VK_CHECK(vkCreateDevice(pd, &dci, NULL, &a->device));
    vkGetDeviceQueue(a->device, a->queue_family, 0, &a->queue);
}

static void create_swapchain(struct app *a)
{
    /* 8-bit BGRA or RGBA texels, so that the raw copy from the R8G8B8A8_UINT target keeps every byte. */
    static const VkFormat wanted[] = { VK_FORMAT_B8G8R8A8_UNORM, VK_FORMAT_R8G8B8A8_UNORM, VK_FORMAT_B8G8R8A8_SRGB,
                                       VK_FORMAT_R8G8B8A8_SRGB };
    VkPhysicalDevice pd = a->gpu.pd;
    VkSurfaceCapabilitiesKHR caps;
    VkSurfaceFormatKHR format = { .format = VK_FORMAT_UNDEFINED };
    uint32_t n = 0;

    VK_CHECK(vkGetPhysicalDeviceSurfaceCapabilitiesKHR(pd, a->surface, &caps));
    if (caps.currentExtent.width != UINT32_MAX &&
        (caps.currentExtent.width != WIDTH || caps.currentExtent.height != HEIGHT))
        die(RC_WINDOW, "the window is %ux%u, not %ux%u", caps.currentExtent.width, caps.currentExtent.height, WIDTH,
            HEIGHT);
    if (!(caps.supportedUsageFlags & VK_IMAGE_USAGE_TRANSFER_DST_BIT))
        die(RC_UNSUPPORTED, "swapchain images of this surface cannot be transfer destinations");
    VK_CHECK(vkGetPhysicalDeviceSurfaceFormatsKHR(pd, a->surface, &n, NULL));
    VkSurfaceFormatKHR *formats = xcalloc(n, sizeof *formats);
    VK_CHECK(vkGetPhysicalDeviceSurfaceFormatsKHR(pd, a->surface, &n, formats));
    for (size_t w = 0; w < sizeof wanted / sizeof wanted[0] && format.format == VK_FORMAT_UNDEFINED; w++)
        for (uint32_t i = 0; i < n && format.format == VK_FORMAT_UNDEFINED; i++)
            if (formats[i].format == wanted[w])
                format = formats[i];
    free(formats);
    if (format.format == VK_FORMAT_UNDEFINED)
        die(RC_UNSUPPORTED, "the surface offers no 8-bit BGRA or RGBA format");
    a->bgra = format.format == VK_FORMAT_B8G8R8A8_UNORM || format.format == VK_FORMAT_B8G8R8A8_SRGB;

    VkCompositeAlphaFlagBitsKHR alpha = VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR;
    if (!(caps.supportedCompositeAlpha & alpha))
        alpha = VK_COMPOSITE_ALPHA_INHERIT_BIT_KHR;
    if (!(caps.supportedCompositeAlpha & alpha))
        die(RC_UNSUPPORTED, "the surface supports neither opaque nor inherited composite alpha");
    uint32_t count = caps.minImageCount + 1;
    if (caps.maxImageCount && count > caps.maxImageCount)
        count = caps.maxImageCount;
    VkSwapchainCreateInfoKHR ci = {
        .sType = VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR,
        .surface = a->surface,
        .minImageCount = count,
        .imageFormat = format.format,
        .imageColorSpace = format.colorSpace,
        .imageExtent = { WIDTH, HEIGHT },
        .imageArrayLayers = 1,
        .imageUsage = VK_IMAGE_USAGE_TRANSFER_DST_BIT,
        .imageSharingMode = VK_SHARING_MODE_EXCLUSIVE,
        .preTransform = caps.currentTransform,
        .compositeAlpha = alpha,
        .presentMode = VK_PRESENT_MODE_FIFO_KHR,
        .clipped = VK_FALSE,
    };
    VK_CHECK(vkCreateSwapchainKHR(a->device, &ci, NULL, &a->swapchain));
    VK_CHECK(vkGetSwapchainImagesKHR(a->device, a->swapchain, &a->image_count, NULL));
    a->images = xcalloc(a->image_count, sizeof *a->images);
    VK_CHECK(vkGetSwapchainImagesKHR(a->device, a->swapchain, &a->image_count, a->images));
    fprintf(stderr, "%s: swapchain of %u images, VkFormat %d, FIFO\n", prog, a->image_count, (int)format.format);
}

static uint32_t memory_type(const struct app *a, uint32_t bits, VkMemoryPropertyFlags want)
{
    VkPhysicalDeviceMemoryProperties mp;

    vkGetPhysicalDeviceMemoryProperties(a->gpu.pd, &mp);
    for (uint32_t i = 0; i < mp.memoryTypeCount; i++)
        if ((bits & (1u << i)) && (mp.memoryTypes[i].propertyFlags & want) == want)
            return i;
    for (uint32_t i = 0; i < mp.memoryTypeCount; i++)
        if (bits & (1u << i))
            return i;
    die(RC_VULKAN, "no memory type fits the render target");
}

/* The GPU draws into an R8G8B8A8_UINT image that is copied byte for byte into each swapchain image. */
static void create_target(struct app *a)
{
    VkImageCreateInfo ici = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
        .imageType = VK_IMAGE_TYPE_2D,
        .format = VK_FORMAT_R8G8B8A8_UINT,
        .extent = { WIDTH, HEIGHT, 1 },
        .mipLevels = 1,
        .arrayLayers = 1,
        .samples = VK_SAMPLE_COUNT_1_BIT,
        .tiling = VK_IMAGE_TILING_OPTIMAL,
        .usage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT,
        .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
        .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED,
    };
    VkMemoryRequirements req;

    VK_CHECK(vkCreateImage(a->device, &ici, NULL, &a->target));
    vkGetImageMemoryRequirements(a->device, a->target, &req);
    VkMemoryAllocateInfo mai = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .allocationSize = req.size,
        .memoryTypeIndex = memory_type(a, req.memoryTypeBits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT),
    };
    VK_CHECK(vkAllocateMemory(a->device, &mai, NULL, &a->target_memory));
    VK_CHECK(vkBindImageMemory(a->device, a->target, a->target_memory, 0));
    VkImageViewCreateInfo vci = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,
        .image = a->target,
        .viewType = VK_IMAGE_VIEW_TYPE_2D,
        .format = VK_FORMAT_R8G8B8A8_UINT,
        .subresourceRange = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1 },
    };
    VK_CHECK(vkCreateImageView(a->device, &vci, NULL, &a->target_view));
}

static VkShaderModule shader_module(const struct app *a, const uint32_t *code, size_t size)
{
    VkShaderModuleCreateInfo ci = { .sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, .codeSize = size, .pCode = code };
    VkShaderModule module;

    VK_CHECK(vkCreateShaderModule(a->device, &ci, NULL, &module));
    return module;
}

static void create_pipeline(struct app *a)
{
    VkAttachmentDescription attachment = {
        .format = VK_FORMAT_R8G8B8A8_UINT,
        .samples = VK_SAMPLE_COUNT_1_BIT,
        .loadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE, /* the triangle covers every pixel */
        .storeOp = VK_ATTACHMENT_STORE_OP_STORE,
        .stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE,
        .stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE,
        .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED,
        .finalLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
    };
    VkAttachmentReference ref = { 0, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL };
    VkSubpassDescription subpass = {
        .pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS,
        .colorAttachmentCount = 1,
        .pColorAttachments = &ref,
    };
    VkSubpassDependency deps[] = {
        { /* the previous frame's copy has read the target */
          .srcSubpass = VK_SUBPASS_EXTERNAL,
          .dstSubpass = 0,
          .srcStageMask = VK_PIPELINE_STAGE_TRANSFER_BIT,
          .dstStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,
          .dstAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT },
        { /* the copy reads what the draw wrote */
          .srcSubpass = 0,
          .dstSubpass = VK_SUBPASS_EXTERNAL,
          .srcStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,
          .dstStageMask = VK_PIPELINE_STAGE_TRANSFER_BIT,
          .srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT,
          .dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT },
    };
    VkRenderPassCreateInfo rpci = {
        .sType = VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO,
        .attachmentCount = 1,
        .pAttachments = &attachment,
        .subpassCount = 1,
        .pSubpasses = &subpass,
        .dependencyCount = sizeof deps / sizeof deps[0],
        .pDependencies = deps,
    };
    VK_CHECK(vkCreateRenderPass(a->device, &rpci, NULL, &a->render_pass));
    VkFramebufferCreateInfo fci = {
        .sType = VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO,
        .renderPass = a->render_pass,
        .attachmentCount = 1,
        .pAttachments = &a->target_view,
        .width = WIDTH,
        .height = HEIGHT,
        .layers = 1,
    };
    VK_CHECK(vkCreateFramebuffer(a->device, &fci, NULL, &a->framebuffer));

    VkPushConstantRange push = { VK_SHADER_STAGE_FRAGMENT_BIT, 0, 2 * sizeof(uint32_t) };
    VkPipelineLayoutCreateInfo plci = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,
        .pushConstantRangeCount = 1,
        .pPushConstantRanges = &push,
    };
    VK_CHECK(vkCreatePipelineLayout(a->device, &plci, NULL, &a->layout));

    VkShaderModule vert = shader_module(a, nonce_vert_spv, sizeof nonce_vert_spv);
    VkShaderModule frag = shader_module(a, nonce_frag_spv, sizeof nonce_frag_spv);
    VkPipelineShaderStageCreateInfo stages[] = {
        { .sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, .stage = VK_SHADER_STAGE_VERTEX_BIT,
          .module = vert, .pName = "main" },
        { .sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, .stage = VK_SHADER_STAGE_FRAGMENT_BIT,
          .module = frag, .pName = "main" },
    };
    VkPipelineVertexInputStateCreateInfo vertex_input = { .sType = VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO };
    VkPipelineInputAssemblyStateCreateInfo assembly = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO,
        .topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST,
    };
    VkViewport viewport = { 0.0f, 0.0f, (float)WIDTH, (float)HEIGHT, 0.0f, 1.0f };
    VkRect2D scissor = { { 0, 0 }, { WIDTH, HEIGHT } };
    VkPipelineViewportStateCreateInfo viewport_state = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO,
        .viewportCount = 1,
        .pViewports = &viewport,
        .scissorCount = 1,
        .pScissors = &scissor,
    };
    VkPipelineRasterizationStateCreateInfo raster = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO,
        .polygonMode = VK_POLYGON_MODE_FILL,
        .cullMode = VK_CULL_MODE_NONE,
        .frontFace = VK_FRONT_FACE_COUNTER_CLOCKWISE,
        .lineWidth = 1.0f,
    };
    VkPipelineMultisampleStateCreateInfo multisample = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO,
        .rasterizationSamples = VK_SAMPLE_COUNT_1_BIT,
    };
    VkPipelineColorBlendAttachmentState blend_attachment = {
        .colorWriteMask = VK_COLOR_COMPONENT_R_BIT | VK_COLOR_COMPONENT_G_BIT | VK_COLOR_COMPONENT_B_BIT |
                          VK_COLOR_COMPONENT_A_BIT,
    };
    VkPipelineColorBlendStateCreateInfo blend = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO,
        .attachmentCount = 1,
        .pAttachments = &blend_attachment,
    };
    VkGraphicsPipelineCreateInfo gpci = {
        .sType = VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO,
        .stageCount = 2,
        .pStages = stages,
        .pVertexInputState = &vertex_input,
        .pInputAssemblyState = &assembly,
        .pViewportState = &viewport_state,
        .pRasterizationState = &raster,
        .pMultisampleState = &multisample,
        .pColorBlendState = &blend,
        .layout = a->layout,
        .renderPass = a->render_pass,
        .subpass = 0,
    };
    VK_CHECK(vkCreateGraphicsPipelines(a->device, VK_NULL_HANDLE, 1, &gpci, NULL, &a->pipeline));
    vkDestroyShaderModule(a->device, vert, NULL);
    vkDestroyShaderModule(a->device, frag, NULL);
}

static void create_commands(struct app *a)
{
    VkCommandPoolCreateInfo pci = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
        .flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,
        .queueFamilyIndex = a->queue_family,
    };
    VK_CHECK(vkCreateCommandPool(a->device, &pci, NULL, &a->pool));
    VkCommandBufferAllocateInfo cai = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
        .commandPool = a->pool,
        .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
        .commandBufferCount = 1,
    };
    VK_CHECK(vkAllocateCommandBuffers(a->device, &cai, &a->cmd));
    /* A present's semaphore wait has no fence. Only acquiring the same image again shows that the
     * presentation engine is done with it, so each swapchain image has its own render-finished
     * semaphore, signalled again only after its image was acquired again: a signal operation needs
     * an unsignalled binary semaphore (VUID-vkQueueSubmit-pSignalSemaphores-00067). The acquire
     * semaphore is reused after the fence wait in render_and_queue(), which completes the wait on
     * it (VUID-vkAcquireNextImageKHR-semaphore-01779). */
    VkSemaphoreCreateInfo sci = { .sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO };
    VK_CHECK(vkCreateSemaphore(a->device, &sci, NULL, &a->acquired));
    a->rendered = xcalloc(a->image_count, sizeof *a->rendered);
    for (uint32_t i = 0; i < a->image_count; i++)
        VK_CHECK(vkCreateSemaphore(a->device, &sci, NULL, &a->rendered[i]));
    VkFenceCreateInfo fci = { .sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO };
    VK_CHECK(vkCreateFence(a->device, &fci, NULL, &a->done));
}

static void record(struct app *a, uint32_t index, uint32_t nonce)
{
    VkCommandBuffer cb = a->cmd;
    VkCommandBufferBeginInfo bi = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
        .flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT,
    };
    VkRenderPassBeginInfo rbi = {
        .sType = VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO,
        .renderPass = a->render_pass,
        .framebuffer = a->framebuffer,
        .renderArea = { { 0, 0 }, { WIDTH, HEIGHT } },
    };
    const uint32_t push[2] = { nonce, a->bgra ? 1u : 0u };
    VkImageMemoryBarrier to_dst = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
        .dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT,
        .oldLayout = VK_IMAGE_LAYOUT_UNDEFINED,
        .newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
        .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
        .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
        .image = a->images[index],
        .subresourceRange = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1 },
    };
    VkImageMemoryBarrier to_present = to_dst;
    to_present.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    to_present.dstAccessMask = 0;
    to_present.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
    to_present.newLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR;
    VkImageCopy region = {
        .srcSubresource = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 },
        .dstSubresource = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 },
        .extent = { WIDTH, HEIGHT, 1 },
    };

    VK_CHECK(vkResetCommandBuffer(cb, 0));
    VK_CHECK(vkBeginCommandBuffer(cb, &bi));
    vkCmdBeginRenderPass(cb, &rbi, VK_SUBPASS_CONTENTS_INLINE);
    vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, a->pipeline);
    vkCmdPushConstants(cb, a->layout, VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof push, push);
    vkCmdDraw(cb, 3, 1, 0, 0);
    vkCmdEndRenderPass(cb);
    /* The transfer stage waits for the acquire semaphore before this layout transition. */
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, NULL, 0, NULL, 1,
                         &to_dst);
    vkCmdCopyImage(cb, a->target, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, a->images[index],
                   VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &region);
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, 0, 0, NULL, 0, NULL,
                         1, &to_present);
    VK_CHECK(vkEndCommandBuffer(cb));
}

/* Renders the nonce's image and queues it for presentation. Returns once the GPU work is complete. */
static void render_and_queue(struct app *a, uint32_t nonce)
{
    uint32_t index;
    VkResult r = vkAcquireNextImageKHR(a->device, a->swapchain, TIMEOUT_NS, a->acquired, VK_NULL_HANDLE, &index);

    if (r != VK_SUCCESS && r != VK_SUBOPTIMAL_KHR)
        die(RC_VULKAN, "vkAcquireNextImageKHR: %s (%d)", vk_result_name(r), (int)r);
    record(a, index, nonce);
    const VkPipelineStageFlags wait_stage = VK_PIPELINE_STAGE_TRANSFER_BIT;
    VkSubmitInfo si = {
        .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
        .waitSemaphoreCount = 1,
        .pWaitSemaphores = &a->acquired,
        .pWaitDstStageMask = &wait_stage,
        .commandBufferCount = 1,
        .pCommandBuffers = &a->cmd,
        .signalSemaphoreCount = 1,
        .pSignalSemaphores = &a->rendered[index],
    };
    VK_CHECK(vkQueueSubmit(a->queue, 1, &si, a->done));
    VkPresentInfoKHR pi = {
        .sType = VK_STRUCTURE_TYPE_PRESENT_INFO_KHR,
        .waitSemaphoreCount = 1,
        .pWaitSemaphores = &a->rendered[index],
        .swapchainCount = 1,
        .pSwapchains = &a->swapchain,
        .pImageIndices = &index,
    };
    r = vkQueuePresentKHR(a->queue, &pi);
    if (r != VK_SUCCESS && r != VK_SUBOPTIMAL_KHR)
        die(RC_VULKAN, "vkQueuePresentKHR: %s (%d)", vk_result_name(r), (int)r);
    VK_CHECK(vkWaitForFences(a->device, 1, &a->done, VK_TRUE, TIMEOUT_NS));
    VK_CHECK(vkResetFences(a->device, 1, &a->done));
}

/* ---- X11 present & readback ---- */

/* An image as pixel_hash() gives it: R in bits 0-7, G in 8-15, B in 16-23. */
typedef uint32_t image_fn(uint32_t x, uint32_t y, uint32_t nonce);

/* Number of the window's pixels whose RGB, read with GetImage, differs from rgb(x, y, nonce). */
static uint32_t window_mismatch(struct app *a, image_fn *rgb, uint32_t nonce)
{
    xcb_generic_error_t *err = NULL;
    xcb_get_image_reply_t *img = xcb_get_image_reply(
        a->conn, xcb_get_image(a->conn, XCB_IMAGE_FORMAT_Z_PIXMAP, a->window, 0, 0, WIDTH, HEIGHT, UINT32_MAX), &err);

    if (!img)
        die(RC_DISPLAY, "GetImage of the window failed with X error %u", err ? (unsigned)err->error_code : 0u);
    if (xcb_get_image_data_length(img) != (int)(WIDTH * HEIGHT * 4))
        die(RC_UNSUPPORTED, "GetImage returned %d bytes for the window, not %u", xcb_get_image_data_length(img),
            WIDTH * HEIGHT * 4);
    const uint8_t *p = xcb_get_image_data(img);
    uint32_t wrong = 0;
    for (uint32_t y = 0; y < HEIGHT; y++) {
        for (uint32_t x = 0; x < WIDTH; x++, p += 4) {
            uint32_t v = a->msb_first ? (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3]
                                      : (uint32_t)p[3] << 24 | (uint32_t)p[2] << 16 | (uint32_t)p[1] << 8 | p[0];
            uint32_t h = rgb(x, y, nonce);

            wrong += ((v >> a->shift[0]) & 0xff) != (h & 0xff) || ((v >> a->shift[1]) & 0xff) != ((h >> 8) & 0xff) ||
                     ((v >> a->shift[2]) & 0xff) != ((h >> 16) & 0xff);
        }
    }
    free(img);
    return wrong;
}

static uint32_t sentinel(uint32_t x, uint32_t y, uint32_t nonce)
{
    (void)x;
    (void)y;
    (void)nonce;
    return SENTINEL_RGB;
}

/* Fills the window with the sentinel colour and reads it back until it shows exactly that, for at
 * most 10 s. The fill and GetImage travel on one connection, so the X server runs them in order;
 * an older write that lands in between, such as an Expose repaint, costs one more round. */
static void show_sentinel(struct app *a)
{
    const xcb_rectangle_t all = { 0, 0, WIDTH, HEIGHT };
    const uint64_t start = monotonic_ns();

    for (;;) {
        xcb_poly_fill_rectangle(a->conn, a->window, a->sentinel_gc, 1, &all);
        const uint32_t wrong = window_mismatch(a, sentinel, 0);

        if (wrong == 0)
            return;
        if (monotonic_ns() - start > TIMEOUT_NS)
            die(RC_NOT_SHOWN, "the window did not show the sentinel colour within 10 s: %u of %u pixels differ",
                wrong, WIDTH * HEIGHT);
        xcb_generic_event_t *ev = next_event(a, 5);
        if (ev)
            handle_event(a, ev);
    }
}

/* Reads the window back until it shows exactly the image of the nonce, for at most 10 s. Returns
 * false if an Expose event arrived first: the X server may have repainted part of the window. */
static bool await_frame(struct app *a, uint32_t nonce, bool verbose)
{
    const uint64_t start = monotonic_ns();
    uint32_t wrong;

    while ((wrong = window_mismatch(a, pixel_hash, nonce)) != 0) {
        if (monotonic_ns() - start > TIMEOUT_NS)
            die(RC_NOT_SHOWN, "the window did not show the image of nonce %u within 10 s: %u of %u pixels differ",
                nonce, wrong, WIDTH * HEIGHT);
        /* Wakes up for an X event, and after 5 ms at the latest to read the window again. */
        xcb_generic_event_t *ev = next_event(a, 5);
        if (ev && handle_event(a, ev))
            return false;
    }
    if (verbose)
        fprintf(stderr, "%s: the window shows the image of nonce %u, %.1f ms after the GPU finished\n", prog, nonce,
                (double)(monotonic_ns() - start) / 1e6);
    return true;
}

/* Renders and presents the nonce's image, and returns once GetImage returns exactly that image for
 * the window. An Expose event repaints the window's background, so the frame is presented again.
 * Prints nothing unless verbose. */
static void render_until_shown(struct app *a, uint32_t nonce, bool verbose)
{
    for (int attempt = 1;; attempt++) {
        render_and_queue(a, nonce);
        if (await_frame(a, nonce, verbose))
            return;
        if (attempt == 10)
            die(RC_WINDOW, "the window was exposed during each of 10 presents of nonce %u", nonce);
        if (verbose)
            fprintf(stderr, "%s: presenting nonce %u again after an Expose event\n", prog, nonce);
    }
}

/* Shows the sentinel, then renders and presents the nonce's image, and returns once GetImage
 * returns exactly that image for the window. Then the X server has this very frame: the window
 * showed the sentinel after every earlier frame, and no nonce's image equals the sentinel. The
 * events queued before are handled first and their Expose events dropped: this frame covers the
 * whole window, and a stale Expose must not repaint it after PRESENTED. */
static void present_x11(struct app *a, uint32_t nonce)
{
    xcb_generic_event_t *ev;
    while ((ev = next_event(a, 0)))
        handle_event(a, ev);
    show_sentinel(a);
    render_until_shown(a, nonce, true);
    xcb_get_geometry_reply_t *g = xcb_get_geometry_reply(a->conn, xcb_get_geometry(a->conn, a->window), NULL);
    if (!g)
        die(RC_DISPLAY, "GetGeometry failed");
    if ((uint32_t)g->width != WIDTH || (uint32_t)g->height != HEIGHT)
        die(RC_WINDOW, "the window is %ux%u, not %ux%u", (unsigned)g->width, (unsigned)g->height, WIDTH, HEIGHT);
    free(g);
}

/* ---- Wayland present ---- */

static void present_wayland(struct app *a, uint32_t nonce)
{
    wl_dispatch_pending_checked(a);
    a->wl_fb_state = FB_PENDING;
    a->wl_feedback = wp_presentation_feedback(a->wp_presentation, a->wl_surface);
    wp_presentation_feedback_add_listener(a->wl_feedback, &feedback_listener, a);
    render_and_queue(a, nonce);
    const uint64_t done_ns = monotonic_ns();
    if (wl_display_flush(a->wl_display) < 0 && errno != EAGAIN)
        die(RC_DISPLAY, "lost the Wayland connection");

    while (a->wl_fb_state == FB_PENDING) {
        wl_dispatch_pending_checked(a);
        if (a->wl_fb_state != FB_PENDING)
            break;
        if (monotonic_ns() - done_ns > TIMEOUT_NS)
            die(RC_NOT_SHOWN, "the compositor did not present nonce %u within 10 s", nonce);
        wl_step_events(a, 50);
    }
    wp_presentation_feedback_destroy(a->wl_feedback);
    a->wl_feedback = NULL;
    if (a->wl_fb_state == FB_DISCARDED)
        die(RC_NOT_SHOWN, "the compositor discarded the frame of nonce %u", nonce);
    fprintf(stderr, "%s: the compositor presented nonce %u, %.1f ms after the GPU finished\n", prog, nonce,
            (double)(monotonic_ns() - done_ns) / 1e6);
}

/* ---- stdin ACK protocol ---- */

/* An ACK must answer a PRESENTED line; earlier input could acknowledge a frame nobody captured. */
static void refuse_early_input(struct app *a, uint32_t nonce)
{
    struct pollfd p = { .fd = STDIN_FILENO, .events = POLLIN };
    char c;

    if (a->in_len == 0) {
        int ready = poll(&p, 1, 0);

        if (ready < 0)
            die(RC_STDIN, "poll: %s", strerror(errno));
        if (ready == 0)
            return;
        if (read(STDIN_FILENO, &c, 1) == 0)
            die(RC_STDIN, "stdin is closed; each PRESENTED line needs an ACK line in reply");
    }
    die(RC_STDIN, "input arrived before PRESENTED nonce=%u; send one ACK after each PRESENTED line", nonce);
}

static bool consume_ack_line(struct app *a)
{
    for (;;) {
        char *nl = memchr(a->in, '\n', a->in_len);

        if (!nl)
            return false;
        size_t len = (size_t)(nl - a->in), used = len + 1;

        if (len && a->in[len - 1] == '\r')
            len--;
        bool ack = len == 3 && memcmp(a->in, "ACK", 3) == 0;
        if (!ack)
            fprintf(stderr, "%s: ignoring input \"%.*s\" while waiting for ACK\n", prog, (int)len, a->in);
        memmove(a->in, a->in + used, a->in_len - used);
        a->in_len -= used;
        if (ack)
            return true;
    }
}

static void read_stdin_chunk(struct app *a, uint32_t nonce)
{
    ssize_t n = read(STDIN_FILENO, a->in + a->in_len, sizeof a->in - a->in_len);

    if (n == 0)
        die(RC_STDIN, "stdin closed before the ACK for nonce %u", nonce);
    if (n < 0 && errno != EINTR)
        die(RC_STDIN, "read: %s", strerror(errno));
    if (n > 0)
        a->in_len += (size_t)n;
}

static void wait_for_ack_wayland(struct app *a, uint32_t nonce)
{
    for (;;) {
        if (consume_ack_line(a))
            return;
        if (a->in_len == sizeof a->in)
            die(RC_STDIN, "input line longer than %zu bytes", sizeof a->in);
        wl_dispatch_pending_checked(a);
        while (wl_display_prepare_read(a->wl_display) != 0)
            wl_dispatch_pending_checked(a);
        if (wl_display_flush(a->wl_display) < 0 && errno != EAGAIN) {
            wl_display_cancel_read(a->wl_display);
            die(RC_DISPLAY, "lost the Wayland connection");
        }
        struct pollfd p[2] = {
            { .fd = STDIN_FILENO, .events = POLLIN },
            { .fd = wl_display_get_fd(a->wl_display), .events = POLLIN },
        };
        int r = poll(p, 2, 200);
        if (r > 0 && (p[1].revents & POLLIN)) {
            if (wl_display_read_events(a->wl_display) < 0)
                die(RC_DISPLAY, "lost the Wayland connection");
            wl_dispatch_pending_checked(a);
        } else {
            wl_display_cancel_read(a->wl_display);
            if (r > 0 && (p[1].revents & (POLLERR | POLLHUP)))
                die(RC_DISPLAY, "lost the Wayland connection");
        }
        if (r < 0) {
            if (errno == EINTR)
                continue;
            die(RC_STDIN, "poll: %s", strerror(errno));
        }
        if (wl_display_get_error(a->wl_display) != 0)
            die(RC_DISPLAY, "lost the Wayland connection");
        if (p[0].revents)
            read_stdin_chunk(a, nonce);
    }
}

static void wait_for_ack_x11(struct app *a, uint32_t nonce)
{
    for (;;) {
        if (consume_ack_line(a))
            return;
        if (a->in_len == sizeof a->in)
            die(RC_STDIN, "input line longer than %zu bytes", sizeof a->in);

        bool redraw = false;
        xcb_generic_event_t *ev;
        while ((ev = next_event(a, 0)))
            redraw |= handle_event(a, ev);
        if (redraw) {
            /* Until the ACK the window must keep the frame announced as PRESENTED: repaint that
             * frame, without the sentinel, and print nothing. */
            render_until_shown(a, nonce, false);
            continue;
        }
        /* The WSI threads share this X connection and may queue our events, so look again within 200 ms. */
        struct pollfd p[2] = {
            { .fd = STDIN_FILENO, .events = POLLIN },
            { .fd = xcb_get_file_descriptor(a->conn), .events = POLLIN },
        };
        if (poll(p, 2, 200) < 0) {
            if (errno == EINTR)
                continue;
            die(RC_STDIN, "poll: %s", strerror(errno));
        }
        if (p[0].revents)
            read_stdin_chunk(a, nonce);
    }
}

static void destroy(struct app *a)
{
    VK_CHECK(vkDeviceWaitIdle(a->device));
    vkDestroyFence(a->device, a->done, NULL);
    for (uint32_t i = 0; i < a->image_count; i++)
        vkDestroySemaphore(a->device, a->rendered[i], NULL);
    free(a->rendered);
    vkDestroySemaphore(a->device, a->acquired, NULL);
    vkDestroyCommandPool(a->device, a->pool, NULL);
    vkDestroyPipeline(a->device, a->pipeline, NULL);
    vkDestroyPipelineLayout(a->device, a->layout, NULL);
    vkDestroyFramebuffer(a->device, a->framebuffer, NULL);
    vkDestroyRenderPass(a->device, a->render_pass, NULL);
    vkDestroyImageView(a->device, a->target_view, NULL);
    vkDestroyImage(a->device, a->target, NULL);
    vkFreeMemory(a->device, a->target_memory, NULL);
    vkDestroySwapchainKHR(a->device, a->swapchain, NULL);
    vkDestroyDevice(a->device, NULL);
    vkDestroySurfaceKHR(a->instance, a->surface, NULL);
    vkDestroyInstance(a->instance, NULL);
    free(a->images);
    if (a->wayland) {
        if (a->wl_feedback)
            wp_presentation_feedback_destroy(a->wl_feedback);
        if (a->xdg_toplevel)
            xdg_toplevel_destroy(a->xdg_toplevel);
        if (a->xdg_surface)
            xdg_surface_destroy(a->xdg_surface);
        if (a->wl_surface)
            wl_surface_destroy(a->wl_surface);
        if (a->wp_presentation)
            wp_presentation_destroy(a->wp_presentation);
        if (a->xdg_wm_base)
            xdg_wm_base_destroy(a->xdg_wm_base);
        if (a->wl_compositor)
            wl_compositor_destroy(a->wl_compositor);
        if (a->wl_registry)
            wl_registry_destroy(a->wl_registry);
        wl_display_disconnect(a->wl_display);
    } else {
        xcb_free_gc(a->conn, a->sentinel_gc);
        xcb_destroy_window(a->conn, a->window);
        xcb_disconnect(a->conn);
    }
}

__attribute__((noreturn))
static void usage(FILE *out, int rc)
{
    fprintf(out, "usage: %s [--driver anv|nvk|radv] [--wayland] NONCE...\n"
                 "       %s --expect NONCE > expected.ppm\n"
                 "NONCE is a decimal number from 0 to 4294967295, and adjacent nonces must differ. For\n"
                 "each nonce the program draws the\n"
                 "nonce's 256x128 image with RADV, presents it in an X11 window, prints\n"
                 "\"PRESENTED nonce=NONCE\" once the window shows it, and waits for a line \"ACK\" on\n"
                 "stdin. --expect writes the same image, computed on the CPU, as a binary PPM. Run with\n"
                 "MESA_VK_WSI_DEBUG=sw for CPU presentation. --wayland presents in a Wayland window\n"
                 "instead and prints PRESENTED once the compositor reports the frame presented.\n"
                 "--driver selects the native Mesa Vulkan driver: radv (default, 0x1002), anv (Intel,\n"
                 "0x8086), or nvk (NVIDIA, 0x10de).\n",
            prog, prog);
    exit(rc);
}

static const struct driver_spec *parse_driver(const char *arg)
{
    if (strcmp(arg, RADV.flag) == 0)
        return &RADV;
    if (strcmp(arg, ANV.flag) == 0)
        return &ANV;
    if (strcmp(arg, NVK.flag) == 0)
        return &NVK;
    return NULL;
}

int main(int argc, char **argv)
{
    uint32_t nonce;

    if (argc == 2 && (strcmp(argv[1], "--help") == 0 || strcmp(argv[1], "-h") == 0))
        usage(stdout, 0);
    if (argc >= 2 && strcmp(argv[1], "--expect") == 0) {
        if (argc != 3 || !parse_nonce(argv[2], &nonce))
            usage(stderr, RC_USAGE);
        write_expected(nonce);
        return 0;
    }

    const struct driver_spec *spec = &RADV;
    bool have_driver = false;
    bool wayland = false;
    int argi = 1;

    while (argi < argc) {
        if (strcmp(argv[argi], "--driver") == 0) {
            if (have_driver || argi + 1 >= argc)
                usage(stderr, RC_USAGE);
            spec = parse_driver(argv[argi + 1]);
            if (!spec)
                usage(stderr, RC_USAGE);
            have_driver = true;
            argi += 2;
        } else if (strcmp(argv[argi], "--wayland") == 0) {
            if (wayland)
                usage(stderr, RC_USAGE);
            wayland = true;
            argi += 1;
        } else {
            break;
        }
    }

    int count = argc - argi;
    if (count < 1)
        usage(stderr, RC_USAGE);
    uint32_t *nonces = xcalloc((size_t)count, sizeof *nonces);
    for (int i = 0; i < count; i++) {
        if (!parse_nonce(argv[argi + i], &nonces[i]))
            usage(stderr, RC_USAGE);
        /* The window still shows the previous frame, which would already match a repeated nonce. */
        if (i > 0 && nonces[i] == nonces[i - 1])
            die(RC_USAGE, "nonce %u follows itself at position %d; adjacent nonces must differ", nonces[i], i + 1);
    }

    setvbuf(stdout, NULL, _IOLBF, 0);
    struct app a = { .wayland = wayland };
    a.instance = create_instance(a.wayland);
    a.gpu = select_driver(a.instance, spec);
    print_device(&a.gpu);
    if (a.wayland) {
        create_wayland_window(&a);
        VkWaylandSurfaceCreateInfoKHR wci = {
            .sType = VK_STRUCTURE_TYPE_WAYLAND_SURFACE_CREATE_INFO_KHR,
            .display = a.wl_display,
            .surface = a.wl_surface,
        };
        VK_CHECK(vkCreateWaylandSurfaceKHR(a.instance, &wci, NULL, &a.surface));
    } else {
        create_x11_window(&a);
        VkXcbSurfaceCreateInfoKHR sci = {
            .sType = VK_STRUCTURE_TYPE_XCB_SURFACE_CREATE_INFO_KHR,
            .connection = a.conn,
            .window = a.window,
        };
        VK_CHECK(vkCreateXcbSurfaceKHR(a.instance, &sci, NULL, &a.surface));
    }
    create_device(&a);
    create_swapchain(&a);
    create_target(&a);
    create_pipeline(&a);
    create_commands(&a);
    if (a.wayland)
        printf("WINDOW wayland width=%u height=%u\n", WIDTH, HEIGHT);
    else
        printf("WINDOW id=0x%08x width=%u height=%u\n", a.window, WIDTH, HEIGHT);
    for (int i = 0; i < count; i++) {
        if (a.wayland)
            present_wayland(&a, nonces[i]);
        else
            present_x11(&a, nonces[i]);
        refuse_early_input(&a, nonces[i]);
        printf("PRESENTED nonce=%u\n", nonces[i]);
        fflush(stdout);
        if (a.wayland)
            wait_for_ack_wayland(&a, nonces[i]);
        else
            wait_for_ack_x11(&a, nonces[i]);
    }
    destroy(&a);
    free(nonces);
    return 0;
}
