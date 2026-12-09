/*
 * Lending harness driver.  Runs every case on a stack shaped like a Xen
 * stack, so that the hypervisor objects find their current vCPU, and
 * compares each result with what the requirements say.  Two ways to run it:
 *   lendtest              a Linux process, one child process per group.
 *                         Groups which need Xen's virtual layout (page
 *                         owners, the machine-to-phys table) are skipped.
 *   kvmrun lendtest.vm    built with -DHARNESS_VM: each group in its own
 *                         KVM guest (vm/kvmrun.c), where every group runs.
 */
#ifdef HARNESS_VM
#include <errno.h>
#include <stdbool.h>

#include "vm/vmlib.h"
#else
#define _GNU_SOURCE
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <signal.h>
#include <ucontext.h>
#include <unistd.h>
#endif

#include "harness.h"

#define XEN_STACK_SIZE (32 * 1024)      /* PAGE_SIZE << STACK_ORDER */

/* Public ABI values (xen/include/public/memory.h), frozen by A17. */
#define F_WRITABLE  1u
#define F_WB        (0u << 1)
#define F_WC        (1u << 1)
#define F_UC        (2u << 1)
#define F_BAD_CACHE (3u << 1)

/* Memory types (X86_MT_*). */
#define MT_UC 0
#define MT_WC 1
#define MT_WB 6

void harness_unexpected_call(const char *name);

/* The check whose hypervisor call is running: a crash there fails it. */
static const char *running;

/* Called by the generated stubs: the code under test left the tested path. */
#ifdef HARNESS_VM
void harness_unexpected_call(const char *name)
{
    printf("  CRASH: unexpected call into the hypervisor: %s\n", name);
    if ( running )
    {
        printf("  %-58s crashed  FAIL\n", running);
        vm_exit(1);
    }
    vm_exit(3);
}
#else
void harness_unexpected_call(const char *name)
{
    static const char msg[] = "  CRASH: unexpected call into the hypervisor: ";

    if ( write(1, msg, sizeof(msg) - 1) < 0 ||
         write(1, name, strlen(name)) < 0 || write(1, "\n", 1) < 0 )
        _exit(4);
    if ( running )
    {
        char buf[128];
        int n = snprintf(buf, sizeof(buf), "  %-58s crashed  FAIL\n", running);

        _exit(n > 0 && write(1, buf, n) < 0 ? 6 : 1);
    }
    _exit(3);
}
#endif

/*
 * Xen's BUG_INSTR (UDB, byte 0xd6: a failed ASSERT) inside [start, start +
 * size) is what a test wants.
 */
static unsigned long expect_ud2_start, expect_ud2_size;

#ifdef HARNESS_VM
void vm_exception(const unsigned long *frame);

/* frame: vector, error code, rip, cs, rflags, rsp, ss (vm/crt0.S). */
void vm_exception(const unsigned long *frame)
{
    unsigned long rip = frame[2], cr2;

    if ( frame[0] == 6 && expect_ud2_size &&
         rip - expect_ud2_start < expect_ud2_size &&
         *(const unsigned char *)rip == 0xd6 )
    {
        printf("  the assertion fired (BUG_INSTR inside the function)"
               "          ok\n");
        vm_exit(0);
    }
    asm volatile ( "mov %%cr2, %0" : "=r" (cr2) );
    printf("  CRASH: exception %lu, error %#lx, at rip %#lx, cr2 %#lx\n",
           frame[0], frame[1], rip, cr2);
    if ( running )
    {
        printf("  %-58s crashed  FAIL\n", running);
        vm_exit(1);
    }
    printf("  stack at %#lx: %#lx %#lx %#lx %#lx\n", frame[5],
           ((const unsigned long *)frame[5])[0], ((const unsigned long *)frame[5])[1],
           ((const unsigned long *)frame[5])[2], ((const unsigned long *)frame[5])[3]);
    vm_exit(5);
}
#else
static void fault(int sig, siginfo_t *si, void *ctx)
{
    const ucontext_t *uc = ctx;
    unsigned long rip = uc->uc_mcontext.gregs[REG_RIP];
    char buf[128];

    if ( sig == SIGILL && expect_ud2_size &&
         rip - expect_ud2_start < expect_ud2_size &&
         *(const unsigned char *)rip == 0xd6 )
    {
        static const char ok[] = "  the assertion fired (BUG_INSTR inside the function)"
                                 "          ok\n";

        _exit(write(1, ok, sizeof(ok) - 1) < 0 ? 6 : 0);
    }

    int n = snprintf(buf, sizeof(buf), "  CRASH: signal %d at rip %#llx, address %p\n",
                     sig, (unsigned long long)uc->uc_mcontext.gregs[REG_RIP],
                     si->si_addr);

    if ( n > 0 && write(1, buf, n) < 0 )
        _exit(6);
    if ( running )
    {
        n = snprintf(buf, sizeof(buf), "  %-58s crashed  FAIL\n", running);
        _exit(n > 0 && write(1, buf, n) < 0 ? 6 : 1);
    }
    _exit(5);
}

static ucontext_t main_ctx, test_ctx;
#endif

static void (*test_fn)(void);
static int failures;
static unsigned long ttf_size;          /* size of p2m_type_to_flags() */

static void check(const char *what, long got, long want)
{
    printf("  %-58s got %4ld want %4ld  %s\n", what, got, want,
           got == want ? "ok" : "FAIL");
    if ( got != want )
        failures++;
}

static void trampoline(void)
{
    test_fn();
}

#ifndef HARNESS_VM
static void run_on_xen_stack(void (*fn)(void))
{
    char *stack = aligned_alloc(XEN_STACK_SIZE, XEN_STACK_SIZE);
    unsigned long reserve = (env_cpu_info_size() + 63) & ~63ul;

    if ( !stack || reserve >= XEN_STACK_SIZE / 2 )
        abort();
    memset(stack, 0, XEN_STACK_SIZE);
    env_init(stack + XEN_STACK_SIZE);
    if ( getcontext(&test_ctx) )
        abort();
    test_ctx.uc_stack.ss_sp = stack;
    test_ctx.uc_stack.ss_size = XEN_STACK_SIZE - reserve;
    test_ctx.uc_link = &main_ctx;
    test_fn = fn;
    makecontext(&test_ctx, trampoline, 0);
    if ( swapcontext(&main_ctx, &test_ctx) )
        abort();
    free(stack);
}
#endif

