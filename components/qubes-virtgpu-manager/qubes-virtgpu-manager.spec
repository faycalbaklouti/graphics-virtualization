Name:           qubes-virtgpu-manager
Version:        1.1
Release:        4%{?dist}
Summary:        Native Qubes OS dom0 GUI and CLI for opt-in GPU and hardware video acceleration
License:        GPL-2.0-or-later
URL:            https://github.com/faycalbaklouti/graphics-virtualization
BuildArch:      noarch
Source0:        qubes-virtgpu-manager-1.1.tar.gz

BuildRequires:  python3-devel
BuildRequires:  systemd-rpm-macros
Requires:       python3
Requires:       python3-gobject
Requires:       gtk3
Requires:       python3-qubesadmin
Requires:       qubes-core-dom0-linux
Requires:       qubes-virtgpu-lab-repo
# systemd-tmpfiles makes the lock of setup-sys-gpu, and systemctl turns
# the timer of the security-update check on and off
Requires(post): systemd
Requires(preun): systemd
Requires(postun): systemd

%description
Provides a native Qubes OS dom0 GTK3 GUI manager (qubes-virtgpu-manager) and
CLI (qubes-virtgpu-ctl) for toggling opt-in virtio-GPU 3D acceleration,
hardware video decoding, and Wayland GUI agent per qube or disposable template
with explicit security-tradeoff confirmations. A timer checks four times a day
whether official Qubes OS security updates of Xen, the kernel, libvirt or
qubes-core-dom0 are held back by the lab's builds, and both tools warn when
they are. qubes-virtgpu-ctl setup-sys-gpu prepares a GPU driver domain that
serves the virtio GPUs of other qubes instead of dom0.

%prep
%autosetup -n qubes-virtgpu-manager-1.1

%install
install -Dpm 0644 qubes_virtgpu_manager/__init__.py %{buildroot}%{python3_sitelib}/qubes_virtgpu_manager/__init__.py
install -Dpm 0644 qubes_virtgpu_manager/backend.py %{buildroot}%{python3_sitelib}/qubes_virtgpu_manager/backend.py
install -Dpm 0644 qubes_virtgpu_manager/upstream.py %{buildroot}%{python3_sitelib}/qubes_virtgpu_manager/upstream.py
install -Dpm 0644 qubes-virtgpu-upstream-check.service %{buildroot}%{_unitdir}/qubes-virtgpu-upstream-check.service
install -Dpm 0644 qubes-virtgpu-upstream-check.timer %{buildroot}%{_unitdir}/qubes-virtgpu-upstream-check.timer
install -Dpm 0644 80-qubes-virtgpu-manager.preset %{buildroot}%{_presetdir}/80-qubes-virtgpu-manager.preset
install -dm 0755 %{buildroot}%{_sharedstatedir}/qubes-virtgpu-manager
touch %{buildroot}%{_sharedstatedir}/qubes-virtgpu-manager/upstream-check.json
install -Dpm 0755 bin/qubes-virtgpu-ctl %{buildroot}%{_bindir}/qubes-virtgpu-ctl
install -Dpm 0755 bin/qubes-virtgpu-manager %{buildroot}%{_bindir}/qubes-virtgpu-manager
install -Dpm 0644 qubes-virtgpu-manager.desktop %{buildroot}%{_datadir}/applications/qubes-virtgpu-manager.desktop
install -Dpm 0644 qubes-virtgpu-manager.tmpfiles %{buildroot}%{_prefix}/lib/tmpfiles.d/qubes-virtgpu-manager.conf

%check
PYTHONPATH=.:tests %{python3} -B -W error -m unittest discover -s tests -v

%post
systemd-tmpfiles --create %{_prefix}/lib/tmpfiles.d/qubes-virtgpu-manager.conf || :
%systemd_post qubes-virtgpu-upstream-check.timer

%preun
%systemd_preun qubes-virtgpu-upstream-check.timer

%postun
%systemd_postun qubes-virtgpu-upstream-check.timer

%triggerpostun -- %{name} < 1.1-2
# Presets apply only on a first installation: turn the timer on once when
# upgrading from a release without it, which is every release before 1.1-2.
systemctl --no-reload preset qubes-virtgpu-upstream-check.timer > /dev/null 2>&1 || :

