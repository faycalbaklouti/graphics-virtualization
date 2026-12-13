"""S12 positive set: the established suite, run on bases with identical suite inputs before and after the change.

Copied verbatim from the project's published logs at commit d5ebc231 (d_data/s12, sha256 in
PROVENANCE.md): the xen-pvh-layout ci.sh and selftest.sh output, pvh-config's check.py summary with its
six historical strict libvirt failures, verify_frames.py's verdict and verify_native.py's two xen-native
verdicts. Everything else follows the harnesses' own print statements (qa/kvm/tests/harness-negative.sh,
qa/qubes/*, qa/render, verify_software_frame.py, verify_virgl.py) with hand-chosen names and numbers.
Both stages print the same results; only times differ. Each stage's suite-inputs record prints `git ls-tree -r <rev> --
<ROOTS>` of the project, copied verbatim (d_data/s12/suite-inputs-<rev>.txt). The context commands have the shapes of
the published S12 run s12-final-20261210T153027Z (podman runs of the harnesses on each stage's own trees). frontend-lint
(R6-R21) lints three trees each on its own, side by side at /src in both stages, and prints clippy's short format and
rustfmt's `-l` list to stdout before each verdict line, as Fedora 44's cargo 1.100.0, clippy 0.1.100 and rustfmt 1.11.0
print them, with the upstream findings that components/xen-routing/upstream-baseline.log records for xen-vhost-frontend.

Six sets: `basic`; `upstream-lint`, where the vhost and rust-vmm-xen trees also report the three findings in upstream
lines that the real run s12-r6-20261211T043651Z showed, at the base's lines in baseline and the head's in final, and
final's frontend run prints them again for its path dependencies; `real-bases`, update r6's two stages: baseline at d5ebc231 and final at f2ecab3b, whose listings
differ only in files that are no item's input (xen-pvh-layout's README.md and staging/); `attachlab-not-run`, where the context configures no attachlab harness, so the collector
records each of them as not started (decision 6: they are non-blocking); `attachlab-red`, where every attachlab
harness ran and passed in the baseline and exited 1 with no output in the final run (PLAN.md A30: an Intel run is a
supplementary control that never blocks); and `baseline-red`, where kvm-harness-negative had one failed check in the
baseline and none in the final run.
"""
import base64
import json
from pathlib import Path

from casedir import CaseDir, make_negative
from d_common import GUEST_KERNEL, LLVMPIPE_NAME, MS, S, data, fresh

FLAGS = {"suite": "established", "baseline_and_final": True}
ARGV = ["lend-qa", "S12", "collect", "--suite", "established", "--baseline-and-final"]
PROJECT = "d5ebc231022834d7284e49d01b135507cbc72780"
#: update r6's final stage (real-bases): a later revision with the same suite inputs
FINAL_PROJECT = "f2ecab3b887d0afd542837e046346fbe1db3c5d4"
#: the paths whose files the suite-inputs record lists (lend-qa's input roots, RAW-FORMAT.md S12)
ROOTS = ["components/gpu-lifecycle/",
         "components/pvh-config/0001-templates-add-a-virtio-GPU-only-for-an-explicitly-op.patch",
         "components/pvh-config/0021-libxl-add-a-virtio-GPU-to-PVH-domains.patch",
         "components/pvh-config/10.5.0-3/0020-libxl-add-a-virtio-GPU-to-PVH-domains.patch",
         "components/pvh-config/lab/xen-user.xml", "components/pvh-config/verify/", "components/virtgpu-host/",
         "components/xen-events/", "components/xen-pvh-layout/", "components/xen-routing/", "qa/kvm/remote/",
         "qa/kvm/run-kvm-smoke.sh", "qa/kvm/tests/harness-negative.sh", "qa/render/Containerfile", "qa/render/Makefile",
         "qa/render/render-check.c", "qa/render/vtest.sh",
         "qa/xen-native/evidence/20261208T0855Z-noshm-native-final/native/console.log",
         "qa/xen-native/evidence/20261208T0855Z-noshm-native-final/native/server.log",
         "qa/xen-native/evidence/20261208T0855Z-shm-native-final/native/console.log",
         "qa/xen-native/evidence/20261208T0855Z-shm-native-final/native/server.log"]
#: the lab directory that the xen-pvh-layout scripts hard-code
LAB = "/srv/qubes-lab/runs/virtgpu.9xi0drYu/pvh-layout"
TREES = {"project": PROJECT, "core-admin": "5c1e0fb1e8a4d2c7b6f30a91d5e7c4b2a8f6d031",
         "xen-vhost-frontend": "3c6641d3be7ecd2ae9ef2924db54873dbd011042",
         "vhost": "9a1f3e0c7b5d2468ace13579bdf02468ace13579"}
W = "/srv/qubes-lab/runs/lend-qa-s12"
CORE_ADMIN_IMAGE = "localhost/pvh-config-verify:verify-run-1"
RUST_IMAGE = "localhost/lend-qa-s12-rust:f44"
#: frontend-lint's trees (R6-R21), each linted on its own at /src/<tree>: (tree, the crate its clippy run checks, cargo's
#: packages and features); the frontend is one package, and the other two trees give it the crates linted here
LINT_TREES = (("frontend", "xen-vhost-frontend v0.4.0", ""),
              ("vhost", "vhost-user-frontend v0.1.0", " -p vhost-user-frontend --features xen"),
              ("rust-vmm-xen", "xen-ioctls v0.1.0", " -p xen-bindings -p xen-ioctls -p xen-store"))
#: tree: (clippy's findings in its short format, the files rustfmt would change), in both stages: xen-vhost-frontend's
#: upstream findings (xen-routing's upstream-baseline.log), every lint capped at warn; the other trees have none
LINT = {"frontend": (["src/mmio.rs:27:20: warning: unused import: `desc::Descriptor`",
                      "src/mmio.rs:27:26: warning: use of deprecated type alias `virtio_queue::desc::Descriptor`: "
                      "Descriptor has been deprecated. Please use RawDescriptor",
                      "src/xs.rs:9:5: warning: unused import: `xenbus_state_XenbusStateConnected`",
                      "src/device.rs:83:5: warning: field `xec` is never read",
                      "src/xfm.rs:67:46: warning: mutable borrow from immutable input(s)"],
                     ["src/device.rs", "src/mmio.rs", "src/xfm.rs"]),
        "vhost": ([], []), "rust-vmm-xen": ([], [])}
