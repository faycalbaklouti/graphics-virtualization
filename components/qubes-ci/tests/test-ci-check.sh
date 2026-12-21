#!/usr/bin/env bash
# Tests of qubes-virtgpu-ci-check with TEST DOUBLES for xenstore-read and
# setfacl on PATH and a stand-in record directory: every refusal must exit 1
# with its reason, every accepted case 0.
set -uo pipefail

here=$(dirname "$(realpath "$0")")
check_sh=$here/../qubes-virtgpu-ci-check
t=$(mktemp -d /tmp/vgci-check-test.XXXXXX)
trap 'rm -rf "$t"' EXIT
mkdir -p "$t/bin" "$t/rec" "$t/sock/7"
uuid=0f3c2a4e-1b2d-4c5e-8f60-718293a4b5c6
echo "$uuid" > "$t/rec/7"
: > "$t/marker"
: > "$t/gntdev"
cat > "$t/bin/xenstore-read" << EOF
#!/bin/sh
case \$1 in /local/domain/7/vm) echo "/vm/\${FAKE_VM_UUID:-$uuid}" ;; *) exit 1 ;; esac
EOF
cat > "$t/bin/setfacl" << EOF
#!/bin/sh
echo "\$*" >> "$t/setfacl.log"
EOF
chmod +x "$t/bin"/*
pass=0 fail=0

case_() {
    local name=$1 want=$2 pattern=$3
    shift 3
    out=$(env PATH="$t/bin:$PATH" QUBES_VIRTGPU_CI_MARKER="$t/marker" QUBES_VIRTGPU_CI_RECORD_DIR="$t/rec" \
        QUBES_VIRTGPU_CI_SOCKET_DIR="$t/sock" QUBES_VIRTGPU_CI_GNTDEV="$t/gntdev" "$@" 2>&1)
    rc=$?
    if [ "$pattern" = EMPTY ]; then
        [ -z "$out" ]
    else
        printf '%s\n' "$out" | grep -q -- "$pattern"
    fi
    matched=$?
    if [ "$rc" -eq "$want" ] && [ "$matched" -eq 0 ]; then
        echo "PASS $name"; pass=$((pass + 1))
    else
        echo "FAIL $name: exit $rc, output: $out"; fail=$((fail + 1))
    fi
}

case_ "binding accepted" 0 EMPTY sh "$check_sh" binding 7
case_ "server sets the gntdev ACL" 0 EMPTY sh "$check_sh" server 7
if grep -qx -- "-m g:qubes-virtgpu-ci:rw $t/gntdev" "$t/setfacl.log"; then
    echo "PASS setfacl arguments"; pass=$((pass + 1))
else
    echo "FAIL setfacl arguments: $(cat "$t/setfacl.log")"; fail=$((fail + 1))
fi
case_ "other qube's domain refused" 1 'not the qube that qubesd recorded' env FAKE_VM_UUID=11111111-2222-4333-8444-555555555555 sh "$check_sh" binding 7
case_ "unrecorded domain refused" 1 'recorded no GPU instance' sh "$check_sh" server 8
case_ "no CI marker refused" 1 'not a CI test machine' env QUBES_VIRTGPU_CI_MARKER="$t/none" sh "$check_sh" binding 7
for bad in 0 07 -1 7x 32752 123456 ''; do
    case_ "domain ID '$bad' refused" 1 'not a domain ID' sh "$check_sh" binding "$bad"
done
case_ "unknown mode refused" 1 'unknown mode' sh "$check_sh" frobnicate 7
case_ "record without a UUID refused" 1 'holds no UUID' sh -c "echo 'not-a-uuid' > '$t/rec/9'; exec sh '$check_sh' binding 9"
python3 -c "import socket, sys; s = socket.socket(socket.AF_UNIX); s.bind(sys.argv[1])" "$t/sock/7/gpu.sock0"
case_ "socket found" 0 EMPTY sh "$check_sh" wait-socket 7
echo "CI_CHECK_TESTS pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
