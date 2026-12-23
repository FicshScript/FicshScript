#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Machine-readable diagnostics (--check and --diagnostics=json):
#   1. Accurate line/column spans for consumed expressions, calls, types, fields, enums, modules, assignments, returns
#   2. Lexer errors report accurate opening line and byte column (including multiline unterminated strings)
#   3. --check validates files without main(), runs mem-audit, and never creates -o output files
#   4. Static memory audit errors (with relatedLine and file) and warnings (exit 0) emit valid JSON lines
#   5. Modules found via -I report an openable file path relative to cwd (or absolute)
#   6. Duplicate declarations emit JSON with both locations (relatedFile and relatedLine)
#   7. Missing source files and paths/messages containing quotes or backslashes emit valid JSON
#   8. Several errors per compile: one per failing function body (sorted, deduplicated, exit 1, no output file),
#      the --max-errors cap, --max-errors=1 keeping the single-error behaviour, JSON carrying every error
#   9. Errors inside generic instances name the instantiation chain (text notes / JSON "instantiations");
#      the instantiation-depth limit (64) rejects polymorphic recursion for fns and structs, naming the chain
#  10. Control flow that leaves a defer body (`return`, or `break` / `continue` aimed at a loop outside it) is rejected
#      in every memory tier; loops inside a defer body keep their own `break` / `continue`
#  11. A generic template nothing instantiates is checked where it is written: its errors carry a note (text) / a
#      "placeholder" instantiation entry (JSON) saying it was checked with placeholder types; errors reached through
#      other templates carry the whole chain; T-dependent code is not reported
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

FICSHC="$ROOT/build/ficshc"
TMP="$ROOT/build/diag_tmp"
rm -rf "$TMP"
mkdir -p "$TMP/inc" "$TMP/modtest/lib"

fail() {
    echo "FAIL [diagnostics]: $1"
    [ -f "$TMP/out" ] && echo "--- stdout ---" && cat "$TMP/out"
    [ -f "$TMP/err" ] && echo "--- stderr ---" && cat "$TMP/err"
    exit 1
}

# $TMP/head: the text errors without the source lines and details under them.
headings() { grep -E '^ficshc|^note: in ' "$TMP/err" > "$TMP/head"; }

# Run ficshc --check --diagnostics=json and assert exit code ($1), saving stdout/stderr.
run_check_json() {
    want_rc="$1"; shift
    set +e
    "$FICSHC" --check --diagnostics=json "$@" > "$TMP/out" 2> "$TMP/err"
    rc=$?
    set -e
    [ "$rc" -eq "$want_rc" ] || fail "expected exit $want_rc, got $rc for: $*"
}

# Validate all stdout lines parse as JSON and run a Python check expression over `diags` (list of dicts).
assert_json() {
    label="$1"
    pycheck="$2"
    python3 - "$TMP/out" "$label" "$pycheck" << 'PY' || fail "$label"
import json, sys, os

out_path, label, expr = sys.argv[1], sys.argv[2], sys.argv[3]
with open(out_path, "r", encoding="utf-8") as f:
    raw_lines = f.read().splitlines()

diags = []
for i, line in enumerate(raw_lines, 1):
    try:
        obj = json.loads(line)
    except Exception as e:
        print(f"JSON parse error on line {i} ({label}): {e}: {line!r}", file=sys.stderr)
        sys.exit(1)
    if not isinstance(obj, dict):
        print(f"Expected JSON object on line {i} ({label})", file=sys.stderr)
        sys.exit(1)
    for req in ("severity", "code", "file", "line", "col", "endLine", "endCol", "message"):
        if req not in obj:
            print(f"Missing field {req!r} in {obj}", file=sys.stderr)
            sys.exit(1)
    diags.append(obj)

def span_text(d):
    with open(d["file"], "rb") as sf:
        lines = sf.read().splitlines()
    ln = lines[d["line"] - 1]
    return ln[d["col"] - 1 : d["endCol"] - 1].decode("utf-8")

ns = {"diags": diags, "os": os, "span_text": span_text}
exec(expr, ns)
PY
}

# 1. `return a + nope` as last expression on line 2 -> line 2, col..endCol covers exactly `nope`.
cat > "$TMP/undef_ident.fsc" << 'EOF'
fn f(a: i64) -> i64 {
    return a + nope
}
EOF
run_check_json 1 "$TMP/undef_ident.fsc"
assert_json "undef_ident" '
assert len(diags) == 1
d = diags[0]
assert d["severity"] == "error" and d["code"] == "compile"
assert d["line"] == 2 and d["endLine"] == 2
assert d["col"] == 16 and d["endCol"] == 20, d
assert d.get("near") == "nope"
assert span_text(d) == "nope", span_text(d)
'

# 2. Call to an undefined function `foo(1)` -> covers `foo`.
cat > "$TMP/undef_call.fsc" << 'EOF'
fn f() -> i64 {
    return foo(1)
}
EOF
run_check_json 1 "$TMP/undef_call.fsc"
assert_json "undef_call" '
assert len(diags) == 1
d = diags[0]
assert d["line"] == 2 and d["endLine"] == 2
assert span_text(d) == "foo", (d, span_text(d))
assert d.get("near") == "foo"
'

# 3. Unknown type in a parameter list -> covers the type name, not the `)` after it.
cat > "$TMP/unknown_type.fsc" << 'EOF'
fn f(x: NoSuchType) -> i64 {
    return 0
}
EOF
run_check_json 1 "$TMP/unknown_type.fsc"
assert_json "unknown_type" '
assert len(diags) == 1
d = diags[0]
assert d["line"] == 1 and d["endLine"] == 1
assert span_text(d) == "NoSuchType", (d, span_text(d))
assert d.get("near") == "NoSuchType"
'

# 4. Valid file without main() -> exit 0, no stdout output.
cat > "$TMP/no_main.fsc" << 'EOF'
struct Pair { a: i64, b: i64 }
fn sum_pair(p: Pair) -> i64 {
    return p.a + p.b
}
EOF
run_check_json 0 "$TMP/no_main.fsc"
[ ! -s "$TMP/out" ] || fail "no_main: expected empty stdout"

