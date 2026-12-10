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
echo "$([ $bad -eq 0 ] && echo PROBE MUTANTS PASS || echo PROBE MUTANTS FAIL)"
exit $bad