#: upstream-lint: the real run's findings in upstream lines, at the base's lines in baseline and the head's in final
#: (the series adds lines above each)
UPSTREAM_LINT = {stage: {"vhost": [f"crates/vhost-user-frontend/src/vhost_user/vu_common_ctrl.rs:{at}: warning: use of "
                                   "deprecated type alias `virtio_queue::desc::Descriptor`: Descriptor has been "
                                   "deprecated. Please use RawDescriptor" for at in lines],
                         "rust-vmm-xen": [f"xen-ioctls/src/xdm/xdm.rs:{xdm}:9: warning: unused variable: `level`"]}
                 for stage, lines, xdm in (("baseline", ("27:26", "201:55"), 262), ("final", ("29:26", "374:55"), 269))}
#: attachlab item -> the context key of its command (lend-qa's regression list)
ATTACHLAB_KEYS = {
    "qubes-disposable-control": "attachlab_cmd_disposable_control", "qubes-selection-control": "attachlab_cmd_selection_control",
    "qubes-disposable-attachment-control": "attachlab_cmd_attachment_control",
    "qubes-disposable-attachment": "attachlab_cmd_attachment", "qubes-backend-lifecycle": "attachlab_cmd_backend_lifecycle",
    "xen-buffer-grant": "attachlab_cmd_buffer_grant", "xen-buffer-dmabuf": "attachlab_cmd_buffer_dmabuf",
    "xen-frame-lab-frame": "attachlab_cmd_lab_frame", "xen-frame-lab-virgl": "attachlab_cmd_lab_virgl"}
RED_CHECK = "native evidence fetched"
RGBA_LINE = "RGBA8: ff0000ff 00ff00ff\n"
SOFTWARE = f"Mesa driver: swrast\nGL renderer: {LLVMPIPE_NAME}\n" + RGBA_LINE
TWO_PIXELS_B64 = base64.b64encode(bytes((255, 0, 0, 255, 0, 255, 0, 255))).decode()
NEGATIVE_HARNESS = [  # qa/kvm/tests/harness-negative.sh: (what, exit status for expect() or None for check())
    ("fresh invocation with nothing to fetch fails", 1), ("second fresh invocation", 1),
    ("each invocation gets its own work dir", None), ("owner markers (name prefixes) differ", None),
    ("upload carries render-check.c and the server recipe", None),
    ("requested virgl without crosvm-gpu fails the run", 1), ("crossdomain evidence still fetched", None),
    ("unbuilt virgl recorded and fetched", None), ("failing crossdomain runner fails the run", 1),
    ("failed mode evidence fetched", None), ("later mode still ran and was fetched", None),
    ("all three modes passing exits 0", 0), ("venus evidence fetched", None), ("reusing a run id is refused", 2),
    ("parent directory is not a fetchable run", 2), ("current directory is not a fetchable run", 2),
    ("existing run evidence left intact", None), ("requested native without its inputs fails the run", 1),
    ("unbuilt native recorded and fetched", None),
    ("native without an i915 or amdgpu render node fails the run", 1), ("missing GPU recorded and fetched", None),
    ("native with an i915 render node passes", 0), ("native runner got that render node and vendor", None),
    ("native evidence fetched", None), ("native and its stock-Mesa control together pass", 0),
    ("control evidence fetched", None), ("driver refuses an unowned SMOKE_WORK", 2),
    ("stages.sh refuses an unowned WORK", 2), ("unowned dir untouched", None), ("SMOKE_WORK=/ refused", 2),
    ("relative SMOKE_WORK refused", 2), ("SMOKE_WORK with .. refused", 2),
    ("shell metacharacters in MODES refused", 2), ("command substitution in RUN_ID refused", 2),
    ("quote in CARGO_SEED refused", 2), ("option-like SMOKE_HOST refused", 2), ("no injected command ran", None),
    ("teardown of the owned work dir", 0), ("build trees removed", None), ("run evidence kept", None),
    ("sibling dir untouched", None), ("images selected by this work dir's label only", None)]
CORE_ADMIN_CASES = (  # run-tests ids (module/Class/method) of update r6's core-admin run
    [f"qubes.tests.vm.qubesvm/TC_90_QubesVM/test_600_libvirt_xml_{t}"
     for t in ("pvh", "pvh_no_initramfs", "pvh_no_membalance", "pvh_virtgpu")]
    + [f"qubes.tests.vm.dispvm/TC_00_DispVM/{t}"
       for t in ("test_000_from_appvm", "test_010_create_direct", "test_011_create_direct_generate_name")]
    + [f"qubes.tests.ext_virtgpu/TC_00_VirtGPU/{t}" for t in (
        "test_000_server_only_where_template_adds_gpu", "test_010_spawn_starts_server", "test_011_spawn_native",
        "test_012_not_opted_in", "test_013_spawn_fails_without_server", "test_014_spawn_fails_with_stale_server",
        "test_015_server_sandbox", "test_020_stopped_after_opt_out", "test_021_stopped_after_qubesd_restart",
        "test_022_stop_failure_is_logged")])
CARGO = {  # tree: (crate target, binary hash, tests)
    "xen-vhost-frontend": ("src/main.rs", "xen_vhost_frontend-5c1d0e9a7b3f2416", [
        "device::tests::legacy_sockets_follow_discovery_order", "device::tests::per_domain_sockets_survive_re_adding",
        "device::tests::per_domain_sockets_ignore_concurrent_discovery_order",
        "interrupt::tests::drop_stops_forwarding_and_releases_notify",
        "interrupt::tests::signals_before_start_are_one_notification",
        "mmio::tests::userspace_queue_notify_kicks_only_the_named_queue", "interrupt::tests::notifies_once_per_signal"]),
    "vhost": ("src/lib.rs", "vhost-0e81f4c2a9d7b356", [
        "vhost_user::connection::tests::create_listener", "vhost_user::connection::tests::accept_connection",
        "vhost_user::connection::tests::send_data", "vhost_user::message::tests::check_master_request_code",
        "vhost_user::message::tests::msg_header_ops"]),
}


def run_tests_output(seconds: str) -> str:
    """qubes-core-admin's ./run-tests writes this to stdout"""
    lines = [f"{case} ... ok" for case in CORE_ADMIN_CASES]
    return "\n".join(lines) + "\n\n" + "-" * 70 + f"\nRan {len(CORE_ADMIN_CASES)} tests in {seconds}s\n\nOK\n"


