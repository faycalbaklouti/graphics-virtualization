/*
 * TEST DOUBLE: the smallest hypervisor environment the tested paths need,
 * built with Xen's own headers and compiler flags.  It provides a fake
 * borrower and emulator domain, a fake current vCPU (through a struct
 * cpu_info at the top of a STACK_SIZE-aligned stack, where Xen looks for
 * it), single-CPU locks and allocations that fail unless a test asks
 * otherwise.  For the p2m tests it also provides a small machine: frames
 * [FT_BASE, FT_BASE + FT_NR) have a page_info in ftable[] (reached through
 * the PDX offset tables, which this file defines) and memory in fmem[]; the
 * first FT_POOL of them are the borrower's paging pool.  TLB flushes are
 * counted, not done.  The code under test is the real hypervisor objects
 * linked next to it.
 */
#include <xen/sched.h>
#include <xen/domain_page.h>
#include <xen/event.h>
#include <xen/ioreq.h>
#include <xen/mem_lending.h>
#include <xen/xmalloc.h>
#include <asm/current.h>
#include <asm/p2m.h>
#include <asm/paging.h>
#include <asm/processor.h>
#include <asm/hvm/vmx/vmcs.h>
#include <asm/hvm/vmx/vmx.h>
#include <asm/hvm/vlapic.h>
#include <asm/apicdef.h>
#include <public/hvm/dm_op.h>
#include <public/hvm/hvm_op.h>
#include <public/hvm/params.h>
#include <public/memory.h>
#include <public/sched.h>
#include <xen/guest_access.h>
#include <xen/hypercall.h>

#include "mm-locks.h"
#include "p2m.h"            /* arch/x86/mm/p2m.h: ept_p2m_init() */
#include "harness.h"

void harness_unexpected_call(const char *name);

/* Static in p2m-pt.c and p2m-ept.c; the harness globalizes them. */
unsigned long p2m_type_to_flags(const struct p2m_domain *p2m, p2m_type_t t,
                                mfn_t mfn, unsigned int level);
void ept_p2m_type_to_flags(const struct p2m_domain *p2m, ept_entry_t *entry);

struct vmx_caps vmx_caps;                   /* no EPT A/D bits */

/*
 * In the KVM guest the domains are reached through Xen's directmap, so that
 * page owners (page_get_owner()) can point at them.  A Linux process cannot
 * map the directmap, and uses them where they are.
 */
#ifdef HARNESS_VM
#define DMAP(p) ((typeof(p))((unsigned long)(p) + DIRECTMAP_VIRT_START))
#else
#define DMAP(p) (p)
#endif
static struct domain borrower_s __aligned(PAGE_SIZE);
static struct domain emulator_s __aligned(PAGE_SIZE);
#define bdom (*DMAP(&borrower_s))
#define edom (*DMAP(&emulator_s))
static struct vcpu emu_vcpu, bvcpu0, bvcpu1;
static struct vcpu *bvcpus[2];
static struct p2m_domain dummy_p2m;
static struct ioreq_server lend_server;

static bool dying_at_lend_lock;
extern spinlock_t lend_lock;

void _spin_lock(spinlock_t *lock)
{
    /* Round-1 Gemini F3: the borrower starts dying meanwhile. */
    if ( dying_at_lend_lock && lock == &lend_lock )
    {
        dying_at_lend_lock = false;
        borrower_s.is_dying = DOMDYING_dying;
    }
}
void _spin_unlock(spinlock_t *lock) { (void)lock; }
bool _spin_is_locked(const spinlock_t *lock) { (void)lock; return true; }

/* Lock debugging (CONFIG_DEBUG_LOCKS): nothing to check on one CPU. */
void check_lock(union lock_debug *debug, bool try)
{
    (void)debug;
    (void)try;
}

void lock_enter(const union lock_debug *debug)
{
    (void)debug;
}

void lock_exit(const union lock_debug *debug)
{
    (void)debug;
}

/*
 * Recursive locks keep their count: the mm lock order checks read it.  The
 * borrower's IOREQ Server lock is counted, and may start the borrower dying
 * (as domain_kill() could, just before the lock is taken).
 */
static unsigned int bdom_ioreq_locks;
static bool dying_at_ioreq_lock;

/*
 * Round 3: pauses of the current domain or vCPU and the borrower's IOREQ
 * Server lock taken by the borrower itself are counted (RR1); "another CPU"
 * can hold that lock for rspin_trylock() (ioreq_busy); the lender's unmap can
 * run right after the lock was released (RR3); and the cost of a revocation
 * is counted (p2m write locks, calls through the p2m hooks).
 */
static struct env_r3_counts r3;
static bool ioreq_busy, unmap_at_unlock;
static bool env_lookup;                 /* the harness's own p2m lookups */
static long unmap_rc;

void _rspin_lock(rspinlock_t *lock)
{
    if ( lock == &bdom.ioreq_server.lock )
    {
        bdom_ioreq_locks++;
        if ( current->domain == &bdom )
            r3.self_ioreq_spins++;
        if ( dying_at_ioreq_lock )
        {
            dying_at_ioreq_lock = false;
            bdom.is_dying = DOMDYING_dying;
        }
    }
    lock->recurse_cpu = 0;
    lock->recurse_cnt++;
}

bool _rspin_trylock(rspinlock_t *lock)
{
    if ( lock == &bdom.ioreq_server.lock )
    {
        r3.ioreq_trylocks++;
        if ( ioreq_busy )
            return false;
        bdom_ioreq_locks++;
    }
    lock->recurse_cpu = 0;
    lock->recurse_cnt++;

    return true;
}

void _rspin_unlock(rspinlock_t *lock)
{
    if ( --lock->recurse_cnt )
        return;
    lock->recurse_cpu = SPINLOCK_NO_CPU;
    if ( lock == &bdom.ioreq_server.lock && unmap_at_unlock )
    {
        unmap_at_unlock = false;
        unmap_rc = env_lend_dmop(DMOP_UNMAP_LEND, ENV_WIN_FIRST, ENV_WIN_NR, 1);
    }
}

static void maybe_publish(const percpu_rwlock_t *lock);

/* One CPU and no readers: taking the write side is all there is to do. */
void _percpu_write_lock(percpu_rwlock_t **per_cpudata,
                        percpu_rwlock_t *percpu_rwlock)
{
    (void)per_cpudata;
    if ( percpu_rwlock == &dummy_p2m.lock.lock )
        r3.p2m_locks++;
    maybe_publish(percpu_rwlock);
    preempt_disable();
    atomic_set(&percpu_rwlock->rwlock.cnts, _write_lock_val());
    percpu_rwlock->writer_activating = 1;
}

