/*
 * The test image of vk-nonce-present: WIDTH x HEIGHT pixels, row 0 at the top. Pixel (x, y) is
 *   h = pixel_hash(x, y, nonce); R = h & 0xff, G = (h >> 8) & 0xff, B = (h >> 16) & 0xff
 * nonce.frag computes the same integers on the GPU, and nonce_oracle.py is a separately written
 * copy for checking captures.
 */
#ifndef NONCE_IMAGE_H
#define NONCE_IMAGE_H

#include <stdint.h>

#define WIDTH 256u
#define HEIGHT 128u

/* The colour shown in the whole window before each frame, in pixel_hash()'s byte order: magenta,
 * R 0xff, G 0x00, B 0xff. No nonce's image is a single colour: mix32() is a bijection (xorshifts
 * and odd multipliers), so the WIDTH * HEIGHT pixels of one nonce get distinct 32-bit values, at
 * most 256 of which agree in the low 24 bits that make the colour. tests/sentinel-proof.c checks
 * the bijection over all 2^32 inputs and counts the colour in images. */
#define SENTINEL_RGB 0xff00ffu

static inline uint32_t mix32(uint32_t v)
{
    v ^= v >> 16;
    v *= 0x7feb352du;
    v ^= v >> 15;
    v *= 0x846ca68bu;
    v ^= v >> 16;
    return v;
}

static inline uint32_t pixel_hash(uint32_t x, uint32_t y, uint32_t nonce)
{
    return mix32(mix32((y << 8) | x) ^ nonce);
}

#endif
