/*
 * TEST DOUBLE: never shipped, and nothing run with it is evidence of a real window manager.
 *
 * A stand-in window manager for vk-nonce-present's wait for the first Expose. It redirects the
 * root window's substructure, as a window manager does, but never maps a window that asks to be
 * mapped, so that window never gets an Expose event. To that window it sends synthetic
 * ClientMessage events of type LENDING_TEST_NOISE, which the client must ignore:
 *   withhold-map burst N          N events at once after the MapRequest
 *   withhold-map stream MS LIMIT  one event every MS milliseconds, for at most LIMIT seconds
 * It prints READY once it holds the redirect, then MAPREQUEST, and when the window is destroyed
 * (the client exited) SENT <events> and WINDOW_GONE after <seconds> s, measured on
 * CLOCK_MONOTONIC from the MapRequest, and exits 0. It exits 1 if it cannot hold the redirect or
 * if no window goes away within LIMIT + 30 s.
 */
#define _GNU_SOURCE
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <xcb/xcb.h>

static uint64_t now_ns(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000u + (uint64_t)ts.tv_nsec;
}

int main(int argc, char **argv)
{
    int burst = argc == 3 && strcmp(argv[1], "burst") == 0;
    int stream = argc == 4 && strcmp(argv[1], "stream") == 0;
    if (!burst && !stream) {
        fprintf(stderr, "usage: withhold-map burst N | withhold-map stream MS LIMIT\n");
        return 2;
    }
    const long count = burst ? atol(argv[2]) : 0;
    const uint64_t period = stream ? (uint64_t)atol(argv[2]) * 1000000u : 0;
    const uint64_t limit = (uint64_t)(stream ? atol(argv[3]) : 10) * 1000000000u;

    xcb_connection_t *c = xcb_connect(NULL, NULL);
    if (xcb_connection_has_error(c))
        return 1;
    xcb_window_t root = xcb_setup_roots_iterator(xcb_get_setup(c)).data->root;
    const uint32_t mask = XCB_EVENT_MASK_SUBSTRUCTURE_REDIRECT | XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY;
    if (xcb_request_check(c, xcb_change_window_attributes_checked(c, root, XCB_CW_EVENT_MASK, &mask))) {
        fprintf(stderr, "withhold-map: another client holds the substructure redirect\n");
        return 1;
    }
    xcb_intern_atom_reply_t *a = xcb_intern_atom_reply(c, xcb_intern_atom(c, 0, 18, "LENDING_TEST_NOISE"), NULL);
    if (!a)
        return 1;
    printf("READY\n");
    fflush(stdout);

    xcb_window_t target = XCB_NONE;
    uint64_t mapped = 0, next = 0;
    long sent = 0;
    const uint64_t start = now_ns();
    for (;;) {
        uint64_t t = now_ns();
        if (t - (target ? mapped : start) > limit + 30000000000u) {
            fprintf(stderr, "withhold-map: no window went away in time\n");
            return 1;
        }
        if (stream && target && t >= next && t - mapped < limit) {
            xcb_client_message_event_t ev;
            memset(&ev, 0, sizeof ev);
            ev.response_type = XCB_CLIENT_MESSAGE;
            ev.format = 32;
            ev.window = target;
            ev.type = a->atom;
            xcb_send_event(c, 0, target, XCB_EVENT_MASK_NO_EVENT, (const char *)&ev);
            xcb_flush(c);
            sent++;
            next += period;
        }
        xcb_generic_event_t *e = xcb_poll_for_event(c);
        if (!e) {
            struct pollfd p = { .fd = xcb_get_file_descriptor(c), .events = POLLIN };
            int wait_ms = stream && target && t - mapped < limit ? (int)((next > t ? next - t : 0) / 1000000u) : 100;
            if (poll(&p, 1, wait_ms) < 0 || xcb_connection_has_error(c))
                return 1;
            continue;
        }
        switch (e->response_type & 0x7f) {
        case XCB_MAP_REQUEST:
            if (!target) {
                target = ((xcb_map_request_event_t *)e)->window;
                mapped = next = now_ns();
                printf("MAPREQUEST window=0x%08x\n", target);
                for (long i = 0; i < count; i++) {
                    xcb_client_message_event_t ev;
                    memset(&ev, 0, sizeof ev);
                    ev.response_type = XCB_CLIENT_MESSAGE;
                    ev.format = 32;
                    ev.window = target;
                    ev.type = a->atom;
                    xcb_send_event(c, 0, target, XCB_EVENT_MASK_NO_EVENT, (const char *)&ev);
                    sent++;
                }
                xcb_flush(c);
                fflush(stdout);
            }
            break;
        case XCB_DESTROY_NOTIFY:
            if (target && ((xcb_destroy_notify_event_t *)e)->window == target) {
                printf("SENT %ld\nWINDOW_GONE after %.3f s\n", sent, (double)(now_ns() - mapped) / 1e9);
                return 0;
            }
            break;
        default:
            break;
        }
        free(e);
    }
}
