// Wayland client that shows pattern.h in one xdg_toplevel, either from a CPU-filled
// wl_shm buffer ("shm", marker A) or rendered by Mesa through EGL ("egl", marker B;
// with LIBGL_ALWAYS_SOFTWARE=1 that is llvmpipe, which hands frames over as wl_shm).
// After the compositor's frame callback it prints SMOKE_SURFACE_PRESENTED and keeps
// the surface mapped until a line containing ACK arrives on stdin or the timeout
// (seconds, argv[2]) expires, so the host can take its screenshot first.
#define _GNU_SOURCE
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include <wayland-egl.h>

#include "xdg-shell-client-protocol.h"
#define PATTERN_WITH_GL
#include "pattern.h"

struct client {
    struct wl_display *display;
    struct wl_compositor *compositor;
    struct wl_shm *shm;
    struct xdg_wm_base *wm_base;
    struct wl_surface *surface;
    struct xdg_surface *xdg_surface;
    struct xdg_toplevel *toplevel;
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
    else if (strcmp(interface, wl_shm_interface.name) == 0)
        c->shm = wl_registry_bind(registry, name, &wl_shm_interface, 1);
    else if (strcmp(interface, xdg_wm_base_interface.name) == 0)
        c->wm_base = wl_registry_bind(registry, name, &xdg_wm_base_interface, 1);
}

static void registry_global_remove(void *data, struct wl_registry *registry, uint32_t name)
{
    (void)data, (void)registry, (void)name;
}

static const struct wl_registry_listener registry_listener = {registry_global,
                                                              registry_global_remove};

static void wm_base_ping(void *data, struct xdg_wm_base *wm_base, uint32_t serial)
{
    (void)data;
    xdg_wm_base_pong(wm_base, serial);
}

static const struct xdg_wm_base_listener wm_base_listener = {wm_base_ping};

static void xdg_surface_configure(void *data, struct xdg_surface *xdg_surface, uint32_t serial)
{
    struct client *c = data;
    xdg_surface_ack_configure(xdg_surface, serial);
    c->configured = 1;
}

static const struct xdg_surface_listener xdg_surface_listener = {xdg_surface_configure};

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

static void toplevel_configure_bounds(void *data, struct xdg_toplevel *toplevel, int32_t w,
                                      int32_t h)
{
    (void)data, (void)toplevel, (void)w, (void)h;
}

static void toplevel_wm_capabilities(void *data, struct xdg_toplevel *toplevel,
                                     struct wl_array *caps)
{
    (void)data, (void)toplevel, (void)caps;
}

static const struct xdg_toplevel_listener toplevel_listener = {
    toplevel_configure, toplevel_close, toplevel_configure_bounds, toplevel_wm_capabilities};

static void frame_done(void *data, struct wl_callback *callback, uint32_t time)
{
    struct client *c = data;
    (void)time;
    wl_callback_destroy(callback);
    c->frame_done = 1;
}

static const struct wl_callback_listener frame_listener = {frame_done};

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

static int attach_shm_pattern(struct client *c, uint32_t marker)
{
    const int stride = PATTERN_W * 4, size = stride * PATTERN_H;
    int fd = memfd_create("shm-pattern", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, size) != 0)
        return -1;
    uint32_t *pixels = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (pixels == MAP_FAILED)
        return -1;
    for (int y = 0; y < PATTERN_H; y++)
        for (int x = 0; x < PATTERN_W; x++)
            pixels[y * PATTERN_W + x] = pattern_xrgb(x, y, marker);
    munmap(pixels, size);
    struct wl_shm_pool *pool = wl_shm_create_pool(c->shm, fd, size);
    struct wl_buffer *buffer = wl_shm_pool_create_buffer(pool, 0, PATTERN_W, PATTERN_H, stride,
                                                         WL_SHM_FORMAT_XRGB8888);
    wl_shm_pool_destroy(pool);
    close(fd);
    wl_surface_attach(c->surface, buffer, 0, 0);
    wl_surface_damage_buffer(c->surface, 0, 0, PATTERN_W, PATTERN_H);
    wl_callback_add_listener(wl_surface_frame(c->surface), &frame_listener, c);
    wl_surface_commit(c->surface);
    return 0;
}

