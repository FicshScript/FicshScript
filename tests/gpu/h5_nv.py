# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""NVIDIA atomic width, operand and ordering checks, independent of hardware."""
from pathlib import Path
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import run_gpu_isa_sim as R
import sim_nv_cubin as S

CC, WORK = sys.argv[1], Path(sys.argv[2])
SMS = (61, 70, 75, 80, 89, 90, 100, 120)


def build(name, src, sm, backend='nvidia', opt='-O2'):
    out = WORK / f'{name}-{backend}-{sm}-{opt}'
    out.mkdir(exist_ok=True)
    source = WORK / (name + '.fsc')
    source.write_text(src + '\nfn main() -> i64 { return 0 }\n')
    cmd = [CC, opt, '--debug-gpu=verify', '--gpu-trap=off', '--gpu-emit-only',
           f'--gpu={backend}:sm_{sm}', f'--gpu-emit-dir={out}', str(source)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f'{cmd}\n{p.stderr}')
    obj, = out.glob('*.cubin' if backend == 'nvidia' else '*.ptx')
    subprocess.run([sys.executable, '-I', str(ROOT / 'tools/verify_nv_cubin.py'), str(obj)] +
                   (['--expect-sm', str(sm)] if backend == 'nvidia' else ['--ptx']),
                   check=True, stdout=subprocess.DEVNULL)
    return str(obj)


CAS = """
@kernel(workgroup = [1, 1, 1])
fn cas64(buf: []global u64) {
    @shared var a: [1]u64
    let x = buf[0]
    let y = buf[1]
    a[0] = x
    buf[2] = @atomic_cas_val(&a[0], x, y, relaxed, relaxed)
    buf[3] = @atomic_cas_val(&a[0], x, 0u64, relaxed, relaxed)
    buf[4] = a[0]
    buf[5] = @atomic_cas_val(&buf[0], x, y, relaxed, relaxed)
    buf[6] = @atomic_cas_val(&buf[0], x, 0u64, relaxed, relaxed)
}
"""


def check_cas(sm):
    obj = build('cas', CAS, sm)
    if sm < 70:
        # Pascal ptxas 12.8: ATOMS.CAS.64 = ee50, ATOM.E.CAS.64 = eef3.
        words = [i['w'] >> 48 for i in S.parse_cubin(obj)[1]['cas64']['insts'] if i['mnem'] == 'ATOM.CAS']
        assert sorted(words) == [0xee50, 0xee50, 0xeef3, 0xeef3], [hex(w) for w in words]
    x, y = 0xabcd123400000007, 0x1234567800000007
    mem = R.make_mem('nvidia')
    addr = mem.alloc(56, struct.pack('<7Q', x, y, 0, 0, 0, 0, 0))
    R.run_bin('nvidia', obj, 'cas64', (1, 1, 1), (1, 1, 1), mem, R.pack_slice(addr, 7))
    got = struct.unpack('<7Q', mem.read_bytes(addr, 56))
    assert got == (y, y, x, y, y, x, y), (sm, got)


for target in SMS:
    check_cas(target)
print('H5: 64-bit shared and global CAS success and high-word mismatch passed')
