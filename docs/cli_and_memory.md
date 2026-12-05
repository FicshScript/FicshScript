# Compiler CLI, Memory Verification, and Optimization

This guide covers common `ficshc` build invocations, annotating custom allocators for the static memory auditor, debugging with `--memory=strict` and `--memory=provenance`, choosing optimization and CPU flags, and inspecting generated IR and machine code.

## 1. Common Build Recipes

| Goal | Command |
|---|---|
| Default build (`-O2 --cpu=baseline --memory=fast`) | `./build/ficshc app.fsc -o app` |
| Unoptimized debug build | `./build/ficshc -O0 app.fsc -o app` |
| Catch heap UAF and buffer overflows | `./build/ficshc -O2 --memory=strict app.fsc -o app` |
| Catch pointer-arithmetic object escapes | `./build/ficshc -O2 --memory=provenance app.fsc -o app` |
| Catch multithreaded data races (TSan) | `./build/ficshc -O2 --memory=tsan app.fsc -o app` |
| Full spatial, provenance, uninit, and race checks | `./build/ficshc -O2 --memory=full app.fsc -o app` |
| Host-native performance with default safety | `./build/ficshc -O3 --cpu=native --memory=fast app.fsc -o app` |
| Bare-metal build with runtime checks disabled | `./build/ficshc -O3 --cpu=native --memory=off app.fsc -o app` |
| Single-threaded binary (no allocator/verifier locks) | `./build/ficshc -O2 --single-threaded app.fsc -o app` |
| Smallest stripped binary | `./build/ficshc -Oz app.fsc -o app` |
| Cross-compile Windows `.exe` | `./build/ficshc --target=x86_64-windows -O2 app.fsc -o app.exe` |
| Cross-compile Apple Silicon macOS executable | `./build/ficshc --target=aarch64-macos --cpu=apple-m1 -O2 app.fsc -o app_mac` |
| Cross-compile Linux ARM64 executable | `./build/ficshc --target=aarch64-linux -O2 app.fsc -o app_arm64` |
| Cross-compile Linux/Android `.so` shared library | `./build/ficshc --target=aarch64-android --shared --soname libapp.so -O2 lib.fsc -o libapp.so` |
| Cross-compile macOS `.dylib` shared library | `./build/ficshc --target=aarch64-macos --shared --install-name @rpath/libapp.dylib -O2 lib.fsc -o libapp.dylib` |
| Inspect optimizer counts and pass timings | `./build/ficshc -O2 --opt-report --time-passes app.fsc -o app` |
| Check syntax, types, and memory audit (no codegen) | `./build/ficshc --check app.fsc` |
| Machine-readable JSON diagnostics (for editors/CI) | `./build/ficshc --check --diagnostics=json app.fsc` |

## 2. Static Memory Auditor (`@alloc`, `@free`, `@consume`, `@realloc`)

Every compile runs an intra-procedural CFG allocation-flow pass (`compiler/mem_audit.fsc`, typically under 2% of `-O2` compile time). It tracks allocation lifetimes across branches, local pointer aliases, and `if p == null` guards.

### Errors vs Warnings

Compile errors (definite bugs on all paths):
- Unconditional leak: allocated pointer is neither freed, consumed, stored to memory, nor returned.
- Definite double-free: freeing an already-freed pointer.
- Definite use-after-free: dereferencing or indexing a freed pointer.
- Stack address escape: returning `&local` from a function.

Warnings (branch-ambiguous paths, such as freeing only inside one arm of an `if`):
- Printed to stderr without failing compilation.
- Promote warnings to errors in CI with `--mem-warnings-as-errors`.
- Bypass the static auditor with `--no-mem-audit`.

### Annotating Custom Allocators and Wrappers

`std.mem` (`heap_alloc`, `heap_free`, `heap_realloc`) and `extern` C `malloc`, `calloc`, `free`, and `realloc` are recognized automatically. For custom functions, place contracts directly inline on parameters and return types:

- `-> @alloc *u8` (or `-> @alloc("dom", sz) *u8`), `@free p: *u8` (or `@free("dom") p: *u8`), `-> @realloc("dom", ptr, new_size) *u8`: put these on low-level allocator primitives (for example, wrappers around `os_mmap`/`os_munmap` or third-party C FFI allocators). Both the static auditor and the runtime verifier hook calls to these functions.
- `@consume p: *u8`: put this on higher-level wrappers that take ownership of an already-tracked pointer (for example, storing it in a container or calling `heap_free` inside). This satisfies the static auditor at the call site without adding a second runtime free hook.

```ficsh
import std.os
import std.mem

fn page_alloc(bytes: i64) -> @alloc("page", bytes) *u8 {
    return os_mmap(bytes)
}

fn page_free(@free("page") p: *u8, bytes: i64) {
    os_munmap(p, bytes)
}

fn release_buffer(@consume p: *u8) {
    heap_free(p)
}

fn main() -> i64 {
    let pg = page_alloc(4096)
    if pg != null {
        page_free(pg, 4096)
    }
    let buf = heap_alloc(64)
    if buf != null {
        release_buffer(buf)
    }
    return 0
}
```

