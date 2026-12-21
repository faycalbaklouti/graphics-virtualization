#!/usr/bin/env bash
# Device discovery of the CI frontend: the package's own frontend binary runs
# as its unit's ExecStart for domain 7, in a Fedora 41 container, against a
# TEST DOUBLE of xenstored (tests/fake-xenstored.py) on the XenStore socket.
# Without Xen the frontend fails where it starts to set up the guest, so a
# device counts as set up when its setup thread got that far: "thread
# 'frontend 7 - N' (ID) panicked" on stderr. Needs podman, python3, rpm2cpio, cpio
# and the image registry.fedoraproject.org/fedora:41. Prints one PASS or FAIL
# line per case and FRONTEND_XENSTORE_TESTS pass=N fail=M.
# usage: test-frontend-xenstore.sh RPM
set -uo pipefail
[ $# -eq 1 ] || { echo 'usage: test-frontend-xenstore.sh RPM' >&2; exit 2; }
here=$(dirname "$(realpath "$0")")
rpm=$(realpath "$1")
t=$(mktemp -d /tmp/vgci-frontend-test.XXXXXX)
name=vgci-frontend-test-$$
fake=''
cleanup() {
    podman rm -f "$name" > /dev/null 2>&1
    [ -n "$fake" ] && kill "$fake" 2> /dev/null
    rm -rf "$t"
}
trap cleanup EXIT
mkdir -p "$t/pkg" "$t/xs"
(cd "$t/pkg" && rpm2cpio "$rpm" | cpio -idm --quiet) || { echo "FAIL cannot unpack $rpm"; exit 1; }
unit=$t/pkg/usr/lib/systemd/system/xen-vhost-frontend@.service
cmd=$(sed -n 's/^ExecStart=//p' "$unit" | sed 's/%i/7/g')
[ -n "$cmd" ] || { echo "FAIL no ExecStart in $unit"; exit 1; }
echo "INFO the unit runs, for domain 7: $cmd"
printf '%s\n' '{"backend/virtio/7/0/frontend": "/local/domain/7/device/virtio/0", "backend/virtio/7/0/state": "1",' \
    ' "backend/virtio/7/0/type": "virtio,device16", "/local/domain/7/vm": "/vm/0f3c2a4e-1b2d-4c5e-8f60-718293a4b5c6"}' \
    > "$t/nodes.json"
python3 "$here/fake-xenstored.py" serve "$t/xs/socket" "$t/requests.log" "$t/nodes.json" &
fake=$!
pass=0 fail=0

count() {
    local n
    n=$(grep -c -F -- "$2" "$1" 2> /dev/null)
    echo "${n:-0}"
}
wait_count() {
    local file=$1 text=$2 want=$3 i
    for i in $(seq 1 100); do
        [ "$(count "$file" "$text")" -ge "$want" ] && return 0
        sleep 0.1
    done
    return 1
}
result() {
    if [ "$2" -eq 0 ]; then
        echo "PASS $1"; pass=$((pass + 1))
    else
        echo "FAIL $1"; fail=$((fail + 1))
    fi
}
write() { python3 "$here/fake-xenstored.py" write "$t/xs/socket" "$1" "${2:-}"; }
set_up() { echo "thread 'frontend 7 - $1'"; }

for i in $(seq 1 100); do [ -S "$t/xs/socket" ] && break; sleep 0.1; done
[ -S "$t/xs/socket" ] || { echo "FAIL the xenstored double has no socket"; exit 1; }
# The binary runs as the unit's ExecStart does, at the path the unit names.
podman run -d --name "$name" --pull=never --network=none -v "$t/xs:/run/xenstored" \
    -v "$t/pkg/usr/libexec/qubes-virtgpu-ci:/usr/libexec/qubes-virtgpu-ci:ro" \
    registry.fedoraproject.org/fedora:41 sh -c "exec $cmd" > /dev/null || { echo "FAIL the frontend container did not start"; exit 1; }
log() { podman logs "$name" > "$t/frontend.log" 2>&1; }
wait_watch() {
    local i
    for i in $(seq 1 100); do
        grep -q '^WATCH backend/virtio' "$t/requests.log" 2> /dev/null && return 0
        sleep 0.1
    done
    return 1
}
wait_watch || { log; echo "FAIL the frontend set no watch: $(tail -n 3 "$t/frontend.log" | tr '\n' ' ')"; exit 1; }
echo "INFO the frontend watches $(sed -n 's/^WATCH //p' "$t/requests.log" | head -n 1)"

frontend_waits() {
    local i
    for i in $(seq 1 100); do
        log
        [ "$(count "$t/frontend.log" "$1")" -ge "$2" ] && return 0
        sleep 0.1
    done
    return 1
}
frontend_waits "$(set_up 0)" 1
result "a device written before the frontend started is set up" $?

write backend/virtio/7/1
frontend_waits "$(set_up 1)" 1
result "a device written after the frontend started is set up" $?

write backend/virtio/8/0
write backend/virtio/7/2
frontend_waits "$(set_up 2)" 1 && [ "$(count "$t/requests.log" 'READ backend/virtio/8/0')" -eq 0 ] &&
    [ "$(count "$t/frontend.log" "thread 'frontend 8 - 0'")" -eq 0 ]
result "a device of another domain is left alone" $?

reads=$(count "$t/requests.log" 'READ backend/virtio/7/1')
write backend/virtio/7/1 rewritten
wait_count "$t/requests.log" 'READ backend/virtio/7/1' $((reads + 1)) && write backend/virtio/7/3 &&
    frontend_waits "$(set_up 3)" 1 && [ "$(count "$t/frontend.log" 'Setting up device 1 of domain 7')" -eq 1 ] &&
    [ "$(count "$t/frontend.log" "$(set_up 1)")" -eq 1 ]
result "a device whose directory is written again is set up once" $?

log
echo "INFO first lines of the frontend: $(grep -v '^note:' "$t/frontend.log" | head -n 4 | cut -c1-150 | tr '\n' '|')"
echo "FRONTEND_XENSTORE_TESTS pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
