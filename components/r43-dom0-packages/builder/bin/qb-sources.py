#!/usr/bin/env python3
"""Print a component's builderv2 source description as JSON: the dom0 RPM
specs (host.rpm.build), source files and modules from .qubesbuilder, with
@VERSION@ replaced by the first line of the component's version file, which is
the placeholder builderv2 substitutes there.

usage: qb-sources.py COMPONENT_DIR
"""
import json
import re
import sys

import yaml

src = sys.argv[1]
version = open(f"{src}/version").readline().strip()
text = open(f"{src}/.qubesbuilder").read().replace("@VERSION@", version)
left = re.findall(r"@[A-Z_0-9]+@", text)
if left:
    sys.exit(f"unhandled placeholders in .qubesbuilder: {left}")
qb = yaml.safe_load(text)
out = {
    "version": version,
    "build": qb.get("host", {}).get("rpm", {}).get("build", []),
    "files": qb.get("source", {}).get("files", []),
    "modules": qb.get("source", {}).get("modules", []),
    "create-archive": qb.get("source", {}).get("create-archive"),
}
if not out["build"]:
    sys.exit("no host.rpm.build specs in .qubesbuilder")
json.dump(out, sys.stdout, indent=1)
print()
