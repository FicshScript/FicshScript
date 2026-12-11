# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""K17: kernels, inputs and the exact reference for tests/gpu/test_k17_amd_simd.sh.

One kernel per 128-bit SIMD type a GPU kernel may use (f32x4, i32x4, u32x4, f64x2, u8x16). Each runs on 2 workgroups
of 64 lanes; lane i loads its vectors x = a[i], y = b[i], z = c[i] from global memory and stores one result vector per
vector operation to r and one result scalar per scalar operation to s (u8x16 also stores eq_mask results to m and
eq_mask4 results to q). Operations: + - * & | ^ (and / .sqrt .fma on float vectors, .min on u8x16), splat of a
uniform kernel parameter and of a lane, constructors, compound assignment, a vector merged at a divergent if, a
vector carried by a loop, an @shared round trip, a private array with a dynamic index, uniform vector arithmetic,
.hadd, lane reads (also of uniform vectors, whose results live in scalar registers), .eq_mask / .eq_mask4.

Inputs mix edge values (NaN, +-0, +-inf, the largest finite value, 1.0; 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF; bytes 0,
0x7F, 0x80, 0xFF) with pseudo-random ones, so every integer lane operation wraps and every special float case is hit.
f32 inputs avoid subnormals (Vulkan devices may flush them) and keep quotients in range.

