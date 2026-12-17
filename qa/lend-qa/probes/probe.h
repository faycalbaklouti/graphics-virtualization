#ifndef LEND_QA_PROBE_H
#define LEND_QA_PROBE_H

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

#include "common.h"

enum { LQ_MAX_BUFS = 8, LQ_MAX_SLOTS = 16, LQ_QUARANTINE = 4 };

struct lq_buf {
	char name[LQ_NAME_MAX + 1];
	int fd;
	uint64_t pages;
	uint64_t map_offset;
	void *map;
	unsigned tag;		/* allgpu (review 5 F1): while mapped, the mapping's generation tag */
	bool is_bo;
	uint32_t handle;
};

struct lq_slot {
	bool used;
	uint32_t id;
	int buf;
	uint64_t gfn;
};

struct lq_probe {
	FILE *out;		/* the results; while lq_probe_run runs, a filter that adds the command's id to them */
	FILE *raw;		/* the stream lq_probe_init was given */
	uint32_t id;		/* allgpu (review 5 F1): the running command's id, 0 for none */
	bool keyed;		/* the filter: the current result line's KEY is written */
	unsigned maps;		/* allgpu (review 5 F1): the mappings made, the last one's tag */
	FILE *in;		/* the command stream; `rounds ... await` reads its replies from it */
	const char *privcmd_path;
	const char *render_path;
	int privcmd_fd;
	int lend_fd;
	int render_fd;
	bool nouveau_vm_init;
	bool have_window;
	uint64_t window_first_gfn;
	struct lq_buf bufs[LQ_MAX_BUFS];
	int nbufs;
	struct lq_slot slots[LQ_MAX_SLOTS];
};

typedef int (*lq_cmd)(struct lq_probe *p, int argc, char **argv);

void lq_probe_init(struct lq_probe *p, FILE *out, const char *privcmd_path, const char *render_path);
int lq_probe_run(struct lq_probe *p, FILE *in);

int lq_usage(struct lq_probe *p, const char *reason);
void lq_result(struct lq_probe *p, int err);
struct lq_buf *lq_buf_get(struct lq_probe *p, const char *name);
uint64_t lq_buf_window_page(struct lq_probe *p, const struct lq_buf *b);
int lq_privcmd(struct lq_probe *p);

int cmd_restrict(struct lq_probe *p, int argc, char **argv);
int cmd_open(struct lq_probe *p, int argc, char **argv);
int cmd_slot_add(struct lq_probe *p, int argc, char **argv);
int cmd_slot_add_raw(struct lq_probe *p, int argc, char **argv);
int cmd_slot_add_child(struct lq_probe *p, int argc, char **argv);
int cmd_slot_del(struct lq_probe *p, int argc, char **argv);
int cmd_foreign_map(struct lq_probe *p, int argc, char **argv);
int cmd_close_lending(struct lq_probe *p, int argc, char **argv);

int cmd_memfd(struct lq_probe *p, int argc, char **argv);
int cmd_mmap(struct lq_probe *p, int argc, char **argv);
int cmd_pattern(struct lq_probe *p, int argc, char **argv);
int cmd_readback(struct lq_probe *p, int argc, char **argv);
int cmd_residency(struct lq_probe *p, int argc, char **argv);
int cmd_pageout(struct lq_probe *p, int argc, char **argv);
int cmd_nodes(struct lq_probe *p, int argc, char **argv);
int cmd_move_pages(struct lq_probe *p, int argc, char **argv);
int cmd_mprotect(struct lq_probe *p, int argc, char **argv);
int cmd_punch(struct lq_probe *p, int argc, char **argv);
int cmd_truncate(struct lq_probe *p, int argc, char **argv);
int cmd_munmap(struct lq_probe *p, int argc, char **argv);

int cmd_rounds(struct lq_probe *p, int argc, char **argv);
int cmd_rounds_helper(struct lq_probe *p, int argc, char **argv);
int cmd_sweep(struct lq_probe *p, int argc, char **argv);
int cmd_bo(struct lq_probe *p, int argc, char **argv);
int cmd_gup_control(struct lq_probe *p, int argc, char **argv);
int cmd_gpu_use(struct lq_probe *p, int argc, char **argv);
int cmd_access(struct lq_probe *p, int argc, char **argv);
int cmd_exec(struct lq_probe *p, int argc, char **argv);
int cmd_bo_i915(struct lq_probe *p, int argc, char **argv);
int cmd_gpu_batch(struct lq_probe *p, int argc, char **argv);
int cmd_hold_i915(struct lq_probe *p, int argc, char **argv);
int cmd_bo_nouveau(struct lq_probe *p, int argc, char **argv);
int cmd_hold_nouveau(struct lq_probe *p, int argc, char **argv);

/* Writes generation gen into every page of b (through its file, or its mapping for a BO). */
int lq_pattern_write(struct lq_probe *p, struct lq_buf *b, unsigned gen);

/* allgpu (review 5 F1): b's mapping as a result line shows it: ` addr=0x<address> len=<bytes> tag=<tag>` */
void lq_print_mapping(struct lq_probe *p, const struct lq_buf *b);

/* Fills dwords (>= 2) with one PM4 type-3 NOP packet. */
void lq_gfx_nop_ib(uint32_t *ib, unsigned dwords);

/* Fills an i915 batch that writes nothing: MI_BATCH_BUFFER_END, then MI_NOOP to end on a qword. */
void lq_i915_batch(uint32_t batch[2]);

#endif
