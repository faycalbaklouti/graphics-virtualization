// SPDX-License-Identifier: MIT
// Guest Wayland client for the Xen cross-domain test: one xdg_toplevel filled with one
// colour, made from wp_single_pixel_buffer_manager_v1 and wp_viewporter. It creates no
// shared-memory pool and passes no file descriptor, so the transport needs neither a
// host-visible window nor a buffer export: the host compositor produces every pixel.
// After the compositor's frame callback it prints SMOKE_SURFACE_PRESENTED and keeps the
// surface mapped until a line containing ACK arrives on stdin or the timeout expires, so
// the host can take its screenshot first.
//   solid-surface-client RRGGBB [ACK_TIMEOUT_SECONDS]
#define _GNU_SOURCE
#include <errno.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>

#include "single-pixel-buffer-v1-client-protocol.h"
#include "viewporter-client-protocol.h"
#include "xdg-shell-client-protocol.h"

enum { SURFACE_W = 256, SURFACE_H = 128 };

struct client {
    struct wl_display *display;
    struct wl_compositor *compositor;
    struct xdg_wm_base *wm_base;
    struct wp_viewporter *viewporter;
    struct wp_single_pixel_buffer_manager_v1 *pixels;
    int configured;
    int frame_done;
    int closed;
    char globals[2048];
};

static void registry_global(void *data, struct wl_registry *registry, uint32_t name,
                            const char *interface, uint32_t version)
{
    struct client *c = data;
    size_t used = strlen(c->globals);
    snprintf(c->globals + used, sizeof(c->globals) - used, "%s%s", used ? " " : "", interface);
    if (strcmp(interface, wl_compositor_interface.name) == 0 && version >= 4)
        c->compositor = wl_registry_bind(registry, name, &wl_compositor_interface, 4);
    else if (strcmp(interface, xdg_wm_base_interface.name) == 0)
        c->wm_base = wl_registry_bind(registry, name, &xdg_wm_base_interface, 1);
    else if (strcmp(interface, wp_viewporter_interface.name) == 0)
        c->viewporter = wl_registry_bind(registry, name, &wp_viewporter_interface, 1);
    else if (strcmp(interface, wp_single_pixel_buffer_manager_v1_interface.name) == 0)
        c->pixels = wl_registry_bind(registry, name,
                                     &wp_single_pixel_buffer_manager_v1_interface, 1);
}

static void registry_global_remove(void *data, struct wl_registry *registry, uint32_t name)
{
    (void)data, (void)registry, (void)name;
}

static const struct wl_registry_listener registry_listener = {
    .global = registry_global, .global_remove = registry_global_remove};

static void wm_base_ping(void *data, struct xdg_wm_base *wm_base, uint32_t serial)
{
    (void)data;
    xdg_wm_base_pong(wm_base, serial);
}

static const struct xdg_wm_base_listener wm_base_listener = {.ping = wm_base_ping};

static void xdg_surface_configure(void *data, struct xdg_surface *xdg_surface, uint32_t serial)
{
    struct client *c = data;
    xdg_surface_ack_configure(xdg_surface, serial);
    c->configured = 1;
}

static const struct xdg_surface_listener xdg_surface_listener = {
    .configure = xdg_surface_configure};

static void toplevel_configure(void *data, struct xdg_toplevel *toplevel, int32_t w, int32_t h,
                               struct wl_array *states)
{
    (void)data, (void)toplevel, (void)w, (void)h, (void)states;
}

static void toplevel_close(void *data, struct xdg_toplevel *toplevel)
{
    struct client *c = data;
    (void)toplevel;
    c->closed = 1;
}

// Bound at version 1, so only these two events can arrive.
static const struct xdg_toplevel_listener toplevel_listener = {
    .configure = toplevel_configure, .close = toplevel_close};

static void frame_done(void *data, struct wl_callback *callback, uint32_t time)
{
    struct client *c = data;
    (void)time;
    wl_callback_destroy(callback);
    c->frame_done = 1;
}

static const struct wl_callback_listener frame_listener = {.done = frame_done};

static long elapsed_ms(const struct timespec *start)
{
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (now.tv_sec - start->tv_sec) * 1000 + (now.tv_nsec - start->tv_nsec) / 1000000;
}

