/* SPDX-License-Identifier: MIT */
#define _GNU_SOURCE
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES3/gl3.h>
#include <fcntl.h>
#include <gbm.h>
#include <inttypes.h>
#include <linux/virtio_gpu.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <virtgpu_drm.h>
#include <xf86drm.h>

static void fail(const char *message)
{
    fprintf(stderr, "render-check: %s\n", message);
    exit(EXIT_FAILURE);
}

/* Don't let an unrelated card, legacy capset, or Mesa's software fallback
 * turn a CPU rendering check into apparent evidence for native contexts. */
static int virtio_node(const char *path, uint32_t *caps)
{
    int fd = open(path, O_RDWR | O_CLOEXEC | O_NOCTTY);
    if (fd == -1) {
        perror(path);
        exit(EXIT_FAILURE);
    }
    if (drmGetNodeTypeFromFd(fd) != DRM_NODE_RENDER)
        fail("not a DRM render node");
    drmVersionPtr version = drmGetVersion(fd);
    if (!version || strcmp(version->name, "virtio_gpu") != 0)
        fail("not a virtio_gpu render node");
    drmFreeVersion(version);

    struct drm_virtgpu_getparam query = {
        .param = VIRTGPU_PARAM_SUPPORTED_CAPSET_IDs,
        .value = (uintptr_t)caps,
    };
    if (drmIoctl(fd, DRM_IOCTL_VIRTGPU_GETPARAM, &query) < 0) {
        perror("VIRTGPU_PARAM_SUPPORTED_CAPSET_IDs");
        exit(EXIT_FAILURE);
    }
    printf("virtio capset mask: %#" PRIx32 "\n", *caps);
    return fd;
}

static int native_node(const char *path)
{
    uint32_t caps = 0;
    int fd = virtio_node(path, &caps);
    uint32_t drm = UINT32_C(1) << VIRTIO_GPU_CAPSET_DRM;
    uint32_t cross = UINT32_C(1) << VIRTIO_GPU_CAPSET_CROSS_DOMAIN;
    if (caps != drm && caps != (drm | cross))
        fail("expected native DRM, optionally with cross-domain, and no other capsets");
    return fd;
}

/* CI only (Qubes issue 8554): a device whose host draws virgl contexts with llvmpipe. */
static int virgl_node(const char *path)
{
    uint32_t caps = 0;
    int fd = virtio_node(path, &caps);
    if (caps != (UINT32_C(1) << VIRTIO_GPU_CAPSET_VIRGL2))
        fail("expected the VIRGL2 capset only");
    return fd;
}

static int cross_domain_node(const char *path)
{
    uint32_t mask = 0;
    int fd = virtio_node(path, &mask);
    if (mask != (UINT32_C(1) << VIRTIO_GPU_CAPSET_CROSS_DOMAIN))
        fail("expected CROSS_DOMAIN only, not native or legacy capsets");
    return fd;
}

static void cross_domain_info(const char *path)
{
    int fd = cross_domain_node(path);
    uint32_t caps[4] = {0};
    struct drm_virtgpu_get_caps query = {
        .cap_set_id = VIRTIO_GPU_CAPSET_CROSS_DOMAIN,
        .cap_set_ver = 0,
        .addr = (uintptr_t)caps,
        .size = sizeof(caps),
    };
    if (drmIoctl(fd, DRM_IOCTL_VIRTGPU_GET_CAPS, &query) < 0) {
        perror("DRM_IOCTL_VIRTGPU_GET_CAPS");
        exit(EXIT_FAILURE);
    }
    printf("CROSS_DOMAIN caps: %08" PRIx32 " %08" PRIx32 " %08" PRIx32
           " %08" PRIx32 "\ncapset query only; no pixels drawn\n",
           caps[0], caps[1], caps[2], caps[3]);
    close(fd);
}

/* Creates one guest-memory buffer in a CROSS_DOMAIN context and keeps it until stdin
 * reaches end of file, so that the device server can be inspected while the buffer
 * exists. It sends no cross-domain command and draws nothing. */
