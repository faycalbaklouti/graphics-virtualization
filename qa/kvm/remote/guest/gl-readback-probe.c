// Renders pattern.h with GLES2 on an EGL surfaceless context (offscreen FBO), reads it
// back and compares every pixel, alpha included, and prints the FNV-1a hash of the RGB bytes
// it read. With GLPROBE_RGBA_FILE set, it also writes the RGBA bytes it read there, rows from
// the top, for a checker outside the guest. Each argument is a substring that GL_RENDERER
// must contain (case-insensitive), e.g. "virgl" "llvmpipe" for virgl on host llvmpipe.
#define _GNU_SOURCE
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PATTERN_WITH_GL
#include "pattern.h"

int main(int argc, char **argv)
{
    EGLDisplay dpy = eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY, NULL);
    EGLint major, minor, count;
    if (dpy == EGL_NO_DISPLAY || !eglInitialize(dpy, &major, &minor)) {
        printf("GLPROBE eglInitialize failed: 0x%x\n", eglGetError());
        return 1;
    }
    const EGLint config_attribs[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE,
                                     EGL_OPENGL_ES2_BIT, EGL_NONE};
    const EGLint context_attribs[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    EGLConfig config;
    if (!eglBindAPI(EGL_OPENGL_ES_API) ||
        !eglChooseConfig(dpy, config_attribs, &config, 1, &count) || count < 1) {
        printf("GLPROBE no GLES2 config: 0x%x\n", eglGetError());
        return 1;
    }
    EGLContext ctx = eglCreateContext(dpy, config, EGL_NO_CONTEXT, context_attribs);
    if (ctx == EGL_NO_CONTEXT || !eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, ctx)) {
        printf("GLPROBE context failed: 0x%x\n", eglGetError());
        return 1;
    }
    const char *renderer = (const char *)glGetString(GL_RENDERER);
    printf("GLPROBE egl %d.%d vendor='%s' renderer='%s' version='%s'\n", major, minor,
           (const char *)glGetString(GL_VENDOR), renderer, (const char *)glGetString(GL_VERSION));

    GLuint tex, fbo;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, PATTERN_W, PATTERN_H, 0, GL_RGBA, GL_UNSIGNED_BYTE,
                 NULL);
    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);
    if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) {
        printf("GLPROBE framebuffer incomplete\n");
        return 1;
    }
    pattern_draw_gl(PATTERN_MARKER_A);
    static uint8_t pixels[PATTERN_W * PATTERN_H * 4];
    glReadPixels(0, 0, PATTERN_W, PATTERN_H, GL_RGBA, GL_UNSIGNED_BYTE, pixels);

    int mismatches = 0;
    uint64_t readback_hash = FNV1A64_INIT;
    for (int y = 0; y < PATTERN_H; y++) {
        const int row = PATTERN_H - 1 - y;
        for (int x = 0; x < PATTERN_W; x++) {
            const uint8_t *p = &pixels[(row * PATTERN_W + x) * 4];
            for (int i = 0; i < 3; i++)
                readback_hash = fnv1a64_byte(readback_hash, p[i]);
            uint32_t got = (uint32_t)p[0] << 16 | (uint32_t)p[1] << 8 | p[2];
            uint32_t want = pattern_xrgb(x, y, PATTERN_MARKER_A);
            if ((got != want || p[3] != 0xff) && mismatches++ == 0)
                printf("GLPROBE first mismatch x=%d y=%d got=%06x alpha=%02x want=%06x alpha=ff\n",
                       x, y, got, p[3], want);
        }
    }
    int written = 1;
    const char *dump = getenv("GLPROBE_RGBA_FILE");
    if (dump) {
        FILE *f = fopen(dump, "wb");
        for (int y = 0; f && y < PATTERN_H; y++)
            if (fwrite(&pixels[(PATTERN_H - 1 - y) * PATTERN_W * 4], 4, PATTERN_W, f) != PATTERN_W)
                written = 0;
        if (!f || fclose(f) != 0)
            written = 0;
        if (!written)
            printf("GLPROBE could not write %s\n", dump);
    }
    int missing = 0;
    for (int i = 1; i < argc; i++) {
        if (!strcasestr(renderer, argv[i])) {
            printf("GLPROBE renderer lacks '%s'\n", argv[i]);
            missing++;
        }
    }
    GLenum err = glGetError();
    printf("GLPROBE readback %dx%d mismatches=%d gl_error=0x%x pattern_fnv1a64=%016llx "
           "readback_fnv1a64=%016llx\n",
           PATTERN_W, PATTERN_H, mismatches, err,
           (unsigned long long)pattern_fnv1a64(PATTERN_MARKER_A), (unsigned long long)readback_hash);
    int ok = mismatches == 0 && missing == 0 && err == GL_NO_ERROR && written;
    printf("GLPROBE_RESULT %s\n", ok ? "PASS" : "FAIL");
    return ok ? 0 : 1;
}
