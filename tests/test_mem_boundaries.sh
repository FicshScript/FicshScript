#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Runtime Metadata & Static Auditor Internal-Cap Boundary Suite (Suite 2)
# Continues on all failures and prints a full summary.

set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${FICSHC:-$ROOT/build/ficshc}"
SRC="$ROOT/tests/test_mem_rt_boundaries.fsc"
WORK="$(mktemp -d /tmp/ficsh_bounds.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

if [ ! -x "$FICSHC" ]; then
    echo "error: compiler not found at $FICSHC" >&2
    exit 1
fi

PASS=0
FAIL=0
XFAIL=0

record_pass() { PASS=$((PASS + 1)); }
record_xfail() {
    echo "XFAIL [$1]: $2"
    XFAIL=$((XFAIL + 1))
}
record_fail() {
    echo "FAIL [$1]: $2"
    FAIL=$((FAIL + 1))
}

# =========================================================================
# Part A: Runtime metadata boundary tests across modes and opt levels
# =========================================================================
for mode in fast verified strict provenance tsan full; do
    for opt in -O0 -O2; do
        BIN="$WORK/rt_${mode}${opt}"
        out=$("$FICSHC" -I "$ROOT" "$opt" "--memory=$mode" --no-mem-audit "$SRC" -o "$BIN" 2>&1)
        rc=$?
        if [ "$rc" -ne 0 ]; then
            record_fail "RT-COMPILE $mode $opt" "rc=$rc: $(echo "$out" | head -n 2 | tr '\n' ' ')"
            continue
        fi
        out=$(timeout 30 "$BIN" 2>&1)
        rc=$?
        if [ "$rc" -eq 0 ]; then
            record_pass
        else
            record_fail "RT-CLEAN $mode $opt" "expected rc=0, got rc=$rc: $(echo "$out" | head -n 3 | tr '\n' ' ')"
        fi

        if [ "$mode" = "verified" ] || [ "$mode" = "strict" ] || [ "$mode" = "provenance" ] || [ "$mode" = "full" ]; then
            for sub in oob-64 oob-65 oob-32752 oob-32753 oob-262145 uaf-32753; do
                out=$(timeout 15 "$BIN" "$sub" 2>&1)
                rc=$?
                if [ "$rc" -eq 134 ]; then
                    record_pass
                else
                    record_fail "RT-TRAP $mode $opt $sub" "expected rc=134, got rc=$rc: $(echo "$out" | head -n 2 | tr '\n' ' ')"
                fi
            done
        fi

        if [ "$mode" = "tsan" ] || [ "$mode" = "full" ]; then
            out=$(timeout 15 "$BIN" tsan-race-large 2>&1)
            rc=$?
            if [ "$rc" -eq 134 ]; then
                record_pass
            else
                record_fail "RT-TRAP $mode $opt tsan-race-large" "expected rc=134, got rc=$rc: $(echo "$out" | head -n 2 | tr '\n' ' ')"
            fi
        fi
    done
done

# =========================================================================
# Part A2: per-byte uninit tracking at every object size (1 B .. 64 MiB, 1 GiB sparse)
# Clean scenarios must exit 0 in every mode; each trap scenario must report an
# uninitialized read in the uninit modes, with and without the static auditor's proofs.
# =========================================================================
UL_SRC="$ROOT/tests/test_mem_uninit_large.fsc"
UL_TRAPS="hole-64 hole-4097 hole-262144 hole-262145 hole-300000 hole-2m-first hole-8m-2mb hole-64m-last
  sparse-1g-after sparse-1g-before sparse-1g-first sparse-1g-last partial-word partial-word-pg random-hole
  realloc-tail realloc-64m-hole realloc-b2l-hole realloc-l2b-hole realloc-shrink-hole memcpy-src-none
  memmove-edge memset-before memset-after reuse-full reuse-sparse os-read-short atomic-load atomic-rmw
  mt-adjacent-hole hoist-zero-trip hoist-neg-trip hoist-break hoist-read-ahead hoist-stride
  append-read-ahead append-reuse append-hole append-realloc append-stale
  run-hole run-edge-lo run-edge-hi run-merge-short run-second-hole run-realloc-hole run-header-open
  run-reuse run-interior run-shrink-grow run-range-start run-mt
  copy-hole-large copy-hole-small copy-interior-large copy-interior-small move-overlap-up move-overlap-down
  move-overlap-small copy-hole-mt
  copy-pref-edge copy-small-pref-edge copy-run-edge copy-pref-edge-mt copy-small-pref-edge-mt copy-run-edge-mt
  clr-prefix clr-prefix-append clr-run clr-tree clr-small-24 clr-small-200 clr-small-3000 clr-large-cached
  clr-move-up clr-move-down clr-move-small clr-guard clr-guard-large clr-static-loop clr-static-zeroed
  clr-static-callee clr-static-fnptr clr-static-partial clr-worker
  clr-prefix-mt clr-prefix-append-mt clr-run-mt clr-tree-mt clr-small-24-mt clr-small-200-mt
  clr-small-3000-mt clr-large-cached-mt clr-move-up-mt clr-move-down-mt clr-move-small-mt clr-guard-mt
  clr-guard-large-mt clr-static-loop-mt clr-static-zeroed-mt clr-static-callee-mt clr-static-fnptr-mt
  clr-static-partial-mt clr-worker-mt"
