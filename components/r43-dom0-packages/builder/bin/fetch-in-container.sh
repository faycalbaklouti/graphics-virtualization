#!/bin/bash
# Runs inside the build image as container root, with network.
# Verifies the component tag and fetches + verifies its sources with
# qubes-builderv2's own scripts (mounted read-only at /plugins).
# Mounts: /builder/src/COMP (lane clone, rw), /distfiles (rw), /lane-bin, /plugins (ro).
set -euo pipefail
comp=$1 tag=$2 maintainer=$3
src=/builder/src/$comp
S=/plugins/fetch/scripts

echo "== tag verification ($tag)"
python3 /lane-bin/verify-tag.py "$src" "$tag" /plugins/fetch/keys "$maintainer"

# get-and-verify-source.py updates submodules after verifying the component.
if [ -f "$src/.gitmodules" ]; then
  echo "== submodules"
  git -C "$src" submodule init
  git -C "$src" submodule sync
  git -C "$src" submodule update --recursive
  git -C "$src" submodule status --recursive
fi

python3 /lane-bin/qb-sources.py "$src" > /tmp/sources.json
cat /tmp/sources.json
n=$(python3 -c 'import json;print(len(json.load(open("/tmp/sources.json"))["files"]))')
mkdir -p /work
for i in $(seq 0 $((n-1))); do
  # one source entry as shell variables
  eval "$(python3 - "$i" <<'PY'
import json, shlex, sys, os
f = json.load(open("/tmp/sources.json"))["files"][int(sys.argv[1])]
def out(k, v): print(f"{k}={shlex.quote(str(v))}")
out("URL", f.get("url", "")); out("SIG", f.get("signature", ""))
out("UNCOMPRESS", "1" if f.get("uncompress") else "")
out("SHA256", f.get("sha256", "")); out("SHA512", f.get("sha512", ""))
out("GITURL", f.get("git-url", "")); out("GITTAG", f.get("tag", ""))
out("GITCOMMIT", f.get("commit-id", ""))
out("GITBASE", f.get("git-basename", os.path.basename(f.get("git-url", "")).partition(".git")[0]))
out("PUBKEYS", " ".join(f.get("pubkeys", [])))
PY
)"
  if [ -n "$URL" ]; then
    # builderv2 FetchPlugin.download_file(): download-file in the executor,
    # verify-file with the component's pubkeys or checksum file.
    fn=$(basename "$URL"); final=$fn
    [ -n "$UNCOMPRESS" ] && final=${fn%.*}
    echo "== download $URL -> $final"
    dl=(--output-dir /work/dl --file-name "$fn" --file-url "$URL")
    [ -n "$SIG" ] && dl+=(--signature-url "$SIG")
    [ -n "$UNCOMPRESS" ] && dl+=(--uncompress)
    "$S/download-file" "${dl[@]}"
    vf=(--output-dir /work/ok --untrusted-file "/work/dl/untrusted_$final")
    if [ -n "$SHA256" ]; then vf+=(--checksum-cmd sha256sum --checksum-file "$src/$SHA256")
    elif [ -n "$SHA512" ]; then vf+=(--checksum-cmd sha512sum --checksum-file "$src/$SHA512")
    elif [ -n "$SIG" ]; then vf+=(--untrusted-signature-file "/work/dl/untrusted_$(basename "$SIG")")
    else echo "no verification method for $final" >&2; exit 1; fi
    for k in $PUBKEYS; do vf+=(--pubkey-file "$src/$k"); done
    echo "+ verify-file ${vf[*]}"
    "$S/verify-file" "${vf[@]}"
    echo "VERIFIED $final"
    cp /work/ok/"$final" /distfiles/
    [ -n "$SIG" ] && cp /work/ok/"$(basename "$SIG")" /distfiles/
  elif [ -n "$GITURL" ]; then
    # builderv2 FetchPlugin.download_git_archive(): shallow clone, tag verified
    # against the listed pubkeys (--trust-all-keys), archive with create-archive.
    repo_bn=$(basename "$GITURL"); repo_bn=${repo_bn%%.git*}
    if [ -n "$GITTAG" ]; then ref=(--git-branch "$GITTAG"); else ref=(--git-commit "$GITCOMMIT"); fi
    if [ -n "$UNCOMPRESS" ]; then archive=$GITBASE.tar; else archive=$GITBASE.tar.gz; fi
    mkdir -p /work/keys-$i
    for k in $PUBKEYS; do cp "$src/$k" /work/keys-$i/; done
    echo "== git source $GITURL ${ref[*]} -> $archive"
    "$S/get-and-verify-source.py" --shallow-clone --trust-all-keys "$GITURL" "/work/$repo_bn" \
      "/work/keyring-$i" "/work/keys-$i" "${ref[@]}"
    "$S/create-archive" --no-gitignore "/work/$repo_bn" "$archive" "$GITBASE/"
    echo "VERIFIED $archive (signed tag ${GITTAG:-$GITCOMMIT}, commit $(git -C "/work/$repo_bn" rev-parse HEAD))"
    cp "/work/$repo_bn/$archive" /distfiles/
  fi
done

# builderv2 modules: archive each submodule at its pinned commit.
for m in $(python3 -c 'import json;print(" ".join(json.load(open("/tmp/sources.json"))["modules"]))'); do
  h=$(git -C "$src/$m" rev-parse HEAD)
  a="$m-${h:0:16}.tar.gz"
  echo "== module $m $h -> $a"
  "$S/create-archive" "$src/$m" "$a" "$m/"
  mv "$src/$m/$a" /distfiles/
  printf '%s %s %s\n' "$m" "$h" "$a" >> /distfiles/modules.txt
done
# A component whose .qubesbuilder lists no files or modules (core-admin) has
# no external sources: record that instead of hashing an empty glob.
cd /distfiles
shopt -s nullglob
files=()
for f in *; do [ "$f" = SHA256SUMS.lane ] || files+=("$f"); done
if [ ${#files[@]} -eq 0 ]; then
  echo "# no external sources (.qubesbuilder lists no files or modules)" > /tmp/SHA256SUMS.lane
else
  sha256sum -- "${files[@]}" > /tmp/SHA256SUMS.lane
fi
mv /tmp/SHA256SUMS.lane /distfiles/ && cat /distfiles/SHA256SUMS.lane
