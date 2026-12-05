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
@alloc extern "libc.so.6" fn malloc(n: i64) -> *u8
@free(0) extern "libc.so.6" fn free(p: *u8)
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
@alloc extern "libc.so.6" fn malloc(n: i64) -> *u8
@free(0) extern "libc.so.6" fn free(p: *u8)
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
@alloc extern "libc.so.6" fn malloc(n: i64) -> *u8
@free(0) extern "libc.so.6" fn free(p: *u8)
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

# 13. Every std/*.fsc file checks clean on its own.
for sf in "$ROOT"/std/*.fsc; do
    run_check_json 0 -I "$ROOT" "$sf"
done

rm -rf "$TMP"
echo "  ok: --check and --diagnostics=json spans, mem-audit, -I paths, duplicates, escaping, and std/ checks"
