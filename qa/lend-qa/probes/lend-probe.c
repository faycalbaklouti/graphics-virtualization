/* lend-probe: the lender side of lend-qa (RAW-FORMAT.md 2.1). Commands on stdin, results on stdout. */
#include "probe.h"

#include <fcntl.h>
#include <inttypes.h>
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
	{ "bo-i915", cmd_bo_i915 }, { "gpu-batch", cmd_gpu_batch }, { "hold-i915", cmd_hold_i915 },
	{ "bo-nouveau", cmd_bo_nouveau }, { "hold-nouveau", cmd_hold_nouveau },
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

/* allgpu (review 5 F1): the filter around the results while lq_probe_run runs: each line of a command sent as
 * `id=<n> <command>` gets ` id=<n>` right after its KEY, so that each result names the command it answers */
static ssize_t id_write(void *cookie, const char *buf, size_t len)
{
	struct lq_probe *p = cookie;

	for (size_t i = 0; i < len; i++) {
		if (!p->keyed && (buf[i] == ' ' || buf[i] == '\n')) {
			if (p->id)
				fprintf(p->raw, " id=%" PRIu32, p->id);
			p->keyed = true;
		}
		fputc(buf[i], p->raw);
		if (buf[i] == '\n') {
			p->keyed = false;
			fflush(p->raw);
		}
	}
	return (ssize_t)len;
}

/* allgpu (review 5 F1): a command's leading `id=<n>`, n in canonical decimal from 1, taken off argv into p->id; 0 when
 * the command has none, -1 when its id is malformed */
static int take_id(struct lq_probe *p, int *argc, char **argv)
{
	uint64_t id;

	if (strncmp(argv[0], "id=", 3) != 0)
		return 0;
	if (!lq_parse_dec(argv[0] + 3, UINT32_MAX, &id) || id == 0 || *argc == 1)
		return -1;
	p->id = (uint32_t)id;
	memmove(argv, argv + 1, (size_t)--*argc * sizeof *argv);
	return 0;
}

int lq_probe_run(struct lq_probe *p, FILE *in)
{
	char *line = NULL;
	size_t cap = 0;
	int rc = 0;
	FILE *filter = fopencookie(p, "w", (cookie_io_functions_t){ .write = id_write });

	if (!filter)
		return lq_usage(p, "no result stream");
	setvbuf(filter, NULL, _IONBF, 0);
	p->raw = p->out;
	p->out = filter;
	p->in = in;
	while (rc == 0 && getline(&line, &cap, in) >= 0) {
		char *argv[9];
		int argc = 0;
		bool more = false;

		for (char *tok = strtok(line, " \t\r\n"); tok; tok = strtok(NULL, " \t\r\n")) {
			if (argc == 8) {
				more = true;
				break;
			}
			argv[argc++] = tok;
		}
		if (argc == 0)
			continue;
		if (take_id(p, &argc, argv) < 0) {
			rc = lq_usage(p, "id=N needs a command, with N in decimal from 1");
			continue;
		}
		/* allgpu (review 6 F4): a line of more than 8 words, after its id is taken, so that the answer names it */
		if (more) {
			rc = lq_usage(p, "too many arguments");
			continue;
		}
		if (strcmp(argv[0], "stop") == 0)
			break;
		size_t i = 0;
		while (i < sizeof commands / sizeof commands[0] && strcmp(commands[i].name, argv[0]) != 0)
			i++;
		rc = i == sizeof commands / sizeof commands[0] ? lq_usage(p, "unknown command") : commands[i].fn(p, argc, argv);
		p->id = 0;
		fflush(p->raw);
	}
	free(line);
	fclose(filter);
	p->out = p->raw;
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
