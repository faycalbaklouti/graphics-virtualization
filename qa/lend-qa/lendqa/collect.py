"""Write raw observations (RAW-FORMAT.md 1.1, 1.2). Collect never judges; verify does."""
from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import flags as goal
from .verdict import INTEL_CASES, NVIDIA_CASES, VENDORS

DEFAULT_TIMEOUT = 1800


def now() -> tuple[int, int]:
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC), time.clock_gettime_ns(time.CLOCK_REALTIME)


EMPTY = (None, "", [], {})


def merged(path: Path, new: dict) -> dict:
    """The JSON object an earlier collect run of this case wrote at path, with this run's non-empty values added: one
    S01 stage collected with a sparser context keeps what an earlier stage recorded (S01b R8). Objects merge key by
    key at every depth (context.json holds expect.json's object). A value that differs from a recorded one stops
    collect rather than mix two contexts."""
    return merge(json.loads(path.read_text()) if path.is_file() else {}, new, path.name)


def merge(old: dict, new: dict, where: str) -> dict:
    out = dict(old)
    for key, value in new.items():
        if isinstance(old.get(key), dict) and isinstance(value, dict):
            out[key] = merge(old[key], value, f"{where} {key}")
        elif value in EMPTY:
            out.setdefault(key, value)
        elif old.get(key) not in EMPTY and old.get(key) != value:
            raise SystemExit(f"lend-qa: {where} already holds {key} = {old[key]!r}; this run's context says {value!r}")
        else:
            out[key] = value
    return out


