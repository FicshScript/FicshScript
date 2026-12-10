// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

enum {
    K_RUNS = 16,
    RUN_RECS = 131072,
    TOTAL_RECS = 2097152,
    WRITE_CHUNK_RECS = 4096,
    READ_BUF_RECS = 2048
};

typedef struct {
    uint64_t key;
    uint64_t val;
} Rec;

typedef struct {
    uint64_t key;
    uint64_t val;
    int64_t run_idx;
} HeapItem;

static inline int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static inline uint64_t splitmix64(uint64_t *state) {
    *state += 0x9E3779B97F4A7C15ULL;
    uint64_t z = *state;
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

static inline int rec_lt(Rec a, Rec b) {
    return (a.key < b.key) || (a.key == b.key && a.val < b.val);
}

static inline int heap_lt(HeapItem a, HeapItem b) {
    return (a.key < b.key) || (a.key == b.key && a.val < b.val);
}

static void sort_recs(Rec *arr, int64_t lo, int64_t hi) {
    int64_t l = lo;
    int64_t r = hi;
    while (l < r) {
        Rec pivot = arr[(l + r) >> 1];
        int64_t i = l;
        int64_t j = r;
        while (i <= j) {
            while (rec_lt(arr[i], pivot)) i++;
            while (rec_lt(pivot, arr[j])) j--;
            if (i <= j) {
                Rec tmp = arr[i];
                arr[i] = arr[j];
                arr[j] = tmp;
                i++;
                j--;
            }
        }
        if ((j - l) < (r - i)) {
            if (l < j) sort_recs(arr, l, j);
            l = i;
        } else {
            if (i < r) sort_recs(arr, i, r);
            r = j;
        }
    }
}

static void sift_down(HeapItem *heap, int64_t n, int64_t idx) {
    int64_t i = idx;
    HeapItem item = heap[i];
    for (;;) {
        int64_t left = (i << 1) + 1;
        if (left >= n) break;
        int64_t best = left;
        int64_t right = left + 1;
        if (right < n && heap_lt(heap[right], heap[left])) {
            best = right;
        }
        if (!heap_lt(heap[best], item)) break;
        heap[i] = heap[best];
        i = best;
    }
    heap[i] = item;
}

static int write_all_fd(int fd, const void *buf, size_t bytes) {
    const uint8_t *p = (const uint8_t *)buf;
    size_t off = 0;
    while (off < bytes) {
        ssize_t n = write(fd, p + off, bytes - off);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (n == 0) return -1;
        off += (size_t)n;
    }
    return 0;
}

static int64_t read_full_chunk(int fd, void *buf, size_t cap_bytes) {
    uint8_t *p = (uint8_t *)buf;
    size_t off = 0;
    while (off < cap_bytes) {
        ssize_t n = read(fd, p + off, cap_bytes - off);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (n == 0) break;
        off += (size_t)n;
    }
    return (int64_t)off;
}

static void make_run_path(char *out, int run) {
    snprintf(out, 64, "/tmp/fsbench_extsort_r%02d.bin", run);
}

int main(void) {
    Rec *run_buf = (Rec *)malloc((size_t)RUN_RECS * sizeof(Rec));
    Rec *read_bufs = (Rec *)malloc((size_t)K_RUNS * (size_t)READ_BUF_RECS * sizeof(Rec));
    Rec *out_buf = (Rec *)malloc((size_t)WRITE_CHUNK_RECS * sizeof(Rec));
    if (!run_buf || !read_bufs || !out_buf) {
        free(run_buf);
        free(read_bufs);
        free(out_buf);
        return 1;
    }

    const char *out_path = "/tmp/fsbench_extsort_out.bin";
    char path[64];
    uint64_t rng = 0x123456789ABCDEF0ULL;

    int64_t t0 = now_ns();

    /* Phase 1: generate, sort, and write 16 runs in 64 KB chunks */
    for (int r = 0; r < K_RUNS; r++) {
        for (int64_t i = 0; i < RUN_RECS; i++) {
            run_buf[i].key = splitmix64(&rng);
            run_buf[i].val = splitmix64(&rng);
        }
        sort_recs(run_buf, 0, RUN_RECS - 1);
        make_run_path(path, r);
        int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 420);
        if (fd < 0) {
            free(run_buf);
            free(read_bufs);
            free(out_buf);
            return 2;
        }
        for (int64_t off = 0; off < RUN_RECS; off += WRITE_CHUNK_RECS) {
            if (write_all_fd(fd, run_buf + off, (size_t)WRITE_CHUNK_RECS * sizeof(Rec)) != 0) {
                close(fd);
                free(run_buf);
                free(read_bufs);
                free(out_buf);
                return 3;
            }
        }
        close(fd);
    }

    /* Phase 2: 16-way binary min-heap merge with 32 KB read buffers and 64 KB write chunks */
    int fds[K_RUNS];
    int64_t rpos[K_RUNS];
    int64_t rlen[K_RUNS];
    for (int r = 0; r < K_RUNS; r++) {
        fds[r] = -1;
        rpos[r] = 0;
        rlen[r] = 0;
    }

    HeapItem heap[K_RUNS];
    int64_t heap_sz = 0;

    for (int r = 0; r < K_RUNS; r++) {
        make_run_path(path, r);
        fds[r] = open(path, O_RDONLY);
        if (fds[r] < 0) {
            for (int k = 0; k < r; k++) close(fds[k]);
            free(run_buf);
            free(read_bufs);
            free(out_buf);
            return 4;
        }
        int64_t got_bytes = read_full_chunk(fds[r], read_bufs + (size_t)r * READ_BUF_RECS,
                                            (size_t)READ_BUF_RECS * sizeof(Rec));
        if (got_bytes < 0) {
            for (int k = 0; k <= r; k++) close(fds[k]);
            free(run_buf);
            free(read_bufs);
            free(out_buf);
            return 5;
        }
        rlen[r] = got_bytes / (int64_t)sizeof(Rec);
        if (rlen[r] > 0) {
            Rec first = read_bufs[(size_t)r * READ_BUF_RECS];
            heap[heap_sz].key = first.key;
            heap[heap_sz].val = first.val;
            heap[heap_sz].run_idx = r;
            heap_sz++;
        }
    }
    for (int64_t i = (heap_sz >> 1) - 1; i >= 0; i--) {
        sift_down(heap, heap_sz, i);
    }

    int out_fd = open(out_path, O_WRONLY | O_CREAT | O_TRUNC, 420);
    if (out_fd < 0) {
        for (int r = 0; r < K_RUNS; r++) close(fds[r]);
        free(run_buf);
        free(read_bufs);
        free(out_buf);
        return 6;
    }

    int64_t out_len = 0;
    int64_t merged_cnt = 0;
    uint64_t prev_key = 0;
    int has_prev = 0;
    uint64_t chk = 0;

    while (heap_sz > 0) {
        HeapItem top = heap[0];
        if (has_prev && top.key < prev_key) {
            close(out_fd);
            for (int r = 0; r < K_RUNS; r++) close(fds[r]);
            free(run_buf);
            free(read_bufs);
            free(out_buf);
            return 7;
        }
        prev_key = top.key;
        has_prev = 1;
        chk = chk * 31ULL + (top.key ^ top.val);

        out_buf[out_len].key = top.key;
        out_buf[out_len].val = top.val;
        out_len++;
        merged_cnt++;

        if (out_len == WRITE_CHUNK_RECS) {
            if (write_all_fd(out_fd, out_buf, (size_t)WRITE_CHUNK_RECS * sizeof(Rec)) != 0) {
                close(out_fd);
                for (int r = 0; r < K_RUNS; r++) close(fds[r]);
                free(run_buf);
                free(read_bufs);
                free(out_buf);
                return 8;
            }
            out_len = 0;
        }

        int64_t r = top.run_idx;
        rpos[r]++;
        if (rpos[r] == rlen[r]) {
            int64_t got_bytes = read_full_chunk(fds[r], read_bufs + (size_t)r * READ_BUF_RECS,
                                                (size_t)READ_BUF_RECS * sizeof(Rec));
            if (got_bytes < 0) {
                close(out_fd);
                for (int k = 0; k < K_RUNS; k++) close(fds[k]);
                free(run_buf);
                free(read_bufs);
                free(out_buf);
                return 9;
            }
            rlen[r] = got_bytes / (int64_t)sizeof(Rec);
            rpos[r] = 0;
        }
        if (rpos[r] < rlen[r]) {
            Rec nxt = read_bufs[(size_t)r * READ_BUF_RECS + (size_t)rpos[r]];
            heap[0].key = nxt.key;
            heap[0].val = nxt.val;
            heap[0].run_idx = r;
            sift_down(heap, heap_sz, 0);
        } else {
            heap_sz--;
            if (heap_sz > 0) {
                heap[0] = heap[heap_sz];
                sift_down(heap, heap_sz, 0);
            }
        }
    }

    if (out_len > 0) {
        if (write_all_fd(out_fd, out_buf, (size_t)out_len * sizeof(Rec)) != 0) {
            close(out_fd);
            for (int r = 0; r < K_RUNS; r++) close(fds[r]);
            free(run_buf);
            free(read_bufs);
            free(out_buf);
            return 10;
        }
    }

    close(out_fd);
    for (int r = 0; r < K_RUNS; r++) {
        close(fds[r]);
    }

    int64_t dt_ns = now_ns() - t0;

    for (int r = 0; r < K_RUNS; r++) {
        make_run_path(path, r);
        unlink(path);
    }
    unlink(out_path);

    free(run_buf);
    free(read_bufs);
    free(out_buf);

    if (merged_cnt != TOTAL_RECS) return 11;

    int64_t chk_i = (int64_t)(chk & 0x7FFFFFFFFFFFFFFFULL);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk_i);
    return 0;
}