for mode in off fast verified strict provenance tsan full; do
    for opt in -O0 -O2; do
        for aud in on off; do
            case "$mode" in strict|provenance|full) ;; *) [ "$aud" = off ] && continue ;; esac
            BIN="$WORK/ul_${mode}${opt}_${aud}"
            AFLAG=""
            [ "$aud" = off ] && AFLAG="--no-mem-audit"
            out=$("$FICSHC" -I "$ROOT" "$opt" "--memory=$mode" $AFLAG "$UL_SRC" -o "$BIN" 2>&1)
            rc=$?
            if [ "$rc" -ne 0 ]; then
                record_fail "UNINIT-COMPILE $mode $opt audit=$aud" "rc=$rc: $(echo "$out" | head -n 2 | tr '\n' ' ')"
                continue
            fi
            out=$(timeout 60 "$BIN" 2>&1)
            rc=$?
            if [ "$rc" -eq 0 ]; then
                record_pass
            else
                record_fail "UNINIT-CLEAN $mode $opt audit=$aud" "expected rc=0, got rc=$rc: $(echo "$out" | head -n 3 | tr '\n' ' ')"
            fi
            case "$mode" in strict|provenance|full) ;; *) continue ;; esac
            for sub in $UL_TRAPS; do
                out=$(timeout 30 "$BIN" "$sub" 2>&1)
                rc=$?
                if [ "$rc" -eq 134 ] && echo "$out" | grep -q "uninitialized memory read detected"; then
                    record_pass
                else
                    record_fail "UNINIT-TRAP $mode $opt audit=$aud $sub" "expected rc=134 + uninitialized read, got rc=$rc: $(echo "$out" | head -n 2 | tr '\n' ' ')"
                fi
            done
            # The overflowing write goes through a derived pointer: provenance modes name it a pointer escape
            for sub in append-oob run-guard-oob; do
                out=$(timeout 30 "$BIN" "$sub" 2>&1)
                rc=$?
                if [ "$rc" -eq 134 ] && echo "$out" | grep -qE "buffer overflow|out-of-bounds pointer escape"; then
                    record_pass
                else
                    record_fail "UNINIT-TRAP $mode $opt audit=$aud $sub" "expected rc=134 + out-of-bounds write, got rc=$rc: $(echo "$out" | head -n 2 | tr '\n' ' ')"
                fi
            done
        done
    done
done

# =========================================================================
# Part B: Static Auditor internal-cap boundaries (N-1, N, N+1) via Python gen
# =========================================================================
python3 - "$WORK" << 'PY'
import os, sys
d = sys.argv[1]

def write(name, txt):
    with open(os.path.join(d, name), "w") as f:
        f.write(txt)

# 1. AidSet 256-bit cap: 254, 255, 256, 260 live allocations (clean & planted leak at last). Up to 255 ids the
#    leak is found statically; past that the function's flow audit is skipped visibly (check_static_skipped).
for n in (254, 255, 256, 260):
    for leak in (False, True):
        lines = ["import std.mem", "fn main() -> i64 {"]
        for i in range(n):
            lines.append(f"    let p{i} = heap_alloc_zeroed(16)")
            lines.append(f"    if p{i} == null {{ return 1 }}")
            if leak and i == n - 1:
                lines.append(f"    // intentional leak on p{i}")
            else:
                lines.append(f"    defer heap_free(p{i})")
            lines.append(f"    p{i}[0] = {(i & 127)} as u8")
        lines.append("    return 0")
        lines.append("}")
        tag = f"aid_{n}_{'leak' if leak else 'clean'}.fsc"
        write(tag, "\n".join(lines) + "\n")

