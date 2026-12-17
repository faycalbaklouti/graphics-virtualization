/* SPDX-License-Identifier: MIT */
#define _GNU_SOURCE
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES3/gl3.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void fail(const char *msg)
{
   fprintf(stderr, "gl-zink-vtest-check: FAIL: %s\n", msg);
   exit(EXIT_FAILURE);
}

static GLuint compile_shader(GLenum type, const char *src)
{
   GLuint id = glCreateShader(type);
   glShaderSource(id, 1, &src, NULL);
   glCompileShader(id);
   GLint ok = 0;
   glGetShaderiv(id, GL_COMPILE_STATUS, &ok);
   if (!ok) {
      char log[1024] = "";
      glGetShaderInfoLog(id, sizeof(log), NULL, log);
      fail(log);
   }
   return id;
}

static GLuint make_prog(const char *fs_src)
{
   GLuint vs = compile_shader(GL_VERTEX_SHADER,
      "#version 300 es\n"
      "void main(){ vec2 p[3]=vec2[3](vec2(-1,-1),vec2(3,-1),vec2(-1,3));"
      "gl_Position=vec4(p[gl_VertexID],0,1); }");
   GLuint fs = compile_shader(GL_FRAGMENT_SHADER, fs_src);
   GLuint prog = glCreateProgram();
   glAttachShader(prog, vs);
   glAttachShader(prog, fs);
   glLinkProgram(prog);
   GLint ok = 0;
   glGetProgramiv(prog, GL_LINK_STATUS, &ok);
   if (!ok)
      fail("shader link failed");
   glDeleteShader(vs);
   glDeleteShader(fs);
   return prog;
}