# 5. --check with -o out -> out is not created.
rm -f "$TMP/should_not_exist"
run_check_json 0 "$TMP/no_main.fsc" -o "$TMP/should_not_exist"
[ ! -e "$TMP/should_not_exist" ] || fail "check_no_output: -o file was created"

# 6. Use after free -> mem_uaf with file and relatedLine.
cat > "$TMP/uaf.fsc" << 'EOF'
extern "libc.so.6" fn malloc(n: i64) -> @alloc *u8
extern "libc.so.6" fn free(@free p: *u8)
fn bad() -> i64 {
    let p = malloc(32)
    free(p)
    p[0] = 1 as u8
    return 0
}
EOF
run_check_json 1 "$TMP/uaf.fsc"
assert_json "uaf" '
uafs = [d for d in diags if d["code"] == "mem_uaf"]
assert len(uafs) >= 1, diags
d = uafs[0]
assert d["severity"] == "error"
assert d["file"].endswith("uaf.fsc"), d
assert os.path.isfile(d["file"]), d
assert d["line"] == 6, d
assert d.get("relatedLine") == 5, d
'

# 6b. Branch-ambiguous memory warning -> severity warning, exit 0.
cat > "$TMP/mem_warn.fsc" << 'EOF'
extern "libc.so.6" fn malloc(n: i64) -> @alloc *u8
extern "libc.so.6" fn free(@free p: *u8)
fn maybe_leak(cond: bool) -> i64 {
    let p = malloc(32)
    if cond { free(p) }
    return 0
}
EOF
run_check_json 0 "$TMP/mem_warn.fsc"
assert_json "mem_warn" '
assert len(diags) >= 1, diags
assert any(d["severity"] == "warning" and d["code"] == "mem_leak" and os.path.isfile(d["file"]) for d in diags), diags
'

# 7. Error inside a module found through -I -> file can be opened from working directory.
cat > "$TMP/inc/helper.fsc" << 'EOF'
fn h() -> i64 {
    return missing_in_helper
}
EOF
cat > "$TMP/inc_main.fsc" << 'EOF'
import helper
fn main() -> i64 { return h() }
EOF
(
    cd "$TMP"
    set +e
    "$FICSHC" --check --diagnostics=json -I inc inc_main.fsc > "$TMP/out" 2> "$TMP/err"
    rc=$?
    set -e
    [ "$rc" -eq 1 ] || fail "inc_module: expected exit 1, got $rc"
    python3 - "$TMP/out" << 'PY' || fail "inc_module json check"
import json, os, sys
with open(sys.argv[1], "r", encoding="utf-8") as f:
    d = json.loads(f.read().strip())
assert d["file"] == "inc/helper.fsc", d
assert os.path.isfile(d["file"]), f"cannot open {d['file']} from cwd {os.getcwd()}"
assert d["line"] == 2, d
assert d.get("near") == "missing_in_helper", d
PY
)

# 7b. Memory audit error inside a module found through -I -> file is openable from cwd.
cat > "$TMP/inc/uaf_mod.fsc" << 'EOF'
extern "libc.so.6" fn malloc(n: i64) -> @alloc *u8
extern "libc.so.6" fn free(@free p: *u8)
fn bad_mod() -> i64 {
    let p = malloc(16)
    free(p)
    p[0] = 2 as u8
    return 0
}
EOF
cat > "$TMP/inc_uaf_main.fsc" << 'EOF'
import uaf_mod
fn main() -> i64 { return bad_mod() }
EOF
(
    cd "$TMP"
    set +e
    "$FICSHC" --check --diagnostics=json -I inc inc_uaf_main.fsc > "$TMP/out" 2> "$TMP/err"
    rc=$?
    set -e
    [ "$rc" -eq 1 ] || fail "inc_uaf_module: expected exit 1, got $rc"
    python3 - "$TMP/out" << 'PY' || fail "inc_uaf_module json check"
import json, os, sys
with open(sys.argv[1], "r", encoding="utf-8") as f:
    diags = [json.loads(l) for l in f.read().splitlines() if l.strip()]
uafs = [d for d in diags if d["code"] == "mem_uaf"]
assert len(uafs) >= 1, diags
assert uafs[0]["file"] == "inc/uaf_mod.fsc", uafs[0]
assert os.path.isfile(uafs[0]["file"]), uafs[0]
assert uafs[0]["line"] == 6 and uafs[0].get("relatedLine") == 5, uafs[0]
PY
)

# 8. Unterminated string on line 2 of 5 -> line 2, col at opening quote.
cat > "$TMP/unterm_str.fsc" << 'EOF'
fn f() -> i64 {
    let s = "unterminated
    line 3
    line 4
    return 0
}
EOF
run_check_json 1 "$TMP/unterm_str.fsc"
assert_json "unterm_str" '
assert len(diags) == 1
d = diags[0]
assert d["line"] == 2 and d["endLine"] == 2, d
assert d["col"] == 13 and d["endCol"] == 14, d
assert span_text(d) == "\"", span_text(d)
'

# 9. Duplicate function -> JSON with both locations (file/line/col and relatedFile/relatedLine).
cat > "$TMP/dup_fn.fsc" << 'EOF'
fn foo() -> i64 { return 1 }
fn foo() -> i64 { return 2 }
EOF
run_check_json 1 "$TMP/dup_fn.fsc"
assert_json "dup_fn" '
assert len(diags) == 1
d = diags[0]
assert d["severity"] == "error" and d["code"] == "compile"
assert d["line"] == 2 and d["endLine"] == 2, d
assert span_text(d) == "foo", (d, span_text(d))
assert d.get("relatedLine") == 1, d
assert d.get("relatedFile") == d["file"], d
'

