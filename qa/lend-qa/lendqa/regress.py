"""The S12 regression list (PLAN.md section 4) and a parser for each harness's real output."""
from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field

ATTACHLAB = "attachlab"
RGBA = r"^RGBA8: ff0000ff 00ff00ff$"
#: pvh-config's check.py fails these six strict libvirt sanitizer checks in every recorded run. PLAN.md section 4:
#: report them against the same baseline, never turn them green by disabling flags.
HISTORICAL_STRICT_FAILURES = frozenset({
    "libvirt-12.8.0-cap", "libvirt-12.8.0-nocap", "libvirt-10.5.0-cap-prefix", "libvirt-10.5.0-cap-postfix",
    "libvirt-10.5.0-nocap-prefix", "libvirt-10.5.0-nocap-postfix"})
#: what both xen-pvh-layout harnesses run: the builder image and build.sh that build the three trees, the patch series the
#: trees are built from, and test/ (ci.sh, run.sh, the C harness, its checkers and mutants)
PVH_LAYOUT_INPUTS = ("components/xen-pvh-layout/builder/", "components/xen-pvh-layout/test/",
                     "components/xen-pvh-layout/*.patch")
#: qa/render's image: its Containerfile and the three files that Containerfile copies
RENDER_INPUTS = ("qa/render/Containerfile", "qa/render/Makefile", "qa/render/render-check.c", "qa/render/vtest.sh")
#: the captured xen-native run that xen-native-replay's verify_native.py reads (the context example's replay command)
XEN_NATIVE_RUN = "qa/xen-native/evidence/20261208T0855Z"


@dataclass(frozen=True)
class Item:
    name: str
    where: str
    cwd: str
    argv: tuple[str, ...]
    parser: str
    markers: tuple[str, ...] = ()
    #: a `markers` harness's verdict lines: what it prints once it has judged itself, passed or not (else its markers)
    verdict: tuple[str, ...] = ()
    #: the project files the item's run reads or builds from (identical-bases): `dir/` is every file below dir, a last
    #: part with `*` the matching files directly in its directory, anything else that one file
    inputs: tuple[str, ...] = ()

    @property
    def blocking(self) -> bool:
        """Decision 6 and PLAN.md A30: the Intel attachlab harnesses are supplementary controls that never block. Every
        other item runs on the AMD host and must pass in the final run."""
        return self.where != ATTACHLAB


@dataclass
class Result:
    passed: bool
    failures: list[str] = field(default_factory=list)
    skipped: int = 0


