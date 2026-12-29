#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Loop-nest, SLP, unroll-and-jam, and vectorization model fuzzer (x86-64 & AArch64).

Generates counted/reverse/strided/while/bottom-tested/collection loops, 4-lane state-group
SLP patterns (including constant-in-lane and conditional reset), sqrt-seeded SLP, reductions,
and unroll-and-jam nests, comparing compiled output against an exact Python reference model.
"""
import argparse, math, os, random, re, shutil, struct, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))
KIND = None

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

IT=['i64','i32','u32','u8','u16','i16','u64','i8']; FT=['f64','f32']; AT=['i64','i32','u32','u8','u16','f64','f32']
BITS={'i64':64,'u64':64,'i32':32,'u32':32,'i16':16,'u16':16,'i8':8,'u8':8}
NA=80
KIND=None
class Bad(Exception): pass
def rngt(t):
    b=BITS[t]; return (-(1<<(b-1)),(1<<(b-1))-1) if t[0]=='i' else (0,(1<<b)-1)
RT={t:rngt(t) for t in BITS}
def ck(v,t):
    lo,hi=RT[t]
    if v<lo or v>hi: raise Bad('ovf')
    return v
def wr(v,t):
    b=BITS[t]; v&=(1<<b)-1
    if t[0]=='i' and v>>(b-1): v-=1<<b
    return v
def r32(x):
    if x!=x or x in(math.inf,-math.inf): return x
    try: return struct.unpack('<f',struct.pack('<f',x))[0]
    except OverflowError: return math.copysign(math.inf,x)
def ident(x): return x
def dvi(a,b):
    if b==0: raise Bad('div')
    q=abs(a)//abs(b); return q if (a<0)==(b<0) else -q
def rmi(a,b): return a-dvi(a,b)*b
def fcv(v,t):
    if type(v) is float: return r32(v) if t=='f32' else v
    if v>=1<<63: raise Bad('u64 to float is a known open bug')
    if t=='f64': return float(v)
    a=abs(v); sh_=a.bit_length()-24
    if sh_>0:
        q=a>>sh_; rem=a&((1<<sh_)-1); half=1<<(sh_-1)
        if rem>half or (rem==half and q&1): q+=1
        a=q<<sh_
    return float(a) if v>=0 else -float(a)
def fdiv(a,b):
    if b==0:
        if a==0 or a!=a: return math.nan
        return math.copysign(math.inf,math.copysign(1,a)*math.copysign(1,b))
    return a/b
def sq(x): return math.sqrt(x) if x>=0 else math.nan
def f2i(x,t):
    if x!=x or abs(x)>1e18: raise Bad('f2i')
    return ck(int(x),t)
class Ptr:
    __slots__=('l','o','n')
    def __init__(s,l,o,n): s.l=l; s.o=o; s.n=n
def LD(p,i):
    if i<0 or i>=p.n: raise Bad('idx')
    return p.l[p.o+i]
def STO(p,i,v):
    if i<0 or i>=p.n: raise Bad('idx')
    p.l[p.o+i]=v
def ROW(a,i):
    if i<0 or i>=a.n: raise Bad('idx')
    return Ptr(a.l,a.o+i,a.n-i)
FUEL=[0]
def tick():
    FUEL[0]-=1
    if FUEL[0]<0: raise Bad('fuel')
def b64(x): return 0x7ff8000000000000 if x!=x else struct.unpack('<q',struct.pack('<d',x))[0]
def b32(x): return 0x7fc00000 if x!=x else struct.unpack('<I',struct.pack('<f',x))[0]
def mn(a,b): return a if a<b else b
def mx(a,b): return a if a>b else b
def init_val(t,q,i):
    k=(i*(7+2*q)+3+q)%23
    if t in FT: return (r32 if t=='f32' else ident)((r32(k*r32(0.3)) if t=='f32' else k*0.3)-(2.0 if q else 1.0))
    if t[0]=='u': return k*(5 if q==2 else 1)
    return k-(5 if q else 0)
def lit(v,t):
    if t in FT: return f"({v}{t})" if v<0 else f"{v}{t}"
    return f"(-{-v}{t})" if v<0 else f"{v}{t}"
STF=[('fa','i64'),('fb','i64'),('fc','i64'),('fd','u32'),('fe','u32'),('ff','i32'),('fx','f64'),('fy','f64'),('fz','f32')]
class Fn:
    """one function: params, tree, calls"""
    def __init__(s,r,fid):
        s.r=r; s.fid=fid; s.n=0; s.arr={}; s.sc={}; s.mutv={}; s.ro=[]; s.tree=[]; s.params=[]
        s.T=r.choice(['i64','i64','i32','u32','f64','f64','f32','u8','u16'])
        s.style=r.choice(['clean','clean','mix','tmpl','tmpl','tmpl','tmpl']); s.kind=None; s.dev=True
        if s.style=='tmpl':
            s.kind=KIND or r.choice(['arx','arx','qr','pair','jam','jam','chain','map','map','map','sum','uj','uj','lat','lat','lat','sq','sq','stp','stp','fld','fld','small','small','mix']); s.dev=r.random()<.5
            tt={'map':['f64','f32','i32','i32','u8'],'sum':['i64','i32','u32','i64','f64'],'uj':['f64','f32','i32'],'sq':['f64'],'pair':['f64','f64','f32'],'stp':['f64'],'lat':['u32','i64','f64','u8'],'jam':['f64','f32','i64','i32']}.get(s.kind)
            if tt: s.T=r.choice(tt)
        s.tys=[s.T]+([r.choice(['i64','i32','u32','f64','u8'])] if r.random()<.35 else [])
        for i,nm in enumerate('abo'):
            t=s.T if (i!=1 or r.random()<.75) else r.choice(AT); sl=r.random()<.45; s.arr[nm]=(t,sl); s.params.append((nm,('[]' if sl else '*')+t))
        s.params+=[('n','i64'),('m','i64')]; s.vars={'n':'i64','m':'i64'}; s.rd={'n':'i64','m':'i64'}
        for i in range(r.randrange(0,3)): t=r.choice(s.tys); s.params.append((f"k{i}",t)); s.rd[f"k{i}"]=t
        s.st=r.random()<.3
        if s.st: s.params.append(('s','*St'))
        s.loc=None
        out=s.tree
        if r.random()<.2:
            t=r.choice(s.tys); s.arr['l0']=(t,False); s.loc=t
            out.append(['s',f"var l0: [16]{t}",f"l0=Ptr([{'0.0' if t in FT else 0}]*16,0,16)"])
        s.w={}   # writable scalars
        for i in range(r.randrange(1,4)): s.newvar(out,r.choice(s.tys+['i64']))
        if s.style=='tmpl':
            s.template(out); top={v for v,_ in s.endvars()}|{a for a,_ in s.params}
            s.rd={x:u for x,u in s.rd.items() if x in top}; s.w={x:u for x,u in s.w.items() if x in top}
        else:
            for _ in range(r.choice([1,1,1,2])): s.loop(out,0)
        if r.random()<.2: s.loop(out,0)
    def fresh(s,p='t'): s.n+=1; return f"{p}{s.n}"
    def newvar(s,out,t,init=None):
        v=s.fresh('v'); r=s.r
        if init is None:
            if t in FT: k=r.choice([0.0,0.0,1.0,0.5]); init=(lit(k,t),repr(k))
            else:
                k=r.choice([0,0,0,1,7]); init=(lit(k,t),str(k))
        out.append(['s',f"var {v}: {t} = {init[0]}",f"{v}={init[1]}"]); s.w[v]=t; s.rd[v]=t; return v
    # ---- expressions: (fs, py)
    def leaf(s,t,ix):
        r=s.r; q=r.random(); arrs=[a for a,(u,_) in s.arr.items() if u==t]
        if arrs and ix and q<.5:
            a=r.choice(arrs); i,ip=s.index(a,ix); return f"{a}[{i}]",f"LD({a},{ip})"
        c=[v for v,u in s.rd.items() if u==t]
        if c and q<.85: v=r.choice(c[-4:] if r.random()<.6 else c); return v,v
        if q<.93:
            c=[v for v,u in s.rd.items() if u!=t and not(u in FT and t not in FT)]
            if c:
                v=r.choice(c[-4:]); u=s.rd[v]
                if t in FT: return f"({v} as {t})",f"fcv({v},'{t}')"
                return f"({v} as {t})",f"wr({v},'{t}')"
        if t in FT: k=r.choice([0.5,2.0,1.5,0.1,3.0,-1.0]); return lit(k,t),(repr(r32(k)) if t=='f32' else repr(k))
        k=r.choice([1,2,3,5,7,1,2,16,31]); return lit(k,t),str(k)
    def index(s,a,ix):
        r=s.r; t,sl=s.arr[a]; q=r.random(); i=r.choice(ix[-2:]) if len(ix)>1 and r.random()<.8 else ix[-1]; u=s.rd.get(i,'i64')
        def c64(v): return (v,v) if s.rd.get(v,'i64')=='i64' else (f"({v} as i64)",f"wr({v},'i64')")
        x,xp=c64(i)
        if a=='l0':
            if q<.7: return f"{x} & 15",f"({xp}&15)"
            return f"({x} + {r.randrange(5)}) & 15",f"(({xp}+{r.randrange(5)*0+0})&15)" if False else f"(({xp}+0)&15)" if False else f"({xp}&15)" if False else f"_BAD"
        if q<.5: return x,xp
        if q<.7: c=r.choice([1,1,2,3,4]); return f"{x} + {c}",f"({xp}+{c})"
        if q<.76: c=r.choice([1,1,2]); return f"{x} - {c}",f"({xp}-{c})"
        if q<.81: return f"n - 1 - {x}",f"(n-1-{xp})"
        if q<.85: return f"{x} * 2",f"({xp}*2)"
        if q<.95 and len(ix)>1:
            y,yp=c64(r.choice(ix[:-1])); w=r.choice(['4','8','m','n','3']); return r.choice([(f"{y} * {w} + {x}",f"({yp}*{w}+{xp})"),(f"{x} * {w} + {y}",f"({xp}*{w}+{yp})"),(f"{x} + {y}",f"({xp}+{yp})")])
        if q<.97: return f"{x} & 7",f"({xp}&7)"
        return x,xp
    def expr(s,t,ix,d=2):
        r=s.r
        if d<=0 or r.random()<.25: return s.leaf(t,ix)
        a,pa=s.expr(t,ix,d-1)
        if t in FT:
            o=r.choice(['+','+','-','*','*','/','min','max','neg','sqrt']); rr='r32' if t=='f32' else ''
            if o=='neg': return f"(-{a})",f"(-{pa})"
            if o=='sqrt': return f"@sqrt({a} * {a} + 1.0{t})",(f"r32(sq(r32(r32({pa}*{pa})+1.0)))" if rr else f"sq({pa}*{pa}+1.0)")
            b,pb=s.expr(t,ix,d-1)
            if o in('min','max'): return f"{'mn' if o=='min' else 'mx'}_{t}({a}, {b})",f"{'mn' if o=='min' else 'mx'}({pa},{pb})"
            if o=='/': return f"({a} / {b})",f"{rr}(fdiv({pa},{pb}))"
            return f"({a} {o} {b})",f"{rr}({pa}{o}{pb})"
        nar=BITS[t]<=16
        o=r.choice(['+','+','-','*','&','|','^','<<','>>','/','%','min','max','cast'] if not nar else ['&','|','^','^','<<','>>','m+','/','%','min','max','ad'])
        if o in('<<','>>'):
            k=r.randrange(1,min(BITS[t],9)); return f"({a} {o} {k})",(f"wr({pa}<<{k},'{t}')" if o=='<<' else f"({pa}>>{k})")
        if o in('/','%'):
            k=r.choice([2,3,4,5,7,8,10,16]); return f"({a} {o} {k})",f"{'dvi' if o=='/' else 'rmi'}({pa},{k})"
        if o=='cast':
            u=r.choice(['u8','i32','u32','u16','i8']); return f"(({a} as {u}) as {t})",f"wr(wr({pa},'{u}'),'{t}')"
        b,pb=s.expr(t,ix,d-1)
        if o in('min','max'): return f"{'mn' if o=='min' else 'mx'}_{t}({a}, {b})",f"{'mn' if o=='min' else 'mx'}({pa},{pb})"
        if o=='ad': return f"ad_{t}({a}, {b})",f"abs({pa}-({pb}))"
        if o=='m+': return f"(({a} & 31) + ({b} & 31))",f"(({pa}&31)+({pb}&31))"
        if o=='-' and t[0]=='u': return f"ad_{t}({a}, {b})",f"abs({pa}-({pb}))"
        if o in '&|^': return f"({a} {o} {b})",f"({pa}{o}({pb}))"
        return f"({a} {o} {b})",f"ck({pa}{o}({pb}),'{t}')"
    def cond(s,ix,simple=False):
        r=s.r; t=r.choice(s.tys+(['i64'] if r.random()<.3 else [])); a,pa=s.expr(t,ix,1); op=r.choice(['<','<=','>','>=','==','!='])
        if r.random()<.6:
            if t in FT: k=r.choice([0.0,0.5,1.0,2.0]); b,pb=lit(k,t),repr(k)
            else: k=r.choice([0,1,2,3,5,8,10,12]); b,pb=lit(k,t),str(k)
        else: b,pb=s.expr(t,ix,1)
        if t not in FT and r.random()<.25: k=r.choice([1,2,3,7]); o=r.choice(['==','!=']); return f"({a} & {k}) {o} 0",f"((({pa})&{k}){o}0)"
        c=(f"{a} {op} {b}",f"({pa}{op}{pb})")
        if not simple and r.random()<.2:
            d=s.cond(ix,True); o=r.choice(['&&','||']); return f"{c[0]} {o} {d[0]}",f"({c[1]} {'and' if o=='&&' else 'or'} {d[1]})"
        return c
    def cnd(s,ix): return s.cond(ix)
    # ---- statements
    def assignop(s,out,v,t,ix,lv=None,plv=None,store=None):
        """v op= expr. lv: FicshScript lvalue, plv: python read, store: python write format"""
        r=s.r; e,pe=s.expr(t,ix,r.choice([0,1,1,2])); lv=lv or v; plv=plv or v; W=(lambda x:f"{v}={x}") if store is None else store
        if t in FT:
            o=r.choice(['+=','+=','+=','-=','*=','=','min','max']); rr='r32' if t=='f32' else ''
            if o in('+=','-=','*='): out.append(['s',f"{lv} {o} {e}",W(f"{rr}({plv}{o[0]}({pe}))")])
        else:
            o=r.choice(['+=','+=','+=','-=','^=','^=','|=','&=','=','min','max','*='] if BITS[t]>16 and t[0]=='i' else ['^=','^=','|=','&=','=','min','max']+(['+=','+='] if BITS[t]>8 else []))
            if o in('+=','-=','*='): out.append(['s',f"{lv} {o} {e}",W(f"ck({plv}{o[0]}({pe}),'{t}')")])
            elif o in('^=','|=','&='): out.append(['s',f"{lv} {o} {e}",W(f"({plv}{o[0]}({pe}))")])
        if o=='=': out.append(['s',f"{lv} = {e}",W(pe)])
        if o in('min','max'):
            x=s.fresh(); op=r.choice(['<','<=']) if o=='min' else r.choice(['>','>=']); out.append(['s',f"let {x}: {t} = {e}",f"{x}={pe}"])
            out.append(['b',f"if {x} {op} {lv}",f"if {x}{op}{plv}:",[['s',f"{lv} = {x}",W(x)]],None])
    def stmt(s,out,ix,d,inloop):
        r=s.r; o=r.choice(['acc','acc','acc','store','store','store','let','let','if','ind','field','shift','brk'] if s.style!='clean' else ['acc','acc','store','store','store','let','if','field','ind'])
        if o=='let':
            t=r.choice(s.tys); e,p=s.expr(t,ix,2); x=s.fresh(); out.append(['s',f"let {x}: {t} = {e}",f"{x}={p}"]); s.rd[x]=t; return
        if o=='acc':
            v=r.choice(list(s.w)); s.assignop(out,v,s.w[v],ix); return
        if o=='store':
            a=r.choice([x for x in s.arr if x!='l0'] if r.random()<.25 else ['o']+(['l0'] if s.loc else [])); t=s.arr[a][0]; i,ip=s.index(a,ix) if a!='l0' else (lambda x:(f"({x} as i64) & 15",f"(wr({x},'i64')&15)"))(ix[-1])
            if r.random()<.55: e,p=s.expr(t,ix,2); out.append(['s',f"{a}[{i}] = {e}",f"STO({a},{ip},{p})"])
            else: s.assignop(out,None,t,ix,f"{a}[{i}]",f"LD({a},{ip})",lambda x,a=a,ip=ip:f"STO({a},{ip},{x})")
            return
        if o=='field':
            if not s.st: return s.stmt(out,ix,d,inloop) if r.random()<.5 else None
            f,t=r.choice([x for x in STF if x[1] in s.tys] or STF[:3])
            q=r.random()
            if q<.5: s.assignop(out,None,t,ix,f"s.{f}",f"s['{f}']",lambda x,f=f:f"s['{f}']={x}")
            elif q<.7: x=s.fresh(); out.append(['s',f"let {x} = s.{f}",f"{x}=s['{f}']"]); s.rd[x]=t
            else: e,p=s.expr(t,ix,1); out.append(['s',f"s.{f} = {e}",f"s['{f}']={p}"])
            return
        if o=='shift':
            c=[v for v in s.w]; v=r.choice(c); w=[x for x in s.rd if s.rd[x]==s.w[v] and x!=v]
            if w: x=r.choice(w[-4:]); out.append(['s',f"{v} = {x}",f"{v}={x}"])
            return
        if o=='ind':
            c=[v for v in s.w if s.w[v] in('i64','i32')]
            if c:
                v=r.choice(c); t=s.w[v]; k=r.choice([1,2,3,-1,-2,4]); q=r.random()
                if q<.75: out.append(['s',f"{v} += {lit(k,t)}",f"{v}=ck({v}+({k}),'{t}')"])
                else: out.append(['s',f"{v} = ({v} * 3 + 1) & 63",f"{v}=ck(ck({v}*3,'{t}')+1,'{t}')&63"])
            return
        if o=='if':
            c,p=s.cnd(ix); th=[]; el=None; sv=dict(s.rd)
            for _ in range(r.randrange(1,3)): s.stmt(th,ix,d,False if s.style=='clean' else inloop);
            s.rd=dict(sv)
            if r.random()<.4: el=[]; s.stmt(el,ix,d,False); s.rd=dict(sv)
            if th or el: out.append(['b',f"if {c}",f"if {p}:",th,el])
            return
        if o=='brk' and inloop and s.cont is not None:
            c,p=s.cnd(ix); q=r.random()
            if q<.5: out.append(['b',f"if {c}",f"if {p}:",[['s','break','break']],None])
            else: out.append(['b',f"if {c}",f"if {p}:",list(s.cont)+[['s','continue','continue']],None])
    def bound(s,ix,d):
        r=s.r; q=r.random()
        if d>0 and q<.35: k=r.choice([1,2,3,4,4,5,6,8,2,3,16]); return str(k),str(k)
        if d>0 and q<.5: i=ix[-1]; x=(i,i) if s.rd.get(i,'i64')=='i64' else (f"({i} as i64)",f"wr({i},'i64')"); return r.choice([x,(x[0]+" + 1",x[1]+"+1")])
        if q<.7: return ('m','m') if d>0 else ('n','n')
        if q<.8: return ('n','n')
        if q<.86: return ("n - 1","(n-1)")
        if q<.9: return ("n / 2","dvi(n,2)")
        k=r.choice([1,2,3,4,7,8,12,16]); return str(k),str(k)
    def loop(s,out,d,ix=()):
        r=s.r; ix=list(ix); sv=dict(s.rd); svw=dict(s.w); svc=getattr(s,'cont',None)
        lo=r.choice([('0','0')]*6+[('1','1'),('2','2')]+([(ix[-1],ix[-1]),(ix[-1]+' + 1',ix[-1]+'+1')] if ix and s.rd.get(ix[-1],'i64')=='i64' else [])); hi=s.bound(ix,d); st=r.choice([1]*9+[2,2,3,4])
        k=r.choice(['for']*8+['rev','while','while','while','down','down','ne','bot','coll','chg'] )
        body=[];
        if d==0 and r.random()<.12: s.newvar(out,r.choice(s.tys))
        if k in('for','rev'):
            v=s.fresh('i'); s.rd[v]='i64'; s.cont=[]
            hf=f"for {v} in {lo[0]}..{hi[0]}"+(f" by {st}" if st>1 else "")+(" rev" if k=='rev' else ""); rg=f"range({lo[1]},{hi[1]},{st})"; hp=f"for {v} in "+(f"reversed({rg})" if k=='rev' else rg)+":"
            tail=[]
        elif k=='coll':
            a=r.choice([x for x in s.arr if s.arr[x][1]] or ['']);
            if not a: s.rd=sv; return s.loop(out,d,ix)
            v=s.fresh('i'); x=s.fresh('x'); s.rd[v]='i64'; s.rd[x]=s.arr[a][0]; rv=r.random()<.3; s.cont=[]
            hi=('n','n') if hi[0]=='n - 1' else hi
            hf=f"for {v}, {x} in {a}[0..{hi[0]}]"+(" rev" if rv else ""); hp=f"for {v},{x} in COLL({a},{hi[1]},{rv}):"; tail=[]
        else:
            ct=r.choice(['i64','i64','i64','i32','u32','u64','u16','u8']); v=s.fresh('i'); s.rd[v]=ct; cast=lambda z:(z if ct=='i64' else (f"(({z[0]}) as {ct})",f"wr({z[1]},'{ct}')")); L,H=cast(lo),cast(hi); hv=None
            if k in('chg',) or r.random()<.2:
                hv=s.fresh('h'); out.append(['s',f"var {hv}: {ct} = {H[0]}",f"{hv}={H[1]}"]); s.rd[hv]=ct; H=(hv,hv)
            if k in('while','chg','ne','bot'):
                out.append(['s',f"var {v}: {ct} = {L[0]}",f"{v}={L[1]}"]); tail=[['s',f"{v} += {st}",f"{v}=ck({v}+{st},'{ct}')"]]; s.cont=tail
                op='!=' if k=='ne' else r.choice(['<','<','<','<='])
                if k=='bot': hf,hp='loop','while True:'; tail=tail+[['b',f"if {v} >= {H[0]}",f"if {v}>={H[1]}:",[['s','break','break']],None]]; s.cont=None
                else: hf,hp=f"while {v} {op} {H[0]}",f"while {v}{op}{H[1]}:"
            else:
                out.append(['s',f"var {v}: {ct} = {H[0]}",f"{v}={H[1]}"]); s.cont=[]
                if r.random()<.6 or ct[0]=='u': body.append(['s',f"{v} -= {st}",f"{v}=ck({v}-{st},'{ct}')"]); tail=[]; hf,hp=(f"while {v} > {L[0]}",f"while {v}>{L[1]}:") if st==1 or ct[0]=='i' else (f"while {v} >= {st}",f"while {v}>={st}:")
                else: tail=[['s',f"{v} -= {st}",f"{v}=ck({v}-{st},'{ct}')"]]; s.cont=tail; hf,hp=f"while {v} >= {L[0]}",f"while {v}>={L[1]}:"
        ix2=ix+[v]; nest=d<2 and r.random()<(.4 if d==0 else .2)
        nst=r.choice([1,1,2,3]) if s.style=='clean' else r.randrange(1,5)
        if r.random()<.25 and d<2:   # accumulator reset at the top of the outer loop
            s.newvar(body,r.choice(s.tys))
        for q in range(nst if not nest else r.randrange(0,3)): s.stmt(body,ix2,d,True)
        if nest:
            c=s.cont; s.loop(body,d+1,ix2); s.cont=c
            for q in range(r.randrange(0,3)): s.stmt(body,ix2,d,True)
        if k=='chg':
            z=r.random(); body.append(['b',*(lambda c:(f"if {c[0]}",f"if {c[1]}:"))(s.cnd(ix2)),[['s',f"{hv} -= 1",f"{hv}=ck({hv}-1,'{ct}')"]],None])
        body+=tail; out.append(['b',hf,hp,[['s','','tick()']]+body,None])
        # counters declared outside stay visible
        after={x:t for x,t in s.rd.items() if x in sv or (k not in('for','rev','coll') and x==v)}; s.w={x:t for x,t in s.w.items() if x in svw or x in after}
        s.rd=after; s.cont=svc
        if k not in('for','rev','coll') and r.random()<.6:
            c=[x for x in s.w if s.w[x]=='i64']
            if c: a=r.choice(c); out.append(['s',f"{a} = ({a} * 5) ^ ({v} as i64)",f"{a}=ck({a}*5,'i64')^wr({v},'i64')"])
    # ---- helpers for the templates
    def sp(s,body,ix,p=.35):
        """now and then put one random statement at a random place of the body: near misses of the pattern"""
        if s.dev and s.r.random()<p*2:
            tmp=[]; sv=dict(s.rd); s.rd={x:u for x,u in s.rd.items() if x[0]!='t' and (x[0] not in ('i','h') or x in ix)}; s.stmt(tmp,ix,0,False); s.rd=sv; lo=max([1]+[q+1 for q,b in enumerate(body) if b[0]=='s' and any(b[1].startswith(f'var {x}:') for x in ix)]); k=s.r.randrange(lo,max(lo,len(body))+1); body[k:k]=tmp  # below the counters it may use
    def lp(s,out,i,lo,hi,body,k=None):
        """a counted loop in one of several spellings; returns True when the counter stays visible"""
        r=s.r; k=k or r.choice(['for','for','for','while','while','bot','rev'])
        if k in('for','rev'): out.append(['b',f"for {i} in {lo}..{hi}"+(' rev' if k=='rev' else ''),f"for {i} in "+(f"range({lo},{hi})" if k=='for' else f"reversed(range({lo},{hi}))")+":",[['s','','tick()']]+body,None]); return False
        out.append(['s',f"var {i}: i64 = {lo}",f"{i}={lo}"]); up=[['s',f"{i} += 1",f"{i}+=1"]]
        if k=='while': out.append(['b',f"while {i} < {hi}",f"while {i}<{hi}:",[['s','','tick()']]+body+up,None])
        else: out.append(['b',f"if {i} < {hi}",f"if {i}<{hi}:",[['b','loop','while True:',[['s','','tick()']]+body+up+[['b',f"if {i} >= {hi}",f"if {i}>={hi}:",[['s','break','break']],None]],None]],None])
        return True
    def fop(s,t,a,b,o):
        """(fs,py) of a o b; a and b are (fs,py)"""
        if t in FT: rr='r32' if t=='f32' else ''; return f"({a[0]} {o} {b[0]})",(f"{rr}(fdiv({a[1]},{b[1]}))" if o=='/' else f"{rr}({a[1]}{o}{b[1]})")
        if o in '&|^': return f"({a[0]} {o} {b[0]})",f"({a[1]}{o}{b[1]})"
        return f"({a[0]} {o} {b[0]})",f"ck({a[1]}{o}{b[1]},'{t}')"
    def keep(s,ids):
        s.rd={x:u for x,u in s.rd.items() if x[0]!='t' and x not in ids}; s.w={x:u for x,u in s.w.items() if x not in ids}
    def arrs(s,t): return [x for x in 'abo' if s.arr[x][0]==t]
    def t_map(s,out):
        r=s.r; T=s.T if s.T in('f64','f32','i32','u8') else None
        if T is None: return s.t_sum(out)
        i=s.fresh('i'); s.rd[i]='i64'; body=[]; A=s.arrs(T); pool=[]
        def ld():
            a=r.choice(A); c=r.choice([0,0,0,0,1,2,-1,3]); c=0 if a=='o' and r.random()<.8 else c
            return (f"{a}[{i} + {c}]" if c>0 else f"{a}[{i} - {-c}]" if c<0 else f"{a}[{i}]"),f"LD({a},{i}+({c}))"
        def at():
            q=r.random()
            if pool and q<.45: return r.choice(pool[-3:])
            if q<.8: return ld()
            sc=[v for v,u in s.rd.items() if u==T and v[0]=='k']
            if sc and q<.92: v=r.choice(sc); return v,v
            k=r.choice([0.5,2.0,1.5,0.1,3.0]) if T in FT else r.choice([1,2,3,5,7]); return lit(k,T),(repr(r32(k)) if T=='f32' else repr(k))
        ops=['+','-','*','+','*','/','sqrt'] if T in FT else ['+','-','*','&','|','^'] if T=='i32' else ['&','|','^']
        n=0 if T=='u8' and r.random()<.7 else r.randrange(1,6)
        for _ in range(n):
            o=r.choice(ops); x=s.fresh()
            if o=='sqrt': a=at(); e=(f"@sqrt({a[0]} * {a[0]})",f"r32(sq(r32({a[1]}*{a[1]})))" if T=='f32' else f"sq({a[1]}*{a[1]})")
            else: e=s.fop(T,at(),at(),o)
            body.append(['s',f"let {x} = {e[0]}",f"{x}={e[1]}"]); pool.append((x,x))
        for q in range(r.choice([1,1,1,2])):
            e=at() if q==0 or not pool else r.choice(pool); d='o' if q==0 or r.random()<.7 else r.choice(A); d=d if s.arr[d][0]==T else 'o'
            if s.arr['o'][0]!=T: break
            body.append(['s',f"{d}[{i}] = {e[0]}",f"STO({d},{i},{e[1]})"])
        s.sp(body,[i]); s.lp(out,i,r.choice(['0','0','0','1','2']),r.choice(['n','n','n','n - 1','16','8','m']),body); s.keep([i])
    def t_sum(s,out):
        r=s.r; T=s.T if s.T in('i64','i32','u32','f64','f32') else 'i64'; A=s.arrs(T)
        if not A: s.arr_t=T; return s.loop(out,0)
        i=s.fresh('i'); s.rd[i]='i64'; body=[]; v=s.newvar(out,T); a=r.choice(A); c=r.choice([0,0,0,1,2]) if s.dev else 0; x=(f"{a}[{i} + {c}]" if c else f"{a}[{i}]"),f"LD({a},{i}+{c})"
        q=r.random() if s.dev else r.random()*.55
        if q<.4: e=s.fop(T,(v,v),x,'+')
        elif q<.55: e=s.fop(T,x,(v,v),'+')
        elif q<.75: b=r.choice(A); e=s.fop(T,(v,v),s.fop(T,x,(f"{b}[{i}]",f"LD({b},{i})"),r.choice(['*','+','-'] if T!='u32' else ['*','+'])),'+')
        elif q<.85: e=s.fop(T,(v,v),x,r.choice(['^','|','&']) if T not in FT else '*')
        else: e=s.fop(T,(v,v),x,'-' if T!='u32' else '^')
        body.append(['s',f"{v} = {e[0]}",f"{v}={e[1]}"])
        if s.dev and r.random()<.35: w=s.newvar(out,T); b=r.choice(A); e=s.fop(T,(w,w),(f"{b}[{i}]",f"LD({b},{i})"),r.choice(['+','^','*']) if T not in FT else '+'); body.append(['s',f"{w} = {e[0]}",f"{w}={e[1]}"])
        s.sp(body,[i],.25); s.lp(out,i,r.choice(['0','0','0','1','3']),r.choice(['n','n','n','n - 1','16','20','m']),body); s.keep([i])
    def t_uj(s,out):
        """for k { let x = b[k] ...; for j { o[j] = o[j] op x * a[j] } }"""
        r=s.r; T=s.T if s.T in('f64','f32','i32') else None
        if T is None: s.style='mix'; return s.loop(out,0)
        A=s.arrs(T); k=s.fresh('i'); j=s.fresh('i'); s.rd[k]='i64'; b1=[]; xs=[]
        for _ in range(r.randrange(1,3)):
            x=s.fresh(); b=r.choice([z for z in 'ab' if s.arr[z][0]==T]); q=r.random()
            if q<.7: b1.append(['s',f"let {x} = {b}[{k}]",f"{x}=LD({b},{k})"])
            elif q<.85: e=s.fop(T,(f"{b}[{k}]",f"LD({b},{k})"),(lit(2.0,T),"2.0") if T in FT else ('3','3'),'*'); b1.append(['s',f"let {x} = {e[0]}",f"{x}={e[1]}"])
            else: b1.append(['s',f"let {x} = ({k} as {T})",f"{x}=fcv({k},'{T}')" if T in FT else f"{x}={k}"])
            xs.append((x,x))
        s.rd[j]='i64'; b2=[]; row=None; a=r.choice(A)
        if r.random()<.4 and a!='o' :
            w=r.choice(['m','4','8']); row=s.fresh('r'); b1.append(['s',f"let {row} = &{a}[{k} * {w}]",f"{row}=ROW({a},{k}*{w})"])
        g=(f"{row or a}[{j}]",f"LD({row or a},{j})"); d=(f"o[{j}]",f"LD(o,{j})"); o1,o2=r.choice([('+','*'),('-','*'),('+','+'),('+','-')]) if T in FT else r.choice([('+','*'),('^','&'),('+','^'),('|','&'),('-','*')])
        if s.arr['o'][0]!=T: s.keep([k,j]); return
        e=s.fop(T,r.choice(xs),g,o2); e=s.fop(T,d,e,o1) if r.random()<.85 else s.fop(T,e,d,o1)
        if r.random()<.25: e=s.fop(T,e,r.choice(xs),'+')
        b2.append(['s',f"o[{j}] = {e[0]}",f"STO(o,{j},{e[1]})"]); s.sp(b2,[k,j],.15)
        ju=s.lp(b1,j,'0',r.choice(['m','m','n','8','4']),b2,r.choice(['for','for','while']));
        if not ju: s.rd.pop(j,None)
        s.sp(b1,[k]+([j] if ju else []),.2)
        if ju and r.random()<.4:
            c=[v for v in s.w if s.w[v]=='i64']
            if c: b1.append(['s',f"{c[0]} = {c[0]} + {j}",f"{c[0]}={c[0]}+{j}"])
        s.lp(out,k,'0',r.choice(['n','n','m','4','6']),b1,r.choice(['for','for','while'])); s.keep([k,j])
    def pure(s,t,pool,body,n):
        """n pure statements over fresh lets and the variables in pool"""
        r=s.r
        for _ in range(n):
            x=pool[-1] if r.random()<.75 else r.choice(pool); y=r.choice(pool); q=r.random()
            if t in FT: e=s.fop(t,(x,x),(y,y) if q<.5 else (lit(0.5,t),'0.5'),r.choice(['+','-','*']))
            elif q<.3: k=r.randrange(1,BITS[t]-1); o=r.choice(['<<','>>']); e=(f"({x} {o} {k})",f"wr({x}<<{k},'{t}')" if o=='<<' else f"({x}>>{k})")
            elif q<.45 and t[0]=='u': k=r.randrange(1,BITS[t]); e=(f"(({x} << {k}) | ({x} >> {BITS[t]-k}))",f"(wr({x}<<{k},'{t}')|({x}>>{BITS[t]-k}))")
            elif q<.6: e=(f"(({x} & 1048575) * {r.choice([3,5,17,33])})",None); c=e[0].split('* ')[1][:-1]; e=(e[0],f"(({x}&1048575)*{c})")
            elif q<.7: e=(f"(({x} & 65535) + ({y} & 65535))",f"(({x}&65535)+({y}&65535))")
            else: o=r.choice(['^','^','&','|']); e=s.fop(t,(x,x),(y,y),o)
            v=s.fresh(); body.append(['s',f"let {v}: {t} = {e[0]}",f"{v}={e[1]}"]); pool.append(v)
    def t_lat(s,out):
        """state built from the counter, a fixed-count pure inner loop, then stores: the interleaver's shape"""
        r=s.r; t=r.choice(['u64','u32','i64','u32','f64']); i=s.fresh('i'); j=s.fresh('i'); s.rd[i]='i64'; ns=r.randrange(1,4); b1=[]; st=[]; car=None
        fr=lambda v:(f"({v} as {t})",f"fcv({v},'{t}')" if t in FT else f"wr({v},'{t}')")
        if r.random()<.5:   # a value carried from one outer iteration to the next and read by the inner part
            car=s.newvar(out,t,(lit(3.0 if t in FT else 3,t),'3.0' if t in FT else '3'))
        for q in range(ns):
            x=s.fresh('v'); a=fr(i); k=lit(1.5,t) if t in FT else str(r.randrange(1,1000)); e=s.fop(t,a,(k,k.replace('f64','') if t in FT else k),'+')
            if car and r.random()<.7: e=s.fop(t,e,(car,car),'+' if t in FT else '^')
            b1.append(['s',f"var {x}: {t} = {e[0]}",f"{x}={e[1]}"]); st.append(x)
        b2=[]; pool=list(st)
        if r.random()<.3: z=s.fresh(); b2.append(['s',f"let {z}: {t} = {fr(j)[0]}",f"{z}={fr(j)[1]}"]); pool.append(z)
        s.pure(t,pool,b2,r.randrange(3,9))
        for x in st:
            y=r.choice([pool[-1],pool[-1],pool[-1],pool[-2]]); b2.append(['s',*(lambda e:(f"{x} = {e[0]}",f"{x}={e[1]}"))(s.fop(t,(x,x),(y,y),'+' if t in FT else '^'))])
            if t in FT: b2.append(['s',f"{x} = {x} * 0.5{t}",f"{x}={x}*0.5"])
        if r.random()<.2: s.rd[j]='i64'; s.sp(b2,[i,j],1)
        ju=s.lp(b1,j,r.choice(['0','0','1']),r.choice(['8','m','m','5','n','3']),b2,r.choice(['for','while','bot']))
        s.rd[j]='i64'
        c=[v for v in s.w if s.w[v]==t and v!=car];
        if s.arr['o'][0]==t and r.random()<.7: b1.append(['s',f"o[{i}] = {st[-1]}",f"STO(o,{i},{st[-1]})"])
        if c or not(s.arr['o'][0]==t):
            v=c[0] if c else s.newvar(out,t); e=s.fop(t,(v,v),(st[0],st[0]),'+' if t in FT else '^'); b1.append(['s',f"{v} = {e[0]}",f"{v}={e[1]}"])
        if car:
            q=r.random(); src=(car,car) if q<.6 else (st[0],st[0]) if q<.8 else fr(i); e=s.fop(t,src,(lit(0.5,t),'0.5') if t in FT else ('5','5'),'*' if t in FT else '^'); b1.insert(r.randrange(len(st),len(b1)+1) if r.random()<.5 else len(b1),['s',f"{car} = {e[0]}",f"{car}={e[1]}"])
        if not ju: s.rd.pop(j,None)
        if ju and r.random()<.3:
            w=[v for v in s.w if s.w[v]=='i64']
            if w: b1.append(['s',f"{w[0]} = {w[0]} ^ {j}",f"{w[0]}={w[0]}^{j}"])
        s.sp(b1,[i]+([j] if ju else []),.25); s.lp(out,i,r.choice(['0','0','1']),r.choice(['n','n','n','8','12','n - 1']),b1,r.choice(['for','for','while','bot'])); s.keep([i,j]+st)
    def t_sq(s,out):
        """two sqrt-based inverse distances in one block"""
        r=s.r; i=s.fresh('i'); s.rd[i]='i64'; T='f64'; A=s.arrs(T); body=[]; pool=[v for v,u in s.rd.items() if u==T]; acc=[s.newvar(out,T) for _ in range(r.randrange(2,5))]
        def at():
            if A and r.random()<.7: a=r.choice(A); c=r.randrange(4); return f"{a}[{i} + {c}]",f"LD({a},{i}+{c})"
            if pool: v=r.choice(pool); return v,v
            return '1.5','1.5'
        K=r.choice(['1.0','0.01','k']);
        if K=='k': kk=[v for v,u in s.rd.items() if u==T and v[0]=='k']; K=kk[0] if kk else '1.0'
        mags=[]
        for q in range(r.choice([2,2,3,4])):
            dx,dy,d2,dd,mg=(s.fresh() for _ in range(5))
            for x in(dx,dy): e=s.fop(T,at(),at(),'-'); body.append(['s',f"let {x} = {e[0]}",f"{x}={e[1]}"])
            body.append(['s',f"let {d2} = {dx} * {dx} + {dy} * {dy} + 0.25",f"{d2}={dx}*{dx}+{dy}*{dy}+0.25"]); body.append(['s',f"let {dd} = @sqrt({d2})",f"{dd}=sq({d2})"])
            f=r.random()
            if f<.6: num=(K,K)
            elif f<.75: num=(dx,dx)
            elif mags: num=(mags[-1],mags[-1])
            else: num=('2.0','2.0')
            den=(f"({d2} * {dd})",f"({d2}*{dd})") if r.random()<.75 else (dd,dd)
            body.append(['s',f"let {mg} = {num[0]} / {den[0]}",f"{mg}=fdiv({num[1]},{den[1]})"]); mags.append(mg)
            w=acc[q%len(acc)]; e=s.fop(T,(w,w),s.fop(T,(dx,dx),(mg,mg),'*'),r.choice('+-')); body.append(['s',f"{w} = {e[0]}",f"{w}={e[1]}"])
            if s.arr['o'][0]==T and r.random()<.3: body.append(['s',f"o[{i}] = {mg}",f"STO(o,{i},{mg})"])
        if r.random()<.3:   # move independent statements around
            k=r.randrange(len(body)-1); x,y=body[k],body[k+1]
            if not(set(re.findall(r'\b[tv]\d+\b',x[1]))&set(re.findall(r'\b[tv]\d+\b',y[1]))) and '[' not in x[1]+y[1]: body[k],body[k+1]=y,x
        s.sp(body,[i],.2); s.lp(out,i,'0',r.choice(['n','m','2']),body); s.keep([i])
    def t_fld(s,out):
        """struct fields updated in a loop"""
        r=s.r
        if not s.st: s.st=True; s.params.append(('s','*St'))
        i=s.fresh('i'); s.rd[i]='i64'; body=[]; fs=r.sample(STF,r.randrange(1,4)); loc=[]
        for _ in range(r.randrange(2,7)):
            f,t=r.choice(fs); q=r.random(); c=[v for v,u in loc if u==t]
            if q<.3: x=s.fresh(); body.append(['s',f"let {x} = s.{f}",f"{x}=s['{f}']"]); loc.append((x,t)); s.rd[x]=t
            elif q<.5 and c: v=r.choice(c); body.append(['s',f"s.{f} = {v}",f"s['{f}']={v}"])
            elif q<.62: s.assignop(body,None,t,[i],f"s.{f}",f"s['{f}']",lambda x,f=f:f"s['{f}']={x}")
            elif q<.8: e,p=s.expr(t,[i],1); x=s.fresh(); body.append(['s',f"let {x}: {t} = {e}",f"{x}={p}"]); loc.append((x,t)); s.rd[x]=t
            else:
                w=[v for v in s.w if s.w[v]==t]
                if w and c: e=s.fop(t,(w[0],w[0]),(c[-1],c[-1]),'+' if t[0]!='u' else '^'); body.append(['s',f"{w[0]} = {e[0]}",f"{w[0]}={e[1]}"])
                else: s.w[r.choice(list(s.w))]; s.stmt(body,[i],0,False)
        if not body: body.append(['s',"s.fa += 1","s['fa']+=1"])
        s.sp(body,[i],.3); s.lp(out,i,r.choice(['0','1']),r.choice(['n','n','m','4','8']),body); s.keep([i])
    def t_small(s,out):
        """nests with small constant trip counts over a local array and the parameters"""
        r=s.r; t=s.T
        if 'l0' not in s.arr: s.arr['l0']=(t,False); s.loc=t; out.insert(0,['s',f"var l0: [16]{t}",f"l0=Ptr([{'0.0' if t in FT else 0}]*16,0,16)"])
        t=s.arr['l0'][0]; A=s.arrs(t)
        for _ in range(r.randrange(1,4)):
            i=s.fresh('i'); j=s.fresh('i'); s.rd[i]='i64'; c1=r.choice([2,3,4,4]); c2=r.choice([1,2,3,4,4]); b1=[]; b2=[]; q=r.random()
            w=str(r.choice([c2,4])); L=(f"l0[{i} * {w} + {j}]",f"LD(l0,{i}*{w}+{j})"); a=(lambda x:(f"{x}[{i} * {w} + {j}]",f"LD({x},{i}*{w}+{j})") if r.random()<.6 else (f"{x}[{j} * {c1} + {i}]",f"LD({x},{j}*{c1}+{i})"))(r.choice(A)) if A else (lit(1.5 if t in FT else 1,t),'1.5' if t in FT else '1')
            o=r.choice(['+','*','-'] if t in FT else ['+','*'] if BITS[t]>16 and t[0]!='u' else ['^','|','^'])
            if q<.35: b2.append(['s',f"{L[0]} = {a[0]}",f"STO(l0,{i}*{w}+{j},{a[1]})"])
            elif q<.7: e=s.fop(t,L,a,o); b2.append(['s',f"{L[0]} = {e[0]}",f"STO(l0,{i}*{w}+{j},{e[1]})"])
            else:
                v=s.newvar(b1,t); e=s.fop(t,(v,v),s.fop(t,L,a,r.choice('*+') if t in FT or (BITS[t]>16 and t[0]!='u') else '&'),'+' if t in FT or (BITS[t]>16 and t[0]!='u') else '^'); b2.append(['s',f"{v} = {e[0]}",f"{v}={e[1]}"])
            s.rd[j]='i64'; s.sp(b2,[i,j],.2); ju=s.lp(b1,j,'0',str(c2),b2,r.choice(['for','for','while','bot']))
            if q>=.7: b1.append(['s',f"l0[{i}] = {v}",f"STO(l0,{i},{v})"]) if r.random()<.5 else (b1.append(['s',f"o[{i}] = {v}",f"STO(o,{i},{v})"]) if s.arr['o'][0]==t else None)
            if not ju: s.rd.pop(j,None)
            s.sp(b1,[i]+([j] if ju else []),.2)
            if ju and r.random()<.5:
                z=[v for v in s.w if s.w[v]=='i64' and v in s.rd]
                if z: b1.insert(r.choice([0,len(b1)]) if False else len(b1),['s',f"{z[0]} = {z[0]} * 3 + {j}",f"{z[0]}=ck({z[0]}*3+{j},'i64')"])
            u=s.lp(out,i,'0',str(c1),b1,r.choice(['for','for','while','bot'])); s.keep([j]+([v] if q>=.7 else [])+([] if u else [i]))
    def t_stp(s,out):
        """two or four adjacent doubles stored from matching expressions"""
        r=s.r; i=s.fresh('i'); s.rd[i]='i64'; T='f64'; A=s.arrs(T); body=[]
        if not s.st: s.st=True; s.params.append(('s','*St'))
        fl=r.random()<.4; sc=[v for v,u in s.rd.items() if u==T]; xs=[]
        for _ in range(r.randrange(0,3)):
            x=s.fresh(); a=r.choice(A); c=r.randrange(4); body.append(['s',f"let {x} = {a}[{i} + {c}]",f"{x}=LD({a},{i}+{c})"]); xs.append(x)
        def tree(d):
            """a pair of expressions with the same operators"""
            q=r.random()
            if d<=0 or q<.25:
                z=r.random()
                if z<.35: a=r.choice(A); c=r.randrange(3); return (f"{a}[{i} * 2 + {c}]",f"LD({a},{i}*2+{c})"),(f"{a}[{i} * 2 + {c+1}]",f"LD({a},{i}*2+{c+1})")
                if z<.55: return ("s.fx","s['fx']"),("s.fy","s['fy']")
                if z<.8 and (xs or sc): u=r.choice(xs+sc); w=r.choice(xs+sc); return (u,u),(w,w)
                k=r.choice(['0.5','1.5','2.0','0.1']); k2=k if r.random()<.6 else r.choice(['3.0','0.25']); return (k,k),(k2,k2)
            o=r.choice('++-**/'); a,b=tree(d-1),tree(d-1);
            l=s.fop(T,a[0],b[0],o); m=s.fop(T,a[1],b[1],o) if r.random()<.85 else s.fop(T,b[1],a[1],o); return l,m
        for q in range(r.choice([1,1,2])):
            l,m=tree(r.choice([1,2,2,3])); st=[]
            if r.random()<.5:
                x,y=s.fresh(),s.fresh(); body+= [['s',f"let {x}: f64 = {l[0]}",f"{x}={l[1]}"],['s',f"let {y}: f64 = {m[0]}",f"{y}={m[1]}"]]; l,m=(x,x),(y,y)
                if r.random()<.3 and s.w:
                    w=[v for v in s.w if s.w[v]==T]
                    if w: body.append(['s',f"{w[0]} = {w[0]} + {r.choice([x,y])}",None]); z=body[-1][1].split()[-1]; body[-1][2]=f"{w[0]}={w[0]}+{z}"
            if fl: st=[['s',f"s.fx = {l[0]}",f"s['fx']={l[1]}"],['s',f"s.fy = {m[0]}",f"s['fy']={m[1]}"]]
            else: st=[['s',f"o[{i} * 2] = {l[0]}",f"STO(o,{i}*2,{l[1]})"],['s',f"o[{i} * 2 + 1] = {m[0]}",f"STO(o,{i}*2+1,{m[1]})"]]
            if s.dev and r.random()<.3: st.reverse()
            if s.dev and r.random()<.3: tmp=[]; sv=dict(s.rd); s.stmt(tmp,[i],0,False); s.rd=sv; st[1:1]=tmp
            body+=st
        s.sp(body,[i],.2); s.lp(out,i,'0',r.choice(['n','m','4','1']),body); s.keep([i])
    def t_qr(s,out):
        """8 or 16 integer states mixed by quarter rounds, as in stream ciphers and hashes"""
        r=s.r; t=r.choice(['u32','u32','i32']); N=r.choice([8,16,16]); vs=[]; i=s.fresh('i'); body=[['s','','tick()']]; use_t=r.random()<.3
        for q in range(N): c=r.getrandbits(31); vs.append(s.newvar(out,t,(lit(c,t),str(c))))
        rot=[r.choice([16,12,8,7,1,31,5,20]) for _ in range(4)]; add=r.random()<.6; M='km'; out.append(['s',f"let km: {t} = 1073741823","km=1073741823"])
        def rotl(x,k): return (f"(({x} << {k}) | ({x} >> {32-k}))",f"(wr({x}<<{k},'{t}')|({x}>>{32-k}))") if t=='u32' else (f"({x} ^ ({x} << {k}))",f"({x}^wr({x}<<{k},'{t}'))")
        def step(d,e,k):   # d = rotl(d ^ e)   or  d = d + e with the top bits masked off
            if k%2==0 and add: return [['s',f"{d} = ({d} & {M}) + ({e} & {M})",f"{d}=({d}&{M})+({e}&{M})"]]
            z=rotl(d,rot[k%4]); return [['s',f"{d} = {d} ^ {e}",f"{d}={d}^{e}"]]+([['s',f"{d} = {z[0]}",f"{d}={z[1]}"]] if k%2 else [])
        def quarter(a,b,c,d): return step(a,b,0)+step(d,a,1)+step(c,d,2)+step(b,c,3)
        g=N//4; rounds=[]
        if N==16: rounds=[[(0,4,8,12),(1,5,9,13),(2,6,10,14),(3,7,11,15)]]; rounds+= [[(0,5,10,15),(1,6,11,12),(2,7,8,13),(3,4,9,14)]] if r.random()<.7 else []
        else: rounds=[[(0,4),(1,5),(2,6),(3,7)]]+([[(0,5),(1,6),(2,7),(3,4)]] if r.random()<.6 else [])
        for rd in rounds:
            qs=[quarter(*[vs[z] for z in q]) if N==16 else step(vs[q[0]],vs[q[1]],0)+step(vs[q[1]],vs[q[0]],1) for q in rd]
            if r.random()<.5: body+= [x for q in qs for x in q]                       # one quarter round after the other
            else: body+= [q[z] for z in range(len(qs[0])) for q in qs]                 # interleaved
        if s.dev and r.random()<.5: k=r.randrange(1,len(body)-1); body[k],body[k+1]=body[k+1],body[k]
        if r.random()<.3: s.statefx(body,vs,t)
        hh=r.choice(['n','m','4','10']); out.append(['b',f"for {i} in 0..{hh}",f"for {i} in range(0,{hh}):",body,None])
    def statefx(s,body,vs,t):
        """one or two states get a constant, a copy of another state or change places, anywhere in the body"""
        r=s.r; fl=t in FT
        for _ in range(r.choice([1,1,2])):
            q=r.random(); k=r.choice([len(body),len(body),1,r.randrange(1,len(body)+1)]); a,b=r.sample(vs,2)
            if q<.35:
                c=r.choice([0,1,7,255]) if not fl else r.choice([0.0,1.0,0.5]); new=[['s',f"{a} = {lit(c,t)}",f"{a}={c}"]]
            elif q<.5: new=[['s',f"{a} = {b}",f"{a}={b}"]]
            elif q<.7: z=s.fresh('t'); new=[['s',f"let {z}: {t} = {a}",f"{z}={a}"],['s',f"{a} = {b}",f"{a}={b}"],['s',f"{b} = {z}",f"{b}={z}"]]
            elif q<.85:
                z=s.fresh('t'); vv=vs[-4:]; new=[['s',f"let {z}: {t} = {vv[0]}",f"{z}={vv[0]}"]]+[['s',f"{vv[j]} = {vv[j+1]}",f"{vv[j]}={vv[j+1]}"] for j in range(3)]+[['s',f"{vv[3]} = {z}",f"{vv[3]}={z}"]]
            else:   # all states get the same constant operand or the same constant
                c=r.choice([0,1,7,255]) if not fl else r.choice([0.0,1.0,0.5]); new=[['s',f"{v} = {lit(c,t)}",f"{v}={c}"] for v in vs[:r.choice([2,3,4])]]
            body[k:k]=new
    # ---- templates close to what single passes look for
    def template(s,out):
        r=s.r; k=s.kind
        if k in('map','sum','uj','lat','sq','fld','small','stp','qr'): return getattr(s,'t_'+k)(out)
        if k=='arx':
            t=r.choice(['u32']*5+['i32','i32','f32','u64']); vs=[]; fl=t=='f32'; w=32 if fl else BITS[t]
            for i in range(r.choice([4,4,4,8,12] if s.dev else [4,4,8])): c=r.getrandbits(31) if not fl else r.choice([0.5,1.25,2.0,0.75,3.0]); vs.append(s.newvar(out,t,(lit(c,t),str(c))))
            i=s.fresh('i'); s.rd[i]='i64'; body=[['s','','tick()']]
            def cst(v):   # a constant in a variable before the loop, in a variable inside the loop, or written out
                q=r.random(); z=s.fresh('c'); d=['s',f"let {z}: {t} = {lit(v,t)}",f"{z}={v}"]
                if q<.55: out.append(d); return z,z
                if q<.85: body.append(d); return z,z
                return lit(v,t),str(v)
            for j in range(r.randrange(3,7)):
                o=r.choice(['fm','fa','fs','fd'] if fl else ['xk','rot','xs','xs','sh','sh','adk']+(['ai','xn'] if s.dev else [])); kk=r.choice([r.randrange(1,w),r.randrange(1,w),7,13]); C=None
                if o in('xk','adk'): C=cst(r.getrandbits(30)|1); D=cst((1<<(w-2))-1)
                if fl: C=cst(r.choice([0.5,1.5,1.0009765625,0.25,3.0]))
                vv=vs[:]
                if s.dev and r.random()<.15: r.shuffle(vv)
                for q,v in enumerate(vv):
                    n=vs[(q+1)%len(vs)]; k2=kk if not s.dev or r.random()<.95 else r.randrange(1,w)
                    if fl: e=s.fop(t,(v,v),C,{'fm':'*','fa':'+','fs':'-','fd':'/'}[o])
                    elif o=='xk': e=s.fop(t,(v,v),C,'^')
                    elif o=='rot': e=(f"({v} << {k2}) | ({v} >> {w-k2})",f"wr({v}<<{k2},'{t}')|({v}>>{w-k2})")
                    elif o=='xs': e=(f"{v} ^ ({v} >> {k2})",f"{v}^({v}>>{k2})")
                    elif o=='sh': e=(f"{v} ^ ({v} << {k2})",f"{v}^wr({v}<<{k2},'{t}')")
                    elif o=='adk': e=(f"({v} & {D[0]}) + {C[0]}",f"({v}&{D[1]})+{C[1]}")
                    elif o=='ai': e=(f"{v} ^ ({i} as {t})",f"{v}^wr({i},'{t}')")
                    else: e=(f"{v} ^ {n}",f"{v}^{n}")
                    body.append(['s',f"{v} = {e[0]}",f"{v}={e[1]}"])
            if r.random()<.4: s.statefx(body,vs,t)
            if s.dev and r.random()<.4: s.stmt(body,[i],0,False)
            hh=r.choice(['n','n','m','16','n + 1']); out.append(['b',f"for {i} in 0..{hh}",f"for {i} in range(0,{hh}):",body,None]); return
        if k=='pair':
            t=r.choice(['f64','f64','f64','f32']); s.tys=[t]; ar=[x for x in s.arr if s.arr[x][0]==t]
            x,y,z=(s.newvar(out,t) for _ in range(3)); i=s.fresh('i'); s.rd[i]='i64'; body=[['s','','tick()']]
            for q in range(r.randrange(1,4)):
                sv=r.getstate(); e1,p1=s.expr(t,[i],2)
                if r.random()<.7:   # the same expression with x and y exchanged
                    f=lambda g:re.sub(rf"\b({x}|{y})\b",lambda m:y if m.group(1)==x else x,g); e2,p2=f(e1),f(p1)
                else: e2,p2=s.expr(t,[i],2)
                rr='r32' if t=='f32' else ''; o=r.choice(['+','-','*'])
                a,b=s.fresh(),s.fresh()
                body+= [['s',f"let {a}: {t} = {e1}",f"{a}={p1}"],['s',f"let {b}: {t} = {e2}",f"{b}={p2}"]]
                s.rd[a]=t; s.rd[b]=t
                body+= [['s',f"{x} = {x} {o} {a}",f"{x}={rr}({x}{o}{a})"],['s',f"{y} = {y} {o} {b}",f"{y}={rr}({y}{o}{b})"]]
                if r.random()<.4:
                    nn=r.choice([(f"{a} / {b}",f"{rr}(fdiv({a},{b}))"),(f"@sqrt({a} * {a} + {b} * {b})",f"r32(sq(r32(r32({a}*{a})+r32({b}*{b}))))" if rr else f"sq({a}*{a}+{b}*{b})")]); body.append(['s',f"{z} = {z} + {nn[0]}",f"{z}={rr}({z}+{nn[1]})"])
            if r.random()<.4: s.stmt(body,[i],0,False)
            out.append(['b',f"for {i} in 0..n",f"for {i} in range(0,n):",body,None]); return
        if k in('jam','conv'):
            t=s.T; i=s.fresh('i'); j=s.fresh('i'); s.rd[i]='i64'; b1=[['s','','tick()']]; acc=s.newvar(b1,t); s.rd[j]='i64'; b2=[['s','','tick()']]
            ie=r.choice([(f"{i} + {j}",f"({i}+{j})"),(f"{i} * m + {j}",f"({i}*m+{j})"),(f"{i} * 4 + {j}",f"({i}*4+{j})"),(f"{j} * 8 + {i}",f"({j}*8+{i})")]); aa=[x for x in 'ab' if s.arr[x][0]==t]
            a=r.choice(aa); b=r.choice(aa); jj=r.choice([(f"{j}",f"{j}"),(f"{j} + 1",f"({j}+1)")])
            op=('+','*') if t in FT or BITS[t]>=32 else ('^','&'); rr='r32' if t=='f32' else ''
            E=(f"{a}[{ie[0]}] {op[1]} {b}[{jj[0]}]",(f"{rr}(LD({a},{ie[1]}){op[1]}LD({b},{jj[1]}))" if t in FT else f"ck(LD({a},{ie[1]}){op[1]}LD({b},{jj[1]}),'{t}')"))
            b2.append(['s',f"{acc} = {acc} {op[0]} {E[0]}",(f"{acc}={rr}({acc}{op[0]}{E[1]})" if t in FT else f"{acc}=ck({acc}{op[0]}{E[1]},'{t}')")])
            for _ in range(r.choice([0,0,1,2])): s.stmt(b2,[i,j],1,False)
            h=r.choice(['m','m','4','3','8','2']);
            if r.random()<.6: b1.append(['b',f"for {j} in 0..{h}",f"for {j} in range(0,{h}):",b2,None]); ju=False
            else:
                b1.append(['s',f"var {j}: i64 = 0",f"{j}=0"]); b2.append(['s',f"{j} += 1",f"{j}+=1"]); b1.append(['b',f"while {j} < {h}",f"while {j}<{h}:",b2,None]); ju=True
            s.rd={x:u for x,u in s.rd.items() if x[0]!='t' and (x!=j or ju)}
            b1.append(['s',f"o[{i}] = {acc}",f"STO(o,{i},{acc})"] if r.random()<.6 else ['s',f"{acc} = {acc}",""]);
            for _ in range(r.choice([0,1,1])): s.stmt(b1,[i]+([j] if ju else []),0,False)
            w=[v for v in s.w if s.w[v]==t and v!=acc]
            if w: b1.append(['s',f"{w[0]} = {w[0]} {op[0]} {acc}",(f"{w[0]}={rr}({w[0]}{op[0]}{acc})" if t in FT else f"{w[0]}=ck({w[0]}{op[0]}{acc},'{t}')")])
            out.append(['b',f"for {i} in 0..n",f"for {i} in range(0,n):",b1,None]); s.w={v:u for v,u in s.w.items() if v!=acc}; s.rd={x:u for x,u in s.rd.items() if x[0]!='t' and x not in(i,j,acc)}; return
        if k=='chain':   # independent latency chains per outer iteration
            t=r.choice(['i64','u32','u64','i64']); i=s.fresh('i'); j=s.fresh('i'); x=s.fresh('v'); c=s.fresh('v'); b1=[['s','','tick()'],['s',f"var {x}: {t} = ({i} as {t}) + 3",f"{x}={i}+3"],['s',f"var {c}: i64 = 0",f"{c}=0"]]; s.rd[i]='i64'; s.rd[x]=t; s.rd[c]='i64'; s.w[x]=t; s.w[c]='i64'
            ty=r.choice(['collatz','fix','until']); b2=[['s','','tick()']]
            if ty=='collatz': b2+= [['b',f"if ({x} & 1) == 0",f"if ({x}&1)==0:",[['s',f"{x} = {x} / 2",f"{x}=dvi({x},2)"]],[['s',f"{x} = {x} * 3 + 1",f"{x}=ck({x}*3+1,'{t}')"]]],['s',f"{c} += 1",f"{c}+=1"]]; hd=(f"while {x} != 1",f"while {x}!=1:")
            elif ty=='fix': b2+= [['s',f"{x} = ({x} * 5 + {c} as {t}) & 1023".replace(f"{c} as {t}",f"({c} as {t})"),f"{x}=ck(ck({x}*5,'{t}')+{c},'{t}')&1023"],['s',f"{c} += 1",f"{c}+=1"]]; hd=(f"while {c} < {r.choice(['8','m','20'])}",None)
            else: b2+= [['s',f"{x} = {x} ^ ({x} >> 2)",f"{x}={x}^({x}>>2)"],['s',f"{x} = ({x} * 3 + 1) & 4095",f"{x}=ck({x}*3+1,'{t}')&4095"],['s',f"{c} += 1",f"{c}+=1"]]; hd=(f"while ({x} & 7) != 3 && {c} < 30",f"while ({x}&7)!=3 and {c}<30:")
            if hd[1] is None: hd=(hd[0],hd[0]+":")
            if r.random()<.3: s.stmt(b2,[i],1,False)
            b1.append(['b',hd[0],hd[1],b2,None]); w=[v for v in s.w if s.w[v]=='i64' and v!=c]
            s.rd={z:u for z,u in s.rd.items() if z[0]!='t'}
            if w: b1.append(['s',f"{w[0]} = {w[0]} + {c}",f"{w[0]}={w[0]}+{c}"])
            for _ in range(r.randrange(0,2)): s.stmt(b1,[i],0,False)
            out.append(['b',f"for {i} in 0..n",f"for {i} in range(0,n):",b1,None])
            for z in(x,c): s.w.pop(z,None); s.rd.pop(z,None)
            s.rd={z:u for z,u in s.rd.items() if z[0]!='t' and z!=i}; return
        s.style='mix'; s.loop(out,0)
    # ---- output
    def fs(s,tree=None,ind=1):
        o=[]
        for it in (s.tree if tree is None else tree):
            if it[0]=='s':
                if it[1]: o.append('    '*ind+it[1])
            else:
                o.append('    '*ind+it[1]+' {'); o+=s.fs(it[3],ind+1)
                if it[4] is not None: o.append('    '*ind+'} else {'); o+=s.fs(it[4],ind+1)
                o.append('    '*ind+'}')
        return o
    def py(s,tree=None,ind=1):
        o=[]
        for it in (s.tree if tree is None else tree):
            if it[0]=='s':
                if it[2]: o.append(' '*ind+it[2])
            else:
                o.append(' '*ind+it[2]); o+=s.py(it[3],ind+1); o.append(' '*(ind+1)+'pass')
                if it[4] is not None: o.append(' '*ind+'else:'); o+=s.py(it[4],ind+1); o.append(' '*(ind+1)+'pass')
        return o
    def endvars(s):
        # every variable declared at the top level of the function
        d=[]
        for it in s.tree:
            if it[0]=='s':
                m=re.match(r'(?:var|let) (\w+): (\w+) =',it[1])
                if m: d.append((m.group(1),m.group(2)))
        return d
    def text(s):
        ps=", ".join(f"{a}: {t}" for a,t in s.params); o=["@inline(never)",f"fn f{s.fid}({ps}) -> i64 {{"]+s.fs()+["    var h: i64 = 7"]
        for v,t in s.endvars(): o.append(f"    h = (h ^ {('b64' if t=='f64' else 'b32')+'('+v+')' if t in FT else '('+v+' as i64)'}) & 0x3FFFFFFFFFFFFF; h = (h * 31 + (h >> 7)) & 0x3FFFFFFFFFFFFF")
        if s.loc: o.append(f"    for q in 0..16 {{ h = (h ^ {('b64(l0[q])' if s.loc=='f64' else 'b32(l0[q])') if s.loc in FT else '(l0[q] as i64)'}) & 0x3FFFFFFFFFFFFF; h = (h * 31 + (h >> 7)) & 0x3FFFFFFFFFFFFF }}")
        return "\n".join(o+["    return h","}"])
    def pytext(s):
        o=[f"def f{s.fid}({','.join(a for a,_ in s.params)}):"]+s.py()+[" h=7"]; M='0x3FFFFFFFFFFFFF'
        for v,t in s.endvars(): o.append(f" h=(wr(h,'i64')^{('b64' if t=='f64' else 'b32')+'('+v+')' if t in FT else 'wr('+v+',\"i64\")'})&{M}; h=(h*31+(h>>7))&{M}")
        if s.loc: o+= [" for q in range(16):",f"  h=(h^{('b64(l0.l[q])' if s.loc=='f64' else 'b32(l0.l[q])') if s.loc in FT else 'wr(l0.l[q],\"i64\")'})&{M}; h=(h*31+(h>>7))&{M}"]
        return "\n".join(o+[" return h"])
