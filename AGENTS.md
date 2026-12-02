# Agent Guide for the FicshScript Repository

For writing FicshScript (`.fs`) programs in general (syntax, types, generics, `std/` signatures, memory verification rules, and pitfalls), read [docs/agent_guide.md](docs/agent_guide.md) first.

This file covers repository-specific conventions when working on `ficshc`, `std/`, or the test suite.

## Repository Layout

- `compiler/`: Self-hosted `ficshc` compiler (21 `.fs` files per host build: 19 shared files + 1 OS shim + 1 CPU shim).
- `std/`: Cross-platform standard library (`os`, `io`, `fmt`, `mem`, `collections`, `math`, `sync`, `net`, `testing`).
- `tests/`: Regression suite (`tests/run_all.sh`), static/runtime memory tests, fuzzer, cross-target audit, and Windows/macOS CI bundle builders.
- `benchmarks/`: Benchmark suite (`run_benchmarks.sh`, `run_mt_benchmarks.sh`, `fsprof.fs`).
- `scripts/package_release.sh`: Release archive packager for all 5 native host platforms.
- `PREV_RELEASE`: Previous versioned `ficshc` release used by `./build.sh --fetch`.

## Building and Testing

```bash
# Build ficshc from the previous release and verify stage2 == stage3
./build.sh --fetch

# Fast iterative rebuild using the current ./build/ficshc
./build.sh ./build/ficshc

# Run the full 11-step regression and cross-target audit suite
./tests/run_all.sh

# Cross-compile Windows and macOS CI verification bundles
./tests/build_win64_suite.sh build/win64_ci
./tests/build_macos_suite.sh build/macos_ci
```

Compiler source order when invoking `ficshc` directly on `compiler/` (replace the two `host_*.fs` files for non-Linux-x64 hosts):

```text
compiler/common.fs
compiler/host_linux.fs          # or host_linux_arm64.fs / host_win64.fs / host_macos.fs
compiler/host_cpu_x64.fs        # or host_cpu_arm64.fs
compiler/types.fs
compiler/lexer.fs
compiler/ir.fs
compiler/frontend_decl.fs
compiler/frontend_expr.fs
compiler/mem_audit.fs
compiler/mem_rt.fs
compiler/ir_opt.fs
compiler/ra_core.fs
compiler/enc_x64.fs
compiler/backend_x64.fs
compiler/enc_arm64.fs
compiler/backend_arm64.fs
compiler/emit_elf64.fs
compiler/emit_pe64.fs
compiler/sha256.fs
compiler/emit_macho64.fs
compiler/main.fs
```

## Invariants to Preserve

- Zero external compiler, assembler, or linker dependencies in the toolchain build.
- `stage2 == stage3` SHA-256 bit-for-bit fixpoint in both `--memory=fast` and `--memory=off`.
- Baseline ISA purity: no post-SSE3 instructions in x86-64 `--cpu=baseline` or host `ficshc`; strict ARMv8.0-A (no LSE, no `x18`, Cortex-A53 errata 843419 and 835769 mitigations) in AArch64 `--cpu=baseline`.
- Static memory auditor and `--memory=fast` remain default-on across all `-O*` levels; `--memory=strict`, `--memory=provenance`, and `--memory=off` must all pass.
- Preserve all 6 targets (`x86_64-linux`, `aarch64-linux`, `aarch64-android`, `x86_64-windows`, `aarch64-macos`, `x86_64-macos`) and `--shared` (`.so`/`.dylib`).
- Keep FSPL-1.0 license headers intact on source files (and the Section 5.2 Runtime Component notice on `std/` and runtime files). Do not edit `LICENSE.md` or `CLA.md`.
- Commits targeting upstream require `git commit -s` (see [CONTRIBUTING.md](CONTRIBUTING.md)).
