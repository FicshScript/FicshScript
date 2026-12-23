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

cat > "$TMP/resource_contracts.fsc" <<'FSC'
import std.os

struct Handle { value: u64, spare: u64 }

fn make_device() -> @acquire_res("gpu_device", fail=false) Handle {
    return Handle { value: 1024u64, spare: 0u64 }
}

fn make_buffer(@use_res("gpu_device") dev: *const Handle, n: u64) -> @acquire_res("gpu_buffer", fail=false) Handle {
    if dev.value == 0u64 { return Handle { value: 0u64, spare: 0u64 } }
    return Handle { value: n, spare: 0u64 }
}

fn release_buffer(@use_res("gpu_device") dev: *const Handle, @release_res("gpu_buffer") buf: *Handle, done: bool) {
    if dev.value != 0u64 && done { buf.value = 0u64 }
}

fn release_device(@release_res("gpu_device") dev: *Handle, done: bool) {
    if done { dev.value = 0u64 }
}

fn make_scalar(n: i64) -> @acquire_res("scalar", fail="<0") i64 { return n }
fn release_pair(@release_res("scalar") a: i64, @release_res("scalar") b: i64) { let _ = a; let _ = b }

fn main(argc: i64, argv: **u8) -> i64 {
    let _ = argv
    let retained = argc > 1
    var dev = make_device()
    var bufs: [300]Handle
    for i in 0..300 { bufs[i] = make_buffer(&dev, (i + 1) as u64) }
    let _ = os_write(OS_STDERR, "", 0) // fd 2 and buffer ID 2 are different resources.
    for i in 0..300 { release_buffer(&dev, &bufs[i], i != 299 || !retained) }
    release_device(&dev, !retained)

    let a = make_scalar(300)
    let b = make_scalar(9)
    release_pair(a, b)
    return 0
}
FSC
for mode in fast strict off; do
    "$FICSHC" -O2 --memory="$mode" "$TMP/resource_contracts.fsc" -o "$TMP/contracts"
    "$TMP/contracts" 2>"$TMP/balanced"
    [ ! -s "$TMP/balanced" ]
    rc=0
    "$TMP/contracts" retain 2>"$TMP/retained" || rc=$?
    if [ "$mode" = off ]; then
        [ "$rc" -eq 0 ]
        [ ! -s "$TMP/retained" ]
    else
        [ "$rc" -eq 134 ]
        grep -qF '2 unclosed handle(s)' "$TMP/retained"
        grep -qF 'GPU buffer from gpu_alloc: gpu_free was never called' "$TMP/retained"
        grep -qF 'GPU device from gpu_init: gpu_shutdown was never called' "$TMP/retained"
    fi
done
echo "  ok: multiple contracts, retained handles and resource table growth"

# Opaque handles (e.g. Win32 HANDLE) are pointer values, not addresses of
# aggregate results. Keep them in globals so the runtime hooks must run.
cat > "$TMP/opaque.fsc" <<'FSC'
struct Context { value: u64 }
var slot: u64
var context: Context
var h: *void
var c: *Context
fn open_handle() -> @acquire_res("handle", fail=null) *void { return &slot as *void }
fn close_handle(@release_res("handle") p: *void) { let _ = p }
fn open_context() -> @acquire_res("ctx", fail=null) *Context { return &context }
fn close_context(@release_res("ctx") p: *Context) { let _ = p }
fn main(argc: i64, argv: **u8) -> i64 {
    let _ = argv
    h = open_handle()
    c = open_context()
    close_handle(h)
    close_context(c)
    if argc > 1 { close_handle(h) }
    return 0
}
FSC
for mode in fast verified strict provenance tsan full; do
    "$FICSHC" -O2 --memory="$mode" "$TMP/opaque.fsc" -o "$TMP/opaque"
    "$TMP/opaque"
    rc=0
    "$TMP/opaque" twice 2>"$TMP/double" || rc=$?
    [ "$rc" -eq 134 ]
    grep -q 'resource or lock protocol misuse' "$TMP/double"
done
echo "  ok: opaque pointer handles close by value and trap on double close"