static int swap_egl_pattern(struct client *c, uint32_t marker)
{
    EGLDisplay dpy = eglGetPlatformDisplay(EGL_PLATFORM_WAYLAND_KHR, c->display, NULL);
    EGLint major, minor, count;
    if (dpy == EGL_NO_DISPLAY || !eglInitialize(dpy, &major, &minor))
        return -1;
    const EGLint config_attribs[] = {EGL_SURFACE_TYPE, EGL_WINDOW_BIT, EGL_RED_SIZE, 8,
                                     EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 0,
                                     EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT, EGL_NONE};
    const EGLint context_attribs[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    EGLConfig config;
    if (!eglBindAPI(EGL_OPENGL_ES_API) ||
        !eglChooseConfig(dpy, config_attribs, &config, 1, &count) || count < 1)
        return -1;
    EGLContext ctx = eglCreateContext(dpy, config, EGL_NO_CONTEXT, context_attribs);
    struct wl_egl_window *window = wl_egl_window_create(c->surface, PATTERN_W, PATTERN_H);
    EGLSurface surface = eglCreatePlatformWindowSurface(dpy, config, window, NULL);
    if (ctx == EGL_NO_CONTEXT || surface == EGL_NO_SURFACE ||
        !eglMakeCurrent(dpy, surface, surface, ctx))
        return -1;
    printf("CLIENT egl %d.%d vendor='%s' renderer='%s' version='%s'\n", major, minor,
           (const char *)glGetString(GL_VENDOR), (const char *)glGetString(GL_RENDERER),
           (const char *)glGetString(GL_VERSION));
    pattern_draw_gl(marker);
    wl_callback_add_listener(wl_surface_frame(c->surface), &frame_listener, c);
    return eglSwapBuffers(dpy, surface) ? 0 : -1;
}

int main(int argc, char **argv)
{
    const char *mode = argc > 1 ? argv[1] : "shm";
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
    if (!c.compositor || !c.shm || !c.wm_base) {
        printf("CLIENT missing wl_compositor v4 / wl_shm / xdg_wm_base\n");
        return 2;
    }
    xdg_wm_base_add_listener(c.wm_base, &wm_base_listener, &c);
    c.surface = wl_compositor_create_surface(c.compositor);
    c.xdg_surface = xdg_wm_base_get_xdg_surface(c.wm_base, c.surface);
    xdg_surface_add_listener(c.xdg_surface, &xdg_surface_listener, &c);
    c.toplevel = xdg_surface_get_toplevel(c.xdg_surface);
    xdg_toplevel_add_listener(c.toplevel, &toplevel_listener, &c);
    xdg_toplevel_set_title(c.toplevel, "virtgpu-kvm-smoke");
    wl_surface_commit(c.surface);
    if (!dispatch_until(&c, &c.configured, 0, 30000)) {
        printf("CLIENT no xdg_surface.configure within 30 s\n");
        return 3;
    }

    int egl = strcmp(mode, "egl") == 0;
    uint32_t marker = egl ? PATTERN_MARKER_B : PATTERN_MARKER_A;
    int rc = egl ? swap_egl_pattern(&c, marker) : attach_shm_pattern(&c, marker);
    if (rc != 0) {
        printf("CLIENT %s buffer setup failed (egl error 0x%x)\n", mode, eglGetError());
        return 3;
    }
    if (!dispatch_until(&c, &c.frame_done, 0, 30000)) {
        printf("CLIENT no frame callback within 30 s\n");
        return 4;
    }
    printf("SMOKE_SURFACE_PRESENTED mode=%s size=%dx%d pattern_fnv1a64=%016llx marker=%06x\n",
           mode, PATTERN_W, PATTERN_H, (unsigned long long)pattern_fnv1a64(marker), marker);
    int acked = dispatch_until(&c, NULL, 1, ack_timeout_s * 1000);
    printf("CLIENT %s done host_ack=%s\n", mode, acked ? "yes" : "no");
    wl_display_disconnect(c.display);
    return acked ? 0 : 5;
}
