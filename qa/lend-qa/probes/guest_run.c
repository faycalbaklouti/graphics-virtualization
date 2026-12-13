#include "guest.h"

#include <inttypes.h>
#include <pthread.h>
#include <sched.h>
#include <stdlib.h>
#include <time.h>

#include "common.h"

enum { LQ_GEN_WORDS = 16, LQ_THREAD_WORD = 504 };

struct run_ctx {
	FILE *out;
	pthread_mutex_t lock;
	volatile uint64_t *map;
	uint64_t first, pages, deadline_ns;
	unsigned threads;
	bool sliced;	/* S10: each thread sweeps only its own slice, printing its first read and wrong reads */
};

struct run_thread {
	struct run_ctx *ctx;
	pthread_t tid;
	unsigned id;
	int pinned;
	uint64_t reads, writes, stale;
};

static uint64_t now_ns(void)
{
	struct timespec ts;

	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (uint64_t)ts.tv_sec * 1000000000u + (uint64_t)ts.tv_nsec;
}

static int64_t page_gen(volatile uint64_t *page, uint64_t index)
{
	unsigned gen = (unsigned)(page[0] >> 48);

	for (unsigned w = 0; w < LQ_GEN_WORDS; w++)
		if (page[w] != lq_word(gen, index, w))
			return -1;
	return gen;
}

static void *observe(void *arg)
{
	struct run_thread *t = arg;
	struct run_ctx *c = t->ctx;
	int64_t *last = malloc(c->pages * sizeof *last), *best = malloc(c->pages * sizeof *best);
	uint64_t seq = 0, span = c->sliced ? c->pages / c->threads : c->pages;
	uint64_t base = c->sliced ? t->id * span : 0;

	for (uint64_t i = 0; last && best && i < c->pages; i++)
		last[i] = best[i] = -2;
	while (last && best && now_ns() < c->deadline_ns) {
		for (uint64_t i = base; i < base + span; i++) {
			uint64_t index = c->first + i;
			volatile uint64_t *page = c->map + index * LQ_PAGE_WORDS;
			int64_t gen = page_gen(page, index);
			t->reads++;
			if (gen != last[i]) {
				bool stale = gen >= 0 && gen < best[i];
				if (!c->sliced || seq == 0 || gen < 0 || stale) {
					pthread_mutex_lock(&c->lock);
					fprintf(c->out, "OBS thread=%u cpu=%u page=%" PRIu64 " gen=%" PRId64 " seq=%" PRIu64 "\n", t->id,
						t->id, index, gen, seq);
					pthread_mutex_unlock(&c->lock);
				}
				t->stale += stale;
				last[i] = gen;
				best[i] = gen > best[i] ? gen : best[i];
			}
			if (t->id < LQ_PAGE_WORDS - LQ_THREAD_WORD) {
				uint64_t mark = (uint64_t)t->id << 32 | (seq & 0xffffffffu);
				page[LQ_THREAD_WORD + t->id] = mark;
				t->writes++;
				t->stale += page[LQ_THREAD_WORD + t->id] != mark && page_gen(page, index) == gen;
			}
			seq++;
		}
	}
	free(last);
	free(best);
	return NULL;
}

int lq_guest_run(FILE *out, struct lq_window *w, uint64_t first, uint64_t pages, unsigned threads, uint64_t ms,
		 bool sliced)
{
	struct run_ctx ctx = { .out = out, .lock = PTHREAD_MUTEX_INITIALIZER, .map = w->map, .first = first, .pages = pages,
			       .deadline_ns = now_ns() + ms * 1000000u, .threads = threads, .sliced = sliced };
	struct run_thread *t = calloc(threads, sizeof *t);
	uint64_t reads = 0, writes = 0, stale = 0;

	if (!t)
		return 1;
	for (unsigned i = 0; i < threads; i++) {
		cpu_set_t set;
		pthread_attr_t attr;
		t[i] = (struct run_thread){ .ctx = &ctx, .id = i };
		CPU_ZERO(&set);
		CPU_SET(i, &set);
		pthread_attr_init(&attr);
		t[i].pinned = pthread_attr_setaffinity_np(&attr, sizeof set, &set) == 0;
		if (pthread_create(&t[i].tid, &attr, observe, &t[i]) != 0)
			t[i].pinned = -1;
		pthread_attr_destroy(&attr);
		pthread_mutex_lock(&ctx.lock);
		fprintf(out, "THREAD id=%u cpu=%u pinned=%d\n", i, i, t[i].pinned == 1);
		pthread_mutex_unlock(&ctx.lock);
	}
	for (unsigned i = 0; i < threads; i++) {
		if (t[i].pinned >= 0)
			pthread_join(t[i].tid, NULL);
		reads += t[i].reads;
		writes += t[i].writes;
		stale += t[i].stale;
	}
	fprintf(out, "RUN threads=%u reads=%" PRIu64 " writes=%" PRIu64 " stale=%" PRIu64 "\n", threads, reads, writes, stale);
	free(t);
	return 0;
}