# 2. MA_HF_STRIDE = 64 tracked heap fields (63, 64, 65)
for n in (63, 64, 65):
    for uaf in (False, True):
        lines = ["import std.mem", "struct BigHF {"]
        for i in range(n):
            lines.append(f"    f{i}: *u8,")
        lines.extend(["}", "fn main() -> i64 {"])
        lines.append("    let bg = heap_alloc_zeroed(sizeof(BigHF)) as *BigHF")
        lines.append("    if bg == null { return 1 }")
        for i in range(n):
            lines.append(f"    bg.f{i} = heap_alloc_zeroed(16)")
            lines.append(f"    if bg.f{i} != null {{ bg.f{i}[0] = {(i & 127)} as u8 }}")
        if uaf:
            lines.append(f"    heap_free(bg.f{n-1})")
            lines.append(f"    bg.f{n-1}[0] = 9 as u8")
        for i in range(n):
            if not (uaf and i == n - 1):
                lines.append(f"    if bg.f{i} != null {{ heap_free(bg.f{i}) }}")
        lines.extend(["    heap_free(bg as *u8)", "    return 0", "}"])
        write(f"hf_{n}_{'uaf' if uaf else 'clean'}.fsc", "\n".join(lines) + "\n")

# 3. 48 integer slots boundary (47, 48, 49)
for n in (47, 48, 49):
    lines = ["import std.mem", "fn main() -> i64 {"]
    for i in range(n):
        lines.append(f"    var iv{i}: i64 = {i + 1}")
    lines.append("    let p = heap_alloc_zeroed(64)")
    lines.append("    if p == null { return 1 }")
    lines.append("    var s: i64 = 0")
    for i in range(n):
        lines.append(f"    if iv{i} < 64 {{ s += p[iv{i}] as i64 }}")
    lines.extend(["    heap_free(p)", "    if s < 0 { return 2 }", "    return 0", "}"])
    write(f"islot_{n}_clean.fsc", "\n".join(lines) + "\n")

# 4. MA_MAX_RES = 32 resources (31, 32, 33)
for n in (31, 32, 33):
    for leak in (False, True):
        lines = ["import std.os", "fn main() -> i64 {"]
        for i in range(n):
            lines.append(f"    let fd{i} = os_open(\"/dev/zero\", OS_O_RDONLY, 0)")
        for i in range(n):
            if leak and i == n - 1:
                lines.append(f"    // intentional fd{i} leak")
            else:
                lines.append(f"    if fd{i} >= 0 {{ let _ = os_close(fd{i}) }}")
        lines.extend(["    return 0", "}"])
        write(f"res_{n}_{'leak' if leak else 'clean'}.fsc", "\n".join(lines) + "\n")

# 5. MA_MAX_LOCKS = 16 locks (15, 16, 17)
for n in (15, 16, 17):
    for leak in (False, True):
        lines = ["import std.sync", "fn main() -> i64 {"]
        for i in range(n):
            lines.append(f"    var m{i}: Mutex")
            lines.append(f"    mutex_lock(&m{i})")
        i_rev = list(range(n - 1, -1, -1))
        for i in i_rev:
            if leak and i == n - 1:
                lines.append(f"    // intentional lock{i} leak")
            else:
                lines.append(f"    mutex_unlock(&m{i})")
        lines.extend(["    return 0", "}"])
        write(f"lock_{n}_{'leak' if leak else 'clean'}.fsc", "\n".join(lines) + "\n")

# 6. >256 deferred PRF_LOCAL_LIFECYCLE candidates (255, 256, 260)
for n in (255, 256, 260):
    lines = ["import std.mem", "@inline(never) fn peek(p: *u8) -> i64 { return p[0] as i64 }", "fn main() -> i64 {", "    var s: i64 = 0"]
    for i in range(n):
        lines.append(f"    let p{i} = heap_alloc_zeroed(16)")
        lines.append(f"    if p{i} != null {{ p{i}[0] = 1 as u8; s += peek(p{i}); heap_free(p{i}) }}")
    lines.extend(["    if s < 0 { return 1 }", "    return 0", "}"])
    write(f"dlc_{n}_clean.fsc", "\n".join(lines) + "\n")

# 7. Deferred loop-spawn concurrency test (spawn in one loop, join in a later loop, shared context).
# Kept out of required assertions until audit_concurrency models same-iteration loop joins
# (alongside safe stack-ctx & heap-ctx loop spawn+join tests when #14 is re-enabled).
# write("loop_spawn_race.fsc", """...""")
PY

check_static_clean() {
    local name="$1" f="$2"
    local out rc
    out=$("$FICSHC" -I "$ROOT" -O2 --mem-warnings-as-errors "$f" -o "$WORK/st_bin" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ]; then
        record_pass
    else
        record_fail "AUDIT-CLEAN $name" "expected rc=0, got rc=$rc: $(echo "$out" | head -n 3 | tr '\n' ' ')"
    fi
}

