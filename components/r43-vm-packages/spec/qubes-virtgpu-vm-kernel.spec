# Packages the virtio-GPU guest kernel bundle of run lending.QfgOPc8i (guest
# lane) as an extra Qubes VM kernel for an R4.3 dom0. The five files are the
# verified bundle, byte for byte; nothing is compiled here.
#
# The kernel has CONFIG_XEN_VIRTIO_FORCE_GRANT=y: every virtio device of a qube
# that boots it must use grants. Select it only for one opted-in qube:
#   qvm-prefs <qube> kernel 7.4.0-rc4-next-20261127-virtgpu-guest
# The package never changes /boot, GRUB, the dom0 kernel, /lib/modules or
# qubes-prefs default-kernel.

%global kver 7.4.0-rc4-next-20261127-virtgpu-guest
%global kdir /var/lib/qubes/vm-kernels/%{kver}
# The files are prebuilt x86_64 guest images (bzImage, initramfs, modules.img),
# not ELF objects: there is no debuginfo to extract.
%global debug_package %{nil}
# zstd level 19, as the stock kernel-latest-qubes-vm payload, on 6 threads.
%global _binary_payload w19T6.zstdio

Name:           qubes-virtgpu-vm-kernel
Version:        7.4.0~rc4^next20261127
Release:        1%{?dist}
Summary:        Grant-only virtio-GPU guest kernel for opted-in Qubes VMs
License:        GPL-2.0-only
URL:            https://www.kernel.org
ExclusiveArch:  x86_64

Source0:        vmlinuz
Source1:        initramfs
Source2:        modules.img
Source3:        default-kernelopts-common.txt
Source4:        memory-hotplug-supported
Source5:        %{kver}.SHA256SUMS

# qubes-core-dom0 owns /var/lib/qubes/vm-kernels and pulls in qubes-prefs and
# qvm-ls, which %%preun reads.
Requires:         qubes-core-dom0
Requires(preun):  coreutils
Requires(preun):  grep

%description
Linux %{kver} with the virtio-GPU guest drivers, as a Qubes VM kernel
bundle (vmlinuz, initramfs, modules.img, kernel options and the
memory-hotplug marker), installed beside the stock VM kernels.

Every virtio device of a qube that boots this kernel must use Xen grants
(CONFIG_XEN_VIRTIO_FORCE_GRANT=y). Select it only for a qube that opts in to
the virtio GPU, with qvm-prefs <qube> kernel %{kver}. Never make it the
default VM kernel. Installing this package changes no qube.

%prep
# Package only the verified bundle: all five files must match its manifest.
[ "$(wc -l < %{SOURCE5})" -eq 5 ]
rm -rf %{kver}
mkdir %{kver}
cp -p %{SOURCE0} %{SOURCE1} %{SOURCE2} %{SOURCE3} %{SOURCE4} %{kver}/
sha256sum -c %{SOURCE5}

%build

%install
install -d -m 0755 %{buildroot}%{kdir}
for f in vmlinuz initramfs modules.img default-kernelopts-common.txt memory-hotplug-supported; do
    install -p -m 0644 %{kver}/$f %{buildroot}%{kdir}/$f
done

%check
cd %{buildroot}/var/lib/qubes/vm-kernels
sha256sum -c %{SOURCE5}

%preun
# The stock kernel-latest-qubes-vm guard: refuse to remove a VM kernel that is
# the default VM kernel or that a qube uses. It only reads qubes-prefs and
# qvm-ls. A reinstall of the same NEVRA may remove the replaced instance.
if [ "$1" -gt 0 ]; then
    nevra="%{name}-%{version}-%{release}.%{_arch}"
    instances="$(rpm -q "$nevra" 2>/dev/null)"
    if [ $? -eq 0 ] && [ "$(printf '%s\n' "$instances" | wc -l)" -gt 1 ]; then
        exit 0
    fi
fi

if [ "$(qubes-prefs -g default-kernel)" == "%{kver}" ]; then
    echo "This kernel version is set as default VM kernel, cannot remove"
    exit 1
fi
if qvm-ls --kernel | grep -qw "%{kver}"; then
    echo "This kernel version is used by at least one VM, cannot remove"
    exit 1
fi

exit 0

%files
%dir %{kdir}
%{kdir}/vmlinuz
%{kdir}/initramfs
%{kdir}/modules.img
%{kdir}/default-kernelopts-common.txt
%{kdir}/memory-hotplug-supported

%changelog
* Wed Dec 09 2026 sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com> - 7.4.0~rc4^next20261127-1
- Package the verified virtio-GPU guest kernel bundle of run lending.QfgOPc8i.
