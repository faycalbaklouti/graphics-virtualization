/* Test tool for the round-3 Expose checks (r3-checks.sh, expose_check.py): a second X client that
 * makes the X server send Expose events to another client's window, and returns once the server
 * has handled its requests.
 *   expose-poke clear WINDOW     ClearArea of the whole window with exposures: the server paints
 *                                the window's background and sends Expose
 *   expose-poke overlap WINDOW   maps a 128x64 override-redirect window over the middle of WINDOW,
 *                                then unmaps it: the uncovered part gets the background and an Expose
 *   expose-poke both WINDOW      clear, then overlap
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <xcb/xcb.h>

static void check(xcb_connection_t *c, xcb_void_cookie_t cookie, const char *what)
{
    xcb_generic_error_t *e = xcb_request_check(c, cookie);
    if (e) {
        fprintf(stderr, "expose-poke: %s failed with X error %u\n", what, (unsigned)e->error_code);
        exit(1);
    }
}

int main(int argc, char **argv)
{
    char *end = NULL;
    const unsigned long id = argc == 3 ? strtoul(argv[2], &end, 0) : 0;
    const int both = argc == 3 && strcmp(argv[1], "both") == 0;
    const int clear = both || (argc == 3 && strcmp(argv[1], "clear") == 0);
    const int overlap = both || (argc == 3 && strcmp(argv[1], "overlap") == 0);
    if ((!clear && !overlap) || !end || *end || id == 0 || id > 0xffffffffUL) {
        fprintf(stderr, "usage: expose-poke clear|overlap|both WINDOW\n");
        return 2;
    }
    const xcb_window_t window = (xcb_window_t)id;
    xcb_connection_t *c = xcb_connect(NULL, NULL);
    if (xcb_connection_has_error(c)) {
        fprintf(stderr, "expose-poke: cannot connect to the X server\n");
        return 1;
    }
    const xcb_screen_t *s = xcb_setup_roots_iterator(xcb_get_setup(c)).data;
    if (clear) {
        check(c, xcb_clear_area_checked(c, 1, window, 0, 0, 0, 0), "ClearArea");
        printf("CLEARED window=0x%08x with exposures\n", (unsigned)window);
    }
    if (overlap) {
        xcb_translate_coordinates_reply_t *t =
            xcb_translate_coordinates_reply(c, xcb_translate_coordinates(c, window, s->root, 0, 0), NULL);
        if (!t) {
            fprintf(stderr, "expose-poke: TranslateCoordinates failed\n");
            return 1;
        }
        const int16_t x = (int16_t)(t->dst_x + 64), y = (int16_t)(t->dst_y + 32);
        free(t);
        const xcb_window_t cover = xcb_generate_id(c);
        const uint32_t values[] = { s->white_pixel, 1 };
        check(c,
              xcb_create_window_checked(c, XCB_COPY_FROM_PARENT, cover, s->root, x, y, 128, 64, 0,
                                        XCB_WINDOW_CLASS_INPUT_OUTPUT, s->root_visual,
                                        XCB_CW_BACK_PIXEL | XCB_CW_OVERRIDE_REDIRECT, values),
              "CreateWindow");
        check(c, xcb_map_window_checked(c, cover), "MapWindow");
        check(c, xcb_unmap_window_checked(c, cover), "UnmapWindow");
        check(c, xcb_destroy_window_checked(c, cover), "DestroyWindow");
        printf("OVERLAPPED window=0x%08x with a 128x64 window at %d,%d, mapped and unmapped\n", (unsigned)window,
               (int)x, (int)y);
    }
    xcb_disconnect(c);
    return 0;
}
