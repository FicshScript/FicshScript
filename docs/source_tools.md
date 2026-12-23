# Source tools

FicshScript resolves names and types while lowering tokens to IR. The optional source tools record selected facts at that point. Ordinary builds retain the existing token and IR formats. The compiler requires no external assembler, linker, debug library or Python runtime. The command-line helper in `tools/ficsh.py` uses the Python 3 standard library.

## Inspect a program

Save this example as `main.fsc`.

```ficshscript
struct Pair { num: i64 }
fn plus(a: i64) -> i64 {
    let y = Pair { num: a }
    return y.num + 1
}
fn main() -> i64 { return plus(3) - 4 }
```

Run commands from the repository root. Supply `--compiler /path/to/ficshc` to use a different binary. Source positions use **one-based lines and byte columns**, including tabs as a single byte. For an imported file, use `path/to/file.fsc:LINE:COLUMN` with the path spelling emitted in the index.

```sh
./build/ficshc --semantic-index main.fsc
python3 tools/ficsh.py definition main.fsc 4:14
python3 tools/ficsh.py references main.fsc 1:15
python3 tools/ficsh.py hover main.fsc 4:12
python3 tools/ficsh.py callers main.fsc 2:4
python3 tools/ficsh.py completion main.fsc 4:5
```

The definition query on `num` points to line 1. The references include the declaration, initializer and read. Hover on `y` reports `Pair`. Callers identifies the direct call from `main`. Completion offers same-file declarations and in-scope local and parameter candidates. It is intended for a position in a successfully checked program. It does not infer members after a dot or complete an unfinished expression.

`--semantic-index` implies `--check`. It streams one JSON object per observation on stdout. Use the process exit code before consuming a result. An unsuccessful check can leave a partial stream. Diagnostics go to stderr unless `--diagnostics=json` is requested.

| Fields | Meaning |
|---|---|
| `kind`, `name` | Declaration category and spelling. A `scope end` observation marks the end of a local binding. |
| `file`, `line`, `col` | Location in the original source. |
| `defFile`, `defLine`, `defCol` | Declaration identity for this compilation. Equal to the occurrence for a definition. |
| `type` | Available for parameters, locals, fields, typed globals and ordinary function declarations. |
| `owner`, `call` | Enclosing function and a marker for call syntax when observed. Indirect calls do not identify a concrete callee. |
| `template` | Placeholder checking produced this observation. |

Instantiations and deferred statements may yield several records for the same occurrence. The helper merges identical query results and rejects ambiguous selections. Use the index for the active build configuration. Disabled `when` branches, files outside the import graph, compiler-generated helpers and external consumers are outside its coverage. Enum variants, generic parameter names, contracts and some intrinsic syntax do not have dedicated bindings.

## Preview and apply a rename

```sh
python3 tools/ficsh.py rename main.fsc 1:15 --name value
python3 tools/ficsh.py rename main.fsc 1:15 --name value --apply
```

The first command previews a unified diff. The second repeats validation and writes the edits. The helper selects occurrences by declaration identity and sends the compiler an edited copy of each affected file with `--overlay PATH COPY`. The original path controls import and embed lookup. Up to 256 overlays can be supplied.

The helper rechecks the edited program and compares recorded references and declarations after adjusting byte columns. It rejects a change that silently captures a different binding even when both versions compile. It refuses linked files, ambiguous selections and the `main` entry point. File replacement is atomic per file, with best-effort rollback on a later write failure. Review the diff and check other targets, public APIs and inactive branches separately. A rename only covers the selected root and configuration.

## Repair a program

```sh
python3 tools/ficsh.py fix main.fsc
python3 tools/ficsh.py fix main.fsc --apply
```

The first command previews a unified diff of the repairs that keep the meaning of the program. The second writes them. The helper makes an edit, checks the program again with the edited copies, and repeats until the compiler suggests nothing more. The errors that are left go to stderr with their notes and help, and the exit code is 1 if there are any. Their positions refer to the edited files.

| Error | Edit |
|---|---|
| A name from a module the file does not import | Adds the `import` |
| `[]const u8` expected, found a string literal; slice expected, found an array | Adds `[..]` |
| A wider number expected | Adds the cast, such as `x as i64` |
| An enum expected, found the number of one of its variants | Writes the variant, such as `Mode.On` |
| `try` or `errdefer` used as a name, which earlier releases allowed | Renames it to `try_` in every loaded file of the project |

