#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Proof-elision & missing-check soundness fuzzer (default audit-ON vs --no-proof-elision).

Generates random pointer/slice/struct/null/short-circuit/alias/indirect-call CFG programs
and verifies that (1) proof elision never changes observable exit/output/trap behavior, and
(2) checked builds never crash with SIGSEGV (unprotected null/OOB dereference).
"""
import argparse, collections, concurrent.futures as cf, os, random, re, shutil, subprocess, sys, tempfile, time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))

HEAD='''import std.io
import std.mem
struct Nd { v: i64, p: *i64, nx: *Nd, s: []i64, k: i64 }
var g_nodes: [6]Nd
var g_cells: [16]i64
var g_i: i64 = 0
var g_j: i64 = 5
var g_p: *i64 = null
var g_n: *Nd = null
var g_s: []i64
var g_c: i64 = 0
type FI = fn(i64) -> i64
var g_f: FI = null
@inline(never) fn hide(x: i64) -> i64 { return x }
@inline(never) fn nd(i: i64) -> *Nd { if i < 0 || i >= 6 { return null }; return &g_nodes[i] }
@inline(never) fn cell(i: i64) -> *i64 { if i < 0 || i >= 16 { return null }; return &g_cells[i] }
fn cell2(i: i64) -> *i64 { if i < 0 || i >= 16 { return null }; return &g_cells[i] }
@inline(never) fn sub(a: i64, n: i64) -> []i64 { let lo = a & 7; return g_cells[lo..(lo + (n & 7))] }
fn inc(x: i64) -> i64 { return x + 1 }
fn dbl(x: i64) -> i64 { return (x * 2) % 23 }
fn gv(n: *Nd) -> i64 { if n == null { return 1 }; return n.v }
fn gp(p: *i64) -> i64 { if p == null { return 2 }; return p[0] }
fn gx(s: []i64, i: i64) -> i64 { if i < 0 || i >= s.len { return 3 }; return s[i] }
@inline(never) fn seti(p: *i64, x: i64) { if p != null { p[0] = x } }
@inline(never) fn setn(n: *Nd, m: *Nd) { if n != null { n.nx = m } }
@inline(never) fn setp(n: *Nd, p: *i64) { if n != null { n.p = p } }
@inline(never) fn poke() { g_c += 1; if (g_c % 3) == 0 { g_n = null; g_i = 40 } }
@inline(never) fn wreck(i: i64) { let n = nd(i); if n != null { n.p = null; n.nx = null; n.s = g_cells[0..0]; n.v = 99 } }
'''
def ln(x): return '8' if re.match(r'a\d+$',x) else x+'.len'
class G:
    def __init__(s, r): s.r=r; s.uid=0; s.funcs=[]; s.out=[]; s.depth=0
    def nm(s,p): s.uid+=1; return p+str(s.uid)
    def ch(s,*a): return s.r.choice(a)
    # env: list of dict name-> (type, mutable)
    def vars(s, t, mut=False): return [n for sc in s.env for n,(ty,m) in sc.items() if ty==t and (m or not mut)]
    def add(s,n,t,m): s.env[-1][n]=(t,m)
    def rnd(s,p): return s.r.random()<p
    # int expr
    def I(s,d=0):
        r=s.r; c=[]
        vs=s.vars('I')
        if vs: c+=[lambda:r.choice(vs)]*6
        c+=[lambda:str(r.choice([0,1,2,3,4,5,7,8,9,15,16,-1]))]*2
        c+=[lambda:'g_i',lambda:'g_j']
        ss=s.slices()
        if ss: c+=[lambda:ln(r.choice(ss))]*2
        if d<2:
            c+=[lambda:'(%s + %d)'%(s.I(d+1),r.choice([1,2,3,5]))]*2
            c+=[lambda:'(%s - %d)'%(s.I(d+1),r.choice([1,2,3]))]*2
            c+=[lambda:'(%s & %d)'%(s.I(d+1),r.choice([1,3,7,15]))]
            c+=[lambda:'(%s %% %d)'%(s.I(d+1),r.choice([3,5,8,16]))]
            c+=[lambda:'(%s - %s)'%(s.I(d+1),s.I(d+1))]
            c+=[lambda:'hide(%s)'%s.I(d+1)]
            c+=[lambda:s.read()]*3
            fn=s.vars('F')
            if fn: c+=[lambda:'%s(%s)'%(r.choice(fn),s.I(d+1))]
            c+=[lambda:s.callI(d)]*2
            c+=[lambda:'(%s) as i64'%s.B(1) if False else '((%s) as i64)'%s.B(1)]
        return r.choice(c)()
    def slices(s):
        o=s.vars('S')+['g_s']+[n for n in s.vars('A')]
        o=[x for x in o]
        ns=s.nodes_chk()
        return o+[x+'.s' for x in ns]
    def nodes_chk(s): return s.nn[-1:] and [x for sc in s.nn for x in sc] or []
    def node(s):
        r=s.r; c=s.vars('N')+s.vars('NA')+s.vars('L')
        c+=['g_n']
        x=r.choice(c)
        while s.rnd(0.25): x+='.nx'
        return x
    def read(s):
        r=s.r; k=r.random()
        if k<0.45:
            ss=s.vars('S')+s.vars('A')+['g_s']
            if s.rnd(0.06): return s.node()+'.s[%s]'%s.idx()
            if s.rnd(0.6): return 'gx(%s, %s)'%(r.choice(s.vars('S')+['g_s']),s.idx())
            return '%s[%s]'%(r.choice(ss),s.idx())
        if k<0.6:
            ps=s.vars('P')+s.vars('PA')+['g_p']
            if s.rnd(0.7): return 'gp(%s)'%r.choice(ps)
            return r.choice(ps)+'[0]'
        if k<0.9:
            if s.vars('L') and s.rnd(0.5): return r.choice(s.vars('L'))+'.'+r.choice(['v','k'])
            if s.rnd(0.7): return 'gv(%s)'%r.choice(s.vars('N')+s.vars('NA')+['g_n'])
            return s.node()+'.'+r.choice(['v','k'])
        if s.rnd(0.5): return 'gp(cell(%s))'%s.I(1)
        return s.node()+'.p[0]'
    def idx(s):
        vs=s.vars('I')
        if vs and s.rnd(0.8): return s.r.choice(vs)
        return s.I(1)
    def callI(s,d):
        fs=[f for f in s.funcs if f[2]=='I']
        if not fs: return 'inc(%s)'%s.I(d+1)
        return s.call(s.r.choice(fs))
    def call(s,f):
        a=[]
        for t in f[1]: a.append(s.arg(t))
        return '%s(%s)'%(f[0],', '.join(a))
    def arg(s,t):
        r=s.r
        if t=='I': return s.I(1)
        if t=='B': return s.B(1)
        if t=='N': return s.Ns()
        if t=='P': return s.Ps()
        if t=='NA':
            c=s.vars('N')+s.vars('NA')+['&'+x for x in s.vars('L')]*2+['g_n']
            return r.choice(c)
        if t=='PA':
            c=s.vars('P')+s.vars('PA')+['&'+x for x in s.vars('I',True)]+['g_p','cell(%s)'%s.I(1)]
            c+=['&%s.v'%x for x in s.vars('L')]
            return r.choice(c)
        if t=='S': return s.Sl()
        if t=='F': return r.choice(['inc','dbl']+s.vars('F'))
    def Ns(s):
        r=s.r; c=s.vars('N')*2+['nd(%s)'%s.I(1),'null','g_n','&g_nodes[%d]'%r.randrange(6)]
        x=r.choice(c)
        if x not in('null',) and not x.startswith('&') and not x.startswith('nd(') and s.rnd(0.2): x+='.nx'
        return x
    def Ps(s):
        r=s.r; c=s.vars('P')*2+['cell(%s)'%s.I(1),'cell2(%s)'%s.I(1),'null','g_p','&g_cells[%d]'%r.randrange(16)]
        ns=s.vars('N')
        if ns: c+=[r.choice(ns)+'.p','&%s.v'%r.choice(ns)]
        return r.choice(c)
    def Sl(s):
        r=s.r; vs=s.vars('S')+['g_s']; as_=s.vars('A')
        c=[lambda:r.choice(vs)]*3+[lambda:'sub(%s, %s)'%(s.I(1),s.I(1))]*2+[lambda:'g_cells[..]']
        c+=[lambda:'%s[%s..%s]'%(r.choice(vs),r.choice(['0','1','(%s & 3)'%s.I(1)]),r.choice(['3','%s.len'%vs[0] if False else '4','(4 + (%s & 3))'%s.I(1)]))]
        ns=s.vars('N')
        if ns: c+=[lambda:r.choice(ns)+'.s']
        return r.choice(c)()
    def B(s,d=0):
        r=s.r; k=r.random()
        if d<3 and k<0.16: return '(%s && %s)'%(s.B(d+1),s.B(d+1))
        if d<3 and k<0.32: return '(%s || %s)'%(s.B(d+1),s.B(d+1))
        if d<3 and k<0.40: return '!(%s)'%s.B(d+1)
        bs=s.vars('B')
        if bs and k<0.48: return r.choice(bs)
        if k<0.66:
            c=s.vars('N')+s.vars('P')+s.vars('NA')+s.vars('PA')+['g_n','g_p']+[x+'.nx' for x in s.vars('L')]+[x+'.p' for x in s.vars('L')]
            x=r.choice(c)
            if x in s.vars('N')+['g_n'] and s.rnd(0.2): x=x+r.choice(['.nx','.p'])
            return '%s %s null'%(x,r.choice(['==','!=','!=']))
        if k<0.9:
            ss=s.vars('S')+s.vars('A')+['g_s']; vs=s.vars('I')+['g_i']
            return '%s %s %s'%(r.choice(vs),r.choice(['<','<','<','>=','<=','>','==','!=']),r.choice([ln(r.choice(ss)),ln(r.choice(ss)),s.I(2),'0','0']))
        return '%s %s %s'%(s.I(1),r.choice(['<','>=','==','!=']),s.I(1))
    def guard(s):
        # a guard that makes some access safe
        r=s.r; k=r.random()
        ss=s.vars('S')+s.vars('A')+['g_s']; vs=s.vars('I')+['g_i']
        if k<0.6:
            i=r.choice(vs); x=r.choice(ss); g='%s >= 0 && %s < %s'%(i,i,ln(x)); return g,'%s[%s]'%(x,i)
        c=s.vars('N')+s.vars('NA')+['g_n']; n=r.choice(c)
        if k<0.8: return '%s != null'%n, n+'.v'
        return '%s != null && %s.p != null'%(n,n), n+'.p[0]'
    def lval(s):
        r=s.r; k=r.random()
        iv=s.vars('I',True)
        if iv and k<0.45: return r.choice(iv)
        if k<0.55: return r.choice(['g_i','g_j'])
        if k<0.62: return '%s[%s]'%(r.choice(s.vars('S')+s.vars('A')+['g_s']),s.idx())
        if k<0.66: return s.node()+'.'+r.choice(['v','k'])
        if k<0.70: return r.choice(s.vars('P')+s.vars('PA')+['g_p'])+'[0]'
        if s.vars('L'): return r.choice(s.vars('L'))+'.'+r.choice(['v','k'])
        return r.choice(iv+['g_c'])
    def E(s,ind,t): s.out.append('    '*ind+t)
    def block(s,ind,n,inloop):
        s.env.append({});
        for _ in range(n): s.stmt(ind,inloop)
        s.env.pop()
    def stmt(s,ind,inloop):
        r=s.r; k=r.random(); s.budget-=1
        if s.budget<0: k=0.2
        if k<0.14:
            t=r.choice(['I','I','I','N','P','S','S','B','A','F','L','L','PA','PA','NA','NA']); m=s.rnd(0.6); v=s.nm({'I':'i','N':'n','P':'p','S':'s','B':'b','A':'a','F':'f','L':'l','PA':'pa','NA':'na'}[t]); kw='var' if m else 'let'
            if t=='I': s.E(ind,'%s %s = %s'%(kw,v,s.I()))
            elif t=='B': s.E(ind,'%s %s = %s'%(kw,v,s.B()))
            elif t=='N': s.E(ind,'%s %s: *Nd = %s'%(kw,v,s.Ns()))
            elif t=='P': s.E(ind,'%s %s: *i64 = %s'%(kw,v,s.Ps()))
            elif t=='S': s.E(ind,'%s %s = %s'%(kw,v,s.Sl()))
            elif t in('PA','NA'): s.E(ind,'%s %s: %s = %s'%(kw,v,'*i64' if t=='PA' else '*Nd',s.arg(t)))
            elif t=='A': s.E(ind,'var %s: [8]i64'%v); s.E(ind,'for q in 0..8 { %s[q] = q }'%v); m=True
            elif t=='F': s.E(ind,'%s %s: FI = %s'%(kw,v,r.choice(['inc','dbl','g_f','null'] if m else ['inc','dbl','g_f'])))
            elif t=='L': s.E(ind,'var %s = Nd { v: %s, p: %s, nx: %s, s: %s, k: %s }'%(v,s.I(1),s.Ps(),s.Ns(),s.Sl(),s.I(1))); m=True
            s.add(v,t,m); return
        if k<0.34:
            s.E(ind,'%s %s %s'%(s.lval(),r.choice(['=','=','=','+=','-=']),s.I())); return
        if k<0.42:
            c=[]
            for v in s.vars('N',True): c+=['%s = %s'%(v,s.Ns())]*2
            for v in s.vars('N',True): c+=['if %s != null { %s = %s.nx }'%(v,v,v)]
            for v in s.vars('P',True): c+=['%s = %s'%(v,s.Ps())]*2
            for v in s.vars('S',True): c+=['%s = %s'%(v,s.Sl())]*2
            for v in s.vars('PA',True): c+=['%s = %s'%(v,s.arg('PA'))]+['%s = null'%v]
            for v in s.vars('NA',True): c+=['%s = %s'%(v,s.arg('NA'))]+['%s = null'%v]
            for v in s.vars('B',True): c+=['%s = %s'%(v,s.B())]
            for v in s.vars('F',True): c+=['%s = %s'%(v,r.choice(['inc','dbl','null','g_f']))]
            for v in s.vars('L'): c+=['%s.p = %s'%(v,s.Ps()),'%s.nx = %s'%(v,s.Ns()),'%s.s = %s'%(v,s.Sl()),'%s = Nd { v: 1, p: %s, nx: %s, s: %s, k: 2 }'%(v,s.Ps(),s.Ns(),s.Sl())]
            for v in s.vars('N'): c+=['if %s != null { %s.p = %s }'%(v,v,s.Ps()),'if %s != null { %s.nx = %s }'%(v,v,s.Ns()),'if %s != null { %s.s = %s }'%(v,v,s.Sl())]
            c+=['g_n = '+s.Ns(),'g_p = '+s.Ps(),'g_s = '+s.Sl()]
            if s.vars('N') and s.vars('L'): n=r.choice(s.vars('N')); c+=['if %s != null { %s = *%s }'%(n,r.choice(s.vars('L')),n),'if %s != null { *%s = %s }'%(n,n,r.choice(s.vars('L')))]
            s.E(ind,r.choice(c)); return
        if k<0.52:
            fs=[lambda:'seti(%s, %s)'%(s.arg('PA'),s.I(1)),lambda:'setn(%s, %s)'%(s.arg('NA'),s.Ns()),lambda:'setp(%s, %s)'%(s.arg('NA'),s.Ps()),lambda:'poke()',lambda:'wreck(%s)'%s.I(1)]
            for f in s.funcs: fs+=[lambda f=f: ('g_c += ' if f[2]=='I' else '')+s.call(f)]*2
            s.E(ind,r.choice(fs)()); return
        if k<0.585:
            s.mutguard(ind,inloop); return
        if k<0.61:
            g,a=s.guard(); s.E(ind,'if %s {'%g)
            if s.rnd(0.5): s.block(ind+1,1,inloop)
            s.E(ind+1,'g_c += %s'%a); s.E(ind,'}'); return
        if k<0.66:
            # early exit guard
            g,a=s.guard(); s.E(ind,'if !(%s) { %s }'%(g, s.bail(inloop)))
            if s.rnd(0.4): s.stmt(ind,inloop)
            s.E(ind,'g_c += %s'%a); return
        if k<0.72:
            s.E(ind,'if %s { %s }'%(s.B(),s.bail(inloop))); return
        if k<0.84 and ind<5:
            s.E(ind,'if %s {'%s.B()); s.block(ind+1,r.randint(1,3),inloop)
            if s.rnd(0.45): s.E(ind,'} else {'); s.block(ind+1,r.randint(1,2),inloop)
            s.E(ind,'}'); return
        if k<0.94 and ind<4 and s.loops<3:
            s.loops+=1
            kk=r.random(); v=s.nm('i')
            if kk<0.5:
                ss=s.vars('S')+s.vars('A')+['g_s']; x=r.choice(ss)
                hi=r.choice([ln(x),ln(x),'(%s - %d)'%(ln(x),r.choice([1,2])),'(%s & 15)'%s.I(1),str(r.choice([3,8,9]))])
                s.E(ind,'for %s in %s..%s {'%(v,r.choice(['0','0','1','2']),hi)); s.env.append({v:('I',False)})
                if s.rnd(0.6): s.E(ind+1,'g_c += %s[%s]'%(x,r.choice([v,v,v,v,'(%s + 1)'%v,'(%s - 1)'%v])))
                s.block(ind+1,r.randint(1,3),True); s.env.pop(); s.E(ind,'}')
            elif kk<0.85:
                ss=s.vars('S')+s.vars('A')+['g_s']; x=r.choice(ss); st=r.choice([1,1,1,2,3])
                hi=r.choice([ln(x),ln(x),'(%s & 15)'%s.I(1),str(r.choice([3,8,9]))])
                s.E(ind,'var %s = %s'%(v,r.choice(['0','0','1','(%s & 7)'%s.I(1)])))
                s.add(v,'I',False)
                s.E(ind,'while %s < %s {'%(v,hi))
                if s.rnd(0.5): s.E(ind+1,'g_c += %s[%s]'%(x,v))
                s.block(ind+1,r.randint(1,3),'w'); s.E(ind+1,'%s += %d'%(v,st)); s.E(ind,'}')
            else:
                s.E(ind,'var %s = %s'%(v,r.choice(['%s.len - 1'%r.choice(s.vars('S')+['g_s']),'(%s & 7)'%s.I(1),'7'])))
                s.add(v,'I',False)
                s.E(ind,'while %s >= 0 {'%v)
                x=r.choice(s.vars('S')+s.vars('A')+['g_s'])
                if s.rnd(0.7): s.E(ind+1,'g_c += %s[%s]'%(x,v))
                s.block(ind+1,r.randint(1,3),'w'); s.E(ind+1,'%s -= %d'%(v,r.choice([1,1,2]))); s.E(ind,'}')
            s.loops-=1; return
        s.E(ind,'g_c += %s'%s.read())
    def change(s,ind,g):
        # something that may invalidate the guard
        r=s.r; names=[n for sc in s.env for n,(t,m) in sc.items() if re.search(r'\b'+n+r'\b',g)]
        c=[]
        for n in names:
            t,m=[sc[n] for sc in s.env if n in sc][0]
            if t=='I' and m: c+=['%s = %s'%(n,s.I()),'%s += %d'%(n,r.choice([1,2,9])),'seti(&%s, %s)'%(n,s.I(1))]*2
            if t=='N' and m: c+=['%s = %s'%(n,s.Ns()),'%s = null'%n]
            if t in('NA','PA') and m: c+=['%s = null'%n,'%s = %s'%(n,s.arg(t))]
            if t=='P' and m: c+=['%s = %s'%(n,s.Ps())]
            if t=='S' and m: c+=['%s = %s'%(n,s.Sl())]*2
            if t in('N','NA','L'): c+=['wreck(%s)'%s.I(1),'setp(%s, %s)'%(('&' if t=='L' else '')+n,s.Ps()),'setn(%s, %s)'%(('&' if t=='L' else '')+n,s.Ns())]
            if t=='L': c+=['%s.p = %s'%(n,s.Ps()),'%s.nx = %s'%(n,s.Ns()),'%s.s = %s'%(n,s.Sl())]
        if 'g_' in g: c+=['poke()','g_n = '+s.Ns(),'g_s = '+s.Sl(),'g_i = '+s.I(),'g_p = '+s.Ps()]
        for v in s.vars('PA'): c+=['if %s != null { %s[0] = %s }'%(v,v,s.I(1))]
        for v in s.vars('NA'): c+=['if %s != null { %s.p = %s }'%(v,v,s.Ps()),'if %s != null { %s.s = %s }'%(v,v,s.Sl())]
        for f in s.funcs[:3]: c+=[('g_c += ' if f[2]=='I' else '')+s.call(f)]
        if c: s.E(ind,r.choice(c))
    def mutguard(s,ind,inloop):
        r=s.r; g,a=s.guard(); k=r.random(); acc='g_c += %s'%a
        if s.rnd(0.25): acc='%s = %s'%(a,s.I(1))
        if k<0.12: s.E(ind,'if !(%s) && %s { %s }'%(g,s.B(1),s.bail(inloop))); s.E(ind,acc)
        elif k<0.22: s.E(ind,'if (%s) || %s { %s }'%(g,s.B(1),acc))
        elif k<0.32: s.E(ind,'if !((%s) || %s) { %s }'%(g,s.B(1),s.bail(inloop))); s.E(ind,acc)
        elif k<0.42: s.E(ind,'if %s {'%s.B(1)); s.E(ind+1,'if !(%s) { %s }'%(g,s.bail(inloop))); s.E(ind,'}'); s.E(ind,acc)
        elif k<0.52:
            v=s.nm('b'); s.E(ind,'let %s = %s'%(v,g if s.rnd(0.5) else '(%s) || %s'%(g,s.B(1)))); s.add(v,'B',False)
            if s.rnd(0.6): s.change(ind,g)
            s.E(ind,'if %s { %s }'%(v,acc))
        elif k<0.62:
            s.E(ind,'if %s {'%g); s.E(ind+1,'if %s {'%s.B(1)); s.change(ind+2,g); s.E(ind+1,'}'); s.E(ind+1,acc); s.E(ind,'}')
        elif k<0.70:
            s.E(ind,'if !(%s) { %s }'%(g,s.bail(inloop))); q=s.nm('z'); s.E(ind,'for %s in 0..%d {'%(q,r.choice([2,3]))); s.E(ind+1,acc); s.change(ind+1,g); s.E(ind,'}')
        else:
            s.E(ind,'if %s {'%g)
            for _ in range(r.choice([1,1,2])): s.change(ind+1,g)
            s.E(ind+1,acc); s.E(ind,'}')
    def bail(s,inloop):
        r=s.r
        if inloop and s.rnd(0.5): return 'break' if inloop=='w' or s.rnd(0.5) else 'continue'
        return 'return %s'%s.I(1) if s.ret=='I' else 'return'
    def func(s,name,params,ret):
        s.env=[{}]; s.nn=[]; s.loops=0; s.ret=ret; s.budget=s.r.randint(6,22)
        ps=[]
        ty={'I':'i64','B':'bool','N':'*Nd','P':'*i64','NA':'*Nd','PA':'*i64','S':'[]i64','F':'FI'}
        for i,t in enumerate(params):
            v='r%d'%i; ps.append('%s: %s'%(v,ty[t])); s.env[0][v]=(t,False)
        an='@inline(never) ' if s.rnd(0.6) else ''
        s.E(0,'%sfn %s(%s)%s {'%(an,name,', '.join(ps),' -> i64' if ret=='I' else ''))
        s.env.append({}); n=s.r.randint(3,8)
        for _ in range(n): s.stmt(1,None)
        if ret=='I': s.E(1,'return %s'%s.I())
        s.env.pop(); s.E(0,'}')
        s.funcs.append((name,params,ret))
def gen(seed):
    r=random.Random(seed); g=G(r)
    nf=r.randint(1,4)
    for i in range(nf):
        ps=[r.choice(['I','I','I','B','N','NA','NA','P','PA','PA','S','S','F']) for _ in range(r.randint(1,4))]
        g.func('f%d'%i,ps,r.choice(['I','I','V']))
    g.func('run',['I','I','N','P','S','B'],'I')
    main='''fn main(argc: i64, argv: **u8) -> i64 {
    var x: i64 = 0
    if argc > 1 { let a = argv[1]; var k: i64 = 0; while a[k] != 0 { x = x * 10 + (a[k] as i64) - 48; k += 1 } }
    for q in 0..16 { g_cells[q] = (q * 5) % 17 }
    for q in 0..6 {
        g_nodes[q].v = q; g_nodes[q].k = 7 - q
        if ((x >> q) & 1) != 0 { g_nodes[q].p = &g_cells[q] } else { g_nodes[q].p = null }
        if q < 5 && ((x >> (q + 3)) & 1) != 0 { g_nodes[q].nx = &g_nodes[q + 1] } else { g_nodes[q].nx = null }
        g_nodes[q].s = g_cells[q..(q + ((x >> 2) & 7))]
    }
    g_i = x & 7; g_j = (x >> 3) & 15
    g_s = g_cells[0..(((x >> 1) & 7) + 1)]
    if (x & 2) != 0 { g_n = &g_nodes[x & 3] }
    if (x & 4) != 0 { g_p = &g_cells[3] }
    if (x & 1) != 0 { g_f = inc }
    let r = run(x & 15, ((x >> 4) & 15) - 2, nd((x & 7) - 1), cell(((x >> 3) & 15) - 1), sub(x, x >> 3), (x & 8) != 0)
    io_print_i64(r); io_println("")
    io_print_i64(g_c); io_println("")
    return 0
}
'''
    return HEAD+'\n'.join(g.out)+'\n'+main

ARGS = ["0", "3", "7", "14", "21", "37", "62", "95", "127", "170", "213", "255", "330", "511"]

def _build(ficshc, src, out, flags):
    try:
        p = subprocess.run([ficshc, "-I", ROOT, "--gpu=off", *flags, src, "-o", out],
                           capture_output=True, timeout=30, text=True)
    except subprocess.TimeoutExpired:
        return "TIMEOUT"
    if p.returncode != 0:
        t = p.stdout + p.stderr
        if "mem-audit error" in t or "static memory audit failed" in t:
            return "STATIC"
        return "FAIL " + t[:400]
    return None

def _run(b, a):
    try:
        p = subprocess.run([b, a], capture_output=True, timeout=2.0)
    except subprocess.TimeoutExpired:
        return ("T", b"", "")
    e = p.stderr.decode(errors="replace")
    m = re.search(r"line (\d+)\]: ([^\n]*)", e)
    return (p.returncode, p.stdout, (m.group(1), m.group(2)[:40]) if m else e[:60])

def one(job):
    seed, ficshc, work, tiers, opts, keep_dir = job
    src = os.path.join(work, f"pf_{seed}.fsc")
    with open(src, "w", encoding="utf-8") as f:
        f.write(gen(seed))
    bad = []
    segvs = []
    stat = False
    try:
        for t in tiers:
            for o in opts:
                b1 = f"{src[:-4]}.{t}{o}.on"
                b2 = f"{src[:-4]}.{t}{o}.ref"
                fl = [f"-O{o}", f"--memory={t}"]
                e = _build(ficshc, src, b1, fl)
                if e:
                    if e.startswith("FAIL") or e == "TIMEOUT":
                        bad.append((t, o, "BUILD", e))
                    else:
                        stat = True
                    continue
                e = _build(ficshc, src, b2, fl + ["--no-proof-elision"])
                if e:
                    bad.append((t, o, "BUILDREF", e))
                    continue
                for a in ARGS:
                    x = _run(b1, a)
                    y = _run(b2, a)
                    if x != y and "T" not in (x[0], y[0]):
                        bad.append((t, o, f"arg {a}", f"ON={x[0]} {x[1][:30]!r} {x[2]} | REF={y[0]} {y[1][:30]!r} {y[2]}"))
                        break
                    if y[0] == -11 or x[0] == -11:
                        segvs.append((t, o, f"arg {a}", f"SIGSEGV in checked mode (ON={x[0]}, REF={y[0]})"))
                        break
                for q in (b1, b2):
                    if os.path.exists(q):
                        os.remove(q)
    finally:
        if (bad or segvs) and keep_dir:
            os.makedirs(keep_dir, exist_ok=True)
            shutil.copyfile(src, os.path.join(keep_dir, f"pf_{seed}.fsc"))
        if os.path.exists(src):
            os.remove(src)
    return seed, bad, segvs, stat

def main() -> int:
    ap = argparse.ArgumentParser(description="Random CFG proof-elision & missing-check soundness fuzzer")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--seed-offset", type=int, default=0)
    ap.add_argument("--seeds", type=int, default=250)
    ap.add_argument("--tiers", default="fast")
    ap.add_argument("--opts", default="2")
    ap.add_argument("--jobs", type=int, default=min(4, max(1, os.cpu_count() or 2)))
    ap.add_argument("--keep-dir", default="")
    args = ap.parse_args()

    tiers = [t.strip() for t in args.tiers.split(",") if t.strip()]
    opts = [o.strip() for o in args.opts.split(",") if o.strip()]
    work = tempfile.mkdtemp(prefix="ficsh_pfuzz_")
    t0 = time.monotonic()
    nb = ns = nsegv = 0
    try:
        jobs = [(1 + args.seed_offset + i, args.ficshc, work, tiers, opts, args.keep_dir) for i in range(args.seeds)]
        with cf.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
            for seed, bad, segvs, stat in ex.map(one, jobs):
                if stat:
                    ns += 1
                for b in bad:
                    nb += 1
                    if nb <= 10:
                        print(f"FAIL [fuzz_proof_oracle] seed={seed} {b[0]} -O{b[1]} {b[2]}: {b[3][:240]}", file=sys.stderr, flush=True)
                for sg in segvs:
                    nsegv += 1
                    if nsegv <= 10:
                        print(f"FAIL [fuzz_proof_oracle] seed={seed} {sg[0]} -O{sg[1]} {sg[2]}: {sg[3]}", file=sys.stderr, flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    dt = time.monotonic() - t0
    print(f"fuzz_proof_oracle (offset={args.seed_offset}): {args.seeds} progs ({ns} static), {nb} proof/build fail(s), {nsegv} checked-SEGV(s) in {dt:.1f}s")
    return 1 if (nb or nsegv) else 0

if __name__ == "__main__":
    sys.exit(main())