def cargo_output(stage: str) -> tuple[str, str]:
    out, err = [], []
    for n, (tree, (target, binary, tests)) in enumerate(CARGO.items()):
        version = "0.4.0" if tree == "xen-vhost-frontend" else "0.14.0"
        err += [f"   Compiling {tree} v{version} (/work/{tree})",
                f"    Finished `test` profile [unoptimized + debuginfo] target(s) in {41.07 + 3 * n + (stage == 'final') * 0.6:.2f}s",
                f"     Running unittests {target} (target/debug/deps/{binary})"]
        out += ["", f"running {len(tests)} tests"] + [f"test {t} ... ok" for t in tests]
        out += ["", f"test result: ok. {len(tests)} passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.01s", ""]
        if target == "src/lib.rs":
            err.append(f"   Doc-tests {tree}")
            out += ["", "running 0 tests", "",
                    "test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s", ""]
    return "\n".join(out) + "\n", "\n".join(err) + "\n"


def commands(stage: str) -> dict[str, str]:
    """The shell commands that the stage's context gives collect for the items it runs with `sh -c`: the
    xen-pvh-layout, core-admin, cargo and lint runs, the replay and, where the context has an attachlab, its harnesses
    (lend-qa's regression list)"""
    w = f"{W}/{stage}"
    tests = " ".join(CORE_ADMIN_CASES)
    return {
        "xen_pvh_layout_ci_cmd": pvh_layout(stage, "ci.sh"),
        "xen_pvh_layout_selftest_cmd": pvh_layout(stage, "selftest.sh"),
        "core_admin_cmd": (f"podman run --rm --network=none --cpus 2 --memory 4g --memory-swap 4g -v {w}/core-admin:/work "
                           f"-w /work/qubes-core-admin -e QUBES_TEST_SKIP_DEP=1 {CORE_ADMIN_IMAGE} bash -o pipefail -c "
                           f"'./run-tests {tests}'"),
        "frontend_cargo_cmd": "rc=0; " + "".join(f"{cargo_run(stage, tree)} test --locked || rc=1; " for tree in CARGO)
                              + "exit $rc",
        "frontend_lint_cmd": "; ".join(f"{lint_run(stage, tree)} clippy --locked --all-targets --message-format=short"
                                       f"{packages} -- --cap-lints warn 2>&1; echo \"clippy rc=$?\"; {lint_run(stage, tree)} "
                                       "fmt --check -- -l 2>&1; echo \"rustfmt rc=$?\"" for tree, _, packages in LINT_TREES),
        "xen_native_replay_cmd": ("e=qa/xen-native/evidence/20261208T0855Z; python3 qa/kvm/remote/verify_native.py "
                                  "$e-shm-native-final/native/console.log $e-shm-native-final/native/server.log AMD; "
                                  "echo \"native rc=$?\"; python3 qa/kvm/remote/verify_native.py "
                                  "$e-noshm-native-final/native/console.log $e-noshm-native-final/native/server.log AMD; "
                                  "echo \"no-window rc=$?\""),
        "attachlab_cmd_disposable_control": f"qa/qubes/disposable-control default-dvm < {w}/render-check",
        "attachlab_cmd_selection_control": f"qa/qubes/selection-control default-dvm {w}/selection.sh",
        "attachlab_cmd_attachment_control": (f"bash qa/qubes/disposable-attachment --private-lab-control default-dvm "
                                             f"{GUEST_KERNEL} qa/qubes/guest-inventory {w}/render-check"),
        "attachlab_cmd_attachment": (f"bash qa/qubes/disposable-attachment --private-lab default-dvm {GUEST_KERNEL} "
                                     f"qa/qubes/guest-inventory {w}/render-check"),
        "attachlab_cmd_backend_lifecycle": (f"qa/qubes/backend-lifecycle --private-lab {w}/share default-dvm {GUEST_KERNEL} "
                                            f"| tee {w}/lifecycle.log && python3 qa/qubes/verify_software_frame.py {w}/lifecycle.log"),
        "attachlab_cmd_buffer_grant": f"qa/xen-buffer/qubes-pair default-dvm {w}/render-check {w}/grant-frame grant",
        "attachlab_cmd_buffer_dmabuf": (f"qa/xen-buffer/qubes-pair --private-lab-receiver-kernel {GUEST_KERNEL} default-dvm "
                                        f"{w}/render-check {w}/grant-frame dmabuf"),
        "attachlab_cmd_lab_frame": (f"qa/xen-frame/lab-frame --private-lab {w}/share {w}/qubes-virtgpu-host default-dvm "
                                    f"{GUEST_KERNEL} --frames 4682b4 daa520 | tee {w}/lab-frame.log"
                                    f" && python3 qa/xen-frame/verify_frames.py {w}/lab-frame.log 4682b4 daa520"),
        "attachlab_cmd_lab_virgl": (f"qa/xen-frame/lab-virgl --private-lab {w}/share default-dvm {GUEST_KERNEL} "
                                    f"| tee {w}/lab-virgl.log && python3 qa/xen-frame/verify_virgl.py {w}/lab-virgl.log"),
    }


def pvh_layout(stage: str, script: str) -> str:
    """A xen-pvh-layout harness in the component's builder container, with the stage's own copy of the lab directory
    mounted at the path the scripts hard-code, once that copy holds the three built trees"""
    w = f"{W}/{stage}"
    return (f"l={w}/pvh-layout; for t in base 0001 patched; do test -d $l/artifact/$t/root || {{ echo \"xen-pvh-layout lab $l "
            "not prepared: no artifact/$t; build each tree with builder/build.sh first, after mkdir -p $l/tmp (build.sh "
            "exports TMPDIR=$l/tmp)\"; exit 2; }; done; podman run --rm --network=none --cpus=2 --memory=3g --memory-swap=3g "
            f"--cap-add=SYS_PTRACE -v $l:{LAB} -v {w}/project:{w}/project:ro -w {w}/project "
            f"localhost/virtgpu9xi0-pvh-layout-fc41 sh components/xen-pvh-layout/test/{script}")


def cargo_run(stage: str, tree: str) -> str:
    """`podman run ... cargo` on the stage's copy of one frontend tree, offline, with the shared cargo home"""
    return (f"podman run --rm --network=none --cpus 4 --memory 4g --memory-swap 4g -e CARGO_NET_OFFLINE=true "
            f"-v {W}/{stage}/frontend/{tree}:/src -v {W}/cargo-home:/cargo -e CARGO_HOME=/cargo -w /src {RUST_IMAGE} cargo")


