#!/usr/bin/python3
"""ast.parse every tracked Python file: *.py and files with a python shebang.
Exit 1 if a file does not parse, naming each, or if there is none."""

import ast
import subprocess
import sys

files = subprocess.run(["git", "ls-files", "-z"], stdout=subprocess.PIPE, check=True).stdout
bad = 0
n = 0
for name in (p.decode() for p in files.split(b"\0") if p):
    try:
        with open(name, "rb") as f:
            data = f.read()
    except (IsADirectoryError, FileNotFoundError):
        continue
    if not (name.endswith(".py") or data.startswith(b"#!") and b"python" in data.split(b"\n", 1)[0]):
        continue
    if data.startswith(b"version https://git-lfs.github.com/spec/v1\n"):
        continue
    n += 1
    try:
        ast.parse(data, name)
    except SyntaxError as err:
        bad += 1
        print("{}:{}: {}".format(name, err.lineno, err.msg))
print("PYTHON_SYNTAX files={} bad={}".format(n, bad))
sys.exit(1 if bad or not n else 0)
