#!/bin/bash
# Lab only, run with sudo on a Debian 13 host: installs Debian's Xen 4.20 hypervisor and tools next
# to the plain Debian boot entries and makes Xen the GRUB default (dom0 16 GiB, Xen console on the
# serial port, dom0 console on hvc0). xenconsoled logs guest consoles to /var/log/xen/console.
# To boot plain Debian again, set XEN_OVERRIDE_GRUB_DEFAULT=0 in
# /etc/default/grub.d/90-lab-xen.cfg and run update-grub.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
if ! apt-get -q -y install --no-install-recommends xen-system-amd64 xen-utils-4.20 acl \
    > /root/xen-install.log 2>&1; then
    tail -n 30 /root/xen-install.log
    exit 1
fi
cat > /etc/default/grub.d/90-lab-xen.cfg <<'EOF'
XEN_OVERRIDE_GRUB_DEFAULT=1
GRUB_CMDLINE_XEN_DEFAULT="dom0_mem=16384M,max:16384M dom0_max_vcpus=8 console=com1,vga com1=115200,8n1 loglvl=all guest_loglvl=all"
GRUB_CMDLINE_LINUX_XEN_REPLACE="console=hvc0"
EOF
sed -i -E '/^#?XENCONSOLED_(TRACE|ARGS)=/d' /etc/default/xen
echo 'XENCONSOLED_ARGS="--log=guest"' >> /etc/default/xen
install -d -m 2755 -g adm /var/log/xen/console
update-grub 2>&1 | tail -n 4
grep -E '^\s*set default=' /boot/grub/grub.cfg | head -n 2
dpkg -l 'xen-hypervisor-*' 'xen-utils-4*' | awk '/^ii/ {print $2, $3}'
echo XEN_INSTALL_DONE