# 10. Message / near / path containing `"` or `\` -> every output line parses as valid JSON.
QUOTED_FILE="$TMP/bad\"name\\file.fsc"
cat > "$QUOTED_FILE" << 'EOF'
fn f() -> i64 {
    asm { "bad\"\\op" }
    return 0
}
EOF
run_check_json 1 "$QUOTED_FILE"
assert_json "quoted_path_and_near" '
assert len(diags) == 1
d = diags[0]
assert "\"" in d["file"] and "\\" in d["file"], d
assert d["line"] == 2, d
assert "\"" in d.get("near", "") and "\\" in d.get("near", ""), d
'

# 10b. Missing source file with `"` and `\` in path -> valid JSON error.
run_check_json 1 "$TMP/no\"such\\source.fsc"
assert_json "missing_source_file" '
assert len(diags) == 1
d = diags[0]
assert d["severity"] == "error" and d["code"] == "compile"
assert d["line"] == 0 and d["col"] == 0
assert "\"" in d["file"] and "\\" in d["file"], d
assert "cannot open source file" in d["message"], d
'

# 11. Lexer columns (hex, binary, char, unexpected char) and missing import span.
cat > "$TMP/bad_hex.fsc" << 'EOF'
fn f() -> i64 {
    return 0x
}
EOF
run_check_json 1 "$TMP/bad_hex.fsc"
assert_json "bad_hex" '
d = diags[0]
assert d["line"] == 2 and d["col"] == 12 and d["endCol"] == 14, d
assert span_text(d) == "0x", span_text(d)
'

cat > "$TMP/bad_char.fsc" << 'EOF'
fn f() -> i64 {
    let x = $
}
EOF
run_check_json 1 "$TMP/bad_char.fsc"
assert_json "bad_char" '
d = diags[0]
assert d["line"] == 2 and d["col"] == 13 and d["endCol"] == 14, d
assert span_text(d) == "$", span_text(d)
'

cat > "$TMP/bad_import.fsc" << 'EOF'
import missing.mod.path
fn f() -> i64 { return 0 }
EOF
run_check_json 1 "$TMP/bad_import.fsc"
assert_json "bad_import" '
d = diags[0]
assert d["line"] == 1 and d["endLine"] == 1, d
assert span_text(d) == "missing.mod.path", (d, span_text(d))
assert d.get("near") == "missing/mod/path.fsc", d
'

# 12. Remaining misplaced semantic errors: struct field, enum variant, imported mod symbol/fn,
#     call arg type mismatch, wrong arg count, assignment type mismatch, return type mismatch, missing return.
cat > "$TMP/bad_field.fsc" << 'EOF'
struct S { a: i64 }
fn f(s: S) -> i64 {
    return s.nope
}
EOF
run_check_json 1 "$TMP/bad_field.fsc"
assert_json "bad_field" '
d = diags[0]
assert d["line"] == 3 and span_text(d) == "nope", (d, span_text(d))
'

cat > "$TMP/bad_enum.fsc" << 'EOF'
enum Color { Red, Blue }
fn f() -> i64 {
    return Color.Green
}
EOF
run_check_json 1 "$TMP/bad_enum.fsc"
assert_json "bad_enum" '
d = diags[0]
assert d["line"] == 3 and span_text(d) == "Green", (d, span_text(d))
'

cat > "$TMP/modtest/lib/m.fsc" << 'EOF'
fn ok() -> i64 { return 1 }
EOF
cat > "$TMP/modtest/bad_mod_fn.fsc" << 'EOF'
import lib.m as m
fn f() -> i64 {
    return m.nope(1)
}
EOF
run_check_json 1 -I "$TMP/modtest" "$TMP/modtest/bad_mod_fn.fsc"
assert_json "bad_mod_fn" '
d = diags[0]
assert d["line"] == 3 and span_text(d) == "nope", (d, span_text(d))
'

cat > "$TMP/modtest/bad_mod_sym.fsc" << 'EOF'
import lib.m as m
fn f() -> i64 {
    return m.missing_const
}
EOF
run_check_json 1 -I "$TMP/modtest" "$TMP/modtest/bad_mod_sym.fsc"
assert_json "bad_mod_sym" '
d = diags[0]
assert d["line"] == 3 and span_text(d) == "missing_const", (d, span_text(d))
'

cat > "$TMP/bad_arg_type.fsc" << 'EOF'
fn add(a: i64, b: *u8) -> i64 { return a }
fn f() -> i64 {
    return add(1, 2)
}
EOF
run_check_json 1 "$TMP/bad_arg_type.fsc"
assert_json "bad_arg_type" '
d = diags[0]
assert d["line"] == 3 and span_text(d) == "2", (d, span_text(d))
'

cat > "$TMP/bad_arg_cnt.fsc" << 'EOF'
fn add(a: i64, b: i64) -> i64 { return a + b }
fn f() -> i64 {
    return add(1)
}
EOF
run_check_json 1 "$TMP/bad_arg_cnt.fsc"
assert_json "bad_arg_cnt" '
d = diags[0]
assert d["line"] == 3 and span_text(d) == "add(1)", (d, span_text(d))
'

cat > "$TMP/bad_assign.fsc" << 'EOF'
fn f() -> i64 {
    var x: *u8 = null
    x = 42
    return 0
}
EOF
run_check_json 1 "$TMP/bad_assign.fsc"
assert_json "bad_assign" '
d = diags[0]
assert d["line"] == 3 and span_text(d) == "42", (d, span_text(d))
'

cat > "$TMP/bad_return.fsc" << 'EOF'
fn f() -> *u8 {
    return 42
}
EOF
run_check_json 1 "$TMP/bad_return.fsc"
assert_json "bad_return" '
d = diags[0]
assert d["line"] == 2 and span_text(d) == "42", (d, span_text(d))
'

cat > "$TMP/missing_ret.fsc" << 'EOF'
fn f(x: i64) -> i64 {
    if x > 0 { return 1 }
}
EOF
run_check_json 1 "$TMP/missing_ret.fsc"
assert_json "missing_ret" '
d = diags[0]
assert d["file"].endswith("missing_ret.fsc"), d
assert d["line"] == 3 and span_text(d) == "}", (d, span_text(d))
'

