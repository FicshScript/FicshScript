# FicshScript 1.0 Concurrency & Multithreading Specification

FicshScript provides **explicit, native, C-like multithreading** with zero mandatory scheduler, zero garbage collector, zero borrow checker, and zero hidden background worker threads. Programmers retain full control over thread lifetimes, raw pointers, synchronization, and memory layout; the compiler provides architecture-independent atomic IR, strict memory-ordering rules, and thread-safe runtime tooling.

---

## 1. Memory Model & Data Race Semantics

### 1.1 Conflicting Accesses & Data Races
- Two memory accesses **conflict** if they access overlapping byte ranges, originate from different threads, and at least one is a write.
- A **data race** occurs when two conflicting accesses are **not both atomic** and are **not ordered by happens-before**.
- **Data races are undefined behavior** (matching C11/C++11). Unrestricted raw pointers (`*T`, `*const T`, `*noalias T`) remain fully permitted; programmers establish ordering explicitly through atomic operations and synchronization primitives.
- Conflicting **atomic** accesses to the same naturally aligned memory location are **race-free** and follow the memory ordering rules in Section 2.
- *(Optional runtime data race detection is reserved for a future release.)*

### 1.2 Synchronization & Happens-Before Guarantees
An operation $A$ **happens-before** $B$ if $A$ is sequenced before $B$ in the same thread, if $A$ **synchronizes-with** $B$ across threads, or by transitivity:
1. **Thread creation**: All writes sequenced before `thread_spawn` / `thread_spawn_raw` happen-before the entry instruction of the spawned thread (including publication of allocator multithreaded mode).
2. **Thread join**: The final instruction of a thread happens-before the successful return of `thread_join` on that thread.
3. **Release–Acquire**: An atomic store/RMW with `release`, `acq_rel`, or `seq_cst` ordering synchronizes-with an atomic load/RMW with `acquire`, `acq_rel`, or `seq_cst` ordering that reads the stored value (or any value in its release sequence).
4. **Sequential consistency (`seq_cst`)**: All `seq_cst` operations and `seq_cst` fences participate in a single global total order consistent with happens-before.
5. **Fences**:
   - A `release` (or `acq_rel`/`seq_cst`) fence before an atomic store synchronizes-with an `acquire` (or `acq_rel`/`seq_cst`) load or fence reading that store.
   - An atomic release store synchronizes-with a `relaxed` load followed by an `acquire` (or `acq_rel`/`seq_cst`) fence.
6. **Standard library primitives**:
   - `SpinLock`, `Mutex`, `RWLock` unlock/release happens-before the next lock/acquire.
   - `Semaphore` post happens-before the matching wait return.
   - `Once` initializer completion happens-before every `once_run` return.
   - `Barrier` arrival of all $N$ participants happens-before any participant returns from that generation.
   - `Channel[T]` `chan_send` happens-before the corresponding `chan_recv` returning that item.
   - `ThreadPool` `tpool_submit` happens-before task execution; task completion happens-before `tpool_wait_idle` / `tpool_destroy` return.
   - `parallel_for` caller entry happens-before every worker chunk; all worker chunks happen-before `parallel_for` returns.

---

## 2. Atomic Operations & Memory Orderings

### 2.1 Memory Ordering Constants
```ficsh
const ORDER_RELAXED = 0  // Atomicity only; no inter-thread ordering
const ORDER_ACQUIRE = 1  // Prevents subsequent loads/stores moving before this op
const ORDER_RELEASE = 2  // Prevents prior loads/stores moving after this op
const ORDER_ACQ_REL = 3  // Combined acquire + release (RMW and fences only)
const ORDER_SEQ_CST = 4  // Total sequential consistency (DEFAULT for all shorthand intrinsics)
```

### 2.2 Supported Types & Alignment
- **Widths**: Naturally aligned **8-bit** (`i8`, `u8`, `bool`), **16-bit** (`i16`, `u16`), **32-bit** (`i32`, `u32`), **64-bit** (`i64`, `u64`, `isize`, `usize`), and **64-bit raw pointers** (`*T`, `*const T`, `*void`).
- **Alignment contract**: Atomic target pointers MUST be naturally aligned (`alignof(T)`). Unaligned atomic accesses are undefined behavior (no split-lock emulation).
- **Atomic pointer operations**: `atomic_load`, `atomic_store`, `atomic_xchg`, `atomic_cas`, and `atomic_cas_val` accept `**T` directly and preserve `*T` type safety without manual casts.

### 2.3 Valid Ordering Combinations (Enforced at Compile Time)
Ordering arguments must be compile-time integer constants in `0..4`. Invalid orderings are rejected at compile time with clear diagnostics:

