/* Published copy of mem/build/edudma.c from the bed run sriov-bed-20261212 (sha256 e0c1a34c8c9d2161ba5f239173f7f64fb5ad8ad4e9eea3463434ce91467a28a9): nothing replaced; nothing else is changed. */
// SPDX-License-Identifier: GPL-2.0
#include <linux/module.h>
#include <linux/pci.h>
#include <linux/io.h>
#include <linux/delay.h>
#include <linux/gfp.h>
#include <linux/mm.h>
#include <linux/string.h>
#include <xen/xen.h>
#include <xen/page.h>
#include <xen/interface/xen.h>
#include <xen/interface/memory.h>
#include <asm/xen/hypercall.h>

#define EDU_VENDOR 0x1234
#define EDU_DEVICE 0x11e8
#define EDU_REG_ID 0x00
#define EDU_REG_DMA_SRC 0x80
#define EDU_REG_DMA_DST 0x88
#define EDU_REG_DMA_CNT 0x90
#define EDU_REG_DMA_CMD 0x98
#define EDU_BUF 0x40000
#define EDU_CMD_RUN 0x1
#define EDU_CMD_TO_RAM 0x2

static char *mode = "e2";
module_param(mode, charp, 0444);
MODULE_PARM_DESC(mode, "e2: DMA to a page removed with decrease_reservation; e11: XENMEM_exchange on a page");

static void __iomem *bar;

static int edu_dma(u64 src, u64 dst, bool to_ram)
{
	int i;

	writeq(src, bar + EDU_REG_DMA_SRC);
	writeq(dst, bar + EDU_REG_DMA_DST);
	writeq(PAGE_SIZE, bar + EDU_REG_DMA_CNT);
	writeq(EDU_CMD_RUN | (to_ram ? EDU_CMD_TO_RAM : 0), bar + EDU_REG_DMA_CMD);
	for (i = 0; i < 500; i++) {
		if (!(readq(bar + EDU_REG_DMA_CMD) & EDU_CMD_RUN))
			return 0;
		msleep(20);
	}
	return -ETIMEDOUT;
}

static int count_byte(struct page *p, u8 v)
{
	const u8 *a = page_address(p);
	int i, n = 0;

	for (i = 0; i < PAGE_SIZE; i++)
		n += a[i] == v;
	return n;
}

static long reservation(unsigned int op, xen_pfn_t gfn)
{
	struct xen_memory_reservation res = {
		.nr_extents = 1,
		.extent_order = 0,
		.domid = DOMID_SELF,
	};

	set_xen_guest_handle(res.extent_start, &gfn);
	return HYPERVISOR_memory_op(op, &res);
}

static long exchange(xen_pfn_t gfn)
{
	xen_pfn_t in = gfn, out = gfn;
	struct xen_memory_exchange exch = {
		.in = { .nr_extents = 1, .extent_order = 0, .domid = DOMID_SELF },
		.out = { .nr_extents = 1, .extent_order = 0, .domid = DOMID_SELF },
	};

	set_xen_guest_handle(exch.in.extent_start, &in);
	set_xen_guest_handle(exch.out.extent_start, &out);
	return HYPERVISOR_memory_op(XENMEM_exchange, &exch);
}

