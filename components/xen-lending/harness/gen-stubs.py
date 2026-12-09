#!/usr/bin/env python3
"""Stubs for every symbol the hypervisor objects use but the harness does not
provide.  Functions trap (the harness reports the name and exits); data is
zero-filled storage.  Usage: gen-stubs.py <out-dir> <provided.o>... -- <xen.o>..."""
import re, subprocess, sys

out = sys.argv[1]
sep = sys.argv.index("--")
provided, xen = sys.argv[2:sep], sys.argv[sep + 1:]
LIBC = {"memcpy", "memmove", "memset", "memcmp"}    # from mem.c

def nm(args, objs):
    r = subprocess.run(["nm"] + args + objs, capture_output=True, text=True, check=True)
    return {l.split()[-1] for l in r.stdout.splitlines() if l.strip() and not l.endswith(":")}

defined = nm(["--defined-only", "-g"], provided + xen)
undef = nm(["-u"], xen) - defined - LIBC
calls = set()
for o in xen:
    r = subprocess.run(["readelf", "-rW", o], capture_output=True, text=True, check=True)
    for l in r.stdout.splitlines():
        m = re.match(r"\s*[0-9a-f]+\s+[0-9a-f]+\s+(R_X86_64_\w+)\s+[0-9a-f]+\s+(\S+)", l)
        if m and m.group(1) == "R_X86_64_PLT32":
            calls.add(m.group(2).split("@")[0])
funcs = sorted(undef & calls)
data = sorted(undef - calls)
lines = ["/* Generated: calls into the hypervisor the harness does not provide. */"]
for i, s in enumerate(funcs):
    lines += ["    .text", "    .globl " + s, "    .type " + s + ", @function", s + ":",
              "    leaq .Lname%d(%%rip), %%rdi" % i, "    andq $-16, %rsp",
              "    call harness_unexpected_call", "    ud2", "    .section .rodata",
              ".Lname%d:" % i, '    .asciz "' + s + '"']
lines.append('    .section .note.GNU-stack,"",@progbits')
with open(out + "/stubs.S", "w") as f:
    f.write("\n".join(lines) + "\n")
with open(out + "/stubdata.c", "w") as f:
    f.write("/* Generated: hypervisor data the harness does not provide (zeroed). */\n")
    for s in data:
        f.write("char " + s + "[65536] __attribute__((aligned(4096)));\n")
print("# stubs: %d functions trap, %d data symbols zeroed" % (len(funcs), len(data)))
