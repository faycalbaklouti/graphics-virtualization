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
mutate i915-bo-size probe_i915.c "struct drm_i915_gem_create create = { .size = bytes };" \
    "struct drm_i915_gem_create create = { .size = bytes / 2 };" bo-i915-create-wb
mutate i915-mmap-wc probe_i915.c ".flags = I915_MMAP_OFFSET_WB };" ".flags = I915_MMAP_OFFSET_WC };" bo-i915-create-wb
mutate i915-batch-end probe_i915.c "#define LQ_MI_BATCH_BUFFER_END (0x0au << 23)" "#define LQ_MI_BATCH_BUFFER_END (0x0bu << 23)" i915-batch
mutate gpu-batch-on-bo-fd probe_i915.c "int fd = lq_open_device(p->render_path, O_RDWR);" "int fd = p->render_fd;" \
    gpu-batch-own-fd
mutate gpu-batch-unwaited probe_i915.c "return lq_ioctl(fd, DRM_IOCTL_I915_GEM_WAIT, &wait) < 0 ? errno : 0;" \
    "return (void)wait, 0;" gpu-batch-sequence
mutate gpu-batch-unclosed probe_i915.c "if (handle) {" "if (0) {" gpu-batch-sequence
# review 3 F1: one object of all the pages, which i915's huge=within_size mount backs with huge folios
mutate hold-one-object probe_i915.c "i915_bo(p->render_fd, LQ_PAGE, &handle, &offset)" \
    "i915_bo(p->render_fd, pages * LQ_PAGE, &handle, &offset)" hold-i915-one-page-objects
mutate hold-untouched probe_i915.c "*(volatile uint32_t *)cpu = (uint32_t)held;" "(void)cpu;" hold-i915-touches-each
# review 4 F2: the review's two hold-i915 mutants
mutate r4rev-hold-ignore-err probe_i915.c "while (!err && held < pages)" "while (held < pages)" hold-i915-open-failure
mutate r4rev-hold-map-private probe_i915.c "PROT_READ | PROT_WRITE, MAP_SHARED" "PROT_READ | PROT_WRITE, MAP_PRIVATE" \
    hold-i915-touches-each
# review 4 F1: a slot has one spelling, canonical decimal, at each command that names one
mutate slot-add-any-spelling probe_lend.c "return lq_parse_dec(argv[1], UINT32_MAX, id) && *b" \
    "return lq_parse_u64(argv[1], UINT32_MAX, id) && *b" slot-add-hex
mutate slot-add-raw-any-spelling probe_lend.c "argc != 7 || !lq_parse_dec(argv[1]" "argc != 7 || !lq_parse_u64(argv[1]" \
    slot-add-raw-hex
mutate slot-del-any-spelling probe_lend.c "argc != 2 || !lq_parse_dec(argv[1]" "argc != 2 || !lq_parse_u64(argv[1]" \
    slot-del-leading-zero
mutate dec-leading-zero common.c "return (s[0] != '0' || !s[1]) && " "return " slot-add-leading-zero
mutate dec-zero-refused common.c "(s[0] != '0' || !s[1])" "s[0] != '0'" slot-zero-decimal
# review 5 F3: the review's surviving mutant, a slot of 64 bits that the ADD's 32-bit slot cuts
mutate r5rev-c-parse-slot-u64-max probe_lend.c "return lq_parse_dec(argv[1], UINT32_MAX, id) && *b" \
    "return lq_parse_dec(argv[1], UINT64_MAX, id) && *b" slot-add-slot-over-u32
# review 5 F1: each result names its command by id, and each mapping has its address, length and tag
mutate id-not-echoed lend-probe.c 'fprintf(p->raw, " id=%" PRIu32, p->id);' '(void)0;' id-echoed
mutate id-before-key lend-probe.c "if (!p->keyed && (buf[i] == ' ' || buf[i] == '\\n')) {" "if (!p->keyed) {" id-echoed
mutate id-kept lend-probe.c $'\t\tp->id = 0;' $'\t\t(void)0;' id-not-on-a-later-usage
mutate id-any-spelling lend-probe.c "if (!lq_parse_dec(argv[0] + 3, UINT32_MAX, &id)" \
    "if (!lq_parse_u64(argv[0] + 3, UINT32_MAX, &id)" id-leading-zero
