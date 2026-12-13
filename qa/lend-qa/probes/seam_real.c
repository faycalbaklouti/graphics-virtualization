#include "common.h"

#include <cpuid.h>
#include <fcntl.h>
#include <sys/ioctl.h>
#include <sys/mman.h>

int lq_open_device(const char *path, int flags)
{
	return open(path, flags | O_CLOEXEC);
}

int lq_ioctl(int fd, unsigned long request, void *arg)
{
	return ioctl(fd, request, arg);
}

void lq_cpuid(uint32_t leaf, uint32_t subleaf, uint32_t regs[4])
{
	__cpuid_count(leaf, subleaf, regs[0], regs[1], regs[2], regs[3]);
}

void *lq_mmap(void *addr, size_t len, int prot, int flags, int fd, off_t off)
{
	return mmap(addr, len, prot, flags, fd, off);
}
