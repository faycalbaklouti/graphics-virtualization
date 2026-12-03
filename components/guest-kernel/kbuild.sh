#!/bin/bash
# Container half of build.sh: expects /work (output root), /recipe (this directory, read-only)
# and pins.env in the environment. The config and build steps follow %prep, %build and %install
# of Qubes' kernel.spec.in at QUBES_KERNEL_COMMIT; README.md lists every difference.
set -euo pipefail
src=/work/src tree=/work/build/linux out=/work/out
qubes=$src/qubes-linux-kernel
echo "cgroup caps: cpu.max=$(cat /sys/fs/cgroup/cpu.max) memory.max=$(cat /sys/fs/cgroup/memory.max)"

if [ "$1" != sources ]; then
    epoch=$(git -C "$src/linux.git" show -s --format=%ct "$LINUX_COMMIT")
    KBUILD_BUILD_TIMESTAMP=$(LC_ALL=C date -u -d "@$epoch")
    export SOURCE_DATE_EPOCH=$epoch KBUILD_BUILD_TIMESTAMP KBUILD_BUILD_USER=lab KBUILD_BUILD_HOST=guest-kernel
    cd "$tree"
fi

case $1 in
sources)
    mkdir -p "$src" "$out" /work/build
    git init -q --bare "$src/linux.git"
    git -C "$src/linux.git" -c pack.threads="$BUILD_CPUS" fetch -q --depth="$LINUX_FETCH_DEPTH" \
        "$LINUX_REPO" "$LINUX_COMMIT"
    [ "$(git -C "$src/linux.git" rev-parse FETCH_HEAD)" = "$LINUX_COMMIT" ]
    # stack.txt must list exactly the commits between the official linux-next tag and the pin.
    diff <(git -C "$src/linux.git" rev-list "$LINUX_BASE..$LINUX_COMMIT" | sort) \
        <(cut -d' ' -f1 /recipe/stack.txt | sort)
    [ "$(git ls-remote "$LINUX_BASE_REPO" "refs/tags/$LINUX_BASE_TAG^{}" | cut -f1)" = "$LINUX_BASE" ]
    git init -q "$qubes"
    git -C "$qubes" fetch -q --depth=1 "$QUBES_KERNEL_REPO" "$QUBES_KERNEL_COMMIT"
    git -C "$qubes" -c advice.detachedHead=false checkout -q --detach FETCH_HEAD
    [ "$(git -C "$qubes" rev-parse HEAD)" = "$QUBES_KERNEL_COMMIT" ]
    rm -rf "$tree"
    git -C "$src/linux.git" archive --prefix=linux/ "$LINUX_COMMIT" | tar -x -C /work/build
    # Use Qubes' binding-generator fix. This does not change the entropy
    # plugin used for compiled kernel code.
    (cd "$tree" && git apply "$qubes/0001-rust-fixup.patch")
    ;;
config)
    krel=$(make -s kernelversion)$(cat localversion* 2>/dev/null || :)$GUEST_SUFFIX
    local=/work/build/local.config
    # kernel.spec.in appends config-rust to config-qubes on Fedora >= 41. Lines that guest.config
    # overrides are dropped first, so that gen-config verifies a single value per symbol.
    cat "$qubes/config-qubes" "$qubes/config-rust" > "$local"
    # This Linux tree has removed DEBUG_WX. Qubes requested it OFF; never
    # erase a positive request or disable the separate STRICT_*_RWX settings.
    if ! git -C "$src/linux.git" grep -qE '^[[:space:]]*(menu)?config DEBUG_WX$' \
            "$LINUX_COMMIT" -- '*Kconfig*'; then
        grep -qx '# CONFIG_DEBUG_WX is not set' "$local"
        sed -i '/^# CONFIG_DEBUG_WX is not set$/d' "$local"
    fi
    sed -n 's/^\(# \)\{0,1\}\(CONFIG_[A-Za-z0-9_]*\)[= ].*/\2/p' /recipe/guest.config |
        while read -r sym; do sed -i -E "/^(# )?${sym}[= ]/d" "$local"; done
    # The spec sets LOCALVERSION, BUILD_SALT and its default no-debuginfo setup_config with
    # scripts/config after gen-config; passing them through gen-config makes its check cover them.
    cat /recipe/guest.config - >> "$local" << EOF
