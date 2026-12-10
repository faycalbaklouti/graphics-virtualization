/* s10-domctl unit tests (PLAN A34); the Makefile builds s10-domctl.c with -Dmain=s10_domctl_main for them. */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <xenctrl.h>

#define USAGE "usage: s10-domctl set-target LENDER TARGET\n"

int s10_domctl_main(int argc, char **argv);

static int failures, opened, calls, refuse;
static uint32_t lender_seen, target_seen;
static int handle;

/* TEST DOUBLES of libxenctrl: every hypercall s10-domctl can make goes through them */
xc_interface *xc_interface_open(xentoollog_logger *logger, xentoollog_logger *dombuild_logger, unsigned open_flags)
{
	(void)logger;
	(void)dombuild_logger;
	(void)open_flags;
	opened++;
	return (xc_interface *)&handle;
}

int xc_interface_close(xc_interface *xch)
{
	(void)xch;
	return 0;
}

int xc_domain_set_target(xc_interface *xch, uint32_t domid, uint32_t target)
{
	(void)xch;
	calls++;
	lender_seen = domid;
	target_seen = target;
	if (refuse) {
		errno = EPERM;
		return -1;
	}
	return 0;
}

static void expect(const char *name, int ok, const char *out, const char *err)
{
	printf("%s %s\n", ok ? "PASS" : "FAIL", name);
	if (!ok) {
		printf("  stdout: %s\n  stderr: %s\n  xc_interface_open %d, xc_domain_set_target %d\n", out, err,
		       opened, calls);
		failures++;
	}
}

static int run(char **args, char **out, char **err)
{
	size_t out_len, err_len;
	FILE *o = open_memstream(out, &out_len), *e = open_memstream(err, &err_len);
	FILE *saved_out = stdout, *saved_err = stderr;
	int argc = 0, rc;

	while (args[argc])
		argc++;
	opened = calls = 0;
	stdout = o;
	stderr = e;
	rc = s10_domctl_main(argc, args);
	stdout = saved_out;
	stderr = saved_err;
	fclose(o);
	fclose(e);
	return rc;
}

static void refused(const char *name, char **args)
{
	char *out, *err;
	int rc = run(args, &out, &err);

	expect(name, rc == 2 && !strcmp(err, USAGE) && !*out && !opened && !calls, out, err);
	free(out);
	free(err);
}

int main(void)
{
	char *out, *err;
	int rc;

	printf("s10-domctl unit tests against a TEST DOUBLE of libxenctrl (no hypervisor)\n");
	refused("usage-set-target-only", (char *[]){"s10-domctl", NULL});
	refused("create-usage-no-call", (char *[]){"s10-domctl", "create", "--domid", "5", "/nonexistent.json", NULL});
	refused("create-reuse-timeout-usage-no-call", (char *[]){"s10-domctl", "create", "--domid", "5", "--reuse-timeout",
								  "0", "/nonexistent.json", NULL});
	refused("set-target-domid-zero", (char *[]){"s10-domctl", "set-target", "0", "27", NULL});
	refused("set-target-domid-reserved", (char *[]){"s10-domctl", "set-target", "26", "32752", NULL});
	refused("set-target-arg-count", (char *[]){"s10-domctl", "set-target", "26", NULL});

	rc = run((char *[]){"s10-domctl", "set-target", "26", "27", NULL}, &out, &err);
	expect("set-target-call", rc == 0 && !strcmp(out, "SET_TARGET lender=26 target=27\n") && !*err && opened == 1 &&
	       calls == 1 && lender_seen == 26 && target_seen == 27, out, err);
	free(out);
	free(err);

	refuse = 1;
	rc = run((char *[]){"s10-domctl", "set-target", "26", "27", NULL}, &out, &err);
	expect("set-target-refused", rc == 1 && !strcmp(out, "SET_TARGET_FAILED lender=26 target=27 errno=1\n") &&
	       calls == 1, out, err);
	free(out);
	free(err);

	printf("%s: %d failure(s)\n", failures ? "FAIL" : "PASS", failures);
	return failures ? 1 : 0;
}