static void cross_domain_hold_blob(const char *path)
{
    int fd = cross_domain_node(path);
    struct drm_virtgpu_context_set_param param = {
        .param = VIRTGPU_CONTEXT_PARAM_CAPSET_ID,
        .value = VIRTIO_GPU_CAPSET_CROSS_DOMAIN,
    };
    struct drm_virtgpu_context_init init = {
        .num_params = 1,
        .ctx_set_params = (uintptr_t)&param,
    };
    struct drm_virtgpu_resource_create_blob blob = {
        .blob_mem = VIRTGPU_BLOB_MEM_GUEST,
        .blob_flags = VIRTGPU_BLOB_FLAG_USE_MAPPABLE,
        .size = 4096,
    };
    if (drmIoctl(fd, DRM_IOCTL_VIRTGPU_CONTEXT_INIT, &init) < 0 ||
        drmIoctl(fd, DRM_IOCTL_VIRTGPU_RESOURCE_CREATE_BLOB, &blob) < 0) {
        perror("guest blob in a CROSS_DOMAIN context");
        exit(EXIT_FAILURE);
    }
    printf("guest blob held: resource %" PRIu32 ", 4096 bytes; no pixels drawn\n",
           blob.res_handle);
    fflush(stdout);
    while (getchar() != EOF)
        ;
    close(fd);
    puts("guest blob released");
}

static GLuint shader(GLenum type, const char *text)
{
    GLuint id = glCreateShader(type);
    glShaderSource(id, 1, &text, NULL);
    glCompileShader(id);
    GLint ok;
    glGetShaderiv(id, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[1024] = "";
        glGetShaderInfoLog(id, sizeof(log), NULL, log);
        fail(log);
    }
    return id;
}

static void draw_and_read(const char *output)
{
    GLuint vs = shader(GL_VERTEX_SHADER, "#version 300 es\n"
        "void main(){ vec2 p[3]=vec2[3](vec2(-1,-1),vec2(3,-1),vec2(-1,3));"
        "gl_Position=vec4(p[gl_VertexID],0,1); }");
    GLuint fs = shader(GL_FRAGMENT_SHADER, "#version 300 es\n"
        "precision highp float; out vec4 color; void main(){"
        "color=gl_FragCoord.x<1.0 ? vec4(1,0,0,1) : vec4(0,1,0,1); }");
    GLuint program = glCreateProgram();
    glAttachShader(program, vs);
    glAttachShader(program, fs);
    glLinkProgram(program);
    GLint ok;
    glGetProgramiv(program, GL_LINK_STATUS, &ok);
    if (!ok)
        fail("could not link test shaders");

    GLuint fb, color;
    glGenFramebuffers(1, &fb);
    glBindFramebuffer(GL_FRAMEBUFFER, fb);
    glGenRenderbuffers(1, &color);
    glBindRenderbuffer(GL_RENDERBUFFER, color);
    glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA8, 2, 1);
    glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, color);
    if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE)
        fail("incomplete RGBA8 framebuffer");
    glViewport(0, 0, 2, 1);
    glUseProgram(program);
    glDrawArrays(GL_TRIANGLES, 0, 3);
    uint8_t pixels[8] = {0};
    const uint8_t expected[] = {255, 0, 0, 255, 0, 255, 0, 255};
    glReadPixels(0, 0, 2, 1, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    if (glGetError() != GL_NO_ERROR || memcmp(pixels, expected, sizeof(pixels)) != 0)
        fail("draw/readback did not produce the expected red and green pixels");
    if (output) {
        FILE *file = fopen(output, "wb");
        if (!file || fwrite(pixels, 1, sizeof(pixels), file) != sizeof(pixels) ||
            fclose(file) != 0)
            fail("could not save pixel readback");
    }
    printf("RGBA8: ");
    for (size_t i = 0; i < sizeof(pixels); ++i)
        printf("%s%02x", i == 4 ? " " : "", pixels[i]);
    putchar('\n');
}

