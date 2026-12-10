/* TEST DOUBLE of the device seam (common.h): no /dev/xen, no GPU, no hypervisor. */
#ifndef LEND_QA_TEST_DOUBLE_H
#define LEND_QA_TEST_DOUBLE_H

#include <stdint.h>

enum { LQ_DOUBLE_HISTORY = 32 };

struct lq_double {
	unsigned long last_request;
	uint8_t last_arg[64];
	unsigned calls;
	int fail_errno;		/* the next lq_ioctl fails with this errno, then it is cleared */
	unsigned long requests[LQ_DOUBLE_HISTORY];	/* calls 1..LQ_DOUBLE_HISTORY since the last memset */
	uint8_t args[LQ_DOUBLE_HISTORY][64];
	int results[LQ_DOUBLE_HISTORY];	/* IOCTL_PRIVCMD_HYPERCALL calls 1..nr_results return these, later ones 0 */
	unsigned nr_results, next_result;
	int open_errno;		/* the next lq_open_device fails with this errno, then it is cleared */
	const char *device;	/* what lq_open_device opens instead of /dev/null (which cannot be mapped), if set */
	int frame_err;		/* what IOCTL_PRIVCMD_MMAPBATCH_V2 writes as the first frame's error, if not 0 */
};

extern struct lq_double lq_double;

#endif
