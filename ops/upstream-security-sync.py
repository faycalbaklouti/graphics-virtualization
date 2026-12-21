#!/usr/bin/python3
"""Find official Qubes OS R4.3 dom0 updates that the lab's rebuilds are behind.

Reads the signed repository metadata of Qubes OS R4.3 dom0 (current and
security-testing by default) and of the lab's dom0 repository, compares the
newest official build of each rebuilt package (Xen, kernel-latest, libvirt,
qubes-core-dom0) with the official build that the lab's newest rebuild was
made from, and queues a rebuild for each one that is behind (Qubes issue
8972 asks for kernel fixes in security-testing within a day). Each
repomd.xml must carry a good signature by its pinned key, and each primary
metadata file must match the checksum in it, before anything is parsed. Even
signed metadata is read defensively: no document type (so no entity), at
most MAX_XML bytes uncompressed, primary metadata under repodata/, and
versions of RPM's characters only.

Exit status: 0 no lab build is behind, 10 at least one is (queued), 1 error.
"""

import argparse
import datetime
import gzip
import hashlib
import io
import json
import lzma
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import xml.parsers.expat
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "components" / "qubes-virtgpu-manager"))
from qubes_virtgpu_manager import upstream  # noqa: E402

QUBES_URL = "https://yum.qubes-os.org/r4.3/{channel}/dom0/fc41/"
QUBES_KEY = HERE.parent / "components/r43-dom0-packages/builder/RPM-GPG-KEY-qubes-4.3-primary"
QUBES_FPR = "F3FA3F99D6281F7B3A3E5E871C3D9B627F3FADA4"
LAB_URL = "https://github.com/faycalbaklouti/qubes-virtgpu-rpm/raw/main/r4.3/dom0-fc41/"
LAB_FPR = "DCC9B9590A63C23AA334D414D7C22BBA30E4355C"
NS = {"repo": "http://linux.duke.edu/metadata/repo", "common": "http://linux.duke.edu/metadata/common"}
MAX_PRIMARY = 256 * 1024 * 1024
MAX_XML = 512 * 1024 * 1024
STALE_METADATA = datetime.timedelta(days=7)
LOCATION = re.compile(r"repodata/[A-Za-z0-9][A-Za-z0-9._-]*")
EPOCH = re.compile(r"[0-9]+")
VERSION = re.compile(r"[A-Za-z0-9._+~^]+")


class SyncError(Exception):
    pass


class _FirstElement(Exception):
    pass


def refuse_doctype(data, where):
    """Accept XML only if its prolog declares no document type, the only place
    where entities can be declared"""
    parser = xml.parsers.expat.ParserCreate()

    def doctype(*_):
        raise SyncError("{} declares a document type".format(where))

    def first_element(*_):
        raise _FirstElement

    parser.StartDoctypeDeclHandler = doctype
    parser.StartElementHandler = first_element
    try:
        parser.Parse(data, True)
    except _FirstElement:
        return
    except xml.parsers.expat.ExpatError as err:
        raise SyncError("{} is not XML: {}".format(where, err)) from err
    raise SyncError("{} has no element".format(where))


def fetch(base, name, limit=16 * 1024 * 1024):
    url = base.rstrip("/") + "/" + name
    if "://" not in url:
        url = Path(url).resolve().as_uri()
    try:
        with urllib.request.urlopen(url, timeout=120) as resp:
            data = resp.read(limit + 1)
    except OSError as err:
        raise SyncError("cannot fetch {}: {}".format(url, err)) from err
    if len(data) > limit:
        raise SyncError("{} is larger than {} bytes".format(url, limit))
    return data


def check_signature(data, signature, key_file, fingerprint):
    with tempfile.TemporaryDirectory() as tmp:
        keyring = os.path.join(tmp, "keyring.gpg")
        with open(key_file, "rb") as key, open(keyring, "wb") as out:
            subprocess.run(["gpg", "--batch", "--quiet", "--dearmor"], stdin=key, stdout=out, check=True)
        for name, content in (("data", data), ("data.asc", signature)):
            with open(os.path.join(tmp, name), "wb") as f:
                f.write(content)
        proc = subprocess.run(
            ["gpgv", "--status-fd", "1", "--keyring", keyring, os.path.join(tmp, "data.asc"), os.path.join(tmp, "data")],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            check=False,
        )
    valid = "[GNUPG:] VALIDSIG {} ".format(fingerprint)
    if proc.returncode != 0 or not any(line.startswith(valid) for line in proc.stdout.splitlines()):
        raise SyncError("repomd.xml has no good signature by {}".format(fingerprint))