def COLL(p,n,rv):
    if n<0 or n>p.n: raise Bad('idx')
    for i in (range(n-1,-1,-1) if rv else range(n)): yield i,p.l[p.o+i]
HDR='''import std.io
@inline(never)
fn b64(x: f64) -> i64 { var t: f64 = x; let p = (&t) as *u64; let u = p[0]; if (u & 0x7fffffffffffffffu64) > 0x7ff0000000000000u64 { return 0x7ff8000000000000 }; return u as i64 }
@inline(never)
fn b32(x: f32) -> i64 { var t: f32 = x; let p = (&t) as *u32; let u = p[0]; if (u & 0x7fffffffu32) > 0x7f800000u32 { return 0x7fc00000 }; return u as i64 }
struct St { '''+", ".join(f"{a}: {t}" for a,t in STF)+''' }
var GS: St
'''
def header():
    o=HDR
    for t in IT+FT:
        o+=f"fn mn_{t}(a: {t}, b: {t}) -> {t} {{ if a < b {{ return a }}; return b }}\nfn mx_{t}(a: {t}, b: {t}) -> {t} {{ if a > b {{ return a }}; return b }}\n"
        if t not in FT: o+=f"fn ad_{t}(a: {t}, b: {t}) -> {t} {{ if a < b {{ return b - a }}; return a - b }}\n"
    o+="@inline(never)\nfn reset() {\n    for i in 0..%d {\n"%NA; g=''
    for t in AT:
        for q in range(3):
            g+=f"var G{t}{q}: [{NA}]{t}\n"; k=f"((i * {7+2*q} + {3+q}) % 23)"
            if t in FT: o+=f"        G{t}{q}[i] = ({k} as {t}) * 0.3{t} - {2.0 if q else 1.0}{t}\n"
            elif t[0]=='u': o+=f"        G{t}{q}[i] = ({k} * {5 if q==2 else 1}) as {t}\n"
            else: o+=f"        G{t}{q}[i] = ({k} - {5 if q else 0}) as {t}\n"
    o+="    }\n"+"".join(f"    GS.{a} = {i+1}{'.0' if t in FT else ''}\n" for i,(a,t) in enumerate(STF))+"}\n"
    for t in AT:
        c={'f64':'b64(p[i])','f32':'b32(p[i])'}.get(t,'(p[i] as i64)')
        o+=f"@inline(never)\nfn hh{t}(h0: i64, p: *const {t}) -> i64 {{ var h = h0; for i in 0..{NA} {{ h = (h ^ {c}) & 0x3FFFFFFFFFFFFF; h = (h * 31 + (h >> 7)) & 0x3FFFFFFFFFFFFF }}; return h }}\n"
    o+="@inline(never)\nfn hhS(h0: i64) -> i64 { var h = h0\n"+"".join(f"    h = (h ^ {('b64' if t=='f64' else 'b32')+'(GS.'+a+')' if t in FT else '(GS.'+a+' as i64)'}) & 0x3FFFFFFFFFFFFF; h = (h * 31 + (h >> 7)) & 0x3FFFFFFFFFFFFF\n" for a,t in STF)+"    return h\n}\n"
    return g.join([HDR,o[len(HDR):]])
