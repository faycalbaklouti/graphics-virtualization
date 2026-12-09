/*
 * TEST DOUBLE ENVIRONMENT for the harness in a KVM guest (kvmrun.c):
 * console output, exit status, formatted printing, the exception table and
 * extra page-table mappings.
 */
#include <stdint.h>

#include "vmlib.h"

#define PORT_CON  0xe9
#define PORT_EXIT 0xf4

static inline void outb(uint16_t port, uint8_t v)
{
    asm volatile ( "outb %0, %1" : : "a" (v), "Nd" (port) );
}

void vm_exit(int status)
{
    outb(PORT_EXIT, status);
    for ( ; ; )
        asm volatile ( "cli; hlt" );
}

size_t vm_strlen(const char *s)
{
    size_t n = 0;

    while ( s[n] )
        n++;
    return n;
}

int vm_strcmp(const char *a, const char *b)
{
    for ( ; *a && *a == *b; a++, b++ )
        ;
    return (unsigned char)*a - (unsigned char)*b;
}

/* %[-#0][width][l|z](d|i|u|x|p|s|c|%), as the driver uses them. */
int vm_vsnprintf(char *buf, size_t size, const char *fmt, va_list ap)
{
    size_t n = 0;

#define PUT(ch) do { if ( n + 1 < size ) buf[n] = (ch); n++; } while ( 0 )
    for ( ; *fmt; fmt++ )
    {
        char tmp[32], *s;
        int left = 0, alt = 0, zero = 0, lng = 0, neg = 0, width = 0, len;
        unsigned long long v = 0;
        unsigned int base = 10;

        if ( *fmt != '%' )
        {
            PUT(*fmt);
            continue;
        }
        for ( fmt++; ; fmt++ )
            if ( *fmt == '-' )
                left = 1;
            else if ( *fmt == '#' )
                alt = 1;
            else if ( *fmt == '0' )
                zero = 1;
            else
                break;
        while ( *fmt >= '0' && *fmt <= '9' )
            width = width * 10 + *fmt++ - '0';
        while ( *fmt == 'l' || *fmt == 'z' )
        {
            lng = 1;
            fmt++;
        }

        switch ( *fmt )
        {
        case 's':
            s = va_arg(ap, char *);
            if ( !s )
                s = "(null)";
            break;
        case 'c':
            tmp[0] = va_arg(ap, int);
            tmp[1] = 0;
            s = tmp;
            break;
        case 'd': case 'i':
        {
            long long x = lng ? va_arg(ap, long) : va_arg(ap, int);

            neg = x < 0;
            v = neg ? -(unsigned long long)x : (unsigned long long)x;
            goto number;
        }
        case 'p':
            alt = lng = 1;
            /* fall through */
        case 'x': case 'u':
            v = lng ? va_arg(ap, unsigned long) : va_arg(ap, unsigned int);
            base = *fmt == 'u' ? 10 : 16;
            goto number;
        default:
            PUT(*fmt);
            continue;
        }
        goto out;

    number:
        s = tmp + sizeof(tmp) - 1;
        *s = 0;
        do {
            *--s = "0123456789abcdef"[v % base];
            v /= base;
        } while ( v );
        if ( alt && base == 16 && (s[0] != '0' || s[1]) )
        {
            *--s = 'x';
            *--s = '0';
        }
        if ( neg )
            *--s = '-';

    out:
        len = vm_strlen(s);
        for ( ; !left && len < width; width-- )
            PUT(zero ? '0' : ' ');
        while ( *s )
            PUT(*s++);
        for ( ; left && len < width; width-- )
            PUT(' ');
    }
#undef PUT
    if ( size )
        buf[n < size ? n : size - 1] = 0;

    return n;
}

int vm_snprintf(char *buf, size_t size, const char *fmt, ...)
{
    va_list ap;
    int n;

    va_start(ap, fmt);
    n = vm_vsnprintf(buf, size, fmt, ap);
    va_end(ap);

    return n;
}

int vm_printf(const char *fmt, ...)
{
    char buf[512];
    va_list ap;
    int n, i;

    va_start(ap, fmt);
    n = vm_vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    for ( i = 0; buf[i]; i++ )
        outb(PORT_CON, buf[i]);

    return n;
}

/* The exception table: every vector goes to vm_exception() (main.c). */
struct gate {
    uint16_t off0, sel;
    uint8_t ist, type;
    uint16_t off1;
    uint32_t off2, zero;
} __attribute__((packed));

static struct gate idt[32] __attribute__((aligned(16)));
extern const char vm_exc_stubs[];

static void idt_init(void)
{
    struct { uint16_t limit; uint64_t base; } __attribute__((packed)) d = {
        sizeof(idt) - 1, (uintptr_t)idt };
    unsigned int i;

    for ( i = 0; i < 32; i++ )
    {
        uintptr_t a = (uintptr_t)vm_exc_stubs + 16 * i;

        idt[i] = (struct gate){ a & 0xffff, 8, 0, 0x8e, (a >> 16) & 0xffff,
                                a >> 32, 0 };
    }
    asm volatile ( "lidt %0" : : "m" (d) );
}

/* Page tables for vm_map(), identity mapped like everything below 64MiB. */
static uint64_t pt_pool[16][512] __attribute__((aligned(4096)));
static unsigned int pt_used;

static uint64_t *pt_next(uint64_t *e)
{
    if ( !(*e & 1) )
    {
        if ( pt_used == sizeof(pt_pool) / sizeof(pt_pool[0]) )
        {
            printf("  CRASH: vm_map has no page table left\n");
            vm_exit(6);
        }
        memset(pt_pool[pt_used], 0, sizeof(pt_pool[0]));
        *e = (uintptr_t)pt_pool[pt_used++] | 3;
    }
    if ( *e & 0x80 )
    {
        printf("  CRASH: vm_map over a large page\n");
        vm_exit(6);
    }

    return (uint64_t *)(uintptr_t)(*e & 0x000ffffffffff000UL);
}

void vm_map(unsigned long va, unsigned long gpa, unsigned long size)
{
    uint64_t *pml4;

    asm volatile ( "mov %%cr3, %0" : "=r" (pml4) );
    pml4 = (uint64_t *)((uintptr_t)pml4 & ~0xfffUL);
    for ( ; size; va += 1UL << 21, gpa += 1UL << 21, size -= 1UL << 21 )
    {
        uint64_t *pdpt = pt_next(&pml4[(va >> 39) & 511]);
        uint64_t *pd = pt_next(&pdpt[(va >> 30) & 511]);

        pd[(va >> 21) & 511] = gpa | 0x83;
    }
    asm volatile ( "mov %%cr3, %%rax; mov %%rax, %%cr3" : : : "rax", "memory" );
}

void vm_call_on_stack(void (*fn)(void), void *sp)
{
    asm volatile ( "mov %%rsp, %%rbx; mov %1, %%rsp; call *%0; mov %%rbx, %%rsp"
                   : : "r" (fn), "r" (sp)
                   : "rax", "rbx", "rcx", "rdx", "rsi", "rdi", "r8", "r9", "r10",
                     "r11", "memory", "cc" );
}

int vm_main(unsigned long group, unsigned long arg);
void vm_start(unsigned long group, unsigned long arg);

void vm_start(unsigned long group, unsigned long arg)
{
    idt_init();
    vm_exit(vm_main(group, arg));
}
