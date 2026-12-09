#!/bin/bash
# Build vk-nonce-present with -Wall -Wextra -Werror, plus an ASan/UBSan build, and check the
# --expect CPU oracle against the separately written nonce_oracle.py. Runs in
# localhost/lending-guest-clientbuild:f44 (Fedora 44) without network: /src read only, /build scratch.
set -euo pipefail
expect_rc() {
    local want=$1 rc=0
    shift
    printf '$ %s\n' "$*" >&2
    "$@" || rc=$?
    echo "exit status $rc (expected $want)" >&2
    [ "$rc" -eq "$want" ]
}
same() { [ "$(sha256sum < "$1" | cut -c1-64)" = "$(sha256sum < "$2" | cut -c1-64)" ]; }

echo "== toolchain"
gcc --version | head -n 1
glslangValidator --version | head -n 1
rpm -q vulkan-headers vulkan-loader-devel libxcb-devel glslang

rm -rf /build/release /build/asan /build/werror-control /build/shim /build/proof
for d in release asan werror-control; do
    mkdir -p "/build/$d"
    cp /src/vk-nonce-present.c /src/nonce_image.h /src/nonce.vert /src/nonce.frag /src/Makefile "/build/$d/"
done

echo "== release build: -std=c11 -Wall -Wextra -Werror -O2 -g"
expect_rc 0 make -C /build/release
echo "== ASan/UBSan build"
expect_rc 0 make -C /build/asan CFLAGS="-O1 -g -fno-omit-frame-pointer -fsanitize=address,undefined -fno-sanitize-recover=all" \
    LDFLAGS="-fsanitize=address,undefined"
echo "== negative control: one unused variable added to a copy must fail the -Werror build"
sed -i 's|^int main(int argc, char \*\*argv)$|static int werror_probe;\n&|' /build/werror-control/vk-nonce-present.c
grep -c werror_probe /build/werror-control/vk-nonce-present.c
expect_rc 2 make -C /build/werror-control
echo "== TEST DOUBLE for present-checks.sh lavapipe, never shipped: radv-identity-shim.so"
mkdir -p /build/shim
expect_rc 0 cc -std=c11 -Wall -Wextra -Werror -O2 -fPIC -shared -o /build/shim/radv-identity-shim.so \
    /src/tests/radv-identity-shim.c

cd /build/release
echo "== binary"
readelf -n vk-nonce-present | grep 'Build ID'
sha256sum vk-nonce-present

echo "== --expect images for five nonces, including both ends of the range"
nonces="0 1 2 3141592653 4294967295"
for n in $nonces; do
    expect_rc 0 ./vk-nonce-present --expect "$n" > "expect-$n.ppm"
done
sha256sum expect-*.ppm
echo "header: $(head -c 15 expect-1.ppm | od -An -c | tr -s ' ')"
for n in $nonces; do [ "$(stat -c %s "expect-$n.ppm")" -eq $((15 + 256 * 128 * 3)) ]; done
echo "ok: every file is the 15-byte P6 header plus 98304 bytes of 256x128 RGB"
distinct=$(sha256sum expect-*.ppm | cut -c1-64 | sort -u | wc -l)
echo "distinct checksums: $distinct of 5"
[ "$distinct" -eq 5 ]

echo "== same nonce again gives the same bytes (release and ASan/UBSan builds)"
./vk-nonce-present --expect 3141592653 > again.ppm
same again.ppm expect-3141592653.ppm && echo "ok: release build, second run identical"
/build/asan/vk-nonce-present --expect 3141592653 > asan.ppm
same asan.ppm expect-3141592653.ppm && echo "ok: ASan/UBSan build identical, no sanitizer report"

echo "== the separately written Python oracle produces the same bytes"
for n in $nonces; do
    python3 /src/nonce_oracle.py expect "$n" > "oracle-$n.ppm"
    same "oracle-$n.ppm" "expect-$n.ppm"
    echo "ok: nonce $n: nonce_oracle.py == vk-nonce-present --expect"
done

echo "== pixel comparison: the right nonce matches, a wrong nonce and one changed byte are rejected"
expect_rc 0 python3 /src/nonce_oracle.py compare 3141592653 expect-3141592653.ppm
expect_rc 1 python3 /src/nonce_oracle.py compare 3141592654 expect-3141592653.ppm
expect_rc 1 python3 /src/nonce_oracle.py compare 1 expect-2.ppm
python3 - <<'EOF'
data = bytearray(open("expect-1.ppm", "rb").read())
data[15 + (77 * 256 + 200) * 3 + 1] ^= 0x01   # green byte of pixel (200, 77)
open("expect-1-one-byte-off.ppm", "wb").write(data)
EOF
expect_rc 1 python3 /src/nonce_oracle.py compare 1 expect-1-one-byte-off.ppm

echo "== usage errors"
expect_rc 2 ./vk-nonce-present --expect 4294967296
expect_rc 2 ./vk-nonce-present --expect -1
expect_rc 2 ./vk-nonce-present --expect 12abc
expect_rc 2 ./vk-nonce-present --expect ''
expect_rc 2 ./vk-nonce-present
expect_rc 2 ./vk-nonce-present 5 x

echo "== sentinel: no nonce's image equals the sentinel image (CPU proof with nonce_image.h)"
mkdir -p /build/proof
expect_rc 0 cc -std=c11 -Wall -Wextra -Werror -O2 -o /build/proof/sentinel-proof /src/tests/sentinel-proof.c
expect_rc 0 /build/proof/sentinel-proof 0 1 2 7 3141592653 4294967295
echo "BUILD_AND_EXPECT_PASS"