M54=0x3FFFFFFFFFFFFF
def mixh(h,x): h=(wr(h,'i64')^x)&M54; return (h*31+(h>>7))&M54
ENV={k:v for k,v in globals().items() if callable(v) or k in('math',)}
class Call:
    def __init__(s,f,r):
        s.f=f; s.args=[]; ts=set()
        n=r.choice([0,1,2,3,4,5,6,7,8,9,10,12,13,15,16,17,20]); m=r.choice([0,1,2,3,4,4,5,7,8]); s.bind={}
        base=r.sample(range(3),3); ov=r.random()<.25
        for a,t in f.params:
            if t[0] in '*[' and t!='*St':
                e=t.lstrip('*[]'); q=base['abo'.index(a)] if not ov else base[0]; off=r.choice([0,0,0,1,2,4]) if not ov else r.choice([0,1,2,3,4,8]); ln=r.choice([NA-off,NA-off,max(n,1)+4 if n+4<=NA-off else NA-off]); s.args.append(('arr',e,q,off,ln,t[0]=='[')); ts.add((e,q))
            elif t=='*St': s.args.append(('st',))
            elif a=='n': s.args.append(('v',n,'i64'))
            elif a=='m': s.args.append(('v',m,'i64'))
            elif t in FT: s.args.append(('v',(r32 if t=='f32' else ident)(r.choice([0.0,1.0,-1.5,0.3,2.0])),t))
            else: s.args.append(('v',r.choice([0,1,2,3,5,9,17] if t[0]=='u' else [0,1,-1,2,3,-7,17]),t))
        s.ts=sorted(ts)
    def fs(s):
        o=[]
        for a in s.args:
            if a[0]=='arr': _,e,q,off,ln,sl=a; o.append(f"G{e}{q}[{off}..{off+ln}]" if sl else f"&G{e}{q}[{off}]")
            elif a[0]=='st': o.append("&GS")
            else: o.append(lit(a[1],a[2]))
        x=f"f{s.f.fid}({', '.join(o)})"
        for e,q in s.ts: x=f"hh{e}({x}, &G{e}{q}[0])"
        if s.f.st: x=f"hhS({x})"
        return f"    reset(); io_print_i64({x}); io_println(\"\")"
    def model(s,fn):
        mem={k:[init_val(k[0],k[1],i) for i in range(NA)] for k in s.ts}; S_={a:(float(i+1) if t in FT else i+1) for i,(a,t) in enumerate(STF)}; o=[]
        for a in s.args:
            if a[0]=='arr': _,e,q,off,ln,sl=a; o.append(Ptr(mem[(e,q)],off,ln if sl else NA-off))
            elif a[0]=='st': o.append(S_)
            else: o.append(a[1])
        FUEL[0]=3000
        try: h=fn(*o)
        except Bad: return None
        for k in s.ts:
            for x in mem[k]: h=mixh(h,b64(x) if k[0]=='f64' else b32(x) if k[0]=='f32' else wr(x,'i64'))
        if s.f.st:
            for a,t in STF: h=mixh(h,b64(S_[a]) if t=='f64' else b32(S_[a]) if t=='f32' else wr(S_[a],'i64'))
        return h
