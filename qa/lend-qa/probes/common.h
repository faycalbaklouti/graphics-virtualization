#ifndef LEND_QA_COMMON_H
#define LEND_QA_COMMON_H

#include <stdbool.h>
#include <stdint.h>
#include <sys/types.h>

enum { LQ_PAGE = 4096, LQ_PAGE_WORDS = 512, LQ_MAX_PAGES = 262144, LQ_NAME_MAX = 16, LQ_MAX_GEN = 65535 };

/* RAW-FORMAT.md section 2: word w of window page p carrying generation g. */
uint64_t lq_word(unsigned gen, uint64_t page, unsigned w);
void lq_fill_page(uint64_t *words, unsigned gen, uint64_t page);
bool lq_page_ok(const uint64_t *words, unsigned gen, uint64_t page);

bool lq_parse_u64(const char *s, uint64_t max, uint64_t *out);
/* allgpu (review 4 F1): canonical decimal only, no 0x and no leading zero, so that a slot has one spelling */
bool lq_parse_dec(const char *s, uint64_t max, uint64_t *out);
bool lq_parse_name(const char *s);
const char *lq_errno_name(int err);

/* The only calls that reach /dev/xen, a GPU, the hypervisor's CPUID leaves or the guest's hugetlb pool (lq_mmap, for
 * lend-guest's RAM extent, R6-R59); tests link a test double instead (seam_real.c). */
int lq_open_device(const char *path, int flags);
int lq_ioctl(int fd, unsigned long request, void *arg);
void lq_cpuid(uint32_t leaf, uint32_t subleaf, uint32_t regs[4]);
void *lq_mmap(void *addr, size_t len, int prot, int flags, int fd, off_t off);

#endif
