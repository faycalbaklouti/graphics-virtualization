"""Read a case directory written by collect (RAW-FORMAT.md section 1)."""
from __future__ import annotations

import gzip
import hashlib
import json
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


class Missing(Exception):
    def __init__(self, rel: str):
        super().__init__(rel)
        self.rel = rel


class Unparseable(Exception):
    pass


class Unbound(Exception):
    """An observation that is not the one the check needs (D2): another command, a failed one, another object's, or
    one taken outside its window"""


@dataclass(frozen=True)
class Cmd:
    obs: str
    argv: list[str]
    where: str
    rc: int | None
    t0: int
    t1: int
    stdout: bytes
    stderr: bytes
    t0_real: int | None = None
    t1_real: int | None = None

    @property
    def out(self) -> str:
        return self.stdout.decode("utf-8", "replace")

    @property
    def err(self) -> str:
        return self.stderr.decode("utf-8", "replace")


@dataclass(frozen=True)
class Event:
    ns: int
    stream: str
    text: str


#: the files of one command or session record (RAW-FORMAT.md 1.1, 1.2) and the part of the record each holds
RECORD_PARTS = ((".cmd.json", "cmd"), (".session.tsv", "session"), (".stdout", "stdout"), (".stderr", "stderr"))
#: round 7 (review 6 F3): what str.splitlines() takes for the end of a line besides "\n": no line of a session record
#: holds one, so that each event is one line of the file as collect wrote it
LINE_BREAKS = re.compile("[\r\x0b\x0c\x1c-\x1e\x85\u2028\u2029]")


def observation(rel: str) -> tuple[str, str]:
    """The observation a private file belongs to and the part of it the file holds: a record's files are one
    observation (`<obs>`); any other file (a trace, a JSON file) is an observation of its own, part `file`"""
    for suffix, part in RECORD_PARTS:
        if rel.endswith(suffix):
            return rel[:-len(suffix)], part
    return rel, "file"


