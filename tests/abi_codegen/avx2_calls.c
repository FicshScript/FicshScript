// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#ifdef _WIN32
int _fltused = 0; /* freestanding clang-cl link, no CRT */
#endif
typedef int I __attribute__((vector_size(32)));
typedef float F __attribute__((vector_size(32)));
typedef I Sum(I,I,I,I,I,I,I,I,long long,I);
extern Sum vector_sum;
extern I vector_call(Sum *,I,I);
extern F vector_mix(F,F,F,F);
static I callback(I a,I b,I c,I d,I e,I f,I g,I h,long long tag,I i) {
#ifndef _WIN32
    // With a frame pointer, the incoming stack argument area starts 16 bytes above it.
    if ((((unsigned long)__builtin_frame_address(0)) + 16) & 31) return (I){0};
#endif
    return a+b+c+d+e+f+g+h+i+(int)tag;
}
typedef double D __attribute__((vector_size(32)));
extern D vector_double(D);
typedef float Half __attribute__((vector_size(16)));
extern Half narrow_change(D,void (*)(void));
extern D widen_roundtrip(D);
extern I vector_round(F);
extern I vector_trunc(F);
extern F vector_float(I);
extern I round_change(F,void (*)(void));
extern I gather_pressure(int *, I);
static void round_down(void) {
    __builtin_ia32_ldmxcsr(0x3f80);
}
static int rounding(void) {
    F v = {1.5f,2.5f,-1.5f,-2.5f,1.5f,2.5f,-1.5f,-2.5f};
    const int want[4][4] = {{2,2,-2,-2},{1,2,-2,-3},{2,3,-1,-2},{1,2,-1,-2}};
    I big = {16777217,-16777217,0,0,0,0,0,0};
    D src = {16777217.,-16777217.,16777219.,-16777219.};
    for (int m=0;m<4;m++) {
        __builtin_ia32_ldmxcsr(0x1f80 | (m<<13));
        D w = widen_roundtrip(src);
        if (w[0]!=(m==2?16777218.:16777216.) || w[1]!=(m==1?-16777218.:-16777216.)
            || w[2]!=((m==1||m==3)?16777218.:16777220.)
            || w[3]!=((m==2||m==3)?-16777218.:-16777220.)) return 11;
        __builtin_ia32_ldmxcsr(0x1f80 | (m<<13));
        I r = vector_round(v), t = vector_trunc(v);
        for(int j=0;j<8;j++) if(r[j]!=want[m][j%4] || t[j]!=want[3][j%4]) return 4;
        F f = vector_float(big);
        if(f[0]!=(m==2?16777218.f:16777216.f) || f[1]!=(m==1?-16777218.f:-16777216.f)) return 5;
    }
    __builtin_ia32_ldmxcsr(0x1f80);
    Half diff = narrow_change(src,round_down);
    if (diff[0]!=0 || diff[1]!=2 || diff[2]!=2 || diff[3]!=0) return 12;
    __builtin_ia32_ldmxcsr(0x1f80);
    I delta = round_change(v,round_down);
    if(delta[0]!=1 || delta[7]!=1) return 6;
    return 0;
}
static int pressure(void) {
    int buf[32];
    for(int i=0;i<32;i++) buf[i]=i;
    I idx = {0,1,2,3,4,5,6,7};
#ifdef _WIN32
    // Force live, independently initialized values in nonvolatile register halves.
    typedef int X __attribute__((vector_size(16)));
    register X low __asm__("xmm6") = {1,2,3,4};
    register X high __asm__("xmm15") = {5,6,7,8};
    __asm__ volatile("" : "+x"(low), "+x"(high));
#endif
    I r = gather_pressure(buf,idx);
#ifdef _WIN32
    __asm__ volatile("" : "+x"(low), "+x"(high));
    for(int j=0;j<4;j++) if(low[j]!=j+1 || high[j]!=j+5) return 7;
#endif
    for(int j=0;j<8;j++) if(r[j]!=120+16*j+buf[j]) return 8;
    return 0;
}
typedef int X __attribute__((vector_size(16)));
extern I vector_frame(void (*)(void *), void *, I, X, double, I, long long, int *);
#ifdef _WIN32
// AMD64 CONTEXT layout, kept freestanding for the Linux cross test.
typedef unsigned long long U;
typedef struct {
    char home[0x98];
    U rsp, rbp;
    char other[0xf8-0xa8];
    U rip;
    char fp[0x1a0-0x100];
    X xmm[16];
    char extended[0x4d0-0x2a0];
} Context;
__declspec(dllimport) void RtlCaptureContext(void *);
__declspec(dllimport) void *RtlLookupFunctionEntry(U, U *, void *);
__declspec(dllimport) void *RtlVirtualUnwind(unsigned, U, U, void *, Context *, void **, U *, void *);
typedef struct { U sp; int result; } Probe;