| Operation | Valid Orderings | Default (shorthand) |
|---|---|---|
| `atomic_load` / `atomic_load_ord` | `RELAXED`, `ACQUIRE`, `SEQ_CST` | `SEQ_CST` |
| `atomic_store` / `atomic_store_ord` | `RELAXED`, `RELEASE`, `SEQ_CST` | `SEQ_CST` |
| `atomic_xchg` / `atomic_xchg_ord` | `RELAXED`, `ACQUIRE`, `RELEASE`, `ACQ_REL`, `SEQ_CST` | `SEQ_CST` |
| `atomic_fetch_add/sub/and/or/xor` (`_ord`) | `RELAXED`, `ACQUIRE`, `RELEASE`, `ACQ_REL`, `SEQ_CST` | `SEQ_CST` |
| `atomic_cas` / `atomic_cas_val` (`_ord`) | `succ`: any of 5; `fail`: `RELAXED`, `ACQUIRE`, `SEQ_CST`, and `fail <= succ` (if `succ == RELEASE`, `fail` must be `RELAXED`; if `succ == ACQ_REL`, `fail` must be `RELAXED` or `ACQUIRE`) | `SEQ_CST`, `SEQ_CST` |
| `atomic_fence` / `atomic_fence_ord` | `ACQUIRE`, `RELEASE`, `ACQ_REL`, `SEQ_CST` | `SEQ_CST` |

### 2.4 Compare-Exchange Return Semantics
FicshScript provides strong compare-exchange (no spurious failures):
- **`atomic_cas(ptr: *T, expected: *T, desired: T) -> bool`** (and `atomic_cas_ord(..., succ, fail)`):
  - Atomically compares `*ptr == *expected`.
  - On match: stores `desired` into `*ptr` with `succ` ordering and returns `true`.
  - On mismatch: stores the observed value of `*ptr` into `*expected` with `fail` ordering and returns `false`.
- **`atomic_cas_val(ptr: *T, expected: T, desired: T) -> T`** (and `atomic_cas_val_ord(..., succ, fail)`):
  - Atomically compares `*ptr == expected`; if equal stores `desired`; always returns the previous value observed in `*ptr`.

---

## 3. Architecture-Independent Atomic IR & Backend Lowering

### 3.1 IR Opcodes (`compiler/ir.fs`)
All atomic operations are represented as first-class, architecture-independent IR instructions carrying exact element `tid` and ordering metadata:
- `AtomicLoad` (`dst = load(a)`, `imm = ord`)
- `AtomicStore` (`store(a, b)`, `imm = ord`)
- `AtomicXchg` (`dst = xchg(a, b)`, `imm = ord`)
- `AtomicCas` (`dst = old_val`, `a = ptr`, `b = expected`, `aux = desired`, `imm = succ | (fail << 4)`)
- `AtomicFetchAdd`, `AtomicFetchSub`, `AtomicFetchAnd`, `AtomicFetchOr`, `AtomicFetchXor` (`dst = old_val`, `a = ptr`, `b = operand`, `imm = ord`)
- `AtomicFence` (`imm = ord`)

### 3.2 Optimizer Rules (`compiler/ir_opt.fs`)
- All atomic ops are **non-pure observable memory operations**: never eliminated by DCE, never deduplicated by CSE, never hoisted out of loops by LICM, and loops containing atomics are excluded from auto-vectorization and speculative unrolling.
- CSE and memory-check combining reset at acquiring/releasing/`seq_cst`/RMW/fence atomic operations.
- Pure arithmetic on unrelated registers is **not** artificially blocked by `relaxed` atomics.

### 3.3 Target Lowering Table
All x86-64 lowering strictly obeys the **2008+ baseline ISA** (`--cpu=baseline`: no SSE4.1/BMI/AVX required):

| IR Op + Ordering | x86-64 TSO (Implemented, Baseline) | Future ARM64 (AArch64) | Future RISC-V (RV64A) |
|---|---|---|---|
| `AtomicLoad(relaxed\|acquire\|seq_cst)` | Aligned `mov` (`8/16/32/64`-bit) | `ldr` / `ldar` | `ld` / `ld; fence r,rw` |
| `AtomicStore(relaxed\|release)` | Aligned `mov` (`8/16/32/64`-bit) | `str` / `stlr` | `sd` / `fence rw,w; sd` |
| `AtomicStore(seq_cst)` | `xchg [ptr], reg` (implicit `LOCK`) | `stlr` | `fence rw,w; sd; fence rw,rw` |
| `AtomicXchg` | `xchg [ptr], reg` | `swp*` / `ldxr+stxr` | `amoswap.*` |
| `AtomicCas` | `lock cmpxchg [ptr], reg` | `cas*` / `ldxr+stxr` | `lr.* + sc.*` |
| `AtomicFetchAdd` / `Sub` | (`neg` +) `lock xadd [ptr], reg` | `ldadd*` / `ldxr+stxr` | `amoadd.*` |
| `AtomicFetchAnd/Or/Xor` | `lock cmpxchg` CAS loop | `ldclr/ldset/ldeoral` | `amoand/amoor/amoxor.*` |
| `AtomicFence(acq\|rel\|acq_rel)` | Compiler barrier (0 bytes) | `dmb ishld` / `dmb ish` | `fence r,rw` / `fence rw,w` |
| `AtomicFence(seq_cst)` | `mfence` (`0F AE F0`, baseline SSE2) | `dmb ish` | `fence rw,rw` |