class CaseData:
    """A case directory. Every read is noted against the check that makes it (Report.check swaps in that check's
    map; reads outside any check go to `outside`), as observation -> the parts read: `cmd`, `stdout`, `stderr`,
    `session` and `file` are content; `clock` is a record read only for when it was taken (clock()); `exists` and
    `listing` only test presence; `key` is one key of expect.json (`../expect.json#<key>`). ablate.py (D3) ablates
    each observation a check read and requires that check to fail."""

    def __init__(self, root: Path):
        self.root = root
        self.private = root / "private"
        self.inputs: dict[str, str] = {}
        self.outside: dict[str, set[str]] = {}
        self.reading = self.outside
        self.unjudged_reads: dict[str, dict[str, set[str]]] = {}

    def note(self, obs: str, part: str) -> None:
        self.reading.setdefault(obs, set()).add(part)

    def memo(self, fn):
        """functools.cache for a verifier's helper over this directory that charges the running check, on every call,
        with the reads behind the value, so each check that uses a cached value is recorded as reading them"""
        cache: dict = {}

        def cached(*args):
            if args not in cache:
                outer, self.reading = self.reading, {}
                try:
                    cache[args] = fn(*args), self.reading
                finally:
                    reads, self.reading = self.reading, outer
                    if args not in cache:   # it raised: the reads it made still count
                        self._charge(reads)
            value, reads = cache[args]
            self._charge(reads)
            return value
        return cached

    def _charge(self, reads: dict[str, set[str]]) -> None:
        for obs, parts in reads.items():
            self.reading.setdefault(obs, set()).update(parts)

    @contextmanager
    def unjudged(self, reason: str):
        """Reads that no verdict depends on (a published summary), kept apart under the reason given"""
        outer, self.reading = self.reading, self.unjudged_reads.setdefault(reason, {})
        try:
            yield
        finally:
            self.reading = outer

    def _stored(self, rel: str) -> tuple[str, bytes, bool]:
        """A private file's input name, its stored bytes, and whether they are gzip-packed"""
        path, packed = self._path(rel)
        return str(path.relative_to(self.root)), path.read_bytes(), packed

    def _present(self, rel: str) -> bool:
        return (self.private / rel).is_file() or (self.private / (rel + ".gz")).is_file()

    def _top(self, name: str) -> bytes:
        path = self.root / name
        if not path.is_file():
            raise Missing(f"../{name}")
        return path.read_bytes()

    def _path(self, rel: str) -> tuple[Path, bool]:
        plain = self.private / rel
        if plain.is_file():
            return plain, False
        packed = self.private / (rel + ".gz")
        if packed.is_file():
            return packed, True
        raise Missing(rel)

    def exists(self, rel: str) -> bool:
        self.note(observation(rel)[0], "exists")
        return self._present(rel)

    def bytes(self, rel: str, part: str | None = None) -> bytes:
        obs, own = observation(rel)
        self.note(obs, part or own)
        name, stored, packed = self._stored(rel)
        self.inputs[name] = hashlib.sha256(stored).hexdigest()
        return gzip.decompress(stored) if packed else stored

    def text(self, rel: str, part: str | None = None) -> str:
        return self.bytes(rel, part).decode("utf-8", "replace")

    def json(self, rel: str, part: str | None = None):
        try:
            return json.loads(self.bytes(rel, part))
        except json.JSONDecodeError as exc:
            raise Unparseable(f"{rel}: {exc}") from exc

    def top_json(self, name: str) -> dict:
        self.note(f"../{name}", "file")
        stored = self._top(name)
        self.inputs[name] = hashlib.sha256(stored).hexdigest()
        try:
            return json.loads(stored)
        except json.JSONDecodeError as exc:
            raise Unparseable(f"{name}: {exc}") from exc

    def expectations(self) -> Expect:
        """expect.json; each key a check reads is noted as its own observation, `../expect.json#<key>`"""
        value = self.top_json("expect.json")
        if not isinstance(value, dict):
            raise Unparseable("expect.json is not a JSON object")
        return Expect(self, value)

    def clock(self, obs: str) -> tuple[int, int, int, int]:
        """A command record's CLOCK_MONOTONIC and CLOCK_REALTIME start and end (t0 mono, t1 mono, t0 real, t1 real),
        read for when it was taken alone: a check that judges what the command printed or returned reads cmd()"""
        rec = self.json(obs + ".cmd.json", part="clock")
        try:
            return tuple(int(rec[k]) for k in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"))
        except (KeyError, TypeError, ValueError) as exc:
            raise Unparseable(f"{obs}.cmd.json: {exc!r}") from exc

    def cmd(self, obs: str) -> Cmd:
        rec = self.json(obs + ".cmd.json")
        try:
            real = [None if rec.get(k) is None else int(rec[k]) for k in ("t0_real_ns", "t1_real_ns")]
            return Cmd(obs, list(rec["argv"]), rec["where"], rec["rc"], int(rec["t0_mono_ns"]),
                       int(rec["t1_mono_ns"]), self.bytes(obs + ".stdout"), self.bytes(obs + ".stderr"), *real)
        except (KeyError, TypeError, ValueError) as exc:
            raise Unparseable(f"{obs}.cmd.json: {exc!r}") from exc

    def session(self, obs: str) -> tuple[Cmd, list[Event]]:
        """round 7 (review 6 F3): a session record's events as collect writes them (RAW-FORMAT.md 1.2): one line each,
        ended by "\n", the last one too, and holding no other line break (LINE_BREAKS)"""
        text, events = self.text(obs + ".session.tsv"), []
        if text and not text.endswith("\n"):
            raise Unparseable(f"{obs}.session.tsv: its last line has no newline")
        for n, line in enumerate(text[:-1].split("\n") if text else [], 1):
            parts = line.split("\t", 2)
            if len(parts) != 3 or parts[1] not in ("out", "err", "in") or not re.fullmatch(r"0|[1-9][0-9]*", parts[0]):
                raise Unparseable(f"{obs}.session.tsv line {n}: {line!r}")
            if found := LINE_BREAKS.search(parts[2]):
                raise Unparseable(f"{obs}.session.tsv line {n} holds U+{ord(found[0]):04X}, a line break besides its newline")
            events.append(Event(int(parts[0]), parts[1], parts[2]))
        return self.cmd(obs), events

    def subdirs(self, rel: str = "") -> list[str]:
        self.note(rel or ".", "listing")
        base = self.private / rel
        return sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []

    def glob(self, pattern: str) -> list[str]:
        self.note(pattern, "listing")
        found = set()
        for path in self.private.glob(pattern):
            if path.is_file():
                rel = str(path.relative_to(self.private))
                rel = rel[:-3] if rel.endswith(".gz") else rel
                if self._present(rel):
                    found.add(rel)
        return sorted(found)


class Expect(dict):
    """expect.json's object. A key read is noted against the running check; an absent key is a missing
    observation, so the check that needs it fails by name rather than the verifier stopping"""

    def __init__(self, data: CaseData, value: dict):
        super().__init__(value)
        self._data = data

    def __getitem__(self, key):
        self._data.note(f"../expect.json#{key}", "key")
        if not super().__contains__(key):
            raise Missing(f"../expect.json#{key}")
        return super().__getitem__(key)

    def get(self, key, default=None):
        self._data.note(f"../expect.json#{key}", "key")
        return super().get(key, default)

    def __contains__(self, key) -> bool:
        self._data.note(f"../expect.json#{key}", "key")
        return super().__contains__(key)
