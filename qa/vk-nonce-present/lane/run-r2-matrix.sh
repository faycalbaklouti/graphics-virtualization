#!/bin/bash
# Round-2 matrix: builds the client of round 1, round 2 and every client mutant, runs the named
# tests of r2-checks.sh on each, and the F6 release-order test on each edit-spec.py. Each run's
# command line, output and exit status go to evidence/r2/ through logged.sh; evidence/r2/matrix.txt
# compares every verdict with the expected one: round 1 and each mutant must fail their tests,
# round 2 must pass them.
set -uo pipefail
L=/srv/qubes-lab/runs/lending.QfgOPc8i/guest
R=$L/work/r2
E=$L/evidence/r2
TESTS=$L/client/src/tests
ALL="f1-refuse-adjacent f1-stale-window f2-repeat-nonce f2-presented-before-window f4-validation-layer f5-expose-wait-burst f5-expose-wait-stream"
cd "$L"
rc=0
: > "$E/matrix.txt"
: > "$E/binaries.txt"

build() {
    mkdir -p "$R/build/$1"
    work/logged.sh "$E/build-$1.txt" podman run --rm --name "lending-guest-r2-build-$1" --network=none --cpus 2 --memory 2g \
        -v "$R/trees/$1/src:/src:ro" -v "$TESTS:/tests:ro" -v "$R/build/$1:/build" \
        localhost/lending-guest-clientbuild:f44 bash /tests/r2-build.sh client > /dev/null || rc=1
}
# checks TREE BUILD MODE TEST...; the exit status is not checked here: matrix.txt compares verdicts.
checks() {
    local tree=$1 build=$2 mode=$3 dev=
    shift 3
    if [ "$mode" = gpu ]; then dev="--device /dev/dri/renderD128 --group-add keep-groups"; fi
    mkdir -p "$R/out/$tree-$mode"
    work/logged.sh "$E/checks-$tree-$mode.txt" podman run --rm --name "lending-guest-r2-checks-$tree-$mode" --network=none \
        --cpus 4 --memory 8g $dev -v "$R/trees/$tree/src:/src:ro" -v "$R/build/$build:/build:ro" -v "$R/build/doubles:/doubles:ro" \
        -v "$TESTS:/tests:ro" -v "$R/out/$tree-$mode:/out" localhost/lending-guest-clienttest:f44-validation \
        bash /tests/r2-checks.sh "$mode" "$@" > /dev/null
}
release_order() {
    work/logged.sh "$E/release-order-$1.txt" podman run --rm --name "lending-guest-r2-release-$1" --network=none --cpus 2 --memory 4g \
        -v "$L/work/mesa/rpmbuild:/rpmbuild:ro" -v "$L/mesa/verify:/verify:ro" -v "$2:/edit:ro" \
        localhost/lending-guest-mesabuild:f44 bash /verify/release-order.sh /edit/edit-spec.py > /dev/null
}
verdict() {
    local file=$1 name=$2 want=$3 got r
    got=$(sed -n "s/^TEST $name \(PASS\|FAIL\)\$/\1/p; s/^\(RELEASE_ORDER\)_\(PASS\|FAIL\)\$/\2/p" "$E/$file" | head -n 1)
    if [ "$got" = "$want" ]; then r=as-expected; else r=UNEXPECTED; rc=1; fi
    printf '%-44s %-28s expected %s, got %s: %s\n' "$file" "$name" "$want" "${got:-none}" "$r" | tee -a "$E/matrix.txt"
}

mkdir -p "$R/build/doubles"
work/logged.sh "$E/build-doubles.txt" podman run --rm --name lending-guest-r2-build-doubles --network=none --cpus 2 --memory 2g \
    -v "$TESTS:/tests:ro" -v "$R/build:/build" localhost/lending-guest-clientbuild:f44 bash /tests/r2-build.sh doubles > /dev/null || rc=1
for t in r1 r2 M1a-no-refusal M1b-no-sentinel M4-one-render-semaphore M5-event-count-timer; do build "$t"; done

# A mutant is a test only if its binary differs from round 2's; round 1's must differ too.
r2sum=$(sha256sum < "$R/build/r2/release/vk-nonce-present" | cut -c1-64)
for t in r1 r2 M1a-no-refusal M1b-no-sentinel M4-one-render-semaphore M5-event-count-timer; do
    s=$(sha256sum < "$R/build/$t/release/vk-nonce-present" | cut -c1-64) || s=
    if [ -z "$s" ]; then d="NO BINARY"; rc=1; elif [ "$t" = r2 ] || [ "$s" != "$r2sum" ]; then d=ok; else d="SAME AS r2"; rc=1; fi
    echo "$s  build/$t/release/vk-nonce-present  $d" | tee -a "$E/binaries.txt"
done

checks r1 r1 lavapipe $ALL
checks r2 r2 lavapipe $ALL
checks M1a-no-refusal M1a-no-refusal lavapipe f1-refuse-adjacent
checks M1b-no-sentinel M1b-no-sentinel lavapipe f1-stale-window
checks M2-trust-printed-nonce r2 lavapipe f2-repeat-nonce
checks M4-one-render-semaphore M4-one-render-semaphore lavapipe f4-validation-layer
checks M5-event-count-timer M5-event-count-timer lavapipe f5-expose-wait-burst f5-expose-wait-stream
checks r1 r1 gpu f4-validation-layer
checks r2 r2 gpu f4-validation-layer
checks M4-one-render-semaphore M4-one-render-semaphore gpu f4-validation-layer
release_order r1 "$R/r1-files"
release_order r2 "$L/mesa/recipe"
release_order M6-hardcoded-release "$R/trees/M6-hardcoded-release"
work/logged.sh "$E/mesa-shipped-evr.txt" podman run --rm --name lending-guest-r2-shipped-evr --network=none --cpus 2 --memory 4g \
    -v "$L/work/mesa/rpmbuild:/rpmbuild:ro" -v "$L/mesa:/mesa:ro" -v "$L/mesa/verify:/verify:ro" -v "$L/mesa/recipe:/recipe:ro" \
    localhost/lending-guest-mesabuild:f44 bash /verify/shipped-evr.sh > /dev/null || rc=1

for t in $ALL; do verdict checks-r1-lavapipe.txt "$t" FAIL; done
for t in $ALL; do verdict checks-r2-lavapipe.txt "$t" PASS; done
verdict checks-M1a-no-refusal-lavapipe.txt f1-refuse-adjacent FAIL
verdict checks-M1b-no-sentinel-lavapipe.txt f1-stale-window FAIL
verdict checks-M2-trust-printed-nonce-lavapipe.txt f2-repeat-nonce FAIL
verdict checks-M4-one-render-semaphore-lavapipe.txt f4-validation-layer FAIL
verdict checks-M5-event-count-timer-lavapipe.txt f5-expose-wait-burst FAIL
verdict checks-M5-event-count-timer-lavapipe.txt f5-expose-wait-stream FAIL
verdict checks-r1-gpu.txt f4-validation-layer FAIL
verdict checks-r2-gpu.txt f4-validation-layer PASS
verdict checks-M4-one-render-semaphore-gpu.txt f4-validation-layer FAIL
verdict release-order-r1.txt release-order FAIL
verdict release-order-r2.txt release-order PASS
verdict release-order-M6-hardcoded-release.txt release-order FAIL
grep -q '^SHIPPED_EVR_UNCHANGED$' "$E/mesa-shipped-evr.txt" || rc=1
echo "R2_MATRIX_DONE rc=$rc" | tee -a "$E/matrix.txt"
exit $rc
