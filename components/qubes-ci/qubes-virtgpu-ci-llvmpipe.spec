# CI ONLY (Qubes issue 8554). Never install this package on a machine that a
# person uses, and never put it on an installation image or in the testing
# repository: see the description.

# The binaries are packaged as built and tested (BUILDINFO.txt), not stripped.
%global debug_package %{nil}
%global __strip /bin/true
%global __brp_strip /bin/true
%global __brp_strip_comment_note /bin/true
%global __brp_strip_static_archive /bin/true
# The private virglrenderer must not satisfy any other package's dependency.
%global __provides_exclude_from ^%{_libdir}/qubes-virtgpu-ci/.*$
%global __requires_exclude ^libvirglrenderer\\.so\\.1.*$

Name:           qubes-virtgpu-ci-llvmpipe
Version:        1.0
Release:        2%{?dist}
Summary:        CI ONLY: llvmpipe-backed fake virtio-GPU backend for Qubes OS test machines
License:        (Apache-2.0 OR BSD-3-Clause) AND MIT
URL:            https://github.com/faycalbaklouti/graphics-virtualization/tree/main/components/qubes-ci
Source0:        %{name}-%{version}.tar
Source1:        qubes-virtgpu-ci.sysusers
ExclusiveArch:  x86_64

BuildRequires:  systemd-rpm-macros
BuildRequires:  python3-rpm-macros
Requires:       acl
Requires:       libepoxy
Requires:       mesa-dri-drivers
Requires:       mesa-libEGL
Requires:       mesa-libgbm
Requires:       qubes-core-dom0
Requires:       xen-runtime
Requires(pre):  shadow-utils
Conflicts:      qubes-virtgpu-dom0

%description
CI ONLY. Do not install this package on a machine that anyone uses.

A fake virtio-GPU backend for integration tests of opt-in GPU qubes on test
machines without a GPU (Qubes issue 8554). It replaces the units that qubesd
starts for a qube with a virtio GPU (qubes-virtgpu-xenstore@,
qubes-virtgpu-host@ and xen-vhost-frontend@) with a server that offers only
the legacy virgl capset and draws with dom0's llvmpipe, and the frontend that
served it in the private Xen lab, which a CI patch makes serve the domain of
its unit (--domid).

A virgl context hands the guest's OpenGL command stream to virglrenderer's
OpenGL renderer in dom0, and llvmpipe needs writable and executable memory.
That is why the package installs only where
/etc/qubes-virtgpu-ci/ci-machine exists, its units start only there, and it
conflicts with qubes-virtgpu-dom0.

%prep
%setup -q

%install
install -Dpm 0755 qubes-virtgpu-host-ci-llvmpipe %{buildroot}%{_libexecdir}/qubes-virtgpu-ci/qubes-virtgpu-host-ci-llvmpipe
install -Dpm 0755 xen-vhost-frontend-ci %{buildroot}%{_libexecdir}/qubes-virtgpu-ci/xen-vhost-frontend-ci
install -Dpm 0755 qubes-virtgpu-ci-check %{buildroot}%{_libexecdir}/qubes-virtgpu-ci/qubes-virtgpu-ci-check
lib=$(ls libvirglrenderer.so.1.*.*)
install -Dpm 0755 "$lib" %{buildroot}%{_libdir}/qubes-virtgpu-ci/"$lib"
ln -s "$lib" %{buildroot}%{_libdir}/qubes-virtgpu-ci/libvirglrenderer.so.1
for unit in units/*.service; do
    install -Dpm 0644 "$unit" %{buildroot}%{_unitdir}/"${unit#units/}"
done
install -Dpm 0644 %{SOURCE1} %{buildroot}%{_sysusersdir}/qubes-virtgpu-ci.conf
install -Dpm 0644 qubes_tests_integ_virtio_gpu.py %{buildroot}%{python3_sitelib}/qubes/tests/integ/virtio_gpu.py
install -dm 0755 %{buildroot}%{_sysconfdir}/qubes-virtgpu-ci

%pre
if [ ! -f %{_sysconfdir}/qubes-virtgpu-ci/ci-machine ]; then
    echo "%{name} is for CI test machines only: create %{_sysconfdir}/qubes-virtgpu-ci/ci-machine on one first" >&2
    exit 1
fi
%sysusers_create_compat %{SOURCE1}

%postun
if [ "$1" -eq 0 ] && [ -e /dev/xen/gntdev ]; then
    setfacl -x g:qubes-virtgpu-ci /dev/xen/gntdev 2> /dev/null || :
fi

%files
%doc README.md BUILDINFO.txt
%dir %{_libexecdir}/qubes-virtgpu-ci
%{_libexecdir}/qubes-virtgpu-ci/qubes-virtgpu-host-ci-llvmpipe
%{_libexecdir}/qubes-virtgpu-ci/xen-vhost-frontend-ci
%{_libexecdir}/qubes-virtgpu-ci/qubes-virtgpu-ci-check
%dir %{_libdir}/qubes-virtgpu-ci
%{_libdir}/qubes-virtgpu-ci/libvirglrenderer.so.1*
%{_unitdir}/qubes-virtgpu-host@.service
%{_unitdir}/qubes-virtgpu-xenstore@.service
%{_unitdir}/xen-vhost-frontend@.service
%{_sysusersdir}/qubes-virtgpu-ci.conf
%dir %{_sysconfdir}/qubes-virtgpu-ci
%{python3_sitelib}/qubes/tests/integ/virtio_gpu.py
%{python3_sitelib}/qubes/tests/integ/__pycache__/virtio_gpu.*

%changelog
* Fri Dec 18 2026 virtgpu-lab <virtgpu-lab-repo@users.noreply.github.com> - 1.0-2
- The frontend serves the domain of its unit (--domid), also the virtio device that libxl wrote before qubesd started it, and logs with RUST_LOG=info; the check no longer refuses a second frontend

* Fri Dec 18 2026 virtgpu-lab <virtgpu-lab-repo@users.noreply.github.com> - 1.0-1
- Initial CI-only package: the ci-virgl server of components/virtgpu-host (patches 0001-0004), its OpenGL-only virglrenderer, the xen-routing and xen-events frontend, the three units that qubesd starts, and qubes.tests.integ.virtio_gpu
