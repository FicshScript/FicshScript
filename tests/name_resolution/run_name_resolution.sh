#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Cross-module name resolution: the own module, then direct imports; two candidates at one level are a compile
# error; a name declared only in a loaded module the file does not import is a compile error naming the module to
# import; locals first; enum variants only inside the chosen enum.
#   1. The generated matrices (call / value / qual / type / tier) against tests/name_resolution/expected/*.txt;
#      gen_matrix.py also checks every case against an independent model of the rule.
#   2. Hijack, names-order, module-alias and unimported-name cases (cases/*/expect) at -O0/-O2 and --memory=fast/off.
#   3. Import-permutation test: the order of the import lines changes neither behavior nor lowered IR.
#   4. Spelling test: multi-file cases (including a file that imports the entry file, a module reached by two stems
#      and a module found through -I) built from the case directory, the repository root, an unrelated directory
#      and with ./, .. and absolute spellings of the entry file; behavior, lowered IR and the `add 'import X'`
#      stem in the diagnostics are the same in every spelling.
# usage: tests/name_resolution/run_name_resolution.sh [ficshc]   (default ./build/ficshc; UPDATE=1 rewrites expected/)
set -e
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
HERE="$ROOT/tests/name_resolution"
FICSHC="${1:-$ROOT/build/ficshc}"
case "$FICSHC" in /*) ;; *) FICSHC="$PWD/$FICSHC" ;; esac
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ficsh_nr.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

for mode in call value qual type tier; do
    python3 "$HERE/gen_matrix.py" "$FICSHC" "$ROOT" "$mode" "$WORK/$mode" > "$WORK/$mode.txt"
    if [ -n "${UPDATE:-}" ]; then
        cp "$WORK/$mode.txt" "$HERE/expected/$mode.txt"
    elif ! diff -u "$HERE/expected/$mode.txt" "$WORK/$mode.txt"; then
        echo "FAIL: name-resolution matrix '$mode' differs from tests/name_resolution/expected/$mode.txt"
        exit 1
    fi
done
echo "  ok: name-resolution matrices (call/value/qual/type/tier) match the rule and the goldens"

python3 "$HERE/check_cases.py" "$FICSHC" "$ROOT" "$HERE/cases"
python3 "$HERE/perm_check.py" "$FICSHC" "$ROOT" "$HERE/perm" 12
echo "  ok: hijack/names-order/alias/unimported cases and import-permutation test"
python3 "$HERE/check_spellings.py" "$FICSHC" "$ROOT" "$HERE/cases"
echo "  ok: multi-file cases behave the same from every working directory and entry-file spelling"
