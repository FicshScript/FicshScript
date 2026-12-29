# Agent Guide for the FicshScript Repository

For writing FicshScript (`.fsc`; legacy `.fs` still accepted with a warning) programs in general (syntax, types, generics, `std/` signatures, memory verification rules, and pitfalls), read [docs/agent_guide.md](docs/agent_guide.md) first.

For GPU programs, start with [section 9](docs/agent_guide.md#9-gpu-compute), [docs/gpu.md](docs/gpu.md) and the [`std.gpu` API](docs/stdlib.md#stdgpu). Default and `--gpu=auto` builds target **Vulkan 1.4 only**. Name every required native, PTX or older Vulkan image explicitly.

This file covers repository-specific conventions when working on `ficshc`, `std/`, or the test suite.

## Repository Layout

- `compiler/`: Modular self-hosted `ficshc` compiler rooted at `compiler/ficshc.fsc` (182 `.fsc` files across 21 subsystem directories, with `when`-selected OS/CPU shims).
- `std/`: Cross-platform standard library (`os`, `fs`, `dynlib`, `env`, `process`, `io`, `fmt`, `mem`, `collections`, `math`, `sync`, `net`, `result`, `testing`, `gfx`, `gpu`).
- `tests/`: Regression suite (`tests/run_all.sh`, including `tests/test_std_os_layers.sh` for `std.fs`/`dynlib`/`env`/`process`, strict `extern fn` and `std.mem` MRU, and `tests/test_embed_bytes.py`), static/runtime memory tests, fuzzer, cross-target audit, `gpu/` fixtures and Windows/macOS/AMD/NVIDIA CI bundle builders.
- `tools/`: GPU verifiers, simulators and ISA tables. `docs/gpu_support_matrix.json` records evidence levels by target.
- `benchmarks/`: Benchmark suite (`run_evolution_suite.py`, `run_suite.py`, `run_toolchain_bench.py`, `suite/`, `run_benchmarks.sh`, `run_mt_benchmarks.sh`, `fsprof.fsc`, `gpu/`, `run_gpu_benchmarks.py`).
- `scripts/package_release.sh`: Release archive packager for all 5 native host platforms.
- `PREV_RELEASE`: Previous versioned `ficshc` release used by `./build.sh --fetch`.

## Building and Testing

```bash
# Build ficshc from the previous release and verify stage2 == stage3
./build.sh --fetch

# Fast iterative rebuild using the current ./build/ficshc
./build.sh ./build/ficshc

# Run the full 14-step suite including GPU tests
./tests/run_all.sh

# GPU tests only (omit --offline for live runs on available devices)
./tests/run_gpu_tests.sh --offline ./build/ficshc
python3 tests/tools/check_gpu_support_matrix.py

# Cross-compile Windows and macOS CI verification bundles
./tests/build_win64_suite.sh build/win64_ci
./tests/build_macos_suite.sh build/macos_ci
```

Invoking `ficshc` directly on the compiler uses the single-entry module root `compiler/ficshc.fsc` (which selects the matching `host/` OS & CPU shims automatically from `--target`):

```bash
./build/ficshc -O2 --target=x86_64-linux --cpu=baseline --memory=fast compiler/ficshc.fsc -o build/ficshc
```

Compiler subsystem layout (`compiler/`):

```text
compiler/ficshc.fsc       # Single-entry module root (when-selected host shims + pipeline imports)
compiler/core/            # config, mem_io, diag, diag_sink, sha256
compiler/host/            # os_linux_x64, os_linux_arm64, os_win64, os_macos, cpu_x64, cpu_arm64
compiler/lex/             # float_parse, lexer, token_cache
compiler/ir/              # types, ir_defs, ir_builder, ir_symtab, status_set
compiler/frontend/        # modules, attrs_types, const_eval, prescan, resolve, expressions, intrinsics, stmt, enums, sums, status, gpu_check, source_info, archetype, arch_registry (generated)
compiler/audit/           # Static CFG memory, proof, resource/lock, concurrency, GPU, stale-view, closed-ownership and closed-type spatial/init auditor (30 files)
compiler/mem_rt/          # Tiered runtime memory verification & demand synthesis (13 files; Section 5.2)
compiler/opt/             # Architecture-independent IR optimizer passes & driver (23 files)
compiler/ra/              # Target-parameterized register allocator (state, liveness, allocator, efast)
compiler/x64/             # x86-64 encoder, call ABI, codegen, and runtime trampolines (8 files)
compiler/arm64/           # AArch64 encoder, call ABI, codegen, and runtime trampolines (6 files)
compiler/gpu_ir/          # Target variants and limits, device CFG, SSA, inlining, kernel arguments and listings
compiler/gpu_opt/         # Divergence, loops, SSA optimization, structurization, strict checks and verification
compiler/gpu_ra/          # GPU register allocation and verification
compiler/spirv/           # Vulkan SPIR-V lowering, emission and listings
compiler/amdgpu/          # AMD instruction selection, memory model, scheduling, hazards, encoding and ISA tables
compiler/nv_sass/         # NVIDIA targets, SASS instruction selection, register allocation, scheduling, encoders and PTX
compiler/metal/           # Metal AIR bitcode emission & metallib packaging (2 files)
compiler/gpu_pkg/         # Embedded FICSHGPU bundle and artifact output
compiler/emit/            # Native emitters (ELF, PE, Mach-O, DWARF, AMD HSA code objects and NVIDIA cubins)
compiler/driver/          # CLI driver & reporting (main.fsc)
```

Every file under `compiler/` imports the modules whose names it uses (`import core.mem_io`, ...; same-basename modules use the root's aliases, e.g. `import audit.state as audit_state`). A file that calls OS or CPU shim functions repeats the root's `when` chain of `import host.os_*` / `import host.cpu_*`. A new file or a new cross-module use needs its import line: `ficshc` reports a name declared only in a module the file does not import as `'x' is declared in module 'm', which this file does not import; add 'import m'`.

## GPU verification

`--check` stops before device code generation. Use `--gpu-emit-only --gpu-emit-dir=build/art --debug-gpu=verify,report` with the relevant targets for backend changes. Use `tests/gpu/gpu_env.sh` in GPU test scripts. Report skips; set `FICSH_GPU_REQUIRE=tools,lavapipe` (or the actual prerequisites) when a skip should fail. Pass both stdout and stderr to `gpu_vk_val_clean` for Vulkan validation. Keep test-only Vulkan layers under `tests/gpu/vk_layer/` outside the kernel fixture glob.

Distinguish offline verification, simulation, live correctness and timing. A CUDA run with PTX fallback does not establish native SASS execution. Use exact-SM `nvidia:`-only builds for that claim. Link L3/L4 matrix entries to hardware evidence; see [coverage](docs/gpu.md#6-hardware-coverage) and [verification tools](docs/gpu.md#verification-tools).

## Generic Template Check

`compiler/frontend/archetype.fsc` lowers every generic template once with opaque placeholder types as soon as the program has been lowered (before the memory audit, also under `--check`), reports the errors that do not depend on `T`, and rolls back every frontend table. Operations that depend on `T` (arithmetic, bitwise/shift ops, comparisons, literal adaptation, field access, indexing/slicing, dereference, calls through `T`, `for` ranges/collections, compound assignments, and atomics) succeed during the check using a per-check absorbing unknown type (`g_arch_unk`) so checking continues past them; a nonpositive array bound caused by a placeholder leaves the shape unknown and the check continues. Other unhandled `T`-dependent errors can still end the body silently ("partly checked"). `compiler/frontend/arch_registry.fsc` is **generated** (`python3 tests/tools/gen_arch_registry.py`) from every mutable `g_` global in the import closure of `frontend/`; run the generator whenever you add, remove, or retype such a global (a new table needs an entry in the generator's tables first; it refuses to guess), or `tests/archetype/run_archetype.sh` fails. A global missing from the registry is not rolled back and not checked by `--debug-archetype-state`. `tests/archetype/` holds the cases, the differential soundness generator (`gen_t_dependent.py`), the state-hash sweep, and the fault-injection test.

## Source tools

See [Source tools](docs/source_tools.md) for semantic queries, rename, incremental builds and debugging. Run `python3 tests/test_source_tools.py ./build/ficshc` after changes. Keep the default path free of additional per-token or per-IR source metadata. Bump the token cache format prefix when lexical rules or token encodings change.

## Invariants to Preserve

- Zero external compiler, assembler, or linker dependencies in the toolchain build.
- `stage2 == stage3` SHA-256 bit-for-bit fixpoint in both `--memory=fast` and `--memory=off`.
- Baseline ISA purity: no post-SSE3 instructions in x86-64 `--cpu=baseline` or host `ficshc`; strict ARMv8.0-A (no LSE, no `x18`, Cortex-A53 errata 843419 and 835769 mitigations) in AArch64 `--cpu=baseline`.
- Static memory auditor and `--memory=fast` remain default-on across all `-O*` levels; `--memory=verified`, `--memory=strict`, `--memory=provenance`, `--memory=tsan`, `--memory=full`, and `--memory=off` must all pass.
- Preserve all 6 targets (`x86_64-linux`, `aarch64-linux`, `aarch64-android`, `x86_64-windows`, `aarch64-macos`, `x86_64-macos`) and `--shared` (`.so`/`.dylib`).
- Keep FSPL-1.0 license headers intact on source files (and the Section 5.2 Runtime Component notice on `std/` and runtime files). Do not edit `LICENSE.md` or `CLA.md`.
- Commits targeting upstream require `git commit -s` (see [CONTRIBUTING.md](CONTRIBUTING.md)).