int main(void)
{
   EGLDisplay dpy = eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA, NULL, NULL);
   if (dpy == EGL_NO_DISPLAY || !eglInitialize(dpy, NULL, NULL))
      fail("eglInitialize failed");
   if (!eglBindAPI(EGL_OPENGL_ES_API))
      fail("eglBindAPI failed");
   const EGLint attribs[] = { EGL_CONTEXT_CLIENT_VERSION, 3, EGL_NONE };
   EGLContext ctx = eglCreateContext(dpy, EGL_NO_CONFIG_KHR, EGL_NO_CONTEXT, attribs);
   if (ctx == EGL_NO_CONTEXT || !eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, ctx))
      fail("eglMakeCurrent failed");

   const char *vendor = (const char *)glGetString(GL_VENDOR);
   const char *renderer = (const char *)glGetString(GL_RENDERER);
   const char *version = (const char *)glGetString(GL_VERSION);
   PFNEGLGETDISPLAYDRIVERNAMEPROC get_drv =
      (PFNEGLGETDISPLAYDRIVERNAMEPROC)eglGetProcAddress("eglGetDisplayDriverName");
   const char *driver = get_drv ? get_drv(dpy) : "(unknown)";
   printf("Mesa driver: %s\nGL vendor: %s\nGL renderer: %s\nGL version: %s\n",
          driver ? driver : "(null)",
          vendor ? vendor : "(null)",
          renderer ? renderer : "(null)",
          version ? version : "(null)");
   fflush(stdout);

   if (!renderer)
      fail("NULL GL_RENDERER");
   if (strcasestr(renderer, "llvmpipe") || strcasestr(renderer, "softpipe") || strcasestr(renderer, "swrast"))
      fail("Software renderer detected instead of Zink+NVK");
   if (!strcasestr(renderer, "zink") || !strcasestr(renderer, "nvk"))
      fail("GL_RENDERER does not name both zink and NVK");

   /* Pass 1: exact render-check 2x1 RGBA8 red/green pixel test */
   GLuint prog1 = make_prog(
      "#version 300 es\n"
      "precision highp float; out vec4 color; void main(){"
      "color=gl_FragCoord.x<1.0 ? vec4(1,0,0,1) : vec4(0,1,0,1); }");
   GLuint fb, color;
   glGenFramebuffers(1, &fb);
   glBindFramebuffer(GL_FRAMEBUFFER, fb);
   glGenRenderbuffers(1, &color);
   glBindRenderbuffer(GL_RENDERBUFFER, color);
   glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA8, 2, 1);
   glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, color);
   if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE)
      fail("incomplete 2x1 framebuffer");
   glViewport(0, 0, 2, 1);
   glUseProgram(prog1);
   glDrawArrays(GL_TRIANGLES, 0, 3);
   glFinish();
   uint8_t pixels[8] = {0};
   const uint8_t expected[8] = {255, 0, 0, 255, 0, 255, 0, 255};
   glReadPixels(0, 0, 2, 1, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
   if (glGetError() != GL_NO_ERROR)
      fail("GL error in 2x1 draw/readback");
   printf("RGBA8: %02x%02x%02x%02x %02x%02x%02x%02x\n",
          pixels[0], pixels[1], pixels[2], pixels[3],
          pixels[4], pixels[5], pixels[6], pixels[7]);
   if (memcmp(pixels, expected, sizeof(expected)) != 0)
      fail("2x1 pixel mismatch");

   /* Pass 2: 256x128 deterministic pattern (32768 pixels) in separate submission */
   GLuint prog2 = make_prog(
      "#version 300 es\n"
      "precision highp float; out vec4 color; void main(){"
      "int x = int(gl_FragCoord.x); int y = int(gl_FragCoord.y);"
      "float r = float((x & 255)) / 255.0;"
      "float g = float((y & 127) * 2) / 255.0;"
      "float b = float(((x ^ y) & 255)) / 255.0;"
      "color = vec4(r, g, b, 1.0); }");
   glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA8, 256, 128);
   if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE)
      fail("incomplete 256x128 framebuffer");
   glViewport(0, 0, 256, 128);
   glUseProgram(prog2);
   glDrawArrays(GL_TRIANGLES, 0, 3);
   glFinish();
   uint8_t *img = calloc(256 * 128, 4);
   if (!img) fail("oom");
   glReadPixels(0, 0, 256, 128, GL_RGBA, GL_UNSIGNED_BYTE, img);
   if (glGetError() != GL_NO_ERROR)
      fail("GL error in 256x128 draw/readback");
   int wrong = 0;
   for (int y = 0; y < 128; y++) {
      for (int x = 0; x < 256; x++) {
         uint8_t *p = img + ((y * 256 + x) * 4);
         uint8_t er = (uint8_t)(x & 255);
         uint8_t eg = (uint8_t)((y & 127) * 2);
         uint8_t eb = (uint8_t)((x ^ y) & 255);
         if (p[0] != er || p[1] != eg || p[2] != eb || p[3] != 255)
            wrong++;
      }
   }
   free(img);
   printf("PATTERN_256x128 wrong=%d of 32768\n", wrong);
   if (wrong != 0)
      fail("256x128 pixel mismatch");

   /* Pass 3: second 2x1 draw to guarantee >=2 distinct EXEC submissions */
   glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA8, 2, 1);
   glViewport(0, 0, 2, 1);
   glUseProgram(prog1);
   glDrawArrays(GL_TRIANGLES, 0, 3);
   glFinish();
   memset(pixels, 0, sizeof(pixels));
   glReadPixels(0, 0, 2, 1, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
   if (memcmp(pixels, expected, sizeof(expected)) != 0)
      fail("second 2x1 pixel mismatch");

   glDeleteProgram(prog1);
   glDeleteProgram(prog2);
   glDeleteRenderbuffers(1, &color);
   glDeleteFramebuffers(1, &fb);
   eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
   eglDestroyContext(dpy, ctx);
   eglTerminate(dpy);
   printf("VERDICT GL_ZINK_NVK_VTEST PASS\n");
   return EXIT_SUCCESS;
}
