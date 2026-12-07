# Changelog

## 26.2.1.3 (2026-12-07)

### Compiler Optimizations & Code Generation
- **IR & backend primitives (`compiler/ir/`, `compiler/frontend/`, `compiler/x64/`, `compiler/arm64/`, `compiler/mem_rt/`):** added `u8x16.min` (`IROp.VMinU8`, baseline SSE2 `pminub` / ARMv8.0-A NEON `umin.16b`), `IROp.VRolI` vector rotates, `VInsert(lane=2)` high-half packing (`unpckhpd` / ARMv8.0-A `trn2.2d`), and checked `@rep_movsb`/`@rep_stosb` intrinsics (`AsmOp.RepMovsb`/`AsmOp.RepStosb`, rejecting `*const` destinations and emitting guarded `NullTrap`, `BoundsTrap`, and `MemCheckRange` checks under runtime memory verification).
- **Optimizer passes (`compiler/opt/`):**
  - Added 4-way scalar unroll-and-jam (`opt_unroll_jam_scalar_once` in `loop_unroll.fsc`) with parameter-slot protection, pre-write read validation, and IV-escape guards.
  - Extended `f64x2` SLP (`slp_f64x2.fsc`) with multi-use root-store vectorization, `VExtract` leaf reuse, RAW disjointness verification for sunk stores, and `VInsert(VExtract, VExtract)` → `unpcklpd`/`unpckhpd`/`Mov` folding (`opt_slp_fold_extract_insert_fn`).
  - Added loop-site-only single-caller inlining (`inline.fsc`) with fixpoint readonly-aggregate verification and cloned aggregate-parameter `Memcpy` for mutable value arguments.
  - Added Kind-11 LICM base-offset reassociation (`licm.fsc`, emitted cleanly post-`gpass` so `opt_aff_clone0` never reads mutated IR), unmodified-parameter and fault-free proof hoisting, and guarded `opt_spatial_check_hoist_once` (`range_spec.fsc`) against hoisting `FetchBounds` into self-recursive TRE prologues.
  - Extended `sroa_mem2reg.fsc` with padded-struct `Memcpy` disqualification fixpoint, `cfg_cleanup.fsc` with O(N) orphan-label-gated CFG reachability and `IROp.Switch` label ref counting, and `ifconv_switch.fsc`/`scalar_simp.fsc` with tighter folding.
- **Register allocation & x86-64 codegen (`compiler/ra/`, `compiler/x64/`):** added Form-C switch-leaf shrink-wrapping (`ra/efast.fsc`, `x64/codegen_fn.fsc`), same-BB disjoint spilled `Load(base, imm)` rematerialization (`ra/allocator.fsc`) with adjacent `VInsert` `movups` fusion, commutative `ax < 0 && bx >= 0` spill-fold operand swap, adjacent-instruction XMM0 spill caching, `u8` `cmpb` load folding, and 32-bit `BypassSlowDivision`.
- **Compile-time & auditor throughput (`compiler/core/mem_io.fsc`, `compiler/audit/`, `compiler/mem_rt/`):** widened `mem_zero`, `mem_copy`, `ma_fill_i64`, and `ma_fill_u64` to 64B/iter baseline `u8x16` SIMD loops, converted `audit_summarize_one`'s 22-way vreg init loop to sequential fills, accelerated DAG audit flow and live-only `mem_rt` prescans (with `mem_rt_prepare_leafns` ordered before the `addr_taken` scan).

### Standard Library
- **`std.sync` (`std/sync.fsc`):** replaced `Channel[T]` with a cache-line-0 adaptive spin-mutex ring with single-flight futex wakeups, `cap > 1073741824` overflow checks, and coalesced lock-held control reads for fast `strict`/`verified`/`provenance`/`tsan` checking.
- **`std.mem` (`std/mem.fsc`):** accelerated `str_len` with 64B/iter `u8x16.min` SIMD scanning and added CPUID-gated ERMS `@rep_movsb`/`@rep_stosb` bulk copy/set paths with Zen 4KB-alias guards and `--memory=fast` null guards.