mutate id-zero-taken lend-probe.c "|| id == 0 ||" "||" id-zero
mutate id-without-command lend-probe.c "|| *argc == 1)" ")" id-alone
# review 6 F4: the review's two C mutants, the other slots above UINT32_MAX, and the id of a too-long line
mutate r6rev-c-id-over-u32 lend-probe.c "if (!lq_parse_dec(argv[0] + 3, UINT32_MAX, &id)" \
    "if (!lq_parse_dec(argv[0] + 3, UINT64_MAX, &id)" id-over-u32
mutate r6rev-c-slot-del-u64-max probe_lend.c "argc != 2 || !lq_parse_dec(argv[1], UINT32_MAX, &id)" \
    "argc != 2 || !lq_parse_dec(argv[1], UINT64_MAX, &id)" slot-del-slot-over-u32
mutate r7-c-slot-add-raw-u64-max probe_lend.c "argc != 7 || !lq_parse_dec(argv[1], UINT32_MAX, &id)" \
    "argc != 7 || !lq_parse_dec(argv[1], UINT64_MAX, &id)" slot-add-raw-slot-over-u32
mutate r7-c-too-many-drops-id lend-probe.c 'rc = lq_usage(p, "too many arguments");' \
    'p->id = 0, rc = lq_usage(p, "too many arguments");' id-on-too-many-usage
mutate r7-c-too-many-unchecked lend-probe.c "if (more) {" "if (more && argc < 0) {" id-on-too-many-usage
mutate r7-c-words-seven lend-probe.c "if (argc == 8) {" "if (argc == 7) {" id-eight-words
mutate tag-constant probe_mem.c "b->tag = err ? 0 : ++p->maps;" "b->tag = err ? 0 : 1;" mmap-new-tag
mutate tags-unbounded probe_mem.c "|| p->maps == LQ_MAX_GEN)" ")" mmap-tags-run-out
mutate mmap-unshown probe_mem.c $'if (!err)\n\t\tlq_print_mapping(p, b);' $'if (0)\n\t\tlq_print_mapping(p, b);' mmap-mapping
mutate generation-not-tag probe_mem.c "*gen = b->tag;" "*gen = 1;" readback-after-remap
mutate generation-unmapped probe_mem.c "return argc == 2 ? b->map != NULL :" "return argc == 2 ? true :" pattern-needs-mapping
mutate pattern-unshown probe_mem.c $'if (b->map)\n\t\tlq_print_mapping(p, b);\n\tlq_result' \
    $'if (0)\n\t\tlq_print_mapping(p, b);\n\tlq_result' pattern-readback-tag
mutate readback-unshown probe_mem.c $'if (b->map)\n\t\tlq_print_mapping(p, b);\n\tfputc' \
    $'if (0)\n\t\tlq_print_mapping(p, b);\n\tfputc' pattern-readback-tag
mutate slot-add-lent-elsewhere probe_lend.c $'print_lent(p, b, (uintptr_t)b->map);\n\tlq_result(p, add(' \
    $'print_lent(p, b, (uintptr_t)b->map + LQ_PAGE);\n\tlq_result(p, add(' slot-add-lent
mutate slot-add-raw-lent-base probe_lend.c "print_lent(p, b, (uintptr_t)b->map + offset);" \
    "print_lent(p, b, (uintptr_t)b->map);" slot-add-raw-lent
mutate slot-add-child-unshown probe_lend.c $'print_lent(p, b, (uintptr_t)b->map);\n\tfflush(p->out);' \
    'fflush(p->out);' slot-add-child-lent