ITEMS = (
    Item("xen-pvh-layout-ci", "build-host", "", ("sh", "-c", "{xen_pvh_layout_ci_cmd}"), "ci", inputs=PVH_LAYOUT_INPUTS),
    Item("xen-pvh-layout-selftest", "build-host", "", ("sh", "-c", "{xen_pvh_layout_selftest_cmd}"), "selftest",
         inputs=PVH_LAYOUT_INPUTS),
    Item("pvh-config-verify", "build-host", "components/pvh-config", ("bash", "verify/verify.sh", "{work}/config-verify"), "checklines",
         inputs=("components/pvh-config/verify/",
                 "components/pvh-config/0001-templates-add-a-virtio-GPU-only-for-an-explicitly-op.patch",
                 "components/pvh-config/0021-libxl-add-a-virtio-GPU-to-PVH-domains.patch",
                 "components/pvh-config/10.5.0-3/0020-libxl-add-a-virtio-GPU-to-PVH-domains.patch",
                 "components/pvh-config/lab/xen-user.xml",
                 "components/xen-pvh-layout/0001-tools-libxl-Set-up-virtio-mmio-devices-for-x86-PVH-g.patch")),
    Item("core-admin-cases", "build-host", "", ("sh", "-c", "{core_admin_cmd}"), "unittest",
         inputs=("components/pvh-config/0001-templates-add-a-virtio-GPU-only-for-an-explicitly-op.patch",
                 "components/gpu-lifecycle/*.patch")),
    Item("frontend-cargo-test", "build-host", "", ("sh", "-c", "{frontend_cargo_cmd}"), "cargo",
         inputs=("components/xen-routing/*.patch", "components/xen-events/*.patch", "components/virtgpu-host/Containerfile",
                 "components/virtgpu-host/*.patch")),
    Item("render-llvmpipe", "build-host", "", ("podman", "run", "--rm", "--network=none", "qubes-render-check"), "rgba",
         inputs=RENDER_INPUTS),
    Item("render-vtest", "build-host", "", ("podman", "run", "--rm", "--network=none", "qubes-render-check", "sh", "./vtest.sh"), "rgba",
         inputs=RENDER_INPUTS),
    Item("kvm-harness-negative", "build-host", "", ("qa/kvm/tests/harness-negative.sh",), "failures",
         inputs=("qa/kvm/tests/harness-negative.sh", "qa/kvm/run-kvm-smoke.sh", "qa/kvm/remote/", "qa/render/render-check.c",
                 "components/virtgpu-host/Containerfile", "components/virtgpu-host/0*.patch")),
    Item("qubes-disposable-control", ATTACHLAB, "", ("sh", "-c", "{attachlab_cmd_disposable_control}"), "markers",
         (r"^virtio GPU devices: 0$", RGBA)),
    Item("qubes-selection-control", ATTACHLAB, "", ("sh", "-c", "{attachlab_cmd_selection_control}"), "markers",
         (r"^both disposables copied the test template value; neither was selected$",)),
    Item("qubes-disposable-attachment-control", ATTACHLAB, "", ("sh", "-c", "{attachlab_cmd_attachment_control}"), "markers",
         (r"^Control only: guest boot and GPU absence checked; no attachment or rendering tested\.$",)),
    Item("qubes-disposable-attachment", ATTACHLAB, "", ("sh", "-c", "{attachlab_cmd_attachment}"), "markers",
         (r"^Expected present: ", r"^virtio GPU devices: 1$", r"^virtio device: \S+; driver: virtio_gpu; render node: /dev/dri/renderD\d+$")),
    Item("qubes-backend-lifecycle", ATTACHLAB, "", ("sh", "-c", "{attachlab_cmd_backend_lifecycle}"), "markers",
         (r"^LIFECYCLE_RESULT ", r'"match": true')),
    Item("xen-buffer-grant", ATTACHLAB, "", ("sh", "-c", "{attachlab_cmd_buffer_grant}"), "markers",
         (r"^grant mapping: ff0000ff 00ff00ff$", r"^Consumer exit: 0; publisher exit: 0$")),
    Item("xen-buffer-dmabuf", ATTACHLAB, "", ("sh", "-c", "{attachlab_cmd_buffer_dmabuf}"), "markers",
         (r"^dma-buf: 4096 bytes$", r"^Consumer exit: 0; publisher exit: 0$")),
    Item("xen-frame-lab-frame", ATTACHLAB, "", ("sh", "-c", "{attachlab_cmd_lab_frame}"), "markers",
         (r"^CAPTURE color=", r'^  "verdict": "PASS"$')),
    Item("xen-frame-lab-virgl", ATTACHLAB, "", ("sh", "-c", "{attachlab_cmd_lab_virgl}"), "markers",
         (r"^VIRGL_RESULT ", r'"match": true')),
    Item("xen-native-replay", "build-host", "", ("sh", "-c", "{xen_native_replay_cmd}"), "markers",
         (r"^native rc=0$", r"^no-window rc=1$"), (r"^native rc=\d+$", r"^no-window rc=\d+$"),
         inputs=("qa/kvm/remote/verify_native.py", "qa/kvm/remote/verify_capture.py",
                 *(f"{XEN_NATIVE_RUN}-{run}-native-final/native/{log}" for run in ("shm", "noshm")
                   for log in ("console.log", "server.log")))),
)
#: each parser's verdict line, which its harness prints once it has judged itself, and the part of it that says pass
VERDICTS = {"ci": (r"^CI (PASS|FAIL)$", "PASS"), "selftest": (r"^SELFTEST (PASS|FAIL)$", "PASS"),
            "checklines": (r"^(all checks passed|\d+ check\(s\) failed)$", "all checks passed"),
            "unittest": (r"^(OK|FAILED)(?: \(.*\))?$", "OK"), "cargo": (r"^test result: (ok|FAILED)\.", "ok"),
            "rgba": (r"^RGBA8: (.*)$", RGBA[len("^RGBA8: "):-1]), "failures": (r"^(\d+) failure\(s\)$", "0")}


def covers(spec: str, path: str) -> bool:
    """Whether the input `spec` (an Item's inputs) names the project file `path`"""
    if spec.endswith("/"):
        return path.startswith(spec)
    folder, _, pattern = spec.rpartition("/")
    parent, _, name = path.rpartition("/")
    return parent == folder and fnmatch.fnmatchcase(name, pattern)


def input_roots() -> list[str]:
    """The paths whose files identical-bases lists with `git ls-tree -r`: every item's inputs, a pattern as its
    directory, and none below another"""
    roots = {spec.rpartition("/")[0] + "/" if "*" in spec else spec for item in ITEMS for spec in item.inputs}
    return sorted(r for r in roots if not any(r != o and o.endswith("/") and r.startswith(o) for o in roots))


def _lines(text: str, regex: str) -> list[str]:
    return re.findall(regex, text, re.M)


