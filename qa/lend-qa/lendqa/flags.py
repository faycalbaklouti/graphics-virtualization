"""GOAL.md's S table: each case's exact flags, their help text and the scenario values."""
from __future__ import annotations

import argparse

GOAL: dict[str, list[tuple[str, object, str]]] = {
    "S01": [("stock-then-candidate", True, "probe the stock packages, then the candidate update"),
            ("bootnext-roundtrip", True, "Qubes -> Debian recovery -> Qubes through BootNext")],
    "S02": [("app", "gpu-a", "qube opted in by its own UUID"),
            ("control", "gpu-off", "qube without the opt-in"),
            ("disp-copy", True, "DispVM whose value is copied from its template, then one opted in by its own UUID"),
            ("clone", True, "clone of the opted-in qube"),
            ("restart", True, "unset the feature on the app and restart it")],
    "S03": [("app", "gpu-a", "opted-in qube that renders"),
            ("pixels", "256x128", "size of the exported readback"),
            ("no-window-control", True, "repeat in the no-window fixture and with software Mesa")],
    "S04": [("app", "gpu-a", "opted-in qube that presents"),
            ("api", "vulkan-xcb", "client API"),
            ("wsi", "sw", "MESA_VK_WSI_DEBUG value"),
            ("markers", 2, "number of nonce frames")],
    "S05": [("memfd", True, "lend a patterned shared memfd"),
            ("move-pages", True, "migrate lent pages between NUMA nodes"),
            ("pageout", True, "reclaim lent pages with MADV_PAGEOUT"),
            ("keep-slot", True, "keep the same slot and GFNs throughout")],
    "S06": [("amdgpu-bo", True, "lend a CPU-mappable amdgpu buffer object"),
            ("evict", "vram,gtt", "debugfs evictions to trigger"),
            ("keep-slot", True, "keep the same slot throughout")],
    "S07": [("vcpus", 4, "borrower threads, one per vCPU"),
            ("hot-pages", 256, "pages invalidated per round"),
            ("rounds", 1000, "invalidation rounds"),
            ("deadline-ms", 250, "maximum blockable callback"),
            ("trace-order", True, "check XSA-535 order from Xen and Linux traces")],
    "S08": [("matrix", "present,revoked", "page states to test"),
            ("actors", "borrower,peer,dom0", "who tries to reach the lent pages"),
            ("ordinary-ram-control", True, "run each operation on ordinary RAM too")],
    "S09": [("restricted", True, "non-root frontend with one restricted fd"),
            ("ro", True, "read-only memfd and DRM mappings"),
            ("fail-in", True, "unresolvable faults: loss, read-only write, no slot"),
            ("mm-races", True, "non-blockable invalidate, blockable retry, concurrent MAP")],
    "S10": [("race", "del,munmap,exec,close,borrower-death,lender-death", "teardown events, one at a time"),
            ("reuse-xid", True, "recreate the borrower with the same XID")],
    "S11": [("apps", "gpu-a,gpu-b", "two opted-in qubes"),
            ("kill-one", True, "stop the first qube's backend"),
            ("restart-qubesd", True, "restart qubesd while both run"),
            ("probe-sandbox", True, "probe the renderer's confinement")],
    "S12": [("suite", "established", "regression list of PLAN.md section 4"),
            ("baseline-and-final", True, "run on the baseline and the final trees")],
}


def key(flag: str) -> str:
    return flag.replace("-", "_")


def add_flags(parser: argparse.ArgumentParser, case: str) -> None:
    for flag, value, text in GOAL[case]:
        if value is True:
            parser.add_argument(f"--{flag}", action="store_true", help=text)
        else:
            parser.add_argument(f"--{flag}", type=type(value), metavar=key(flag).upper(), required=True,
                                help=f"{text} (GOAL: {value})")


def scenario(case: str) -> dict:
    return {key(flag): value for flag, value, _ in GOAL[case]}


def normalized(flags: dict) -> dict:
    return {k: ",".join(map(str, v)) if isinstance(v, list) else v for k, v in flags.items()}


def invocation_outcome(case: str, flags: dict) -> tuple[bool, str]:
    want, got = scenario(case), normalized(flags)
    wrong = [f"{k}={got.get(k)!r} (GOAL {v!r})" for k, v in want.items() if got.get(k) != v]
    extra = [k for k, v in got.items() if k not in want and v not in (False, None)]
    if wrong or extra:
        return False, "; ".join(wrong + [f"unknown flag {k}" for k in extra])
    return True, "flags equal the GOAL scenario"


def csv(flags: dict, name: str) -> list[str]:
    value = flags[name]
    return value if isinstance(value, list) else str(value).split(",")