/* Requirement 1: lent memory types accepted, and the leaf for each. */
/* type 0: refused, p2m_invalid (whose value is 1 in this tree). */
struct lent { unsigned int flags; int ram; int type; int memtype; int ipat; };

static const struct lent lents[] = {
    { F_WB,              1, 16, MT_WB, 1 },
    { F_WB | F_WRITABLE, 1, 17, MT_WB, 1 },
    { F_WC,              1, 19, MT_WC, 0 },
    { F_WC | F_WRITABLE, 1, 20, MT_WC, 0 },
    { F_UC,              1, 21, MT_UC, 1 },
    { F_UC | F_WRITABLE, 1, 22, MT_UC, 1 },
    { F_WB,              0,  0, 0, 0 },          /* MMIO never write-back */
    { F_WB | F_WRITABLE, 0,  0, 0, 0 },
    { F_WC,              0, 19, MT_WC, 0 },
    { F_WC | F_WRITABLE, 0, 20, MT_WC, 0 },
    { F_UC,              0, 21, MT_UC, 1 },
    { F_UC | F_WRITABLE, 0, 22, MT_UC, 1 },
    { F_BAD_CACHE,       1,  0, 0, 0 },          /* cache 3 is invalid */
    { F_BAD_CACHE,       0,  0, 0, 0 },
};

static const char *mt_name(int mt)
{
    return mt == MT_WB ? "WB" : mt == MT_WC ? "WC" : mt == MT_UC ? "UC" : "?";
}

static void t_accept(void)
{
    for ( unsigned int i = 0; i < sizeof(lents) / sizeof(lents[0]); i++ )
    {
        char what[96];
        const struct lent *l = &lents[i];

        snprintf(what, sizeof(what), "accept %s %s flags %#x -> p2m type",
                 l->ram ? "RAM " : "MMIO", l->flags & F_WRITABLE ? "rw" : "ro",
                 l->flags);
        check(what, env_lent_type(l->flags, l->ram),
              l->type ? l->type : env_p2m_invalid());
    }
}

static void t_npt(void)
{
    for ( unsigned int i = 0; i < 6; i++ )
    {
        const struct lent *l = &lents[i];
        struct leaf_res r = {};
        char what[96];

        env_npt(l->type, &r);
        printf("  NPT type %d flags %#lx PAT index %u\n", l->type,
               r.npt_flags, r.npt_pat_index);
        snprintf(what, sizeof(what), "NPT type %d present", l->type);
        check(what, r.npt_present, 1);
        snprintf(what, sizeof(what), "NPT type %d writable", l->type);
        check(what, r.npt_rw, !!(l->flags & F_WRITABLE));
        snprintf(what, sizeof(what), "NPT type %d no-execute", l->type);
        check(what, r.npt_nx, 1);
        snprintf(what, sizeof(what), "NPT type %d software type field", l->type);
        check(what, r.npt_type, l->type);
        snprintf(what, sizeof(what), "NPT type %d Xen PAT entry is %s", l->type,
                 mt_name(l->memtype));
        check(what, r.npt_memtype, l->memtype);
    }
}


static void t_ept(void)
{
    for ( unsigned int i = 0; i < 6; i++ )
    {
        const struct lent *l = &lents[i];
        struct leaf_res r = {};
        char what[96];

        env_ept(l->type, &r);
        snprintf(what, sizeof(what), "EPT type %d EMT is %s", l->type,
                 mt_name(l->memtype));
        check(what, r.ept_emt, l->memtype);
        snprintf(what, sizeof(what), "EPT type %d ignore PAT", l->type);
        check(what, r.ept_ipat, l->ipat);
        snprintf(what, sizeof(what), "EPT type %d r/w/x", l->type);
        check(what, r.ept_r * 4 + r.ept_w * 2 + r.ept_x,
              4 + ((l->flags & F_WRITABLE) ? 2 : 0));
    }
}

static void t_absent(void)
{
    struct leaf_res r = {};

    env_npt(18, &r);
    check("NPT p2m_lent_absent present", r.npt_present, 0);
    env_ept(18, &r);
    check("EPT p2m_lent_absent r/w/x", r.ept_r * 4 + r.ept_w * 2 + r.ept_x, 0);
}

/* Requirement 2: a dying borrower whose servers are already destroyed. */
static const char *const dmop_names[DMOP_COUNT] = {
    "create lending server", "map XEN_DMOP_IO_RANGE_LEND",
    "unmap XEN_DMOP_IO_RANGE_LEND", "XEN_DMOP_lend_revoke",
    "destroy ioreq server",
};

static void t_dying(void)
{
    char what[96];

    for ( unsigned int i = 0; i < DMOP_COUNT; i++ )
    {
        snprintf(what, sizeof(what), "dying borrower: %s", dmop_names[i]);
        /*
         * GR9: no server exists and the domain never had a lending window:
         * destroying gets stock Xen's -ENOENT.
         */
        check(what, env_dmop(i, 1), i == DMOP_DESTROY ? -ENOENT : -ESRCH);
    }
    check("dying borrower: XENMAPSPACE_lend RAM WB",
          env_map(F_WB, 1), -ESRCH);
    check("dying borrower: XENMAPSPACE_lend bad flags (ESRCH first)",
          env_map(F_BAD_CACHE, 1), -ESRCH);
}

static void t_alive(void)
{
    static const long want[DMOP_COUNT] = { -ENOMEM, -ENOENT, -ENOENT, -ENOENT,
                                           -ENOENT };
    char what[96];

    for ( unsigned int i = 0; i < DMOP_COUNT; i++ )
    {
        snprintf(what, sizeof(what), "control, live borrower: %s",
                 dmop_names[i]);
        check(what, env_dmop(i, 0), want[i]);
    }
    check("control, live borrower: XENMAPSPACE_lend bad flags",
          env_map(F_BAD_CACHE, 0), -EINVAL);
}

