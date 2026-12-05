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
    int64_t dist;
    int64_t node;
} HeapNode;

typedef struct {
    HeapNode *data;
    int64_t len;
    int64_t cap;
} VecHeap;

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static void heap_push(VecHeap *h, HeapNode item) {
    if (h->len >= h->cap) {
        h->cap *= 2;
        h->data = realloc(h->data, (size_t)h->cap * sizeof(HeapNode));
    }
    int64_t idx = h->len++;
    h->data[idx] = item;
    HeapNode *d = h->data;
    while (idx > 0) {
        int64_t p = (idx - 1) >> 1;
        if (d[p].dist <= d[idx].dist) break;
        HeapNode tmp = d[p];
        d[p] = d[idx];
        d[idx] = tmp;
        idx = p;
    }
}

static HeapNode heap_pop(VecHeap *h) {
    HeapNode *d = h->data;
    HeapNode top = d[0];
    int64_t n = --h->len;
    if (n > 0) {
        d[0] = d[n];
        int64_t idx = 0;
        for (;;) {
            int64_t l = (idx << 1) + 1;
            if (l >= n) break;
            int64_t best = l;
            int64_t r = l + 1;
            if (r < n && d[r].dist < d[l].dist) best = r;
            if (d[idx].dist <= d[best].dist) break;
            HeapNode tmp = d[idx];
            d[idx] = d[best];
            d[best] = tmp;
            idx = best;
        }
    }
    return top;
}

__attribute__((noinline))
static int64_t dijkstra_run(int64_t nv, const int64_t *head, const int64_t *to, const int64_t *wt, int64_t src, int64_t *dist) {
    const int64_t inf = 1000000000000000LL;
    for (int64_t i = 0; i < nv; i++) dist[i] = inf;
    dist[src] = 0;

    VecHeap pq;
    pq.cap = 1024;
    pq.len = 0;
    pq.data = malloc((size_t)pq.cap * sizeof(HeapNode));

    heap_push(&pq, (HeapNode){0, src});
    while (pq.len > 0) {
        HeapNode cur = heap_pop(&pq);
        int64_t u = cur.node;
        if (cur.dist > dist[u]) continue;
        int64_t e_start = head[u];
        int64_t e_end = head[u + 1];
        for (int64_t e = e_start; e < e_end; e++) {
            int64_t v = to[e];
            int64_t nd = cur.dist + wt[e];
            if (nd < dist[v]) {
                dist[v] = nd;
                heap_push(&pq, (HeapNode){nd, v});
            }
        }
    }

    free(pq.data);
    int64_t sum = 0;
    for (int64_t i = 0; i < nv; i++) {
        if (dist[i] < inf) sum += dist[i];
    }
    return sum;
}

int main(void) {
    const int64_t nv = 65536;
    const int64_t deg = 6;
    const int64_t ne = nv * deg;
    int64_t *head = malloc((size_t)(nv + 1) * sizeof(int64_t));
    int64_t *to = malloc((size_t)ne * sizeof(int64_t));
    int64_t *wt = malloc((size_t)ne * sizeof(int64_t));
    int64_t *dist = malloc((size_t)nv * sizeof(int64_t));

    uint64_t st = 0x123456789ABCDEF1ULL;
    for (int64_t u = 0; u < nv; u++) {
        head[u] = u * deg;
        for (int64_t k = 0; k < deg; k++) {
            st ^= st << 13; st ^= st >> 7; st ^= st << 17;
            int64_t dst_v = (int64_t)((st >> 16) & (uint64_t)(nv - 1));
            st ^= st << 13; st ^= st >> 7; st ^= st << 17;
            int64_t w = 1 + (int64_t)((st >> 8) % 1000ULL);
            to[u * deg + k] = dst_v;
            wt[u * deg + k] = w;
        }
    }
    head[nv] = ne;

    int64_t srcs[4] = {0, 16384, 32768, 49152};
    int64_t t0 = now_ns();
    int64_t total = 0;
    for (int s = 0; s < 4; s++) {
        total += dijkstra_run(nv, head, to, wt, srcs[s], dist);
    }
    int64_t dt_ns = now_ns() - t0;

    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)total);
    free(head); free(to); free(wt); free(dist);
    return 0;
}