static bool alloc_fails = true;
static char arena[64 * 1024] __aligned(PAGE_SIZE);
static unsigned long arena_used;

void *_xzalloc(unsigned long size, unsigned long align)
{
    void *p;

    if ( alloc_fails )
        return NULL;
    arena_used = ROUNDUP(arena_used, align ? align : 1);
    if ( size > sizeof(arena) - arena_used )
        harness_unexpected_call("_xzalloc: harness arena exhausted");
    p = arena + arena_used;
    arena_used += size;
    memset(p, 0, size);

    return p;
}

void *_xmalloc(unsigned long size, unsigned long align)
{
    return _xzalloc(size, align);
}

void xfree(void *p)
{
    (void)p;
}

struct page_info *alloc_domheap_pages(struct domain *d, unsigned int order,
                                      unsigned int memflags)
{
    (void)d;
    (void)order;
    (void)memflags;
    return NULL;
}

void env_init(void *stack_top)
{
    struct cpu_info *ci = (struct cpu_info *)stack_top - 1;

    ci->processor_id = 0;
    ci->current_vcpu = &emu_vcpu;
    atomic_set(&bdom.refcnt, 1);
    atomic_set(&edom.refcnt, 1);
    emu_vcpu.domain = &edom;
    edom.target = &bdom;            /* the borrower's device model */
    bdom.options = XEN_DOMCTL_CDF_hvm | XEN_DOMCTL_CDF_hap;
    bdom.max_vcpus = 2;
    bdom.vcpu = bvcpus;
    bvcpus[0] = &bvcpu0;
    bvcpu0.domain = bvcpu1.domain = &bdom;
    dummy_p2m.domain = &bdom;
}

unsigned long env_cpu_info_size(void)
{
    return sizeof(struct cpu_info);
}

int env_p2m_invalid(void)
{
    return p2m_invalid;
}

int env_lent_type(unsigned int flags, int ram)
{
    return p2m_lent_type(flags, ram);
}

void env_npt(unsigned int type, struct leaf_res *r)
{
    unsigned long f = p2m_type_to_flags(&dummy_p2m, type,
                                        _mfn(ENV_RAM_MFN), 0);

    r->npt_flags = f;
    r->npt_present = !!(f & _PAGE_PRESENT);
    r->npt_rw = !!(f & _PAGE_RW);
    r->npt_nx = !!(f & _PAGE_NX_BIT);
    r->npt_type = (f >> 12) & 0x7f;
    r->npt_pat_index = (f & _PAGE_PAT ? 4 : 0) | (f & _PAGE_PCD ? 2 : 0) |
                       (f & _PAGE_PWT ? 1 : 0);
    r->npt_memtype = (XEN_MSR_PAT >> (8 * r->npt_pat_index)) & 0xff;
}

void env_ept(unsigned int type, struct leaf_res *r)
{
    ept_entry_t e = { .sa_p2mt = type, .access = p2m_access_rwx };
    bool ipat = false;

    r->ept_emt = epte_get_entry_emt(&bdom, _gfn(0x100), INVALID_MFN, 0,
                                    &ipat, type);
    r->ept_ipat = ipat;
    ept_p2m_type_to_flags(&dummy_p2m, &e);
    r->ept_r = e.r;
    r->ept_w = e.w;
    r->ept_x = e.x;
}

/* The borrower's servers are all gone, as after relinquish. */
long env_dmop(unsigned int which, int dying)
{
    struct xen_dm_op op = {};
    bool const_op = true;

    /* dying 1: Xen's teardown of the borrower has run; 2: not yet. */
    bdom.is_dying = dying ? DOMDYING_dying : DOMDYING_alive;
    if ( dying == 1 )
        mem_lending_domain_teardown(&bdom);
    switch ( which )
    {
    case DMOP_CREATE_LENDING:
        op.op = XEN_DMOP_create_ioreq_server;
        op.u.create_ioreq_server.handle_bufioreq = HVM_IOREQSRV_BUFIOREQ_OFF;
        op.u.create_ioreq_server.flags = XEN_DMOP_IOREQ_SERVER_LENDING;
        break;
    case DMOP_MAP_LEND:
        op.op = XEN_DMOP_map_io_range_to_ioreq_server;
        op.u.map_io_range_to_ioreq_server.type = XEN_DMOP_IO_RANGE_LEND;
        op.u.map_io_range_to_ioreq_server.start = 0x100;
        op.u.map_io_range_to_ioreq_server.end = 0x1ff;
        break;
    case DMOP_UNMAP_LEND:
        op.op = XEN_DMOP_unmap_io_range_from_ioreq_server;
        op.u.unmap_io_range_from_ioreq_server.type = XEN_DMOP_IO_RANGE_LEND;
        op.u.unmap_io_range_from_ioreq_server.start = 0x100;
        op.u.unmap_io_range_from_ioreq_server.end = 0x1ff;
        break;
    case DMOP_LEND_REVOKE:
        op.op = XEN_DMOP_lend_revoke;
        op.u.lend_revoke.first_gfn = 0x100;
        op.u.lend_revoke.nr = 1;
        break;
    case DMOP_DESTROY:
        op.op = XEN_DMOP_destroy_ioreq_server;
        break;
    }

    return ioreq_server_dm_op(&op, &bdom, &const_op);
}

int env_map(unsigned int flags, int dying)
{
    bdom.is_dying = dying ? DOMDYING_dying : DOMDYING_alive;
    return mem_lending_map(&bdom, flags, 0x1234, _gfn(0x100));
}

static void install_lend_server(void)
{
    bdom.is_dying = DOMDYING_alive;
    lend_server.target = &bdom;
    lend_server.emulator = &edom;
    lend_server.lending = true;
    lend_server.lend_acquired = false;
    INIT_LIST_HEAD(&lend_server.ioreq_vcpu_list);
    bdom.ioreq_server.server[0] = &lend_server;
}

long env_enable_unacquired(void)
{
    struct xen_dm_op op = { .op = XEN_DMOP_set_ioreq_server_state };
    bool const_op = true;
    long rc;

    install_lend_server();
    op.u.set_ioreq_server_state.enabled = 1;
    rc = ioreq_server_dm_op(&op, &bdom, &const_op);
    bdom.ioreq_server.server[0] = NULL;

    return rc;
}

int env_acquire(int all_vcpus)
{
    mfn_t mfn;
    int rc;

    install_lend_server();
    bvcpus[1] = all_vcpus ? &bvcpu1 : NULL;
    rc = ioreq_server_get_frame(&bdom, 0,
                                XENMEM_resource_ioreq_server_frame_ioreq(0),
                                &mfn);
    bdom.ioreq_server.server[0] = NULL;

    return rc;
}