Unannotated calls like `inspect(p)` are treated as non-consuming reads.

### Helpers That Can Fail

A function that allocates into a caller's struct field or `out: **T` parameter and reports success through its return value needs no annotation. The auditor works out which results mean success (`true`, non-null, or an error code of `0`), so the caller only has to free on that path:

```ficsh
var img: Img
if !img_load(path, &img) { return 1 }   // nothing to free here
defer img_free(&img)
```

The same applies to threads: after `if !thread_valid(t)`, the thread never started, so freeing its context there is fine.

### Lock and Unlock Wrappers

A function that locks or unlocks on behalf of its caller must say so inline on the lock parameter, because the auditor otherwise reports it as a forgotten unlock (or an unlock of something not held):

```ficsh
fn audio_lock(@acquire("mutex") a: *Audio) { mutex_lock(&a.mtx) }

fn audio_unlock(@release("mutex") a: *Audio) { mutex_unlock(&a.mtx) }
```

The lock kind is `"mutex"`, `"spinlock"`, `"rwlock_rd"`, or `"rwlock_wr"` (plus `@try_acquire("...")` for try-locks). Callers are then checked for a missing unlock as usual.

### Functions Looked Up at Run Time

`--memory=strict` checks that an indirect call reaches a FicshScript function with the right signature. Functions from `dlsym`, `GetProcAddress`, or `glXGetProcAddress` are not FicshScript functions, so give them the type `extern fn(...)`. Calls through it are still null-checked:

```ficsh
let gl_clear = glXGetProcAddress("glClear") as extern fn(u32)
```

## 3. Runtime Memory Verification (`--memory=*`)

Runtime checks apply across all optimization levels (`-O0` through `-O3`, `-Os`, `-Oz`). When a trap fires, the runtime writes a diagnostic to stderr and exits with code `134`. Under `--memory=fast`, leaked heap allocations reported at process exit also change a `0` exit code to `134`.

| Mode | Checks Performed | Typical Overhead | When to Use |
|---|---|---|---|
| `--memory=fast` (default) | Slice and fixed-array bounds traps, null-pointer dereference traps, 64-shard O(1) double/invalid-free traps, and exit leak summary. Redundant checks are statically elided or loop-hoisted (with 0-trip guards). | ~0-2% on compute; ~6% geomean across 24 workloads | Default for development and releases |
| `--memory=strict` | Everything in `fast`, plus heap/stack spatial bounds, uninitialized heap read detection, `0xDD` poisoning, FIFO and `PROT_NONE` quarantine UAF traps, indirect-call CFI, and allocation size overflow checks. Uses proof-carrying IR elision, loop range-check hoisting, BiBOP/seqlock metadata, and an L1 pointer cache. | ~0-2% on hoisted compute (`bench_simd`, `bench_matmul`, `bench_hash`); ~10% on `bench_mem_modes` | Daily development with full spatial/temporal/uninit checks, test suites, fuzzing |
| `--memory=provenance` | Everything in `strict`, plus `ProvCheck` spatial and temporal provenance checks on pointer arithmetic, catching cross-object escapes like `a + (b - a)`. | ~0-2% on SIMD/hash; ~9% on `bench_mem_modes` | Auditing raw pointer arithmetic and FFI boundaries |
| `--memory=tsan` | Everything in `fast`, plus dynamic vector-clock data-race detection across OS threads and lock protocol verification. | Workload-dependent (high on shared-memory loops) | Hunting concurrent data races |
| `--memory=full` | Combines `provenance` and `tsan` (full spatial, temporal, provenance, uninit, and race checks). | Highest (diagnostic tier) | Deep CI verification and bug hunting |
| `--memory=off` | No runtime checks, hooks, or verifier tables emitted. | 0% | Explicit opt-out after verification |

Additional static-auditor flags:
- `--mem-warnings-as-errors`: promote static memory warnings to compile errors.
- `--mem-strict-static`: promote statically unprovable memory/race hazards to compile errors.
- `--no-proof-elision`: keep runtime checks even where the static auditor proved safety (defense-in-depth testing).
- `--no-mem-warnings`: suppress non-fatal static memory warnings.
- `-Wno-mem-<cat>`: suppress a specific warning category (`leak`, `uaf`, `double-free`, `escape`, `null`, `oob`, `concurrent`, `race`, `uninit`, `alloc-overflow`, `interior-free`, `ptr-int-cast`, `indirect-call`, `alloc-mismatch`, `ffi`, `resource`, `lock`, or `all`).
- `-Wmem-unchecked-alloc`: warn when dereferencing an `@alloc`/`@realloc` pointer without a null check.
- `--no-mem-audit`: bypass the compile-time static auditor.

Debugging workflow when a pointer-heavy program misbehaves:

```bash
# Catch heap UAF and heap buffer overflows
./build/ficshc -O2 --memory=strict my_app.fsc -o my_app_strict
./my_app_strict

# Catch cross-object pointer-arithmetic escapes
./build/ficshc -O2 --memory=provenance my_app.fsc -o my_app_prov
./my_app_prov
```

Trap messages name the specific failure (`slice index out of bounds`, `null pointer dereference`, `double-free detected`, `invalid free`, `strict use-after-free detected`, `heap buffer overflow`, `stack buffer overflow`, or `provenance out-of-bounds pointer escape`) and the source line of the faulting statement. `stack buffer overflow` comes from strict mode's registry of local arrays whose address reaches a call or pointer arithmetic: each such array is registered on function entry and removed by address on return.

## 4. Optimization Levels, CPU Profiles, and Flags

### Optimization Levels

- `-O0`: No IR optimization passes, no register allocation. Fastest compiles and direct stack-slot layout for `gdb`.
- `-O1`: `mem2reg`, constant folding, copy propagation, DCE, CSE, local check elimination, linear-scan register allocation.
- `-O2` (default): Adds cost-aware inlining, SIB folding, branchless if-conversion (`Select`), loop inversion, guarded LICM and invariant check hoisting, exact 64-bit constant division lowering, auto-vectorization (SSE2, AVX2, or NEON with runtime alias guards), bounded 2x loop unrolling, loop-weighted RA with coalescing, loop alignment, and cold out-of-line trap stubs.
- `-O3`: Wider inlining budget and bounded 4x loop unrolling.
- `-Os`: Keeps `-O1` plus LICM, small-callee inlining, and SIB folding; skips unrolling, auto-vectorization, and loop padding.
- `-Oz`: Minimal size-preserving passes (`@inline(always)` only), 1-byte function packing, and stripped symbol tables (Android retains section headers for Bionic).

### CPU Profiles (`--cpu=*`)

- `--cpu=baseline` (default): x86-64 SSE/SSE2/SSE3 (2008+ CPUs) or strict ARMv8.0-A + NEON (LL/SC atomics, Cortex-A53 errata safe, `x18` reserved).
- `--cpu=x86-64-v2`: adds SSSE3, SSE4.1 (`pmulld`), SSE4.2, POPCNT, CMPXCHG16B, LAHF/SAHF.
- `--cpu=x86-64-v3`: adds AVX, AVX2 (`f32x8`, `i32x8`), FMA3, BMI1/2, LZCNT, MOVBE, F16C.
- `--cpu=lse` (alias `armv8.1-a`): adds ARMv8.1-A LSE atomic instructions on AArch64.
- `--cpu=apple-m1`: enables ARMv8.1-A LSE and uses `isb` for `@pause()`.
- `--cpu=native`: detects host CPU features at compile time.

Other codegen flags:
- `--fast-math`: opts in to relaxed floating-point rewrites such as FMA contraction (strict IEEE-754 is the default).
- `--single-threaded`: sets `when threading == "single"` and compiles out allocator and runtime-verifier locks. Do not spawn threads or call `mem_enable_mt()` in binaries built with this flag.
- `--shared`, `--soname <name>`, `--install-name <path>`, `--sign-id <id>`: emit `.so` / `.dylib` libraries exporting `@export` functions and customize ELF SONAME, Mach-O install name, or Mach-O ad-hoc signature identifier.

## 5. Compiler Introspection and Binary Inspection

### Optimization Reports and Pass Timings

```bash
./build/ficshc -O2 --opt-report --time-passes my_app.fsc -o my_app
```

`--opt-report` prints pre/post-optimization IR instruction counts, `mem2reg` promotions, inlined calls, LICM hoists, auto-vectorized and unrolled loops, eliminated/hoisted `NullTrap` and `BoundsTrap` checks, combined `MemCheck`s, register assignments/spills, and `.text` size.

### IR and Machine-Code Dumps

- `--dump-ir` (same as `--dump-ir=post`), `--dump-ir=pre`, `--dump-ir=all`: prints SSA-style IR to stderr.
- `--dump-asm`: prints per-function emitted machine-code sizes and hex bytes to stderr.

### Check-Only Mode and JSON Diagnostics

- `--check`: runs lexing, declarations, IR lowering, and the static memory auditor, then exits before code generation without writing an output binary or requiring `main()`.
- `--diagnostics=json`: emits one JSON diagnostic object per line to stdout (`severity`, `code`, `file`, `line`, `col`, `endLine`, `endCol`, plus optional `near`, `relatedLine`, and `relatedFile`), keeping exit code `0` for success or warnings only and `1` for errors.

### Standard System Tools

Linux ELF64 outputs (except `-Oz`) include `.symtab` and `.strtab`; PE32+ outputs include COFF symbols; Mach-O outputs include ad-hoc SHA-256 signatures and export tries:

```bash
# Linux ELF64
objdump -t my_app | grep main
objdump -d my_app | awk '/<main>:/,/^$/'
readelf -dW libmy.so
gdb ./my_app

# AArch64 / macOS cross-checks
llvm-objdump -d app_arm64
codesign --verify --strict --verbose=2 app_mac
```