# 13. Several errors per compile. These functions each have one error. The sink sorts and folds them.
cat > "$TMP/multi.fsc" << 'EOF'
fn a() -> i64 { return nope1 }
fn ok() -> i64 { return 1 }
fn b() -> i64 {
    var x: *u8 = null
    x = 42
    return 0
}
fn c() -> i64 { return foo(1) }
fn main() -> i64 { return ok() }
EOF
run_check_json 1 "$TMP/multi.fsc"
assert_json "multi_error" '
assert len(diags) == 3, diags
assert [d["line"] for d in diags] == [1, 5, 8], diags
assert [span_text(d) for d in diags] == ["nope1", "42", "foo"], diags
assert all(d["severity"] == "error" and d["code"] == "compile" for d in diags), diags
'
grep -q "ficshc: 3 error(s)" "$TMP/err" && fail "multi_error: no summary expected with --diagnostics=json"
set +e
"$FICSHC" --check "$TMP/multi.fsc" > "$TMP/out" 2> "$TMP/err"
rc=$?
set -e
[ "$rc" -eq 1 ] || fail "multi_error text: expected exit 1, got $rc"
[ "$(grep -c '^ficshc error \[' "$TMP/err")" -eq 3 ] || fail "multi_error text: expected 3 error lines"
grep -q '^ficshc: 3 error(s)$' "$TMP/err" || fail "multi_error text: missing '3 error(s)' summary"

# A compile with errors exits 1 and writes no output file.
rm -f "$TMP/multi.out"
set +e
"$FICSHC" "$TMP/multi.fsc" -o "$TMP/multi.out" > "$TMP/out" 2> "$TMP/err"
rc=$?
set -e
[ "$rc" -eq 1 ] || fail "multi_error -o: expected exit 1, got $rc"
[ ! -e "$TMP/multi.out" ] || fail "multi_error -o: output file written despite errors"

# --max-errors=1 reports exactly the first error (no recovery, no summary line) and it is the one the default run sorts first.
set +e
"$FICSHC" --check --max-errors=1 "$TMP/multi.fsc" > "$TMP/out" 2> "$TMP/err"
rc=$?
set -e
headings
[ "$rc" -eq 1 ] || fail "max-errors=1: expected exit 1, got $rc"
[ "$(wc -l < "$TMP/head")" -eq 1 ] || fail "max-errors=1: expected exactly one diagnostic line"
grep -q 'multi.fsc:1:24\]: undefined identifier (near .nope1.)' "$TMP/err" || fail "max-errors=1: wrong first error"
run_check_json 1 --max-errors=1 "$TMP/multi.fsc"
assert_json "max_errors_1" '
assert len(diags) == 1 and diags[0]["line"] == 1 and span_text(diags[0]) == "nope1", diags
'

# Two different errors on one line (different columns) do not fold.
cat > "$TMP/sameline.fsc" << 'EOF'
fn a() -> i64 { return n1 } fn b() -> i64 { return n2 }
fn main() -> i64 { return 0 }
EOF
run_check_json 1 "$TMP/sameline.fsc"
assert_json "same_line" '
assert len(diags) == 2, diags
assert [d["line"] for d in diags] == [1, 1] and [d["col"] for d in diags] == [24, 52], diags
assert [span_text(d) for d in diags] == ["n1", "n2"], diags
'

# One error inside a generic body reported once, however many instantiations hit it.
cat > "$TMP/gen_err.fsc" << 'EOF'
fn id[T](x: T) -> T { return x + undefined_name }
fn f() -> i64 { return id[i64](1) + id[i64](2) }
fn g() -> i64 { return id[u8](1) as i64 }
fn main() -> i64 { return f() + g() }
EOF
run_check_json 1 "$TMP/gen_err.fsc"
assert_json "generic_fold" '
assert len(diags) == 1, diags
assert diags[0]["line"] == 1 and span_text(diags[0]) == "undefined_name", diags
'

# The --max-errors cap: 30 failing functions, default limit 20, explicit limits, 0 = unlimited.
python3 - "$TMP/many.fsc" << 'PY'
import sys
lines = ["fn e%d() -> i64 { return bad%d }" % (i, i) for i in range(30)]
lines.append("fn main() -> i64 { return 0 }")
open(sys.argv[1], "w").write("\n".join(lines) + "\n")
PY
run_check_json 1 "$TMP/many.fsc"
assert_json "cap_default" '
errs = [d for d in diags if d["severity"] == "error"]
notes = [d for d in diags if d["severity"] == "note"]
assert len(errs) == 20, len(errs)
assert [d["line"] for d in errs] == list(range(1, 21)), [d["line"] for d in errs]
assert len(notes) == 1 and notes[0]["code"] == "too_many_errors" and diags[-1] is notes[0], notes
'
run_check_json 1 --max-errors=3 "$TMP/many.fsc"
assert_json "cap_3" '
errs = [d for d in diags if d["severity"] == "error"]
assert [d["line"] for d in errs] == [1, 2, 3], errs
assert diags[-1]["code"] == "too_many_errors", diags
'
run_check_json 1 --max-errors=0 "$TMP/many.fsc"
assert_json "cap_unlimited" '
assert len(diags) == 30 and all(d["severity"] == "error" for d in diags), len(diags)
'
set +e
"$FICSHC" --check "$TMP/many.fsc" > "$TMP/out" 2> "$TMP/err"
rc=$?
set -e
[ "$rc" -eq 1 ] || fail "cap text: expected exit 1, got $rc"
[ "$(grep -c '^ficshc error \[' "$TMP/err")" -eq 20 ] || fail "cap text: expected 20 error lines"
grep -q '^ficshc: 20 error(s) (stopped at the --max-errors limit)$' "$TMP/err" || fail "cap text: missing limit summary"
set +e
"$FICSHC" --check --max-errors=abc "$TMP/many.fsc" > "$TMP/out" 2> "$TMP/err"
rc=$?
set -e
[ "$rc" -eq 1 ] || fail "bad --max-errors value: expected exit 1, got $rc"
grep -q 'invalid --max-errors value' "$TMP/err" || fail "bad --max-errors value: missing message"

