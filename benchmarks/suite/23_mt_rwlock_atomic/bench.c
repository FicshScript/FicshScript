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

#if defined(__x86_64__) || defined(__i386__)
#define CPU_PAUSE() __asm__ volatile("pause" ::: "memory")
#else
#define CPU_PAUSE() __asm__ volatile("yield" ::: "memory")
#endif

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

#define TBL_LEN 1024
#define INV_SUM 1000000ULL
#define Q_CAP 1024ULL
#define Q_MASK 1023ULL

typedef struct {
    uint64_t a;
    uint64_t b;
} PairSlot;

typedef struct {
    pthread_rwlock_t *rw;
    PairSlot *tbl;
    int64_t tid;
    int64_t ops;
    uint64_t read_sum;
} RwCtx;

static void *rw_worker(void *arg) {
    RwCtx *c = (RwCtx *)arg;
    uint64_t acc = 0;
    uint64_t st = (uint64_t)(c->tid + 1) * 0x9E3779B97F4A7C15ULL;
    for (int64_t i = 0; i < c->ops; i++) {
        st = st * 6364136223846793005ULL + 1442695040888963407ULL;
        int64_t idx = (int64_t)((st >> 32) & 1023ULL);
        if ((i % 10) == 0) {
            uint64_t delta = (uint64_t)((c->tid + 1) * 17 + (i & 63));
            pthread_rwlock_wrlock(c->rw);
            c->tbl[idx].a += delta;
            c->tbl[idx].b -= delta;
            pthread_rwlock_unlock(c->rw);
        } else {
            pthread_rwlock_rdlock(c->rw);
            uint64_t s0 = c->tbl[idx].a + c->tbl[idx].b;
            int64_t idx2 = (idx + 7) & 1023;
            uint64_t s1 = c->tbl[idx2].a + c->tbl[idx2].b;
            pthread_rwlock_unlock(c->rw);
            acc += s0 + s1;
        }
    }
    c->read_sum = acc;
    return NULL;
}

typedef struct {
    _Alignas(64) _Atomic uint64_t seq;
    _Atomic uint64_t val;
} MpmcCell;

typedef struct {
    _Alignas(64) _Atomic uint64_t enq_pos;
    _Alignas(64) _Atomic uint64_t deq_pos;
    MpmcCell *cells;
} MpmcQueue;

static void mpmc_enq(MpmcQueue *q, uint64_t val) {
    uint64_t pos = atomic_load_explicit(&q->enq_pos, memory_order_relaxed);
    for (;;) {
        MpmcCell *cell = &q->cells[pos & Q_MASK];
        uint64_t seq = atomic_load_explicit(&cell->seq, memory_order_acquire);
        int64_t dif = (int64_t)seq - (int64_t)pos;
        if (dif == 0) {
            if (atomic_compare_exchange_weak_explicit(&q->enq_pos, &pos, pos + 1,
                    memory_order_relaxed, memory_order_relaxed)) {
                atomic_store_explicit(&cell->val, val, memory_order_relaxed);
                atomic_store_explicit(&cell->seq, pos + 1, memory_order_release);
                return;
            }
        } else if (dif < 0) {
            CPU_PAUSE();
            pos = atomic_load_explicit(&q->enq_pos, memory_order_relaxed);
        } else {
            pos = atomic_load_explicit(&q->enq_pos, memory_order_relaxed);
        }
    }
}

static uint64_t mpmc_deq(MpmcQueue *q) {
    uint64_t pos = atomic_load_explicit(&q->deq_pos, memory_order_relaxed);
    for (;;) {
        MpmcCell *cell = &q->cells[pos & Q_MASK];
        uint64_t seq = atomic_load_explicit(&cell->seq, memory_order_acquire);
        int64_t dif = (int64_t)seq - (int64_t)(pos + 1);
        if (dif == 0) {
            if (atomic_compare_exchange_weak_explicit(&q->deq_pos, &pos, pos + 1,
                    memory_order_relaxed, memory_order_relaxed)) {
                uint64_t v = atomic_load_explicit(&cell->val, memory_order_relaxed);
                atomic_store_explicit(&cell->seq, pos + Q_CAP, memory_order_release);
                return v;
            }
        } else if (dif < 0) {
            CPU_PAUSE();
            pos = atomic_load_explicit(&q->deq_pos, memory_order_relaxed);
        } else {
            pos = atomic_load_explicit(&q->deq_pos, memory_order_relaxed);
        }
    }
}

