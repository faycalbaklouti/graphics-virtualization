/* Byte-wise mem* for the hypervisor objects, whose hidden references cannot
 * bind to the shared C library. */
#include <stddef.h>

void *memcpy(void *d, const void *s, size_t n);
void *memmove(void *d, const void *s, size_t n);
void *memset(void *d, int c, size_t n);
int memcmp(const void *a, const void *b, size_t n);

void *memcpy(void *d, const void *s, size_t n)
{
    unsigned char *dd = d;
    const unsigned char *ss = s;

    while ( n-- )
        *dd++ = *ss++;
    return d;
}

void *memmove(void *d, const void *s, size_t n)
{
    unsigned char *dd = d;
    const unsigned char *ss = s;

    if ( dd < ss )
        while ( n-- )
            *dd++ = *ss++;
    else
        while ( n-- )
            dd[n] = ss[n];
    return d;
}

void *memset(void *d, int c, size_t n)
{
    unsigned char *dd = d;

    while ( n-- )
        *dd++ = c;
    return d;
}

int memcmp(const void *a, const void *b, size_t n)
{
    const unsigned char *x = a, *y = b;

    for ( ; n; n--, x++, y++ )
        if ( *x != *y )
            return *x - *y;
    return 0;
}
