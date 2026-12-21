#!/usr/bin/env bash
# Tests of openqa_virtio_gpu.pm with TEST DOUBLES of openQA's testapi,
# networking and installedtest modules: the module is loaded as os-autoinst
# loads a test module, its run() is called with good and hostile variables,
# and the doubles record each action it takes and each command it would run
# in dom0, answering with a given exit status and test log. One case then runs
# the download and checksum commands in bash behind the curl() function that
# curl_via_netvm puts in dom0's shell, with a qvm-run double that runs the
# sys-net side through sh in another directory. No openQA, no dom0. Needs perl.
# Prints one PASS or FAIL line per case and OPENQA_MODULE_TESTS pass=N fail=M.
set -euo pipefail
here=$(dirname "$(realpath "$0")")
t=$(mktemp -d /tmp/vgci-openqa-test.XXXXXX)
trap 'rm -rf "$t"' EXIT
mkdir "$t/dom0-bin" "$t/sys-net-bin"
# curl() as curl_via_netvm writes it (openqa-tests-qubesos lib/networking.pm,
# last changed in a897df0ee6e66fada5ad83959b2931d9c5a190ec, read 2026-12-18)
cat > "$t/curl-wrapper.sh" << 'EOF'
curl() {
    local allargs="$*"
    local inputfile
    if [[ "$allargs" = *"@"* ]]; then
        inputfile=${allargs#*@}
        inputfile=${inputfile%% *}
        allargs=${allargs/@$inputfile/@-}
    fi

    if [ -n "$inputfile" ]; then
        qvm-run --no-gui -p sys-net "curl --max-time 15 $allargs" <$inputfile
    else
        qvm-run --no-gui -p sys-net "curl $allargs"
    fi
}
EOF
cat > "$t/dom0-bin/qvm-run" << 'EOF'
#!/usr/bin/env bash
[ "$#" -eq 4 ] && [ "$1" = --no-gui ] && [ "$2" = -p ] && [ "$3" = sys-net ] || { echo "qvm-run double: $*" >&2; exit 2; }
cd "$T/sys-net" && PATH="$T/sys-net-bin:$PATH" exec sh -c "$4"
EOF
cat > "$t/sys-net-bin/curl" << 'EOF'
#!/bin/sh
printf '%s\n' "$@" > "$T/sys-net/curl-args"
out=
while [ "$#" -gt 0 ]; do
    case $1 in -o | --output) out=$2; shift ;; esac
    shift
done
if [ -n "$out" ]; then printf 'CI package\n' > "$out"; else printf 'CI package\n'; fi
EOF
chmod +x "$t/dom0-bin/qvm-run" "$t/sys-net-bin/curl"
T=$t PACKAGE_SHA256=$(printf 'CI package\n' | sha256sum | cut -d' ' -f1)
export T PACKAGE_SHA256
cat > "$t/testapi.pm" << 'EOF'
package testapi;
use strict;
use warnings;
use Exporter 'import';
our @EXPORT = qw(get_var get_required_var assert_script_run script_run script_output assert_screen
                 x11_start_program send_key upload_logs save_screenshot);
our (%vars, @commands, $log, $ret);
sub get_var { my ($name, $default) = @_; return exists $vars{$name} ? $vars{$name} : $default; }
sub get_required_var { my ($name) = @_; die "no $name\n" unless exists $vars{$name}; return $vars{$name}; }
sub assert_script_run { push @commands, $_[0]; return; }
sub script_run { push @commands, $_[0]; return $ret; }
sub script_output { push @commands, $_[0]; return $log; }
sub assert_screen { push @commands, "assert_screen $_[0]"; return; }
sub x11_start_program { push @commands, "x11_start_program $_[0]"; return; }
sub send_key { push @commands, "send_key $_[0]"; return; }
sub upload_logs { return; }
sub save_screenshot { return; }
1;
EOF
cat > "$t/networking.pm" << 'EOF'
package networking;
use strict;
use warnings;
use Exporter 'import';
our @EXPORT = qw(curl_via_netvm);
sub curl_via_netvm { push @testapi::commands, 'curl_via_netvm'; return; }
1;
EOF
cat > "$t/installedtest.pm" << 'EOF'
package installedtest;
use strict;
use warnings;
sub select_gui_console { push @testapi::commands, 'select_gui_console'; return; }
sub post_fail_hook { return; }
1;
EOF
cat > "$t/run.pl" << 'EOF'
use strict;
use warnings;
use testapi ();
my $module = shift @ARGV;
eval "package openqa_virtio_gpu; require \$module; 1" or die $@;
my ($pass, $fail) = (0, 0);
my $url = 'https://github.com/faycalbaklouti/graphics-virtualization/releases/download/ci-1/qubes-virtgpu-ci-llvmpipe-1.0-1.fc41.x86_64.rpm';
my $odd_url = 'https://example.org:8443/ci/a=b,c+d%20e/qubes-virtgpu-ci-llvmpipe_1.0-1.rpm';
my $sha = 'ab' x 32;
my $ok_log = "test_000_device_in_opted_in_qube (qubes.tests.integ.virtio_gpu.TC_00_VirtioGPU_fedora-44-gpu) ... ok\n\n"
    . "Ran 18 tests in 412.1s\n\nOK\n";

