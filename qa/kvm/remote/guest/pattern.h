// Deterministic 256x128 test image whose top-left 16x16 block has a per-client marker
// colour. remote/verify_capture.py recomputes the same pixels on the host, so keep
// both definitions in sync.
#pragma once
#include <stddef.h>
#include <stdint.h>

enum { PATTERN_W = 256, PATTERN_H = 128, PATTERN_BAND = 32, PATTERN_MARKER = 16 };
#define PATTERN_MARKER_A 0x123456u
#define PATTERN_MARKER_B 0xc0ffeeu

static inline uint32_t pattern_xrgb(int x, int y, uint32_t marker)
{
    if (x < PATTERN_MARKER && y < PATTERN_MARKER)
        return marker;
    switch (y / PATTERN_BAND) {
    case 0:
        return 0xff0000;
    case 1:
        return 0x00ff00;
    case 2:
        return 0x0000ff;
    default:
        return (uint32_t)x << 16 | (uint32_t)(255 - x) << 8 | 0x80;
    }
}

#define FNV1A64_INIT 0xcbf29ce484222325ull

static inline uint64_t fnv1a64_byte(uint64_t hash, uint8_t byte)
{
    return (hash ^ byte) * 0x100000001b3ull;
}

// FNV-1a over the image's R, G, B bytes, rows from the top: the hash a reader of the image
// must reproduce from the pixels it read (remote/verify_native.py recomputes it).
static inline uint64_t pattern_fnv1a64(uint32_t marker)
{
    uint64_t hash = FNV1A64_INIT;
    for (int y = 0; y < PATTERN_H; y++) {
        for (int x = 0; x < PATTERN_W; x++) {
            uint32_t px = pattern_xrgb(x, y, marker);
            for (int shift = 16; shift >= 0; shift -= 8)
                hash = fnv1a64_byte(hash, (px >> shift) & 0xff);
        }
    }
    return hash;
}

#ifdef PATTERN_WITH_GL
// GL's origin is bottom-left; rows here are counted from the top like the image.
static void pattern_clear_rect(int x, int y_top, int w, int h, uint32_t xrgb)
{
    glScissor(x, PATTERN_H - y_top - h, w, h);
    glClearColor((float)((xrgb >> 16) & 0xff) / 255.0f, (float)((xrgb >> 8) & 0xff) / 255.0f,
                 (float)(xrgb & 0xff) / 255.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
}

static void pattern_draw_gl(uint32_t marker)
{
    glViewport(0, 0, PATTERN_W, PATTERN_H);
    glEnable(GL_SCISSOR_TEST);
    for (int band = 0; band < 3; band++)
        pattern_clear_rect(0, band * PATTERN_BAND, PATTERN_W, PATTERN_BAND,
                           pattern_xrgb(PATTERN_MARKER, band * PATTERN_BAND, marker));
    for (int x = 0; x < PATTERN_W; x++)
        pattern_clear_rect(x, 3 * PATTERN_BAND, 1, PATTERN_BAND,
                           pattern_xrgb(x, 3 * PATTERN_BAND, marker));
    pattern_clear_rect(0, 0, PATTERN_MARKER, PATTERN_MARKER, marker);
    glDisable(GL_SCISSOR_TEST);
}
#endif
