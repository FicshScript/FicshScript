// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

enum { NK_LIT = 0, NK_VAR, NK_NEG, NK_ADD, NK_SUB, NK_MUL, NK_DIV, NK_XOR, NK_COND };

typedef struct AstNode AstNode;
struct AstNode {
    int64_t kind;
    uint64_t val;
    AstNode *a;
    AstNode *b;
    AstNode *c;
};

typedef struct {
    uint8_t *base;
    int64_t pos;
    int64_t cap;
} Arena;

static inline AstNode *alloc_node(Arena *a, int64_t kind, uint64_t val, AstNode *l, AstNode *r, AstNode *t) {
    int64_t al = (int64_t)_Alignof(AstNode);
    int64_t p = (a->pos + al - 1) & (-al);
    a->pos = p + (int64_t)sizeof(AstNode);
    AstNode *n = (AstNode *)(a->base + p);
    n->kind = kind;
    n->val = val;
    n->a = l;
    n->b = r;
    n->c = t;
    return n;
}

typedef struct {
    const uint8_t *src;
    int64_t len;
    int64_t pos;
    Arena *arena;
} Parser;

static inline void skip_ws(Parser *p) {
    while (p->pos < p->len) {
        uint8_t ch = p->src[p->pos];
        if (ch == ' ' || ch == '\t' || ch == '\n') p->pos++;
        else break;
    }
}

static AstNode *parse_expr(Parser *p);
static AstNode *parse_add(Parser *p);
static AstNode *parse_mul(Parser *p);
static AstNode *parse_unary(Parser *p);
static AstNode *parse_atom(Parser *p);

static AstNode *parse_xor(Parser *p) {
    AstNode *left = parse_add(p);
    for (;;) {
        skip_ws(p);
        if (p->pos < p->len && p->src[p->pos] == '^') {
            p->pos++;
            AstNode *right = parse_add(p);
            left = alloc_node(p->arena, NK_XOR, 0, left, right, NULL);
        } else break;
    }
    return left;
}

static AstNode *parse_expr(Parser *p) { return parse_xor(p); }

static AstNode *parse_add(Parser *p) {
    AstNode *left = parse_mul(p);
    for (;;) {
        skip_ws(p);
        if (p->pos >= p->len) break;
        uint8_t ch = p->src[p->pos];
        if (ch == '+') {
            p->pos++;
            AstNode *right = parse_mul(p);
            left = alloc_node(p->arena, NK_ADD, 0, left, right, NULL);
        } else if (ch == '-') {
            p->pos++;
            AstNode *right = parse_mul(p);
            left = alloc_node(p->arena, NK_SUB, 0, left, right, NULL);
        } else break;
    }
    return left;
}

static AstNode *parse_mul(Parser *p) {
    AstNode *left = parse_unary(p);
    for (;;) {
        skip_ws(p);
        if (p->pos >= p->len) break;
        uint8_t ch = p->src[p->pos];
        if (ch == '*') {
            p->pos++;
            AstNode *right = parse_unary(p);
            left = alloc_node(p->arena, NK_MUL, 0, left, right, NULL);
        } else if (ch == '/') {
            p->pos++;
            AstNode *right = parse_unary(p);
            left = alloc_node(p->arena, NK_DIV, 0, left, right, NULL);
        } else break;
    }
    return left;
}

static AstNode *parse_unary(Parser *p) {
    skip_ws(p);
    if (p->pos < p->len && p->src[p->pos] == '~') {
        p->pos++;
        AstNode *sub = parse_unary(p);
        return alloc_node(p->arena, NK_NEG, 0, sub, NULL, NULL);
    }
    return parse_atom(p);
}

static AstNode *parse_atom(Parser *p) {
    skip_ws(p);
    if (p->pos >= p->len) return alloc_node(p->arena, NK_LIT, 0, NULL, NULL, NULL);
    uint8_t ch = p->src[p->pos];
    if (ch == '(') {
        p->pos++;
        AstNode *inner = parse_expr(p);
        skip_ws(p);
        if (p->pos < p->len && p->src[p->pos] == ')') p->pos++;
        return inner;
    }
    if (ch == '?') {
        p->pos++;
        skip_ws(p);
        if (p->pos < p->len && p->src[p->pos] == '(') p->pos++;
        AstNode *cond = parse_expr(p);
        skip_ws(p);
        if (p->pos < p->len && p->src[p->pos] == ',') p->pos++;
        AstNode *t_br = parse_expr(p);
        skip_ws(p);
        if (p->pos < p->len && p->src[p->pos] == ',') p->pos++;
        AstNode *f_br = parse_expr(p);
        skip_ws(p);
        if (p->pos < p->len && p->src[p->pos] == ')') p->pos++;
        return alloc_node(p->arena, NK_COND, 0, cond, t_br, f_br);
    }
    if (ch == 'v') {
        p->pos++;
        uint64_t idx = 0;
        if (p->pos < p->len) {
            idx = (uint64_t)(p->src[p->pos] - '0');
            p->pos++;
        }
        return alloc_node(p->arena, NK_VAR, idx & 7ULL, NULL, NULL, NULL);
    }
    uint64_t num = 0;
    while (p->pos < p->len) {
        uint8_t d = p->src[p->pos];
        if (d >= '0' && d <= '9') {
            num = num * 10ULL + (uint64_t)(d - '0');
            p->pos++;
        } else break;
    }
    return alloc_node(p->arena, NK_LIT, num, NULL, NULL, NULL);
}

