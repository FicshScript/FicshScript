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
. "$ROOT/tests/gpu/gpu_env.sh"
SRC="$ROOT/tests/gpu"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

run() {
    local want="$1" rc=0
    shift
    timeout 30 "$@" >"$TMP/out" 2>&1 || rc=$?
    gpu_vk_val_clean "J1 $*" "$TMP/out"
    if [ "$rc" -ne "$want" ]; then
        echo "FAIL $*: expected exit $want, got $rc" >&2
        cat "$TMP/out" >&2
        exit 1
    fi
}
expect() {
    grep -Fq "$1" "$TMP/out" || { echo "FAIL missing '$1'" >&2; cat "$TMP/out" >&2; exit 1; }
}
traps() {
    local pair mode line kernel
    for pair in w:gpu_wait q:gpu_queue_wait s:gpu_sync p:gpu_poll f:gpu_free x:gpu_shutdown \
                d:gpu_download u:gpu_upload l:@gpu_launch r:@gpu_launch_async; do
        mode="${pair%:*}"
        line="$(grep -n '@gpu_launch_async(&q, &t,' "$SRC/j1_trap.fsc" | cut -d: -f1)"
        kernel=broken
        if [ "$mode" = x ]; then
            kernel=shutdown_store
            line="$(grep -n '@gpu_launch_async(&q, &shutdown_ticket,' "$SRC/j1_trap.fsc" | cut -d: -f1)"
        fi
        run 134 "$TMP/trap" "$mode"
        expect submitted
        if [ "$mode" = w ]; then expect "before wait"; fi
        expect "kind=1 "
        expect "kernel=$kernel launch-line=$line ticket=1 (async; found by ${pair#*:})"
    done
}
watchdog() {
    local line
    line="$(grep -n '@gpu_launch_async' "$SRC/j1_wd.fsc" | cut -d: -f1)"
    run 134 "$TMP/wd"
    expect "launch rc=0"
    expect "kind=6 line=0 "
    expect "idx=50 len=50"
    expect "kernel=runaway launch-line=$line ticket=1 (async; found by gpu_wait)"
}
strict_traps() {
    local pair kernel line
    for pair in 4:uninit 7:pointer; do
        kernel="${pair#*:}"
        line="$(grep -n "@gpu_launch_async.*cfg, $kernel," "$SRC/j1_kinds.fsc" | cut -d: -f1)"
        run 134 "$TMP/kinds" "${pair%:*}"
        expect submitted
        expect "kind=${pair%:*} "
        expect "kernel=$kernel launch-line=$line ticket=1 (async; found by gpu_wait)"
    done
}
copies() {
    run 0 "$TMP/copy"
    expect ordered
    run 134 "$TMP/copy" free
    expect "gpu_free: buffer is still in flight"
    run 0 "$TMP/copy_off" free
    run 134 "$TMP/buffer"
    expect "gpu_free: buffer is still in flight"
    run 0 "$TMP/buffer_off"
}

if [ "${2:-}" = live ]; then
    targets=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4,amd:gfx1101
    for name in smoke trap copy buffer; do
        "$FICSHC" "--gpu=$targets" "$SRC/j1_$name.fsc" -o "$TMP/$name"
    done
    "$FICSHC" "--gpu=$targets" --memory=off --gpu-trap=fast "$SRC/j1_buffer.fsc" -o "$TMP/buffer_off"
    "$FICSHC" "--gpu=$targets" --memory=off "$SRC/j1_copy.fsc" -o "$TMP/copy_off"
    "$FICSHC" "--gpu=$targets" --gpu-trap=strict "$SRC/j1_kinds.fsc" -o "$TMP/kinds"
    "$FICSHC" "--gpu=$targets" --gpu-watchdog=50 "$SRC/j1_wd.fsc" -o "$TMP/wd"
    "$FICSHC" --gpu=vulkan:1.2,vulkan:1.3,vulkan:1.4,amd:gfx1101 "$SRC/j1_spill.fsc" -o "$TMP/spill"
    count=0
    for be in vulkan lavapipe amd; do
        versions=1.4
        if [ "$be" = amd ]; then
            gpu_has amd J1 || continue
        else
            gpu_has "$be" J1 validate || continue
            if [ "$be" = vulkan ]; then versions="1.0 1.1 1.2 1.3 1.4"; fi
        fi
        export FICSH_GPU_BACKEND="$be" FICSH_GPU_VK_VALIDATE=1
        for ver in $versions; do
            export FICSH_GPU_VK_VERSION="$ver"
            run 0 "$TMP/smoke"
            expect "async ok"
            copies
            if [ "$ver" != 1.0 ] && [ "$ver" != 1.1 ]; then
                run 0 "$TMP/spill"
                expect "mismatches=0"
            fi
            if [ "$ver" = 1.0 ] || [ "$ver" = 1.4 ]; then
                traps
            fi
            strict_traps
            if [ "$be" = amd ]; then
                watchdog
            else
                run 0 "$TMP/wd"
                expect "launch rc=0"
                expect "wait rc=0"
                expect "completed 128"
            fi
            count=$((count + 1))
            echo "ok: async $be $ver"
        done
    done
    if [ "$count" = 0 ]; then exit 77; fi
    exit 0
