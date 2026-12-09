/*
 * Interface between the libc driver (main.c) and the test double of the
 * hypervisor environment (env.c).  Plain C types only: env.c is built with
 * Xen's headers and flags, main.c with the C library.
 */
#ifndef LEND_HARNESS_H
#define LEND_HARNESS_H

struct leaf_res {
    unsigned long npt_flags;
    unsigned int npt_present, npt_rw, npt_nx, npt_type;
    unsigned int npt_pat_index, npt_memtype;  /* entry of Xen's PAT, its type */
    int ept_emt, ept_ipat;
    unsigned int ept_r, ept_w, ept_x;
};

/* The small machine (env.c): frames with a page_info and memory. */
#define ENV_FT_BASE  0x40000UL
#define ENV_RAM_MFN  (ENV_FT_BASE + 128)    /* past the paging pool */
#define ENV_MMIO_MFN 0xfe0000UL             /* no page_info */

/* p2m_set_entry() then three reads of the entry. */
struct rt_res {
    int set_rc;
    unsigned int get_type, ext_type;        /* get_entry, masked lookup */
    unsigned long get_mfn, ext_mfn;
    int leaf_found;                         /* the leaf itself: */
    unsigned int present, writable, exec, sw_type;
    unsigned long leaf_mfn;
    int pat_index, memtype, ipat;           /* -1: not in this format */
    unsigned int flushes;                   /* TLB flushes the write asked for */
};

void env_init(void *stack_top);
void env_vm_init(void);                     /* KVM guest only */
unsigned long env_cpu_info_size(void);
int env_p2m_invalid(void);
int env_lent_type(unsigned int flags, int ram);
void env_npt(unsigned int type, struct leaf_res *r);
void env_ept(unsigned int type, struct leaf_res *r);
long env_dmop(unsigned int which, int dying);
int env_map(unsigned int flags, int dying);
long env_enable_unacquired(void);
int env_acquire(int all_vcpus);
int env_p2m_setup(int ept);
void env_roundtrip(unsigned long gfn, unsigned long mfn, unsigned int type,
                   struct rt_res *r);
unsigned long env_npt_no_frame(unsigned int type);

enum { DMOP_CREATE_LENDING, DMOP_MAP_LEND, DMOP_UNMAP_LEND, DMOP_LEND_REVOKE,
       DMOP_DESTROY, DMOP_COUNT };

/* Lending flows (env.c).  The window is [ENV_WIN_FIRST, + ENV_WIN_NR). */
#define ENV_WIN_FIRST 0x2000UL
#define ENV_WIN_NR    64UL

struct env_counts {
    long page_get, page_put, type_get, type_put;  /* lent RAM frames only */
    long put_still_mapped;      /* released while still mapped */
    long put_unflushed;         /* released with no flush since the DMOP */
    unsigned int flushes, crashes, wakes;
};

struct slot_res {
    unsigned int state;         /* the vCPU's slot in the ioreq page */
    unsigned long data;
    int pending;                /* the vCPU's record: waiting for a reply */
    unsigned int req_state;     /* the vCPU's own copy of its request */
    int completion_lending;     /* its completion is the lending one */
    int runnable;
};

int env_lend_setup(int ept);
int env_lend(unsigned long gfn, unsigned long mfn, unsigned int flags);
long env_lend_dmop(unsigned int which, unsigned long first, unsigned long nr,
                   int loop);
unsigned int env_leaf_type(unsigned long gfn);
void env_counts(struct env_counts *c);
void env_set_dying(int dying);
int env_teardown(int lender);
void env_set_current(int vcpu);     /* 0: the emulator, 1 and 2: borrower */
int env_fault(unsigned long gfn, int write);
int env_complete(int vcpu);
void env_reply(int vcpu, unsigned int reply);
void env_slot(int vcpu, struct slot_res *r);
void env_set_suspended(int vcpu);
void env_pause_borrower(void);
unsigned long env_window(unsigned long *nr);
long env_acquire_resource(int frames, int copy_fail, unsigned long *nr_out);
void env_server_setup(void);
int env_get_frame(void);
long env_set_state(int enabled);
int env_f4_race(unsigned long *src_type);
int env_direct_set_entry(unsigned long gfn);
int env_fork_borrower(void);
void env_altp2m(void);
int env_window_setup(void);
int env_has_window(void);
void env_dying_at_lend_lock(void);
void env_hardware_lender(void);
int env_xsm_map_seen(void);
void env_translated_lender(void);
long env_audit(void);
int env_f4_stale(unsigned long *src_type, unsigned long *dst_type);
unsigned int env_failed_creation_teardown(void);
void env_drop_vcpu0(void);
void env_shutting_down(void);
void env_dying_at_ioreq_lock(void);
unsigned int env_ioreq_locks(void);
int env_has_server(void);
long env_create_lending(void);
int env_lend_self(void);

/* Round 3 (env.c). */
struct env_r3_counts {
    unsigned int self_pauses;       /* domain_pause()/vcpu_pause() of current */
    unsigned int vcpu_pauses, vcpu_unpauses;    /* of other vCPUs */
    unsigned int self_ioreq_spins;  /* rspin_lock() of the borrower's IOREQ
                                       Server lock by the borrower itself */
    unsigned int ioreq_trylocks;
    unsigned int p2m_locks;         /* write locks of the borrower's p2m */
    unsigned int set_entries, get_entries;  /* through its p2m hooks */
};
void env_r3_counts(struct env_r3_counts *c);
int env_lender_teardown_by_borrower(int busy);
long env_target_window(void);
long env_xapic_window(int over);
int env_unmap_during_teardown(long *rc_unmap);
void env_count_p2m_hooks(void);
int env_ordinary_setup(void);
long env_size_query(unsigned int id, unsigned long *nr_out);

#endif
