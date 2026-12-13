#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Inspect the actual linked bundle and exercise std.gpu image selection without a device.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

cat > "$TMP/check.fsc" <<'EOF'
import std.gpu
@kernel(workgroup = [64, 1, 1])
fn bump(out: []global u32) {
    let i = @global_id_x()
    when vulkan_version == "1.3" { out[i] = i + 13u32 }
    else { out[i] = i + 1u32 }
}
fn main(argc: i64, argv: **u8) -> i64 {
    // Keep a launch site so the linker embeds the bundle. Tests run with no arguments.
    if argc > 1 {
        var q: GpuQueue
        var buf: GpuBuf[u32]
        var cfg: GpuLaunchCfg
        return @gpu_launch(&q, cfg, bump, gpu_slice[u32](&buf))
    }
    let b = __ficsh_gpu_bundle()
    if b == null { return 1 }
    for i in 0..2 {
        var isa = GpuAmdIsa { sub: 1100 + i }
        if gpu_amd_pick_meta(b, 0, &isa, 1, 0) == null { return 2 }
        if gpu_cuda_find_sass_meta(b, 0, 80 + i * 9, false) == null { return 3 }
        let m = gpu_bundle_find_meta(b, 0, GPU_BACKEND_VULKAN, 13 + i)
        if m == null || gpu_rd32(m, 8) as i64 != 13 + i { return 4 }
    }
    return 0
}
EOF

build() { "$FICSHC" -I "$ROOT" "$TMP/check.fsc" "$@"; }
native=amd:gfx1100,amd:gfx1101,nvidia:sm_80,nvidia:sm_89
mixed=vulkan:1.3,vulkan:1.4,$native
build -o "$TMP/default"
build --gpu=auto -o "$TMP/auto"
build --gpu=vulkan -o "$TMP/vulkan"
build --gpu="$native,nvidia-ptx:sm_80" --gpu=auto -o "$TMP/reset"
build --gpu=auto --gpu "$native" -o "$TMP/native"
build --gpu="$mixed" -o "$TMP/mixed"
build --gpu="$mixed,nvidia-ptx:sm_80" -o "$TMP/ptx"
build --gpu-emit-only --gpu-emit-dir="$TMP/default_emit"
build --gpu="$mixed,nvidia-ptx:sm_80" --gpu-emit-only --gpu-emit-dir="$TMP/all_emit"

python3 -I - "$TMP" <<'PY'
from pathlib import Path
import struct, sys

root = Path(sys.argv[1])
vk = {(1, 14): 'bump.vk14.spv'}
native = {(2, 1100): 'bump.gfx1100.hsaco', (2, 1101): 'bump.gfx1101.hsaco',
          (3, 80): 'bump.sm_80.cubin', (3, 89): 'bump.sm_89.cubin'}
mixed = {**vk, (1, 13): 'bump.vk13.spv', **native}
ptx = {**mixed, (4, 80): 'bump.ptx'}

def check(name, targets):
    data = (root / name).read_bytes()
    assert data.count(b'FICSHGPU') == 1, name
    data = data[data.index(b'FICSHGPU'):]
    version, kernels, blobs, entries = struct.unpack_from('<4I', data, 8)
    assert (version, kernels, blobs, entries) == (2, 1, len(targets), len(targets)), (name, blobs, entries)
    # v2 header + one kernel, then 88-byte metadata and 16-byte blob records.
    seen = {}
    for i in range(entries):
        kid, backend, arch, index = struct.unpack_from('<4I', data, 56 + i * 88)
        assert kid == 0 and index < blobs, (name, kid, index)
        filename = targets[backend, arch]
        offset, size = struct.unpack_from('<QQ', data, 56 + entries * 88 + index * 16)
        reference = (root / 'all_emit' / filename).read_bytes()
        if backend == 4:
            reference += b'\0'  # PTX is NUL-terminated in the bundle
        assert data[offset:offset + size] == reference, (name, filename)
        seen[backend, arch] = index
    assert seen.keys() == targets.keys() and len(set(seen.values())) == blobs, (name, seen)

for name in ('default', 'auto', 'vulkan', 'reset'):
    check(name, vk)
for name, targets in [('native', native), ('mixed', mixed), ('ptx', ptx)]:
    check(name, targets)
assert sorted(p.name for p in (root / 'default_emit').iterdir()) == ['bump.spv']
assert (root / 'default_emit/bump.spv').read_bytes() == (root / 'all_emit/bump.vk14.spv').read_bytes()
assert {p.name for p in (root / 'all_emit').iterdir()} == set(ptx.values())
PY

"$TMP/mixed"
"$TMP/ptx"
gpu_summary
echo "PASS: Vulkan-only defaults, explicit native and PTX images, and multi-architecture selection"
