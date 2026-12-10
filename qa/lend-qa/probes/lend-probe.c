/* lend-probe: the lender side of lend-qa (RAW-FORMAT.md 2.1). Commands on stdin, results on stdout. */
#include "probe.h"

#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static const struct {
	const char *name;
	lq_cmd fn;
} commands[] = {
	{ "restrict", cmd_restrict }, { "open", cmd_open }, { "slot-add", cmd_slot_add },
	{ "slot-add-raw", cmd_slot_add_raw }, { "slot-add-child", cmd_slot_add_child }, { "slot-del", cmd_slot_del },
	{ "foreign-map", cmd_foreign_map }, { "close-lending", cmd_close_lending }, { "memfd", cmd_memfd },
	{ "mmap", cmd_mmap }, { "pattern", cmd_pattern }, { "readback", cmd_readback }, { "residency", cmd_residency },
	{ "pageout", cmd_pageout }, { "nodes", cmd_nodes }, { "move-pages", cmd_move_pages },
	{ "mprotect", cmd_mprotect }, { "punch", cmd_punch }, { "truncate", cmd_truncate }, { "munmap", cmd_munmap },
	{ "rounds", cmd_rounds }, { "rounds-helper", cmd_rounds_helper }, { "sweep", cmd_sweep }, { "bo", cmd_bo },
	{ "gup-control", cmd_gup_control }, { "gpu-use", cmd_gpu_use }, { "access", cmd_access }, { "exec", cmd_exec },
};

void lq_probe_init(struct lq_probe *p, FILE *out, const char *privcmd_path, const char *render_path)
{
	memset(p, 0, sizeof *p);
	p->out = out;
	p->privcmd_path = privcmd_path;
	p->render_path = render_path;
	p->privcmd_fd = p->lend_fd = p->render_fd = -1;
}

int lq_usage(struct lq_probe *p, const char *reason)
{
	fprintf(p->out, "USAGE reason=\"%s\"\n", reason);
	fflush(p->out);
	return 2;
}

void lq_result(struct lq_probe *p, int err)
{
	if (err)
		fprintf(p->out, " result=error errno=%s\n", lq_errno_name(err));
	else
		fprintf(p->out, " result=ok\n");
}

struct lq_buf *lq_buf_get(struct lq_probe *p, const char *name)
{
	for (int i = 0; i < p->nbufs; i++)
		if (strcmp(p->bufs[i].name, name) == 0)
			return &p->bufs[i];
	return NULL;
}

uint64_t lq_buf_window_page(struct lq_probe *p, const struct lq_buf *b)
{
	for (int i = 0; i < LQ_MAX_SLOTS; i++)
		if (p->slots[i].used && &p->bufs[p->slots[i].buf] == b && p->have_window)
			return p->slots[i].gfn - p->window_first_gfn;
	return 0;
}

int lq_privcmd(struct lq_probe *p)
{
	if (p->privcmd_fd < 0)
		p->privcmd_fd = lq_open_device(p->privcmd_path, O_RDWR);
	return p->privcmd_fd;
}

int lq_probe_run(struct lq_probe *p, FILE *in)
{
	char *line = NULL;
	size_t cap = 0;
	int rc = 0;

	p->in = in;
	while (rc == 0 && getline(&line, &cap, in) >= 0) {
		char *argv[9];
		int argc = 0;

		for (char *tok = strtok(line, " \t\r\n"); tok; tok = strtok(NULL, " \t\r\n")) {
			if (argc == 8) {
				rc = lq_usage(p, "too many arguments");
				break;
			}
			argv[argc++] = tok;
		}
		if (rc || argc == 0)
			continue;
		if (strcmp(argv[0], "stop") == 0)
			break;
		size_t i = 0;
		while (i < sizeof commands / sizeof commands[0] && strcmp(commands[i].name, argv[0]) != 0)
			i++;
		rc = i == sizeof commands / sizeof commands[0] ? lq_usage(p, "unknown command") : commands[i].fn(p, argc, argv);
		fflush(p->out);
	}
	free(line);
	return rc;
}

#ifndef LQ_NO_MAIN
int main(int argc, char **argv)
{
	const char *privcmd = "/dev/xen/privcmd", *render = "/dev/dri/renderD128";
	struct lq_probe p;

	for (int i = 1; i < argc; i++) {
		if (strcmp(argv[i], "--help") == 0) {
			printf("usage: lend-probe [--privcmd PATH] [--render PATH] < commands\n"
			       "Lender-side probe of lend-qa: one command per line on stdin (RAW-FORMAT.md 2.1).\n");
			return 0;
		}
		if (i + 1 < argc && strcmp(argv[i], "--privcmd") == 0)
			privcmd = argv[++i];
		else if (i + 1 < argc && strcmp(argv[i], "--render") == 0)
			render = argv[++i];
		else {
			fprintf(stderr, "lend-probe: unknown argument %s\n", argv[i]);
			return 2;
		}
	}
	lq_probe_init(&p, stdout, privcmd, render);
	return lq_probe_run(&p, stdin);
}
#endif