def lint_run(stage: str, tree: str) -> str:
    """`podman run ... cargo` in one tree of the stage's lint copies (R6-R21: the upstream bases in baseline, the
    patched heads in final, side by side at /src), offline, with the shared cargo home and the same image in both stages"""
    return (f"podman run --rm --network=none --cpus 4 --memory 4g --memory-swap 4g -e CARGO_NET_OFFLINE=true "
            f"-v {W}/{stage}/lint:/src -v {W}/cargo-home:/cargo -e CARGO_HOME=/cargo -w /src/{tree} {RUST_IMAGE} cargo")


def lint_output(stage: str, upstream: bool = False) -> str:
    """frontend-lint's stdout, tree by tree: each run prints there (2>&1), then its verdict line; with `upstream`,
    upstream-lint's findings, which final's frontend run also prints for its path dependencies, in full"""
    out = []
    for n, (tree, crate, _) in enumerate(LINT_TREES):
        findings, unformatted = LINT[tree]
        if upstream:
            findings = findings + UPSTREAM_LINT[stage].get(tree, [])
            if tree == "frontend" and stage == "final":
                findings = findings + [f"/src/{dep}/{line}" for dep, lines in UPSTREAM_LINT[stage].items() for line in lines]
        out += [f"    Checking {crate} (/src/{tree})"] + findings
        if findings:
            out.append(f"warning: `{crate.split()[0]}` (lib) generated {len(findings)} warnings")
        out.append(f"    Finished `dev` profile [unoptimized + debuginfo] target(s) in "
                   f"{9.43 + 2 * n + (stage == 'final') * 0.4:.2f}s")
        out += ["clippy rc=0"] + [f"/src/{tree}/{path}" for path in unformatted] + [f"rustfmt rc={int(bool(unformatted))}"]
    return "\n".join(out) + "\n"


def config(stage: str, attachlab: bool) -> dict[str, str]:
    """The stage's section of the run's context (`stages`): its project checkout, work directory and commands"""
    w = f"{W}/{stage}"
    return {"project": f"{w}/project", "work": w,
            **{key: value for key, value in commands(stage).items() if attachlab or key not in ATTACHLAB_KEYS.values()}}


