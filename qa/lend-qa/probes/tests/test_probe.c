/* Unit tests of lend-probe's argument validation and ioctl packing, against the TEST DOUBLE seam. */
#include <drm/amdgpu_drm.h>
#include <drm/i915_drm.h>
#include <drm/drm.h>
#include <drm/nouveau_drm.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#include "../probe.h"
#include "../uapi/xen-privcmd-lend.h"
#include "test-double.h"

static int failures;

static void expect(const char *name, int ok, const char *output)
{
	printf("%s %s\n", ok ? "PASS" : "FAIL", name);
	if (!ok) {
		printf("  output: %s\n", output);
		failures++;
	}
}

/* The script's output and exit status, from a probe that made `maps` mappings before it */
static int run_from(const char *script, char **output, unsigned maps)
{
	size_t len;
	FILE *in = fmemopen((void *)script, strlen(script), "r"), *out = open_memstream(output, &len);
	struct lq_probe p;

	lq_probe_init(&p, out, "/test-double/privcmd", "/test-double/render");
	p.maps = maps;
	int rc = lq_probe_run(&p, in);
	fclose(in);
	fclose(out);
	return rc;
}

static int run(const char *script, char **output)
{
	return run_from(script, output, 0);
}

/* allgpu (review 5 F1): the first output line that begins with prefix, or NULL */
static const char *line_of(const char *out, const char *prefix)
{
	for (const char *l = out; l && *l; l = strchr(l, '\n') ? strchr(l, '\n') + 1 : NULL)
		if (strncmp(l, prefix, strlen(prefix)) == 0)
			return l;
	return NULL;
}

/* allgpu (review 5 F1): whether line ends with tail before its newline */
static bool line_ends(const char *line, const char *tail)
{
	const char *end = line ? strchr(line, '\n') : NULL;
	size_t n = strlen(tail);
	return end && (size_t)(end - line) >= n && strncmp(end - n, tail, n) == 0;
}

/* allgpu (review 5 F1): the number after ` key=` on line, in the base its spelling says; 0 when the line has none */
static unsigned long long value_of(const char *line, const char *key)
{
	char pattern[32];
	snprintf(pattern, sizeof pattern, " %s=", key);
	const char *end = line ? strchr(line, '\n') : NULL, *at = line ? strstr(line, pattern) : NULL;
	return at && end && at < end ? strtoull(at + strlen(pattern), NULL, 0) : 0;
}

static void usage_case(const char *name, const char *script)
{
	char *out;
	int rc = run(script, &out);
	expect(name, rc == 2 && strstr(out, "USAGE reason=") != NULL, out);
	free(out);
}

static void output_case(const char *name, const char *script, const char *want)
{
	char *out;
	int rc = run(script, &out);
	expect(name, rc == 0 && strstr(out, want) != NULL, out);
	free(out);
}

/* Decision 8: the output holds `seen`, its ROUNDS line starts with `rounds` and ends with `result`, and it has an
 * AWAIT line exactly when `awaits`. */
static void rounds_case(const char *name, const char *script, const char *seen, const char *rounds, const char *result,
			bool awaits)
{
	char *out;
	int rc = run(script, &out);
	const char *line = strstr(out, "ROUNDS ");
	const char *end = line ? strchr(line, '\n') : NULL;
	size_t n = strlen(result);
	bool ok = rc == 0 && strstr(out, seen) != NULL && line != NULL && end != NULL
		  && strncmp(line, rounds, strlen(rounds)) == 0 && (size_t)(end - line) >= n
		  && strncmp(end - n, result, n) == 0 && (strstr(out, "AWAIT ") != NULL) == awaits;
	expect(name, ok, out);
	free(out);
}

static struct privcmd_lend_slot last_slot(void)
{
	struct privcmd_lend_slot s;
	memcpy(&s, lq_double.last_arg, sizeof s);
	return s;
}