/* The small machine. */
#define FT_BASE ENV_FT_BASE
#define FT_NR   256UL
#define FT_POOL 128UL

static struct page_info ftable[FT_NR] __aligned(64);
static uint8_t fmem[FT_NR][PAGE_SIZE] __aligned(PAGE_SIZE);
static bool pool_used[FT_POOL];
static struct paging_mode hostmode;         /* only its address is used */
static unsigned int tlb_flushes;
static bool is_ept;

/* common/pdx.c: one offset for every region maps ftable[] to FT_BASE. */
unsigned int pfn_index_shift, pdx_index_shift;
unsigned long pfn_pdx_lookup[CONFIG_PDX_NR_LOOKUP];
unsigned long pdx_pfn_lookup[CONFIG_PDX_NR_LOOKUP];

bool __mfn_valid(unsigned long mfn)
{
    return mfn - FT_BASE < FT_NR;
}

void *map_domain_page(mfn_t mfn)
{
    if ( mfn_x(mfn) - FT_BASE >= FT_NR )
        harness_unexpected_call("map_domain_page of a frame without memory");

    return fmem[mfn_x(mfn) - FT_BASE];
}

void unmap_domain_page(const void *ptr)
{
    (void)ptr;
}

static struct page_info *cf_check pool_alloc(struct domain *d)
{
    unsigned int i;

    (void)d;
    for ( i = 0; i < FT_POOL; i++ )
        if ( !pool_used[i] )
        {
            pool_used[i] = true;
            memset(fmem[i], 0, PAGE_SIZE);
            return &ftable[i];
        }

    return NULL;
}

static void cf_check pool_free(struct domain *d, struct page_info *pg)
{
    (void)d;
    pool_used[pg - ftable] = false;
}

void guest_flush_tlb_mask(const struct domain *d, const cpumask_t *mask)
{
    (void)d;
    (void)mask;
    tlb_flushes++;
}

void on_selected_cpus(const cpumask_t *selected, void (*func)(void *info),
                      void *info, int wait)
{
    (void)selected;
    if ( !wait )
        harness_unexpected_call("on_selected_cpus without waiting");
    /* NULL: only force the CPUs out of guest mode (EPT flushes). */
    if ( func )
        func(info);
    tlb_flushes++;
}

/* The borrower's host p2m, NPT (p2m-pt.o with HAP) or EPT (p2m-ept.o). */
int env_p2m_setup(int ept)
{
    struct p2m_domain *p2m = &dummy_p2m;
    unsigned long pdx0 = ((unsigned long)ftable - (unsigned long)frame_table) /
                         sizeof(struct page_info);
    unsigned int i;
    mfn_t root;

    for ( i = 0; i < CONFIG_PDX_NR_LOOKUP; i++ )
        pfn_pdx_lookup[i] = pdx_pfn_lookup[i] = FT_BASE - pdx0;
    if ( !mfn_eq(page_to_mfn(&ftable[1]), _mfn(FT_BASE + 1)) ||
         mfn_to_page(_mfn(FT_BASE + 2)) != &ftable[2] )
        harness_unexpected_call("frame table translation");

    alloc_fails = false;
    is_ept = ept;
    if ( !zalloc_cpumask_var(&bdom.dirty_cpumask) )
        return -ENOMEM;
    bdom.arch.paging.mode = PG_HAP_enable | PG_translate | PG_refcounts |
                                PG_external;
    bdom.arch.paging.alloc_page = pool_alloc;
    bdom.arch.paging.free_page = pool_free;
    mm_lock_init(&bdom.arch.paging.lock);
    bvcpu0.arch.paging.mode = &hostmode;
    bdom.arch.p2m = p2m;

    mm_rwlock_init(&p2m->lock);
    mm_lock_init(&p2m->pod.lock);
    INIT_PAGE_LIST_HEAD(&p2m->pages);
    p2m->domain = &bdom;
    p2m->p2m_class = p2m_host;
    p2m->default_access = p2m_access_rwx;
    root = p2m_alloc_ptp(p2m, 4);
    if ( mfn_eq(root, INVALID_MFN) )
        return -ENOMEM;
    p2m->phys_table = pagetable_from_mfn(root);

    if ( ept )
        return ept_p2m_init(p2m);
    p2m_pt_init(p2m);

    return 0;
}

/* The leaf as the hardware sees it, read from the page tables. */
static void npt_leaf(unsigned long gfn, struct rt_res *r)
{
    mfn_t mfn = pagetable_get_mfn(p2m_get_pagetable(&dummy_p2m));
    l1_pgentry_t e = l1e_empty();
    unsigned int level, f;

    for ( level = 4; level; level-- )
    {
        const l1_pgentry_t *t = map_domain_page(mfn);

        e = t[(gfn >> ((level - 1) * PAGETABLE_ORDER)) &
              (L1_PAGETABLE_ENTRIES - 1)];
        if ( level > 1 &&
             (l1e_get_flags(e) & (_PAGE_PRESENT | _PAGE_PSE)) != _PAGE_PRESENT )
            return;
        mfn = l1e_get_mfn(e);
    }
    f = l1e_get_flags(e);
    r->leaf_found = 1;
    r->present = !!(f & _PAGE_PRESENT);
    r->writable = !!(f & _PAGE_RW);
    r->exec = !(f & _PAGE_NX_BIT);
    r->leaf_mfn = mfn_x(mfn);
    r->pat_index = (f & _PAGE_PAT ? 4 : 0) | (f & _PAGE_PCD ? 2 : 0) |
                   (f & _PAGE_PWT ? 1 : 0);
    r->memtype = (XEN_MSR_PAT >> (8 * r->pat_index)) & 0xff;
    r->ipat = -1;
    r->sw_type = (f >> 12) & 0x7f;
}

static void ept_leaf(unsigned long gfn, struct rt_res *r)
{
    mfn_t mfn = pagetable_get_mfn(p2m_get_pagetable(&dummy_p2m));
    ept_entry_t e = { };
    int level;

    for ( level = 3; level >= 0; level-- )
    {
        const ept_entry_t *t = map_domain_page(mfn);

        e = t[(gfn >> (level * EPT_TABLE_ORDER)) &
              (EPT_PAGETABLE_ENTRIES - 1)];
        if ( level && (!(e.r || e.w || e.x) || e.sp) )
            return;
        mfn = _mfn(e.mfn);
    }
    r->leaf_found = 1;
    r->present = e.r || e.w || e.x;
    r->writable = e.w;
    r->exec = e.x;
    r->leaf_mfn = e.mfn;
    r->pat_index = -1;
    r->memtype = e.emt;
    r->ipat = e.ipat;
    r->sw_type = e.sa_p2mt;
}