typedef struct {
    MpmcQueue *q;
    int64_t tid;
    int64_t count;
    uint64_t sum;
} MpmcWorkerCtx;

static void *mpmc_prod(void *arg) {
    MpmcWorkerCtx *c = (MpmcWorkerCtx *)arg;
    uint64_t base = ((uint64_t)c->tid << 20) + 1ULL;
    for (int64_t i = 0; i < c->count; i++) {
        mpmc_enq(c->q, base + (uint64_t)i);
    }
    return NULL;
}

static void *mpmc_cons(void *arg) {
    MpmcWorkerCtx *c = (MpmcWorkerCtx *)arg;
    uint64_t acc = 0;
    for (int64_t i = 0; i < c->count; i++) {
        acc += mpmc_deq(c->q);
    }
    c->sum = acc;
    return NULL;
}

int main(void) {
    PairSlot *tbl = malloc(TBL_LEN * sizeof(PairSlot));
    MpmcCell *cells = aligned_alloc(64, Q_CAP * sizeof(MpmcCell));
    if (!tbl || !cells) return 1;

    for (int64_t i = 0; i < TBL_LEN; i++) {
        uint64_t a = (uint64_t)(i * 13 + 7);
        tbl[i].a = a;
        tbl[i].b = INV_SUM - a;
    }
    for (uint64_t i = 0; i < Q_CAP; i++) {
        atomic_init(&cells[i].seq, i);
        atomic_init(&cells[i].val, 0);
    }

    pthread_rwlock_t rw;
    pthread_rwlock_init(&rw, NULL);
    MpmcQueue q;
    atomic_init(&q.enq_pos, 0);
    atomic_init(&q.deq_pos, 0);
    q.cells = cells;

    RwCtx rw_ctxs[8];
    pthread_t rw_ths[8];
    MpmcWorkerCtx prod_ctxs[4], cons_ctxs[4];
    pthread_t pths[4], cths[4];

    int64_t t0 = now_ns();

    for (int k = 0; k < 8; k++) {
        rw_ctxs[k] = (RwCtx){ &rw, tbl, k, 30000, 0 };
        pthread_create(&rw_ths[k], NULL, rw_worker, &rw_ctxs[k]);
    }
    uint64_t phase_a_sum = 0;
    for (int k = 0; k < 8; k++) {
        pthread_join(rw_ths[k], NULL);
        phase_a_sum += rw_ctxs[k].read_sum;
    }
    uint64_t tbl_sum_a = 0;
    for (int i = 0; i < TBL_LEN; i++) tbl_sum_a += tbl[i].a;

    for (int k = 0; k < 4; k++) {
        cons_ctxs[k] = (MpmcWorkerCtx){ &q, k, 200000, 0 };
        pthread_create(&cths[k], NULL, mpmc_cons, &cons_ctxs[k]);
    }
    for (int k = 0; k < 4; k++) {
        prod_ctxs[k] = (MpmcWorkerCtx){ &q, k, 200000, 0 };
        pthread_create(&pths[k], NULL, mpmc_prod, &prod_ctxs[k]);
    }
    for (int k = 0; k < 4; k++) pthread_join(pths[k], NULL);
    uint64_t phase_b_sum = 0;
    for (int k = 0; k < 4; k++) {
        pthread_join(cths[k], NULL);
        phase_b_sum += cons_ctxs[k].sum;
    }

    int64_t dt_ns = now_ns() - t0;
    uint64_t digest = phase_a_sum ^ (tbl_sum_a * 2654435761ULL) ^ phase_b_sum;
    int64_t chk = (int64_t)(digest & 0x7FFFFFFFFFFFFFFFULL);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);

    pthread_rwlock_destroy(&rw);
    free(cells);
    free(tbl);
    return 0;
}