/* Requirement 3 and the vCPU rule behind it. */
static void t_order(void)
{
    check("enable a lending server before acquiring frame 0",
          env_enable_unacquired(), -EBUSY);
    check("acquire frame 0 while a vCPU does not exist yet",
          env_acquire(0), -EBUSY);
    check("control: acquire frame 0 with every vCPU (allocation fails)",
          env_acquire(1), -ENOMEM);
}

/* Finding F3: a present lent leaf must carry a frame. */
extern char p2m_type_to_flags[];

static void t_npt_no_frame(void)
{
    expect_ud2_start = (unsigned long)p2m_type_to_flags;
    expect_ud2_size = ttf_size;
    check("size of p2m_type_to_flags known", expect_ud2_size != 0, 1);
    env_npt_no_frame(17);
    check("NPT encoder asserts on lent type 17 without a frame", 0, 1);
}

/*
 * Findings F1-F3: write each lent type with p2m_set_entry() into the real
 * NPT or EPT code and read it back: get_entry (what the lending code uses),
 * the masked lookup (what everything else uses) and the leaf itself.
 */
#define MFN_NONE (~0UL)
#define T_ABSENT 18

struct rt_case { unsigned int type; int ram; };

static const struct rt_case rt_cases[] = {
    { T_ABSENT, 0 },
    { 16, 1 }, { 17, 1 }, { 19, 1 }, { 20, 1 }, { 21, 1 }, { 22, 1 },
    { 19, 0 }, { 20, 0 }, { 21, 0 }, { 22, 0 },
};

static int lent_memtype(unsigned int type)
{
    return type <= 17 ? MT_WB : type <= 20 ? MT_WC : MT_UC;
}

static void roundtrips(bool ept)
{
    const char *mode = ept ? "EPT" : "NPT";
    int rc = env_p2m_setup(ept);

    check(ept ? "EPT p2m set up" : "NPT p2m set up", rc, 0);
    if ( rc )
        return;

    for ( unsigned int i = 0; i < sizeof(rt_cases) / sizeof(rt_cases[0]); i++ )
    {
        const struct rt_case *c = &rt_cases[i];
        bool present = c->type != T_ABSENT;
        unsigned long mfn = !present ? MFN_NONE
                            : (c->ram ? ENV_RAM_MFN : ENV_MMIO_MFN) + i;
        const char *kind = !present ? "absent" : c->ram ? "RAM" : "MMIO";
        int rw = c->type == 17 || c->type == 20 || c->type == 22;
        struct rt_res r;
        char what[96];

#define CK(name, got, want) do {                                        \
        snprintf(what, sizeof(what), "%s %s type %u: %s", mode, kind,   \
                 c->type, name);                                        \
        check(what, (long)(got), (long)(want));                         \
    } while ( 0 )

        env_roundtrip(0x1000 + i, mfn, c->type, &r);
        CK("set_entry", r.set_rc, 0);
        CK("get_entry type", r.get_type, c->type);
        if ( present )
            CK("get_entry frame", r.get_mfn, mfn);
        CK("lookup type", r.ext_type, c->type);
        CK("lookup hides the frame", r.ext_mfn, MFN_NONE);
        CK("leaf found", r.leaf_found, 1);
        CK("leaf present", r.present, present);
        CK("leaf software type", r.sw_type, c->type);
        if ( !present )
            continue;
        CK("leaf frame", r.leaf_mfn, mfn);
        CK("leaf writable", r.writable, rw);
        CK("leaf executable", r.exec, 0);
        CK("leaf memory type", r.memtype, lent_memtype(c->type));
        if ( ept )
            CK("leaf ignores guest PAT", r.ipat,
               lent_memtype(c->type) != MT_WC);
#undef CK
    }
}

static void t_rt_npt(void) { roundtrips(false); }
static void t_rt_ept(void) { roundtrips(true); }

/* Requirement 2 as amended by R1: before Xen's teardown, no -ESRCH. */
static void t_r1_early(void)
{
    static const long want[DMOP_COUNT] = { -ESRCH, -ESRCH, -ENOENT, -ENOENT,
                                           -ENOENT };
    char what[96];

    for ( unsigned int i = 0; i < DMOP_COUNT; i++ )
    {
        snprintf(what, sizeof(what), "dying, before teardown: %s",
                 dmop_names[i]);
        check(what, env_dmop(i, 2), want[i]);
    }
    check("dying, before teardown: XENMAPSPACE_lend", env_map(F_WB, 1), -ESRCH);
}

/* Lend frames R + i at W + i: rw WB, ro WB, rw UC, ro WC. */
static const unsigned int lend_flags[] = {
    F_WB | F_WRITABLE, F_WB, F_UC | F_WRITABLE, F_WC,
};
#define N_LENT (sizeof(lend_flags) / sizeof(lend_flags[0]))

static bool lend_frames(const char *mode, unsigned int n)
{
    char what[96];
    bool ok = true;

    for ( unsigned int i = 0; i < n; i++ )
    {
        snprintf(what, sizeof(what), "%s: lend RAM frame %u", mode, i);
        check(what, env_lend(ENV_WIN_FIRST + i, ENV_RAM_MFN + i,
                             lend_flags[i % N_LENT]), 0);
        ok = ok && !failures;
    }

    return ok;
}

static void check_balance(const char *mode, const char *when)
{
    struct env_counts c;
    char what[96];

    env_counts(&c);
#define CB(name, got, want) do {                                        \
        snprintf(what, sizeof(what), "%s, %s: %s", mode, when, name);   \
        check(what, got, want);                                         \
    } while ( 0 )
    CB("page references put", c.page_put, c.page_get);
    CB("type references put", c.type_put, c.type_get);
    CB("frames released while mapped", c.put_still_mapped, 0);
    CB("frames released before a flush", c.put_unflushed, 0);