// Keep both frames live until the unwind finishes. Calling another function
// after vector_frame returns could overwrite its saved nonvolatile registers.
static __attribute__((noinline)) void probe_frame(void *arg) {
    Probe *probe = arg;
    Context ctx;
    U base, establisher;
    void *handler;
    RtlCaptureContext(&ctx);
    for (int depth=0;depth<2;depth++) {
        void *entry = RtlLookupFunctionEntry(ctx.rip,&base,0);
        U expected = depth ? (U)vector_frame : (U)probe_frame;
        if (!entry || entry != RtlLookupFunctionEntry(expected,&base,0)) {
            probe->result = 11;
            return;
        }
        // Require actual stack recovery, even if a sentinel happened to survive.
        if (depth) for (int i=6;i<=15;i++) ctx.xmm[i] = (X){0};
        RtlVirtualUnwind(0,base,ctx.rip,entry,&ctx,&handler,&establisher,0);
    }
    if (ctx.rsp != probe->sp) { probe->result = 12; return; }
    for (int i=6;i<=15;i++) {
        for (int j=0;j<4;j++) {
            if (ctx.xmm[i][j] != i*10+j) { probe->result = 13; return; }
        }
    }
    probe->result = 0;
}
#else
static void capture_marker(void *p) { *(int *)p = 1; }
#endif

static __attribute__((noinline)) int mixed_frame(I a, I b) {
    X y = {2,4,6,8};
    int data[128];
    for (int j=0;j<128;j++) data[j] = j;
#ifdef _WIN32
    Probe probe = {0,10};
#define SENTINEL(n) register X x##n __asm__("xmm" #n) = {10*n,10*n+1,10*n+2,10*n+3}
    SENTINEL(6); SENTINEL(7); SENTINEL(8); SENTINEL(9); SENTINEL(10);
    SENTINEL(11); SENTINEL(12); SENTINEL(13); SENTINEL(14); SENTINEL(15);
#define SENTINELS "+x"(x6), "+x"(x7), "+x"(x8), "+x"(x9), "+x"(x10), \
                  "+x"(x11), "+x"(x12), "+x"(x13), "+x"(x14), "+x"(x15)
    __asm__ volatile("movq %%rsp,%0" : "=r"(probe.sp), SENTINELS);
    I r = vector_frame(probe_frame,&probe,a,y,3.0,b,17,data);
    __asm__ volatile("" : SENTINELS);
    if (probe.result) return probe.result;
    X regs[] = {x6,x7,x8,x9,x10,x11,x12,x13,x14,x15};
    for (int i=0;i<10;i++) for (int j=0;j<4;j++)
        if (regs[i][j] != (i+6)*10+j) return 14;
#undef SENTINELS
#undef SENTINEL
#else
    int marker = 0;
    I r = vector_frame(capture_marker,&marker,a,y,3.0,b,17,data);
    if (marker != 1) return 15;
#endif
    for (int j=0;j<8;j++) if (r[j] != a[j]+8-3*b[j]+data[j]+17+16*j+960) return 16;
    return 0;
}

int main(void) {
    I a = {1,2,3,4,5,6,7,8}, b = {11,12,13,14,15,16,17,18};
    int frame = mixed_frame(a,b);
    if (frame) return frame;
    I r = vector_sum(a,b,a,b,a,b,a,b,19,a);
    for(int j=0;j<8;j++) if(r[j]!=5*a[j]+4*b[j]+19) return 1;
    r = vector_call(callback,a,b);
    for(int j=0;j<8;j++) if(r[j]!=5*a[j]+5*b[j]+18) return 2;
    F x = {1,2,3,4,5,6,7,8}, y = {21,22,23,24,25,26,27,28};
    F t = vector_mix(x,y,x,y);
    for(int j=0;j<8;j++) if(t[j]!=40) return 3;
    D d = {1,2,3,4};
    D u = vector_double(d);
    for(int j=0;j<4;j++) if(u[j]!=d[j]*d[j]+d[j]) return 9;
    unsigned saved = __builtin_ia32_stmxcsr();
    int rc = rounding();
    __builtin_ia32_ldmxcsr(saved);
    return rc ? rc : pressure();
}