fi

"$FICSHC" --check "$SRC/cases/J1_async.fsc"
"$FICSHC" --gpu=off "$SRC/cases/J1_async.fsc" -o "$TMP/off"
run 0 "$TMP/off"
for target in x86_64-linux aarch64-linux aarch64-android x86_64-windows aarch64-macos x86_64-macos; do
    "$FICSHC" "--target=$target" --gpu=vulkan:1.4 "$SRC/j1_smoke.fsc" -o "$TMP/cross"
done
"$FICSHC" --shared --gpu=vulkan:1.4 "$SRC/j1_smoke.fsc" -o "$TMP/shared.so"

for memory in fast off; do
    "$FICSHC" "--memory=$memory" "$SRC/j1_vk.fsc" -o "$TMP/vk"
    run 0 "$TMP/vk"
    run 0 "$TMP/vk" sync
    if [ "$memory" = off ]; then
        run 0 "$TMP/vk" sync free
    else
        run 134 "$TMP/vk" sync free
        expect "gpu_free: buffer is still in flight"
    fi
done

# Reuse phase3b's device, module and allocation mocks. Replace the stream
# functions with a deferred implementation that cannot use the default stream.
awk '/^cat > .*mock_cuda.fsc/ {seen=1; next} seen && /^EOF$/ {exit} seen' "$ROOT/tests/test_gpu_phase3b.sh" |
    sed -e '/^@export fn cuInit(/d' -e '/^@export fn cuStream/d' -e '/^@export @allow(mem_all) fn cuMemsetD8_v2/,/^}/d' \
        -e '/^@export @allow(mem_all) fn cuMemcpy/,/^}/d' \
        -e '/^@export @allow(mem_all) fn cuLaunchKernel/,$d' >"$TMP/driver.fsc"
echo '@export fn cuInit(flags: u32) -> i32 { blocked = mc_env_i64("J1_HANG", 0) != 0; return 0i32 }' >>"$TMP/driver.fsc"
cat "$SRC/j1_cuda.fsc" >>"$TMP/driver.fsc"
"$FICSHC" --shared --soname libcuda.so.1 "$TMP/driver.fsc" -o "$TMP/libcuda.so.1"
(
export LD_LIBRARY_PATH="$TMP" FICSH_GPU_BACKEND=nvidia
for memory in off fast verified strict provenance tsan full; do
    for opt in -O0 -O2; do
        "$FICSHC" "$opt" "--memory=$memory" --gpu-trap=fast --gpu=nvidia:sm_89 "$SRC/j1_smoke.fsc" -o "$TMP/smoke"
        run 0 "$TMP/smoke" mock
        expect "async ok"
    done
done
"$FICSHC" --gpu=nvidia:sm_89 "$SRC/j1_buffer.fsc" -o "$TMP/buffer"
"$FICSHC" --gpu=nvidia:sm_89 --memory=off --gpu-trap=fast "$SRC/j1_buffer.fsc" -o "$TMP/buffer_off"
"$FICSHC" --gpu=nvidia:sm_89 "$SRC/j1_copy.fsc" -o "$TMP/copy"
"$FICSHC" --gpu=nvidia:sm_89 --memory=off "$SRC/j1_copy.fsc" -o "$TMP/copy_off"
copies
"$FICSHC" --gpu=nvidia:sm_89 "$SRC/j1_trap.fsc" -o "$TMP/trap"
traps
"$FICSHC" --gpu=nvidia:sm_89 --gpu-watchdog=50 "$SRC/j1_wd.fsc" -o "$TMP/wd"
watchdog
if [ "${FICSH_GPU_TEST_TIMEOUT:-0}" = 1 ]; then
    J1_HANG=1 run 0 "$TMP/trap" h
    expect "timeout pending"
fi
)
echo "PASS J1 async offline"
# Isolate live detection and compilation from the mock loader environment.
status=0
"$0" "$FICSHC" live || status=$?
if [ "$status" -ne 0 ] && [ "$status" -ne 77 ]; then exit "$status"; fi