/*
 * Write one 4k entry with p2m_set_entry() under the p2m lock, as the
 * lending code does, and read it back three ways: the raw get_entry hook,
 * the masked lookup every other caller uses, and the leaf itself.
 */
void env_roundtrip(unsigned long gfn, unsigned long mfn, unsigned int type,
                   struct rt_res *r)
{
    struct p2m_domain *p2m = &dummy_p2m;
    unsigned int flushes = tlb_flushes;
    p2m_access_t a;
    p2m_type_t t;
    mfn_t m;

    memset(r, 0, sizeof(*r));
    p2m_lock(p2m);
    r->set_rc = p2m_set_entry(p2m, _gfn(gfn), _mfn(mfn), PAGE_ORDER_4K, type,
                              p2m_access_rwx);
    m = p2m->get_entry(p2m, _gfn(gfn), &t, &a, 0, NULL, NULL);
    p2m_unlock(p2m);
    r->get_type = t;
    r->get_mfn = mfn_x(m);

    m = get_gfn_type_access(p2m, gfn, &t, &a, 0, NULL);
    r->ext_type = t;
    r->ext_mfn = mfn_x(m);
    put_gfn(&bdom, gfn);

    if ( is_ept )
        ept_leaf(gfn, r);
    else
        npt_leaf(gfn, r);
    r->flushes = tlb_flushes - flushes;
}

/* The NPT encoder for a present lent type without a frame (must assert). */
unsigned long env_npt_no_frame(unsigned int type)
{
    return p2m_type_to_flags(&dummy_p2m, type, INVALID_MFN, 0);
}

/*
 * Lending flows, through the real entry points: the DMOPs
 * (ioreq_server_dm_op()), XENMAPSPACE_lend (mem_lending_map()), the fault
 * path (mem_lending_npf(), vcpu_ioreq_handle_completion()), domain teardown
 * (mem_lending_domain_teardown()) and XENMEM_acquire_resource
 * (do_memory_op()).  Frames [RAM_FIRST, + RAM_NR) are the lender's RAM; the
 * reference doubles count only those.
 */
#define RAM_FIRST  ENV_RAM_MFN
#define RAM_NR     64UL
#define IOREQ_MFN  (FT_BASE + 192)          /* the lending server's page */

static struct env_counts counts;
static unsigned long lent_gfn[RAM_NR];
static unsigned int flush_mark;             /* tlb_flushes at the DMOP */
static struct cpu_policy bpolicy;
static uint64_t bparams[HVM_NR_PARAMS];
static struct ioreq_vcpu bsv[2];
static bool copy_fails;
struct domain *hardware_domain;

static bool ram_frame(const struct page_info *pg)
{
    return pg >= &ftable[RAM_FIRST - FT_BASE] &&
           pg < &ftable[RAM_FIRST - FT_BASE + RAM_NR];
}

bool get_page(struct page_info *page, const struct domain *domain)
{
    (void)domain;
    if ( ram_frame(page) )
        counts.page_get++;

    return true;
}

int get_page_type(struct page_info *page, unsigned long type)
{
    (void)type;
    if ( ram_frame(page) )
        counts.type_get++;

    return 1;
}

/* A1: a frame is released only once unmapped, and after a TLB flush. */
void put_page(struct page_info *page)
{
    unsigned long i = page - &ftable[RAM_FIRST - FT_BASE];
    p2m_access_t a;
    p2m_type_t t;
    mfn_t mfn;

    if ( !ram_frame(page) )
        return;
    counts.page_put++;
    env_lookup = true;
    mfn = dummy_p2m.get_entry(&dummy_p2m, _gfn(lent_gfn[i]), &t, &a, 0, NULL,
                              NULL);
    env_lookup = false;
    if ( p2m_is_lent_frame(t) && mfn_eq(mfn, page_to_mfn(page)) )
        counts.put_still_mapped++;
    if ( tlb_flushes == flush_mark )
        counts.put_unflushed++;
}

void put_page_type(struct page_info *page)
{
    if ( ram_frame(page) )
        counts.type_put++;
}

void vcpu_wake(struct vcpu *v)
{
    (void)v;
    counts.wakes++;
}

void domain_pause(struct domain *d)
{
    if ( d == current->domain )
        r3.self_pauses++;
    atomic_inc(&d->pause_count);
}

void vcpu_pause(struct vcpu *v)
{
    if ( v == current )
        r3.self_pauses++;
    else
        r3.vcpu_pauses++;
    atomic_inc(&v->pause_count);
}

void vcpu_unpause(struct vcpu *v)
{
    r3.vcpu_unpauses++;
    atomic_dec(&v->pause_count);
}

void domain_unpause(struct domain *d)
{
    atomic_dec(&d->pause_count);
}

/* MODEL of domain_shutdown(d, SHUTDOWN_crash): every vCPU is paused. */
void __domain_crash(struct domain *d)
{
    struct vcpu *v;

    if ( d == &bdom )
        counts.crashes++;
    if ( domain_shutting_down(d) )
        return;
    d->shutdown_state = DOMSHUTDOWN_in_progress;
    d->shutdown_code = SHUTDOWN_crash;
    for_each_vcpu ( d, v )
    {
        atomic_inc(&v->pause_count);
        v->paused_for_shutdown = true;
    }
}

void printk(const char *fmt, ...)
{
    (void)fmt;
}

/* The x86 side of freeing a server: nothing to do for a lending one. */
void arch_ioreq_server_enable(struct ioreq_server *s)
{
    (void)s;
}

void arch_ioreq_server_disable(struct ioreq_server *s)
{
    (void)s;
}

void arch_ioreq_server_destroy(struct ioreq_server *s)
{
    (void)s;
}

void arch_ioreq_server_unmap_pages(struct ioreq_server *s)
{
    (void)s;
}

void unmap_domain_page_global(const void *ptr)
{
    (void)ptr;
}

void free_xen_event_channel(struct domain *d, int port)
{
    (void)d;
    (void)port;
}

void rangeset_destroy(struct rangeset *r)
{
    (void)r;
}

#ifdef CONFIG_MEM_SHARING
/* As arch/x86/mm/mem_sharing.c for a domain which is not a fork. */
int mem_sharing_fork_page(struct domain *d, gfn_t gfn, bool unsharing)
{
    (void)gfn;
    (void)unsharing;
    if ( !mem_sharing_is_fork(d) )
        return -ENOENT;
    harness_unexpected_call("mem_sharing_fork_page of a fork");
    return -EOPNOTSUPP;
}
#endif

/* No vm_event ring (paging, sharing, monitor) on any domain here. */
bool vm_event_check_ring(struct vm_event_domain *ved)
{
    (void)ved;
    return false;
}

/* No log-dirty tracking in the borrower. */
void paging_mark_pfn_dirty(struct domain *d, pfn_t pfn)
{
    (void)d;
    (void)pfn;
}

