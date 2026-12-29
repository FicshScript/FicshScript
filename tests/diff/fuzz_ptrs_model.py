#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Memory, aliasing, struct-copy, and multi-def pointer model fuzzer.

Generates programs with address-taken locals/arrays/structs, pointer swaps and conditional
reassignments, struct copies/by-value calls, and aliasing pointer parameters, comparing
compiled execution against a byte-exact Python memory model.
"""
import argparse, os, random, shutil, subprocess, sys, tempfile, time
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

SZ={'i64':8,'u64':8,'i32':4,'u32':4,'u16':2,'i16':2,'u8':1,'i8':1}
def norm(v,t):
    b=SZ[t]*8; v&=(1<<b)-1
    if t[0]=='i' and v>>(b-1): v-=1<<b
    return v
STRUCTS={'S3':[('x','i64',0),('y','i64',8),('z','i64',16)],'S4':[('a','i32',0),('b','i32',4),('c','i64',8)],'S5':[('u','u8',0),('v','u8',1),('w','u16',2),('k','i32',4),('m','i64',8),('n','i64',16)]}
SSZ={'S3':24,'S4':16,'S5':24,'B4':32}
M=0xFFFFF
class Brk(Exception): pass
class Cnt(Exception): pass
class Env:
    def __init__(s): s.m={}; s.p={}; s.v={}
def ld(e,ob,off,t):
    b=e.m[ob]; n=SZ[t]; assert 0<=off and off+n<=len(b),(ob,off,t,len(b)); return norm(int.from_bytes(b[off:off+n],'little'),t)
def st(e,ob,off,t,v):
    b=e.m[ob]; n=SZ[t]; assert 0<=off and off+n<=len(b),(ob,off,t,len(b)); b[off:off+n]=(v&((1<<(8*n))-1)).to_bytes(n,'little')
class F:
    def __init__(s,r,idx):
        s.r=r; s.fid=idx; s.n=0; s.objs={}; s.ptrs={}; s.sptrs={}; s.ints=['c0','c1']; s.lines=[]; s.fns=[]; s.loops=[]; s.depth=0
        s.pun=r.random()<.3
        s.objs['A']=('arr','i64',8); s.objs['B']=('arr','i64',8)   # caller arrays (64 bytes), through q0,q1
        s.ptrs['q0']=('i64',64); s.ptrs['q1']=('i64',64)
        pre=[]
        for i in range(r.randrange(1,4)):
            t=r.choice(['i64','i64','i64','i32','u8']); nm=f"x{i}"; k=r.randrange(1,100); s.objs[nm]=('sc',t,1)
            pre.append(([f"var {nm}: {t} = {k}"],lambda e,nm=nm,t=t,k=k:(e.m.__setitem__(nm,bytearray(SZ[t])),st(e,nm,0,t,k))))
        for i in range(r.randrange(0,3)):
            t=r.choice(['i64','i64','i64','i32','u8']); n=r.choice([2,3,4,4,8]); nm=f"a{i}"; s.objs[nm]=('arr',t,n)
            pre.append(([f"var {nm}: [{n}]{t}"],lambda e,nm=nm,t=t,n=n:e.m.__setitem__(nm,bytearray(SZ[t]*n))))
            if r.random()<.7:
                mul=r.randrange(1,9); ad=r.randrange(20)
                src=r.random()<.4
                def f(e,nm=nm,t=t,n=n,mul=mul,ad=ad,src=src):
                    for q in range(n): st(e,nm,q*SZ[t],t,((ld(e,*e_ptr(e,'q0',(q&7)*8),'i64')&M) if src else q*mul)+ad)
                rhs=f"(q0[q & 7] & {M}) + {ad}" if src else f"q * {mul} + {ad}"
                pre.append(([f"for q in 0..{n} {{ {nm}[q] = ({rhs}) as {t} }}"],f))
        for i in range(r.randrange(0,3)):
            t=r.choice(['S3','S3','S4','S5']); nm=f"s{i}"; s.objs[nm]=('st',t,1); fl=STRUCTS[t]; ks=[r.randrange(1,60) for _ in fl]
            if r.random()<.25 and t=='S3':
                j=r.randrange(0,5)
                pre.append(([f"var {nm}: S3 = ((q0 as *u8) + {j*8}) as *S3 ? " ],None)) if False else pre.append(([f"var {nm}: S3 = s3_make(q0[{j}], c0, {ks[0]})"],lambda e,nm=nm,j=j,k=ks[0]:(e.m.__setitem__(nm,bytearray(24)),st(e,nm,0,'i64',ld(e,*e_ptr(e,'q0',j*8),'i64')),st(e,nm,8,'i64',e.v['c0']),st(e,nm,16,'i64',k))))
            else:
                def f(e,nm=nm,t=t,fl=fl,ks=ks):
                    e.m[nm]=bytearray(SSZ[t])
                    for (a,b,c),k in zip(fl,ks): st(e,nm,c,b,k)
                pre.append(([f"var {nm}: {t}"]+[f"{nm}.{a} = {k}" for (a,b,c),k in zip(fl,ks)],f))
        s.pre=pre
        s.preout=[]
        for x in pre: s.emit(s.preout,x)
        s.body=[]
        for i in range(r.randrange(1,4)): s.emit(s.body,s.newptr())
        if any(o[0]=='st' for o in s.objs.values()) and r.random()<.6: s.emit(s.body,s.newsptr())
        s.budget=r.randrange(5,16)
        while s.budget>0: s.emit(s.body,s.stmt())
        # final state
        for nm,o in s.objs.items():
            if nm in('A','B'): continue
            if r.random()<.6: s.emit(s.body,s.hashobj(nm))
    def emit(s,l,x): l.append(x)
    def fresh(s,p='t'): s.n+=1; return f"{p}{s.n}"
    # ---- places: returns (text, type, fn env->(obj,off))
    def idx(s,n):
        """index expression in 0..n-1"""
        r=s.r; c=[]
        for v,lim in s.loops:
            if lim<=n: c+=[(v,(lambda e,v=v:e.v[v]))]*3
        if c and r.random()<.7: return r.choice(c)
        if r.random()<.5 or n&(n-1): k=r.randrange(n); return str(k),(lambda e,k=k:k)
        v=r.choice(s.ints+[a for a,_ in s.loops]); return f"({v} & {n-1})",(lambda e,v=v,n=n:e.v[v]&(n-1))
    def place(s,write=False):
        r=s.r
        for _ in range(50):
            k=r.choice(['sc','sc','arr','arr','fld','ptr','ptr','ptr','ptr','sp','pun'])
            if k=='sc':
                c=[n for n,o in s.objs.items() if o[0]=='sc']
                if c: n=r.choice(c); return n,s.objs[n][1],(lambda e,n=n:(n,0))
            elif k=='arr':
                c=[n for n,o in s.objs.items() if o[0]=='arr' and n not in('A','B')]
                if c:
                    n=r.choice(c); _,t,l=s.objs[n]; i,f=s.idx(l); return f"{n}[{i}]",t,(lambda e,n=n,f=f,z=SZ[t]:(n,f(e)*z))
            elif k=='fld':
                c=[n for n,o in s.objs.items() if o[0]=='st']
                if c:
                    n=r.choice(c); a,t,o=r.choice(STRUCTS[s.objs[n][1]]); return f"{n}.{a}",t,(lambda e,n=n,o=o:(n,o))
            elif k=='ptr':
                n=r.choice(list(s.ptrs)); t,x=s.ptrs[n]; i,f=s.idx(x//SZ[t]); return f"{n}[{i}]",t,(lambda e,n=n,f=f,z=SZ[t]:e_ptr(e,n,f(e)*z))
            elif k=='sp' and s.sptrs:
                n=r.choice(list(s.sptrs)); a,t,o=r.choice(STRUCTS[s.sptrs[n]]); return f"{n}.{a}",t,(lambda e,n=n,o=o:e_ptr(e,n,o))
            elif k=='pun' and s.pun:
                n=r.choice(list(s.ptrs)); t,x=s.ptrs[n]; u=r.choice(['u8','u16','i32','u32']);
                if x//SZ[u]<1: continue
                i,f=s.idx(x//SZ[u]); return f"({n} as *{u})[{i}]",u,(lambda e,n=n,f=f,z=SZ[u]:e_ptr(e,n,f(e)*z))
        return 'x0',s.objs['x0'][1],(lambda e:('x0',0))
    def val(s,d=2):
        r=s.r; k=r.random()
        if d<=0 or k<.45:
            if r.random()<.65:
                t,ty,f=s.place();
                return (f"(({t} as i64) & {M})" if ty!='i64' else f"({t} & {M})"),(lambda e,f=f,ty=ty:ld(e,*f(e),ty)&M)
            if r.random()<.7:
                v=r.choice(s.ints+[a for a,_ in s.loops]); return f"({v} & {M})",(lambda e,v=v:e.v[v]&M)
            c=r.randrange(100); return str(c),(lambda e,c=c:c)
        a,f=s.val(d-1); b,g=s.val(d-1); o=r.choice(['+','+','-','^','*'])
        if o=='*': c=r.randrange(2,9); return f"({a} * {c})",(lambda e:f(e)*c)
        h={'+':lambda x,y:x+y,'-':lambda x,y:x-y,'^':lambda x,y:x^y}[o]
        return f"({a} {o} {b})",(lambda e:h(f(e),g(e)))
    def cond(s):
        r=s.r; a,f=s.val(1); k=r.random()
        if k<.4: b,g=s.val(1)
        else: c=r.randrange(60); b,g=str(c),(lambda e,c=c:c)
        if k>.75: return f"({a} & 1) == 0",(lambda e:(f(e)&1)==0)
        o=r.choice(['<','>','==','!=','<=']); h={'<':lambda x,y:x<y,'>':lambda x,y:x>y,'==':lambda x,y:x==y,'!=':lambda x,y:x!=y,'<=':lambda x,y:x<=y}[o]
        return f"{a} {o} {b}",(lambda e:h(f(e),g(e)))
    # ---- pointer targets
    def target(s,t,ext):
        """address of an element of type t with at least ext bytes after it"""
        r=s.r; c=[]
        for n,(k,ty,l) in s.objs.items():
            if k=='sc' and ty==t and SZ[t]>=ext: c.append((f"&{n}",lambda e,n=n:(n,0)))
            elif k=='arr' and ty==t and n not in('A','B'):
                for i in range(l):
                    if (l-i)*SZ[t]>=ext: c.append((f"&{n}[{i}]",lambda e,n=n,i=i,z=SZ[t]:(n,i*z)))
            elif k=='st' and ty!='B4':
                for a,b,o in STRUCTS[ty]:
                    if b==t and SZ[t]>=ext: c.append((f"&{n}.{a}",lambda e,n=n,o=o:(n,o)))
        for n,(ty,x) in s.ptrs.items():
            if ty==t:
                for i in range(x//SZ[t]):
                    if x-i*SZ[t]>=ext: c.append((f"&{n}[{i}]" if i or r.random()<.3 else n,lambda e,n=n,i=i,z=SZ[t]:e_ptr(e,n,i*z)))
        return r.choice(c) if c else None
    def newptr(s):
        r=s.r; t=r.choice(['i64','i64','i64','i64','i32','u8']); ext=SZ[t]*r.choice([1,1,1,2,3,4]); g=s.target(t,ext)
        if g is None: t='i64'; ext=8; g=s.target(t,ext)
        n=s.fresh('p'); tx,f=g; s.ptrs[n]=(t,ext); kw=r.choice(['var','var','let'])
        s.__dict__.setdefault('mutp',[]);
        if kw=='var': s.mutp.append(n)
        return [f"{kw} {n}: *{t} = {tx}"],(lambda e,n=n,f=f:e.p.__setitem__(n,f(e)))
    def newsptr(s):
        r=s.r; c=[n for n,o in s.objs.items() if o[0]=='st']; n=r.choice(c); t=s.objs[n][1]; p=s.fresh('sp'); s.sptrs[p]=t
        return [f"var {p}: *{t} = &{n}"],(lambda e,n=n,p=p:e.p.__setitem__(p,(n,0)))
    # ---- statements
    def block(s,k):
        """k statements with their own scope for names"""
        si,sp,ss,sm=list(s.ints),dict(s.ptrs),dict(s.sptrs),list(getattr(s,'mutp',[])); o=[s.stmt() for _ in range(k)]
        s.ints,s.ptrs,s.sptrs,s.mutp=si,sp,ss,sm
        def run(e):
            for _,f in o: f(e)
        return ["    "+x for l,_ in o for x in l],run
    def stmt(s):
        r=s.r; s.budget-=1
        ks=['set']*7+['let']*4+['h']*4+['ptr']*2+['reptr']*4+['swap']*2+['call']*4+['copy']*3+['sval']*2
        if s.depth<2 and s.budget>1: ks+=['if']*4+['loop']*5
        if s.loops: ks+=['brk']
        k=r.choice(ks)
        if k=='set':
            t,ty,f=s.place(True); v,g=s.val()
            def run(e): x=g(e); st(e,*f(e),ty,x)
            return [f"{t} = {v}" if ty=='i64' else f"{t} = {v} as {ty}"],run
        if k=='let':
            v,g=s.val(); n=s.fresh();
            if r.random()<.3:
                t,ty,f=s.place(); s.ints.append(n); return [f"let {n} = {t} as i64" if ty!='i64' else f"let {n} = {t}"],(lambda e:e.v.__setitem__(n,ld(e,*f(e),ty)))
            s.ints.append(n); return [f"let {n}: i64 = {v}"],(lambda e:e.v.__setitem__(n,g(e)))
        if k=='h':
            v,g=s.val(); return [f"h = ((h * 31) ^ {v}) & 0xFFFFFFFFFF"],(lambda e:e.v.__setitem__('h',((e.v['h']*31)^g(e))&0xFFFFFFFFFF))
        if k=='ptr': return s.newptr()
        if k=='reptr':
            c=getattr(s,'mutp',[])
            if s.sptrs and r.random()<.3:
                p=r.choice(list(s.sptrs)); c2=[n for n,o in s.objs.items() if o[0]=='st' and o[1]==s.sptrs[p]]; n=r.choice(c2); tx,f=f"&{n}",(lambda e,n=n:(n,0))
            elif c:
                p=r.choice(c); g=s.target(*s.ptrs[p])
                if g is None: return s.stmt()
                tx,f=g
            else: return s.newptr()
            if r.random()<.6:
                c,cf=s.cond()
                def run(e):
                    if cf(e): e.p[p]=f(e)
                return [f"if {c} {{ {p} = {tx} }}"],run
            return [f"{p} = {tx}"],(lambda e:e.p.__setitem__(p,f(e)))
        if k=='swap':
            c=getattr(s,'mutp',[]); pr=[(a,b) for a in c for b in c if a!=b and s.ptrs[a]==s.ptrs[b]]
            if not pr: return s.stmt()
            a,b=r.choice(pr); n=s.fresh('w')
            def run(e): e.p[a],e.p[b]=e.p[b],e.p[a]
            return [f"let {n} = {a}; {a} = {b}; {b} = {n}"],run
        if k=='call':
            o=r.choice(['get','get','set','set','swap','bump','bump','sum'])
            a=s.target('i64',8)
            if o=='get': n=s.fresh(); s.ints.append(n); w=r.choice(['h_get','h_getn']); return [f"let {n} = {w}({a[0]})"],(lambda e:e.v.__setitem__(n,ld(e,*a[1](e),'i64')&M))
            if o=='set':
                v,g=s.val(); w=r.choice(['h_set','h_setn'])
                def run(e): x=g(e); st(e,*a[1](e),'i64',x)
                # the pointer argument is evaluated first, but the value has no side effects
                return [f"{w}({a[0]}, {v})"],run
            if o=='bump':
                v,g=s.val(1); n=s.fresh(); s.ints.append(n)
                def run(e): x=g(e); q=a[1](e); old=ld(e,*q,'i64')&M; st(e,*q,'i64',old+x); e.v[n]=old
                return [f"let {n} = {r.choice(['h_bump','h_bumpn'])}({a[0]}, {v})"],run
            if o=='swap':
                b=s.target('i64',8)
                def run(e):
                    p,q=a[1](e),b[1](e); x=ld(e,*p,'i64'); y=ld(e,*q,'i64'); st(e,*p,'i64',y); st(e,*q,'i64',x)
                return [f"h_swap({a[0]}, {b[0]})"],run
            m=r.choice([2,3,4,8]); a=s.target('i64',8*m); n=s.fresh(); s.ints.append(n)
            def run(e): ob,of=a[1](e); e.v[n]=sum(ld(e,ob,of+8*i,'i64')&M for i in range(m))
            return [f"let {n} = h_sum({a[0]}, {m})"],run
        if k in('copy','sval'):
            c=[n for n,o in s.objs.items() if o[0]=='st']
            if not c: return s.stmt()
            n=r.choice(c); t=s.objs[n][1]; src=[(x,(lambda e,x=x:(x,0))) for x in c if s.objs[x][1]==t]+[(f"{p}[0]",(lambda e,p=p:e.p[p])) for p,y in s.sptrs.items() if y==t]
            x,f=r.choice(src)
            if k=='sval' and t=='S3':
                w=s.fresh(); s.ints.append(w)
                if r.random()<.5: return [f"let {w} = s3_sum({x})"],(lambda e:e.v.__setitem__(w,(lambda q:(ld(e,q[0],q[1],'i64')&M)+(ld(e,q[0],q[1]+8,'i64')&M)*3+(ld(e,q[0],q[1]+16,'i64')&M)*5)(f(e))))
                v,g=s.val(1)
                def run(e): q=f(e); z=[ld(e,q[0],q[1]+8*i,'i64') for i in range(3)]; e.v[w]=z[0]&M; x=g(e); st(e,n,0,'i64',z[1]); st(e,n,8,'i64',z[2]); st(e,n,16,'i64',x)
                return [f"let {w} = {x}.x & {M}",f"{n} = s3_shift({x}, {v})"],run
            if r.random()<.45 or x==n:
                w=s.fresh('s'); s_obj=(w,t)
                def run(e): q=f(e); e.m[w]=bytearray(e.m[q[0]][q[1]:q[1]+SSZ[t]])
                a,ty,o=r.choice(STRUCTS[t]); inner,rn=s.block(r.randrange(1,3)) if s.depth<2 and s.budget>2 and not s.loops else ([],lambda e:None); z=s.fresh(); s.ints.append(z)
                def run2(e): run(e); rn(e); e.v[z]=ld(e,w,o,ty)
                return [f"var {w}: {t} = {x}"]+[l[4:] for l in inner]+[f"let {z} = {w}.{a} as i64"],run2
            dst=r.choice([(n,(lambda e,n=n:(n,0)))]+[(f"{p}[0]",(lambda e,p=p:e.p[p])) for p,y in s.sptrs.items() if y==t])
            def run(e): q=f(e); d=dst[1](e); b=bytes(e.m[q[0]][q[1]:q[1]+SSZ[t]]); e.m[d[0]][d[1]:d[1]+SSZ[t]]=b
            return [f"{dst[0]} = {x}"],run
        if k=='brk':
            c,cf=s.cond(); w=r.choice(['break','continue']) if s.loops and s.loopkind[-1]=='for' else 'break'
            def run(e):
                if cf(e): raise (Brk if w=='break' else Cnt)()
            return [f"if {c} {{ {w} }}"],run
        if k=='if':
            c,cf=s.cond(); s.depth+=1; a,f=s.block(r.randrange(1,4)); el=r.random()<.45; b,g=s.block(r.randrange(1,3)) if el else ([],None); s.depth-=1
            def run(e):
                if cf(e): f(e)
                elif g: g(e)
            return [f"if {c} {{"]+a+(["} else {"]+b if el else [])+["}"],run
        if k=='loop':
            T=r.choice([1,2,3,4,4,5,8]); v=s.fresh('i'); kind=r.choice(['for','for','while','down','forn']); s.__dict__.setdefault('loopkind',[])
            lim=T; s.loops.append((v,lim)); s.loopkind.append('for' if kind in('for','forn') else 'while'); s.depth+=1; a,f=s.block(r.randrange(1,5)); s.depth-=1; s.loops.pop(); s.loopkind.pop()
            if kind=='forn':
                w=r.choice(s.ints); hd=[f"for {v} in 0..(({w} & {M}) % {T+1}) {{"]; cnt=lambda e:(e.v[w]&M)%(T+1)
            else: cnt=lambda e:T
            def run(e):
                n=cnt(e); rg=range(n) if kind!='down' else range(n-1,-1,-1)
                for i in rg:
                    e.v[v]=i
                    try: f(e)
                    except Cnt: continue
                    except Brk: break
            if kind=='for': return [f"for {v} in 0..{T} {{"]+a+["}"],run
            if kind=='forn': return hd+a+["}"],run
            if kind=='while': return [f"var {v}: i64 = 0",f"while {v} < {T} {{"]+a+[f"    {v} += 1","}"],run
            return [f"var {v}: i64 = {T-1}",f"while {v} >= 0 {{"]+a+[f"    {v} -= 1","}"],run
    def hashobj(s,n):
        k,t,l=s.objs[n]
        if k=='sc': fl=[(n,t,0)]
        elif k=='arr': fl=[(f"{n}[{i}]",t,i*SZ[t]) for i in range(l)]
        else: fl=[(f"{n}.{a}",b,o) for a,b,o in STRUCTS[t]]
        if s.r.random()<.5 and len(fl)>1: fl=[s.r.choice(fl)]
        def run(e):
            for _,b,o in fl: e.v['h']=((e.v['h']*31)^(ld(e,n,o,b)&M))&0xFFFFFFFFFF
        return [f"h = ((h * 31) ^ (({x} as i64) & {M})) & 0xFFFFFFFFFF" if b!='i64' else f"h = ((h * 31) ^ ({x} & {M})) & 0xFFFFFFFFFF" for x,b,o in fl],run
    def text(s):
        o=["@inline(never)",f"fn f{s.fid}(q0: *i64, q1: *i64, c0: i64, c1: i64) -> i64 {{","    var h: i64 = 7"]
        for l,_ in s.preout+s.body: o+=["    "+x for x in l]
        return "\n".join(o+["    return h","}"])
    def run(s,mem,a,b,c0,c1):
        e=Env(); e.m=mem; e.p={'q0':a,'q1':b}; e.v={'c0':c0,'c1':c1,'h':7}
        for _,f in s.preout+s.body: f(e)
        return e.v['h']
def e_ptr(e,n,o): b,x=e.p[n]; return b,x+o
HDR=f"""import std.io
struct S3 {{ x: i64, y: i64, z: i64 }}
struct S4 {{ a: i32, b: i32, c: i64 }}
struct S5 {{ u: u8, v: u8, w: u16, k: i32, m: i64, n: i64 }}
fn h_get(p: *i64) -> i64 {{ return p[0] & {M} }}
@inline(never)
fn h_getn(p: *i64) -> i64 {{ return p[0] & {M} }}
fn h_set(p: *i64, v: i64) {{ p[0] = v }}
@inline(never)
fn h_setn(p: *i64, v: i64) {{ p[0] = v }}
fn h_bump(p: *i64, v: i64) -> i64 {{ let o = p[0] & {M}; p[0] = o + v; return o }}
@inline(never)
fn h_bumpn(p: *i64, v: i64) -> i64 {{ let o = p[0] & {M}; p[0] = o + v; return o }}
fn h_swap(p: *i64, q: *i64) {{ let t = p[0]; p[0] = q[0]; q[0] = t }}
@inline(never)
fn h_sum(p: *i64, n: i64) -> i64 {{ var s: i64 = 0; for i in 0..n {{ s += p[i] & {M} }}; return s }}
fn s3_sum(s: S3) -> i64 {{ return (s.x & {M}) + (s.y & {M}) * 3 + (s.z & {M}) * 5 }}
fn s3_make(x: i64, y: i64, z: i64) -> S3 {{ var s: S3; s.x = x; s.y = y; s.z = z; return s }}
@inline(never)
fn s3_shift(s: S3, v: i64) -> S3 {{ var r: S3 = s; r.x = s.y; r.y = s.z; r.z = v; return r }}
"""
def make(seed,nf):
    r=random.Random(seed); fs=[F(r,i) for i in range(nf)]; calls=[]; exp=[]
    mem0={'A':bytearray(80*8),'B':bytearray(80*8)}
    for i in range(10): st_env=None
    for f in fs:
        for j in range(4):
            al=r.random()<.3; c0=r.randrange(0,70); c1=r.randrange(0,1000); o0=r.randrange(0,3); o1=o0+r.choice([0,1]) if al else 0
            # fresh data for each call
            calls.append(f"    fill(&A[0], &B[0], {c1}); io_print_i64(f{f.fid}(&A[{o0}], {'&A['+str(o1)+']' if al else '&B[0]'}, {c0}, {c1})); io_print(\" \"); io_print_i64(chk(&A[0], &B[0])); io_println(\"\")")
            mem={'A':bytearray(96),'B':bytearray(96)}
            for i in range(12):
                mem['A'][8*i:8*i+8]=((i*7+c1)&0xFFFF).to_bytes(8,'little'); mem['B'][8*i:8*i+8]=((i*13+c1*3)&0xFFFF).to_bytes(8,'little')
            v=f.run(mem,('A',8*o0),('A',8*o1) if al else ('B',0),c0,c1); h=3
            for i in range(12):
                for q in 'AB': h=((h*31)^(int.from_bytes(mem[q][8*i:8*i+8],'little')&M))&0xFFFFFFFFFF
            exp.append((f.fid,f"{v} {h}"))
    src=HDR+"\n".join(f.text() for f in fs)+"\n"
    src+=f"""@inline(never)
fn fill(a: *i64, b: *i64, c: i64) {{ for i in 0..12 {{ a[i] = (i * 7 + c) & 0xFFFF; b[i] = (i * 13 + c * 3) & 0xFFFF }} }}
@inline(never)
fn chk(a: *i64, b: *i64) -> i64 {{ var h: i64 = 3; for i in 0..12 {{ h = ((h * 31) ^ (a[i] & {M})) & 0xFFFFFFFFFF; h = ((h * 31) ^ (b[i] & {M})) & 0xFFFFFFFFFF }}; return h }}
"""
    parts=[calls[i:i+20] for i in range(0,len(calls),20)]
    for i,p in enumerate(parts): src+=f"@inline(never)\nfn part{i}() {{\n    var A: [12]i64\n    var B: [12]i64\n"+"\n".join(p)+"\n}\n"
    src+="fn main() -> i32 {\n"+"\n".join(f"    part{i}()" for i in range(len(parts)))+"\n    return 0\n}\n"
    return src,exp

def one(job):
    seed, nf, cfgs, ficshc, work, xflags, run_pfx, keep_dir = job
    try:
        src, exp = make(seed, nf)
    except AssertionError as x:
        return seed, [("GEN", str(x))]
    p = os.path.join(work, f"pt_{seed}")
    with open(p + ".fsc", "w", encoding="utf-8") as f:
        f.write(src)
    bad = []
    for c in cfgs:
        try:
            q = subprocess.run([ficshc, "-I", ROOT, "--no-mem-warnings", *xflags, *c.split(), p + ".fsc", "-o", p + ".x"],
                               capture_output=True, text=True, timeout=60)
            if q.returncode != 0:
                bad.append((c, "COMPILE " + (q.stderr + q.stdout)[:300]))
                break
            q = subprocess.run([*run_pfx, p + ".x"], capture_output=True, text=True, timeout=20)
            got = q.stdout.split("\n")[:-1]
            w = sorted({i for (i, v), g in zip(exp, got) if v != g})
            if w or q.returncode != 0 or len(got) != len(exp):
                bad.append((c, f"rc={q.returncode} n={len(got)}/{len(exp)} funcs={w[:8]} {q.stderr[:120]}"))
        except subprocess.TimeoutExpired:
            bad.append((c, "TIMEOUT"))
    if bad and keep_dir:
        os.makedirs(keep_dir, exist_ok=True)
        shutil.copyfile(p + ".fsc", os.path.join(keep_dir, f"pt_{seed}.fsc"))
    for ext in (".x", ".fsc"):
        try:
            os.unlink(p + ext)
        except OSError:
            pass
    return seed, bad

def main() -> int:
    ap = argparse.ArgumentParser(description="Pointer/aliasing/struct-copy differential model fuzzer")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--seed-offset", type=int, default=0)
    ap.add_argument("--seeds", type=int, default=32, help="Number of generated files (0 = use --seconds)")
    ap.add_argument("--seconds", type=float, default=0.0, help="Time budget in seconds when --seeds=0")
    ap.add_argument("--funcs", type=int, default=25)
    ap.add_argument("--jobs", type=int, default=min(4, max(1, os.cpu_count() or 2)))
    ap.add_argument("--target", default="x86_64-linux")
    ap.add_argument("--configs", default="")
    ap.add_argument("--require-emu", action="store_true", help="Fail instead of skipping when target emulator is unavailable")
    ap.add_argument("--keep-dir", default="")
    args = ap.parse_args()

    run_pfx = _exec_prefix(args.target)
    if run_pfx is None:
        if args.require_emu:
            print(f"FAIL [fuzz_ptrs_model]: required emulator unavailable for --target={args.target}", file=sys.stderr)
            return 1
        print(f"SKIP [fuzz_ptrs_model]: emulator unavailable for --target={args.target}")
        return 0
    xflags = [f"--target={args.target}"] if args.target != "x86_64-linux" else []
    cfgs = [c.strip() for c in (args.configs or _default_configs(args.target)).split(";") if c.strip()]
    work = tempfile.mkdtemp(prefix="ficsh_ptrs_")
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
                            print(f"FAIL [fuzz_ptrs_model] seed={seed} {bad}", file=sys.stderr, flush=True)
            else:
                while time.monotonic() - t0 < max(1.0, args.seconds):
                    batch = [(s + i, args.funcs, cfgs, args.ficshc, work, xflags, run_pfx, args.keep_dir) for i in range(args.jobs * 2)]
                    for seed, bad in ex.map(one, batch):
                        n += 1
                        if bad:
                            hits += 1
                            if hits <= 8:
                                print(f"FAIL [fuzz_ptrs_model] seed={seed} {bad}", file=sys.stderr, flush=True)
                    s += args.jobs * 2
    finally:
        shutil.rmtree(work, ignore_errors=True)
    dt = time.monotonic() - t0
    print(f"fuzz_ptrs_model ({args.target}, offset={args.seed_offset}): {n} files ({n * args.funcs} funcs), {hits} hit(s) in {dt:.1f}s")
    return 1 if hits else 0

if __name__ == "__main__":
    sys.exit(main())