def compile_model(f):
    g=dict(ENV); g['Ptr']=Ptr; exec(compile(f.pytext(),f"f{f.fid}",'exec'),g); return g[f"f{f.fid}"]
def build(fs,calls):
    src=header()+"\n".join(f.text() for f in fs)+"\n"; lines=[c.fs() for c in calls]; parts=[lines[i:i+40] for i in range(0,len(lines),40)]
    for i,p in enumerate(parts): src+=f"@inline(never)\nfn part{i}() {{\n"+"\n".join(p)+"\n}\n"
    return src+"fn main() -> i32 {\n"+"\n".join(f"    part{i}()" for i in range(len(parts)))+"\n    return 0\n}\n"
def gen(seed,nf):
    r=random.Random(seed); fs=[]; calls=[]; exp=[]
    while len(fs)<nf:
        f=Fn(r,len(fs));
        if '_BAD' in "\n".join(f.py()): continue
        try: fn=compile_model(f)
        except SyntaxError as e: print("model syntax",e,f.pytext()); raise
        got=0; dead=False
        for _ in range(9):
            c=Call(f,r)
            try: x=c.model(fn)
            except (UnboundLocalError,NameError): dead=True; break
            if x is not None: calls.append(c); exp.append((f.fid,x)); got+=1
            if got>=5: break
        if dead:
            while calls and calls[-1].f is f: calls.pop(); exp.pop()
            continue
        fs.append(f)
    return fs,calls,exp