def unfinished(item: Item, rc: int | None, out: str) -> str | None:
    """Why a record is not one run of its harness to the harness's own verdict, or None (D2): it started, the shell could
    run it (not exit 126 or 127), it printed the verdict line its parser reads, and it exited with the status that
    verdict implies (checklines' verify.sh: 1 when a check failed), so the record's exit status is evidence of it"""
    if rc is None:
        return "did not start"
    if rc in (126, 127):
        return f"exit {rc}: the command could not run"
    if item.parser == "markers":
        absent = [line for line in item.verdict or item.markers if not re.search(line, out, re.M)]
        if absent:
            return f"no verdict line matching {absent[0]}"
        return None if rc == 0 else f"exit {rc} after its verdict lines"
    regex, passing = VERDICTS[item.parser]
    said = _lines(out, regex)
    if not said:
        return f"no verdict line matching {regex}"
    passed = all(s == passing for s in said) if item.parser == "cargo" else said[-1] == passing
    agrees = rc == 0 if passed else rc == 1 if item.parser == "checklines" else rc != 0
    return None if agrees else f"exit {rc} contradicts its verdict line {said[-1]!r}"


def parse(item: Item, rc: int | None, out: str) -> Result:
    """Every parser needs the harness's own pass marker, so an empty output never passes."""
    parser = item.parser
    if rc is None:
        return Result(False, ["did not start"])
    if parser == "ci":
        last = (_lines(out, r"^CI (PASS|FAIL)$") or ["missing"])[-1]
        return Result(rc == 0 and last == "PASS", [] if rc == 0 and last == "PASS" else
                      [f"CI {last} (exit {rc})"] + _lines(out, r"^UNEXPECTED .*$"))
    if parser == "selftest":
        last = (_lines(out, r"^SELFTEST (PASS|FAIL)$") or ["missing"])[-1]
        return Result(rc == 0 and last == "PASS", [] if rc == 0 and last == "PASS" else
                      [f"SELFTEST {last} (exit {rc})"] + _lines(out, r"^\s+WRONG: .*$"))
    if parser == "checklines":
        fails = _lines(out, r"^FAIL (.+?)(?::.*)?$")
        summary = re.search(r"^(?:all checks passed|(\d+) check\(s\) failed)$", out, re.M)
        counted = summary is not None and int(summary.group(1) or 0) == len(fails)
        problems = ([f"FAIL {name} is not a historical strict failure" for name in fails if name not in HISTORICAL_STRICT_FAILURES]
                    + ([] if counted else ["no check summary matching the FAIL lines"])
                    + ([] if _lines(out, r"^PASS ") else ["no PASS line"])
                    + ([] if rc == (1 if fails else 0) else [f"exit {rc}"]))
        return Result(not problems, fails + problems)
    if parser == "unittest":
        # unittest's `test (module.Class...) ... FAIL`, and qubes-core-admin's run-tests' `module/Class/test ... FAIL` and
        # `... ERROR (Exception: message)`
        fails = _lines(out, r"^(\S+ \(\S+\)|\S+/\S+) \.\.\. (?:FAIL|ERROR)(?: \(.*\))?$")
        skipped = sum(int(n) for n in _lines(out, r"skipped=(\d+)"))
        ran = re.search(r"^Ran [1-9]\d* tests?", out, re.M) is not None   # a run of no test proves nothing
        ok_line = re.search(r"^OK(?: \(.*\))?$", out, re.M) is not None
        return Result(rc == 0 and ran and ok_line, fails or ([] if rc == 0 and ran and ok_line else [f"exit {rc}"]), skipped)
    if parser == "cargo":
        results = _lines(out, r"^test result: (ok|FAILED)\.")
        fails = _lines(out, r"^test (\S+) \.\.\. FAILED$")
        skipped = sum(int(n) for n in _lines(out, r"(\d+) ignored"))
        passed = sum(int(n) for n in _lines(out, r"^test result: ok\. (\d+) passed"))
        ok = rc == 0 and bool(results) and all(r == "ok" for r in results) and passed > 0
        return Result(ok, fails or ([] if ok else [f"exit {rc}, results {results}, {passed} passed"]), skipped)
    if parser == "rgba":
        ok = rc == 0 and re.search(RGBA, out, re.M) is not None
        return Result(ok, [] if ok else [f"exit {rc}, RGBA8 {_lines(out, r'^RGBA8: (.*)$')}"])
    if parser == "failures":
        m = re.search(r"^(\d+) failure\(s\)$", out, re.M)
        checked = bool(_lines(out, r"^ok\s+(.+)$"))   # the harness's line per passed check
        ok = rc == 0 and m is not None and m.group(1) == "0" and checked
        return Result(ok, [] if ok else _lines(out, r"^FAIL .*$") or [f"exit {rc}, {m.group(0) if m else 'no summary'}"])
    if parser == "markers":
        missing = [marker for marker in item.markers if not re.search(marker, out, re.M)]
        ok = rc == 0 and bool(item.markers) and not missing
        return Result(ok, [] if ok else [f"exit {rc}"] + [f"no line matching {marker}" for marker in missing])
    raise ValueError(f"unknown parser {parser}")