def decompress(name, data):
    """DATA uncompressed, MAX_XML bytes at most"""
    limit = MAX_XML
    try:
        if name.endswith(".zst"):
            if not shutil.which("zstd"):
                raise SyncError("zstd is needed to read " + name)
            with tempfile.TemporaryFile() as src:
                src.write(data)
                src.seek(0)
                with subprocess.Popen(["zstd", "-dcq"], stdin=src, stdout=subprocess.PIPE) as proc:
                    out = proc.stdout.read(limit + 1)
                    if len(out) > limit:
                        proc.kill()
                    rc = proc.wait()
            if len(out) <= limit and rc != 0:
                raise SyncError("zstd cannot read {} (exit {})".format(name, rc))
        elif name.endswith(".gz"):
            out = gzip.GzipFile(fileobj=io.BytesIO(data)).read(limit + 1)
        elif name.endswith(".xz"):
            out = lzma.LZMAFile(io.BytesIO(data)).read(limit + 1)
        else:
            out = data
    except (OSError, EOFError, lzma.LZMAError) as err:
        raise SyncError("cannot uncompress {}: {}".format(name, err)) from err
    if len(out) > limit:
        raise SyncError("{} is larger than {} bytes uncompressed".format(name, limit))
    return out


def read_repo(base, key_file, fingerprint):
    """The signed revision of the repository at BASE and the EVRs of the
    tracked packages in it"""
    repomd = fetch(base, "repodata/repomd.xml")
    check_signature(repomd, fetch(base, "repodata/repomd.xml.asc"), key_file, fingerprint)
    refuse_doctype(repomd, "repomd.xml of " + base)
    root = ET.fromstring(repomd)
    revision = root.findtext("repo:revision", default="", namespaces=NS)
    primary = root.find("repo:data[@type='primary']", NS)
    location = primary.find("repo:location", NS) if primary is not None else None
    checksum = primary.find("repo:checksum", NS) if primary is not None else None
    href = location.get("href", "") if location is not None else ""
    digest = (checksum.text or "").strip() if checksum is not None else ""
    if not LOCATION.fullmatch(href) or checksum is None or checksum.get("type") != "sha256" \
            or not re.fullmatch("[0-9a-f]{64}", digest):
        raise SyncError("repomd.xml of {} names no primary metadata under repodata/ with its SHA-256".format(base))
    data = fetch(base, href, MAX_PRIMARY)
    if hashlib.sha256(data).hexdigest() != digest:
        raise SyncError("{} does not match its checksum in the signed repomd.xml".format(href))
    xml_data = decompress(href, data)
    refuse_doctype(xml_data, href)
    evrs = {}
    for _, elem in ET.iterparse(io.BytesIO(xml_data), events=("end",)):
        if elem.tag != "{%s}package" % NS["common"]:
            continue
        name = elem.findtext("common:name", namespaces=NS)
        if name in upstream.TRACKED:
            v = elem.find("common:version", NS)
            epoch, ver, rel = ((v.get("epoch") or "0"), v.get("ver", ""), v.get("rel", "")) if v is not None else ("", "", "")
            if not (EPOCH.fullmatch(epoch) and VERSION.fullmatch(ver) and VERSION.fullmatch(rel)):
                raise SyncError("{}: package {} has no valid version".format(href, name))
            evrs.setdefault(name, []).append("{}:{}-{}".format(epoch, ver, rel))
        elem.clear()
    return revision, evrs


def newest(evrs):
    best = None
    for evr in evrs:
        if best is None or upstream.evr_compare(evr, best) > 0:
            best = evr
    return best


