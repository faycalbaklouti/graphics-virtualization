/* SPDX-License-Identifier: MIT
 * Test peer, not a dom0 service. Both domains receive the other's numeric
 * domain ID from the administrator, never from another guest.
 */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <xengnttab.h>

static void fatal(const char *operation)
{
    perror(operation);
    exit(EXIT_FAILURE);
}

static uint32_t number(const char *s, uint32_t maximum)
{
    char *end;
    errno = 0;
    unsigned long n = strtoul(s, &end, 10);
    if (s == end || *end || errno || strspn(s, "0123456789") != strlen(s) || n > maximum) {
        fprintf(stderr, "invalid numeric argument\n");
        exit(EXIT_FAILURE);
    }
    return (uint32_t)n;
}

static void publish(uint32_t peer, const char *frame)
{
    FILE *file = fopen(frame, "rb");
    if (!file)
        fatal("open frame");
    uint8_t pixels[8];
    if (fread(pixels, 1, sizeof(pixels), file) != sizeof(pixels) ||
        fgetc(file) != EOF || ferror(file) || fclose(file)) {
        fprintf(stderr, "expected exactly two RGBA8 pixels\n");
        exit(EXIT_FAILURE);
    }
    xengntshr_handle *share = xengntshr_open(NULL, 0);
    if (!share)
        fatal("xengntshr_open");
    uint32_t ref;
    /* gntdev DMA-BUF export requires a writable mapping. Grant a new,
     * dedicated page only; no other frame or process data belongs on it. */
    void *page = xengntshr_share_pages(share, peer, 1, &ref, 1);
    if (!page)
        fatal("xengntshr_share_pages");
    memset(page, 0, 4096);
    memcpy(page, pixels, sizeof(pixels));
    printf("%" PRIu32 "\n", ref);
    fflush(stdout);
    int ack = getchar();
    if (xengntshr_unshare(share, page, 1) || xengntshr_close(share))
        fatal("release producer grant");
    if (ack != 'K') {
        fprintf(stderr, "consumer did not acknowledge the frame\n");
        exit(EXIT_FAILURE);
    }
}

static void check(uint32_t peer, uint32_t ref, bool export_dmabuf)
{
    xengnttab_handle *tab = xengnttab_open(NULL, 0);
    if (!tab)
        fatal("xengnttab_open");
    /* gntdev's DMA-BUF exporter does not implement mmap. Read the same
     * explicitly granted page via the standard grant mapping API instead. */
    void *page = xengnttab_map_grant_ref(tab, peer, ref, PROT_READ);
    if (!page)
        fatal("xengnttab_map_grant_ref");
    const uint8_t expected[] = {255, 0, 0, 255, 0, 255, 0, 255};
    int matches = memcmp(page, expected, sizeof(expected)) == 0;
    if (xengnttab_unmap(tab, page, 1))
        fatal("release consumer mapping");
    if (!matches) {
        fprintf(stderr, "shared pixels differ from expected frame\n");
        exit(EXIT_FAILURE);
    }
    puts("grant mapping: ff0000ff 00ff00ff");
    fflush(stdout);
    if (!export_dmabuf) {
        if (xengnttab_close(tab))
            fatal("release grant handle");
        return;
    }
    uint32_t fd;
    if (xengnttab_dmabuf_exp_from_refs(tab, peer, 0, 1, &ref, &fd))
        fatal("xengnttab_dmabuf_exp_from_refs");
    if (lseek((int)fd, 0, SEEK_END) != 4096) {
        fprintf(stderr, "expected one page from DMA-BUF export\n");
        exit(EXIT_FAILURE);
    }
    if (close((int)fd) || xengnttab_close(tab))
        fatal("release consumer DMA-BUF");
    puts("dma-buf: 4096 bytes");
}

int main(int argc, char **argv)
{
    if (argc != 4 || sysconf(_SC_PAGESIZE) != 4096) {
        fprintf(stderr, "usage (4 KiB guest): grant-frame {publish PEER FILE|grant PEER REF|dmabuf PEER REF}\n");
        return 2;
    }
    uint32_t peer = number(argv[2], 0x7fef);
    if (!peer) {
        fprintf(stderr, "not a dom0 test\n");
        return 2;
    }
    if (!strcmp(argv[1], "publish"))
        publish(peer, argv[3]);
    else if (!strcmp(argv[1], "grant") || !strcmp(argv[1], "dmabuf"))
        check(peer, number(argv[3], UINT32_MAX), !strcmp(argv[1], "dmabuf"));
    else
        return 2;
    return 0;
}
