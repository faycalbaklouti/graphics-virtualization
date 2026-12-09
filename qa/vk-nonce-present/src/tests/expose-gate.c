/* TEST DOUBLE, never shipped: LD_PRELOAD into vk-nonce-present for the round-3 Expose checks
 * (r3-checks.sh, expose_check.py). It changes no pixel and no byte on the client's stdin or
 * stdout. It stops the client at fixed points, reports each on the FIFO named by
 * EXPOSE_GATE_REPORT, and lets it go on when one byte arrives on the FIFO named by
 * EXPOSE_GATE_CONTROL:
 * - vkCreateXcbSurfaceKHR, only with EXPOSE_GATE_HOLD_SURFACE=1: "SURFACE window=0x%08x", then
 *   waits for a byte. Then one X round trip on the client's connection, so that every event the
 *   X server sent before the release is in the client's event queue before Vulkan setup goes on.
 * - vkQueuePresentKHR: "PRESENT <n>" for the n-th present, then waits for a byte before it
 *   presents. After presenting it waits up to 5 s until the WSI has issued its n-th PutImage on
 *   the client's X connection ("PUT-MISSING <n>" if not), so that the client's next GetImage
 *   reaches the X server after that frame.
 * - poll() on two descriptors with stdin first and a timeout, as in wait_for_ack(): "WAIT <n>
 *   puts=<p>" once for each number n of presents.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <xcb/shm.h>
#include <xcb/xcb.h>
#define VK_USE_PLATFORM_XCB_KHR
#include <vulkan/vulkan.h>

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t put_issued = PTHREAD_COND_INITIALIZER;
static unsigned long presents, put_images;
static unsigned long waits_reported;
static int report_fd = -1, control_fd = -1;

static void fail(const char *what)
{
    fprintf(stderr, "expose-gate: %s\n", what);
    _exit(99);
}

static void *next_symbol(const char *name)
{
    void *f = dlsym(RTLD_NEXT, name);
    if (!f)
        fail(name);
    return f;
}

static void open_fifos(void)
{
    pthread_mutex_lock(&lock);
    if (report_fd < 0) {
        const char *report = getenv("EXPOSE_GATE_REPORT"), *control = getenv("EXPOSE_GATE_CONTROL");
        if (!report || !control)
            fail("EXPOSE_GATE_REPORT and EXPOSE_GATE_CONTROL must name FIFOs");
        report_fd = open(report, O_WRONLY | O_CLOEXEC);
        control_fd = open(control, O_RDONLY | O_CLOEXEC);
        if (report_fd < 0 || control_fd < 0)
            fail("cannot open the report or the control FIFO");
    }
    pthread_mutex_unlock(&lock);
}

static void report(const char *format, ...)
{
    char line[80];
    va_list ap;
    va_start(ap, format);
    const int len = vsnprintf(line, sizeof line, format, ap);
    va_end(ap);
    if (len < 0 || (size_t)len >= sizeof line || write(report_fd, line, (size_t)len) != len)
        fail("cannot write a report");
}

static void wait_for_release(void)
{
    char byte;
    ssize_t n;
    do
        n = read(control_fd, &byte, 1);
    while (n < 0 && errno == EINTR);
    if (n != 1)
        fail("the control FIFO was closed");
}

static void count_put(void)
{
    pthread_mutex_lock(&lock);
    put_images++;
    pthread_cond_broadcast(&put_issued);
    pthread_mutex_unlock(&lock);
}

xcb_void_cookie_t xcb_put_image(xcb_connection_t *c, uint8_t format, xcb_drawable_t drawable, xcb_gcontext_t gc,
                                uint16_t width, uint16_t height, int16_t dst_x, int16_t dst_y, uint8_t left_pad,
                                uint8_t depth, uint32_t data_len, const uint8_t *data)
{
    static __typeof__(xcb_put_image) *real;
    if (!real)
        real = (__typeof__(xcb_put_image) *)next_symbol("xcb_put_image");
    const xcb_void_cookie_t cookie =
        real(c, format, drawable, gc, width, height, dst_x, dst_y, left_pad, depth, data_len, data);
    count_put();
    return cookie;
}

xcb_void_cookie_t xcb_put_image_checked(xcb_connection_t *c, uint8_t format, xcb_drawable_t drawable,
                                        xcb_gcontext_t gc, uint16_t width, uint16_t height, int16_t dst_x,
                                        int16_t dst_y, uint8_t left_pad, uint8_t depth, uint32_t data_len,
                                        const uint8_t *data)
{
    static __typeof__(xcb_put_image_checked) *real;
    if (!real)
        real = (__typeof__(xcb_put_image_checked) *)next_symbol("xcb_put_image_checked");
    const xcb_void_cookie_t cookie =
        real(c, format, drawable, gc, width, height, dst_x, dst_y, left_pad, depth, data_len, data);
    count_put();
    return cookie;
}

xcb_void_cookie_t xcb_shm_put_image(xcb_connection_t *c, xcb_drawable_t drawable, xcb_gcontext_t gc,
                                    uint16_t total_width, uint16_t total_height, uint16_t src_x, uint16_t src_y,
                                    uint16_t src_width, uint16_t src_height, int16_t dst_x, int16_t dst_y,
                                    uint8_t depth, uint8_t format, uint8_t send_event, xcb_shm_seg_t shmseg,
                                    uint32_t offset)
{
    static __typeof__(xcb_shm_put_image) *real;
    if (!real)
        real = (__typeof__(xcb_shm_put_image) *)next_symbol("xcb_shm_put_image");
    const xcb_void_cookie_t cookie = real(c, drawable, gc, total_width, total_height, src_x, src_y, src_width,
                                          src_height, dst_x, dst_y, depth, format, send_event, shmseg, offset);
    count_put();
    return cookie;
}

xcb_void_cookie_t xcb_shm_put_image_checked(xcb_connection_t *c, xcb_drawable_t drawable, xcb_gcontext_t gc,
                                            uint16_t total_width, uint16_t total_height, uint16_t src_x,
                                            uint16_t src_y, uint16_t src_width, uint16_t src_height, int16_t dst_x,
                                            int16_t dst_y, uint8_t depth, uint8_t format, uint8_t send_event,
                                            xcb_shm_seg_t shmseg, uint32_t offset)
{
    static __typeof__(xcb_shm_put_image_checked) *real;
    if (!real)
        real = (__typeof__(xcb_shm_put_image_checked) *)next_symbol("xcb_shm_put_image_checked");
    const xcb_void_cookie_t cookie = real(c, drawable, gc, total_width, total_height, src_x, src_y, src_width,
                                          src_height, dst_x, dst_y, depth, format, send_event, shmseg, offset);
    count_put();
    return cookie;
}

VKAPI_ATTR VkResult VKAPI_CALL vkCreateXcbSurfaceKHR(VkInstance instance, const VkXcbSurfaceCreateInfoKHR *info,
                                                     const VkAllocationCallbacks *allocator, VkSurfaceKHR *surface)
{
    static PFN_vkCreateXcbSurfaceKHR real;
    if (!real)
        real = (PFN_vkCreateXcbSurfaceKHR)next_symbol("vkCreateXcbSurfaceKHR");
    const char *hold = getenv("EXPOSE_GATE_HOLD_SURFACE");
    if (hold && strcmp(hold, "1") == 0) {
        open_fifos();
        report("SURFACE window=0x%08x\n", (unsigned)info->window);
        wait_for_release();
        free(xcb_get_input_focus_reply(info->connection, xcb_get_input_focus(info->connection), NULL));
    }
    return real(instance, info, allocator, surface);
}

VKAPI_ATTR VkResult VKAPI_CALL vkQueuePresentKHR(VkQueue queue, const VkPresentInfoKHR *info)
{
    static PFN_vkQueuePresentKHR real;
    if (!real)
        real = (PFN_vkQueuePresentKHR)next_symbol("vkQueuePresentKHR");
    open_fifos();
    pthread_mutex_lock(&lock);
    const unsigned long n = ++presents;
    pthread_mutex_unlock(&lock);
    report("PRESENT %lu\n", n);
    wait_for_release();
    const VkResult result = real(queue, info);
    struct timespec deadline;
    clock_gettime(CLOCK_MONOTONIC, &deadline);
    deadline.tv_sec += 5;
    pthread_mutex_lock(&lock);
    int rc = 0;
    while (put_images < n && rc == 0)
        rc = pthread_cond_clockwait(&put_issued, &lock, CLOCK_MONOTONIC, &deadline);
    const bool missing = put_images < n;
    pthread_mutex_unlock(&lock);
    if (missing)
        report("PUT-MISSING %lu\n", n);
    return result;
}

int poll(struct pollfd *fds, nfds_t nfds, int timeout)
{
    static __typeof__(poll) *real;
    if (!real)
        real = (__typeof__(poll) *)next_symbol("poll");
    if (nfds == 2 && fds[0].fd == STDIN_FILENO && timeout != 0) {
        pthread_mutex_lock(&lock);
        const bool fresh = presents != 0 && presents != waits_reported;
        const unsigned long n = presents, p = put_images;
        if (fresh)
            waits_reported = presents;
        pthread_mutex_unlock(&lock);
        if (fresh)
            report("WAIT %lu puts=%lu\n", n, p);
    }
    return real(fds, nfds, timeout);
}
