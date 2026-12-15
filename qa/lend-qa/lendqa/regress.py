"""The S12 regression list (PLAN.md section 4) and a parser for each harness's real output."""
from __future__ import annotations

import fnmatch
import posixpath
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
#: the frontend trees' sources, which frontend-cargo-test tests and frontend-lint lints: the two frontend patch series and
#: the server's build stage
FRONTEND_INPUTS = ("components/xen-routing/*.patch", "components/xen-events/*.patch", "components/virtgpu-host/Containerfile",
                   "components/virtgpu-host/*.patch")
#: r10 (ORCH D3, COMPAT H5): the items whose inputs an S12 context may name itself, `frontend_inputs`: a release that
#: builds the frontend on another base (r10: a port onto qubes-vhost-frontend 890f0694) keeps its series elsewhere in the
#: project. A context without the key, as every r9 record's, has FRONTEND_INPUTS.
FRONTEND_ITEMS = ("frontend-cargo-test", "frontend-lint")
#: where the xen-pvh-layout scripts keep their lab: each stage mounts its own copy of the lab directory there
PVH_LAB = "/srv/qubes-lab/runs/virtgpu.9xi0drYu/pvh-layout"
#: frontend-lint's verdict lines: the exit status of each clippy and rustfmt run, echoed after it
LINT_VERDICT = r"^(clippy|rustfmt) rc=(\d+)$"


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
    #: R6-A7: what the run did, by its harness's own lines (tests run, checks passed, mutants caught), which the final
    #: run must reach again; a run cut short reports less
    counts: dict[str, int] = field(default_factory=dict)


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
    Item("frontend-cargo-test", "build-host", "", ("sh", "-c", "{frontend_cargo_cmd}"), "cargo", inputs=FRONTEND_INPUTS),
    Item("frontend-lint", "build-host", "", ("sh", "-c", "{frontend_lint_cmd}"), "lint",
         verdict=(r"^clippy rc=\d+$", r"^rustfmt rc=\d+$"), inputs=FRONTEND_INPUTS),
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

#: R6-A7 (S12 suite-commands): what a lab may choose in a required item's context command, `<name:part>` in the command
#: shapes below: absolute paths, a container image, podman's resource limits, a cargo container's environment and
#: mounts, cargo's packages and features, and run-tests' test names. The rest of each command is fixed, so the command
#: runs its harness and nothing else.
PARTS = {"path": r"/[\w.+-]+(?:/[\w.+-]+)*",
         "image": r"[a-z0-9][\w./-]*(?::[\w.-]+)?(?:@sha256:[0-9a-f]{64})?",
         "limits": r"(?: --cpus[ =]\d+(?:\.\d+)?)?(?: --memory[ =]\d+[kmg])?(?: --memory-swap[ =]\d+[kmg])?",
         "cargo-env": r"(?: -e (?:CARGO_NET_OFFLINE=true|CARGO_HOME=/cargo|CARGO_BUILD_JOBS=\d+)"
                      r"| -v /[\w.+-]+(?:/[\w.+-]+)*:/[\w.+-]+(?:/[\w.+-]+)*(?::ro)?)*",
         "packages": r"(?: -p [\w-]+| --features [\w,-]+)*",
         "tests": r"(?: qubes\.tests\.[\w.]+(?:/\w+){0,2}/?)+"}


def shape(template: str) -> re.Pattern:
    """A command shape as a regex: the template's text verbatim, each `<name:part>` its PARTS pattern, and a name used
    again the value of its first use"""
    pieces, seen = re.split(r"<(\w+):([\w-]+)>", template), set()
    regex = re.escape(pieces[0])
    for name, part, text in zip(pieces[1::3], pieces[2::3], pieces[3::3]):
        regex += (f"(?P={name})" if name in seen else f"(?P<{name}>{PARTS[part]})") + re.escape(text)
        seen.add(name)
    return re.compile(regex, re.ASCII)


#: xen-pvh-layout's ci.sh and selftest.sh in the component's builder container, the stage's project checkout mounted
#: read-only at its own path and the stage's copy of the lab directory at PVH_LAB, after checking that the lab holds the
#: three built trees (the component README's "Reproduce")
PVH_LAYOUT = {script: shape(
    'l=<lab:path>; for t in base 0001 patched; do test -d $l/artifact/$t/root || { echo "xen-pvh-layout lab $l not prepared: '
    'no artifact/$t; build each tree with builder/build.sh first, after mkdir -p $l/tmp (build.sh exports TMPDIR=$l/tmp)"; '
    'exit 2; }; done; podman run --rm --network=none<limits:limits> --cap-add=SYS_PTRACE '
    f'-v $l:{PVH_LAB} -v <project:path>:<project:path>:ro -w <project:path> <image:image> '
    f'sh components/xen-pvh-layout/test/{script}.sh') for script in ("ci", "selftest")}
