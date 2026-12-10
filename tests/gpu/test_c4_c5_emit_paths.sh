#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# C4 + C5 regression suite (offline; no GPU needed):
#   1. Unified --gpu-emit-only artifact writer across SPIR-V, AMDGPU, NVIDIA SASS, and NVIDIA PTX.
#   2. -o <dir>/ matches --gpu-emit-dir=<dir>; -o <file> allowed iff 1 artifact; multi-artifact -o fails cleanly.
#   3. -o + --gpu-emit-dir conflict rejected; case-folded / _<n> SPIR-V stem uniqueness.
#   4. Missing/nested/redundant-slash directories created by --gpu-emit-dir and -o <dir>/ (incl. --debug-gpu=asm).
#   5. --check & non-emit-only create nothing; file-in-path and >511B path errors across all 4 backends (incl. PTX).
#   6. -o missing/dir/file still fails without creating parent directories.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
case "$FICSHC" in
    /*) ;;
    *) FICSHC="$(cd "$(dirname "$FICSHC")" && pwd)/$(basename "$FICSHC")" ;;
esac
. "$ROOT/tests/gpu/gpu_env.sh"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

mkdir -p "$TMP/src/mods"
cat > "$TMP/src/two.fsc" << 'SRC'
@kernel(workgroup = [64, 1, 1])
fn vec_add(dst: *global f32, a: *const global f32, n: u32) {
    let i = @global_id_x()
    if i < n { dst[i] = dst[i] + a[i] }
}
@kernel(workgroup = [64, 1, 1])
fn vec_mul(dst: *global f32, a: *const global f32, n: u32) {
    let i = @global_id_x()
    if i < n { dst[i] = dst[i] * a[i] }
}
fn main() -> i64 { return 0 }
SRC

for m in ka kb; do
cat > "$TMP/src/mods/$m.fsc" << 'SRC'
@kernel(workgroup = [64, 1, 1])
fn scale(dst: *global f32, n: u32) {
    let i = @global_id_x()
    if i < n { dst[i] = dst[i] * 2.0f32 }
}
SRC
done

cat > "$TMP/src/dup.fsc" << 'SRC'
import mods.ka
import mods.kb
@kernel(workgroup = [64, 1, 1])
fn scale_0(dst: *global f32, n: u32) {
    let i = @global_id_x()
    if i < n { dst[i] = dst[i] * 4.0f32 }
}
@kernel(workgroup = [64, 1, 1])
fn Foo(dst: *global f32, n: u32) {
    let i = @global_id_x()
    if i < n { dst[i] = dst[i] * 5.0f32 }
}
@kernel(workgroup = [64, 1, 1])
fn foo(dst: *global f32, n: u32) {
    let i = @global_id_x()
    if i < n { dst[i] = dst[i] * 6.0f32 }
}
fn main() -> i64 { return 0 }
SRC

TWO="$TMP/src/two.fsc"
DUP="$TMP/src/dup.fsc"
KA="$TMP/src/mods/ka.fsc"
ALL="vulkan:1.4,vulkan:1.3,amd:gfx1101,amd:gfx1100,nvidia:sm_89,nvidia:sm_61,nvidia-ptx:sm_89"

fail() { echo "FAIL: $*" >&2; exit 1; }
files() { (cd "$1" && find . -type f | sed 's#^\./##' | LC_ALL=C sort | tr '\n' ' '); }

# 1. Reference: missing nested --gpu-emit-dir creates parents and writes all 9 artifacts
"$FICSHC" --gpu="$ALL" --gpu-emit-only --gpu-emit-dir="$TMP/ref/nested/out" "$TWO"
[ "$(files "$TMP/ref/nested/out")" = "vec_add.gfx1100.hsaco vec_add.gfx1101.hsaco vec_add.ptx vec_add.sm_61.cubin vec_add.sm_89.cubin vec_add.vk13.spv vec_add.vk14.spv vec_mul.vk13.spv vec_mul.vk14.spv " ] \
    || fail "reference file set: $(files "$TMP/ref/nested/out")"
echo "  ok: missing nested --gpu-emit-dir writes 9 distinct artifacts"

# 2. -o <missing/dir>/ creates directory and matches --gpu-emit-dir byte for byte
"$FICSHC" --gpu="$ALL" --gpu-emit-only -o "$TMP/od/sub/" "$TWO"
diff -r "$TMP/ref/nested/out" "$TMP/od/sub" || fail "-o <dir>/ differs from --gpu-emit-dir"
echo "  ok: -o <missing/dir>/ == --gpu-emit-dir"

# 3. Single artifact goes to -o <file> across all 4 backends (even with 2 kernels in native code object)
one() {
    local tgt="$1" want="$2" out="$3" src="$4"
    rm -rf "$TMP/one"; mkdir -p "$TMP/one/ref"
    "$FICSHC" --gpu="$tgt" --gpu-emit-only --gpu-emit-dir="$TMP/one/ref" "$src"
    "$FICSHC" --gpu="$tgt" --gpu-emit-only "$src" -o "$TMP/one/$out"
    cmp "$TMP/one/ref/$want" "$TMP/one/$out" || fail "-o $out for $tgt"
}
one amd:gfx1101 vec_add.hsaco k.hsaco "$TWO"
one nvidia:sm_89 vec_add.cubin k.cubin "$TWO"
one nvidia-ptx:sm_89 vec_add.ptx k.ptx "$TWO"
one vulkan:1.4 scale.spv k.spv "$KA"
echo "  ok: -o names the file when exactly one artifact is produced"

# 4. Multiple artifacts with -o <file> fails cleanly and writes nothing to cwd
neg() {
    local tgt="$1" src="$2"
    rm -rf "$TMP/neg"; mkdir -p "$TMP/neg"
    ( cd "$TMP/neg" && ! "$FICSHC" --gpu="$tgt" --gpu-emit-only "$src" -o "$TMP/neg/out.bin" 2>"$TMP/neg.err" ) \
        || fail "-o with several artifacts ($tgt) was accepted"
    grep -q "^ficshc error: -o names one file, but --gpu-emit-only produces [0-9]* artifacts" "$TMP/neg.err" \
        || fail "message ($tgt): $(cat "$TMP/neg.err")"
    [ -z "$(files "$TMP/neg")" ] || fail "files written despite error ($tgt): $(files "$TMP/neg")"
}
neg vulkan:1.4,vulkan:1.3 "$KA"
neg vulkan:1.4 "$TWO"
neg amd:gfx1101,vulkan:1.4 "$KA"
neg nvidia:sm_89,nvidia-ptx:sm_89 "$TWO"
neg amd:gfx1101,amd:gfx1100 "$TWO"
neg nvidia:sm_89,nvidia:sm_61 "$TWO"
echo "  ok: several artifacts with -o <file> errors cleanly and writes nothing"

# 5. -o with --gpu-emit-dir is an error
if "$FICSHC" --gpu=vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$TMP/ref/nested/out" -o "$TMP/x.spv" "$TWO" 2>"$TMP/both.err"; then
    fail "-o with --gpu-emit-dir accepted"
fi
grep -q "cannot be combined with --gpu-emit-dir" "$TMP/both.err" || fail "message: $(cat "$TMP/both.err")"
echo "  ok: -o with --gpu-emit-dir is rejected"

# 6. Duplicate kernel names from different modules + `scale_0` + `Foo`/`foo` case-folding
"$FICSHC" --gpu=vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$TMP/dup" "$DUP"
[ "$(ls "$TMP/dup" | wc -l)" = 5 ] || fail "5 kernels -> $(files "$TMP/dup")"
[ "$(ls "$TMP/dup" | tr A-Z a-z | sort -u | wc -l)" = 5 ] || fail "case-folded collision: $(files "$TMP/dup")"
[ -f "$TMP/dup/scale_0.spv" ] || fail "kernel scale_0 lost its name"
echo "  ok: duplicate and case-folded kernel names stay distinct (scale_0 preserved)"

# 7. No -o / --gpu-emit-dir uses cwd; explicit -o a.out is honored
mkdir -p "$TMP/cwd"
( cd "$TMP/cwd" && "$FICSHC" --gpu=vulkan:1.4,amd:gfx1101 --gpu-emit-only "$TWO" )
[ "$(files "$TMP/cwd")" = "vec_add.hsaco vec_add.spv vec_mul.spv " ] || fail "cwd: $(files "$TMP/cwd")"
( cd "$TMP/cwd" && rm -f * && "$FICSHC" --gpu=vulkan:1.4 --gpu-emit-only "$KA" -o a.out && [ -s a.out ] ) \
    || fail "-o a.out not written"
echo "  ok: cwd default unchanged and explicit -o a.out honored"

# 8. Redundant slashes, `./`, `.` and `--debug-gpu=asm --gpu-emit-dir=<missing>`
(
    cd "$TMP"
    "$FICSHC" --gpu=vulkan:1.4 --gpu-emit-only --gpu-emit-dir="r1//r2///r3/" "$KA"
    [ -s "$TMP/r1/r2/r3/scale.spv" ] || fail "redundant slashes"
    "$FICSHC" --gpu=vulkan:1.4 --gpu-emit-only --gpu-emit-dir="./rel_d/sub" "$KA"
    [ -s "$TMP/rel_d/sub/scale.spv" ] || fail "./ prefix dir"
    mkdir -p "$TMP/dot_d"
    ( cd "$TMP/dot_d" && "$FICSHC" --gpu=vulkan:1.4 --gpu-emit-only --gpu-emit-dir=. "$KA" && [ -s scale.spv ] ) \
        || fail "--gpu-emit-dir=."
    "$FICSHC" --gpu=vulkan:1.4 --gpu-emit-only --debug-gpu=asm --gpu-emit-dir="$TMP/asm_missing/sub" "$KA" 2>"$TMP/asm_d.err"
    ls "$TMP/asm_missing/sub"/scale*.s >/dev/null 2>&1 || fail "missing .s file in missing emit-dir"
)
echo "  ok: mkdir_p handles redundant slashes, ./, ., and --debug-gpu=asm"

# 9. --check and non---gpu-emit-only never create --gpu-emit-dir
"$FICSHC" --check --gpu=vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$TMP/should_not_exist_chk" "$KA"
[ ! -e "$TMP/should_not_exist_chk" ] || fail "--check created emit-dir"
"$FICSHC" --gpu=vulkan:1.4 --gpu-emit-dir="$TMP/should_not_exist_noemit" "$TWO" -o "$TMP/host_bin"
[ ! -e "$TMP/should_not_exist_noemit" ] || fail "non-emit-only created emit-dir"
echo "  ok: --check and non-emit-only create no directory"

# 10. File blocking directory (text + JSON), >511B path on all 4 backends (incl. PTX), and -o missing/dir/file
touch "$TMP/afile"
if "$FICSHC" --gpu=vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$TMP/afile/sub" "$KA" 2>"$TMP/blk_txt.err"; then
    fail "blocked emit-dir succeeded"
fi
grep -q "cannot write output file: $TMP/afile/sub/scale.spv" "$TMP/blk_txt.err" || fail "blocked text: $(cat "$TMP/blk_txt.err")"
if "$FICSHC" --diagnostics=json --gpu=vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$TMP/afile/sub" "$KA" >"$TMP/blk_json.out" 2>&1; then
    fail "blocked emit-dir json succeeded"
fi
grep -q '"file":".*afile/sub/scale.spv"' "$TMP/blk_json.out" || fail "blocked json: $(cat "$TMP/blk_json.out")"

LONG_DIR="$TMP/$(printf 'd%.0s' $(seq 1 515))"
for tgt in vulkan:1.4 amd:gfx1101 nvidia:sm_89 nvidia-ptx:sm_89; do
    rc=0
    "$FICSHC" --gpu="$tgt" --gpu-emit-only --gpu-emit-dir="$LONG_DIR" "$KA" > /dev/null 2>"$TMP/long.err" || rc=$?
    [ "$rc" -eq 1 ] || fail "long path ($tgt) expected rc=1, got $rc"
    grep -q "limit is 511 bytes" "$TMP/long.err" || fail "long path ($tgt) msg: $(cat "$TMP/long.err")"
done

if "$FICSHC" --gpu=vulkan:1.4 --gpu-emit-only -o "$TMP/no_parent_g/out.spv" "$KA" 2>"$TMP/no_p_g.err"; then
    fail "-o missing/dir/out.spv created parent"
fi
[ ! -e "$TMP/no_parent_g" ] || fail "-o missing/dir/out.spv created $TMP/no_parent_g"
if "$FICSHC" "$TWO" -o "$TMP/no_parent_h/out.bin" 2>"$TMP/no_p_h.err"; then
    fail "host -o missing/dir/out created parent"
fi
[ ! -e "$TMP/no_parent_h" ] || fail "host -o created parent"
echo "  ok: blocked path, >511B path (incl. PTX), and -o missing/dir/file checks passed"

gpu_summary
echo "PASS: test_c4_c5_emit_paths.sh"