// Dispatches Wayland events until *flag is set (returns 1), a line containing ACK is
// read from stdin when watch_stdin is set (returns 1), or timeout_ms passes (0).
static int dispatch_until(struct client *c, const int *flag, int watch_stdin, int timeout_ms)
{
    struct timespec start;
    clock_gettime(CLOCK_MONOTONIC, &start);
    while (!(flag && *flag) && !c->closed) {
        if (wl_display_prepare_read(c->display) != 0) {
            if (wl_display_dispatch_pending(c->display) < 0)
                return 0;
            continue;
        }
        wl_display_flush(c->display);
        long remaining = timeout_ms - elapsed_ms(&start);
        if (remaining <= 0) {
            wl_display_cancel_read(c->display);
            return 0;
        }
        struct pollfd fds[2] = {{wl_display_get_fd(c->display), POLLIN, 0}, {0, POLLIN, 0}};
        int ready = poll(fds, watch_stdin ? 2 : 1, (int)remaining);
        if (ready < 0 && errno != EINTR) {
            wl_display_cancel_read(c->display);
            return 0;
        }
        if (ready > 0 && (fds[0].revents & POLLIN)) {
            if (wl_display_read_events(c->display) < 0)
                return 0;
        } else {
            wl_display_cancel_read(c->display);
        }
        if (wl_display_dispatch_pending(c->display) < 0)
            return 0;
        if (watch_stdin && ready > 0 && (fds[1].revents & (POLLIN | POLLHUP))) {
            char line[128];
            ssize_t n = read(0, line, sizeof(line) - 1);
            if (n <= 0)
                return 0;
            line[n] = '\0';
            if (strstr(line, "ACK"))
                return 1;
        }
    }
    return flag && *flag;
}

int main(int argc, char **argv)
{
    if (argc < 2 || argc > 3 || strlen(argv[1]) != 6 ||
        strspn(argv[1], "0123456789abcdefABCDEF") != 6) {
        fprintf(stderr, "usage: solid-surface-client RRGGBB [ACK_TIMEOUT_SECONDS]\n");
        return 2;
    }
    uint32_t color = (uint32_t)strtoul(argv[1], NULL, 16);
    int ack_timeout_s = argc > 2 ? atoi(argv[2]) : 120;
    struct client c = {0};

    setvbuf(stdout, NULL, _IOLBF, 0);
    c.display = wl_display_connect(NULL);
    if (!c.display) {
        printf("CLIENT cannot connect to WAYLAND_DISPLAY\n");
        return 2;
    }
    struct wl_registry *registry = wl_display_get_registry(c.display);
    wl_registry_add_listener(registry, &registry_listener, &c);
    wl_display_roundtrip(c.display);
    printf("CLIENT globals: %s\n", c.globals);
    if (!c.compositor || !c.wm_base || !c.viewporter || !c.pixels) {
        printf("CLIENT missing wl_compositor v4 / xdg_wm_base / wp_viewporter / "
               "wp_single_pixel_buffer_manager_v1\n");
        return 2;
    }
    xdg_wm_base_add_listener(c.wm_base, &wm_base_listener, &c);
    struct wl_surface *surface = wl_compositor_create_surface(c.compositor);
    struct xdg_surface *xdg_surface = xdg_wm_base_get_xdg_surface(c.wm_base, surface);
    xdg_surface_add_listener(xdg_surface, &xdg_surface_listener, &c);
    struct xdg_toplevel *toplevel = xdg_surface_get_toplevel(xdg_surface);
    xdg_toplevel_add_listener(toplevel, &toplevel_listener, &c);
    xdg_toplevel_set_title(toplevel, "virtgpu-xen-frame");
    wl_surface_commit(surface);
    if (!dispatch_until(&c, &c.configured, 0, 30000)) {
        printf("CLIENT no xdg_surface.configure within 30 s\n");
        return 3;
    }

    // Each channel repeats its byte four times, so the compositor's conversion back to
    // eight bits per channel is exact.
    struct wl_buffer *buffer = wp_single_pixel_buffer_manager_v1_create_u32_rgba_buffer(
        c.pixels, (color >> 16 & 0xff) * UINT32_C(0x01010101),
        (color >> 8 & 0xff) * UINT32_C(0x01010101), (color & 0xff) * UINT32_C(0x01010101),
        UINT32_MAX);
    struct wp_viewport *viewport = wp_viewporter_get_viewport(c.viewporter, surface);
    wp_viewport_set_destination(viewport, SURFACE_W, SURFACE_H);
    wl_surface_attach(surface, buffer, 0, 0);
    wl_surface_damage_buffer(surface, 0, 0, 1, 1);
    wl_callback_add_listener(wl_surface_frame(surface), &frame_listener, &c);
    wl_surface_commit(surface);
    if (!dispatch_until(&c, &c.frame_done, 0, 30000)) {
        printf("CLIENT no frame callback within 30 s\n");
        return 4;
    }
    printf("SMOKE_SURFACE_PRESENTED mode=solid size=%dx%d color=%06x\n", SURFACE_W, SURFACE_H,
           (unsigned)color);
    int acked = dispatch_until(&c, NULL, 1, ack_timeout_s * 1000);
    printf("CLIENT solid done host_ack=%s\n", acked ? "yes" : "no");
    wl_display_disconnect(c.display);
    return acked ? 0 : 5;
}
