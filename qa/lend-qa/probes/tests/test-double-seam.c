/* TEST DOUBLE of lq_open_device and lq_ioctl: records each ioctl's bytes; no device or hypervisor is touched. */
#include <errno.h>
#include <fcntl.h>
#include <linux/ioctl.h>
#include <string.h>
#include <unistd.h>

#include "../common.h"
#include "../uapi/xen-privcmd-lend.h"
#include "test-double.h"

struct lq_double lq_double;

int lq_open_device(const char *path, int flags)
{
	(void)path;
	if (lq_double.open_errno) {
		errno = lq_double.open_errno;
		lq_double.open_errno = 0;
		return -1;
	}
	return open(lq_double.device ? lq_double.device : "/dev/null", flags | O_CLOEXEC);
}

int lq_ioctl(int fd, unsigned long request, void *arg)
{
	size_t size = _IOC_SIZE(request);

	lq_double.calls++;
	lq_double.last_request = request;
	memset(lq_double.last_arg, 0, sizeof lq_double.last_arg);
	memcpy(lq_double.last_arg, arg, size < sizeof lq_double.last_arg ? size : sizeof lq_double.last_arg);
	if (lq_double.calls <= LQ_DOUBLE_HISTORY) {
		lq_double.requests[lq_double.calls - 1] = request;
		memcpy(lq_double.args[lq_double.calls - 1], lq_double.last_arg, sizeof lq_double.last_arg);
	}
	if (fd < 0) {
		errno = EBADF;
		return -1;
	}
	if (lq_double.fail_errno) {
		errno = lq_double.fail_errno;
		lq_double.fail_errno = 0;
		return -1;
	}
	if (request == IOCTL_PRIVCMD_MMAPBATCH_V2 && lq_double.frame_err)
		*((struct privcmd_mmapbatch_v2 *)arg)->err = lq_double.frame_err;
	if (request == IOCTL_PRIVCMD_HYPERCALL && lq_double.next_result < lq_double.nr_results)
		return lq_double.results[lq_double.next_result++];
	return request == IOCTL_PRIVCMD_LEND_OPEN ? open("/dev/null", O_RDWR | O_CLOEXEC) : 0;
}
