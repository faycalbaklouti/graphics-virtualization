# lend-qa probes

Three small C programs that `lend-qa collect` drives. The commands and output lines of the first two are in
`../RAW-FORMAT.md` sections 2.1 and 2.2; S10's section there describes the third.

- `lend-probe` runs in dom0 on the lender side. It reads one command per line on stdin: restrict
  a privcmd fd, open a lending window, add and delete slots, make memfds and amdgpu or i915 buffer
  objects, write and read back the test pattern, page out and move pages, run invalidation rounds,
  submit GPU work (an amdgpu NOP on a BO, or an i915 batch that writes nothing on a fd of its own),
  and make the S09 error calls. It prints one result line per command.
- `lend-guest` runs as root inside the borrower qube and is linked statically. It finds the
  lending window in the E820 table and in XenStore (they must agree), maps it through `/dev/mem`,
  checks and writes the pattern, runs pinned observer threads, and makes the S08 hypercalls. For S10's
  lender death (PLAN A35 F4), `read` pins itself to one vCPU and sorts each page it reads back into the
  lent pattern, all ones, or other. Its peer form, `hcall grant-map|grant-copy|foreign-map DOMID GFN`,
  runs as root in S08's peer qube, which collect has made the borrower's device model with `s10-domctl`
  first: it writes one grant entry for the page into the borrower's grant table (mapped with
  XENMEM_acquire_resource), maps or copies the grant and clears the entry again, or maps the page through
  privcmd's foreign-memory path. Without set-target it stops at `setup=target`.
- `s10-domctl` runs in dom0 for S10's lender-death race (PLAN A34). `s10-domctl set-target LENDER TARGET`
  makes the lender domain the borrower's device model (XEN_DOMCTL_set_target), so that a qube can lend to it.
  It is the s10-lender lane's helper (`out/helper/s10-domctl.c`, sha256 `ab760853...`), built with its
  set-target operation only: its create operation is compiled out (`S10_DOMCTL_CREATE` is 0), so the copy
  staged in dom0 cannot ask Xen for a domain or an explicit domid (PLAN A33). It is staged like lend-probe,
  at the path the context names as `tools.s10_set_target`.

## Build and test

```
podman build --build-context xen-rpms=<dir> -t localhost/lending-qa-probes:f41 .
podman run --rm --network=none --cpus 6 --memory 12g -v "$PWD":/src:Z -w /src \
    localhost/lending-qa-probes:f41 sh -c 'make && make sanitize && make check'
```

The build needs network once, for the Fedora packages. `<dir>` holds the R4.3 lab bundle's
`xen-devel`, `xen-libs` and `xen-licenses` 4.19.6-7.virtgpulab2 RPMs, which `xen-rpms.sha256` pins:
s10-domctl is built against R4.3's Xen headers and libxenctrl.

`make` builds with `-Wall -Wextra -Werror`; `make sanitize` builds `*-asan` binaries with
AddressSanitizer and UndefinedBehaviorSanitizer; `make check` runs the unit tests with both.
Every build writes `<binary>.build-info` with the binary's SHA-256 and GNU build ID and the
UAPI header it used (for s10-domctl: its source and the Xen packages).

The unit tests replace the only two calls that reach `/dev/xen` or a GPU (`lq_open_device`,
`lq_ioctl`) with a test double that records the bytes of each ioctl, and use a temporary sysfs
tree and a test-double xenstored. They test argument validation, ioctl packing and the parsers.
They never touch a hypervisor and say nothing about kernel or Xen behaviour.

s10-domctl's tests run its `main` against a test double of the three libxenctrl calls of set-target:
the usage lists set-target only, `create ...` gets the usage and exit 2 with no libxenctrl call, and
set-target passes its two domids on and prints `SET_TARGET` or `SET_TARGET_FAILED`.
`tests/s10-domctl-symbols.sh` checks the binary itself: its only Xen library calls are those three, it
links no libxenlight, and run with no arguments it prints the one-line usage and exits 2.
`tests/mutants.sh` shows that compiling create back in fails `make check`.

## UAPI header

`uapi/xen-privcmd-lend.h` carries the lending definitions of the privcmd lane's
`include/uapi/xen/privcmd.h` (branch `lending`, commit 6ced75c76b17; `../check contract` compares
them), because Fedora's kernel-headers cannot compile that header on its own. `build-info`
records which header a binary was built with.
