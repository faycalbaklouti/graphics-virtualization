"""Find a qube's dom0 window from `xwininfo -root -tree` and `xprop -id` output."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .raw import Unparseable

# core-admin qubes/app.py label table (read 2026-12-09)
LABEL_COLOURS = {"red": 0xCC0000, "orange": 0xF57900, "yellow": 0xEDD400, "green": 0x73D216,
                 "gray": 0x555555, "blue": 0x3465A4, "purple": 0x75507B, "black": 0x000000}

TREE_LINE = re.compile(r'^\s*(?P<id>0x[0-9a-f]+) (?:"(?P<name>(?:[^"\\]|\\.)*)"|\(has no name\)):\s+'
                       r'\((?P<cls>[^)]*)\)\s+(?P<w>\d+)x(?P<h>\d+)\+(?P<x>-?\d+)\+(?P<y>-?\d+)\s+'
                       r'\+(?P<ax>-?\d+)\+(?P<ay>-?\d+)\s*$')
PROP_LINE = re.compile(r"^(?P<name>\w+)\((?P<type>\w+)\)(?: = (?P<value>.*)|: (?P<desc>.*))$")
#: xprop's WM_CLASS line: the window's instance and class names (R6-A6)
WM_CLASS_LINE = re.compile(r'^WM_CLASS\(STRING\) = "((?:[^"\\]|\\.)*)", "((?:[^"\\]|\\.)*)"$', re.M)


@dataclass(frozen=True)
class Window:
    wid: int
    name: str | None
    width: int
    height: int
    abs_x: int
    abs_y: int
    cls: str = ""   # its class field as xwininfo prints it, both names quoted (R6-A6)


def parse_tree(text: str) -> dict[int, Window]:
    out = {}
    for line in text.splitlines():
        m = TREE_LINE.match(line)
        if m:
            name = None if m["name"] is None else re.sub(r"\\(.)", r"\1", m["name"])
            out[int(m["id"], 16)] = Window(int(m["id"], 16), name, int(m["w"]), int(m["h"]),
                                           int(m["ax"]), int(m["ay"]), m["cls"])
    if not out:
        raise Unparseable("xwininfo -tree output lists no window")
    return out


def client_window_ids(tree: str, app: str, title: str) -> list[str]:
    """The 256x128 windows of `xwininfo -root -tree` output that show an app's window of that title: named
    "[<app>] <title>", or named <title> with the class "<app>:<title>" in both class fields. Qubes R4.3's dom0 windows
    carry the guest window's bare name, which any qube can choose, and a class that qubes-guid prefixes with the qube's
    name, which no qube can"""
    classes = f'"{app}:{title}" "{app}:{title}"'
    return [m["id"] for m in map(TREE_LINE.match, tree.splitlines()) if m and (m["w"], m["h"]) == ("256", "128")
            and (m["name"] == f"[{app}] {title}" or m["name"] == title and m["cls"] == classes)]


def parse_xprop(text: str) -> dict[str, str | int]:
    props: dict[str, str | int] = {}
    for line in text.splitlines():
        m = PROP_LINE.match(line)
        if not m:
            continue
        if m["desc"] is not None:
            wid = re.search(r"window id # (0x[0-9a-f]+)", m["desc"])
            if wid:
                props[m["name"]] = int(wid.group(1), 16)
            continue
        value = m["value"]
        if value.startswith('"') and value.endswith('"'):
            props[m["name"]] = re.sub(r"\\(.)", r"\1", value[1:-1])
        elif re.fullmatch(r"\d+", value):
            props[m["name"]] = int(value)
        else:
            props[m["name"]] = value
    return props


def wm_class(text: str) -> tuple[str, str] | None:
    """`xprop -id` output -> its WM_CLASS (instance, class), None when it shows none"""
    m = WM_CLASS_LINE.search(text)
    return None if m is None else (m[1], m[2])


def xprop_window_id(argv: list[str]) -> int:
    try:
        return int(argv[argv.index("-id") + 1], 16)
    except (ValueError, IndexError) as exc:
        raise Unparseable(f"xprop argv has no -id window: {argv}") from exc
