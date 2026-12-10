// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef struct {
    uint64_t key;
    int64_t a;
    double b;
} Rec24;

typedef struct {
    uint64_t key;
    uint64_t payload[7];
} Rec64;

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static uint64_t splitmix64(uint64_t *state) {
    *state += 0x9E3779B97F4A7C15ULL;
    uint64_t z = *state;
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

static inline uint64_t mix_acc(uint64_t acc, uint64_t v) {
    return ((acc ^ v) * 0x9E3779B97F4A7C15ULL) ^ (acc >> 29);
}

#define DEFINE_GENVEC(T, NAME) \
typedef struct { \
    T *data; \
    int64_t len; \
    int64_t cap; \
} GenVec_##NAME; \
static void gvec_init_##NAME(GenVec_##NAME *v, int64_t initial_cap) { \
    int64_t c = initial_cap < 4 ? 4 : initial_cap; \
    v->data = (T *)malloc((size_t)c * sizeof(T)); \
    v->len = 0; \
    v->cap = v->data ? c : 0; \
} \
static void gvec_free_##NAME(GenVec_##NAME *v) { \
    free(v->data); \
    v->data = NULL; \
    v->len = 0; \
    v->cap = 0; \
} \
__attribute__((noinline)) \
static void gvec_grow_##NAME(GenVec_##NAME *v) { \
    int64_t ncap = v->cap * 2; \
    if (ncap < 4) ncap = 4; \
    T *ndata = (T *)realloc(v->data, (size_t)ncap * sizeof(T)); \
    if (!ndata) exit(1); \
    v->data = ndata; \
    v->cap = ncap; \
} \
static inline void gvec_push_##NAME(GenVec_##NAME *v, T item) { \
    int64_t l = v->len; \
    if (l >= v->cap) { \
        gvec_grow_##NAME(v); \
    } \
    v->data[l] = item; \
    v->len = l + 1; \
}

#define DEFINE_GENHEAP(T, NAME) \
typedef struct { \
    T *data; \
    int64_t len; \
    int64_t cap; \
} GenHeap_##NAME; \
static void gheap_init_##NAME(GenHeap_##NAME *h, int64_t cap) { \
    int64_t c = cap < 4 ? 4 : cap; \
    h->data = (T *)malloc((size_t)c * sizeof(T)); \
    h->len = 0; \
    h->cap = h->data ? c : 0; \
} \
static void gheap_free_##NAME(GenHeap_##NAME *h) { \
    free(h->data); \
    h->data = NULL; \
    h->len = 0; \
    h->cap = 0; \
} \
static void gheap_sift_down_##NAME(T *data, int64_t n, int64_t start, bool (*less)(const T *, const T *)) { \
    int64_t idx = start; \
    for (;;) { \
        int64_t left = 2 * idx + 1; \
        if (left >= n) break; \
        int64_t smallest = left; \
        int64_t right = left + 1; \
        if (right < n && less(&data[right], &data[left])) { \
            smallest = right; \
        } \
        if (!less(&data[smallest], &data[idx])) break; \
        T tmp = data[idx]; \
        data[idx] = data[smallest]; \
        data[smallest] = tmp; \
        idx = smallest; \
    } \
} \
static void gheap_push_##NAME(GenHeap_##NAME *h, T item, bool (*less)(const T *, const T *)) { \
    int64_t idx = h->len; \
    if (idx >= h->cap) return; \
    h->data[idx] = item; \
    h->len = idx + 1; \
    while (idx > 0) { \
        int64_t parent = (idx - 1) >> 1; \
        if (!less(&h->data[idx], &h->data[parent])) break; \
        T tmp = h->data[idx]; \
        h->data[idx] = h->data[parent]; \
        h->data[parent] = tmp; \
        idx = parent; \
    } \
} \
static T gheap_pop_##NAME(GenHeap_##NAME *h, bool (*less)(const T *, const T *)) { \
    T top = h->data[0]; \
    int64_t n = h->len - 1; \
    h->len = n; \
    if (n > 0) { \
        h->data[0] = h->data[n]; \
        gheap_sift_down_##NAME(h->data, n, 0, less); \
    } \
    return top; \
} \
static void gheap_replace_top_##NAME(GenHeap_##NAME *h, T item, bool (*less)(const T *, const T *)) { \
    h->data[0] = item; \
    gheap_sift_down_##NAME(h->data, h->len, 0, less); \
}

