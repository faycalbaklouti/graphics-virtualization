#!/bin/bash
# Container half of bundle.sh: a throwaway Fedora 41 root without network. Read-only mounts: /iso
# (the packages, repodata and keys that the rpms stage checked), /kernel (build.sh's out/),
# /spec/kernel.spec.in (Qubes' spec at QUBES_KERNEL_COMMIT) and /recipe. The bundle stage writes
# /var/lib/qubes/vm-kernels; the verify stage only reads the bundle, mounted at /bundle.
set -euo pipefail
echo "cgroup caps: cpu.max=$(cat /sys/fs/cgroup/cpu.max) memory.max=$(cat /sys/fs/cgroup/memory.max)"
krel=$(cat /kernel/kernelrelease)

# Qubes R4.3.2's dom0 tools, installed offline. dnf refuses every package whose signature does not
# verify against the two keys from qubes-release, and it must install exactly the pinned closure.
keys=/iso/keys/etc/pki/rpm-gpg
rpmkeys --import "$keys/RPM-GPG-KEY-fedora-41-primary" "$keys/RPM-GPG-KEY-qubes-4.3-primary"
rpm -qa --qf '%{nvra}.rpm\n' | sort > /tmp/rpms.base
IFS=, read -r -a packages <<< "$BUNDLE_PACKAGES"
dnf -y install --repofrompath=iso,file:///iso --repo=iso --setopt=install_weak_deps=False \
    --setopt=pkg_gpgcheck=True "${packages[@]}" > /tmp/dnf.log 2>&1 || { cat /tmp/dnf.log; exit 1; }
diff <(rpm -qa --qf '%{nvra}.rpm\n' | sort | comm -13 /tmp/rpms.base -) \
    <(grep -v '^#' /recipe/bundle-rpms.txt | sed 's|.*/||' |
        grep -vx -e "$QUBES_RELEASE_RPM" -e "$REFERENCE_RPM" | sort)
echo "tools: $(rpm -q qubes-kernel-vm-support dracut busybox e2fsprogs kmod | tr '\n' ' ')"

# The lines of kernel.spec.in that write default-kernelopts-common.txt and the
# memory-hotplug-supported marker, run with %buildroot/%vm_install_dir set to $1.
spec_vm_files() {
    sed -n '/^# default kernel options for this kernel$/,/memory-hotplug-supported$/p' \
        /spec/kernel.spec.in | sed "s|%buildroot/%vm_install_dir|$1|g" > /tmp/vm-files.sh
    if grep -q % /tmp/vm-files.sh || ! grep -q '^touch .*/memory-hotplug-supported$' /tmp/vm-files.sh; then
        echo "kernel.spec.in no longer has the expected lines:" >&2
        cat /tmp/vm-files.sh >&2
        exit 1
    fi
    mkdir -p "$1"
    sh -e /tmp/vm-files.sh
}

