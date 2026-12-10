"""F11 (qa round 4) negatives: collect's borrower manifest leaves out a borrower that the case's own records used.

Built from the S09 and S10 positives after their generators ran, so they follow those positives. Fixtures are never
hardware or hypervisor evidence (README-memory.md).
"""
from __future__ import annotations

import json
from pathlib import Path

from casedir import make_negative


def _unlisted(keep: list[str], bound: str):
    """The manifest keeps only `keep`; borrower `bound` boots without module_blacklist=virtio_gpu and binds it."""
    def mutate(d: Path) -> None:
        private = d / "private"
        (private / "borrowers.json").write_text(json.dumps(keep) + "\n")
        cmdline = private / f"borrowers/{bound}/cmdline.stdout"
        text = cmdline.read_text()
        if " module_blacklist=virtio_gpu" not in text:
            raise SystemExit(f"{d.name}: {bound} has no module_blacklist=virtio_gpu to drop")
        cmdline.write_text(text.replace(" module_blacklist=virtio_gpu", ""))
        (private / f"borrowers/{bound}/virtio-drivers.stdout").write_text("virtio_gpu\n")
    return mutate


def _files(vm: str) -> list[str]:
    return ["private/borrowers.json", f"private/borrowers/{vm}/cmdline.stdout",
            f"private/borrowers/{vm}/virtio-drivers.stdout"]


def generate(fixtures: Path) -> None:
    make_negative(fixtures, "S09", "basic", "borrowers-unlisted",
                  "borrowers.json lists only gpu-a while the case runs lend-guest in lend-tmp, lend-throwaway-4 and "
                  "lend-throwaway-5; lend-throwaway-5 boots without module_blacklist=virtio_gpu and binds virtio_gpu",
                  ["borrower-no-virtio-gpu"], _unlisted(["gpu-a"], "lend-throwaway-5"), _files("lend-throwaway-5"))
    s10 = json.loads((fixtures / "positive/S10/basic/private/borrowers.json").read_text())
    make_negative(fixtures, "S10", "basic", "reuse-incarnation-unlisted",
                  "borrowers.json leaves out lend-reuse@2, the domain recreated with the reused XID, in which the case "
                  "runs lend-guest after `xl destroy lend-reuse`; that incarnation boots without "
                  "module_blacklist=virtio_gpu and binds virtio_gpu", ["borrower-no-virtio-gpu"],
                  _unlisted([n for n in s10 if n != "lend-reuse@2"], "lend-reuse@2"), _files("lend-reuse@2"))
