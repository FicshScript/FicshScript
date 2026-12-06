# Changelog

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
