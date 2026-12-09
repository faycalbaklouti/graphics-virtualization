/*
 * kvmrun: run one harness group in a tiny KVM guest, where the hypervisor
 * objects can use Xen's own virtual layout (directmap, machine-to-phys
 * table).  The guest is a static ELF linked low; it gets 64MiB of RAM,
 * identity mapped with 2MiB pages, in 64-bit mode at ring 0, and adds any
 * other mapping it needs itself.  Port 0xe9 is its console, port 0xf4 its
 * exit status.
 *   kvmrun <image> <arg>   runs groups 0, 1, ... until the guest has no more
 * TEST DOUBLE ENVIRONMENT: this is not Xen and not a hypervisor run.
 */
#define _GNU_SOURCE
#include <elf.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/kvm.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#define MEM_SIZE   (64UL << 20)
#define GDT_GPA    0x500UL
#define PML4_GPA   0x1000UL
#define PDPT_GPA   0x2000UL
#define PD_GPA     0x3000UL
#define BOOT_SP    0x10000UL
#define PORT_CON   0xe9
#define PORT_EXIT  0xf4
#define NO_GROUP   99

static void die(const char *what)
{
    perror(what);
    exit(2);
}

static void seg(struct kvm_segment *s, unsigned int sel, unsigned int type,
                int code)
{
    memset(s, 0, sizeof(*s));
    s->base = 0;
    s->limit = 0xffffffff;
    s->selector = sel;
    s->type = type;
    s->present = 1;
    s->s = 1;
    s->g = 1;
    s->l = code;
    s->db = !code;
}

