#!/bin/bash
# The non-x86 lines of libxl_virtio.c, which an Arm build compiles: the file
# with its x86 blocks disabled, compiled by the x86 compiler with libxl's own
# warning flags (-Werror).  This checks those lines; it is not an Arm build.
# Control: the same compile with an unused static variable must fail.
set -u
L=/srv/qubes-lab/runs/lending.QfgOPc8i/libxl
T=$L/${SRC:-xen}
D=$(mktemp -d)
INC="-include $T/tools/config.h -I$T/tools/include -I$T/tools/libs/light
     -I/usr/include/libnl3 -D__XEN_TOOLS__ -D_LARGEFILE_SOURCE
     -D_LARGEFILE64_SOURCE -DBUILD_ID
     -D__XEN_INTERFACE_VERSION__=__XEN_LATEST_INTERFACE_VERSION__
     -DCONFIG_PCI_SUPP_LEGACY_IRQ"
WARN="-std=gnu99 -fno-strict-aliasing -Wall -Wstrict-prototypes
      -Wno-unused-but-set-variable -Wno-unused-local-typedefs
      -Wmissing-prototypes -Wmissing-declarations -Wshadow
      -Wformat-nonliteral -Wno-format-zero-length -Werror"
sed 's/^#if defined(__i386__) || defined(__x86_64__)$/#if 0 \/* non-x86 *\//' \
    "$T/tools/libs/light/libxl_virtio.c" > "$D/libxl_virtio.c"
echo "x86 blocks disabled: $(grep -c '^#if 0 /\* non-x86 \*/' "$D/libxl_virtio.c")"
st=0
if gcc $WARN $INC -c "$D/libxl_virtio.c" -o "$D/a.o"; then
    echo "NON-X86 LINES COMPILE"
else
    echo "NON-X86 LINES FAIL"; st=1
fi
cp "$D/libxl_virtio.c" "$D/control.c"
echo 'static int selftest_unused;' >> "$D/control.c"
if gcc $WARN $INC -c "$D/control.c" -o "$D/b.o" 2> "$D/control.err"; then
    echo "CONTROL COMPILED: -Werror not in effect"; st=1
else
    echo "CONTROL REJECTED: $(grep -o 'error: .*' "$D/control.err" | head -1)"
fi
rm -rf "$D"
exit $st
