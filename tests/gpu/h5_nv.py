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


def build(name, src, sm, backend='nvidia', opt='-O2', traps=False):
    out = WORK / f'{name}-{backend}-{sm}-{opt}'
    out.mkdir(exist_ok=True)
    source = WORK / (name + '.fsc')
    source.write_text(src + '\nfn main() -> i64 { return 0 }\n')
    cmd = [CC, opt, '--debug-gpu=verify', '--gpu-trap=fast' if traps else '--gpu-trap=off', '--gpu-emit-only',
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

# Reuse the cross-backend oracle. The shared test has 64 lanes per word,
# including lanes whose first CAS guess is wrong and which must retry.
sys.path.insert(0, str(ROOT / 'tests/gpu'))
import k14_atomics64_lib as L


def check_rmw(sm):
    obj = build('rmw', L.kernels(), sm)
    ks = S.parse_cubin(obj)[1]
    # Hopper changed the global S64 type from 5 to 3. U64 stays 2. Shared
    # EXCH and CAS are the only native 64-bit integer operations used.
    seen = set()
    for i in ks['gret']['insts']:
        if i['mnem'] == 'ATOMG':
            word = i['w'] if sm < 70 else i['word']
            op = (word >> (52 if sm < 70 else 87)) & 15
            ty = (word >> (49 if sm < 70 else 73)) & (15 if sm >= 90 else 7)
            if op in (1, 2):
                seen.add((op, ty))
    signed = 3 if sm >= 90 else 5
    assert seen == {(1, 2), (1, signed), (2, 2), (2, signed)}, (sm, seen)
    for i in ks['lret']['insts']:
        if i['mnem'] == 'ATOMS':
            op = i['w'] >> 52 & 15 if sm < 70 else i['word'] >> 87 & 15
            assert op == 8, (sm, op)
    assert any(i['mnem'] in ('ATOM.CAS', 'ATOMS.CAS') for i in ks['lret']['insts'])
    src, srci, m, mi = L.inputs()
    for kernel in ('gret', 'lret'):
        mem = R.make_mem('nvidia')
        bufs = [m, mi, [0] * L.NR, [0] * L.NRI, src, srci]
        if kernel == 'lret':
            bufs = [[0] * L.NM, [0] * L.NMI, *bufs[2:], m, mi]
        addrs = [mem.alloc(8 * len(v), struct.pack(f'<{len(v)}Q', *v)) for v in bufs]
        args = b''.join(R.pack_slice(a, len(v)) for a, v in zip(addrs, bufs))
        args += struct.pack('<Qq', L.N_PARAM, L.NI_PARAM)
        R.run_bin('nvidia', obj, kernel, (2, 1, 1), (64, 1, 1), mem, args, max_steps=50000)
        L.check(kernel, *(list(struct.unpack(f'<{len(v)}Q', mem.read_bytes(a, 8 * len(v))))
                          for a, v in zip(addrs[:4], bufs)))



POISON = """
@kernel(workgroup = [32, 1, 1])
fn poison(buf: []global u64) {
    @shared var ctr: [1]u64
    let i = @local_id_x()
    if i == 0u32 { ctr[0] = 1u64 }
    @barrier_workgroup()
    let k = (i & 1u32) * 0x01000000u32
    let old = @atomic_fetch_add(&ctr[k], 0x100000001u64, acq_rel)
    @barrier_workgroup()
    buf[i] = old
    if i == 0u32 { buf[32] = ctr[0] }
}
"""


def check_poison(sm):
    obj = build('poison', POISON, sm, traps=True)
    mem = R.make_mem('nvidia')
    p = mem.alloc(33 * 8, bytes(33 * 8))
    trap = mem.alloc(64, bytes(64))
    R.run_bin('nvidia', obj, 'poison', (1, 1, 1), (32, 1, 1), mem, R.pack_slice(p, 33),
              trap_addr=trap, has_traps=True, max_steps=5000)
    assert mem.read_u(trap, 4) == 2
    got = struct.unpack('<33Q', mem.read_bytes(p, 33 * 8))
    assert sorted(got[:32:2]) + [got[32]] == [1 + i * 0x100000001 for i in range(17)], (sm, got)
    assert not any(got[1::2]), (sm, got)


SIGNED = """
@kernel fn signed_ops(a: []global i64, v: i64) {
    @shared var s: [1]i64
    a[1] = @atomic_fetch_add(&a[0], v, relaxed)
    a[2] = @atomic_fetch_sub(&s[0], v, relaxed)
}
"""
for target in (60, 89):
    ptx = Path(build('signed', SIGNED, target, 'nvidia-ptx')).read_text()
    assert ptx.count('.add.u64 ') == 2 and '.add.s64 ' not in ptx, ptx

for target in (61, 89, 90, 120):
    check_rmw(target)
    check_poison(target)
print('H5: contended and per-lane signed and unsigned 64-bit RMW passed')

# The simulators serialize memory. Check the actual machine fields and PTX
# order independently of their numerical results, including no extra fence
# for relaxed accesses. The final ordinary store retains every load.
def order_cases():
    src, cases = [], {}
    orders = ('relaxed', 'acquire', 'release', 'acq_rel', 'seq_cst')
    for order in orders[1:]:
        name = f'f_{order}'
        src.append(f'@kernel fn {name}() {{ @atomic_fence({order}) }}')
        cases[name] = ('global', ['fence'])
    src.append('@kernel fn warp() { @barrier_subgroup() }')
    for space, ptr in [('global', '&buf[0]'), ('shared', '&a[0]')]:
        for op, fmt in [('ld', '@atomic_load({}, {})'), ('st', '@atomic_store({}, v, {})'),
                        ('add', '@atomic_fetch_add({}, v, {})'), ('cas', '@atomic_cas_val({}, 0u32, v, {}, relaxed)')]:
            for order in orders:
                if op == 'ld' and order in ('release', 'acq_rel') or op == 'st' and order in ('acquire', 'acq_rel'):
                    continue
                name = f'{space}_{op}_{order}'
                code = fmt.format(ptr, order)
                if op != 'st':
                    code = 'buf[1] = ' + code
                shared = '@shared var a: [1]u32' if space == 'shared' else ''
                src.append(f'@kernel fn {name}(buf: []global u32, v: u32) {{ {shared}\n{code} }}')
                ops = ['fence'] if order in ('release', 'acq_rel', 'seq_cst') else []
                ops.append(op)
                if order in ('acquire', 'acq_rel', 'seq_cst') and op != 'st':
                    ops.append('fence')
                cases[name] = (space, ops)
    return '\n'.join(src), cases


def check_sass_order(sm, src, cases):
    obj = build('order', src, sm)
    ks = S.parse_cubin(obj)[1]
    for name, (space, ops) in cases.items():
        shared = space == 'shared'
        fence = ['MEMBAR']
        if not shared and sm >= 70:
            fence += ['ERRBAR'] + (['CGAERRBAR'] if sm >= 90 else []) + ['CCTL.IVALL']
        atomic = 'ATOMS' if shared else 'ATOMG'
        names = {'ld': ['LDS' if shared else 'LDG'], 'st': ['STS' if shared else 'STG'],
                 'cas': [atomic + '.CAS' if sm >= 70 else 'ATOM.CAS'], 'add': [atomic], 'fence': fence}
        want = [m for op in ops for m in names[op]]
        if any(op in ops for op in ('ld', 'add', 'cas')):
            want.append('STG')
        got = []
        for ins in ks[name]['insts']:
            m = ins['mnem']
            if m == 'MEMBAR':
                if sm < 70:
                    assert (ins['w'] & 0x3ff) == (0 if shared else 0x101), (sm, name)
                else:
                    assert (ins['word'] >> 76 & 7) == (0 if shared else 2), (sm, name)
            if m.startswith('ATOM') or m in ('MEMBAR', 'ERRBAR', 'CGAERRBAR', 'CCTL.IVALL', 'LDG', 'LDS', 'STG', 'STS'):
                got.append(m)
            if m in ('LDG', 'STG') and not shared and (m == 'LDG' or 'st' in ops):
                if sm < 70:
                    assert (ins['w'] >> 46 & 3) == 3, (sm, name)
                else:
                    assert (ins['word'] >> 77 & 15) == (10 if sm < 80 else 7), (sm, name)
        assert got == want, (sm, name, got, want)
    warp = ks['warp']['insts']
    assert any((i['mnem'] == 'WARPSYNC' and (i['word'] >> 32 & 0xffffffff) == 0xffffffff) if sm >= 70
               else (i['mnem'] == 'MEMBAR' and (i['w'] & 0x3ff) == 0) for i in warp), sm


def check_ptx_order(sm, src, cases):
    import sim_nv_ptx as P
    text = Path(build('order', src, sm, 'nvidia-ptx')).read_text()
    ks = P.parse_ptx(text)
    for name, (space, ops) in cases.items():
        shared = space == 'shared'
        scope = 'cta' if shared else 'gpu'
        sem = f'relaxed.{scope}.' if sm >= 70 else 'volatile.'
        atom = f'atom.{sem if sm >= 70 else ""}{space}.'
        names = {'ld': f'ld.{sem}{space}.b32', 'st': f'st.{sem}{space}.b32', 'cas': atom + 'cas.b32',
                 'add': atom + 'add.u32', 'fence': 'membar.cta' if shared else 'membar.gl'}
        want = [names[op] for op in ops]
        got = ['.'.join(op) for _, _, op, _, _ in ks[name].insts if op[0] in ('membar', 'atom')
               or op[0] in ('ld', 'st') and op[1] in ('relaxed', 'volatile')]
        assert got == want, (sm, name, got, want)
    mask = 'match.any.sync.b32' if sm >= 70 else 'activemask.b32'
    assert mask in text and 'bar.warp.sync %ts4;' in text
    P.run_kernel(text, 'warp', (1, 1, 1), (17, 1, 1), R.make_mem('nvidia'), bytes(ks['warp'].param_size))


source, cases = order_cases()
for target in SMS:
    check_sass_order(target, source, cases)
for target in (60, 70, 89):
    check_ptx_order(target, source, cases)
print('H5: SASS and PTX ordering matrix and subgroup barriers passed')


def check_collectives(sm):
    import sim_nv_ptx as P
    from h2_trap_lib import ptx_params
    ops = ['add', 'min', 'max', 'inclusive_add', 'exclusive_add', 'shuffle', 'shuffle_up',
           'shuffle_down', 'shuffle_xor', 'rotate']
    src = ''
    for kind in ('u64', 'i64', 'f64'):
        src += f'@kernel fn sg_{kind}(buf: []global {kind}) {{\nlet i = @local_id_x()\nlet x = buf[i]\n'
        for j, op in enumerate(ops, 1):
            arg = '' if j <= 5 else ', 3u32'
            src += f'buf[{32 * j}u32 + i] = @subgroup_{op}(x{arg})\n'
        src += '}\n'
        src += f'@kernel fn partial_{kind}(buf: []global {kind}) {{\nlet i = @local_id_x()\nlet x = buf[i]\n'
        for j, op in enumerate(ops[:5], 1):
            src += f'buf[{32 * j}u32 + i] = @subgroup_{op}(x)\n'
        src += '}\n'
    text = Path(build('sg', src, sm, 'nvidia-ptx')).read_text()
    for prefix, n in [('sg', 32), ('partial', 17)]:
        for kind, fmt in [('u64', 'Q'), ('i64', 'q'), ('f64', 'd')]:
            name = f'{prefix}_{kind}'
            vals = [i * 0x100000001 + 0xfffffff0 for i in range(n)]
            if fmt == 'q':
                vals[1::2] = [-x for x in vals[1::2]]
            if fmt == 'Q':
                vals[0] += 1 << 63
            if fmt == 'd':
                vals = [(i - 7) * 0.25 for i in range(n)]
            expected = [[sum(vals)] * n, [min(vals)] * n, [max(vals)] * n,
                        [sum(vals[:i+1]) for i in range(n)], [sum(vals[:i]) for i in range(n)]]
            if n == 32:
                expected.extend([[vals[3]] * n, vals[:3] + vals[:-3], vals[3:] + vals[-3:],
                                 [vals[i ^ 3] for i in range(n)], vals[3:] + vals[:3]])
            mem = R.make_mem('nvidia')
            data = struct.pack(f'<{n}{fmt}', *vals).ljust(352 * 8, b'\0')
            addr = mem.alloc(len(data), data)
            wg, grid = (n, 1, 1), (1, 1, 1)
            params = ptx_params(text, name, R.pack_slice(addr, 352), 0, grid, wg)
            P.run_kernel(text, name, grid, wg, mem, params, max_steps=200000)
            for j, want in enumerate(expected, 1):
                got = list(struct.unpack(f'<{n}{fmt}', mem.read_bytes(addr + 256 * j, n * 8)))
                assert got == want, (sm, name, ops[j-1], got[0], want[0])


for target in (60, 89):
    check_collectives(target)
print('H5: u64/i64/f64 PTX shuffle, reductions and scans passed')
