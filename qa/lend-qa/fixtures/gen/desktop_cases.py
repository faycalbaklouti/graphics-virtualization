"""Golden fixtures for lend-qa's desktop cases S01, S02, S03, S04, S11 and S12.

generate(fixtures_root) writes fixtures_root/positive/<CASE>/basic/ for those six cases and the
negative sets in d_negatives.NEGATIVES, then round 4's negatives (negatives() of d_s01, d_s02, d_s03, d_s04 and
d_s12). It never imports or runs lend-qa: values are hand-chosen,
formats follow the real tools (d_formats), and the images, readback bytes and module files come from
second implementations stored with their sha256 in d_data (PROVENANCE.md, README-desktop.md).
Python 3.13 standard library only; the output is the same on every run. Fixtures are never hardware
or hypervisor evidence.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import d_negatives  # noqa: E402
import d_s01  # noqa: E402
import d_s02  # noqa: E402
import d_s03  # noqa: E402
import d_s04  # noqa: E402
import d_s11  # noqa: E402
import d_s12  # noqa: E402

CASES = (d_s01, d_s02, d_s03, d_s04, d_s11, d_s12)


def generate(fixtures_root: Path) -> None:
    for case in CASES:
        case.build(fixtures_root)
    d_negatives.build(fixtures_root)
    for case in (d_s01, d_s02, d_s03, d_s04, d_s12):
        case.negatives(fixtures_root)