### Documentation & Benchmarks
- Documented FicshScript's memory-verified philosophy and `--memory=verified` tier across `README.md`, `AGENTS.md`, `CONTRIBUTING.md`, and `docs/`.
- Updated the unified 6-release (`v26.1.0.1` → `v26.2.1.3`) 24-workload evolution suite, extended toolchain suite, and chart (`assets/benchmark_26_2_1_3_evolution.png`): default `-O2 --memory=fast` improved from `0.90x` to `0.80x` Clang 23.1 `-O3` (`3.45x` faster than `v26.1.0.1`, with all 6 domains below `1.00x`: `Numeric 0.94x`, `Int 0.97x`, `Data Structs 0.72x`, `Strings 0.96x`, `Alloc 0.81x`, `MT & Net 0.51x`), `--memory=off` to `0.81x`, `--memory=verified` at `0.99x`, `--memory=strict` at `1.03x`, `--memory=provenance` at `1.06x`, and `--memory=tsan` on `18_mt_channel_pipeline` to `49.5 ms` (`32.3x` faster than Clang TSan).

## 26.2.1.2 (2026-12-07)

### Static Memory Audit Fixes
- **Fixed helper-returned arena (region) block tracking (`compiler/audit/summaries.fsc`, `fn_prep.fsc`, `fn_mem_calls.fsc`, `fn_exit.fsc`):** propagated `ret_region` and intersected `ret_dom` across helper chains (ignoring unreachable trailing `Ret(-1, TID_VOID)` instructions), marked region allocations loaded from struct fields with `"region"` domain, and skipped region-domain blocks in return and loop-overwrite leak checks while still catching leaked heap-allocated helper returns.
- **Fixed constructor/owner inner-block escape, 2-hop close helpers, and C-style `realloc(p, 0)` summaries (`compiler/audit/summaries.fsc`, `fn_mem_calls.fsc`):** tracked per-allocation escape masks (`alloc_esc_mask`) in interprocedural summaries so allocations registered into external/container/GC lists are not flagged as fresh caller-owned allocations; tracked 2-hop back-pointer close chains (e.g. `g = L.l_G; mt = g.mainthread; free(g); free(mt)`) so state close helpers infer `MA_PEFF_MUST_FREE`; and tracked size-parameter `realloc(p, 0)` free paths (`g_ma_sum_realloc_szp`).
- **Fixed objects kept in dynamically indexed local pointer arrays (`compiler/audit/state.fsc`, `fn_flow.fsc`, `fn_mem_calls.fsc`):** pre-scanned local `[N]*T` arrays for dynamic (non-constant) indexing (`g_ma_s_dyn_arr`) so storing allocations into them escapes cleanly without false loop-overwrite or exit leaks, while constant-slot overwrites without freeing remain caught as leaks.
- **Fixed heap pointers in structs pushed by value with snapshot guards (`compiler/audit/state.fsc`, `domain.fsc`, `fn_flow.fsc`, `fn_mem_calls.fsc`, `fn_exit.fsc`, `summaries.fsc`):** tracked unchanged field-length snapshots (`let before = base.field`) across mutation-free paths to redirect `if base.field == before` guards to the equal branch; distinguished by-value aggregate conditional field frees (escaping on the non-freed branch) from unconditional frees (still caught as double-free/UAF); and updated aliasing slots/fields on `MA_FEFF_FREE`.
- **Fixed idempotent free-and-null helpers (`compiler/audit/state.fsc`, `summaries.fsc`, `fn_prep.fsc`, `fn_mem_calls.fsc`, `fn_exit.fsc`):** introduced `MA_FEFF_FREE_NULL` with branch-sensitive conditional-free edge refinement (`g_ma_hf_cfree_*`) and `MA_NULL_YES` tracking so idempotent free-and-null helpers called on failure and again by callers no longer report false `"definite double-free of container"`, while preserving non-nulling double-free, post-free container UAF, lazy-init vs constructor `void` field-effect inference, and struct replacement (`Memcpy`/`mem_move_bytes`) handling.
- **Fixed false stack bounds and FFI buffer bounds verdicts (`compiler/audit/fn_prep.fsc`, `fn_flow.fsc`, `domain.fsc`):** always initialized `g_ma_vreg_off_lo/off_hi/rlo/rhi` and `ConstI` ranges regardless of `track_ranges`, included `has_contracts` in `track_ranges`, guarded `BoundsTrap`, stack OOB, heap OOB, and FFI bounds checks against inverted/empty intervals (`lo <= hi`), and suppressed definite FFI bounds errors on unknown-size parameter pointers.

