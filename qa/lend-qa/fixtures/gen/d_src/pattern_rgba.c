/*
 * Second implementation for the lend-qa S03 fixtures. Writes the RGBA bytes of the 256x128 test
 * image of qa/kvm/remote/guest/pattern.h with marker PATTERN_MARKER_A and alpha 0xff to stdout,
 * rows from the top: the bytes a native guest exports as SMOKE readback_rgba_gz_b64. With --fnv it
 * prints pattern.h's own pattern_fnv1a64(PATTERN_MARKER_A) instead.
 * Build: cc -std=c11 -Wall -Wextra -Werror -I<dir of pattern.h> pattern_rgba.c
 */
#include <stdio.h>
#include <string.h>

#include "pattern.h"

int main(int argc, char **argv)
{
    if (argc == 2 && strcmp(argv[1], "--fnv") == 0) {
        printf("%016llx\n", (unsigned long long)pattern_fnv1a64(PATTERN_MARKER_A));
        return 0;
    }
    if (argc != 1) {
        fputs("usage: pattern-rgba [--fnv]\n", stderr);
        return 2;
    }
    for (int y = 0; y < PATTERN_H; y++) {
        for (int x = 0; x < PATTERN_W; x++) {
            uint32_t px = pattern_xrgb(x, y, PATTERN_MARKER_A);
            unsigned char rgba[4] = {(unsigned char)(px >> 16 & 0xff), (unsigned char)(px >> 8 & 0xff),
                                     (unsigned char)(px & 0xff), 0xff};

            if (fwrite(rgba, 1, sizeof rgba, stdout) != sizeof rgba)
                return 1;
        }
    }
    return fflush(stdout) == 0 ? 0 : 1;
}
