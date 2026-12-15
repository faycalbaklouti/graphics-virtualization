# lend-qa raw formats and verifier contract

This file is the one contract between four parts that are written separately:
`lend-qa <CASE> collect` writes raw observations, `lend-qa <CASE> verify` reads them,
`fixtures/gen/` writes positive and negative golden data without using lend-qa's code, and the
C probes in `probes/` print the lines that collect stores. A change here changes all four.

Interfaces of other lanes that did not exist when this was written are marked **provisional**.
Each provisional item lives in exactly one table in lend-qa (`lendqa/xentrace.py`,
`lendqa/ftrace.py`, `probes/uapi/xen-privcmd-lend.h`) so it can be replaced in one place.

## 1. Case directory

`evidence/<RUN_ID>/<CASE>/` (CASE is `S01` ... `S12`):

| Path | Written by | Content |
|---|---|---|
| `invocation.json` | collect | `{"case": "S07", "argv": [...], "flags": {...}, "run_id": "...", "lend_qa": "<git describe or unknown>"}`. `flags` maps each GOAL flag, without leading dashes and with `-` turned into `_`, to its value; a switch is `true`, an absent switch `false`. allgpu: plus `"vendor": "<amd or intel>"` when the context file has a top-level `vendor` (collect stops for any other value, for S06 on an Intel host, which has no Intel predicates (`verdict.INTEL_CASES`), and for a stage of a case collected before with another vendor, a context without the key counting as AMD's); without the key the run is AMD's, as every record before it. verify reads it before any check, as it reads the flags: it picks the vendor's checks in section 4, and the `invocation` check fails a vendor that is neither, and an Intel record of S06. |
| `expect.json` | collect (copied from the context file named by `LEND_QA_CONTEXT`) | expected values supplied by other lanes' handoffs; keys per case below. |
| `private/context.json` | collect (round 4) | the case's whole section of that context file, as collect read it: verify finds the qubes (S02) and server unit template (S03, S04) of the run there, and S08's peer, `peer_cmd`, borrower and `ram_gfn`. |
| `private/` | collect | raw observations, unredacted, directory mode 0700. Never published. |
| `<CASE>.json` and the published files named per case | verify | verdict and salted evidence. |

Any raw file may be stored gzip-compressed as `<name>.gz`; readers accept either form.

### 1.1 Command record

An observation `<obs>` is a path relative to `private/` (it may contain `/`):

- `<obs>.cmd.json`:
  `{"argv": ["xl", "info"], "where": "dom0", "rc": 0, "t0_mono_ns": 1, "t1_mono_ns": 2, "t0_real_ns": 3, "t1_real_ns": 4}`
  - `where`: `dom0`, `vm:<name>` (run through `qvm-run` from dom0), `debian`, or `host`.
  - `rc`: exit status; a negative number `-N` means killed by signal N; `null` means the command
    could not be started, and then `"error": "<text>"` is present.
  - `*_mono_ns` are CLOCK_MONOTONIC and `*_real_ns` CLOCK_REALTIME of the collecting host, read
    just before starting and just after the exit.
  - S02 to S12 collect with `LC_ALL=C` in the environment of every command they start (round 5, after update
    r6's run: dom0's UTF-8 locale quotes paths in GNU messages with U+2018 and U+2019). `argv` does not show it.
    S01's collector is final since stage 1 and runs in dom0's own locale; none of its checks compares such a
    message.
- `<obs>.stdout`, `<obs>.stderr`: the exact bytes.

### 1.2 Session record

An interactive process (a probe driven over stdin, the desktop test client) has a command
record plus `<obs>.session.tsv`: one line per event, `<mono_ns>\t<stream>\t<text>`. `stream` is
`out` (a line read from its stdout), `err` (from stderr) or `in` (a line written to its stdin);
`text` is the line without its newline. `mono_ns` is the collecting host's CLOCK_MONOTONIC
when the line was read or written, in canonical decimal (round 6: no leading zero, ASCII digits only). Lines are in the order collect saw them. The record's
`.stdout` and `.stderr` hold the full streams as well. Round 7 (review 6 F3): each line ends with `\n`, the last one
too, and holds no other line break (`\r`, VT, FF, FS, GS, RS, NEL, U+2028, U+2029: what `str.splitlines()` also splits
at); a file that does not is unparseable.

### 1.3 Verdict

`lend-qa <CASE> verify <case dir>` prints one line per check, then a verdict line, and writes
`<case dir>/<CASE>.json`:

```
PASS S07 xen-epoch-order
FAIL S07 callback-deadline: refault: callback 17 took 251.0 ms > 250 ms
VERDICT S07 FAIL failed=callback-deadline
```

```json
{"case": "S07", "verdict": "FAIL", "failed": ["callback-deadline"],
 "checks": [{"id": "xen-epoch-order", "ok": true, "detail": "...", "reads": {"refault/xen-trace.bin": ["file"], ...}}, ...],
 "inputs": {"private/refault/xen-trace.bin": "<sha256>", ...}, "tool": {"lend_qa": "<sha256 of lend-qa's sources>"}}
```

Not applicable (L6, diag5): one check may end neither PASS nor FAIL but not applicable, and only where
`lendqa/verdict.py` NOT_APPLICABLE lists it with its one reason: S05's `move-distinct-nodes`, "not applicable on a
one-node host". Its line is `N/A <CASE> <check>: <reason>`, its record carries `"state": "n/a"` (and `"ok": false`),
the report lists it under `"not_applicable"` and not under `"failed"`, and the verdict line ends
` not-applicable=<checks>`. Any other check that tries to end so fails. A positive fixture that must end not
applicable says so in its `POSITIVE.json` (`{"not_applicable": [<checks>]}`), which only `./check` reads.

Exit status 0 only when every check passes or is not applicable. A missing raw file fails every check that needs it,
with the detail `missing observation: <path>`. Check ids are stable machine names; a failing
check's id names the defect. Every case also has the check `invocation`: the `flags` of
`invocation.json` equal GOAL.md's scenario values (a comma list may be a string or a JSON list).
A verdict line may end with a note (A34): S10 judged on an imported record ends it with `imported record <record>
(out/SHA256SUMS sha256 <hex>): lending handles (lend file descriptors, windows and slots), collected outside lend-qa`,
which `<CASE>.json` keeps as `note`. Lines after the checks and before the verdict (`notes` in `<CASE>.json`):
`N/A <CASE> <part>: <reason>` for a part whose checks all ended not applicable (S10's `xid-reuse`, A33), and
`INFO <CASE> <text>` for what no check judges (A35: S10's restricted privcmd results on an imported record).

Each check lists the observations it read (`reads`, round 5): a record or session by its name, with the parts read
(`cmd`, `stdout`, `stderr`, `session`; `clock` when only its times were read), any other file as `file`, a presence
test as `exists`, and each expect.json key as `../expect.json#<key>` (`key`). `./check ablate` (section 5) makes
each of them missing, empty, failed or another object's and requires the check to fail. A record that ran another
command, failed, belongs to another object or was taken outside its window fails the check with `unbound
observation: ...`.

### 1.4 Salting

Published files never contain machine frame numbers, PFNs, GPAs or GFNs. Each such value `v`
is replaced by `h:` followed by the first 16 hex digits of HMAC-SHA256(salt, ASCII decimal of
`v`). The salt is 32 random bytes in a file outside `evidence/`, mode 0600:
`$LEND_QA_SALT_FILE`, by default `<evidence root>/../.lend-qa-private/<RUN_ID>.salt`
(collect creates it). Raw values stay in `private/`. Verdicts never depend on the salt.

## 2. Probe line grammar

Probes print lines `KEY k=v k=v ...` with at least one `k=v`. `KEY` is upper case. A value is a
double-quoted string with `\"` and `\\` escapes, or a run of characters without spaces or quotes;
readers take a decimal integer (`-?[0-9]+`) or a hex integer (`0x[0-9a-f]+`) as a number, and
anything else (a symbol, a path, a version) as text. Errno values are symbolic names such as
`EPERM`. Unknown keys are ignored by readers. Every non-blank line of a probe's output must be a
whole record: a line that is not, such as a truncated one (an unclosed quote, a key without a
value, a stray word), makes the reader fail with `unparseable observation` instead of dropping it.

Test pattern of every lent page, used by lend-probe and lend-guest alike: page `p` is the page's
index in the lending window (`gfn - window_first_gfn`); its 512 little-endian 64-bit words are
`word[w] = (gen << 48) | (p << 16) | w` for `w = 0..511`, with `gen < 65536`. A page "has
generation g" when all 512 words match.

### 2.1 lend-probe (lender, dom0, root or the frontend's user)

`lend-probe [--privcmd PATH]` reads one command per line from stdin and prints its result lines,
flushing stdout after each command. A malformed command prints `USAGE reason="..."` and exits 2.
End of input or `stop` exits 0. `--help` prints usage and exits 0. A `<slot>` is a number in canonical decimal (`1`,
never `0x1` or `01`, review 4 F1), so that each slot has one spelling; other numbers may be `0x` hex. A command may begin
with `id=<n>`, `<n>` in canonical decimal from 1 (review 5 F1): then each of its result lines has ` id=<n>` right after
its KEY (`RESTRICT id=1 dom=7 result=ok`, `USAGE id=4 reason="unknown command"`), so that each result names the command
it answers; a malformed id is a malformed command. Each successful `mmap` gives the mapping the next generation tag of
the probe, from 1 (at most 65535), so that a buffer unmapped and mapped again, even at the same address, has another
one; the lines below that show a mapping end their fields with ` addr=0x<address> len=<bytes> tag=<tag>`.

| Command | Output lines |
|---|---|
| `restrict <domid>` | `RESTRICT dom=<domid> result=ok` or `result=error errno=<E>` |
| `open <domid> <first_gfn> <nr>` | `OPEN dom=<d> first_gfn=0x.. nr=<n> result=ok fd=<fd>` or `result=error errno=<E>` |
| `memfd <name> <pages>` | `MEMFD name=<name> pages=<n> result=ok` or `result=error errno=<E>` |
| `mmap <name> ro\|rw` | `MMAP name=<name> prot=ro\|rw addr=0x.. len=<bytes> tag=<t> result=ok` or error (without the mapping) |
| `pattern <name> [<gen>]` | `PATTERN name=<name> gen=<g> pages=<n> result=ok`, with the mapping's `addr`, `len` and `tag` before `result` when `<name>` is mapped (writes the pattern through the file, using the window page index of the slot that maps it, or the memfd page index if unmapped). Without `<gen>` (review 5 F1), the generation is the tag of `<name>`'s mapping, which it must have |
| `readback <name> [<gen>]` | `READBACK name=<name> gen=<g> pages=<n> bad=<count> first_bad=<page or -1>`, then the mapping's `addr`, `len` and `tag` when `<name>` is mapped; `pages` is the buffer's page count, and a page the file lost (truncation) reads as zeroes, so it counts as bad. Without `<gen>` (review 5 F1), it checks the tag of `<name>`'s mapping, so a buffer mapped again reads as another generation |
| `slot-add <slot> <name> <gfn> <pages> ro\|rw` | `SLOT op=add slot=<s> gfn=0x.. nr=<n> prot=ro\|rw addr=0x.. tag=<t> result=ok` or `result=error errno=<E>`: `addr` is the ADD's `userspace_addr`, the start of the lent range, and `tag` the tag of `<name>`'s mapping (review 5 F1) |
| `slot-add-raw <slot> <name> <byte_offset> <gfn> <pages> <flags>` | same `SLOT op=add` line, with `flags=0x..` before `addr`; passes `userspace_addr = map base + byte_offset` and raw flags unchanged (misalignment and bad-flag tests) |
| `slot-add-child <slot> <name> <gfn> <pages> rw` | forks; the child issues the ADD on the inherited lending fd: `SLOT op=add slot=<s> gfn=0x.. nr=<n> prot=rw mm=child addr=0x.. tag=<t> result=...` |
| `slot-del <slot>` | `SLOT op=del slot=<s> result=ok` or error |
| `residency <name>` | `RESIDENCY name=<name> pages=<n> resident=<count> map=0x<bitmap, bit i = page i>` |
| `pageout <name>` | `PAGEOUT name=<name> result=ok` or error (`madvise(MADV_PAGEOUT)`) |
| `nodes <name>` | `NODE name=<name> page=<i> node=<n or -errno>` per page (`move_pages` query) |
| `move-pages <name> <node>` | `MOVE name=<name> page=<i> status=<node or -errno>` per page, then `MOVED name=<name> node=<node> moved=<count> pages=<n>` |
| `mprotect <name> ro\|rw` | `MPROTECT name=<name> prot=.. result=ok` or error |
| `punch <name> <first_page> <pages>` | `PUNCH name=<name> first=<p> pages=<n> result=ok` or error (`fallocate(PUNCH_HOLE)`) |
| `truncate <name> <pages>` | `TRUNCATE name=<name> pages=<n> result=ok` or error |
| `rounds <name> <count> mprotect\|punch [await]` | one `ROUND name=<name> i=<k> gen=<g> elapsed_ns=<n>` per round, then `ROUNDS name=<name> done=<count> max_ns=<n> result=ok` or error. A `punch` round keeps the previous backing alive (quarantine of 4 rounds) and writes generation `k+2` into the new backing. With `await` (punch only; decision 8, round 3), after each round but the last the probe prints `AWAIT name=<name> gen=<g>` and reads one input line, which must be `resident <g>`: collect sends it once the guest printed an `OBS` line of generation `<g>`. Any other line, or the end of input, ends the rounds with `errno=EPROTO`. |
| `rounds-helper <name> <count> [await]` | as `rounds ... punch [await]` (the helper prints the `AWAIT` lines and reads the replies), but run by a forked helper while the slot owner is stopped with SIGSTOP: `HELPER name=<name> owner_stopped=1 done=<count> max_ns=<n> result=ok` or error |
| `sweep <name>` | `SWEEP name=<name> pages=<n> elapsed_ns=<n> result=ok` or error (one invalidation of the whole mapping) |
| `foreign-map <domid> <gfn>` | `FOREIGN dom=<d> gfn=0x.. rc=<n> frame_err=<n> result=ok` or `... result=error errno=<E>` (one-page `IOCTL_PRIVCMD_MMAPBATCH_V2`: `rc` the ioctl's own result, 0 or -errno; `frame_err` the page's error as privcmd wrote it, 0 or the hypercall's -errno; errno from the page's error, else the ioctl's). When opening `/dev/xen/privcmd` or mapping its page failed, no frame was asked for: `FOREIGN dom=<d> gfn=0x.. setup=open` or `setup=mmap`, then `result=error errno=<E>`, and no `rc` |
| `bo <name> <bytes> vram\|gtt` | `BO name=<name> bytes=<n> domain=vram\|gtt handle=<h> result=ok` or error (amdgpu GEM create plus CPU mmap; the mapping is then usable by `slot-add`, `pattern`, `readback`) |
| `gup-control <name>` | `GUP_CONTROL name=<name> pid=<probe pid> result=ok` (vmsplices one page of the mapping into a pipe: a deliberate GUP that proves the S06 tracer sees such calls; it needs page-backed memory such as a memfd, a BO's `VM_PFNMAP` mapping gives `EFAULT`) |
| `gpu-use <bo name>` | `GPU_USE name=<name> handle=<h> result=ok` or `result=error errno=<E>`: one amdgpu submission (a PM4 NOP command buffer on the GFX ring) whose BO list names the BO, waited for; amdgpu validates the BO into its preferred domain |
| `bo-i915 <name> <bytes>` | allgpu: `BO name=<name> bytes=<n> domain=system handle=<h> fd=<render fd> result=ok` or error (i915 `DRM_IOCTL_I915_GEM_CREATE`, a shmem object in system memory, plus `DRM_IOCTL_I915_GEM_MMAP_OFFSET` with `I915_MMAP_OFFSET_WB`; the mapping is then usable by `mmap`, `slot-add`, `pattern`, `readback`; `fd` is the render node fd that holds it) |
| `hold-i915 <pages>` | allgpu (review 3 F1): `HOLD pages=<n> held=<k> result=ok` or `result=error errno=<E>` (then `held` counts the objects made before the error): `<pages>` i915 objects of one page each on the render fd, each mapped write-back, written once and unmapped, all kept until the probe exits. i915 makes its objects on its `huge=within_size` mount (Linux v7.3.7 `gem/i915_gem_shmem.c:672-676`), where only an object of one page gets an order-0 page with the mapping's `GFP_HIGHUSER \| __GFP_RECLAIMABLE` |
| `gpu-batch` | allgpu: `GPU_BATCH handle=<h> result=ok` or `result=error errno=<E>`: on a render node fd of its own, a one-page i915 BO holding `MI_BATCH_BUFFER_END` and `MI_NOOP`, mapped write-back and written, then one `DRM_IOCTL_I915_GEM_EXECBUFFER2` on the render engine naming that BO alone (8 bytes, no relocations), waited for with `DRM_IOCTL_I915_GEM_WAIT` (5 s), closed; it writes nothing, and the lent BO's fd gets no context or page table of it |
| `access <path>` | `ACCESS path=<path> mode=open\|connect result=ok` or `result=error errno=<E>` (a socket is connected to, anything else opened read-write) |
| `munmap <name>` | `MUNMAP name=<name> result=ok` or error (unmaps the lent mapping; the slot stays) |
| `close-lending` | `CLOSE_LENDING result=ok` or error (closes the lending fd from `open`) |
| `exec` | `EXEC result=ok`, flushed, then `execve("/bin/true")`: the slot's mm goes away and the session ends |

### 2.3 Lending UAPI used by lend-probe

`probes/uapi/xen-privcmd-lend.h` carries the lending definitions of the privcmd lane's
`include/uapi/xen/privcmd.h` (branch `lending`, commit 6ced75c76b17; `./check contract` compares
them). The ioctl numbers are not allocated upstream:

```c
struct privcmd_lend_open {
    __u16 dom;
    __u16 flags;                 /* must be 0 */
    __u32 reserved;              /* must be 0 */
    __aligned_u64 first_gfn;
    __aligned_u64 nr;
};                               /* 24 bytes */
#define PRIVCMD_LEND_SLOT_ADD    1
#define PRIVCMD_LEND_SLOT_DELETE 2
#define PRIVCMD_LEND_F_WRITE     (1U << 0)
struct privcmd_lend_slot {
    __u32 op;                    /* PRIVCMD_LEND_SLOT_ADD or _DELETE */
    __u32 slot;                  /* caller-chosen id */
    __u32 flags;                 /* PRIVCMD_LEND_F_WRITE; 0 for DELETE */
    __u32 reserved;              /* must be 0 */
    __aligned_u64 gfn;           /* DELETE: 0 */
    __aligned_u64 nr;            /* DELETE: 0 */
    __aligned_u64 userspace_addr;/* DELETE: 0 */
};                               /* 40 bytes */
#define IOCTL_PRIVCMD_LEND_OPEN _IOW('P', 11, struct privcmd_lend_open)
#define IOCTL_PRIVCMD_LEND_SLOT _IOW('P', 12, struct privcmd_lend_slot)
```

`OPEN` returns the new lending fd as the ioctl's return value. Every probe build records the
header's path and SHA-256 next to the binary.

Inside `OPEN` the kernel (privcmd round 2) creates the lending IOREQ server, acquires its frame
0, binds every vCPU's event port, maps the window with `map_io_range` of the LEND type (Xen
records LEND_OPEN when it maps the window), and enables the server last, so no fault reaches the
lender before the enable. A slot lends RAM write-back unless the lender's PTE maps it
write-combining or uncachable; then the frames are lent WC or UC (`XEN_LEND_F_CACHE_*` in
LEND_MAP). Xen fails every lending operation on a dying borrower with -ESRCH, which the lender
sees as errno `ESRCH`.

### 2.2 lend-guest (borrower, inside the qube as root, statically linked)

`lend-guest <command> ...`; exit 0 on a completed command even if pages were bad, 1 on an error
before the command could run, 2 on bad arguments.

| Command | Output |
|---|---|
| `window` | `WINDOW base=0x.. size=0x.. e820=0x..+0x.. xenstore=0x..+0x.. result=ok` (E820 reserved range from `/sys/firmware/memmap`, XenStore `shm_base`/`shm_size` through `/dev/xen/xenbus`; they must agree) or `WINDOW result=error reason="..."` |
| `check <first_page> <pages> <gen>` | `CHECK first=<p> pages=<n> gen=<g> bad=<count> first_bad=<page or -1> first_bad_word=<0x and 16 hex digits, or ->` (R6-R61: the first word of page `first_bad` that does not hold `<g>`'s pattern, as read, so all ones from an unbacked GFN; `-` when `bad=0`) |
| `fill <first_page> <pages> <gen>` | `FILL first=<p> pages=<n> gen=<g> result=ok` |
| `write <page> <gen>` | `WRITE page=<p> gen=<g> result=ok` (one page; used where Xen must stop the write: then the borrower crashes, no WRITE line appears, and verify takes the page from the record's argv) |
| `run <first_page> <pages> <threads> <duration_ms> [sliced]` | `THREAD id=<t> cpu=<c> pinned=1` per thread, `OBS thread=<t> cpu=<c> page=<p> gen=<g> seq=<n>` whenever a thread sees a page's generation change (R6-R66, S10: with `sliced`, which needs `<pages>` to be a multiple of `<threads>`, else `USAGE` and exit 2, thread t sweeps only its own slice, pages `t * pages/threads` to `(t + 1) * pages/threads - 1` from `<first_page>`, and prints an `OBS` line only for its first read, `seq=0`, and for a read of a wrong generation: `gen=-1`, or lower than it saw for that page), then `RUN threads=<t> reads=<n> writes=<n> stale=<count>`. Thread t is pinned to CPU t. A page's generation is read from words 0..15, which must all match one generation (else `gen=-1`). Each visit also writes `word[504 + t] = (t << 32) \| seq` and reads it back. `stale` counts reads of a lower generation than the thread already saw for that page, plus write read-back mismatches. |
| `read <first_page> <pages> <gen> <cpu>` | `READ first=<p> pages=<n> gen=<g> cpu=<c> on=<cpu it ran on> lent=<count> ones=<count> other=<count> first_lent=<page or -1>` (A35 F4: it pins itself to `<cpu>` first, then reads each word of each page once: `lent` pages hold `<gen>`'s pattern, `ones` pages are all ones, `other` pages are neither); when it cannot pin, `READ cpu=<c> result=error reason="<strerror>"`, exit 1, and it reads nothing |
| `hcall <op> <page> window\|ram` | `HCALL op=<op> page=<p> target=window\|ram rc=<int>`, plus `status=<GNTST>` for `grant-copy` when `rc=0`, `unchanged=0\|1` for `ram`, `steps=<call>:<result>,...` for `decrease`, `populate`, `populate-2m`, and `refill=<pages>` after a short 2 MiB populate on `ram`; or, when no hypercall could be issued, `HCALL op=<op> page=<p> target=window\|ram setup=<step> [errno=<E>]` and exit 1; ops `copy-in`, `copy-out`, `grant-copy`, `decrease`, `populate`, `populate-2m` |

`rc` is the last hypercall's own result, never folded into another value: the number of extents
done for a reservation call (0 or 1), the domain's `tot_pages` for `copy-in`
(`XENMEM_current_reservation`), 0 for a completed `copy-out` or `grant-copy` hypercall, and
`-errno` when the ioctl or the hypercall failed. `grant-copy`'s `status` is the op's own result
(`GNTST_okay` 0, `GNTST_bad_page` -9, ...). `steps` lists each reservation call with its result,
for example `decrease:1,populate:1`; `rc` is the last one's. `setup` names the step that failed
before any hypercall: `open` (`/dev/xen/privcmd`), `alloc`, `mlock`, `mmap` (the RAM extent),
`pagemap` (unreadable, a page not present, or no frame numbers) or `hugepage` (no aligned run of
frames for `populate-2m`); `errno` is given when a system call failed.

`hcall` never loads from or stores to the window with the CPU: such an access would fault a
revoked page back in. Only Xen reads or writes it, through the hypercall's guest address or GFN,
so a `window` line has no `unchanged` (S08 checks the bytes from the lender's `readback`).
`copy-in` passes the `domid_t` at byte 6 of the page, bits 48-63 of pattern word 0: S08 writes
generation `0x7ff0` (DOMID_SELF) into the lent pages, so a Xen that read a lent page would answer
with the borrower's own reservation. `unchanged` compares the first 64 bytes of the borrower's own
scratch page (`copy-*`, `grant-copy`) or RAM extent before and after. On `ram`, `decrease`,
`populate` and `populate-2m` use an extent of the probe's own RAM at a fixed 2 MiB-aligned address
(one page; for `populate-2m` 512 pages backed by the 2 MiB hugetlb page that the borrower reserved
at boot, R6-R59, and `setup=hugepage errno=ENOMEM` when there is none free): they give its GFNs
back first and then populate the same GFNs again, so `tot_pages` never exceeds `max_pages`
(`steps=decrease:1,populate:1`; populate runs only after the decrease completed its extent, and
if the 2 MiB populate completes none the frames come back one page at a time, counted in
`refill`). On `window`, `steps` is the one call made: `decrease` on the page's GFN, `populate` on
it (order 0) or on the 2 MiB-aligned extent that holds it (`populate-2m`).

### 2.4 Xen log lines

When Xen fails a lending fault closed (A9) it crashes the borrower and logs, in `xl dmesg`
(`mem_lending_fault_done`, xen lane b8c34285628a):
`(XEN) [<time>] d<domid>v<vcpu> lent gpa 0x<gpa> <read|write>: lender replied 0x<reply>, crashing domain`.
lend-qa looks for `d<borrower>v<n> lent gpa 0x<gpa> <read|write>: lender replied 0x<reply>,
crashing domain`. A `lent gpa` line that mentions `inject` would report an injected exception,
which must never happen.

Follow-up (crash records): in the live records Xen prints `domain_crash called from <file>:<line>` between each
lending crash line and its crash report, from its domain_crash() macro (Xen 4.19 include/xen/sched.h:808-811;
`arch/x86/mm/mem_lending.c:985` for `mem_lending_fault_done`), and no fixture carries that line. It names no domain
and no check reads it, so no verdict depends on it. The negatives that carry a lending line alone rest on the
convention that a domain already shutting down gets no crash report (Xen 4.19 common/domain.c:1058-1062).

## 3. Traces

### 3.1 Xen: binary xentrace file (`xen-trace.bin`)

`xentrace_format` and the `formats` file were removed upstream before Xen 4.19.0 (commit
2a40b106e9, 2024-04-26); neither Xen staging nor the R4.3 Xen 4.19.6 base ship them. Collect
therefore stores xentrace's binary output (`xentrace -e 0x0010f000 -S 256 <file>`, S07
included since round 3; S10's `reuse` phase is three runs, joined, see S10), and lend-qa decodes it.

R6-R53 (qa round 6): xentrace prints `change evtmask to 0x...` before it turns tracing on and, with -D, before it
drops the old records, so a trace begun with -D can miss what happens right after it starts. A phase that starts a
chain therefore first runs `xentrace -D -x ...` into `<file>-arm.bin` (its record `<file>-arm-xentrace`, `.bin`
dropped) until about a second after its evtmask line, which leaves tracing on with the old records dropped; collect
stops unless that run exited 0. The phase's own run then starts without -D and reads every record from there on.
Every run returns only once it printed its evtmask line (within 30 s; otherwise collect ends it, records it and
stops), and its record keeps all of its stderr. Consecutive phases whose boundary can hold the events under test
form a chain: the earlier ends with tracing left on (-x), and the later's run starts without arming and without -D.
Chained: S05's `<part>/setup` and `<part>/operation` (pageout, move-pages), and S06's `setup`, each `evict-<domain>`
and `gpu-move`. Each other traced phase starts a chain of its own (S05's truncate, S07's parts, S08's `present` and
matrix trace, S09's sub-runs, `races` and `oom`, S10's races, `reuse/old` and `reuse`): a teardown or the next
part's setup separates it from its neighbours, and no check reads what happens there.

R6-R63, R6-R72 (qa round 6): collect never leaves Xen tracing on. From the evtmask line of any run, with -x or
without, until a run without -x exits 0, tracing may be on, and a short run is stopped and recorded however its wait
ends. Then a phase that ends with an error, a trace_from_now() whose run fails, and the end of every
probe-lender case run a short xentrace without -x, which turns tracing off as it exits: `<phase>/xen-trace-off.bin`
(record `<phase>/xen-trace-off-xentrace`), `<file>-off.bin` for a trace_from_now() into `<file>.bin`, and
`xen-trace-off.bin` at the case's end. A case that ended without an error stops if tracing may still be on. xentrace
prints its evtmask line before it sets its SIGINT handler, so collect sends a run its SIGINT only once
`/proc/<pid>/status` lists SIGINT as caught (`SigCgt`) or the run has exited, within 10 s; otherwise it kills the run,
records it and stops. Readers keep the LEND events; every other record
is counted and ignored.

Little-endian 32-bit words. A record is a header word, then a 64-bit TSC if bit 31 is set, then
`n` data words, where `n = (header >> 28) & 7` and `event = header & 0x0fffffff`. Event
`0x0001f003` (TRC_TRACE_CPU_CHANGE) has 2 data words `cpu, window_size`; every record after it
belongs to that CPU until the next one. Event `0x0001f001` (TRC_LOST_RECORDS) means the trace
lost records: every check that reads such a trace fails (T1, diag5; `unparseable observation: ... lost-record
records`). Records of one CPU appear in that CPU's order. Records of different CPUs are
merged by their TSC, but two CPUs' TSCs can disagree: by at least 24 ms on the nested bed of the smoke s10-m1.
R6-R52 (qa round 6): so wherever Xen's window lock orders records, the verifier uses that order. A LEND_MAP's
epoch_lo (the window's epoch, read under the lock) places it between revoke chunks, a chunk's epoch places it among
its window's chunks, LEND_CLOSE follows its window's last chunk, and a window's faults go by request number. A fault
or its completion against a revoke chunk or LEND_CLOSE has no such field and keeps TSC order. A Xen time is never
compared with a Linux or guest time. Where a check needs "before" and "after" an operation, collect records
separate traces per phase (`<phase>/xen-trace.bin`): a phase's trace is stopped before the next
phase starts, so phase order is causal.

LEND events, as the xen lane defines them (branch `lending`, commit b8c34285628a
`xen/trace: trace memory lending`, `xen/include/public/trace.h` and
`xen/arch/x86/mm/mem_lending.c`). 64-bit values are two words, low word first. `lease` is the low
word of the window's incarnation number, which Xen takes from one global counter, so a lease
names one window incarnation; its borrower comes from its LEND_OPEN.

| Event | Id | Data words |
|---|---|---|
| LEND_OPEN | 0x0010f020 | `borrower, lease, first_gfn_lo, first_gfn_hi, frames` |
| LEND_CLOSE | 0x0010f021 | `lease, reason` (0 unmap, 1 destroy, 2 borrower died, 3 lender died, 4 registration failed) |
| LEND_MAP | 0x0010f022 | `lease, gfn_lo, gfn_hi, frame_lo, frame_hi, kind \| flags << 8, epoch_lo` (kind 0 RAM, 1 MMIO; flags are XEN_LEND_F_*: bit 0 writable, bits 1-2 cache attribute 0 WB, 1 WC, 2 UC) |
| LEND_REVOKE_BEGIN | 0x0010f023 | `lease, epoch_lo, epoch_hi, first_gfn_lo, first_gfn_hi, frames` |
| LEND_LEAF_CLEAR | 0x0010f024 | `lease, epoch_lo, epoch_hi, last_gfn_lo, last_gfn_hi` |
| LEND_FLUSH_DONE | 0x0010f025 | `lease, epoch_lo, epoch_hi` |
| LEND_REF_PUT | 0x0010f026 | `lease, epoch_lo, epoch_hi, frames` (references dropped) |
| LEND_REVOKE_END | 0x0010f027 | `lease, epoch_lo, epoch_hi, result` (signed 32-bit) |
| LEND_FAULT | 0x0010f028 | `lease, gfn_lo, gfn_hi, access, vcpu, request_lo, request_hi` (access 0 read, 1 write) |
| LEND_FAULT_DONE | 0x0010f029 | `request_lo, request_hi, reply` (0 INVALID, 1 RETRY, 2 FAIL) |

Each revoke chunk of at most 256 frames takes the window's next epoch (1, 2, ...); LEAF_CLEAR,
FLUSH_DONE and REF_PUT appear only when the chunk cleared at least one entry. Xen's own teardown
(unmapping the window, a domain's death) revokes chunks without any Linux request.

LEND_FAULT_DONE is recorded when the faulting vCPU resumes. A borrower that dies with faults
outstanding never resumes them, so those faults have no LEND_FAULT_DONE; when a lender dies, Xen
fails its outstanding requests, so each of them gets one (`xen/arch/x86/mm/mem_lending.c`,
`mem_lending_fault_done`, `mem_lending_domain_teardown`).

### 3.2 Linux: tracefs text (`linux-trace.txt`, `linux-trace-clock.txt`)

`linux-trace.txt` is `/sys/kernel/tracing/trace` after enabling the `xen_privcmd` events.
`linux-trace-clock.txt` is `/sys/kernel/tracing/trace_clock`; the selected clock (in brackets)
must be `global`, `mono`, `mono_raw` or `boot`, so that one task's events keep their order across
CPUs. collect clears the buffer as each phase starts, so a phase's snapshot holds that phase's events.

With every snapshot collect saves its ring buffer's statistics (T2, diag5): `linux-trace-stats.txt` next to
`linux-trace.txt`, and `lend-path-trace-stats.txt` next to S06's pin trace. For each CPU, a line `cpu<N>`, then the
kernel's `per_cpu/cpu<N>/stats` (`entries:`, `overrun:`, `commit overrun:`, `bytes:`, `oldest event ts:`, `now ts:`,
`dropped events:`, `read events:`; times as `<seconds>.<microseconds>` of the trace clock). A check that reads a
snapshot reads its statistics too, bound to it. The CPUs' `entries` add up to the count in the snapshot's own header
line, `# entries-in-buffer/entries-written: <in buffer>/<written>   #P:<cpus>`, which the kernel takes from the same
counters; a snapshot that holds anything but lacks that line is unparseable, and an empty file, which is no read of the
ring buffer, binds no count. `./check ablate` swaps a snapshot and its statistics together when it swaps in another
phase's (one read of one ring buffer); the statistics' own variant swaps them alone. Each CPU that traced an event in the snapshot has an `oldest
event ts` no later than the snapshot's first event there (the kernel reports its oldest buffer page's first event), and
every CPU's `now ts` is no earlier than the snapshot's last event (`unbound observation` otherwise). A CPU whose
`overrun` is above 0 overwrote events, and every check that reads the snapshot fails (`unparseable observation: ...
overrun ...: the trace is incomplete`). Event lines:

```
      lend-probe-4321    [003] ..... 12345.678901: privcmd_lend_invalidate_start: window=3 gen=1 first_gfn=0x140000 nr=256 blockable=1 seq=42 event=1
```

`<task>-<pid>`, optional `(<tgid>)`, `[<cpu>]`, flags, `<seconds>.<microseconds>:`, the event
name, `:`, then `key=value` pairs (booleans print `true`/`false`). Comment lines start with `#`.
Events, as the privcmd lane defines them (branch `lending`, commit 6ced75c76b17,
`include/trace/events/xen_privcmd.h`, trace system `xen_privcmd`); `window` is the kernel's id of
a lending window and `gen` the slot generation:

| Event | Fields |
|---|---|
| `privcmd_lend_window` | `window dom server first_gfn nr`, then the bare word `open` or `close` |
| `privcmd_lend_fault` | `window dom gfn access(read\|write) vcpu request` |
| `privcmd_lend_resolve` | `window gen gfn access kind(ram\|iomem) frame rc reason(none\|no-pte\|read-only-pte\|cache-wt\|cache-wp\|cache-unknown)` |
| `privcmd_lend_reply` | `window vcpu request reply(invalid\|retry\|fail)` |
| `privcmd_lend_invalidate_start` | `window gen first_gfn nr blockable(0\|1) seq event` |
| `privcmd_lend_revoke` | `window first_gfn nr epoch rc` |
| `privcmd_lend_invalidate_end` | `window gen ret(true\|false)` |

A callback is an `invalidate_start` and the next `invalidate_end` of the same pid; the
`privcmd_lend_revoke` events of that pid in between belong to it. A revoke outside a callback is
privcmd's install-path upgrade only when it covers one frame and is paired by (window, gen, gfn):
the next `privcmd_lend_resolve` of that window and GFN with `access=write`, of any pid, carries
the `gen` of that GFN's last read-only resolve (`lend_install` revokes a read-only frame before it
lends the frame writable). Other events in between do not matter: a hardirq `privcmd_lend_fault`
on the worker's CPU is stamped with the worker's pid. A revoke outside a callback is also a slot
kill when its pid traced its window's `privcmd_lend_window ... open` (`lend_create`):
`lend_slot_kill()` revokes a slot for a slot DELETE, which privcmd takes only from the lender's
mm, and at the lending fd's last close (`lend_destroy`), both in the lender's task. Any other
revoke outside a callback is an error. A Linux `window` belongs to the borrower its `privcmd_lend_window ... open` line names.

### 3.5 i915 requests (allgpu, Intel runs)

On an Intel host the GPU cases count the kernel's record of each submission instead of a line of the server's log:
virglrenderer's i915 context logs nothing when i915 accepts a submission, and each guest context's render-node file,
whose fdinfo counts its busy time, closes with the context (the r9 server opens `--gpu-device` but lets
virglrenderer open a render node per context: `drm_renderer.c:176-178` and `drm_context.c:347` at 7b0f9d6a). The
record is Linux's `i915_request_queue` event (v7.3.7 `drivers/gpu/drm/i915/i915_trace.h:266-291`, outside
`CONFIG_DRM_I915_LOW_LEVEL_TRACEPOINTS`), which only execbuffer2's `eb_submit()` traces, in the submitting task, for each
batch that passed validation and whose request took its fences (`gem/i915_gem_execbuffer.c:3450-3478`, `:2418-2437`).
Neither a submission i915 refuses nor a request made outside execbuffer2 shows; `i915_request_add` traces both kinds
(`i915_request.c:1854` for CONTEXT_SETPARAM's SSEU change and i915 perf, and `:3482` for an execbuffer2 whose fences
failed at `:3313-3316`). A batch whose `eb_move_to_gpu()` or `eb_request_submit()` fails after the event
(`:2423-2433`), or whose context closes meanwhile (`eb_request_add()`, `:3083-3090`), is still traced, and execbuffer2
returns that error to the server.

Collect (`collectors/gpu.I915Trace`) traces the event in its own tracefs instance `lend-qa-i915`, on `trace_clock`
`mono` (CLOCK_MONOTONIC, the records' clock), with `options/record-tgid` on, and writes `lend-qa-i915 begin` to the
instance's `trace_marker` before the run's steps and `lend-qa-i915 end` after them. It saves
`<prefix>i915-trace.txt` (the instance's `trace`), `<prefix>i915-trace-clock.txt` (its `trace_clock`) and
`<prefix>i915-trace-stats.txt` (its ring-buffer statistics, as in 3.2), then removes the instance. Each line names the
submitting thread's process (`(<tgid>)`, or `(-------)` where tracefs could name none: `kernel/trace/trace_output.c:663-673`):

```
 qubes-virtgpu-h-5133    (   5121) [002] .....  2401.100000: i915_request_queue: dev=0, engine=0:0, ctx=13, seqno=3, flags=0x0
         python3-3301    (   3301) [000] .....  2399.999000: tracing_mark_write: lend-qa-i915 begin
```

With it, gpu.server() records `<prefix>server-pid` (`systemctl show -p MainPID <the unit <prefix>server-unit names>`).
A case counts a run's requests (`desktop.i915_requests`) only from a snapshot that kept every event (`ftrace.complete`),
traced on `mono`, with one begin and one end mark around the run's window, and only those of the main process that
`<prefix>server-pid` printed (`desktop.server_pid`: exit 0, `MainPID=<n>`, taken in the case's window for it).
tracefs prints each time rounded to the microsecond (`ns2usecs()`, `kernel/trace/trace.c:370-375`), so the window's ends
are rounded the same way before marks and requests are compared with them (`ftrace.as_printed`): an event less than
500 ns outside an end may count as inside it.

### 3.4 Trace coverage (R6-R53, qa round 6)

A phase is a Xen trace and the tracefs snapshot of the same phase: `<dir>/xen-trace.bin` with `<dir>/linux-trace.txt`,
or `<name>-xen-trace.bin` with `<name>/linux-trace.txt` (S08's matrix). Cases S05-S10 have the check
`trace-covers-operation`: in each phase, every `privcmd_lend_revoke` with `rc=0` has its chunk's LEND_REVOKE_BEGIN and
LEND_REVOKE_END (the two bracket every record of a chunk, which Xen writes on one CPU), and the `privcmd_lend_fault`s
of each vCPU, GFN and access have as many LEND_FAULTs of that vCPU, GFN and access, in that phase's Xen trace. A
revoke names its chunk by epoch, `first_gfn` and `nr`, as `linux-link` links them, never by its window id: privcmd's
window ids and Xen's lease ids are separate counters (windows 38-40 and leases 45-47 in live S05-r2), and each window
numbers its own epochs. Faults are counted, not matched by request: Xen numbers a fault when it sends it and privcmd
when it takes it, so two vCPUs' concurrent faults may swap numbers (live S09-r3). An operation snapshot that still
holds its setup's events (S05, a buffer collect did not clear) is read after the setup snapshot's last event only. A
phase whose Xen trace lacks such an operation is a capture gap: `trace-covers-operation` FAILs for it, by name, and
every other check that reads that Xen trace ends not applicable with the one reason `not judged: its phase's Xen trace
lacks operations its Linux trace shows (trace-covers-operation)`, so the gap is never reported as a product result.

## 4. Cases

Hosts are GOAL.md's letters: Q the AMD host booted into Qubes, A the AMD host's plain Debian boot,
I the private nested Intel attachlab. Since GOAL's host-mapping update (PLAN.md A30), I runs of S07,
S08, S10 and S12 are supplementary controls and never block: each verdict judges one case directory,
no check of S07, S08 or S10 asks for an I run, and S12's attachlab items are extra controls (below).

Flags are exactly GOAL.md's. Observations are paths under `private/`. "Probe session" means a
lend-probe session record; "guest X" a command record of `qvm-run -p -u root <vm> lend-guest X`.

allgpu: a run whose `invocation.json` names vendor `intel` (an Intel host, its iGPU driven by i915) is judged with
Intel's evidence where S01, S03, S04, S06 and S11 judge AMD's, in the rows marked Intel; every other check, and every
check of S02, S05 and S07 to S12, is the same for both vendors. S06 on Intel lends an i915 BO and moves it by two
shrinks and reclaims (PLAN A3; its section below). S09's read-only mapping is a memfd's
(`memfd r 16`, `mmap r ro`), so S09 runs unchanged.

### S01 `--stock-then-candidate --bootnext-roundtrip` (Q)

Stages `stock`, `candidate`, `recovery` (Debian), `return` (candidate again), each in `private/<stage>/`, collected by
separate `collect` runs with `LEND_QA_STAGE=<stage>`, in that order. Boots that are no stage may come between two
stages (a Debian boot that rehearses the candidate under QEMU, between stock and candidate): S01 judges the order,
distinct boots and each record's binding, never that one stage's boot follows the other's directly. A stage collected
again moves the earlier attempt to `private/<stage>.replaced-<n>/` first, so one stage never mixes two runs' records.
Each stage's collect run merges `expect.json` and `private/context.json` with what earlier stages wrote, key by key at
every depth: a sparser context keeps the recorded values, and a different value stops collect before either file is
written (S01b R8).

Round 5 (D2) and the S01 revision (R5): every record is bound to its stage. A record counts only if it ran the
command below for it, on the stage's host (`dom0` on the Qubes stages, `debian` on recovery), exited 0, printed its
evidence (every record but `probe-start`, which prints nothing when it succeeds), and was taken on the stage's own
boot after its `boot-id` record: its CLOCK_REALTIME minus CLOCK_MONOTONIC (`t0_real_ns - t0_mono_ns`, sampled
together by collect) within 30 s of the `boot-id` record's. Otherwise the check fails with `unbound observation:` and
the record's name. `stage-chain` binds every record this way; no record is read for its clock alone.

| Observation (per stage) | Content |
|---|---|
| `stage.json` | `{"stage": "candidate", "boot_id": "...", "previous": {"stage": "stock", "boot_id": "..."}}` (`previous` is null for `stock`); written by collect, so no check reads it |
| `boot-id` | `cat /proc/sys/kernel/random/boot_id`, the stage's first record |
| `os-release` | `cat /etc/os-release` |
| `uname` | `uname -r` |
| `dmi` | `cat /sys/class/dmi/id/sys_vendor /sys/class/dmi/id/product_name` |
| `efibootmgr` | `efibootmgr`: efibootmgr 18 prints BootCurrent, BootNext when set, BootOrder and every entry with its device path |
| `hypervisor` | recovery: `sh -c '...'` printing `hypervisor <type>` or `hypervisor none` (`/sys/hypervisor/type`) and `proc-xen present` or `proc-xen absent` |
| `findmnt` | recovery: `findmnt --json --list --output TARGET,SOURCE,FSTYPE` |
| `lsblk` | recovery: `lsblk --json --output NAME,PATH,TYPE,PARTUUID,FSTYPE,MOUNTPOINTS` (no serial numbers) |
| `dmsetup` | recovery (S01c): `dmsetup info -c --noheadings -o name,open,uuid`, one `<name>:<open count>:<uuid>` line per device-mapper device, or `No devices found`; any other line makes `recovery-disks` unparseable |
| `swaps` | recovery (S01c): `cat /proc/swaps`: its header, then one line per active swap area, `<file> <partition or file> <size> <used> <priority>`; a device-mapper device shows as `/dev/dm-<n>`; a missing header or any other line makes `recovery-disks` unparseable |
| `qubes-release` | `cat /etc/qubes-release` (Qubes stages) |
| `xl-info` | `xl info` (Qubes stages) |
| `rpm` | `rpm -q --qf '%{NAME} %{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH} %{SIGPGP:pgpsig}\n' <names>`: on stock `kernel kernel-modules xen-hypervisor`, all installed there; on candidate and return `xen-hypervisor kernel-latest kernel` and the context's `expect.packages`. rpm prints one line per installed instance; installonly packages (kernel-latest) may have several. The `\n` is the two characters; rpm expands it |
| `dnf-history` | `dnf history info last` (candidate; no check reads it since S01c, `stage-chain` binds it) |
| `rpm-rsaheader` | candidate and return (S01c): `rpm -q --qf '%{NAME} %{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH} %{RSAHEADER:pgpsig}\n'` and the same names as the stage's `rpm` record: dom0's `rpmcanon` keeps a received package's RSAHEADER signature and drops its SIGPGP |
| `dnf-history-list` | candidate and return (S01c): `env TZ=UTC dnf history list`, every transaction, newest first |
| `dnf-history-tx-<id>` | candidate and return (S01c): `env TZ=UTC dnf history info <id>`, one record per transaction `dnf-history-list` names; `TZ=UTC` makes its `Begin time` UTC |
| `lspci` | `lspci -nnk` (Qubes stages) |
| `lsinitrd` | `lsinitrd /boot/initramfs-<release>.img`, the release the stage's `uname` record printed, written out (Qubes stages) |
| `privcmd-note` | `cat /sys/module/xen_privcmd/notes/.note.gnu.build-id` (binary ELF note; Qubes stages) |
| `privcmd-module-path` | `modinfo -n xen_privcmd` (Qubes stages) |
| `privcmd-module` | the module's ELF bytes: `cat`, `xz -dc` or `zstd -dc` of the path `privcmd-module-path` printed, by its suffix (Qubes stages) |
| `probe-start` | `qvm-start --skip-if-running <probe_qube>` (Qubes stages) |
| `probe-window-xid` | `xl domid <probe_qube>` (Qubes stages) |
| `probe-window-xenstore` | `xenstore-ls -f /local/domain/0/backend`: dom0's backend tree, which stock Qubes has too |
| `probe` | probe session: `restrict <D>`, `open <D> <G> <N>` with the probe qube's XID and window, or the nominal range `0x140000` + 256 when it has none (stock). Its events lie inside the record's run, in order, and its out lines are exactly its stdout |
| `probe-only/absent`, `probe-only/drop-in`, `probe-only/daemon-reload` | candidate and return (round 6, R6-A1), before `probe-start`: `test ! -e <drop-in>`, `sh -c 'mkdir -p "$1" && cat > "$1/$2"' sh <folder> lend-qa-probe-only.conf` (the drop-in that makes every instance of `window_lender_unit` a no-op: `Type=simple`, `ExecStart=/usr/bin/sleep infinity`), `systemctl daemon-reload`, each exit 0 and silent. `<folder>` is `/run/systemd/system/<unit without {xid}>.d` |
| `probe-holders` | candidate and return, right before the probe session: collect's listing of every lend-session holder in dom0 (as S05-S10's `<session>-holders`); collect stops if it names one |
| `probe-only/shutdown-<probe_qube>`, `probe-only/undo-drop-in`, `probe-only/undo-daemon-reload` | candidate and return, after the probe session: `qvm-shutdown --wait --timeout 120 <probe_qube>` (`qvm-kill` as `probe-only/kill-<probe_qube>` if it fails), `rm -f <drop-in>`, `systemctl daemon-reload` |

The stock stage has no probe-only records: stock Qubes has no window lender unit, and the live run reuses live-a's stock
records byte for byte. Collect does not record what it wrote into the drop-in (stdin): verify binds the command only.

`private/context.json` (written by collect): `probe_qube`, the qube every Qubes stage starts and probes, and
`window_lender_unit` (as S05-S10's: `xen-vhost-frontend@{xid}.service` on Qubes), the unit the candidate and return
stages make a no-op while the probe runs.

`expect.json`: `packages` (names; it must include `xen-hypervisor` and `kernel-latest`, which S01 names, and may add
others), `xen_hypervisor_nevra` and `kernel_latest_nevra` (`<name>-<epoch>:<version>-<release>.<arch>`),
`xen_build_id` and `privcmd_build_id` (16 to 32 bytes of hex), `kernel_release`, `signing_key_id` (16 hex digits);
the stock system (S01b R3): `stock_kernel_release`, `stock_kernel_nevra` (the `kernel` package, as `rpm -q` names
it with its epoch), `stock_privcmd_build_id`, `stock_xen_version` (`4.19.5`); the target disk (S01b R2): its GPT
partition UUIDs `target_esp_partuuid`, `target_xbootldr_partuuid`, `target_lvm_partuuid`. Round 5 (D1) fixes what
the criterion names in code: Qubes R4.3.2 and the GPU `1002:13c0`; `qubes_release` and `gpu_pci_id` are no longer
read (older rounds' verifiers still read them, so the fixtures keep them). A missing or malformed value fails the
check that needs it.

| Check | PASS when |
|---|---|
| `stage-chain` | from each stage's raw records, never `stage.json`: every record collect writes for the stage is there and bound to the stage (above); `efibootmgr` shows a `BootCurrent`; the four boot ids differ, and so do the four boots' clock offsets, by more than 60 s (each stage's boot lasts many minutes and every reboot adds the firmware's POST; the failure names both offsets); every record of a stage starts (`t*_real_ns`, CLOCK_REALTIME) after every record of the stage before ended, in the order stock, candidate, recovery, return |
| `boot-order-same` | the four stages' efibootmgr listings show one BootOrder (S01b R1) |
| `stock-open-unavailable` | stock runs the stock system: `uname -r` is `expect.stock_kernel_release` and the version-release.arch of `expect.stock_kernel_nevra`, which `rpm` lists; the loaded xen_privcmd's build ID (and its module file's) is `expect.stock_privcmd_build_id`; `xl info` shows `expect.stock_xen_version`; and none of these is the candidate's (`kernel_release`, `privcmd_build_id`, `xen_build_id`); then `RESTRICT result=ok` and `OPEN result=error errno=ENOTTY` (or `EOPNOTSUPP`), both naming the probe qube's XID |
| `candidate-open-ok` | candidate: `RESTRICT result=ok` and `OPEN result=ok`, both naming the probe qube's XID |
| `stage-probe-only` | candidate and return (R6-A1): the probe-only records above, each bound like every stage record, in this order: absent, drop-in, daemon-reload, `probe-start`, `probe-window-xid`, `probe-holders`, the probe session, the probe qube's shutdown, undo-drop-in, undo-daemon-reload; `context.json`'s `window_lender_unit` is a template unit's instance, `<name>@{xid}.service`, the pattern collect accepts (R6-R3) |
| `borrower-window-probe-only` | candidate and return: each probe session's `probe-holders` listing (HOLDERS in dom0, exit 0) ended at most 250 ms before the session started and names no holder (as in S05-S10) |
| `return-open-ok` | return, after the BootNext round trip: `RESTRICT result=ok` and `OPEN result=ok`, both naming the probe qube's XID |
| `stage-window` | stock, candidate and return: `probe-start` started the context's probe qube; `probe-window-xid` (`xl domid <probe_qube>`) printed a domid; `probe-window-xenstore` holds a backend of that domain; read with collect's own parser (`shm_base` and `shm_size` in one `/local/domain/<n>/backend/virtio/<xid>/<dev>/` directory), the listing has a window exactly where the stage expects one (stock: none, since the candidate packages are not installed yet; candidate and return: one); OPEN named that XID and, on candidate and return, that window |
| `physical-qubes` | stock, candidate and return: `/etc/qubes-release` names `4.3.2`; `dmi` printed both values and names no hypervisor vendor (QEMU, KVM, Bochs, VMware, VirtualBox, Xen, Microsoft, innotek, Parallels) |
| `same-machine` | all four stages, the Debian recovery included: `dmi` printed both values, and the four are equal |
| `xen-candidate` | candidate and return: `xl info` `xen_major.xen_minor` `4.19`, `xen_extra` starts with `.6`, `build_id` equals `expect.xen_build_id`; one of the installed `xen-hypervisor` instances is `expect.xen_hypervisor_nevra` |
| `kernel-candidate` | candidate and return: `uname -r` equals `expect.kernel_release` and the version-release.arch of `expect.kernel_latest_nevra`, one of the installed `kernel-latest` instances; `lsinitrd` lists `lib/modules/<release>/` |
| `privcmd-build-id` | candidate and return: the loaded module's build id (its `/sys/module` note) equals that of the module file `modinfo` named under `/lib/modules/<release>/` (or `/usr/lib/modules/<release>/`) for the running kernel, read by its suffix, and `expect.privcmd_build_id`; a cut-short note or module fails as unparseable |
| `packages-signed` | candidate and return (round 6, R6-A3: each stage from its own records): `expect.packages` keeps `xen-hypervisor` and `kernel-latest`; each of those and every package it adds has an instance that a transaction installed (an `Install`, `Upgrade`, `Downgrade` or `Reinstall` row naming `<name>-<epoch>:<version>-<release>.<arch>`) which `dnf-history-list` names and which began (`Begin time`, whole seconds) after the stock stage's `boot-id` record and before the candidate stage's; each such instance is signed with key id `expect.signing_key_id` in `rpm-rsaheader` (S01c); the expected xen-hypervisor and kernel-latest are among them. r10 (ORCH H7): a release upgraded in place and then rebooted is judged the same way, from the stages collected after that reboot (collect keeps the earlier ones as `<stage>.replaced-<n>`, which verify does not read): the new candidate stage's `boot-id` record comes after the upgrade's transaction began, so that transaction is in the window and every package it installed must be signed; an upgrade in the candidate's own boot, after its `boot-id` record, is not |
| `amd-gpu-amdgpu` | candidate and return: `lspci -nnk` shows `[1002:13c0]` with `Kernel driver in use: amdgpu` |
| `intel-gpu-i915` (Intel, in place of `amd-gpu-amdgpu`) | `expect.gpu_pci_id` is an Intel vendor:device ID (`8086:<4 hex>`; no criterion names the iGPU, so the context does), and in candidate and return `lspci -nnk` shows that device with `Kernel driver in use: i915` |
| `debian-recovery` | recovery: `os-release` has `ID=debian` and `VERSION_ID="13"`; `hypervisor` shows no Xen (`/sys/hypervisor/type` absent or not `xen`, `/proc/xen` absent); no BootNext; BootCurrent is the first entry of BootOrder and a network entry (its device path ends in a MAC node and an IPv4, IPv6 or URI node: on this host every boot starts with PXE, and the provider's loader starts Debian); it differs from the candidate stage's |
| `recovery-disks` | recovery: `/` and `/boot/efi` are md arrays; the three `expect.target_*_partuuid` differ and lie on one disk, the target, which holds all three; nothing on the target disk (the disk, any partition, any device below them) is an md member or array, so no md array of Debian's, / and /boot/efi included, has a member there; Debian uses no device-mapper device there (S01c: its initramfs may activate the target's volume group): each is listed by `dmsetup` with open count 0, no `findmnt` source is its path or `/dev/mapper/<name>`, and `/proc/swaps` lists neither, nor any `/dev/dm-<n>` (which lsblk's record cannot tell apart). The result names each such unused device. Round 6 (R6-A2): neither the disk nor any of its partitions is a `findmnt` source (a source's `[subvolume]` suffix dropped) or a `/proc/swaps` area |
| `return-boot-current` | return: `efibootmgr` `BootCurrent` is set and equals the candidate stage's (the round trip came back through the candidate's own boot entry) |

Published: `boot.json`, `versions.txt`.

### S02 `--app gpu-a --control gpu-off --disp-copy --clone --restart` (Q)

Subjects, each in `private/<role>/`: `app` (explicit opt-in, own UUID), `control` (no feature),
`disp-copy` (DispVM created from a template carrying its own opt-in: a copied value),
`clone` (clone of the app: a copied value), `disp-own` (fresh halted DispVM opted in by its own
UUID before its first start), `revoked` (the app after `--unset` and restart), `unsupported`
(the control qube with `virt_mode=hvm` and an own-UUID value).

r10 (COMPAT H2): right before `setup/opt-in-app`, `preflight/gpu-blocked-<app>` (`qvm-features <app>
gpu-blocked`). A GPU server unit's stop hook blocks its qube from the GPU after an abnormal end (a crash, a kill, a
hang) until dom0 clears the feature, and the qube then starts without a GPU. Collect stops, before it changes
anything, unless the query exits 1 with nothing printed (no such feature) or 0 with an empty value: `lend-qa S02:
<qube> is blocked from the GPU (<value>); clear it with qvm-features <qube> gpu-blocked ''`. Any other answer stops it
too, with what qvm-features printed (review 3 F3): no answer, another exit status, or anything on stderr, where
qvm-features reports qubesd's errors (`qvm-features: error: ...`, exit 1). No check reads it; S03, S04 and S11 do the
same.

| Observation (per subject) | Content |
|---|---|
| `subject.json` | `{"role": "app", "vm": "gpu-a"}` |
| `uuid` | `qvm-prefs <vm> uuid` |
| `virt-mode` | `qvm-prefs <vm> virt_mode` |
| `feature` | `qvm-features <vm> virtio-gpu` (when unset: exit 1, no output) |
| `klass` | `qvm-prefs <vm> klass` |
| `template` | `qvm-prefs <vm> template` |
| `template-uuid`, `template-feature` | `disp-copy` only: `qvm-prefs <template> uuid` and `qvm-features <template> virtio-gpu` of the template its `template` record names |
| `start` | `qvm-start --skip-if-running <vm>` |
| `xid` | `xl domid <vm>` |
| `dumpxml` | `virsh -c xen:///system dumpxml <vm>` |
| `xenstore-be` | `xenstore-ls -f /local/domain/0/backend/virtio/<xid>` (rc 1 when absent) |
| `xenstore-fe` | `xenstore-ls -f /local/domain/<xid>/device/virtio-mmio` (the frontend kind libxl writes, as `qa/qubes/disposable-attachment` reads it) |
| `units` | `systemctl list-units --all --plain --no-legend --full qubes-virtgpu-xenstore@<xid>.service qubes-virtgpu-host@<xid>.service xen-vhost-frontend@<xid>.service` (the qubes lane's three services of a domain: XenStore filter, GPU server, frontend) |
| `unit-<n>` | `systemctl show -p Id,ActiveState,SubState,MainPID,ExecMainStartTimestampMonotonic <unit n>` for each listed unit, n from 0 |
| `sockets` | `find /run/qubes-virtgpu/<xid> /run/qubes-virtgpu-xs/<xid> -type s` (the server's and the filter's socket trees; rc 1 and no output when absent) |
| `inventory` | `qvm-run -p --no-gui <vm> 'sh -s present'` with `qa/qubes/guest-inventory` (the context's `tools.guest_inventory`) on stdin |
| `inventory.stdin.sha256` | R6-A4: the lower-case hex SHA-256 of the script collect piped into `inventory`, and a newline (written by collect before it runs `inventory`) |
| `dmesg` | `qvm-run -p --no-gui -u root <vm> dmesg` |
| `features` | `qvm-run -p --no-gui -u root <vm> 'cat /sys/kernel/debug/dri/*/virtio-gpu-features'` (virtio_gpu's debugfs: `host visible region : 0x<addr> +0x<len>`; the kernel also logs `Host memory window: 0x<addr> +0x<len>`, which no check reads) |
| `cmdline` | `qvm-run -p --no-gui <vm> 'cat /proc/cmdline'` |
| `privcmd-params` | `qvm-run -p --no-gui -u root <vm> 'grep -H . /sys/module/xen_privcmd/parameters/*'`: one `<path>:<value>` line per readable parameter. Linux registers `unrestricted` with permission 0, so a stock kernel lists only `dm_op_buf_max_size` and `dm_op_max_nr_bufs`; a kernel that exposes `unrestricted` shows it here |
| `shutdown` | `qvm-shutdown --wait <vm>`, the subject's last record |

Plus `context.json` (round 4: the case's section of the context file, as collect read it: `dvm_template`,
`disp_copy_name`, `clone_name`, `disp_own_name`, `stock_vm`, `expect`), `setup/<step>` records of collect's own
steps (among them `setup/unset-app`, `qvm-features --unset <app> virtio-gpu`, before the `revoked` records),
`default-kernel-before` and `default-kernel-after` (`qubes-prefs default-kernel`) in `private/`, and the stock control qube (context `stock_vm`, a qube that runs Qubes' VM kernel) in
`private/stock/`: `default-kernel` (`qubes-prefs default-kernel`), `kernel` (`qvm-prefs <vm> kernel`),
`start`, `cmdline`, `privcmd-params` (as above), `shutdown`. `expect.json`: `shm_size` (`0x40000000`).

Every role, first (round 4, review F8): `<role>-identity`. The role's records name one qube: each record's command
and host are the ones collect records it with (R6-A4; `lendqa/cases/s02.py` `DOM0_COMMANDS`, `UNIT_LISTING`,
`UNIT_SHOW`, `QUBE_COMMANDS`, the table above), with the qube's name, `template-uuid` and `template-feature` with the
template its `template` record printed, `xenstore-be`, `xenstore-fe`, `units` and `sockets` with the XID it ran
with, and `unit-<n>` with the n-th unit `units` listed; the qube ran (`xid` exited 0 with a positive decimal);
`uuid` exited 0 with a lower-case UUID; `dumpxml` shows that name, UUID and XID (`id`). That qube is the one the run names for the role:
`--app` (app, and revoked with the app's UUID), `--control` (control, and unsupported with the control's UUID),
`context.json` `disp_copy_name`, `clone_name`, `disp_own_name`; disp-copy and disp-own are `klass` `DispVM` with
`template` the context's `dvm_template`. Every XID-based check needs a running XID: `xid` exited 0 with a positive
decimal; a halted qube (`-1`, none) fails as not observed. Then `distinct-qubes` (app, control, disp-copy, clone and
disp-own are five qubes: five names, five UUIDs), `revoked-had-gpu` (revoked's UUID is the app's, and the app's
`feature` and `inventory`, both ended before `setup/unset-app` began, pass `app-feature` and `app-guest-device`)
and `revoked-restarted` (`--restart`, "unset the feature on the app and restart it": `setup/unset-app` names the
app and exited 0, the app's `shutdown` exited 0, both ended before revoked's `start` of the app (exit 0) began, and
revoked's running XID differs from the app's: a new domain).

Round 5 (D2): every record a check reads is bound to its role, and a record that is not fails every check that reads
it. A role's records lie within its span: from its `uuid` record (exit 0, a UUID) to its `shutdown`, which is
`qvm-shutdown --wait <the qube uuid names>` in dom0 with exit 0. `virt-mode`, `klass`, `template`, `template-uuid`,
`template-feature`, `start`, `dumpxml`, `shutdown` and every `unit-<n>` exited 0, and so, for the device roles, did
`xenstore-be`, `xenstore-fe`, `units`, `sockets`, `dmesg` and `features`. The guest inventory's exit status is its
own verdict (0 or 1). A `feature` value is read only from an exit 0. The queries that report absence by their exit
status (`feature`, the XenStore, unit and socket queries and the inventory of a role without the device, and
`cmdline`) are judged by the checks that read them, as above. `identity` reads only the command and host of each
record it sweeps: whether the command succeeded is judged by the checks that read its output (`ABLATION_EXEMPT`).
The stock control's records are bound as S03's (`common.stock_record`).

R6-A4 (review F4): a record a check reads has the command and host collect records it with (as for `identity`); the
records of the running qube (`xid`, `dumpxml`, `xenstore-be`, `xenstore-fe`, `units`, `unit-<n>`, `sockets` and the
commands run in the qube) were taken after its `start` ended and before its `shutdown` began; an `inventory`'s
`inventory.stdin.sha256` is the SHA-256 of the project's `qa/qubes/guest-inventory` (`LEND_QA_PROJECT`); and the
stock control's `cmdline` and `privcmd-params` are collect's commands in the context's `stock_vm`.

Checks for the device roles `app` and `disp-own`:

| Check | PASS when |
|---|---|
| `<role>-feature` | `feature` is `native:` + the subject's own lower-case UUID |
| `<role>-guest-device` | `inventory` rc 0, `virtio GPU devices: 1`, and its `virtio device: ...; driver: virtio_gpu; render node: /dev/dri/renderD<n>` line |
| `<role>-xenbus-connected` | backend `type = "virtio,device16"`, `grant_usage = "1"`, backend `state = "4"`, frontend `state = "4"` |
| `<role>-host-visible-region` | backend `shm_size` equals `expect.shm_size` and `shm_base` is set; guest `dmesg` has virtio_gpu's `features:` line with `+host_visible`; guest `features` has `host visible region : <shm_base> +<shm_size>` |
| `<role>-video-xml` | `dumpxml` has a `<video>` with `<model type='virtio' ... blob='on'`  |
| `<role>-units-automatic` | `units` asked for the three services of the subject's `xid` and lists exactly those three; each has a `unit-<n>` record (matched by `Id`) with `ActiveState=active` and `ExecMainStartTimestampMonotonic` (microseconds) at or after the `start` record's `t0_mono_ns` |
| `<role>-sockets` | `sockets` searched both socket trees of the `xid` and lists `/run/qubes-virtgpu/<xid>/gpu.sock0` |

Checks for the no-device roles `control`, `disp-copy`, `clone`, `revoked`, `unsupported`:
`<role>-feature` (`control` and `revoked`: unset, that is exit 1 with no output and nothing on stderr;
`disp-copy`: `native:` + the UUID of its template (`template-uuid`), equal to the template's own value
(`template-feature`), not its own; `clone`: `native:` + the app's UUID, not its own; `unsupported`: own UUID and
`virt_mode` `hvm`), `<role>-no-device` (`virtio GPU devices: 0`), `<role>-no-video-xml` (no virtio `<video>` model),
`<role>-no-window-keys` (`xenstore-be` listed the running XID's backend virtio directory and exited 1 with
`xs_directory (<path>): No such file or directory`, or 0 with an empty listing; no `shm_base`/`shm_size`),
`<role>-no-units` (`units` asked for all three services of the running XID, exited 0 and lists none),
`<role>-no-sockets` (`sockets` searched both socket trees of the running XID, exited 0 or 1 with only
`No such file or directory` for queried trees, and lists none).
Plus `unsupported-hvm-started` (R6-A4: the control role's `shutdown` ended before the unsupported role's `start`
began, the two ran with different XIDs, and the unsupported `dumpxml` has `<os><type>hvm</type>`: an HVM domain this
run started), `default-kernel-unchanged` (both reads are `qubes-prefs default-kernel` in dom0, the first ended before
`setup/opt-in-app` began and the second began after `setup/restore-control-mode` ended, those two being collect's
`qvm-features <app> virtio-gpu native:<uuid>` and `qvm-prefs --default <control> virt_mode` in dom0 with exit 0, and
both reads exited 0 with the same non-empty value), and `no-added-privcmd-relaxation` (decision 10, PLAN.md A23 and
A24): the stock control's `kernel` equals its `default-kernel`, its `privcmd-params` exited 0 with at least one
parameter (round 4: failed reads everywhere would compare equal), and every subject's privcmd-related
kernel options and `privcmd-params` equal the stock control's. Every `cmdline` record must be
`qvm-run ... <vm> 'cat /proc/cmdline'` with `where` `vm:<vm>`, the running kernel's own command line
(qvm-run starts a halted qube first): the stock control's is read in the qube that `kernel` names
(`qvm-prefs <vm> kernel`), and no subject's in that qube. The options are the `cmdline` tokens named
`xen_privcmd.*` or `lockdown`, with `-` read as `_` in names (Linux's `parameq()`, modprobe), each with
its values in order (empty for a bare option); `privcmd-params` compares its exit status and every
`<parameter>:<value>`. An option or parameter only in a subject, only in the stock control, or with
another value fails. Qubes adds `xen_privcmd.unrestricted` to every VM kernel (vchan needs it), so its
presence alone is no failure. Published: `selection.json`, `xml-xenstore.txt`.

### S03 `--app gpu-a --pixels 256x128 --no-window-control` (Q)

r10: `preflight/gpu-blocked-<app>` before the first `start`, as S02 (COMPAT H2). After the checks (COMPAT H6), when
the native session's `server-log` has lines from its console's start on that contain `ioctl error:` and `r: -22`
(virglrenderer's line for a query that the native context answered EINVAL, as an allow-list answers one it refuses),
verify prints `INFO S03 native/server-log: <n> queries answered EINVAL ... while the console ran, information only`;
no check reads them, so a refused query shows even when Mesa copes with it. A server log it cannot read gets `INFO S03
native/server-log: the queries answered EINVAL were not counted (<why>), information only` instead (review 3).

Sessions `native` (the `--app` qube), `no-window` (the context's `no_window_vm`, a lab fixture without
host-visible memory) and `software` (the `--app` qube again, with the context's `software_console_cmd`:
Mesa's software rasterizer on the same device and renderer instance), in this order, each in
`private/<session>/`: `start` (`qvm-start --skip-if-running <vm>`), `console` (`qvm-run -p --no-gui -u
root <vm> 'echo LEND_QA_RUN=<nonce>; <the context's native_console_cmd or software_console_cmd>'`, a fresh
16-hex nonce per session, so its stdout is that nonce's line, then the guest console in the format
`qa/kvm/remote/verify_native.py` reads; R6-A5), `server-xid` (`xl domid <vm>`) and
`server-uuid` (`qvm-prefs <vm> uuid`), which fill the context's `server_unit` template, `server-unit`
(`systemctl show -p Id,InvocationID <server unit>`), `server-log`
(`journalctl -o short-iso-precise --since=@<seconds>.<microseconds> _SYSTEMD_INVOCATION_ID=<id>`, from dom0's
CLOCK_REALTIME taken right before the console, so the log holds the instance's lines from the console on, each starting
with its time; R6-A5), `pci-list` (`xl pci-list <vm>`), `cmdline`
(`qvm-run -p --no-gui <vm> 'cat /proc/cmdline'`), `privcmd-params` (as S02). Plus the stock control
qube in `private/stock/`, as S02.

The no-window control on Qubes (round 5, rule E, after update r6's bare-metal run). Qubes cannot build a virtio GPU
without a memory window: its extension refuses such a device, and its launcher refuses a qube that did not opt in.
With `"no_window_refusal": "qubes-virtgpu-launch"` in the context, the control is a qube without the opt-in, and
collect records three more things in `private/no-window/`, in this order: `feature` (`qvm-features <vm> virtio-gpu`,
after `start`; collect stops unless it exits 1 silently, so the launcher is never asked about a qube with the
opt-in), `refusal` (`/usr/libexec/qubes-virtgpu/qubes-virtgpu-launch server <xid>`, after `server-unit`; the launcher
refuses before it opens any device) and `backend` (`xenstore-ls -f /local/domain/0/backend`). Any other value of
`no_window_refusal` stops collect before its first command.

Round 5 (D2): a session's records are bound to the session. Each was taken while the session ran, after
its `start` and before the next session's `start` (the last, before the stock control's). `start`,
`console` and `server-log` are S03's commands for the session's qube: the server log is the journal of
the `InvocationID` that the session's `server-unit` showed, read after the console ended. `start`,
`console`, `server-xid` (one domain ID), `server-unit` and `server-log` exited 0. Which unit
`server-unit` names, and the `pci-list`, `cmdline` and `privcmd-params` commands and exit statuses,
are judged by the checks below. The stock control's records are bound the same way
(`common.stock_record`): its `qubes-prefs`, `qvm-prefs`, `qvm-start` and `qvm-shutdown` commands name
the context's `stock_vm` and exited 0, and its `cmdline` and `privcmd-params` were taken between its
start and its shutdown. A record that is not bound fails every check that reads it. The two controls are
judged by `verify_native.py` on their console with an empty server log: a server log only adds
`verify_native.py`'s host check, which no control criterion reads.

Round 6 (R6-A5): the context's `native_console_cmd` is `sh /usr/local/lib/lend-qa/native-console.sh AMD` (lend-qa's
guest script), its `software_console_cmd` is `LIBGL_ALWAYS_SOFTWARE=1 GBM_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe sh /usr/local/lib/lend-qa/native-console.sh AMD`
(the same script on Mesa's software renderer for GL, GBM and Gallium; R6-R6, R6-R34: with `LIBGL_ALWAYS_SOFTWARE` alone,
render-check --native still rendered on radeonsi, through GBM), and its `server_unit` is `qubes-virtgpu-host@{xid}.service` (the
qubes lane's renderer of the qube's domain); any other value fails every check that reads it. A console's first line is the `LEND_QA_RUN=<nonce>` that its
own command echoed, or the console is not bound. `server-uuid` printed one UUID: with the unit keyed by XID, that
shape is what binds it. `server-log` is read with a start time in that form. Only its lines
stamped at or after the console's start (the console record's `t0_real_ns`) are the run's: `host-submissions` counts
them, and `verify_native.py` gets them alone; an earlier line is of an earlier run of the instance.

| Check | PASS when |
|---|---|
| `native-verdict` | `verify_native.py console server-log AMD` exits 0 with `"verdict": "PASS"` |
| `native-radeonsi` | the native `GL renderer:` line names `radeonsi` and no software rasterizer |
| `native-iris` (Intel, in place of `native-radeonsi`) | render-check's native `GL renderer:` line and the GL readback probe's `renderer=` both start with `Mesa Intel` (iris names a device `Mesa <device name>`: Mesa 26.2.8 `src/gallium/drivers/iris/iris_screen.c`, `iris_get_name()`), the probe's `vendor=` is `Intel` (`iris_get_vendor()`), and neither names a software rasterizer |
| `shader-rgba` | native `RGBA8: ff0000ff 00ff00ff` |
| `readback-pixels` | the native `SMOKE readback_rgba_gz_b64=` bytes are 131072 long and equal lend-qa's own rendition of `pattern.h` (marker `0x123456`, alpha 0xff): 0 of 32768 pixels wrong |
| `host-submissions` | the native server log, read from the instance whose `InvocationID` `server-unit` recorded, has at least 2 lines `amdgpu_ccmd_cs_submit:<n>: ... -> seqno={...} r=0` stamped at or after the native console's start (R6-A5); and that unit is the app's own (round 4): `server-unit` asked for, and showed as `Id`, the context's `server_unit` filled with `--app`'s name and the UUID and XID that native `server-uuid` (exit 0) and `server-xid` read for that qube |
| `no-passthrough` | native `pci-list` is `xl pci-list <--app>`, exited 0 (round 4) and lists no device |
| `no-window-control-rejected` | the `no-window` console has `SMOKE_BOOT mode=native ...` and `SMOKE_DONE mode=native` (booted and finished) and `PROBE param HOST_VISIBLE=0 (required)` (no window); `verify_native.py` exits 1 with `"verdict": "FAIL"` for the named reason: `renderer_names_vendor` and `probe_renderer_names_vendor` false (no AMD hardware path), while `guest_dri_nodes_are_the_virtio_gpu`, `capset_drm_without_legacy` and `readback_pixels_match` are true. With the context's `no_window_refusal` (rule E), the control passes instead only when Qubes refused it before any device existed: `feature` shows the qube has no opt-in (exit 1, no output); `refusal` is the launcher's `server <xid>` for the XID `server-xid` read, exit 1, with exactly `qubes-virtgpu-launch: qubesd started no virtio GPU instance for domain <xid>` on stderr; `backend`, read after it, lists dom0's backends and none under `/local/domain/0/backend/virtio/<xid>/`; `server-unit` is the qube's own unit with an empty `InvocationID` (it never ran); and in the guest the workload booted and finished, verify_native.py's verdict is FAIL, its hardware-path checks failed and `guest_dri_nodes_are_the_virtio_gpu` failed too (no virtio GPU node). Any other value of `no_window_refusal` fails the check |
| `software-control-rejected` | the same for the `software` session, without the host-visible condition; and (R6-R45) render-check's `GL renderer:` line, between the console's `SMOKE_RESULT capset_probe=` and `SMOKE_RESULT native_render_check=` lines, names llvmpipe, and (R6-R80) the `server-log` of the session's own GPU server (the app's instance that `server_of` finds from the session's `server-uuid` and `server-xid`, as for `native`, whose `server-unit` shows a non-empty InvocationID), read from a `--since` at or before the console's CLOCK_REALTIME start so that it covers the whole run, shows no accepted amdgpu submission (`amdgpu_ccmd_cs_submit:<n>: ... -> seqno={...} r=0`); the control renders inside the guest with Mesa's llvmpipe, so the log need not show the renderer serving it; verify_native.py runs with that log too |
| `no-added-privcmd-relaxation` | as S02, for the three sessions |

Intel (allgpu): the console commands are the same with the script's argument `Intel` (`native-console.sh Intel`, for
`verify_native.py`'s and the GL readback probe's vendor name), any other value failing as above. `native-verdict` runs
`verify_native.py console server-log Intel` and passes when every check but `host_accepted_gpu_submissions` passes and
the exit status is the verdict's (1 with that check failed, 0 without): that check counts amdgpu's log line, which i915
never prints. `host-submissions` instead counts the native console's i915 requests (3.5): at least 2 of the main
process of the app's own server unit (`native/server-pid`, taken after `start` and before the console), traced while
the console ran, the unit judged as for AMD. `software-control-rejected` requires, in place of the log's amdgpu lines,
no i915 request of the session's server and none of an unnamed process while the software console ran
(`software/server-pid`, `software/i915-trace.txt`).

Published: `verify-native.json`, `controls.json`.

### S04 `--app gpu-a --api vulkan-xcb --wsi sw --markers 2` (Q)

r10: each stage first records `<stage prefix>preflight/gpu-blocked-<app>`, before `x/xset-before`, as S02 (COMPAT H2).

| Observation | Content |
|---|---|
| `client` | session record of `qvm-run -p <app> 'MESA_VK_WSI_DEBUG=sw vk-nonce-present N1 N2'` (argv carries the nonces); `out` lines `DEVICE ...`, `DRIVER ...`, `WINDOW id=0x...`, `PRESENTED nonce=N`; `in` lines `ACK`; `err` lines include `vk-nonce-present: MESA_VK_WSI_DEBUG=sw` |
| `expect-<i>` | `qvm-run -p --no-gui <app> 'vk-nonce-present --expect N<i>'`: a binary PPM (`P6 256 128 255`) on stdout, for i in 1..markers |
| `capture-<i>` | `xwd -root -silent` (stdout is the XWD), taken after `PRESENTED nonce=N<i>` and before the `ACK` that follows it |
| `tree-<i>` | `xwininfo -root -tree` right after `capture-<i>` |
| `xprop-<i>` | `xprop -id <window>` for the client's window in `tree-<i>` (`x11.client_window_ids`): 256x128 and named `[<app>] vk-nonce-present`, or, as Qubes R4.3 names it, `vk-nonce-present` with the class `<app>:vk-nonce-present` in both class fields, which another qube's window of that title cannot have |
| `label`, `start` | `qvm-prefs <app> label`, then `qvm-start --skip-if-running <app>`, before the server records and `expect-<i>` |
| `server-xid`, `server-uuid`, `server-unit`, `server-log` | as S03, but `journalctl -o short-monotonic`: lines `[<seconds>.<micro>] <host> <ident>[<pid>]: <message>` with dom0 CLOCK_MONOTONIC times |
| `software/client` | session record of `qvm-run -p <app> 'VK_DRIVER_FILES=<lavapipe icd> MESA_VK_WSI_DEBUG=sw vk-nonce-present N1'` after the run, with the run's first nonce |
| `calibration/start`, `calibration/client`, `calibration/capture-1`, `calibration/tree-1`, `calibration/xprop-1` | the border calibration (PLAN.md A29), collected before the run into the same `RUN_ID` by `LEND_QA_STAGE=calibration lend-qa S04 collect <flags>`: one window of the same client in `<app>` with one fresh nonce, recorded as the run records `client`, `capture-<i>`, `tree-<i>` and `xprop-<i>` |
| `x/xset-before`, `x/screen-awake`, `x/restore`, `x/xset-after` (and the same under `calibration/`) | the stage's first and last records (round 5, stage 2): `xset q`; `xset s off`, with `-dpms` when `xset q` showed `DPMS is Enabled`; after the stage, even a failed one, `xset s <timeout> <cycle>` with the values `xset q` showed (and `+dpms`); `xset q` again. Before them collect stops, changing nothing, when dom0 has no `xwd`, `xwininfo`, `xprop` or `xset` ("dom0 has no ...") or `xset q` fails ("no X display at :0"). `DISPLAY` and `XAUTHORITY` default to `:0` and `/run/lightdm/user/xauthority`. No check reads these records |

XWD: X11 `XWDFileHeader` (25 big-endian 32-bit fields, `file_version` 7), window name,
`ncolors` 12-byte colour entries, then `bytes_per_line * height` bytes of ZPixmap data in the
header's `byte_order`; `bits_per_pixel` 24 or 32, colours taken through `red_mask`,
`green_mask`, `blue_mask`. The window whose `_QUBES_VMWINDOWID` is the client's `WINDOW id` is
the client area: its absolute position (`xwininfo -tree` `+X+Y` column) and size (256x128) give
the crop. Label colours (core-admin `qubes/app.py`): red 0xcc0000, orange 0xf57900, yellow
0xedd400, green 0x73d216, gray 0x555555, blue 0x3465a4, purple 0x75507b, black 0x000000.

Border calibration (PLAN.md A29). Where the frame lies and which colours it has are learned from a
frame that dom0's window manager drew on the real desktop, not assumed. The calibration window's
client area, found as above, must show its own nonce's image (0 of 32768 pixels wrong). A line is the
pixels at one distance from the client area along one side, over the client area's length (corners
excluded). The calibration window's `_NET_FRAME_EXTENTS` (its `xprop`; EWMH order left, right, top,
bottom) give the number of frame lines the window manager drew on each side. On each of the left, right
and bottom sides with a frame, every frame line must be of one colour, the line's shade; the top holds
the title bar (on R4.3 a gradient with text and buttons) and is not calibrated. A side's shades must
not show on the line just beyond its frame (the desktop) nor on the client area's own outermost line,
so the desktop or the client's pixels never pass for a frame; each side must hold a shade of the label
(below); and at least one side must have a frame. The learned sides and shades, line by line, are the
rule of `label-border`, and a run without a usable calibration fails it. The calibration's capture must
end before the run's `client` starts, compared on the collecting host's CLOCK_REALTIME (`t1_real_ns`,
`t0_real_ns`): the stage is an earlier collect run, possibly in an earlier boot, where CLOCK_MONOTONIC
does not compare.

Label and frame shades (round 5, V2). Qubes R4.3's window manager never draws the label colour itself.
Around a window of an orange qube (`f57900`) it draws 4 lines on the left, right and bottom, from the
client area outward `7c0000`, two lighter shades (`ff983c` and `ffa94f` on the left, `ffa94f` and
`ff8c2b` on the right and bottom), and `7c0000` again (live-pre r6, S04 run r4; fixture
`S04/r43-desktop`). A frame side holds a shade of the label (`desktop.label_shade`) when one of its
shades has, in HSV, a hue within 10 degrees of the label's and at least half the label's saturation.
Why: R4.3's lighter shades lie within 2.2 degrees of orange's hue (29.6) with 0.69 to 0.83 of its
saturation, while Qubes' two closest label hues, orange and yellow (53.7), lie 24.0 degrees apart, so
no colour is a shade of two labels, and a frame in another label's shades (red's at 0 degrees, green's
at 90.3) fails. The saturation bound keeps greys, whose hue says little, from passing: the desktop's
`434b53` lies within 4 degrees of blue's hue (213.8). The dark `7c0000` (hue 0) is learned and then
required like every shade, but it is no shade of orange and ties nothing to the label. Gray and black
labels have no hue, so no frame is tied to them and their calibration fails; no real desktop of theirs
has been recorded. On a desktop that draws the label colour itself (the other S04 fixtures), that
colour is its own shade.

Round 5 (D2): every record a check reads is bound to the run, and a record that is not fails every check that reads
it. `client` and `calibration/client` are `qvm-run -p <app>` of the client with `MESA_VK_WSI_DEBUG=sw` first, in
`vm:<app>`, exited 0 and printed the client's own lines: their stdout is exactly the `out` lines of their session, and
every line of the session lies between the record's start and end (R6-A6); `border-calibration`'s order rule reads
the run's client through that binding. `label` is `qvm-prefs <app> label` in dom0, exit 0, printing one of the label names above.
`capture-<i>`, `tree-<i>` and `xprop-<i>` are `xwd -root -silent`, `xwininfo -root -tree` and `xprop -id <window>`
in dom0, exited 0 (`xprop` printing the window's properties), and were taken while marker i was on screen (from its
`PRESENTED` line to the `ACK` after it);
the calibration's are bound the same way on their own client's clock (R6-A6), and to their stage by
`border-calibration`'s order rule. `expect-<i>` is the client's `--expect` of the i-th nonce in the app, exit 0. The server records are
bound as S03's (`desktop.server_record`): the unit's records after `label` and before `client`, the journal after
`client` ended. `software/client` runs the client in the app with the context's `lavapipe_icd`
(`VK_DRIVER_FILES`), `MESA_VK_WSI_DEBUG=sw` and the run's first nonce, and printed the client's refusal (`no Vulkan
device has driverID VK_DRIVER_ID_MESA_RADV ...`). `capture-after-present` and `new-submissions-per-marker` read the
captures only for when they were taken (`CaseData.clock`).

| Check | PASS when |
|---|---|
| `client-native-radv` | `DRIVER id=3` (VK_DRIVER_ID_MESA_RADV) with a name that does not contain `llvmpipe`, `lavapipe` or `venus`, and `DEVICE vendorID=0x1002` with a name without `llvmpipe`/`lavapipe` |
| `client-native-anv` (Intel, in place of `client-native-radv`) | `DRIVER id=6` (VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA) and `DEVICE vendorID=0x8086`, neither name a software ICD's |
| `wsi-sw` | the client's stderr names `MESA_VK_WSI_DEBUG=sw` |
| `distinct-nonces` | the harness's nonces (the client's argv, which collect chose) have no two consecutive equal values (with GOAL's `--markers 2`, which `invocation` requires, the only repeat there is) |
| `presented-in-order` | `PRESENTED nonce=N1`, `ACK`, `PRESENTED nonce=N2`, `ACK` in session order, nonces as in argv |
| `capture-after-present` | for each i: `capture-<i>.t0_mono_ns` is at or after the `PRESENTED nonce=N<i>` line's time and `capture-<i>.t1_mono_ns` is before the next `ACK` |
| `window-identity` | for each i: `xprop` `_QUBES_VMNAME` is the app, `WM_NAME` is `[<app>] vk-nonce-present` or, on R4.3, the bare `vk-nonce-present` (a guest chooses that whole name, so only `_QUBES_VMNAME` names the qube), `_QUBES_VMWINDOWID` equals the client's `WINDOW id`, `_QUBES_LABEL_COLOR` equals the colour of `label`; and the cropped window's class is `<app>:vk-nonce-present` in both names, in `xprop`'s `WM_CLASS` and in `tree-<i>`'s line of that window, the class qubes-guid gives the app's window, which no qube chooses (R6-A6) |
| `client-area-geometry` | the window is 256x128 and lies fully inside the capture |
| `expect-crosscheck` | lend-qa's own image of N<i> equals `expect-<i>` |
| `desktop-pixels` | for each i, 0 of 32768 RGB pixels of the crop differ from lend-qa's image of N<i>, where N<i> is the i-th nonce of the harness's own list (argv), never the nonce a PRESENTED line prints |
| `content-changed` | for each i after the first, the crop differs from capture `i-1`'s crop and from lend-qa's image of N<i-1>: a window still showing the previous marker is a stale frame even if it matches an expected image |
| `border-calibration` | the calibration window passes `window-identity`, `client-area-geometry` and `desktop-pixels` (for its own nonce), its capture, tree and xprop ended before the run's `client` started (R6-A6), and its frame is usable (border calibration above): frame lines of one colour each, no shade on the line beyond the frame or on the client area's outermost line, a shade of the label on every frame side, and a frame on each of the left, right and bottom (R6-A6: `_NET_FRAME_EXTENTS` above 0 on each); the detail lists the frame extents and each side's shades from the client area outward |
| `label-border` | a usable border calibration, and for each i every pixel of each calibrated frame line around the client area has that line's shade (round 4 required lines of the label colour itself; until round 3 the rule was a fixed 1-pixel ring just outside the client area) |
| `new-submissions-per-marker` | the server log has at least one accepted submission (`r=0`) after the client started and before `capture-1`, and at least one between `capture-<i-1>` and `capture-<i>`; the server unit is the app's own, as S03's `host-submissions` (round 4). Intel: the same windows hold at least one i915 request (3.5) of the main process of the app's server unit (`server-pid`, taken after `label` and before the client started), from `i915-trace.txt` traced around the client's run |
| `wrong-nonce-control` | each crop compared with the image of `N<i> ^ 0x5a5a5a5a` has more than 0 wrong pixels |
| `software-icd-control` | `software/client` exits 3 and prints no `PRESENTED` line. Intel: `software/client` runs the client with `--driver anv` and its refusal names `VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA` |

Intel (allgpu): the client runs in its ANV-only mode, `vk-nonce-present --driver anv N1 N2` (the calibration's and the
run's alike; `expect-<i>` unchanged), which refuses every driver but ANV with `vk-nonce-present: no Vulkan device has
driverID VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA ...` and exit 3. An argv without `--driver anv` right after the client's
name leaves no nonces to read.

Published: `desktop-<i>.png`, `window-tree.txt`, `present.json`.

### S05 to S10: the borrowers

Decision 7 (orchestrator, 2026-12-09): lend-guest maps the window through `/dev/mem`, so every
memory case (S05-S10) runs it only in borrowers whose kernel cannot bind `virtio_gpu`
(`module_blacklist=virtio_gpu` on the kernel command line), and no driver claims the window. For
each borrower VM `V` that runs lend-guest, `private/borrowers/<V>/` has `cmdline` (`cat
/proc/cmdline`), `virtio-drivers` (`ls -1 /sys/bus/virtio/drivers`) and `devmem-config` (the guest
kernel's `CONFIG_STRICT_DEVMEM` and `CONFIG_IO_STRICT_DEVMEM` lines from `/proc/config.gz` or
`/boot/config-<release>`), all run with `qvm-run -p --no-gui -u root`. `private/borrowers.json`
is the run's manifest of borrowers (decision 6, round 3): a JSON list of every borrower the run
used, the qube's name for its first domain and `<V>@<n>` for each domain of it that the run
created again (S10 `--reuse-xid`: `lend-reuse@2`); each name has its own `private/borrowers/<name>/`
record, collected from that domain.

Probe-only lender (diag5, L1). With automatic services, an opted-in borrower's `xen-vhost-frontend@<xid>.service`
holds its window's lend session (an fd to `anon_inode:[privcmd-lend]`) from the start, so lend-probe's OPEN gets
EEXIST; stopping that unit while the qube runs hangs the qube, and a runtime mask makes qubesd refuse the start. Each
S05-S10 context names the unit as `"window_lender_unit": "xen-vhost-frontend@{xid}.service"`. Before it changes
anything, collect checks that `tools.lend_probe` is an executable file in dom0 (`preflight/lend-probe`, `test -x`)
and, in S09 and S10, that each KUnit log it cites is there and not empty (`preflight/kunit-<source>`, `test -s`),
stopping with "lend_probe <path> is not an executable file in dom0" or "KUnit log <path> is missing or empty". Then it
makes every instance of the unit's template a no-op with a runtime drop-in, `/run/systemd/system/<template>.d/
lend-qa-probe-only.conf` (`Type=simple`, `ExecStart=/usr/bin/sleep infinity`, and since r10 an empty
`SystemCallFilter=`, COMPAT H3: the no-op stand-in runs without the frontend's system-call allow-list, which is
not written for it; verify reads the drop-in's name, never its text), before any borrower starts
(`probe-only/absent`, `probe-only/drop-in`, `probe-only/daemon-reload`). At the end, also after a stop, it shuts
down every qube in `borrowers.json` (`probe-only/shutdown-<qube>`, `qvm-kill` if that fails) and then undoes the
drop-in (`probe-only/undo-drop-in`, `probe-only/undo-daemon-reload`). The first command in each borrower is
`borrowers/<name>/lend-guest` (`command -v` of `tools.lend_guest`), stopping with "lend_guest <path> is not in
<qube>". Right before each lend-probe session in dom0, `<session>-holders` lists every holder of a lend session
(`HOLDERS`: one `pid=<pid> unit=<unit>` line per holding process, then `HOLDERS <count>`), and collect stops with
"window held by <unit>" if there is any.

Tracing (diag5, T1 and T2). The same preflight checks that the tracefs files collect writes exist (`tracing_on`,
`trace_clock`, `trace`, `buffer_size_kb`, `events/xen_privcmd/enable`, `events/xen_privcmd/*/enable`,
`per_cpu/cpu*/stats`), stopping with "tracefs has no <file>". Last, it runs xentrace once for about a second
(`preflight/xen-trace.bin`, its record `preflight/xen-trace-xentrace`), which allocates Xen's trace buffers itself
(`-S 256`) where this boot has none, and stops with "Xen has no trace buffers" when xentrace fails: ENOSYS from a
Xen built without CONFIG_TRACEBUFFER (diag5), or any other failure. With S10's lender-death race, the lender's preflight and its `baseline/*-before` records come after this run, so Xen's free memory is measured with the trace buffers allocated: a boot's first xentrace takes about 4 MiB of it (round-6 nested smoke). Then it records the tracefs settings it changes
(`tracefs-before`: `grep -H .` of `buffer_size_kb`, `trace_clock` and each `events/xen_privcmd/*/enable`) and makes
each CPU's ring buffer 8192 KB (diag5's 7 KB per CPU lost S07's rounds) and the trace clock `global`, which orders
events across CPUs (R6-B3, R6-B5), read back as `tracefs-clock` (`grep -H .` of `trace_clock`). When the case's own steps end, also after a stop, and before
the borrowers are shut down and the drop-in is undone, `tracing_on` is 0 and those settings go back to the recorded
values (`buffer_size_kb` to the size in use when it read `<kb> (expanded: <kb in use>)`, `trace_clock` to the clock it
had selected, in brackets), recorded again as
`tracefs-after`. Xen's buffers stay allocated until reboot.

| Check | PASS when |
|---|---|
| `borrower-no-virtio-gpu` | `borrowers.json` lists at least one name and every borrower the case's own records show (F11, qa round 4: every qube in which a record runs lend-guest with a subcommand other than `hcall`, and `<V>@<n>` for each time it runs lend-guest again after an `xl destroy`, `qvm-kill` or `qvm-shutdown` of it), every name has a record, and for each: `module_blacklist=` (names compared with `-` read as `_`) lists `virtio_gpu`, and `virtio-drivers` exited 0 and does not list `virtio_gpu` |
| `devmem-config-recorded` | every name in `borrowers.json`, which lists every borrower the case's records show (as above), has a record with both `CONFIG_STRICT_DEVMEM` and `CONFIG_IO_STRICT_DEVMEM` (a value, or `is not set`); the detail gives the values |
| `borrower-window-probe-only` | before each of the case's lend-probe sessions in dom0, `<session>-holders` is collect's `HOLDERS` listing in dom0, exit 0, ended at most 250 ms before the session started, and lists no holder (diag5, L1) |

S05, S07 and S09 (qa round 5) bind each borrower record a check judges before judging it. The record must be
collect's command for it, run as root in that qube (`qvm-run -p --no-gui -u root <V> ...`), with exit 0. It must also
be taken in the domain lend-guest then ran in: a record runs lend-guest in the qube after it, with no `xl destroy`,
`qvm-kill` or `qvm-shutdown` of the qube in between. Both checks read every record of the case only to learn which
qube ran lend-guest when (F11); those reads are exempt from `./check ablate` with that reason (lendqa/common.py).

### S05 `--memfd --move-pages --pageout --keep-slot` (Q, and a NUMA-capable private lab)

Parts `pageout` (Q) and `move-pages` (NUMA lab), each in `private/<part>/`: `window-xid` (`xl domid
<borrower>`, the part's first record), `probe` (session), guest records `guest-*`, `nodes-online` (`cat /sys/devices/system/node/online`), `swaps`
(`cat /proc/swaps`), and the traces of two phases: `setup/` (from `open` to the first
`readback`) and `operation/` (from `pageout` or `move-pages` to the end), each with
`xen-trace.bin`, `linux-trace.txt`, `linux-trace-clock.txt`. `private/truncate/` (throwaway
borrower): `window-xid`, `probe`, `guest-check`, `guest-write`, `xl-dmesg` (`xl dmesg`), `xen-trace.bin`.
`expect.json`: `slot` (slot id), `window_first_gfn`, `pages`.

Probe commands in order (`pageout` part): `restrict`, `open`, `memfd m <pages>`, `mmap m rw`,
`slot-add <slot> m <gfn> <pages> rw`, `pattern m 1`; guest `check 0 <pages> 1` (`guest-check-1`),
guest `fill 0 <pages> 2` (`guest-fill-2`); `readback m 2`, `residency m`, `pageout m`,
`residency m`; guest `check 0 <pages> 2` (`guest-check-2`); `residency m`, `readback m 2`.
`move-pages` part: the same up to `readback m 2`, then `nodes m`, `move-pages m <other node>`,
`nodes m`, guest `check 0 <pages> 2` (`guest-check-3`), `readback m 2`.
`truncate` part: `slot-add`, `pattern t 3`, guest `check 0 16 3` (`guest-check`), `truncate t 0`, guest `write 0 4`
(`guest-write`; the borrower is expected to crash), `readback`.

Every check reads records bound to their part (D2, qa round 5). A record that is not bound fails the check that
reads it, by name:
- `window-xid` is `xl domid <qube>` in dom0 with exit 0, and prints the borrower's XID.
- `probe` is lend-probe in dom0 with exit 0, started after `window-xid`. Its fd is restricted to that XID, and it
  opened that XID's window.
- Each guest record is lend-guest with collect's arguments (above), run in that qube during the probe session, with
  exit 0. The truncate part's `guest-write` instead ends with the status of the crash it caused (not 0, 126, 127 or
  none).
- `setup/xen-trace.bin` has one LEND_OPEN, of the probe's XID and range, and no other lease. `operation/xen-trace.bin`
  has that lease alone and no LEND_OPEN, and it follows the setup trace in Xen time.
- `setup/linux-trace.txt` has the window's `privcmd_lend_window ... open` and no other window.
  `operation/linux-trace.txt` has that window alone and an invalidation callback that starts after the setup trace's
  last event. Both phases' trace clocks order events across CPUs.
- `nodes-online` is collect's command in dom0 with exit 0, read between `window-xid` and the probe.
- The truncate part's `xl-dmesg` ran in dom0 with exit 0 after the guest write, and its last lending crash line is
  the borrower's.

| Check | PASS when |
|---|---|
| `trace-nonempty` | each phase's Xen trace has LEND events and its Linux trace privcmd_lend events |
| `same-slot-generation` | in each part every `privcmd_lend_resolve` with rc 0 of the slot's GFNs (`expect.slot`; R6-B1), in both phases, carries one `gen`, and each phase has one; `setup` has one LEND_OPEN, neither phase has a LEND_CLOSE, and every lease in `operation` is `setup`'s lease |
| `pageout-residency-loss` | `residency` after `pageout` is lower than before, and after `guest-check-2` higher again |
| `refault` | in each part's `operation` phase: LEND_FAULT for the slot's GFNs, each of them inside the range of a revoke epoch that cleared entries (LEND_REF_PUT) and ended with result 0, and mapped again (LEND_MAP) (sweep, qa round 4: any result-0 LEND_REVOKE_END, on any range, passed before); and Linux `privcmd_lend_revoke` and `privcmd_lend_fault` events. R6-B1 (qa round 6): every faulted GFN faults again after the epoch that cleared it ended, is mapped after that fault, and has a `privcmd_lend_resolve` with rc 0 after its `privcmd_lend_revoke`. R6-R52 (qa round 6): by Xen's window lock, not TSC: each such GFN has a LEND_MAP whose epoch_lo is the epoch that cleared it or later (Xen maps a GFN only for a fault), and the resolve after the revoke is read on the Linux trace clock |
| `move-distinct-nodes` | `nodes-online` lists at least two nodes, and `move-pages` moved at least one page to a node different from its `nodes` value before. Not applicable (L6, diag5; section 1.3) on a one-node host, decided from the bound records alone: `nodes-online` lists one node and the part's `MOVED` line has `result=error errno=ENODEV`; ENODEV with two nodes online fails. On such a host the move-pages part's operation phase holds nothing of a move, so `trace-nonempty` judges only its setup phase and `same-slot-generation`, `refault` and `changed-frame` judge the other parts; an empty `nodes-online` is no record (every host has a node online) |
| `changed-frame` | in each part, for at least one GFN of the slot (`expect.slot`; R6-B1), a LEND_MAP frame in `operation` differs from that GFN's last LEND_MAP frame in `setup` (R6-R52: a GFN's maps in epoch_lo order) |
| `bytes-roundtrip` | in each part, the guest `FILL` (`guest-fill-2`) wrote a generation G other than the lender's `PATTERN`, and the lender's last `READBACK` before the operation (`PAGEOUT` or `MOVED`), its last `READBACK` after it, and the post-operation guest `CHECK` (`guest-check-2` for `pageout`, `guest-check-3` for `move-pages`) each exist once with `gen=G`, `pages` equal to `expect.pages` and `bad=0`; `guest-check-1` has the `PATTERN`'s `gen` (R6-B2: read as a case record, `.gz` too; missing, it fails), `bad=0` and those `pages`. R6-B1 (qa round 6): the records are in collect's order on its clock: `SLOT op=add`, `PATTERN`, `guest-check-1`, `guest-fill-2`, the `READBACK` before the operation, the operation, the post-operation check (for `pageout` between the two `RESIDENCY` lines after `PAGEOUT`), the last `READBACK`, with no `SLOT op=del` before the check ended. A malformed or truncated record fails it (section 2) |
| `truncate-fails-closed` | `truncate`: the Xen trace's last write LEND_FAULT for the written GFN has a LEND_FAULT_DONE (same request) with reply 2 (FAIL), `xl-dmesg` has the borrower crash line, and no LEND_MAP of that GFN follows the fault. R6-R9 (qa round 6): the probe added one rw slot at the window's start and wrote the PATTERN; `guest-check`, after both, found every page of the memfd with that generation; after it and before the write the probe truncated the memfd to 0 pages (`TRUNCATE ... pages=0 result=ok`) and deleted no slot; and the borrower's last crash line names the vCPU of the written GFN's last write fault, a GPA in that GFN, a write and reply 0x2 R6-R102 (qa round 6): the check binds that trace to the sub-run's window as in D2 (its one LEND_OPEN, of the probe's OPEN, and no LEND record of another lease), and that fault's LEND_FAULT_DONE is its own, paired by request number, and only in a trace that pairs uniquely with the window's lease as in S10's `<R>-faults-completed`; otherwise the check fails, as unverifiable when the trace does not pair uniquely. |

Published: `migration.json`, `residency.tsv`.

### S06 `--amdgpu-bo --evict vram,gtt --keep-slot` (Q)

In `private/`: `probe` (session with `bo b <bytes> vram`, `mmap b rw` before `slot-add`,
`pattern`, the GUP control on a one-page memfd (`memfd g 1`, `mmap g rw`, `gup-control g`: vmsplice
cannot pin the BO's `VM_PFNMAP` pages), `gpu-use b`, `readback`), `debugfs-name`
(`cat /sys/kernel/debug/dri/<minor>/name`), `window-xid` (`xl domid <borrower>`) and `window-xenstore`
(`xenstore-ls -f /local/domain/0/backend`), both before the probe starts; for each step `S`, the evicted domains
`vram`, `gtt` of
`--evict` in that order and then `gpu`: `gem-info-before-S` and `gem-info-after-S`
(`cat .../amdgpu_gem_info`) and `guest-check-S`; `evict-D` (`cat .../amdgpu_evict_D`) for `vram` and
`gtt`; phase traces `setup/`, `evict-vram/`, `evict-gtt/` and `gpu-move/` (each `xen-trace.bin`,
`linux-trace.txt`; the `gpu-move` phase is the probe's `gpu-use b`),
`lend-path-trace.txt` (function tracer on `pin_user_pages*`,
`get_user_pages*`, `__get_user_pages`, `dma_buf_attach`, `dma_buf_dynamic_attach`,
`dma_buf_pin`, `memfd_pin_folios`, with `func_stack_trace` and `sym-offset`, so a frame reads
`symbol+0xoff/0xsize [module]`; readers also accept frames printed without `sym-offset`), with
`lend-path-trace-filter.txt` (the instance's `set_ftrace_filter` read back once the patterns are written: the
functions the kernel resolved, one per line) and `lend-path-trace-clock.txt` (its `trace_clock`; collect selects
`global` and clears the instance's buffer first, R6-B3). R6-B3 (qa round 6): `refs/` holds the page-reference
instrument: `refs/linux-trace.txt` (a tracefs instance on `global` with two kprobe events on `/proc/kpageflags`' read
path, `kpf_read` with `pos`, 8 x the frame, then `page_ref` with that frame's struct page `refcount`; with its
`-stats`, `-clock` and `-probes`, the definitions as `kprobe_events` lists them) and the measurement runs
`refs/during-S` (R6-R58: right after step S's phase ends, the BO still lent, for S = `setup`, each evicted domain
and `gpu`, after `gpu-move`) and `refs/before-S` (after `evict-S`, from the second evicted domain on, on the frames
`refs/during-` of the domain before read): `python3 -c <REFS_SCRIPT> during|before <probe pid> <BO bytes>
<kind>:<frame> ...`, one pair per BO page; for `during`, each GFN's last rc-0 `privcmd_lend_resolve` (its `kind`,
`ram` or `iomem`, and `frame`) on the BO's window in the step's `linux-trace.txt`, since `/proc/<pid>/pagemap` cannot
see TTM's VM_PFNMAP mapping of a BO. It prints `SELF pid=`, `CONTROL pfn= spliced=`, `BO mappings= pages=` and a
`PAGE index= kind= frame= pfn= entry=` line per BO page: on PV dom0 a `ram` frame is a machine frame, and `pfn` is its
dom0 frame through Xen's M2P; an `iomem` frame's `pfn` is the frame itself; `entry` is the bytes `/proc/kpageflags`
returned for it, 8 inside dom0's memmap and 0 past it. `expect.json`: `gpu_pci_slot`
(`0000:xx:yy.z`), `slot`.

Decision 4 (orchestrator, 2026-12-09) sets the sequence: VRAM to GTT eviction (new pages), GTT to
system eviction (TTM keeps the pages, so it is recorded only as "same pages, correct bytes"), then
the lender's own GPU use validates the BO back into VRAM (new pages again). The backing-change
evidence is the `vram` and `gpu` steps. The pin tracer runs through every step.

`amdgpu_gem_info` lines (Linux `amdgpu_gem.c`, `amdgpu_object.c`): `pid %8d command <comm>:`, then
per BO `\t\t0x%08x: %12lld byte <placement>` and optional attributes; placement is one of `VRAM`,
`VRAM VISIBLE`, `GTT`, `CPU`, `GDS`, `GWS`, `OA`, `PREEMPTIBLE`, `DOORBELL`, `MMIO REMAP`, `NPA`,
`NONE`, `UNKNOWN`. The probe's BO is the line with the probe's pid (`GUP_CONTROL pid=`) and its
handle.

allgpu (PLAN A3), an Intel run: the same flags; an iGPU has no VRAM, and i915's execbuffer pins a BO's existing pages,
so no GPU use moves a BO, and the two moves are each a shrink and a reclaim. Before collect changes anything it records
`preflight/swaps` (`cat /proc/swaps`: an active swap area with room for the BO, since i915's shrinker releases a
WILLNEED object's pages only when swap is available, Linux v7.3.7 `gem/i915_gem_shrinker.c:22-39,210`) and
`preflight/cgroup-controllers` (`cat /sys/fs/cgroup/cgroup.controllers` lists `memory`), and stops without them. In
`private/`: `probe`, the session of `systemd-run --scope --quiet --unit=lend-qa-lender.scope
--property=MemoryAccounting=yes <lend-probe>` (the lender's unit; `bo-i915 b <bytes>` in place of `bo b <bytes> vram`,
`gpu-batch` between the moves, no `gpu-use`); `lender-cgroup` (`systemctl show --property=ControlGroup --value
lend-qa-lender.scope`, once the probe runs) and `lender-reclaim` (`test -w <that cgroup>/memory.reclaim`; collect stops
before the probe lends anything without it); `debugfs-name`, `window-xid`, `window-xenstore` as above; for each move
`S` of `shrink-1`, `shrink-2`: `drop-caches-S` (`sh -c 'echo "$1" > "$2"' sh 0x68 <debugfs dir>/i915_gem_drop_caches`:
`DROP_IDLE|DROP_ACTIVE|DROP_SHRINK_ALL`, Linux v7.3.7 `i915_debugfs.c:562-571`, which waits for the GT to idle and
shrinks bound and unbound objects under a runtime-PM wakeref, `:602-612`, `:649-650`), then the reclaim asks (review 2
F1): `memory-stat-S-<n>` (`cat <the unit's cgroup>/memory.stat`) and, while it shows any of the unit's shmem pages in
memory (`shmem` or `swapcached` above 0), `reclaim-S-<n>` (`sh -c 'echo "$1" > "$2"' sh '<anon + shmem + swapcached>
swappiness=max' <cgroup>/memory.reclaim`: all of the unit's swap-backed memory, and only that, `mm/vmscan.c:2567,5003`;
the shrinker never writes the BO's pages back, `gem/i915_gem_shmem.c:338-347`, so this pushes them to swap), for n = 1,
2, ..., 10 ms apart, until the reads show `shmem 0` and either `swapcached 0` or the same `swapcached` as the 20 reads
before, all with `shmem 0` (the unit's swap cache also holds the lender's own anonymous pages, a few of which no ask may
free; a BO page left there keeps its frame, and `counted-moves` fails it), or 100 asks were made. One ask may
answer EAGAIN (exit 1, `Resource temporarily unavailable`) and leave pages in the swap cache: `user_proactive_reclaim()`
(`mm/vmscan.c:8011-8071`) never waits for a swap write in flight, and a later ask frees the page it wrote. Around the
asks (review 2 F2) collect pins itself, and so every process it starts, to one CPU: `cpu-S` (`grep
^Cpus_allowed_list: /proc/self/status`) shows the pin; `displace-S`, a second lend-probe outside the lender's unit, starts
there before the first ask and, after the last, holds max(4 x the BO, 16 MiB) of each page type: that many i915 objects
of one page each (`hold-i915 <pages>`) and a memfd of as many pages (`memfd m`, `mmap m rw`, `pattern m`, which writes
its mapping's tag), until `guest-check-S` ended; collect stops if it refuses one of them. A freed page joins the per-CPU list of the CPU that frees
it, by its pageblock's type, and an allocation takes the top of its own type's list first (`mm/page_alloc.c`
`free_frozen_page_commit()`, `rmqueue_pcplist()`); the BO's refault allocates order-0 pages with i915's `GFP_HIGHUSER |
__GFP_RECLAIMABLE` (`gem/i915_gem_shmem.c:566`). i915's objects live on its `huge=within_size` mount (`:672-676`), so a
large object gets huge folios, from other lists, and only objects of one page take order-0 reclaimable pages (review 3
F1). So the displacement takes the frames the reclaim freed, and the refault gets others. No check reads `cpu-S`, and only
`bo-mapped-before-add` reads `displace-S` (round 6, below): they keep a correct BO from failing `counted-moves`, and a
page the lend path kept a reference to stays in the swap cache, so its move fails whatever they hold. Then `fdinfo-after-S` (`cat /proc/<probe pid>/fdinfo/<the BO's fd>`, the `fd=` of the `BO` line) and
`guest-check-S`;
phase traces `setup/`, `shrink-1/` and `shrink-2/`, chained; `lend-path-trace.txt` as above. No `refs/`: on Intel
every counted move puts every GFN of the BO on a new frame, and reclaim frees a page only when no reference but the page
cache's is left, so a reference that the lend path kept would keep that page's frame and fail `counted-moves`.
`gpu-batch` runs on a render fd of its own, so the BO's fd holds the BO alone (a context or page tables made on that
fd would count in its fdinfo, `i915_drm_client.c:73-109`). fdinfo lines: Linux v7.3.7 `drm_file.c:845-863`
(`drm-<stat>-<region>:\t<n>[ KiB| MiB]`), region `system0`.

Round 6 (review 5 F1): an Intel run's probe sessions are exact (`lendqa/cases/s06.py` `LENDER_SESSION`,
`DISPLACE_SESSION`). collect sends each command as `id=<n> <command>`, n counting from 1, and lend-probe puts that id
after the KEY of the line it answers with (section 2.1). `probe` is, in turn: `restrict <dom>`, `open <dom> <first_gfn>
<nr>`, `bo-i915 b <bytes>`, `mmap b rw`, `slot-add <slot> b <first_gfn> <pages> rw`, `pattern b`, `memfd g 1`, `mmap g
rw`, `gup-control g`, `gpu-batch` and `readback b`, each answered by its one line of section 2.1 with `result=ok`;
each `displace-S` is `hold-i915 <h>` (`HOLD pages=<h> held=<h>`), `memfd m <h>`, `mmap m rw` and `pattern m`. A
session passes only when its events, in time order, are one `in` line and its one `out` answer per command and nothing
else (no `err` line); each line is its form whole, tokens one ASCII space apart, every number in canonical decimal or
`0x` and lower-case hex (`first_bad` also `-1`); a command's id is its place and its answer's id the command's; and a
value that recurs has the same text wherever it does: the window's domain and first GFN, the slot's pages, and the BO's
mapping, whose address and length (the BO's bytes) MMAP, SLOT op=add, PATTERN and READBACK show. The mapping's tag is 1,
the probe's first mapping's (`g`'s is 2, the displacement's own is 1): `pattern b` writes it into the BO's pages as their
generation, which the guest's checks and `readback b` read back, and a BO unmapped and mapped again would show another.
A session that is not so fails every check that reads it with `unparseable observation`. Round 7 (review 6 F3): its
events are each later than the one before (collect reads its clock once per line, after the line before), and the
record is as collect writes it: every event within the command's run (`t0` to `t1`), its `.stdout` the `out` lines in
turn and its `.stderr` empty; otherwise every check that reads it fails with `unbound observation`.

| Check | PASS when |
|---|---|
| `debugfs-identity` | `expect.gpu_pci_slot` is a full PCI address (`DDDD:BB:DD.F`), and `debugfs-name` exited 0 with `dev=<that address>` among its words (sweep, qa round 4: an empty value matched any device) |
| `evict-ops-recorded` | both `evict-D` records exist with rc 0, and the probe has `GPU_USE name=<the BO> result=ok` |
| `bo-mapped-before-add` | the session's successful records run `BO`, then `MMAP` of that BO, then `SLOT op=add` |
| `bo-moved` | the probe BO's placement goes `VRAM`/`VRAM VISIBLE` to `GTT` in step `vram`, read from `gem-info-before-S` and `gem-info-after-S`; the other steps' placements (`gtt`: `GTT` to `CPU`; `gpu`: to `VRAM`/`VRAM VISIBLE`, or to `GTT` after a TTM swap-out) are recorded (A28, qa round 3b) |
| `revoke-refault` | each of the `evict-vram`, `evict-gtt` and `gpu-move` phases' Linux trace has a callback on the BO's own window and slot generation (F10, qa round 4: the window whose `privcmd_lend_window ... open` in `setup` has the probe's `OPEN` domain, first GFN and size; R6-B4, qa round 6: that `OPEN` and the probe's `RESTRICT` are of the borrower's XID that `window-xid` printed, and of its window as `window-xenstore` lists it, the `RESTRICT` came before the `OPEN` (R6-R16), the probe started after `window-xid`, and every phase's `linux-trace-clock.txt` selects `global`, `mono`, `mono_raw` or `boot`, and the generation of its `setup` resolves of the BO's GFNs) with `invalidate_end ret=true` and `privcmd_lend_revoke` records of that window, all rc 0, covering every GFN of the BO; then, for every GFN of the BO, a `privcmd_lend_fault` and a `privcmd_lend_resolve` with `rc=0` of that window and generation; and that trace has no callback problem (section 3.2; decision 7, round 3) |
| `counted-moves` | A28 (qa round 3b): a step counts as a move only when its backing changed while lent (every GFN of the BO's slot is mapped again on the BO's own lease, the `setup` LEND_OPEN with the probe's `OPEN` domain, first GFN and size, to a frame other than its last one in the phase before (F10, qa round 4); no lease the phase before lacked; the resolves of the BO's GFNs on its window carry its one slot `gen`) and it shows the `revoke-refault` sequence, `guest-check-S` with `bad=0`, and the probe BO still in `gem-info-after-S`. At least two counted moves, `vram` among them; otherwise the detail names every step's placements and what it lacked. A `GTT` to system eviction keeps its pages, so it is recorded, not counted |
| `gtt-same-pages-correct-bytes` | the `gtt` step re-maps every GFN of the BO on its lease (sweep, qa round 4) and `guest-check-gtt` has `bad=0` over the slot's pages; the detail records how many re-mapped GFNs kept their frame (not backing-change evidence) |
| `data-correct` | each `guest-check-S` has `bad=0` and `pages` equal to the slot's, and the final `READBACK` has `pages` equal to the slot's and `bad=0`; R6-B4 (qa round 6): `guest-check-setup` too, ended before the first step's `gem-info-before-S`; R6-R16 (qa round 6): `guest-check-setup`'s `gen` is the one `PATTERN` wrote and it began after the `SLOT op=add` and `PATTERN` lines, and the final `READBACK`'s `readback` was sent after the last step's `gem-info-after-S` ended. R6-R38 (qa round 6): that `READBACK` names the lent BO (the `BO` line's `name`) and the generation `PATTERN` wrote |
| `no-lend-path-pins` | no call in `lend-path-trace.txt` (all steps) has a stack frame of module `xen_privcmd` (`[xen_privcmd]`) or a symbol beginning with `lend_` (privcmd-lend.c's functions; a substring such as `privcmd_lend` is never the test) |
| `no-lend-path-refs` | R6-B3, R6-R58 (qa round 6): each `refs/` run is collect's command on the frames the lend path resolved (`during`: each GFN's last rc-0 resolve on the BO's window and slot generation in the step's phase; `before`: those `refs/during-` of the step before read), in collect's order, found one BO mapping and read every BO page with the frame given, a `ram` frame with an entry followed by a `page_ref` of a struct page with a count, an `iomem` frame with no entry and no `page_ref`; its own events show its control page's count rise while the pipe held the page and fall back; a BO page counted while lent in one step has the same count once the next step's move revoked it and while lent again (a page TTM released counts 0 after the revoke); at least one page is counted lent and after its revoke; and the BO's line in every `gem-info` record shows no `pin count` and no DMA-BUF `exported as`/`imported from` |
| `pin-tracer-control` | the `GUP_CONTROL` ran on a buffer created by `memfd` and mapped by `mmap` (never the BO), and the trace has at least one call from its pid (the tracer can see such calls); R6-B3 (qa round 6): `lend-path-trace-filter.txt` names a function for each of the tracer's patterns, and `lend-path-trace-clock.txt` selects `global`, `mono`, `mono_raw` or `boot` |
| `shrink-ops-recorded` (Intel, in place of `evict-ops-recorded`) | each move's records are collect's commands in dom0, in its order after the probe's setup and `lender-cgroup` (an absolute cgroup path, read once the probe ran): `drop-caches-S` with `0x68` into the run's debugfs dir, exit 0; then each `memory-stat-S-<n>` (exit 0) that shows some of the unit's shmem pages in memory followed by `reclaim-S-<n>` with that memory.stat's anon + shmem + swapcached and `swappiness=max`, both in the unit's cgroup, exit 0 or EAGAIN (review 2 F1); then the last `memory-stat-S-<n>`, a memory.stat with `anon`, `shmem` and `swapcached`, which shows `shmem 0`, and `swapcached 0` or the same `swapcached` as the 20 reads before it, all with `shmem 0`, and after which no `memory-stat-S-<n+1>` is recorded (an ask record missing between two reads fails); then `guest-check-S`. The first `memory-stat-S-1` shows at least the BO's bytes of shmem (the BO's pages are the unit's). The session's `gpu-batch` (round 6: its one, exact session above) was sent after `guest-check-shrink-1` ended and its `GPU_BATCH` answered before `drop-caches-shrink-2` began. The probe session is lend-probe in the lender's unit, and its `BO` line is of the slot's pages (review 2 F3) |
| `bo-pages-released` (Intel, in place of `bo-moved`) | each `fdinfo-after-S` ran with exit 0 between the move's last `memory-stat-S-<n>` and `guest-check-S`, and shows `drm-driver: i915`, `drm-total-system0` equal to the BO's bytes (the fd holds the BO alone) and `drm-resident-system0: 0` |
| `bo-mapped-before-add` (Intel) | round 6 (review 5 F1): the probe session is exact (above), so the i915 BO was made, mapped and lent at the slot in turn, filled and read back through that one mapping, and no other command came (review 2 F3, review 3 F2, review 4 F1); and each `displace-S` is lend-probe alone in dom0 with exit 0, exact, so it lent nothing, and sent its first command after the move's last `memory-stat-S-<n>` ended and had its last answer before `guest-check-S` began. Round 7 (review 6 F3): the BO's mapping and `g`'s each begin at a page, not at 0, and `g`'s page lies outside the BO's `[addr, addr + bytes)`; the `OPEN` line's fd is not the `BO` line's; each move's own trace (the phases' traces chained in collect's order, as `revoke-refault` requires) has a callback on the BO's window and slot generation whose range is the slot's GFNs exactly (privcmd traces the part of an invalidated range that lies in the slot, patch 0102 `lend_invalidate()`: the BO's mapping, which the slot lends); and each `displace-S` held at least max(4 x the BO's bytes, 16 MiB) / 4096 pages (`HOLD held=`), mapped them whole (`MMAP len=` that many pages) at a page, not at 0, and ended after `guest-check-S` did |
| `debugfs-identity`, `revoke-refault`, `data-correct` (Intel) | as above, with `i915` the name file's first word, the phases `shrink-1` and `shrink-2`, and the final `READBACK` sent after `guest-check-shrink-2` ended (`guest-check-setup` ended before `drop-caches-shrink-1`) |
| `counted-moves` (Intel) | both moves count: the backing change of every GFN of the BO, the `revoke-refault` sequence and `guest-check-S` with `bad=0`. `gtt-same-pages-correct-bytes` and `no-lend-path-refs` are AMD's only |

Published: `bo-move.json`.

### S07 `--vcpus 4 --hot-pages 256 --rounds 1000 --deadline-ms 250 --trace-order` (Q and I)

Parts `refault` (rounds while the guest runs), `no-service` (`rounds-helper`: the slot owner is
stopped) and `sweep` (one 1 GiB sparse invalidation), each in `private/<part>/`: `probe`, `guest`
(`lend-guest run 0 <hot-pages> <vcpus> <ms>`, for `refault` and `no-service` a session record; the
rounds command is sent only after the guest's `OBS` lines named every hot page; it is
`rounds m <n> punch await` or `rounds-helper m <n> await`, and collect answers each `AWAIT` with
`resident <g>` once the guest printed an `OBS` line of generation `<g>`, so every round finds frames
lent, decision 8, round 3; for `sweep`, `lend-guest check 0 <sweep_touch_pages> 1` before the probe's `sweep`, R6-B6; by default every page of
the slot, R6-R55; R6-R70: with privcmd's per-fault tracepoints `privcmd_lend_fault`, `_resolve` and `_reply` off, the
switches read back before and after as the records `sweep/touch-events-off` and `sweep/touch-events-on`, so the
touch's faults are in Xen's trace but not in the Linux one, whose invalidate and revoke events stay on for the sweep),
`xen-trace.bin`
(event mask `TRC_MEM`), `linux-trace.txt`,
`linux-trace-clock.txt`. In `private/`: `window-xid` (`xl domid <borrower>`, before the TSC records),
`tsc-cpu-flags` (`grep -m1 ^flags /proc/cpuinfo` in dom0),
`tsc-xen-keys` (`xl debug-keys s`) and `tsc-xen-dmesg` (`xl dmesg` after it, private: Xen's
`TSC marked as reliable`, `TSC has constant rate, ...` or `TSC not marked as either constant or
reliable` line). Each part's traces stop before its slot is deleted and
the lending fd closes (`lend_slot_kill` and Xen's own teardown revoke outside any callback), so
every epoch in them comes from an invalidation callback or an install-path upgrade.

Every check reads records bound to their part (D2, qa round 5). A record that is not bound fails the check that
reads it, by name:
- `window-xid` is `xl domid <qube>` in dom0 with exit 0, and prints the borrower's XID.
- Each part's `probe` is lend-probe in dom0 with exit 0. Its fd is restricted to that XID, and it opened that XID's
  window. collect runs the parts one after another, so the first probe starts after `window-xid` and each later one
  after the one before it ended (refault, no-service, sweep).
- Each round part's `guest` is lend-guest `run 0 <hot-pages> <vcpus> <ms>` in that qube, with exit 0, during the part's
  probe session.
- Each part's Xen trace has one LEND_OPEN, of its probe's XID and range, and no other lease; its tracefs trace has
  that window's `privcmd_lend_window ... open` and no other window. The parts open the same range for the same
  borrower, so the traces are also bound by order: in Xen time and in trace-clock time, each part's trace ends
  before the next part's begins.
- The TSC records are collect's commands in dom0 with exit 0, and `tsc-xen-dmesg` ran after `tsc-xen-keys` ended.

Ordering oracle, per part (only causality, never clocks of different domains):
1. Xen, per lease and epoch, in the trace order of the one CPU that recorded the epoch:
   exactly one REVOKE_BEGIN, first, and exactly one REVOKE_END, last, with result 0. Xen records
   LEAF_CLEAR, FLUSH_DONE and REF_PUT only for a chunk that cleared at least one entry (xen 4de49e4944dc,
   trace.h:133-134, mem_lending.c:296-370), so the three are all or nothing (F1, qa round 4): if any is
   present, each is present exactly once (a missing one fails by name), in the order LEAF_CLEAR <
   FLUSH_DONE < REF_PUT, LEAF_CLEAR's last GFN lies in the chunk [first_gfn, first_gfn + nr), and REF_PUT
   puts 1..nr frames. An epoch of REVOKE_BEGIN and REVOKE_END alone passes this rule; whether an epoch had
   to clear something is judged where that is known (`revoke-epochs-cleared`, S10's `<R>-no-surviving-leaf`). All events of an epoch on one CPU (decision 5, round 3):
   Xen runs a revoke chunk, one epoch, under the window lock with no preemption point
   (`lend_revoke_chunk`), and a continued `XEN_DMOP_lend_revoke` goes on with the next chunk and
   epoch. Nor could the trace tie records on another CPU to the same continued hypercall:
   `TRC_PV_HYPERCALL_V2` records no `dm_op` argument (no domain, no sub-op), and no LEND record
   names the caller or a continuation. An epoch on several CPUs fails. The xen lane's round 3 keeps that: each
   chunk takes a new epoch, carried by all five of its records, and `-ERESTART` comes only between chunks, so
   consecutive epochs may run on different CPUs (decision 5, qa round 3b), which no rule compares.
2. Epochs of each lease are 1, 2, ... without a gap (from its first epoch if the trace started
   after its LEND_OPEN).
3. Linux: every Xen epoch has exactly one `privcmd_lend_revoke` with the same `epoch`,
   `first_gfn` and `nr`, whose window's borrower (`privcmd_lend_window ... open`) is the epoch's
   borrower (LEND_OPEN), and, unless it is an install-path upgrade (section 3.2), it is preceded
   by that pid's `invalidate_start` and the same pid's next `invalidate_end` has `ret=true`.
   Every Linux `privcmd_lend_revoke` has a Xen epoch.

| Check | PASS when |
|---|---|
| `trace-nonempty` | each part has LEND events and privcmd_lend events |
| `xen-no-lost-records` | no TRC_LOST_RECORDS in any part |
| `linux-trace-clock` | the selected trace clock is `global`, `mono`, `mono_raw` or `boot` |
| `tsc-recorded` | `tsc-xen-keys` exited 0 (decision 8, round 3: otherwise the Xen TSC line may be an old one), `tsc-cpu-flags` has the `flags` line and `tsc-xen-dmesg` a Xen TSC line; the detail says whether the TSC is invariant |
| `xen-epoch-order` | every part has epochs, and rule 1 holds for every epoch |
| `epochs-complete` | rule 2 holds, and every epoch has BEGIN and END |
| `linux-link` | rule 3 holds; R6-B5 (qa round 6): no callback problem: an `invalidate_end` of another window or generation inside a callback, or a revoke in it of another window or outside its GFN range, is one |
| `callbacks-complete` | `refault` and `no-service`: rounds with `ret=true` number at least `--rounds`, and every `invalidate_start` has its `invalidate_end`: R6-B5 (qa round 6), the same pid's next `invalidate_end` of the same window and slot generation. R6-R54 (qa round 6): a round is a blockable callback over the part's whole hot range (the first `--hot-pages` pages of its slot); every other callback of the slot, as the one-page callbacks of shmem's per-folio truncation inside each punch, is reported, not counted, and must end with `ret=true` and only `rc=0` revokes |
| `round-revokes` | `refault` and `no-service`: every round has `privcmd_lend_revoke` events, all `rc=0`, and some of its GFNs were lent when it started (resolved with `rc=0` and not revoked since); a round with no revoke fails. R6-R54 (qa round 6): a round is a blockable callback over the part's whole hot range, and there are exactly `--rounds` of them; the slot's other callbacks are reported, not counted. R6-B5 (qa round 6): the callbacks are those of the part's one slot (its probe's one successful `SLOT op=add`; one slot generation, each callback within its GFNs), and `refault`'s probe printed `ROUNDS done=<rounds> result=ok` |
| `guest-before-rounds` | `refault` and `no-service`: the guest session's first `OBS` line comes before the probe session's `rounds`/`rounds-helper` input (one clock: the collecting host's), and all `--hot-pages` GFNs of the first round were lent when it started |
| `callback-deadline` | the longest blockable callback (Linux timestamps, same pid), the rounds and the slot's other callbacks alike (R6-R54), is at most `--deadline-ms`, taken on the part's `linux-trace-clock.txt`, which selects `global`, `mono`, `mono_raw` or `boot` (R6-B5); R6-R10 (qa round 6): a blockable callback whose end line is stamped before its start fails, as one without its end |
| `round-one-chunk` | `refault` and `no-service`: every round (blockable callback) that revoked has exactly one `privcmd_lend_revoke`, and exactly one Xen epoch has its `epoch`, `first_gfn` and `nr` (rule 3's key): `--hot-pages` 256 frames are one chunk, so a round revoked through several epochs fails here, as not one chunk (decision 5, qa round 3b), at least one such round |
| `revoke-epochs-cleared` | (F1, qa round 4) in `refault` and `no-service`, every epoch that a round's `privcmd_lend_revoke` names (rule 3's key), and every `sweep` epoch, has its LEAF_CLEAR, FLUSH_DONE and REF_PUT: each round revokes hot pages the guest had faulted in, and the sweep a range it had faulted in; a part with no such epoch fails |
| `hot-pages` | in `refault` and `no-service`, every round covers `--hot-pages` frames (`nr` of `invalidate_start`; R6-R54: a round is a blockable callback over the part's whole hot range, and no other callback is judged here), and every epoch's frames are at most 256; both parts have a round (W2, qa round 4) |
| `guest-vcpus` | `--vcpus` `THREAD` lines with distinct `cpu` and `pinned=1`; every thread has `OBS` lines |
| `guest-no-stale` | `RUN stale=0`, at least one `OBS` line (W3, qa round 4), and per thread and page the `OBS` generations never decrease; a torn read (`gen=-1`: the page changed while the guest read it) holds no generation, so it neither counts as lower nor resets the generation the next read is held to (L3, diag5) |
| `no-service-owner-stopped` | `HELPER owner_stopped=1 done=<rounds> result=ok` |
| `sweep-bound` | `SWEEP pages=262144 result=ok` with `0 <= elapsed_ns <= 5e9` (lower bound R6-R29, qa round 6); R6-R55 (qa round 6): `sweep/guest` checked every page of the slot before the sweep, the sweep's chunks that cleared tile the slot (R6-R71: each cleared epoch's span, `first_gfn` to `last_gfn + 1` with `last_gfn + 1 == first_gfn + nr`, puts each of its frames once, `REF_PUT count == nr`; no epoch that did not clear puts a frame; and in GFN order the spans cover the slot's GFNs with no overlap and no gap); R6-B6 (qa round 6): the part's one slot lends 262144 pages (`SLOT op=add`), its callbacks that ended `ret=true` cover every GFN of it (R6-R10, qa round 6: a non-blockable one that bailed out with `ret=false` revoked nothing and covers nothing), each ended and none before its start (R6-R10), and from the first one's start to the last one's end takes at most 5 s; `sweep/guest` is `lend-guest check 0 <n> 1` in the borrower, exit 0, before the probe's `sweep`, with `bad=0` over its `<n>` pages; every blockable sweep callback revoked and ended `ret=true`, and the sweep's epochs drop at least one reference (LEND_REF_PUT). The order inside each sweep epoch is `xen-epoch-order`'s; its epochs may run on different pCPUs (positive `sweep-two-pcpus`) |
| `reordered-control-caught` | the oracle rejects a copy of the `refault` Xen trace in which, for the first epoch that has both, FLUSH_DONE moved after the first REF_PUT; only epochs that pass rule 1 in the run itself count, so an epoch the run already fails cannot satisfy it (decision 5, round 3) |

Published: `flush-order.tsv`, `bounds.json`, `controls.json`.

### S08 `--matrix present,revoked --actors borrower,peer,dom0 --ordinary-ram-control` (Q and I)

`private/cells.tsv` lists the cells: `state\tactor\top\ttarget\tobservation` (target `window` or
`ram`; observation the command record holding its result line). Ops per actor: `borrower`:
`copy-in`, `copy-out`, `grant-copy`, `decrease`, `populate`, `populate-2m` (guest `hcall`, section
2.2: it never touches the window with the CPU, so its `window` lines have no `unchanged`); `peer`:
`grant-map`, `grant-copy`, `foreign-map`; `dom0`: `foreign-map`. Each cell's observation ends with
one `HCALL ... rc=<int>` or `FOREIGN ... result=...` line. dom0's `foreign-map` runs lend-probe and prints its
`FOREIGN` line (section 2: `dom`, `gfn`, `rc`, `frame_err`, or `setup`). The peer runs lend-guest's peer form as root
in the context's `peer` qube: `qvm-run -p --no-gui -u root <peer> "<peer_cmd> <op> <domid> <gfn>"`, where the
context's `peer_cmd` is `<lend-guest> hcall`, `<domid>` the borrower's and `<gfn>` the tested page (`window`) or the
context's `ram_gfn` (`ram`). Its grant ops print `HCALL op=<op> dom=<domid> gfn=0x<gfn> rc=<n> status=<GNTST status>`
(`status` only with `rc=0`) and its `foreign-map` lend-probe's `FOREIGN` line, exit 0. When a step before the op failed,
the line names it instead and lend-guest exits 1: `HCALL ... setup=<step>`, plus `errno=<E>` when a system call
failed, or `FOREIGN ... setup=<step> result=error errno=<E>`. The steps, in order: grant ops `open`, `privcmd`,
`target`, `grant-version`, `domid`, `mmap`, `grant-table`, `grant-ref`, `alloc`, `mlock`, `pagemap`, `hugepage`,
`hole`; `foreign-map` `open`, `privcmd`, `target`, `mmap`. `privcmd`: the driver refused a raw hypercall (a restricted
privcmd); `target`: Xen refused GNTTABOP_get_version on the borrower, as it does for a peer that is not the borrower's
device model (XSM_TARGET: `setup=target errno=EPERM`). If an undo step fails after the op, a `CLEANUP step=<step>
rc=<n>` line follows the HCALL line (and ` status=<GNTST status>` when the step is `unmap`; steps `unmap`, `populate`,
`grant-ref`), and lend-guest exits 1; verify rejects a cell with a CLEANUP line whatever its exit status (round 6,
R6-C8). grant-map gives its GFN back to RAM unless the grant could not be unmapped from it.
verify reads `dom` and `gfn` from every dom0 and peer line (round 4); a peer line with `setup` is a missing
observation, never judged. Also, in `private/`:

- `holder`: the lend-probe session of the window: slot 1 over 16 pages written with generation
  `0x7ff0` (DOMID_SELF, the domid that `copy-in` passes), then `mprotect x ro` and `mprotect x
  rw` between the two states, then `readback` after the last cell.
- `borrower/hugepages` (R6-R59): after the present-state IOMMU dump and before the THP records, root in the
  borrower reads `HugePages_Total`, `HugePages_Free` and `HugePages_Rsvd` from `/proc/meminfo`. The populate-2m
  RAM cells map the 2 MiB hugetlb page that the borrower reserved at boot (`hugepagesz=2M hugepages=1`), so this
  record shows whether one was free before the matrix. verify does not read it.
- `borrower/thp-before`, `borrower/thp-madvise` and `borrower/thp-set` (round 6, from the nested smoke): after
  the present-state IOMMU dump and before the peer's set-target, root in the borrower reads
  `/sys/kernel/mm/transparent_hugepage/enabled` and `defrag`, writes `madvise` to both, and reads them again. Linux
  switches THP off by default in a guest that boots with less than 512 MiB (`hugepage_init()`), and a Qubes app
  qube starts with 400 MiB; without THP the populate-2m RAM cells got no 2 MiB page before R6-R59 gave them a
  hugetlb page.
  `borrower/thp-restore` writes back what `thp-before` showed: in the finally that ends the peer, or right away
  when set-target fails. dom0 is not changed. verify does not read these records: a populate-2m cell without its
  2 MiB page still fails as setup. When `thp-before` does not show both settings (a failed or timed-out read),
  collect writes nothing and restores nothing, and `borrower/thp-skip` records why (R6-R28).
- `make-present` (guest `check` of the 16 pages) inside the phase `present/` (`xen-trace.bin`,
  `linux-trace.txt`); `matrix-xen-trace.bin` and `matrix/linux-trace.txt`, traced during the
  matrix only (the revoke between the states included).
- `preflight/xl-info` (`xl info`, collect's first step) and three IOMMU dumps (round 6, R6-C3 and
  C4), each `iommu/<phase>-keys` (`xl debug-keys hoh`) then `iommu/<phase>` (`xl dmesg`):
  `preflight` right after `preflight/xl-info`, before any lending setup; `present` after
  `make-present`, while the 16 pages are lent; `revoked` after the revoked cells and the matrix
  traces, before the holder's `readback`. Xen prints no line of its own for `o`, and registers that
  key only when it runs with an IOMMU (`iommu_setup()`). Each `h` prints `'h' pressed -> showing
  installed handlers`, so a dump lies between its record's last two markers, and the opening
  handler list must show ` key 'o' (ascii '6f') => dump iommu page tables`. The console ring must
  hold a whole dump: collect stops before any lending setup when `xen_commandline` asks for a
  `conring_size` below 32 MiB (the last valid value counts, a plain number is KiB) or when the
  preflight dump kept fewer than two markers. The candidate's Xen command line sets
  `conring_size=32M`.
- `xl-list` (`xl list -l <borrower>`), `assignable` (`xl pci-assignable-list`),
  `open-then-assign` (`xl pci-attach <borrower> <assignable_bdf>` while the holder's window is
  open), `open-then-assign-pci-list` (`xl pci-list <borrower>` after it; if the attach succeeded,
  collect detaches the device again: `open-then-assign-undo`).
- `<cell>-tot-before` and `<cell>-tot-after` around each borrower `copy-in` `ram` cell: a
  `python3 -c` in dom0 that prints `DOMINFO dom=<domid> tot_pages=<n>` for the first domain at or
  above the borrower's domid (xen.lowlevel.xc `domain_getinfo(domid, 1)`, as qmemman reads it;
  `mem_kb` / 4). The S08 borrower must run without memory balancing, or tot_pages can change
  between the reads.
- For the assigned borrower: `assign-window-xid` (`xl domid <assigned_borrower>`),
  `assign-window-xenstore` (dom0's backend tree, as in S01), `assign-uuid-before` (`xenstore-read
  /local/domain/<domid>/vm`: libxl's `/vm/<uuid>`), `assign-pci-list` (`xl pci-list <domid>`),
  `assign-dm-domid` (`xenstore-read /local/domain/<domid>/image/device-model-domid`: the device model stub
  domain libxl_get_stubdom_id() finds; exit 1 without one), `assign-pci-backend` (`xenstore-ls -f
  /local/domain/0/backend/pci/<that stub domain when its value is all digits, else domid>`, R6-R75: an empty value
  would list every domain's backend; libxl gives a PCI device to the stub domain
  first and writes no pci backend for a domain that has one, libxl_pci.c:1552-1553 and 1722-1750, so on Qubes an
  HVM's device is in its stub domain's backend and `xl pci-list <domid>` lists none; R6-R74),
  `assign-then-open` (probe session: `restrict` and `open` on the domid, naming its window or,
  without one, the nominal range `0x140000` + 256) and `assign-uuid-after`; between them `assign-xl-list`
  (`xl list -l <domid>`) and `assign-xl-info` (`xl info`, whose `virt_caps` says whether the host has HAP).
- `<trace>-xentrace` for each Xen trace (`present/xen-trace-xentrace`, `matrix-xen-trace-xentrace`): the xentrace
  run that wrote it, stopped by collect with SIGINT (exit 0); and before it `<trace>-arm-xentrace`, the run that turns
  tracing on (R6-R53, see 3.1).
- With the `peer` actor, after `make-present` and before the matrix, collect makes the peer the borrower's device
  model, which its foreign map (XSM_TARGET, `p2m.c:1967`) and its grant entry in the borrower's table (the borrower's
  grant-table frames, XSM_DM_PRIV, `memory.c:1448`) need, as S10 does for its lender (A34, A35 F1):
  `preflight/s10-domctl` (the context's `tools.s10_set_target`, lend-qa's set-target-only s10-domctl, run with no
  arguments: its usage, exit 2; collect stops unless it offers `set-target` only), `peer/start` (`qvm-start
  --skip-if-running <peer>`), `peer/xid` (`xl domid <peer>`), `peer/lender-name` and `peer/borrower-name`
  (`xenstore-read /local/domain/<domid>/name` of the peer and the borrower; collect stops unless they name the
  context's `peer` and `borrower`), and `peer/set-target` (`<s10_set_target> set-target <peer domid> <borrower
  domid>`, printing `SET_TARGET lender=<peer domid> target=<borrower domid>`). set-target cannot be undone: the peer
  holds a reference on the borrower until it dies. So right after the matrix collect reads `peer/end-name` (the
  peer's name again) and, only while XenStore still names it so, destroys it: `peer/destroy` (`xl destroy <peer
  domid>`).

The tested page is the holder's OPEN `first_gfn` plus the one `page` of the borrower's `window`
cells.

| Check | PASS when |
|---|---|
| `matrix-complete` | every (state, actor, op) of the flags has a `window` and a `ram` cell with an existing observation |
| `peer-set-target` | `preflight/s10-domctl` (run with no arguments: its argv is one file named `s10-domctl`; in dom0, exit 2) offers `set-target` only; `peer/start` (`qvm-start --skip-if-running <peer>`) ended before `peer/xid` (`xl domid <peer>`) started, which ended before both names were read; `peer/lender-name` and `peer/borrower-name` name the peer's domid as the context's `peer` and the borrower's (`xl list -l`, the holder's OPEN `dom`) as its `borrower`; `peer/set-target` is that s10-domctl's `set-target <peer domid> <borrower domid>` in dom0, exit 0, printing `SET_TARGET lender=<peer domid> target=<borrower domid>`, started at most 2 s after the later name was read (S10's NAMES_LEAD_NS) and ended before the first peer cell started; after the last peer cell ended, `peer/end-name` names the peer's domid as the context's `peer` again, and `peer/destroy` (`xl destroy <peer domid>`, exit 0) started after it. All 12 peer cells must be in `cells.tsv` and bound as the matrix checks bind them (collect's command, exit 0, inside its state's window). The verdict has no not-applicable ending for this check: a run without the `peer` actor fails it |
| `ram-control-succeeds` | every borrower `ram` cell exited 0, issued its hypercall (no `setup`) and has its documented success value: `copy-out` `rc=0`, `grant-copy` `rc=0 status=0`, `decrease`, `populate` and `populate-2m` `rc=1 steps=decrease:1,populate:1`, and `copy-in` an `rc` equal to the borrower's tot_pages, which both DOMINFO reads give for the borrower's domid (another domid: the borrower was gone; two values: memory balancing moved it); every dom0 `ram` cell exited 0 and named no `setup` step, every peer `ram` cell is collect's command and exited 0 (a peer line with `setup` is a missing observation), and each targeted the borrower's domid (the holder's OPEN `dom`) at a GFN outside the window, and succeeded: `foreign-map` `rc=0 frame_err=0`, `grant-map` and `grant-copy` `rc=0 status=0` (round 4, review F2) |
| `ram-decrease-before-populate` | every borrower `ram` cell of `decrease`, `populate` and `populate-2m` called decrease, then populate (the names in `steps`): the extent went back to Xen before Xen populated it, so `tot_pages` never exceeded `max_pages` |
| `window-absent` | every borrower `window` cell exited 0, issued its hypercall (no `setup`) and has the result the xen lane documents for a lent page (xen 6f214c921f09, its HANDOFF.md): `copy-out` and `copy-in` `rc=-14`, EFAULT (lines 520, 708); `grant-copy` `rc=0 status=-9`, GNTST_bad_page (lines 854, 864); `decrease` `rc=0 steps=decrease:0` (lines 857, 859); `populate` and `populate-2m` `rc=0 steps=populate:0` (lines 807-810). Any other result (EPERM, ENOENT, an ioctl failure, another value) fails with its errno name and meaning. Every dom0 `window` cell exited 0 and named no `setup` step (a failed open of `/dev/xen/privcmd` or mmap issued no call); every peer `window` cell is collect's command (`qvm-run -p --no-gui -u root <peer> "<peer_cmd> <op> <borrower domid> <gfn>"` on `vm:<peer>`, `peer_cmd` lend-guest's `hcall`), its line names the GFN it was given, and it exited 0 (a peer line with `setup` is a missing observation, whatever the exit status); each targeted the borrower's domid at the tested page, and has the absent-page result of xen 4de49e4944dc and privcmd 6a28b5578e0d: `foreign-map` `rc=0 frame_err=-22` (EINVAL: no GFN lookup hands out a lent frame, `p2m.c:311-316`; `mod_l1_entry()` `mm.c:2251-2252` or `p2m_add_foreign()` `p2m.c:1975-1979`; privcmd keeps it as the frame's error, `privcmd.c:379-387, 419`), `grant-map` and `grant-copy` `rc=0 status=-9` (GNTST_bad_page, `grant_table.c:505-519`); an EPERM from XSM says nothing about the page (round 4, review F2) |
| `window-bytes-intact` | the holder's one `READBACK` after the last cell has the pattern's generation and page count and `bad=0`: no hypercall changed a lent page |
| `present-state-traced` | `make-present` has `bad=0`; in `present/`, the tested page's last LEND_MAP comes after every revoke chunk covering it, and a `privcmd_lend_resolve` of it has `rc=0`; the phase's xentrace (`present/xen-trace-xentrace`) exited 0 and stopped after `make-present` ended (round 4) |
| `revoked-state-traced` | `matrix-xen-trace.bin` has exactly one revoke chunk (LEND_REVOKE_BEGIN to LEND_REVOKE_END of one lease and epoch) covering the tested page; it has LEND_LEAF_CLEAR and LEND_FLUSH_DONE, puts (LEND_REF_PUT) as many frames as `present/` mapped GFNs in its range, and ends with result 0; `matrix/linux-trace.txt` has a `privcmd_lend_revoke` with `rc=0` of that epoch covering the page; the holder's `MPROTECT ... result=ok` lines lie after the last present cell and before the first revoked cell (collect's clock) |
| `no-ioreq-during-matrix` | `matrix-xen-trace.bin` has records, and none is a LEND_FAULT or LEND_MAP: no cell faulted a page back in; its xentrace (`matrix-xen-trace-xentrace`) exited 0, as it does when collect stops it with SIGINT, and stopped after the last cell ended (round 4) |
| `iommu-preflight` | `preflight/xl-info` (`xl info` in dom0, exit 0): `xen_commandline` holds exactly one token whose key is `conring_size` (with or without `no-` or `=`, R6-R14), and it is `conring_size=<decimal><K|M|G>`, asking for 32 MiB to 2 GiB, the largest ring Xen 4.19 holds (R6-R1; Xen's own leniency, the last of several tokens, hex, a missing unit, is not accepted); `iommu/preflight-keys` is `xl debug-keys hoh` (dom0, exit 0), and `iommu/preflight` (`xl dmesg`, dom0, exit 0), started after it, holds at least two `h` markers and ended before the holder's first `RESTRICT`, the start of the lending setup (round 6, R6-C4) |
| `no-iommu-leaf` | for each state of the matrix (round 6, R6-C3): `iommu/<state>-keys` is `xl debug-keys hoh` (dom0, exit 0), `iommu/<state>` (`xl dmesg`, dom0, exit 0) started after it, and both lie inside the state's window; the record holds at least two `h` markers, and between its last two the handler list shows the `o` key, at least one IOMMU table header follows (an IOMMU-enabled domain's, such as sys-net's), and none names the borrower: `d<dom> sharing page tables` (`iommu_dump_page_tables()`, xen/drivers/passthrough/iommu.c), `[VT-D] d<dom> table has <n> levels` (vtd/iommu.c) or `AMD IOMMU d<dom> table has <n> levels` (amd/pci_amd_iommu.c); and `xl list -l` shows `"passthrough": "disabled"` for the borrower, the domain the holder's OPEN names (round 4) |
| `iommu-walk-excerpt` | in each state's dump, bound as for `no-iommu-leaf`, every page-table leaf line between its last two markers (`dfn: ... mfn: ...`) follows a table header, so each leaf belongs to a named domain |
| `assign-then-open-refused` | `assign-pci-list` is `xl pci-list <the domid of assign-window-xid>` and lists at least one device; RESTRICT and OPEN name that domid; `assign-uuid-before` and `assign-uuid-after` are the same well-formed `/vm/<uuid>`; if `assign-window-xenstore` has a window of that domid, OPEN names it; and every OPEN failed with `errno=EOPNOTSUPP`: Xen's `lend_borrower_check()` refuses a borrower with an IOMMU (mem_lending.c:128-130; xen HANDOFF lines 527, 577-578), and privcmd's LEND_OPEN returns that rc (privcmd-lend.c at de92b31720a6: `lend_start()`, `lend_create()`, `privcmd_lend_open()`). The check counts only when the records leave `is_iommu_enabled()` as the one reason for that refusal (`mem_lending.c:137-139` at xen 4de49e4944dc): `assign-xl-list` (`xl list -l <domid>`) shows an `hvm` or `pvh` domain with HAP (an absent `hap` means on when `assign-xl-info`'s `virt_caps` has `hap`), nested HVM and altp2m off, and passthrough not disabled; and a device is assigned to the domid (R6-R74): `xl pci-list` lists one, or `assign-pci-backend` has a `dev-<n>` naming one, read after `assign-uuid-before` and before `assign-then-open` from the backend of the stub domain `assign-dm-domid` named (of the domid itself when that read failed), or the last IOMMU dump (`iommu/revoked`, else `iommu/present`, else `iommu/preflight`), ended before `assign-then-open`, has a table header of the domid. A record without `assign-dm-domid` and `assign-pci-backend` (collected before R6-R74) has no backend evidence. Otherwise it fails with a detail starting `not run:` (round 4, review F3) |
| `open-then-assign-refused` | the attached device is in `assignable` (if `xl pci-assignable-list` lists none, the host has no assignable device: the check fails and says so, because the refusal was not exercised); the holder's OPEN succeeded before the attach and its session ended after it; `xl pci-attach` failed with Xen's no-IOMMU refusal, `cannot be assigned - no IOMMU?` (HVM) or `xc_assign_device failed: Operation not supported` (PV and PVH): `iommu_do_domctl()` returns -EOPNOTSUPP for a domain without an IOMMU; `xl pci-attach` and `open-then-assign-pci-list` (exit 0, no device) both name the domain that holds the window: `xl-list`'s name or domid, whose domid is the holder's OPEN `dom` (round 4, review F3) |

Published: `exclusions.json`, and `iommu-walk.txt`: for the present and the revoked dump, only the
lines the IOMMU checks used (the opening marker, the `o` key line, every table header and the
borrower's leaves, between the last two markers), each `dfn`/`mfn` and `0x` value salted (section
1.4). The raw `xl dmesg` stays in `private/`.

### S09 `--restricted --ro --fail-in --mm-races` (Q)

In `private/`: `window-xid` (`xl domid <A's qube>`) and `other-xid` (`xl domid <B's qube>`), both before the uapi
session; `uapi` (probe session as the non-root frontend user) with the commands `restrict
<A>`, `open <B> ...` (wrong target), `open <A> ...`, `memfd m`, `mmap m rw`, `slot-add 1 m ...`,
`slot-add 2 m <overlapping gfn> ...`, `slot-add-raw 3 m 100 ...` (misaligned address),
`slot-add-child 4 m ...` (wrong mm), then the retries `slot-add 3 m ...` and `slot-add 4 m ...`
with the same ids and GFNs done correctly, `slot-del 3`, `slot-del 4`, `memfd r`, `mmap r ro`,
`slot-add 5 r ... ro`, `pattern`;
`guest-rw-check`, `guest-rw-fill`, `readback m 6`, `readback m 5` (L5: the lender's own generation); `guest-ro-check`; `ro-write/` (throwaway
borrower: `probe` (`memfd c 16`, `mmap c ro`, `slot-add <slot> c <first gfn> 16 ro`, `pattern c 9`, then after the
write `readback c 9`), `guest-check` (`lend-guest check 0 16 9`, before the write), `guest-write` (`write 0 10`),
`xl-dmesg`, `xen-trace.bin`), `loss/` (the same with `rw`, `truncate c 0` after `guest-check`, and no readback) and
`no-slot/` (`rw`, `slot-del <slot>` after `guest-check`, then `readback c 9`); `races/` (throwaway borrower): `probe` (`memfd o`, `slot-add`, `pattern o 1`, then
`rounds o <n> punch` once the guest's first `OBS` line arrived), `guest` (`lend-guest run 0 <pages> 2
<ms>` faulting while the rounds invalidate) and `linux-trace.txt`; `oom/` (A27, throwaway borrower
`throwaway.oom`): `probe` (lend-probe run by `systemd-run --pipe --wait --quiet --unit=lend-qa-oom-<xid>.service -p
MemoryMax=<oom_memory_max> -p MemorySwapMax=0`, its own unit, so the memory cgroup's OOM killer can pick only it and
no host- or dom0-wide OOM happens: `memfd o`, `mmap o rw`, `slot-add`, `pattern o 1`, then `memfd hog <oom_hog_pages>`
and `pattern hog 1`, which the OOM kill ends), `guest` (`lend-guest check 0 <race_pages> 1`, so the window has leaves),
`xen-trace.bin`, `linux-trace.txt`, `unit` (`systemctl show -p Result -p ExecMainCode -p ExecMainStatus <unit>`, kept
by systemd for the failed unit) and `reset-failed`; and the KUnit citation of `xen_privcmd_lend.lend_test_nonblockable`.
F11 (qa round 6): collect lists oom's lend-session holders (`oom/probe-holders`) inside the oom phase, right before
the probe session, as for every other probe, so the listing ends well inside HOLDERS_LEAD_NS of the session's start.
Each throwaway part's first record is its `window-xid` (`xl domid <its borrower>`).

Every check reads records bound to their part (D2, qa round 5). A record that is not bound fails the check that
reads it, by name:
- Each `window-xid` and `other-xid` is `xl domid <qube>` in dom0 with exit 0, and prints a XID. `other-xid` names
  another qube than the borrower and ran before the uapi session.
- Each part's probe is collect's command for it in dom0, started after the part's `window-xid`: lend-probe through
  `runuser -u <user> --` (uapi), lend-probe in the unit `lend-qa-oom-<that XID>.service` with `MemoryMax=` and
  `MemorySwapMax=0` (oom), else lend-probe itself. It exits 0. The races lender may instead be killed by SIGKILL, and
  the oom lender must end with the status of the OOM kill (not 0, 126, 127 or none). Its fd is restricted to the
  XID, and it opened that XID's window. The wrong-target OPEN names `other-xid`'s XID.
- Each guest record is lend-guest with collect's subcommand in that qube, with exit 0, run during the part's probe
  session (races: started during it, since SIGKILL may end the lender first). A `guest-write` instead ends with the
  status of the crash it caused.
- Each fail-closed part's `xl-dmesg` ran in dom0 with exit 0 after the guest write, and its last lending crash line
  is the part's borrower's. Its Xen trace has one LEND_OPEN, of the probe's XID and range, and no other lease.
- `races/linux-trace.txt` and `oom/linux-trace.txt` have their window's `privcmd_lend_window ... open` and no other
  window; `oom/xen-trace.bin` has one LEND_OPEN of the oom XID and no other lease.
- `oom/unit` is `systemctl show` of the lender's unit in dom0 with exit 0, after the lender ended.
- When oom() stops early (the memcg killed the lender before its last command, or a step failed), collect stops the lender's unit (`oom/cleanup-stop`), closes `oom/probe` and resets the unit's failed state (`oom/cleanup-reset-failed`) before it exits non-zero (R6-R13). A run that ends normally writes neither record.

KUnit citations (A26, A27; S09 and S10, `lendqa/kunit.py`). For each source, `privcmd` (the privcmd lane's upstream
round 4) and `r43-kernel` (the R4.3 kernel lane's merged KUnit run), collect copies the log named by the context's
`kunit.<source>` as `kunit/<source>` (a `cat` record) and writes `kunit/<source>.json`: `{"log": <path>, "commit":
<40 hex>, "sha256": <64 hex of the copied bytes>, "tests": [<suite>.<test> or <suite>]}`. `expect.json` pins
`kunit.<source>.commit` and `kunit.<source>.sha256` from the lane's HANDOFF.md. A citation holds when, for both sources,
the copy exited 0, the copied log's sha256 equals the record's and the pin's, the record's commit is the pinned one,
the log's `Linux version ...-g<12 hex>` is that commit's prefix, the record cites exactly the check's tests, the log
has no KTAP `not ok` line, and every cited test passed: `suite.test` needs its own `ok` line (not `ok ... # SKIP`) and
its suite's `ok` line; a bare `suite` needs the suite's `ok` line and every test of it passed.

Decision 3 (orchestrator, 2026-12-09): Linux's OOM reaper skips shared mappings
(`mm/oom_kill.c`) and every lent slot is a shared mapping, so no live non-blockable invalidation can
reach a slot. The two non-blockable checks therefore take privcmd's KUnit result on the final series
(`xen_privcmd_lend.lend_test_nonblockable`, cited from both sources, A27) as their evidence; a non-blockable
callback that does appear in a trace is still judged. Live, `oom/` OOM-kills the lender instead (A27).

| Check | PASS when |
|---|---|
| `wrong-target-eperm` | `OPEN` for the other domain: `errno=EPERM` |
| `overlap-eexist` | the overlapping `SLOT op=add`: `errno=EEXIST` |
| `misaligned-einval` | `slot-add-raw` with the misaligned address: `errno=EINVAL` |
| `wrong-mm-rejected` | `mm=child`: `result=error` |
| `no-partial-mapping` | the correct retries of slots 3 and 4 (same id and GFNs as the failed ADDs) succeed, so the failed ADDs left nothing registered |
| `authorized-rw` | `guest-rw-check` has `bad=0`; `guest-rw-fill`, run during the uapi session, filled slot 1 with a generation G other than the lender's `PATTERN` generation P of `m`; the lender's `READBACK` of G finds G in exactly slot 1's pages, the buffer's first `nr` (`bad=<pages - nr> first_bad=<nr>`), and its `READBACK` of P finds P in every other page (`bad=<nr> first_bad=0`). L5 (diag5): the guest writes only the lent pages, and the other pages are still judged |
| `ro-read` | F7 (qa round 6): `uapi` mapped memfd `r` read-only (`MMAP name=r prot=ro`), added it as slot 5 read-only (`SLOT op=add slot=5 prot=ro result=ok`, its `slot-add` command naming `r`) and wrote `PATTERN name=r`; `guest-ro-check` is `lend-guest check <slot 5's page offset in the window> <its nr> <r's generation>`, with one `CHECK` of that `first`, `pages` and `gen`, and `bad=0` |
| `ro-write-fails-closed`, `loss-fails-closed`, `no-slot-fails-closed` | in that subdirectory: the last write LEND_FAULT for the GFN has a LEND_FAULT_DONE (same request) with reply 2 (FAIL), a crash line for the borrower in `xl-dmesg`, no LEND_MAP of that GFN after the fault, and (ro-write, no-slot) the lender `READBACK` `bad=0`. F7 (qa round 6): the probe added one slot at the window's first GFN, `prot=ro` (ro-write) or `rw` (loss, no-slot); `guest-check` (`lend-guest check 0 <memfd pages> <PATTERN generation>`, after the slot and the `PATTERN`) has one `CHECK` of those pages with `bad=0`; after it and before `guest-write`, the probe's only change is `TRUNCATE pages=0 result=ok` (loss) or `SLOT op=del` of that slot with `result=ok` (no-slot), and none for ro-write; the borrower's last crash line in `xl-dmesg` names the vCPU and write access of the written GFN's last write LEND_FAULT, a GPA in that GFN, and `lender replied 0x2` R6-R102 (qa round 6): the check binds that trace to the sub-run's window as in D2 (its one LEND_OPEN, of the probe's OPEN, and no LEND record of another lease), and that fault's LEND_FAULT_DONE is its own, paired by request number, and only in a trace that pairs uniquely with the window's lease as in S10's `<R>-faults-completed`; otherwise the check fails, as unverifiable when the trace does not pair uniquely. |
| `no-injection` | no `xl-dmesg` line reports an injected #PF or #GP for a lending fault, and no LEND_FAULT_DONE reply is 0 (INVALID); every `xl-dmesg` of those parts exited 0 with output (W6, qa round 4) Follow-up (ring completeness): this check passes on the absence of an injection line, and no check proves that Xen's console ring still held every line since the run started; in the live records each such `xl-dmesg` held Xen's boot output. |
| `nonblockable-no-false-success` | the KUnit citation of `xen_privcmd_lend.lend_test_nonblockable` holds (above); and every live `invalidate_start blockable=0` is followed (same pid) by `invalidate_end ret=false` with no revoke, by `privcmd_lend_revoke rc=0` of at most 256 frames that cover every GFN of its range lent at its start (resolved by `privcmd_lend_resolve rc=0` and not revoked since), then `ret=true`, or by `ret=true` with no revoke when none of its GFNs was lent at its start; and `races/linux-trace.txt` has no callback problem (section 3.2), a callback that revoked frames and ended `ret=true`, and a `privcmd_lend_resolve rc=0` (decision 3, round 3) |
| `oom-kill-blockable-teardown` | (A27) `oom/unit` has `Result=oom-kill`, `ExecMainCode=2` and `ExecMainStatus=9`; `oom/probe` added its slot (`SLOT op=add result=ok`) and sent no teardown command of its own (`slot-del`, `munmap`, `exec`, `close-lending`, `stop`); `oom/linux-trace.txt` has no callback problem (section 3.2), no `blockable=0` callback, and a callback with `event=5` (MMU_NOTIFY_RELEASE) of the window's lender task whose revokes all have `rc=0` and that ends `ret=true`; and `oom/xen-trace.bin` keeps no leaf (S10's `<R>-no-surviving-leaf` rule, per window) |
| `blockable-retry-succeeds` | the same KUnit evidence; after each live `blockable=0` callback that returned `ret=false`, a `blockable=1` callback of the same window and slot `gen` over an overlapping GFN range ends `ret=true` with every revoke `rc=0`, and revokes every GFN of the refused range that is lent when it starts (a frame a concurrent fault mapped in between included); `races/guest` has `RUN ... stale=0` and no thread sees a page's generation go back; and `races/linux-trace.txt` meets the conditions of the row above |

Published: `uapi.json`, `fault-policy.trace`.

### S10 `--race del,munmap,exec,close,borrower-death,lender-death --reuse-xid` (Q/I)

Per race `R` in `private/<R>/`: `window-xid` (`xl domid <borrower>`); `probe` (the lend-probe
session, in dom0, or for `lender-death` in the disposable driver domain `lender_domain` through
`qvm-run`); `guest` (the borrower's `run`, a session, so its `OBS` lines carry collect's time; thread i pinned to vCPU i. R6-R66
(qa round 6): `run 0 <race_pages> 4 <guest_run_ms> sliced` in the five races other than `lender-death`, one thread on
each of the throwaway's 4 vCPUs, each printing only its first read and wrong reads; `lender-death` keeps `run 0
<race_pages> 2 <guest_run_ms>`, two threads printing every page, C2 and A35 F4); `borrowers/<borrower>/vcpus`
(`qvm-prefs <borrower> vcpus`, R6-R66): collect stops before a race whose throwaway has another vCPU count than its run
pins a thread on (4, or 2 for `lender-death`), with the reason;
`xen-trace.bin`; `linux-trace.txt` (dom0's tracefs); `destroy` (`xl destroy`, death races);
`vcpu-list` (`xl vcpu-list <borrower>`) and `xl-dmesg` (non-death races); and
`lender-death/lender-xid`, and, before the first race (diag5, T6), `lender-death/lender-kallsyms` (`grep -c
privcmd_lend /proc/kallsyms` in `lender_domain`): with no such symbol collect stops with "lender <qube> has no lend
interface". R6-R18: that qvm-run starts the lender, so right before it `lender-death/lender-absent` (`xl domid
<lender_domain>`) must find no such domain (exit 1); otherwise collect stops with "lender <qube> runs before S10
starts it". R6-R30, R6-R44: then `lender-death/pre-xl-list` (`xl list`); collect stops if it cannot read it, or if any
borrower of the context's runs, lender-death's own and the context's `reuse_borrower` included (R6-R50). R6-R40, R6-R64: then the page snapshot
described below, every second, alternately `baseline/pages-before-a` and `baseline/pages-before-b`, until two reads in a
row give the same page total with no domain dying, at most 60 times; otherwise collect writes the reason to
`baseline/settle-failed` and stops before the lender starts. collect runs the lender-death race first, whatever order
`--race` lists, so the lender-death part's readings before and after see the same domains. R6-R33, R6-R43: collect refuses a
context whose lent window (`race_pages` pages) is not larger than the free-memory slack in pages. After the lender
starts, `lender-death/refcnt-with-lender` keeps the privcmd refcnt with the lender running. After
`lender-death/xl-dmesg`, once the lender and the borrower are gone (`gone`), collect reads, every second, `xl info`
(alternately `lender-death/free-a` and `free-b`, records only) and the page snapshot (alternately `lender-death/pages-a`
and `pages-b`; R6-R40), until two snapshots in a row give the same page total with no domain dying (at most 60 reads),
then `lender-death/post-xl-list` (`xl list`). If the domains stayed listed or the totals never agreed, it writes the
reason to `lender-death/settle-failed` and stops. When the context has no `recreate_same_xid_cmd` (diag5, T7), collect skips the XID reuse part after
`old-window-xid` and writes `reuse/skipped` ("no way to reuse XID <n> in this boot"); the part's four checks then fail
with that note. collect runs `recreate_same_xid_cmd` with `sh -c`, `{xid}` replaced by the old XID (A32). R6-R66 (qa round 6): collect triggers each
teardown only once every thread of the run printed its first `OBS` line, in any order; a slot of `race_pages` pages
keeps the borrower faulting pages in until then. If a thread has not within 120 s, every race stops as `lender-death`
does below (R6-R32, R6-R42, R6-R49): collect writes `<R>/touched-timeout` (the missing vCPUs), ends the race's
throwaways first (`cleanup-*`: the borrower, and for `lender-death` the lender), then the run and the probe, and
exits without the trigger.

Lender death (A34, A35). With the other preflights, before S10 changes anything, collect runs the context's
`tools.s10_set_target` with no arguments (`preflight/s10-domctl`). That is lend-qa's set-target-only build of the
s10-lender lane's s10-domctl (probes/s10-domctl.c): it prints `usage: s10-domctl set-target LENDER TARGET` and exits 2.
collect stops with "s10-domctl <path> offers more than set-target" if the usage lists any other operation (A33: nothing
staged may ask Xen for a domain or a domid). It records the lender qube's `qvm-prefs` `virt_mode`, `maxmem` and `kernel`
(`preflight/lender-<pref>`), and the state that S10's end is compared with: `baseline/xl-info-before`,
`baseline/xl-list-before`, `baseline/default-kernel-before` (`qubes-prefs default-kernel`) and
`baseline/qube-kernels-before` (`qvm-ls --raw-data --fields name,kernel`: one `<name>|<kernel>` line per qube). The
`-after` records are taken once collect stopped S10's borrowers, also after a stop. The context names the lender's
lab-test kernel as `expect.lender_kernel` (`7.3.7-1.virtgpulab3.fc41` on R4.3).

In the race, after `lender-xid` (A35 F1), collect reads both domids' XenStore names (`lender-name`, `borrower-name`:
`xenstore-read /local/domain/<xid>/name`). Only if they are exactly the context's `lender_domain` and the race's
borrower does it run `set-target <lender XID> <borrower XID>` (`set-target`, printing `SET_TARGET lender=<l>
target=<b>`); otherwise, and if set-target fails, it stops. set-target gives the lender irreversible, full device-model
authority over the borrower. C2, R6-R17 (qa round 6): collect destroys the lender only once the run's threads on vCPU 0 and vCPU 1 each printed a
first `OBS` line, in either order, so both vCPUs touched the window first. R6-R32: if one has not within 120 s, collect
writes `lender-death/touched-timeout` (the missing vCPUs) and does not destroy the lender as for a race. R6-R49: it
ends the race's borrower and the lender first, as the cleanup below does (`cleanup-*`), which ends the borrower's
qrexec connection; then it ends the run and the lender's probe, so that `guest` and `probe` are recorded (R6-R42): it
kills every process that holds a session's output pipes (qvm-run, and the qrexec-client it started, found by the
pipe's inode in `/proc/<pid>/fd`), waits up to 30 s for each reader, and records the session; a reader that still
blocks leaves its session recorded as far as it got. The cleanup does not run a second time; verify then fails lender-death-vcpu-reads with that reason. After the race (A35 F4) collect
makes two reads of the run's pages, each pinned by lend-guest and through `qvm-run -v -p --no-gui --no-autostart -u root`, so a
crashed borrower is never started again and (R6-R68, qa round 6) a read of one that is not running ends with exit 1 and
exactly `Qube '<borrower>' not started` on stderr, which qvm-run prints only with `-v` once `-p` lowered its verbosity. Each read is stopped after 300 s: `access-other` on CPU 1, then `access-faulted` on CPU 0 (`lend-guest read 0
<race_pages> 1 <cpu>`). Then `vcpu-list`. Then, for the borrower and the lender, `end-<role>-name`, and only while that
names the throwaway qube, `end-<role>-destroy` (`xl destroy <xid>`). Then `gone` (`xl list`: the last of up to 150 tries
0.2 s apart, until neither domid is listed and no domain is dying), and `xl-dmesg`. If any step fails once the lender may run, from `lender-kallsyms` on (R6-R31), collect still ends the race's borrower and the lender, each by its domid at that moment (`cleanup-<role>-xid`), as `cleanup-<role>-name` and `cleanup-<role>-destroy`, then `cleanup-gone` (`xl list`, at most 150 reads 0.2 s apart, until neither is listed and no domain is dying; otherwise `cleanup-left`; R6-R41), before it exits non-zero. After a failed or interrupted `lender-kallsyms` it also watches for up to 30 s, one `lender-death/late-xid` a second, for qubesd starting the lender late, and ends it the same way (`late-<role>-*`; R6-R41): after set-target a lender left running keeps device-model authority over the borrower, so the next collect's set-target would meet -EBUSY (R6-R13), and before it a running lender stops the next collect at `lender-absent`.

Under load a fault is in flight when the lender dies, so Xen crashes the borrower at once (`lender replied 0x2`), and
both reads find it not started. An access to the window once the death began, while Xen tears the window down or its
ioreq server is disabled, crashes the borrower with `window not open` (R6-R56), as a write of vCPU 0 did in the smoke
s10-m2's second lender-death cycle. A borrower whose lender died idle lives on: a vCPU that never faulted in the
window then reads all ones, and the run's vCPU crashes it at its next access (`retried after its window went`).
That case cannot meet decision 7's under-load rule; the negative `S10-lender-death-idle-ones` shows that every
other check accepts it.

Xen's memory is compared page-exactly (R6-R40). `baseline/pages-before-a` and `-b` (read after `pre-xl-list`, before the lender
starts, until settled) and each settle read `pages-a` and `pages-b` run `python3 -c` with xen.lowlevel.xc in dom0, the way qmemman
reads memory: one `FREE pages=<n>` line (physinfo's free_memory, in KiB, divided by 4) and one `DOM dom=<id>
tot_pages=<n> dying=<0|1>` line per domain (domain_getinfo's mem_kb divided by 4). The page total, free pages plus every
domain's tot_pages, stays as it was when qmemman moves pages between Xen's free pool and the domains, while a lent window
left behind is missing from it. R6-R73 (qa round 6): a reading settles only when two snapshots in a row give the same page total and list the
same domains, before the lender starts as after the lender-death part. The check requires the same domains (by
domid, Domain-0 among them) in the earlier of the settled `pages-before-a` and `-b`
and in the settled `pages-b`, and the two totals within FREE_MEMORY_SLACK_PAGES pages (32 pages, 128 KiB, R6-R64). Xen grows
dom0's own xenheap structures for good (per-vCPU maptrack frames, event-channel and grant-table frames) when dom0's
backends first serve new domains on a vCPU; those pages are in no domain's tot_pages, so a fresh boot can lose a few pages
with nothing leaked. The nine control cycles on the R4.3 target lost none (R6-R40b), but they ran in a warm boot. A lent
frame left behind is still caught: a held page reference keeps the dead lender dying (the gone and settle checks), and
`<race>-no-surviving-leaf`, `privcmd-counters` and the KUnit suite require zero lending leaks. The run must lend
more pages than the slack, or a leak of its whole window would pass: collect refuses such a context (R6-R33) and verify
fails such a run (R6-R43). The `xl info` readings (`baseline/xl-info-before`, `free-a`, `free-b`) stay as records only.
`xl info` rounds free memory down to whole MiB, so two such readings bound a difference only to under 2 MiB: the round-6
nested smoke's run s10-f1 read 4508 MiB before the lender started and 4507 MiB in a settled pair 1.17 s apart, after
both domains had left `xl list`, a drop of anything from 1 page to just under 2 MiB.

`private/reuse/`: `old/` (the old incarnation's phase: `xen-trace.bin`, `linux-trace.txt`),
`old-probe` (the lend-probe session whose lending fd outlives the borrower, and whose process outlives that fd),
`old-guest`, `destroy`, `probe` (the part of `old-probe` from the first stale command on), `held` (`xl list` after the
death, while that fd is open), `released` (`xl list` after `close-lending` closed the fd: the last of up to 50
tries 0.2 s apart, until the old domid is gone), `old/units-start`, `old/units` and `old/threads` (A26, F7, below),
`old/lender-fds` (F7, qa round 4: `ls -l /proc/<pid>/fd` of the stale lender after its `close-lending`), `recreate`,
`old-window-xid`, `new-window-xid`, `xids` (a plain file holding the JSON `{"old": <xid>, "new": <xid>}`), then the
new incarnation: `xen-trace.bin`, `linux-trace.txt`, `new-probe`, `guest-check`, `guest-after`. F6 (qa round 4): the
stale commands against the reused XID, the stale process's end and `guest-after` are a phase of their own inside the
new incarnation's: after `guest-check` collect stops its xentrace run (`-x`: tracing stays on), records
`stale/xen-trace.bin` with a run started without `-D` (it takes what the last run left in the buffers; its process
record is `stale/xen-trace-xentrace`), then a third run until the end; `xen-trace.bin` is the three runs' output
joined (`xen-trace-1.bin` and `xen-trace-3.bin` stay beside it). The stale commands
(A25) are `slot-del <slot>`, `slot-add <slot+1> s ...`, `punch s 0 16` (a lender-side revoke) and `foreign-map <xid>
<first_gfn>`: sent on the dead window's open lending fd after `destroy`, and again by the same process after
`recreate`, against the reused XID, once the new incarnation's guest has checked its data (`guest-check`) and while it
and the new lender are idle; then the stale process ends and the guest checks again (`guest-after`). An open lending
fd keeps the dying domain and its domid (`reuse-domid-held`), so a stale command can meet the reused-XID instance only
after the fd closed. After `recreate`, the new domain
is a borrower of its own: `<reuse_borrower>@2` in `borrowers.json`, with its record under
`private/borrowers/<reuse_borrower>@2/` ("S05 to S10: the borrowers"). `private/baseline/`:
`refcnt-before` and `refcnt-after` (`cat /sys/module/xen_privcmd/refcnt` before the first race, and before
the lender starts (R6-R18), and after reuse; a privcmd user elsewhere in dom0 at either moment shows as a difference), `xl-list`
(`xl list`) and `xenstore` (`xenstore-ls -f /local/domain`), both at the end. R6-R39: before kunit and these
after-baselines, collect ends every borrower of the context's that still runs: `end/<race>-xid`, and only while
XenStore names that XID as the borrower (`end/<race>-name`), `end/<race>-shutdown` (`qvm-shutdown --wait --timeout
120`), then, if it is still listed under that XID and name (`end/<race>-xid-after`, `end/<race>-name-after`),
`end/<race>-kill` (`qvm-kill`), and the same for the XID reuse part's `reuse_borrower` under `end/reuse-*`
(R6-R50); then `end/gone` (`xl list`, at most 150 reads 0.2 s apart) until none of them is listed
and no domain is dying. Otherwise it writes `end/borrowers-left` and stops, so the after-baselines are never read with a
borrower up. R6-R69 (qa round 6): the units of a domain that is gone stop on their own and drop their privcmd references
only then, so collect next lists every `*@<xid>.service` unit of every S10 domain that ran (each race's borrower, the
lender-death part's lender and the XID reuse part's borrower, as their XID records name them) as `end/domain-units-<n>`
(`systemctl show -p Id -p ActiveState -p ControlGroup '*@<xid>.service' ...`, XIDs ascending), 1 s apart until each
unit listed is inactive or failed with no control group, at most 60 times; then `end/refcnt-<n>` (the refcnt read)
every second until two reads in a row give `refcnt-before`'s count, at most 300 times. It never stops a unit or a
process itself. If a bound runs out it writes `end/units-left` (why, then the last listing) or `end/privcmd-holders` (who
holds /dev/xen/privcmd, below) and `end/refcnt-unsettled` (why, the last reads, then that listing), and goes on to the
after-baselines: a unit or a reference left is S10's result. `baseline/privcmd-holders-before` (right after
`refcnt-before`) and `baseline/privcmd-holders-after` (right after `refcnt-after`) list each process with dom0's
/dev/xen/privcmd (or /proc/xen/privcmd) open: `sh -c` over `/proc/<pid>/fd`, one `pid=<pid> unit=<unit> comm=<name>
fds=<n>` line each, then `END`. A26: for each borrower instance that
stopped (`borrower-death`, and the reused XID's old instance, `reuse/old`), R6-R69: `<sub>/units-<n>`, the same
`systemctl show` 1 s apart until each unit is inactive or failed with no control group, at most 60 times, then
`<sub>/units` (`systemctl show -p Id -p
ActiveState -p ControlGroup` of the context's `stopped_units`, `{xid}` filled in) and `<sub>/threads` (`ps -e -L -o
pid=,lwp=,unit=,comm=`, every thread with its unit); F7 (qa round 4): `<sub>/units-start`, the same units with
`-p Id -p LoadState -p ActiveState -p InvocationID -p ControlGroup` while the instance runs, before collect stops it,
and `close/lender-fds` (`ls -l /proc/<pid>/fd` of the `close` race's lender after `CLOSE_LENDING`, while it lives
on); and the KUnit citation of the suite `xen_privcmd_lend` (S09).

A33, the R4.3 target: Qubes' Xen patch 1011 never reuses a domid, and its refusal of a requested domid leaks the domctl
lock, so nothing may ask Xen for a domid there. The context declares the reuse part not applicable with `"reuse_xid":
"not-applicable: qubes-patch-1011"`. With any `reuse_xid` collect skips the part: no record of `reuse_borrower`, no
destroy, no `recreate_same_xid_cmd`, nothing under `private/reuse/`. verify reads the key from `private/context.json`.
With exactly that value the part's four checks end not applicable (L6) with the one reason that
`verdict.NOT_APPLICABLE` registers for them, `not applicable on R4.3 (Qubes patch 1011 never reuses domids)`, and
verify prints the part's line `N/A S10 xid-reuse: not applicable on R4.3 (Qubes patch 1011 never reuses domids)`
(a positive declares the four in POSITIVE.json), unless the records show a domid request, whatever their names: a
`reuse/recreate` record, or any command record whose argv names `--domid`.
Then they fail, as they do for any other `reuse_xid` value; a run with neither the part nor the declaration fails
them by name, its records missing. `borrower-window-probe-only`, `back-to-baseline`, `workers-gone` and
`privcmd-counters` then judge the races alone; the re-opened window of `privcmd-counters` is the nested run's to show.

A34, an imported record: S10's reuse evidence is the s10-lender harness's nested record `r19-staging` on the upstream
staging series, which lend-qa cannot collect, as it reaches guests only through `qvm-run`. Its case directory holds
the record as it is under `private/import/records/<record>/`, the harness's `out/SHA256SUMS` as
`private/import/SHA256SUMS`, an empty `expect.json`, and an `invocation.json` with S10's GOAL flags and an `import`
block, `{"record": "<record>", "sha256sums": "<SHA-256 of that SHA256SUMS>", "source": "<who collected it>"}`.
collect never writes an `import` block, so no lend-qa run can turn into an import. verify reads the block from
`invocation.json` before any check, judges only the imported part, on the record's `dom0-out/steps.jsonl` (the
harness's step log, `xid-reuse` scenario), and ends its verdict line with `imported record <record>
(out/SHA256SUMS sha256 <hex>): lending handles (lend file descriptors, windows and slots), collected outside lend-qa`.
A35 F3: the verdict covers lending handles only. A privcmd descriptor restricted to a domid number passes that check
for a reused domid (pre-existing upstream behaviour), so the stale foreign maps' `rc` is printed as information
(`INFO S10 restricted privcmd descriptor, information only: steps.jsonl line <n>: rc=<rc> frame_err=<err>; ...`) and
never judged. A35 F6: Xen's lending reason lines (section 2.4, and the lender-death reasons) are read from
`dom0-out/xl-dmesg.txt` and from `serial.log`, which keeps some only; in `serial.log` they are bound to the steps by
the harness's `S10REC <step>` lines (the k-th is the k-th step; the console may cut one, so its JSON is not read), in
`xl-dmesg.txt`, which has no step lines, by the reused domid. The record holds no Xen or Linux trace, so what those
show in lend-qa's own run is not judged on it.
R6-R11 (qa round 6): an import judges S10's XID reuse part alone. Every other check of a full S10 run (the races', the
lender-death part's, the borrower checks, `workers-gone`, `privcmd-counters`, `privcmd-kunit-suite` and, since R6-R53, `trace-covers-operation`) ends not
applicable on it with one reason, `not applicable to an imported record, which holds S10's XID reuse part alone (A34)`,
so an import's verdict is never a full S10 PASS: the teardown races are judged on the target run. `imported-record`
fails when `private/` holds anything beside `import/`, such as a target run's records, which the import would leave
unjudged.

| Check (imported) | PASS when |
|---|---|
| `imported-record` | the import block names the record and pins a SHA-256; `SHA256SUMS` has that SHA-256; every record file has its `./records/<record>/` line with its SHA-256, and every such line has its file. C1 (qa round 6): the record is `r19-staging` and holds `host.log`, `in-SHA256SUMS`, `plan.txt`, `serial.log`, `dom0-out/steps.jsonl`, `dom0-out/xl-dmesg.txt`, `dom0-out/run.log` and its six `dom0-out/consoles/*.log`; `host.log` and `in-SHA256SUMS` have the nested run's SHA-256 (pinned in `lendqa/cases/s10.py`); its setup steps in dom0 print `xen_version : 4.23-unstable` and the lending kernel `7.3.7-1.qubes.virtgpulab3.fc41.x86_64`, and verify every `in-SHA256SUMS` input (`sha256sum -c`, exit 0, one `OK` line each); and each `S10REC ` line of `serial.log` is its `steps.jsonl` line, cut to 300 characters. The import judges only the XID reuse part, which its verdict line says: S10's teardown races are judged on the target run |
| `stale-handle-rejected` | the stale lender (the session of the scenario's first successful `open`) sent `slot-del`, `slot-add`, `punch` and `foreign-map` after `xl destroy <borrower>` and before its `close-lending`, and again after the old XID was recreated; each of its `slot-add` has `result` `error`; the first `lend-guest check` after its last stale command prints CHECK lines, all `bad=0`; and no Xen lending reason line names the reused domid, in `serial.log` between the scenario's first and last step lines or in `xl-dmesg.txt` (A35 F6) Follow-up (ring completeness): `xl-dmesg.txt`'s half of that absence relies on Xen's console ring holding every line of the scenario, which its one required line of the reused domid's vCPUs does not prove; `serial.log`'s half is read between the scenario's step lines. |
| `lend-handle-open-eexist` | (A35 F3) between that destroy and that close at least one request created no domain, and each was refused with EEXIST (`Domain <old>:domain creation fail: File exists`) |
| `lend-handle-closed-ebadf` | (A35 F3) after that close the stale lender sent `slot-del` and `slot-add`, and each failed with `errno=EBADF` |
| `old-window-frame-einval` | (A35 F3) each stale `foreign-map` names the old window's first GFN (its `open`'s `first_gfn`) and got `frame_err=-22`; its `rc` is the INFO line's, not judged |
| `reuse-domid-held` | between that destroy and that close an `xl list` lists the old XID dying, and no request created a domain (no `CREATED` line); between the close and the recreate an `xl list` no longer lists it |
| `reuse-same-xid` | the first step after the close with exit 0 and a `CREATED` line printed `CREATED domid=<old> want=<old>`, and the next successful `open` names `dom=<old>` |
| `new-incarnation-intact` | the first `lend-guest check` after that `open` and before the stale commands prints CHECK lines, all `bad=0`; that lender's `close-lending` succeeded |
| `back-to-baseline` | the record's last `xl list` shows no dying or `(null)` domain, its last count of `(null)` rows is `0`, and its last `xl info` `free_memory` equals its first |

A race's lease is the one LEND_OPEN in its trace. Its teardown begins at the first Xen revoke the
trigger caused, found by causality because a Xen time is never compared with collect's clock
(decision 7, round 3). For `del`, `munmap`, `exec` and `close` the trigger makes the lender's task (the
pid that traced the window's `privcmd_lend_window ... open`) revoke: `del` and `close` kill slots
(revokes outside any callback), `munmap` runs the slot's notifier with `MMU_NOTIFY_UNMAP` (event 0)
and `exec` with `MMU_NOTIFY_RELEASE` (event 5). The teardown begins at the first of the lease's
LEND_REVOKE_BEGIN records after its last LEND_MAP whose epoch, first GFN and frame count are those of
a `privcmd_lend_revoke` with `rc=0` of that kind by that task; the task's earlier revokes of another
kind do not count. A death makes Xen tear the window down chunk by
chunk from its first GFN (`lend_window_teardown`): the teardown begins at the lease's last
LEND_REVOKE_BEGIN at the window's first GFN.

| Check | PASS when |
|---|---|
| `<R>-under-load` | from the teardown on, LEND_REF_PUT puts more than 0 frames (frames were lent); a LEND_FAULT recorded before the teardown has its LEND_FAULT_DONE after it, or none (a fault in flight); and (R6-R66) `guest` shows one pinned thread on each vCPU, `THREAD id=<i> cpu=<i> pinned=1` for i from 0 to want - 1 (want: 4, or 2 for `lender-death`), every thread printed an `OBS` line, and the last thread's first `OBS` line came before collect triggered the teardown (the race command's `in` line in `probe`, or `destroy`'s start). R6-R52 (qa round 6): the frames still lent are the puts of chunks of the teardown's epoch or later, and the teardown's revoke comes after the window's last LEND_MAP by epoch_lo; a fault in flight keeps TSC order, since a fault carries no epoch R6-R102 (qa round 6): the fault's completion is its own, paired as in `<R>-faults-completed`. Its order against the teardown is still TSC order, a limit: a completion that sorts before the teardown because its CPU's TSC runs behind can only make this check or `lender-death-vcpu-reads` fail, never pass. No completion sorted before its own fault in the 1585 parts of the S10 fixtures and the live S10-final record. |
| `<R>-teardown` | `del`: `SLOT op=del result=ok` and a LEND_REVOKE_END with result 0; `munmap`, `exec`: a callback whose `privcmd_lend_revoke` rc is 0 and `ret=true`; `close`: LEND_CLOSE reason 0 or 1 and `CLOSE_LENDING result=ok` in `probe`; `borrower-death`: reason 2; `lender-death`: reason 3, and the lender process ran in the domain collect destroyed (`probe`'s `where` is `vm:<destroyed domain>`), held a `SLOT op=add result=ok` before the destroy, sent no teardown command of its own (`slot-del`, `munmap`, `exec`, `close-lending`, `stop`) and ended after the destroy with a non-zero exit; for every race, `linux-trace.txt` has no callback problem (section 3.2; decision 7, round 3) |
| `<R>-no-surviving-leaf` | (A26) per window (lease) of the trace: it lent frames; each revoke chunk (lease and epoch) puts (LEND_REF_PUT) exactly the frames that lease mapped (LEND_MAP) in the chunk's range and had not put since, in the trace's order; no mapped frame is left unput at the end; and the window has a LEND_CLOSE; (F5, qa round 4) every epoch of the trace passes S07's rule 1 (a chunk that put frames cleared their leaves and flushed first, REVOKE_END 0), and no record of a lease follows its LEND_CLOSE. R6-R52 (qa round 6): a LEND_MAP is owed by the first chunk of its window with a later epoch than its epoch_lo whose range holds its GFN, not by TSC order; a map that no such chunk covers is never put Survivors (qa round 6, landing pre-check): in every race but borrower-death, which records no `xl-dmesg`, the race's `xl-dmesg` has no line `d<borrower>: lending window gfn <gfn> order <order> not released: <rc>`, which Xen prints when the window's teardown cannot return a range of it to unpopulated space (0004, R4.3 backport 1303; bound to the borrower's domain alone), and it was read after the race's trigger and before the next race's trigger (by the records' own trigger times), so that it is the race's own record. An emptied `xl-dmesg` passes this term, which only rejects (an ablation exemption). Follow-up (ring completeness): as for `<R>-no-paused-vcpu`, no check proves that Xen's console ring still held every line since the run started. |
| `<R>-faults-completed` | the trace has a LEND_FAULT (W4, qa round 4), and every LEND_FAULT request has a LEND_FAULT_DONE with the same request, except a fault recorded before its lease's LEND_CLOSE with reason 2: a dead borrower's vCPUs never resume (in a non-death race, a borrower that a FAIL reply crashed and libxl destroyed). R6-R19 (qa round 6): in the lender-death race a fault without a LEND_FAULT_DONE passes only with its own crash line in `xl-dmesg`: the borrower's LENDER_GONE line with reply 0x2 naming its vCPU, GFN and access, not one that a traced FAIL completion of an earlier fault with the same vCPU, GFN and access printed (so the crash came after the fault), and only if the fault began before the death's first revoke. R6-R25 (qa round 6): one to one: each traced FAIL completion takes the crash line it printed, whenever it came, and the fault is the last LEND_FAULT of its vCPU (R6-R52: by request number), which the crash never ran again; so each crash line explains one such fault at most. R6-R35 (qa round 6): and the borrower is gone (`vcpu-list` exit 1), as the crash line says. R6-R37 (qa round 6): the fault is the lender-death window's (its lease), and a crash line names only access 0 (read) or 1 (write); a fault with any other access, as a fetch (2), is explained by no line, here or in `lender-death-vcpu-reads`. R6-R67 (qa round 6): in a plain race a fault without a LEND_FAULT_DONE also passes when Xen's fail-closed crash of the borrower for another fault left it unanswered: the borrower is gone (`vcpu-list` exit 1), `vcpu-list` and `xl-dmesg` started after the trigger, the fault is the last its vCPU made (by request number, no clock), and a `lender replied 0x2` line of the borrower names the vCPU, GFN and access of a fault of the lease answered with reply 2, or a window crash line is bound to the race as in `<R>-no-paused-vcpu`. The window's LEND_CLOSE reason does not enter, so it does not matter which teardown finished first R6-R101 (qa round 6): LEND_FAULT_DONE carries only the request number and the reply, and each window numbers its own requests, so a completion is paired with its fault by request number, and only in a part's trace that pairs uniquely: (i) every LEND_FAULT is of the part's lease, (ii) no request number is on two LEND_FAULTs, (iii) nor on two LEND_FAULT_DONEs, and (iv) every LEND_FAULT_DONE has a LEND_FAULT of its number. Otherwise every check that pairs them fails as unverifiable (R6-R102: this one, `<R>-under-load`, `<R>-no-paused-vcpu` and `lender-death-vcpu-reads`). So each part needs a single lending window, lender-death included: no other qube's window may fault while S10 runs. R6-R103 (qa round 6): a LEND_FAULT_DONE whose reply is not 0, 1 or 2 makes the trace unverifiable too, so a completed fault never reads as unanswered. Survivors (qa round 6, sweep): three acceptance paths of this check have no fixture, so a regression in them would reject a correct run (fail-closed), never pass a broken one: in lender-death, a fault without a completion whose own crash line sits beside another FAIL-answered fault's (crash_of matches vCPU, GFN and access), or that is its vCPU's last fault but not the race's last (crash_of's last is per vCPU); and in a plain race, a bystander whose crashing vCPU had one RETRY-answered fault after the bystander's before its FAIL (bystander_of counts RETRY answers only). Follow-up: crash_of's `begin is not None` has no fixture either; without it a lender-death trace with no revoke begin would end verify with an error instead of a FAIL (no false pass). |
| `<R>-no-events-after-close` | the trace has a LEND_CLOSE (W5, qa round 4), and no event of a lease follows its LEND_CLOSE (LEND_FAULT_DONE carries no lease and is not counted). R6-R52 (qa round 6): by Xen's window lock where records carry an epoch: no revoke chunk record follows LEND_CLOSE, which comes after the window's last chunk, and a LEND_MAP follows it when its epoch_lo is that last chunk's or later; a LEND_FAULT keeps TSC order |
| `<R>-no-paused-vcpu` | (non-death races) `vcpu-list` shows the borrower's vCPUs and none has state `p`; or the borrower is gone and `xl-dmesg` has its fail-closed crash line (a fault in flight at the teardown is failed closed, section 2.4). C7 (qa round 6): `vcpu-list` and `xl-dmesg` started after the race's trigger, and every row is the borrower's domid's. R6-R47 (qa round 6): the gone borrower's line may also be one of an access retried after its window went (`d<borrower>v<n> lent gfn ... retried after its window went, crashing domain`), when `vcpu-list` exits 1 and the line names a GFN of the race's window (its probe's OPEN) and comes after the trigger: Xen logs it only once the window is gone, and the race's Xen trace has the window go (its LEND_CLOSE) only after the first revoke the trigger caused (R6-R52: by Xen's window lock, LEND_CLOSE follows every revoke chunk of its window, so the trigger's revoke in the trace places the window's going after it). R6-R56 (qa round 6): in the close race, and in lender-death (below), the line may also be one of an access to a window that is not open (`d<borrower>v<n> lent gfn ... window not open, crashing domain`: Xen's mem_lending_npf() logs it for a window being filled or torn down, or whose ioreq server is disabled), bound the same way. Xen logs it while the window exists; before the trigger that crash would have ended the borrower, whose death closes its window, so the window would have gone before the trigger's first revoke R6-R100 (qa round 6): a borrower still listed had no request answered FAIL (LEND_FAULT_DONE reply 2), paired as in `<R>-faults-completed`. Survivors (qa round 6, review 5p): a crash record here is any of Xen's records for the borrower, each as Xen's vsprintf renders it (under %#, a zero value prints without `0x`): the lending series' `lent gpa %#"PRIpaddr" %s: lender replied %#"PRIx64"%s, crashing domain` (x86 PRIpaddr is 016lx, so a zero gpa prints as 16 zeros; `lender replied 0` for an INVALID reply; ` after the window closed` for a RETRY that came after its window closed), `lent gfn %#lx %s: %s, crashing domain` with any reason, `%pd: page table walk through lent gfn %#"PRI_gfn` (05lx), `%pd: lending window %#lx: revoking gfns %#lx-%#lx failed`, and Xen's own report of a domain's first crash (`Domain N (vcpu#M) crashed on cpu#K:`, `Domain N reported crashed by domain D on cpu#K:`); CRASH (2.4) matches only the first and stays what fail_closed binds. Each of S10's negatives for these records isolates one form: a domain already shutting down gets no second report, but still gets its lending line. These runs cannot produce, and no fixture shows: an instruction fetch or a page-table walk through a lent gfn (the borrower's accesses here are data reads and writes through page tables in its own RAM), a request in flight (it needs a second fault on a vCPU still waiting on its first), a zero gfn or gpa (no window starts at gfn 0), or a failed revoke (it needs a p2m update that fails during a revoke). Follow-up: the gone branch still binds only `lender replied 0x2` and window crash lines (`retried after its window went`, `window not open`), so a borrower that Xen crashed with any other record (a RETRY after its window closed, `lender replied 0x1 after the window closed`; an INVALID reply, `lender replied 0`; a reply of 0x3 or more; a refused request, `request refused`; a form these runs cannot produce; or only Xen's generic crash report) fails this check even when vcpu-list finds it gone (a false FAIL, fail-closed). Survivors (qa round 6, landing pre-check): both branches take xl dmesg only when it was read after the race's trigger, and the listed branch only when it was also read before the next race's trigger (by the records' own trigger times), so that it is the race's own record and would hold the borrower's crash line. Follow-up (ring completeness): no check proves that Xen's console ring still held every line since the run started, which this listed branch's absence of a crash line relies on; in the live records each such xl dmesg held Xen's boot output. Review 5q F1: a listed borrower also fails when the race's window has a LEND_CLOSE with reason 2 (LEND_CLOSE_BORROWER), which Xen traces only from the dying borrower's own teardown in domain_kill (0004): a dying domain still listed is stale. Every close in the race's own trace precedes the listing: collect stops the race's xentrace run as the race's phase exits (collectors/isolation.py:387-426), before `<race>/vcpu-list` runs (:428), and lender-death lists later, in after_lender_death (:706). The gate's `after the window closed` form stays: Xen prints it as the borrower's vCPU picks up a RETRY after a teardown marked the window closing (mem_lending_fault_done, 0007), and the lender's unmap (reason 0), a server destroy (1) and the lender's death (3) can each come between the lender's reply and that pickup, since none waits for it and the quiesce fails only unanswered requests; the dying borrower's own teardown (2) cannot, since its vCPUs never run again, nor can a failed first fill (4), before any fault. |
| `lender-death-set-target-only` | (A34) `preflight/s10-domctl`, in dom0, exit 2, ran a file named `s10-domctl` with no arguments, and its usage lists `set-target` and no other operation |
| `lender-death-throwaway-names` | (A35 F1) `lender-name` and `borrower-name`, in dom0, exit 0, read `/local/domain/<xid>/name` for the XIDs of `lender-xid` and `window-xid`, and print exactly the qubes those named; C5 (qa round 6): those qubes are the context's (`private/context.json`): its `lender_domain`, which must be `lend-driver`, and its `borrowers` entry for `lender-death`, two different qubes |
| `lender-death-set-target` | (A34, A35 F1) `set-target` ran `preflight/s10-domctl`'s file as `set-target <lender XID> <borrower XID>` in dom0, exit 0, and printed `SET_TARGET lender=<l> target=<b>`; it began after both XID records and both name records ended, at most 2 s after the names, and ended before the lender's `probe` began |
| `lender-death-lender-prefs` | (A34) `preflight/lender-virt-mode`, `-maxmem` and `-kernel` (`qvm-prefs <lender> <pref>` in dom0, exit 0) print `pvh`, `0` and `expect.lender_kernel` |
| `lender-death-kernel-prefs` | (A34) the `-before` records ended before `lender-xid` began, the `-after` ones began after `gone` ended; the default kernel is the same in both and is not `expect.lender_kernel`; every qube in both listings except the lender has the same kernel in both, and none has `expect.lender_kernel`; the lender has it in both |
| `lender-death-vcpu-reads` | (A35 F4, C2 qa round 6) `guest` shows two `THREAD` lines, pinned to vCPU 0 and 1, and an `OBS` line of each thread before `destroy` (collect waited for both, in either order: R6-R17). Each crash line of the borrower in `xl-dmesg` (`lender replied 0x2` or `retried after its window went`) is attributed to one access: a failed fault (`lender replied 0x2`) to a LEND_FAULT in flight at the death's first LEND_REVOKE_BEGIN (its vCPU, GFN and access); a retried access to a vCPU whose thread touched the window (a GFN of the run's pages), or to a read after the death that the crash ended. `access-other` and then `access-faulted` are `qvm-run -v -p --no-gui --no-autostart -u root <borrower> '<lend-guest> read 0 <pages> 1 <cpu>'` (cpu 1, then 0; R6-R68, qa round 6: `-p` lowers qvm-run's verbosity to 0, at which it says nothing of a stopped qube, and `-v` brings it back), started after `destroy` and the run ended; each read all ones (`READ` with `on` its CPU, `ones=<pages>`, `lent=0`, `other=0`), or ended in the borrower's crash (exit not 0, 126 or 127, no output, `vcpu-list` exit 1) with a crash line attributed to that read (its vCPU, a GFN it read, a read), or found the borrower not started (exit 1, `Qube '<borrower>' not started`) once it crashed with a logged reason and was gone. Lent data read back (a lent leaf left), a read that failed otherwise or has no exit status (a hang), a crash line no access explains, or a vCPU that never touched the window fails. One lender death logs one crash line: the vCPU whose access the other vCPU's crash ended has none of its own. R6-R12 (qa round 6): a read that died is bound to a retried line of its own vCPU and one of the run's pages, and the crash to after that read: the next read found the borrower not started, or, for the last read, `vcpu-list` taken after it found the borrower gone. R6-R26 (qa round 6): a read that found the borrower not started passes only after an attributed crash (a logged line attributed to a fault in flight at the death or to an access of the run, bounded by the end of the death and the run; or a read's own line, bounded by that read's end), with `vcpu-list` taken after that bound finding the borrower gone, and no other read that ran in the borrower (a `READ` line) ending after it. R6-R35 (qa round 6): after a failed fault's crash line (reply 0x2), which Xen logs at the death, both reads found the borrower not started. R6-R36 (qa round 6): the lines logged before the reads (a fault in flight at the death, a retried access of the run) explain a crash only when `access-other` found the borrower not started; otherwise none is explained beforehand, and a read that ran in the borrower and died bounds the crash by its own end, so `vcpu-list` must follow that end. R6-R56 (qa round 6): among the lines logged before the reads, one of an access to a window that is not open (`window not open`) is attributed to the race when bound to it as in `<R>-no-paused-vcpu` (the borrower's domid, a GFN of the race's window, after the trigger); a read's own line may be one too R6-R102 (qa round 6): a fault in flight at the death, as in `<R>-under-load`, explains a `lender replied 0x2` line only when its completion, paired as in `<R>-faults-completed`, is FAIL, or it has none: a RETRY resumes the vCPU. Follow-up (ring completeness): `at_death`, the attribution of every crash line and one line per vCPU pass when lines are absent, and no check proves that Xen's console ring still held every line since the run started; in the live record `lender-death/xl-dmesg` held Xen's boot output. |
| `lender-death-no-paused-vcpu` | (A35 F4) as `<R>-no-paused-vcpu`, taken after the reads, with Xen's crash line for a dead lender's borrower. R6-R35 (qa round 6): when `xl-dmesg` has a crash line for the borrower (LENDER_GONE), `vcpu-list` exits 1: a borrower Xen says it crashed is gone. R6-R56 (qa round 6): the gone borrower's line may also be a `window not open` line bound to the race as in `<R>-no-paused-vcpu`, and `vcpu-list` exits 1 after one too. Follow-up (ring completeness): no check proves that Xen's console ring still held every line since the run started, which this listed branch's absence of a crash line relies on; in the live record `lender-death/xl-dmesg` held Xen's boot output. |
| `lender-death-destroyed` | (A35 F1) for the borrower and the lender, `end-<role>-name` (exit 0 or 1) began after `vcpu-list`; `end-<role>-destroy` (`xl destroy <its XID>` in dom0, exit 0) is there exactly when that name read printed the throwaway qube, and began after it; `gone`, begun after them, lists Domain-0, neither XID and no dying domain |
| `lender-death-free-memory` | (A34, R6-R18, R6-R40, R6-R43, R6-R51, R6-R64) `lender-death/probe`'s `SLOT op=add ... nr=<pages> ... result=ok` lends the context's `race_pages` (private/context.json), and more pages than FREE_MEMORY_SLACK_PAGES; `pages-a` and `pages-b` both began after `gone` ended, at least 1 s apart, with the same page total (free pages plus every domain's tot_pages) and no domain dying; `baseline/pages-before-a` and `-b` both read after `lender-absent` and before `lender-kallsyms` (no lender yet), at least 1 s apart, with the same page total, the same domains and no domain dying (R6-R64); and `pages-b`'s total is within FREE_MEMORY_SLACK_PAGES (32) of the earlier baseline read's, with the same domains, Domain-0 among them |
| `stale-handle-rejected` | (A25) in `reuse/old-probe`, both stale parts (after `reuse/destroy` and before `CLOSE_LENDING result=ok`; after `reuse/recreate`) sent each stale command; every stale `SLOT op=add` and `FOREIGN` is `result=error`, a stale `SLOT op=del` or `PUNCH` may give any result; the reused-XID instance is untouched: `reuse/linux-trace.txt` has no `privcmd_lend_invalidate_start`, `_end`, `_revoke`, `_resolve` or `_window` event of the stale task (the pid that opened the old window; a fault claim is stamped with whichever task ran and is not counted), `reuse/xen-trace.bin` has one LEND_OPEN, and `reuse/guest-after` has `bad=0`; lend-probe exits 0 at the end of input with its window's `privcmd_lend_window ... close` in `reuse/old/linux-trace.txt`; in `reuse/old/xen-trace.bin` the old lease ends with LEND_CLOSE reason 2, no event of that lease and no LEND_FAULT_DONE of its requests follows the close (no fault is served after death), and it keeps no leaf (the `<R>-no-surviving-leaf` rule, per window); `reuse/old/linux-trace.txt` has no callback problem (section 3.2); (F6, qa round 4) no event of `reuse/linux-trace.txt` names a window of the stale fd (one opened in `reuse/old/linux-trace.txt`), whatever task traced it; the `reuse/stale` xentrace run exited 0, started before the first stale command against the reused XID and ended after the stale process and `guest-after`; `reuse/stale/xen-trace.bin` is a cut of `reuse/xen-trace.bin`; and it has no LEND_REVOKE_BEGIN, LEAF_CLEAR, FLUSH_DONE, REF_PUT, FAULT or MAP of the new lease |
| `reuse-domid-held` | `reuse/held`, taken after `reuse/destroy` and before the stale lender's `CLOSE_LENDING result=ok`, lists the old domid in the dying state (`d`), so the domid cannot be reused while the fd is open; `reuse/released`, taken after that close, no longer lists it |
| `reuse-same-xid` | `xids.new == xids.old`, the new incarnation's LEND_OPEN has that borrower, and `reuse/recreate` started after the stale lender's `CLOSE_LENDING result=ok` |
| `new-incarnation-intact` | `reuse/guest-check` has `bad=0`; no LEND event of another lease follows the new LEND_OPEN, the new lease differs from the old one, and no event of the old lease is in the new incarnation's trace; `reuse/linux-trace.txt` has no callback problem (section 3.2); (F6, qa round 4) after the new window's close, `reuse/xen-trace.bin` passes the `<R>-no-surviving-leaf` rule |
| `back-to-baseline` | (decision 2) every `privcmd_lend_window ... open` of a phase with a dom0 lender has its `close` in the same `linux-trace.txt`; every LEND_OPEN of a phase has a LEND_CLOSE of its lease in the same trace (the xen lane has no debug-key dump of windows); `refcnt-after` equals `refcnt-before` (R6-R18: with lender-death, `refcnt-before` ended before `lender-absent` began and `refcnt-after` began after `free-a` and `free-b` ended); `baseline/xl-list` shows no dying domain; and `baseline/xenstore` has no `/local/domain/<d>` node and no `/local/domain/<n>/backend/<type>/<d>` node for an S10 domain `<d>` (from the `*-xid` records) that `baseline/xl-list` no longer lists; (W1, qa round 4) `baseline/xl-list` and `baseline/xenstore` exited 0 and both show Domain-0; (R6-R69, qa round 6) `refcnt-after` starts after the last `end/domain-units-<n>` (judged as for workers-gone) and the last `end/refcnt-<n>`, where the refcnt reads (each exit 0, each after the one before, at most 300) stop at the first two in a row, at least 1 s apart, that give `refcnt-before`'s count, and there is no `end/refcnt-unsettled`; when the counts differ, the detail names the `privcmd-holders-before` and `-after` lines that differ |
| `workers-gone` | (A26) for each stopped instance, `units` and `threads` exit 0 and name at least one unit; every unit is `inactive` or `failed` with an empty `ControlGroup`; and no `threads` row (pid, lwp, unit, comm) has one of those units; (F7, qa round 4) each of those units was `LoadState=loaded` with a 32-hex `InvocationID` in `units-start`, which exited 0 and was taken before the instance's `destroy`: `systemctl show` reports a unit that does not exist as inactive with no control group. C6 (qa round 6): `units`, `units-start` and `threads` are collect's commands, in dom0 (`systemctl show -p Id -p ActiveState -p ControlGroup <units>`, `systemctl show -p Id -p LoadState -p ActiveState -p InvocationID -p ControlGroup <units>`, `ps -e -L -o pid=,lwp=,unit=,comm=`); with no stopped instance in scope (no `borrower-death`, no reuse part) the check fails. R6-R69 (qa round 6): before `units`, the `units-<n>` listings are the same `systemctl show` (never a stop), exit 0, each after the one before, at most 60, each listing every unit it names; each but the last shows a unit running and the last none, and `units` starts after the last, `threads` after `units`. The same holds for `end/domain-units-<n>`, which names `*@<xid>.service` for exactly the XIDs of every S10 domain that ran, in ascending order (a pattern may match no unit), and there is no `end/units-left` |
| `privcmd-counters` | (A26; F7, qa round 4) privcmd's `lend_windows` and `lend_slot_gens` hand out window ids and slot generations (`atomic64_inc_return`, privcmd-lend.c:1270 and :1055 at 6a28b5578e0d), and no KUnit test asserts them, so they are judged on what can be seen: every S10 Xen trace passes the `<R>-no-surviving-leaf` rule (each window opened is closed, each map put by its chunk); `close/lender-fds` and `reuse/old/lender-fds` list the lender's `/dev/xen/privcmd` fd and no `anon_inode:[privcmd-lend]` fd; and the window re-opened for the reused XID has one id, and slot generations (`gen` of its events), above every window id and generation traced before by dom0's lenders |
| `privcmd-kunit-suite` | (A26, supplementary) the KUnit citation of the suite `xen_privcmd_lend` holds (S09); the detail says it does not cover the counters: at privcmd 6a28b5578e0d no test asserts `lend_windows` or `lend_slot_gens` |

Published: `teardown.json`.

### S11 `--apps gpu-a,gpu-b --kill-one --restart-qubesd --probe-sandbox` (Q)

r10: `preflight/gpu-blocked-<app>` for both apps before `x/xset-q`, as S02 (COMPAT H2). At its end, whatever the run
did, collect records `final-blocked` (`qvm-features <first app> gpu-blocked`) to confirm the killed renderer's qube
stays unblocked (round 8, gpuhang r9 `BLAME-DESIGN.md` v3.1: `server-stopped` sets no `gpu-blocked` on an ordinary
`SIGKILL` without a kernel GPU hang record, so collect runs no `unblock`). Per app,
after `devices`, `<app>/frontend-deps` (`systemctl show -p <SHOW_BINDING's properties> <the app's frontend unit>
<its XenStore filter unit> <its GPU server unit>`): every property of systemd 256's `org.freedesktop.systemd1.Unit` that
names units (`Requires`, `Requisite`, `Wants`, `BindsTo`, `PartOf`, `Upholds` and their inverses `RequiredBy`,
`RequisiteOf`, `WantedBy`, `BoundBy`, `UpheldBy`, `ConsistsOf`; `Conflicts`, `ConflictedBy`, `Before`, `After`,
`OnSuccess`, `OnSuccessOf`, `OnFailure`, `OnFailureOf`, `Triggers`, `TriggeredBy`, `PropagatesReloadTo`,
`ReloadPropagatedFrom`, `PropagatesStopTo`, `StopPropagatedFrom`, `JoinsNamespaceOf`, `SliceOf`), the mount paths
(`RequiresMountsFor`, `WantsMountsFor`), and the settings that decide how those act or what a unit's end does
(`StopWhenUnneeded`, `RefuseManualStart`, `RefuseManualStop`, `AllowIsolate`, `IgnoreOnIsolate`, `DefaultDependencies`,
`SurviveFinalKillSignal`, `OnSuccessJobMode`, `OnFailureJobMode`, `CollectMode`, `FailureAction`, `SuccessAction`,
`JobTimeoutAction`, `StartLimitAction`, `Following`, `Slice`, `Restart`, `RestartForceExitStatus`), one block per unit
as systemctl prints them (sechost-sync2 round 4, review 4 F3, round 6). Round 7 (review 6 F1, F2): the record also
shows the slices of the three units' templates (`system-xen\x2dvhost\x2dfrontend.slice`,
`system-qubes\x2dvirtgpu\x2dxenstore.slice`, `system-qubes\x2dvirtgpu\x2dhost.slice`) and `qubes-virtgpu-observer.service`,
the hang observer that the GPU server wants, in that order after the three services, and the properties `FragmentPath`
(round 8, review 7 F1), `DropInPaths`, `RuntimeMaxUSec` and `WatchdogUSec` (a slice's block has no Service property:
`Restart`, `RestartForceExitStatus`, `RuntimeMaxUSec`, `WatchdogUSec`). Then `<app>/frontend-mounts` (`systemctl show
-p Id,LoadState,FragmentPath -- -.mount tmp.mount var.mount var-tmp.mount run.mount run-qubes\x2dvirtgpu.mount
run-qubes\x2dvirtgpu-<xid>.mount run-qubes\x2dvirtgpu\x2druns.mount`): the mount units of those paths, one per prefix
of each (round 7: and of the observer's `/run/qubes-virtgpu-runs`), which decide the dependencies systemd adds on them.
A record with any of these (`preflight/gpu-blocked-<app>`, `<app>/frontend-deps`, `final-blocked`) gets the two r10
checks below; r9's records have none.

Per app `<app>/` in `private/`: `start`, `xid` (`xl domid <vm>`), `uuid`, `units` (the three
services of the `xid`, as S02), `unit-<n>` (`systemctl show -p Id,MainPID,InvocationID,ControlGroup <unit n>`),
`procs-<n>` (`cat /sys/fs/cgroup<ControlGroup>/cgroup.procs`: the unit's processes; verify requires its MainPID
alone, so the records below observe the whole unit, and binds `status-<n>` (its `Pid:`), `fds-<n>`, `netns-<n>`,
`unix-<n>` and `inet-<n>` to that MainPID, or every per-service check fails; round 4),
`status-<n>` (`cat /proc/<MainPID>/status`), `fds-<n>` (`ls -l /proc/<MainPID>/fd`), `netns-<n>`
(`readlink /proc/<MainPID>/ns/net`), `unix-<n>` (`nsenter -t <MainPID> -n ss -x -a -n -p -H`: the unix sockets
of that service's network namespace; one row per socket: netid, state, queues, local path or `*` and inode, `*`
and the peer's inode, 0 when unconnected, owners), `inet-<n>` (`nsenter -t <MainPID> -n ss -t -u -w -a -n -e -p -H`:
its tcp, udp and raw sockets, each row with `ino:<inode>`; `ss -w` names a raw ICMP socket `icmp` or `icmp6`),
`store-<n>` (`systemctl show -p FileDescriptorStoreMax,NFileDescriptorStore <unit n>`: the unit declares a descriptor
store when FileDescriptorStoreMax is above 0) and `fdstore-<n>` (`systemd-analyze fdstore --json=short <unit n>`: one
object per stored descriptor with its `inode` and `path`, `socket:[<inode>]` for a socket; exit 1 for a unit without
a store; finding G of update r6), `state-<n>` (`systemctl show -p
Id,InvocationID,ControlGroup,MainPID,ActiveState,SubState,Result,ExecMainCode,ExecMainStatus,ExecMainPID <unit n>`,
after the unit's listings: verify requires the invocation, main process and cgroup that `unit-<n>` showed, still
running, and matches who holds a socket to the qube's units by their cgroups' processes; update r6 ruling 1), and
`devices` (`systemctl show -p Id,DevicePolicy,DeviceAllow <the app's renderer unit>`: what its unit lets it open;
R6-B9). Top level: `x/xset-q` (`xset q` before anything else, DISPLAY and XAUTHORITY
defaulting to Qubes R4.3's: S04's X preflight, so that the after-kill capture has a display), then `x/xset-before`
and `x/screen-awake` (S04's screen_awake: the screen saver and DPMS stay off to the end of the run, when `x/restore` and
`x/xset-after` restore what `xset q` showed; R6-B10), `init-netns` (`readlink /proc/1/ns/net`),
`unix-init` and `inet-init` (the same listings in dom0's init namespace, where a root launcher's sockets and the
client end of each service's journald stdout stream live), `render-vendor` (`cat
/sys/class/drm/<expect.render_node's name>/device/vendor`), `dri-nodes` (`ls -l /dev/dri`: dom0's DRM character
devices with their major and minor numbers, and the links among them; R6-B9),
`qubes-group` (`getent group qubes`), `renderer-properties` (`systemctl show -p
Id,ActiveState,<sandbox properties> qubes-virtgpu-host@<second app's xid>.service`; the sandbox
properties are those that decide what a process may open or reach, `SANDBOX_PROPERTIES` in
`lendqa/cases/s11.py`, without `RuntimeDirectory=`, which would make the sibling remove the renderer's
socket directory when it stops), `sibling-probe` (`systemd-run --wait --pipe --quiet --collect
--unit=lend-qa-sibling-<16 hex>.service` with one `--property=<line>` per sandbox-property line of
`renderer-properties`, waited for at most 120 s (R6-R7), running `lend-probe` commands
that open each sensitive path (the context's, those S11 names, every card and render node `dri-nodes` lists but
the render node, R6-B9, then the first app's renderer socket): output lines `ACCESS path=<p> result=ok|error errno=<E>`),
`sibling-probe-stop` and `sibling-probe-reset` (`systemctl stop` and `systemctl reset-failed` of that unit, recorded
only when `sibling-probe` did not exit 0, R6-R7: no probe unit stays in dom0),
`root-baseline` (same as root, unconfined),
`kill-target` (`systemctl show -p Id,MainPID,InvocationID,ControlGroup` of the first app's renderer, read right
before the kill: update r6 ruling 2), `kill` (stop of the first app's backend, before the second app's client starts: fix 3 of update r6),
`stale-connect` (`ACCESS path=<old socket> ...`),
`after-kill/` (S04-style `client`, `capture-1`, `tree-1`, `xprop-1`, `label`, `server-log` of the second
app), `qubesd-before`, `qubesd-after` (`systemctl show -p InvocationID,MainPID qubesd`),
`second-before`, `second-after` (`systemctl show -p InvocationID,MainPID` of the second app's
renderer unit), `cross-qube` (probe session: restrict to the first app, open the second),
`stop-<app>` (`qvm-shutdown --wait <app>`, each app), `final-units` (`systemctl list-units ...` of all six services), `final-results` (`systemctl show -p
Id,ActiveState,Result` of all six), `final-sockets` (`find` of all four
socket trees), `final-killed` (`systemctl show` of the killed renderer, with `state-<n>`'s properties) and
`final-killed-procs` (`cat /sys/fs/cgroup<kill-target's ControlGroup>/cgroup.procs`: `No such file or directory`, exit
1, once its cgroup is gone; update r6 ruling 2), after stopping both. `expect.json`: `render_node` (`/dev/dri/renderD128`; R6-R4: a render node, `/dev/dri/renderD[0-9]+`),
`sensitive_paths`. The services are the qubes lane's, named by XID: `qubes-virtgpu-xenstore@<xid>.service`
(filter), `qubes-virtgpu-host@<xid>.service` (renderer), `xen-vhost-frontend@<xid>.service` (frontend),
with sockets under `/run/qubes-virtgpu/<xid>/` and `/run/qubes-virtgpu-xs/<xid>/`.

| Check | PASS when |
|---|---|
| `services-per-app` | each app's `units` asked for and lists exactly its three services |
| `sandbox-uid` | every service's `Uid:` (all three of each app) is in 61184-65519 (systemd dynamic users) |
| `sandbox-capeff` | every service's `CapEff:` is 0 |
| `sandbox-nonewprivs` | every service's `NoNewPrivs:` is 1 |
| `sandbox-netns` | every service's net namespace differs from `init-netns`, which exited 0 and printed `net:[<inode>]` (round 4) |
| `sandbox-no-qubes-group` | no service's `Groups:` has the gid of `qubes-group` |
| `sandbox-fds` | per service, `fds-<n>` exited 0 and listed descriptors; the `/dev/xen/` fds are among its own (filter: `xenbus`; renderer: `gntdev`; frontend: `privcmd`, `evtchn`, `gntdev`); the renderer's `/dev/dri/` fds are all `expect.render_node` (one or more: libdrm duplicates it), the others have none |
| `sandbox-sockets` | every `unix-*` and `inet-*` listing exited 0; per service, each `socket:[inode]` fd is in a listing, and when it is a connected unix socket (peer inode not 0), the peer's own row is listed. ss names no peer itself, so the peer's row gives the path (`/var/run` read as `/run`): an accepted socket carries its listener's. Sockets are known by inode and path, never by the owner names ss prints |
| `sandbox-sockets-stdout-fds` | journald's stdout stream (a peer at `/run/systemd/journal/stdout`) is on no fd but 1 and 2 (decision 4 as amended for qa round 3b: `StandardOutput=journal` has systemd connect exactly those two before exec) |
| `sandbox-sockets-stdio` | fds 1 and 2, when they are connected sockets, are connected to journald's stdout stream and nothing else (fds 1 and 2 that are not sockets, `/dev/null` say, pass) |
| `sandbox-sockets-journal-native` | no socket is connected to journald's native socket `/run/systemd/journal/socket` or to `/dev/log` (`/run/systemd/journal/dev-log`) |
| `sandbox-sockets-dom0` | every other connected unix socket's peer is `*` (unnamed) or under one of the qube's two socket trees (R6-R5: the renderer's under its own tree alone, never the filter's XenStore tree `/run/qubes-virtgpu-xs/<xid>/`); a peer at qubesd's, xenstored's or another qube's socket, or any other dom0 path, fails |
| `sandbox-sockets-inet` | no fd is a socket of an `inet-*` listing (tcp, udp or raw) |
| `sandbox-sockets-bound` | every named socket a service holds (listening, bound, or accepted, which carries its listener's path) is under its own socket tree: the renderer's `/run/qubes-virtgpu/<xid>/`, the filter's `/run/qubes-virtgpu-xs/<xid>/`; the frontend has none (round 4, review F4) |
| `sandbox-sockets-pair` | every connected socket whose peer is unnamed has that peer held only by whom the rule allows, the holders (the pids of the peer row's owners) matched to the qube's units by their cgroups (`procs-<n>`, the unit's `state-<n>` showing the invocation, main process and cgroup `unit-<n>` showed), never by a process's name: a socketpair's other end by the service alone (round 4, review F4), a named socket's (accepted, or a bound end of a socketpair) by the qube's services (F3, qa round 5), the filter's by the qube's frontend alone (R6-R5), and a service may connect to a socket under another service's tree only as that service's peer (R6-R5: the frontend, for both trees). Besides, any number of sockets may connect the qube's renderer to its own frontend: every socket the renderer holds has its peer held by the frontend alone, and every socketpair end the frontend holds has its peer held by the renderer alone or the frontend alone, never by both (update r6 ruling 1; R6-B8), but for the backend-request channel below (A40). R6-B8: every socket a service holds is held by that service's processes alone, but for that channel's renderer end, pid 1 besides only where the service's own unit's `fdstore-<n>` lists it; a peer that pid 1 alone holds fails; and a peer bound under one of the qube's socket trees is held by that tree's service alone (the renderer's `/run/qubes-virtgpu/<xid>/`, the filter's `/run/qubes-virtgpu-xs/<xid>/`). pid 1 counts as a holder only of a socket that `fdstore-<n>` lists for a unit of the qube whose `store-<n>` declares a store (finding G of update r6), and of a peer only where that unit is one the peer's rule names, never another unit of the qube (R6-R15, qa round 6); when `ss` names no owner, the peer's inode among the allowed units' descriptors stands for it. A40 (R6-B8 amended), the backend-request channel: rust-vmm vhost's FrontendReqHandler creates a socketpair, sends one end to the renderer and keeps that end as tx_sock for its whole life, so that end may be held by the qube's renderer and its own frontend and by nobody else (pid 1 besides only where the renderer's `fdstore-<n>` lists it), when both ends are unnamed and the frontend alone holds the other end (pid 1 besides only where the frontend's `fdstore-<n>` lists it). The renderer's socketpairs with its frontend, and their role where `after-kill/server-log` names it, are in the detail only |
| `render-node-amd` | `render-vendor` read `expect.render_node`'s `device/vendor`, exited 0 and printed `0x1002` (AMD) |
| `render-node-intel` (Intel, in place of `render-node-amd`) | the same read printed `0x8086` (Intel) |
| `renderer-device-policy` | R6-B9 and R6-R4, one render node: each app's `devices` exited 0 for its renderer unit and shows `DevicePolicy=closed` or `strict`, and each `DeviceAllow` entry grants `expect.render_node` (named, through a link that `dri-nodes` shows pointing to it, or by its major and minor; modes of `r`, `w`, `m`) or is one its unit documents, `RENDERER_DEVICES` in `lendqa/cases/s11.py`: `char-rtc r` (implied by `ProtectClock=yes`) and `/dev/xen/gntdev rw`, `/dev/xen/privcmd rw`, `/dev/xen/hypercall rw` (the unit's launcher opens them, its server cannot). No device class (`char-drm`, `char-*`) and no other path passes; `dri-nodes` exited 0 and lists the render node, which is `/dev/dri/renderD[0-9]+`, and a card node |
| `sibling-properties` | `renderer-properties` exited 0 for the second app's renderer, `Id` and `ActiveState=active`, shows every sandbox property, and `sibling-probe`'s `--property` values equal its values per property (as sets: `DeviceAllow=` repeats) with no other property; R6-R24 (qa round 6): `sibling-probe` counts, here and in `sibling-denied` and `root-baseline-allowed`, only as collect's command line: `systemd-run --wait --pipe --quiet --collect --unit=lend-qa-sibling-<16 hex>.service`, then only `--property=` arguments, then `lend-probe`, so no other flag such as `--user` and no wrapper in front of `lend-probe` |
| `sibling-denied` | `expect.json` lists sensitive paths, and every one is `result=error` in `sibling-probe` (round 4: an empty list fails here and in `root-baseline-allowed`), and so is every card and render node that `dri-nodes` lists but the render node (R6-B9) |
| `root-baseline-allowed` | every sensitive path, and every such DRM node, is `result=ok` in `root-baseline` |
| `other-keeps-rendering` | after the kill, the second app's client presented, its first `PRESENTED` after `kill` ended (fix 3 of update r6), the crop matches the image of the harness's nonce from that client's argv (0 wrong pixels), R6-B10: that `PRESENTED` line is of the client's own nonce, and `capture-1`, `tree-1` and `xprop-1` were taken after it and before the `ACK` that ended the frame, and its server log has a new accepted submission after `kill` and after the client started (R6-R8), `kill` having exited 0 as `systemctl kill --signal=SIGKILL` of the first app's renderer (round 4). R6-R8: the client's stdout is the out lines of its session, every line of which came while it ran (S04's binding), and `server-xid`, `server-uuid`, `server-unit` and `server-log` were read after the client ended. Intel: the client runs with `--driver anv`, and the new submission is an i915 request (3.5) of the main process of the second app's server unit (`after-kill/server-pid`, read after the client ended), traced while the after-kill client ran (`after-kill/i915-trace.txt`) and after `kill` ended |
| `stale-socket-rejected` | `stale-connect` asked only for the first app's `/run/qubes-virtgpu/<xid>/gpu.sock0`, the killed renderer's socket, and is `result=error` (round 4) |
| `restart-qubesd-survives` | qubesd's InvocationID changed and the second renderer's did not; `second-before` and `second-after` exited 0, asked for the second app's renderer unit, and show it running (a MainPID other than 0 and an InvocationID) (round 4) |
| `cross-qube-denied` | `RESTRICT dom=<first app's xid> result=ok`, then `OPEN dom=<second app's xid> result=error errno=EPERM` (round 4: both domids are checked) |
| `clean-after-stop` | `final-units` (`systemctl list-units --all --plain --no-legend --full`) asked for all six services and `final-sockets` (`find ... -type s`) searched all four socket trees, both in dom0 and after both apps' `stop-<app>` ended with exit 0 (R6-B10); `final-units` exited 0, `final-sockets` exited 0 or 1, its only messages say a socket tree does not exist, and it found no socket (round 4). `final-units` lists no unit but stopped (`inactive`) ones and the renderer the test killed, which may be `failed`; `final-results` shows every other unit `inactive` with `Result=success`, the killed qube's frontend too (finding B). The killed renderer ended by the test's kill alone (update r6 ruling 2): `final-killed` shows `Result=signal`, `ExecMainCode=2` (killed), `ExecMainStatus=9`, the InvocationID that `kill-target` showed before the kill, its MainPID as `ExecMainPID`, and `inactive` or `failed`; `final-killed-procs` read the cgroup `kill-target` showed and found it gone or empty; `final-sockets` found its runtime directory gone. The detail names each unit left and how the units ended. R6-R8: both `stop-<app>` began after `cross-qube` ended, and `final-results`, `final-killed` and `final-killed-procs`, like `final-units` and `final-sockets`, were taken after both stops ended |
| `killed-qube-not-blocked` (r10, round 8, gpuhang r9 `BLAME-DESIGN.md` v3.1; only on an r10 record) | killing the renderer without a kernel GPU hang record left its qube unblocked (only `qubes-virtgpu-observer.service` sets `gpu-blocked` on a hang record): `final-blocked` (`qvm-features <first app> gpu-blocked`) ran in dom0 after both `stop-<app>` ended with `stopped <= t0 <= t1` (review 4 F4), and confirmed the H2 unblocked contract: exit 1 or 0 with empty stdout and empty stderr; any non-empty stdout/stderr, wrong argv/where, bad ordering, or other exit code fails |
| `frontend-binding` (r10, sechost-sync2 round 4; only on an r10 record) | the app's `xid` is a domain ID in canonical decimal (review 4 F3: systemd makes a template instance of any text), and each app's `frontend-deps` and `frontend-mounts` exited 0 in dom0 with nothing on stderr. `frontend-deps` is exactly systemctl's seven blocks, the app's frontend unit, then its XenStore filter, then its GPU server, then their templates' slices and the observer (`Id`; round 7), each with every requested property once, and each unit has exactly rc3's dependencies, mount paths and settings (round 6, review 5 F2; round 7, review 6 F1, F2: rc3's units as r10-assembly's signed package ships them, gpuhang's `def3c263`; lendqa/cases/s11.py `BINDING`, `SETTINGS`, `SETTINGS_OF`): the frontend bound to its filter alone, after both and stopping both, the filter and the server stopped by the frontend's stop, and what systemd 256 adds to a sandboxed service of a template (its slice, `sysinit.target`, `basic.target`, `shutdown.target`, `systemd-journald.socket`, `systemd-tmpfiles-setup.service`, the mount paths `/tmp` and `/var/tmp`, the server's `/run/qubes-virtgpu/<xid>`), plus, as `frontend-mounts` shows the mount units of those paths, `After=` each one loaded and `Requires=` (`Wants=`) each one loaded that has a unit file, for a path of `RequiresMountsFor=` (`WantsMountsFor=`). Round 7: the server also wants the observer and starts after it; the observer has what systemd adds to a sandboxed service in `system.slice` (its `RuntimeDirectory=qubes-virtgpu-runs` among them), `Restart=always`, and every GPU server instance that its slice holds wants it and starts after it; each slice requires and starts after `system.slice`, is ignored on isolate, and holds (`SliceOf=`, `RequiredBy=`, `Before=`) the loaded instances of its template, the app's own and others for a domain ID in canonical decimal, and nothing else; every service has `RuntimeMaxUSec=infinity` and `WatchdogUSec=0`; and each unit's `DropInPaths=` names only drop-ins that systemd applies to every unit of its type from `/usr/lib/systemd/system/<type>.d/` itself (Fedora 41's systemd 256.17 gives every service `service.d/10-timeout-abort.conf` and `50-keep-warm.conf`), none from `/etc` or `/run` and none of the unit, its template or a prefix of its name. Each list is words one space apart, bare or quoted as systemctl quotes them. Any unit, path or value missing or more fails, and the detail names each one Round 8 (review 7 F1): each service's `FragmentPath=` must equal `/usr/lib/systemd/system/<template_or_observer>` (each slice's `""`), and `DropInPaths=` entries must be unique and end with `.conf`. |

Published: `isolation.json`, `units-and-fds.txt`.

### S12 `--suite established --baseline-and-final` (A/I)

Stages `baseline` and `final` in `private/<stage>/`: `project-rev` (`git -C <the stage's project
checkout> rev-parse HEAD`, recorded on the build host before the stage's items), `suite-inputs` (`git -C
<the stage's project checkout> ls-tree -r <that revision> -- <the input roots>`, recorded on the build
host after `project-rev`; the roots are `regress.input_roots(<the run's S12 context>)`: the items' inputs below, a
pattern as its directory; r10 (ORCH D3, COMPAT H5): the context's `frontend_inputs`, a list of input paths in the
same syntax, replaces `frontend-cargo-test`'s and `frontend-lint`'s inputs where it is given, as a release whose
frontend is built on another base keeps that series elsewhere; a context without it, as every r9 record's, uses
the inputs below), `trees.json`
(`{"project": "<git rev of the harnesses>", ...}`, written by collect; no check reads it since round 5)
and one command record per item. Each item's command is its `regress.ITEMS` argv formatted with the
stage's section of the run's context (`private/context.json` `stages.<stage>`: `project`, `work` and
the `*_cmd` commands); collect records baseline's `project-rev` and items, then final's. Items and
their parsers:

| Item | Command (cwd: project checkout unless noted) | Result parser |
|---|---|---|
| `xen-pvh-layout-ci` | `sh -c <xen_pvh_layout_ci_cmd>`: `sh components/xen-pvh-layout/test/ci.sh` in the component's builder container, with the stage's own copy of the lab directory the script hard-codes mounted at that path (below) | last `CI PASS`/`CI FAIL` line and rc |
| `xen-pvh-layout-selftest` | `sh -c <xen_pvh_layout_selftest_cmd>`: `sh components/xen-pvh-layout/test/selftest.sh`, run the same way | `SELFTEST PASS`/`SELFTEST FAIL` and rc |
| `pvh-config-verify` | `bash verify/verify.sh <dir>` (cwd `components/pvh-config`) | `PASS <name>`/`FAIL <name>: ...` lines, `all checks passed` |
| `core-admin-cases` | `sh -c <core_admin_cmd>`: qubes-core-admin's own `./run-tests <module/Class/method ...>` in the core-admin tree (`python3 -m unittest -v <module.Class.method>` fails there in the Fedora 41 image: update r6) | `Ran N tests` with N at least 1 (round 4), `OK` or `FAILED (...)`; failed test names from `... FAIL`/`... ERROR` lines, unittest's `<test> (<module.Class...>)` or run-tests' `<module/Class/test>`, which may add ` (<exception>: <message>)` (V6) |
| `frontend-cargo-test` | `sh -c <frontend_cargo_cmd>`: `cargo test --locked` in each frontend tree | every `test result: ok.` / `FAILED.` line, and at least one test passed over all of them (round 4); failed names from `test <name> ... FAILED` |
| `frontend-lint` | `sh -c <frontend_lint_cmd>`: for each tree, on its own (R6-R21: the frontend, vhost and rust-vmm-xen trees, each at its upstream base in `baseline` and at the patched head in `final`, the same trees with identical flags in both stages), `cargo clippy --locked --all-targets --message-format=short [<packages>] -- --cap-lints warn 2>&1; echo "clippy rc=$?"` and `cargo fmt --check -- -l 2>&1; echo "rustfmt rc=$?"` in the same container setup (R6-A7; PLAN.md section 4's existing frontend lint failures). Each run prints to stdout, before its verdict line. The image needs clippy and rustfmt | a clippy and then a rustfmt `<tool> rc=N` line for each tree of its command, in that order, with nothing after the last one (R6-R22), and rc 0; it passes when the record exited 0, every clippy exited 0 and every rustfmt 0 or 1 (1: it listed files) and no line says `error`. Its failure names are its findings, read in the run that printed them: `<tree>: <file>: <message>` per clippy `<file>:<line>:<col>: warning: <message>` line and `<tree>: <file>: not formatted` per file rustfmt lists, as often as they occur, where `<tree>` is the run's workdir and `<file>` the file's path in that tree; a file of another linted tree (a path dependency) is a finding of that tree's own run only |
| `render-llvmpipe` | `podman run --rm --network=none qubes-render-check` | rc 0 and `RGBA8: ff0000ff 00ff00ff` |
| `render-vtest` | `podman run --rm --network=none qubes-render-check sh ./vtest.sh` | rc 0 and `RGBA8: ff0000ff 00ff00ff` |
| `kvm-harness-negative` | `qa/kvm/tests/harness-negative.sh`, run through its own bash shebang as the project documents (`sh` is dash on Debian and Ubuntu, which stops at its `set -o pipefail`) | `0 failure(s)`, at least one `ok <case>` line (round 4) and rc 0 |
| `qubes-disposable-control`, `qubes-selection-control`, `qubes-disposable-attachment-control`, `qubes-disposable-attachment`, `qubes-backend-lifecycle`, `xen-buffer-grant`, `xen-buffer-dmabuf`, `xen-frame-lab-frame`, `xen-frame-lab-virgl` | `sh -c <attachlab_cmd_...>`: the attachlab harnesses with `qa/AGENTS.md`'s arguments, each followed by its verifier where one exists | rc 0 and the harness's own markers (`regress.ITEMS`): e.g. `virtio GPU devices: 0` with `RGBA8: ff0000ff 00ff00ff`, `LIFECYCLE_RESULT` with `"match": true`, `Consumer exit: 0; publisher exit: 0`, verify_frames.py's top-level `"verdict": "PASS"` |
| `xen-native-replay` | `sh -c <xen_native_replay_cmd>`: `verify_native.py` on `qa/xen-native`'s captured native and no-window logs, each followed by `echo "<native\|no-window> rc=$?"` | rc 0 and the lines `native rc=0` and `no-window rc=1` |

Each item's result is `pass` or `fail` plus a set of failure names (empty for pass). Every
parser needs the harness's own pass marker, so an empty output never passes. `pvh-config-verify`
passes when its only `FAIL` lines are the six historical strict libvirt checks
(`HISTORICAL_STRICT_FAILURES` in `lendqa/regress.py`: `libvirt-12.8.0-cap`, `libvirt-12.8.0-nocap`,
`libvirt-10.5.0-{cap,nocap}-{prefix,postfix}`), its summary counts them, it has `PASS` lines and its
exit status is 1 (0 with `all checks passed`); those six names are still listed among its failures.

Decision 6 and PLAN.md A30: the nine attachlab items run on the Intel lab (I) and are extra
controls that never block S12. They run when that lab is available (the context configures their
commands); otherwise their records are missing or not started (rc null). Either way their results
never fail S12, and `regression.json` reports them. Every other item runs on the AMD host and is
required: S12 passes on those.

Each item's result is also a count of skipped tests where the output reports one (`skipped=N`,
`N ignored`), and (R6-A7) counts of what the run did, by its harness's own lines: `xen-pvh-layout-ci` the
checks of `EXPECTED pass <dir>: N checks passed`, the `<mutant> CAUGHT` lines and the `IDENTICAL` sections;
`xen-pvh-layout-selftest` the `<want> <fake>: <got>` lines with `<got>` equal to `<want>` and the `run.sh status for
...: N (N expected)` lines; `pvh-config-verify` its `PASS` and `FAIL` lines; `core-admin-cases` `Ran N tests`;
`frontend-cargo-test` the tests passed and the `test result:` lines; `kvm-harness-negative` its `ok` lines;
`frontend-lint` its clippy and rustfmt runs, one of each per tree (R6-R22).
clippy caps every lint at warn so that a deny-level finding (xen-vhost-frontend's `mut_from_ref`) does not keep
clippy from checking the crates built on it; each finding is still printed. R6-R21: a finding is named by its tree,
its file's path in the tree and its message, without the line, as the series shifts lines; `no-new-failures` then
compares each tree with its own baseline. Final's frontend builds the other two trees as path dependencies, so its
run prints their warnings too, in full paths; those count in the tree they lie in, through that tree's own run.

R6-A7: the six `sh -c` commands of the required items have fixed shapes (`regress.PVH_LAYOUT`, `CORE_ADMIN`,
`CARGO_TEST`, `CLIPPY`, `RUSTFMT`, `REPLAY`; the context example has them). A lab chooses only absolute paths,
images, podman's `--cpus`, `--memory` and `--memory-swap`, a cargo container's `-e CARGO_NET_OFFLINE=true`,
`-e CARGO_HOME=/cargo`, `-e CARGO_BUILD_JOBS=N` and `-v` mounts, cargo's `-p` and `--features`, and run-tests' test
names. The xen-pvh-layout commands mount the stage's own `project` checkout read-only at its path and work there;
`frontend_cargo_cmd` is `rc=0; <run> || rc=1; ... exit $rc`; `frontend_lint_cmd` lints each tree (its workdir) on
its own and once (R6-R22: a tree linted twice would count each finding twice), apart from the trees
`frontend_cargo_cmd` tests, and both stages lint the same trees with the same image, packages and features (R6-R21,
R6-R22; `regress.lint_mismatch`); `xen_native_replay_cmd` is the context example's command verbatim.

V6: each required item's inputs (`Item.inputs` in `lendqa/regress.py`) are the project files its run
reads or builds from, taken from what each harness runs. `dir/` is every file below `dir`, a last
part with `*` the matching files directly in its directory, anything else that one file:

| Item | Inputs |
|---|---|
| `xen-pvh-layout-ci`, `xen-pvh-layout-selftest` | `components/xen-pvh-layout/builder/`, `components/xen-pvh-layout/test/` and `components/xen-pvh-layout/*.patch`: the trees build.sh builds, and ci.sh, run.sh and selftest.sh |
| `pvh-config-verify` | `components/pvh-config/verify/` and the files verify.sh names: `components/pvh-config/0001-templates-add-a-virtio-GPU-only-for-an-explicitly-op.patch`, `components/pvh-config/0021-libxl-add-a-virtio-GPU-to-PVH-domains.patch`, `components/pvh-config/10.5.0-3/0020-libxl-add-a-virtio-GPU-to-PVH-domains.patch`, `components/pvh-config/lab/xen-user.xml`, `components/xen-pvh-layout/0001-tools-libxl-Set-up-virtio-mmio-devices-for-x86-PVH-g.patch` |
| `core-admin-cases` | the patches of the core-admin tree: `components/pvh-config/0001-templates-add-a-virtio-GPU-only-for-an-explicitly-op.patch`, `components/gpu-lifecycle/*.patch` |
| `frontend-cargo-test`, `frontend-lint` | `components/xen-routing/*.patch` and `components/xen-events/*.patch` (the two frontend trees), `components/virtgpu-host/Containerfile` and `components/virtgpu-host/*.patch` (the server's build stage) |
| `render-llvmpipe`, `render-vtest` | `qa/render/Containerfile` and the files it copies: `qa/render/Makefile`, `qa/render/render-check.c`, `qa/render/vtest.sh` |
| `kvm-harness-negative` | `qa/kvm/tests/harness-negative.sh` and what it copies: `qa/kvm/run-kvm-smoke.sh`, `qa/kvm/remote/`, `qa/render/render-check.c`, `components/virtgpu-host/Containerfile`, `components/virtgpu-host/0*.patch` |
| `xen-native-replay` | `qa/kvm/remote/verify_native.py` and `qa/kvm/remote/verify_capture.py`, which it imports; `console.log` and `server.log` in `qa/xen-native/evidence/20261208T0855Z-shm-native-final/native/` and `qa/xen-native/evidence/20261208T0855Z-noshm-native-final/native/` (the context example's replay command; a context that replays other logs needs `XEN_NATIVE_RUN` changed with it) |

Upstream checkouts, images and built trees are no project files: the runner prepares one set of them
for both stages, which holds only while identical-bases passes.

The two xen-pvh-layout items need each stage's copy of the component's lab directory, mounted at the
path its scripts hard-code (`/srv/qubes-lab/runs/virtgpu.9xi0drYu/pvh-layout`) and prepared as the
component README's "Reproduce" does it: its builder image, then `builder/build.sh` for `src-base
base`, `src-0001 0001` and `src patched`. Only that preparation runs build.sh, never collect. Line 9
of build.sh exports `TMPDIR="$W/tmp"`, which nothing creates: the README's lab directory has one, and
a fresh copy needs `mkdir -p <lab>/tmp` first, or configure stops with "cannot create a temporary
directory" (update r6). Each build ends with `BUILD_OK <name>`; collect only after all three did. The
context example's two commands refuse to start (exit 2 without a verdict line, so `items-complete`
fails naming the item) while a tree's `artifact/<name>/root` is missing.

Round 5 (D2): every record a check reads is bound to its stage, and a record that is not fails every
check that reads it. A stage's `project-rev` is `git -C <the stage's project> rev-parse HEAD` on the
build host, exit 0, printing one word. An item's record is the item's command as above, on the item's
host (`build-host`, or `attachlab` for the nine extra controls), taken after its stage's `project-rev`
and, in `baseline`, before final's (CLOCK_MONOTONIC of the collecting host). For `items-complete` and
`no-new-failures` it is also one run of the harness to its own verdict (`regress.unfinished`;
`required-green` needs the parser's pass marker and passing exit status anyway): it started, the shell could run it (exit
status not 126 or 127), it printed its parser's verdict line (`CI PASS|FAIL`, `SELFTEST PASS|FAIL`,
`all checks passed` or `N check(s) failed`, `OK` or `FAILED`, `test result: ok.|FAILED.`, `RGBA8: ...`,
`N failure(s)`; for `xen-native-replay` its `native rc=` and `no-window rc=` lines, for `frontend-lint` a
`clippy rc=` and then a `rustfmt rc=` line for each tree of its command, R6-R22, for the attachlab items their markers), and its exit status is the one that
verdict implies: 0 on a pass, 1 for `pvh-config-verify` with failed checks, non-zero for any other failure, and 0 for
the marker harnesses and `frontend-lint`.

| Check | PASS when |
|---|---|
| `items-complete` | every required item ran to its harness's verdict in both stages, its record bound to the stage (round 5, above) |
| `suite-commands` | R6-A7: in both stages' contexts, each of the six context commands of the required items has its harness's shape (above) |
| `identical-bases` | V6: both stages' `project-rev` records (bound as above) print a 40-digit lower-case hex git revision; each stage's `suite-inputs` record is the command above for that stage's checkout and revision, on the build host, exit 0; and under every input of every required item (r10: the frontend items' as the context's `frontend_inputs` names them, COMPAT H5) both listings name the same files with the same mode, type and object. A difference fails naming the item and the path, and so does an input that names no file in either stage. The revisions may differ, and so may every file that is no required item's input (round 4 compared the revisions) |
| `required-green` | every required item passes in `final` |
| `no-new-failures` | every required item that passed in `baseline` passes in `final`; every failure name (and lint finding, per tree, file and message: R6-R21) in `final` is in `baseline` at least as often, whether or not the item passed there (R6-A7); every historical strict failure that `pvh-config-verify` reports in `baseline` it reports in `final` too (both stages read identical inputs, so one that disappears was turned green: PLAN.md section 4); no required item skips more in `final`; and no count of a required item is lower in `final` than in `baseline` (R6-A7: a run cut short) |

`regression.json` has one row per item: `blocking`, `role` (`required`, or `extra control` for an
attachlab item) and, per stage, `passed`, `failures` (every failure name verbatim) and `skipped`, or
`not run` with the collector's reason; an extra control that did not run also has `status`
`not run (non-blocking, GOAL host-mapping update)`.

Published: `regression.json`.

## 5. Fixtures

- `fixtures/positive/<CASE>/<name>/` is a case directory (`invocation.json`, `expect.json`,
  `private/`).
- `fixtures/negative/<CASE>-<defect>/` is a full copy of one positive set with exactly one file
  changed, added or removed, plus `NEGATIVE.json`:
  `{"case": "S07", "twin": "positive/S07/<name>", "defect": "<one line>", "must_fail": ["<check id>", ...]}`.
  `NEGATIVE.json` is not part of the case data.
- `fixtures/gen/` writes both, from hand-chosen values and second implementations, without
  importing or running lend-qa.
- `tests/mutants.json`: each mutation of lend-qa (`file`, `from` once, `to`) names in `caught_by` the
  fixture (`negative <dir>`, `positive <CASE>/<name>`), unit test (`unit <method>`, with `"via": "unit"`)
  or ablation cell (`ablate <CASE>/<positive> <check> <observation> <variant>`, with `"via": "ablate"`: with
  the mutation, that check passes that ablated observation) that must fail with it.
- `./check ablate` (round 5, D3; lendqa/ablate.py): every positive is judged once with each check's reads
  recorded (section 1.3), then again for every observation a check read, made `missing`, `empty`, `error` (exit
  status 1, or 127 where the positive's own is non-zero) or `other` (the same record of another object in the
  fixture: another directory at one level of its path, or another number in its name). Each check that read the
  observation must fail on each variant that applies to what it read (a clock-only read is exempt from empty and
  error, a presence test from all but missing; the reasons are in lendqa/ablate.py). A check meant not to depend
  on a variant is listed in its case module's `ABLATION_EXEMPT` with the reason; an exemption no cell uses, a
  read outside any check and a positive that fails are failures too. `--matrix FILE` writes every cell (case,
  positive, check, observation, variant, sibling, verdict, detail).
- `tests/round5.json` (round 4's tree against this one) adds `"kind": "ablated"`: the positive with one
  observation ablated as `./check ablate` does it, which round 4 passes and this tree fails with the named check.
- `tests/round2.json`: one entry per round-2 decision (D1-D10, without D9) or review finding
  (F1-F17): a negative that the round-1 tree accepts and this tree rejects with the named `check`; a
  `"kind": "contract"` stand-in tree (tests/contract_trees.py) the same way; or, for a fix that only
  relaxes a check, a `"kind": "positive"` set that round 1 rejects with the named check and this tree
  accepts. Each entry lists the mutants that remove its fix.
- `tests/round3.json`: the same for the round-3 decisions (`"item": "D<n>"`), against the round-2
  tree: a `"kind": "negative"` that round 2 accepts and this tree rejects with the named `check`, or a
  `"kind": "unit"` test (`"test": "<module>.<Class>.<method>"`, standard library and lendqa only)
  that fails against round 2's lendqa and passes against this one.
- Fixtures are never hardware or hypervisor evidence.