void paging_mark_pfn_clean(struct domain *d, pfn_t pfn)
{
    (void)d;
    (void)pfn;
}

/* As arch/x86/x86_64/mm.c, without sharing and the compat table. */
void set_gpfn_from_mfn(unsigned long mfn, unsigned long pfn)
{
    machine_to_phys_mapping[mfn] = pfn;
}

void raise_softirq(unsigned int nr)
{
    (void)nr;
}

void notify_via_xen_event_channel(struct domain *ld, int lport)
{
    (void)ld;
    (void)lport;
}

int vcpu_start_shutdown_deferral(struct vcpu *v)
{
    (void)v;
    return 1;
}

void vcpu_end_shutdown_deferral(struct vcpu *v)
{
    (void)v;
}

void msix_write_completion(struct vcpu *v)
{
    (void)v;
}

/* As arch/x86/hvm/ioreq.c, for the one completion lending uses. */
bool arch_vcpu_ioreq_completion(enum vio_completion completion)
{
    if ( completion != VIO_lending_completion )
        harness_unexpected_call("arch_vcpu_ioreq_completion");

    return mem_lending_fault_done(current);
}

/* No rangeset holds anything but the emulator's I/O memory rights. */
static char iomem_caps_token;

bool rangeset_overlaps_range(struct rangeset *r, unsigned long s,
                             unsigned long e)
{
    (void)r;
    (void)s;
    (void)e;
    return false;
}

bool rangeset_contains_singleton(struct rangeset *r, unsigned long s)
{
    (void)r;
    (void)s;
    return false;
}

bool rangeset_contains_range(struct rangeset *r, unsigned long s,
                             unsigned long e)
{
    (void)s;
    (void)e;
    return r == (struct rangeset *)&iomem_caps_token;
}

/* As arch/x86/mm/p2m-basic.c for the PV emulator used here. */
bool arch_acquire_resource_check(const struct domain *d)
{
    return is_pv_domain(d);
}

unsigned int domain_max_paddr_bits(const struct domain *d)
{
    (void)d;
    return 40;
}

int rcu_lock_remote_domain_by_id(domid_t dom, struct domain **d)
{
    if ( dom != bdom.domain_id )
        return -ESRCH;
    rcu_read_lock(&domlist_read_lock);
    *d = &bdom;

    return 0;
}

unsigned int copy_to_guest_pv(void __user *to, const void *from,
                              unsigned int n)
{
    if ( copy_fails )
        return n;
    memcpy((void __force *)to, from, n);

    return 0;
}

unsigned int copy_from_guest_pv(void *to, const void __user *from,
                                unsigned int n)
{
    memcpy(to, (const void __force *)from, n);

    return 0;
}

static void lend_server_setup(void)
{
    unsigned int i;

    install_lend_server();
    get_knownalive_domain(&edom);       /* as ioreq_server_init() */
    lend_server.ioreq.gfn = INVALID_GFN;
    lend_server.ioreq.page = mfn_to_page(_mfn(IOREQ_MFN));
    lend_server.ioreq.va = fmem[IOREQ_MFN - FT_BASE];
    bvcpus[1] = &bvcpu1;
    bvcpu0.next_in_list = &bvcpu1;
    bvcpu1.vcpu_id = 1;
    for ( i = 0; i < 2; i++ )
    {
        bsv[i].vcpu = bvcpus[i];
        bsv[i].ioreq_evtchn = 10 + i;
        list_add_tail(&bsv[i].list_entry, &lend_server.ioreq_vcpu_list);
    }
    bdom.domain_id = 1;
}

/* A borrower with a host p2m, a lending server and its window. */
int env_lend_setup(int ept)
{
    unsigned long nr;
    int rc = env_p2m_setup(ept);

    if ( rc )
        return rc;
    bpolicy.extd.maxphysaddr = 40;
    bdom.arch.cpuid = &bpolicy;
    bdom.arch.hvm.params = bparams;
    lend_server_setup();
    /* Step 2 of the setup order: the acquisition publishes the ports. */
    rc = env_acquire_resource(1, 0, &nr);
    if ( rc )
        return rc;
    lend_server.enabled = true;

    return env_lend_dmop(DMOP_MAP_LEND, ENV_WIN_FIRST, ENV_WIN_NR, 1);
}

/* XENMAPSPACE_lend by the emulator, which owns RAM frames. */
int env_lend(unsigned long gfn, unsigned long mfn, unsigned int flags)
{
    if ( mfn - RAM_FIRST < RAM_NR )
    {
        mfn_to_page(_mfn(mfn))->v.inuse._domain = virt_to_pdx(&edom);
        lent_gfn[mfn - RAM_FIRST] = gfn;
    }

    return mem_lending_map(&bdom, flags, mfn, _gfn(gfn));
}

long env_lend_dmop(unsigned int which, unsigned long first, unsigned long nr,
                   int loop)
{
    struct xen_dm_op op = {};
    bool const_op = true;
    long rc;

    switch ( which )
    {
    case DMOP_MAP_LEND:
        op.op = XEN_DMOP_map_io_range_to_ioreq_server;
        op.u.map_io_range_to_ioreq_server.type = XEN_DMOP_IO_RANGE_LEND;
        op.u.map_io_range_to_ioreq_server.start = first;
        op.u.map_io_range_to_ioreq_server.end = first + nr - 1;
        break;
    case DMOP_UNMAP_LEND:
        op.op = XEN_DMOP_unmap_io_range_from_ioreq_server;
        op.u.unmap_io_range_from_ioreq_server.type = XEN_DMOP_IO_RANGE_LEND;
        op.u.unmap_io_range_from_ioreq_server.start = first;
        op.u.unmap_io_range_from_ioreq_server.end = first + nr - 1;
        break;
    case DMOP_LEND_REVOKE:
        op.op = XEN_DMOP_lend_revoke;
        op.u.lend_revoke.first_gfn = first;
        op.u.lend_revoke.nr = nr;
        break;
    case DMOP_DESTROY:
        op.op = XEN_DMOP_destroy_ioreq_server;
        break;
    default:
        return -EINVAL;
    }

    flush_mark = tlb_flushes;
    do {
        rc = ioreq_server_dm_op(&op, &bdom, &const_op);
    } while ( loop && rc == -ERESTART );

    return rc;
}

unsigned int env_leaf_type(unsigned long gfn)
{
    p2m_access_t a;
    p2m_type_t t;

    env_lookup = true;
    dummy_p2m.get_entry(&dummy_p2m, _gfn(gfn), &t, &a, 0, NULL, NULL);
    env_lookup = false;

    return t;
}

