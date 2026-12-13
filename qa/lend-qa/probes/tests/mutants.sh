#!/bin/bash
# Show that the probe unit tests can fail: apply each one-line mutation to a scratch copy of probes/,
# run `make check` in the build image, and require the named test to fail. Runs on the build host.
set -euo pipefail
src=$(cd "$(dirname "$0")/.." && pwd)
image=${LEND_QA_PROBE_IMAGE:-localhost/lending-qa-probes:f41}
cpus=${LEND_QA_PROBE_CPUS:-6} memory=${LEND_QA_PROBE_MEMORY:-12g}
bad=0

mutate() { # ID FILE FROM TO TEST
    local id=$1 file=$2 from=$3 to=$4 test=$5 work rc
    work=$(mktemp -d)
    cp -r "$src"/. "$work"
    python3 - "$work/$file" "$from" "$to" <<'PY'
import sys
path, old, new = sys.argv[1:]
text = open(path).read()
assert text.count(old) == 1, f"{old!r} occurs {text.count(old)} times in {path}"
open(path, "w").write(text.replace(old, new))
PY
    set +e
    podman run --rm --network=none --cpus "$cpus" --memory "$memory" -v "$work":/src:Z -w /src "$image" \
        sh -c 'make -s clean >/dev/null && make -s check' > "$work/out.txt" 2>&1
    rc=$?
    set -e
    if [ "$rc" -ne 0 ] && grep -qx "FAIL $test" "$work/out.txt"; then
        echo "PASS mutant $id ($file: '$from' -> '$to'): make check exit $rc, failing test $test"
    else
        echo "FAIL mutant $id: test $test did not fail (make check exit $rc)"
        bad=1
    fi
    rm -rf "$work"
}

mutate parse-max common.c "|| v > max)" "|| v > max * 2)" pages-too-many
mutate slot-add-flags probe_lend.c "rw ? PRIVCMD_LEND_F_WRITE : 0" "rw ? 0 : PRIVCMD_LEND_F_WRITE" slot-add-rw-struct
mutate slot-del-op probe_lend.c ".op = PRIVCMD_LEND_SLOT_DELETE" ".op = PRIVCMD_LEND_SLOT_ADD" slot-del-zeroes
mutate pattern-shift common.c "<< 16 | w" "<< 15 | w" pattern-word
mutate e820-type guest_window.c 'strcmp(type, "Reserved") == 0 && ' "" e820-system-ram-is-not-window
mutate threads-zero lend-guest.c "|| c == 0 " "" usage-threads-zero
mutate run-sliced-base-zero guest_run.c "uint64_t base = c->sliced ? t->id * span : 0;" "uint64_t base = 0;" \
    run-sliced-gives-each-thread-its-own-slice
mutate run-unsliced-prints-first-only guest_run.c "if (!c->sliced || seq == 0 || gen < 0 || stale) {" \
    "if (seq == 0 || gen < 0 || stale) {" run-unsliced-every-thread-reads-every-page
mutate run-sliced-remainder-unchecked lend-guest.c "if (sliced && b % c != 0)" "if (0)" \
    usage-run-sliced-pages-not-a-multiple-of-threads
mutate readback-no-pages probe_mem.c "pages = b->pages;" "pages = b->pages * 0;" truncate-readback
mutate gpu-use-ctx-free probe_gpu.c ".op = AMDGPU_CTX_OP_FREE_CTX" ".op = AMDGPU_CTX_OP_ALLOC_CTX" gpu-use-sequence
mutate gpu-nop-count probe_gpu.c "LQ_PKT3_NOP(dwords - 2)" "LQ_PKT3_NOP(dwords - 1)" gfx-nop-ib
mutate hcall-window-read guest_hcall.c "memcpy(before, scratch, sizeof before);" \
    "memcpy(before, ram ? scratch : window, sizeof before);" hcall-window-untouched-copy-in
mutate hcall-ram-populate-first guest_hcall.c "step(h, fd, LQ_XENMEM_decrease_reservation, gfn, order) == 1" \
    "step(h, fd, LQ_XENMEM_populate_physmap, gfn, order) == 1" hcall-ram-decrease-first-populate-2m
mutate hcall-extents-folded guest_hcall.c "(uintptr_t)&r, 0);" "(uintptr_t)&r, 0) == 1 ? 0 : -EINVAL;" \
    hcall-window-zero-extents
mutate hcall-steps-folded guest_hcall.c '"populate", h->rc);' '"populate", h->rc == 1 ? 0L : h->rc);' \
    hcall-ram-extents-per-step
mutate hcall-setup-as-rc guest_hcall.c 'fprintf(out, " setup=%s", h.setup);' 'fprintf(out, " rc=-%d", h.err);' \
    hcall-setup-open-marked
mutate hcall-setup-exit-0 guest_hcall.c "return h.setup ? 1 : 0;" "return 0;" hcall-setup-pagemap-marked
mutate hcall-copy-in-normalized guest_hcall.c "(uintptr_t)(target + LQ_COPY_IN_OFFSET), 0);" \
    "(uintptr_t)(target + LQ_COPY_IN_OFFSET), 0) > 0 ? 0 : -EINVAL;" hcall-copy-in-ram-count
