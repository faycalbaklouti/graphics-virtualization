#!/usr/bin/env python3
"""Source trees for the round-2 checks: work/r2/trees/r1 (client round 1, 01d9e1a), r2 (client
HEAD), and one copy of r2 per mutant, each with one fix removed by an exact replacement that must
match the expected number of times. Writes each mutant's diff to evidence/r2/mutants/."""
import os, shutil, subprocess, sys

L = "/srv/qubes-lab/runs/lending.QfgOPc8i/guest"
TREES = os.path.join(L, "work/r2/trees")
OUT = os.path.join(L, "evidence/r2/mutants")

MUTANTS = {
    # F1: the refusal of a nonce equal to its predecessor
    "M1a-no-refusal": ("src/vk-nonce-present.c", [(
        "        /* The window still shows the previous frame, which would already match a repeated nonce. */\n"
        "        if (i > 1 && nonces[i - 1] == nonces[i - 2])\n"
        "            die(RC_USAGE, \"nonce %u follows itself at position %d; adjacent nonces must differ\", nonces[i - 1], i);\n",
        "", 1)]),
    # F1: the sentinel before each frame
    "M1b-no-sentinel": ("src/vk-nonce-present.c", [("        show_sentinel(a);\n", "        (void)show_sentinel;\n", 1)]),
    # F2: compare the capture with the nonce that the client printed
    "M2-trust-printed-nonce": ("src/present_capture.py", [(
        "                printed, expected = line.split(\"=\", 1)[1], nonces[index]\n",
        "                printed = line.split(\"=\", 1)[1]\n                expected = int(printed)\n", 1)]),
    # F4: every frame signals the semaphore of swapchain image 0 again
    "M4-one-render-semaphore": ("src/vk-nonce-present.c", [("&a->rendered[index]", "&a->rendered[0]", 2)]),
    # F5: the round-1 event-count timer
    "M5-event-count-timer": ("src/vk-nonce-present.c", [(
        "    const uint64_t start = monotonic_ns();\n"
        "    for (;;) {\n"
        "        xcb_generic_event_t *ev = next_event(a, 100);\n"
        "\n"
        "        if (ev && handle_event(a, ev))\n"
        "            break;\n"
        "        if (monotonic_ns() - start > TIMEOUT_NS)\n"
        "            die(RC_WINDOW, \"the window was not exposed within 10 s of mapping it\");\n"
        "    }\n",
        "    for (int waited_ms = 0;; waited_ms += 100) {\n"
        "        xcb_generic_event_t *ev = next_event(a, 100);\n"
        "\n"
        "        if (ev && handle_event(a, ev))\n"
        "            break;\n"
        "        if (!ev && waited_ms >= 10000)\n"
        "            die(RC_WINDOW, \"the window was not exposed within 10 s of mapping it\");\n"
        "    }\n", 1)]),
}
# F6: the Mesa recipe is no git tree; its mutant is a copy of edit-spec.py.
M6 = ("Release:        %{autorelease}.amdvirtio1", "Release:        1%{?dist}.amdvirtio1", 1)


def archive(rev, dest):
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    tar = subprocess.run(["git", "-C", os.path.join(L, "client"), "archive", rev], check=True, capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", dest], input=tar, check=True)


def mutate(path, edits):
    text = open(path).read()
    for old, new, count in edits:
        found = text.count(old)
        if found != count:
            sys.exit("%s: %d matches of %r, expected %d" % (path, found, old[:60], count))
        text = text.replace(old, new)
    open(path, "w").write(text)


def diff(a, b, label, out):
    d = subprocess.run(["diff", "-u", "--label", "r2/" + label, "--label", "mutant/" + label, a, b], capture_output=True, text=True)
    if d.returncode != 1:
        sys.exit("mutant %s changed nothing" % out)
    open(out, "w").write(d.stdout)


os.makedirs(OUT, exist_ok=True)
archive("01d9e1a1272d65fc053857678369c548bf3cdd8e", os.path.join(TREES, "r1"))
archive("HEAD", os.path.join(TREES, "r2"))
for name, (rel, edits) in MUTANTS.items():
    dest = os.path.join(TREES, name)
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(os.path.join(TREES, "r2"), dest)
    mutate(os.path.join(dest, rel), edits)
    diff(os.path.join(TREES, "r2", rel), os.path.join(dest, rel), rel, os.path.join(OUT, name + ".patch"))
m6 = os.path.join(TREES, "M6-hardcoded-release")
shutil.rmtree(m6, ignore_errors=True)
os.makedirs(m6)
shutil.copy(os.path.join(L, "mesa/recipe/edit-spec.py"), m6)
mutate(os.path.join(m6, "edit-spec.py"), [M6])
diff(os.path.join(L, "mesa/recipe/edit-spec.py"), os.path.join(m6, "edit-spec.py"), "mesa/recipe/edit-spec.py",
     os.path.join(OUT, "M6-hardcoded-release.patch"))
print("client r2 tree from HEAD", subprocess.run(["git", "-C", os.path.join(L, "client"), "rev-parse", "HEAD"],
                                                 check=True, capture_output=True, text=True).stdout.strip())
for f in sorted(os.listdir(OUT)):
    print(f, sum(1 for l in open(os.path.join(OUT, f)) if l[:1] in "+-" and l[:3] not in ("+++", "---")), "changed lines")
