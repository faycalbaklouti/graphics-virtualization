#!/bin/bash
# Control-flow test of the harness with controlled fixtures; needs no KVM, podman or
# network. A fake `ssh` runs the build-host side locally and a fake `podman` plays the
# per-mode runner with chosen exit codes.   Usage: tests/harness-negative.sh
set -euo pipefail
src=$(cd "$(dirname "$0")/.." && pwd)
t=$(mktemp -d "${TMPDIR:-/tmp}/qa-kvm-negative.XXXXXX")
trap 'rm -rf -- "$t"' EXIT
mkdir -p "$t/bin" "$t/base" "$t/repo/qa/kvm" "$t/repo/qa/render" "$t/repo/components/virtgpu-host"
cp -r "$src/run-kvm-smoke.sh" "$src/remote" "$t/repo/qa/kvm/"
cp "$src/../render/render-check.c" "$t/repo/qa/render/"
cp "$src/../../components/virtgpu-host/Containerfile" "$src"/../../components/virtgpu-host/0*.patch \
    "$t/repo/components/virtgpu-host/"
# sysfs fixtures for the native mode: no render node, and one render node bound to i915.
mkdir -p "$t/sysfs-none" "$t/sysfs/renderD128/device" "$t/drivers/i915"
ln -s "$t/drivers/i915" "$t/sysfs/renderD128/device/driver"

