# The Qubes OS Project, https://www.qubes-os.org/
#
# Copyright (C) 2026 virtgpu-lab <virtgpu-lab-repo@users.noreply.github.com>
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

# Opt-in virtio-GPU qubes on the CI-only fake backend (Qubes issues 8554 and
# 8968): installs qubes-virtgpu-ci-llvmpipe from VIRTGPU_CI_RPM_URL, checked
# against VIRTGPU_CI_RPM_SHA256 (the package is unsigned on purpose, so that
# no machine that trusts the lab key accepts it), then runs qubes.tests.integ.virtio_gpu for the templates in
# TEST_TEMPLATES (default fedora-44-gpu). The machine needs the virtio-GPU
# dom0 packages and qubes-virtgpu-vm-kernel already. Never schedule this test
# on a machine that keeps its installation: the backend hands guest OpenGL to
# dom0's llvmpipe.

use base "installedtest";
use strict;
use testapi;
use networking;

sub run {
    my ($self) = @_;

    # The three values go into shell commands in dom0, inside single quotes.
    # The URL also reaches a shell in sys-net unquoted, since curl_via_netvm's
    # curl() runs "curl $*" there, and an "@" in it makes curl() feed the dom0
    # file named after it to sys-net. So accept only an https URL made of
    # characters that no shell acts on, without "@", a SHA-256 and Qubes qube
    # names (\z, since $ also matches before a trailing newline).
    my $rpm_url = get_required_var('VIRTGPU_CI_RPM_URL');
    die "VIRTGPU_CI_RPM_URL is not an https URL" unless $rpm_url =~ m{\Ahttps://[A-Za-z0-9._:/=,+%-]+\z};
    my $rpm_sha256 = get_required_var('VIRTGPU_CI_RPM_SHA256');
    die "VIRTGPU_CI_RPM_SHA256 is not a SHA-256" unless $rpm_sha256 =~ /\A[0-9a-f]{64}\z/;
    my $templates = get_var('TEST_TEMPLATES', 'fedora-44-gpu');
    die "TEST_TEMPLATES is not a list of qube names" unless $templates =~ /\A[A-Za-z][A-Za-z0-9_.-]{0,30}(?: [A-Za-z][A-Za-z0-9_.-]{0,30})*\z/;

    $self->select_gui_console;
    assert_screen "desktop";
    x11_start_program('xterm');
    send_key('alt-f10');
    curl_via_netvm;

    assert_script_run('set -o pipefail');
    assert_script_run('sudo mkdir -p /etc/qubes-virtgpu-ci && sudo touch /etc/qubes-virtgpu-ci/ci-machine');
    # curl runs in sys-net and qvm-run -p passes its output back, so the
    # redirection writes the file in dom0, where -o would write it in sys-net;
    # -L: release assets redirect to another host
    assert_script_run("curl --proto =https --proto-redir =https -fsSL '$rpm_url' > qubes-virtgpu-ci-llvmpipe.rpm", timeout => 300);
    assert_script_run("echo '$rpm_sha256  qubes-virtgpu-ci-llvmpipe.rpm' | sha256sum --strict -c");
    assert_script_run('rpmkeys -K qubes-virtgpu-ci-llvmpipe.rpm | grep -q ": digests OK\$"');
    # dnf5 takes install's own options, such as --allowerasing, only after it
    assert_script_run('sudo dnf -y --disablerepo="*" install --allowerasing ./qubes-virtgpu-ci-llvmpipe.rpm', timeout => 300);
    assert_script_run('rpm -q qubes-virtgpu-ci-llvmpipe');
    assert_script_run('! rpm -q qubes-virtgpu-dom0');

    # don't let logrotate restart qubesd in the middle of the tests
    assert_script_run('sudo systemctl stop crond');
    # the tests run their own qubesd, as with extra-files/run-tests
    assert_script_run('sudo systemctl stop qubesd');
    my $ret = script_run("sudo env QUBES_TEST_TEMPLATES='$templates' python3 -m unittest -v qubes.tests.integ.virtio_gpu 2>&1 | tee virtio-gpu-tests.log", timeout => 3600);
    assert_script_run('sudo systemctl start qubesd');
    upload_logs('virtio-gpu-tests.log');
    die "virtio-GPU tests timed out" unless defined $ret;
    die "virtio-GPU tests failed (exit code $ret)" if $ret != 0;
    # A skipped test is a failure here: no guest kernel, no render-check or no
    # CI machine all end in "OK (skipped=N)".
    my $log = script_output('cat virtio-gpu-tests.log', timeout => 60);
    die "virtio-GPU tests: no test ran" unless $log =~ /^Ran ([0-9]+) tests? in /m && $1 > 0;
    die "virtio-GPU tests: a test did not pass or was skipped" unless $log =~ /^OK$/m;
}

sub post_fail_hook {
    my ($self) = @_;

    save_screenshot;
    script_run('sudo systemctl start qubesd', timeout => 60);
    script_run('sudo journalctl -b -o short-precise -u "qubes-virtgpu-*" -u "xen-vhost-frontend@*" -u qubesd > virtgpu-units.log', timeout => 60);
    upload_logs('virtgpu-units.log', failok => 1);
    upload_logs('virtio-gpu-tests.log', failok => 1);
    $self->SUPER::post_fail_hook;
};

sub test_flags {
    return { fatal => 0 };
}

1;

# vim: set sw=4 et:
