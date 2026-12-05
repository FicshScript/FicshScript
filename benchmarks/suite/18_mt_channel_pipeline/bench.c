// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

typedef struct {
    uint64_t *buf;
    int64_t cap;
    int64_t head;
    int64_t tail;
    int64_t len;
    int closed;
    pthread_mutex_t mtx;
    pthread_cond_t not_empty;
    pthread_cond_t not_full;
} Channel;

static void chan_init(Channel *ch, int64_t cap) {
    ch->buf = malloc((size_t)cap * sizeof(uint64_t));
    ch->cap = cap;
    ch->head = 0;
    ch->tail = 0;
    ch->len = 0;
    ch->closed = 0;
    pthread_mutex_init(&ch->mtx, NULL);
    pthread_cond_init(&ch->not_empty, NULL);
    pthread_cond_init(&ch->not_full, NULL);
}

static void chan_free(Channel *ch) {
    free(ch->buf);
    pthread_mutex_destroy(&ch->mtx);
    pthread_cond_destroy(&ch->not_empty);
    pthread_cond_destroy(&ch->not_full);
}

static void chan_close(Channel *ch) {
    pthread_mutex_lock(&ch->mtx);
    ch->closed = 1;
    pthread_cond_broadcast(&ch->not_empty);
    pthread_cond_broadcast(&ch->not_full);
    pthread_mutex_unlock(&ch->mtx);
}

static void chan_send(Channel *ch, uint64_t val) {
    pthread_mutex_lock(&ch->mtx);
    while (ch->len >= ch->cap && !ch->closed) {
        pthread_cond_wait(&ch->not_full, &ch->mtx);
    }
    if (!ch->closed) {
        ch->buf[ch->tail] = val;
        ch->tail++;
        if (ch->tail >= ch->cap) ch->tail = 0;
        ch->len++;
        pthread_cond_signal(&ch->not_empty);
    }
    pthread_mutex_unlock(&ch->mtx);
}

static int chan_recv(Channel *ch, uint64_t *out) {
    pthread_mutex_lock(&ch->mtx);
    while (ch->len == 0 && !ch->closed) {
        pthread_cond_wait(&ch->not_empty, &ch->mtx);
    }
    if (ch->len == 0) {
        pthread_mutex_unlock(&ch->mtx);
        return 0;
    }
    *out = ch->buf[ch->head];
    ch->head++;
    if (ch->head >= ch->cap) ch->head = 0;
    ch->len--;
    pthread_cond_signal(&ch->not_full);
    pthread_mutex_unlock(&ch->mtx);
    return 1;
}

typedef struct {
    Channel *ch;
    int64_t tid;
    int64_t count;
} ProdCtx;

typedef struct {
    Channel *ch;
    uint64_t sum;
} ConsCtx;

static void *prod_worker(void *arg) {
    ProdCtx *c = (ProdCtx *)arg;
    uint64_t base = ((uint64_t)c->tid << 20) + 1ULL;
    for (int64_t i = 0; i < c->count; i++) {
        chan_send(c->ch, base + (uint64_t)i);
    }
    return NULL;
}

static void *cons_worker(void *arg) {
    ConsCtx *c = (ConsCtx *)arg;
    uint64_t acc = 0;
    uint64_t v = 0;
    while (chan_recv(c->ch, &v)) {
        acc += v;
    }
    c->sum = acc;
    return NULL;
}

int main(void) {
    const int64_t per_prod = 250000;
    Channel ch;
    chan_init(&ch, 256);

    ProdCtx pctx[4];
    pthread_t pth[4];
    ConsCtx cctx = {&ch, 0};
    pthread_t cth;

    int64_t t0 = now_ns();
    pthread_create(&cth, NULL, cons_worker, &cctx);
    for (int k = 0; k < 4; k++) {
        pctx[k].ch = &ch;
        pctx[k].tid = k;
        pctx[k].count = per_prod;
        pthread_create(&pth[k], NULL, prod_worker, &pctx[k]);
    }
    for (int k = 0; k < 4; k++) pthread_join(pth[k], NULL);
    chan_close(&ch);
    pthread_join(cth, NULL);
    int64_t dt_ns = now_ns() - t0;

    int64_t chk = (int64_t)(cctx.sum & 0x7FFFFFFFFFFFFFFFULL);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    chan_free(&ch);
    return 0;
}