static int run(struct pci_dev *pdev)
{
	struct page *src, *blk, *g;
	xen_pfn_t gfn;
	long rc;
	int i, err, ret = 0;
	bool g_present = true;

	src = alloc_page(GFP_KERNEL | GFP_DMA);
	blk = alloc_pages(GFP_KERNEL | GFP_DMA, 2);
	if (!src || !blk) {
		pr_err("EDUDMA: page allocation failed\n");
		ret = -ENOMEM;
		goto out_free;
	}
	g = blk + 1;
	gfn = xen_page_to_gfn(g);
	pr_info("EDUDMA: mode=%s src gfn=%#lx g gfn=%#lx dma addr %#llx, neighbours gfn %#lx %#lx %#lx\n",
		mode, (unsigned long)xen_page_to_gfn(src), (unsigned long)gfn,
		(unsigned long long)page_to_phys(g), (unsigned long)xen_page_to_gfn(blk),
		(unsigned long)xen_page_to_gfn(blk + 2), (unsigned long)xen_page_to_gfn(blk + 3));
	for (i = 0; i < 4; i++)
		memset(page_address(blk + i), 0x4e, PAGE_SIZE);
	memset(page_address(g), 0xc3, PAGE_SIZE);

	memset(page_address(src), 0x5a, PAGE_SIZE);
	err = edu_dma(page_to_phys(src), EDU_BUF, false) ?: edu_dma(EDU_BUF, page_to_phys(g), true);
	pr_info("EDUDMA: control DMA to populated g: rc=%d, bytes of 0x5a in g=%d of %lu\n",
		err, count_byte(g, 0x5a), PAGE_SIZE);

	if (!strcmp(mode, "e11")) {
		rc = exchange(gfn);
		pr_info("EDUDMA: XENMEM_exchange of 1 extent at gfn %#lx returned %ld\n", (unsigned long)gfn, rc);
		memset(page_address(src), 0x6b, PAGE_SIZE);
		err = edu_dma(page_to_phys(src), EDU_BUF, false) ?: edu_dma(EDU_BUF, page_to_phys(g), true);
		pr_info("EDUDMA: DMA to g after the exchange call: rc=%d, bytes of 0x6b in g=%d of %lu\n",
			err, count_byte(g, 0x6b), PAGE_SIZE);
		goto out_check;
	}

	rc = reservation(XENMEM_decrease_reservation, gfn);
	pr_info("EDUDMA: XENMEM_decrease_reservation of gfn %#lx returned %ld\n", (unsigned long)gfn, rc);
	if (rc != 1) {
		ret = -EIO;
		goto out_check;
	}
	g_present = false;
	memset(page_address(src), 0x7c, PAGE_SIZE);
	err = edu_dma(page_to_phys(src), EDU_BUF, false) ?: edu_dma(EDU_BUF, page_to_phys(g), true);
	pr_info("EDUDMA: DMA to removed g done: rc=%d (the IOMMU fault, if any, is in dom0's xl dmesg)\n", err);
	rc = reservation(XENMEM_populate_physmap, gfn);
	pr_info("EDUDMA: XENMEM_populate_physmap of gfn %#lx returned %ld\n", (unsigned long)gfn, rc);
	if (rc == 1) {
		g_present = true;
		pr_info("EDUDMA: repopulated g holds %d bytes of 0x7c of %lu\n", count_byte(g, 0x7c), PAGE_SIZE);
	}

out_check:
	pr_info("EDUDMA: neighbour pages hold 0x4e: %d %d %d of %lu each\n",
		count_byte(blk, 0x4e), count_byte(blk + 2, 0x4e), count_byte(blk + 3, 0x4e), PAGE_SIZE);
out_free:
	if (src)
		__free_page(src);
	if (blk) {
		if (g_present) {
			__free_pages(blk, 2);
		} else {
			pr_err("EDUDMA: g is still removed, so its block of 4 pages is leaked on purpose\n");
		}
	}
	return ret;
}

static int __init edudma_init(void)
{
	struct pci_dev *pdev;
	int err;

	if (!xen_hvm_domain()) {
		pr_err("EDUDMA: not a Xen HVM guest\n");
		return -ENODEV;
	}
	pdev = pci_get_device(EDU_VENDOR, EDU_DEVICE, NULL);
	if (!pdev) {
		pr_err("EDUDMA: no edu device 1234:11e8\n");
		return -ENODEV;
	}
	err = pci_enable_device(pdev);
	if (err)
		goto out_put;
	pci_set_master(pdev);
	bar = pci_iomap(pdev, 0, 0);
	if (!bar) {
		err = -ENOMEM;
		goto out_disable;
	}
	pr_info("EDUDMA: edu %s id %#x\n", pci_name(pdev), readl(bar + EDU_REG_ID));
	err = run(pdev);
	pr_info("EDUDMA: done, result %d\n", err);
	pci_iounmap(pdev, bar);
out_disable:
	pci_clear_master(pdev);
	pci_disable_device(pdev);
out_put:
	pci_dev_put(pdev);
	return err ?: -ECANCELED;
}

module_init(edudma_init);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("One-shot edu DMA probe for the SR-IOV bed memory experiments E2 and E11");
