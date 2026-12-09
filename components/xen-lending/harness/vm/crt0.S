/*
 * Entry of the harness in a KVM guest (kvmrun.c): 64-bit, ring 0, rdi = the
 * group to run, rsi = an argument.  Also the exception entry points.
 */
    .section .text.entry, "ax"
    .globl _start
_start:
    lea  boot_stack_top(%rip), %rsp
    call vm_start
1:  hlt
    jmp  1b

    .text
    .globl vm_exc_stubs
    .balign 16
vm_exc_stubs:
    .irp v, 0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
    .balign 16
    .if (\v == 8) || (\v == 10) || (\v == 11) || (\v == 12) || (\v == 13) || (\v == 14) || (\v == 17) || (\v == 21) || (\v == 29) || (\v == 30)
    .else
    pushq $0                        /* no error code from the CPU */
    .endif
    pushq $\v
    jmp  vm_exc_common
    .endr

vm_exc_common:
    mov  %rsp, %rdi                 /* vector, error code, rip, cs, rflags, ... */
    and  $-16, %rsp
    call vm_exception
1:  hlt
    jmp  1b

    .bss
    .balign 16
boot_stack:
    .skip 16384
boot_stack_top:

    .section .note.GNU-stack,"",@progbits