void env_counts(struct env_counts *c)
{
    *c = counts;
    c->flushes = tlb_flushes;
}

void env_set_dying(int dying)
{
    bdom.is_dying = dying ? DOMDYING_dying : DOMDYING_alive;
}

int env_teardown(int lender)
{
    if ( lender )
        edom.is_dying = DOMDYING_dying;

    return mem_lending_domain_teardown(lender ? &edom : &bdom);
}

void env_set_current(int vcpu)
{
    get_cpu_info()->current_vcpu = vcpu ? bvcpus[vcpu - 1] : &emu_vcpu;
}

/* A read (or write) of gfn by the current vCPU faults in the p2m. */
int env_fault(unsigned long gfn, int write)
{
    struct npfec npfec = {
        .read_access = !write, .write_access = !!write,
        .gla_valid = 1, .kind = npfec_kind_with_gla,
    };

    return mem_lending_npf(pfn_to_paddr(gfn), npfec);
}

/* The vCPU (the current one) picks its reply up, as on return to guest. */
int env_complete(int vcpu)
{
    return vcpu_ioreq_handle_completion(bvcpus[vcpu - 1]);
}

void env_reply(int vcpu, unsigned int reply)
{
    shared_iopage_t *iop = lend_server.ioreq.va;
    ioreq_t *p = &iop->vcpu_ioreq[vcpu - 1];

    p->data = reply;
    p->state = STATE_IORESP_READY;
}

void env_slot(int vcpu, struct slot_res *r)
{
    const shared_iopage_t *iop = lend_server.ioreq.va;
    const ioreq_t *p = &iop->vcpu_ioreq[vcpu - 1];
    const struct vcpu *v = bvcpus[vcpu - 1];

    r->state = p->state;
    r->data = p->data;
    r->pending = bsv[vcpu - 1].pending;
    r->req_state = v->io.req.state;
    r->completion_lending = v->io.completion == VIO_lending_completion;
    r->runnable = vcpu_runnable(v);
}

void env_set_suspended(int vcpu)
{
    bvcpus[vcpu - 1]->io.suspended = true;
}

void env_pause_borrower(void)
{
    atomic_inc(&bdom.pause_count);
}

unsigned long env_window(unsigned long *nr)
{
    *nr = dummy_p2m.lend.nr;

    return dummy_p2m.lend.first_gfn;
}

/* XENMEM_acquire_resource of the server's page, or its size if !frames. */
long env_acquire_resource(int frames, int copy_fail, unsigned long *nr_out)
{
    xen_pfn_t list[2] = { 0, 0 };
    xen_mem_acquire_resource_t xmar = {
        .domid = bdom.domain_id,
        .type = XENMEM_resource_ioreq_server,
        .id = 0,
        .frame = frames ? XENMEM_resource_ioreq_server_frame_ioreq(0) : 0,
        .nr_frames = frames,
    };
    long rc;

    if ( frames )
        set_xen_guest_handle(xmar.frame_list, list);
    copy_fails = copy_fail;
    rc = do_memory_op(XENMEM_acquire_resource,
                      guest_handle_from_ptr(&xmar, void));
    copy_fails = false;
    *nr_out = xmar.nr_frames;

    return rc;
}

/* A lending server whose page has not been acquired, without a window. */
void env_server_setup(void)
{
    env_p2m_setup(0);
    lend_server_setup();
}

int env_get_frame(void)
{
    mfn_t mfn;

    return ioreq_server_get_frame(&bdom, 0,
                                  XENMEM_resource_ioreq_server_frame_ioreq(0),
                                  &mfn);
}

long env_set_state(int enabled)
{
    struct xen_dm_op op = { .op = XEN_DMOP_set_ioreq_server_state };
    bool const_op = true;

    op.u.set_ioreq_server_state.enabled = enabled;

    return ioreq_server_dm_op(&op, &bdom, &const_op);
}

/*
 * F4: a window published by another CPU between xenmem_add_to_physmap_one()'s
 * unlocked check and its p2m lock: the next p2m write lock publishes it.
 */
static bool publish_at_lock, withdraw_at_lock;

static void maybe_publish(const percpu_rwlock_t *lock)
{
    if ( lock != &dummy_p2m.lock.lock )
        return;
    if ( publish_at_lock )
    {
        publish_at_lock = false;
        dummy_p2m.lend.first_gfn = ENV_WIN_FIRST;
        dummy_p2m.lend.nr = ENV_WIN_NR;
    }
    /* A window gone by the time the lock is taken (stale unlocked view). */
    if ( withdraw_at_lock )
    {
        withdraw_at_lock = false;
        dummy_p2m.lend.nr = 0;
    }
}

/*
 * The borrower's own page at src moves to dst.  stale: dst looks like part of
 * a window until the p2m lock is taken, as a reader without the lock could
 * see it; otherwise a window covering dst appears at the p2m lock.
 */
static int move_page(unsigned long *src_type, unsigned long *dst_type,
                     bool stale)
{
    const unsigned long src = 0x100, dst = ENV_WIN_FIRST + 3;
    union add_to_physmap_extra extra = {};
    struct page_info *pg;
    int rc = env_p2m_setup(0);

    if ( rc )
        return rc;
    pg = mfn_to_page(_mfn(RAM_FIRST));
    pg->v.inuse._domain = virt_to_pdx(&bdom);
    pg->count_info = PGC_allocated | 1;
    set_gpfn_from_mfn(RAM_FIRST, src);
    p2m_lock(&dummy_p2m);
    rc = p2m_set_entry(&dummy_p2m, _gfn(src), _mfn(RAM_FIRST), PAGE_ORDER_4K,
                       p2m_ram_rw, p2m_access_rwx);
    p2m_unlock(&dummy_p2m);
    if ( rc )
        return rc;
    if ( stale )
    {
        dummy_p2m.lend.first_gfn = dst;
        dummy_p2m.lend.nr = 1;
        withdraw_at_lock = true;
    }
    else
        publish_at_lock = true;
    rc = xenmem_add_to_physmap_one(&bdom, XENMAPSPACE_gmfn, extra, src,
                                   _gfn(dst));
    *src_type = env_leaf_type(src);
    *dst_type = env_leaf_type(dst);

    return rc;
}

int env_f4_race(unsigned long *src_type)
{
    unsigned long dst_type;

    return move_page(src_type, &dst_type, false);
}

int env_f4_stale(unsigned long *src_type, unsigned long *dst_type)
{
    return move_page(src_type, dst_type, true);
}

/* Round-1 Gemini F1: the set_entry hooks refuse window frames. */
int env_direct_set_entry(unsigned long gfn)
{
    int rc;

    p2m_lock(&dummy_p2m);
    rc = dummy_p2m.set_entry(&dummy_p2m, _gfn(gfn), INVALID_MFN, PAGE_ORDER_4K,
                             p2m_invalid, p2m_access_rwx, -1);
    p2m_unlock(&dummy_p2m);

    return rc;
}