def compare(official, lab):
    """Stale items: for each tracked package with a lab build, the official
    builds (per channel) newer than the build that the newest lab build was
    made from"""
    stale = []
    for name in sorted(upstream.TRACKED):
        lab_builds = [e for e in lab.get(name, ()) if upstream.is_lab_build(e)]
        if not lab_builds:
            continue
        lab_evr = newest(lab_builds)
        for channel, (_, evrs) in sorted(official.items()):
            best = newest(evrs.get(name, ()))
            if best and upstream.evr_compare(upstream.DIST_TAG.sub("", best), upstream.base_evr(lab_evr)) > 0:
                stale.append({"package": name, "lab": lab_evr, "official": best, "channel": channel})
    return stale


def queue_items(stale, queue_dir, now):
    """Write one item per stale package and official build, once: the paths
    of the items that are new"""
    new = []
    os.makedirs(queue_dir, exist_ok=True)
    root = Path(queue_dir).resolve()
    for item in stale:
        path = root / "{}-{}.json".format(item["package"], item["official"].replace(":", "_"))
        if path.resolve().parent != root:
            raise SyncError("queue item {} is not in {}".format(path.name, root))
        path = str(path)
        if os.path.exists(path):
            continue
        with open(path + ".new", "w", encoding="utf-8") as f:
            json.dump({**item, "queued": now}, f, indent=1)
        os.replace(path + ".new", path)
        new.append(path)
    return new


def revision_age(revision, now):
    try:
        return now - datetime.datetime.fromtimestamp(int(revision), datetime.timezone.utc)
    except ValueError:
        return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--channels", default="current,security-testing")
    parser.add_argument("--qubes-url", default=QUBES_URL, help="with {channel}")
    parser.add_argument("--qubes-key", default=str(QUBES_KEY))
    parser.add_argument("--qubes-fpr", default=QUBES_FPR)
    parser.add_argument("--lab-repo", default=LAB_URL, help="URL or directory of the lab's dom0 repository")
    parser.add_argument("--lab-key", required=True, help="armored public key that signs the lab repository")
    parser.add_argument("--lab-fpr", default=LAB_FPR)
    parser.add_argument("--report", help="write the JSON report here")
    parser.add_argument("--queue", help="queue directory for rebuild items")
    parser.add_argument("--on-new-item", nargs=argparse.REMAINDER, default=[],
                        help="command run with each new queue item's path appended")
    args = parser.parse_args(argv)
    now = datetime.datetime.now(datetime.timezone.utc)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        official = {
            channel: read_repo(args.qubes_url.format(channel=channel), args.qubes_key, args.qubes_fpr)
            for channel in args.channels.split(",")
        }
        _, lab = read_repo(args.lab_repo, args.lab_key, args.lab_fpr)
        stale = compare(official, lab)
        new = queue_items(stale, args.queue, stamp) if args.queue and stale else []
    except (SyncError, subprocess.CalledProcessError, ET.ParseError, OSError, ValueError) as err:
        print("upstream-security-sync: {}".format(err), file=sys.stderr)
        return 1
    warnings = []
    for channel, (revision, _) in official.items():
        age = revision_age(revision, now)
        if age is None or age > STALE_METADATA:
            warnings.append("{} metadata revision {!r} is older than {} days".format(channel, revision, STALE_METADATA.days))
    for path in new:
        if args.on_new_item:
            subprocess.run([*args.on_new_item, path], check=False)
    report = {
        "checked": stamp,
        "official": {c: {"revision": r, "tracked": {n: newest(e) for n, e in sorted(evrs.items())}}
                     for c, (r, evrs) in official.items()},
        "lab": {n: newest([e for e in evrs if upstream.is_lab_build(e)] or evrs) for n, evrs in sorted(lab.items())},
        "stale": stale,
        "queued": new,
        "warnings": warnings,
    }
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=1)
    for item in stale:
        print("STALE {package}: lab {lab}, official {official} in {channel}".format(**item))
    for warning in warnings:
        print("WARNING " + warning)
    print("UPSTREAM_SECURITY_SYNC stale={} queued={} warnings={}".format(len(stale), len(new), len(warnings)))
    return 10 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
