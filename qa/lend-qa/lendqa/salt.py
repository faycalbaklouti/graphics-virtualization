"""Salted publication IDs for frame numbers, PFNs, GFNs and GPAs (RAW-FORMAT.md 1.4)."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from pathlib import Path


def salt_path(case_root: Path) -> Path:
    env = os.environ.get("LEND_QA_SALT_FILE")
    if env:
        return Path(env)
    run_dir = case_root.resolve().parent
    return run_dir.parent.parent / ".lend-qa-private" / f"{run_dir.name}.salt"


class Salter:
    def __init__(self, path: Path):
        if not path.is_file():
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(secrets.token_bytes(32))
        self._key = path.read_bytes()

    def ident(self, value: int) -> str:
        return "h:" + hmac.new(self._key, str(value).encode(), hashlib.sha256).hexdigest()[:16]

    def fields(self, fields: dict, salted: frozenset[str]) -> dict:
        return {k: (self.ident(v) if k in salted and isinstance(v, int) else v) for k, v in fields.items()}
