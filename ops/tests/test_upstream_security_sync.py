import contextlib
import datetime
import glob
import gzip
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "upstream-security-sync.py"
loader = importlib.machinery.SourceFileLoader("upstream_security_sync", str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
sync = importlib.util.module_from_spec(spec)
loader.exec_module(sync)

PACKAGE = """<package type="rpm"><name>{name}</name><arch>x86_64</arch>
<version epoch="{epoch}" ver="{ver}" rel="{rel}"/></package>"""


@unittest.skipUnless(shutil.which("gpg") and shutil.which("gpgv"), "needs gpg and gpgv")
class SyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="uss-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.gnupg = os.path.join(self.tmp, "g")
        os.mkdir(self.gnupg, 0o700)
        self.addCleanup(subprocess.run, ["gpgconf", "--kill", "gpg-agent"], env=dict(os.environ, GNUPGHOME=self.gnupg),
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        self.fpr = self.new_key("test repository key")
        self.key = os.path.join(self.tmp, "key.asc")
        with open(self.key, "wb") as f:
            f.write(self.run_gpg("--armor", "--export", self.fpr))
        self.queue = os.path.join(self.tmp, "queue")

    def run_gpg(self, *args):
        env = dict(os.environ, GNUPGHOME=self.gnupg)
        return subprocess.run(["gpg", "--batch", "--quiet", *args], env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, check=True).stdout

    def new_key(self, uid):
        self.run_gpg("--passphrase", "", "--quick-gen-key", uid, "ed25519", "sign", "never")
        for line in self.run_gpg("--with-colons", "--list-keys", uid).decode().splitlines():
            if line.startswith("fpr:"):
                return line.split(":")[9]
        raise AssertionError("no fingerprint")

    def repo(self, name, packages, revision=None, sign_with=None, prolog="", repomd_prolog="",
             href="repodata/p-primary.xml.gz", data=None):
        base = os.path.join(self.tmp, name)
        os.makedirs(os.path.join(base, "repodata"), exist_ok=True)
        body = "".join(PACKAGE.format(name=n, epoch=e, ver=v, rel=r) for n, e, v, r in packages)
        xml = ('<?xml version="1.0"?>{}<metadata xmlns="http://linux.duke.edu/metadata/common" packages="{}">{}'
               "</metadata>").format(prolog, len(packages), body).encode()
        if href.endswith(".zst"):
            primary = subprocess.run(["zstd", "-q", "-c"], input=xml, stdout=subprocess.PIPE, check=True).stdout
        else:
            primary = gzip.compress(xml)
        with open(os.path.normpath(os.path.join(base, href)), "wb") as f:
            f.write(primary)
        if data is None:
            data = '<data type="primary"><checksum type="sha256">{}</checksum><location href="{}"/></data>'.format(
                hashlib.sha256(primary).hexdigest(), href)
        repomd = ('<?xml version="1.0"?>{}<repomd xmlns="http://linux.duke.edu/metadata/repo">'
                  "<revision>{}</revision>{}</repomd>").format(
            repomd_prolog, int(revision if revision is not None else time.time()), data)
        with open(os.path.join(base, "repodata", "repomd.xml"), "w", encoding="utf-8") as f:
            f.write(repomd)
        self.run_gpg("--yes", "--armor", "--detach-sign", "-u", sign_with or self.fpr, "-o",
                     os.path.join(base, "repodata", "repomd.xml.asc"), os.path.join(base, "repodata", "repomd.xml"))
        return base

    def official(self, xen_rel="8.fc41", channel="security-testing", **kwargs):
        self.repo("current", [("xen-hypervisor", "2001", "4.19.6", "7.fc41"), ("qubes-gui-dom0", "0", "4.3.20", "1.fc41")])
        self.repo(channel, [("xen-hypervisor", "2001", "4.19.6", xen_rel)], **kwargs)

    def lab(self):
        return self.repo("lab", [
            ("xen-hypervisor", "2001", "4.19.6", "7.virtgpulab4.fc41"),
            ("qubes-virtgpu-manager", "0", "1.0", "6.fc41"),
        ])

    def run_sync(self, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = sync.main([
                "--qubes-url", os.path.join(self.tmp, "{channel}"), "--qubes-key", self.key, "--qubes-fpr", self.fpr,
                "--lab-repo", os.path.join(self.tmp, "lab"), "--lab-key", self.key, "--lab-fpr", self.fpr,
                "--queue", self.queue, *extra,
            ])
        return rc, out.getvalue()

    def test_behind_lab_build_is_queued_once(self):
        self.official()
        self.lab()
        rc, out = self.run_sync()
        self.assertEqual(rc, 10, out)
        self.assertIn("STALE xen-hypervisor: lab 2001:4.19.6-7.virtgpulab4.fc41, official 2001:4.19.6-8.fc41 in security-testing", out)
        items = os.listdir(self.queue)
        self.assertEqual(items, ["xen-hypervisor-2001_4.19.6-8.fc41.json"])
        with open(os.path.join(self.queue, items[0]), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["channel"], "security-testing")
        rc, out = self.run_sync()
        self.assertEqual(rc, 10)
        self.assertIn("queued=0", out)

    def test_same_base_is_not_behind(self):
        self.official(xen_rel="7.fc41")
        self.lab()
        rc, out = self.run_sync()
        self.assertEqual(rc, 0, out)
        self.assertIn("UPSTREAM_SECURITY_SYNC stale=0 queued=0 warnings=0", out)
        self.assertFalse(os.path.exists(self.queue))

    def test_unsigned_tampered_or_foreign_metadata_is_an_error(self):
        self.official()
        self.lab()
        other = self.new_key("other key")
        cases = {
            "tampered repomd": lambda: self.append("security-testing/repodata/repomd.xml", b" "),
            "primary changed": lambda: self.append("security-testing/repodata/p-primary.xml.gz", b"x"),
            "signed by another key": lambda: self.official(sign_with=other),
        }
        for name, damage in cases.items():
            with self.subTest(name=name):
                self.official()
                damage()
                rc, out = self.run_sync()
                self.assertEqual(rc, 1, out)
                self.assertFalse(os.path.exists(self.queue))
        self.official()
        os.unlink(os.path.join(self.tmp, "security-testing/repodata/repomd.xml.asc"))
        self.assertEqual(self.run_sync()[0], 1)

    def append(self, rel, data):
        with open(os.path.join(self.tmp, rel), "ab") as f:
            f.write(data)

    def test_hostile_signed_metadata_is_an_error(self):
        self.lab()
        xen = [("xen-hypervisor", "2001", "4.19.6", "8.fc41")]
        cases = {
            "document type in primary": dict(prolog='<!DOCTYPE metadata [<!ENTITY rel "8.fc41">]>',
                                             packages=[("xen-hypervisor", "2001", "4.19.6", "&rel;")]),
            "document type in repomd.xml": dict(repomd_prolog='<!DOCTYPE repomd [<!ENTITY x "y">]>'),
            "primary outside repodata": dict(href="../outside-primary.xml.gz"),
            "no primary location": dict(data='<data type="primary"><checksum type="sha256">{}</checksum></data>'.format("0" * 64)),
            "no primary checksum": dict(data='<data type="primary"><location href="repodata/p-primary.xml.gz"/></data>'),
            "release with slashes": dict(packages=[("xen-hypervisor", "2001", "4.19.6", "8/../../../escaped")]),
            "epoch not a number": dict(packages=[("xen-hypervisor", "x", "4.19.6", "8.fc41")]),
        }
        for name, kwargs in cases.items():
            with self.subTest(name=name):
                packages = kwargs.pop("packages", xen)
                self.repo("current", [("xen-hypervisor", "2001", "4.19.6", "7.fc41")])
                self.repo("security-testing", packages, **kwargs)
                rc, out = self.run_sync()
                self.assertEqual(rc, 1, out)
                self.assertFalse(os.path.exists(self.queue))
                self.assertEqual(glob.glob(os.path.join(self.tmp, "**", "escaped*"), recursive=True), [])
                shutil.rmtree(os.path.join(self.tmp, "security-testing"))

    def test_primary_location_must_name_a_file_in_repodata(self):
        self.lab()
        self.repo("current", [("xen-hypervisor", "2001", "4.19.6", "7.fc41")])
        for href in ("repodata/..", "repodata/."):
            with self.subTest(href=href):
                data = '<data type="primary"><checksum type="sha256">{}</checksum><location href="{}"/></data>'.format(
                    "0" * 64, href)
                self.repo("security-testing", [("xen-hypervisor", "2001", "4.19.6", "8.fc41")], data=data)
                rc, out = self.run_sync()
                self.assertEqual(rc, 1, out)
                self.assertIn("names no primary metadata under repodata/", out)

    def test_a_queue_that_cannot_take_an_item_is_an_error(self):
        self.official()
        self.lab()
        outside = os.path.join(self.tmp, "outside.json")

        def queue_is_a_file():
            open(self.queue, "w", encoding="utf-8").close()

        def item_links_out_of_the_queue():
            os.mkdir(self.queue)
            os.symlink(outside, os.path.join(self.queue, "xen-hypervisor-2001_4.19.6-8.fc41.json"))

        for make in (queue_is_a_file, item_links_out_of_the_queue):
            with self.subTest(case=make.__name__):
                make()
                rc, out = self.run_sync()
                self.assertEqual(rc, 1, out)
                self.assertIn("upstream-security-sync: ", out)
                self.assertFalse(os.path.exists(outside))
                if os.path.isdir(self.queue):
                    shutil.rmtree(self.queue)
                else:
                    os.unlink(self.queue)

    def test_primary_larger_than_the_cap_uncompressed_is_an_error(self):
        self.lab()
        self.repo("current", [("xen-hypervisor", "2001", "4.19.6", "7.fc41")])
        many = [("filler-{}".format(i), "0", "1.0", "1.fc41") for i in range(40)]
        hrefs = ["repodata/p-primary.xml.gz"] + (["repodata/p-primary.xml.zst"] if shutil.which("zstd") else [])
        for href in hrefs:
            with self.subTest(href=href):
                self.repo("security-testing", [("xen-hypervisor", "2001", "4.19.6", "8.fc41")] + many, href=href)
                with mock.patch.object(sync, "MAX_XML", 2048, create=True):
                    rc, out = self.run_sync()
                self.assertEqual(rc, 1, out)
                self.assertIn("larger than 2048 bytes uncompressed", out)
                rc, out = self.run_sync()
                self.assertEqual(rc, 10, out)

    def test_new_item_hook_gets_the_path(self):
        self.official()
        self.lab()
        marker = os.path.join(self.tmp, "hook.txt")
        hook = "import sys; open(sys.argv[1], 'a').write(sys.argv[2] + chr(10))"
        self.run_sync("--on-new-item", sys.executable, "-c", hook, marker)
        self.run_sync("--on-new-item", sys.executable, "-c", hook, marker)
        with open(marker, encoding="utf-8") as f:
            self.assertEqual([os.path.basename(p) for p in f.read().split()], ["xen-hypervisor-2001_4.19.6-8.fc41.json"])

    def test_old_metadata_warns(self):
        old = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=30)).timestamp()
        self.official(xen_rel="7.fc41", revision=old)
        self.lab()
        rc, out = self.run_sync("--report", os.path.join(self.tmp, "r.json"))
        self.assertEqual(rc, 0)
        self.assertIn("WARNING security-testing metadata revision", out)
        with open(os.path.join(self.tmp, "r.json"), encoding="utf-8") as f:
            report = json.load(f)
        self.assertEqual(report["lab"]["xen-hypervisor"], "2001:4.19.6-7.virtgpulab4.fc41")
        self.assertEqual(report["official"]["current"]["tracked"]["xen-hypervisor"], "2001:4.19.6-7.fc41")


if __name__ == "__main__":
    unittest.main()
