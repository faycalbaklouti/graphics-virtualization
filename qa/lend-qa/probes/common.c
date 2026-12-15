#include "common.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

uint64_t lq_word(unsigned gen, uint64_t page, unsigned w)
{
	return (uint64_t)gen << 48 | (page & 0xffffffffu) << 16 | w;
}

void lq_fill_page(uint64_t *words, unsigned gen, uint64_t page)
{
	for (unsigned w = 0; w < LQ_PAGE_WORDS; w++)
		words[w] = lq_word(gen, page, w);
}

bool lq_page_ok(const uint64_t *words, unsigned gen, uint64_t page)
{
	for (unsigned w = 0; w < LQ_PAGE_WORDS; w++)
		if (words[w] != lq_word(gen, page, w))
			return false;
	return true;
}

bool lq_parse_u64(const char *s, uint64_t max, uint64_t *out)
{
	bool hex = s[0] == '0' && s[1] == 'x';
	const char *digits = hex ? s + 2 : s;
	char *end;

	if (!*digits || !strchr("0123456789abcdefABCDEF", *digits) || (!hex && (*digits < '0' || *digits > '9')))
		return false;
	errno = 0;
	unsigned long long v = strtoull(digits, &end, hex ? 16 : 10);
	if (errno || *end || v > max)
		return false;
	*out = v;
	return true;
}

bool lq_parse_dec(const char *s, uint64_t max, uint64_t *out)
{
	return (s[0] != '0' || !s[1]) && lq_parse_u64(s, max, out);
}

bool lq_parse_name(const char *s)
{
	size_t n = strlen(s);

	return n >= 1 && n <= LQ_NAME_MAX && strspn(s, "abcdefghijklmnopqrstuvwxyz0123456789_") == n;
}

const char *lq_errno_name(int err)
{
	static const struct { int err; const char *name; } names[] = {
		{ EPERM, "EPERM" }, { ENOENT, "ENOENT" }, { ESRCH, "ESRCH" }, { EINTR, "EINTR" }, { EIO, "EIO" },
		{ ENXIO, "ENXIO" }, { E2BIG, "E2BIG" }, { EBADF, "EBADF" }, { ECHILD, "ECHILD" }, { EAGAIN, "EAGAIN" },
		{ ENOMEM, "ENOMEM" }, { EACCES, "EACCES" }, { EFAULT, "EFAULT" }, { EBUSY, "EBUSY" }, { EEXIST, "EEXIST" },
		{ EXDEV, "EXDEV" }, { ENODEV, "ENODEV" }, { ENOTDIR, "ENOTDIR" }, { EISDIR, "EISDIR" }, { EINVAL, "EINVAL" },
		{ ENFILE, "ENFILE" }, { EMFILE, "EMFILE" }, { ENOTTY, "ENOTTY" }, { EFBIG, "EFBIG" }, { ENOSPC, "ENOSPC" },
		{ ESPIPE, "ESPIPE" }, { EROFS, "EROFS" }, { EPIPE, "EPIPE" }, { ERANGE, "ERANGE" }, { ENOSYS, "ENOSYS" },
		{ EOPNOTSUPP, "EOPNOTSUPP" }, { ENOTSOCK, "ENOTSOCK" }, { ECONNREFUSED, "ECONNREFUSED" },
		{ ETIMEDOUT, "ETIMEDOUT" }, { EOVERFLOW, "EOVERFLOW" }, { ENODATA, "ENODATA" }, { EHOSTDOWN, "EHOSTDOWN" },
		{ EPROTO, "EPROTO" },
	};
	static char other[16];

	for (size_t i = 0; i < sizeof names / sizeof names[0]; i++)
		if (names[i].err == err)
			return names[i].name;
	snprintf(other, sizeof other, "E%d", err);
	return other;
}
