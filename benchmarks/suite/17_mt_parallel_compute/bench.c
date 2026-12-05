// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static void compute_chunk(int64_t s, int64_t e, uint64_t *out, int64_t rounds) {
    for (int64_t i = s; i < e; i++) {
        uint64_t z = (uint64_t)i * 0x9E3779B97F4A7C15ULL + 1ULL;
        for (int64_t r = 0; r < rounds; r++) {
            z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
            z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
            z = z ^ (z >> 31);
        }
        out[i] = z;
    }
}

typedef struct {
    uint64_t *out;
    int64_t n;
    int64_t rounds;
    int64_t chunk;
    atomic_int_fast64_t next_idx;
    pthread_barrier_t bar_start;
    pthread_barrier_t bar_end;
    int stop;
} Pool;

static void *worker_fn(void *arg) {
    Pool *p = (Pool *)arg;
    for (;;) {
        pthread_barrier_wait(&p->bar_start);
        if (p->stop) break;
        for (;;) {
            int64_t s = atomic_fetch_add_explicit(&p->next_idx, p->chunk, memory_order_relaxed);
            if (s >= p->n) break;
            int64_t e = s + p->chunk;
            if (e > p->n) e = p->n;
            compute_chunk(s, e, p->out, p->rounds);
        }
        pthread_barrier_wait(&p->bar_end);
    }
    return NULL;
}

static void run_parallel(Pool *p) {
    atomic_store_explicit(&p->next_idx, 0, memory_order_relaxed);
    pthread_barrier_wait(&p->bar_start);
    for (;;) {
        int64_t s = atomic_fetch_add_explicit(&p->next_idx, p->chunk, memory_order_relaxed);
        if (s >= p->n) break;
        int64_t e = s + p->chunk;
        if (e > p->n) e = p->n;
        compute_chunk(s, e, p->out, p->rounds);
    }
    pthread_barrier_wait(&p->bar_end);
}

int main(void) {
    const int64_t n = 524288;
    const int64_t rounds = 200;
    uint64_t *out = malloc((size_t)n * sizeof(uint64_t));

    Pool p;
    p.out = out;
    p.n = n;
    p.rounds = rounds;
    p.chunk = 1024;
    p.stop = 0;
    pthread_barrier_init(&p.bar_start, NULL, 8);
    pthread_barrier_init(&p.bar_end, NULL, 8);

    pthread_t ths[7];
    for (int i = 0; i < 7; i++) pthread_create(&ths[i], NULL, worker_fn, &p);

    run_parallel(&p);
    int64_t t0 = now_ns();
    for (int rep = 0; rep < 3; rep++) run_parallel(&p);
    int64_t dt_ns = now_ns() - t0;

    p.stop = 1;
    pthread_barrier_wait(&p.bar_start);
    for (int i = 0; i < 7; i++) pthread_join(ths[i], NULL);
    pthread_barrier_destroy(&p.bar_start);
    pthread_barrier_destroy(&p.bar_end);

    int64_t chk = (int64_t)((out[0] ^ out[n / 2] ^ out[n - 1]) & 0x7FFFFFFFFFFFFFFFULL);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    free(out);
    return 0;
}
