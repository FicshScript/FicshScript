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
#include <time.h>

#define BTREE_T 8
#define BTREE_MAX_KEYS (2 * BTREE_T - 1)
#define BTREE_MAX_CHILDREN (2 * BTREE_T)

typedef struct BTreeNode {
    uint64_t keys[BTREE_MAX_KEYS];
    uint64_t vals[BTREE_MAX_KEYS];
    struct BTreeNode *children[BTREE_MAX_CHILDREN];
    int64_t n;
    bool leaf;
} BTreeNode;

typedef struct {
    BTreeNode *root;
} BTree;

static int64_t now_ns(void) {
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

static BTreeNode *node_alloc(bool leaf) {
    BTreeNode *node = (BTreeNode *)calloc(1, sizeof(BTreeNode));
    if (!node) exit(1);
    node->leaf = leaf;
    node->n = 0;
    return node;
}

static void node_free_rec(BTreeNode *node) {
    if (!node) return;
    if (!node->leaf) {
        for (int64_t i = 0; i <= node->n; i++) {
            node_free_rec(node->children[i]);
        }
    }
    free(node);
}

static bool btree_find(const BTree *t, uint64_t key, uint64_t *out_val) {
    const BTreeNode *cur = t->root;
    while (cur != NULL) {
        int64_t i = 0;
        while (i < cur->n && key > cur->keys[i]) {
            i++;
        }
        if (i < cur->n && key == cur->keys[i]) {
            *out_val = cur->vals[i];
            return true;
        }
        if (cur->leaf) return false;
        cur = cur->children[i];
    }
    return false;
}

static void split_child(BTreeNode *parent, int64_t idx) {
    BTreeNode *y = parent->children[idx];
    BTreeNode *z = node_alloc(y->leaf);
    z->n = BTREE_T - 1;

    for (int64_t j = 0; j < BTREE_T - 1; j++) {
        z->keys[j] = y->keys[j + BTREE_T];
        z->vals[j] = y->vals[j + BTREE_T];
    }
    if (!y->leaf) {
        for (int64_t j = 0; j < BTREE_T; j++) {
            z->children[j] = y->children[j + BTREE_T];
            y->children[j + BTREE_T] = NULL;
        }
    }
    y->n = BTREE_T - 1;

    for (int64_t j = parent->n; j >= idx + 1; j--) {
        parent->children[j + 1] = parent->children[j];
    }
    parent->children[idx + 1] = z;

    for (int64_t j = parent->n - 1; j >= idx; j--) {
        parent->keys[j + 1] = parent->keys[j];
        parent->vals[j + 1] = parent->vals[j];
    }
    parent->keys[idx] = y->keys[BTREE_T - 1];
    parent->vals[idx] = y->vals[BTREE_T - 1];
    parent->n++;
}

static void insert_non_full(BTreeNode *x, uint64_t key, uint64_t val) {
    for (;;) {
        int64_t i = x->n - 1;
        if (x->leaf) {
            while (i >= 0 && key < x->keys[i]) {
                x->keys[i + 1] = x->keys[i];
                x->vals[i + 1] = x->vals[i];
                i--;
            }
            x->keys[i + 1] = key;
            x->vals[i + 1] = val;
            x->n++;
            return;
        }
        while (i >= 0 && key < x->keys[i]) {
            i--;
        }
        i++;
        if (x->children[i]->n == BTREE_MAX_KEYS) {
            split_child(x, i);
            if (key > x->keys[i]) {
                i++;
            }
        }
        x = x->children[i];
    }
}

static void btree_insert(BTree *t, uint64_t key, uint64_t val) {
    if (t->root == NULL) {
        BTreeNode *r = node_alloc(true);
        r->keys[0] = key;
        r->vals[0] = val;
        r->n = 1;
        t->root = r;
        return;
    }
    if (t->root->n == BTREE_MAX_KEYS) {
        BTreeNode *s = node_alloc(false);
        s->children[0] = t->root;
        t->root = s;
        split_child(s, 0);
        insert_non_full(s, key, val);
    } else {
        insert_non_full(t->root, key, val);
    }
}

static void borrow_from_prev(BTreeNode *x, int64_t idx) {
    BTreeNode *child = x->children[idx];
    BTreeNode *sib = x->children[idx - 1];

    for (int64_t i = child->n - 1; i >= 0; i--) {
        child->keys[i + 1] = child->keys[i];
        child->vals[i + 1] = child->vals[i];
    }
    if (!child->leaf) {
        for (int64_t i = child->n; i >= 0; i--) {
            child->children[i + 1] = child->children[i];
        }
    }
    child->keys[0] = x->keys[idx - 1];
    child->vals[0] = x->vals[idx - 1];
    if (!child->leaf) {
        child->children[0] = sib->children[sib->n];
        sib->children[sib->n] = NULL;
    }
    x->keys[idx - 1] = sib->keys[sib->n - 1];
    x->vals[idx - 1] = sib->vals[sib->n - 1];
    child->n++;
    sib->n--;
}

static void borrow_from_next(BTreeNode *x, int64_t idx) {
    BTreeNode *child = x->children[idx];
    BTreeNode *sib = x->children[idx + 1];

    child->keys[child->n] = x->keys[idx];
    child->vals[child->n] = x->vals[idx];
    if (!child->leaf) {
        child->children[child->n + 1] = sib->children[0];
    }
    x->keys[idx] = sib->keys[0];
    x->vals[idx] = sib->vals[0];

    for (int64_t i = 1; i < sib->n; i++) {
        sib->keys[i - 1] = sib->keys[i];
        sib->vals[i - 1] = sib->vals[i];
    }
    if (!sib->leaf) {
        for (int64_t i = 1; i <= sib->n; i++) {
            sib->children[i - 1] = sib->children[i];
        }
        sib->children[sib->n] = NULL;
    }
    child->n++;
    sib->n--;
}

static void merge_children(BTreeNode *x, int64_t idx) {
    BTreeNode *child = x->children[idx];
    BTreeNode *sib = x->children[idx + 1];

    child->keys[BTREE_T - 1] = x->keys[idx];
    child->vals[BTREE_T - 1] = x->vals[idx];

    for (int64_t i = 0; i < sib->n; i++) {
        child->keys[i + BTREE_T] = sib->keys[i];
        child->vals[i + BTREE_T] = sib->vals[i];
    }
    if (!child->leaf) {
        for (int64_t i = 0; i <= sib->n; i++) {
            child->children[i + BTREE_T] = sib->children[i];
            sib->children[i] = NULL;
        }
    }

    for (int64_t i = idx + 1; i < x->n; i++) {
        x->keys[i - 1] = x->keys[i];
        x->vals[i - 1] = x->vals[i];
    }
    for (int64_t i = idx + 2; i <= x->n; i++) {
        x->children[i - 1] = x->children[i];
    }
    x->children[x->n] = NULL;

    child->n += sib->n + 1;
    x->n--;
    free(sib);
}

static void fill_child(BTreeNode *x, int64_t idx) {
    if (idx != 0 && x->children[idx - 1]->n >= BTREE_T) {
        borrow_from_prev(x, idx);
    } else if (idx != x->n && x->children[idx + 1]->n >= BTREE_T) {
        borrow_from_next(x, idx);
    } else {
        if (idx != x->n) {
            merge_children(x, idx);
        } else {
            merge_children(x, idx - 1);
        }
    }
}

static void delete_from_node(BTreeNode *x, uint64_t key) {
    int64_t idx = 0;
    while (idx < x->n && x->keys[idx] < key) {
        idx++;
    }
    if (idx < x->n && x->keys[idx] == key) {
        if (x->leaf) {
            for (int64_t i = idx + 1; i < x->n; i++) {
                x->keys[i - 1] = x->keys[i];
                x->vals[i - 1] = x->vals[i];
            }
            x->n--;
        } else if (x->children[idx]->n >= BTREE_T) {
            BTreeNode *cur = x->children[idx];
            while (!cur->leaf) {
                cur = cur->children[cur->n];
            }
            uint64_t pk = cur->keys[cur->n - 1];
            uint64_t pv = cur->vals[cur->n - 1];
            x->keys[idx] = pk;
            x->vals[idx] = pv;
            delete_from_node(x->children[idx], pk);
        } else if (x->children[idx + 1]->n >= BTREE_T) {
            BTreeNode *cur = x->children[idx + 1];
            while (!cur->leaf) {
                cur = cur->children[0];
            }
            uint64_t sk = cur->keys[0];
            uint64_t sv = cur->vals[0];
            x->keys[idx] = sk;
            x->vals[idx] = sv;
            delete_from_node(x->children[idx + 1], sk);
        } else {
            merge_children(x, idx);
            delete_from_node(x->children[idx], key);
        }
        return;
    }

    if (x->leaf) return;

    bool flag = (idx == x->n);
    if (x->children[idx]->n < BTREE_T) {
        fill_child(x, idx);
    }
    if (flag && idx > x->n) {
        delete_from_node(x->children[idx - 1], key);
    } else {
        delete_from_node(x->children[idx], key);
    }
}

static void btree_delete(BTree *t, uint64_t key) {
    if (!t->root) return;
    delete_from_node(t->root, key);
    if (t->root->n == 0) {
        BTreeNode *tmp = t->root;
        if (t->root->leaf) {
            t->root = NULL;
        } else {
            t->root = t->root->children[0];
            tmp->children[0] = NULL;
        }
        free(tmp);
    }
}

static void inorder_checksum(const BTreeNode *x, uint64_t *hash, int64_t *count) {
    if (!x) return;
    for (int64_t i = 0; i < x->n; i++) {
        if (!x->leaf) inorder_checksum(x->children[i], hash, count);
        (*count)++;
        *hash = (*hash) * 0x9E3779B97F4A7C15ULL + (x->keys[i] ^ (x->vals[i] << 1));
    }
    if (!x->leaf) inorder_checksum(x->children[x->n], hash, count);
}

__attribute__((noinline))
static int64_t run_btree_churn(uint64_t *live, int64_t live_cap) {
    BTree tree = { NULL };
    uint64_t key_rng = 0x123456789ABCDEF0ULL;
    uint64_t op_rng = 0xFEDCBA9876543210ULL;
    int64_t live_len = 0;

    for (int64_t i = 0; i < 150000; i++) {
        uint64_t k = splitmix64(&key_rng);
        uint64_t v = k ^ 0xA5A5A5A5A5A5A5A5ULL;
        btree_insert(&tree, k, v);
        live[live_len++] = k;
    }

    uint64_t find_sum = 0;
    int64_t find_hits = 0;
    for (int64_t op_i = 0; op_i < 600000; op_i++) {
        uint64_t r = splitmix64(&op_rng) % 10ULL;
        if (r < 4ULL) {
            if (live_len > 0) {
                int64_t idx = (int64_t)(splitmix64(&op_rng) % (uint64_t)live_len);
                uint64_t val = 0;
                if (btree_find(&tree, live[idx], &val)) {
                    find_sum += val;
                    find_hits++;
                }
            }
        } else if (r < 7ULL) {
            if (live_len < live_cap) {
                uint64_t k = splitmix64(&key_rng);
                uint64_t v = k ^ 0xA5A5A5A5A5A5A5A5ULL;
                btree_insert(&tree, k, v);
                live[live_len++] = k;
            }
        } else {
            if (live_len > 0) {
                int64_t idx = (int64_t)(splitmix64(&op_rng) % (uint64_t)live_len);
                uint64_t k = live[idx];
                btree_delete(&tree, k);
                live_len--;
                live[idx] = live[live_len];
            }
        }
    }

    uint64_t hash = 0xCBF29CE484222325ULL;
    int64_t count = 0;
    inorder_checksum(tree.root, &hash, &count);
    node_free_rec(tree.root);
    tree.root = NULL;

    uint64_t combined = hash ^ (uint64_t)count ^ find_sum ^ (uint64_t)find_hits;
    return (int64_t)(combined & 0x7FFFFFFFFFFFFFFFULL);
}

int main(void) {
    const int64_t live_cap = 750000;
    uint64_t *live = (uint64_t *)malloc((size_t)live_cap * sizeof(uint64_t));
    if (!live) return 1;

    int64_t t0 = now_ns();
    int64_t chk = run_btree_churn(live, live_cap);
    int64_t dt_ns = now_ns() - t0;

    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    free(live);
    return 0;
}