### Runtime Memory Verification & Compiler Fixes
- **Fixed reused fd numbers tripping the runtime resource tracker (Bug 7, `compiler/mem_rt/state.fsc`, `hooks.fsc`, `src_common.fsc`, `instrument_prep.fsc`, `instrument_ir.fsc`):** added `__ficsh_rt_res_inval_closed()` (with an O(1) `__ficsh_rt_res_closed_cnt == 0` fast path) emitted after untracked `@syscall`, opaque `CallExtern`, and indirect calls when the program tracks resources, dropping closed OS-reusable tombstones (`st == 2`, excluding `"region"` and `"thread"`) so fds reused by raw `@syscall` (`memfd_create`, `socketpair`, etc.) or C FFI no longer false-trap in `__ficsh_rt_res_use`, while preserving `--memory=fast`, `--memory=strict`, and `--memory=full` traps on genuine use-after-close.
- **Fixed `-O2` false leak reports in strict, provenance, and verified modes (Bug 8, `compiler/audit/fn_exit.fsc`):** restricted `PRF_LOCAL_LIFECYCLE` stamping/deferral to symmetrically elidable direct `@alloc`/`@free` pairs (`heap_alloc` + `heap_free`, or matching custom non-zero allocator domains), preventing an inlined `heap_free` from lowering to `heap_free_unguarded` when its allocation was registered through a tracked helper or `heap_alloc_zeroed`.
- **Fixed `--no-mem-audit` out-of-bounds reads on `g_ma_sum_*` arrays (Bug 9, `compiler/audit/closed_arena.fsc`, `helpers.fsc`, `compiler/mem_rt/instrument_prep.fsc`, `hooks.fsc`):** sized `g_ma_sum_*` to `g_func_cnt + 16` before instrumentation (including after thunk synthesis) even when `--no-mem-audit` skips the static audit, and guarded `ma_call_domain`, `audit_eff_call_role`, and `mem_rt_tag_ovf_feeds` with `g_mem_audit != 0 && idx < g_ma_sum_cap`.

### Tests
- Added positive (across `-O0`/`-O2`, `fast`/`strict`, `--mem-warnings-as-errors`) and negative regression tests for Bugs 1–6 to `tests/test_mem_audit.sh`, and runtime regression tests for Bug 7 (reused fd via `memfd_create` + `socketpair` with `__ficsh_rt_res_use` symbol verification), Bug 8 (`-O2` in `strict`/`provenance`/`verified` plus real leak negative tests), and Bug 9 (>512 functions with `--no-mem-audit -O2 --memory=strict`, also verified with a `--memory=strict`-built `ficshc`) to `tests/test_mem_rt.sh`.

## 26.2.1.1 (2026-12-07)

