"""Golden fixtures for lend-qa cases S05-S10 (memory-lending traces), RAW-FORMAT.md sections 1-5.

generate(fixtures_root) writes fixtures/positive/<CASE>/basic/ for S05 ... S10 and the negatives
fixtures/negative/<CASE>-<defect>/. Every value is hand-chosen; the binary and text formats are
second implementations (m_xentrace.py, m_tracefs.py, m_text.py) written from Xen and Linux
sources. Nothing here imports or runs lend-qa. Fixtures are never hardware or hypervisor
evidence. See README-memory.md.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import m_s05  # noqa: E402
import m_s06  # noqa: E402
import m_s07  # noqa: E402
import m_s08  # noqa: E402
import m_s09  # noqa: E402
import m_s10  # noqa: E402
import m_borrowers  # noqa: E402

CASES = [m_s05, m_s06, m_s07, m_s08, m_s09, m_s10]


def generate(fixtures_root: Path) -> None:
    for module in CASES:
        basic = fixtures_root / "positive" / module.CASE / "basic"
        if basic.exists():
            shutil.rmtree(basic)
        module.generate(fixtures_root)
    m_borrowers.generate(fixtures_root)   # F11 (qa round 4), from the S09 and S10 positives
