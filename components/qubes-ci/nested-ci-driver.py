#!/usr/bin/python3
"""Drive the nested dom0 of run-nested-ci-llvmpipe.sh over its e2e.exec
console: wait for E2E_DOM0_READY, run each step as a root script, stop at the
first step that fails, bring the logs back (also after a failed step), power
off. The tests pass only if some ran and none failed or was skipped.

usage: nested-ci-driver.py CONSOLE_SOCKET WORK_DIR TEMPLATE RPM_SHA256"""

import base64
import io
import os
import re
import shlex
import socket
import sys
import tarfile
import time

READY = b"E2E_DOM0_READY"
READY_TIMEOUT = int(os.environ.get("VGCI_READY_TIMEOUT", "900"))
STEP_TIMEOUT_SCALE = float(os.environ.get("VGCI_STEP_TIMEOUT_SCALE", "1"))
# The command text holds the markers split by quotes, so that an echo of the
# command can never be taken for the marker that the command prints.
DONE = "__VGCI_DONE_{}__"
DONE_CMD = '"__VGCI_DONE_""{}__"'
LOGS_BEGIN = "__VGCI_LOGS_BEGIN__"
LOGS_END = "__VGCI_LOGS_END__"
TEMPLATE = re.compile(r"[a-zA-Z][a-zA-Z0-9_.-]{0,30}")

PAYLOAD = r"""
dev=/dev/disk/by-id/virtio-vgcipayload
test -b "$dev"
rm -rf /root/vgci
mkdir -m 0700 /root/vgci
tar -xf "$dev" -C /root/vgci
cd /root/vgci
sha256sum --strict -c SHA256SUMS
[ "$(sha256sum < qubes-virtgpu-ci-llvmpipe-*.rpm | cut -c1-64)" = "{sha}" ]
rpmkeys -K qubes-virtgpu-ci-llvmpipe-*.rpm | tee rpmkeys.txt
grep -q ': digests OK$' rpmkeys.txt
echo NESTED_PAYLOAD_OK
"""
# dnf5 takes a command's own options, such as --allowerasing, only after it
INSTALL = r"""
mkdir -p /etc/qubes-virtgpu-ci
touch /etc/qubes-virtgpu-ci/ci-machine
dnf -y --disablerepo='*' install --allowerasing /root/vgci/qubes-virtgpu-ci-llvmpipe-*.rpm
rpm -q qubes-virtgpu-ci-llvmpipe
if rpm -q qubes-virtgpu-dom0; then echo 'qubes-virtgpu-dom0 is still installed'; exit 1; fi
systemd-analyze verify qubes-virtgpu-xenstore@1.service qubes-virtgpu-host@1.service xen-vhost-frontend@1.service
python3 -c 'import qubes.tests.integ.virtio_gpu'
echo NESTED_INSTALL_OK
"""
INTEG = r"""
cd /root/vgci
systemctl stop qubesd
rc=0
QUBES_TEST_TEMPLATES={template} python3 -m unittest -v qubes.tests.integ.virtio_gpu > integ.log 2>&1 || rc=$?
systemctl start qubesd
tail -n 30 integ.log
exit "$rc"
"""
COLLECT = r"""
mkdir -p /root/vgci
cd /root/vgci
journalctl -b -o short-precise -u 'qubes-virtgpu-*' -u 'xen-vhost-frontend@*' -u qubesd > units.log 2>&1 || :
files=$(ls -d integ.log units.log rpmkeys.txt 2> /dev/null || :)
tar -czf logs.tgz $files
echo "__VGCI_LOGS_""BEGIN__"
base64 -w 76 logs.tgz
echo "__VGCI_LOGS_""END__"
"""
STEPS = (
    ("PAYLOAD", PAYLOAD, 300),
    ("INSTALL", INSTALL, 900),
    ("INTEG", INTEG, 5400),
)


