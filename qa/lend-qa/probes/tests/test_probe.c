/* Unit tests of lend-probe's argument validation and ioctl packing, against the TEST DOUBLE seam. */
#include <drm/amdgpu_drm.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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

static int run(const char *script, char **output)
{
	size_t len;
	FILE *in = fmemopen((void *)script, strlen(script), "r"), *out = open_memstream(output, &len);
	struct lq_probe p;

	lq_probe_init(&p, out, "/test-double/privcmd", "/test-double/render");
	int rc = lq_probe_run(&p, in);
	fclose(in);
	fclose(out);
	return rc;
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

	snprintf(script, sizeof script, "%sslot-add 2 m 0x140000 4 ro\n", setup);
	run(script, &out);
	expect("slot-add-ro-flags", last_slot().flags == 0, out);
	free(out);

	snprintf(script, sizeof script, "%sslot-add-raw 3 m 100 0x140020 4 0x5\n", setup);
	rc = run(script, &out);
	s = last_slot();
	expect("slot-add-raw-unchanged", rc == 0 && s.userspace_addr % LQ_PAGE == 100 && s.flags == 5 && s.gfn == 0x140020, out);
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