### Static Memory Audit & Concurrency Fixes
- **Fixed inferred allocator sizing (`compiler/audit/summaries.fsc`, `helpers.fsc`, `fn_mem_calls.fsc`, `compiler/mem_rt/hooks.fsc`):** stopped treating caller argument 0/1 as the byte size of helpers inferred to return fresh allocations or reallocations (which caused false `mem_oob` and `mem_ffi` errors). Interprocedural summaries now track returned allocation size as a constant (`sizeof(T)`), an affine parameter expression (`param * scale + add`), or unknown (no compile-time bounds verdict), composing transitively through multi-level wrappers.
- **Fixed CFG-sensitive parameter free summaries (`compiler/audit/summaries.fsc`):** replaced the flat branch-flag check with a path-sensitive CFG parameter-effect solver (`ma_peff_cfg`) that infers `MUST_FREE` whenever every reachable return path frees the parameter (including after branches and through null-guarded free wrappers), eliminating false `mem_leak` findings at ownership hand-offs while preserving mutual-recursion SCC soundness.
- **Fixed return-conditional parameter free summaries (`compiler/audit/summaries.fsc`, `fn_prep.fsc`, `fn_mem_calls.fsc`, `fn_exit.fsc`):** helpers that free an argument only on a `false`/`0` (or non-zero) return value now record their condition (`g_ma_sum_peff_when`) and refine caller branch edges (freed on the error edge, live on the continuing edge), eliminating false `mem_uaf`, `mem_double_free`, and `mem_leak` diagnostics after checking the return value.
- **Fixed realloc-wrapper failure-path tracking (`compiler/audit/summaries.fsc`, `helpers.fsc`, `fn_mem_calls.fsc`):** inferred `heap_realloc` wrappers are now summarized as `MA_PEFF_REALLOC` (consuming the old pointer only when the return value is non-null) so freeing the old block on `null` no longer triggers a false `mem_double_free`, while freeing the old block after a successful realloc is still caught.
- **Fixed per-path CFG locksets in concurrency race detection (`compiler/audit/concurrency_detect.fsc`):** replaced the flat linear `held_lck_h` stack with a per-block MUST-held lock bitmask CFG fixpoint (`ma_conc_compute_blk_locks`, using intersection at merges and `try_lock` branch refinement), so early `mutex_unlock` + `return` paths inside loops/branches no longer clear the held lock on continuing paths and cause false `mem_race` errors.

### Optimizer Bug Fixes
- **Fixed `-O2 --memory=strict` / `--memory=provenance` compiler SIGSEGV (`compiler/opt/range_version.fsc`):** guarded `g_lp_def[a_iv]` in `opt_spec_range_version_once` with `pat_a_ok` so a failed Pattern A match no longer reads `g_lp_def[-1]`, and added defensive non-negative index guards in `opt_spec_range_version_once`. Verified the full compiler self-hosted with `--memory=strict` across the regression, fuzz, adversarial, and stress suites.

### Standard Library
- **Added `chan_len[T](ch: *Channel[T]) -> i64` to `std.sync`:** returns the buffered item count (masking `CHAN_CLOSED_BIT`, clamped to `[0, ch.cap]`; exact when quiescent, approximate under concurrency). Documented in `docs/stdlib.md` and `docs/agent_guide.md`.

### Tests
- Added positive (across `-O0`/`-O2` and `fast`/`strict` with `--mem-warnings-as-errors`) and negative regression tests for all five static-audit fixes to `tests/test_mem_audit.sh`, added `tests/test_opt_range_version_pat_a_fail.fsc` (strict + provenance at `-O2`) to `tests/run_all.sh`, and added `chan_len[T]` coverage to `tests/test_std_full.fsc` and `tests/test_std_sync_try_edges.fsc`.

## 26.2.1.0 (2026-12-06)

### Compiler Architecture
- **Modularized self-hosted compiler (`compiler/ficshc.fsc`):** split 25 monolithic `compiler/*.fsc` files into 93 focused files across 13 subsystem directories (`core`, `host`, `lex`, `ir`, `frontend`, `audit`, `mem_rt`, `opt`, `ra`, `x64`, `arm64`, `emit`, `driver`) with single-entry `when`-selected OS/CPU host shims, scratch-buffer arena file reads, and module/type lookup fast paths—cutting self-hosting compile time (`-O2 --memory=fast`, 89 active files, 77.6K LOC) to `701.5 ms` (`110.6K LOC/s`, `238.5 ms` / `325.3K LOC/s` for `--check`).

