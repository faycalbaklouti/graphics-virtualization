#!/bin/bash
# Round 2: do this lane's published repositories still carry exactly the guest
# lane's current outputs? Run by bin/verify-payload-equality.sh in the pkg
# lane's Fedora 41 builder image (cpio, rpm2cpio, cmp, rpm 4.20) with no
# network. Read-only mounts: /repo and /repo.SHA256SUMS (this lane), /gk and
# /gm (the guest lane's own kernel/ and mesa/ directories, not copies).
#  0. repo/ is byte-identical to the tree round 1 verified (repo.SHA256SUMS).
#  1. The VM-kernel RPM of repo/dom0-fc41-vm, extracted with rpm2cpio and cpio,
#     holds exactly the files of the guest bundle manifest, equal to it by
#     sha256 and to the guest lane's files by cmp.
#  2. The guest lane's 13 Mesa RPMs match guest/mesa/SHA256SUMS, and each signed
#     RPM of repo/vm-fc44 carries its guest original's content: the same header
#     digest, payload digest and decompressed payload. Signing adds a signature
#     header, so the signed files' own sha256 values differ from the manifest by
#     design; 2c removes the signature from scratch copies and compares those.
#  3. Negative controls: scratch copies with one changed byte fail 1 and 2.
set -u
fail=0; ok() { echo "PASS $1"; }; bad() { echo "FAIL $1"; fail=1; }
# flip FILE OFFSET: invert the lowest bit of one byte (OFFSET < 0 counts from the end).
flip() { python3 -c 'import sys; p, o = sys.argv[1], int(sys.argv[2]); b = bytearray(open(p, "rb").read()); b[o] ^= 1; open(p, "wb").write(b)' "$1" "$2"; }
q() { rpm -qp --nosignature --qf '%{SHA256HEADER} %{PAYLOADDIGEST}' "$1" 2>/dev/null; }
# same_content A B: both pass the rpm -K digest checks, and they have the same
# header digest, payload digest and decompressed payload.
same_content() {
  rpm -K --nosignature "$1" > /dev/null 2>&1 && rpm -K --nosignature "$2" > /dev/null 2>&1 \
    && [ -n "$(q "$1")" ] && [ "$(q "$1")" = "$(q "$2")" ] \
    && [ "$(rpm2cpio "$1" | sha256sum)" = "$(rpm2cpio "$2" | sha256sum)" ]
}
man=/gk/$KVER.SHA256SUMS; kd=var/lib/qubes/vm-kernels
echo "== tools"; rpm -q cpio rpm rpm-sign diffutils python3

echo "== 0. repo/ against round 1's repo.SHA256SUMS"
n0=$(wc -l < /repo.SHA256SUMS)
(cd /repo && sha256sum -c --quiet /repo.SHA256SUMS) && [ "$(find /repo -type f | wc -l)" = "$n0" ] \
  && ok "repo/ is byte-identical to the tree round 1 verified: $n0 files, none changed or added" || bad "repo/ differs from round 1"