# Errors outside function bodies stay fatal: pending diagnostics are flushed first, then the compile stops.
cat > "$TMP/fatal_decl.fsc" << 'EOF'
fn a() -> i64 { return nope1 }
fn b() -> Missing { return 0 }
fn main() -> i64 { return 0 }
EOF
run_check_json 1 "$TMP/fatal_decl.fsc"
assert_json "fatal_decl" '
assert len(diags) == 1 and diags[0]["line"] == 2 and span_text(diags[0]) == "Missing", diags
'

# 14. Every std/*.fsc file checks clean on its own.
for sf in "$ROOT"/std/*.fsc; do
    run_check_json 0 -I "$ROOT" "$sf"
done

# 15. Errors inside generic instances name the instantiations that led there (innermost first), as `note:`
#     lines in text mode and as an "instantiations" array in JSON mode; the error itself is unchanged.
cat > "$TMP/inst_notes.fsc" << 'EOF'
struct Pt { x: i64 }
fn inner[T](x: T) -> T {
    return x.nofield
}
fn outer[T](x: T) -> T {
    return inner(x)
}
fn main() -> i64 {
    var p: Pt
    p.x = 1
    let q = outer[Pt](p)
    return 0
}
EOF
run_check_json 1 "$TMP/inst_notes.fsc"
assert_json "inst_notes_json" '
assert len(diags) == 1
d = diags[0]
assert d["line"] == 3 and span_text(d) == "nofield", (d, span_text(d))
assert d["message"] == "unknown struct field", d
ins = d["instantiations"]
assert [(i["name"], i["line"]) for i in ins] == [("inner[Pt]", 6), ("outer[Pt]", 11)], ins
assert all(i["file"].endswith("inst_notes.fsc") for i in ins), ins
'
set +e
"$FICSHC" --check "$TMP/inst_notes.fsc" > "$TMP/out" 2> "$TMP/err"
rc=$?
set -e
headings
[ "$rc" -eq 1 ] || fail "inst_notes text: expected exit 1, got $rc"
[ "$(wc -l < "$TMP/head")" -eq 3 ] || fail "inst_notes text: expected 3 stderr lines"
sed -n 1p "$TMP/head" | grep -q 'inst_notes.fsc:3:14\]: unknown struct field (near .nofield.)$' || fail "inst_notes text: error line changed"
sed -n 2p "$TMP/head" | grep -q '^note: in instantiation of inner\[Pt\] requested at .*inst_notes.fsc:6$' || fail "inst_notes text: first note"
sed -n 3p "$TMP/head" | grep -q '^note: in instantiation of outer\[Pt\] requested at .*inst_notes.fsc:11$' || fail "inst_notes text: second note"

# Errors outside any instance carry no notes and no "instantiations" field.
run_check_json 1 "$TMP/undef_ident.fsc"
assert_json "no_inst_field" '
assert "instantiations" not in diags[0], diags[0]
'

# An error in a generic struct body names that instance too.
cat > "$TMP/inst_struct_body.fsc" << 'EOF'
struct Bad[T] { v: T, w: NoSuch }
fn main() -> i64 {
    var b: Bad[i64]
    return 0
}
EOF
run_check_json 1 "$TMP/inst_struct_body.fsc"
assert_json "inst_struct_body" '
d = diags[0]
assert d["line"] == 1 and span_text(d) == "NoSuch", (d, span_text(d))
assert [(i["name"], i["line"]) for i in d["instantiations"]] == [("Bad[i64]", 3)], d
'

# ... and so does an error in a generic fn signature.
cat > "$TMP/inst_fn_sig.fsc" << 'EOF'
fn sigbad[T](x: T) -> Nope[T] { return x }
fn main() -> i64 {
    return sigbad(1)
}
EOF
run_check_json 1 "$TMP/inst_fn_sig.fsc"
assert_json "inst_fn_sig" '
d = diags[0]
assert d["line"] == 1 and span_text(d) == "Nope", (d, span_text(d))
assert [(i["name"], i["line"]) for i in d["instantiations"]] == [("sigbad[i64]", 3)], d
'

# With several errors in one compile, only the error raised inside an instance carries its notes.
cat > "$TMP/inst_multi.fsc" << 'EOF'
fn bad_a() -> i64 { return nope_a }
fn wrap[T](x: T) -> T { return x + nope_t }
fn outer[T](x: T) -> T { return wrap(x) }
fn bad_b() -> i64 { return nope_b }
fn main() -> i64 {
    let q = outer(3)
    return bad_a() + bad_b() + q
}
EOF
run_check_json 1 "$TMP/inst_multi.fsc"
assert_json "inst_multi" '
assert [d.get("near") for d in diags] == ["nope_a", "nope_b", "nope_t"], diags
assert "instantiations" not in diags[0] and "instantiations" not in diags[1], diags
assert [(i["name"], i["line"]) for i in diags[2]["instantiations"]] == [("wrap[i64]", 3), ("outer[i64]", 6)], diags[2]
'
set +e
"$FICSHC" --check "$TMP/inst_multi.fsc" > "$TMP/out" 2> "$TMP/err"
set -e
headings
[ "$(grep -c '^note: ' "$TMP/head")" -eq 2 ] || fail "inst_multi text: expected exactly 2 notes"
sed -n 4p "$TMP/head" | grep -q '^note: in instantiation of wrap\[i64\] requested at .*inst_multi.fsc:3$' || fail "inst_multi text: notes must follow the instance error"

# A `defer` body is replayed inside the instance at every exit: an error in it carries the instance's chain, once
# however many exits replay it, and an instance requested from a replayed defer body is parented by the instance
# whose body the defer sits in.
cat > "$TMP/inst_defer.fsc" << 'EOF'
fn inner[T](x: T) -> T {
    defer { let bad: i64 = undef_in_defer }
    if x == x { return x }
    return x
}
fn outer[T](x: T) -> T {
    defer { let r = inner(x) }
    return x
}
fn main() -> i64 {
    let a: i32 = outer(1i32)
    return a as i64
}
EOF
run_check_json 1 "$TMP/inst_defer.fsc"
assert_json "inst_defer" '
assert len(diags) == 1, diags
d = diags[0]
assert d["line"] == 2 and span_text(d) == "undef_in_defer", (d, span_text(d))
assert [(i["name"], i["line"]) for i in d["instantiations"]] == [("inner[i32]", 7), ("outer[i32]", 11)], d
'

# 16. Generic instantiation depth limit (64): polymorphic recursion is a compile error that names the chain,
#     quickly, for fns and for structs; a never-instantiated polymorphically recursive template still compiles.
cat > "$TMP/polyrec_fn.fsc" << 'EOF'
fn deep[T](x: T, n: i64) -> i64 {
    if n == 0 { return 0 }
    var y = x
    return deep(&y, n - 1)
}
fn main() -> i64 { return deep(1, 3) }
EOF
cat > "$TMP/polyrec_struct.fsc" << 'EOF'
struct Box[T] { v: T }
struct W[T] { p: *W[Box[T]] }
fn main() -> i64 {
    var w: W[i64]
    return 0
}
EOF
cat > "$TMP/polyrec_unused.fsc" << 'EOF'
struct Box[T] { v: T }
struct W[T] { p: *W[Box[T]] }
fn deep[T](x: T, n: i64) -> i64 {
    if n == 0 { return 0 }
    var y = x
    return deep(&y, n - 1)
}
fn main() -> i64 { return 0 }
EOF
for f in polyrec_fn polyrec_struct; do
    set +e
    timeout 10 "$FICSHC" --check "$TMP/$f.fsc" > "$TMP/out" 2> "$TMP/err"
    rc=$?
    set -e
    [ "$rc" -eq 1 ] || fail "$f: expected exit 1 (depth error), got $rc"
    grep -q 'generic instantiation depth limit (64) exceeded: ' "$TMP/err" || fail "$f: depth error message"
    [ "$(grep -c "^note: in instantiation of .* requested at .*$f.fsc:[0-9]*\$" "$TMP/err")" -ge 6 ] || fail "$f: notes with file:line"
done
set +e
timeout 10 "$FICSHC" --check "$TMP/polyrec_fn.fsc" 2> "$TMP/err" > "$TMP/out"
set -e
grep -q 'exceeded: deep\[i64\] -> deep\[\*i64\] -> deep\[\*\*i64\] -> \.\.\. ' "$TMP/err" || fail "polyrec_fn: chain should start deep[i64] -> deep[*i64] -> deep[**i64]"
# Templates nothing instantiates are checked with placeholder types, so the same recursion is found there, once
# per template, still quickly.
set +e
timeout 5 "$FICSHC" --check "$TMP/polyrec_unused.fsc" > "$TMP/out" 2> "$TMP/err"
rc=$?
set -e
[ "$rc" -eq 1 ] || fail "polyrec_unused: expected exit 1 (depth errors, no hang), got $rc"
[ "$(grep -c 'generic instantiation depth limit (64) exceeded: ' "$TMP/err")" -eq 2 ] || fail "polyrec_unused: expected one depth error per template"
grep -q '^note: in generic template W\[T\], checked with placeholder types, declared at .*polyrec_unused.fsc:2$' "$TMP/err" || fail "polyrec_unused: struct template note"
grep -q '^note: in generic template deep\[T\], checked with placeholder types, declared at .*polyrec_unused.fsc:3$' "$TMP/err" || fail "polyrec_unused: fn template note"

# Depth counts nested instances: a chain of 64 distinct generic fns compiles, 65 does not.
for n in 64 65; do
    python3 - "$n" > "$TMP/chain$n.fsc" << 'PY'
import sys
n = int(sys.argv[1])
for i in range(1, n):
    print(f"fn f{i}[T](x: T) -> T {{ return f{i+1}(x) }}")
print(f"fn f{n}[T](x: T) -> T {{ return x }}")
print("fn main() -> i64 { return f1(7) }")
PY
done
run_check_json 0 "$TMP/chain64.fsc"
run_check_json 1 "$TMP/chain65.fsc"
assert_json "chain65_depth" '
d = diags[0]
assert d["message"].startswith("generic instantiation depth limit (64) exceeded: f1[i64] -> f2[i64] -> f3[i64] -> ... "), d["message"]
assert d["message"].endswith("f63[i64] -> f64[i64] -> f65[i64]"), d["message"]
assert len(d["instantiations"]) == 64, len(d["instantiations"])
assert d["instantiations"][0]["name"] == "f64[i64]" and d["instantiations"][-1]["name"] == "f1[i64]"
assert d["instantiations"][0]["line"] == 63 and d["instantiations"][-1]["line"] == 66, d["instantiations"][::63]
'

# 17. Generic templates are checked where they are written, with placeholder types, even when nothing instantiates
#     them. The error is the one the author would get from an instance; the note says it was a placeholder check.
cat > "$TMP/arch_unused.fsc" << 'EOF'
fn helper[T](x: T) -> T { return x }
fn broken[T](x: T) -> T {
    let y = helper(x)
    return y + nope_name
}
fn main() -> i64 { return 0 }
EOF
run_check_json 1 "$TMP/arch_unused.fsc"
assert_json "arch_unused" '
assert len(diags) == 1
d = diags[0]
assert d["line"] == 4 and span_text(d) == "nope_name", (d, span_text(d))
assert d["message"] == "undefined identifier", d
assert d["instantiations"] == [{"name": "broken[T]", "file": d["file"], "line": 2, "placeholder": True}], d
'
set +e
"$FICSHC" --check "$TMP/arch_unused.fsc" > "$TMP/out" 2> "$TMP/err"
rc=$?
set -e
headings
[ "$rc" -eq 1 ] || fail "arch_unused text: expected exit 1, got $rc"
[ "$(wc -l < "$TMP/head")" -eq 2 ] || fail "arch_unused text: expected 2 stderr lines"
sed -n 1p "$TMP/head" | grep -q 'arch_unused.fsc:4:16\]: undefined identifier (near .nope_name.)$' || fail "arch_unused text: error line"
sed -n 2p "$TMP/head" | grep -q '^note: in generic template broken\[T\], checked with placeholder types, declared at .*arch_unused.fsc:2$' || fail "arch_unused text: note"
# No output file when the check fails, in a plain compile.
rm -f "$TMP/arch_unused.bin"
set +e
"$FICSHC" "$TMP/arch_unused.fsc" -o "$TMP/arch_unused.bin" > /dev/null 2>&1
rc=$?
set -e
[ "$rc" -eq 1 ] && [ ! -e "$TMP/arch_unused.bin" ] || fail "arch_unused: a failed template check must not write the output (exit $rc)"

# A template reached through other templates: the chain runs from the broken one out to the template whose check
# reached it, and only that outermost entry carries the placeholder flag in JSON.
cat > "$TMP/arch_chain.fsc" << 'EOF'
fn top[T](x: T) -> T { return mid(x) }
fn mid[T](x: T) -> T { return leaf(x) }
fn leaf[T](x: T) -> T {
    let z: i64 = undefined_in_leaf
    return x
}
fn main() -> i64 { return 0 }
EOF
run_check_json 1 "$TMP/arch_chain.fsc"
assert_json "arch_chain" '
assert len(diags) == 1, diags
d = diags[0]
assert d["line"] == 4 and span_text(d) == "undefined_in_leaf", (d, span_text(d))
ins = d["instantiations"]
assert [(i["name"], i["line"], i.get("placeholder", False)) for i in ins] == [("leaf[T]", 2, False), ("mid[T]", 1, False), ("top[T]", 1, True)], ins
'
set +e
"$FICSHC" --check "$TMP/arch_chain.fsc" > "$TMP/out" 2> "$TMP/err"
set -e
headings
sed -n 2p "$TMP/head" | grep -q '^note: in instantiation of leaf\[T\] requested at .*arch_chain.fsc:2$' || fail "arch_chain text: first note"
sed -n 3p "$TMP/head" | grep -q '^note: in instantiation of mid\[T\] requested at .*arch_chain.fsc:1$' || fail "arch_chain text: second note"
sed -n 4p "$TMP/head" | grep -q '^note: in generic template top\[T\], checked with placeholder types, declared at .*arch_chain.fsc:1$' || fail "arch_chain text: placeholder note"

# T-dependent code is not an error: arithmetic, a comparison and a field through T in templates that no instance
# reaches, and the same templates used with types for which they work.
cat > "$TMP/arch_tdep.fsc" << 'EOF'
struct Counter { count: i64 }
fn bigger[T](a: T, b: T) -> T {
    if a > b { return a }
    return b
}
fn field_of[T](p: *T) -> i64 { return p[0].count }
fn never[T](a: T) -> T { return a * a - a }
fn main() -> i64 {
    var c: Counter
    c.count = 2
    return bigger(1, 2) - field_of(&c)
}
EOF
run_check_json 0 "$TMP/arch_tdep.fsc"

# A broken generic struct nothing instantiates, and a body that does not parse.
cat > "$TMP/arch_struct.fsc" << 'EOF'
struct Node[T] { v: T, tag: Missing }
fn never_used[T](x: T) -> T { let = = ; }
fn main() -> i64 { return 0 }
EOF
run_check_json 1 "$TMP/arch_struct.fsc"
assert_json "arch_struct" '
got = [(d["line"], d["message"][:21], d["instantiations"][-1]["name"], d["instantiations"][-1]["placeholder"]) for d in diags]
assert got == [(1, "unknown type name", "Node[T]", True), (2, "expected a name after", "never_used[T]", True)], got
'

# 18. U8: control flow cannot leave a defer body. `return` anywhere in a defer body, and `break` / `continue` whose
#     loop is not inside the same body, are compile errors in every tier (a static rejection, so `--memory=off`
#     has no check to run). A loop that starts inside the body keeps its own `break` / `continue`.
cat > "$TMP/u8_return.fsc" << 'EOF'
fn f(n: i64) -> i64 {
    defer { if n > 0 { return 7 } }
    return 1
}
fn main() -> i64 { return f(0) }
EOF
cat > "$TMP/u8_break.fsc" << 'EOF'
fn main() -> i64 {
    var i: i64 = 0
    while i < 3 {
        defer { break }
        i += 1
    }
    return i
}
EOF
cat > "$TMP/u8_continue_after_loop.fsc" << 'EOF'
fn main() -> i64 {
    var t: i64 = 0
    for k in 0..3 {
        defer {
            for q in 0..2 { t += q }
            continue
        }
        t += 10
    }
    return t
}
EOF
cat > "$TMP/u8_return_in_inner_loop.fsc" << 'EOF'
fn f(n: i64) -> i64 {
    defer { while n > 0 { return 1 } }
    return n
}
fn main() -> i64 { return f(0) }
EOF
cat > "$TMP/u8_single_stmt.fsc" << 'EOF'
fn f(n: i64) -> i64 {
    defer return 7
    return n
}
fn main() -> i64 { return f(0) }
EOF
cat > "$TMP/u8_ok.fsc" << 'EOF'
var g: i64 = 0
fn f(n: i64) -> i64 {
    defer {
        var i: i64 = 0
        while i < 10 { if i == n { break } i += 1 }
        for j in 0..(n + 3) { if j == 2 { continue } g += j }
        loop { g += 1; break }
        g += i
    }
    return n
}
fn main() -> i64 {
    var t: i64 = 0
    for k in 0..3 {
        defer { t += 1 }
        if k == 1 { continue }
        t += 10
    }
    return (f(4) + t + g) & 127
}
EOF
# Loop headers that hold a struct literal (its `{` is not the loop body) or a bracketed index. The rule is decided
# by the loop stack while the deferred body is lowered, not by looking at the tokens, so these are accepted ...
cat > "$TMP/u8_hdr_ok.fsc" << 'EOF'
struct Cfg { n: i64 }
var g: i64 = 0
fn f(n: i64) -> i64 {
    let tab: [4]i64 = [1, 2, 3, 4]
    defer {
        var t: i64 = 0
        while t < Cfg { n: 5 }.n {
            t += 1
            if t == 3 { break }
        }
        for i in 0..Cfg { n: 4 }.n {
            if i == 1 { continue }
            g += i
        }
        for j in 0..tab[Cfg { n: 2 }.n] {
            if j == 2 { break }
            g += 100
        }
        g += t
    }
    return n
}
fn main() -> i64 {
    let r = f(0)
    return (r + g) & 127
}
EOF
# ... and a `break` after such loops, with no loop around it inside the body, is still the one error, on its own line.
cat > "$TMP/u8_hdr_bad.fsc" << 'EOF'
struct Cfg { n: i64 }
fn f(n: i64) -> i64 {
    var g: i64 = 0
    while g < n {
        defer {
            var t: i64 = 0
            while t < Cfg { n: 5 }.n { t += 1 }
            for i in 0..Cfg { n: 2 }.n { g += i }
            if t > 1 { continue }
        }
        g += 1
    }
    return g
}
fn main() -> i64 { return f(2) }
EOF
run_check_json 0 "$TMP/u8_hdr_ok.fsc"
run_check_json 1 "$TMP/u8_hdr_bad.fsc"
assert_json "u8_hdr_bad" '
assert len(diags) == 1, diags
d = diags[0]
assert d["line"] == 9 and span_text(d) == "continue" and "must target a loop inside the defer body" in d["message"], d
'
for f in u8_return u8_break u8_continue_after_loop u8_return_in_inner_loop u8_single_stmt; do
    run_check_json 1 "$TMP/$f.fsc"
    assert_json "$f" '
assert len(diags) == 1, diags
d = diags[0]
assert d["severity"] == "error" and d["message"].startswith("control flow cannot leave a defer body: "), d["message"]
'
done
run_check_json 1 "$TMP/u8_return.fsc"
assert_json "u8_return_span" 'assert span_text(diags[0]) == "return" and diags[0]["line"] == 2, (span_text(diags[0]), diags[0]["line"])'
run_check_json 1 "$TMP/u8_break.fsc"
assert_json "u8_break_span" 'assert span_text(diags[0]) == "break" and diags[0]["line"] == 4 and "must target a loop inside the defer body" in diags[0]["message"], diags[0]'
run_check_json 1 "$TMP/u8_continue_after_loop.fsc"
assert_json "u8_continue_span" 'assert span_text(diags[0]) == "continue" and diags[0]["line"] == 6 and "continue" in diags[0]["message"], diags[0]'
run_check_json 1 "$TMP/u8_return_in_inner_loop.fsc"
assert_json "u8_return_loop_span" 'assert span_text(diags[0]) == "return" and diags[0]["line"] == 2, diags[0]'
run_check_json 0 "$TMP/u8_ok.fsc"
# The same programs are rejected by a normal compile in every memory tier, and the allowed one runs the same in all of them.
for m in off fast verified strict full; do
    for f in u8_return u8_break u8_continue_after_loop u8_return_in_inner_loop u8_single_stmt; do
        set +e
        "$FICSHC" --memory=$m -o "$TMP/u8_bin" "$TMP/$f.fsc" > "$TMP/out" 2> "$TMP/err"
        rc=$?
        set -e
        [ "$rc" -eq 1 ] || fail "u8 $f --memory=$m: expected exit 1, got $rc"
        grep -q 'control flow cannot leave a defer body' "$TMP/err" || fail "u8 $f --memory=$m: message"
        [ ! -e "$TMP/u8_bin" ] || fail "u8 $f --memory=$m: wrote an output file"
    done
    "$FICSHC" -O2 --memory=$m -o "$TMP/u8_ok_$m" "$TMP/u8_ok.fsc" > "$TMP/out" 2> "$TMP/err" || fail "u8_ok --memory=$m: compile"
    set +e
    "$TMP/u8_ok_$m"
    rc=$?
    set -e
    [ "$rc" -eq 51 ] || fail "u8_ok --memory=$m: expected exit 51, got $rc"
    "$FICSHC" -O2 --memory=$m -o "$TMP/u8_hdr_$m" "$TMP/u8_hdr_ok.fsc" > "$TMP/out" 2> "$TMP/err" || fail "u8_hdr_ok --memory=$m: compile"
    set +e
    "$TMP/u8_hdr_$m"
    rc=$?
    set -e
    [ "$rc" -eq 80 ] || fail "u8_hdr_ok --memory=$m: expected exit 80, got $rc"
done
# Two violations in two functions are both reported (recovery continues after the first).
cat > "$TMP/u8_two.fsc" << 'EOF'
fn a(n: i64) -> i64 {
    defer { return 1 }
    return n
}
fn b(n: i64) -> i64 {
    var i: i64 = 0
    while i < n {
        defer { continue }
        i += 1
    }
    return i
}
fn main() -> i64 { return a(0) + b(1) }
EOF
run_check_json 1 "$TMP/u8_two.fsc"
assert_json "u8_two" '
assert [d["line"] for d in diags] == [2, 8], [d["line"] for d in diags]
assert all(d["message"].startswith("control flow cannot leave a defer body: ") for d in diags)
'

rm -rf "$TMP"
echo "  ok: --check and --diagnostics=json spans, mem-audit, -I paths, duplicates, escaping, multi-error recovery, std/ checks, instantiation notes and depth limit, template checks with placeholder types, defer-body control flow"
