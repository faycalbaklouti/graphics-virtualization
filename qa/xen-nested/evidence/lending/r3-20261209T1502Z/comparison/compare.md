# Every check: A = `evidence/r2-20261209T1150Z`, B = `evidence/lending/r3-20261209T1502Z`

Pairing key: the check text with numbers replaced by '#'. Status `values differ` means the same check and result with other numbers; the verbatim lines are in differences.txt.

| Case | Source | Check (A's text) | A | B | Status |
|---|---|---|---|---|---|
| main | lendtest | window from XenStore: shm_base 0x100000000 shm_size 0x40000000 -> first gfn 0x100000 nr 0x40000 (lendread's lend.base is 0x100000000) | PASS | PASS | same |
| main | lendtest | LEND_OPEN on a privcmd fd restricted to dom1, gfn 0x100000 nr 0x40000 -> 7 (fd) | PASS | PASS | same |
| main | lendtest | ADD slot 0: control page, read-only | PASS | PASS | same |
| main | lendtest | ADD slot 1: region A, 16 pages, PRIVCMD_LEND_F_WRITE off | PASS | PASS | same |
| main | lendtest | ADD slot 2: region B, 16 pages, PRIVCMD_LEND_F_WRITE | PASS | PASS | same |
| main | lendtest | step3 guest reads the lent pattern: 3 more guest lines, all words as expected (last seq 3) | PASS | PASS | same |
| main | lendtest | step3 guest sees the live rewrite: 3 more guest lines, all words as expected (last seq 6) | PASS | PASS | same |
| main | lendtest | step3 expected word A is now the 0xa2 pattern | PASS | PASS | same |
| main | lendtest | step2 guest write through the writable slot reaches the memfd: 0x4c57524954455321 | PASS | PASS | same |
| main | lendtest | step4 MADV_PAGEOUT on region A (16 lent pages) -> 0  | PASS | PASS | same |
| main | lendtest | step4 backing of the lent page released while lent: mincore 0 after MADV_PAGEOUT and 0 reclaim passes | PASS | PASS | same |
| main | lendtest | step4 smaps of region A while lent: Rss 0 kB, Swap 64 kB (all 16 pages in swap) | PASS | PASS | same |
| main | lendtest | step4 pswpout rose by 831 | PASS | PASS | values differ |
| main | lendtest | step5 guest re-faults word A after the pageout: 3 more guest lines, all words as expected (last seq 10) | PASS | PASS | same |
| main | lendtest | step4 the re-faulted page has a different frame: pfn 0x12bda6 -> 0x107ddb | PASS | PASS | values differ |
| main | lendtest | step4 lender's copy of word A intact after swap-in | PASS | PASS | same |
| main | lendtest | step5 guest reads word A after compaction: 3 more guest lines, all words as expected (last seq 13) | PASS | PASS | same |
| main | lendtest | order ADD 128 read-only slots of 128 pages each (slots 10-137), 0 failed | PASS | PASS | same |
| main | lendtest | order fault-in: guest read 16384 pages of lend-E, xor 0x0000000000000000 (want 16384 pages, 0x0000000000000000) | PASS | PASS | same |
| main | lendtest | order MADV_DONTNEED on each of the 128 slots in turn (one invalidate each): slowest 421 us, mean 200 us | PASS | PASS | values differ |
| main | lendtest | order re-fault after the sweep: guest read 16384 pages of lend-E, xor 0x0000000000000000 (want 16384 pages, 0x0000000000000000) | PASS | PASS | same |
| main | lendtest | slot64 ADD slot 200: 64 MiB, read-only | PASS | PASS | same |
| main | lendtest | slot64 fault-in of all 16384 pages: guest read 16384 pages of lend-F, xor 0x0000000000000000 (want 16384 pages, 0x0000000000000000) | PASS | PASS | same |
| main | lendtest | slot64 MADV_DONTNEED over the fully faulted-in 64 MiB slot returned in 912836 us | PASS | PASS | values differ |
| main | lendtest | slot64 re-fault of all 16384 pages: guest read 16384 pages of lend-F, xor 0x0000000000000000 (want 16384 pages, 0x0000000000000000) | PASS | PASS | same |
| main | lendtest | slot64 DELETE of the fully faulted-in 64 MiB slot returned in 3053334 us | PASS | PASS | values differ |
| main | lendtest | neg LEND_OPEN for dom1 on a fd restricted to dom2 -> EPERM (want EPERM) | PASS | PASS | same |
| main | lendtest | neg LEND_OPEN on an unrestricted privcmd fd -> EPERM (want EPERM) | PASS | PASS | same |
| main | lendtest | neg LEND_OPEN flags=1 -> EINVAL (want EINVAL) | PASS | PASS | same |
| main | lendtest | neg LEND_OPEN nr=0 -> EINVAL (want EINVAL) | PASS | PASS | same |
| main | lendtest | neg LEND_OPEN of 1 GiB + 1 frame -> EINVAL (want EINVAL) | PASS | PASS | same |
| main | lendtest | neg a second lending window over the open one is refused (EEXIST) | PASS | PASS | same |
| main | lendtest | neg ADD with slot index 1 in use -> EEXIST (want EEXIST) | PASS | PASS | same |
| main | lendtest | neg ADD overlapping slot A's frames -> EEXIST (want EEXIST) | PASS | PASS | same |
| main | lendtest | neg ADD with an unaligned userspace address -> EINVAL (want EINVAL) | PASS | PASS | same |
| main | lendtest | neg ADD past the end of the window -> EINVAL (want EINVAL) | PASS | PASS | same |
| main | lendtest | neg ADD nr=0 -> EINVAL (want EINVAL) | PASS | PASS | same |
| main | lendtest | neg ADD flags=2 -> EINVAL (want EINVAL) | PASS | PASS | same |
| main | lendtest | neg ADD reserved=1 -> EINVAL (want EINVAL) | PASS | PASS | same |
| main | lendtest | neg ADD slot index 4096 -> EINVAL (want EINVAL) | PASS | PASS | same |
| main | lendtest | neg LEND_SLOT with an unknown op is refused (EINVAL) | PASS | PASS | same |
| main | lendtest | neg writable ADD over a read-only mapping -> EACCES (want EACCES) | PASS | PASS | same |
| main | lendtest | neg ADD over private anonymous memory -> EOPNOTSUPP (want EOPNOTSUPP) | PASS | PASS | same |
| main | lendtest | neg ADD from another process (forked child, other mm) -> EPERM (child status 0) | PASS | PASS | same |
| main | lendtest | neg DELETE of a missing slot is refused (ENOENT) | PASS | PASS | same |
| main | lendtest | neg DELETE with gfn set -> EINVAL (want EINVAL) | PASS | PASS | same |
| main | lendtest | neg nothing left behind: slot 1050 and the probe frames are still free (ADD -> 0) | PASS | PASS | same |
| main | lendtest | neg DELETE of the probe slot 1050 | PASS | PASS | same |
| main | lendtest | neg guest words unchanged after the refused ioctls: 3 more guest lines, all words as expected (last seq 21) | PASS | PASS | values differ |
| main | lendtest | neg dom0 foreign map of ordinary RAM (control) gfn 0x1000: maps (control) (rc 0 0, err 0) | PASS | PASS | same |
| main | lendtest | neg dom0 foreign map of window frame without a slot gfn 0x130000: refused (rc 0 0, err EINVAL) | PASS | PASS | same |
| main | lendtest | neg dom0 foreign map of lent and present word-A frame gfn 0x100013: refused (rc 0 0, err EINVAL) | PASS | PASS | same |
| main | lendtest | neg lender's copy of word A unchanged after the foreign maps | PASS | PASS | same |
| main | lendtest | neg guest words unchanged after the foreign maps: 3 more guest lines, all words as expected (last seq 24) | PASS | PASS | values differ |
| main | lendtest | step5 guest still correct before the last step: 2 more guest lines, all words as expected (last seq 26) | PASS | PASS | values differ |
| main | lendtest | fail DELETE slot 1 (word A) while the guest reads it every period -> 0 | PASS | PASS | same |
| main | lendtest | fail Xen crashed the borrower: "(XEN) d1v0 lent gpa 0x00000100013018 read: lender replied 0x2, crashing domain" | PASS | PASS | same |
| main | lendtest | fail the reason is the lender's IOREQ_FAULT_FAIL (2) reply | PASS | PASS | same |
| main | lendtest | fail the faulting address 0x0 is word A's page in the deleted slot (gfn 0x100013) | PASS | PASS | same |
| main | lendtest | fail no guest line after the one in flight (last seq 26, at delete 26) | PASS | PASS | values differ |
| main | lendtest | fail the domain is gone from xl list after the lending fd is closed | PASS | PASS | same |
| main | lendtest | fail /local/domain/1 is gone from XenStore | PASS | PASS | same |
| main | lendtrace | xentrace lost no records (0 lost-records entries) | PASS | PASS | same |
| main | lendtrace | ftrace lost no events (0 lost) | PASS | PASS | same |
| main | lendtrace | every ftrace line parsed (0 not) | PASS | PASS | same |
| main | lendtrace | one record per revoke step and epoch (0 duplicates) | PASS | PASS | same |
| main | lendtrace | order sweep: every revoke inside its own invalidate with the full order ({'revokes': 128, 'full': 128, 'gens': 128, 'invalidates': 128}) | PASS | PASS | same |
| main | lendtrace | one window matched between Xen OPEN and privcmd_lend_window (1) | PASS | PASS | same |
| main | lendtrace | revokes with the full order leaf clear < flush done < reference put < hypercall return < notifier success: 193 (need 100) | PASS | PASS | same |
| main | lendtrace | no revoke out of order or failed (bad 0, error 0) | PASS | PASS | same |
| main | lendtrace | 64 MiB slot revoke: one invalidate covering 16384 frames ({'revokes': 64, 'frames': 16384, 'classes': {'full': 64}, 'invalidate_us': [901548.0], 'span_us': 912863.0, 'xen_revoke_us': 900697.954871605, 'xen_steps_mean_us': [14063.0, 7.2, 0.3, 2.9]}) | PASS | PASS | values differ |
| main | lendtrace | movement: the word-A frame after the pageout differs from the one before ([{'revoked': True, 'epoch': 2, 'frame_before': 2441817, 'frame_after': 2589220, 'changed': True}]) | PASS | PASS | values differ |
| main | lendtrace | privcmd_lend_resolve frames equal Xen MAP frames | PASS | PASS | same |
| main | lendtrace | exactly one FAIL reply (the FAIL-policy step): {'retry': 65541, 'fail': 1} | PASS | PASS | same |
| teardown | lendtest | window from XenStore: shm_base 0x100000000 shm_size 0x40000000 -> first gfn 0x100000 nr 0x40000 (lendread's lend.base is 0x100000000) | PASS | PASS | same |
| teardown | lendtest | LEND_OPEN on a privcmd fd restricted to dom2, gfn 0x100000 nr 0x40000 -> 7 (fd) | PASS | PASS | same |
| teardown | lendtest | ADD slot 0: control page, read-only | PASS | PASS | same |
| teardown | lendtest | ADD slot 1: region A, 16 pages, PRIVCMD_LEND_F_WRITE off | PASS | PASS | same |
| teardown | lendtest | ADD slot 2: region B, 16 pages, PRIVCMD_LEND_F_WRITE | PASS | PASS | same |
| teardown | lendtest | teardown guest reads the lent pattern: 3 more guest lines, all words as expected (last seq 3) | PASS | PASS | same |
| teardown | lendtest | teardown xl destroy while slots are lent and the lending fd is open -> exit 0 | PASS | PASS | same |
| teardown | lendtest | teardown the domain stays listed (dying) while the lending fd is open: state --p--d | PASS | PASS | same |
| teardown | lendtest | teardown revoke of slot A after death (MADV_DONTNEED) returns -> 0 | PASS | PASS | same |
| teardown | lendtest | teardown revoke of slot B after death (MADV_DONTNEED) returns -> 0 | PASS | PASS | same |
| teardown | lendtest | teardown DELETE slot 2 after death -> 0 (revoke -ESRCH counts as done) | PASS | PASS | same |
| teardown | lendtest | teardown ADD on the dead window -> ESRCH (want ESRCH) | PASS | PASS | same |
| teardown | lendtest | teardown no warning, assertion or crash in xl dmesg since xl destroy | PASS | PASS | same |
| teardown | lendtest | teardown still dying after the revokes, before the fd is closed: state --p--d | PASS | PASS | same |
| teardown | lendtest | teardown the domain is gone from xl list after the lending fd is closed | PASS | PASS | same |
| teardown | lendtest | teardown /local/domain/2 is gone from XenStore | PASS | PASS | same |
| teardown | lendtrace | xentrace lost no records (0 lost-records entries) | PASS | PASS | same |
| teardown | lendtrace | ftrace lost no events (0 lost) | PASS | PASS | same |
| teardown | lendtrace | every ftrace line parsed (0 not) | PASS | PASS | same |
| teardown | lendtrace | one record per revoke step and epoch (0 duplicates) | PASS | PASS | same |
| teardown | lendtrace | revokes after death return -ESRCH: {'esrch': 3} | PASS | PASS | same |
| teardown | lendtrace | no revoke out of order or failed: {'esrch': 3} | PASS | PASS | same |
| rofault | lendtest | window from XenStore: shm_base 0x100000000 shm_size 0x40000000 -> first gfn 0x100000 nr 0x40000 (lendread's lend.base is 0x100000000) | PASS | PASS | same |
| rofault | lendtest | LEND_OPEN on a privcmd fd restricted to dom3, gfn 0x100000 nr 0x40000 -> 7 (fd) | PASS | PASS | same |
| rofault | lendtest | ADD slot 0: control page, read-only | PASS | PASS | same |
| rofault | lendtest | ADD slot 1: region A, 16 pages, PRIVCMD_LEND_F_WRITE off | PASS | PASS | same |
| rofault | lendtest | ADD slot 2: region B, 16 pages, PRIVCMD_LEND_F_WRITE | PASS | PASS | same |
| rofault | lendtest | rofault guest reads the lent pattern: 3 more guest lines, all words as expected (last seq 3) | PASS | PASS | same |
| rofault | lendtest | rofault guest write to the read-only slot crashes the borrower: "(XEN) d3v0 lent gpa 0x00000100013018 write: lender replied 0x2, crashing domain" | PASS | PASS | same |
| rofault | lendtest | rofault the guest never reported the write done | PASS | PASS | same |
| rofault | lendtest | rofault the lender's page is unchanged (0x4c00d10000000603) | PASS | PASS | same |
| rofault | lendtest | rofault the domain is gone after the lending fd is closed | PASS | PASS | same |
| rofault | lendtest | rofault /local/domain/3 is gone from XenStore | PASS | PASS | same |
| rofault | lendtrace | xentrace lost no records (0 lost-records entries) | PASS | PASS | same |
| rofault | lendtrace | ftrace lost no events (0 lost) | PASS | PASS | same |
| rofault | lendtrace | every ftrace line parsed (0 not) | PASS | PASS | same |
| rofault | lendtrace | one record per revoke step and epoch (0 duplicates) | PASS | PASS | same |
| rofault | lendtrace | no revoke out of order or failed: {'no-notifier': 3} | PASS | PASS | same |
| main-timing-2 | lendtest | window from XenStore: shm_base 0x100000000 shm_size 0x40000000 -> first gfn 0x100000 nr 0x40000 (lendread's lend.base is 0x100000000) | PASS | PASS | same |
| main-timing-2 | lendtest | LEND_OPEN on a privcmd fd restricted to dom1, gfn 0x100000 nr 0x40000 -> 7 (fd) | PASS | PASS | same |
| main-timing-2 | lendtest | ADD slot 0: control page, read-only | PASS | PASS | same |
| main-timing-2 | lendtest | ADD slot 1: region A, 16 pages, PRIVCMD_LEND_F_WRITE off | PASS | PASS | same |
| main-timing-2 | lendtest | ADD slot 2: region B, 16 pages, PRIVCMD_LEND_F_WRITE | PASS | PASS | same |
| main-timing-2 | lendtest | step3 guest reads the lent pattern: 3 more guest lines, all words as expected (last seq 3) | PASS | PASS | same |
| main-timing-2 | lendtest | step3 guest sees the live rewrite: 3 more guest lines, all words as expected (last seq 6) | PASS | PASS | same |
| main-timing-2 | lendtest | step3 expected word A is now the 0xa2 pattern | PASS | PASS | same |
| main-timing-2 | lendtest | step2 guest write through the writable slot reaches the memfd: 0x4c57524954455321 | PASS | PASS | same |
| main-timing-2 | lendtest | step4 MADV_PAGEOUT on region A (16 lent pages) -> 0  | PASS | PASS | same |
| main-timing-2 | lendtest | step4 backing of the lent page released while lent: mincore 0 after MADV_PAGEOUT and 0 reclaim passes | PASS | PASS | same |
| main-timing-2 | lendtest | step4 smaps of region A while lent: Rss 0 kB, Swap 64 kB (all 16 pages in swap) | PASS | PASS | same |
| main-timing-2 | lendtest | step4 pswpout rose by 517 | PASS | PASS | values differ |
| main-timing-2 | lendtest | step5 guest re-faults word A after the pageout: 3 more guest lines, all words as expected (last seq 10) | PASS | PASS | same |
| main-timing-2 | lendtest | step4 the re-faulted page has a different frame: pfn 0x10903e -> 0x108dc3 | PASS | PASS | values differ |
| main-timing-2 | lendtest | step4 lender's copy of word A intact after swap-in | PASS | PASS | same |
| main-timing-2 | lendtest | step5 guest reads word A after compaction: 3 more guest lines, all words as expected (last seq 13) | PASS | PASS | same |
| main-timing-2 | lendtest | order ADD 128 read-only slots of 128 pages each (slots 10-137), 0 failed | PASS | PASS | same |
| main-timing-2 | lendtest | order fault-in: guest read 16384 pages of lend-E, xor 0x0000000000000000 (want 16384 pages, 0x0000000000000000) | PASS | PASS | same |
| main-timing-2 | lendtest | order MADV_DONTNEED on each of the 128 slots in turn (one invalidate each): slowest 69163 us, mean 738 us | PASS | PASS | values differ |
| main-timing-2 | lendtest | order re-fault after the sweep: guest read 16384 pages of lend-E, xor 0x0000000000000000 (want 16384 pages, 0x0000000000000000) | PASS | PASS | same |
| main-timing-2 | lendtest | slot64 ADD slot 200: 64 MiB, read-only | PASS | PASS | same |
| main-timing-2 | lendtest | slot64 fault-in of all 16384 pages: guest read 16384 pages of lend-F, xor 0x0000000000000000 (want 16384 pages, 0x0000000000000000) | PASS | PASS | same |
| main-timing-2 | lendtest | slot64 MADV_DONTNEED over the fully faulted-in 64 MiB slot returned in 960784 us | PASS | PASS | values differ |
| main-timing-2 | lendtest | slot64 re-fault of all 16384 pages: guest read 16384 pages of lend-F, xor 0x0000000000000000 (want 16384 pages, 0x0000000000000000) | PASS | PASS | same |
| main-timing-2 | lendtest | slot64 DELETE of the fully faulted-in 64 MiB slot returned in 3104054 us | PASS | PASS | values differ |
| main-timing-2 | lendtest | neg LEND_OPEN for dom1 on a fd restricted to dom2 -> EPERM (want EPERM) | PASS | PASS | same |
| main-timing-2 | lendtest | neg LEND_OPEN on an unrestricted privcmd fd -> EPERM (want EPERM) | PASS | PASS | same |
| main-timing-2 | lendtest | neg LEND_OPEN flags=1 -> EINVAL (want EINVAL) | PASS | PASS | same |
| main-timing-2 | lendtest | neg LEND_OPEN nr=0 -> EINVAL (want EINVAL) | PASS | PASS | same |
| main-timing-2 | lendtest | neg LEND_OPEN of 1 GiB + 1 frame -> EINVAL (want EINVAL) | PASS | PASS | same |
| main-timing-2 | lendtest | neg a second lending window over the open one is refused (EEXIST) | PASS | PASS | same |
| main-timing-2 | lendtest | neg ADD with slot index 1 in use -> EEXIST (want EEXIST) | PASS | PASS | same |
| main-timing-2 | lendtest | neg ADD overlapping slot A's frames -> EEXIST (want EEXIST) | PASS | PASS | same |
| main-timing-2 | lendtest | neg ADD with an unaligned userspace address -> EINVAL (want EINVAL) | PASS | PASS | same |
| main-timing-2 | lendtest | neg ADD past the end of the window -> EINVAL (want EINVAL) | PASS | PASS | same |
| main-timing-2 | lendtest | neg ADD nr=0 -> EINVAL (want EINVAL) | PASS | PASS | same |
| main-timing-2 | lendtest | neg ADD flags=2 -> EINVAL (want EINVAL) | PASS | PASS | same |
| main-timing-2 | lendtest | neg ADD reserved=1 -> EINVAL (want EINVAL) | PASS | PASS | same |
| main-timing-2 | lendtest | neg ADD slot index 4096 -> EINVAL (want EINVAL) | PASS | PASS | same |
| main-timing-2 | lendtest | neg LEND_SLOT with an unknown op is refused (EINVAL) | PASS | PASS | same |
| main-timing-2 | lendtest | neg writable ADD over a read-only mapping -> EACCES (want EACCES) | PASS | PASS | same |
| main-timing-2 | lendtest | neg ADD over private anonymous memory -> EOPNOTSUPP (want EOPNOTSUPP) | PASS | PASS | same |
| main-timing-2 | lendtest | neg ADD from another process (forked child, other mm) -> EPERM (child status 0) | PASS | PASS | same |
| main-timing-2 | lendtest | neg DELETE of a missing slot is refused (ENOENT) | PASS | PASS | same |
| main-timing-2 | lendtest | neg DELETE with gfn set -> EINVAL (want EINVAL) | PASS | PASS | same |
| main-timing-2 | lendtest | neg nothing left behind: slot 1050 and the probe frames are still free (ADD -> 0) | PASS | PASS | same |
| main-timing-2 | lendtest | neg DELETE of the probe slot 1050 | PASS | PASS | same |
| main-timing-2 | lendtest | neg guest words unchanged after the refused ioctls: 3 more guest lines, all words as expected (last seq 22) | PASS | PASS | values differ |
| main-timing-2 | lendtest | neg dom0 foreign map of ordinary RAM (control) gfn 0x1000: maps (control) (rc 0 0, err 0) | PASS | PASS | same |
| main-timing-2 | lendtest | neg dom0 foreign map of window frame without a slot gfn 0x130000: refused (rc 0 0, err EINVAL) | PASS | PASS | same |
| main-timing-2 | lendtest | neg dom0 foreign map of lent and present word-A frame gfn 0x100013: refused (rc 0 0, err EINVAL) | PASS | PASS | same |
| main-timing-2 | lendtest | neg lender's copy of word A unchanged after the foreign maps | PASS | PASS | same |
| main-timing-2 | lendtest | neg guest words unchanged after the foreign maps: 3 more guest lines, all words as expected (last seq 25) | PASS | PASS | values differ |
| main-timing-2 | lendtest | step5 guest still correct before the last step: 2 more guest lines, all words as expected (last seq 27) | PASS | PASS | values differ |
| main-timing-2 | lendtest | fail DELETE slot 1 (word A) while the guest reads it every period -> 0 | PASS | PASS | same |
| main-timing-2 | lendtest | fail Xen crashed the borrower: "(XEN) d1v1 lent gpa 0x00000100013018 read: lender replied 0x2, crashing domain" | PASS | PASS | values differ |
| main-timing-2 | lendtest | fail the reason is the lender's IOREQ_FAULT_FAIL (2) reply | PASS | PASS | same |
| main-timing-2 | lendtest | fail the faulting address 0x0 is word A's page in the deleted slot (gfn 0x100013) | PASS | PASS | same |
| main-timing-2 | lendtest | fail no guest line after the one in flight (last seq 27, at delete 27) | PASS | PASS | values differ |
| main-timing-2 | lendtest | fail the domain is gone from xl list after the lending fd is closed | PASS | PASS | same |
| main-timing-2 | lendtest | fail /local/domain/1 is gone from XenStore | PASS | PASS | same |
| main-timing-2 | lendtrace | xentrace lost no records (0 lost-records entries) | PASS | PASS | same |
| main-timing-2 | lendtrace | ftrace lost no events (0 lost) | PASS | PASS | same |
| main-timing-2 | lendtrace | every ftrace line parsed (0 not) | PASS | PASS | same |
| main-timing-2 | lendtrace | one record per revoke step and epoch (0 duplicates) | PASS | PASS | same |
| main-timing-2 | lendtrace | order sweep: every revoke inside its own invalidate with the full order ({'revokes': 128, 'full': 128, 'gens': 128, 'invalidates': 128}) | PASS | PASS | same |
| main-timing-2 | lendtrace | one window matched between Xen OPEN and privcmd_lend_window (1) | PASS | PASS | same |
| main-timing-2 | lendtrace | revokes with the full order leaf clear < flush done < reference put < hypercall return < notifier success: 193 (need 100) | PASS | PASS | same |
| main-timing-2 | lendtrace | no revoke out of order or failed (bad 0, error 0) | PASS | PASS | same |
| main-timing-2 | lendtrace | 64 MiB slot revoke: one invalidate covering 16384 frames ({'revokes': 64, 'frames': 16384, 'classes': {'full': 64}, 'invalidate_us': [949556.0], 'span_us': 960816.0, 'xen_revoke_us': 948795.628951827, 'xen_steps_mean_us': [14814.2, 7.5, 0.2, 2.9]}) | PASS | PASS | values differ |
| main-timing-2 | lendtrace | movement: the word-A frame after the pageout differs from the one before ([{'revoked': True, 'epoch': 2, 'frame_before': 2584513, 'frame_after': 2585148, 'changed': True}]) | PASS | PASS | values differ |
| main-timing-2 | lendtrace | privcmd_lend_resolve frames equal Xen MAP frames | PASS | PASS | same |
| main-timing-2 | lendtrace | exactly one FAIL reply (the FAIL-policy step): {'retry': 65541, 'fail': 1} | PASS | PASS | same |
| control-stock-xen-lab-kernel | lendtest | window from XenStore: shm_base 0x100000000 shm_size 0x40000000 -> first gfn 0x100000 nr 0x40000 (lendread's lend.base is 0x100000000) | PASS | PASS | same |
| control-stock-xen-lab-kernel | lendtest | control LEND_OPEN fails on the unpatched hypervisor -> EINVAL | PASS | PASS | same |
| control-lab-xen-stock-kernel | lendtest | window from XenStore: shm_base 0x100000000 shm_size 0x40000000 -> first gfn 0x100000 nr 0x40000 (lendread's lend.base is 0x100000000) | PASS | PASS | same |
| control-lab-xen-stock-kernel | lendtest | control IOCTL_PRIVCMD_LEND_OPEN on the stock kernel -> ENOTTY (want ENOTTY) | PASS | PASS | same |
| control-lab-xen-stock-kernel | lendtest | control IOCTL_PRIVCMD_LEND_SLOT on the stock kernel -> ENOTTY (want ENOTTY) | PASS | PASS | same |

## Summary lines

- main/lendtest summary (equal): ['RESULT PASS (62 checks, 0 failed)']
- main/lendtrace summary (equal): ['LENDTRACE PASS (12 checks)']
- teardown/lendtest summary (equal): ['RESULT PASS (16 checks, 0 failed)']
- teardown/lendtrace summary (equal): ['LENDTRACE PASS (6 checks)']
- rofault/lendtest summary (equal): ['RESULT PASS (11 checks, 0 failed)']
- rofault/lendtrace summary (equal): ['LENDTRACE PASS (5 checks)']
- main-timing-2/lendtest summary (equal): ['RESULT PASS (62 checks, 0 failed)']
- main-timing-2/lendtrace summary (equal): ['LENDTRACE PASS (12 checks)']
- control-stock-xen-lab-kernel/lendtest summary (equal): ['RESULT PASS (2 checks, 0 failed)']
- control-lab-xen-stock-kernel/lendtest summary (equal): ['RESULT PASS (3 checks, 0 failed)']