class Console:
    def __init__(self, path, log):
        self.log = log
        deadline = time.monotonic() + 30
        while True:
            try:
                self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                self.sock.connect(path)
                break
            except (FileNotFoundError, ConnectionRefusedError):
                self.sock.close()
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.5)
        self.sock.settimeout(2.0)
        self.buf = b""

    def read_match(self, pattern, timeout):
        """Read until PATTERN matches the output so far: the match, or None
        on a timeout or a closed console"""
        deadline = time.monotonic() + timeout
        while True:
            match = pattern.search(self.buf)
            if match:
                return match
            if time.monotonic() > deadline:
                return None
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                return None
            self.log.write(chunk.decode("utf-8", "replace"))
            self.log.flush()
            self.buf += chunk

    def run(self, label, script, timeout):
        """Run SCRIPT as root with bash -euo pipefail: its exit status (-1 on
        a timeout) and its output"""
        self.buf = b""
        code = base64.b64encode(script.encode()).decode()
        self.sock.sendall(
            "printf '%s' '{}' | base64 -d > /tmp/vgci_{}.sh && bash -euo pipefail"
            " /tmp/vgci_{}.sh; rc=$?; echo {}:$rc\n".format(
                code, label, label, DONE_CMD.format(label)
            ).encode()
        )
        done = re.compile(re.escape(DONE.format(label).encode()) + rb":(\d+)\r?\n")
        match = self.read_match(done, timeout * STEP_TIMEOUT_SCALE)
        return (int(match.group(1)) if match else -1), self.buf.decode("utf-8", "replace")


def verdict(work, summary):
    """0 only if integ.log shows that tests ran and that every one passed:
    unittest prints a bare OK then, and OK (skipped=N) when one skipped"""
    integ = os.path.join(work, "logs", "integ.log")
    if not os.path.isfile(integ):
        summary.write("NESTED_CI_INTEG ran=0 verdict=FAIL (no integ.log)\n")
        return 1
    with open(integ, encoding="utf-8", errors="replace") as f:
        text = f.read()
    ran = re.search(r"^Ran (\d+) tests? in ", text, re.M)
    count = int(ran.group(1)) if ran else 0
    passed = count > 0 and re.search(r"^OK$", text, re.M) is not None
    summary.write("NESTED_CI_INTEG ran={} verdict={}\n".format(count, "PASS" if passed else "FAIL"))
    return 0 if passed else 1


def drive(console, summary, work, template, rpm_sha):
    if not console.read_match(re.compile(re.escape(READY)), READY_TIMEOUT):
        summary.write("NESTED_CI_STEP READY rc=-1 (no E2E_DOM0_READY)\n")
        return 1
    summary.write("NESTED_CI_STEP READY rc=0\n")
    rc = 0
    for label, script, timeout in STEPS:
        body = script.replace("{sha}", rpm_sha).replace("{template}", shlex.quote(template))
        step_rc, _ = console.run(label, body, timeout)
        summary.write("NESTED_CI_STEP {} rc={}\n".format(label, step_rc))
        summary.flush()
        if step_rc != 0:
            rc = step_rc
            break
    collect_rc, collected = console.run("COLLECT", COLLECT, 300)
    summary.write("NESTED_CI_STEP COLLECT rc={}\n".format(collect_rc))
    if LOGS_BEGIN in collected and LOGS_END in collected:
        data = collected.split(LOGS_BEGIN, 1)[1].split(LOGS_END, 1)[0]
        blob = base64.b64decode("".join(data.split()))
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
            tar.extractall(os.path.join(work, "logs"), filter="data")
    if rc == 0:
        rc = collect_rc or verdict(work, summary)
    return rc


def main(sock_path, work, template, rpm_sha):
    if not re.fullmatch(r"[0-9a-f]{64}", rpm_sha):
        raise SystemExit("RPM_SHA256 must be 64 hex digits")
    if not TEMPLATE.fullmatch(template):
        raise SystemExit("TEMPLATE must be a qube name")
    with open(os.path.join(work, "logs", "console.log"), "a", encoding="utf-8") as log, open(
        os.path.join(work, "summary.txt"), "a", encoding="ascii"
    ) as summary:
        console = Console(sock_path, log)
        try:
            return drive(console, summary, work, template, rpm_sha)
        finally:
            try:
                console.sock.sendall(b"qvm-shutdown --all --wait --timeout 120 || :; sync; poweroff\n")
            except OSError as err:
                summary.write("NESTED_CI_POWEROFF not sent: {}\n".format(err))


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    sys.exit(main(*sys.argv[1:]))