mutate rounds-await probe_more.c "if (wait && !s.err && k + 1 < count)" "if (false && wait && !s.err && k + 1 < count)" \
    rounds-await-resident
mutate foreign-setup-unnamed probe_lend.c 'fprintf(p->out, " setup=mmap");' '' foreign-setup-mmap
mutate foreign-frame-err-dropped probe_lend.c '" rc=%d frame_err=%d", -err, page_err);' \
    '" rc=%d frame_err=%d", -err, 0);' foreign-frame-error
mutate s10-create-back s10-domctl.c "#define S10_DOMCTL_CREATE 0" "#define S10_DOMCTL_CREATE 1" \
    s10-domctl-set-target-symbols-only
mutate read-zeros-as-ones lend-guest.c "all_ones &= words[k] == UINT64_MAX;" "all_ones &= words[k] == 0;" \
    read-classifies-pages
mutate peer-form-unreachable lend-guest.c 'if (argc == 5 && strcmp(argv[4], "window") && strcmp(argv[4], "ram") && peer_op(argv[2]) >= 0)' \
    'if (0)' usage-peer-gfn-32
mutate peer-gfn-64-grant lend-guest.c 'strcmp(peer_ops[op], "foreign-map") ? UINT32_MAX : LQ_MAX_GFN' 'LQ_MAX_GFN' \
    usage-peer-gfn-32
mutate peer-privcmd-unchecked guest_hcall.c 'setup_failed(h, "privcmd", (int)-rc);' '(void)rc;' peer-privcmd-restricted
mutate peer-target-unchecked guest_hcall.c 'setup_failed(h, "target", (int)-rc);' '(void)rc;' peer-no-target
mutate peer-entry-domid guest_hcall.c 'e->domid = self;' 'e->domid = (uint16_t)dom; (void)self;' peer-grant-map-window
mutate peer-entry-writable guest_hcall.c 'uint16_t flags = LQ_GTF_permit_access | LQ_GTF_readonly;' \
    'uint16_t flags = LQ_GTF_permit_access;' peer-grant-map-window
mutate peer-entry-kept guest_hcall.c '__atomic_compare_exchange_n(&e->flags, &flags, 0, false,' \
    '__atomic_compare_exchange_n(&e->flags, &flags, flags, false,' peer-grant-map-window
mutate peer-busy-ignored guest_hcall.c 'if (__atomic_load_n(&e->flags, __ATOMIC_ACQUIRE)) {' 'if (0) {' peer-grant-ref-busy
mutate peer-unmap-skipped guest_hcall.c 'if (p->h.rc == 0 && m.status == LQ_GNTST_okay) {' 'if (0) {' \
    peer-grant-map-ram-unmapped
mutate peer-hole-unfilled guest_hcall.c 'long rc = reserve(fd, LQ_XENMEM_populate_physmap, own, 0);' 'long rc = 1;' \
    peer-grant-map-window
mutate peer-copy-raw-frame guest_hcall.c '.flags = LQ_GNTCOPY_source_gref };' '.flags = 0 };' peer-grant-copy
mutate peer-status-folded guest_hcall.c 'fprintf(out, " status=%d", p.status);' 'fprintf(out, " status=0");' \
    peer-grant-map-window
mutate peer-frame-err-dropped guest_hcall.c 'fprintf(out, " rc=%ld frame_err=%d", p.h.rc, p.frame_err);' \
    'fprintf(out, " rc=%ld frame_err=%d", p.h.rc, 0);' peer-foreign-map-window
mutate peer-setup-exit-0 guest_hcall.c 'return p.h.setup || p.cleanup ? 1 : 0;' 'return p.cleanup ? 1 : 0;' peer-no-target
mutate peer-cleanup-exit-0 guest_hcall.c 'return p.h.setup || p.cleanup ? 1 : 0;' 'return p.h.setup ? 1 : 0;' \
    peer-populate-undone
mutate peer-hole-left-after-busy-entry guest_hcall.c 'if (map && !(p.cleanup && strcmp(p.cleanup, "unmap") == 0)) {' \
    'if (map && !p.cleanup) {' peer-hole-refilled-after-busy-entry
mutate hcall-ram-2m-thp guest_hcall.c 'int huge = order ? MAP_HUGETLB | MAP_HUGE_2MB : 0;' 'int huge = 0;' hcall-ram-2m-hugetlb
mutate hcall-ram-4k-hugetlb guest_hcall.c 'int huge = order ? MAP_HUGETLB | MAP_HUGE_2MB : 0;' \
    'int huge = MAP_HUGETLB | MAP_HUGE_2MB;' hcall-ram-4k-not-hugetlb
mutate hcall-ram-2m-setup-mmap guest_hcall.c 'setup_failed(h, order ? "hugepage" : "mmap", errno);' \
    'setup_failed(h, "mmap", errno);' hcall-ram-2m-no-hugepage
mutate check-bad-word-of-word-0 lend-guest.c 'first_bad_word = word;' 'first_bad_word = page[0];' check-first-bad-word
echo "$([ $bad -eq 0 ] && echo PROBE MUTANTS PASS || echo PROBE MUTANTS FAIL)"
exit $bad
