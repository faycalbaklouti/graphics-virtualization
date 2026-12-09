#!/usr/bin/python3
"""Check a borrower's lending window from its console log and XenStore.

PASS needs every check below:
- the memory map printed by the init (/sys/firmware/memmap) has System RAM;
- exactly one Reserved entry is exactly 1 GiB long, starts on a 1 GiB
  boundary and starts at or above the end of all System RAM;
- xenstore-ls -f shows exactly one virtio backend directory with shm_base
  and shm_size; shm_base equals that entry's start; shm_size is 0x40000000.

Usage: check-window.py CONSOLE_LOG XENSTORE_LS_OUTPUT
Exit status 0 only on PASS.
"""
import re
import sys

GIB = 1 << 30
MEMMAP = re.compile(r"memmap (\d+) start=(0x[0-9a-fA-F]+) end=(0x[0-9a-fA-F]+) type=(.*)$")
XS = re.compile(r'^(/local/domain/0/backend/virtio/\d+/\d+)/(shm_base|shm_size) = "(0x[0-9a-fA-F]+)"$')


def main(console_path, xs_path):
    entries = []
    with open(console_path, errors="replace") as f:
        for line in f:
            m = MEMMAP.search(line.rstrip("\r\n"))
            if m:
                entries.append((int(m.group(2), 16), int(m.group(3), 16), m.group(4).strip()))
    backends = {}
    with open(xs_path, errors="replace") as f:
        for line in f:
            m = XS.match(line.rstrip("\r\n"))
            if m:
                backends.setdefault(m.group(1), {})[m.group(2)] = int(m.group(3), 16)

    results = []

    def check(name, ok, detail):
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")

    ram = [(s, e) for s, e, t in entries if t == "System RAM"]
    check("memory map has System RAM", bool(ram), f"{len(entries)} memmap entries, {len(ram)} System RAM")
    ram_end = max((e + 1 for s, e in ram), default=0)
    windows = [(s, e) for s, e, t in entries
               if t == "Reserved" and e + 1 - s == GIB and s % GIB == 0 and s >= ram_end]
    check("one Reserved entry of 1 GiB on a 1 GiB boundary above all RAM", len(windows) == 1,
          (", ".join(f"{s:#x}-{e:#x}" for s, e in windows) or "none") + f"; RAM ends at {ram_end:#x}")
    dirs = sorted(d for d, v in backends.items() if {"shm_base", "shm_size"} <= v.keys())
    check("one XenStore virtio backend with shm_base and shm_size", len(dirs) == 1, ", ".join(dirs) or "none")
    if len(windows) == 1 and len(dirs) == 1:
        v = backends[dirs[0]]
        check("XenStore shm_base equals the window start", v["shm_base"] == windows[0][0],
              f"shm_base {v['shm_base']:#x}, window start {windows[0][0]:#x}")
        check("XenStore shm_size is 0x40000000", v["shm_size"] == GIB, f"shm_size {v['shm_size']:#x}")
    else:
        check("XenStore shm_base equals the window start", False, "no unique window and backend to compare")
        check("XenStore shm_size is 0x40000000", False, "no unique backend")
    ok = all(results)
    print(f"WINDOW CHECK {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
