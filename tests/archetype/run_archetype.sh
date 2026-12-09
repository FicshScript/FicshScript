#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Generic templates are checked where they are written (compiler/frontend/archetype.fsc): every template is lowered
# once with placeholder types as soon as the program has been lowered, and every table the lowering touched is rolled back.
#   1. The generated registry of rolled-back globals (compiler/frontend/arch_registry.fsc) is current.
#   2. cases/*.fsc: broken unused templates (fn and struct), nested generic calls, templates that are fine only for
#      some types, T = u8 and layout-dependent code, polymorphic recursion, text and JSON notes, --max-errors=1;
#      each case is repeated with other placeholder layouts and the forced hash-table rebuild (check_cases.py).
#   3. The rollback is complete: `--debug-archetype-state` hashes every registered global around each template check
#      and aborts with exit 70 on a difference. It must pass on every std module and on every program under tests/ and
#      benchmarks/ (those with no template, and those with a template only through an import, included).
#   3b. A hash table that grows during a check is rebuilt at its old size (check_growth.py sweeps each table's threshold).
#   3c. The check runs before the later phases, so every target and memory tier gets the same answer.
#   4. The hash check catches a broken rollback: throw-away copies of the compiler with a deliberate fault in
#      archetype.fsc (a scalar not restored, the generic-instance table or the type table not undone, the cached
#      parameter positions of a template kept, a counter changed after the restore) must each fail the hash check.
# usage: tests/archetype/run_archetype.sh [ficshc]   (default ./build/ficshc)
set -e
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
HERE="$ROOT/tests/archetype"
FICSHC="${1:-$ROOT/build/ficshc}"
case "$FICSHC" in /*) ;; *) FICSHC="$PWD/$FICSHC" ;; esac
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ficsh_arch.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
cd "$ROOT"

python3 "$ROOT/tests/tools/gen_arch_registry.py" --check
echo "  ok: compiler/frontend/arch_registry.fsc matches the globals of the frontend"

python3 "$HERE/check_cases.py" "$FICSHC" "$ROOT" "$HERE/cases"
python3 "$HERE/gen_t_dependent.py" "$FICSHC" --seed 20261209 --count 40 --jobs 4 --layouts

# 3. The state hash over std, every program under tests/ and benchmarks/, and the compiler itself.
( ls std/*.fsc; find tests benchmarks -name '*.fsc' -type f; echo compiler/ficshc.fsc ) | LC_ALL=C sort > "$WORK/list.txt"
N=$(wc -l < "$WORK/list.txt")
cat > "$WORK/hash_one.sh" << 'EOS'
#!/bin/sh
# hash_one.sh <ficshc> <root> <file>: --check under the state hash; fail on exit 70, a crash or a timeout
f="$3"
rc=0
err="$(mktemp "${TMPDIR:-/tmp}/ficsh_arch_h.XXXXXX")"
timeout 30 "$1" --check --debug-archetype-state -I "$2" "$f" > /dev/null 2> "$err" || rc=$?
if [ "$rc" -eq 70 ] || [ "$rc" -ge 124 ] || grep -q "left compiler state changed" "$err"; then
    echo "FAIL: state hash on $f (exit $rc)"
    head -3 "$err"
    rm -f "$err"
    exit 1
fi
rm -f "$err"
EOS
chmod +x "$WORK/hash_one.sh"
xargs -P 4 -I {} "$WORK/hash_one.sh" "$FICSHC" "$ROOT" {} < "$WORK/list.txt" > "$WORK/hash.out" || { cat "$WORK/hash.out"; exit 1; }
echo "  ok: the state hash passes on $N programs (std, tests, benchmarks and the compiler)"

# 3b. A hash table that grows while a template is checked cannot be undone slot by slot and is rebuilt.
python3 "$HERE/check_growth.py" "$FICSHC" "$ROOT"

# 3c. The check runs before any later phase, so every target and memory tier sees the program the frontend built:
#     std.sync's channel templates call Win64-only externs that the Win64 extern compaction of the tiers removes.
for tgt in x86_64-linux aarch64-linux aarch64-android x86_64-windows aarch64-macos x86_64-macos; do
    for mode in off fast verified full; do
        "$FICSHC" -O2 --target=$tgt --memory=$mode -I "$ROOT" tests/test_mt_litmus.fsc -o "$WORK/litmus" > /dev/null 2> "$WORK/litmus.err" \
            || { echo "FAIL: test_mt_litmus.fsc --target=$tgt --memory=$mode"; head -5 "$WORK/litmus.err"; exit 1; }
    done
done
echo "  ok: a program using generic std.sync templates compiles for all 6 targets in off/fast/verified/full"

# 4. Fault injection.
inject() {
    name="$1"; old="$2"; new="$3"
    D="$WORK/fi_$name"
    mkdir -p "$D"
    cp -r "$ROOT/compiler" "$D/compiler"
    python3 - "$D/compiler/frontend/archetype.fsc" "$old" "$new" << 'PY'
import sys
p, old, new = sys.argv[1:4]
s = open(p).read()
assert s.count(old) == 1, (old, s.count(old))
open(p, "w").write(s.replace(old, new))
PY
    ( cd "$D" && "$FICSHC" -O2 --target=x86_64-linux --cpu=baseline --memory=fast compiler/ficshc.fsc -o fi_ficshc ) \
        || { echo "FAIL: fault $name: the throw-away compiler did not build"; exit 1; }
    caught=0
    for f in "$HERE/cases/rollback_unused_calls_uninstantiated.fsc" "$HERE/cases/rollback_lazy_declarations.fsc" \
             "$ROOT/tests/test_abi_generics.fsc"; do
        rc=0
        timeout 30 "$D/fi_ficshc" --check --debug-archetype-state -I "$ROOT" "$f" > /dev/null 2> "$D/err" || rc=$?
        if [ "$rc" -eq 70 ] && grep -q "left compiler state changed" "$D/err"; then caught=1; break; fi
    done
    if [ "$caught" -ne 1 ]; then
        echo "FAIL: the state hash did not catch the injected fault '$name'"
        exit 1
    fi
    rm -rf "$D"
}
inject scalar_not_restored \
    'if e.kind == AR_SCALAR { mem_copy(e.p, g_ar_snap + e.off, e.esz) }' \
    'if e.kind == 99 { mem_copy(e.p, g_ar_snap + e.off, e.esz) }'
inject gen_table_not_undone \
    'fn ar_undo_ht_gen(saved_cnt: i64, saved_mask: i64) -> bool {' \
    'fn ar_undo_ht_gen(saved_cnt: i64, saved_mask: i64) -> bool {
    if saved_cnt >= 0 { return true }'
inject type_table_not_undone \
    'fn ar_undo_ht_type(saved_cnt: i64, saved_mask: i64) -> bool {' \
    'fn ar_undo_ht_type(saved_cnt: i64, saved_mask: i64) -> bool {
    if saved_cnt >= 0 { return true }'
inject ptpos_kept \
    '        if g_gen_tmpls[t].ptpos_cnt_p1 != 0 && g_gen_tmpls[t].ptpos_start >= g_ar_s_ptpos {' \
    '        if g_gen_tmpls[t].ptpos_cnt_p1 != 0 && g_gen_tmpls[t].ptpos_start >= 999999999 {'
inject counter_after_restore \
    '    // 4. Tables that could not be undone slot by slot' \
    '    g_fn_param_cnt += 1
    // 4. Tables that could not be undone slot by slot'
echo "  ok: the state hash catches 5 injected rollback faults (scalar, generic-instance table, type table, cached parameter positions, counter)"