#: qubes-core-admin's own run-tests in its image, on the core-admin tree mounted at /work
CORE_ADMIN = shape("podman run --rm --network=none<limits:limits> -v <tree:path>:/work -w /work/qubes-core-admin "
                   "-e QUBES_TEST_SKIP_DEP=1 <image:image> bash -o pipefail -c './run-tests<tests:tests>'")
_CARGO = "podman run --rm --network=none<limits:limits><env:cargo-env> -w <wd:path> <image:image> cargo "
#: one tree's run in frontend_cargo_cmd
CARGO_TEST = shape(_CARGO + "test --locked<packages:packages>")
#: frontend-lint's two runs on one tree (R6-R21): clippy in its short format, every lint capped at warn so that a
#: deny-level finding in one crate does not keep clippy from checking the crates built on it (each finding is still
#: printed), and the files rustfmt would change in the tree's own workspace; both print to stdout, so that each finding
#: is read in the run that printed it, before that run's verdict line
CLIPPY = shape(_CARGO + "clippy --locked --all-targets --message-format=short<packages:packages> -- --cap-lints warn 2>&1")
RUSTFMT = shape(_CARGO + "fmt --check -- -l 2>&1")
CLIPPY_RC, RUSTFMT_RC = '; echo "clippy rc=$?"', '; echo "rustfmt rc=$?"'
#: verify_native.py on the captured native and no-window logs of XEN_NATIVE_RUN, each followed by its exit status
REPLAY = (f'e={XEN_NATIVE_RUN}; python3 qa/kvm/remote/verify_native.py $e-shm-native-final/native/console.log '
          '$e-shm-native-final/native/server.log AMD; echo "native rc=$?"; python3 qa/kvm/remote/verify_native.py '
          '$e-noshm-native-final/native/console.log $e-noshm-native-final/native/server.log AMD; echo "no-window rc=$?"')


def _frame(command: str, head: str, joint: str, tail: str) -> list[str]:
    """The parts of `command` between `head` and `tail`, split at each `joint`; none when it lacks that frame"""
    if not command.startswith(head) or not command.endswith(tail) or len(command) <= len(head) + len(tail):
        return []
    return command[len(head):len(command) - len(tail)].split(joint)


def cargo_runs(command: str) -> list[tuple[str, ...]] | None:
    """frontend_cargo_cmd's runs as (environment and mounts, workdir, image, packages) when the command is `rc=0; <run>
    || rc=1; ... exit $rc` with each run CARGO_TEST's shape, else None"""
    runs = [CARGO_TEST.fullmatch(run) for run in _frame(command, "rc=0; ", " || rc=1; ", " || rc=1; exit $rc")]
    return [m.group("env", "wd", "image", "packages") for m in runs] if runs and all(runs) else None


def lint_runs(command: str) -> list[tuple[str, ...]] | None:
    """frontend_lint_cmd's trees in order, each as (environment and mounts, workdir, image, packages), when the command
    is, for each tree, CLIPPY and then RUSTFMT in the same container setup, each followed by an echo of its exit status;
    else None. A tree is its workdir (R6-R21)."""
    trees = []
    for tree in _frame(command, "", RUSTFMT_RC + "; ", RUSTFMT_RC):
        clippy, _, rustfmt = tree.partition(CLIPPY_RC + "; ")
        c, f = CLIPPY.fullmatch(clippy), RUSTFMT.fullmatch(rustfmt)
        if c is None or f is None or c.group("env", "wd", "image") != f.group("env", "wd", "image"):
            return None
        trees.append(c.group("env", "wd", "image", "packages"))
    return trees or None