---

## 4. Standard Library Concurrency (`std/sync.fs`)

- **OS Threads**:
  - `Thread { handle: u64, valid: bool }`
  - `thread_spawn_raw(entry: fn(*void) -> *void, arg: *void) -> Thread`
  - `thread_spawn[T](work: fn(*T), ctx: *T) -> Thread` (zero per-thread heap allocation; typed pointer)
  - `thread_valid(t: Thread) -> bool`, `thread_join(t: *Thread) -> bool`, `thread_detach(t: *Thread) -> bool`
  - `cpu_count() -> i64`, `thread_id() -> u64`, `thread_yield()`
  - Linux uses `libc.so.6` `pthread_create`/`pthread_join`/`pthread_detach` (ensuring full TLS/C-FFI compatibility with Vulkan/OpenGL/SDL/glibc) and direct kernel `futex`/`sched_getaffinity`/`gettid`/`sched_yield` syscalls. Windows uses `kernel32.dll` `CreateThread`/`WaitForSingleObject`/`CloseHandle`/`SRWLOCK`/`CONDITION_VARIABLE`.
- **Zero-Init Foundational Primitives**:
  - `AtomicBool`, `AtomicI32`, `AtomicU32`, `AtomicI64`, `AtomicU64`, `AtomicPtr[T]`
  - `SpinLock`, `Mutex`, `RWLock`, `CondVar` (sequence-counted on Linux `futex` to prevent lost wakeups), `Semaphore`, `Barrier` (generation-counted for safe reuse), `Once`.
- **Zero-Per-Op Higher-Level Tools**:
  - Bounded generic `Channel[T]` (fixed ring buffer allocated once at `chan_init`, zero per-message allocations, clean close semantics).
  - Explicit `ThreadPool` (fixed task ring buffer allocated once at `tpool_init`, zero per-task allocations, rollback cleanup on partial worker-spawn failure, clean shutdown).
  - `parallel_for(tp, count, chunk, work, ctx)` (lock-free atomic chunk claiming; caller participates; handles `count <= 0` and small counts cleanly).

---

## 5. Thread-Safe Allocator, Runtime Verifier & External-Thread Contract

- **Default builds**: Both [std/mem.fs](file:///home/gavin/Desktop/FicshScript/std/mem.fs) (32 cache-line-aligned thread-stack-sharded `HeapShard` arenas with 22 O(1) size classes each) and all runtime verification tiers in [mem_rt.fs](file:///home/gavin/Desktop/FicshScript/compiler/mem_rt.fs) (`fast` via 16 slab-sharded cache-line-aligned hash tables, `strict`, `provenance`) are thread-safe.
- **Publication contract**:
  - `thread_spawn` / `thread_spawn_raw` publishes multithreaded mode (`mem_enable_mt()`, `seq_cst`) **before** invoking `pthread_create`/`CreateThread`.
  - **Externally created threads & FFI callbacks** (e.g., C libraries, audio/driver threads calling back into FicshScript): Programs receiving callbacks on non-FicshScript threads **must** call `mem_enable_mt()` once during single-threaded initialization before any external thread can invoke FicshScript code.
- **Explicit single-threaded mode (`--single-threaded`)**:
  - Compiling with `ficshc --single-threaded` sets `@cfg(threading == "single")` (vs default `@cfg(threading == "multi")`) and compiles all locking instructions out of `std/mem.fs` and `<ficsh_rt>`, keeping single-threaded executables minimal.
- **Growable runtime verification metadata**:
  - `<ficsh_rt>` starts with 8,192 `.bss` slots (zero startup `mmap`: 16×512 shards in `fast`, or 8,192 hash + 4,096 record `.bss` slots in `strict`/`provenance`) and grows/compacts dynamically via raw `mmap`/`VirtualAlloc` syscalls under shard/runtime locks whenever load exceeds 70% — avoiding allocator re-entrancy deadlocks and supporting arbitrarily many concurrent live allocations across all memory tiers.

---

## 6. Future Native Thread-Local Storage (`@thread_local`)

Native `@thread_local var x: T` is designed for a future milestone without breaking the current ABI:
- **Linux ELF64**: Emit a `PT_TLS` program header (`.tdata` / `.tbss`) and address variables via `%fs:tpoff` (Local Exec for static binaries) or `__tls_get_addr` (General Dynamic).
- **Windows PE32+**: Emit a `.tls` data directory (`IMAGE_TLS_DIRECTORY64`) and address variables via `gs:[0x58]` + `_tls_index`.
- Until native `@thread_local` lands, passing typed per-thread `*Ctx` pointers to `thread_spawn[T]` / `parallel_for` provides zero-overhead, portable per-thread state across both Linux and Windows.
