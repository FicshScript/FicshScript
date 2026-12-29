# Compiler CLI, Memory Verification, and Optimization

This guide covers common `ficshc` build invocations, the static memory auditor and inline contracts, runtime verification modes (`--memory=*`) and composable sanitizers (`--sanitize=*`), exact verification guarantees vs. non-guarantees, optimization and CPU flags, and compiler introspection tools (`--opt-report`, `--mem-report`, IR/asm dumps).

## 1. Common Build Recipes

| Goal | Command |
|---|---|
| Default build (`-O2 --cpu=baseline --memory=fast`) | `./build/ficshc app.fsc -o app` |
| Bundle Vulkan, native AMD and native NVIDIA kernels | `./build/ficshc --gpu=vulkan:1.4,amd:gfx1101,nvidia:sm_89 app.fsc -o app` |
| Inspect device code without a GPU | `./build/ficshc --gpu=nvidia:sm_89 --gpu-emit-only --gpu-emit-dir=art --debug-gpu=asm,report app.fsc` |
| Check kernels more strictly, keeping fast host checks | `./build/ficshc --memory=fast --gpu-trap=strict app.fsc -o app` |
| Unoptimized debug build | `./build/ficshc -O0 -g app.fsc -o app` |
| Spatial bounds & live-slot checks without debug sanitizers | `./build/ficshc -O2 --memory=verified app.fsc -o app` |
| Catch heap/stack overflows, UAF (quarantine), uninit reads, CFI | `./build/ficshc -O2 --memory=strict app.fsc -o app` |
| Catch pointer-arithmetic object escapes | `./build/ficshc -O2 --memory=provenance app.fsc -o app` |
| Catch multithreaded data races (TSan) | `./build/ficshc -O2 --memory=tsan app.fsc -o app` |
| All runtime checks (bounds, quarantine, uninit, provenance, CFI, TSan) | `./build/ficshc -O2 --memory=full app.fsc -o app` |
| Mix a preset with orthogonal sanitizers | `./build/ficshc -O2 --memory=verified --sanitize=cfi,tsan app.fsc -o app` |
| Host-native performance with default verification (`--memory=fast`) | `./build/ficshc -O3 --cpu=native --memory=fast app.fsc -o app` |
| Bare-metal build with runtime checks disabled | `./build/ficshc -O3 --cpu=native --memory=off app.fsc -o app` |
| Single-threaded binary (no allocator/verifier locks) | `./build/ficshc -O2 --single-threaded app.fsc -o app` |
| Smallest stripped binary | `./build/ficshc -Oz app.fsc -o app` |
| Cross-compile Windows `.exe` | `./build/ficshc --target=x86_64-windows -O2 app.fsc -o app.exe` |
| Windows x86-64 COFF object (no `main` needed) | `./build/ficshc --target=x86_64-windows --emit=obj -O2 lib.fsc -o lib.obj` |
| Cross-compile Apple Silicon macOS executable | `./build/ficshc --target=aarch64-macos --cpu=apple-m1 -O2 app.fsc -o app_mac` |
| Cross-compile Linux ARM64 executable | `./build/ficshc --target=aarch64-linux -O2 app.fsc -o app_arm64` |
| Cross-compile Linux/Android `.so` shared library | `./build/ficshc --target=aarch64-android --shared --soname libapp.so -O2 lib.fsc -o libapp.so` |
| Cross-compile macOS `.dylib` shared library | `./build/ficshc --target=aarch64-macos --shared --install-name @rpath/libapp.dylib -O2 lib.fsc -o libapp.dylib` |
| Inspect optimizer counts and pass timings | `./build/ficshc -O2 --opt-report --time-passes app.fsc -o app` |
| Inspect static proof elisions and surviving runtime checks | `./build/ficshc -O2 --memory=verified --mem-report=missed app.fsc -o app` |
| Check syntax, types, and memory audit (no codegen) | `./build/ficshc --check app.fsc` |
| Machine-readable JSON diagnostics (for editors/CI) | `./build/ficshc --check --diagnostics=json app.fsc` |

## 2. Static Memory Auditor (`@alloc`, `@free`, `@consume`, `@realloc`)

