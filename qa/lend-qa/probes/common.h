#ifndef LEND_QA_COMMON_H
#define LEND_QA_COMMON_H

#include <stdbool.h>
#include <stdint.h>

enum { LQ_PAGE = 4096, LQ_PAGE_WORDS = 512, LQ_MAX_PAGES = 262144, LQ_NAME_MAX = 16, LQ_MAX_GEN = 65535 };

/* RAW-FORMAT.md section 2: word w of window page p carrying generation g. */
uint64_t lq_word(unsigned gen, uint64_t page, unsigned w);
void lq_fill_page(uint64_t *words, unsigned gen, uint64_t page);
bool lq_page_ok(const uint64_t *words, unsigned gen, uint64_t page);

bool lq_parse_u64(const char *s, uint64_t max, uint64_t *out);
bool lq_parse_name(const char *s);
const char *lq_errno_name(int err);

/* The only calls that reach /dev/xen or a GPU; tests link a test double instead (seam_real.c). */
int lq_open_device(const char *path, int flags);
int lq_ioctl(int fd, unsigned long request, void *arg);

#endif