mutate lent-tag probe_lend.c '" tag=%u", addr, b->tag);' '" tag=%u", addr, b->tag + 1);' slot-add-lent
# allgpu (round 9 + round 10 REVIEW-9 F4): nouveau N4 probe mutants
mutate r9-nouveau-vm-init-skipped probe_nouveau.c "if (!p->nouveau_vm_init) {" "if (0 && !p->nouveau_vm_init) {" bo-nouveau-n4
mutate r9-nouveau-vm-init-size probe_nouveau.c ".kernel_managed_size = LQ_NOUVEAU_VA_KERNEL_SIZE," ".kernel_managed_size = 0," bo-nouveau-n4
mutate r9-nouveau-domain-vram probe_nouveau.c ".domain = LQ_NOUVEAU_N4_DOMAIN," ".domain = NOUVEAU_GEM_DOMAIN_VRAM," bo-nouveau-n4
mutate r9-nouveau-domain-no-share probe_nouveau.c ".domain = LQ_NOUVEAU_N4_DOMAIN," ".domain = LQ_NOUVEAU_N4_DOMAIN | NOUVEAU_GEM_DOMAIN_NO_SHARE," bo-nouveau-n4
mutate r9-nouveau-tiled probe_nouveau.c ".tile_mode = 0," ".tile_mode = 1," bo-nouveau-n4
mutate r9-nouveau-kind-nonzero probe_nouveau.c ".tile_flags = 0," ".tile_flags = 0x0600," bo-nouveau-n4
mutate r9-nouveau-channel-hint probe_nouveau.c ".channel_hint = 0," ".channel_hint = 1," bo-nouveau-n4
mutate r9-nouveau-align-zero probe_nouveau.c ".align = LQ_PAGE," ".align = 0," bo-nouveau-n4
mutate r9-nouveau-bo-extra-arg probe_nouveau.c "if (argc != 3 || !lq_parse_name(argv[1])" "if (argc < 3 || !lq_parse_name(argv[1])" bo-nouveau-usage-extra
mutate r9-nouveau-hold-extra-arg probe_nouveau.c "if (argc != 2 || !lq_parse_u64(argv[1], LQ_MAX_PAGES, &pages)" "if (argc < 2 || !lq_parse_u64(argv[1], LQ_MAX_PAGES, &pages)" hold-nouveau-usage-extra
mutate r9-nouveau-hold-map-private probe_nouveau.c "PROT_READ | PROT_WRITE, MAP_SHARED," "PROT_READ | PROT_WRITE, MAP_PRIVATE," hold-nouveau-n4
mutate r9-nouveau-hold-untouched probe_nouveau.c "*(volatile uint32_t *)(cpu + i * LQ_PAGE) = (uint32_t)i;" "(void)cpu;" hold-nouveau-touches-each
mutate r9-nouveau-hold-first-page-only probe_nouveau.c "for (uint64_t i = 0; i < pages; i++)" "for (uint64_t i = 0; i < 1 && i < pages; i++)" hold-nouveau-touches-each
mutate r9-nouveau-hold-ignore-open-err probe_nouveau.c "int err = nouveau_open_vm(p);" "int err = 0; (void)nouveau_open_vm(p);" hold-nouveau-open-failure
mutate r9-nouveau-hold-ignore-gem-err probe_nouveau.c "err = nouveau_bo_n4(p->render_fd, bytes, &info);" "(void)nouveau_bo_n4(p->render_fd, bytes, &info);" hold-nouveau-refused-einval
mutate r10-nouveau-hardcode-domain probe_nouveau.c "if (mem == NOUVEAU_GEM_DOMAIN_VRAM)" "if (0 && mem == NOUVEAU_GEM_DOMAIN_VRAM)" bo-nouveau-kernel-fields
mutate r10-nouveau-hardcode-kind probe_nouveau.c "unsigned kind = (info->tile_flags >> 8) & 0xffu;" "unsigned kind = 0;" bo-nouveau-kernel-fields
mutate r10-nouveau-hardcode-tile-mode probe_nouveau.c "unsigned tile_mode = info->tile_mode;" "unsigned tile_mode = 0;" bo-nouveau-kernel-fields
mutate r10-nouveau-hardcode-exportable probe_nouveau.c "int exportable = (info->domain && !(info->domain & NOUVEAU_GEM_DOMAIN_NO_SHARE)) ? 1 : 0;" "int exportable = 1;" bo-nouveau-kernel-fields
mutate r10-nouveau-size-mismatch-unchecked probe_nouveau.c "if (req.info.size != bytes) {" "if (0 && req.info.size != bytes) {" bo-nouveau-size-mismatch
mutate r10-nouveau-hold-mmap-no-close probe_nouveau.c "nouveau_gem_close(p->render_fd, info.handle);" "(void)0;" hold-nouveau-mmap-failure
echo "$([ $bad -eq 0 ] && echo PROBE MUTANTS PASS || echo PROBE MUTANTS FAIL)"
exit $bad