class Collector:
    #: allgpu: the host's GPU vendor, set from the context in __init__; AMD's for a collector made without one
    vendor = VENDORS[0]

    def __init__(self, case: str, flag_values: dict):
        context_path = os.environ.get("LEND_QA_CONTEXT")
        if not context_path:
            raise SystemExit("lend-qa: set LEND_QA_CONTEXT to this host's context file (RAW-FORMAT.md)")
        self.context = json.loads(Path(context_path).read_text())
        self.case, self.flags = case, flag_values
        self.cfg = self.context.get(case, {})
        # allgpu: the host's GPU vendor, the context's top-level `vendor` (amd without one), which picks what the GPU
        # cases collect and, from invocation.json, what verify judges
        self.vendor = self.context.get("vendor", VENDORS[0])
        if self.vendor not in VENDORS:
            raise SystemExit(f"lend-qa: the context's vendor {self.vendor!r} is not one of {', '.join(VENDORS)}")
        if self.vendor == "intel" and case not in INTEL_CASES:
            raise SystemExit(f"lend-qa {case}: no Intel predicates for this case; the context's vendor is intel")
        if self.vendor == "nvidia" and case not in NVIDIA_CASES:
            raise SystemExit(f"lend-qa {case}: no NVIDIA predicates for this case; the context's vendor is nvidia")
        root = Path(os.environ.get("LEND_QA_EVIDENCE", "evidence"))
        run_id = os.environ.get("LEND_QA_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.dir = root / run_id / case
        self.private = self.dir / "private"
        self.private.mkdir(parents=True, exist_ok=True)
        os.chmod(self.private, 0o700)
        invocation = {"case": case, "argv": sys.argv, "run_id": run_id,
                      "flags": {goal.key(k): v for k, v in flag_values.items()}, "lend_qa": "lend-qa"}
        earlier = self.dir / "invocation.json"   # a stage of a case collected before (S01, S04) ran with the same vendor
        recorded = json.loads(earlier.read_text()).get("vendor", VENDORS[0]) if earlier.is_file() else self.vendor
        if recorded != self.vendor:
            raise SystemExit(f"lend-qa: {earlier} records vendor {recorded!r}; this run's context says {self.vendor!r}")
        if "vendor" in self.context:   # without the key, invocation.json is written as before it
            invocation["vendor"] = self.vendor
        (self.dir / "invocation.json").write_text(json.dumps(invocation, indent=1) + "\n")
        # the run's context, the case's section as read: verify finds the qubes and units it names here; both files are
        # merged before either is written, so a refused merge leaves both as they were
        expect = merged(self.dir / "expect.json", self.cfg.get("expect", {}))
        context = merged(self.private / "context.json", self.cfg)
        (self.dir / "expect.json").write_text(json.dumps(expect, indent=1) + "\n")
        (self.private / "context.json").write_text(json.dumps(context, indent=1) + "\n")

    def tool(self, name: str) -> str:
        return self.context.get("tools", {}).get(name, name)

    def _record(self, obs: str, argv: list[str], where: str, rc, out: bytes, err: bytes, t0, t1, error=None) -> None:
        base = self.private / obs
        base.parent.mkdir(parents=True, exist_ok=True)
        rec = {"argv": argv, "where": where, "rc": rc, "t0_mono_ns": t0[0], "t1_mono_ns": t1[0],
               "t0_real_ns": t0[1], "t1_real_ns": t1[1]}
        if error:
            rec["error"] = error
        Path(f"{base}.cmd.json").write_text(json.dumps(rec, indent=1) + "\n")
        Path(f"{base}.stdout").write_bytes(out)
        Path(f"{base}.stderr").write_bytes(err)

    def run(self, obs: str, argv: list[str], where: str = "dom0", stdin: bytes | None = None,
            cwd: str | None = None, timeout: int = DEFAULT_TIMEOUT) -> subprocess.CompletedProcess | None:
        t0 = now()
        try:
            proc = subprocess.run(argv, input=stdin, capture_output=True, cwd=cwd, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            self._record(obs, argv, where, None, getattr(exc, "stdout", None) or b"", getattr(exc, "stderr", None) or b"",
                         t0, now(), error=repr(exc))
            return None
        self._record(obs, argv, where, proc.returncode, proc.stdout, proc.stderr, t0, now())
        return proc

    def vm(self, obs: str, vm: str, command: str, user: str | None = None, stdin: bytes | None = None):
        argv = ["qvm-run", "-p", "--no-gui"] + (["-u", user] if user else []) + [vm, command]
        return self.run(obs, argv, where=f"vm:{vm}", stdin=stdin)

    def session(self, obs: str, argv: list[str], where: str = "dom0") -> "Session":
        return Session(self, obs, argv, where)

    def out(self, obs: str) -> str:
        path = self.private / f"{obs}.stdout"
        return path.read_text(errors="replace") if path.is_file() else ""


class Session:
    def __init__(self, col: Collector, obs: str, argv: list[str], where: str):
        self.col, self.obs, self.argv, self.where = col, obs, argv, where
        self.events: list[tuple[int, str, str]] = []
        self.tail: tuple[str, int, tuple[int, int]] | None = None
        self.lines: queue.Queue = queue.Queue()
        self.t0 = now()
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.readers = [threading.Thread(target=self._read, args=(s, n), daemon=True)
                        for s, n in ((self.proc.stdout, "out"), (self.proc.stderr, "err"))]
        for r in self.readers:
            r.start()

    def _read(self, stream, name: str) -> None:
        for raw in iter(stream.readline, b""):
            event = (now()[0], name, raw.decode("utf-8", "replace").rstrip("\n"))
            self.events.append(event)
            if name == "out":
                self.lines.put(event[2])

    def mark(self, obs: str) -> None:
        """From now on, also record this session's events as their own observation `obs`."""
        self.tail = (obs, len(self.events), now())

    def send(self, line: str) -> None:
        self.events.append((now()[0], "in", line))
        self.proc.stdin.write(line.encode() + b"\n")
        self.proc.stdin.flush()

    def expect(self, pattern: str, timeout: float = 120) -> str | None:
        deadline = time.monotonic() + timeout
        while (left := deadline - time.monotonic()) > 0:
            try:
                line = self.lines.get(timeout=left)
            except queue.Empty:
                return None
            if re.search(pattern, line):
                return line
        return None

    def command(self, line: str, result_key: str, timeout: float = 600) -> str | None:
        self.send(line)
        return self.expect(rf"^(?:{result_key}|USAGE)\b", timeout)

    def close(self, timeout: float = 600) -> int | None:
        if self.proc.stdin and not self.proc.stdin.closed:
            self.proc.stdin.close()
        try:
            rc = self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            rc = self.proc.wait()
        for r in self.readers:
            r.join(timeout=10)
        self.proc.stdout.close()
        self.proc.stderr.close()
        end = now()
        self._write(self.obs, self.events, rc, self.t0, end)
        if self.tail:
            obs, start, t0 = self.tail
            self._write(obs, self.events[start:], rc, t0, end)
        return rc

    def _write(self, obs: str, events: list, rc, t0, t1) -> None:
        events = sorted(events, key=lambda e: e[0])
        out = "".join(t + "\n" for _, s, t in events if s == "out").encode()
        err = "".join(t + "\n" for _, s, t in events if s == "err").encode()
        self.col._record(obs, self.argv, self.where, rc, out, err, t0, t1)
        (self.col.private / f"{obs}.session.tsv").write_text("".join(f"{ns}\t{s}\t{t}\n" for ns, s, t in events))


def run_case(case: str, flag_values: dict) -> Path:
    from .collectors import COLLECTORS
    col = Collector(case, flag_values)
    COLLECTORS[case](col)
    return col.dir