#define DEFINE_GSORT_FOLD(T, NAME) \
static inline void g_swap_##NAME(T *a, T *b) { \
    T tmp = *a; \
    *a = *b; \
    *b = tmp; \
} \
static void g_insertion_sort_##NAME(T *data, int64_t lo, int64_t hi, bool (*less)(const T *, const T *)) { \
    for (int64_t i = lo + 1; i <= hi; i++) { \
        T key = data[i]; \
        int64_t j = i - 1; \
        while (j >= lo && less(&key, &data[j])) { \
            data[j + 1] = data[j]; \
            j--; \
        } \
        data[j + 1] = key; \
    } \
} \
static void g_sift_down_max_##NAME(T *data, int64_t base, int64_t root, int64_t count, bool (*less)(const T *, const T *)) { \
    int64_t r = root; \
    for (;;) { \
        int64_t left = 2 * r + 1; \
        if (left >= count) break; \
        int64_t best = left; \
        int64_t right = left + 1; \
        if (right < count && less(&data[base + left], &data[base + right])) { \
            best = right; \
        } \
        if (!less(&data[base + r], &data[base + best])) break; \
        g_swap_##NAME(&data[base + r], &data[base + best]); \
        r = best; \
    } \
} \
static void g_heapsort_##NAME(T *data, int64_t lo, int64_t hi, bool (*less)(const T *, const T *)) { \
    int64_t count = hi - lo + 1; \
    for (int64_t i = (count / 2) - 1; i >= 0; i--) { \
        g_sift_down_max_##NAME(data, lo, i, count, less); \
    } \
    for (int64_t end = count - 1; end > 0; end--) { \
        g_swap_##NAME(&data[lo], &data[lo + end]); \
        g_sift_down_max_##NAME(data, lo, 0, end, less); \
    } \
} \
static void g_introsort_loop_##NAME(T *data, int64_t lo, int64_t hi, int64_t depth, bool (*less)(const T *, const T *)) { \
    while (hi - lo + 1 > 16) { \
        if (depth == 0) { \
            g_heapsort_##NAME(data, lo, hi, less); \
            return; \
        } \
        depth--; \
        int64_t mid = lo + ((hi - lo) >> 1); \
        if (less(&data[mid], &data[lo])) g_swap_##NAME(&data[mid], &data[lo]); \
        if (less(&data[hi], &data[lo])) g_swap_##NAME(&data[hi], &data[lo]); \
        if (less(&data[hi], &data[mid])) g_swap_##NAME(&data[hi], &data[mid]); \
        T pivot = data[mid]; \
        int64_t i = lo; \
        int64_t j = hi; \
        while (i <= j) { \
            while (less(&data[i], &pivot)) i++; \
            while (less(&pivot, &data[j])) j--; \
            if (i <= j) { \
                g_swap_##NAME(&data[i], &data[j]); \
                i++; \
                j--; \
            } \
        } \
        if ((j - lo) < (hi - i)) { \
            if (lo < j) g_introsort_loop_##NAME(data, lo, j, depth, less); \
            lo = i; \
        } else { \
            if (i < hi) g_introsort_loop_##NAME(data, i, hi, depth, less); \
            hi = j; \
        } \
    } \
    if (lo < hi) { \
        g_insertion_sort_##NAME(data, lo, hi, less); \
    } \
} \
static void gsort_##NAME(T *data, int64_t len, bool (*less)(const T *, const T *)) { \
    if (len <= 1) return; \
    int64_t depth = 0; \
    int64_t n = len; \
    while (n > 1) { \
        depth += 2; \
        n >>= 1; \
    } \
    g_introsort_loop_##NAME(data, 0, len - 1, depth, less); \
} \
static uint64_t gfold_##NAME(const T *data, int64_t len, uint64_t init, uint64_t (*fold_fn)(uint64_t, const T *)) { \
    uint64_t acc = init; \
    for (int64_t i = 0; i < len; i++) { \
        acc = fold_fn(acc, &data[i]); \
    } \
    return acc; \
}

DEFINE_GENVEC(int32_t, i32)
DEFINE_GENHEAP(int32_t, i32)
DEFINE_GSORT_FOLD(int32_t, i32)

