#!/bin/bash
# Runs inside the build image as container root, --network=none.
# Renders the component's specs and builds its source RPMs the way
# builderv2's source_rpm plugin does (get-source-info, create-archive when
# .qubesbuilder lists no files, module placeholders, generate-spec), then
# `rpmbuild -bs` as the unprivileged mockbuild user.
# Mounts: /src/COMP (ro lane clone), /distfiles (ro), /out (rw), /lane-bin, /plugins (ro).
set -euo pipefail
comp=$1 dist_tag=$2
P=/plugins
export BACKEND_VMM=xen   # builderv2 "backend-vmm: xen" (example-configs/qubes-os-r4.3.yml)
mkdir -p /builder
cp -a "/src/$comp" "/builder/$comp"
sd=/builder/$comp
python3 /lane-bin/qb-sources.py "$sd" > /tmp/sources.json
mapfile -t specs < <(python3 -c 'import json;print("\n".join(json.load(open("/tmp/sources.json"))["build"]))')
nfiles=$(python3 -c 'import json;print(len(json.load(open("/tmp/sources.json"))["files"]))')
ca=$(python3 -c 'import json;v=json.load(open("/tmp/sources.json"))["create-archive"];print("" if v is None else int(v))')
create_archive=0; [ "$nfiles" = 0 ] && create_archive=1; [ -n "$ca" ] && create_archive=$ca

for spec in "${specs[@]}"; do
  if [ "$create_archive" = 1 ]; then
    src0=$("$P/source_rpm/scripts/query-spec" "$sd" "$sd/$spec" '%{SOURCE0}' fc41 | awk '{print $2}')
    if [ "$src0" != source ]; then
      echo "== create-archive $sd $src0"
      "$P/fetch/scripts/create-archive" "$sd" "$src0"
    fi
  fi
done
# verified sources from the fetch step
for f in /distfiles/*; do
  case "$(basename "$f")" in SHA256SUMS.lane|modules.txt) continue;; esac
  cp -a "$f" "$sd/"
done
if [ -f /distfiles/modules.txt ]; then
  while read -r m h a; do
    for spec in "${specs[@]}"; do sed -i "s/@$m@/$a/g" "$sd/$spec.in"; done
  done < /distfiles/modules.txt
fi
mkdir -p /out/specs
for spec in "${specs[@]}"; do
  "$P/source_rpm/scripts/generate-spec" "$sd" "$sd/$spec.in" "$sd/$spec"
  cp "$sd/$spec" "/out/specs/$(basename "$spec")"
done
git -C "$sd" log -1 --format='source HEAD %H %cI' > /out/source-head.txt
git -C "$sd" describe --tags --always >> /out/source-head.txt
chown -R mockbuild:mockbuild "$sd"
mkdir -p /tmp/srpm && chown mockbuild:mockbuild /tmp/srpm
: > /out/order.txt
for spec in "${specs[@]}"; do
  echo "+ rpmbuild -bs --define '_sourcedir $sd' --define 'dist .$dist_tag' $spec"
  runuser -u mockbuild -- rpmbuild -bs --define "_sourcedir $sd" --define "_srcrpmdir /tmp/srpm" \
    --define "dist .$dist_tag" "$sd/$spec" 2>&1 | tee /tmp/bs.log
  w=$(sed -n 's/^Wrote: //p' /tmp/bs.log)
  [ -n "$w" ] || { echo "no SRPM written for $spec" >&2; exit 1; }
  printf '%s %s\n' "$(basename "$spec")" "$(basename "$w")" >> /out/order.txt
done
cp /tmp/srpm/*.src.rpm /out/
cat /out/order.txt
cd /out && sha256sum -- *.src.rpm
