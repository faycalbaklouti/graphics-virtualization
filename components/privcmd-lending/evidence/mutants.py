# Round-2 mutants: NAME -> (file, [(old, new), ...], finding, expected killer)
L = "drivers/xen/privcmd-lend.c"
MUTANTS = {
 "M01-open-order": (L, [(
  "\t/* Xen enables the server only once every channel is bound. */\n"
  "\tfor (i = 0; i < lend->nr_vcpus; i++) {\n"
  "\t\trc = lend_bind_vcpu(&lend->vcpus[i],\n"
  "\t\t\t\t    READ_ONCE(lend->ioreq[i].vp_eport));\n"
  "\t\tif (rc)\n"
  "\t\t\treturn rc;\n"
  "\t}\n\n"
  "\trc = lend_io_range(lend, XEN_DMOP_map_io_range_to_ioreq_server);\n"
  "\tif (rc)\n"
  "\t\treturn rc;\n"
  "\tlend->have_window = true;\n\n"
  "\t/* A disabled server posts no requests: none was missed until now. */\n"
  "\top = (struct lend_dm_op) {\n"
  "\t\t.op = XEN_DMOP_set_ioreq_server_state,\n"
  "\t\t.u.state = { .id = lend->server, .enabled = 1 },\n"
  "\t};\n"
  "\treturn lend_dm_op_preemptible(lend->domid, &op);\n}",
  "\trc = lend_io_range(lend, XEN_DMOP_map_io_range_to_ioreq_server);\n"
  "\tif (rc)\n"
  "\t\treturn rc;\n"
  "\tlend->have_window = true;\n\n"
  "\top = (struct lend_dm_op) {\n"
  "\t\t.op = XEN_DMOP_set_ioreq_server_state,\n"
  "\t\t.u.state = { .id = lend->server, .enabled = 1 },\n"
  "\t};\n"
  "\trc = lend_dm_op_preemptible(lend->domid, &op);\n"
  "\tif (rc)\n"
  "\t\treturn rc;\n\n"
  "\tfor (i = 0; i < lend->nr_vcpus; i++) {\n"
  "\t\trc = lend_bind_vcpu(&lend->vcpus[i],\n"
  "\t\t\t\t    READ_ONCE(lend->ioreq[i].vp_eport));\n"
  "\t\tif (rc)\n"
  "\t\t\treturn rc;\n"
  "\t}\n"
  "\treturn 0;\n}")], "X-B1", "lend_test_open_order"),
 "M02-gfns-rcu": (L, [("\tmt_init_flags(&lend->gfns, MT_FLAGS_USE_RCU);",
                       "\tmt_init_flags(&lend->gfns, 0);")], "X-B2", "lend_test_lookup_rcu"),
 "M03-publish-order": (L, [(
  "\trc = lend_slot_index(lend, slot);\n\tif (rc)\n\t\tgoto remove;\n"
  "\trc = lend_slot_publish(lend, slot);\n\tif (rc) {\n"
  "\t\txa_erase(&lend->slots, slot->id);\n\t\tgoto remove;\n\t}",
  "\trc = lend_slot_publish(lend, slot);\n\tif (rc)\n\t\tgoto remove;\n"
  "\trc = lend_slot_index(lend, slot);\n\tif (rc) {\n"
  "\t\tmtree_erase(&lend->gfns, slot->gfn);\n\t\tgoto remove;\n\t}")],
  "X-B3/M-B1", "lend_test_add_unwind"),
 "M04-pv-translate": (L, [("\t\tMMU_PT_UPDATE_NO_TRANSLATE;", "\t\tMMU_NORMAL_PT_UPDATE;")],
  "X-B4", "lend_test_pv_map"),
 "M05-cache-ram-wb-only": (L, [(
  "\tif (f->shmem && f->iomem)\n\t\treturn -EFAULT;\n",
  "\tif (f->shmem && f->iomem)\n\t\treturn -EFAULT;\n"
  "\tif (f->iomem != (cache != cachemode2protval(_PAGE_CACHE_MODE_WB)))\n"
  "\t\treturn -EOPNOTSUPP;\n")], "X-B5/M-B2", "lend_test_cache_class"),
 "M06-large-leaf": (L, [(
  "\t\t\tframe->prot = args.addr_mask == PAGE_MASK ? args.pgprot :\n"
  "\t\t\t\t      pgprot_large_2_4k(args.pgprot);",
  "\t\t\tframe->prot = args.pgprot;")], "X-M1", "lend_test_pmd_leaf"),
 "M07-pfnmap-file-shared": (L, [(
  "\tif (!vma->vm_file || !(vma->vm_flags & VM_SHARED))\n\t\treturn -EOPNOTSUPP;\n"
  "\tif (vma->vm_flags & VM_PFNMAP) {\n"
  "\t\t/* privcmd maps frames of other domains: never lend them on. */\n"
  "\t\tif (vma->vm_file->f_op == &xen_privcmd_fops)\n",
  "\tif (vma->vm_flags & VM_PFNMAP) {\n"
  "\t\t/* privcmd maps frames of other domains: never lend them on. */\n"
  "\t\tif (vma->vm_file && vma->vm_file->f_op == &xen_privcmd_fops)\n"),
  ("\tif (shmem_mapping(vma->vm_file->f_mapping))\n",
   "\tif (vma->vm_file && shmem_mapping(vma->vm_file->f_mapping) &&\n"
   "\t    (vma->vm_flags & VM_SHARED))\n")], "X-M2/M-M1", "lend_test_pfnmap_admission"),
 "M08-fixup-unbounded": (L, [("\tframe->refusal = refusal;\n\treturn -EFAULT;\n}",
                              "\tframe->refusal = refusal;\n\treturn -EAGAIN;\n}")],
  "M-M2", "lend_test_pfnmap_fixup"),
 "M09-fixup-not-remote": (L, [("\tunsigned int flags = FAULT_FLAG_REMOTE | (write ? FAULT_FLAG_WRITE : 0);",
                               "\tunsigned int flags = write ? FAULT_FLAG_WRITE : 0;")],
  "M-M2", "lend_test_pfnmap_fixup"),
 "M10-refusal-reason": (L, [("\tframe->refusal = refusal;\n\treturn -EFAULT;\n}",
                             "\treturn -EFAULT;\n}")], "M-M2", "lend_test_refusal_trace"),
 "M11-classify-unlocked": (L, [(
  "\t\t\t/* Until slot->lock is dropped, the frame stays mapped. */\n"
  "\t\t\trc = lend_classify(&frame, write);\n\t\t\tif (!rc)\n"
  "\t\t\t\trc = lend_install(slot, idx, &frame, write);",
  "\t\t\trc = lend_install(slot, idx, &frame, write);"),
  ("\tmmap_read_unlock(mm);\n\treturn rc;\n}", "\tmmap_read_unlock(mm);\n\treturn rc ?: lend_classify(frame, write);\n}")],
  "M-M3", "lend_test_classify_locked"),
 "M12-write-without-read": (L, [(
  "\tif (!(vma->vm_flags & VM_READ) ||\n\t    (write && !(vma->vm_flags & VM_WRITE)))",
  "\tif (!(vma->vm_flags & (write ? VM_WRITE : VM_READ)))")], "M-N1", "lend_test_read_required"),
 "M13-enoent-is-done": (L, [("\t\tif (rc == -ESRCH) {", "\t\tif (rc == -ESRCH || rc == -ENOENT) {")],
  "X-M3 (contract)", "lend_test_revoke_errors"),
 "M14-keep-index-on-failure": (L, [("\tif (rc) {\n\t\txa_erase(&lend->slots, slot->id);\n\t\tgoto remove;\n\t}",
                                    "\tif (rc)\n\t\tgoto remove;")], "X-B3/M-B1", "lend_test_add_unwind"),
}