CONFIG_LOCALVERSION="$GUEST_SUFFIX"
CONFIG_BUILD_SALT="$krel"
CONFIG_DEBUG_INFO_NONE=y
# CONFIG_DEBUG_INFO_DWARF_TOOLCHAIN_DEFAULT is not set
EOF
    bash "$qubes/gen-config" "$qubes/config-base" "$local"
    grep -qx 'CONFIG_STRICT_KERNEL_RWX=y' .config
    grep -qx 'CONFIG_STRICT_MODULE_RWX=y' .config
    make -s syncconfig
    [ "$(make -s kernelrelease)" = "$krel" ]
    # gen-config checks the Qubes and guest lines only; record what this tree and toolchain
    # did not keep from the Fedora base config as well.
    grep -v '^##' "$local" > "$local.requested"
    mkdir -p /work/build/requested
    scripts/kconfig/merge_config.sh -m -O /work/build/requested "$qubes/config-base" \
        "$local.requested" > /dev/null
    awk '
        function parse(line) {
            if (match(line, /^CONFIG_[A-Za-z0-9_]+=/)) {
                key = substr(line, 1, RLENGTH - 1); val = substr(line, RLENGTH + 1); return 1
            }
            if (match(line, /^# CONFIG_[A-Za-z0-9_]+ is not set$/)) {
                key = substr(line, 3, RLENGTH - 13); val = "n"; return 1
            }
            return 0
        }
        FNR == NR { if (parse($0)) want[key] = val; next }
        { if (parse($0)) got[key] = val }
        END { for (k in want) { g = (k in got) ? got[k] : "n"; if (want[k] != g) print k, want[k], "->", g } }
    ' /work/build/requested/.config .config | sort > "$out/config-drift.txt"
    echo "$krel: $(wc -l < "$out/config-drift.txt") requested settings differ, see out/config-drift.txt"
    ;;
kernel)
    krel=$(make -s kernelrelease)
    make -j"$BUILD_CPUS" bzImage CONFIG_DEBUG_SECTION_MISMATCH=y
    install -m 0644 arch/x86/boot/bzImage "$out/vmlinuz"
    make -j"$BUILD_CPUS" modules CONFIG_DEBUG_SECTION_MISMATCH=y
    rm -rf "$out/root"
    make -j"$BUILD_CPUS" modules_install INSTALL_MOD_PATH="$out/root" INSTALL_MOD_STRIP=1
    # kernel.spec.in aborts on modules with undefined symbols.
    depmod -F System.map -b "$out/root" -ae "$krel" 2>&1 | tee "$out/depmod.log"
    if grep -q 'needs unknown symbol' "$out/depmod.log"; then
        exit 1
    fi
    # The module signing key exists only for this build: once it is gone, nothing more can be
    # signed for this kernel.
    shred -u certs/signing_key.pem
    rm -f "$out/root/lib/modules/$krel/build"
    install -m 0644 arch/x86/boot/bzImage "$out/vmlinuz"
    install -m 0644 System.map certs/signing_key.x509 "$out/"
    install -m 0644 .config "$out/config"
    tar --sort=name --mtime="@$epoch" --owner=0 --group=0 --numeric-owner -C "$out/root" -c lib |
        zstd -q -10 -T"$BUILD_CPUS" > "$out/modules.tar.zst"
    rm -rf "$out/root"
    echo "$krel" > "$out/kernelrelease"
    ;;
