#!/bin/bash
# Build the lending harness against real hypervisor objects and run it.
#   build.sh <build-dir> <objects-dir|-> <label> [--pre]
# The objects come from <objects-dir> (flat) or, with -, from <build-dir>.
# env.c is compiled with <build-dir>'s flags, so with that tree's headers.
set -euo pipefail
L=/srv/qubes-lab/runs/lending.QfgOPc8i/xen
H=$L/work/tests/harness
B=$1; OBJ=$2; LABEL=$3; MODE=${4:-}
O=$H/out-$LABEL; rm -rf "$O"; mkdir -p "$O"
cmd=$(sed -n 's/^cmd_arch\/x86\/mm\/mem_lending.o := //p' "$B/arch/x86/mm/.mem_lending.o.cmd")
src=$(printf '%s\n' "$cmd" | sed -n 's/.* -c \([^ ]*mem_lending\.c\) -o .*/\1/p')
flags=$(printf '%s\n' "$cmd" | sed -e 's/ -MMD -MP -MF [^ ]*//' \
        -e 's/ -c [^ ]* -o [^ ]* -MQ [^ ]*$//' -e "s/'-D__OBJECT_LABEL__=[^']*'//")
echo "# tree: $(dirname "$src" | sed 's,/xen/arch/x86/mm$,,') ($(git -C "$(dirname "$src")" rev-parse --short=12 HEAD), $(git -C "$(dirname "$src")" status --porcelain -uno | wc -l) changed files)"
(cd "$B" && eval "$flags -I$H -I$(dirname "$src") -c $H/env.c -o $O/env.o")
gcc -c "$H/thunks.S" -o "$O/thunks.o"
gcc -std=c11 -Wall -Wextra -Werror -O1 -g -fsanitize=undefined \
    -fno-sanitize-recover=all -c "$H/main.c" -o "$O/main.o"
obj() { if [ "$OBJ" = - ]; then echo "$B/$1"; else echo "$OBJ/$(basename "$1")"; fi; }
XS="arch/x86/mm/p2m-pt.o arch/x86/mm/p2m-ept.o arch/x86/mm/p2m.o arch/x86/mm/hap/hap.o arch/x86/mm/mem_lending.o common/ioreq.o common/memory.o"
objcopy --globalize-symbol=p2m_type_to_flags --globalize-symbol=p2m_pt_audit_p2m \
    "$(obj arch/x86/mm/p2m-pt.o)" "$O/p2m-pt.o"
objcopy --globalize-symbol=ept_p2m_type_to_flags "$(obj arch/x86/mm/p2m-ept.o)" "$O/p2m-ept.o"
for f in arch/x86/mm/p2m.o arch/x86/mm/hap/hap.o common/ioreq.o common/memory.o; do
    cp "$(obj $f)" "$O/"
done
objcopy --globalize-symbol=lend_lock "$(obj arch/x86/mm/mem_lending.o)" "$O/mem_lending.o"
echo "# harness: $(cd $H && cat build.sh env.c main.c harness.h mem.c thunks.S gen-stubs.py vm/*.c vm/*.h vm/*.S | sha256sum | cut -c1-16) (sha256 of its sources)"
echo "# objects ($LABEL):"
for f in $XS; do
    echo "#   $(basename $f) sha256 $(sha256sum "$(obj $f)" | cut -c1-16)"
done
gcc -O1 -fno-builtin -fno-tree-loop-distribute-patterns -c "$H/mem.c" -o "$O/mem.o"
XO=""; for f in $XS; do XO="$XO $O/$(basename $f)"; done
python3 "$H/gen-stubs.py" "$O" "$O/env.o" "$O/thunks.o" -- $XO
gcc -c "$O/stubs.S" -o "$O/stubs.o"
gcc -c -fno-common "$O/stubdata.c" -o "$O/stubdata.o"
gcc -no-pie -fsanitize=undefined -o "$O/lendtest" "$O/main.o" "$O/env.o" \
    "$O/thunks.o" "$O/mem.o" "$O/stubs.o" "$O/stubdata.o" $XO -Wl,-z,noexecstack
LEND_TTF_SIZE=$(nm -S "$O/lendtest" | awk '$4 == "p2m_type_to_flags" { print $2 }')
export LEND_TTF_SIZE
echo "\$ lendtest"
rc=0
"$O/lendtest" || rc=$?

# The same groups, each in its own KVM guest (vm/kvmrun.c).
VMFLAGS="-std=gnu11 -ffreestanding -fno-pic -fno-pie -mno-red-zone -mgeneral-regs-only -fno-stack-protector -O1 -g -Wall -Wextra -Werror -DHARNESS_VM -I$H"
(cd "$B" && eval "$flags -DHARNESS_VM -I$H -I$(dirname "$src") -c $H/env.c -o $O/env-vm.o")
gcc $VMFLAGS -c "$H/main.c" -o "$O/main-vm.o"
gcc $VMFLAGS -c "$H/vm/vmlib.c" -o "$O/vmlib.o"
gcc -c "$H/vm/crt0.S" -o "$O/crt0.o"
gcc -O1 -fno-builtin -fno-tree-loop-distribute-patterns -mno-red-zone -c "$H/mem.c" -o "$O/mem-vm.o"
gcc -nostdlib -static -no-pie -Wl,-e,_start -o "$O/lendtest.vm" "$O/crt0.o" \
    "$O/main-vm.o" "$O/env-vm.o" "$O/vmlib.o" "$O/thunks.o" "$O/mem-vm.o" \
    "$O/stubs.o" "$O/stubdata.o" $XO -lgcc -Wl,-z,noexecstack
gcc -std=c11 -Wall -Wextra -Werror -O2 -o "$O/kvmrun" "$H/vm/kvmrun.c"
echo "\$ kvmrun lendtest.vm"
vmrc=0
"$O/kvmrun" "$O/lendtest.vm" "$(nm -S "$O/lendtest.vm" | awk '$4 == "p2m_type_to_flags" { print $2 }')" || vmrc=$?
[ $rc = 0 ] && [ $vmrc = 0 ]
