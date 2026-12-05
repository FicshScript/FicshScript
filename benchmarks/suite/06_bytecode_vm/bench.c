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

enum {
    OP_HALT = 0, OP_PUSH, OP_POP, OP_DUP, OP_SWAP,
    OP_ADD, OP_SUB, OP_MUL, OP_DIV, OP_MOD,
    OP_AND, OP_OR, OP_XOR, OP_LT, OP_EQ,
    OP_JMP, OP_JZ, OP_LOAD, OP_STORE
};

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

__attribute__((noinline))
static int64_t run_vm(const int64_t *code) {
    int64_t stack[64];
    int64_t locals[16];
    int64_t sp = 0;
    int64_t ip = 0;

    for (;;) {
        int64_t op = code[ip++];
        switch (op) {
            case OP_HALT:  return stack[sp - 1];
            case OP_PUSH:  stack[sp++] = code[ip++]; break;
            case OP_POP:   sp--; break;
            case OP_DUP:   stack[sp] = stack[sp - 1]; sp++; break;
            case OP_SWAP: {
                int64_t t = stack[sp - 1];
                stack[sp - 1] = stack[sp - 2];
                stack[sp - 2] = t;
                break;
            }
            case OP_ADD:   sp--; stack[sp - 1] = (int64_t)((uint64_t)stack[sp - 1] + (uint64_t)stack[sp]); break;
            case OP_SUB:   sp--; stack[sp - 1] = (int64_t)((uint64_t)stack[sp - 1] - (uint64_t)stack[sp]); break;
            case OP_MUL:   sp--; stack[sp - 1] = (int64_t)((uint64_t)stack[sp - 1] * (uint64_t)stack[sp]); break;
            case OP_DIV:   sp--; stack[sp - 1] = stack[sp - 1] / stack[sp]; break;
            case OP_MOD:   sp--; stack[sp - 1] = stack[sp - 1] % stack[sp]; break;
            case OP_AND:   sp--; stack[sp - 1] = stack[sp - 1] & stack[sp]; break;
            case OP_OR:    sp--; stack[sp - 1] = stack[sp - 1] | stack[sp]; break;
            case OP_XOR:   sp--; stack[sp - 1] = stack[sp - 1] ^ stack[sp]; break;
            case OP_LT:    sp--; stack[sp - 1] = (stack[sp - 1] < stack[sp]) ? 1 : 0; break;
            case OP_EQ:    sp--; stack[sp - 1] = (stack[sp - 1] == stack[sp]) ? 1 : 0; break;
            case OP_JMP:   ip = code[ip]; break;
            case OP_JZ: {
                int64_t target = code[ip++];
                sp--;
                if (stack[sp] == 0) ip = target;
                break;
            }
            case OP_LOAD: {
                int64_t slot = code[ip++];
                stack[sp++] = locals[slot];
                break;
            }
            case OP_STORE: {
                int64_t slot = code[ip++];
                locals[slot] = stack[--sp];
                break;
            }
            default: return -1;
        }
    }
}

static void build_program(int64_t *c) {
    c[0] = OP_PUSH;  c[1] = 1;
    c[2] = OP_STORE; c[3] = 0;
    c[4] = OP_PUSH;  c[5] = 305419896;
    c[6] = OP_STORE; c[7] = 1;
    c[8] = OP_PUSH;  c[9] = 7;
    c[10] = OP_STORE; c[11] = 2;

    c[12] = OP_LOAD; c[13] = 0;
    c[14] = OP_PUSH; c[15] = 3000000;
    c[16] = OP_LT;
    c[17] = OP_JZ;   c[18] = 72;

    c[19] = OP_LOAD; c[20] = 2;
    c[21] = OP_PUSH; c[22] = 1664525;
    c[23] = OP_MUL;
    c[24] = OP_PUSH; c[25] = 1013904223;
    c[26] = OP_ADD;
    c[27] = OP_PUSH; c[28] = 2147483647;
    c[29] = OP_AND;
    c[30] = OP_DUP;
    c[31] = OP_STORE; c[32] = 2;
    c[33] = OP_PUSH; c[34] = 97;
    c[35] = OP_MOD;
    c[36] = OP_LOAD; c[37] = 0;
    c[38] = OP_PUSH; c[39] = 7;
    c[40] = OP_OR;
    c[41] = OP_XOR;
    c[42] = OP_LOAD; c[43] = 1;
    c[44] = OP_SWAP;
    c[45] = OP_SUB;
    c[46] = OP_DUP;
    c[47] = OP_PUSH; c[48] = 3;
    c[49] = OP_AND;
    c[50] = OP_PUSH; c[51] = 0;
    c[52] = OP_EQ;
    c[53] = OP_JZ;   c[54] = 61;
    c[55] = OP_LOAD; c[56] = 2;
    c[57] = OP_PUSH; c[58] = 17;
    c[59] = OP_DIV;
    c[60] = OP_ADD;

    c[61] = OP_STORE; c[62] = 1;
    c[63] = OP_LOAD;  c[64] = 0;
    c[65] = OP_PUSH;  c[66] = 1;
    c[67] = OP_ADD;
    c[68] = OP_STORE; c[69] = 0;
    c[70] = OP_JMP;   c[71] = 12;

    c[72] = OP_LOAD; c[73] = 1;
    c[74] = OP_HALT;
}

int main(void) {
    int64_t *code = malloc(128 * sizeof(int64_t));
    build_program(code);
    int64_t t0 = now_ns();
    int64_t chk = run_vm(code);
    int64_t dt_ns = now_ns() - t0;
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    free(code);
    return 0;
}