#undef CB
}

static int setup(bool ept)
{
    int rc = env_lend_setup(ept);

    check(ept ? "EPT window set up" : "NPT window set up", rc, 0);

    return rc;
}

/* F2: what MAP took, REVOKE and teardown give back, after the flush. */
static void f2_balance(bool ept)
{
    const char *mode = ept ? "EPT" : "NPT";
    struct env_counts c;

    if ( setup(ept) || !lend_frames(mode, 4) )
        return;
    env_counts(&c);
    check("lent: page references taken", c.page_get, 4);
    check("lent: writable type references taken", c.type_get, 2);
    check("revoke 2 frames", env_lend_dmop(DMOP_LEND_REVOKE, ENV_WIN_FIRST, 2,
                                           1), 0);
    env_counts(&c);
    check("revoke: page references put", c.page_put, 2);
    check("revoke: type references put", c.type_put, 1);
    check("revoke: frame 0 absent", env_leaf_type(ENV_WIN_FIRST), 18);
    check("revoke: frame 2 still lent", env_leaf_type(ENV_WIN_FIRST + 2), 22);
    check("unmap the window", env_lend_dmop(DMOP_UNMAP_LEND, ENV_WIN_FIRST,
                                            ENV_WIN_NR, 1), 0);
    check_balance(mode, "after unmap");
}

static void t_f2_npt(void) { f2_balance(false); }
static void t_f2_ept(void) { f2_balance(true); }

/* F2: domain death, of the borrower or of the lender. */
static void f2_death(bool ept, bool lender)
{
    const char *mode = ept ? "EPT" : "NPT";

    if ( setup(ept) || !lend_frames(mode, 4) )
        return;
    if ( !lender )
        env_set_dying(1);
    check(lender ? "teardown of the dying lender"
                 : "teardown of the dying borrower", env_teardown(lender), 0);
    check_balance(mode, lender ? "after lender death" : "after borrower death");
}

static void t_f2_death_npt(void) { f2_death(false, false); }
static void t_f2_death_ept(void) { f2_death(true, false); }
static void t_f2_lender_npt(void) { f2_death(false, true); }

/* R1: before Xen's teardown, revoke does the work; afterwards -ESRCH. */
static void r1_revoke(bool ept)
{
    const char *mode = ept ? "EPT" : "NPT";
    struct env_counts c;

    if ( setup(ept) || !lend_frames(mode, 4) )
        return;
    env_set_dying(1);
    check("dying, before teardown: revoke the window",
          env_lend_dmop(DMOP_LEND_REVOKE, ENV_WIN_FIRST, ENV_WIN_NR, 1), 0);
    for ( unsigned int i = 0; i < 4; i++ )
        check("dying, before teardown: frame revoked",
              env_leaf_type(ENV_WIN_FIRST + i), 18);
    env_counts(&c);
    check("dying, before teardown: the revoke flushed", c.flushes > 0, 1);
    check_balance(mode, "dying, before teardown");
    check("Xen's teardown of the borrower", env_teardown(0), 0);
    check("after teardown: revoke",
          env_lend_dmop(DMOP_LEND_REVOKE, ENV_WIN_FIRST, 1, 1), -ESRCH);
    check("after teardown: unmap",
          env_lend_dmop(DMOP_UNMAP_LEND, ENV_WIN_FIRST, ENV_WIN_NR, 1), -ESRCH);
    check("after teardown: destroy", env_lend_dmop(DMOP_DESTROY, 0, 0, 1),
          -ESRCH);
}

static void t_r1_npt(void) { r1_revoke(false); }
static void t_r1_ept(void) { r1_revoke(true); }

/* R2: faults of two vCPUs in flight; FAIL to the first crashes the domain. */
static void t_r2_crash(void)
{
    struct env_counts c;
    struct slot_res s;

    if ( setup(false) )
        return;
    env_set_current(1);
    check("vCPU 0 faults on the window", env_fault(ENV_WIN_FIRST + 5, 0), 1);
    env_set_current(2);
    check("vCPU 1 faults on the window", env_fault(ENV_WIN_FIRST + 6, 1), 1);
    env_set_current(0);
    check("destroy, both vCPUs runnable: continue",
          env_lend_dmop(DMOP_DESTROY, 0, 0, 0), -ERESTART);
    env_slot(1, &s);
    check("vCPU 0's request failed", s.data, 2);
    env_set_current(1);
    check("vCPU 0 picks FAIL up", env_complete(1), 0);
    env_set_current(0);
    env_counts(&c);
    check("the borrower crashed", c.crashes, 1);
    env_slot(2, &s);
    check("vCPU 1 still waits, paused", s.pending * 2 + s.runnable, 2);
    check("destroy completes", env_lend_dmop(DMOP_DESTROY, 0, 0, 0), 0);
}

/* R2: a paused borrower's vCPU is not waited for either. */
static void t_r2_paused(void)
{
    if ( setup(false) )
        return;
    env_set_current(1);
    check("vCPU 0 faults on the window", env_fault(ENV_WIN_FIRST + 5, 0), 1);
    env_set_current(0);
    env_pause_borrower();
    check("destroy, borrower paused, completes",
          env_lend_dmop(DMOP_DESTROY, 0, 0, 0), 0);
}

/* R3: unmap fails the requests in flight. */
static void t_r3_unmap(void)
{
    struct slot_res s;

    if ( setup(false) )
        return;
    env_set_current(1);
    check("vCPU 0 faults on the window", env_fault(ENV_WIN_FIRST + 5, 0), 1);
    env_set_current(0);
    check("unmap", env_lend_dmop(DMOP_UNMAP_LEND, ENV_WIN_FIRST, ENV_WIN_NR, 1),
          0);
    env_slot(1, &s);
    check("unmap: the request in flight is answered", s.state, 3);
    check("unmap: with FAIL", s.data, 2);
}