Reference: f32 + - * / sqrt are computed in f64 and rounded once to f32 (exact for these operations); f32 fma rounds
the exact result (round-to-odd in f64, then to f32); f64 uses Python floats (math.fma for fma). f32x4.hadd adds
(x0 + x2) + (x1 + x3), the order of both host backends; integer lanes wrap; u8x16.hadd is the byte sum mod 256.
A NaN result must be a NaN (any payload); every other result must match bit for bit (check mode "exact": the AMD
simulator and AMD hardware, where .sqrt is correctly rounded like the scalar @sqrt since K18). On Vulkan (mode
"vulkan") division and sqrt follow the SPIR-V precision rules and subnormal operands or results may be flushed;
everything else (hadd order, fma fused, bit moves) is still exact.
"""

import math
import struct
from fractions import Fraction

NL = 128                      # lanes: 2 workgroups x 64
TYPES = ["f32x4", "i32x4", "u32x4", "f64x2", "u8x16"]
VK_TYPES = TYPES   # u8x16 is a uvec4 on Vulkan (G4)
# k_u8x16 uses u8 scalars (splat of `n as u8`, lane reads, hadd), so it needs the Int8 capability; on Vulkan 1.0 the
# runtime enables it through VK_KHR_shader_float16_int8 where the device offers shaderInt8 (G5) and otherwise refuses
# the launch (GPU_ERR_UNSUPPORTED, "requires capability i8").
# k_u8x16w (below) uses no u8 scalar and runs on every Vulkan version.
VK_I8_TYPES = ["u8x16"]
INFO = {
    "f32x4": ("f32", 4, 32, "f"),
    "i32x4": ("i32", 4, 32, "i"),
    "u32x4": ("u32", 4, 32, "u"),
    "f64x2": ("f64", 2, 64, "f"),
    "u8x16": ("u8", 16, 8, "u"),
}
# Uniform kernel parameter n (bits of one lane); the u8x16 kernel takes it as u32 and uses its low byte.
NPARAM = {"f32x4": 0x3FC00000, "i32x4": 0x80000001, "u32x4": 0xFFFFFFF0, "f64x2": 0xBFE8000000000000, "u8x16": 0xC3}
PARAM_LIT = {"f32x4": "1.5f32", "i32x4": "-2147483647i32", "u32x4": "0xFFFFFFF0u32", "f64x2": "-0.75",
             "u8x16": "0xC3u32"}  # NPARAM as literals for the live host program
S_TYPE = {"f32x4": "f32", "i32x4": "i32", "u32x4": "u32", "f64x2": "f64", "u8x16": "u32"}

# Float edge values: x (buffer a) gets the extremes (largest finite, f64 subnormals); y and z (b, c), the operands of
# every division, stay in a range where no quotient overflows or underflows.
F32_EDGE_X = [0x7FC00000, 0x00000000, 0x80000000, 0x7F800000, 0xFF800000, 0x3F800000, 0x7F7FFFFF, 0xFF7FFFFF,
              0x40490FDB, 0xBF000000, 0x49800000, 0x35800000]
F32_EDGE_YZ = [0x7FC00000, 0x00000000, 0x80000000, 0x7F800000, 0xFF800000, 0x3F800000, 0xC0200000, 0x49800000,
               0xB5800000, 0x40400000, 0x3DCCCCCD, 0xC0E00000]
F64_EDGE_X = [0x7FF8000000000000, 0x0000000000000000, 0x8000000000000000, 0x7FF0000000000000, 0xFFF0000000000000,
              0x3FF0000000000000, 0x7FEFFFFFFFFFFFFF, 0x0000000000000001, 0x400921FB54442D18, 0xBFE0000000000000,
              0x000FFFFFFFFFFFFF, 0xC12E848000000000]
F64_EDGE_YZ = [0x7FF8000000000000, 0x0000000000000000, 0x8000000000000000, 0x7FF0000000000000, 0xFFF0000000000000,
               0x3FF0000000000000, 0xC004000000000000, 0x4270000000000000, 0xBD70000000000000, 0x4008000000000000,
               0x3FB999999999999A, 0xC01C000000000000]
I32_EDGE = [0x7FFFFFFF, 0x80000000, 0xFFFFFFFF, 0x00000000, 0x00000001, 0x80000001, 0x0000FFFF, 0x12345678]
U8_EDGE = [0x00, 0x7F, 0x80, 0xFF, 0x01, 0xFE, 0x81, 0x40]


# ---------------------------------------------------------------------------------------------------- bits / floats
def f32(u):
    return struct.unpack("<f", struct.pack("<I", u & 0xFFFFFFFF))[0]


def f32_bits(x):
    try:
        return struct.unpack("<I", struct.pack("<f", x))[0]
    except OverflowError:  # rounds to infinity (struct packs with round-to-nearest-even)
        return 0x7F800000 if x > 0 else 0xFF800000


def f64(u):
    return struct.unpack("<d", struct.pack("<Q", u & 0xFFFFFFFFFFFFFFFF))[0]


def f64_bits(x):
    return struct.unpack("<Q", struct.pack("<d", x))[0]


def is_nan_bits(u, bits):
    if bits == 32:
        return (u & 0x7F800000) == 0x7F800000 and (u & 0x007FFFFF) != 0
    return (u & 0x7FF0000000000000) == 0x7FF0000000000000 and (u & 0x000FFFFFFFFFFFFF) != 0


def _div(a, b):
    if math.isnan(a) or math.isnan(b):
        return math.nan
    if b == 0.0:
        if a == 0.0:
            return math.nan
        return math.copysign(math.inf, math.copysign(1.0, a) * math.copysign(1.0, b))
    return a / b


def _sqrt(a):
    if math.isnan(a) or a < 0.0:
        return math.nan
    return math.sqrt(a)


def _fma(a, b, c):
    try:
        return math.fma(a, b, c)
    except ValueError:  # inf * 0, or inf - inf
        return math.nan
    except OverflowError:  # the exact result rounds to infinity; a * b + c in floats has its sign
        return a * b + c


def fma_f32(a, b, c):
    """Correctly rounded f32 fma of f32 values: the f64 result rounded to odd, then to f32."""
    s = _fma(a, b, c)
    if math.isfinite(s) and math.isfinite(a) and math.isfinite(b) and math.isfinite(c):
        err = Fraction(a) * Fraction(b) + Fraction(c) - Fraction(s)
        if err != 0 and (f64_bits(s) & 1) == 0:
            s = math.nextafter(s, math.inf if err > 0 else -math.inf)
    return s


def fop(op, bits, xs):
    """One float lane operation on lane bit patterns; returns the result bits."""
    cv, cb = (f32, f32_bits) if bits == 32 else (f64, f64_bits)
    v = [cv(x) for x in xs]
    if op == "add": r = v[0] + v[1]
    elif op == "sub": r = v[0] - v[1]
    elif op == "mul": r = v[0] * v[1]
    elif op == "div": r = _div(v[0], v[1])
    elif op == "sqrt": r = _sqrt(v[0])
    elif op == "fma": r = fma_f32(*v) if bits == 32 else _fma(*v)
    else: raise ValueError(op)
    return cb(r)


# ---------------------------------------------------------------------------------------------------- lanes
def lanes_of(t, raw):
    """16 bytes -> list of lane bit patterns."""
    elem, n, bits, _ = INFO[t]
    fmt = {32: "I", 64: "Q", 8: "B"}[bits]
    return list(struct.unpack(f"<{n}{fmt}", raw))


def raw_of(t, lanes):
    elem, n, bits, _ = INFO[t]
    fmt = {32: "I", 64: "Q", 8: "B"}[bits]
    return struct.pack(f"<{n}{fmt}", *lanes)


def lanewise(t, op, *vs):
    elem, n, bits, kind = INFO[t]
    m = (1 << bits) - 1
    out = []
    for k in range(n):
        xs = [v[k] for v in vs]
        if op in ("and", "or", "xor"):
            r = xs[0] & xs[1] if op == "and" else xs[0] | xs[1] if op == "or" else xs[0] ^ xs[1]
        elif kind == "f":
            r = fop(op, bits, xs)
        elif op == "add": r = (xs[0] + xs[1]) & m
        elif op == "sub": r = (xs[0] - xs[1]) & m
        elif op == "mul": r = (xs[0] * xs[1]) & m
        elif op == "min": r = min(xs[0], xs[1])
        else: raise ValueError((t, op))
        out.append(r)
    return out


def hadd(t, v):
    elem, n, bits, kind = INFO[t]
    if t == "f32x4":
        p = f32_bits(f32(v[0]) + f32(v[2]))
        q = f32_bits(f32(v[1]) + f32(v[3]))
        return f32_bits(f32(p) + f32(q))
    if t == "f64x2":
        return f64_bits(f64(v[0]) + f64(v[1]))
    return sum(v) & ((1 << bits) - 1)


# ---------------------------------------------------------------------------------------------------- inputs
def _lcg(seed):
    x = seed
    while True:
        x = (x * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
        yield x >> 11


def _rand_lane(t, g):
    elem, n, bits, kind = INFO[t]
    x = next(g)
    if t == "f32x4":  # |x| in [2^-20, 2^20): no subnormal products, sums or quotients
        e = 107 + (x % 40)
        return ((x >> 8) & 0x80000000) | (e << 23) | ((x >> 13) & 0x7FFFFF)
    if t == "f64x2":
        e = 1023 - 300 + (x % 600)
        return ((x << 40) & 0x8000000000000000) | (e << 52) | ((x * 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFF)
    return x & ((1 << bits) - 1)


def inputs():
    """{type: (a, b, c)}: NL vectors (lane lists) each."""
    out = {}
    for ti, t in enumerate(TYPES):
        elem, n, bits, kind = INFO[t]
        g = _lcg(0x9E3779B97F4A7C15 + ti)
        abc = []
        for which in range(3):
            if t == "f32x4": edge = F32_EDGE_X if which == 0 else F32_EDGE_YZ
            elif t == "f64x2": edge = F64_EDGE_X if which == 0 else F64_EDGE_YZ
            else: edge = U8_EDGE if t == "u8x16" else I32_EDGE
            vs = []
            for i in range(NL):
                v = []
                for k in range(n):
                    j = i * n + k + which * 7
                    if (i + which) % 3 != 2:  # two lanes in three use the edge values
                        v.append(edge[(j * 5 + (i >> 2)) % len(edge)])
                    else:
                        v.append(_rand_lane(t, g))
                vs.append(v)
            abc.append(vs)
        out[t] = tuple(abc)
    return out


# ---------------------------------------------------------------------------------------------------- operations
def _nexpr(t):
    return "(n as u8)" if t == "u8x16" else "n"


def _ctor(t):
    elem, n, bits, kind = INFO[t]
    ne = _nexpr(t)
    if n == 2:
        return f"{t}(y[1], x[0])", lambda x, y, z, u: [y[1], x[0]]
    if n == 4:
        return (f"{t}(y[3], x[0], {ne}, z[2])", lambda x, y, z, u: [y[3], x[0], u[0], z[2]])
    parts = []
    for k in range(16):
        parts.append(["x", "y", "z", "u"][k % 4] + f"[{(k * 7) % 16}]" if k % 4 != 3 else ne)
    def ref(x, y, z, u):
        src = {"x": x, "y": y, "z": z}
        return [src["xyz"[k % 4]][(k * 7) % 16] if k % 4 != 3 else u[0] for k in range(16)]
    return f"{t}(" + ", ".join(parts) + ")", ref


def vec_ops(t):
    """[(name, setup statements, expression, reference(x, y, z, u, i, part) -> lanes)]."""
    elem, n, bits, kind = INFO[t]
    L = lambda op: (lambda x, y, z, u, i, p: lanewise(t, op, x, y))
    ops = [
        ("add", "", "x + y", L("add")),
        ("sub", "", "x - y", L("sub")),
        ("mul", "", "x * y", L("mul")),
        ("and", "", "x & y", L("and")),
        ("or", "", "x | y", L("or")),
        ("xor", "", "x ^ z", lambda x, y, z, u, i, p: lanewise(t, "xor", x, z)),
        ("splat_uniform", "", "u", lambda x, y, z, u, i, p: list(u)),
        ("splat_lane", "", f"{t}.splat(x[{n - 1}])", lambda x, y, z, u, i, p: [x[n - 1]] * n),
    ]
    ce, cref = _ctor(t)
    ops.append(("ctor", "", ce, lambda x, y, z, u, i, p: cref(x, y, z, u)))
    if kind == "f":
        ops += [
            ("div", "", "z / y", lambda x, y, z, u, i, p: lanewise(t, "div", z, y)),
            ("sqrt", "", f"{t}.sqrt(x)", lambda x, y, z, u, i, p: lanewise(t, "sqrt", x)),
            ("fma", "", f"{t}.fma(x, y, z)", lambda x, y, z, u, i, p: lanewise(t, "fma", x, y, z)),
            ("div_uniform", "", "y / u", lambda x, y, z, u, i, p: lanewise(t, "div", y, u)),
            ("compound_bits", "    var bits = x\n    bits &= y\n    bits |= z\n    bits ^= y", "bits",
             lambda x, y, z, u, i, p: lanewise(t, "xor", lanewise(t, "or", lanewise(t, "and", x, y), z), y)),
        ]
        cmp_setup = "    var acc = z\n    acc += y\n    acc *= u\n    acc -= y\n    acc /= y"
        def cmp_ref(x, y, z, u, i, p):
            a = lanewise(t, "sub", lanewise(t, "mul", lanewise(t, "add", z, y), u), y)
            return lanewise(t, "div", a, y)
    else:
        cmp_setup = ("    var acc = x\n    acc += y\n    acc -= z\n    acc *= y\n"
                     "    acc &= u\n    acc |= z\n    acc ^= x")
        def cmp_ref(x, y, z, u, i, p):
            a = lanewise(t, "mul", lanewise(t, "sub", lanewise(t, "add", x, y), z), y)
            return lanewise(t, "xor", lanewise(t, "or", lanewise(t, "and", a, u), z), x)
    ops.append(("compound", cmp_setup, "acc", cmp_ref))
    if t == "u8x16":
        ops += [
            ("min", "", "u8x16.min(x, y)", lambda x, y, z, u, i, p: lanewise(t, "min", x, y)),
            ("min_uniform", "", "u8x16.min(u, z)", lambda x, y, z, u, i, p: lanewise(t, "min", u, z)),
        ]
    ops += [
        ("divergent_if", "    var v = x\n    if (i & 1u32) == 0u32 { v = y + z }", "v",
         lambda x, y, z, u, i, p: lanewise(t, "add", y, z) if i % 2 == 0 else list(x)),
        ("loop", "    var w = x\n    var j: u32 = 0u32\n    while j < 3u32 {\n        w = w * y + z\n        j += 1u32\n    }",
         "w", lambda x, y, z, u, i, p: _loop_ref(t, x, y, z)),
        ("shared", "    sh[lx] = x ^ z\n    @barrier_workgroup()", "sh[63u32 - lx]",
         lambda x, y, z, u, i, p: lanewise(t, "xor", p[0], p[2])),
        ("private", f"    var pv: [4]{t}\n    pv[0] = x\n    pv[1] = y\n    pv[2] = z\n    pv[3] = u\n"
                    "    let pj = (i >> 1u32) & 3u32", "pv[pj]",
         lambda x, y, z, u, i, p: [x, y, z, u][(i >> 1) & 3]),
        ("uniform_arith", "", "u * u - u", lambda x, y, z, u, i, p: lanewise(t, "sub", lanewise(t, "mul", u, u), u)),
        ("mixed", "", "x * u + y", lambda x, y, z, u, i, p: lanewise(t, "add", lanewise(t, "mul", x, u), y)),
    ]
    return ops


def _loop_ref(t, x, y, z):
    w = x
    for _ in range(3):
        w = lanewise(t, "add", lanewise(t, "mul", w, y), z)
    return w


def scalar_ops(t):
    """[(name, expression, reference(x, y, z, u, i) -> bits)]; stored as S_TYPE[t]."""
    elem, n, bits, kind = INFO[t]
    w = "" if t != "u8x16" else " as u32"
    m = {2: 1, 4: 2, 16: 9}[n]
    return [
        ("hadd", f"{t}.hadd(x){w}", lambda x, y, z, u, i: hadd(t, x)),
        ("hadd_expr", f"{t}.hadd(y * z){w}", lambda x, y, z, u, i: hadd(t, lanewise(t, "mul", y, z))),
        ("hadd_uniform", f"{t}.hadd(u){w}", lambda x, y, z, u, i: hadd(t, u)),
        ("lane0", f"x[0]{w}", lambda x, y, z, u, i: x[0]),
        ("lane_last", f"x[{n - 1}]{w}", lambda x, y, z, u, i: x[n - 1]),
        ("lane_mid", f"y[{m}]{w}", lambda x, y, z, u, i: y[m]),
        ("lane_uniform", f"u[{n - 1}]{w}", lambda x, y, z, u, i: u[n - 1]),
        ("lane_uniform_expr", f"(u + u)[1]{w}", lambda x, y, z, u, i: lanewise(t, "add", u, u)[1]),
    ]


MASK_OPS = [  # u8x16 only: (name, expression, reference(x, y, z, u) -> u32 / u64), m (u32) and q (u64)
    ("eq_mask", "u8x16.eq_mask(x, y)", lambda x, y, z, u: sum(1 << k for k in range(16) if x[k] == y[k])),
    ("eq_mask_uniform", "u8x16.eq_mask(u, z)", lambda x, y, z, u: sum(1 << k for k in range(16) if u[k] == z[k])),
    ("eq_mask_uu", "u8x16.eq_mask(u, u8x16.splat(0xC3u8))", lambda x, y, z, u: 0xFFFF),
]
MASK4_OPS = [
    ("eq_mask4", "u8x16.eq_mask4(x, z)", lambda x, y, z, u: sum(1 << (4 * k) for k in range(16) if x[k] == z[k])),
    ("eq_mask4_uniform", "u8x16.eq_mask4(y, u)", lambda x, y, z, u: sum(1 << (4 * k) for k in range(16) if y[k] == u[k])),
    ("eq_mask4_uu", "u8x16.eq_mask4(u, u8x16.splat(0x3Cu8))", lambda x, y, z, u: 0),
]


def kernel(t):
    elem, n, bits, kind = INFO[t]
    vo = vec_ops(t)
    so = scalar_ops(t)
    nparam = "u32" if t == "u8x16" else elem
    extra = ", m: []global u32, q: []global u64" if t == "u8x16" else ""
    b = ["@kernel(workgroup = [64, 1, 1])",
         f"fn k_{t}(a: []global {t}, b: []global {t}, c: []global {t}, r: []global {t}, s: []global {S_TYPE[t]}, "
         f"n: {nparam}{extra}) {{",
         f"    @shared var sh: [64]{t}",
         "    let i = @global_id_x()",
         "    let lx = @local_id_x()",
         "    let x = a[i]",
         "    let y = b[i]",
         "    let z = c[i]",
         f"    let u = {t}.splat({_nexpr(t)})"]
    for k, (name, setup, expr, _) in enumerate(vo):
        b.append(f"    // {name}")
        if setup:
            b.append(setup)
        b.append(f"    r[i * {len(vo)}u32 + {k}u32] = {expr}")
    for k, (name, expr, _) in enumerate(so):
        b.append(f"    s[i * {len(so)}u32 + {k}u32] = {expr}")
    if t == "u8x16":
        for k, (name, expr, _) in enumerate(MASK_OPS):
            b.append(f"    m[i * {len(MASK_OPS)}u32 + {k}u32] = {expr}")
        for k, (name, expr, _) in enumerate(MASK4_OPS):
            b.append(f"    q[i * {len(MASK4_OPS)}u32 + {k}u32] = {expr}")
    b.append("}")
    return "\n".join(b)


def kernels():
    return "\n\n".join(kernel(t) for t in TYPES) + "\n"


def sizes(t):
    """Byte sizes of r, s, m, q for kernel k_<t>."""
    ss = 8 if t == "f64x2" else 4
    nm = NL * len(MASK_OPS) * 4 if t == "u8x16" else 0
    nq = NL * len(MASK4_OPS) * 8 if t == "u8x16" else 0
    return NL * len(vec_ops(t)) * 16, NL * len(scalar_ops(t)) * ss, nm, nq


def input_raw(t):
    """a, b, c as bytes."""
    return tuple(b"".join(raw_of(t, v) for v in vs) for vs in inputs()[t])


def param_bits(t):
    return NPARAM[t]


# ---------------------------------------------------------------------------------------------------- checking
# Operations whose results are bit moves (no rounding): exact on every backend.
MOVES = {"and", "or", "xor", "splat_uniform", "splat_lane", "ctor", "compound_bits", "shared", "private",
         "lane0", "lane_last", "lane_mid", "lane_uniform"}
DIVS = {"div", "div_uniform", "compound"}


def is_sub_bits(u, bits):
    """A nonzero subnormal."""
    if bits == 32:
        return (u & 0x7F800000) == 0 and (u & 0x007FFFFF) != 0
    return (u & 0x7FF0000000000000) == 0 and (u & 0x000FFFFFFFFFFFFF) != 0


def _finite(u, bits):
    return (u & (0x7F800000 if bits == 32 else 0x7FF0000000000000)) != (0x7F800000 if bits == 32 else 0x7FF0000000000000)


def _ulps(got, want, bits):
    sb = bits - 1
    if (got >> sb) != (want >> sb):
        return 1 << 64
    return abs(got - want)


def _lane_ok(t, op, got, want, mode, ins):
    """mode "exact": bit for bit (NaN: any NaN). "vulkan": SPIR-V precision rules: division and sqrt within 3 ulp
    (f64 sqrt 2^-22 relative) for finite, nonzero (sqrt: positive) operands and unchecked otherwise; subnormal
    operands or results may be flushed (unchecked)."""
    elem, n, bits, kind = INFO[t]
    if kind != "f":
        return got == want
    if mode == "vulkan" and op not in MOVES:
        if any(is_sub_bits(v, bits) for v in ins + [want]):
            return True
        if (op in DIVS or op == "sqrt") and any(not _finite(v, bits) or (v << 1) & ((1 << bits) - 1) == 0 for v in ins):
            return True
        if op == "sqrt" and (ins[0] >> (bits - 1)) != 0:  # sqrt of a negative value: undefined in SPIR-V
            return True
    if is_nan_bits(want, bits):
        return is_nan_bits(got, bits)
    if got == want:
        return True
    if mode == "exact" or is_nan_bits(got, bits):
        return False
    if op == "sqrt" and bits == 64:
        g, w = f64(got), f64(want)
        return math.isfinite(g) and math.isfinite(w) and abs(g - w) <= abs(w) * 2.0 ** -22
    if op == "sqrt":
        return _ulps(got, want, bits) <= 3
    if mode == "vulkan" and op in DIVS:
        return _ulps(got, want, bits) <= 3
    return False


def check(t, r, s, m=b"", q=b"", mode="exact"):
    """Check one kernel's output buffers (bytes); mode as for _lane_ok."""
    elem, n, bits, kind = INFO[t]
    a, b, c = inputs()[t]
    u = [NPARAM[t] & ((1 << bits) - 1)] * n
    vo = vec_ops(t)
    so = scalar_ops(t)
    errs = []
    for i in range(NL):
        partner = (i // 64) * 64 + 63 - (i % 64)
        p = (a[partner], b[partner], c[partner])
        for k, (name, setup, expr, ref) in enumerate(vo):
            off = (i * len(vo) + k) * 16
            got = lanes_of(t, r[off:off + 16])
            want = ref(a[i], b[i], c[i], u, i, p)
            for l in range(n):
                ins = [a[i][l], b[i][l], c[i][l], u[l]]
                if not _lane_ok(t, name, got[l], want[l], mode, ins):
                    errs.append(f"{t} {name} lane {i} element {l}: got {got[l]:#x}, expected {want[l]:#x} "
                                f"(x={a[i][l]:#x} y={b[i][l]:#x} z={c[i][l]:#x})")
        ss = 8 if bits == 64 else 4
        for k, (name, expr, ref) in enumerate(so):
            off = (i * len(so) + k) * ss
            got = int.from_bytes(s[off:off + ss], "little")
            want = ref(a[i], b[i], c[i], u, i)
            if kind == "i" and bits == 32:
                want &= 0xFFFFFFFF
            ins = a[i] + b[i] + c[i] + u
            if not _lane_ok(t, name, got, want, mode, ins):
                errs.append(f"{t} {name} lane {i}: got {got:#x}, expected {want:#x}")
        if t == "u8x16":
            for k, (name, expr, ref) in enumerate(MASK_OPS):
                off = (i * len(MASK_OPS) + k) * 4
                got = int.from_bytes(m[off:off + 4], "little")
                want = ref(a[i], b[i], c[i], u)
                if got != want:
                    errs.append(f"{t} {name} lane {i}: got {got:#x}, expected {want:#x}")
            for k, (name, expr, ref) in enumerate(MASK4_OPS):
                off = (i * len(MASK4_OPS) + k) * 8
                got = int.from_bytes(q[off:off + 8], "little")
                want = ref(a[i], b[i], c[i], u)
                if got != want:
                    errs.append(f"{t} {name} lane {i}: got {got:#x}, expected {want:#x}")
    if errs:
        raise AssertionError(f"{len(errs)} wrong results; first: " + "; ".join(errs[:4]))


# ---------------------------------------------------------------------------------------------------- live program
HOST_TMPL = """
fn read_all(buf: *u8, len: i64) -> bool {{
    var off: i64 = 0
    while off < len {{
        let got = os_read(OS_STDIN, &buf[off], len - off)
        if got <= 0 {{ return false }}
        off += got
    }}
    return true
}}

fn dump_words(tag: *const u8, p: *u8, nbytes: i64) {{
    io_print("B "); io_println(tag)
    let w = (p as *u32)[0..nbytes / 4]
    for k in 0..w.len {{ io_print_hex(w[k] as u64); io_println("") }}
}}

fn main() -> i64 {{
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) {{ io_eprintln("SKIP: no GPU device"); return 77 }}
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let cfg = GpuLaunchCfg {{
        grid: Dim3 {{ x: 2u32, y: 1u32, z: 1u32 }},
        workgroup: Dim3 {{ x: 64u32, y: 1u32, z: 1u32 }},
        shared_bytes: 0u32,
    }}
    let nin = {nin}
    let pin = heap_alloc(nin); defer heap_free(pin)
    if !read_all(pin as *u8, nin) {{ io_eprintln("short input"); return 2 }}
    let hin = (pin as *u8)[0..nin]
{body}
    return 0
}}
"""


def _host_block(t, in_off, may_refuse=False):
    elem, n, bits, kind = INFO[t]
    nr, ns, nm, nq = sizes(t)
    nv = NL
    st = S_TYPE[t]
    ssz = 8 if st == "f64" else 4
    lines = [f"    // k_{t}"]
    lines.append("    {")
    for j, nm_ in enumerate(("a", "b", "c")):
        lines.append(f"        var d{nm_} = gpu_alloc[{t}](&dev, {nv}); defer gpu_free(&dev, &d{nm_})")
        lines.append(f"        let h{nm_} = (&hin[{in_off + j * nv * 16}] as *{t})[0..{nv}]")
        lines.append(f"        if gpu_upload(&q, &d{nm_}, h{nm_}) != GPU_OK {{ return 2 }}")
    lines.append(f"        var dr = gpu_alloc[{t}](&dev, {nr // 16}); defer gpu_free(&dev, &dr)")
    lines.append(f"        var ds = gpu_alloc[{st}](&dev, {ns // ssz}); defer gpu_free(&dev, &ds)")
    lines.append(f"        let pr = heap_alloc({nr}); defer heap_free(pr)")
    lines.append(f"        let ps = heap_alloc({ns}); defer heap_free(ps)")
    lines.append(f"        let hr = (pr as *{t})[0..{nr // 16}]")
    lines.append(f"        let hs = (ps as *{st})[0..{ns // ssz}]")
    lines.append(f"        for k in 0..{nr // 4} {{ (pr as *u32)[k] = 0xEEEEEEEEu32 }}")
    lines.append(f"        for k in 0..{ns // 4} {{ (ps as *u32)[k] = 0xEEEEEEEEu32 }}")
    lines.append("        if gpu_upload(&q, &dr, hr) != GPU_OK { return 2 }")
    lines.append("        if gpu_upload(&q, &ds, hs) != GPU_OK { return 2 }")
    param = PARAM_LIT[t]
    if t == "u8x16":
        lines.append(f"        var dm = gpu_alloc[u32](&dev, {nm // 4}); defer gpu_free(&dev, &dm)")
        lines.append(f"        var dq = gpu_alloc[u64](&dev, {nq // 8}); defer gpu_free(&dev, &dq)")
        lines.append(f"        let pm = heap_alloc({nm}); defer heap_free(pm)")
        lines.append(f"        let pq = heap_alloc({nq}); defer heap_free(pq)")
        lines.append(f"        for k in 0..{nm // 4} {{ (pm as *u32)[k] = 0xEEEEEEEEu32 }}")
        lines.append(f"        for k in 0..{nq // 4} {{ (pq as *u32)[k] = 0xEEEEEEEEu32 }}")
        lines.append(f"        if gpu_upload(&q, &dm, (pm as *u32)[0..{nm // 4}]) != GPU_OK {{ return 2 }}")
        lines.append(f"        if gpu_upload(&q, &dq, (pq as *u64)[0..{nq // 8}]) != GPU_OK {{ return 2 }}")
        lines.append(f"        let rc = @gpu_launch(&q, cfg, k_{t}, gpu_slice(&da), gpu_slice(&db), gpu_slice(&dc), "
                     f"gpu_slice(&dr), gpu_slice(&ds), {param}, gpu_slice(&dm), gpu_slice(&dq))")
    else:
        lines.append(f"        let rc = @gpu_launch(&q, cfg, k_{t}, gpu_slice(&da), gpu_slice(&db), gpu_slice(&dc), "
                     f"gpu_slice(&dr), gpu_slice(&ds), {param})")
    if may_refuse:
        # Vulkan 1.0: the launch may be refused for a missing capability; say so and go on with the next kernel
        lines.append(f'        if rc == GPU_ERR_UNSUPPORTED {{ io_println("U k_{t}") }} else {{')
    lines.append(f'        if rc != GPU_OK {{ io_eprint("launch k_{t} rc="); io_print_i64(rc); io_println(""); return 3 }}')
    lines.append("        if gpu_download(&q, hr, &dr) != GPU_OK { return 4 }")
    lines.append("        if gpu_download(&q, hs, &ds) != GPU_OK { return 4 }")
    lines.append(f'        dump_words("{t} r", pr as *u8, {nr})')
    lines.append(f'        dump_words("{t} s", ps as *u8, {ns})')
    if t == "u8x16":
        lines.append(f"        if gpu_download(&q, (pm as *u32)[0..{nm // 4}], &dm) != GPU_OK {{ return 4 }}")
        lines.append(f"        if gpu_download(&q, (pq as *u64)[0..{nq // 8}], &dq) != GPU_OK {{ return 4 }}")
        lines.append(f'        dump_words("{t} m", pm as *u8, {nm})')
        lines.append(f'        dump_words("{t} q", pq as *u8, {nq})')
    if may_refuse:
        lines.append("        }")
    lines.append("    }")
    return "\n".join(lines)


def program(types=TYPES, may_refuse=(), u8w=False):
    """Kernels of `types` and a host program that runs each on the input; a kernel in may_refuse whose launch is
    refused (GPU_ERR_UNSUPPORTED) prints "U k_<t>" instead of its results. u8w adds k_u8x16w."""
    off = 0
    blocks = []
    for t in TYPES:
        if t in types:
            blocks.append(_host_block(t, off, t in may_refuse))
        if t == "u8x16" and u8w:
            blocks.append(_u8w_host_block(off))
        off += 3 * NL * 16
    host = HOST_TMPL.format(nin=off, body="\n".join(blocks))
    ks = "\n\n".join(kernel(t) for t in TYPES if t in types)
    if u8w:
        ks += "\n\n" + U8W_KERNEL
    return "import std.io\nimport std.os\nimport std.mem\nimport std.gpu\n\n" + ks + "\n" + host


# k_u8x16w: u8x16 without any u8 scalar (no splat of a scalar, lane read or hadd), so no Int8 capability on Vulkan;
# also a u8x16 kernel parameter (push constant on Vulkan), a @device function taking and returning u8x16 and a struct
# with a u8x16 field in a buffer (read and written).
U8W_NR = 10                   # result vectors per lane
U8W_P = [(k * 71 + 130) & 255 for k in range(16)]   # the u8x16 parameter p
U8W_NQ = 4                    # eq_mask (as u64) and eq_mask4 results per lane
U8W_KERNEL = """struct U8wPair { tag: u32, v: u8x16 }

@device
fn u8w_mix(a: u8x16, b: u8x16) -> u8x16 {
    return u8x16.min(a + b, a ^ b)
}

@kernel(workgroup = [64, 1, 1])
fn k_u8x16w(a: []global u8x16, b: []global u8x16, c: []global u8x16, r: []global u8x16, q: []global u64, p: u8x16,
            st: []global U8wPair) {
    @shared var sh: [64]u8x16
    let i = @global_id_x()
    let lx = @local_id_x()
    let x = a[i]
    let y = b[i]
    let z = c[i]
    r[i * 10u32] = x + y
    r[i * 10u32 + 1u32] = x - z
    r[i * 10u32 + 2u32] = x * y
    r[i * 10u32 + 3u32] = u8x16.min(y, z)
    r[i * 10u32 + 4u32] = (x & y) | (z ^ x)
    var w = x
    var j: u32 = 0u32
    while j < 3u32 {
        w = w * y + z
        j += 1u32
    }
    r[i * 10u32 + 5u32] = w
    sh[lx] = x ^ z
    @barrier_workgroup()
    r[i * 10u32 + 6u32] = sh[63u32 - lx]
    var pv: [4]u8x16
    pv[0] = x
    pv[1] = y
    pv[2] = z
    pv[3] = x - y
    r[i * 10u32 + 7u32] = pv[(i >> 1u32) & 3u32]
    var v = x
    if (i & 1u32) == 0u32 { v = y * z }
    r[i * 10u32 + 8u32] = v
    let e = st[i]
    var o = u8w_mix(p, e.v)
    if (i & 3u32) == 1u32 { o = o * p }
    r[i * 10u32 + 9u32] = o
    st[i] = U8wPair { tag: u8x16.eq_mask(o, p) + e.tag, v: o - x }
    q[i * 4u32] = u8x16.eq_mask(x, y) as u64
    q[i * 4u32 + 1u32] = u8x16.eq_mask(x, x | y) as u64
    q[i * 4u32 + 2u32] = u8x16.eq_mask4(x, z)
    q[i * 4u32 + 3u32] = u8x16.eq_mask4(x & z, z)
}"""


def _u8w_host_block(in_off):
    nv = NL
    lines = ["    // k_u8x16w", "    {"]
    for j, nm_ in enumerate(("a", "b", "c")):
        lines.append(f"        var d{nm_} = gpu_alloc[u8x16](&dev, {nv}); defer gpu_free(&dev, &d{nm_})")
        lines.append(f"        let h{nm_} = (&hin[{in_off + j * nv * 16}] as *u8x16)[0..{nv}]")
        lines.append(f"        if gpu_upload(&q, &d{nm_}, h{nm_}) != GPU_OK {{ return 2 }}")
    for nm_, ty, cnt in (("r", "u8x16", NL * U8W_NR), ("q", "u64", NL * U8W_NQ)):
        nb = cnt * {"u8x16": 16, "u32": 4, "u64": 8}[ty]
        lines.append(f"        var d{nm_} = gpu_alloc[{ty}](&dev, {cnt}); defer gpu_free(&dev, &d{nm_})")
        lines.append(f"        let p{nm_} = heap_alloc({nb}); defer heap_free(p{nm_})")
        lines.append(f"        for k in 0..{nb // 4} {{ (p{nm_} as *u32)[k] = 0xEEEEEEEEu32 }}")
        lines.append(f"        if gpu_upload(&q, &d{nm_}, (p{nm_} as *{ty})[0..{cnt}]) != GPU_OK {{ return 2 }}")
    lines.append(f"        var hst: [{NL}]U8wPair")
    lines.append(f"        for k in 0..{NL} {{ hst[k].tag = (k as u32) << 16u32; hst[k].v = hc[k] }}")
    lines.append(f"        var dst = gpu_alloc[U8wPair](&dev, {NL}); defer gpu_free(&dev, &dst)")
    lines.append("        if gpu_upload(&q, &dst, hst[..]) != GPU_OK { return 2 }")
    lines.append("        var pb: [16]u8")
    lines.append("        for k in 0..16 { pb[k] = ((k * 71 + 130) & 255) as u8 }")
    lines.append("        let pv = (&pb[0] as *u8x16)[0]")
    lines.append("        let rc = @gpu_launch(&q, cfg, k_u8x16w, gpu_slice(&da), gpu_slice(&db), gpu_slice(&dc), "
                 "gpu_slice(&dr), gpu_slice(&dq), pv, gpu_slice(&dst))")
    lines.append('        if rc != GPU_OK { io_eprint("launch k_u8x16w rc="); io_print_i64(rc); io_println(""); return 3 }')
    for nm_, ty, cnt in (("r", "u8x16", NL * U8W_NR), ("q", "u64", NL * U8W_NQ)):
        nb = cnt * {"u8x16": 16, "u32": 4, "u64": 8}[ty]
        lines.append(f"        if gpu_download(&q, (p{nm_} as *{ty})[0..{cnt}], &d{nm_}) != GPU_OK {{ return 4 }}")
        lines.append(f'        dump_words("u8x16w {nm_}", p{nm_} as *u8, {nb})')
    lines.append("        if gpu_download(&q, hst[..], &dst) != GPU_OK { return 4 }")
    lines.append(f'        dump_words("u8x16w st", (&hst[0]) as *u8, {NL * 32})')
    lines.append("    }")
    return "\n".join(lines)


def u8w_st_input():
    """The st buffer k_u8x16w gets: lane i {tag: i << 16, v: c[i]} (32 bytes each)."""
    c = inputs()["u8x16"][2]
    return b"".join(struct.pack("<I12x", i << 16) + raw_of("u8x16", c[i]) for i in range(NL))


def check_u8w(r, q, st):
    """Check k_u8x16w's output buffers (bytes), exactly."""
    t = "u8x16"
    a, b, c = inputs()[t]
    lw = lambda op, *vs: lanewise(t, op, *vs)
    eqm = lambda u, v, sh: sum(1 << (sh * k) for k in range(16) if u[k] == v[k])
    errs = []
    if len(r) != NL * U8W_NR * 16 or len(q) != NL * U8W_NQ * 8 or len(st) != NL * 32:
        raise AssertionError(f"k_u8x16w output sizes {len(r)}/{len(q)}/{len(st)}")
    P = U8W_P
    for i in range(NL):
        x, y, z = a[i], b[i], c[i]
        pi = (i // 64) * 64 + 63 - (i % 64)
        w = x
        for _ in range(3):
            w = lw("add", lw("mul", w, y), z)
        o = lw("min", lw("add", P, z), lw("xor", P, z))
        if (i & 3) == 1:
            o = lw("mul", o, P)
        want = [lw("add", x, y), lw("sub", x, z), lw("mul", x, y), lw("min", y, z), lw("or", lw("and", x, y), lw("xor", z, x)),
                w, lw("xor", a[pi], c[pi]), [x, y, z, lw("sub", x, y)][(i >> 1) & 3], lw("mul", y, z) if i % 2 == 0 else x,
                o]
        tag = int.from_bytes(st[i * 32:i * 32 + 4], "little")
        sv = lanes_of(t, st[i * 32 + 16:i * 32 + 32])
        if tag != (i << 16) + eqm(o, P, 1) or sv != lw("sub", o, x):
            errs.append(f"k_u8x16w st lane {i}: got tag {tag:#x} v {raw_of(t, sv).hex()}, expected tag "
                        f"{(i << 16) + eqm(o, P, 1):#x} v {raw_of(t, lw('sub', o, x)).hex()}")
        for k, wv in enumerate(want):
            got = lanes_of(t, r[(i * U8W_NR + k) * 16:(i * U8W_NR + k + 1) * 16])
            if got != wv:
                errs.append(f"k_u8x16w r[{k}] lane {i}: got {raw_of(t, got).hex()}, expected {raw_of(t, wv).hex()}")
        for k, wv in enumerate((eqm(x, y, 1), eqm(x, lw("or", x, y), 1), eqm(x, z, 4), eqm(lw("and", x, z), z, 4))):
            got = int.from_bytes(q[(i * U8W_NQ + k) * 8:(i * U8W_NQ + k + 1) * 8], "little")
            if got != wv:
                errs.append(f"k_u8x16w {'eq_mask4' if k > 1 else 'eq_mask'} {k} lane {i}: got {got:#x}, expected {wv:#x}")
    if errs:
        raise AssertionError(f"{len(errs)} wrong results; first: " + "; ".join(errs[:4]))


def input_bytes():
    return b"".join(b"".join(input_raw(t)) for t in TYPES)


def parse_live(text):
    """{"<type> <buf>": bytes} from the live program's stdout."""
    out = {}
    cur = None
    for line in text.splitlines():
        if line.startswith("B "):
            cur = line[2:].strip()
            out[cur] = bytearray()
        elif line.startswith("0x") and cur is not None:
            out[cur] += struct.pack("<I", int(line, 16))
    return {k: bytes(v) for k, v in out.items()}