DEFINE_GENVEC(double, f64)
DEFINE_GENHEAP(double, f64)
DEFINE_GSORT_FOLD(double, f64)

DEFINE_GENVEC(Rec24, rec24)
DEFINE_GENHEAP(Rec24, rec24)
DEFINE_GSORT_FOLD(Rec24, rec24)

DEFINE_GENVEC(Rec64, rec64)
DEFINE_GENHEAP(Rec64, rec64)
DEFINE_GSORT_FOLD(Rec64, rec64)

static bool less_i32(const int32_t *a, const int32_t *b) { return *a < *b; }
static uint64_t fold_i32(uint64_t acc, const int32_t *x) { return mix_acc(acc, (uint64_t)(int64_t)(*x)); }

static bool less_f64(const double *a, const double *b) { return *a < *b; }
static uint64_t fold_f64(uint64_t acc, const double *x) {
    uint64_t scaled = (uint64_t)((*x + 134217728.0) * 16.0);
    return mix_acc(acc, scaled);
}

static bool less_rec24(const Rec24 *x, const Rec24 *y) {
    if (x->key != y->key) return x->key < y->key;
    if (x->a != y->a) return x->a < y->a;
    return x->b < y->b;
}
static uint64_t fold_rec24(uint64_t acc, const Rec24 *x) {
    uint64_t bu = (uint64_t)(x->b * 8.0);
    uint64_t h = x->key ^ (uint64_t)x->a ^ (bu << 17);
    return mix_acc(acc, h);
}

static bool less_rec64(const Rec64 *x, const Rec64 *y) {
    if (x->key != y->key) return x->key < y->key;
    for (int k = 0; k < 7; k++) {
        if (x->payload[k] != y->payload[k]) return x->payload[k] < y->payload[k];
    }
    return false;
}
static uint64_t fold_rec64(uint64_t acc, const Rec64 *x) {
    uint64_t h = x->key ^ x->payload[0] ^ x->payload[3] ^ x->payload[6];
    return mix_acc(acc, h);
}

__attribute__((noinline))
static uint64_t run_i32(int64_t n, int64_t heap_k, uint64_t seed) {
    GenVec_i32 vec;
    gvec_init_i32(&vec, 64);
    GenHeap_i32 heap;
    gheap_init_i32(&heap, heap_k);

    uint64_t rng = seed;
    for (int64_t i = 0; i < n; i++) {
        uint64_t r = splitmix64(&rng);
        int32_t val = (int32_t)((int64_t)(r & 0xFFFFFFFFULL) - 0x80000000LL);
        gvec_push_i32(&vec, val);
        if (heap.len < heap_k) {
            gheap_push_i32(&heap, val, less_i32);
        } else if (less_i32(&heap.data[0], &val)) {
            gheap_replace_top_i32(&heap, val, less_i32);
        }
    }

    uint64_t digest = 0x123456789ABCDEF0ULL;
    while (heap.len > 0) {
        int32_t top = gheap_pop_i32(&heap, less_i32);
        digest = fold_i32(digest, &top);
    }
    gsort_i32(vec.data, vec.len, less_i32);
    digest = gfold_i32(vec.data, vec.len, digest, fold_i32);

    gheap_free_i32(&heap);
    gvec_free_i32(&vec);
    return digest;
}

__attribute__((noinline))
static uint64_t run_f64(int64_t n, int64_t heap_k, uint64_t seed) {
    GenVec_f64 vec;
    gvec_init_f64(&vec, 64);
    GenHeap_f64 heap;
    gheap_init_f64(&heap, heap_k);

    uint64_t rng = seed;
    for (int64_t i = 0; i < n; i++) {
        uint64_t r = splitmix64(&rng);
        double val = (double)(r & 0xFFFFFFFFULL) * 0.0625 - 134217728.0;
        gvec_push_f64(&vec, val);
        if (heap.len < heap_k) {
            gheap_push_f64(&heap, val, less_f64);
        } else if (less_f64(&heap.data[0], &val)) {
            gheap_replace_top_f64(&heap, val, less_f64);
        }
    }

    uint64_t digest = 0x123456789ABCDEF0ULL;
    while (heap.len > 0) {
        double top = gheap_pop_f64(&heap, less_f64);
        digest = fold_f64(digest, &top);
    }
    gsort_f64(vec.data, vec.len, less_f64);
    digest = gfold_f64(vec.data, vec.len, digest, fold_f64);

    gheap_free_f64(&heap);
    gvec_free_f64(&vec);
    return digest;
}

