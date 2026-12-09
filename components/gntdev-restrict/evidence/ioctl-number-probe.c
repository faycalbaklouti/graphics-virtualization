#include <stdint.h>
#include <stdio.h>
#include <sys/ioctl.h>
typedef uint16_t domid_t;
typedef uint32_t grant_ref_t;
#include <xen/gntdev.h>

int main(void)
{
	printf("IOCTL_GNTDEV_RESTRICT_DOMID=%#x sizeof(struct ioctl_gntdev_restrict_domid)=%zu\n",
	       (unsigned int)IOCTL_GNTDEV_RESTRICT_DOMID,
	       sizeof(struct ioctl_gntdev_restrict_domid));
	printf("IOCTL_GNTDEV_DMABUF_IMP_RELEASE=%#x (number 12, for comparison)\n",
	       (unsigned int)IOCTL_GNTDEV_DMABUF_IMP_RELEASE);
	return 0;
}
