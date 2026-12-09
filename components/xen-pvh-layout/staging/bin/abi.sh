#!/bin/bash
# libxenlight and the other installed libraries, unpatched staging
# ($ART/base) against the series ($ART/dist): exported symbols, SONAME,
# installed headers, and libabigail's abidiff of libxenlight with its public
# headers.  $ART defaults to art.
set -u
A=/srv/qubes-lab/runs/lending.QfgOPc8i/libxl/${ART:-art}
T=$(mktemp -d)
st=0
for so in $(cd "$A/dist/usr/lib64" && ls *.so.*.* | sort); do
    for t in base dist; do
        nm -D --defined-only "$A/$t/usr/lib64/$so" | awk '{print $NF}' | sort > "$T/$t.txt"
    done
    n=$(wc -l < "$T/dist.txt")
    if cmp -s "$T/base.txt" "$T/dist.txt"; then
        echo "SYMBOLS SAME  $so ($n defined dynamic symbols)"
    else
        echo "SYMBOLS DIFF  $so"; diff "$T/base.txt" "$T/dist.txt"; st=1
    fi
done
rm -rf "$T"
for t in base dist; do
    echo "SONAME $t: $(readelf -d $A/$t/usr/lib64/libxenlight.so.4.23.0 | grep SONAME)"
done
echo "== installed headers that differ"
diff -rq "$A/base/usr/include" "$A/dist/usr/include"
echo "== libxl.h"
diff -u "$A/base/usr/include/libxl.h" "$A/dist/usr/include/libxl.h"
echo "== _libxl_types.h"
diff -u "$A/base/usr/include/_libxl_types.h" "$A/dist/usr/include/_libxl_types.h"
echo "== abidiff libxenlight (public headers only)"
abidiff --headers-dir1 "$A/base/usr/include" --headers-dir2 "$A/dist/usr/include" \
    "$A/base/usr/lib64/libxenlight.so.4.23.0" "$A/dist/usr/lib64/libxenlight.so.4.23.0"
echo "abidiff exit=$? (bit 2 = ABI change, bit 3 = incompatible change)"
exit $st