LOCK = threading.Lock()

def one(job):
    seed, nf, cfgs, ficshc, work, xflags, run_pfx, keep_dir = job
    with LOCK:
        fs, calls, exp = gen(seed, nf)
    src = build(fs, calls)
    p = os.path.join(work, f"lp_{seed}")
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
                bad.append((c, f"rc={q.returncode} n={len(got)}/{len(exp)} funcs={w[:8]} {q.stderr[:160]}"))
        except subprocess.TimeoutExpired:
            bad.append((c, "TIMEOUT"))
    if bad and keep_dir:
        os.makedirs(keep_dir, exist_ok=True)
        shutil.copyfile(p + ".fsc", os.path.join(keep_dir, f"lp_{seed}.fsc"))
    for ext in (".x", ".fsc"):
        try:
            os.unlink(p + ext)
        except OSError:
            pass
    return seed, bad, len(exp)

def main() -> int:
    global KIND
    ap = argparse.ArgumentParser(description="Loop/SLP/vectorization differential model fuzzer")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--seed-offset", type=int, default=0)
    ap.add_argument("--seeds", type=int, default=24, help="Number of generated files (0 = use --seconds)")
    ap.add_argument("--seconds", type=float, default=0.0, help="Time budget in seconds when --seeds=0")
    ap.add_argument("--funcs", type=int, default=24)
    ap.add_argument("--jobs", type=int, default=min(4, max(1, os.cpu_count() or 2)))
    ap.add_argument("--target", default="x86_64-linux")
    ap.add_argument("--configs", default="")
    ap.add_argument("--kind", default=None)
    ap.add_argument("--require-emu", action="store_true", help="Fail instead of skipping when target emulator is unavailable")
    ap.add_argument("--keep-dir", default="")
    args = ap.parse_args()
    KIND = args.kind

    run_pfx = _exec_prefix(args.target)
    if run_pfx is None:
        if args.require_emu:
            print(f"FAIL [fuzz_loops_model]: required emulator unavailable for --target={args.target}", file=sys.stderr)
            return 1
        print(f"SKIP [fuzz_loops_model]: emulator unavailable for --target={args.target}")
        return 0
    xflags = [f"--target={args.target}"] if args.target != "x86_64-linux" else []
    cfgs = [c.strip() for c in (args.configs or _default_configs(args.target)).split(";") if c.strip()]
    work = tempfile.mkdtemp(prefix="ficsh_loops_")
    t0 = time.monotonic()
    n = hits = nc = 0
    s = 1 + args.seed_offset
    try:
        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
            if args.seeds > 0:
                jobs = [(s + i, args.funcs, cfgs, args.ficshc, work, xflags, run_pfx, args.keep_dir) for i in range(args.seeds)]
                for seed, bad, k in ex.map(one, jobs):
                    n += 1
                    nc += k
                    if bad:
                        hits += 1
                        if hits <= 8:
                            print(f"FAIL [fuzz_loops_model] seed={seed} {bad}", file=sys.stderr, flush=True)
            else:
                while time.monotonic() - t0 < max(1.0, args.seconds):
                    batch = [(s + i, args.funcs, cfgs, args.ficshc, work, xflags, run_pfx, args.keep_dir) for i in range(args.jobs * 2)]
                    for seed, bad, k in ex.map(one, batch):
                        n += 1
                        nc += k
                        if bad:
                            hits += 1
                            if hits <= 8:
                                print(f"FAIL [fuzz_loops_model] seed={seed} {bad}", file=sys.stderr, flush=True)
                    s += args.jobs * 2
    finally:
        shutil.rmtree(work, ignore_errors=True)
    dt = time.monotonic() - t0
    print(f"fuzz_loops_model ({args.target}, offset={args.seed_offset}): {n} files ({n * args.funcs} funcs, {nc} calls), {hits} hit(s) in {dt:.1f}s")
    return 1 if hits else 0

if __name__ == "__main__":
    sys.exit(main())
