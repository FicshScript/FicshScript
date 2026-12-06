# Changelog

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
