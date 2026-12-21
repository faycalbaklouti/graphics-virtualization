import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "privacy-scan.py"
loader = importlib.machinery.SourceFileLoader("privacy_scan", str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
scan = importlib.util.module_from_spec(spec)
loader.exec_module(scan)


def dotted(*parts):
    return ".".join(str(p) for p in parts)


# Addresses and secrets are assembled at run time, so this file holds none.
OVH, AWS, EC2, SHOT, XEN_VERSION = dotted(51, 83, 12, 34), dotted(54, 12, 34, 56), dotted(52, 14, 88, 12), \
    dotted(198, 244, 1, 2), dotted(4, 19, 6, 1)
SECRETS = {
    "aws-resource-id": "i-" + "0123456789abcdef0",
    "aws-access-key": "AKIA" + "ABCDEFGHIJKLMNOP",
    "private-key": "-----BEGIN " + "PRIVATE KEY-----",
    "pgp-private-key": "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----",
    "github-token": "ghp_" + "a1B2" * 9,
    "slack-token": "xoxb-" + "1234567890-abc",
    "matrix-token": "syt_" + "Zm9vYmFyYmF6cXV4cXV1" * 2,
}


@unittest.skipUnless(shutil.which("git"), "needs git")
class ScanTests(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="privacy-scan-")
        self.addCleanup(shutil.rmtree, self.repo)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        side = tempfile.mkdtemp(prefix="privacy-scan-exceptions-")
        self.addCleanup(shutil.rmtree, side)
        self.exceptions = os.path.join(side, "exceptions.txt")
        self.listed("")

    def listed(self, text):
        with open(self.exceptions, "w", encoding="utf-8") as f:
            f.write(text)

    def run_scan(self, text, env=None):
        with open(os.path.join(self.repo, "f.txt"), "w", encoding="utf-8") as f:
            f.write(text)
        subprocess.run(["git", "-C", self.repo, "add", "-A"], check=True)
        out = io.StringIO()
        with mock.patch.object(scan, "EXCEPTIONS", self.exceptions, create=True), mock.patch.dict(os.environ, env or {}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = scan.main(["privacy-scan.py", self.repo])
        return rc, out.getvalue()

    def test_addresses_in_names_and_after_project_words_are_findings(self):
        for text in ("host ovh-" + OVH, "aws-" + AWS, EC2 + "-ec2", "shot-" + SHOT + ".png", "xen host " + AWS,
                     "mesa build on " + OVH, "dnf5 " + OVH, "Xen " + XEN_VERSION, "version  is " + OVH):
            shape = text
            for value in (OVH, AWS, EC2, SHOT, XEN_VERSION):
                shape = shape.replace(value, "<a>")
            with self.subTest(shape=shape):
                rc, out = self.run_scan(text + "\n")
                self.assertEqual(rc, 1, out)
                self.assertIn("f.txt:1 ipv4-address", out)
                for value in (OVH, AWS, EC2, SHOT, XEN_VERSION):
                    self.assertNotIn(value, out)

    def test_a_naming_word_on_the_line_before_makes_no_version(self):
        for text in ("version:\n" + AWS, "libfoo = \n" + AWS + "-1", "§\n" + AWS, "(virtio 1.3,\n" + AWS + ")"):
            with self.subTest(shape=text.replace(AWS, "<a>")):
                rc, out = self.run_scan(text + "\n")
                self.assertEqual(rc, 1, out)
                self.assertIn("f.txt:2 ipv4-address", out)

    def test_versions_with_a_release_or_a_naming_word_are_not(self):
        for text in ("mesa-dri-drivers-1.2.3.4-1.fc41.x86_64.rpm", "requires libdnf5(x86-64) = 5.2.18.0-1.fc44",
                     "libfoo >= 1.2.3.4-2", "Vulkan conformance=1.4.0.0", "Version 1.2.3.4", "virtio 1.3 section 2.1.2.1",
                     "violating Virtio 1.3 §2.1.2.1", "(virtio 1.3, 2.1.2.1)", "dhcp 192.168.1.10, qube 10.137.0.5"):
            with self.subTest(text=text):
                rc, out = self.run_scan(text + "\n")
                self.assertEqual(rc, 0, out)

    def test_a_listed_record_version_stays_listed_only_on_its_line(self):
        digest = hashlib.sha256(XEN_VERSION.encode()).hexdigest()
        self.listed("# comment\n{}  f.txt:2  a corrupted Xen version string quoted in a review\n".format(digest))
        self.assertEqual(self.run_scan("review\nCorrupted `Xen " + XEN_VERSION + "` string\n")[0], 0)
        rc, out = self.run_scan("review\n\nCorrupted `Xen " + XEN_VERSION + "` string\n")
        self.assertEqual(rc, 1)
        self.assertIn("f.txt:3 ipv4-address", out)
        self.assertEqual(self.run_scan("review\nCorrupted `Xen " + dotted(4, 19, 6, 2) + "` string\n")[0], 1)

    def test_a_malformed_exceptions_file_is_an_error(self):
        for text in ("nothex f.txt:1 why\n", "{} f.txt why\n".format("a" * 64), "{} f.txt:1\n".format("a" * 64)):
            with self.subTest(text=text):
                self.listed(text)
                rc, out = self.run_scan("nothing here\n")
                self.assertEqual(rc, 2, out)
                self.assertIn(self.exceptions + ":1: not SHA256 FILE:LINE REASON", out)

    def test_secrets_and_denylisted_values_are_findings_without_their_text(self):
        for rule, value in SECRETS.items():
            with self.subTest(rule=rule):
                rc, out = self.run_scan("x = '{}'\n".format(value))
                self.assertEqual(rc, 1, out)
                self.assertIn("f.txt:1 " + rule, out)
                self.assertNotIn(value, out)
        host = "lab" + "host" + "-17"
        rc, out = self.run_scan("ssh " + host.upper() + "\n", env={"PRIVACY_DENYLIST": "\n" + host + "\n"})
        self.assertEqual(rc, 1, out)
        self.assertIn("f.txt:1 denylist-1", out)
        self.assertNotIn(host, out.lower())


if __name__ == "__main__":
    unittest.main()