/* Runs group g; returns the guest's exit status or >= 100 on a failure. */
static int run(const char *image, unsigned long g, unsigned long arg)
{
    int kvm, vm, vcpu, fd, i;
    long runsz;
    uint8_t *mem, *elf;
    struct stat st;
    struct kvm_run *r;
    struct kvm_sregs sregs;
    struct kvm_regs regs;
    struct kvm_userspace_memory_region region;
    struct kvm_cpuid2 *cpuid;
    const Elf64_Ehdr *eh;
    uint64_t *gdt, *pml4, *pdpt, *pd;

    if ( (kvm = open("/dev/kvm", O_RDWR | O_CLOEXEC)) < 0 )
        die("/dev/kvm");
    if ( (vm = ioctl(kvm, KVM_CREATE_VM, 0)) < 0 )
        die("KVM_CREATE_VM");
    mem = mmap(NULL, MEM_SIZE, PROT_READ | PROT_WRITE,
               MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
    if ( mem == MAP_FAILED )
        die("mmap");
    region = (struct kvm_userspace_memory_region){
        .slot = 0, .guest_phys_addr = 0, .memory_size = MEM_SIZE,
        .userspace_addr = (uintptr_t)mem };
    if ( ioctl(vm, KVM_SET_USER_MEMORY_REGION, &region) < 0 )
        die("KVM_SET_USER_MEMORY_REGION");
    ioctl(vm, KVM_SET_TSS_ADDR, 0xfffbd000UL);

    /* The image: every PT_LOAD at its (identity mapped) address. */
    if ( (fd = open(image, O_RDONLY)) < 0 || fstat(fd, &st) < 0 )
        die(image);
    elf = mmap(NULL, st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
    if ( elf == MAP_FAILED )
        die("mmap image");
    eh = (const Elf64_Ehdr *)elf;
    if ( memcmp(eh->e_ident, ELFMAG, SELFMAG) || eh->e_machine != EM_X86_64 )
    {
        fprintf(stderr, "kvmrun: %s is not an x86-64 ELF\n", image);
        exit(2);
    }
    for ( i = 0; i < eh->e_phnum; i++ )
    {
        const Elf64_Phdr *ph = (const Elf64_Phdr *)(elf + eh->e_phoff) + i;

        if ( ph->p_type != PT_LOAD )
            continue;
        if ( ph->p_vaddr < BOOT_SP || ph->p_vaddr + ph->p_memsz > MEM_SIZE / 2 )
        {
            fprintf(stderr, "kvmrun: segment %#lx+%#lx outside the low half\n",
                    (unsigned long)ph->p_vaddr, (unsigned long)ph->p_memsz);
            exit(2);
        }
        memcpy(mem + ph->p_vaddr, elf + ph->p_offset, ph->p_filesz);
        memset(mem + ph->p_vaddr + ph->p_filesz, 0, ph->p_memsz - ph->p_filesz);
    }

    /* Flat GDT: null, 64-bit code (8), data (16). */
    gdt = (uint64_t *)(mem + GDT_GPA);
    gdt[0] = 0;
    gdt[1] = 0x00af9a000000ffffUL;
    gdt[2] = 0x00cf92000000ffffUL;

    /* Identity map of all RAM with 2MiB pages. */
    pml4 = (uint64_t *)(mem + PML4_GPA);
    pdpt = (uint64_t *)(mem + PDPT_GPA);
    pd = (uint64_t *)(mem + PD_GPA);
    pml4[0] = PDPT_GPA | 3;
    pdpt[0] = PD_GPA | 3;
    for ( i = 0; i < (int)(MEM_SIZE >> 21); i++ )
        pd[i] = ((uint64_t)i << 21) | 0x83;

    if ( (vcpu = ioctl(vm, KVM_CREATE_VCPU, 0)) < 0 )
        die("KVM_CREATE_VCPU");
    if ( (runsz = ioctl(kvm, KVM_GET_VCPU_MMAP_SIZE, 0)) < 0 )
        die("KVM_GET_VCPU_MMAP_SIZE");
    r = mmap(NULL, runsz, PROT_READ | PROT_WRITE, MAP_SHARED, vcpu, 0);
    if ( r == MAP_FAILED )
        die("mmap kvm_run");

    /* Long mode and NX in EFER need them in the guest's CPUID. */
    cpuid = calloc(1, sizeof(*cpuid) + 256 * sizeof(cpuid->entries[0]));
    if ( !cpuid )
        die("calloc");
    cpuid->nent = 256;
    if ( ioctl(kvm, KVM_GET_SUPPORTED_CPUID, cpuid) < 0 )
        die("KVM_GET_SUPPORTED_CPUID");
    if ( ioctl(vcpu, KVM_SET_CPUID2, cpuid) < 0 )
        die("KVM_SET_CPUID2");

    if ( ioctl(vcpu, KVM_GET_SREGS, &sregs) < 0 )
        die("KVM_GET_SREGS");
    seg(&sregs.cs, 8, 11, 1);
    seg(&sregs.ds, 16, 3, 0);
    sregs.es = sregs.fs = sregs.gs = sregs.ss = sregs.ds;
    sregs.gdt.base = GDT_GPA;
    sregs.gdt.limit = 3 * 8 - 1;
    sregs.cr3 = PML4_GPA;
    sregs.cr4 = 0x20 | 0x200 | 0x400;                 /* PAE OSFXSR OSXMMEXCPT */
    sregs.cr0 = 0x80000000 | 0x10000 | 0x20 | 0x10 | 0x2 | 0x1;
    sregs.efer = 0x100 | 0x400 | 0x800;               /* LME LMA NXE */
    if ( ioctl(vcpu, KVM_SET_SREGS, &sregs) < 0 )
        die("KVM_SET_SREGS");
    memset(&regs, 0, sizeof(regs));
    regs.rip = eh->e_entry;
    regs.rsp = BOOT_SP;
    regs.rflags = 2;
    regs.rdi = g;
    regs.rsi = arg;
    if ( ioctl(vcpu, KVM_SET_REGS, &regs) < 0 )
        die("KVM_SET_REGS");

    for ( ; ; )
    {
        if ( ioctl(vcpu, KVM_RUN, 0) < 0 && errno != EINTR )
            die("KVM_RUN");
        switch ( r->exit_reason )
        {
        case KVM_EXIT_IO:
        {
            const uint8_t *data = (const uint8_t *)r + r->io.data_offset;

            if ( r->io.direction == KVM_EXIT_IO_OUT && r->io.port == PORT_CON )
            {
                if ( fwrite(data, r->io.size, r->io.count, stdout) != r->io.count )
                    die("console");
                continue;
            }
            if ( r->io.direction == KVM_EXIT_IO_OUT && r->io.port == PORT_EXIT )
            {
                fflush(stdout);
                return data[0];
            }
            printf("  CRASH: guest port %s %#x\n",
                   r->io.direction == KVM_EXIT_IO_OUT ? "write" : "read",
                   r->io.port);
            return 100;
        }
        case KVM_EXIT_MMIO:
            printf("  CRASH: guest access to unbacked address %#llx\n",
                   (unsigned long long)r->mmio.phys_addr);
            return 101;
        case KVM_EXIT_SHUTDOWN:
            ioctl(vcpu, KVM_GET_REGS, &regs);
            printf("  CRASH: triple fault, rip %#llx rsp %#llx\n",
                   (unsigned long long)regs.rip, (unsigned long long)regs.rsp);
            return 102;
        case KVM_EXIT_HLT:
            printf("  CRASH: guest halted without an exit status\n");
            return 103;
        default:
            printf("  CRASH: KVM exit reason %u\n", r->exit_reason);
            return 104;
        }
    }
}

int main(int argc, char **argv)
{
    unsigned long arg = argc > 2 ? strtoul(argv[2], NULL, 16) : 0;
    unsigned long g;
    int failed = 0;

    if ( argc < 2 )
    {
        fprintf(stderr, "usage: kvmrun <image> [arg]\n");
        return 2;
    }
    setvbuf(stdout, NULL, _IONBF, 0);
    for ( g = 0; g < 256; g++ )
    {
        pid_t pid = fork();
        int status;

        if ( pid < 0 )
            die("fork");
        if ( !pid )
        {
            alarm(60);
            _exit(run(argv[1], g, arg));
        }
        if ( waitpid(pid, &status, 0) != pid )
            die("waitpid");
        if ( WIFEXITED(status) && WEXITSTATUS(status) == NO_GROUP )
            break;
        if ( WIFEXITED(status) && WEXITSTATUS(status) == 2 )
        {
            printf("RESULT: FAIL (the runner failed at group %lu)\n", g);
            return 2;
        }
        if ( !WIFEXITED(status) )
            printf("  CRASH: runner killed by signal %d\n", WTERMSIG(status));
        if ( !WIFEXITED(status) || WEXITSTATUS(status) )
            failed++;
    }
    printf("RESULT: %s (%d failing group%s, KVM guest)\n",
           failed ? "FAIL" : "PASS", failed, failed == 1 ? "" : "s");

    return failed ? 1 : 0;
}