/* R3: a RETRY picked up after unmap crashes the borrower. */
static void t_r3_late_retry(void)
{
    struct env_counts c;

    if ( setup(false) )
        return;
    env_set_current(1);
    check("vCPU 0 faults on the window", env_fault(ENV_WIN_FIRST + 5, 0), 1);
    env_set_current(0);
    env_reply(1, 1);
    check("unmap", env_lend_dmop(DMOP_UNMAP_LEND, ENV_WIN_FIRST, ENV_WIN_NR, 1),
          0);
    env_set_current(1);
    check("RETRY after unmap: no retry", env_complete(1), 0);
    env_counts(&c);
    check("RETRY after unmap: the borrower crashed", c.crashes, 1);
}

/* R3: an access retried after its window went crashes the borrower. */
static void t_r3_retried_access(void)
{
    struct env_counts c;

    if ( setup(false) )
        return;
    env_set_current(1);
    check("vCPU 0 faults on the window", env_fault(ENV_WIN_FIRST + 5, 0), 1);
    env_set_current(0);
    env_reply(1, 1);
    env_set_current(1);
    check("RETRY while the window is open", env_complete(1), 1);
    env_set_current(0);
    check("unmap", env_lend_dmop(DMOP_UNMAP_LEND, ENV_WIN_FIRST, ENV_WIN_NR, 1),
          0);
    env_set_current(1);
    check("the retried access faults: lending code", env_fault(ENV_WIN_FIRST + 5,
                                                               0), 1);
    env_counts(&c);
    check("the retried access: the borrower crashed", c.crashes, 1);
}

/* R4: one frame; a failed acquisition can be retried. */
static void t_r4(void)
{
    unsigned long nr;

    env_server_setup();
    check("size query", env_acquire_resource(0, 0, &nr), 0);
    check("size query: frames of a lending server", nr, 1);
    check("acquire 2 frames: refused", env_acquire_resource(2, 0, &nr), -EBUSY);
    check("acquire, copy-out fails", env_acquire_resource(1, 1, &nr), -EFAULT);
    check("acquire again", env_acquire_resource(1, 0, &nr), 0);
    check("a third acquisition", env_acquire_resource(1, 0, &nr), -EBUSY);
}

/* F5: nothing is set up for a dying borrower. */
static void t_f5(void)
{
    env_server_setup();
    env_set_dying(1);
    check("dying: enable the server", env_set_state(1), -ESRCH);
    check("dying: acquire the page", env_get_frame(), -ESRCH);
}

/* F4: the window appears between the unlocked check and the p2m lock. */
static void t_f4_race(void)
{
    unsigned long src_type = ~0UL;

    check("move a page into a window registered meanwhile",
          env_f4_race(&src_type), -EBUSY);
    check("the page stays mapped where it was (p2m_ram_rw)", src_type, 0);
}

/* Round-1 Gemini F1: the set_entry hooks refuse window frames. */
static void gate(bool ept)
{
    if ( setup(ept) )
        return;
    check(ept ? "EPT set_entry on a window frame, not lending"
              : "NPT set_entry on a window frame, not lending",
          env_direct_set_entry(ENV_WIN_FIRST + 1), -EBUSY);
    check("the window frame stays absent", env_leaf_type(ENV_WIN_FIRST + 1), 18);
}

static void t_gf1_npt(void) { gate(false); }
static void t_gf1_ept(void) { gate(true); }

/* Round-1 Gemini F1: a fork cannot borrow. */
static void t_gf1_fork(void)
{
    check("server set up", env_window_setup(), 0);
    if ( env_fork_borrower() )
    {
        printf("  skipped: needs objects built with CONFIG_MEM_SHARING\n");
        return;
    }
    check("a fork as borrower: map a window",
          env_lend_dmop(DMOP_MAP_LEND, ENV_WIN_FIRST, ENV_WIN_NR, 1), -EBUSY);
}

/* Round-1 Gemini F2: altp2m cannot coexist with a window. */
static void t_gf2(void)
{
    check("server set up", env_window_setup(), 0);
    env_altp2m();
    check("altp2m borrower: map a window",
          env_lend_dmop(DMOP_MAP_LEND, ENV_WIN_FIRST, ENV_WIN_NR, 1),
          -EOPNOTSUPP);
    check("altp2m borrower: no window", env_has_window(), 0);
}

/* Round-1 Gemini F3: the borrower starts dying during registration. */
static void t_gf3(void)
{
    check("server set up", env_window_setup(), 0);
    env_dying_at_lend_lock();
    check("borrower dies during registration: map a window",
          env_lend_dmop(DMOP_MAP_LEND, ENV_WIN_FIRST, ENV_WIN_NR, 1), -ESRCH);
    check("borrower dies during registration: no window", env_has_window(), 0);
}

/* G1: XSM is asked to allow a mapping, also for a read-only lend. */
static void t_g1(void)
{
    if ( env_xsm_map_seen() == -2 )
    {
        printf("  skipped: needs objects built with CONFIG_XSM\n");
        return;
    }
    if ( setup(false) )
        return;
    env_hardware_lender();
    check("lend an MMIO frame read-only",
          env_lend(ENV_WIN_FIRST + 7, ENV_MMIO_MFN, F_WC), 0);
    check("XSM asked to allow a mapping", env_xsm_map_seen(), 1);
}

/* G2: a translated lender needs full access to the MMIO it lends. */
static void t_g2(void)
{
    if ( setup(false) )
        return;
    env_hardware_lender();
    env_translated_lender();
    check("lend MMIO the lender maps read-only",
          env_lend(ENV_WIN_FIRST + 7, 0x4321, F_WC), -EPERM);
}

/* G5: a stale suspended flag does not make a sent fault look unsent. */
static void t_g5(void)
{
    struct slot_res s;

    if ( setup(false) )
        return;
    env_set_suspended(1);
    env_set_current(1);
    check("fault with a stale suspended flag", env_fault(ENV_WIN_FIRST + 5, 0),
          1);
    env_set_current(0);
    env_slot(1, &s);
    check("stale suspended: the request is in the page", s.state, 1);
    check("stale suspended: the vCPU waits for it", s.req_state, 1);
    check("stale suspended: lending completion", s.completion_lending, 1);
}