cat > "$t/bin/ssh" <<'EOF'
#!/bin/bash
[ "$1" = -- ] && shift
shift
exec bash -c "$1"
EOF
cat > "$t/bin/podman" <<'EOF'
#!/bin/bash
echo "podman $*" >> "$FAKE_PODMAN_LOG"
[ "$1" = run ] || exit 0
args=("$@") work="" mode="" dir=""
for ((i = 0; i < ${#args[@]}; i++)); do
    case "${args[i]}" in
        -v) work=${args[i + 1]%:/work} ;;
        */run-smoke.sh) mode=${args[i + 1]} dir=${args[i + 2]} ;;
    esac
done
[ -n "$mode" ] || exit 0
dir=$work${dir#/work}
status_var=FAKE_RUNNER_STATUS_${mode//-/_}
status=${!status_var:-0}
mkdir -p "$dir"
echo "fixture console for $mode" > "$dir/console.log"
echo "RUNNER mode=$mode status=$status" > "$dir/summary.txt"
exit "$status"
EOF
chmod +x "$t/bin/ssh" "$t/bin/podman"
export PATH="$t/bin:$PATH" SMOKE_HOST=fixturehost SMOKE_BASE="$t/base" FAKE_PODMAN_LOG="$t/podman.log"
export DRM_SYSFS="$t/sysfs-none"
unset SMOKE_WORK MODES RUN_ID CARGO_SEED
smoke=$t/repo/qa/kvm/run-kvm-smoke.sh
evidence=$t/repo/qa/kvm/evidence
failures=0

expect() {
    local what=$1 want=$2 got=0
    shift 2
    "$@" > "$t/last.out" 2>&1 || got=$?
    if [ "$got" -eq "$want" ]; then
        echo "ok   $what (exit $got)"
    else
        echo "FAIL $what: exit $got, expected $want"
        sed 's/^/     | /' "$t/last.out"
        failures=$((failures + 1))
    fi
}

check() {
    local what=$1
    shift
    if "$@"; then
        echo "ok   $what"
    else
        echo "FAIL $what"
        failures=$((failures + 1))
    fi
}

work_of_last() { sed -n 's/^SMOKE_WORK=\([^ ]*\) .*/\1/p' "$t/last.out"; }

expect "fresh invocation with nothing to fetch fails" 1 "$smoke" fetch
w1=$(work_of_last)
expect "second fresh invocation" 1 "$smoke" fetch
w2=$(work_of_last)
check "each invocation gets its own work dir" test -n "$w1" -a -n "$w2" -a "$w1" != "$w2"
check "owner markers (name prefixes) differ" test "$(cat "$w1/.qa-kvm-owner")" != "$(cat "$w2/.qa-kvm-owner")"
check "upload carries render-check.c and the server recipe" \
    test -f "$w1/harness/render/render-check.c" -a -f "$w1/harness/virtgpu-host/Containerfile" \
    -a -f "$w1/harness/virtgpu-host/0001-optional-backend-channel.patch"

export SMOKE_WORK=$w1
mkdir -p "$w1/out/bin"
touch "$w1/out/vmlinuz" "$w1/out/guest-root.cpio.zst"
install -m 0755 /dev/null "$w1/out/bin/crosvm"
install -m 0755 /dev/null "$w1/out/bin/qubes-virtgpu-host"

expect "requested virgl without crosvm-gpu fails the run" 1 \
    env MODES="crossdomain virgl" RUN_ID=t-unbuilt "$smoke" run fetch
check "crossdomain evidence still fetched" \
    grep -q 'RUNNER mode=crossdomain status=0' "$evidence/t-unbuilt/crossdomain/summary.txt"
check "unbuilt virgl recorded and fetched" grep -q 'reason=not-built' "$evidence/t-unbuilt/virgl/summary.txt"

install -m 0755 /dev/null "$w1/out/bin/crosvm-gpu"
expect "failing crossdomain runner fails the run" 1 \
    env MODES="crossdomain virgl" RUN_ID=t-runner FAKE_RUNNER_STATUS_crossdomain=3 "$smoke" run fetch
check "failed mode evidence fetched" grep -q 'status=3' "$evidence/t-runner/crossdomain/summary.txt"
check "later mode still ran and was fetched" grep -q 'RUNNER mode=virgl status=0' "$evidence/t-runner/virgl/summary.txt"

expect "all three modes passing exits 0" 0 env RUN_ID=t-pass "$smoke" run fetch
check "venus evidence fetched" grep -q 'RUNNER mode=venus status=0' "$evidence/t-pass/venus/summary.txt"
expect "reusing a run id is refused" 2 env RUN_ID=t-pass "$smoke" run
expect "parent directory is not a fetchable run" 2 env RUN_ID=.. "$smoke" fetch
expect "current directory is not a fetchable run" 2 env RUN_ID=. "$smoke" fetch
check "existing run evidence left intact" grep -q 'status=0' "$w1/runs/t-pass/crossdomain/summary.txt"

expect "requested native without its inputs fails the run" 1 \
    env MODES=native RUN_ID=t-native-unbuilt "$smoke" run fetch
check "unbuilt native recorded and fetched" \
    grep -q 'reason=not-built' "$evidence/t-native-unbuilt/native/summary.txt"
mkdir -p "$w1/out/native/lib"
touch "$w1/out/guest-native-root.cpio.zst" "$w1/out/native/lib/libvirglrenderer.so.1"
install -m 0755 /dev/null "$w1/out/native/qubes-virtgpu-host"
expect "native without an i915 or amdgpu render node fails the run" 1 \
    env MODES=native RUN_ID=t-native-nogpu "$smoke" run fetch
check "missing GPU recorded and fetched" \
    grep -q 'reason=no-supported-gpu' "$evidence/t-native-nogpu/native/summary.txt"
expect "native with an i915 render node passes" 0 \
    env MODES=native RUN_ID=t-native DRM_SYSFS="$t/sysfs" "$smoke" run fetch
check "native runner got that render node and vendor" grep -q -- \
    '--device /dev/dri/renderD128 -e NATIVE_RENDER_NODE=/dev/dri/renderD128 -e NATIVE_VENDOR=Intel' "$t/podman.log"
check "native evidence fetched" grep -q 'RUNNER mode=native status=0' "$evidence/t-native/native/summary.txt"
expect "native and its stock-Mesa control together pass" 0 \
    env MODES="native native-control" RUN_ID=t-native-both DRM_SYSFS="$t/sysfs" "$smoke" run fetch
check "control evidence fetched" \
    grep -q 'RUNNER mode=native-control status=0' "$evidence/t-native-both/native-control/summary.txt"

mkdir -p "$t/base/foreign/out"
touch "$t/base/foreign/out/sentinel"
expect "driver refuses an unowned SMOKE_WORK" 2 env SMOKE_WORK="$t/base/foreign" "$smoke" teardown
expect "stages.sh refuses an unowned WORK" 2 env WORK="$t/base/foreign" bash "$w1/harness/remote/stages.sh" teardown
check "unowned dir untouched" test -e "$t/base/foreign/out/sentinel"
expect "SMOKE_WORK=/ refused" 2 env SMOKE_WORK=/ "$smoke" teardown
expect "relative SMOKE_WORK refused" 2 env SMOKE_WORK=relative/dir "$smoke" teardown
expect "SMOKE_WORK with .. refused" 2 env SMOKE_WORK="$w1/../foreign" "$smoke" teardown
expect "shell metacharacters in MODES refused" 2 env MODES="crossdomain;touch $t/injected" "$smoke" run
expect "command substitution in RUN_ID refused" 2 env RUN_ID="x\$(touch $t/injected)" "$smoke" run
expect "quote in CARGO_SEED refused" 2 env CARGO_SEED="/tmp/x'; touch $t/injected; '" "$smoke" sources
expect "option-like SMOKE_HOST refused" 2 env SMOKE_HOST=-oProxyCommand=true "$smoke" fetch
check "no injected command ran" test ! -e "$t/injected"

mkdir -p "$w1/target-crosvm/x" "$w1/src/x" "$t/base/sibling"
touch "$t/base/sibling/keep"
expect "teardown of the owned work dir" 0 "$smoke" teardown
check "build trees removed" test ! -e "$w1/target-crosvm" -a ! -e "$w1/src" -a ! -e "$w1/out"
check "run evidence kept" test -s "$w1/runs/t-pass/run-summary.txt"
check "sibling dir untouched" test -e "$t/base/sibling/keep"
check "images selected by this work dir's label only" \
    grep -q "label=qa.kvm.harness=$(cat "$w1/.qa-kvm-owner")" "$t/podman.log"

echo "$failures failure(s)"
[ "$failures" -eq 0 ]