/* Round-1 Gemini F1: a fork as borrower (CONFIG_MEM_SHARING only). */
int env_fork_borrower(void)
{
#ifdef CONFIG_MEM_SHARING
    bdom.parent = &edom;
    return 0;
#else
    return -EOPNOTSUPP;
#endif
}

/* Round-1 Gemini F2: altp2m enabled at creation. */
void env_altp2m(void)
{
    bparams[HVM_PARAM_ALTP2M] = XEN_ALTP2M_mixed;
}

/* A borrower with a server whose page is acquired, but no window. */
int env_window_setup(void)
{
    unsigned long nr;
    int rc = env_p2m_setup(0);

    if ( rc )
        return rc;
    bpolicy.extd.maxphysaddr = 40;
    bdom.arch.cpuid = &bpolicy;
    bdom.arch.hvm.params = bparams;
    lend_server_setup();

    return env_acquire_resource(1, 0, &nr);
}

int env_has_window(void)
{
    return !!bdom.arch.hvm.lend;
}

/* Round-1 Gemini F3: the borrower starts dying when lend_lock is taken. */
void env_dying_at_lend_lock(void)
{
    dying_at_lend_lock = true;
}

/* G1 and G2: the emulator as the hardware domain, with I/O rights. */
void env_hardware_lender(void)
{
    hardware_domain = &edom;
    edom.iomem_caps = (struct rangeset *)&iomem_caps_token;
}

bool page_is_ram_type(unsigned long mfn, unsigned int mem_type)
{
    (void)mem_type;
    return mfn - FT_BASE < FT_NR;
}

#ifdef CONFIG_XSM
/* G1: what XSM is asked about a lent MMIO frame. */
static int xsm_map_seen = -1;

static int cf_check spy_iomem_mapping(struct domain *d, uint64_t s,
                                      uint64_t e, bool allow)
{
    (void)d;
    (void)s;
    (void)e;
    xsm_map_seen = allow;
    return 0;
}

static int cf_check spy_mem_lending(struct domain *d)
{
    (void)d;
    return 0;
}

static int cf_check allow_domain_resource_map(struct domain *d)
{
    (void)d;
    return 0;
}

/* Only the hooks the tested paths call; any other is NULL and would crash. */
struct xsm_ops xsm_ops = {
    .iomem_mapping = spy_iomem_mapping,
    .mem_lending = spy_mem_lending,
    .domain_resource_map = allow_domain_resource_map,
};
#endif

int env_xsm_map_seen(void)
{
#ifdef CONFIG_XSM
    return xsm_map_seen;
#else
    return -2;                              /* no XSM in these objects */
#endif
}

/* G2: a translated hardware domain lends a frame it maps read-only. */
static struct p2m_domain lender_p2m;

static mfn_t cf_check lender_get_entry(struct p2m_domain *p2m, gfn_t gfn,
                                       p2m_type_t *t, p2m_access_t *a,
                                       p2m_query_t q, unsigned int *page_order,
                                       bool *sve)
{
    (void)p2m;
    (void)gfn;
    (void)q;
    if ( page_order )
        *page_order = 0;
    if ( sve )
        *sve = true;
    *t = p2m_mmio_direct;
    *a = p2m_access_r;

    return _mfn(ENV_MMIO_MFN);
}

void env_translated_lender(void)
{
    mm_rwlock_init(&lender_p2m.lock);
    lender_p2m.domain = &edom;
    lender_p2m.p2m_class = p2m_host;
    lender_p2m.get_entry = lender_get_entry;
    edom.options = XEN_DOMCTL_CDF_hvm | XEN_DOMCTL_CDF_hap;
    edom.arch.paging.mode = PG_HAP_enable | PG_translate | PG_refcounts |
                            PG_external;
    edom.arch.p2m = &lender_p2m;
}

/* G8: the debug audit of the NPT p2m, with the p2m and PoD locks held. */
long p2m_pt_audit_p2m(struct p2m_domain *p2m);

long env_audit(void)
{
    long rc;

    p2m_lock(&dummy_p2m);
    pod_lock(&dummy_p2m);
    rc = p2m_pt_audit_p2m(&dummy_p2m);
    pod_unlock(&dummy_p2m);
    p2m_unlock(&dummy_p2m);

    return rc;
}

/* What a real lending server's creation needs: names, rangesets, ports. */
int xasprintf(char **bufp, const char *fmt, ...)
{
    (void)fmt;
    *bufp = _xzalloc(1, 1);

    return *bufp ? 0 : -ENOMEM;
}

struct rangeset *rangeset_new(struct domain *d, const char *name,
                              unsigned int flags)
{
    static char token;

    (void)d;
    (void)name;
    (void)flags;

    return (struct rangeset *)&token;
}

void rangeset_limit(struct rangeset *r, unsigned int limit)
{
    (void)r;
    (void)limit;
}

int alloc_unbound_xen_event_channel(struct domain *ld, unsigned int lvcpu,
                                    domid_t remote_domid,
                                    xen_event_channel_notification_t fn)
{
    (void)ld;
    (void)remote_domid;
    (void)fn;

    return 10 + lvcpu;
}

/* GR1: teardown after domain_create() failed before ioreq_domain_init(). */
unsigned int env_failed_creation_teardown(void)
{
    memset(&bdom.ioreq_server.lock, 0, sizeof(bdom.ioreq_server.lock));
    bdom.is_dying = DOMDYING_dead;
    bdom_ioreq_locks = 0;
    mem_lending_domain_teardown(&bdom);

    return bdom_ioreq_locks;
}

void env_drop_vcpu0(void)
{
    bvcpus[0] = NULL;
}

/* GR4: shutting down, with the vCPU deferring its shutdown (not paused). */
void env_shutting_down(void)
{
    bdom.shutdown_state = DOMSHUTDOWN_in_progress;
    bdom.shutdown_code = SHUTDOWN_poweroff;
}

void env_dying_at_ioreq_lock(void)
{
    dying_at_ioreq_lock = true;
}

unsigned int env_ioreq_locks(void)
{
    return bdom_ioreq_locks;
}

int env_has_server(void)
{
    return !!bdom.ioreq_server.server[0];
}