sub slurp {
    my ($path) = @_;
    open(my $f, '<', $path) or return "(no $path)";
    local $/;
    return scalar <$f>;
}

# The module's download and checksum commands, run in bash in a directory
# that stands for dom0, behind curl() once curl_via_netvm has run: '' if the
# checksum passes there, sys-net keeps no package, and sys-net's curl got the
# URL as one unchanged argument.
sub in_dom0 {
    my ($want_url, @commands) = @_;
    my ($wrapper) = grep { $commands[$_] eq 'curl_via_netvm' } 0 .. $#commands;
    my @run = grep { $commands[$_] =~ /^curl |sha256sum --strict -c$/ } 0 .. $#commands;
    return 'no download and checksum after curl_via_netvm' unless defined $wrapper && @run == 2 && $wrapper < $run[0];
    system('rm', '-rf', "$ENV{T}/dom0", "$ENV{T}/sys-net") == 0 or die "rm failed\n";
    for my $dir ("$ENV{T}/dom0", "$ENV{T}/sys-net") {
        mkdir($dir) or die "$dir: $!\n";
    }
    open(my $fh, '>', "$ENV{T}/dom0.sh") or die "$!\n";
    print $fh "set -eo pipefail\n. \"\$T/curl-wrapper.sh\"\n", map { "$commands[$_]\n" } @run;
    close($fh) or die "$!\n";
    if (system('bash', '-c', 'cd "$T/dom0" && PATH="$T/dom0-bin:$PATH" bash "$T/dom0.sh" > "$T/dom0.log" 2>&1') != 0) {
        return 'the commands failed in dom0: ' . slurp("$ENV{T}/dom0.log");
    }
    return 'sys-net kept the package' if -e "$ENV{T}/sys-net/qubes-virtgpu-ci-llvmpipe.rpm";
    my $args = slurp("$ENV{T}/sys-net/curl-args");
    my $want = join('', map { "$_\n" } '--proto', '=https', '--proto-redir', '=https', '-fsSL', $want_url);
    return $args eq $want ? '' : "sys-net's curl got: $args";
}

sub case {
    my ($name, $vars, %want) = @_;
    %testapi::vars = (VIRTGPU_CI_RPM_URL => $url, VIRTGPU_CI_RPM_SHA256 => $sha, %$vars);
    @testapi::commands = ();
    $testapi::log = exists $want{log} ? $want{log} : $ok_log;
    $testapi::ret = exists $want{ret} ? $want{ret} : 0;
    my $died = eval { bless({}, 'openqa_virtio_gpu')->run(); 1 } ? '' : ($@ || 'died');
    my $commands = join("\n", @testapi::commands);
    my $why = ($want{dies} ? $died !~ $want{dies} : $died ne '') ? "died '$died'" : '';
    $why ||= 'a command is missing' if $want{ran} && $commands !~ $want{ran};
    $why ||= 'a forbidden command ran' if $want{never} && $commands =~ $want{never};
    $why ||= 'acted before refusing' if $want{untouched} && @testapi::commands;
    $why ||= in_dom0($want{in_dom0}, @testapi::commands) if $want{in_dom0};
    if ($why) {
        $why =~ s/\n/ /g;
        print "FAIL $name: $why; commands: " . join(' | ', @testapi::commands) . "\n";
        $fail++;
    } else {
        print "PASS $name\n";
        $pass++;
    }
}

