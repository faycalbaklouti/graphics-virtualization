/* SPDX-License-Identifier: MIT */
/*
 * Userspace shim, not a Xen header: <xen/privcmd.h> (the privcmd lane's
 * include/uapi/xen/privcmd.h after headers_install) includes
 * <xen/interface/xen.h>, a kernel-internal header, for two types only.  They
 * are defined here as in Xen's public headers: domid_t (xen.h) and xen_pfn_t
 * (arch-x86/xen.h, x86_64).
 */
#ifndef LENDTEST_XEN_INTERFACE_XEN_H
#define LENDTEST_XEN_INTERFACE_XEN_H
#include <stdint.h>
typedef uint16_t domid_t;
typedef unsigned long xen_pfn_t;
#endif
