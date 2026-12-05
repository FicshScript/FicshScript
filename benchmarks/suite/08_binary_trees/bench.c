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

typedef struct TreeNode {
    struct TreeNode *left;
    struct TreeNode *right;
} TreeNode;

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static TreeNode *bottom_up_tree(int64_t depth) {
    TreeNode *n = malloc(sizeof(TreeNode));
    if (depth > 0) {
        n->left = bottom_up_tree(depth - 1);
        n->right = bottom_up_tree(depth - 1);
    } else {
        n->left = NULL;
        n->right = NULL;
    }
    return n;
}

static int64_t item_check(const TreeNode *n) {
    if (n->left == NULL) return 1;
    return 1 + item_check(n->left) + item_check(n->right);
}

static void free_tree(TreeNode *n) {
    if (!n) return;
    if (n->left) free_tree(n->left);
    if (n->right) free_tree(n->right);
    free(n);
}

__attribute__((noinline))
static int64_t run_binary_trees(int64_t min_depth, int64_t max_depth) {
    int64_t total_chk = 0;
    TreeNode *long_lived = bottom_up_tree(max_depth);

    for (int64_t depth = min_depth; depth <= max_depth; depth += 2) {
        int64_t iters = 1LL << (max_depth - depth + min_depth);
        int64_t chk = 0;
        for (int64_t i = 0; i < iters; i++) {
            TreeNode *t = bottom_up_tree(depth);
            chk += item_check(t);
            free_tree(t);
        }
        total_chk += chk;
    }

    total_chk += item_check(long_lived);
    free_tree(long_lived);
    return total_chk;
}

int main(void) {
    int64_t t0 = now_ns();
    int64_t chk = run_binary_trees(4, 16);
    int64_t dt_ns = now_ns() - t0;
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    return 0;
}