def items(stage: str, red: bool = False, upstream_lint: bool = False) -> list[tuple[str, list[str], str, int, str | bytes, str]]:
    """(item, argv, where, rc, stdout, stderr) for one stage, each argv as collect formats it from the stage's context;
    red: kvm-harness-negative fails RED_CHECK; upstream_lint: frontend-lint as in upstream-lint"""
    w, cmd = f"{W}/{stage}", commands(stage)
    check = data("s12/pvh-config-check.txt").decode()
    verify_sh = "".join(f"== {line}\n" for line in (
        "build image: Fedora 41 with Qubes Xen 4.19.6-6.fc41.x86_64 development files", "sources",
        "libxl.h with LIBXL_HAVE_PVH_VIRTIO_MMIO, from the xen-pvh-layout patch",
        "core-admin: rendered libvirt XML, before and after the template change",
        f"core-admin 4.3.51 (ISO): lab override {w}/project/components/pvh-config/lab/xen-user.xml",
        "libvirt: XML to libxl JSON, before and after the driver change, with and without the capability",
        "libxl module for the ISO's libvirt 10.5.0-3: Qubes' spec plus 0020, only that module built", "results"))
    harness = "".join(f"{'FAIL' if red and what == RED_CHECK else 'ok  '} {what} (exit {rc})\n" if rc is not None else
                      f"{'FAIL' if red and what == RED_CHECK else 'ok  '} {what}\n"
                      for what, rc in NEGATIVE_HARNESS) + f"{int(red)} failure(s)\n"
    cargo_out, cargo_err = cargo_output(stage)
    lint_out = lint_output(stage, upstream_lint)
    tag = "4e1a9c27" if stage == "baseline" else "b80d3f65"
    absent = (f"Expected absent: vg-absent-{tag} UUID=2c5e8a1f-7b3d-4e90-a6c2-f1d8b4e07a39 guest-kernel={GUEST_KERNEL}\n"
              f"Guest uname: {GUEST_KERNEL}\nControl libvirt video models: []\n"
              "Control XenBus virtio-mmio frontend: absent\nvirtio GPU devices: 0\n"
              f"vg-absent-{tag}: non-existent!\nRemoved vg-absent-{tag}\n")
    present = (f"Expected present: vg-present-{tag} UUID=91d4f7a2-3c6e-4b08-8f15-a2e9c7d0b364 guest-kernel={GUEST_KERNEL}\n"
               f"Guest uname: {GUEST_KERNEL}\n"
               "/local/domain/0/backend/virtio/34/0/type = virtio,device16\n"
               "/local/domain/0/backend/virtio/34/0/grant_usage = 1\n/local/domain/0/backend/virtio/34/0/state = 4\n"
               "/local/domain/34/device/virtio-mmio/0/state = 4\n/local/domain/34/device/virtio-mmio/0/event-channel = 11\n"
               "virtio GPU devices: 1\nvirtio device: virtio0; driver: virtio_gpu; render node: /dev/dri/renderD128\n"
               "virtio capset mask: 0x20\nCROSS_DOMAIN caps: 00000001 00000002 00000000 00000000\n"
               f"capset query only; no pixels drawn\nvg-present-{tag}: non-existent!\nRemoved vg-present-{tag}\n")
    pair = f"producer=vgp-{tag} consumer=vgc-{tag}\ngrant mapping: ff0000ff 00ff00ff\n"
    exits = "Consumer exit: 0; publisher exit: 0\n"
    cleanup = f"qvm-check: vgp-{tag}: non-existent!\nqvm-check: vgc-{tag}: non-existent!\n"
    lifecycle = ("Server unit qubes-virtgpu-host@33.service: active; socket /run/qubes-virtgpu/33/gpu.sock0\n"
                 "guest| /dev/dri in this namespace: empty\n"
                 f"guest| Software frame RGBA (base64): {TWO_PIXELS_B64}\n"
                 "Domain 33 gone: no server unit, no /run/qubes-virtgpu/33, no XenStore entries; frontend active\n"
                 "LIFECYCLE_RESULT control=no-server opted-in=33 native-on-cross-domain-server=refused\n"
                 "Running qubes after cleanup: dom0 \nVERIFIED_LIFECYCLE_CLEANUP\n")
    lifecycle_verdict = json.dumps({"bytes": "ff0000ff00ff00ff", "dri_hidden_before": True, "frames": 1, "match": True},
                                   sort_keys=True) + "\n"
    virgl = ("== virgl through the device\nguest| virtio capset mask: 0x4\nguest| Mesa driver: virtio_gpu\n"
             "guest| GL renderer: virgl (LLVMPIPE (LLVM 22.1.8, 256 bits))\n"
             f"guest| Device frame RGBA (base64): {TWO_PIXELS_B64}\n"
             "== CPU control in the same guest, device hidden\nguest| /dev/dri in this namespace: empty\n"
             f"guest| Mesa driver: swrast\nguest| CPU frame RGBA (base64): {TWO_PIXELS_B64}\n"
             "== server commands\nVIRGL_RESULT domid=44 device_frame=printed cpu_frame=printed\n"
             "Running qubes after cleanup: dom0 \nVERIFIED_VIRGL_CLEANUP\n")
    virgl_verdict = json.dumps({"cpu_bytes": "ff0000ff00ff00ff", "cpu_dri_hidden": True, "cpu_driver_swrast": True,
                                "cpu_frames": 1, "device_bytes": "ff0000ff00ff00ff", "device_capset_virgl2_only": True,
                                "device_driver_virtio_gpu": True, "device_frames": 1,
                                "device_renderer_virgl_llvmpipe": True, "match": True}, sort_keys=True) + "\n"
    frame = "".join(f"CAPTURE color={c['colour']} bytes={c['capture_bytes']} sha256={c['capture_sha256']}\n"
                    for c in json.loads(data("s12/xen-frame-verify.json"))["captures"])
    frame += "Running qubes after cleanup: dom0 \nVERIFIED_FRAME_CLEANUP\n"
    native = (data("s12/xen-native-native-verify.json").decode() + "native rc=0\n"
              + data("s12/xen-native-no-window-verify.json").decode() + "no-window rc=1\n")
    return [
        ("xen-pvh-layout-ci", ["sh", "-c", cmd["xen_pvh_layout_ci_cmd"]], "build-host", 0,
         data("s12/xen-pvh-layout-ci.txt"), ""),
        ("xen-pvh-layout-selftest", ["sh", "-c", cmd["xen_pvh_layout_selftest_cmd"]], "build-host", 0,
         data("s12/xen-pvh-layout-selftest.txt"), ""),
        ("pvh-config-verify", ["bash", "verify/verify.sh", f"{w}/config-verify"], "build-host", 1, verify_sh + check, ""),
        ("core-admin-cases", ["sh", "-c", cmd["core_admin_cmd"]], "build-host", 0,
         run_tests_output("2.431" if stage == "baseline" else "2.517"), ""),
        ("frontend-cargo-test", ["sh", "-c", cmd["frontend_cargo_cmd"]], "build-host", 0, cargo_out, cargo_err),
        ("frontend-lint", ["sh", "-c", cmd["frontend_lint_cmd"]], "build-host", 0, lint_out, ""),
        ("render-llvmpipe", ["podman", "run", "--rm", "--network=none", "qubes-render-check"], "build-host", 0, SOFTWARE, ""),
        ("render-vtest", ["podman", "run", "--rm", "--network=none", "qubes-render-check", "sh", "./vtest.sh"], "build-host", 0,
         "Mesa driver: swrast\nGL renderer: virgl (LLVMPIPE (LLVM 22.1.8, 256 bits))\n" + RGBA_LINE,
         "vtest_client_dispatch_commands: client context created.\nclient: VTEST_CLIENT_DISCONNECTED\n"),
        ("kvm-harness-negative", ["qa/kvm/tests/harness-negative.sh"], "build-host", int(red), harness, ""),
        ("qubes-disposable-control", ["sh", "-c", cmd["attachlab_cmd_disposable_control"]], "attachlab", 0,
         f"qube: disp{2741 if stage == 'baseline' else 5096}\nkernel: 6.18.64-1.qubes.fc41.x86_64\n"
         "virtio GPU devices: 0\n" + SOFTWARE, ""),
        ("qubes-selection-control", ["sh", "-c", cmd["attachlab_cmd_selection_control"]], "attachlab", 0,
         "both disposables copied the test template value; neither was selected\n"
         f"vga-{tag} selected: 2 cross-domain\nvga-{tag} selected: 2 native\n",
         "".join(f"{line}\n" for line in (
             f"No explicit lab.virtgpu permission for vgn-{tag}", f"No matching graphics opt-in for vgn-{tag}",
             f"No explicit lab.virtgpu permission for vgn-{tag}", f"No matching graphics opt-in for vgn-{tag}",
             f"No matching graphics opt-in for vga-{tag}", f"No matching graphics opt-in for vga-{tag}",
             f"No explicit lab.virtgpu permission for vga-{tag}", f"qvm-check: vgn-{tag}: non-existent!",
             f"qvm-check: vga-{tag}: non-existent!", f"qvm-check: vgt-{tag}: non-existent!"))),
        ("qubes-disposable-attachment-control", ["sh", "-c", cmd["attachlab_cmd_attachment_control"]], "attachlab", 0,
         absent + "Control only: guest boot and GPU absence checked; no attachment or rendering tested.\n", ""),
        ("qubes-disposable-attachment", ["sh", "-c", cmd["attachlab_cmd_attachment"]], "attachlab", 0, absent + present, ""),
        ("qubes-backend-lifecycle", ["sh", "-c", cmd["attachlab_cmd_backend_lifecycle"]], "attachlab", 0,
         lifecycle + lifecycle_verdict, ""),
        ("xen-buffer-grant", ["sh", "-c", cmd["attachlab_cmd_buffer_grant"]], "attachlab", 0, SOFTWARE + pair + exits, cleanup),
        ("xen-buffer-dmabuf", ["sh", "-c", cmd["attachlab_cmd_buffer_dmabuf"]], "attachlab", 0,
         SOFTWARE + pair + "dma-buf: 4096 bytes\n" + exits, cleanup),
        ("xen-frame-lab-frame", ["sh", "-c", cmd["attachlab_cmd_lab_frame"]], "attachlab", 0,
         frame + data("s12/xen-frame-verify.json").decode(), ""),
        ("xen-frame-lab-virgl", ["sh", "-c", cmd["attachlab_cmd_lab_virgl"]], "attachlab", 0, virgl + virgl_verdict, ""),
        ("xen-native-replay", ["sh", "-c", cmd["xen_native_replay_cmd"]], "build-host", 0, native, ""),
    ]