echo "== 1. VM-kernel RPM, rpm2cpio | cpio, against the guest lane's current bundle manifest"
k=$(ls /repo/dom0-fc41-vm/*.rpm)
sha256sum "$k" "$man"; cat "$man"
rpm -K --nosignature "$k" || bad "rpm -K digests of the VM-kernel RPM"
mkdir /x && (cd /x && rpm2cpio "$k" | cpio -idm --quiet) || bad "rpm2cpio | cpio"
awk '{print $2}' "$man" | sort > /tmp/listed
(cd "/x/$kd" && find . -type f -printf '%P\n' | sort) > /tmp/extracted
diff /tmp/listed /tmp/extracted && ok "the RPM holds exactly the $(wc -l < /tmp/listed) files the manifest names" || bad "file sets differ"
(cd "/x/$kd" && sha256sum -c "$man") && ok "every extracted file matches the manifest sha256" || bad "manifest sha256"
c=0
while read -r f; do if cmp "/x/$kd/$f" "/gk/$f"; then c=$((c + 1)); else bad "cmp $f"; fi; done < /tmp/listed
[ "$c" -gt 0 ] && [ "$c" = "$(wc -l < /tmp/listed)" ] && ok "every extracted file equals the guest lane's file byte for byte (cmp, $c of $c)" || bad "cmp"
o=/x/$kd/$KVER/default-kernelopts-common.txt
echo "packaged kernel options: $(cat "$o")"
echo "xen_privcmd.unrestricted in the packaged options: $(grep -c 'xen_privcmd\.unrestricted' "$o") line(s)"

echo "== 1n. negative control: one changed byte in a scratch copy"
mkdir -p "/m/$kd" && cp -a "/x/$kd/$KVER" "/m/$kd/" && flip "/m/$kd/$KVER/default-kernelopts-common.txt" 0
echo "bytes that differ from the extracted file: $(cmp -l "$o" "/m/$kd/$KVER/default-kernelopts-common.txt" | wc -l)"
(cd "/m/$kd" && sha256sum -c "$man") > /tmp/neg1 2>&1; r1=$?; cat /tmp/neg1
cmp "/m/$kd/$KVER/default-kernelopts-common.txt" "/gk/$KVER/default-kernelopts-common.txt"; r2=$?
[ "$r1" != 0 ] && grep -qxF "$KVER/default-kernelopts-common.txt: FAILED" /tmp/neg1 && [ "$r2" != 0 ] \
  && ok "the scratch copy fails the sha256 comparison (exit $r1) and cmp (exit $r2)" || bad "kernel negative control"

echo "== 2. Mesa: the guest lane's RPMs against guest/mesa/SHA256SUMS"
grep -v -e ' debuginfo/' -e ' srpm/' /gm/SHA256SUMS > /tmp/mesa.sums
nm=$(wc -l < /tmp/mesa.sums)
(cd /gm && sha256sum -c /tmp/mesa.sums) && [ "$nm" = 13 ] && ok "the guest lane's 13 Mesa RPMs match guest/mesa/SHA256SUMS" || bad "guest Mesa manifest ($nm entries)"
awk '{print $2}' /tmp/mesa.sums | sort > /tmp/mesa.names
(cd /repo/vm-fc44 && ls -- *.rpm) | sort > /tmp/repo.names
diff /tmp/mesa.names /tmp/repo.names && ok "repo/vm-fc44 holds exactly those 13 RPM file names" || bad "Mesa file names differ"

echo "== 2b. each signed repository RPM against its guest original"
m=0
while read -r b; do
  if same_content "/repo/vm-fc44/$b" "/gm/$b"; then m=$((m + 1)); echo "same content: $b $(q "/gm/$b")"; else bad "content differs: $b"; fi
done < /tmp/mesa.names
[ "$m" = 13 ] && ok "all 13 signed RPMs carry their guest original's header digest, payload digest and decompressed payload" || bad "Mesa content ($m of 13)"

echo "== 2c. signature removed from scratch copies, sha256 against guest/mesa/SHA256SUMS"
mkdir /d && while read -r b; do cp "/repo/vm-fc44/$b" /d/; done < /tmp/mesa.names
rpmsign --delsign /d/*.rpm > /tmp/delsign.log 2>&1; echo "rpmsign --delsign exit $?"
(cd /d && sha256sum -c /tmp/mesa.sums) > /tmp/d.txt 2>&1; rd=$?; cat /tmp/d.txt
nd=$(grep -c ': OK$' /tmp/d.txt)
[ "$rd" = 0 ] && [ "$nd" = 13 ] && ok "with the signature removed, all 13 scratch copies equal guest/mesa/SHA256SUMS byte for byte" \
  || echo "INFO with the signature removed, $nd of 13 scratch copies equal guest/mesa/SHA256SUMS; 2b is the content comparison"

echo "== 2n. negative controls: one changed byte in scratch copies"
small=$(cd /gm && ls -S -- $(cat /tmp/mesa.names) | tail -1); echo "smallest RPM: $small"
mkdir /n && cp "/gm/$small" /n/ && flip "/n/$small" -1
(cd /n && awk -v n="$small" '$2 == n' /tmp/mesa.sums | sha256sum -c) > /tmp/neg3 2>&1; r3=$?; cat /tmp/neg3
[ "$r3" != 0 ] && grep -qxF "$small: FAILED" /tmp/neg3 && ok "a guest RPM copy with one changed byte fails the manifest comparison (exit $r3)" || bad "Mesa manifest negative control"
cp "/repo/vm-fc44/$small" /tmp/s.rpm && flip /tmp/s.rpm -1
rpm -K --nosignature /tmp/s.rpm; echo "rpm -K --nosignature exit $?"
if same_content /tmp/s.rpm "/gm/$small"; then bad "a signed copy with one changed byte still compares equal"; else ok "a signed RPM copy with one changed byte fails the content comparison of 2b"; fi
[ "$fail" = 0 ] && echo "RESULT PASS" || echo "RESULT FAIL"
