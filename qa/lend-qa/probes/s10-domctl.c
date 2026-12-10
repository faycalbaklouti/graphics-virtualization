/*
 * s10-domctl: dom0 lab helper for the memory-lending S10 case.
 *
 *   s10-domctl set-target LENDER TARGET
 *       XEN_DOMCTL_set_target: give LENDER device-model authority over
 *       TARGET, as libxl does for a device-model stubdomain.  Xen sets it
 *       once and keeps it until LENDER is destroyed.
 *
 *   s10-domctl create --domid N [--reuse-timeout SECONDS] CONFIG.json
 *       Create and unpause a domain through libxl with the chosen domid N
 *       (LIBXL_HAVE_CREATEINFO_DOMID).  CONFIG.json is the JSON that
 *       `xl create -n` prints.  --reuse-timeout sets libxl's per-process
 *       LIBXL_DOMID_REUSE_TIMEOUT (default 60 s after a destroy).
 *
 * lend-qa's copy of the s10-lender lane's out/helper/s10-domctl.c (sha256
 * ab760853fb299a6492cf1685e849bce1492e446a6ac1ecd140a79347cc3795d6) builds set-target only (PLAN A33,
 * A34): create, and all that only it uses, compiles with S10_DOMCTL_CREATE=1 alone, which lend-qa never
 * sets.  So the helper staged in dom0 offers set-target, links no libxl, and cannot ask Xen for a domain.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef S10_DOMCTL_CREATE
#define S10_DOMCTL_CREATE 0
#endif

#if S10_DOMCTL_CREATE
#include <libxl.h>
#endif
#include <xenctrl.h>
#include <xentoollog.h>

static int usage(void)
{
	fputs("usage: s10-domctl set-target LENDER TARGET\n"
#if S10_DOMCTL_CREATE
	      "       s10-domctl create --domid N [--reuse-timeout SECONDS] CONFIG.json\n"
#endif
	      , stderr);
	return 2;
}

static int parse_domid(const char *s, uint32_t *out)
{
	char *end;
	unsigned long v;

	errno = 0;
	v = strtoul(s, &end, 10);
	if (errno || end == s || *end || v == 0 || v >= DOMID_FIRST_RESERVED)
		return -1;
	*out = v;
	return 0;
}

#if S10_DOMCTL_CREATE
static char *slurp(const char *path)
{
	FILE *f = fopen(path, "r");
	char *buf = NULL;
	size_t len = 0;

	if (!f)
		return NULL;
	if (getdelim(&buf, &len, '\0', f) < 0) {
		free(buf);
		buf = NULL;
	}
	fclose(f);
	return buf;
}
#endif

static int set_target(uint32_t lender, uint32_t target)
{
	xc_interface *xch = xc_interface_open(NULL, NULL, 0);
	int rc;

	if (!xch) {
		fprintf(stderr, "s10-domctl: xc_interface_open: %s\n", strerror(errno));
		return 1;
	}
	rc = xc_domain_set_target(xch, lender, target);
	if (rc) {
		fprintf(stderr, "s10-domctl: set-target %u %u: %s\n", lender, target, strerror(errno));
		printf("SET_TARGET_FAILED lender=%u target=%u errno=%d\n", lender, target, errno);
	} else {
		printf("SET_TARGET lender=%u target=%u\n", lender, target);
	}
	xc_interface_close(xch);
	return rc ? 1 : 0;
}

#if S10_DOMCTL_CREATE
static int create(uint32_t want, const char *path)
{
	xentoollog_logger_stdiostream *lg;
	libxl_domain_config dc;
	libxl_ctx *ctx = NULL;
	uint32_t domid = INVALID_DOMID;
	char *json;
	int rc;

	json = slurp(path);
	if (!json) {
		fprintf(stderr, "s10-domctl: cannot read %s: %s\n", path, strerror(errno));
		return 1;
	}
	lg = xtl_createlogger_stdiostream(stderr, XTL_PROGRESS, 0);
	if (!lg || libxl_ctx_alloc(&ctx, LIBXL_VERSION, 0, (xentoollog_logger *)lg)) {
		fprintf(stderr, "s10-domctl: cannot open libxl\n");
		free(json);
		return 1;
	}
	libxl_domain_config_init(&dc);
	rc = libxl_domain_config_from_json(ctx, &dc, json);
	if (rc) {
		fprintf(stderr, "s10-domctl: %s is not a libxl domain config (%d)\n", path, rc);
		goto out;
	}
	dc.c_info.domid = want;
	rc = libxl_domain_create_new(ctx, &dc, &domid, NULL, NULL);
	if (rc) {
		printf("CREATE_FAILED want=%u rc=%d\n", want, rc);
		goto out;
	}
	rc = libxl_domain_unpause(ctx, domid, NULL);
	printf("%s domid=%u want=%u name=%s\n", rc ? "CREATED_PAUSED" : "CREATED", domid, want,
	       dc.c_info.name);
	if (!rc && domid != want)
		rc = ERROR_FAIL;
out:
	libxl_domain_config_dispose(&dc);
	libxl_ctx_free(ctx);
	xtl_logger_destroy((xentoollog_logger *)lg);
	free(json);
	return rc ? 1 : 0;
}
#endif

int main(int argc, char **argv)
{
	uint32_t a, b;

	if (argc == 4 && strcmp(argv[1], "set-target") == 0) {
		if (parse_domid(argv[2], &a) || parse_domid(argv[3], &b))
			return usage();
		return set_target(a, b);
	}
#if S10_DOMCTL_CREATE
	if ((argc == 5 || argc == 7) && strcmp(argv[1], "create") == 0 &&
	    strcmp(argv[2], "--domid") == 0) {
		if (parse_domid(argv[3], &a))
			return usage();
		if (argc == 7) {
			char *end;

			if (strcmp(argv[4], "--reuse-timeout") != 0)
				return usage();
			errno = 0;
			strtoul(argv[5], &end, 10);
			if (errno || end == argv[5] || *end)
				return usage();
			if (setenv("LIBXL_DOMID_REUSE_TIMEOUT", argv[5], 1))
				return 1;
		}
		return create(a, argv[argc - 1]);
	}
#endif
	return usage();
}