check_static_bug() {
    local name="$1" f="$2" pat="$3"
    local out rc
    out=$("$FICSHC" -I "$ROOT" -O2 --mem-warnings-as-errors "$f" -o "$WORK/st_bin" 2>&1)
    rc=$?
    if [ "$rc" -ne 0 ] && echo "$out" | grep -q "$pat"; then
        record_pass
    else
        record_fail "AUDIT-BUG $name" "expected rc!=0 matching '$pat', got rc=$rc: $(echo "$out" | head -n 3 | tr '\n' ' ')"
    fi
}

check_static_bug_xfail() {
    local bug_id="$1" name="$2" f="$3" pat="$4"
    local out rc
    out=$("$FICSHC" -I "$ROOT" -O2 --mem-warnings-as-errors "$f" -o "$WORK/st_bin" 2>&1)
    rc=$?
    if [ "$rc" -ne 0 ] && echo "$out" | grep -q "$pat"; then
        record_fail "XPASS [$bug_id] $name" "fixed! Promote from XFAIL to required PASS"
    else
        record_xfail "$bug_id $name" "static auditor cap overflow silently dropped '$pat' (rc=$rc)"
    fi
}

# check_static_skipped <name> <file> <ids>: a function past the 255-id AidSet capacity skips its flow audit, so the
# skip must be visible (a mem_audit_budget note naming the id count) and --mem-strict-static must reject it.
check_static_skipped() {
    local name="$1" f="$2" ids="$3"
    local out rc
    out=$("$FICSHC" -I "$ROOT" -O2 --mem-warnings-as-errors "$f" -o "$WORK/st_bin" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ] && echo "$out" | grep -q "note .*\[mem_audit_budget\]: function has too many allocation sites.*: $ids allocation ids"; then
        record_pass
    else
        record_fail "AUDIT-SKIP $name" "expected rc=0 with a $ids-id mem_audit_budget note, got rc=$rc: $(echo "$out" | head -n 3 | tr '\n' ' ')"
    fi
    out=$("$FICSHC" -I "$ROOT" -O2 --mem-strict-static "$f" -o "$WORK/st_bin" 2>&1)
    rc=$?
    if [ "$rc" -ne 0 ] && echo "$out" | grep -q "error .*\[mem_audit_budget\]"; then
        record_pass
    else
        record_fail "AUDIT-SKIP $name" "expected --mem-strict-static to reject the skipped function, got rc=$rc: $(echo "$out" | head -n 3 | tr '\n' ' ')"
    fi
}

for n in 254 255 256 260; do
    check_static_clean "aid_${n}_clean" "$WORK/aid_${n}_clean.fsc"
    if [ "$n" -le 255 ]; then
        check_static_bug     "aid_${n}_leak" "$WORK/aid_${n}_leak.fsc" "mem_leak"
    else
        check_static_skipped "aid_${n}_leak" "$WORK/aid_${n}_leak.fsc" "$n"
    fi
done
for n in 63 64 65; do
    check_static_clean "hf_${n}_clean" "$WORK/hf_${n}_clean.fsc"
    if [ "$n" -le 64 ]; then
        check_static_bug       "hf_${n}_uaf"   "$WORK/hf_${n}_uaf.fsc" "mem_uaf"
    else
        check_static_bug_xfail "V-05" "hf_${n}_uaf" "$WORK/hf_${n}_uaf.fsc" "mem_uaf"
    fi
done
for n in 47 48 49; do
    check_static_clean "islot_${n}_clean" "$WORK/islot_${n}_clean.fsc"
done
for n in 31 32 33; do
    check_static_clean "res_${n}_clean" "$WORK/res_${n}_clean.fsc"
    if [ "$n" -le 32 ]; then
        check_static_bug       "res_${n}_leak"  "$WORK/res_${n}_leak.fsc" "mem_resource"
    else
        check_static_bug_xfail "V-05" "res_${n}_leak" "$WORK/res_${n}_leak.fsc" "mem_resource"
    fi
done
for n in 15 16 17; do
    check_static_clean "lock_${n}_clean" "$WORK/lock_${n}_clean.fsc"
    if [ "$n" -le 16 ]; then
        check_static_bug       "lock_${n}_leak"  "$WORK/lock_${n}_leak.fsc" "mem_lock"
    else
        check_static_bug_xfail "V-05" "lock_${n}_leak" "$WORK/lock_${n}_leak.fsc" "mem_lock"
    fi
done
for n in 255 256 260; do
    check_static_clean "dlc_${n}_clean" "$WORK/dlc_${n}_clean.fsc"
done
# Deferred(#14): check_static_bug "loop_spawn_race" "$WORK/loop_spawn_race.fsc" "mem_race"

echo "=== Boundary Suite Summary: $PASS passed, $FAIL failed, $XFAIL xfail ==="
if [ "$FAIL" -gt 0 ]; then
    exit 1
fi