%files
%dir %{python3_sitelib}/qubes_virtgpu_manager
%{python3_sitelib}/qubes_virtgpu_manager/__init__.py
%{python3_sitelib}/qubes_virtgpu_manager/backend.py
%{python3_sitelib}/qubes_virtgpu_manager/upstream.py
%{python3_sitelib}/qubes_virtgpu_manager/__pycache__/*
%{_bindir}/qubes-virtgpu-ctl
%{_bindir}/qubes-virtgpu-manager
%{_datadir}/applications/qubes-virtgpu-manager.desktop
%{_prefix}/lib/tmpfiles.d/qubes-virtgpu-manager.conf
%{_unitdir}/qubes-virtgpu-upstream-check.service
%{_unitdir}/qubes-virtgpu-upstream-check.timer
%{_presetdir}/80-qubes-virtgpu-manager.preset
%dir %{_sharedstatedir}/qubes-virtgpu-manager
%ghost %{_sharedstatedir}/qubes-virtgpu-manager/upstream-check.json

%changelog
* Mon Dec 21 2026 virtgpu-lab <virtgpu-lab-repo@users.noreply.github.com> - 1.1-4
- check-upstream lists the official qubes-gui-daemon with --showduplicates, so dnf 4 (the UpdateVM of a Debian or Whonix template) no longer exits 1 while a newer build is installed, and keeps the highest build when several repositories list one
- An official qubes-gui-daemon is held back when its whole EVR is newer than 4.3.21-1, so a release-only R4.3 update such as 4.3.21-2 is reported
- The window adds the security banner style once per screen instead of once per window

* Mon Dec 21 2026 virtgpu-lab <virtgpu-lab-repo@users.noreply.github.com> - 1.1-3
- The security update banner shows dark text on amber in every theme
- check-upstream also tracks the lab builds of qubes-core-admin-client and of qubes-gui-daemon, which outranks R4.3's builds by version: an official R4.3 qubes-gui-daemon newer than 4.3.21 is reported as held back
- Enabling GPU 3D on a qube also turns on zero-copy GPU buffers (gui-allow-gpu-buffers), and disabling it turns them off; qubes-virtgpu-ctl enable --no-zerocopy keeps the grant copy

* Sun Dec 20 2026 virtgpu-lab <virtgpu-lab-repo@users.noreply.github.com> - 1.1-2
- Warn in the window and in qubes-virtgpu-ctl status when official Qubes OS security updates of Xen, the kernel, libvirt or qubes-core-dom0 are newer than the lab builds, with the command that installs them for the whole pinned family; check-upstream and a timer ask the UpdateVM four times a day, and a failed check keeps the updates that the last successful one found
- Count an official kernel installed beside a lab one as installed, read only well-formed check results from the cache, and stop a check after 20 minutes
- Show the GPU backend domain (gpu-backend-domain) of dom0 and of each qube that sets its own
- Show the GPU hang alarm again: show_all() skipped it since 1.0-4
- Destroy the old rows when the window refreshes, so the column size groups keep only the shown rows
- Report a failed connection to qubesd as an error message with exit status 1 in qubes-virtgpu-ctl instead of a traceback
- Enable Intel hardware video by default only on a GPU whose PCI ID /usr/share/qubes-video-host/verified-drivers lists, and take iHD only as the Intel VA driver; qubes-virtgpu-ctl enable --video warns on any other host
- Name VP9, and AV1 only on GPUs that decode it, in the note of a verified Intel driver
- setup-sys-gpu reads xen-pciback.hide on every host, and refuses an entry with a segment above ffff, a bus above ff, a device above 1f or a function above 7, as xen-pciback does
- Turn the timer on when upgrading from any release before 1.1-2
- Run the unit tests during the RPM build
* Fri Dec 18 2026 virtgpu-lab <virtgpu-lab-repo@users.noreply.github.com> - 1.1-1
- Add qubes-virtgpu-ctl setup-sys-gpu: prepare a GPU driver domain (HVM, fixed memory, no netvm, the GPU assigned by its identity) and hide the GPU from dom0 with rd.qubes.hide_pci and module_blacklist on the kernel command line
- setup-sys-gpu runs in two phases around dom0's reboot: after it, it checks that pciback holds the GPU, then sets gpu-driver-domain and, last, dom0's gpu-backend-domain
- setup-sys-gpu checks each kernel line that grub2-mkconfig writes, refuses other or relaxed assignments of the GPU and a GPU that no served driver alone drives, and puts back what a failed run changed; the package provides its lock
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