Every compile runs a CFG and interprocedural memory-auditing pass (`compiler/audit/`). It takes about a quarter of `-O2` compile time (measured: ~0.42 s of ~1.5 s when `ficshc` 26.3.4.1 builds itself with all GPU backends; ~0.21 s of ~0.8 s in pre-GPU 26.3.0.0; ~3 ms of an 11-19 ms single-file benchmark; and ~10 ms of ~26 ms for programs importing `std.sync`), and about two thirds of `--check`. Its per-function cost is bounded (see [Per-Function Audit Budget](#per-function-audit-budget)). It tracks allocation lifetimes, local pointer aliases, `if p == null` path refinements, inferred interprocedural summaries (returned allocation sizes, path-sensitive and return-conditional free/realloc wrappers), linear resource handles (`fd`/`socket`), lock typestate (`Mutex`/`SpinLock`/`RWLock`), concurrency/CFG-lockset race hazards, and sparse Pentagon integer/index range proofs. In addition to reporting compile-time diagnostics, it stamps proof-carrying IR certificates (`PRF_*`) so downstream passes can elide provably redundant runtime checks.

### Errors vs Warnings

Compile errors (definite bugs on all paths):
- Unconditional leak: allocated pointer or linear resource (`fd`, `socket`, `gpu_device`, `gpu_buffer`) is neither freed/released, consumed, stored to memory, nor returned.
- Definite double-free, interior-pointer free, allocator domain mismatch, or freeing a stack/global address.
- Definite use-after-free: dereferencing, indexing, or passing a freed pointer (or using a released resource).
- Definite use of a stale slice or pointer: a slice or pointer into a container's buffer is used after a call that frees or replaces that buffer on every path.
- Stack address escape: returning `&local` (or an aggregate containing `&local`) or storing `&local` into a global.
- Definite null dereference, compile-time constant out-of-bounds array/slice index, negative/overflowing constant allocation size, and definite lock protocol errors (e.g., forgetting to unlock or unlocking an unheld lock).

Warnings (branch-ambiguous or uncertain paths, such as freeing only inside one arm of an `if`):
- Printed to stderr without failing compilation.
- Promote warnings to errors in CI with `--mem-warnings-as-errors`.
- Reject statically unprovable memory/race hazards with `--mem-strict-static`.
- Suppress per-function diagnostics with `@allow(mem_...)` or per-build with `-Wno-mem-<cat>` / `--no-mem-warnings`.
- Bypass the static auditor with `--no-mem-audit`.

### Stale slices and pointers

A slice of a `Vec` or a copy of its `data` field keeps pointing to the old buffer when a call frees or grows the container. The audit summarizes, for every function, which buffers behind its parameters it frees or replaces and whether its result is a view of one of them:

```fsc
let s = vec_slice(&v)
vec_push(&v, 8)          // may move the buffer
let x = s[0]             // warning: potential use of a stale slice or pointer
vec_free(&v)
let y = s[0]             // error: definite use of a stale slice or pointer
```

The diagnostics belong to the `uaf` category (`@allow(mem_uaf)`, `-Wno-mem-uaf`). Taking the slice again after the call clears them. The audit gives no diagnostic when it loses track of the buffer: for views stored in globals, passed to another thread or used by a callee behind a function pointer, and for containers that a helper swaps or that are replaced on only one branch. `--memory=strict` detects those uses at run time.

### Allocation-size arithmetic

The audit can use both bounds of a signed `i64` argument when a private helper computes a size using up to eight additions, subtractions or multiplications by literals. The audit works back from the allocator limit and requires every intermediate result to fit. It also checks a single binary operation on two literal arguments. For example, the following guard proves that the argument of `heap_alloc` is between zero and the heap limit.

```fsc
import std.mem
fn bytes(n: i64) -> i64 { return n * 24 }
fn reserve(n: i64) -> *u8 {
    if n < 0 || n > HEAP_MAX_ALLOC / 24 { return null }
    return heap_alloc(bytes(n))
}
```

The proof applies only at this allocation. The allocator can still fail. Check its result before accessing the buffer. Taking the address of the count, changing it after the guard, or introducing an indirect call can leave the size unproven. An unproven size can produce `mem_alloc_overflow` under `--mem-strict-static`. A definite arithmetic overflow is an error in the default audit too.

For small counted loops the audit also recognizes constant updates to private local records made entirely of signed `i64` fields. The accumulator and counter must be distinct, with one update each. Passing the record by address, taking a field alias, or changing its layout can make the result unknown.

Checked runtime tiers also protect a loop accumulator used directly to compute an allocation size in supported single-exit counted loops. The trap applies to the update itself, including an intermediate overflow that would otherwise wrap back to a small final value. Extra control flow, aliasing or another use of the accumulator can prevent recognition. Ordinary wrapping arithmetic outside the recognized size computation keeps its usual behavior. `--memory=off` requests no runtime instrumentation.

For a simple counted loop with a constant initial value and an invariant signed `i64` step parameter, the compiler can replace repeated additions with checked arithmetic for the final value. This requires that no intermediate value or final loop index is observable. An overflow still traps at the update line. A later adjustment, such as a footer, is checked separately. A checked calculation still costs runtime work.

For custom `@alloc` and `@free` pairs, a local lifetime alone cannot justify removing the allocator's size check. In checked builds the size must satisfy `0 <= size <= 2^48`, even if the allocation fails. This check runs after the call. A custom allocator must validate its own inputs before using them.

### When a pointer parameter is known to be non-null

In a standalone executable the compiler can follow a private helper's struct pointer back through direct callers to addresses of local structs. Every incoming argument must qualify. Passing the unchanged parameter through a recursive call is allowed if an independent caller establishes the starting value. Taking the parameter's address, assigning to it, exporting the helper or leaving a caller unresolved prevents this inference.

The resulting `PRF_NONNULL` applies to a direct access or fixed field address inside the struct. For `cursor.bytes[i]`, it can justify accessing the `bytes` field through `cursor`. The loaded buffer pointer and the index need their own evidence. Lifetime, initialization and synchronization are separate properties.

A second check can prove a loaded pointer field when all direct callers initialize that field with a local address before any branches and keep it unchanged. Small helpers may write other integer fields. A possible overlapping write, an indirect call or an unsupported alias prevents that proof. An independent bounds check can recognize a unit-step loop over a guarded slice window, such as `1..s.len - 1` with accesses to `i - 1`, `i` and `i + 1`. The guard must use the same slice.

For a private helper with one or two nested unit-step loops, the auditor can track how a slice index changes with a loop counter. For example, the width of `s[r * w .. (r + 1) * w]` is `w` when both expressions fit in signed 64-bit arithmetic. If the auditor can establish the input length and dimensions across all direct callers, it can check both endpoints and neighboring indices in the row. A conflicting caller, an escaping slice descriptor or unsupported control flow can prevent the proof. A bounds proof covers the slice length only. The backing pointer still requires separate null and lifetime checks.

### Diagnostics across calls

For short private helpers the auditor can follow a known argument through a branch to a null dereference, a null return, a field reset or publication of a stack address to a global. It checks immediate uses in the caller. A literal null passed to a helper that unconditionally dereferences it can produce `mem_null` even inside an unused function.

The auditor summarizes what each function allocates into and frees from the objects its pointer parameters point to, up to four fields per function, and applies that at every call:

- Every allocation is followed separately, so releasing `b.p` but not `b.q` after `init(&b)` is a leak.
- If the function decides by comparing an integer or `bool` parameter with constants, a call that passes a known value gets the matching effect: after `release(&b, false)` the memory is still there. When the argument is unknown, or the function decides by a field or a global, the auditor warns instead of reporting an error.
- A result that reports success or failure (`bool`, a null pointer, a [`@status`](spec.md#status-and-errdefer) code or an [error result](spec.md#error-results-and-try)) decides on each branch whether the caller owns the memory.

An explicit `@consume` transfers responsibility. The auditor reports a later use through an alias when it can also establish that every normal return frees the same allocation. A conditional free or an unresolved callback does not establish that fact.

A small private constructor can return a record containing a fresh heap allocation. The auditor can report `mem_leak` if a successful allocation reaches a caller return without release or transfer. The diagnostic follows known branch conditions, including a literal status flag stored in the record. Unknown conditions, calls or copies stop the query. This diagnostic cannot remove a runtime check.

For short private helpers, the auditor can report `mem_oob` when a known index reaches an access beyond the actual buffer at a particular call. It can follow a local cursor field, or a slice with a known length, through a guard. It can also report `mem_null` on immediate use after a definite field reset and `mem_double_free` when the same live allocation is passed to two parameters that the helper unconditionally frees. An ambiguous branch or an unsupported effect stops these diagnostic queries.

In simple counted loops, the compiler can prove a slice element address non-null when every known caller supplies adequate storage at a non-null base and the full access fits. Length alone is insufficient. Lifetime and initialization are checked separately.

For a fresh byte buffer filled by a simple constant-stride loop, the auditor can check whether a particular constant index was written. A proven write establishes initialization for that read only. A skipped byte or an unwritten byte in the new tail of a grown allocation can produce `mem_uninit`. A short private helper can also establish which fields it wrote when a literal boolean selects its path.

### Per-Function Audit Budget

The flow audit keeps one dataflow state row per basic block for every tracked value (allocations, pointer slots, and integer ranges that live across blocks), so its memory and work grow with blocks x tracked values. Before auditing a function it estimates that state; when the estimate exceeds 128 MiB (`MA_AUDIT_STATE_BUDGET` in `compiler/core/config.fsc`), or the fixed point needs more than 2^26 state-cell updates (`MA_AUDIT_WORK_BUDGET`), the flow audit of that function is skipped. The decision depends only on the program's structure, never on timing or the host, so builds stay reproducible. Hand-written code is far below the budget (the largest function in `ficshc` needs ~28 MiB); it is hit by very large generated functions, such as one function with several hundred allocate/check/free groups.

A skipped function is not verified statically, but it is not trusted either:
- It gets no `PRF_*` proofs and no static memory diagnostics (not even definite errors); every runtime check of the selected `--memory=` tier stays in place.
- The compiler prints one informational note per function, for example `ficshc mem-audit note [fn big:5] [mem_audit_budget]: function too large for the static memory audit: ...`. It is a note, not a warning: `--mem-warnings-as-errors` still succeeds. `--no-mem-warnings`, `-Wno-mem-all`, and `@allow(mem_warn)` hide it. With `--diagnostics=json` it is a `"severity":"note"` object with code `mem_audit_budget`.
- `--mem-strict-static` reports it as an error instead, because that mode rejects code the auditor cannot check. Split the function to fix it.
- `--mem-report` lists the skipped functions under `static audit skipped` (JSON kind `audit_budget`).
- Whole-program proofs that need every function audited without warnings (closed-ownership, paired-unique, and closed-type spatial/init proofs) are turned off for a program that contains a skipped function.

A function with more than 255 allocation sites (allocation ids; `MA_AIDSET_MAX_IDS` in `compiler/audit/state.fsc`) is skipped the same way, however small its state would be. The audit tracks which allocations a pointer may refer to in a fixed 256-bit set, so it cannot represent a 256th allocation; keeping it audited would let it forget that allocation and delete the use-after-free check on it. The note reads `function has too many allocation sites for the static memory audit: 302 allocation ids, at most 255 per function can be tracked` (same `mem_audit_budget` code, `--mem-strict-static` error, `--mem-report` listing and JSON note), and `--audit-stats` counts these functions on its `allocation-id-cap fns` line (they are also included in `over-budget functions`). Functions with up to 255 allocation ids are audited exactly as before. Splitting the function, or moving allocations into helper functions, brings it back under the limit.

A function whose fixed point is not reached is skipped the same way. The audit sweeps a function's blocks until nothing changes, at most `min(4 * blocks + 32, 256)` times; a fact that travels around a loop nest needs about one sweep per nesting level, so a nest roughly 250 loops deep stops early. The stopped state is not a fixed point, so proofs read from it could be wrong, and the function gets no proofs and keeps every runtime check. The note reads `function too deeply nested for the static memory audit: 901 blocks x 48 tracked values did not reach a fixed point within 256 sweeps` (same `mem_audit_budget` code, `--mem-strict-static` error and `--mem-report` listing), and `--audit-stats` counts these functions on its `non-converged fns` line (they are also included in `over-budget functions`). No function in the compiler, the standard library or the test corpus comes near the cap.

`--audit-stats` prints deterministic audit work counters (IR instructions scanned, block visits, CFG edge merges, state cells loaded and merged, per-block state bytes, and the most expensive function). They depend only on the input, so CI can gate on them instead of wall time (see `tests/test_audit_scaling.sh`).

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

`--memory=strict` checks that an indirect call reaches a FicshScript function with the right signature. Functions from `dlsym`, `GetProcAddress`, or `glXGetProcAddress` are not FicshScript functions, so give them the type `extern fn(...)`. Calls through it are still null-checked and, in `--memory=verified`, `strict`, `provenance`, and `full`, receive the same post-call foreign-buffer redzone check and buffer initialization marking as direct `extern` calls. If a foreign pointer is called through `fn(...)` instead, the CFI trap appends `(use 'extern fn(...)' for foreign/dlsym pointers)`:

```ficsh
let gl_clear = glXGetProcAddress("glClear") as extern fn(u32)
```

## 3. Runtime Memory Verification (`--memory=*` and `--sanitize=*`)

Runtime checks apply across all optimization levels (`-O0` through `-O3`, `-Os`, `-Oz`) and embed only reachable runtime helpers via demand synthesis (`compiler/mem_rt/`). When a trap fires, the runtime writes a diagnostic to stderr and exits with code `134`. Under checked modes (`--memory != off`), leaked heap allocations or unreleased tracked resources/locks reported at process exit also change a `0` exit code to `134`.

### Verification Presets (`--memory=*`)

This table describes host instrumentation. Device checks have a [separate override](#gpu-flags). Runtime leaks of tracked allocations, handles and locks include the original acquisition file and line, including acquisitions through inlined calls.

| Mode | Checks Performed | Typical Overhead (`26.3.0.0`, 24-workload suite vs `off`) | When to Use |
|---|---|---|---|
| `--memory=fast` (default) | Slice and fixed-array bounds traps, null-pointer dereference traps, allocation-size overflow traps, PageMap/BiBOP + 64-shard fallback O(1) double/invalid/interior/domain-mismatch free traps, resource/lock protocol checks, deterministic zeroing of unproven `heap_alloc`, and exit leak summary. Redundant checks are statically proof-elided or loop-hoisted (with 0-trip guards). | ~0% median (`0.987x` geomean, `0.77x` Clang `-O3`) | Default for development and releases |
| `--memory=verified` | Everything in `fast`, plus runtime spatial bounds and live-state checks (`MemCheck` / `SpatialCheck` / `FetchBounds`) on tracked heap and stack accesses via the wait-free 3-level PageMap, BiBOP slab metadata, 2-level record directory (up to `2^31` records), wait-free multithreaded stack-bounds lookup, and MRU cache (seqlock+epoch when multithreaded), plus foreign-buffer redzone checks on `extern`/`extern fn` calls—without quarantine, uninit-read, CFI, provenance, or TSan overhead. | ~10% median (`1.220x` geomean, `0.95x` Clang `-O3`) | Low-overhead runtime bounds and live-slot verification in production or CI |
| `--memory=strict` | Everything in `verified`, plus `quarantine` (`0xDD` poison, 64-slot per-thread/shard FIFO small-slab quarantine, 16-entry `PROT_NONE` large/arena quarantine), `uninit` (per-byte uninitialized heap-read tracking), and `cfi` (closed-world indirect-call signature validation). | ~18% median (`1.275x` geomean, `1.00x` Clang `-O3`; `38.4 MB` peak RSS) | Daily development, test suites, fuzzing |
| `--memory=provenance` | Everything in `strict`, plus `provenance` (`ProvCheck`, `ProvExpose`, `ProvFromInt`) spatial and temporal pointer-arithmetic provenance checks, catching cross-object escapes (`a + (b - a)`) and forged pointers into unexposed allocations. | ~20% median (`1.316x` geomean, `1.03x` Clang `-O3`) | Auditing raw pointer arithmetic and FFI boundaries |
| `--memory=tsan` | Everything in `fast`, plus `quarantine` and `tsan` (proof-elided FastTrack vector-clock data-race detection across up to 64 active OS thread slots). | Workload-dependent (`0.89x–1.01x` vs `fast` on channel/RWLock/TCP MT workloads; higher when accesses cannot be proven thread-local or block scalar unroll-and-jam) | Hunting concurrent data races |
| `--memory=full` | Combines `provenance` and `tsan` (all sanitizers enabled: `quarantine,uninit,provenance,cfi,tsan`). | Highest (diagnostic tier) | Deep CI verification and bug hunting |
| `--memory=off` | No runtime checks, hooks, or verifier tables emitted. (Static audit still runs unless `--no-mem-audit`.) | `0%` (`1.00x` baseline) | Explicit opt-out after verification |

### Composable Sanitizers (`--sanitize=<list>`)

Sanitizers can be layered orthogonally onto any `--memory=*` preset via `--sanitize=quarantine,uninit,provenance,cfi,tsan` (or `all` / `none`):

- `quarantine`: delays freed-slot reuse (64-slot small-slab FIFO + 16-entry `PROT_NONE` large/arena quarantine) and poisons freed memory with `0xDD`.
- `uninit`: tracks per-byte initialization on non-zeroed heap allocations and traps uninitialized reads. `mem_copy_bytes` and `mem_move_bytes` carry that state byte for byte (in memmove order for overlapping ranges): each destination byte gets the state its source byte had before the copy, so a byte copied from an uninitialized one reads as uninitialized again even if it was initialized before, while bytes outside the copied range keep their state. The static auditor follows this: after a copy whose source it cannot prove initialized (stack memory, string literals and fully initialized objects count as initialized), it no longer treats the destination as initialized, and the same holds after a call to a function that may make such a copy (directly, through a function pointer, or in another thread before a join or an atomic read). Aggregate assignments and `extern` copies such as `memcpy` still mark the whole destination initialized, and a copy from memory the runtime does not track (arena and region allocations) counts as initialized.
- `provenance`: enforces base-object provenance across pointer arithmetic and pointer-integer round-trips.
- `cfi`: validates indirect `fn(...)` call targets against closed-world function signatures (executables only; `extern fn(...)` is exempt).
- `tsan`: enables FastTrack vector-clock data-race detection across OS threads.

Setting `--sanitize=none` clears the preset's default sanitizer bits; adding a sanitizer automatically raises the underlying runtime metadata tier as needed (for example, `--memory=verified --sanitize=cfi` enables closed-world CFI without quarantine or uninit tracking).

### What Verification Covers vs. What It Does Not Guarantee

FicshScript is a **memory-verified** language, not a **fully memory-safe** language. Keeping unrestricted raw pointers, manual allocation, C FFI, and raw `asm` means every verification tier has concrete, documented boundaries:

- **Static auditor bounds:** The compile-time auditor is a bug-finder and proof generator, not a sound whole-program safety proof. It tracks finite per-function caps (255 allocation ids in the 256-bit `AidSet`, 64 tracked heap fields, 32 resources, 16 locks, and 96 integer slots—tightened to 48 when a function has more than 64 blocks). Beyond 255 allocation ids (or the per-function state/work/sweep budgets in Section 2), the flow audit skips that function with a `mem_audit_budget` note, emitting zero static proofs and keeping all runtime checks; beyond the field/resource/lock/integer-slot caps, unmodeled items fall back conservatively (no unsound proof elision, though a static bug diagnostic on an overflowed item may not fire—use runtime tiers as a backstop).
- **Integer wraparound and proofs:** Integer overflow (`+`, `-`, `*` and unary `-`, signed or unsigned) is a violation of the language rules, and its result is undefined under `--memory=off`. The checking tiers do not trap it (only allocation-size checks do), so the wrapped two's-complement value at the type's width is a possible run-time value. `<<` and narrowing casts are not overflow: they drop bits by definition. The auditor's integer intervals therefore never assume that `+`, `-`, `*`, `<<`, unary `-` or a narrowing cast stayed in range: a result is kept only when its operands' bounds prove it cannot wrap, and is otherwise the full range of its type (and loses any relation to another variable). A loop counter stepped by an unbounded amount (`i += step`, `for ... by step`, `i + 1 <= n` with `n` unbounded) therefore keeps its index checks. A wrapped index is still caught by the checks that remain, but the audit does not report the wrap itself.
- **`--memory=fast` (default) boundaries:** Does **not** detect heap UAF, raw-pointer heap/stack buffer overflows (outside checked slice/array indexing), uninitialized reads on custom unzeroed allocators, provenance escapes, or data races.
- **`--memory=verified` boundaries:** Catches spatial OOB on tracked heap/stack objects and UAF while a freed slot remains unallocated, but because quarantine is off, a dangling pointer dereferenced *after* the slab slot is reused for a new allocation will **not** trap. It also does not track uninitialized reads, CFI, provenance, or data races.
- **Range-versioned loops in multithreaded programs:** A loop that the optimizer versions on a run-time range guard checks the whole range once before it runs, and this happens in multithreaded programs too. The guard sees every free that happens before it (through the program's own synchronization) and traps on any bad range exactly as the per-access checks do. A `free` that runs concurrently with the guarded loop and is not ordered with it is a data race: `verified` and `strict` make no promise to detect it, whether the loop is guarded or runs the exact per-access checks (a race can be caught or missed depending on timing). Use `--memory=tsan` or `full` to find such races.
- **`--memory=strict` / `provenance` boundaries:** Quarantine is **bounded** (64 small slots per thread/shard; 16 large/arena entries), so UAF after a slot ages out of quarantine and is reused will not be caught (unlike capability-based or borrow-checked temporal safety). CFI applies to `fn(...)` pointers in non-`--shared` executables and does not validate `extern fn(...)` pointers or cross-DSO callbacks.
- **`--memory=tsan` / `full` boundaries:** Dynamic vector-clock race detection catches conflicting unsynchronized accesses that occur on the executed schedule (up to 64 concurrent thread slots); it does not statically prove race freedom across unexecuted interleavings. Reads and writes of address-taken locals are checked when the address can reach another thread; locals whose address stays inside the function are not.
- **Outside verification scope across all tiers:** Unannotated `extern` C libraries (beyond boundary contract checks and redzones), raw `asm { db/dw }`, raw `@syscall(...)` side effects, `union` type-punning, integer overflow outside allocation sizes (a violation that no tier diagnoses yet), and explicit opt-outs (`--memory=off`, `@no_bounds_check`, `@allow(...)`, `--no-mem-audit`).

### Additional Static-Auditor Flags

- `--mem-warnings-as-errors`: promote static memory warnings to compile errors.
- `--mem-strict-static`: promote statically unprovable memory/race hazards to compile errors.
- `--no-proof-elision` disables consumption of audit certificates during runtime instrumentation and keeps per-update checks for recognized size loops. The audit still runs. Other optimizations, including duplicate check elimination, can change the final check count.
- `--no-mem-warnings`: suppress non-fatal static memory warnings.
- `-Wno-mem-<cat>`: suppress a specific warning category (`leak`, `uaf`, `double-free`, `escape`, `null`, `oob`, `unchecked-alloc`, `concurrent`, `race`, `uninit`, `alloc-overflow`, `interior-free`, `ptr-int-cast`, `indirect-call`, `alloc-mismatch`, `ffi`, `resource`, `lock`, or `all`).
- `-Wmem-unchecked-alloc`: warn when dereferencing an `@alloc`/`@realloc` pointer without a null check.
- `--no-mem-audit`: bypass the compile-time static auditor.

Debugging workflow when a pointer-heavy program misbehaves:

```bash
# Catch heap/stack overflows, quarantined UAF, uninit reads, and CFI failures
./build/ficshc -O2 --memory=strict my_app.fsc -o my_app_strict
./my_app_strict

# Catch cross-object pointer-arithmetic escapes and forged pointers
./build/ficshc -O2 --memory=provenance my_app.fsc -o my_app_prov
./my_app_prov

# Catch dynamic data races across OS threads
./build/ficshc -O2 --memory=tsan my_app.fsc -o my_app_tsan
./my_app_tsan
```

Trap messages name the specific failure and the source line of the faulting statement: `slice index out of bounds`, `null pointer dereference`, `double-free detected`, `invalid free of unallocated pointer`, `strict use-after-free detected`, `strict heap buffer overflow detected`, `strict stack buffer overflow detected`, `provenance out-of-bounds pointer escape detected`, `provenance forgery into unexposed allocation detected`, `allocation size integer overflow detected`, `interior pointer free detected`, `allocator domain mismatch detected`, `uninitialized memory read detected`, `external library buffer overflow detected`, `concurrent data race or use-after-free detected`, `invalid indirect function call target (CFI) detected`, and `resource or lock protocol misuse detected`. `strict stack buffer overflow detected` comes from tracking stack objects whose address escapes to a call, is stored into memory, or merges with another pointer (each such stack object is registered on function entry and removed on return), as well as inline bounds checks on non-escaping local arrays reached via pointer arithmetic.

## 4. Optimization Levels, CPU Profiles, and Flags

### Optimization Levels

- `-O0`: No IR optimization passes, no register allocation. Fastest compiles and direct stack-slot layout for `gdb`.
- `-O1`: `mem2reg`, constant folding, copy propagation, DCE, CFG cleanup, SIB address folding, local check elimination, linear-scan register allocation.
- `-O2` (default): Adds SROA, Phase 1.5 and Phase 2 cost-aware inlining, CSE & dominator-tree GVN (with provenance-backed `*noalias` synthesis in verified+ closed programs), load forwarding, self tail-recursion elimination, IPCP, branchless if-conversion (`Select`), 1-LEA dense `match` jump tables, loop inversion, guarded LICM and invariant/spatial check hoisting, cross-basic-block check deduplication, generalized index-space `SpatialCheck`/`FetchBounds` range versioning, exact 64-bit constant division lowering, loop auto-vectorization and `f64x2`/4-lane SLP vectorization (SSE2, AVX2, or NEON with runtime alias guards), bounded unrolling, unroll-and-jam, outer-iteration loop interleaving (`--interleave`), multi-def cleanup, internal register aggregate passing (up to 64 B on x86-64 Linux/macOS), call-graph DCE with demand runtime synthesis, loop-weighted RA with coalescing, loop alignment, and cold out-of-line trap stubs.
- `-O3`: Wider inlining budget and bounded 4x loop unrolling.
- `-Os`: Keeps `-O1` plus SROA, CSE & DomTree GVN, small-callee inlining, branchless if-conversion, and 1-LEA jump tables; skips IPCP, code-expanding loop inversion, LICM/speculative versioning, div lowering, unrolling, auto-vectorization, SLP, interleaving, and loop padding.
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
- `--interleave=auto|off|2|4`: controls the pass that runs two or four outer iterations of a latency-bound loop nest at once (a pure inner recurrence loop inside a counted outer loop, with the stores and checks after it). `auto` (default) picks the factor from the inner loop's dependence-chain latency and the register budget; `2` and `4` force that factor wherever the nest is provably independent (a test aid; it ignores the cost and register estimates); `off` disables the pass. Runtime checks still trap on the first faulting access in program order, and `--memory=off` never gains a check.
- `--single-threaded`: sets `when threading == "single"` and compiles out allocator and runtime-verifier locks. Do not spawn threads or call `mem_enable_mt()` in binaries built with this flag.
- `--shared`, `--soname <name>`, `--install-name <path>`, `--sign-id <id>`: emit `.so` / `.dylib` libraries exporting `@export` functions and customize ELF SONAME, Mach-O install name, or Mach-O ad-hoc signature identifier.

### Windows COFF objects

`--emit=obj` writes a relocatable COFF object for `--target=x86_64-windows`. The default output is `a.obj` in the current directory. Use the host application's linker to combine objects and resolve imports.

An object needs no `main`. Mark public functions with `@export` and use the Win64 calling convention. Object builds select `when output == "shared"` so shared libraries and objects can use the same exports. The command-line flags `--shared` and `--gpu-emit-only` each conflict with `--emit=obj`. Adding `--check` checks the source without writing an object.

Save the following as `lib.fsc` and compile it with `./build/ficshc --target=x86_64-windows --emit=obj -O2 lib.fsc -o lib.obj`.

```fsc
@export
@abi("win64")
fn obj_add(a: i64, b: i64) -> i64 { return a + b }
```

### GPU flags

`--target` and `--cpu` select the host; `--gpu` selects kernel images. See [GPU compute](gpu.md) for examples and the [target list](gpu.md#target-spellings).

| Flag | Behavior |
|---|---|
| `--gpu=<list>` or `--gpu <list>` | Comma-separated `vulkan[:version]`, `amd:gfx…`, `nvidia:sm_…` (native SASS), `nvidia-ptx:sm_…` (driver JIT), `metal[:3.2|:4.1]`. Default, `auto` and bare `vulkan` emit **Vulkan 1.4 only**. Explicit lists replace the default. |
| `--gpu=off` | Host-only build. The frontend and static audit still check kernel source. `when gpu == "off"` matches, device count is zero, launches return −4. Incompatible with `--gpu-emit-only`. |
| `--gpu-emit-only` | Emit `.spv`, `.hsaco`, `.cubin` or `.ptx` artifacts without linking a host program. Defaults to the working directory; use `-o <file>` for a single artifact or `-o <dir>/` for a directory. |
| `--gpu-emit-dir=<dir>` | Set the artifact directory, creating missing parents. Do not combine with `-o`. Paths are limited to 511 bytes. Multi-target outputs carry architecture/version suffixes when needed; colliding SPIR-V names get numeric suffixes. |
| `--gpu-trap=fast\|strict\|off` | Override automatic kernel instrumentation independently of host checks. See below. |
| `--gpu-watchdog=N` | Native AMD/NVIDIA loop budget, `0` (default) disables it. Counts loop-header visits; include the exit test. Not a Vulkan timeout. |
| `--gpu-sched=tuned\|safe\|serial` | Default `tuned` enables AMD scheduling at `-O2` and above. `safe` avoids AMD reordering. `serial` uses conservative AMD waits and NVIDIA stalls. No effect on SPIR-V. |
| `--debug-gpu=<list>` | Comma-separated flags below, e.g. `--debug-gpu=verify,report,asm`. |

**Automatic device checks.** With no explicit `--gpu-trap`, the ordinary `--memory` presets select:

| Preset | Kernel mode | Checks |
|---|---|---|
| `off` | `off` | No automatic device checks |
| `fast`, `verified`, `tsan` | `fast` | Bounds and null checks |
| `strict`, `provenance`, `full` | `strict` | Also tracked allocation extents, shared initialization and partial subgroup participation at workgroup barriers |

An explicit setting wins in either direction, including `--memory=off --gpu-trap=strict`. Strict mode can add hidden arguments and shared-memory shadow storage. It cannot check every pointer origin or detect an entirely absent subgroup; Vulkan 1.0 lacks the ballot check. `--no-mem-audit` affects the static auditor separately. A successful `gpu_init` or `gpu_alloc` creates a resource obligation in the host program. Release buffers before shutdown and finish pending work before freeing them.

**Debug flags.** `ir` dumps device IR; `asm` lists generated instructions on stderr and writes `.s` listings in the requested emission directory. `verify` runs internal verification (also enabled by `--memory=full`); `report` prints per-target capabilities, optimization counts and backend resource usage. `no-assume` suppresses Vulkan 1.4 assume/expect lowering and warns if that target is absent. `long-branch` forces AMD long branches for testing. See the [annotated report and verifier commands](gpu.md#8-inspection-and-performance).

**Runtime diagnosis.** Set `FICSH_GPU_DEBUG=1` to trace [driver and image selection](gpu.md#environment-variables). `FICSH_GPU_BACKEND=nvidia` chooses the CUDA backend; use a SASS-only build to exclude PTX. A CUDA diagnostic can name the failed API, status, kernel and actual image target. A recovered fallback is traced only after PTX lookup succeeds. For async work check the wait as well as submission: a [device trap](gpu.md#7-safety-and-debugging) exits 134 at observation; an unsupported image (−4) or bad launch geometry (−6) returns a status.

## 5. Compiler Introspection and Binary Inspection

### Optimization Reports, Proof Reports, and Pass Timings

```bash
./build/ficshc -O2 --opt-report --time-passes my_app.fsc -o my_app
./build/ficshc -O2 --memory=verified --mem-report=missed my_app.fsc -o my_app
```

- `--opt-report`: prints pre/post-optimization IR instruction counts, `mem2reg` promotions, constant folding/CSE, copy-prop/DCE kills, `multi-def dead/hoist/cp` (dead multi-assigned vreg definitions removed / loop-entry values hoisted / back-edge copies coalesced), inlined calls, SIB folds, LICM hoists, constant div lowering, unrolled and auto-vectorized loops (`autovec` counts loop vectorization only), loop nests interleaved by the outer-iteration interleaving pass (`loops interleaved x2/x4`: nests run two / four iterations at a time), SLP packs (`SLP packs f64x2/v4`: f64x2 SLP trees formed by the sqrt- and adjacent-store-seeded passes / 4-lane state groups packed by the loop-carried v4 SLP), `switch-tbl` / `cfg-thr` counts, emitted/eliminated/hoisted `NullTrap` and `BoundsTrap` checks, combined `MemCheck`s, `OvfTrap` counts, static proof-elision counts (`null`/`bounds`/`memchk`/`alloc`/`uninit`/`race`), register assignments/spills, coalesced moves, `STLF hazards (x86-64)` (frame loads whose bytes were last written by two or more different stores, such as a 16-byte copy of a slot filled by 8-byte stores; each one can stall for about 20 cycles on a CPU that forwards stores to loads only from a single store; counted for x86-64 targets only, and 0 on AArch64), and `.text` size.
- `--mem-report=summary|missed|all|sites` prints residual IR checks after optimization (or pre-instrumentation site inventory for `sites`, see below). Use `--diagnostics=json` for newline-delimited JSON. The default build emits no report.
- `proof_summary` retains the historical `residual` sum of `null`, `bounds`, `mem`, `prov`, `range`, `spatial`, `cfi` and `race`. The separate `ovf` field counts `AddOvfTrap`, `SubOvfTrap`, `MulOvfTrap` and `ShlOvfTrap`. The `all` mode also includes functions with no checks.
- Both `missed` and `all` emit `proof_missed` records with the enclosing function, IR line, check and missing fact. Arithmetic traps report `no_overflow`. After inlining, the IR line can belong to a different source file. Both record types carry a numeric `live` flag.
- `proof_totals` gives `functions`, `zero_residual` and `residual` for all defined non-runtime functions under the historical eight-operation rule. The `live_functions`, `live_zero_residual` and `live_checks` fields use the same live functions as `--dump-ir` and include overflow checks. The record also shows `live_null`, `live_bounds` and `live_overflow`.
- A zero count can mean a function has no obligations, a tier omits a property or optimization removed a check. These totals alone cannot measure source proof coverage. Runtime helper calls are outside both sums.

### Inspecting the audit before instrumentation

```bash
./build/ficshc -O3 --check --mem-report=sites --diagnostics=json my_app.fsc
```

`--mem-report=sites` runs after the first audit and before runtime instrumentation. It also works during a native build. JSON output contains one `proof_site` per CPU IR load or store requiring a non-null base, bounds operation, or identified allocation-size argument. `proof_boundary` records flag foreign calls, assembly, syscalls and unchecked declarations. `proof_site_function` and `proof_site_totals` summarize the same inventory.

A non-null certificate with a `report_only` field comes from a separate analysis used only by this report. Its value identifies a direct stack or global address (`direct_address`), an unchanged parameter forwarded through private calls (`forwarding`), or a pointer read from an exactly tracked storage location (`pointer_cell`). These records count in the early certificate totals. They cannot remove runtime checks. A proof about the address of a pointer slot gives no assurance about the pointer stored there.

Two optional JSON records give additional evidence outside those totals. An `index_proof` links a read-only byte-table lookup to its `load` site in an `@no_bounds_check` function. The compiler independently proves that the index is between zero and `upper` inclusive, with `upper < limit` for the declared array length. The opt-out boundary remains visible. An `operand_proof` identifies a non-null data pointer stored in a local slice (`raw_slice`) or passed to a copy (`destination` or `source`). Its `site` includes that role. This fact says nothing about capacity, lifetime or initialization. A missing record gives no assurance either way.

The `site` identifier combines the enclosing file, line, function, property and ordinal. Compare runs with the same paths and lowering settings. Source positions have line precision. Specialization can create copies, later passes can merge or remove checks, and a suppressed operation may never reach IR. A `certificate_present` record shows the audit fact available at this point. Neither a missing certificate nor a suppression tells you whether a runtime check survives. Use `--mem-report=all` and `--dump-ir=post` to inspect the emitted checks separately.

### IR and Machine-Code Dumps

- `--dump-ir` (same as `--dump-ir=post`), `--dump-ir=pre`, `--dump-ir=all`: prints SSA-style IR to stderr.
- `--dump-asm`: prints per-function emitted machine-code sizes and hex bytes to stderr.

### Check-Only Mode and JSON Diagnostics

GPU checks share the diagnostic sink. `--check` validates target options, source, call domains, static limits and audit rules without producing instructions. Use `--gpu-emit-only` to exercise code generation. With `--diagnostics=json`, look for `gpu_host_only`, `gpu_host_access`, `gpu_recursion`, `gpu_call` and `gpu_limit`; call diagnostics may include `callChain` and `cause`. Source and CLI errors exit 1; an internal `gpu_ice` exits 70. Include the exact target list and flags in a report.

- `--check`: runs lexing, declarations, IR lowering, the generic template check (every template lowered once with placeholder types, continuing past `T`-dependent operations and nonpositive placeholder-dependent array bounds via an absorbing unknown type, so a broken template nothing instantiates is reported where it is written; errors carry `note: in generic template name[T], checked with placeholder types, declared at file:line`, or a final `"placeholder":true` entry in the JSON `instantiations` array), and the static memory auditor, then exits before code generation without writing an output binary or requiring `main()`.
- `--diagnostics=json`: emits one JSON diagnostic object per line to stdout (`severity`, `code`, `message`, `file`, `line`, `col`, `endLine`, `endCol`, plus optional `near`, `expected`, `found`, `note`, `help`, `fix`, `relatedLine`, `relatedFile`, `instantiations`, and `mem_audit_budget` counters; see [Reading an error](#reading-an-error)), keeping exit code `0` for success or warnings only and `1` for errors.
- `--max-errors=N`: caps the number of frontend errors reported per compile (default `20`; `0` = unlimited). After a simple statement fails, the compiler can check independent declarations, assignments, calls and returns later in the same ordinary function. Recovery stops on uncertain boundaries, control flow, failed bindings or unsafe replay state. The entire failed body is discarded before continuing with the next function. Generic instances and deferred bodies retain function-level recovery. Diagnostics are printed in lowering order (non-generic function bodies first, then generic instances; the placeholder checks of generic templates run after all of those, and only when nothing above failed); exact duplicates are folded, but two different errors on one line are both kept. With more than one error, text mode ends with `ficshc: N error(s)` (plus `(stopped at the --max-errors limit)` when the cap was hit), and JSON mode ends with a `"severity":"note"` object with code `too_many_errors` when the cap was hit. `--max-errors=1` stops at the first error exactly as before. Errors outside function bodies (lexer, declaration, signature, struct-body, and import errors) are still fatal: they flush what was found earlier and stop the compile. The static memory audit runs only when the frontend found no errors. A compile with any error exits `1` and writes no output file.

#### Reading an error

```text
ficshc error [app.fsc:7:9]: argument type mismatch in function call (near 'n')
    7 |     add(n, 1)
      |         ^
note: expected 'i64', found 'i32'
note: 'add' is declared at app.fsc:2: fn add(a: i64, b: i64) -> i64
help: write 'n as i64'
```

The first line names the place and the rule that was broken. The marked source line follows, then the details: `note` gives facts (the two types, the number of arguments, where a function is declared, the fields or variants that exist) and `help` says what to write. Not every error has details.

The memory checker shows the line of the problem and the line it refers to, if both are in the same function:

```text
ficshc mem-audit error [fn main:6] [mem_uaf]: definite use-after-free on pointer write (allocation/free at line 5)
  at app.fsc:6
    5 |     heap_free(p)    <- allocation/free
    6 |     p[0] = 1u8
```

In JSON the details are separate fields:

| Field | Meaning |
|---|---|
| `expected`, `found` | The two types. For an operator these are the left and the right operand. |
| `note`, `help` | The same text as above, without the types. |
| `relatedFile`, `relatedLine` | Where the function named in `note` is declared. |
| `fix` | An edit that keeps the meaning of the program: replace `line:col` to `endLine:endCol` (end exclusive, columns count bytes) with `text`. |

`fix` is present only when the edit cannot lose information, for example a missing import, a cast to a wider type or `[..]` after a string. A narrowing cast is suggested in `help` but never in `fix`, because you must decide whether the value fits. An error inside one instance of a generic function has no `fix`, because the cast could truncate for another type. `python3 tools/ficsh.py fix main.fsc` [applies all of them](source_tools.md#repair-a-program).

### Source queries, incremental builds and debugging

See [Source tools](source_tools.md) for `--semantic-index`, source overlays, checked rename, `--token-cache`, `--trace-inputs` and native DWARF. `--time-passes` reports generic template checking separately from function-pointer specialization and prints frontend timings under `--check`.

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
