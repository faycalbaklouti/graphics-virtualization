Name:           qubes-virtgpu-manager
Version:        1.0
Release:        5%{?dist}
Summary:        Native Qubes OS dom0 GUI and CLI for opt-in GPU and hardware video acceleration
License:        GPL-2.0-or-later
URL:            https://github.com/faycalbaklouti/graphics-virtualization
BuildArch:      noarch
Source0:        qubes-virtgpu-manager-1.0.tar.gz

Requires:       python3
Requires:       python3-gobject
Requires:       gtk3
Requires:       python3-qubesadmin
Requires:       qubes-virtgpu-lab-repo

%description
Provides a native Qubes OS dom0 GTK3 GUI manager (qubes-virtgpu-manager) and
CLI (qubes-virtgpu-ctl) for toggling opt-in virtio-GPU 3D acceleration,
hardware video decoding, and Wayland GUI agent per qube or disposable template
with explicit security-tradeoff confirmations.

%prep
%autosetup -n qubes-virtgpu-manager-1.0

%install
install -Dpm 0644 qubes_virtgpu_manager/__init__.py %{buildroot}%{python3_sitelib}/qubes_virtgpu_manager/__init__.py
install -Dpm 0644 qubes_virtgpu_manager/backend.py %{buildroot}%{python3_sitelib}/qubes_virtgpu_manager/backend.py
install -Dpm 0755 bin/qubes-virtgpu-ctl %{buildroot}%{_bindir}/qubes-virtgpu-ctl
install -Dpm 0755 bin/qubes-virtgpu-manager %{buildroot}%{_bindir}/qubes-virtgpu-manager
install -Dpm 0644 qubes-virtgpu-manager.desktop %{buildroot}%{_datadir}/applications/qubes-virtgpu-manager.desktop

%files
%dir %{python3_sitelib}/qubes_virtgpu_manager
%{python3_sitelib}/qubes_virtgpu_manager/__init__.py
%{python3_sitelib}/qubes_virtgpu_manager/backend.py
%{python3_sitelib}/qubes_virtgpu_manager/__pycache__/*
%{_bindir}/qubes-virtgpu-ctl
%{_bindir}/qubes-virtgpu-manager
%{_datadir}/applications/qubes-virtgpu-manager.desktop

%changelog
* Fri Dec 18 2026 virtgpu-lab <virtgpu-lab-repo@users.noreply.github.com> - 1.0-5
- Accept only a detected NVIDIA display device that is not the boot VGA for passthrough, refuse disposables, set maxmem 0 and roll back on failure
- Create example menus for each dom0 desktop user with runuser instead of qvm-appmenus --force-root
- Restore a default kernel with del vm.kernel and refuse a missing qubes-virtgpu-vm-kernel
- Treat the default_dispvm, updatevm, clockvm and management_dispvm qubes as sensitive and skip video-blocked qubes in the slot count
- Confirm the Wayland agent on sensitive qubes, give the setup thread its own Admin API client and align the list columns
* Fri Dec 18 2026 virtgpu-lab <virtgpu-lab-repo@users.noreply.github.com> - 1.0-4
- Set no_show_all on hidden alarm/NVIDIA controls and tighten column widths for 1024x768 displays
* Fri Dec 18 2026 virtgpu-lab <virtgpu-lab-repo@users.noreply.github.com> - 1.0-3
- Call win.show_all() before win.present() so GTK3 widgets render visibly on Fedora 41 dom0
* Fri Dec 18 2026 virtgpu-lab <virtgpu-lab-repo@users.noreply.github.com> - 1.0-2
- Fix GTK3/GDK4 namespace conflict on Fedora 41 dom0 and pass --force-root to qvm-appmenus when run as root
* Thu Dec 17 2026 virtgpu-lab <virtgpu-lab-repo@users.noreply.github.com> - 1.0-1
- Initial native dom0 GTK3 GUI manager, CLI, and Qubes Applications Menu entry
