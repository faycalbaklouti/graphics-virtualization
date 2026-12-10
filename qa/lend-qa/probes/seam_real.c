#include "common.h"

#include <fcntl.h>
#include <sys/ioctl.h>

int lq_open_device(const char *path, int flags)
{
	return open(path, flags | O_CLOEXEC);
}

int lq_ioctl(int fd, unsigned long request, void *arg)
{
	return ioctl(fd, request, arg);
}