static uint64_t eval_node(const AstNode *n, const uint64_t *env) {
    switch (n->kind) {
        case NK_LIT: return n->val;
        case NK_VAR: return env[n->val];
        case NK_NEG: return ~eval_node(n->a, env);
        case NK_ADD: return eval_node(n->a, env) + eval_node(n->b, env);
        case NK_SUB: return eval_node(n->a, env) - eval_node(n->b, env);
        case NK_MUL: return eval_node(n->a, env) * eval_node(n->b, env);
        case NK_DIV: {
            uint64_t lv = eval_node(n->a, env);
            uint64_t rv = (eval_node(n->b, env) & 127ULL) + 1ULL;
            return lv / rv;
        }
        case NK_XOR: return eval_node(n->a, env) ^ eval_node(n->b, env);
        case NK_COND: {
            uint64_t cv = eval_node(n->a, env);
            if ((cv & 1ULL) != 0ULL) return eval_node(n->b, env);
            return eval_node(n->c, env);
        }
        default: return 0;
    }
}

typedef struct {
    uint8_t *data;
    int64_t len;
    int64_t cap;
} Buf;

static void buf_push(Buf *b, uint8_t c) {
    if (b->len + 1 >= b->cap) {
        b->cap *= 2;
        b->data = realloc(b->data, (size_t)b->cap);
    }
    b->data[b->len++] = c;
}

static void buf_push_str(Buf *b, const char *s) {
    while (*s) buf_push(b, (uint8_t)*s++);
}

static void buf_push_i64(Buf *b, int64_t v) {
    char tmp[32];
    int n = snprintf(tmp, sizeof(tmp), "%lld", (long long)v);
    for (int i = 0; i < n; i++) buf_push(b, (uint8_t)tmp[i]);
}

static void gen_expr(Buf *sb, uint64_t *st, int64_t depth) {
    *st = (*st) * 6364136223846793005ULL + 1442695040888963407ULL;
    int64_t r = (int64_t)((*st) >> 32);
    if (depth <= 0) {
        if ((r & 1) == 0) {
            buf_push(sb, 'v');
            buf_push(sb, (uint8_t)('0' + ((r >> 1) & 7)));
        } else {
            buf_push_i64(sb, ((r >> 1) & 4095) + 1);
        }
        return;
    }
    int64_t kind = r & 7;
    if (kind == 0) {
        buf_push_str(sb, "?(");
        gen_expr(sb, st, depth - 1);
        buf_push(sb, ',');
        gen_expr(sb, st, depth - 1);
        buf_push(sb, ',');
        gen_expr(sb, st, depth - 1);
        buf_push(sb, ')');
    } else if (kind == 1) {
        buf_push_str(sb, "~(");
        gen_expr(sb, st, depth - 1);
        buf_push(sb, ')');
    } else {
        buf_push(sb, '(');
        gen_expr(sb, st, depth - 1);
        uint8_t op = '+';
        if (kind == 3) op = '-';
        else if (kind == 4) op = '*';
        else if (kind == 5) op = '/';
        else if (kind == 6) op = '^';
        buf_push(sb, op);
        gen_expr(sb, st, depth - 1);
        buf_push(sb, ')');
    }
}

__attribute__((noinline))
static uint64_t run_arena_eval(const uint8_t *src, int64_t len, int64_t n_exprs, int64_t reps) {
    Arena arena;
    arena.cap = 4 * 1024 * 1024;
    arena.base = malloc((size_t)arena.cap);
    arena.pos = 0;

    AstNode **roots = malloc((size_t)n_exprs * sizeof(AstNode *));
    uint64_t env[8];
    uint64_t acc = 0;

    for (int64_t rep = 0; rep < reps; rep++) {
        arena.pos = 0;
        Parser p = { src, len, 0, &arena };
        int64_t count = 0;
        while (count < n_exprs && p.pos < p.len) {
            roots[count] = parse_expr(&p);
            skip_ws(&p);
            if (p.pos < p.len && p.src[p.pos] == ';') p.pos++;
            count++;
        }
        for (int64_t pass = 0; pass < 240; pass++) {
            for (int64_t k = 0; k < 8; k++) {
                env[k] = (uint64_t)(rep * 131 + pass * 17 + k * 7 + 3);
            }
            for (int64_t i = 0; i < count; i++) {
                acc ^= (eval_node(roots[i], env) + (uint64_t)i * 2654435761ULL);
            }
        }
    }
    free(roots);
    free(arena.base);
    return acc;
}

int main(void) {
    const int64_t n_exprs = 32;
    const int64_t reps = 12;
    Buf sb = { malloc(65536), 0, 65536 };
    uint64_t seed = 0x123456789ABCDEF0ULL;
    for (int64_t i = 0; i < n_exprs; i++) {
        gen_expr(&sb, &seed, 5);
        buf_push(&sb, ';');
    }

    int64_t t0 = now_ns();
    uint64_t digest = run_arena_eval(sb.data, sb.len, n_exprs, reps);
    int64_t dt_ns = now_ns() - t0;

    int64_t chk = (int64_t)(digest & 0x7FFFFFFFFFFFFFFFULL);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    free(sb.data);
    return 0;
}