int main(void)
{
	char *out;

	printf("lend-probe unit tests against a TEST DOUBLE device seam (no hypervisor, no kernel lending code)\n");
	usage_case("unknown-command", "frobnicate\n");
	usage_case("open-arg-count", "open 7 0x140000\n");
	usage_case("number-garbage", "open 7 0xZZ 1\n");
	usage_case("number-overflow", "memfd m 99999999999999999999999\n");
	usage_case("number-negative", "memfd m -1\n");
	usage_case("pages-zero", "memfd m 0\n");
	usage_case("pages-too-many", "memfd m 262145\n");
	usage_case("domid-too-big", "restrict 65536\n");
	usage_case("name-uppercase", "memfd M 1\n");
	usage_case("name-too-long", "memfd abcdefghijklmnopq 1\n");
	usage_case("name-duplicate", "memfd m 1\nmemfd m 1\n");
	usage_case("prot-unknown", "memfd m 1\nmmap m rx\n");
	usage_case("slot-unmapped", "memfd m 1\nslot-add 1 m 0x140000 1 rw\n");
	/* allgpu (review 4 F1): a slot has one spelling, canonical decimal */
	usage_case("slot-add-hex", "memfd m 1\nmmap m rw\nslot-add 0x1 m 0x140000 1 rw\n");
	usage_case("slot-add-leading-zero", "memfd m 1\nmmap m rw\nslot-add 01 m 0x140000 1 rw\n");
	usage_case("slot-add-raw-hex", "memfd m 1\nmmap m rw\nslot-add-raw 0x3 m 0 0x140000 1 1\n");
	usage_case("slot-add-child-leading-zero", "memfd m 1\nmmap m rw\nslot-add-child 02 m 0x140000 1 rw\n");
	usage_case("slot-del-leading-zero", "slot-del 01\n");
	/* allgpu (review 5 F3): a slot above UINT32_MAX, which the ADD's 32-bit slot would cut to slot 1 */
	usage_case("slot-add-slot-over-u32", "memfd m 1\nmmap m rw\nslot-add 4294967297 m 0x140000 1 rw\n");
	/* allgpu (review 6 F4): and the slots of slot-add-raw and slot-del */
	usage_case("slot-add-raw-slot-over-u32", "memfd m 1\nmmap m rw\nslot-add-raw 4294967297 m 0 0x140000 1 1\n");
	usage_case("slot-del-slot-over-u32", "slot-del 4294967297\n");
	/* allgpu (review 5 F1): an id is `id=` and a number in canonical decimal from 1, before a command */
	usage_case("id-zero", "id=0 restrict 7\n");
	usage_case("id-leading-zero", "id=07 restrict 7\n");
	usage_case("id-hex", "id=0x7 restrict 7\n");
	usage_case("id-empty", "id= restrict 7\n");
	usage_case("id-over-u32", "id=4294967296 restrict 7\n");
	usage_case("id-alone", "id=7\n");
	usage_case("pattern-needs-mapping", "memfd m 1\npattern m\n");
	usage_case("readback-needs-mapping", "memfd m 1\nmmap m rw\nmunmap m\nreadback m\n");
	usage_case("rounds-mode", "memfd m 1\nmmap m rw\nrounds m 1 shuffle\n");
	usage_case("rounds-await-needs-punch", "memfd m 1\nmmap m rw\nrounds m 2 mprotect await\n");
	rounds_case("rounds-punch-no-await", "memfd m 1\nmmap m rw\nrounds m 2 punch\n", "ROUND name=m i=1 gen=3 ",
		    "ROUNDS name=m done=2 ", " result=ok", false);
	rounds_case("rounds-await-resident", "memfd m 1\nmmap m rw\nrounds m 2 punch await\nresident 2\n",
		    "AWAIT name=m gen=2\nROUND name=m i=1 gen=3 ", "ROUNDS name=m done=2 ", " result=ok", true);
	rounds_case("rounds-await-wrong-gen", "memfd m 1\nmmap m rw\nrounds m 2 punch await\nresident 3\n",
		    "AWAIT name=m gen=2\n", "ROUNDS name=m done=1 ", " result=error errno=EPROTO", true);
	rounds_case("rounds-await-end-of-input", "memfd m 1\nmmap m rw\nrounds m 3 punch await\nresident 2\n",
		    "AWAIT name=m gen=3\n", "ROUNDS name=m done=2 ", " result=error errno=EPROTO", true);
	usage_case("access-quote", "access /tmp/a\"b\n");
	usage_case("gpu-use-needs-bo", "memfd m 1\nmmap m rw\ngpu-use m\n");
	usage_case("bo-i915-arg-count", "bo-i915 b\n");
	usage_case("bo-i915-bytes-not-page-multiple", "bo-i915 b 4100\n");
	usage_case("gpu-batch-takes-no-argument", "gpu-batch b\n");
	usage_case("hold-i915-arg-count", "hold-i915\n");
	usage_case("hold-i915-zero", "hold-i915 0\n");
	usage_case("hold-i915-too-many", "hold-i915 262145\n");

	int rc = run("restrict 7\n", &out);
	lq_domid_t dom;
	memcpy(&dom, lq_double.last_arg, sizeof dom);
	expect("restrict-passes-domid", rc == 0 && lq_double.last_request == IOCTL_PRIVCMD_RESTRICT && dom == 7
	       && strstr(out, "RESTRICT dom=7 result=ok"), out);
	free(out);

	rc = run("restrict 7\nopen 7 0x140000 262144\n", &out);
	struct privcmd_lend_open o;
	memcpy(&o, lq_double.last_arg, sizeof o);
	expect("open-struct", rc == 0 && lq_double.last_request == IOCTL_PRIVCMD_LEND_OPEN && o.dom == 7 && o.flags == 0
	       && o.reserved == 0 && o.first_gfn == 0x140000 && o.nr == 262144
	       && strstr(out, "OPEN dom=7 first_gfn=0x140000 nr=262144 result=ok fd="), out);
	free(out);

	const char *setup = "restrict 7\nopen 7 0x140000 262144\nmemfd m 4\nmmap m rw\n";
	char script[512];
	snprintf(script, sizeof script, "%sslot-add 1 m 0x140000 4 rw\n", setup);
	rc = run(script, &out);
	struct privcmd_lend_slot s = last_slot();
	uint64_t base = s.userspace_addr;
	expect("slot-add-rw-struct", rc == 0 && lq_double.last_request == IOCTL_PRIVCMD_LEND_SLOT
	       && s.op == PRIVCMD_LEND_SLOT_ADD && s.slot == 1 && s.flags == PRIVCMD_LEND_F_WRITE && s.reserved == 0
	       && s.gfn == 0x140000 && s.nr == 4 && base && base % LQ_PAGE == 0, out);
	free(out);

	/* allgpu (review 5 F1): the SLOT add line shows the start of the range it lent, the ADD's userspace_addr, and the
	 * tag of the mapping it lies in */
	snprintf(script, sizeof script, "%sslot-add 1 m 0x140000 4 rw\n", setup);
	rc = run(script, &out);
	const char *mapped = line_of(out, "MMAP name=m prot=rw addr=0x");
	const char *lent = line_of(out, "SLOT op=add slot=1 gfn=0x140000 nr=4 prot=rw addr=0x");
	expect("slot-add-lent", rc == 0 && mapped && lent && value_of(lent, "addr") == value_of(mapped, "addr")
	       && value_of(lent, "addr") == last_slot().userspace_addr && line_ends(lent, " tag=1 result=ok"), out);
	free(out);

	snprintf(script, sizeof script, "%sslot-add 2 m 0x140000 4 ro\n", setup);
	run(script, &out);
	expect("slot-add-ro-flags", last_slot().flags == 0, out);
	free(out);

	snprintf(script, sizeof script, "%sslot-add-raw 3 m 100 0x140020 4 0x5\n", setup);
	rc = run(script, &out);
	s = last_slot();
	expect("slot-add-raw-unchanged", rc == 0 && s.userspace_addr % LQ_PAGE == 100 && s.flags == 5 && s.gfn == 0x140020, out);
	mapped = line_of(out, "MMAP name=m prot=rw addr=0x");
	lent = line_of(out, "SLOT op=add slot=3 gfn=0x140020 nr=4 prot=rw flags=0x5 addr=0x");
	expect("slot-add-raw-lent", mapped && lent && value_of(lent, "addr") == value_of(mapped, "addr") + 100
	       && value_of(lent, "addr") == s.userspace_addr && line_ends(lent, " tag=1 result=ok"), out);
	free(out);

	snprintf(script, sizeof script, "%sslot-add-child 4 m 0x140030 4 rw\n", setup);
	rc = run(script, &out);
	mapped = line_of(out, "MMAP name=m prot=rw addr=0x");
	lent = line_of(out, "SLOT op=add slot=4 gfn=0x140030 nr=4 prot=rw mm=child addr=0x");
	expect("slot-add-child-lent", rc == 0 && mapped && lent && value_of(lent, "addr") == value_of(mapped, "addr")
	       && strstr(lent, " tag=1 result=") != NULL, out);
	free(out);

	snprintf(script, sizeof script, "%sslot-add 1 m 0x140000 4 rw\nslot-del 1\n", setup);
	rc = run(script, &out);
	s = last_slot();
	expect("slot-del-zeroes", rc == 0 && s.op == PRIVCMD_LEND_SLOT_DELETE && s.slot == 1 && s.flags == 0 && s.reserved == 0
	       && s.gfn == 0 && s.nr == 0 && s.userspace_addr == 0 && strstr(out, "SLOT op=del slot=1 result=ok"), out);
	free(out);

	lq_double.fail_errno = EEXIST;
	output_case("errno-name", "restrict 7\n", "RESTRICT dom=7 result=error errno=EEXIST");
	output_case("no-lending-fd", "memfd m 1\nmmap m rw\nslot-add 1 m 0x1 1 rw\n", "result=error errno=EBADF");
	rc = run("memfd m 1\nmmap m rw\nslot-add 0 m 0x1 1 rw\n", &out);
	const char *slot_zero = line_of(out, "SLOT op=add slot=0 gfn=0x1 nr=1 prot=rw addr=0x");
	expect("slot-zero-decimal", rc == 0 && slot_zero && line_ends(slot_zero, " tag=1 result=error errno=EBADF"), out);
	free(out);

	/* allgpu (review 5 F1): a command sent as `id=<n> <command>` has ` id=<n>` after the KEY of each result line, and
	 * no other command has it */
	output_case("id-echoed", "id=7 restrict 7\n", "RESTRICT id=7 dom=7 result=ok\n");
	output_case("id-on-each-line", "memfd m 1\nmmap m rw\nid=9 rounds m 2 punch\n", "\nROUND id=9 name=m i=1 gen=3 ");
	output_case("id-on-last-line", "memfd m 1\nmmap m rw\nid=9 rounds m 2 punch\n", "\nROUNDS id=9 name=m done=2 ");
	output_case("id-per-command", "id=3 restrict 7\nrestrict 7\nid=4 restrict 7\n",
		    "RESTRICT id=3 dom=7 result=ok\nRESTRICT dom=7 result=ok\nRESTRICT id=4 dom=7 result=ok\n");
	rc = run("id=4 frobnicate\n", &out);
	expect("id-on-usage", rc == 2 && strcmp(out, "USAGE id=4 reason=\"unknown command\"\n") == 0, out);
	free(out);
	rc = run("id=3 restrict 7\na b c d e f g h i\n", &out);
	expect("id-not-on-a-later-usage", rc == 2 && strstr(out, "\nUSAGE reason=\"too many arguments\"\n") != NULL, out);
	free(out);
	/* allgpu (review 6 F4): a line has at most 8 words, its id among them, and the USAGE of a longer one names it */
	rc = run("id=5 a b c d e f g h\n", &out);
	expect("id-on-too-many-usage", rc == 2 && strcmp(out, "USAGE id=5 reason=\"too many arguments\"\n") == 0, out);
	free(out);
	rc = run("id=5 a b c d e f g\n", &out);
	expect("id-eight-words", rc == 2 && strcmp(out, "USAGE id=5 reason=\"unknown command\"\n") == 0, out);
	free(out);

	/* allgpu (review 5 F1): each mapping's address, length and tag, a new tag for each, also for a buffer unmapped and
	 * mapped again; pattern and readback without GEN write and check the tag, and show the mapping */
	rc = run("memfd m 2\nmmap m rw\nmunmap m\nmmap m rw\nmemfd n 1\nmmap n ro\n", &out);
	const char *first = line_of(out, "MMAP name=m prot=rw addr=0x");
	const char *again = first ? line_of(strchr(first, '\n') + 1, "MMAP name=m prot=rw addr=0x") : NULL;
	const char *other = line_of(out, "MMAP name=n prot=ro addr=0x");
	expect("mmap-mapping", rc == 0 && first && value_of(first, "addr") % LQ_PAGE == 0 && value_of(first, "addr")
	       && line_ends(first, " len=8192 tag=1 result=ok"), out);
	expect("mmap-new-tag", again && line_ends(again, " len=8192 tag=2 result=ok") && other
	       && line_ends(other, " len=4096 tag=3 result=ok"), out);
	free(out);
	rc = run("memfd m 2\nmmap m rw\npattern m\nreadback m\n", &out);
	const char *written = line_of(out, "PATTERN name=m gen=1 pages=2 addr=0x");
	const char *back = line_of(out, "READBACK name=m gen=1 pages=2 bad=0 first_bad=-1 addr=0x");
	expect("pattern-readback-tag", rc == 0 && written && back && value_of(written, "addr") == value_of(back, "addr")
	       && line_ends(written, " len=8192 tag=1 result=ok") && line_ends(back, " len=8192 tag=1"), out);
	free(out);
	output_case("readback-after-remap", "memfd m 2\nmmap m rw\npattern m\nmunmap m\nmmap m rw\nreadback m\n",
		    "READBACK name=m gen=2 pages=2 bad=2 first_bad=0 addr=0x");
	rc = run_from("memfd m 1\nmmap m rw\n", &out, LQ_MAX_GEN);
	expect("mmap-tags-run-out", rc == 2 && strstr(out, "USAGE reason=\"mmap NAME") != NULL, out);
	free(out);
	output_case("pattern-readback", "memfd m 3\npattern m 9\nreadback m 9\nreadback m 8\n",
		    "READBACK name=m gen=9 pages=3 bad=0 first_bad=-1\nREADBACK name=m gen=8 pages=3 bad=3 first_bad=0");
	output_case("truncate-readback", "memfd m 3\npattern m 9\ntruncate m 0\nreadback m 9\n",
		    "READBACK name=m gen=9 pages=3 bad=3 first_bad=0");
	output_case("residency-bitmap", "memfd m 5\nmmap m rw\nresidency m\n", "RESIDENCY name=m pages=5 resident=");
	output_case("access-missing", "access /nonexistent/lend-qa\n",
		    "ACCESS path=\"/nonexistent/lend-qa\" mode=open result=error errno=ENOENT");
	output_case("stop", "stop\nfrobnicate\n", "");

	/* foreign-map: a step that failed before IOCTL_PRIVCMD_MMAPBATCH_V2 is named; after it, the ioctl's own rc and the
	 * frame's error. The test double's /dev/null cannot be mapped (ENODEV), /dev/zero can. */
	char want[128];
	lq_double.open_errno = EACCES;
	output_case("foreign-setup-open", "foreign-map 7 0x140000\n",
		    "FOREIGN dom=7 gfn=0x140000 setup=open result=error errno=EACCES\n");
	output_case("foreign-setup-mmap", "foreign-map 7 0x140000\n",
		    "FOREIGN dom=7 gfn=0x140000 setup=mmap result=error errno=ENODEV\n");
	lq_double.device = "/dev/zero";
	lq_double.frame_err = -EINVAL;
	snprintf(want, sizeof want, "FOREIGN dom=7 gfn=0x140000 rc=0 frame_err=%d result=error errno=EINVAL\n", -EINVAL);
	output_case("foreign-frame-error", "foreign-map 7 0x140000\n", want);
	lq_double.frame_err = 0;
	lq_double.fail_errno = EPERM;
	snprintf(want, sizeof want, "FOREIGN dom=7 gfn=0x140000 rc=%d frame_err=0 result=error errno=EPERM\n", -EPERM);
	output_case("foreign-ioctl-error", "foreign-map 7 0x140000\n", want);
	output_case("foreign-mapped", "foreign-map 7 0x1f3a0\n", "FOREIGN dom=7 gfn=0x1f3a0 rc=0 frame_err=0 result=ok\n");
	lq_double.device = NULL;

	memset(&lq_double, 0, sizeof lq_double);
	rc = run("bo b 4096 vram\ngpu-use b\n", &out);
	union drm_amdgpu_ctx alloc, release;
	union drm_amdgpu_gem_create ib;
	memcpy(&alloc, lq_double.args[2], sizeof alloc);
	memcpy(&ib, lq_double.args[3], sizeof ib);
	memcpy(&release, lq_double.args[6], sizeof release);
	expect("gpu-use-sequence", rc == 0 && lq_double.calls == 7
	       && lq_double.requests[2] == DRM_IOCTL_AMDGPU_CTX && alloc.in.op == AMDGPU_CTX_OP_ALLOC_CTX
	       && lq_double.requests[3] == DRM_IOCTL_AMDGPU_GEM_CREATE && ib.in.bo_size == LQ_PAGE
	       && ib.in.domains == AMDGPU_GEM_DOMAIN_GTT && lq_double.requests[4] == DRM_IOCTL_AMDGPU_GEM_MMAP
	       && lq_double.requests[5] == DRM_IOCTL_GEM_CLOSE && lq_double.requests[6] == DRM_IOCTL_AMDGPU_CTX
	       && release.in.op == AMDGPU_CTX_OP_FREE_CTX && strstr(out, "GPU_USE name=b handle=")
	       && strstr(out, "result=error errno=ENODEV"), out);
	free(out);

	/* allgpu (PLAN A3): S06's i915 commands */
	memset(&lq_double, 0, sizeof lq_double);
	rc = run("bo-i915 b 8192\n", &out);
	struct drm_i915_gem_create bo;
	struct drm_i915_gem_mmap_offset bo_map;
	memcpy(&bo, lq_double.args[0], sizeof bo);
	memcpy(&bo_map, lq_double.args[1], sizeof bo_map);
	snprintf(want, sizeof want, "BO name=b bytes=8192 domain=system handle=1 fd=%d result=ok\n", lq_double.fds[0]);
	expect("bo-i915-create-wb", rc == 0 && lq_double.calls == 2 && lq_double.requests[0] == DRM_IOCTL_I915_GEM_CREATE
	       && bo.size == 8192 && lq_double.requests[1] == DRM_IOCTL_I915_GEM_MMAP_OFFSET && bo_map.handle == 1
	       && bo_map.flags == I915_MMAP_OFFSET_WB && lq_double.fds[1] == lq_double.fds[0] && strstr(out, want), out);
	free(out);

	lq_double.device = "/dev/zero";
	rc = run("bo-i915 b 8192\nmmap b rw\npattern b 3\nreadback b 3\nreadback b 4\n", &out);
	expect("bo-i915-pattern-readback", rc == 0 && line_of(out, "READBACK name=b gen=3 pages=2 bad=0 first_bad=-1 addr=0x")
	       && line_of(out, "READBACK name=b gen=4 pages=2 bad=2 first_bad=0 addr=0x"), out);
	free(out);

	memset(&lq_double, 0, sizeof lq_double);
	lq_double.device = "/dev/zero";
	rc = run("bo-i915 b 8192\ngpu-batch\n", &out);
	struct drm_i915_gem_create batch;
	struct drm_i915_gem_mmap_offset batch_map;
	struct drm_i915_gem_execbuffer2 eb;
	struct drm_i915_gem_exec_object2 obj;
	struct drm_i915_gem_wait wait;
	struct drm_gem_close gem_close;
	memcpy(&batch, lq_double.args[2], sizeof batch);
	memcpy(&batch_map, lq_double.args[3], sizeof batch_map);
	memcpy(&eb, lq_double.args[4], sizeof eb);
	memcpy(&obj, lq_double.exec_object, sizeof obj);
	memcpy(&wait, lq_double.args[5], sizeof wait);
	memcpy(&gem_close, lq_double.args[6], sizeof gem_close);
	expect("gpu-batch-sequence", rc == 0 && lq_double.calls == 7
	       && lq_double.requests[2] == DRM_IOCTL_I915_GEM_CREATE && batch.size == LQ_PAGE
	       && lq_double.requests[3] == DRM_IOCTL_I915_GEM_MMAP_OFFSET && batch_map.handle == 3
	       && batch_map.flags == I915_MMAP_OFFSET_WB && lq_double.requests[4] == DRM_IOCTL_I915_GEM_EXECBUFFER2
	       && eb.buffer_count == 1 && eb.batch_start_offset == 0 && eb.batch_len == 8 && eb.flags == I915_EXEC_RENDER
	       && obj.handle == 3 && obj.relocation_count == 0 && obj.flags == 0
	       && lq_double.requests[5] == DRM_IOCTL_I915_GEM_WAIT && wait.bo_handle == 3 && wait.timeout_ns == 5000000000
	       && lq_double.requests[6] == DRM_IOCTL_GEM_CLOSE && gem_close.handle == 3
	       && strstr(out, "GPU_BATCH handle=3 result=ok\n"), out);
	int own = 1;
	for (int i = 3; i < 7; i++)
		own &= lq_double.fds[i] == lq_double.fds[2];
	expect("gpu-batch-own-fd", own && lq_double.fds[2] != lq_double.fds[0], "the batch's ioctls and the BO's fd");
	free(out);
	lq_double.device = NULL;

	/* allgpu (review 3 F1): hold-i915 makes objects of one page each on the render fd, each mapped write-back and
	 * written. The TEST DOUBLE's render node is a file here, which every object's mapping (at offset 0) writes */
	char held_path[] = "/tmp/lend-qa-hold-XXXXXX";
	int held_fd = mkstemp(held_path);
	uint32_t touched = 0;
	int sized = held_fd >= 0 && ftruncate(held_fd, LQ_PAGE) == 0;
	memset(&lq_double, 0, sizeof lq_double);
	lq_double.device = held_path;
	rc = run("hold-i915 3\n", &out);
	sized = sized && pread(held_fd, &touched, sizeof touched, 0) == (ssize_t)sizeof touched;
	if (held_fd >= 0) {
		close(held_fd);
		unlink(held_path);
	}
	expect("hold-i915-touches-each", sized && touched == 2, "the last object's first word, as the probe wrote it");
	int one_page = rc == 0 && lq_double.calls == 6 && (lq_double.mmap_flags & MAP_SHARED);
	for (unsigned i = 0; i < 6; i += 2) {
		struct drm_i915_gem_create create;
		struct drm_i915_gem_mmap_offset map;
		memcpy(&create, lq_double.args[i], sizeof create);
		memcpy(&map, lq_double.args[i + 1], sizeof map);
		one_page &= lq_double.requests[i] == DRM_IOCTL_I915_GEM_CREATE && create.size == LQ_PAGE
			    && lq_double.requests[i + 1] == DRM_IOCTL_I915_GEM_MMAP_OFFSET && map.handle == i + 1
			    && map.flags == I915_MMAP_OFFSET_WB && lq_double.fds[i] == lq_double.fds[0]
			    && lq_double.fds[i + 1] == lq_double.fds[0];
	}
	expect("hold-i915-one-page-objects", one_page && strstr(out, "HOLD pages=3 held=3 result=ok\n"), out);
	free(out);
	memset(&lq_double, 0, sizeof lq_double);
	lq_double.device = "/dev/zero";
	lq_double.fail_call = 3;	/* the second object's GEM_CREATE */
	lq_double.fail_call_errno = ENOMEM;
	output_case("hold-i915-stops-at-a-failure", "hold-i915 3\n", "HOLD pages=3 held=1 result=error errno=ENOMEM\n");
	memset(&lq_double, 0, sizeof lq_double);
	lq_double.device = "/dev/zero";
	lq_double.mmap_errno = EINVAL;
	output_case("hold-i915-map-failure", "hold-i915 2\n", "HOLD pages=2 held=0 result=error errno=EINVAL\n");
	memset(&lq_double, 0, sizeof lq_double);
	lq_double.open_errno = EACCES;	/* review 4 F2: the render node cannot be opened */
	output_case("hold-i915-open-failure", "hold-i915 2\n", "HOLD pages=2 held=0 result=error errno=EACCES\n");
	lq_double.device = NULL;

	/* allgpu (round 9 + round 10 REVIEW-9 F4): bo-nouveau and hold-nouveau N4 contract */
	memset(&lq_double, 0, sizeof lq_double);
	usage_case("bo-nouveau-usage-extra", "bo-nouveau b 4096 vram\n");
	usage_case("bo-nouveau-usage-zero", "bo-nouveau b 0\n");
	usage_case("bo-nouveau-usage-unaligned", "bo-nouveau b 4097\n");
	usage_case("hold-nouveau-usage-extra", "hold-nouveau 2 tiled\n");
	usage_case("hold-nouveau-usage-zero", "hold-nouveau 0\n");
	expect("nouveau-usage-zero-ioctls", lq_double.calls == 0, "usage errors issued no ioctls");

	memset(&lq_double, 0, sizeof lq_double);
	rc = run("id=1 bo-nouveau b 8192\n", &out);
	struct drm_nouveau_vm_init nv_vm;
	struct drm_nouveau_gem_new nv_new;
	memcpy(&nv_vm, lq_double.args[0], sizeof nv_vm);
	memcpy(&nv_new, lq_double.args[1], sizeof nv_new);
	expect("bo-nouveau-n4", rc == 0 && lq_double.calls == 2
	       && lq_double.requests[0] == DRM_IOCTL_NOUVEAU_VM_INIT
	       && nv_vm.kernel_managed_addr == (1ull << 39) && nv_vm.kernel_managed_size == (1ull << 39)
	       && lq_double.requests[1] == DRM_IOCTL_NOUVEAU_GEM_NEW
	       && nv_new.info.size == 8192
	       && nv_new.info.domain == (NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_MAPPABLE)
	       && nv_new.info.tile_mode == 0 && nv_new.info.tile_flags == 0
	       && nv_new.channel_hint == 0 && nv_new.align == LQ_PAGE
	       && line_of(out, "BO id=1 name=b bytes=8192 domain=gart kind=0 tile_mode=0 exportable=1 handle=2 fd=") != NULL
	       && strstr(out, " result=ok\n") != NULL, out);
	free(out);

	memset(&lq_double, 0, sizeof lq_double);
	lq_double.open_errno = EACCES;
	output_case("bo-nouveau-open-failure", "id=1 bo-nouveau b 4096\n",
		    "BO id=1 name=b bytes=4096 domain=none kind=0 tile_mode=0 exportable=0 handle=0 fd=-1 result=error errno=EACCES\n");
	memset(&lq_double, 0, sizeof lq_double);
	lq_double.fail_call = 1;
	lq_double.fail_call_errno = ENOSYS;
	rc = run("id=1 bo-nouveau b 4096\n", &out);
	expect("bo-nouveau-vm-init-failure", rc == 0 && lq_double.calls == 1
	       && strstr(out, "BO id=1 name=b bytes=4096 domain=none kind=0 tile_mode=0 exportable=0 handle=0 fd=") != NULL
	       && strstr(out, " result=error errno=ENOSYS\n") != NULL, out);
	free(out);
	memset(&lq_double, 0, sizeof lq_double);
	lq_double.fail_call = 2;
	lq_double.fail_call_errno = EINVAL;
	rc = run("id=1 bo-nouveau b 4096\n", &out);
	expect("bo-nouveau-refused-einval", rc == 0 && lq_double.calls == 2
	       && strstr(out, "BO id=1 name=b bytes=4096 domain=none kind=0 tile_mode=0 exportable=0 handle=0 fd=") != NULL
	       && strstr(out, " result=error errno=EINVAL\n") != NULL, out);
	free(out);

	char nv_held_path[] = "/tmp/lend-qa-nvhold-XXXXXX";
	int nv_held_fd = mkstemp(nv_held_path);
	uint32_t nv_words[3] = { 0xffffffffu, 0xffffffffu, 0xffffffffu };
	int nv_sized = nv_held_fd >= 0 && ftruncate(nv_held_fd, 3 * LQ_PAGE) == 0;
	memset(&lq_double, 0, sizeof lq_double);
	lq_double.device = nv_held_path;
	rc = run("id=1 hold-nouveau 3\n", &out);
	for (int i = 0; i < 3; i++)
		nv_sized = nv_sized && pread(nv_held_fd, &nv_words[i], sizeof nv_words[i], i * LQ_PAGE) == (ssize_t)sizeof nv_words[i];
	if (nv_held_fd >= 0) {
		close(nv_held_fd);
		unlink(nv_held_path);
	}
	expect("hold-nouveau-touches-each", nv_sized && nv_words[0] == 0 && nv_words[1] == 1 && nv_words[2] == 2,
	       "each page of hold-nouveau written with its page index");
	memcpy(&nv_vm, lq_double.args[0], sizeof nv_vm);
	memcpy(&nv_new, lq_double.args[1], sizeof nv_new);
	expect("hold-nouveau-n4", rc == 0 && lq_double.calls == 2 && (lq_double.mmap_flags & MAP_SHARED)
	       && lq_double.requests[0] == DRM_IOCTL_NOUVEAU_VM_INIT
	       && nv_vm.kernel_managed_addr == (1ull << 39) && nv_vm.kernel_managed_size == (1ull << 39)
	       && lq_double.requests[1] == DRM_IOCTL_NOUVEAU_GEM_NEW
	       && nv_new.info.size == 3 * LQ_PAGE
	       && nv_new.info.domain == (NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_MAPPABLE)
	       && nv_new.info.tile_mode == 0 && nv_new.info.tile_flags == 0
	       && nv_new.channel_hint == 0 && nv_new.align == LQ_PAGE
	       && line_of(out, "HOLD id=1 pages=3 held=3 domain=gart kind=0 tile_mode=0 exportable=1 addr=0x") != NULL
	       && strstr(out, " len=12288 result=ok\n") != NULL, out);
	free(out);

	memset(&lq_double, 0, sizeof lq_double);
	lq_double.open_errno = EACCES;
	output_case("hold-nouveau-open-failure", "id=1 hold-nouveau 2\n",
		    "HOLD id=1 pages=2 held=0 domain=none kind=0 tile_mode=0 exportable=0 addr=0x0 len=0 result=error errno=EACCES\n");
	memset(&lq_double, 0, sizeof lq_double);
	lq_double.device = "/dev/zero";
	lq_double.fail_call = 1;
	lq_double.fail_call_errno = ENOSYS;
	output_case("hold-nouveau-vm-init-failure", "id=1 hold-nouveau 2\n",
		    "HOLD id=1 pages=2 held=0 domain=none kind=0 tile_mode=0 exportable=0 addr=0x0 len=0 result=error errno=ENOSYS\n");
	memset(&lq_double, 0, sizeof lq_double);
	lq_double.device = "/dev/zero";
	lq_double.fail_call = 2;
	lq_double.fail_call_errno = EINVAL;
	output_case("hold-nouveau-refused-einval", "id=1 hold-nouveau 2\n",
		    "HOLD id=1 pages=2 held=0 domain=none kind=0 tile_mode=0 exportable=0 addr=0x0 len=0 result=error errno=EINVAL\n");
	memset(&lq_double, 0, sizeof lq_double);
	lq_double.device = "/dev/zero";
	lq_double.mmap_errno = EINVAL;
	rc = run("id=1 hold-nouveau 2\n", &out);
	struct drm_gem_close closed_hold;
	memcpy(&closed_hold, lq_double.args[2], sizeof closed_hold);
	expect("hold-nouveau-mmap-failure", rc == 0 && lq_double.calls == 3
	       && lq_double.requests[2] == DRM_IOCTL_GEM_CLOSE && closed_hold.handle == 2
	       && strcmp(out, "HOLD id=1 pages=2 held=0 domain=gart kind=0 tile_mode=0 exportable=1 addr=0x0 len=0 result=error errno=EINVAL\n") == 0,
	       out);
	free(out);
	memset(&lq_double, 0, sizeof lq_double);
	lq_double.nouveau_override = 1;
	lq_double.nouveau_ret_domain = NOUVEAU_GEM_DOMAIN_VRAM | NOUVEAU_GEM_DOMAIN_NO_SHARE;
	lq_double.nouveau_ret_tile_mode = 2;
	lq_double.nouveau_ret_tile_flags = 0x0600;
	rc = run("id=1 bo-nouveau b 8192\n", &out);
	expect("bo-nouveau-kernel-fields", rc == 0
	       && line_of(out, "BO id=1 name=b bytes=8192 domain=vram kind=6 tile_mode=2 exportable=0 handle=2 fd=") != NULL, out);
	free(out);
	memset(&lq_double, 0, sizeof lq_double);
	lq_double.nouveau_override = 1;
	lq_double.nouveau_ret_size = 16384;
	lq_double.nouveau_ret_domain = NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_MAPPABLE;
	rc = run("id=1 bo-nouveau b 8192\n", &out);
	struct drm_gem_close closed_sz;
	memcpy(&closed_sz, lq_double.args[2], sizeof closed_sz);
	expect("bo-nouveau-size-mismatch", rc == 0 && lq_double.calls == 3
	       && lq_double.requests[2] == DRM_IOCTL_GEM_CLOSE && closed_sz.handle == 2
	       && strstr(out, "BO id=1 name=b bytes=16384 domain=gart kind=0 tile_mode=0 exportable=1 handle=0 fd=") != NULL
	       && strstr(out, " result=error errno=EIO\n") != NULL, out);
	free(out);
	memset(&lq_double, 0, sizeof lq_double);
	lq_double.device = "/dev/zero";
	lq_double.nouveau_override = 1;
	lq_double.nouveau_ret_domain = NOUVEAU_GEM_DOMAIN_VRAM | NOUVEAU_GEM_DOMAIN_GART;
	lq_double.nouveau_ret_tile_mode = 1;
	lq_double.nouveau_ret_tile_flags = 0x0500;
	rc = run("id=1 hold-nouveau 2\n", &out);
	expect("hold-nouveau-kernel-fields", rc == 0
	       && line_of(out, "HOLD id=1 pages=2 held=2 domain=vram+gart kind=5 tile_mode=1 exportable=1 addr=0x") != NULL, out);
	free(out);
	lq_double.device = NULL;

	uint32_t words[2] = { 0xffffffffu, 0xffffffffu };
	lq_i915_batch(words);
	expect("i915-batch", words[0] == 0x05000000u && words[1] == 0, "MI_BATCH_BUFFER_END then MI_NOOP");

	uint32_t nops[16];
	memset(nops, 0xff, sizeof nops);
	lq_gfx_nop_ib(nops, 16);
	int zero = 1;
	for (int i = 1; i < 16; i++)
		zero &= nops[i] == 0;
	expect("gfx-nop-ib", nops[0] == 0xc00e1000u && zero, "PM4 NOP header or payload");
	printf("%s: %d failure(s)\n", failures ? "FAIL" : "PASS", failures);
	return failures ? 1 : 0;
}