def command_problem(item: Item, cfg: dict) -> str | None:
    """R6-A7: why the stage's context `cfg` does not give the required item the command of its harness, or None (an
    item that runs no context command has none to judge). frontend-lint lints its trees each on its own, apart from the
    trees frontend_cargo_cmd tests (R6-R21: baseline lints the upstream bases); lint_mismatch() compares the stages."""
    if item.argv[:2] != ("sh", "-c") or item.where == ATTACHLAB:
        return None
    key = item.argv[2][1:-1]
    command = cfg.get(key)
    if not isinstance(command, str):
        return f"the context configures no {key}"
    if item.parser in PVH_LAYOUT:
        m = PVH_LAYOUT[item.parser].fullmatch(command)
        if m and m["project"] != cfg.get("project"):
            return f"{key} mounts {m['project']}, not the stage's project {cfg.get('project')}"
        ok = m is not None
    elif item.parser == "lint":
        trees = [wd for _, wd, _, _ in lint_runs(command) or []]
        twice = sorted({wd for wd in trees if trees.count(wd) > 1})
        if twice:
            return f"{key} lints {twice} more than once, so each of their findings would count once per run (R6-R22)"
        ok = bool(trees)
    elif item.parser == "unittest":
        ok = CORE_ADMIN.fullmatch(command) is not None
    elif item.parser == "cargo":
        ok = cargo_runs(command) is not None
    else:   # xen-native-replay, the one required markers item
        ok = command == REPLAY
    return None if ok else f"{key} is not {item.name}'s command: {command[:120]!r}"


def lint_mismatch(baseline: dict, final: dict) -> str | None:
    """R6-R21: why the two stages' frontend_lint_cmd do not lint the same trees (workdirs) with identical flags (image,
    packages and features), or None; only the mounts and environment, which name each stage's copies, may differ"""
    lint = [sorted(run[1:] for run in lint_runs(str(cfg.get("frontend_lint_cmd") or "")) or []) for cfg in (baseline, final)]
    return None if lint[0] == lint[1] else f"baseline lints {lint[0]}, final {lint[1]}"


def lint_segments(out: str) -> tuple[list[tuple[str, str, list[str]]], list[str]]:
    """frontend-lint's output cut at its verdict lines: (tool, exit status, the lines its run printed) for each run, in
    order, and the lines after the last verdict line"""
    runs, lines = [], []
    for line in out.splitlines():
        verdict = re.fullmatch(LINT_VERDICT, line)
        if verdict:
            runs.append((verdict[1], verdict[2], lines))
            lines = []
        else:
            lines.append(line)
    return runs, lines


def lint_sequence(out: str, command: str) -> str | None:
    """R6-R22: why frontend-lint's record is not, for each tree of its command in order, one clippy run and one rustfmt
    run each closed by its verdict line, with nothing after the last one; or None"""
    segments, rest = lint_segments(out)
    tools, trees = [tool for tool, _, _ in segments], lint_runs(command) or []
    if tools != ["clippy", "rustfmt"] * len(trees):
        return f"{len(tools)} verdict lines {tools[:6]}, not clippy and rustfmt for each of its {len(trees)} trees"
    extra = [line for line in rest if line.strip()]
    return f"output after its last verdict line: {extra[0][:80]!r}" if extra else None


def tree_path(path: str, wd: str, trees: list[str]) -> str | None:
    """A finding's file as a path in the tree of the run that printed it (its workdir `wd`): cargo prints a file of the
    run's own workspace relative to it and any other file in full. None for a file of another linted tree (a path
    dependency), whose own run lints it (R6-R21)"""
    if not path.startswith("/"):
        return path
    path, wd, others = posixpath.normpath(path), posixpath.normpath(wd), [posixpath.normpath(tree) for tree in trees]
    if path.startswith(wd + "/"):
        return path[len(wd) + 1:]
    if any(path.startswith(tree + "/") for tree in others if tree != wd):
        return None
    return path


def covers(spec: str, path: str) -> bool:
    """Whether the input `spec` (an Item's inputs) names the project file `path`"""
    if spec.endswith("/"):
        return path.startswith(spec)
    folder, _, pattern = spec.rpartition("/")
    parent, _, name = path.rpartition("/")
    return parent == folder and fnmatch.fnmatchcase(name, pattern)


def inputs(item: Item, context: dict) -> tuple[str, ...]:
    """The project files an item reads or builds from (identical-bases): its own inputs, or for FRONTEND_ITEMS the S12
    context's `frontend_inputs` where it has the key, a non-empty list of project paths in the inputs' syntax
    (ValueError otherwise)"""
    if item.name not in FRONTEND_ITEMS or "frontend_inputs" not in context:
        return item.inputs
    given = context["frontend_inputs"]
    if not (isinstance(given, list) and given and all(isinstance(s, str) and s and not s.startswith("/") for s in given)):
        raise ValueError(f"the S12 context's frontend_inputs {given!r} is no list of project paths")
    return tuple(given)


