# Third-party test tool

`xentrace_format` is Xen's own decoder for xentrace output, as it stood before upstream removed
it for Xen 4.19.0 (commit 2a40b106e9, 2024-04-26). The copy is
`git show 2a40b106e9^:tools/xentrace/xentrace_format` from Xen staging (parent commit
ae26101f6bfc8185adcdb9165d469bdc467780db), unchanged. It is part of Xen's tools and is
licensed GPL-2.0-only like them.

`tests/test_conformance.py` runs it on a fixture trace as an independent decoder: it must see the
same CPUs, TSCs, events and data words as lend-qa's own decoder. lend-qa itself never runs it.