Everything else is your decision, so the helper only reports it: a narrowing cast, a dropped `@must_use` result, a `match` without all variants, any error in one instance of a generic function. A keyword is not renamed if a file also seems to use it as one, or if the name belongs to an `extern` or `@export` function. Files in `std/` and linked files are never changed. Only files the root loads for the selected target are seen: repeat the command for other roots and targets.

## Reuse work across runs

```sh
python3 tools/ficsh.py check main.fsc --cache-dir build/source-cache
python3 tools/ficsh.py build main.fsc -o build/app --cache-dir build/source-cache -- -O2 --memory=fast
python3 tools/ficsh.py hover main.fsc 4:12 --cache-dir build/source-cache
./build/ficshc --token-cache build/lex --check --time-passes main.fsc
```

The helper caches successful checks, indexes and single-output native builds separately. Place compiler options after `--`. Supported options include `-I DIR`, `-O0` through `-O3`, `-Os`, `-Oz`, `-g`, `-g1`, `-g2`, `--shared` and the `=` forms of target, CPU, memory, sanitizer and GPU selection. Use `ficshc` directly for commands with additional outputs.

* The result key includes the compiler path and SHA-256, working directory, source argument, output path and options. `--trace-inputs` reports opened paths and failed probes, including earlier import candidates. The helper checks input contents and missing paths, verifies the cached result and replays stderr on a hit. A missing output can be restored. The helper reads embedded payloads to fingerprint them even for cached checks.
* Any changed dependency triggers fresh semantic analysis and memory verification for the program. There is no cross-edit reuse of IR or memory proofs. Within optimization, a caller can skip a summary pass when none of the callees it depends on changed.
* `--tokens` alongside `--cache-dir` enables a separate per-file lexical cache. The native `--token-cache DIR` option works independently. Entries store source bytes, a checksum and relative token data. On reuse the compiler checks the source, restores positions and rebases bracket links. Corrupt or stale entries fall back to lexing. Small files and cold runs can cost more than direct lexing.

Use a private, trusted cache directory. It can contain complete sources, diagnostics and executables. Keep build inputs stable during a run. Use a different native token directory across compiler versions. Delete the directory to reclaim space or force a clean build. Ordinary compiler invocations do not read or populate either cache.

## Debug native code

```sh
./build/ficshc -O0 -g main.fsc -o build/app
gdb -q build/app
```

In GDB, run `break main.fsc:4`, `run`, `print a`, `print y.num` and `bt`. Both values should be `3`. Start the debugger from the compilation directory when the recorded paths are relative.

* `-g1` emits DWARF v4 source lines and function ranges. `-g` and `-g2` also include types and local declarations. The compiler writes ELF sections for Linux and Android, COFF sections for Windows and a `__DWARF` segment in signed Mach-O images for macOS. Use a DWARF-aware debugger. Windows PDB output and separate macOS dSYM bundles are not generated.
* `-O0 -g` provides frame-relative locations for named stack slots. Lexical ranges are approximated from emitted lines. Multiple statements on a single line may be indistinguishable. Optimized builds retain declarations and source types, and omit locations that may be stale. The late inliner records surviving instruction ranges and the innermost origin. Earlier inlining, nested call chains and instructions removed or fused by optimization can limit stepping.
* The mapping covers native host code. GPU listing and device verification flags are documented in [GPU Compute](gpu.md). Default symbol-table settings are unchanged without a debug flag.

## Frontend behavior and measurements

`--time-passes` separates generic placeholder checking and function-pointer specialization, including for `--check`. Generic calls reuse cached body positions and bare type-parameter bindings. Nonpositive bounds caused by a placeholder no longer hide later independent errors. Real instantiations still check the concrete bound.

A simple deferred call with one local argument can reuse three IR instructions with a fresh value register at each exit. Evaluation stays at the exit. Complex statements use token replay. A terminated block can skip redundant fallthrough cleanup once the statement has been checked. Calls are retained in checked modes because their presence affects memory analysis.

After a failed statement, recovery can diagnose independent later statements within the same ordinary function. It stops at uncertain delimiters, unsupported control flow or dependencies on failed declarations. The failed function is discarded. `--max-errors=1` still stops immediately.

Run `python3 tests/test_source_tools.py ./build/ficshc` for coverage. The script checks all six native formats with `llvm-dwarfdump --verify` when installed.