case('accepted values: curl -L over https only, its output redirected to the file in dom0',
     {}, ran => qr/^curl --proto =https --proto-redir =https -fsSL '\Q$url\E' > qubes-virtgpu-ci-llvmpipe\.rpm$/m,
     never => qr/^curl .*\s-(?:o|-output)\b/m);
case('dnf gets --allowerasing after install, where dnf5 takes it', {},
     ran => qr/^sudo dnf -y --disablerepo="\*" install --allowerasing \.\/qubes-virtgpu-ci-llvmpipe\.rpm$/m);
case('the package reaches dom0 through curl_via_netvm, and the URL reaches sys-net unchanged',
     {VIRTGPU_CI_RPM_URL => $odd_url, VIRTGPU_CI_RPM_SHA256 => $ENV{PACKAGE_SHA256}}, in_dom0 => $odd_url);
case('accepted values: the default template', {}, ran => qr/QUBES_TEST_TEMPLATES='fedora-44-gpu' python3 -m unittest/);
case('accepted values: two templates', {TEST_TEMPLATES => 'fedora-44-gpu debian-13-gpu'},
     ran => qr/QUBES_TEST_TEMPLATES='fedora-44-gpu debian-13-gpu' /);
case('URL with a quote refused before any action', {VIRTGPU_CI_RPM_URL => "https://example.org/x.rpm'; touch /tmp/pwned; '"},
     dies => qr/not an https URL/, untouched => 1);
case('URL ending in a newline refused', {VIRTGPU_CI_RPM_URL => "$url\n"}, dies => qr/not an https URL/, untouched => 1);
case('http URL refused', {VIRTGPU_CI_RPM_URL => 'http://example.org/qubes-virtgpu-ci-llvmpipe.rpm'},
     dies => qr/not an https URL/, untouched => 1);
# what sys-net's shell would act on, and the "@" that makes curl() read a dom0 file
for my $bad ('x.rpm;id', '$(id).rpm', '`id`.rpm', '@/etc/passwd', 'x.rpm&id', 'x.rpm|id', 'x.rpm#frag', 'x.rpm?a=b',
             '*.rpm', '[x].rpm', '~root/x.rpm', 'x.rpm!', 'x.rpm>y', 'x\\y.rpm', 'x .rpm', "x\t.rpm", '"x".rpm') {
    (my $shown = $bad) =~ s/\t/\\t/g;
    case("URL with $shown refused before any action", {VIRTGPU_CI_RPM_URL => "https://example.org/$bad"},
         dies => qr/not an https URL/, untouched => 1);
}
case('SHA-256 ending in a newline refused', {VIRTGPU_CI_RPM_SHA256 => "$sha\n"}, dies => qr/not a SHA-256/, untouched => 1);
case('template list with a quote refused before any action', {TEST_TEMPLATES => "fedora-44-gpu'; reboot; '"},
     dies => qr/not a list of qube names/, untouched => 1);
case('template list with a leading space refused', {TEST_TEMPLATES => ' fedora-44-gpu'}, dies => qr/not a list of qube names/,
     untouched => 1);
case('all tests skipped is a failure', {}, log => "Ran 9 tests in 1.0s\n\nOK (skipped=9)\n", dies => qr/did not pass or was skipped/);
case('one test skipped is a failure', {}, log => "Ran 9 tests in 1.0s\n\nOK (skipped=1)\n", dies => qr/did not pass or was skipped/);
case('no test ran is a failure', {}, log => "\nRan 0 tests in 0.000s\n\nOK\n", dies => qr/no test ran/);
case('a failed test with exit status 0 is a failure', {}, log => "Ran 18 tests in 4.2s\n\nFAILED (failures=1)\n",
     dies => qr/did not pass or was skipped/);
case('exit status 1 is a failure', {}, ret => 1, dies => qr/exit code 1/);
case('a timeout is a failure', {}, ret => undef, dies => qr/timed out/);
print "OPENQA_MODULE_TESTS pass=$pass fail=$fail\n";
exit($fail ? 1 : 0);
EOF
perl -I"$t" "$t/run.pl" "$here/../openqa_virtio_gpu.pm"
