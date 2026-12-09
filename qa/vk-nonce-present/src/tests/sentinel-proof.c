/*
 * CPU proof that no nonce's image equals the sentinel image, with the client's own formula from
 * nonce_image.h. Run in the build container:
 *   sentinel-proof NONCE...
 * 1. mix32() is a bijection on 32-bit words: an inverse written here undoes it for all 2^32
 *    inputs. A function with a left inverse on a finite set is injective, hence bijective. As a
 *    control, the same check must fail for a copy with an even first multiplier, which is not
 *    injective, against the same inverse.
 * 2. So pixel_hash(x, y, n) = mix32(mix32(i) ^ n), i = (y << 8) | x, gives the WIDTH * HEIGHT
 *    pixels of one nonce distinct 32-bit values, of which at most 2^8 = 256 share the low 24 bits
 *    that make a colour. The sentinel image has all 32768 pixels in one colour, so it equals no
 *    nonce's image, and while the window shows it at least 32768 - 256 pixels differ from the
 *    image of any nonce.
 * 3. For the nonces given, it also counts directly: pixels of the sentinel colour, and pixels of
 *    the most frequent colour, in each image.
 * Prints SENTINEL_PROOF_PASS and exits 0 only if 1 holds, the control fails, and every count of 3
 * is at most 256.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include "../nonce_image.h"

static uint32_t mix32_even(uint32_t v)
{
    v ^= v >> 16;
    v *= 0x7feb352cu;
    v ^= v >> 15;
    v *= 0x846ca68bu;
    v ^= v >> 16;
    return v;
}

/* The multiplicative inverse of an odd number modulo 2^32, by Newton's iteration. */
static uint32_t inverse(uint32_t c)
{
    uint32_t x = c;

    for (int i = 0; i < 5; i++)
        x *= 2u - c * x;
    if (c * x != 1u) {
        fprintf(stderr, "no inverse of 0x%08x\n", c);
        exit(1);
    }
    return x;
}

static uint32_t inv1, inv2;

/* Undoes mix32() step by step: v ^= v >> 16 is its own inverse; v ^= v >> 15 is undone by
 * v ^= v >> 15 followed by v ^= v >> 30. */
static uint32_t unmix32(uint32_t v)
{
    v ^= v >> 16;
    v *= inv2;
    v ^= v >> 15;
    v ^= v >> 30;
    v *= inv1;
    v ^= v >> 16;
    return v;
}

/* Inputs v for which unmix32(f(v)) != v; stops at the first one when stop_early is set. */
static uint64_t roundtrip_failures(uint32_t (*f)(uint32_t), int stop_early, uint32_t *first)
{
    uint64_t n = 0;

    for (uint64_t v = 0; v <= UINT32_MAX; v++) {
        if (unmix32(f((uint32_t)v)) != (uint32_t)v) {
            if (n++ == 0)
                *first = (uint32_t)v;
            if (stop_early)
                break;
        }
    }
    return n;
}

static int by_value(const void *a, const void *b)
{
    uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;

    return (x > y) - (x < y);
}

int main(int argc, char **argv)
{
    static uint32_t colours[WIDTH * HEIGHT];
    uint32_t first = 0;
    int ok = 1;

    inv1 = inverse(0x7feb352du);
    inv2 = inverse(0x846ca68bu);
    uint64_t bad = roundtrip_failures(mix32, 0, &first);
    printf("mix32: unmix32(mix32(v)) == v for %llu of 4294967296 inputs\n", 4294967296ull - (unsigned long long)bad);
    ok &= bad == 0;
    uint64_t control = roundtrip_failures(mix32_even, 1, &first);
    printf("control, even first multiplier: %s (first failing input 0x%08x)\n",
           control ? "round trip fails, the check can fail" : "round trip holds, so the check proves nothing", first);
    ok &= control != 0;
    printf("so one nonce's %u pixels have distinct values, at most 256 of any one colour; the sentinel 0x%06x "
           "image (all %u pixels one colour) equals no nonce's image\n", WIDTH * HEIGHT, SENTINEL_RGB, WIDTH * HEIGHT);

    for (int i = 1; i < argc; i++) {
        uint32_t nonce = (uint32_t)strtoul(argv[i], NULL, 10), sentinel = 0, most = 0, run = 0;

        for (uint32_t y = 0, k = 0; y < HEIGHT; y++)
            for (uint32_t x = 0; x < WIDTH; x++, k++) {
                colours[k] = pixel_hash(x, y, nonce) & 0xffffffu;
                sentinel += colours[k] == SENTINEL_RGB;
            }
        qsort(colours, WIDTH * HEIGHT, sizeof colours[0], by_value);
        for (uint32_t k = 0; k < WIDTH * HEIGHT; k++) {
            run = k && colours[k] == colours[k - 1] ? run + 1 : 1;
            most = run > most ? run : most;
        }
        printf("nonce %u: %u pixels of the sentinel colour, at most %u pixels of any one colour\n", nonce, sentinel,
               most);
        ok &= sentinel <= 256 && most <= 256;
    }
    puts(ok ? "SENTINEL_PROOF_PASS" : "SENTINEL_PROOF_FAIL");
    return ok ? 0 : 1;
}
