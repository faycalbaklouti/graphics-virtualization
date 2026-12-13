#ifndef LEND_QA_GUEST_H
#define LEND_QA_GUEST_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

struct lq_guest_paths {
	const char *memmap;
	const char *xenbus;
	const char *devmem;
	const char *privcmd;
	const char *pagemap;
};

struct lq_window {
	uint64_t base, size, e820_start, e820_len;
	volatile uint64_t *map;
};

enum { LQ_XS_DIRECTORY = 1, LQ_XS_READ = 2, LQ_XS_ERROR = 16 };

int lq_guest_main(int argc, char **argv, FILE *out, const struct lq_guest_paths *paths);

int lq_e820_find(const char *memmap, uint64_t base, uint64_t size, uint64_t *start, uint64_t *len);
int lq_xs_request(int fd, uint32_t type, const char *path, char *reply, size_t cap, size_t *len);
int lq_xenstore_window(int fd, uint64_t *base, uint64_t *size, char *why, size_t n);
int lq_window_open(const struct lq_guest_paths *paths, struct lq_window *w, char *why, size_t n);

/* check, fill or write of pages [first, first + n) of the window: one CHECK, FILL or WRITE line */
void lq_guest_pages(FILE *out, struct lq_window *w, const char *cmd, uint64_t first, uint64_t n, unsigned gen);
/* THREADS threads, thread i pinned to CPU i, sweep pages [first, first + pages) for MS ms. Unsliced, every thread sweeps
 * every page and prints an OBS line for each change it reads. SLICED (S10; pages a multiple of threads), thread i sweeps
 * only slice i of pages / threads pages and prints only its first read and any read of a wrong generation. */
int lq_guest_run(FILE *out, struct lq_window *w, uint64_t first, uint64_t pages, unsigned threads, uint64_t ms,
		 bool sliced);
int lq_guest_read(FILE *out, struct lq_window *w, uint64_t first, uint64_t pages, unsigned gen, unsigned cpu);
int lq_guest_hcall(FILE *out, const struct lq_guest_paths *paths, struct lq_window *w, const char *op, uint64_t page,
		   int ram);
/* The peer form: another qube's grant-map, grant-copy or foreign-map of page gfn of domain dom (S08) */
enum { LQ_MAX_DOMID = 0x7FEF };
#define LQ_MAX_GFN ((1ull << 40) - 1)
int lq_guest_peer(FILE *out, const struct lq_guest_paths *paths, const char *op, uint64_t dom, uint64_t gfn);

#endif