case $1 in
bundle)
    # The kernel goes into this container as the kernel and kernel-modules packages would install
    # it in dom0, including their %post depmod.
    install -m 0644 /kernel/vmlinuz "/boot/vmlinuz-$krel"
    install -m 0644 /kernel/System.map "/boot/System.map-$krel"
    install -m 0644 /kernel/config "/boot/config-$krel"
    tar --zstd -x -C /usr -f /kernel/modules.tar.zst
    depmod -a "$krel"
    qubes-prepare-vm-kernel "$krel"
    dir=/var/lib/qubes/vm-kernels/$krel
    spec_vm_files "$dir"
    stock=$(cat "$dir/default-kernelopts-common.txt")
    printf '%s%s \n' "$stock" "$KERNELOPTS_EXTRA" > "$dir/default-kernelopts-common.txt"
    chmod 0644 "$dir"/*
    cd /var/lib/qubes/vm-kernels
    sha256sum "$krel"/* | tee "$krel.SHA256SUMS"
    ;;
verify)
    trap 'echo "FAILED at line $LINENO: $BASH_COMMAND" >&2' ERR
    dir=/bundle/$krel
    mkdir /tmp/ref /tmp/spec /tmp/rd /tmp/rdref /tmp/tar
    (cd /tmp/ref && rpm2cpio "/iso/Packages/$REFERENCE_RPM" | cpio -idm --quiet)
    ref=$(echo /tmp/ref/var/lib/qubes/vm-kernels/*)

    # The stock package's files plus the modules.img of its %post, all 0644 as in its %files.
    [ "$(ls "$ref" | tr '\n' ' ')" = "default-kernelopts-common.txt initramfs memory-hotplug-supported vmlinuz " ]
    [ "$(cd "$dir" && find . -mindepth 1 -printf '%M %P\n' | LC_ALL=C sort | tr '\n' ' ')" = \
        "-rw-r--r-- default-kernelopts-common.txt -rw-r--r-- initramfs -rw-r--r-- memory-hotplug-supported -rw-r--r-- modules.img -rw-r--r-- vmlinuz " ]
    (cd /bundle && sha256sum --quiet -c "$krel.SHA256SUMS")
    cmp "$dir/vmlinuz" /kernel/vmlinuz
    echo "ok: same files and modes as $REFERENCE_RPM plus modules.img; SHA256SUMS match; vmlinuz is build.sh's"

    # The spec's options, which the stock package carries too, plus exactly KERNELOPTS_EXTRA, in
    # the ASCII that qubesd reads.
    spec_vm_files /tmp/spec
    cmp /tmp/spec/default-kernelopts-common.txt "$ref/default-kernelopts-common.txt"
    printf '%s%s \n' "$(cat /tmp/spec/default-kernelopts-common.txt)" "$KERNELOPTS_EXTRA" |
        cmp - "$dir/default-kernelopts-common.txt"
    if LC_ALL=C grep -q '[^ -~]' "$dir/default-kernelopts-common.txt"; then exit 1; fi
    grep -qw nomodeset "$dir/default-kernelopts-common.txt"
    echo "ok: default-kernelopts-common.txt is the stock line plus $KERNELOPTS_EXTRA:"
    cat "$dir/default-kernelopts-common.txt"

    # The marker makes qubesd give the qube hotpluggable memory, which this kernel must support.
    [ ! -s "$dir/memory-hotplug-supported" ]
    grep -qx CONFIG_MEMORY_HOTPLUG=y /kernel/config
    grep -qx CONFIG_XEN_BALLOON_MEMORY_HOTPLUG=y /kernel/config
    echo "ok: empty memory-hotplug-supported, kernel has MEMORY_HOTPLUG and XEN_BALLOON_MEMORY_HOTPLUG"

    # initramfs: an intact zstd archive like the stock one, which this kernel can unpack, holding
    # 90qubes-vm-simple's /init, every command it installs or calls, and the modules /init loads.
    for rd in "$dir/initramfs" "$ref/initramfs"; do
        [ "$(od -An -tx1 -N4 "$rd" | tr -d ' \n')" = 28b52ffd ]
    done
    grep -qx CONFIG_RD_ZSTD=y /kernel/config
    zstd -dc "$dir/initramfs" | (cd /tmp/rd && cpio -idm --quiet)
    zstd -dc "$ref/initramfs" | (cd /tmp/rdref && cpio -idm --quiet)
    simple=/usr/lib/dracut/modules.d/90qubes-vm-simple
    cmp /tmp/rd/init "$simple/init.sh"
    cmp /tmp/rd/usr/lib/dracut/modules.txt /tmp/rdref/usr/lib/dracut/modules.txt
    for cmd in $(sed -n '/inst_multiple/,/^}/p' "$simple/module-setup.sh" | tr -d '\\}' |
        tr -s ' \t' '\n' | grep -v -e '^$' -e '^inst_multiple$') dmsetup busybox; do
        [ -e "/tmp/rd/usr/bin/$cmd" ] || [ -e "/tmp/rd/usr/sbin/$cmd" ]
    done
    for path in $(grep -o '/[a-z/_]*sbin/[a-z_]*' /tmp/rd/init | sort -u | grep -vx /sbin/init); do
        [ -e "/tmp/rd$path" ]
    done
    for mod in xenblk ext4 overlay dm_snapshot; do
        modprobe -d /tmp/rd -S "$krel" --show-depends "$mod"
    done | sort -u > /tmp/rd.modules
    awk '$1 == "insmod" { print $2 }' /tmp/rd.modules | while read -r ko; do
        [ "$(modinfo -F vermagic "$ko" | cut -d' ' -f1)" = "$krel" ]
    done
    echo "ok: initramfs (zstd, CONFIG_RD_ZSTD=y) has 90qubes-vm-simple's /init, dracut modules" \
        "$(tr '\n' ' ' < /tmp/rd/usr/lib/dracut/modules.txt)as in the stock image, all commands /init" \
        "needs, $(find /tmp/rd/usr/lib/modules -name '*.ko*' | wc -l) modules; what /init loads:"
    sed 's|/tmp/rd/lib/modules/[^/]*/||' /tmp/rd.modules
    echo "dracut arguments: $(cat /tmp/rd/usr/lib/dracut/build-parameter.txt)"
    echo "paths outside usr/lib/modules that differ from the stock initramfs (< stock, > bundle):"
    diff <(cd /tmp/rdref && find . -path ./usr/lib/modules -prune -o -print | LC_ALL=C sort) \
        <(cd /tmp/rd && find . -path ./usr/lib/modules -prune -o -print | LC_ALL=C sort) || :

    # modules.img: a clean ext3 image, which /init mounts read only, holding the immutable
    # vmlinuz, initramfs and module tree; the tree is byte for byte build.sh's modules.tar.zst.
    img=$dir/modules.img
    e2fsck -fn "$img"
    dumpe2fs -h "$img" 2> /dev/null | grep -E '^(Filesystem (features|state)|Block (count|size)|Inode count):'
    dumpe2fs -h "$img" 2> /dev/null | grep -q '^Filesystem features:.* has_journal'
    [ "$(debugfs -R 'ls -p /' "$img" 2> /dev/null | awk -F/ 'NF > 5 { print $6 }' | LC_ALL=C sort | tr '\n' ' ')" = \
        ". .. $krel initramfs lost+found vmlinuz " ]
    for f in vmlinuz initramfs "$krel/kernel/drivers/gpu/drm/virtio/virtio-gpu.ko"; do
        debugfs -R "stat /$f" "$img" 2> /dev/null | grep -q 'Flags: 0x10$'
    done
    mkdir -p /tmp/img/lib/modules
    debugfs -R "rdump /$krel /tmp/img/lib/modules" "$img" 2> /dev/null
    debugfs -R "dump /vmlinuz /tmp/img/vmlinuz" "$img" 2> /dev/null
    debugfs -R "dump /initramfs /tmp/img/initramfs" "$img" 2> /dev/null
    cmp /tmp/img/vmlinuz "$dir/vmlinuz"
    cmp /tmp/img/initramfs "$dir/initramfs"
    tar --zstd -x -C /tmp/tar -f /kernel/modules.tar.zst
    diff -r --no-dereference "/tmp/tar/lib/modules/$krel" "/tmp/img/lib/modules/$krel"
    mods=/tmp/img/lib/modules/$krel
    echo "ok: modules.img passes e2fsck, its files are immutable, and its $(find "$mods" -name '*.ko' | wc -l)" \
        "modules and depmod indexes equal modules.tar.zst"

    # The virtio-mmio transport over xenbus and virtio-gpu with every module they pull in: present,
    # built for this kernel, signed by its build key, and autoloaded by their device aliases.
    for mod in virtio_mmio_xenbus virtio_gpu; do
        modprobe -d /tmp/img -S "$krel" --show-depends "$mod"
    done | sort -u > /tmp/img.modules
    awk '$1 == "insmod" { print $2 }' /tmp/img.modules | while read -r ko; do
        [ "$(modinfo -F vermagic "$ko" | cut -d' ' -f1)" = "$krel" ]
        [ "$(modinfo -F signer "$ko")" = "Build time autogenerated kernel key" ]
    done
    grep -qx 'alias xen:virtio-mmio virtio_mmio_xenbus' "$mods/modules.alias"
    grep -qxF 'alias virtio:d00000010v* virtio_gpu' "$mods/modules.alias"
    modinfo -F parm "$mods/kernel/drivers/gpu/drm/virtio/virtio-gpu.ko" | grep -q '^modeset:'
    echo "ok: signed virtio/DRM chain in modules.img, aliases xen:virtio-mmio and virtio:d00000010v*:"
    sed 's|/tmp/img/lib/modules/[^/]*/||' /tmp/img.modules
    (cd "$mods" && sha256sum kernel/drivers/virtio/virtio_mmio.ko kernel/drivers/virtio/virtio_mmio_xenbus.ko \
        kernel/drivers/gpu/drm/virtio/virtio-gpu.ko)
    echo "VERIFIED $krel"
    ;;
*)
    echo "unknown stage: $1" >&2
    exit 2
    ;;
esac