inventory)
    krel=$(cat "$out/kernelrelease")
    mods=lib/modules/$krel/kernel/drivers
    probe=$(mktemp -d)
    trap 'rm -rf -- "$probe"' EXIT
    cd "$out"
    sha256sum vmlinuz System.map config modules.tar.zst signing_key.x509 > SHA256SUMS
    tar --zstd -xf modules.tar.zst -C "$probe" "$mods/virtio/virtio_mmio_xenbus.ko" \
        "$mods/virtio/virtio_mmio.ko" "$mods/gpu/drm/virtio/virtio-gpu.ko"
    pvh_notes=$(readelf -n "$tree/vmlinux" | grep -cE 'Xen.*(0x00000012|PHYS32_ENTRY)')
    [[ $pvh_notes = 1 && ! -e "$tree/certs/signing_key.pem" && -f depmod.log ]]
    if grep -q 'needs unknown symbol' depmod.log; then exit 1; fi
    openssl x509 -inform DER -in signing_key.x509 -out "$probe/cert.pem"
    for ko in "$probe/$mods"/virtio/*.ko "$probe/$mods"/gpu/drm/virtio/*.ko; do
        vermagic=$(modinfo -F vermagic "$ko")
        [[ ${vermagic%% *} = "$krel" && $(modinfo -F sig_hashalgo "$ko") = sha512 ]]
        # Use the kernel's own splitter. -nointern selects only this build's
        # certificate; -noverify skips PKI chain validation, not the signature.
        perl "$tree/scripts/extract-module-sig.pl" -0 "$ko" > "$probe/data"
        perl "$tree/scripts/extract-module-sig.pl" -s "$ko" > "$probe/sig"
        openssl cms -verify -binary -nointern -noverify -inform DER \
            -certfile "$probe/cert.pem" -content "$probe/data" -in "$probe/sig" -out /dev/null
    done
    {
        echo "kernel release: $krel"
        echo "linux: $LINUX_REPO $LINUX_COMMIT on $LINUX_BASE_TAG $LINUX_BASE"
        echo "qubes config: $QUBES_KERNEL_REPO $QUBES_KERNEL_COMMIT"
        echo "toolchain image: $TOOLCHAIN_IMAGE"
        echo "toolchain: $(rpm -q gcc binutils rust bindgen-cli openssl kmod | tr '\n' ' ')"
        echo "kernel stage $(head -n 1 /work/logs/kernel.log)"
        echo
        echo "sha256 bytes file"
        while read -r sum file; do
            echo "$sum $(stat -c %s "$file") $file"
        done < SHA256SUMS
        echo
        echo "vmlinuz version: $(strings vmlinuz | grep -m 1 -F "$krel")"
        echo "PVH entry note in vmlinux: $pvh_notes"
        echo "build private signing key absent; three module signatures verified with the build certificate"
        echo "modules: $(tar --zstd -tf modules.tar.zst | grep -c '\.ko$')"
        echo "depmod unknown symbols: $(grep -c 'needs unknown symbol' depmod.log || :)"
        for ko in "$probe/$mods"/virtio/*.ko "$probe/$mods"/gpu/drm/virtio/*.ko; do
            echo "$(basename "$ko"): alias=$(modinfo -F alias "$ko" | tr '\n' ' ')" \
                "vermagic=$(modinfo -F vermagic "$ko") signer=$(modinfo -F signer "$ko")" \
                "sig_hashalgo=$(modinfo -F sig_hashalgo "$ko")"
        done
        echo
        echo "guest.config and Qubes hardening lines in the built config:"
        sed -n 's/^\(# \)\{0,1\}\(CONFIG_[A-Za-z0-9_]*\)[= ].*/\2/p' /recipe/guest.config "$qubes/config-qubes" |
            while read -r sym; do grep -E "^(# )?${sym}[= ]" config || echo "MISSING $sym"; done
    } > INVENTORY.txt
    cat INVENTORY.txt
    ;;
*)
    echo "unknown stage: $1" >&2
    exit 2
    ;;
esac
