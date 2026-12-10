"""Write lend-qa case directories for fixtures (RAW-FORMAT.md sections 1 and 5).

Fixture-side writer only: it shares no code with lend-qa's readers, so a fixture cannot pass
because the verifier parses its own output back.
"""
from __future__ import annotations

import filecmp
import gzip
import json
import shutil
from pathlib import Path

import gzipped
import m_tracefs

ARBITRARY_REAL_BASE_NS = 1_765_260_000_000_000_000
#: tracefs snapshots that collect saves with their ring-buffer statistics (T2, diag5; RAW-FORMAT.md 3.2)
TRACEFS_SNAPSHOTS = ("linux-trace.txt", "lend-path-trace.txt")


def _bytes(data: bytes | str) -> bytes:
    return data.encode() if isinstance(data, str) else data


class CaseDir:
    def __init__(self, root: Path, case: str, flags: dict, argv: list[str], run_id: str = "fixture"):
        self.root = root
        self.private = root / "private"
        self.private.mkdir(parents=True, exist_ok=True)
        (root / "invocation.json").write_text(
            json.dumps({"case": case, "argv": argv, "flags": flags, "run_id": run_id,
                        "lend_qa": "fixture"}, indent=1, sort_keys=True) + "\n")

    def expect(self, values: dict) -> None:
        (self.root / "expect.json").write_text(json.dumps(values, indent=1, sort_keys=True) + "\n")

    def file(self, rel: str, data: bytes | str, compress: bool = False) -> Path:
        path = self.private / (rel + ".gz" if compress else rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = _bytes(data)
        path.write_bytes(gzipped.compress(raw) if compress else raw)
        if rel.endswith(TRACEFS_SNAPSHOTS):
            (self.private / (rel.removesuffix(".txt") + "-stats.txt")).write_text(m_tracefs.stats_text(raw.decode()))
        return path

    def cmd(self, obs: str, argv: list[str], where: str, rc: int | None, stdout: bytes | str = b"",
            stderr: bytes | str = b"", t0: int = 0, t1: int | None = None, compress: bool = False,
            error: str | None = None, real_base: int = ARBITRARY_REAL_BASE_NS) -> None:
        """A command record; t0/t1 are CLOCK_MONOTONIC nanoseconds of the collecting host, and real_base its
        CLOCK_REALTIME at monotonic zero (a boot's start, for records of several boots)."""
        t1 = t0 + 1_000_000 if t1 is None else t1
        record = {"argv": argv, "where": where, "rc": rc, "t0_mono_ns": t0, "t1_mono_ns": t1,
                  "t0_real_ns": real_base + t0, "t1_real_ns": real_base + t1}
        if error is not None:
            record["error"] = error
        self.file(obs + ".cmd.json", json.dumps(record, indent=1, sort_keys=True) + "\n")
        self.file(obs + ".stdout", stdout, compress=compress)
        self.file(obs + ".stderr", stderr)

    def session(self, obs: str, argv: list[str], where: str, rc: int | None,
                events: list[tuple[int, str, str]], t0: int, t1: int, compress: bool = False,
                real_base: int = ARBITRARY_REAL_BASE_NS) -> None:
        """A session record: (mono_ns, stream, text) events plus the full stdout and stderr."""
        out = "".join(text + "\n" for _, stream, text in events if stream == "out")
        err = "".join(text + "\n" for _, stream, text in events if stream == "err")
        self.cmd(obs, argv, where, rc, out, err, t0, t1, compress=compress, real_base=real_base)
        self.file(obs + ".session.tsv", "".join(f"{ns}\t{stream}\t{text}\n" for ns, stream, text in events),
                  compress=compress)


def changed_files_except_negative_json(a: Path, b: Path) -> list[str]:
    def files(root: Path) -> set[str]:
        return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and p.name != "NEGATIVE.json"}
    fa, fb = files(a), files(b)
    return sorted((fa ^ fb) | {f for f in fa & fb if not filecmp.cmp(a / f, b / f, shallow=False)})


def restat(src: Path, dst: Path) -> set[str]:
    """T2 (diag5): collect saves each tracefs snapshot with its ring-buffer statistics, so a defect that changes a
    snapshot comes with the statistics of the changed text, and with a header that counts its events as the kernel's
    does; the negative differs from its twin in that defect alone. A snapshot left without a tracefs header (emptied)
    keeps its twin's statistics. Returns the statistics files written."""
    written = set()
    for path in sorted((dst / "private").rglob("*")):
        rel = path.relative_to(dst)
        if not path.name.removesuffix(".gz").endswith(TRACEFS_SNAPSHOTS) or \
                (src / rel).is_file() and filecmp.cmp(src / rel, path, shallow=False):
            continue
        raw = path.read_bytes()
        text = (gzip.decompress(raw) if path.name.endswith(".gz") else raw).decode()
        if "#P:" in text:
            counted = m_tracefs.recount(text)
            if counted != text:
                path.write_bytes(gzipped.compress(counted.encode()) if path.name.endswith(".gz") else counted.encode())
            stats = path.with_name(path.name.removesuffix(".gz").removesuffix(".txt") + "-stats.txt")
            stats.write_text(m_tracefs.stats_text(counted))
            written.add(str(stats.relative_to(dst)))
    return written


def make_negative(fixtures: Path, case: str, twin: str, defect: str, description: str,
                  must_fail: list[str], mutate, files: list[str] | None = None) -> Path:
    """Copy positive/<case>/<twin> to negative/<case>-<defect>, apply mutate(dir), assert one change, or exactly
    `files` for a defect that every one of several observations must show (NEGATIVE.json lists them). A changed
    tracefs snapshot's statistics follow it (restat) and are listed with it."""
    src = fixtures / "positive" / case / twin
    dst = fixtures / "negative" / f"{case}-{defect}"
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    mutate(dst)
    restated = restat(src, dst)
    diff = changed_files_except_negative_json(src, dst)
    core = [f for f in diff if f not in restated]
    if core != sorted(f for f in files if f not in restated) if files else len(core) != 1:
        raise SystemExit(f"negative {dst.name} changes {len(core)} files, expected {sorted(files) if files else 'exactly 1'}: {diff}")
    (dst / "NEGATIVE.json").write_text(json.dumps(
        {"case": case, "twin": f"positive/{case}/{twin}", "defect": description,
         "must_fail": must_fail, "changed": diff if files or len(diff) > 1 else diff[0]}, indent=1, sort_keys=True) + "\n")
    return dst
