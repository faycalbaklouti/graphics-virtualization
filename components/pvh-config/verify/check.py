"""Check the logs written by verify.sh against the expected outcome of every case.

Exits 1 and prints each mismatch if anything differs. Prints one line per check.
"""

import collections
import pathlib
import re
import sys

LOGS = pathlib.Path(sys.argv[1])
failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f": {detail}" if detail else ""))
    if not ok:
        failures.append(name)


def text(label):
    return (LOGS / f"{label}.log").read_text(encoding="utf-8", errors="replace")


CA_POSITIVE = {
    "qubes.tests.vm.qubesvm/TC_90_QubesVM/test_600_libvirt_xml_pvh_virtgpu"
    " (value='cross-domain:7db78950-c467-4863-94d1-af59806384ea')",
    "qubes.tests.vm.qubesvm/TC_90_QubesVM/test_600_libvirt_xml_pvh_virtgpu"
    " (value='native:7db78950-c467-4863-94d1-af59806384ea')",
    "qubes.tests.vm.dispvm/TC_00_DispVM/test_040_virtgpu_opt_in_names_own_uuid",
}
for label, expected in (("core-admin-prefix", 1), ("core-admin-postfix", 0),
                        ("core-admin-black", 0), ("core-admin-4.3.51-lab-override", 0)):
    actual = int((LOGS / f"{label}.rc").read_text())
    check(f"{label}: process exit", actual == expected, f"got {actual}, expected {expected}")
pre = text("core-admin-prefix")
fails = set(re.findall(r"^(?:FAIL|ERROR): (.+)$", pre, re.M))
check("core-admin before the patch: exactly the opt-in cases fail", fails == CA_POSITIVE,
      f"{sorted(fails)}")
post = text("core-admin-postfix")
check("core-admin after the patch: qubesvm and dispvm modules pass",
      re.search(r"^OK( \(skipped=\d+\))?$", post, re.M) is not None
      and "test_600_libvirt_xml_pvh_virtgpu ... ok" in post
      and "test_040_virtgpu_opt_in_names_own_uuid ... ok" in post,
      (re.findall(r"^Ran \d+ tests.*$|^(?:OK|FAILED).*$", post, re.M) or ["no summary"])[-1])
check("core-admin black -l80", "would be left unchanged" in text("core-admin-black")
      and "would reformat" not in text("core-admin-black"))
lab = text("core-admin-4.3.51-lab-override")
check("core-admin 4.3.51 with lab/xen-user.xml: both override tests pass",
      re.search(r"^Ran 2 tests", lab, re.M) is not None and re.search(r"^OK$", lab, re.M) is not None)

NOT_REJECTED = "The configuration was not rejected"
UNSUPPORTED = "Got expected error: unsupported configuration"
EXPECT = {
    ("cap", "prefix"): {"virtio-gpu-pvh": "FAILED", "virtio-gpu-pvh-vga": NOT_REJECTED,
                        "virtio-gpu-pvh-heads": NOT_REJECTED, "virtio-gpu-pvh-two": NOT_REJECTED},
    ("cap", "postfix"): {"virtio-gpu-pvh": "OK", "virtio-gpu-pvh-vga": UNSUPPORTED,
                         "virtio-gpu-pvh-heads": UNSUPPORTED, "virtio-gpu-pvh-two": UNSUPPORTED},
    ("nocap", "prefix"): {"virtio-gpu-pvh": NOT_REJECTED, "virtio-gpu-pvh-two": NOT_REJECTED},
    ("nocap", "postfix"): {"virtio-gpu-pvh": UNSUPPORTED, "virtio-gpu-pvh-two": UNSUPPORTED},
}


def cases(log):
    debug = log.split("VIR_TEST_DEBUG=1 =====", 1)[1]
    found = {}
    for block in re.split(r"\n(?=\s*\d+\) LibXL XML-2-JSON )", debug):
        m = re.match(r"\s*\d+\) LibXL XML-2-JSON (\S+)\s+\.\.\. ?(.*)", block, re.S)
        if not m:
            continue
        rest = m.group(2)
        for outcome in ("OK", NOT_REJECTED, UNSUPPORTED):
            if rest.startswith(outcome):
                found[m.group(1)] = outcome
                break
        else:
            found[m.group(1)] = "FAILED" if re.search(r"\.\.\. FAILED", rest) else rest[:60]
    return found