def build(fixtures: Path) -> Path:
    write(fixtures, "attachlab-not-run", attachlab=False)
    write(fixtures, "attachlab-red", red_attachlab=True)
    write(fixtures, "baseline-red", red_baseline=True)
    write(fixtures, "real-bases", final_project=FINAL_PROJECT)
    write(fixtures, "upstream-lint", upstream_lint=True)
    return write(fixtures, "basic")


def write(fixtures: Path, name: str, attachlab: bool = True, red_baseline: bool = False, red_attachlab: bool = False,
          final_project: str = PROJECT, upstream_lint: bool = False) -> Path:
    root = fresh(fixtures / "positive" / "S12" / name)
    cd = CaseDir(root, "S12", FLAGS, ARGV)
    cd.expect({})
    stages = {stage: config(stage, attachlab) for stage in ("baseline", "final")}
    cd.file("context.json", json.dumps({"expect": {}, "stages": stages}, indent=1, sort_keys=True) + "\n")
    for stage, start, rev in (("baseline", 4000 * S, PROJECT), ("final", 9000 * S, final_project)):
        cd.cmd(f"{stage}/project-rev", ["git", "-C", stages[stage]["project"], "rev-parse", "HEAD"], "build-host", 0,
               rev + "\n", "", start - 2 * S, start - S)
        cd.cmd(f"{stage}/suite-inputs", ["git", "-C", stages[stage]["project"], "ls-tree", "-r", rev, "--", *ROOTS],
               "build-host", 0, data(f"s12/suite-inputs-{rev[:8]}.txt"), "", start - S + 100 * MS, start - S + 300 * MS)
        cd.file(f"{stage}/trees.json", json.dumps({**TREES, "project": rev}, indent=1, sort_keys=True) + "\n")
        t = start
        for item, argv, where, rc, stdout, stderr in items(stage, red_baseline and stage == "baseline", upstream_lint):
            key = ATTACHLAB_KEYS.get(item)
            if key and not attachlab:
                cd.cmd(f"{stage}/{item}", ["sh", "-c", "{" + key + "}"], "attachlab", None, t0=t, t1=t,
                       error=f"the context configures no '{key}' for this stage")
            elif key and red_attachlab and stage == "final":
                cd.cmd(f"{stage}/{item}", argv, where, 1, "", "", t, t + 95 * S)
            else:
                cd.cmd(f"{stage}/{item}", argv, where, rc, stdout, stderr, t, t + 95 * S)
            t += 100 * S
    return root


