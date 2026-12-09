#!/bin/bash
# Warning lists of the six builds: each compiler "warning:" and configure
# "WARNING:" message, cut from the start of the message (configure's stderr can
# share a line with its stdout), tree paths normalised.  Then the diff of each
# patched build against unpatched staging.
set -u
E=/srv/qubes-lab/runs/lending.QfgOPc8i/libxl/evidence/round3
for n in base s1 s2 r1 r2 dist; do
    grep -oE 'configure: WARNING: .*|[^ ]+: warning: .*' "$E/build-$n.txt" |
        sed -E 's#/srv/qubes-lab/runs/lending\.QfgOPc8i/libxl/xen(-[a-z0-9]+)?/#TREE/#g' |
        sort > "$E/warnings-$n.txt"
    echo "build-$n: $(wc -l < "$E/warnings-$n.txt") warnings, $(grep -c ': warning: ' "$E/warnings-$n.txt") from the compiler"
done
echo "== unpatched staging:"
cat "$E/warnings-base.txt"
st=0
for n in s1 s2 r1 r2 dist; do
    if diff -u "$E/warnings-base.txt" "$E/warnings-$n.txt"; then
        echo "warnings base vs $n: identical"
    else
        st=1
    fi
done
exit $st