def input_roots(context: dict) -> list[str]:
    """The paths whose files identical-bases lists with `git ls-tree -r`: every item's inputs (inputs(), with the S12
    context's own frontend inputs), a pattern as its directory, and none below another"""
    roots = {spec.rpartition("/")[0] + "/" if "*" in spec else spec for item in ITEMS for spec in inputs(item, context)}
    return sorted(r for r in roots if not any(r != o and o.endswith("/") and r.startswith(o) for o in roots))


def _lines(text: str, regex: str) -> list[str]:
    return re.findall(regex, text, re.M)


def unfinished(item: Item, rc: int | None, out: str, command: str = "") -> str | None:
    """Why a record is not one run of its harness to the harness's own verdict, or None (D2): it started, the shell could
    run it (not exit 126 or 127), it printed the verdict line its parser reads (frontend-lint: both verdict lines of
    each tree of its shell `command`, R6-R22), and it exited with the status that verdict implies (checklines'
    verify.sh: 1 when a check failed), so the record's exit status is evidence of it"""
    if rc is None:
        return "did not start"
    if rc in (126, 127):
        return f"exit {rc}: the command could not run"
    if item.parser in ("markers", "lint"):
        absent = [line for line in item.verdict or item.markers if not re.search(line, out, re.M)]
        if absent:
            return f"no verdict line matching {absent[0]}"
        if item.parser == "lint" and (problem := lint_sequence(out, command)):
            return problem
        return None if rc == 0 else f"exit {rc} after its verdict lines"
    regex, passing = VERDICTS[item.parser]
    said = _lines(out, regex)
    if not said:
        return f"no verdict line matching {regex}"
    passed = all(s == passing for s in said) if item.parser == "cargo" else said[-1] == passing
    agrees = rc == 0 if passed else rc == 1 if item.parser == "checklines" else rc != 0
    return None if agrees else f"exit {rc} contradicts its verdict line {said[-1]!r}"