# Round 3: the MINOR (Gemini F2 of the round-2 review) and the -ESRCH
# contract of the BLOCKER (F1), whose fix is Xen's.
MUTANTS.update({
 "M16-bind-close-unconditional": (L, [(
  "\tif (lend_evtchn_op(EVTCHNOP_status, &status) ||\n"
  "\t    status.status != EVTCHNSTAT_interdomain ||\n"
  "\t    status.u.interdomain.dom != v->lend->domid ||\n"
  "\t    status.u.interdomain.port != remote_port)\n"
  "\t\treturn;\n",
  "\tlend_evtchn_op(EVTCHNOP_status, &status);\n")],
  "R3 F2 (MINOR): close the port unconditionally, as round 2", "lend_test_bind_close"),
 "M17-zero-ends-window": (L, [("\t\tif (rc == -ESRCH) {", "\t\tif (rc == -ESRCH || !rc) {")],
  "R3 F1 contract: a revoke that returns 0 ends the window", "lend_test_revoke_contract"),
 "M18-esrch-quarantines": (L, [(
  "\t\tif (rc == -ESRCH) {\n\t\t\tWRITE_ONCE(lend->dead, true);\n\t\t\trc = 0;\n\t\t}\n", "")],
  "R3 F1 contract: -ESRCH taken as a failed revoke", "lend_test_revoke_contract"),
 "M19-any-error-done": (L, [("\t\tif (rc == -ESRCH) {", "\t\tif (rc) {")],
  "R3 F1 contract: every error taken as done", "lend_test_revoke_contract"),
 "M20-esrch-keeps-window": (L, [(
  "\t\tif (rc == -ESRCH) {\n\t\t\tWRITE_ONCE(lend->dead, true);\n", "\t\tif (rc == -ESRCH) {\n")],
  "R3 F1 contract: -ESRCH does not end the window", "lend_test_revoke_contract"),
})