### Optimizer, Codegen & Register Allocation
- **IR optimizer (`compiler/opt/`):** added Phase 1.5 and Phase 2 cost-aware inliners, scalar replacement of aggregates (SROA), dominator-tree GVN, self tail-recursion elimination, unroll-and-jam, 4-lane SLP vectorization, `SpatialCheck` hoisting, proof-flag preservation across passes, call-graph dead code elimination (CG-DCE), and faster DCE/LICM.
- **Backends & register allocator (`compiler/x64/`, `compiler/arm64/`, `compiler/ra/`):** added x86-64/AArch64 SIMD and `SpatialCheck`/`FetchBounds` lowering, Tier-2 inline checks, 1-LEA jump tables, `SAN_PROVENANCE` enforcement, register-allocator fast paths with multi-arch parity, and emitter patching.

### Static Auditing & Runtime Memory Verification
- **New `--memory=verified` tier & composable sanitizers:** added `--memory=verified` (full spatial+temporal safety without quarantine/uninit/CFI overhead), `--sanitize=*`, and `--mem-report=*`.
- **Static proofs (`compiler/audit/`):** added sparse Pentagon range proofs, ownership/arena/unique-free proofs, concurrency SCC analysis for TSan elision, and closed-world CFI.
- **Demand runtime synthesis (`compiler/mem_rt/`):** synthesized only reachable runtime helpers, added PageMap/TSan/realloc fast paths, and unbounded provenance tracking—reducing `strict` grand geomean from `1.78x` to `1.02x` Clang `-O3` (`38.4 MB` peak RSS), `provenance` from `1.87x` to `1.04x`, `verified` to `0.99x`, and cold startup hello-world binaries to `4.0–11.0 KB` (`110–123 µs`).

### Standard Library
- **`std.mem`:** replaced legacy slab allocator with a PageMap slab allocator, OS-TLS `ThreadHeap` with owner-only reclamation (8-core allocator scaling up to `836.6 Mops/s`, `7.64x` / `95%` eff in `--memory=off`), proof-guided fast paths, and composable sanitize guards.
- **`std.collections`:** added SIMD SwissTable `MapI64`, generational `Pool` improvements, and outlined container growth.
- **`std.sync`:** added 8-byte `Mutex`/`RWLock` and Vyukov bounded MPMC `Channel`.

### Tests & Benchmarks
- Added unified parallel test runner, binary/pass auditors, C11 differential and profile-guided EMI fuzzers, `ficshc_strict`/JSON/compiler-bomb fuzzers, optimizer red-team & verifier-bypass suites, 26.2 language torture, RA stress, C-ABI interop, ULP math, concurrency/stdlib/toolchain matrix suites, QEMU ARM64, and expanded CI.
- Updated unified 5-release (`v26.1.0.1` → `v26.2.1.0`) 24-workload evolution, toolchain, and MT scaling benchmarks: default `-O2 --memory=fast` reached `0.90x` Clang 23.1 `-O3` (`3.05x` faster than `v26.1.0.1`).

## 26.2.0.2 (2026-12-05)

### Runtime Bug Fixes
- **Fixed `--memory=strict` (and `provenance`/`full`) record-table wraparound past 262,144 tracked allocations (`compiler/mem_rt.fsc`):**
  - Replaced the fixed 64-chunk (`[64]*__FicshRtEnt`) table and wrapping `rec_cnt % rec_cap` allocator with a write-once immutable two-level record directory (`[1024]**__FicshRtEnt` × `[512]*__FicshRtEnt` × `4096` = `2^31` records), preserving lock-free seqlock safety in `__ficsh_rt_ht_check_lf` while keeping `__FicshRtEnt` at 64 bytes.
  - Added Knuth Algorithm R backward-shift hash-table deletion (`__ficsh_rt_ht_del` / `__ficsh_rt_ht_del_slot`) under `__ficsh_rt_lock` and `ht_wbegin`/`ht_wend`, eliminating tombstones and enforcing a strict bijection so two pointers can never alias one tracking record.
  - Added an O(1) intrusive `st == 0` free list (chained via `r.line`) fed by bulk `__ficsh_rt_forget_range` unmaps (which immediately delete hash entries and compact `__ficsh_rt_lrg` in one pass) and by FIFO eviction from a bounded 1,024-entry `st == 3` retired queue (`__ficsh_rt_ret_q`, with O(1) slot cancellation on exact-address revival) used for single heap/mmap unmaps to preserve `"double-free detected (previously freed at line N)"` diagnostics and `__ficsh_rt_on_realloc` init-bitmap transfer.
  - Added OOM dead-record scavenging (`__ficsh_rt_rec_alloc_oom`) preferring retired (`st == 3`) then freed (`st == 2`) records after deleting their hash entries, while never aliasing a live (`st == 1`) record.
  - Eliminated duplicate hash-table probes in `__ficsh_rt_region_alloc` and `__ficsh_rt_on_realloc`, fixed duplicate `__ficsh_rt_lrg` insertion on recycled records, and switched `__ficsh_rt_region_reset` to scan compact `__ficsh_rt_lrg`.

