#!/bin/sh
# Regenerate the golang bindings from the series' libxl_types.idl into a
# scratch directory, as tools/golang/xenlight/Makefile does, and compare them
# with the committed *.gen.go files.
set -eu
L=/srv/qubes-lab/runs/lending.QfgOPc8i/libxl
X=$L/xen/tools
G=$L/tmp/golang-check
rm -rf "$G"
mkdir -p "$G"
cd "$X/golang/xenlight"
LIBXL_SRC_DIR=$X/libs/light python3 gengotypes.py "$X/libs/light/libxl_types.idl" \
    "$G/types.gen.go" "$G/helpers.gen.go"
for f in types.gen.go helpers.gen.go; do
    cmp "$G/$f" "$X/golang/xenlight/$f"
    echo "$f: regenerated file equals the committed one"
done
rm -rf "$G"
