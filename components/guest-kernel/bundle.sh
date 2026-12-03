#!/bin/bash
# Qubes boot bundle for the guest-only kernel that build.sh left in WORK/out: the files that Qubes'
# kernel.spec.in and its %post put in /var/lib/qubes/vm-kernels/<version> (vmlinuz, initramfs,
# modules.img, default-kernelopts-common.txt and the memory-hotplug-supported marker). Qubes' own
# tools make them: qubes-prepare-vm-kernel with the 90qubes-vm-simple dracut module, then the spec's
# lines for the kernel options and the marker, plus KERNELOPTS_EXTRA. The tools are installed
# offline from the signed R4.3.2 ISO into throwaway Fedora 41 containers without network, under the
# caps of bundle.env. The kernel is installed only inside those containers, never on a host or dom0.
#   ./bundle.sh [STAGE...]   stages: rpms bundle verify (default: all three)
#   env: WORK    build.sh's directory, read only
#        BUNDLE  fresh, dedicated directory; the bundle ends up in BUNDLE/out/<kernel release>
#        ISO     the Qubes R4.3.2 ISO, read only (rpms stage)
#   host tools: podman, xorriso, rpm2cpio, cpio, gpg, git, systemd-run --user
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=pins.env
. "$here/pins.env"
# shellcheck source=bundle.env
. "$here/bundle.env"
work=$(cd "${WORK:?set WORK to the build.sh directory}" && pwd -P)
[[ ! -L $work/.qubes-virtgpu-guest-kernel && $(cat -- "$work/.qubes-virtgpu-guest-kernel") == "$LINUX_COMMIT" ]] || exit 2
bundle=${BUNDLE:?set BUNDLE to a dedicated output directory}
mkdir -p -- "$bundle"
bundle=$(cd "$bundle" && pwd -P)
[ "$bundle" != / ] && [ "$bundle" != "$HOME" ] && [ "$bundle" != "$here" ] && [ "$bundle" != "$work" ] || exit 2
marker=$bundle/.qubes-virtgpu-guest-bundle
if [ ! -e "$marker" ]; then
    if [ -n "$(ls -A -- "$bundle")" ]; then
        echo "refusing nonempty, unmarked bundle directory: $bundle" >&2
        exit 2
    fi
    (umask 077; printf '%s\n' "$LINUX_COMMIT" > "$marker")
fi
[[ ! -L $marker && $(cat -- "$marker") == "$LINUX_COMMIT" ]] || exit 2
mkdir -p "$bundle/logs"

# Only the kernel that build.sh recorded, and only the pinned, unmodified kernel.spec.in.
(cd "$work/out" && sha256sum --quiet -c SHA256SUMS)
spec=$work/src/qubes-linux-kernel
[ "$(git -C "$spec" rev-parse HEAD)" = "$QUBES_KERNEL_COMMIT" ]
git -C "$spec" diff --quiet HEAD -- kernel.spec.in
epoch=$(git -C "$work/src/linux.git" show -s --format=%ct "$LINUX_COMMIT")

run() {
    local stage=$1
    shift
    podman run --rm --network=none --cpus="$BUNDLE_CPUS" --memory="$BUNDLE_MEMORY" \
        --memory-swap="$BUNDLE_MEMORY" --env-file "$here/pins.env" --env-file "$here/bundle.env" \
        -e SOURCE_DATE_EPOCH="$epoch" -v "$bundle/iso":/iso:ro -v "$work/out":/kernel:ro \
        -v "$spec/kernel.spec.in":/spec/kernel.spec.in:ro -v "$here":/recipe:ro "$@" \
        "$TOOLCHAIN_IMAGE" /recipe/kbundle.sh "$stage" 2>&1 | tee "$bundle/logs/$stage.log"
}

[ $# -gt 0 ] || set -- rpms bundle verify
for stage in "$@"; do
    case $stage in
    rpms)
        # Copy only the pinned files out of the ISO, then check each of them and the two keys.
        iso=${ISO:?set ISO to the Qubes R4.3.2 ISO}
        capped=(systemd-run --user --scope --quiet -p "CPUQuota=$((BUNDLE_CPUS * 100))%"
            -p "MemoryMax=${BUNDLE_MEMORY^^}")
        echo "$QUBES_ISO_SHA256  $iso" | "${capped[@]}" sha256sum -c - | tee "$bundle/logs/rpms.log"
        rm -rf "$bundle/iso" "$bundle/gnupg"
        mkdir -p "$bundle/iso/Packages" "$bundle/iso/keys"
        mkdir -m 0700 "$bundle/gnupg"
        mapfile -t rpms < <(grep -v '^#' "$here/bundle-rpms.txt" | awk '{ print "/" $2 }')
        "${capped[@]}" xorriso -osirrox on -indev "$iso" -extract /repodata "$bundle/iso/repodata" \
            -extract_l /Packages "$bundle/iso/Packages" "${rpms[@]}" -- > "$bundle/logs/xorriso.log" 2>&1
        chmod -R u+w "$bundle/iso"
        (
            cd "$bundle/iso"
            echo "$QUBES_ISO_REPOMD_SHA256  repodata/repomd.xml" | sha256sum -c -
            grep -v '^#' "$here/bundle-rpms.txt" | sha256sum -c -
            rpm2cpio "Packages/$QUBES_RELEASE_RPM" | (cd keys && cpio -id --quiet \
                ./etc/pki/rpm-gpg/RPM-GPG-KEY-fedora-41-primary ./etc/pki/rpm-gpg/RPM-GPG-KEY-qubes-4.3-primary)
            for key in "fedora-41:$FEDORA_RPM_KEY" "qubes-4.3:$QUBES_RPM_KEY"; do
                file=keys/etc/pki/rpm-gpg/RPM-GPG-KEY-${key%%:*}-primary
                fpr=$(gpg --homedir "$bundle/gnupg" --show-keys --with-colons "$file" |
                    awk -F: '$1 == "fpr" { print $10; exit }')
                [ "$fpr" = "${key#*:}" ]
                echo "${file##*/}: $fpr"
            done
        ) 2>&1 | tee -a "$bundle/logs/rpms.log"
        ;;
    bundle)
        rm -rf "$bundle/out"
        mkdir -p "$bundle/out"
        run bundle -v "$bundle/out":/var/lib/qubes/vm-kernels
        ;;
    verify) run verify -v "$bundle/out":/bundle:ro ;;
    *)
        echo "unknown stage: $stage" >&2
        exit 2
        ;;
    esac
done