### Tests
- Added `tests/test_strict_record_table.fsc` and `tests/test_strict_record_table.sh` (97 checks wired into `tests/run_all.sh` step 7e) covering the 300,000-`arena_push` repro, live heap records across growth and recycling, exact VA address reuse (both in `ret_q` and post-eviction), 1,000,000 `arena_push` calls across 4 arenas (sequential and simultaneous), multithreaded >262,144-record stress, and leak / double-free / domain-mismatch / use-after-free detection below and above 262,144 records.

## 26.2.0.1 (2026-12-05)

### Compiler Bug Fixes
- **Fixed `-O2`/`-O3`/`-Os` switch-table miscompile (`opt_switch_tables_fn`):** stopped chain lowering from bypassing unrelated `IROp.ConstI` instructions sitting between chain blocks (such as `var g = 7` at the top of an `else` block or a constant call argument ahead of an inlined switch chain) or between `Sub` and `UGt`/`ULe` on range arms. Only the matched test's own single-use case/range-low constants may occupy the bypassed region.
- **Fixed `-O2`/`-O3`/`-Os` constant-edge jump-threading miscompile (`opt_cfg_cleanup_fn`, section 2c):** stopped jump threading from redirecting `Jmp L_join` past unrelated `IROp.ConstI` stores between `L_join` and its branch (such as initializing a local ahead of an inlined `null` check) or past an overwrite of the tested vreg. Also maintained `g_opt_use_cnt` across `LNot`-branch inversion in step 0.
- **Fixed audited `ConstI`-skipping miscompiles in `opt_range_cmp_fn`, `opt_bitmask_or_fn`, and `opt_autovec_reduce_once`:**
  - `opt_range_cmp_fn` and `opt_bitmask_or_fn` now require every skipped `ConstI` to be unused or the matched compare's own single-use constant, and no longer hoist conditional `ConstI` stores above the combined branch.
  - `opt_autovec_reduce_once` now rejects reduction loops containing any `ConstI` in the loop body other than unused constants or the single-use `1` feeding `iv += 1`, preventing loop-body constant assignments from being dropped when the scalar remainder runs zero times.
- **Optimization reporting:** added `switch-tbl / cfg-thr` counts to `--opt-report`.

### Standard Library
- **Added overlap-safe `mem_move_bytes(dst, src, len)` to `std.mem`:** handles `dst < src`, `dst > src`, self-copy, and disjoint ranges with a fast SIMD/chunked path, registered with runtime memory verification (`@writes(len)` / `@reads(len)`) without slowing down `mem_copy_bytes`.
- **Documented `mem_copy_bytes` non-overlapping precondition** in `docs/stdlib.md` and `docs/agent_guide.md`.

### Tests
- Added regression suites covering all fixed optimizer passes (including call-argument and range-arm switch-table variants) and exhaustive `mem_move_bytes` overlap cases across `-O0`, `-O1`, `-O2`, `-O3`, `-Os`, and `-Oz` in both `--memory=fast` and `--memory=strict`.
