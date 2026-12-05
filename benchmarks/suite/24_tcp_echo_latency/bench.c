// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include <arpa/inet.h>
#include <netinet/in.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define MSG_LEN 64
#define WARMUP_REQS 100
#define TIMED_REQS 8000

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static int send_exact(int fd, const uint8_t *buf, int64_t len) {
    int64_t sent = 0;
    while (sent < len) {
        ssize_t n = send(fd, buf + sent, (size_t)(len - sent), 0);
        if (n <= 0) return 0;
        sent += n;
    }
    return 1;
}

static int recv_exact(int fd, uint8_t *buf, int64_t len) {
    int64_t got = 0;
    while (got < len) {
        ssize_t n = recv(fd, buf + got, (size_t)(len - got), 0);
        if (n <= 0) return 0;
        got += n;
    }
    return 1;
}

typedef struct {
    int listen_fd;
    int64_t total_reqs;
} ServerCtx;

static void *server_worker(void *arg) {
    ServerCtx *c = (ServerCtx *)arg;
    int cli = accept(c->listen_fd, NULL, NULL);
    if (cli < 0) return NULL;
    uint8_t buf[MSG_LEN];
    for (int64_t i = 0; i < c->total_reqs; i++) {
        if (!recv_exact(cli, buf, MSG_LEN)) break;
        for (int64_t k = 0; k < MSG_LEN; k++) {
            buf[k] = (uint8_t)(((buf[k] ^ 0x5AU) + (uint32_t)k) & 255U);
        }
        if (!send_exact(cli, buf, MSG_LEN)) break;
    }
    close(cli);
    return NULL;
}

static int cmp_i64(const void *a, const void *b) {
    int64_t x = *(const int64_t *)a;
    int64_t y = *(const int64_t *)b;
    return (x > y) - (x < y);
}

int main(void) {
    int lfd = -1;
    int port = 39100;
    for (; port < 39300; port++) {
        int fd = socket(AF_INET, SOCK_STREAM, 0);
        if (fd < 0) continue;
        int one = 1;
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
        struct sockaddr_in addr;
        memset(&addr, 0, sizeof(addr));
        addr.sin_family = AF_INET;
        addr.sin_port = htons((uint16_t)port);
        addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) == 0 && listen(fd, 16) == 0) {
            lfd = fd;
            break;
        }
        close(fd);
    }
    if (lfd < 0) return 1;

    ServerCtx sctx = { lfd, WARMUP_REQS + TIMED_REQS };
    pthread_t sth;
    if (pthread_create(&sth, NULL, server_worker, &sctx) != 0) {
        close(lfd);
        return 1;
    }

    int cfd = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in caddr;
    memset(&caddr, 0, sizeof(caddr));
    caddr.sin_family = AF_INET;
    caddr.sin_port = htons((uint16_t)port);
    caddr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (cfd < 0 || connect(cfd, (struct sockaddr *)&caddr, sizeof(caddr)) != 0) {
        if (cfd >= 0) close(cfd);
        close(lfd);
        pthread_join(sth, NULL);
        return 1;
    }

    int64_t *lats = malloc(TIMED_REQS * sizeof(int64_t));
    uint8_t req[MSG_LEN], resp[MSG_LEN];

    for (int64_t w = 0; w < WARMUP_REQS; w++) {
        for (int64_t k = 0; k < MSG_LEN; k++) req[k] = (uint8_t)((w + k) & 255);
        if (!send_exact(cfd, req, MSG_LEN)) break;
        if (!recv_exact(cfd, resp, MSG_LEN)) break;
    }

    uint64_t acc = 0xcbf29ce484222325ULL;
    int64_t t_all0 = now_ns();
    for (int64_t r = 0; r < TIMED_REQS; r++) {
        int64_t base = (r * 31 + 7) & 255;
        for (int64_t k = 0; k < MSG_LEN; k++) req[k] = (uint8_t)((base + k * 3) & 255);
        int64_t t0 = now_ns();
        if (!send_exact(cfd, req, MSG_LEN)) break;
        if (!recv_exact(cfd, resp, MSG_LEN)) break;
        lats[r] = now_ns() - t0;
        acc = (acc ^ (uint64_t)resp[0] ^ ((uint64_t)resp[31] << 8) ^ ((uint64_t)resp[63] << 16)) * 0x00000100000001b3ULL;
    }
    int64_t dt_ns = now_ns() - t_all0;

    close(cfd);
    pthread_join(sth, NULL);
    close(lfd);

    qsort(lats, TIMED_REQS, sizeof(int64_t), cmp_i64);
    double p50_us = (double)lats[TIMED_REQS / 2] / 1000.0;
    double p99_us = (double)lats[(TIMED_REQS * 99) / 100] / 1000.0;
    double p999_us = (double)lats[(TIMED_REQS * 999) / 1000] / 1000.0;
    int64_t chk = (int64_t)(acc & 0x7FFFFFFFFFFFFFFFULL);
    printf("time_ms=%.3f checksum=%lld p50_us=%.2f p99_us=%.2f p999_us=%.2f\n",
           (double)dt_ns / 1e6, (long long)chk, p50_us, p99_us, p999_us);
    free(lats);
    return 0;
}
