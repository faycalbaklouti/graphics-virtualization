#!/bin/bash
# Round 3 against round 2: the warning list of each build (evidence/ against
# evidence/round3/), and the exported symbols and SONAME of every installed
# library of the series (art-round2/dist, from 57daac5e38, against art/dist,
# from lending).  xen-r2 is the round-2 series built again in round 3.
set -u
L=/srv/qubes-lab/runs/lending.QfgOPc8i/libxl
E2=$L/evidence
E3=$L/evidence/round3
A2=$L/art-round2/dist/usr/lib64
A3=$L/art/dist/usr/lib64
st=0
for p in base:base s1:s1 s2:s2 r1:r1 dist:dist dist:r2; do
    a=${p%%:*} b=${p#*:}
    if diff -u "$E2/warnings-$a.txt" "$E3/warnings-$b.txt"; then
        echo "WARNINGS SAME  round 2 $a, round 3 $b ($(wc -l < "$E3/warnings-$b.txt") lines)"
    else
        st=1
    fi
done
T=$(mktemp -d -p "$L/tmp")
libs=$(cd "$A2" && ls *.so.*.* | sort)
[ "$libs" = "$(cd "$A3" && ls *.so.*.* | sort)" ] || { echo "LIBRARY LISTS DIFFER"; st=1; }
for so in $libs; do
    for r in 2 3; do
        eval "a=\$A$r"
        nm -D --defined-only "$a/$so" | awk '{print $NF}' | sort > "$T/$r.txt"
        readelf -d "$a/$so" | grep SONAME >> "$T/soname-$r.txt"
    done
    n=$(wc -l < "$T/3.txt")
    if cmp -s "$T/2.txt" "$T/3.txt"; then
        echo "SYMBOLS SAME  $so ($n defined dynamic symbols)"
    else
        echo "SYMBOLS DIFF  $so"; diff "$T/2.txt" "$T/3.txt"; st=1
    fi
done
if cmp -s "$T/soname-2.txt" "$T/soname-3.txt"; then
    echo "SONAMES SAME  $(grep -c . "$T/soname-3.txt") libraries"
else
    echo "SONAMES DIFF"; diff "$T/soname-2.txt" "$T/soname-3.txt"; st=1
fi
rm -rf "$T"
echo "compare-round2 status=$st"
exit $st