def leaks(log):
    sigs = collections.Counter()
    for block in re.split(r"\n(?=(?:Direct|Indirect) leak of )", log):
        if re.match(r"(?:Direct|Indirect) leak of ", block):
            frames = [f for f in re.findall(r"#\d+ 0x[0-9a-f]+ in (\S+)", block)
                      if not f.startswith(("malloc", "calloc", "realloc", "g_", "__libc"))]
            sigs[" > ".join(frames[:4])] += 1
    return sigs


for tree in ("12.8.0", "10.5.0"):
    for state in ("cap", "nocap"):
        stem = f"libvirt-{tree}-{state}"
        built = {}
        for phase in ("prefix", "postfix"):
            label = f"{stem}-{phase}"
            built[phase] = (LOGS / f"{label}-build.rc").read_text().strip() == "0"
            check(f"{label}: strict sanitizer build", built[phase], f"see {label}-build.log")
        if built["postfix"]:
            check(f"{stem}: post-patch strict sanitizer suite",
                  (LOGS / f"{stem}-postfix.rc").read_text().strip() == "0",
                  f"see {stem}-postfix.log")
        if tree == "12.8.0" and not all(built.values()):
            continue
        # On the ISO version, use the independently relinked release-flag binaries
        # for functional comparisons; they do not turn a failed sanitizer build green.
        root = LOGS / "rpm-tests" if tree == "10.5.0" else LOGS
        logs = {phase: (root / f"{stem}-{phase}.log").read_text(errors="replace")
                for phase in ("prefix", "postfix")}
        for phase, log in logs.items():
            want = {k: v for k, v in EXPECT[(state, phase)].items()
                    if not (tree == "10.5.0" and k == "virtio-gpu-pvh-vga")}
            got = cases(log)
            new = {k: got.get(k) for k in want}
            others = {k: v for k, v in got.items() if k not in EXPECT[(state, "postfix")]}
            check(f"libvirt {tree} {state} {phase}: new cases", new == want, f"{new}")
            check(f"libvirt {tree} {state} {phase}: all other cases OK",
                  len(others) == {"12.8.0": 18, "10.5.0": 13}[tree] and set(others.values()) == {"OK"},
                  f"{len(others)} cases, {collections.Counter(others.values())}")
            if tree == "10.5.0":
                continue
            other_errors = re.findall(r"runtime error:.*|ERROR: AddressSanitizer: \S+", log)
            check(f"libvirt {tree} {state} {phase}: no sanitizer error except leaks",
                  not other_errors, f"{other_errors[:3]}")
        if tree == "12.8.0":
            pre_leaks, post_leaks = leaks(logs["prefix"]), leaks(logs["postfix"])
            check(f"libvirt {tree} {state}: same leak reports before and after the patch",
                  pre_leaks == post_leaks and not any(re.search("Video|virtio|PVH", k) for k in post_leaks),
                  f"{sum(post_leaks.values())} leaks: {sorted(post_leaks)}")

PUBLISHED = {
    "3f42306051d85aa93212e572f9c82fadd7fb59fb467e48e807e45f754dd386c7",
    "998adeaae374df9f47946c0bdab6f89619f6d7986bd8186280e3601922a41414",
}
for label, with_capability in (("module-official-load", None), ("module-cap-load", True),
                               ("module-nocap-load", False)):
    log = text(label)
    versions = set(re.findall(r"Name: (LIBVIRT_PRIVATE_[0-9.]+)", log))
    check(f"{label}: needs only LIBVIRT_PRIVATE_10.5.0", versions == {"LIBVIRT_PRIVATE_10.5.0"},
          f"{sorted(versions)}")
    check(f"{label}: dlopen with RTLD_NOW, then libxlRegister() returns 0",
          "virInitialize -> 0" in log and "libxlRegister -> 0" in log)
    check(f"{label}: libvirtd 10.5.0-3 loads it and calls libxlRegister",
          "Load module file '/tmp/drv/libvirt_driver_libxl.so'" in log
          and "Lookup function 'libxlRegister'" in log)
    if with_capability is not None:
        found = re.search(r"virtio-strings (\d+)", log)
        count = int(found.group(1)) if found else -1
        check(f"{label}: built {'with' if with_capability else 'without'} the capability",
              count >= 0 and (count > 0) == with_capability, f"{count} occurrences of virtio,device16")
        digest = re.search(r"^module ([0-9a-f]{64})", log, re.M)
        same = digest is not None and digest.group(1) in PUBLISHED
        print(f"INFO {label}: SHA-256 {digest.group(1) if digest else 'missing'}, "
              f"{'identical to' if same else 'different from'} the published module")

print(f"\n{len(failures)} check(s) failed" if failures else "\nall checks passed")
sys.exit(1 if failures else 0)