def negatives(fixtures: Path) -> list[Path]:
    """Round 4's sweep (W49-W51): copies of basic whose final run of a required item checked nothing yet ended green;
    round 5 (D2): final records taken in final's time whose command names the baseline stage's directory, or that are
    recorded on another host than the one their command runs on; V6: copies of real-bases whose suite inputs differ, or
    whose final suite-inputs record is missing, failed or not final's own"""
    def neg(defect, description, rel, text):
        return make_negative(fixtures, "S12", "basic", defect, description, ["required-green"],
                             lambda d: (d / "private/final" / rel).write_text(text))

    def final_record(defect, description, must_fail, obs, change, twin="basic"):
        def mutate(d: Path) -> None:
            path = d / "private/final" / f"{obs}.cmd.json"
            record = json.loads(path.read_text())
            change(record)
            path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
        return make_negative(fixtures, "S12", twin, defect, description, must_fail, mutate)

    def bases(defect, description, mutate, files=None):
        return make_negative(fixtures, "S12", "real-bases", defect, description, ["identical-bases"], mutate, files)

    def listed(stages, path, entry):
        """mutate(): each stage's suite-inputs listing with the line of `path` set to `entry` (`<mode> <type> <object>`)
        where git lists it, or dropped (None)"""
        def mutate(d: Path) -> None:
            for stage in stages:
                f = d / "private" / stage / "suite-inputs.stdout"
                lines = [line for line in f.read_text().splitlines() if line.split("\t", 1)[1] != path]
                if entry:
                    at = next((i for i, line in enumerate(lines) if line.split("\t", 1)[1] > path), len(lines))
                    lines.insert(at, f"{entry}\t{path}")
                f.write_text("\n".join(lines) + "\n")
        return mutate

    def baseline_dir(defect, description, must_fail, obs, final_dir):
        def change(record: dict) -> None:
            record["argv"] = [f"{W}/baseline/{final_dir}" if a == f"{W}/final/{final_dir}" else a for a in record["argv"]]
        return final_record(defect, description, must_fail, obs, change)
    none_passed = "".join(f"\nrunning 0 tests\n\ntest result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; {n} filtered "
                          "out; finished in 0.00s\n\n" for n in (7, 5))
    #: R6-A7's review (F7): the five context commands that, in round 5, passed S12 without running a suite
    echoed = {"xen_pvh_layout_ci_cmd": ("xen-pvh-layout-ci", "echo 'CI PASS'", "CI PASS\n"),
              "xen_pvh_layout_selftest_cmd": ("xen-pvh-layout-selftest", "echo 'SELFTEST PASS'", "SELFTEST PASS\n"),
              "core_admin_cmd": ("core-admin-cases", "printf 'Ran 1 test\\nOK\\n'", "Ran 1 test\nOK\n"),
              "frontend_cargo_cmd": ("frontend-cargo-test", "echo 'test result: ok. 1 passed; 0 failed; 0 ignored'",
                                     "test result: ok. 1 passed; 0 failed; 0 ignored\n"),
              "xen_native_replay_cmd": ("xen-native-replay", "printf 'native rc=0\\nno-window rc=1\\n'",
                                        "native rc=0\nno-window rc=1\n")}
    echoed_files = ["private/context.json", *(f"private/{stage}/{item}.{part}" for stage in ("baseline", "final")
                                               for item, _, _ in echoed.values() for part in ("cmd.json", "stdout")),
                    "private/baseline/frontend-cargo-test.stderr", "private/final/frontend-cargo-test.stderr"]

    def echo_suites(d: Path) -> None:
        context = json.loads((d / "private/context.json").read_text())
        for stage in ("baseline", "final"):
            for key, (item, command, stdout) in echoed.items():
                context["stages"][stage][key] = command
                path = d / "private" / stage / f"{item}.cmd.json"
                record = json.loads(path.read_text())
                record["argv"] = ["sh", "-c", command]
                path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
                (d / "private" / stage / f"{item}.stdout").write_text(stdout)
            (d / "private" / stage / "frontend-cargo-test.stderr").write_text("")
        (d / "private/context.json").write_text(json.dumps(context, indent=1, sort_keys=True) + "\n")

    def lint_command(stages, change):
        """mutate(): each of `stages`' frontend_lint_cmd changed by `change`, in context.json and its record's argv"""
        def mutate(d: Path) -> None:
            context = json.loads((d / "private/context.json").read_text())
            for stage in stages:
                command = change(context["stages"][stage]["frontend_lint_cmd"])
                context["stages"][stage]["frontend_lint_cmd"] = command
                path = d / "private" / stage / "frontend-lint.cmd.json"
                path.write_text(json.dumps({**json.loads(path.read_text()), "argv": ["sh", "-c", command]}, indent=1,
                                           sort_keys=True) + "\n")
            (d / "private/context.json").write_text(json.dumps(context, indent=1, sort_keys=True) + "\n")
        return mutate

    def lint_twice(d: Path) -> None:
        """mutate(): each stage's frontend_lint_cmd runs its first tree (the frontend) again at its end, and its record
        prints that tree's two runs again"""
        verdict = 'echo "rustfmt rc=$?"'
        lint_command(["baseline", "final"], lambda c: c + "; " + c[:c.index(verdict) + len(verdict)])(d)
        for stage in ("baseline", "final"):
            path = d / "private" / stage / "frontend-lint.stdout"
            text = path.read_text()
            path.write_text(text + text[:text.index("\n", text.index("\nrustfmt rc=") + 1) + 1])

    def vhost_unformatted(text: str) -> str:
        """frontend-lint's stdout with the vhost tree's rustfmt run listing a file the series changes"""
        head, run, tail = text.partition("(/src/vhost)\n")
        return head + run + tail.replace("clippy rc=0\nrustfmt rc=0\n", "clippy rc=0\n/src/vhost/crates/vhost-user-frontend/"
                                         "src/generic.rs\nrustfmt rc=1\n", 1)

    def stage_file(stage, rel, change, record_rc=None):
        """mutate(): `change` applied to the stage's file `rel`, and its record's exit status set to `record_rc`"""
        def mutate(d: Path) -> None:
            path = d / "private" / stage / rel
            path.write_text(change(path.read_text()))
            if record_rc is not None:
                cmd = d / "private" / stage / (rel.rsplit(".", 1)[0] + ".cmd.json")
                cmd.write_text(json.dumps({**json.loads(cmd.read_text()), "rc": record_rc}, indent=1, sort_keys=True) + "\n")
        return mutate

    def historical(text: str, keep: int) -> str:
        """pvh-config's check.py output with only the first `keep` historical strict failures still failing"""
        lines, failing = [], 0
        for line in text.splitlines():
            if line.startswith("FAIL "):
                failing += 1
                line = line if failing <= keep else "PASS " + line[len("FAIL "):]
            lines.append(line)
        summary = f"{keep} check(s) failed" if keep else "all checks passed"
        return "\n".join(summary if line == "6 check(s) failed" else line for line in lines) + "\n"
    ci_short = lambda text: "".join(line + "\n" for line in text.splitlines()
                                    if "-m21-" not in line and "-m22-" not in line and not line.startswith(("m21-", "m22-")))
    events_0003 = "components/xen-events/0003-mmio-Ignore-queue-registers-of-a-queue-that-does-not.patch"
    lifecycle_0002 = "components/gpu-lifecycle/0002-ext-virtgpu-run-the-virtio-GPU-server-of-an-opted-in.patch"
    return [neg("unittest-none-ran", "the final core-admin run-tests run ran 0 tests and printed OK", "core-admin-cases.stdout",
                "\n" + "-" * 70 + "\nRan 0 tests in 0.000s\n\nOK\n"),
            bases("input-differs", "final's suite-inputs lists another object for xen-events patch 0003, an input of "
                  "frontend-cargo-test", listed(["final"], events_0003, "100644 blob 474ada88308c5973fc720615799ceeaa6a4d024e")),
            bases("input-added", "final's suite-inputs lists a xen-events patch 0007 that baseline lacks, an input of "
                  "frontend-cargo-test", listed(["final"], "components/xen-events/0007-device-Keep-the-backend-of-a-new-device.patch",
                                                "100644 blob 5b2f6c0d9e8a7b4c3d2e1f0a9b8c7d6e5f4a3b2c")),
            bases("input-absent", "neither stage's suite-inputs lists a gpu-lifecycle patch, an input of core-admin-cases",
                  listed(["baseline", "final"], lifecycle_0002, None),
                  ["private/baseline/suite-inputs.stdout", "private/final/suite-inputs.stdout"]),
            bases("final-inputs-missing", "final has no suite-inputs record",
                  lambda d: (d / "private/final/suite-inputs.cmd.json").unlink()),
            final_record("final-inputs-failed", "final's suite-inputs exited 128 after printing its whole listing",
                         ["identical-bases"], "suite-inputs", lambda r: r.update(rc=128), "real-bases"),
            final_record("final-inputs-of-baseline-checkout", "final's suite-inputs lists the baseline stage's checkout at "
                         "baseline's revision", ["identical-bases"], "suite-inputs",
                         lambda r: r.update(argv=["git", "-C", f"{W}/baseline/project", "ls-tree", "-r", PROJECT, "--", *ROOTS]),
                         "real-bases"),
            final_record("final-inputs-in-dom0", "final's suite-inputs is recorded as a dom0 command, not as the build "
                         "host's", ["identical-bases"], "suite-inputs", lambda r: r.update(where="dom0"), "real-bases"),
            final_record("final-ci-run-on-the-host", "the final xen-pvh-layout ci.sh ran as round 4 listed it, `sh "
                         "components/xen-pvh-layout/test/ci.sh` on the host, not as the context's command in the builder "
                         "container", ["items-complete"], "xen-pvh-layout-ci",
                         lambda r: r.update(argv=["sh", "components/xen-pvh-layout/test/ci.sh"])),
            neg("cargo-none-ran", "the final cargo test filter matched no test: every result line says 0 passed",
                "frontend-cargo-test.stdout", none_passed),
            neg("harness-no-checks", "the final kvm harness printed its summary without one checked case",
                "kvm-harness-negative.stdout", "0 failure(s)\n"),
            baseline_dir("final-rev-of-baseline-checkout", "final's project-rev read the baseline stage's project "
                         "checkout, not final's", ["identical-bases"], "project-rev", "project"),
            baseline_dir("final-verify-of-baseline-work", "the final pvh-config verify.sh checked the baseline stage's "
                         "output directory, not final's", ["required-green"], "pvh-config-verify", "config-verify"),
            final_record("final-rev-in-dom0", "final's project-rev is recorded as a dom0 command (round 4's collector), "
                         "not as the build host's", ["identical-bases"], "project-rev", lambda r: r.update(where="dom0")),
            final_record("final-ci-on-attachlab", "the final xen-pvh-layout ci.sh run is recorded on the Intel attachlab, "
                         "not on the build host", ["required-green"], "xen-pvh-layout-ci",
                         lambda r: r.update(where="attachlab")),
            make_negative(fixtures, "S12", "basic", "suite-commands-echo", "R6-A7: both stages' contexts give the five "
                          "suite commands as echo and printf of their pass lines, and the records ran those",
                          ["suite-commands"], echo_suites, echoed_files),
            make_negative(fixtures, "S12", "basic", "lint-new-finding", "R6-A7: final's clippy reports an unneeded return "
                          "in xen-vhost-frontend's device.rs that baseline's did not", ["no-new-failures"],
                          stage_file("final", "frontend-lint.stdout", lambda t: t.replace(
                              "src/device.rs:83:5: warning: field `xec` is never read\n",
                              "src/device.rs:83:5: warning: field `xec` is never read\n"
                              "src/device.rs:140:9: warning: unneeded `return` statement\n"))),
            make_negative(fixtures, "S12", "upstream-lint", "lint-new-in-series-line", "R6-R21: final's rust-vmm-xen "
                          "run reports an unused variable in a line the series adds to xdm.rs, besides the upstream "
                          "findings that baseline's run of the same tree reports as often", ["no-new-failures"],
                          stage_file("final", "frontend-lint.stdout", lambda t: t.replace(
                              "\nxen-ioctls/src/xdm/xdm.rs:269:9: warning: unused variable: `level`\n",
                              "\nxen-ioctls/src/xdm/xdm.rs:269:9: warning: unused variable: `level`\n"
                              "xen-ioctls/src/xdm/xdm.rs:74:13: warning: unused variable: `dom`\n"))),
            make_negative(fixtures, "S12", "basic", "lint-flags-differ", "R6-R21: final lints the vhost tree without "
                          "the xen feature that baseline's run enables, so the stages' flags differ", ["suite-commands"],
                          lint_command(["final"], lambda c: c.replace(" -p vhost-user-frontend --features xen",
                                                                      " -p vhost-user-frontend")),
                          ["private/context.json", "private/final/frontend-lint.cmd.json"]),
            make_negative(fixtures, "S12", "basic", "lint-tree-twice", "R6-R22: both stages lint the frontend tree twice, "
                          "so each of its findings counts twice", ["suite-commands"], lint_twice,
                          ["private/context.json"] + [f"private/{stage}/frontend-lint.{part}"
                                                      for stage in ("baseline", "final") for part in ("cmd.json", "stdout")]),
            make_negative(fixtures, "S12", "basic", "lint-stopped-after-first-tree", "R6-R22: final's lint record ends "
                          "after its first tree's two verdict lines and exited 0, so its other two trees were not linted",
                          ["items-complete", "required-green", "no-new-failures"],
                          stage_file("final", "frontend-lint.stdout",
                                     lambda t: t[:t.index("\n", t.index("\nrustfmt rc=") + 1) + 1])),
            make_negative(fixtures, "S12", "basic", "lint-rustfmt-series-file", "R6-R22: final's rustfmt run in the vhost "
                          "tree lists a file the series changes, which baseline's run of that tree did not",
                          ["no-new-failures"], stage_file("final", "frontend-lint.stdout", vhost_unformatted)),
            final_record("lint-exit-1", "R6-A7: the final frontend-lint record exited 1 after its verdict lines (the "
                         "shell did not reach its end), its output unchanged",
                         ["items-complete", "required-green", "no-new-failures"], "frontend-lint",
                         lambda r: r.update(rc=1)),
            make_negative(fixtures, "S12", "basic", "core-admin-one-test", "R6-A7: the final run-tests run ran 1 of "
                          f"baseline's {len(CORE_ADMIN_CASES)} tests and printed OK", ["no-new-failures"],
                          stage_file("final", "core-admin-cases.stdout", lambda t: f"{CORE_ADMIN_CASES[0]} ... ok\n\n"
                                     + "-" * 70 + "\nRan 1 test in 0.211s\n\nOK\n")),
            make_negative(fixtures, "S12", "basic", "harness-one-check", "R6-A7: the final kvm harness passed one of "
                          "baseline's checks and printed 0 failure(s)", ["no-new-failures"],
                          stage_file("final", "kvm-harness-negative.stdout",
                                     lambda t: t.splitlines()[0] + "\n0 failure(s)\n")),
            make_negative(fixtures, "S12", "basic", "ci-mutants-dropped", "R6-A7: the final ci.sh output lacks mutants "
                          "m21 and m22 and still ends CI PASS", ["no-new-failures"],
                          stage_file("final", "xen-pvh-layout-ci.stdout", ci_short)),
            make_negative(fixtures, "S12", "basic", "historical-new", "R6-A7: baseline's pvh-config check failed 2 of "
                          "the six historical strict checks, final's all six", ["no-new-failures"],
                          stage_file("baseline", "pvh-config-verify.stdout", lambda t: historical(t, 2))),
            make_negative(fixtures, "S12", "basic", "historical-suppressed", "R6-A7: final's pvh-config check passed the "
                          "six historical strict checks (all checks passed, exit 0), as with the sanitizer flags off",
                          ["no-new-failures"], stage_file("final", "pvh-config-verify.stdout", lambda t: historical(t, 0), 0),
                          ["private/final/pvh-config-verify.stdout", "private/final/pvh-config-verify.cmd.json"])]