int main(int argc, char **argv)
{
    if (argc == 3 && strcmp(argv[1], "--cross-domain-info") == 0) {
        cross_domain_info(argv[2]);
        return EXIT_SUCCESS;
    }
    if (argc == 3 && strcmp(argv[1], "--cross-domain-hold-blob") == 0) {
        cross_domain_hold_blob(argv[2]);
        return EXIT_SUCCESS;
    }
    const char *output = NULL;
    if (argc >= 4 && strcmp(argv[argc - 2], "--write-rgba") == 0) {
        output = argv[argc - 1];
        argc -= 2;
    }
    bool software = argc == 2 && strcmp(argv[1], "--llvmpipe") == 0;
    bool vtest = argc == 2 && strcmp(argv[1], "--vtest") == 0;
    bool virgl = argc == 3 && strcmp(argv[1], "--virgl") == 0;
    if (!software && !vtest && !virgl && !(argc == 3 && strcmp(argv[1], "--native") == 0))
        fail("usage: render-check {--llvmpipe|--vtest|--native NODE|--virgl NODE} [--write-rgba FILE]\n"
             "       render-check {--cross-domain-info|--cross-domain-hold-blob} NODE");

    int fd = -1;
    struct gbm_device *gbm = NULL;
    EGLDisplay display;
    if (software || vtest) {
        display = eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA, NULL, NULL);
    } else {
        fd = virgl ? virgl_node(argv[2]) : native_node(argv[2]);
        gbm = gbm_create_device(fd);
        if (!gbm)
            fail("GBM could not open this device");
        display = eglGetPlatformDisplay(EGL_PLATFORM_GBM_KHR, gbm, NULL);
    }
    if (display == EGL_NO_DISPLAY || !eglInitialize(display, NULL, NULL))
        fail("could not initialize EGL display");
    if (!eglBindAPI(EGL_OPENGL_ES_API))
        fail("OpenGL ES unavailable");
    const EGLint attribs[] = {EGL_CONTEXT_CLIENT_VERSION, 3, EGL_NONE};
    EGLContext ctx = eglCreateContext(display, EGL_NO_CONFIG_KHR, EGL_NO_CONTEXT, attribs);
    if (ctx == EGL_NO_CONTEXT ||
        !eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, ctx))
        fail("could not make the GLES3 context current");
    const char *extensions = eglQueryString(display, EGL_EXTENSIONS);
    PFNEGLGETDISPLAYDRIVERNAMEPROC driver_name =
        (PFNEGLGETDISPLAYDRIVERNAMEPROC)eglGetProcAddress("eglGetDisplayDriverName");
    if (!extensions || !strstr(extensions, "EGL_MESA_query_driver") || !driver_name)
        fail("Mesa cannot identify the driver serving this display");
    const char *driver = driver_name(display);
    const char *renderer = (const char *)glGetString(GL_RENDERER);
    if (!driver || !renderer)
        fail("no driver/renderer identity");
    printf("Mesa driver: %s\nGL renderer: %s\n", driver, renderer);
    if (vtest || virgl) {
        if (!strcasestr(renderer, "virgl") || !strcasestr(renderer, "llvmpipe"))
            fail("expected a virtual renderer backed by llvmpipe");
        if (virgl && strcmp(driver, "virtio_gpu"))
            fail("Mesa did not use the virtio_gpu driver on the selected render node");
    } else if (software) {
        if (strcmp(driver, "swrast") || strncmp(renderer, "llvmpipe", 8))
            fail("this is not the llvmpipe software control");
    } else if (!strcmp(driver, "swrast") || !strcmp(driver, "kms_swrast") ||
               strcasestr(renderer, "llvmpipe") || strcasestr(renderer, "softpipe")) {
        fail("Mesa fell back to software on the selected render node");
    }
    draw_and_read(output);
    eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroyContext(display, ctx);
    eglTerminate(display);
    if (gbm)
        gbm_device_destroy(gbm);
    if (fd != -1)
        close(fd);
    return EXIT_SUCCESS;
}
