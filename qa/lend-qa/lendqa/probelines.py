"""Read probe output lines `KEY k=v ...` (RAW-FORMAT.md section 2)."""
from __future__ import annotations

import re

from .raw import Event, Unparseable

VALUE = r'(?:"(?:[^"\\]|\\.)*"|[^\s"]+)(?=\s|$)'
TOKEN = re.compile(rf"(\w+)=({VALUE})")
TOKENS = re.compile(rf"(?:\s+\w+={VALUE})+\s*")
KEY = re.compile(r"^([A-Z][A-Z0-9_]*)(?=\s|$)")


def _value(text: str) -> int | str:
    if text.startswith('"'):
        return re.sub(r"\\(.)", r"\1", text[1:-1])
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"0x[0-9a-f]+", text):
        return int(text, 16)
    return text


def parse(text: str, key: str | None = None) -> list[dict]:
    """Every non-blank line must be a whole record; a malformed or truncated one raises Unparseable."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        m = KEY.match(line)
        if not m:
            raise Unparseable(f"probe line {n} is not a record: {line[:120]!r}")
        if TOKENS.fullmatch(line[m.end():]) is None:
            raise Unparseable(f"probe line {n} is malformed or truncated: {line[:120]!r}")
        if key is not None and m.group(1) != key:
            continue
        rec = {k: _value(v) for k, v in TOKEN.findall(line[m.end():])}
        rec["_key"] = m.group(1)
        out.append(rec)
    return out


def session_out(events: list[Event], key: str | None = None) -> list[dict]:
    out = []
    for ev in events:
        if ev.stream == "out":
            for rec in parse(ev.text, key):
                rec["_ns"] = ev.ns
                out.append(rec)
    return out


def first(records: list[dict], **match) -> dict | None:
    return next((r for r in records if all(r.get(k) == v for k, v in match.items())), None)
