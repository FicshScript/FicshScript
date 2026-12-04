#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Source file extensions: .fsc is the recommended extension, the legacy .fs stays supported.
#   1. .fsc files and .fsc imports compile with no warning.
#   2. Legacy .fs files and .fs imports compile and run; one summary warning per build names the count and
#      the first legacy file, and --mem-warnings-as-errors does not turn it into an error.
#   3. With both <m>.fsc and <m>.fs in one place, `import m` takes the .fsc file.
#   4. Same-basename modules in .fs and .fsc (a/util.fs, b/util.fsc) keep distinct identities behind
#      qualified aliases, and a file named on the command line and imported is loaded once, whichever
#      extension it has.
#   5. A missing module is reported under its .fsc name.
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

FICSHC="$ROOT/build/ficshc"
TMP="$ROOT/build/source_ext_tmp"
rm -rf "$TMP"
mkdir -p "$TMP/new" "$TMP/old" "$TMP/both" "$TMP/mixed/a" "$TMP/mixed/b" "$TMP/missing"

fail() {
    echo "FAIL [source_ext]: $1"
    [ -f "$TMP/err" ] && cat "$TMP/err"
    exit 1
}

# Compiles $2... into $TMP/bin_$1, keeps stderr in $TMP/err, runs the binary and checks its exit code is 7.
build_run() {
    name="$1"; shift
    "$FICSHC" -O2 --mem-warnings-as-errors "$@" -o "$TMP/bin_$name" 2> "$TMP/err" || fail "$name: compile failed"
    set +e
    "$TMP/bin_$name" > /dev/null
    rc=$?
    set -e
    [ "$rc" -eq 7 ] || fail "$name: expected exit 7, got $rc"
}

# 1. Recommended extension: no warning.
cat > "$TMP/new/util.fsc" << 'EOF'
fn util_val() -> i64 { return 3 }
EOF
cat > "$TMP/new/main.fsc" << 'EOF'
import std.io
import util
fn main() -> i64 { return util_val() + 4 }
EOF
build_run new "$TMP/new/main.fsc"
if grep -q "legacy .fs" "$TMP/err"; then fail "new: warning for .fsc sources"; fi

# 2. Legacy extension: one summary line for the whole build.
cat > "$TMP/old/util.fs" << 'EOF'
fn util_val() -> i64 { return 3 }
EOF
cat > "$TMP/old/main.fs" << 'EOF'
import std.io
import util
fn main() -> i64 { return util_val() + 4 }
EOF
build_run old "$TMP/old/main.fs"
[ "$(grep -c "legacy .fs" "$TMP/err")" -eq 1 ] || fail "old: expected exactly one legacy warning line"
grep -q "^ficshc warning: 2 source files use the legacy .fs extension (first: $TMP/old/main.fs); rename to .fsc" "$TMP/err" \
    || fail "old: wrong warning text"

cat > "$TMP/old/single.fs" << 'EOF'
fn main() -> i64 { return 7 }
EOF
build_run single "$TMP/old/single.fs"
grep -q "^ficshc warning: 1 source file uses the legacy .fs extension ($TMP/old/single.fs); rename to .fsc" "$TMP/err" \
    || fail "single: wrong warning text"

# 3. .fsc wins over .fs in the same directory.
cat > "$TMP/both/pick.fsc" << 'EOF'
fn pick_val() -> i64 { return 7 }
EOF
cat > "$TMP/both/pick.fs" << 'EOF'
fn pick_val() -> i64 { return 99 }
EOF
cat > "$TMP/both/main.fsc" << 'EOF'
import pick
fn main() -> i64 { return pick_val() }
EOF
build_run both "$TMP/both/main.fsc"
if grep -q "legacy .fs" "$TMP/err"; then fail "both: the .fs twin was loaded"; fi

# 4. Same basename across extensions, qualified aliases; util.fs on the command line and imported too.
cat > "$TMP/mixed/a/util.fs" << 'EOF'
fn val() -> i64 { return 2 }
EOF
cat > "$TMP/mixed/b/util.fsc" << 'EOF'
fn val() -> i64 { return 5 }
EOF
cat > "$TMP/mixed/main.fsc" << 'EOF'
import a.util as au
import b.util as bu
fn main() -> i64 { return au.val() + bu.val() }
EOF
(cd "$TMP/mixed" && build_run mixed ./a/util.fs main.fsc)
grep -q "^ficshc warning: 1 source file uses the legacy .fs extension (./a/util.fs)" "$TMP/err" \
    || fail "mixed: a/util.fs not loaded exactly once"

# 5. Missing module.
cat > "$TMP/missing/main.fsc" << 'EOF'
import nowhere.gone
fn main() -> i64 { return 0 }
EOF
set +e
"$FICSHC" -O2 "$TMP/missing/main.fsc" -o "$TMP/missing_app" > "$TMP/err" 2>&1
rc=$?
set -e
[ "$rc" -ne 0 ] || fail "missing: compiled without the module"
grep -q "nowhere/gone.fsc" "$TMP/err" || fail "missing: error does not name nowhere/gone.fsc"

rm -rf "$TMP"
echo "  ok: .fsc sources, legacy .fs sources (one summary warning), .fsc preferred, mixed-extension modules"