/* G8: the debug p2m audit skips lent entries; a BUG() fails the check. */
static void t_g8(void)
{
    long rc;

    if ( setup(false) || !lend_frames("NPT", 2) )
        return;
    env_hardware_lender();
    check("lend an MMIO frame", env_lend(ENV_WIN_FIRST + 7, ENV_MMIO_MFN, F_UC),
          0);
    running = "p2m audit: no mismatch";
    rc = env_audit();
    running = NULL;
    check("p2m audit: no mismatch", rc, 0);
}

/* GR1: teardown after a failed domain_create() leaves the lock alone. */
static void t_gr1(void)
{
    check("failed creation: IOREQ Server lock taken by teardown",
          env_failed_creation_teardown(), 0);
}

/* GR2: a fault elsewhere (an interrupt handler) keeps the retry record. */
static void t_gr2(void)
{
    struct env_counts c;

    if ( setup(false) )
        return;
    env_set_current(1);
    check("vCPU 0 faults on the window", env_fault(ENV_WIN_FIRST + 5, 0), 1);
    env_set_current(0);
    env_reply(1, 1);
    env_set_current(1);
    check("RETRY while the window is open", env_complete(1), 1);
    check("a fault outside the window first: emulation", env_fault(0x5000, 0),
          -ENOENT);
    env_set_current(0);
    check("unmap", env_lend_dmop(DMOP_UNMAP_LEND, ENV_WIN_FIRST, ENV_WIN_NR, 1),
          0);
    env_set_current(1);
    check("the retried access after another fault: lending code",
          env_fault(ENV_WIN_FIRST + 5, 0), 1);
    env_counts(&c);
    check("the retried access after another fault: crashed", c.crashes, 1);
}

/* GR3: no window before vCPU 0 exists (a revocation flushes through it). */
static void t_gr3(void)
{
    check("server set up", env_window_setup(), 0);
    env_drop_vcpu0();
    check("no vCPU 0: map a window",
          env_lend_dmop(DMOP_MAP_LEND, ENV_WIN_FIRST, ENV_WIN_NR, 1), -EBUSY);
}

/* GR4: a borrower shutting down is not waited for. */
static void t_gr4(void)
{
    if ( setup(false) )
        return;
    env_set_current(1);
    check("vCPU 0 faults on the window", env_fault(ENV_WIN_FIRST + 5, 0), 1);
    env_set_current(0);
    env_shutting_down();
    check("destroy, borrower shutting down, completes",
          env_lend_dmop(DMOP_DESTROY, 0, 0, 0), 0);
}

/* GR5: no destroy while an acquisition of the page is under way. */
static void t_gr5(void)
{
    env_server_setup();
    check("acquisition under way", env_get_frame(), 0);
    check("destroy during the acquisition", env_lend_dmop(DMOP_DESTROY, 0, 0, 0),
          -EBUSY);
}

/* GR6: a borrower starting to die while a lending server is created. */
static void t_gr6(void)
{
    env_server_setup();
    env_lend_dmop(DMOP_DESTROY, 0, 0, 1);
    check("no server left", env_has_server(), 0);
    env_dying_at_ioreq_lock();
    check("create while the borrower starts dying", env_create_lending(),
          -ESRCH);
    check("no server created on the dying borrower", env_has_server(), 0);
}

/* GR7: a borrower cannot lend into its own window. */
static void t_gr7(void)
{
    unsigned int locks;

    if ( env_xsm_map_seen() == -2 )
    {
        printf("  skipped: needs objects built with CONFIG_XSM (the dummy XSM"
               " refuses it before)\n");
        return;
    }
    if ( setup(false) )
        return;
    locks = env_ioreq_locks();
    check("the borrower lends a page of its own into its window",
          env_lend_self(), -EPERM);
    check("refused before the IOREQ Server lock", env_ioreq_locks() - locks, 0);
}

/* RR1: the borrower destroys its lender (FLASK policies only). */
static void rr1_destroy(bool frames)
{
    struct env_r3_counts a, b;

    if ( setup(false) || (frames && !lend_frames("NPT", 4)) )
        return;
    env_r3_counts(&a);
    check("RR1: the borrower destroys its lender",
          env_lender_teardown_by_borrower(0), 0);
    env_r3_counts(&b);
    check("RR1: the current domain or vCPU is not paused",
          b.self_pauses - a.self_pauses, 0);
    check("RR1: its other vCPU is paused", b.vcpu_pauses - a.vcpu_pauses, 1);
    check("RR1: and unpaused", b.vcpu_unpauses - a.vcpu_unpauses, 1);
    check("RR1: its own IOREQ Server lock is only tried",
          b.self_ioreq_spins - a.self_ioreq_spins, 0);
    check("RR1: the window is gone", env_has_window(), 0);
    if ( frames )
        check_balance("NPT", "the borrower destroyed its lender");
}

static void t_rr1(void) { rr1_destroy(false); }
static void t_rr1_balance(void) { rr1_destroy(true); }

/* RR1: another CPU holds the borrower's IOREQ Server lock meanwhile. */
static void t_rr1_busy(void)
{
    struct env_r3_counts a, b;

    if ( setup(false) )
        return;
    env_r3_counts(&a);
    check("RR1, lock busy: the destroy is restarted",
          env_lender_teardown_by_borrower(1), -ERESTART);
    env_r3_counts(&b);
    check("RR1, lock busy: nothing is paused",
          b.self_pauses - a.self_pauses + b.vcpu_pauses - a.vcpu_pauses, 0);
    check("RR1, lock busy: the window stays", env_has_window(), 1);
    check("RR1, lock free: the restarted destroy completes",
          env_lender_teardown_by_borrower(0), 0);
    check("RR1, lock free: the window is gone", env_has_window(), 0);
}

