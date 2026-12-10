/*
 * Stand-in for xen-privcmd.ko in the lend-qa S01 fixtures: a relocatable ELF object linked like a
 * kbuild module (ld -r --build-id=0x<id>) with .modinfo strings. It is not a kernel module and is
 * never loaded; only its ELF layout and .note.gnu.build-id matter to the fixtures.
 * Build: cc -c -O2 -DVERMAGIC='"<release> SMP preempt mod_unload "' privcmd_module.c
 */
#define MODINFO(tag, value) \
    static const char modinfo_##tag[] __attribute__((section(".modinfo"), used, aligned(1))) = #tag "=" value

MODINFO(license, "GPL");
MODINFO(description, "Xen hypercall passthrough driver");
MODINFO(name, "xen_privcmd");
MODINFO(vermagic, VERMAGIC);

int privcmd_fixture_init(void);

int privcmd_fixture_init(void)
{
    return 0;
}
