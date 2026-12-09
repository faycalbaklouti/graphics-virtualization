#!/bin/bash
# gpg --verify of each published repodata/repomd.xml.asc with only the lab
# public key in a scratch keyring; the signature must be valid and made by
# $FPR. Negative control: a scratch copy of repomd.xml with one byte changed
# must fail the same verification.  mounts: /repos/<name> (ro), /key
set -u
export GNUPGHOME=$(mktemp -d)
gpg --batch --import /key/RPM-GPG-KEY-virtgpu-lab 2>&1
fail=0 n=0
for r in /repos/*; do
  name=$(basename "$r"); n=$((n+1))
  echo "\$ gpg --batch --status-fd 1 --verify $r/repodata/repomd.xml.asc $r/repodata/repomd.xml"
  out=$(LC_ALL=C gpg --batch --status-fd 1 --verify "$r/repodata/repomd.xml.asc" "$r/repodata/repomd.xml" 2>&1); rc=$?
  echo "$out"; echo "# exit status $rc"
  if [ $rc = 0 ] && grep -q "^\[GNUPG:\] VALIDSIG $FPR " <<<"$out"; then echo "PASS $name: valid signature by $FPR"; else echo "FAIL $name"; fail=1; fi
  mkdir -p "/scratch/$name"; cp "$r/repodata/repomd.xml" "$r/repodata/repomd.xml.asc" "/scratch/$name/"
  c=$(dd if="/scratch/$name/repomd.xml" bs=1 skip=100 count=1 status=none); if [ "$c" = X ]; then new=Y; else new=X; fi
  printf %s "$new" | dd of="/scratch/$name/repomd.xml" bs=1 seek=100 count=1 conv=notrunc status=none
  echo "changed bytes: $(cmp -l "$r/repodata/repomd.xml" "/scratch/$name/repomd.xml" | wc -l)"
  echo "\$ gpg --batch --status-fd 1 --verify /scratch/$name/repomd.xml.asc /scratch/$name/repomd.xml"
  out=$(LC_ALL=C gpg --batch --status-fd 1 --verify "/scratch/$name/repomd.xml.asc" "/scratch/$name/repomd.xml" 2>&1); rc=$?
  echo "$out"; echo "# exit status $rc"
  if [ $rc != 0 ] && grep -q "^\[GNUPG:\] BADSIG " <<<"$out"; then echo "PASS $name: one changed byte gives BADSIG"; else echo "FAIL $name negative control"; fail=1; fi
done
if [ "$n" = 2 ] && [ $fail = 0 ]; then echo "RESULT PASS"; else echo "RESULT FAIL"; fi
