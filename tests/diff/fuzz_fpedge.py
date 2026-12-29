#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Floating-point edge-case model fuzzer (NaN, signed zero, inf, subnormals, select, min/max/clamp, f32<->f64).

Generates random FicshScript functions and compares compiled execution across optimization
levels against an exact IEEE-754 Python model. Exits non-zero on any mismatch.
"""
import argparse, math, os, random, shutil, struct, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))

def _host_has_v3() -> bool:
    try:
        txt = open("/proc/cpuinfo", encoding="utf-8", errors="ignore").read()
        return "avx2" in txt and "fma" in txt
    except OSError:
        return False

def _default_configs(target: str) -> str:
    if target == "aarch64-linux":
        return "-O0;-O2;-O3"
    return "-O0;-O2;-O3 --cpu=x86-64-v3;-Os" if _host_has_v3() else "-O0;-O2;-O3;-Os"

def _exec_prefix(target: str):
    env_run = os.environ.get("RUNNER", "").strip()
    if env_run:
        return env_run.split()
    if target == "aarch64-linux":
        q = shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
        if not q:
            return None
        sysroot = os.environ.get("QEMU_LD_PREFIX") or ("/usr/aarch64-linux-gnu" if os.path.isdir("/usr/aarch64-linux-gnu") else "")
        return [q, "-L", sysroot] if sysroot else [q]
    return []

nan=float('nan'); inf=float('inf')
def r32(x):
    if x!=x or x in(inf,-inf): return x
    try: return struct.unpack('<f',struct.pack('<f',x))[0]
    except OverflowError: return math.copysign(inf,x)
def rt(x,t): return r32(x) if t=='f32' else x
def b64(x): return 0x7ff8000000000000 if x!=x else struct.unpack('<q',struct.pack('<d',x))[0]
def b32(x): return 0x7fc00000 if x!=x else struct.unpack('<I',struct.pack('<f',x))[0]
def dv(a,b):
    if b==0:
        if a==0 or a!=a: return nan
        return math.copysign(inf,math.copysign(1,a)*math.copysign(1,b))
    return a/b
def mul(a,b): return a*b
def sq(a): return nan if a<0 else math.sqrt(a) if a==a else a
SPEC64=[0.0,-0.0,1.0,-1.0,0.5,-0.5,2.0,3.0,-3.0,1.5,0.1,-0.1,inf,-inf,nan,nan,5e-324,-5e-324,2.2250738585072014e-308,1.7976931348623157e308,-1.7976931348623157e308,1e16,9007199254740993.0,0.3333333333333333,100.0,-7.25,1e-300,1e300,4.0,16777217.0,3.4028235677973366e38,1e-46,2147483648.0]
SPEC32=[r32(x) for x in[0.0,-0.0,1.0,-1.0,0.5,-0.5,2.0,3.0,-3.0,1.5,0.1,-0.1,inf,-inf,nan,nan,1.4e-45,-1.4e-45,1.1754943508222875e-38,3.4028234663852886e38,-3.4028234663852886e38,16777216.0,0.33333334,100.0,-7.25,1e-30,1e30,4.0]]
LIT=['0.0','1.0','-1.0','0.5','2.0','3.0','0.1','100.0','-0.5','10.0','0.25','4.0','-2.0','1.5']
def bits_arg(v,t): return f"fv64({b64(v)}i64)" if t=='f64' else f"fv32({b32(v)}u32)"
HDR='''import std.io
import std.math
@inline(never)
fn fv64(b: i64) -> f64 { var t: i64 = b; let p = (&t) as *f64; return p[0] }
@inline(never)
fn fv32(b: u32) -> f32 { var t: u32 = b; let p = (&t) as *f32; return p[0] }
@inline(never)
fn b64(x: f64) -> i64 { var t: f64 = x; let p = (&t) as *u64; let u = p[0]; if (u & 0x7fffffffffffffffu64) > 0x7ff0000000000000u64 { return 0x7ff8000000000000 }; return u as i64 }
@inline(never)
fn b32(x: f32) -> i64 { var t: f32 = x; let p = (&t) as *u32; let u = p[0]; if (u & 0x7fffffffu32) > 0x7f800000u32 { return 0x7fc00000 }; return u as i64 }
'''
def helpers():
    o=''
    for t in('f64','f32'):
        z=t
        o+=f'''fn mn1_{z}(a: {t}, b: {t}) -> {t} {{ if a < b {{ return a }}; return b }}
fn mn2_{z}(a: {t}, b: {t}) -> {t} {{ if b < a {{ return b }}; return a }}
fn mx1_{z}(a: {t}, b: {t}) -> {t} {{ if a > b {{ return a }}; return b }}
fn mx2_{z}(a: {t}, b: {t}) -> {t} {{ if a <= b {{ return b }}; return a }}
fn mn3_{z}(a: {t}, b: {t}) -> {t} {{ if a >= b {{ return b }} else {{ return a }} }}
fn mx3_{z}(a: {t}, b: {t}) -> {t} {{ var r: {t} = a; if !(b < a) {{ r = b }}; return r }}
fn cl1_{z}(x: {t}, lo: {t}, hi: {t}) -> {t} {{ var v: {t} = x; if v < lo {{ v = lo }}; if v > hi {{ v = hi }}; return v }}
fn cl2_{z}(x: {t}, lo: {t}, hi: {t}) -> {t} {{ if x > hi {{ return hi }}; if x < lo {{ return lo }}; return x }}
fn cl3_{z}(x: {t}, lo: {t}, hi: {t}) -> {t} {{ if x >= lo && x <= hi {{ return x }}; if x < lo {{ return lo }}; return hi }}
fn ab1_{z}(x: {t}) -> {t} {{ if x < 0.0{t} {{ return -x }}; return x }}
fn ab2_{z}(x: {t}) -> {t} {{ if x >= 0.0{t} {{ return x }}; return 0.0{t} - x }}
fn ab3_{z}(x: {t}) -> {t} {{ if x > 0.0{t} {{ return x }} else {{ return -x }} }}
fn sg_{z}(x: {t}) -> {t} {{ if x > 0.0{t} {{ return 1.0{t} }}; if x < 0.0{t} {{ return -1.0{t} }}; return 0.0{t} }}
fn re_{z}(x: {t}) -> {t} {{ if x < 0.0{t} {{ return 0.0{t} }}; return x }}
fn rf_{z}(x: {t}) -> {t} {{ if x > 0.0{t} {{ return x }}; return 0.0{t} }}
'''
    return o
def cl1(x,lo,hi):
    if x<lo: x=lo
    if x>hi: x=hi
    return x
H2={'mn1':lambda a,b:a if a<b else b,'mn2':lambda a,b:b if b<a else a,'mx1':lambda a,b:a if a>b else b,'mx2':lambda a,b:b if a<=b else a,'mn3':lambda a,b:b if a>=b else a,'mx3':lambda a,b:b if not(b<a) else a}
H3={'cl1':cl1,'cl2':lambda x,lo,hi:hi if x>hi else lo if x<lo else x,'cl3':lambda x,lo,hi:x if x>=lo and x<=hi else lo if x<lo else hi}
def neg(x): return math.copysign(1,x)*-1*abs(x) if x==x else x
H1={'ab1':lambda x:neg(x) if x<0 else x,'ab2':lambda x:x if x>=0 else 0.0-x,'ab3':lambda x:x if x>0 else neg(x),'sg':lambda x:1.0 if x>0 else -1.0 if x<0 else 0.0,'re':lambda x:0.0 if x<0 else x,'rf':lambda x:x if x>0 else 0.0}
OPS={'<':lambda x,y:x<y,'<=':lambda x,y:x<=y,'>':lambda x,y:x>y,'>=':lambda x,y:x>=y,'==':lambda x,y:x==y,'!=':lambda x,y:x!=y}
def norm(v,t):
    b=int(t[1:]); v&=(1<<b)-1
    if t[0]=='i' and v>>(b-1): v-=1<<b
    return v
class F:
    def __init__(s,r,idx):
        s.r=r; s.idx=idx; s.n=0; s.st=[]; s.vars=[]; s.params=[]; s.loop=r.random()<.5; s.mut=[]; s.stores=[]
        s.one=r.choice(['f64','f32']) if r.random()<(.75 if s.loop else .4) else None
        for i in range(r.randrange(1,4)):
            t=s.one or r.choice(['f64','f32']); s.params.append((f"p{i}",t)); s.vars.append((f"p{i}",t))
        if r.random()<.5: s.params.append(('k0',r.choice(['i64','i32'])))
        if s.loop:
            s.at=s.one or r.choice(['f64','f32']); s.trips=[r.choice([0,1,2,3,4,5,7,8,9,15,16,17,31,33]) for _ in range(3)]
            for i in range(r.randrange(1,3)):
                v=s.fresh(); off=r.choice([0,0,0,1,2]); arr='AB'[i]
                s.vars.append((v,s.at)); s.st.append((f"let {v} = {arr}[i + {off}]" if off else f"let {v} = {arr}[i]",lambda e,v=v,arr=arr,off=off:e.__setitem__(v,e[arr][e['i']+off])))
            s.red(r.randrange(0,3),pre=True)
        s.body(r.randrange(1,5) if s.loop else r.randrange(3,11))
        if s.loop: s.red(None,pre=False)
        s.live=[] if s.loop else [v for v in dict.fromkeys(s.vars) if v[0][0]!='p' and (r.random()<.4 or v==s.vars[-1])]
    def fresh(s): s.n+=1; return f"t{s.n}"
    def red(s,k,pre):
        r=s.r
        if pre:
            for i in range(max(k,0)):
                t=s.at; z=r.choice(['0.0','1.0','1.0e30','-1.0e30','p']); m=f"m{i}"
                pv=[a for a,b in s.params if b==t]
                if z=='p' and pv: a=r.choice(pv); s.mut.append((m,t,a,lambda e,a=a:e[a]))
                else:
                    if z=='p': z='0.0'
                    s.mut.append((m,t,f"({z}{t})",lambda e,z=z,t=t:rt(float(z),t)))
            if r.random()<.35: s.mut.append(('c0','i64','0',lambda e:0))
            return
        for m,t,_,_ in s.mut:
            if m=='c0':
                c,cf=s.cond()
                if r.random()<.5: s.st.append((f"if {c} {{ c0 = c0 + 1 }}",lambda e,cf=cf:e.__setitem__('c0',e['c0']+(1 if cf(e) else 0))))
                else: s.st.append((f"if {c} {{ c0 = i }}",lambda e,cf=cf:e.__setitem__('c0',e['i'] if cf(e) else e['c0'])))
                continue
            a,f=s.use(t,var=True); o=r.choice(['add','add','sub','mul','min','max','min','max','cadd','sel','hmin','hmax'])
            if o in('add','sub','mul'):
                op={'add':'+','sub':'-','mul':'*'}[o]; h={'add':lambda x,y:x+y,'sub':lambda x,y:x-y,'mul':lambda x,y:x*y}[o]
                sw=o!='sub' and r.random()<.3
                s.st.append((f"{m} = {a} {op} {m}" if sw else f"{m} = {m} {op} {a}",lambda e,m=m,f=f,h=h,t=t:e.__setitem__(m,rt(h(e[m],f(e)),t))))
            elif o in('min','max','sel'):
                op=r.choice(['<','<=']) if o=='min' else r.choice(['>','>=']) if o=='max' else r.choice(list(OPS)); h=OPS[op]; ng=r.random()<.2
                if r.random()<.5: s.st.append((f"if {'!(' if ng else ''}{a} {op} {m}{')' if ng else ''} {{ {m} = {a} }}",lambda e,m=m,f=f,h=h,ng=ng:e.__setitem__(m,f(e) if h(f(e),e[m])!=ng else e[m])))
                else: s.st.append((f"if {'!(' if ng else ''}{m} {op} {a}{')' if ng else ''} {{ {m} = {a} }}",lambda e,m=m,f=f,h=h,ng=ng:e.__setitem__(m,f(e) if h(e[m],f(e))!=ng else e[m])))
            elif o in('hmin','hmax'):
                fn=r.choice(['mn1','mn2','mn3'] if o=='hmin' else ['mx1','mx2','mx3']); h=H2[fn]
                if r.random()<.5: s.st.append((f"{m} = {fn}_{t}({m}, {a})",lambda e,m=m,f=f,h=h:e.__setitem__(m,h(e[m],f(e)))))
                else: s.st.append((f"{m} = {fn}_{t}({a}, {m})",lambda e,m=m,f=f,h=h:e.__setitem__(m,h(f(e),e[m]))))
            else:
                c,cf=s.cond(); s.st.append((f"if {c} {{ {m} = {m} + {a} }}",lambda e,m=m,f=f,cf=cf,t=t:e.__setitem__(m,rt(e[m]+f(e),t) if cf(e) else e[m])))
        if r.random()<.6 or not s.mut:
            a,f=s.use(s.at,var=True)
            if r.random()<.3: c,cf=s.cond(); s.st.append((f"if {c} {{ O[i] = {a} }}",lambda e,f=f,cf=cf:e['O'].__setitem__(e['i'],f(e)) if cf(e) else None))
            else: s.st.append((f"O[i] = {a}",lambda e,f=f:e['O'].__setitem__(e['i'],f(e))))
            s.stores.append(1)
    def use(s,t,var=False):
        r=s.r; c=[v for v,u in s.vars if u==t]
        if c and (var or r.random()<.8):
            v=r.choice(c[-3:] if r.random()<.65 else c); return v,(lambda e,v=v:e[v])
        o=[v for v,u in s.vars if u!=t and u in('f32','f64')]
        if o and r.random()<(.9 if var else .4) and (var or not s.one): v=r.choice(o); return f"({v} as {t})",(lambda e,v=v,t=t:rt(e[v],t))
        z=r.choice(LIT); k=rt(float(z),t); return (f"({z}{t})" if z[0]=='-' else f"{z}{t}"),(lambda e,k=k:k)
    def let(s,t,text,f):
        v=s.fresh(); s.vars.append((v,t)); s.st.append((f"let {v}: {t} = {text}",(lambda e,v=v,f=f:e.__setitem__(v,f(e)))))
    def cmp1(s):
        r=s.r; t=s.one or r.choice(['f64','f32']); a,f=s.use(t,var=True); op=r.choice(list(OPS)); h=OPS[op]
        q=r.random()
        if q<.45: z=r.choice(['0.0','0.0','1.0','-1.0','0.5','100.0']); k=rt(float(z),t); b,g=(f"({z}{t})" if z[0]=='-' else f"{z}{t}"),(lambda e,k=k:k)
        elif q<.55: b,g=a,f
        else: b,g=s.use(t)
        if r.random()<.2: a,f,b,g=b,g,a,f
        tx=f"{a} {op} {b}"; fn=lambda e,f=f,g=g,h=h:h(f(e),g(e))
        if r.random()<.2: return f"!({tx})",(lambda e,fn=fn:not fn(e))
        return tx,fn
    def cond(s):
        r=s.r; a,f=s.cmp1(); q=r.random()
        if q<.7: return a,f
        b,g=s.cmp1()
        if q<.85: return f"{a} && {b}",(lambda e:f(e) and g(e))
        return f"{a} || {b}",(lambda e:f(e) or g(e))
    def body(s,n):
        r=s.r
        for _ in range(n):
            t=s.one or r.choice(['f64','f32'])
            o=r.choice(['bin','bin','bin','id','id','id','neg','h1','h2','h2','h3','sel','sel','sel','ifset','bool','sqrt','cvt','toi','fromi','lib'])
            if o=='bin':
                a,f=s.use(t); b,g=s.use(t); op=r.choice('+-*/'); h={'+':lambda x,y:x+y,'-':lambda x,y:x-y,'*':mul,'/':dv}[op]
                s.let(t,f"{a} {op} {b}",lambda e,f=f,g=g,h=h,t=t:rt(h(f(e),g(e)),t))
            elif o=='id':
                a,f=s.use(t,var=True); z=t
                tx,h=r.choice([(f"{a} * 1.0{z}",lambda x:x),(f"{a} * (-1.0{z})",lambda x:x*-1.0),(f"{a} + 0.0{z}",lambda x:x+0.0),(f"0.0{z} + {a}",lambda x:x+0.0),(f"{a} - 0.0{z}",lambda x:x-0.0),(f"0.0{z} - {a}",lambda x:0.0-x),
                  (f"{a} * 0.0{z}",lambda x:x*0.0),(f"{a} - {a}",lambda x:x-x),(f"{a} / {a}",lambda x:dv(x,x)),(f"0.0{z} / {a}",lambda x:dv(0.0,x)),(f"{a} / 1.0{z}",lambda x:x),(f"{a} / (-1.0{z})",lambda x:x*-1.0),
                  (f"{a} / 2.0{z}",lambda x:x/2.0),(f"{a} / 4.0{z}",lambda x:x/4.0),(f"{a} * 2.0{z}",lambda x:x*2.0),(f"{a} + {a}",lambda x:x+x),(f"{a} / 3.0{z}",lambda x:x/3.0),(f"{a} / 10.0{z}",lambda x,z=z:x/rt(10.0,z)),(f"1.0{z} / {a}",lambda x:dv(1.0,x)),
                  (f"({a} + 1.0{z}) - 1.0{z}",lambda x,z=z:rt(x+1.0,z)-1.0),(f"({a} - {a}) + 1.0{z}",lambda x:(x-x)+1.0),(f"({a} * 3.0{z}) / 3.0{z}",lambda x,z=z:rt(x*3.0,z)/3.0),(f"-(-{a})",lambda x:x),(f"-({a} - 1.0{z})",lambda x,z=z:neg(rt(x-1.0,z))),(f"{a} * (-0.0{z})",lambda x:x*-0.0),(f"{a} + (-0.0{z})",lambda x:x+-0.0)])
                s.let(t,tx,lambda e,f=f,h=h,t=t:rt(h(f(e)),t))
            elif o=='neg': a,f=s.use(t,var=True); s.let(t,f"-{a}",lambda e,f=f:neg(f(e)))
            elif o=='h1': a,f=s.use(t); k=r.choice(list(H1)); s.let(t,f"{k}_{t}({a})",lambda e,f=f,h=H1[k]:h(f(e)))
            elif o=='h2': a,f=s.use(t); b,g=s.use(t); k=r.choice(list(H2)); s.let(t,f"{k}_{t}({a}, {b})",lambda e,f=f,g=g,h=H2[k]:h(f(e),g(e)))
            elif o=='h3':
                a,f=s.use(t); b,g=s.use(t); c,u=s.use(t); k=r.choice(list(H3))
                if r.random()<.6: b,g,c,u=f"0.0{t}",(lambda e:0.0),f"1.0{t}",(lambda e:1.0)
                s.let(t,f"{k}_{t}({a}, {b}, {c})",lambda e,f=f,g=g,u=u,h=H3[k]:h(f(e),g(e),u(e)))
            elif o in('sel','ifset'):
                c,cf=s.cond(); a,f=s.use(t); b,g=s.use(t); v=s.fresh()
                if r.random()<.35:   # operands of the comparison are also the values
                    a,f=s.use(t,var=True); b,g=s.use(t); op=r.choice(['<','<=','>','>=','==','!=']); h=OPS[op]; sw=r.random()<.5
                    c,cf=(f"{a} {op} {b}",lambda e,f=f,g=g,h=h:h(f(e),g(e))) if not sw else (f"{b} {op} {a}",lambda e,f=f,g=g,h=h:h(g(e),f(e)))
                if o=='sel':
                    s.st.append((f"var {v}: {t} = {b}",lambda e,v=v,g=g:e.__setitem__(v,g(e))))
                    s.st.append((f"if {c} {{ {v} = {a} }}",lambda e,v=v,f=f,cf=cf:e.__setitem__(v,f(e) if cf(e) else e[v])))
                else:
                    s.st.append((f"var {v}: {t} = 0.0{t}",lambda e:None))
                    s.st.append((f"if {c} {{ {v} = {a} }} else {{ {v} = {b} }}",lambda e,v=v,f=f,g=g,cf=cf:e.__setitem__(v,f(e) if cf(e) else g(e))))
                s.vars.append((v,t))
            elif o=='bool':
                c,cf=s.cond(); v=s.fresh(); s.st.append((f"let {v}b = {c}",lambda e,v=v,cf=cf:e.__setitem__(v+'b',cf(e))))
                s.let(t,f"(({v}b as i64) as {t})",lambda e,v=v:float(e[v+'b']))
            elif o=='sqrt': a,f=s.use(t); s.let(t,f"@sqrt({a})",lambda e,f=f,t=t:rt(sq(f(e)),t))
            elif o=='cvt':
                if s.one:
                    u='f32' if t=='f64' else 'f64'; a,f=s.use(t,var=True); s.let(t,f"(({a} as {u}) as {t})",lambda e,f=f,u=u,t=t:rt(rt(f(e),u),t))
                else:
                    u='f32' if t=='f64' else 'f64'; a,f=s.use(u,var=True); s.let(t,f"({a} as {t})",lambda e,f=f,t=t:rt(f(e),t))
            elif o=='toi':
                a,f=s.use(t,var=True); v=s.fresh(); w=r.choice(['i32','i64','u8','u32','i16']); lo,hi=(('-1000.0','1000.0') if w[0]=='i' else ('0.0','200.0')); q=s.fresh()
                op=r.choice(['&&','||'])
                s.st.append((f"var {v}: {w} = 3",lambda e,v=v:e.__setitem__(v,3)))
                def g(e,v=v,f=f,lo=float(lo),hi=float(hi),w=w):
                    x=f(e)
                    if x>=lo and x<=hi: e[v]=norm(int(x),w)
                s.st.append((f"if {a} >= ({lo}{t}) && {a} <= {hi}{t} {{ {v} = {a} as {w} }}",g))
                s.let(t,f"({v} as {t})",lambda e,v=v:float(e[v]))
            elif o=='fromi':
                k=[p for p in s.params if p[0]=='k0']
                if k:
                    w=r.choice([k[0][1],'i32','u8','u32','i16']); c=r.choice([0,1,7]); s.let(t,f"(((k0 >> {c}) as {w}) as {t})",lambda e,w=w,c=c,t=t:rt(float(norm(e['k0']>>c,w)),t) if abs(norm(e['k0']>>c,w))<2**53 else i2f(norm(e['k0']>>c,w),t))
                elif s.loop: s.let(t,f"(i as {t})",lambda e,t=t:rt(float(e['i']),t))
            elif o=='lib':
                a,f=s.use(t);
                if r.random()<.6: s.let(t,f"abs_{t}({a})",lambda e,f=f:abs(f(e)))
                else: s.let(t,f"clamp_{t}({a}, -1.0{t}, 0.5{t})",lambda e,f=f:(lambda x:-1.0 if x<-1.0 else 0.5 if x>0.5 else x)(f(e)))
    def text(s):
        ps=", ".join(f"{a}: {t}" for a,t in s.params)
        if s.loop: ps+=f", A: *const {s.at}, B: *const {s.at}, O: *{s.at}, n: i64"
        o=[f"@inline(never)",f"fn f{s.idx}({ps}) -> i64 {{"]
        o.append("    var h: i64 = 7"); ind="    "
        for m,t,k,_ in s.mut: o.append(f"    var {m}: {t} = {k}")
        if s.loop: o.append("    for i in 0..n {"); ind="        "
        for x,_ in s.st: o.append(ind+x)
        if s.loop: o.append("    }")
        for v,t in [(m,t) for m,t,_,_ in s.mut]+s.live:
            o.append(f"    h = (h ^ {v if t=='i64' else ('b64' if t=='f64' else 'b32')+'('+v+')'}) & 0x3FFFFFFFFFFFFF; h = (h * 31 + (h >> 7)) & 0x3FFFFFFFFFFFFF")
        o+=["    return h","}"]; return "\n".join(o)
    def run(s,args,arr=None,n=0):
        e=dict(zip([a for a,_ in s.params],args)); h=7
        for m,t,_,f in s.mut: e[m]=f(e)
        if s.loop:
            e['A'],e['B'],e['O']=arr
            for i in range(n):
                e['i']=i
                for _,fn in s.st: fn(e)
        else:
            for _,fn in s.st: fn(e)
        for v,t in [(m,t) for m,t,_,_ in s.mut]+s.live:
            x=e[v] if t=='i64' else b64(e[v]) if t=='f64' else b32(e[v])
            h=(h^(x&0xFFFFFFFFFFFFFFFF))&0x3FFFFFFFFFFFFF; h=(h*31+(h>>7))&0x3FFFFFFFFFFFFF
        return h
def i2f(v,t):
    if t=='f64': return float(v)
    # exact integer -> f32, one rounding
    if v==0: return 0.0
    a=abs(v); sh=a.bit_length()-24
    if sh>0:
        q=a>>sh; rem=a&((1<<sh)-1); half=1<<(sh-1)
        if rem>half or (rem==half and q&1): q+=1
        a=q<<sh
    return float(a) if v>0 else -float(a)
def make(seed,nf):
    r=random.Random(seed); fs=[F(r,i) for i in range(nf)]; calls=[]; exp=[]; NA=48
    arrs={}; init=[]
    for t in('f64','f32'):
        sp=SPEC64 if t=='f64' else SPEC32
        for q in range(3):
            if q==0: a=[r.choice(sp) for _ in range(NA)]
            elif q==1: a=[rt(r.choice([r.uniform(-10,10),float(r.randrange(-5,6)),0.0,-0.0]),t) for _ in range(NA)]
            else: a=[rt(r.choice([1.0,-0.0,0.0,2.0,3.0,nan]) if r.random()<.5 else r.uniform(-1,1),t) for _ in range(NA)]
            arrs[(t,q)]=a; it='i64' if t=='f64' else 'u32'; bf=b64 if t=='f64' else b32
            init.append(f"var G{t}{q}: [{NA}]{it}"); init.append((f"G{t}{q}",[bf(x) for x in a]))
    body=[]
    for f in fs:
        for c in range(3 if f.loop else 6):
            args=[]
            for _,t in f.params:
                if t in('f64','f32'): args.append(r.choice(SPEC64 if t=='f64' else SPEC32) if r.random()<.75 else rt(r.uniform(-20,20),t))
                else: args.append(norm(r.choice([0,1,-1,7,100,255,256,-129,65535,2**24+1,2**31-1,-2**31,r.getrandbits(64),r.getrandbits(54)]),t))
            tx=[(f"({a}{t})" if a>=0 else f"(-{-a}{t})" if a!=-(1<<(int(t[1:])-1)) else f"(-{-(a+1)}{t} - 1{t})") if t[0]=='i' else bits_arg(a,t) for a,(_,t) in zip(args,f.params)]
            if f.loop:
                n=f.trips[c]; qa,qb=r.randrange(3),r.randrange(3); t=f.at; O=[1.0]*NA
                x=f.run(args,(arrs[(t,qa)],arrs[(t,qb)],O),n)
                hh=x
                bf=b64 if t=='f64' else b32
                for z in range(n): hh=((hh^bf(O[z]))&0x3FFFFFFFFFFFFF); hh=(hh*31+(hh>>7))&0x3FFFFFFFFFFFFF
                calls.append(f"    o{t}(); io_print_i64(ck{t}(f{f.idx}({', '.join(tx+[f'(&G{t}{qa}[0]) as *{t}',f'(&G{t}{qb}[0]) as *{t}',f'&O{t}[0]',str(n)])}), {n})); io_println(\"\")"); exp.append((f.idx,hh))
            else:
                calls.append(f"    io_print_i64(f{f.idx}({', '.join(tx)})); io_println(\"\")"); exp.append((f.idx,f.run(args)))
    src=HDR+helpers()
    for x in init:
        if isinstance(x,str): src+=x+"\n"
    for t in('f64','f32'):
        src+=f"var O{t}: [{NA}]{t}\nfn o{t}() {{ for i in 0..{NA} {{ O{t}[i] = 1.0{t} }} }}\n@inline(never)\nfn ck{t}(h0: i64, n: i64) -> i64 {{ var h = h0; for i in 0..n {{ h = (h ^ {'b64' if t=='f64' else 'b32'}(O{t}[i])) & 0x3FFFFFFFFFFFFF; h = (h * 31 + (h >> 7)) & 0x3FFFFFFFFFFFFF }}; return h }}\n"
    src+="fn init_g() {\n"
    for x in init:
        if not isinstance(x,str):
            nm,v=x; it='i64' if 'f64' in nm else 'u32'
            for i,k in enumerate(v): src+=f"    {nm}[{i}] = "+(f"{k}{it}" if k>=0 else f"(-{-k}i64)" if k!=-(1<<63) else "(-9223372036854775807i64 - 1i64)")+"\n"
    src+="}\n"+"\n".join(f.text() for f in fs)+"\n"
    parts=[calls[i:i+50] for i in range(0,len(calls),50)]
    for i,p in enumerate(parts): src+=f"@inline(never)\nfn part{i}() {{\n"+"\n".join(p)+"\n}\n"
    src+="fn main() -> i32 {\n    init_g()\n"+"\n".join(f"    part{i}()" for i in range(len(parts)))+"\n    return 0\n}\n"
    return src,exp

def one(job):
    seed, nf, cfgs, ficshc, work, xflags, run_pfx, keep_dir = job
    src, exp = make(seed, nf)
    p = os.path.join(work, f"fp_{seed}")
    with open(p + ".fsc", "w", encoding="utf-8") as f:
        f.write(src)
    bad = []
    for c in cfgs:
        try:
            q = subprocess.run([ficshc, "-I", ROOT, "--no-mem-warnings", *xflags, *c.split(), p + ".fsc", "-o", p + ".x"],
                               capture_output=True, text=True, timeout=60)
            if q.returncode != 0:
                bad.append((c, "COMPILE " + (q.stderr + q.stdout)[:500]))
                break
            q = subprocess.run([*run_pfx, p + ".x"], capture_output=True, text=True, timeout=20)
            got = q.stdout.split()
            w = sorted({i for (i, v), g in zip(exp, got) if str(v) != g})
            if w or q.returncode != 0 or len(got) != len(exp):
                bad.append((c, f"rc={q.returncode} n={len(got)}/{len(exp)} funcs={w[:8]}"))
        except subprocess.TimeoutExpired:
            bad.append((c, "TIMEOUT"))
    if bad and keep_dir:
        os.makedirs(keep_dir, exist_ok=True)
        shutil.copyfile(p + ".fsc", os.path.join(keep_dir, f"fp_{seed}.fsc"))
    for ext in (".x", ".fsc"):
        try:
            os.unlink(p + ext)
        except OSError:
            pass
    return seed, bad

def main() -> int:
    ap = argparse.ArgumentParser(description="IEEE-754 floating-point edge-case model fuzzer")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--seed-offset", type=int, default=0)
    ap.add_argument("--seeds", type=int, default=16, help="Number of generated files (0 = use --seconds)")
    ap.add_argument("--seconds", type=float, default=0.0, help="Time budget in seconds when --seeds=0")
    ap.add_argument("--funcs", type=int, default=30)
    ap.add_argument("--jobs", type=int, default=min(4, max(1, os.cpu_count() or 2)))
    ap.add_argument("--target", default="x86_64-linux")
    ap.add_argument("--configs", default="")
    ap.add_argument("--require-emu", action="store_true", help="Fail instead of skipping when target emulator is unavailable")
    ap.add_argument("--keep-dir", default="")
    args = ap.parse_args()

    run_pfx = _exec_prefix(args.target)
    if run_pfx is None:
        if args.require_emu:
            print(f"FAIL [fuzz_fpedge]: required emulator unavailable for --target={args.target}", file=sys.stderr)
            return 1
        print(f"SKIP [fuzz_fpedge]: emulator unavailable for --target={args.target}")
        return 0
    xflags = [f"--target={args.target}"] if args.target != "x86_64-linux" else []
    cfgs = [c.strip() for c in (args.configs or _default_configs(args.target)).split(";") if c.strip()]
    work = tempfile.mkdtemp(prefix="ficsh_fpedge_")
    t0 = time.monotonic()
    n = hits = 0
    s = 1 + args.seed_offset
    try:
        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
            if args.seeds > 0:
                jobs = [(s + i, args.funcs, cfgs, args.ficshc, work, xflags, run_pfx, args.keep_dir) for i in range(args.seeds)]
                for seed, bad in ex.map(one, jobs):
                    n += 1
                    if bad:
                        hits += 1
                        if hits <= 8:
                            print(f"FAIL [fuzz_fpedge] seed={seed} {bad}", file=sys.stderr, flush=True)
            else:
                while time.monotonic() - t0 < max(1.0, args.seconds):
                    batch = [(s + i, args.funcs, cfgs, args.ficshc, work, xflags, run_pfx, args.keep_dir) for i in range(args.jobs * 2)]
                    for seed, bad in ex.map(one, batch):
                        n += 1
                        if bad:
                            hits += 1
                            if hits <= 8:
                                print(f"FAIL [fuzz_fpedge] seed={seed} {bad}", file=sys.stderr, flush=True)
                    s += args.jobs * 2
    finally:
        shutil.rmtree(work, ignore_errors=True)
    dt = time.monotonic() - t0
    print(f"fuzz_fpedge ({args.target}, offset={args.seed_offset}): {n} files ({n * args.funcs} funcs), {hits} hit(s) in {dt:.1f}s")
    return 1 if hits else 0

if __name__ == "__main__":
    sys.exit(main())
