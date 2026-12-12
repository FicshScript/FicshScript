#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
# shellcheck source=tests/gpu/gpu_env.sh
source "$ROOT/tests/gpu/gpu_env.sh"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

cat > "$TMP/leak_helper.fsc" <<'FSC'
import std.mem
import std.os

@inline(always)
@allow(mem_all)
fn leak_heap(n: i64) -> *u8 {
    if n == 0 { return null }
    return heap_alloc(n)
}

@inline(never)
fn leak_map() -> *u8 {
    return os_mmap(65536)
}

@inline(never)
fn leak_fd() -> i64 {
    return os_open("/dev/null", OS_O_RDONLY, 0)
}
FSC
cat > "$TMP/leak_main.fsc" <<'FSC'
import leak_helper
import std.mem
import std.sync

@allow(mem_all)
fn main() -> i64 {
    var m: Mutex
    mutex_lock(&m)
    let p = leak_heap(32)
    let map = leak_map()
    let fd = leak_fd()
    let root = heap_alloc(128)
    if p == null || map == null || fd < 0 || root == null { return 1 }
    return 0
}
FSC
# Keep auditing enabled so checked -O2 can clone the imported heap helper
# before instrumentation. -O0 covers the same acquisition out of line.
for opt in -O0 -O2; do
    for mode in fast verified strict provenance tsan full off; do
        "$FICSHC" "$opt" --memory="$mode" "$TMP/leak_main.fsc" -o "$TMP/leak"
        status=0
        "$TMP/leak" 2>"$TMP/report" || status=$?
        if [ "$mode" = off ]; then
            [ "$status" -eq 0 ]
            [ ! -s "$TMP/report" ]
            continue
        fi
        [ "$status" -eq 134 ]
        grep -qE '32 bytes allocated at line 8 in .*leak_helper\.fsc' "$TMP/report"
        grep -qE '65536 bytes allocated at line 13 in .*leak_helper\.fsc' "$TMP/report"
        grep -qE '128 bytes allocated at line 12 in .*leak_main\.fsc' "$TMP/report"
        grep -qE 'leaked resource acquired at line 18 in .*leak_helper\.fsc' "$TMP/report"
        grep -qE 'leaked lock acquired at line 8 in .*leak_main\.fsc' "$TMP/report"
    done
done
echo "  ok: allocation, resource and lock leak reports include the acquisition file"