/* RR1, dummy XSM: no window for a borrower which is its lender's DM. */
static void t_rr1_target(void)
{
    if ( env_xsm_map_seen() != -2 )
    {
        printf("  skipped: the dummy XSM policy only (objects built with"
               " CONFIG_XSM use a test double of the hook)\n");
        return;
    }
    check("RR1: server set up", env_window_setup(), 0);
    check("RR1: the borrower otherwise: map a window",
          env_lend_dmop(DMOP_MAP_LEND, ENV_WIN_FIRST, ENV_WIN_NR, 1), 0);
    check("RR1: and unmap it",
          env_lend_dmop(DMOP_UNMAP_LEND, ENV_WIN_FIRST, ENV_WIN_NR, 1), 0);
    check("RR1: a borrower which is its lender's DM: map a window",
          env_target_window(), -EPERM);
}

/* RR2: the default xAPIC page, wherever the vCPUs have their APIC now. */
static void t_rr2(void)
{
    check("RR2: server set up", env_window_setup(), 0);
    check("RR2: a window next to the xAPIC page, APICs at base 0",
          env_xapic_window(0), 0);
    check("RR2: and unmap it", env_lend_dmop(DMOP_UNMAP_LEND, 0xfee01, 2, 1), 0);
    check("RR2: a window over the default xAPIC page, APICs at base 0",
          env_xapic_window(1), -EBUSY);
}

/* RR3: the flag is set before the lock that saw the window go is dropped. */
static void t_rr3(void)
{
    long unmap_rc = 0;

    if ( setup(false) )
        return;
    check("RR3: Xen's teardown of the dying borrower",
          env_unmap_during_teardown(&unmap_rc), 0);
    check("RR3: the lender's unmap as the borrower's lock is released",
          unmap_rc, -ESRCH);
}

/*
 * R1 without a window: only the end of Xen's teardown can set the flag then
 * (the flag set where the window goes, RR3, does not run).
 */
static void t_r1_no_window(void)
{
    check("R1, no window: server set up", env_window_setup(), 0);
    env_set_dying(1);
    check("R1, no window: Xen's teardown of the borrower", env_teardown(0), 0);
    check("R1, no window, after teardown: revoke",
          env_lend_dmop(DMOP_LEND_REVOKE, ENV_WIN_FIRST, 1, 1), -ESRCH);
    check("R1, no window, after teardown: destroy",
          env_lend_dmop(DMOP_DESTROY, 0, 0, 1), -ESRCH);
}

/*
 * GR9: an ordinary IOREQ Server of a dying domain which never had a lending
 * window gets what stock Xen gives (staging 2886b63d36d2, common/ioreq.c and
 * common/memory.c): no dying check in get_frame or set_state, -ENOENT for a
 * server which is gone, and 1 + one frame per 128 vCPUs for the size query
 * whatever the id.
 */
static void t_gr9(void)
{
    unsigned long nr = 0;

    check("GR9: ordinary server set up", env_ordinary_setup(), 0);
    env_set_dying(1);
    check("GR9: Xen's teardown of the dying domain", env_teardown(0), 0);
    check("GR9, ordinary server, dying: size query", env_size_query(0, &nr), 0);
    check("GR9, ordinary server, dying: frames (stock)", nr, 2);
    nr = 0;
    check("GR9, unknown id, dying: size query", env_size_query(7, &nr), 0);
    check("GR9, unknown id, dying: frames (stock)", nr, 2);
    check("GR9, ordinary server, dying: acquire its page", env_get_frame(), 0);
    check("GR9, ordinary server, dying: enable it", env_set_state(1), 0);
    check("GR9, ordinary server, dying: destroy it",
          env_lend_dmop(DMOP_DESTROY, 0, 0, 1), 0);
    check("GR9, ordinary server, dying: destroy it again",
          env_lend_dmop(DMOP_DESTROY, 0, 0, 1), -ENOENT);
}

/* GR9: a domain which had a lending window keeps R1's -ESRCH. */
static void t_gr9_lending(void)
{
    if ( setup(false) )
        return;
    check("GR9, had a window: destroy the lending server",
          env_lend_dmop(DMOP_DESTROY, 0, 0, 1), 0);
    env_set_dying(1);
    check("GR9, had a window: Xen's teardown", env_teardown(0), 0);
    check("GR9, had a window: destroy the server which is gone",
          env_lend_dmop(DMOP_DESTROY, 0, 0, 1), -ESRCH);
}

/* The cost of a revocation, counted instead of timed (NPT). */
static void t_cost(void)
{
    struct env_r3_counts a, b;
    struct env_counts c0, c1;

    if ( setup(false) || !lend_frames("NPT", 4) )
        return;
    env_count_p2m_hooks();
    env_r3_counts(&a);
    env_counts(&c0);
    check("cost: revoke the window, 4 of its 64 frames lent",
          env_lend_dmop(DMOP_LEND_REVOKE, ENV_WIN_FIRST, ENV_WIN_NR, 1), 0);
    env_r3_counts(&b);
    env_counts(&c1);
    check("cost: p2m entry lookups, one per frame",
          b.get_entries - a.get_entries, ENV_WIN_NR);
    check("cost: p2m entry updates, one per lent frame",
          b.set_entries - a.set_entries, 4);
    check("cost: p2m write locks, one per chunk", b.p2m_locks - a.p2m_locks, 1);
    check("cost: TLB flushes, one per chunk", c1.flushes - c0.flushes, 1);
}

/* GR8: a window seen only without the p2m lock refuses nothing. */
static void t_gr8(void)
{
    unsigned long src_type = ~0UL, dst_type = ~0UL;

    check("move a page where a window was seen without the lock",
          env_f4_stale(&src_type, &dst_type), 0);
    check("the page is at its destination (p2m_ram_rw)", dst_type, 0);
}

/* vm: needs Xen's virtual layout, so the KVM guest. */
struct test { const char *name; void (*fn)(void); bool vm; };