def parse(item: Item, rc: int | None, out: str, command: str = "") -> Result:
    """Every parser needs the harness's own pass marker, so an empty output never passes. `command` is the record's
    shell command, which the lint parser reads its trees from."""
    parser = item.parser
    if rc is None:
        return Result(False, ["did not start"])
    if parser == "ci":
        last = (_lines(out, r"^CI (PASS|FAIL)$") or ["missing"])[-1]
        counts = {"checks passed": sum(int(n) for n in _lines(out, r"^EXPECTED pass \S+: (\d+) checks passed$")),
                  "mutants caught": len(_lines(out, r"^\S+ CAUGHT$")), "sections identical": len(_lines(out, r"^IDENTICAL "))}
        return Result(rc == 0 and last == "PASS", [] if rc == 0 and last == "PASS" else
                      [f"CI {last} (exit {rc})"] + _lines(out, r"^UNEXPECTED .*$"), counts=counts)
    if parser == "selftest":
        last = (_lines(out, r"^SELFTEST (PASS|FAIL)$") or ["missing"])[-1]
        counts = {"fakes judged as expected": len(_lines(out, r"^(accept|reject) \S+: \1$")),
                  "run.sh statuses as expected": len(_lines(out, r"^run\.sh status for .+: (\d+) \(\1 expected\)$"))}
        return Result(rc == 0 and last == "PASS", [] if rc == 0 and last == "PASS" else
                      [f"SELFTEST {last} (exit {rc})"] + _lines(out, r"^\s+WRONG: .*$"), counts=counts)
    if parser == "checklines":
        fails = _lines(out, r"^FAIL (.+?)(?::.*)?$")
        summary = re.search(r"^(?:all checks passed|(\d+) check\(s\) failed)$", out, re.M)
        counted = summary is not None and int(summary.group(1) or 0) == len(fails)
        problems = ([f"FAIL {name} is not a historical strict failure" for name in fails if name not in HISTORICAL_STRICT_FAILURES]
                    + ([] if counted else ["no check summary matching the FAIL lines"])
                    + ([] if _lines(out, r"^PASS ") else ["no PASS line"])
                    + ([] if rc == (1 if fails else 0) else [f"exit {rc}"]))
        return Result(not problems, fails + problems, counts={"checks reported": len(_lines(out, r"^(?:PASS|FAIL) "))})
    if parser == "unittest":
        # unittest's `test (module.Class...) ... FAIL`, and qubes-core-admin's run-tests' `module/Class/test ... FAIL` and
        # `... ERROR (Exception: message)`
        fails = _lines(out, r"^(\S+ \(\S+\)|\S+/\S+) \.\.\. (?:FAIL|ERROR)(?: \(.*\))?$")
        skipped = sum(int(n) for n in _lines(out, r"skipped=(\d+)"))
        ran = re.search(r"^Ran [1-9]\d* tests?", out, re.M) is not None   # a run of no test proves nothing
        ok_line = re.search(r"^OK(?: \(.*\))?$", out, re.M) is not None
        run = re.search(r"^Ran (\d+) tests?", out, re.M)
        return Result(rc == 0 and ran and ok_line, fails or ([] if rc == 0 and ran and ok_line else [f"exit {rc}"]), skipped,
                      {"tests run": int(run.group(1)) if run else 0})
    if parser == "cargo":
        results = _lines(out, r"^test result: (ok|FAILED)\.")
        fails = _lines(out, r"^test (\S+) \.\.\. FAILED$")
        skipped = sum(int(n) for n in _lines(out, r"(\d+) ignored"))
        passed = sum(int(n) for n in _lines(out, r"^test result: ok\. (\d+) passed"))
        ok = rc == 0 and bool(results) and all(r == "ok" for r in results) and passed > 0
        return Result(ok, fails or ([] if ok else [f"exit {rc}, results {results}, {passed} passed"]), skipped,
                      {"tests passed": passed, "test results": len(results)})
    if parser == "rgba":
        ok = rc == 0 and re.search(RGBA, out, re.M) is not None
        return Result(ok, [] if ok else [f"exit {rc}, RGBA8 {_lines(out, r'^RGBA8: (.*)$')}"])
    if parser == "failures":
        m = re.search(r"^(\d+) failure\(s\)$", out, re.M)
        checked = bool(_lines(out, r"^ok\s+(.+)$"))   # the harness's line per passed check
        ok = rc == 0 and m is not None and m.group(1) == "0" and checked
        return Result(ok, [] if ok else _lines(out, r"^FAIL .*$") or [f"exit {rc}, {m.group(0) if m else 'no summary'}"],
                      counts={"checks passed": len(_lines(out, r"^ok\s+(.+)$"))})
    if parser == "lint":
        # R6-A7, R6-R21: each tree's clippy run (short format, `<file>:<line>:<col>: warning: <message>`, every lint
        # capped at warn) and rustfmt run (the files `cargo fmt --check -- -l` lists) print before their verdict lines, so
        # a finding is read in the run of its tree. A finding is that tree (the run's workdir), its file's path in the
        # tree and its message, without the line: the stages lint the same trees, and the series shifts lines. A file of
        # another linted tree is a path dependency, which that tree's own run lints. Any error line, a clippy run that
        # did not exit 0, a rustfmt run that exited neither 0 nor 1 (1: it listed files), or a record that did not exit
        # 0 (its shell ends with its last verdict line) means a run that did not lint its tree.
        trees = [wd for _, wd, _, _ in lint_runs(command) or []]
        segments, _ = lint_segments(out)
        verdicts = [(tool, code) for tool, code, _ in segments]
        problems = [f"{tool} exit {code}" for tool, code in verdicts if code != "0" and (tool, code) != ("rustfmt", "1")]
        problems += _lines(out, r"^(?:\S+: )?[Ee]rror(?:\[\w+\])?: .*$") + ([] if rc == 0 else [f"exit {rc}"])
        problems += [problem for problem in [lint_sequence(out, command)] if problem]
        counts = {f"{tool} runs": [t for t, _ in verdicts].count(tool) for tool in ("clippy", "rustfmt")}
        findings = []
        for n, (tool, _, lines) in enumerate(segments):
            wd, text = trees[min(n // 2, len(trees) - 1)] if trees else "/", "\n".join(lines)
            found = (re.findall(r"^(\S+?):\d+:\d+: warning: (.+)$", text, re.M) if tool == "clippy" else
                     [(path, "not formatted") for path in _lines(text, r"^(/\S+\.rs)$")])
            findings += [f"{wd}: {own}: {message}" for path, message in found
                         for own in [tree_path(path, wd, trees)] if own is not None]
        return Result(bool(verdicts) and not problems, sorted(findings) + problems, counts=counts)
    if parser == "markers":
        missing = [marker for marker in item.markers if not re.search(marker, out, re.M)]
        ok = rc == 0 and bool(item.markers) and not missing
        return Result(ok, [] if ok else [f"exit {rc}"] + [f"no line matching {marker}" for marker in missing])
    raise ValueError(f"unknown parser {parser}")
