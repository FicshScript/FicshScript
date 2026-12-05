// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

typedef struct {
    double x, y, vx, vy;
    int64_t hp;
    uint32_t tag;
} Entity;

typedef struct {
    uint32_t idx;
    uint32_t gen;
} Handle;

typedef struct {
    Entity *data;
    uint32_t *gens;
    uint8_t *alive;
    int64_t cap;
    int64_t count;
    int64_t next_free;
} Pool;

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static void pool_init(Pool *p, int64_t cap) {
    p->data = malloc((size_t)cap * sizeof(Entity));
    p->gens = malloc((size_t)cap * sizeof(uint32_t));
    p->alive = malloc((size_t)cap);
    p->cap = cap;
    p->count = 0;
    p->next_free = 0;
    for (int64_t i = 0; i < cap; i++) {
        p->gens[i] = 1U;
        p->alive[i] = 0;
    }
}

static void pool_destroy(Pool *p) {
    free(p->data);
    free(p->gens);
    free(p->alive);
}

static Handle pool_insert(Pool *p, Entity val) {
    if (p->count >= p->cap) return (Handle){0, 0};
    int64_t cap = p->cap;
    uint8_t *alive = p->alive;
    int64_t start = p->next_free;
    if (start < 0 || start >= cap) start = 0;
    for (int64_t i = start; i < cap; i++) {
        if (alive[i] == 0) {
            alive[i] = 1;
            p->data[i] = val;
            p->count++;
            int64_t nf = i + 1;
            if (nf >= cap) nf = 0;
            p->next_free = nf;
            return (Handle){(uint32_t)i, p->gens[i]};
        }
    }
    for (int64_t i = 0; i < start; i++) {
        if (alive[i] == 0) {
            alive[i] = 1;
            p->data[i] = val;
            p->count++;
            p->next_free = i + 1;
            return (Handle){(uint32_t)i, p->gens[i]};
        }
    }
    return (Handle){0, 0};
}

static inline Entity *pool_get(Pool *p, Handle h) {
    int64_t i = (int64_t)h.idx;
    if (h.gen == 0 || i < 0 || i >= p->cap) return NULL;
    if (p->alive[i] == 0 || p->gens[i] != h.gen) return NULL;
    return &p->data[i];
}

static int pool_remove(Pool *p, Handle h) {
    int64_t i = (int64_t)h.idx;
    if (h.gen == 0 || i < 0 || i >= p->cap) return 0;
    if (p->alive[i] == 0 || p->gens[i] != h.gen) return 0;
    p->alive[i] = 0;
    uint32_t ng = p->gens[i] + 1U;
    if (ng == 0) ng = 1U;
    p->gens[i] = ng;
    p->count--;
    if (i < p->next_free) p->next_free = i;
    return 1;
}

__attribute__((noinline))
static int64_t run_ecs_sim(int64_t cap, int64_t n_live, int64_t ticks) {
    Pool p;
    pool_init(&p, cap);
    Handle *active = malloc((size_t)n_live * sizeof(Handle));
    Handle stale[200];

    for (int64_t i = 0; i < n_live; i++) {
        Entity e = {(double)i * 0.5, (double)i * 0.25, 0.125, -0.0625, 100 + (i & 63), (uint32_t)(i & 255)};
        active[i] = pool_insert(&p, e);
    }

    int64_t valid_cnt = 0;
    int64_t stale_ok = 0;
    for (int64_t t = 0; t < ticks; t++) {
        for (int64_t k = 0; k < 2000; k++) {
            int64_t slot = (k * 19 + t * 31) % n_live;
            if (k < 200) stale[k] = active[slot];
            pool_remove(&p, active[slot]);
        }
        for (int64_t k = 0; k < 2000; k++) {
            int64_t slot = (k * 19 + t * 31) % n_live;
            Entity e = {(double)t * 0.25, (double)k * 0.5, 0.25, 0.125, 50 + (k & 31), (uint32_t)((t + k) & 255)};
            active[slot] = pool_insert(&p, e);
        }
        for (int64_t k = 0; k < 200; k++) {
            if (pool_get(&p, stale[k]) == NULL) stale_ok++;
        }
        for (int64_t i = 0; i < n_live; i++) {
            Entity *ep = pool_get(&p, active[i]);
            if (ep != NULL) {
                ep->x += ep->vx;
                ep->y += ep->vy;
                ep->hp += 1;
                valid_cnt++;
            }
        }
    }

    int64_t hp_sum = 0;
    for (int64_t i = 0; i < n_live; i++) {
        Entity *ep = pool_get(&p, active[i]);
        if (ep != NULL) {
            hp_sum += ep->hp + (int64_t)ep->x;
        }
    }
    free(active);
    pool_destroy(&p);
    return hp_sum + valid_cnt + stale_ok;
}

int main(void) {
    int64_t t0 = now_ns();
    int64_t chk = run_ecs_sim(65536, 40000, 400);
    int64_t dt_ns = now_ns() - t0;
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    return 0;
}