static const struct test tests[] = {
    { "1. memory types accepted by XENMAPSPACE_lend", t_accept, false },
    { "1. NPT leaf of each lent type", t_npt, false },
    { "1. EPT leaf of each lent type", t_ept, false },
    { "1. absent window frame", t_absent, false },
    { "2. live borrower controls", t_alive, false },
    { "3. setup order", t_order, false },
    { "F3. NPT encoder: present lent type without a frame", t_npt_no_frame, false },
    { "F1-F3. NPT round trips through p2m_set_entry and get_entry", t_rt_npt, false },
    { "F1-F3. EPT round trips through p2m_set_entry and get_entry", t_rt_ept, false },
    { "2. dying borrower, after Xen's teardown", t_dying, false },
    { "R1. dying borrower before Xen's teardown: no -ESRCH", t_r1_early, false },
    { "R1. NPT revoke on a dying borrower before teardown", t_r1_npt, true },
    { "R1. EPT revoke on a dying borrower before teardown", t_r1_ept, true },
    { "F2. NPT reference balance: map, revoke, unmap", t_f2_npt, true },
    { "F2. EPT reference balance: map, revoke, unmap", t_f2_ept, true },
    { "F2. NPT reference balance: borrower death", t_f2_death_npt, true },
    { "F2. EPT reference balance: borrower death", t_f2_death_ept, true },
    { "F2. NPT reference balance: lender death", t_f2_lender_npt, true },
    { "R2. destroy after FAIL crashed the borrower", t_r2_crash, false },
    { "R2. destroy with a paused borrower", t_r2_paused, false },
    { "R3. unmap fails requests in flight", t_r3_unmap, false },
    { "R3. RETRY picked up after unmap", t_r3_late_retry, false },
    { "R3. access retried after its window went", t_r3_retried_access, false },
    { "R4. acquisition of a lending server's page", t_r4, false },
    { "F5. acquire and enable on a dying borrower", t_f5, false },
    { "F4. a window registered after the unlocked check", t_f4_race, true },
    { "GF1. NPT set_entry refuses window frames", t_gf1_npt, false },
    { "GF1. EPT set_entry refuses window frames", t_gf1_ept, false },
    { "GF1. a fork cannot borrow", t_gf1_fork, false },
    { "GF2. an altp2m borrower is refused", t_gf2, false },
    { "GF3. registration racing the borrower's death", t_gf3, false },
    { "G1. XSM is asked for a mapping of read-only MMIO", t_g1, false },
    { "G2. a translated lender needs full access to its MMIO", t_g2, false },
    { "G5. a stale suspended flag", t_g5, false },
    { "G8. the p2m audit skips lent entries", t_g8, false },
    { "GR1. teardown after a failed domain_create()", t_gr1, false },
    { "GR2. a fault elsewhere keeps the retry record", t_gr2, false },
    { "GR3. a window needs vCPU 0", t_gr3, false },
    { "GR4. destroy with a borrower shutting down", t_gr4, false },
    { "GR5. no destroy during an acquisition", t_gr5, false },
    { "GR6. a lending server created as the borrower dies", t_gr6, false },
    { "GR7. a borrower lending into its own window", t_gr7, true },
    { "GR8. a window seen only without the p2m lock", t_gr8, true },
    { "RR1. the borrower destroys its lender", t_rr1, false },
    { "RR1. the borrower destroys its lender, lock busy", t_rr1_busy, false },
    { "RR1. reference balance after the borrower destroyed its lender",
      t_rr1_balance, true },
    { "RR1. a borrower which is its lender's device model", t_rr1_target, false },
    { "RR2. a window over the default xAPIC page", t_rr2, false },
    { "RR3. unmap as Xen's teardown releases the lock", t_rr3, false },
    { "R1. dying borrower without a window", t_r1_no_window, false },
    { "GR9. an ordinary server on a dying domain", t_gr9, false },
    { "GR9. a domain which had a lending window", t_gr9_lending, false },
    { "COST. a revocation, counted instead of timed", t_cost, false },
};

#ifdef HARNESS_VM
static char xen_stack[XEN_STACK_SIZE] __attribute__((aligned(XEN_STACK_SIZE)));

int vm_main(unsigned long group, unsigned long arg);

/* One group in this guest (vm/kvmrun.c); 99: no such group. */
int vm_main(unsigned long group, unsigned long arg)
{
    unsigned long reserve = (env_cpu_info_size() + 63) & ~63ul;

    if ( group >= sizeof(tests) / sizeof(tests[0]) )
        return 99;
    printf("%s\n", tests[group].name);
    ttf_size = arg;
    env_vm_init();
    env_init(xen_stack + XEN_STACK_SIZE);
    test_fn = tests[group].fn;
    vm_call_on_stack(trampoline, xen_stack + XEN_STACK_SIZE - reserve);

    return failures ? 1 : 0;
}
#else
int main(void)
{
    const char *size = getenv("LEND_TTF_SIZE");
    int failed = 0, skipped = 0;

    ttf_size = size ? strtoul(size, NULL, 16) : 0;
    setvbuf(stdout, NULL, _IONBF, 0);
    for ( unsigned int i = 0; i < sizeof(tests) / sizeof(tests[0]); i++ )
    {
        const struct test *t = &tests[i];
        pid_t pid;
        int status;

        printf("%s\n", t->name);
        if ( t->vm )
        {
            printf("  skipped: needs the KVM guest (vm/kvmrun.c)\n");
            skipped++;
            continue;
        }
        pid = fork();
        if ( pid < 0 )
            return 2;
        if ( !pid )
        {
            struct sigaction sa = { .sa_sigaction = fault, .sa_flags = SA_SIGINFO };

            if ( sigaction(SIGSEGV, &sa, NULL) || sigaction(SIGILL, &sa, NULL) )
                exit(2);
            run_on_xen_stack(t->fn);
            exit(failures ? 1 : 0);
        }
        if ( waitpid(pid, &status, 0) != pid )
            return 2;
        if ( WIFSIGNALED(status) )
            printf("  CRASH (signal %d)\n", WTERMSIG(status));
        if ( !WIFEXITED(status) || WEXITSTATUS(status) )
            failed++;
    }
    printf("RESULT: %s (%d failing group%s, %d skipped)\n",
           failed ? "FAIL" : "PASS", failed, failed == 1 ? "" : "s", skipped);

    return failed ? 1 : 0;
}
#endif
