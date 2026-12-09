#!/usr/bin/env python3
"""Verify a component's version tag the way qubes-builderv2 verifies a fetched
component (plugins/fetch/scripts/get-and-verify-source.py): import the
maintainer key from plugins/fetch/keys/<fingerprint>.asc with ultimate
ownertrust, then `git verify-tag --raw` with gpg.minTrustLevel=fully through
builderv2's own verify_git_obj(), which requires exactly one good signature
from a fully trusted key. Also checks that HEAD is at, or descends from, the
tagged commit.

usage: verify-tag.py REPO TAG KEYS_DIR MAINTAINER_FPR
"""
import importlib.util
import os
import subprocess
import sys
import tempfile


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True,
                          text=True, check=True).stdout.strip()


def main():
    repo, tag, keys_dir, maintainer = sys.argv[1:5]
    spec = importlib.util.spec_from_file_location(
        "gavs", "/plugins/fetch/scripts/get-and-verify-source.py")
    gavs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gavs)

    gpg = "/usr/bin/gpg-sq" if os.path.exists("/usr/bin/gpg-sq") else "/usr/bin/gpg"
    keyring = tempfile.mkdtemp(prefix="tagkeyring.")
    os.chmod(keyring, 0o700)
    env = dict(os.environ, GNUPGHOME=keyring)
    subprocess.run([gpg, "--import", os.path.join(keys_dir, maintainer + ".asc")],
                   env=env, check=True, capture_output=True)
    subprocess.run([gpg, "--import-ownertrust"], input=maintainer + ":6:\n",
                   text=True, env=env, check=True, capture_output=True)

    tag_obj = git(repo, "rev-parse", "refs/tags/" + tag)
    if git(repo, "cat-file", "-t", tag_obj) != "tag":
        sys.exit(f"FAIL {tag} is not an annotated tag object")
    commit = git(repo, "rev-parse", tag + "^{commit}")
    head = git(repo, "rev-parse", "HEAD")
    if subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", commit, head]).returncode != 0:
        sys.exit(f"FAIL HEAD {head} does not contain {tag} ({commit})")
    signer = gavs.verify_git_obj(gpg, keyring, repo, "tag", tag_obj)
    if not signer:
        sys.exit(f"FAIL no valid signature from {maintainer} on {tag} ({tag_obj})")
    print(f"GOOD tag {tag} object {tag_obj} commit {commit} HEAD {head} "
          f"signing-key {signer} trusted-maintainer {maintainer}")


if __name__ == "__main__":
    main()
