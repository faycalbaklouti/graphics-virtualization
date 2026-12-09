#!/bin/bash
# sha256 of every file of $ART/dist (ART defaults to art), and the commit,
# builder image, sha256, build ID and SONAME of libxenlight and xl.
set -u
L=/srv/qubes-lab/runs/lending.QfgOPc8i/libxl
A=$L/${ART:-art}
D=$A/dist
(cd "$D" && find . -type f -print0 | sort -z | xargs -0 sha256sum) > "$A/dist-SHA256SUMS.txt"
{
    echo "commit $(git -C "$L/xen" rev-parse lending) $(git -C "$L/xen" log -1 --format=%s lending)"
    echo "builder localhost/lending-libxl-builder $(podman image inspect localhost/lending-libxl-builder --format '{{.Id}}')"
    for f in usr/lib64/libxenlight.so.4.23.0 usr/sbin/xl; do
        echo "$f sha256=$(sha256sum "$D/$f" | cut -d' ' -f1) $(readelf -n "$D/$f" | grep -o 'Build ID: [0-9a-f]*')"
    done
    readelf -d "$D/usr/lib64/libxenlight.so.4.23.0" | grep -o 'Library soname: .*'
    echo "files $(wc -l < "$A/dist-SHA256SUMS.txt")"
} > "$A/dist-BUILD-INFO.txt"
cat "$A/dist-BUILD-INFO.txt"