__attribute__((noinline))
static uint64_t run_rec24(int64_t n, int64_t heap_k, uint64_t seed) {
    GenVec_rec24 vec;
    gvec_init_rec24(&vec, 64);
    GenHeap_rec24 heap;
    gheap_init_rec24(&heap, heap_k);

    uint64_t rng = seed;
    for (int64_t i = 0; i < n; i++) {
        uint64_t r1 = splitmix64(&rng);
        uint64_t r2 = splitmix64(&rng);
        Rec24 val;
        val.key = r1;
        val.a = (int64_t)(r2 & 0xFFFFFFFFULL) - 0x80000000LL;
        val.b = (double)((r2 >> 32) & 0xFFFFFFULL) * 0.125;
        gvec_push_rec24(&vec, val);
        if (heap.len < heap_k) {
            gheap_push_rec24(&heap, val, less_rec24);
        } else if (less_rec24(&heap.data[0], &val)) {
            gheap_replace_top_rec24(&heap, val, less_rec24);
        }
    }

    uint64_t digest = 0x123456789ABCDEF0ULL;
    while (heap.len > 0) {
        Rec24 top = gheap_pop_rec24(&heap, less_rec24);
        digest = fold_rec24(digest, &top);
    }
    gsort_rec24(vec.data, vec.len, less_rec24);
    digest = gfold_rec24(vec.data, vec.len, digest, fold_rec24);

    gheap_free_rec24(&heap);
    gvec_free_rec24(&vec);
    return digest;
}

__attribute__((noinline))
static uint64_t run_rec64(int64_t n, int64_t heap_k, uint64_t seed) {
    GenVec_rec64 vec;
    gvec_init_rec64(&vec, 64);
    GenHeap_rec64 heap;
    gheap_init_rec64(&heap, heap_k);

    uint64_t rng = seed;
    for (int64_t i = 0; i < n; i++) {
        uint64_t r1 = splitmix64(&rng);
        uint64_t r2 = splitmix64(&rng);
        Rec64 val;
        val.key = r1;
        val.payload[0] = r2;
        for (int k = 1; k < 7; k++) {
            val.payload[k] = r2 ^ ((uint64_t)k * 0x517CC1B727220A95ULL);
        }
        gvec_push_rec64(&vec, val);
        if (heap.len < heap_k) {
            gheap_push_rec64(&heap, val, less_rec64);
        } else if (less_rec64(&heap.data[0], &val)) {
            gheap_replace_top_rec64(&heap, val, less_rec64);
        }
    }

    uint64_t digest = 0x123456789ABCDEF0ULL;
    while (heap.len > 0) {
        Rec64 top = gheap_pop_rec64(&heap, less_rec64);
        digest = fold_rec64(digest, &top);
    }
    gsort_rec64(vec.data, vec.len, less_rec64);
    digest = gfold_rec64(vec.data, vec.len, digest, fold_rec64);

    gheap_free_rec64(&heap);
    gvec_free_rec64(&vec);
    return digest;
}

int main(void) {
    const int64_t n = 131072;
    const int64_t heap_k = 1024;
    const int64_t rounds = 2;

    int64_t t0 = now_ns();
    uint64_t final_hash = 0xCAFEBABE12345678ULL;
    for (int64_t r = 0; r < rounds; r++) {
        uint64_t salt = (uint64_t)r * 0xBF58476D1CE4E5B9ULL;
        uint64_t d1 = run_i32(n, heap_k, 0x1111111111111111ULL ^ salt);
        uint64_t d2 = run_f64(n, heap_k, 0x2222222222222222ULL ^ salt);
        uint64_t d3 = run_rec24(n, heap_k, 0x3333333333333333ULL ^ salt);
        uint64_t d4 = run_rec64(n, heap_k, 0x4444444444444444ULL ^ salt);
        final_hash = mix_acc(final_hash, d1);
        final_hash = mix_acc(final_hash, d2);
        final_hash = mix_acc(final_hash, d3);
        final_hash = mix_acc(final_hash, d4);
    }
    int64_t dt_ns = now_ns() - t0;

    int64_t chk = (int64_t)(final_hash & 0x7FFFFFFFFFFFFFFFULL);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    return 0;
}
