/*
 * Freestanding stand-ins for the few C library functions the harness driver
 * uses, for the KVM guest (kvmrun.c), plus the guest's own services.
 */
#ifndef LEND_VMLIB_H
#define LEND_VMLIB_H

#include <stdarg.h>
#include <stddef.h>

int vm_printf(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
int vm_snprintf(char *buf, size_t size, const char *fmt, ...)
    __attribute__((format(printf, 3, 4)));
int vm_vsnprintf(char *buf, size_t size, const char *fmt, va_list ap);
size_t vm_strlen(const char *s);
int vm_strcmp(const char *a, const char *b);
void *memset(void *d, int c, size_t n);

/* Port 0xf4: the group's exit status. */
void vm_exit(int status) __attribute__((noreturn));
/* Map [va, va + size) to guest physical gpa, 2MiB pages, all aligned. */
void vm_map(unsigned long va, unsigned long gpa, unsigned long size);
/* Run fn on a stack whose top is sp. */
void vm_call_on_stack(void (*fn)(void), void *sp);

/* The driver's names for them. */
#define printf vm_printf
#define snprintf vm_snprintf
#define strlen vm_strlen
#define strcmp vm_strcmp

#endif
