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

#define RADIX_N 8388608LL
#define RADIX_THREADS 8LL
#define RADIX_CHUNK (RADIX_N / RADIX_THREADS)
#define RADIX_ROUNDS 2LL

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

typedef struct {
    const uint64_t *orig;
    uint64_t *src;
    uint64_t *dst;
    uint64_t *hist;
    uint64_t *offsets;
    pthread_barrier_t bar;
} SharedRadix;

typedef struct {
    SharedRadix *sh;
    int64_t tid;
} WorkerArg;

static void radix_body(SharedRadix *sh, int64_t tid) {
    const int64_t start = tid * RADIX_CHUNK;
    const int64_t end = start + RADIX_CHUNK;
    const uint64_t *orig = sh->orig;
    uint64_t *hist = sh->hist;
    uint64_t *offsets = sh->offsets;
    const int64_t hbase = tid * 256;

    uint64_t local_hist[256];
    uint64_t local_off[256];

    for (int64_t round = 0; round < RADIX_ROUNDS; round++) {
        for (int64_t i = start; i < end; i++) {
            sh->src[i] = orig[i];
        }
        pthread_barrier_wait(&sh->bar);

        uint64_t *cur_src = sh->src;
        uint64_t *cur_dst = sh->dst;
        for (int64_t pass = 0; pass < 8; pass++) {
            const unsigned shift = (unsigned)(pass * 8);
            for (int64_t b = 0; b < 256; b++) {
                local_hist[b] = 0;
            }
            for (int64_t i = start; i < end; i++) {
                uint64_t v = cur_src[i];
                local_hist[(v >> shift) & 0xFFULL]++;
            }
            for (int64_t b = 0; b < 256; b++) {
                hist[hbase + b] = local_hist[b];
            }

            pthread_barrier_wait(&sh->bar);

            if (tid == 0) {
                uint64_t pos = 0;
                for (int64_t b = 0; b < 256; b++) {
                    for (int64_t t = 0; t < RADIX_THREADS; t++) {
                        int64_t idx = t * 256 + b;
                        uint64_t c = hist[idx];
                        offsets[idx] = pos;
                        pos += c;
                    }
                }
            }

            pthread_barrier_wait(&sh->bar);

            for (int64_t b = 0; b < 256; b++) {
                local_off[b] = offsets[hbase + b];
            }
            for (int64_t i = start; i < end; i++) {
                uint64_t v = cur_src[i];
                uint64_t bucket = (v >> shift) & 0xFFULL;
                uint64_t dst_idx = local_off[bucket]++;
                cur_dst[dst_idx] = v;
            }

            uint64_t *tmp = cur_src;
            cur_src = cur_dst;
            cur_dst = tmp;

            pthread_barrier_wait(&sh->bar);
        }
    }
}

static void *radix_worker(void *raw) {
    WorkerArg *arg = (WorkerArg *)raw;
    pthread_barrier_wait(&arg->sh->bar);
    radix_body(arg->sh, arg->tid);
    return NULL;
}

int main(void) {
    uint64_t *orig = (uint64_t *)malloc((size_t)RADIX_N * sizeof(uint64_t));
    uint64_t *src = (uint64_t *)calloc((size_t)RADIX_N, sizeof(uint64_t));
    uint64_t *dst = (uint64_t *)calloc((size_t)RADIX_N, sizeof(uint64_t));
    uint64_t *hist = (uint64_t *)calloc((size_t)(RADIX_THREADS * 256), sizeof(uint64_t));
    uint64_t *offsets = (uint64_t *)calloc((size_t)(RADIX_THREADS * 256), sizeof(uint64_t));
    if (!orig || !src || !dst || !hist || !offsets) {
        free(orig);
        free(src);
        free(dst);
        free(hist);
        free(offsets);
        return 1;
    }

    uint64_t state = 0x123456789ABCDEF0ULL;
    for (int64_t i = 0; i < RADIX_N; i++) {
        state += 0x9E3779B97F4A7C15ULL;
        uint64_t z = state;
        z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
        z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
        orig[i] = z ^ (z >> 31);
    }

    SharedRadix sh = {
        .orig = orig,
        .src = src,
        .dst = dst,
        .hist = hist,
        .offsets = offsets,
    };
    pthread_barrier_init(&sh.bar, NULL, (unsigned)RADIX_THREADS);

    WorkerArg args[8];
    pthread_t ths[7];
    for (int64_t t = 1; t < RADIX_THREADS; t++) {
        args[t].sh = &sh;
        args[t].tid = t;
        pthread_create(&ths[t - 1], NULL, radix_worker, &args[t]);
    }

    int64_t t0 = now_ns();
    pthread_barrier_wait(&sh.bar);
    radix_body(&sh, 0);
    int64_t dt_ns = now_ns() - t0;

    for (int i = 0; i < 7; i++) {
        pthread_join(ths[i], NULL);
    }
    pthread_barrier_destroy(&sh.bar);

    uint64_t violations = 0;
    for (int64_t i = 1; i < RADIX_N; i++) {
        if (src[i] < src[i - 1]) {
            violations++;
        }
    }

    uint64_t acc = violations * 0x9E3779B97F4A7C15ULL;
    for (int64_t k = 0; k < 7; k++) {
        int64_t idx = (k * RADIX_N) / 7;
        acc ^= src[idx] * (uint64_t)(k + 1);
        acc = (acc << 7) | (acc >> 57);
    }
    acc ^= src[RADIX_N - 1] * 8ULL;
    int64_t chk = (int64_t)(acc & 0x7FFFFFFFFFFFFFFFULL);

    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);

    free(orig);
    free(src);
    free(dst);
    free(hist);
    free(offsets);
    return 0;
}