/* GR7: the borrower lends a page of its own into its window. */
int env_lend_self(void)
{
    const unsigned long gfn = 0x300;
    struct page_info *pg = mfn_to_page(_mfn(RAM_FIRST + 9));
    int rc;

    pg->v.inuse._domain = virt_to_pdx(&bdom);
    pg->count_info = PGC_allocated | 1;
    p2m_lock(&dummy_p2m);
    rc = p2m_set_entry(&dummy_p2m, _gfn(gfn), _mfn(RAM_FIRST + 9),
                       PAGE_ORDER_4K, p2m_ram_rw, p2m_access_rwx);
    p2m_unlock(&dummy_p2m);
    if ( rc )
        return rc;
    env_set_current(1);
    rc = mem_lending_map(&bdom, 0, gfn, _gfn(ENV_WIN_FIRST + 9));
    env_set_current(0);

    return rc;
}

/* GR6: create a lending server through the DMOP, borrower alive. */
long env_create_lending(void)
{
    struct xen_dm_op op = { .op = XEN_DMOP_create_ioreq_server };
    bool const_op = true;

    op.u.create_ioreq_server.handle_bufioreq = HVM_IOREQSRV_BUFIOREQ_OFF;
    op.u.create_ioreq_server.flags = XEN_DMOP_IOREQ_SERVER_LENDING;

    return ioreq_server_dm_op(&op, &bdom, &const_op);
}

void env_r3_counts(struct env_r3_counts *c)
{
    *c = r3;
}

/* GR9: the same server set up as an ordinary IOREQ Server (no lending). */
int env_ordinary_setup(void)
{
    int rc = env_p2m_setup(0);

    if ( rc )
        return rc;
    bpolicy.extd.maxphysaddr = 40;
    bdom.arch.cpuid = &bpolicy;
    bdom.arch.hvm.params = bparams;
    lend_server_setup();
    lend_server.lending = false;

    return 0;
}

/* GR9: XENMEM_acquire_resource size query (no frames) for server id. */
long env_size_query(unsigned int id, unsigned long *nr_out)
{
    xen_mem_acquire_resource_t xmar = {
        .domid = bdom.domain_id,
        .type = XENMEM_resource_ioreq_server,
        .id = id,
    };
    long rc = do_memory_op(XENMEM_acquire_resource,
                           guest_handle_from_ptr(&xmar, void));

    *nr_out = xmar.nr_frames;

    return rc;
}

/*
 * RR1: vCPU 0 of the borrower destroys the lender (XEN_DOMCTL_destroydomain
 * under a FLASK policy), so domctl_lock_acquire() holds the borrower's
 * hypercall_deadlock_mutex.  busy: another CPU holds the borrower's IOREQ
 * Server lock.
 */
int env_lender_teardown_by_borrower(int busy)
{
    int rc;

    env_set_current(1);
    spin_lock(&bdom.hypercall_deadlock_mutex);
    edom.is_dying = DOMDYING_dying;
    ioreq_busy = busy;
    rc = mem_lending_domain_teardown(&edom);
    ioreq_busy = false;
    spin_unlock(&bdom.hypercall_deadlock_mutex);
    env_set_current(0);

    return rc;
}

/* RR1, dummy XSM: the borrower is the lender's device model. */
long env_target_window(void)
{
    long rc;

    bdom.target = &edom;
    rc = env_lend_dmop(DMOP_MAP_LEND, ENV_WIN_FIRST, ENV_WIN_NR, 1);
    bdom.target = NULL;

    return rc;
}

/*
 * RR2: the borrower emulates the local APIC and every vCPU has moved its
 * APIC away from the default base (to 0, disabled).  A window of two frames
 * ending at (over) or starting after (!over) the default xAPIC page.
 */
long env_xapic_window(int over)
{
    unsigned long xapic = APIC_DEFAULT_PHYS_BASE >> PAGE_SHIFT;
    struct vcpu *v;

    bdom.arch.emulation_flags |= X86_EMU_LAPIC;
    for_each_vcpu ( &bdom, v )
        vcpu_vlapic(v)->hw.apic_base_msr = 0;

    return env_lend_dmop(DMOP_MAP_LEND, over ? xapic - 1 : xapic + 1, 2, 1);
}

/*
 * RR3: Xen's teardown of the dying borrower, and the lender's unmap of its
 * window as soon as the teardown releases the borrower's IOREQ Server lock.
 */
int env_unmap_during_teardown(long *rc_unmap)
{
    int rc;

    bdom.is_dying = DOMDYING_dying;
    unmap_rc = 1;                       /* not run */
    unmap_at_unlock = true;
    rc = mem_lending_domain_teardown(&bdom);
    unmap_at_unlock = false;
    *rc_unmap = unmap_rc;

    return rc;
}

/* The cost of a revocation: calls through the borrower's p2m hooks. */
static int (*real_set_entry)(struct p2m_domain *p2m, gfn_t gfn, mfn_t mfn,
                             unsigned int page_order, p2m_type_t p2mt,
                             p2m_access_t p2ma, int sve);
static mfn_t (*real_get_entry)(struct p2m_domain *p2m, gfn_t gfn,
                               p2m_type_t *p2mt, p2m_access_t *p2ma,
                               p2m_query_t q, unsigned int *page_order,
                               bool *sve);

static int cf_check count_set_entry(struct p2m_domain *p2m, gfn_t gfn,
                                    mfn_t mfn, unsigned int page_order,
                                    p2m_type_t p2mt, p2m_access_t p2ma,
                                    int sve)
{
    r3.set_entries++;
    return real_set_entry(p2m, gfn, mfn, page_order, p2mt, p2ma, sve);
}

static mfn_t cf_check count_get_entry(struct p2m_domain *p2m, gfn_t gfn,
                                      p2m_type_t *p2mt, p2m_access_t *p2ma,
                                      p2m_query_t q, unsigned int *page_order,
                                      bool *sve)
{
    if ( !env_lookup )
        r3.get_entries++;
    return real_get_entry(p2m, gfn, p2mt, p2ma, q, page_order, sve);
}

void env_count_p2m_hooks(void)
{
    real_set_entry = dummy_p2m.set_entry;
    real_get_entry = dummy_p2m.get_entry;
    dummy_p2m.set_entry = count_set_entry;
    dummy_p2m.get_entry = count_get_entry;
}

#ifdef HARNESS_VM
void vm_map(unsigned long va, unsigned long gpa, unsigned long size);

/* The machine-to-phys entries of the small machine's frames. */
static unsigned long m2p_area[(1UL << 21) / sizeof(unsigned long)]
    __aligned(1UL << 21);

/* KVM guest only: the directmap of its RAM, and the M2P of FT_BASE on. */
void env_vm_init(void)
{
    vm_map(DIRECTMAP_VIRT_START, 0, 64UL << 20);
    vm_map(RDWR_MPT_VIRT_START +
           ROUNDDOWN(FT_BASE * sizeof(unsigned long), 1UL << 21),
           (unsigned long)m2p_area, sizeof(m2p_area));
}
#endif
