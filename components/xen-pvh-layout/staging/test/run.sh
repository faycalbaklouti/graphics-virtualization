#!/bin/sh
# Build pvh_virtio_test against one libxl tree and run it.
# Usage: run.sh TREE NAME   (TREE is xen-base, xen-s1, xen-s2, xen-r1, xen-r2
# or xen; output in test/out-NAME)
# Exit status: 0 all checks passed, 1 some checks failed, 2 the build failed
# (see build.log), 3 a sanitizer stopped the run; anything else is a crash.
set -u
W=/srv/qubes-lab/runs/lending.QfgOPc8i/libxl
T="$W/$1"
O="$W/test/out-$2"
L="$T/tools/libs"
rm -rf "$O"
mkdir -p "$O"
INC="-include $T/tools/config.h -I$T/tools/include -I$L/light -I/usr/include/libnl3
     -D__XEN_TOOLS__ -D_LARGEFILE_SOURCE -D_LARGEFILE64_SOURCE -DBUILD_ID
     -D__XEN_INTERFACE_VERSION__=__XEN_LATEST_INTERFACE_VERSION__
     -DCONFIG_PCI_SUPP_LEGACY_IRQ"
SAN="-O1 -g -fno-omit-frame-pointer -fsanitize=address,undefined
     -fno-sanitize-recover=all -fno-lto"
# libxl's own warning flags (from its build log) for its sources.
LIBXL_WARN="-std=gnu99 -fno-strict-aliasing -Wall -Wstrict-prototypes
            -Wno-unused-but-set-variable -Wno-unused-local-typedefs
            -Wmissing-prototypes -Wmissing-declarations -Wshadow
            -Wformat-nonliteral -Wno-format-zero-length -Werror"
WRAP="-Wl,--wrap=xc_domain_getinfo_single,--wrap=xc_domain_set_memory_map
      -Wl,--wrap=xc_dom_guest_os,--wrap=xc_dom_feature_get
      -Wl,--wrap=xs_read,--wrap=xs_write,--wrap=xs_mkdir,--wrap=xs_rm
      -Wl,--wrap=xs_directory,--wrap=xs_set_permissions
      -Wl,--wrap=xs_transaction_start,--wrap=xs_transaction_end
      -Wl,--wrap=xs_get_domain_path
      -Wl,--wrap=xc_cpu_policy_get_size,--wrap=xc_cpu_policy_get_domain
      -Wl,--wrap=xc_physinfo,--wrap=xc_sharing_freed_pages
      -Wl,--wrap=xc_sharing_used_frames
      -Wl,--wrap=xc_interface_open,--wrap=xc_interface_close
      -Wl,--wrap=xs_open,--wrap=xs_close,--wrap=xs_watch
      -Wl,--wrap=xc_domain_create,--wrap=xc_domain_getvnuma
      -Wl,--wrap=xc_hvm_param_get"
# The libxl sources compiled here, with the sanitizers; the rest of libxl
# comes from the tree's libxenlight.a.
SRCS="libxl_x86 libxl_virtio libxl_device libxl_create libxl_domain"
# -Wall -Wextra -Werror for the harness itself.  libxl's headers come in as
# system headers: libxl is not built with -Wextra and libxl_internal.h has
# unused parameters (libxl__get_targetmem_fudge).
HINC="-include $T/tools/config.h -isystem $T/tools/include -isystem $L/light
      -isystem /usr/include/libnl3 -D__XEN_TOOLS__ -D_LARGEFILE_SOURCE
      -D_LARGEFILE64_SOURCE -DBUILD_ID
      -D__XEN_INTERFACE_VERSION__=__XEN_LATEST_INTERFACE_VERSION__
      -DCONFIG_PCI_SUPP_LEGACY_IRQ"

build() {
    for f in $SRCS; do
        # SRCDIR (optional) holds modified copies of these files.
        (cd "$L/light" && gcc $LIBXL_WARN $INC $SAN -c "${SRCDIR:-.}/$f.c" \
            -o "$O/$f.san.o") || return 1
    done
    for f in pvh_virtio_test pvh_virtio_api; do
        gcc -std=gnu99 -Wall -Wextra -Werror $HINC $SAN \
            -c "$W/test/$f.c" -o "$O/$f.o" || return 1
    done
    gcc $SAN -o "$O/pvh_virtio_test" "$O/pvh_virtio_test.o" \
        "$O/pvh_virtio_api.o" $(for f in $SRCS; do echo "$O/$f.san.o"; done) \
        $WRAP -Wl,--start-group \
        "$L/light/libxenlight.a" "$L/guest/libxenguest.a" \
        "$L/ctrl/libxenctrl.a" "$L/devicemodel/libxendevicemodel.a" \
        "$L/foreignmemory/libxenforeignmemory.a" "$L/gnttab/libxengnttab.a" \
        "$L/evtchn/libxenevtchn.a" "$L/call/libxencall.a" \
        "$L/hypfs/libxenhypfs.a" "$L/store/libxenstore.a" \
        "$L/toolcore/libxentoolcore.a" "$L/toollog/libxentoollog.a" \
        -Wl,--end-group -lyajl -luuid -lnl-route-3 -lnl-3 -lrt -lz -lbz2 \
        -llzma -lzstd -lpthread || return 1
}

if ! build > "$O/build.log" 2>&1; then
    echo "build failed, see $O/build.log" >&2
    exit 2
fi
cd "$O" || exit 2
ASAN_OPTIONS=detect_leaks=1:exitcode=3 LSAN_OPTIONS=exitcode=3 \
UBSAN_OPTIONS=print_stacktrace=1:exitcode=3 \
    ./pvh_virtio_test > results.txt 2> libxl-stderr.txt
status=$?
echo "exit=$status" > exit-status.txt
cat exit-status.txt
exit "$status"
