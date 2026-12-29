#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Bytecode VM runtime memory-check fuzzer (-O0 oracle vs -O2/-O3 + byte-exact init/bounds model).

Compiles vm_st.fsc (or vm.fsc under --mt) across requested tiers and optimization levels,
then executes randomized memory-operation scripts (heap/stack/global/struct-copy/range-loop)
checking:
  1. Zero false traps on clean scripts (--bad=0),
  2. Zero missed traps on byte-exact model violations (--bad>0), and
  3. Exact equivalence between -O0 and -O2/-O3 builds.
"""
import argparse, collections, concurrent.futures as cf, os, random, re, shutil, subprocess, sys, tempfile, time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))

C=lambda v: chr(48+(v&63))
G=lambda v: C(v>>6)+C(v)
class Obj:
    def __init__(s,n,kind='heap',init=0): s.n=n; s.alive=True; s.kind=kind; s.init=bytearray([init])*n; s.junk=bytearray(n)  # junk: written, but with a value that differs per run
    def pref(s):
        i=s.init.find(0); return s.n if i<0 else i
FAM={ # operation weights per family
 'all':   {0:4,1:3,2:3,3:8,4:8,5:6,6:8,7:4,8:4,9:4,10:4,11:4,12:3,13:3,14:3,15:3,16:3,17:3,18:3,19:3,20:3,21:3,22:2,23:3,24:3,25:1,26:1,27:.3,28:.3,30:2,31:2,32:2,33:3,34:3,35:3,36:3,37:2,38:2,39:2,40:2,41:2,42:1,43:2,44:2,45:2,46:2,47:2},
 'build': {0:4,1:2,2:4,3:4,4:3,5:2,6:5,7:12,8:14,21:5,11:2,32:2},
 'init':  {0:6,1:4,2:3,3:14,4:6,5:4,6:10,9:6,10:6,11:6,12:4,13:4,30:4,31:4},
 'range': {0:3,1:2,2:2,3:10,4:16,21:6,25:2,26:2,27:3,6:2,32:3},
 'holes': {100:12,0:2,1:1,3:2,6:2},
 'struct':{0:4,1:2,2:2,3:2,35:12,36:12,37:6,38:8,39:7,40:6,41:8,42:4,43:7,44:6,45:4,46:5,47:5},
 'loops': {0:3,1:2,2:2,3:6,5:4,6:4,14:6,15:6,16:6,17:6,18:8,19:8,20:8,23:4,24:4,33:8,34:10},
}
def gen(rng,bad,n_ops,clean=False,fam_name=''):
    fam=FAM[fam_name or rng.choice(list(FAM))]; ops=list(fam); wt=[fam[o] for o in ops]
    sl=[None]*16
    sl[12]=Obj(300,'stack',1); sl[13]=Obj(96,'stack',1); sl[14]=Obj(512,'glob',1); sl[15]=Obj(55,'lit',1)
    out=[]; touched=[]; seen=0; must={}   # must: index of an operation -> tiers in which it has to trap
    big=rng.random()<.25
    def size():
        r=rng.random()
        if r<.35: return rng.randint(1,64)
        if r<.6: return rng.choice([8,16,24,32,33,40,47,48,63,64,65,72,80,96,127,128,129,160,192,256])
        if r<.9 or not big: return rng.choice([rng.randint(65,600),1000,1024,2000,2048,4000,4095])
        return rng.choice([4096,8192,10000,16384,30000,65536,100000,200000])
    def emit(op,x=0,b=0,y=0,z=0,A=0,show=0,xo=None):
        if xo is not None: b=xo>>12; x=xo&4095
        if not (0<=x<4096 and 0<=y<4096 and 0<=z<4096 and 0<=b<64): return False
        o=sl[A]; two=op in(4,8,18,19,20,32,33); q=sl[b&15] if two else None
        if o and op in(6,31,11,12,13):
            at=x+(b<<12); ln={6:y,31:y*64+z,11:8,12:4,13:2}[op]
            if any(o.junk[at:at+ln]): show=0
        elif op not in ES and op not in(0,1,2,3,5,22,29,30) and ((o and any(o.junk)) or (q and any(q.junk))):
            show=0
            if op in(18,19): o.junk[:]=b'\1'*o.n; q.junk[:]=b'\1'*q.n
            elif op in(34,23): o.junk[:]=b'\1'*o.n
            elif op in(4,8,32) and any(q.junk): o.junk[:]=b'\1'*o.n
        elif o and op in(3,5): at=x+(b<<12); e=min(o.n,at+y); o.junk[at:e]=bytes(max(0,e-at))
        out.append(C(op)+C(A)+C(b)+G(x)+G(y)+G(z)+C(show)); return True
    def pick(w=False,small=False,alive=True):
        c=[i for i,o in enumerate(sl) if o and (o.alive or not alive) and not (w and o.kind in('lit',)) and not (small and o.n>4000)]
        return rng.choice(c) if c else None
    def rang(o,write,isbad,wmax=4095):
        "offset, length inside o (or just outside)"
        n=o.n; p=o.pref()
        if write: off=rng.choice([0,0,p,max(0,p-1),max(0,p-rng.randint(1,16)),rng.randint(0,n-1),p//2,max(0,n-rng.randint(1,20))])
        else:
            off=rng.choice([0,0,rng.randint(0,max(0,p-1)),max(0,p-rng.randint(1,20))])
        off=min(off,n-1)
        end=rng.choice([n,n,min(n,off+rng.randint(1,40)),min(n,off+8),min(n,p),min(n,off+rng.randint(1,n)),n-1])
        if not write and p>off: end=min(end,p) if rng.random()<.97 else end
        ln=max(0,end-off)
        if isbad:
            r=rng.random()
            if r<.6: ln=n-off+rng.choice([1,1,2,3,7,8,16,100])
            elif r<.8: off=n+rng.choice([0,1,8,64]); ln=rng.choice([1,8])
            else: ln=max(1,ln)
        return off,min(ln,wmax)
    def drop(s): # free the object of a slot that is about to be overwritten, unless another slot holds it
        o=sl[s]
        if o and o.alive and o.kind=='heap' and sum(q is o for q in sl)==1: emit(1,A=s); o.alive=False
    for s in rng.sample(range(12),rng.randint(2,8)):
        n=size()
        if emit(0,xo=n,A=s): sl[s]=Obj(n)
        if rng.random()<.6:
            k=rng.choice([n,n,max(1,n//2),1])
            if k<4096 and emit(3,xo=0,y=k,z=rng.randint(1,127),A=s): sl[s].init[0:k]=b'\1'*k
    for _ in range(n_ops):
        if len(out)>seen and out:
            c=out[-1]; w=ord(c[0])-48
            if w in(3,4,5,7,8,9,10,17,18,19,23,25,26,30,32,35,36,37,41,42,44,45): touched+=[sl[ord(c[1])-48]]+([sl[ord(c[2])-48]] if w in(18,19) else [])
        seen=len(out)
        op=rng.choices(ops,wt)[0]; isb=rng.random()<bad
        dang = isb and rng.random()<.35
        if op==100: # fill an object piecewise, maybe leaving a small hole, then read across the seams
            s=rng.randrange(12); n=size()
            if n<4: continue
            drop(s)
            if not emit(0,xo=n,A=s): continue
            o=sl[s]=Obj(n); at=0; pieces=[]
            while at<n:
                ln=rng.choice([1,2,7,8,16,33,64,n//2,n-at,n-at]); ln=max(1,min(ln,n-at,4095)); back=rng.choice([0,0,0,1,3]) if at else 0
                pieces.append((max(0,at-back),ln+min(back,at))); at+=ln
                if len(pieces)>12: pieces.append((at,min(4095,n-at))) if n-at>0 else None; break
            if rng.random()<.3: rng.shuffle(pieces)
            if rng.random()<.5: # one hole of 1..2 bytes at a seam
                j=rng.randrange(len(pieces)); a0,l0=pieces[j]; h=rng.choice([1,1,2])
                if l0>h: pieces[j]=(a0+h,l0-h) if rng.random()<.5 else (a0,l0-h)
            for a0,l0 in pieces:
                w=rng.choice([3,3,5])
                if l0>0 and emit(w,xo=a0,y=l0,z=rng.randint(1,127),A=s): o.init[a0:a0+l0]=b'\1'*l0
                if rng.random()<.1:
                    r0=rng.randint(0,max(0,a0-8)); r1=min(n,r0+8)
                    if 0 not in o.init[r0:r1]: emit(6,xo=r0,y=r1-r0,A=s,show=1)
            z=o.pref()
            for r0,l0 in rng.sample([(0,n),(max(0,z-1),2),(z,1),(max(0,n-1),1),(max(0,z-8),8)],3):
                l0=min(l0,n-r0,4095)
                if l0<=0: continue
                good=0 not in o.init[r0:r0+l0]
                if not good and (clean or rng.random()<.6): continue
                emit(6,xo=r0,y=l0,A=s,show=int(good))
        elif op==0:
            s=rng.randrange(12); n=size(); drop(s)
            if emit(0,xo=n,A=s): sl[s]=Obj(n)
        elif op==1:
            s=pick(alive=not dang)
            if s is None or (sl[s].kind!='heap' and not isb): continue
            if emit(1,A=s): sl[s].alive=False
        elif op==2:
            s=pick(alive=not dang)
            if s is None or sl[s].kind!='heap': continue
            n=size(); o=sl[s]
            if emit(2,xo=n,A=s):
                q=Obj(n); m=min(n,o.n); q.init[:m]=o.init[:m]; q.junk[:m]=o.junk[:m]; o.alive=False; sl[s]=q
        elif op in(3,5,30):
            s=pick(True,alive=not dang)
            if s is None: continue
            o=sl[s]; off,ln=rang(o,True,isb,4095 if op!=30 else 260000)
            ok = emit(op,xo=off,y=ln,z=rng.randint(1,127),A=s) if op!=30 else emit(30,xo=off,y=ln>>6,z=(ln&63),A=s)
            if ok: e=min(o.n,off+ln); o.init[off:e]=b'\1'*max(0,e-off)
        elif op==32:
            d=pick(True); s=pick()
            if d is None or s is None or sl[d] is sl[s]: continue
            ln=min(sl[d].n,sl[s].n)+(rng.choice([1,8]) if isb else 0)
            if 0 in sl[s].init[:ln] and not isb: continue
            if emit(32,b=s,y=ln>>6,z=ln&63,A=d):
                m=min(ln,sl[d].n,sl[s].n); sl[d].init[:m]=sl[s].init[:m]
        elif op==4:
            d=pick(True,alive=not dang); s=pick()
            if d is None or s is None or (sl[d] is sl[s] and not isb): continue
            o=sl[d]; q=sl[s]; off,ln=rang(o,True,isb and rng.random()<.5); so,l2=rang(q,False,isb and rng.random()<.5)
            if not isb: ln=min(ln,l2)
            else: ln=rng.choice([ln,l2])
            if 0 in q.init[so:so+ln] and not isb: continue
            if emit(4,x=off,b=s,y=ln,z=so,A=d):
                e=min(ln,o.n-off,q.n-so)
                if e>0: o.init[off:off+e]=q.init[so:so+e]
        elif op in(6,31):
            s=pick(alive=not dang)
            if s is None: continue
            o=sl[s]; off,ln=rang(o,False,isb,4095 if op==6 else 260000)
            good=0 not in o.init[off:off+ln] and off+ln<=o.n
            if not good and not isb: continue
            emit(op,xo=off,y=ln if op==6 else ln>>6,z=0 if op==6 else ln&63,A=s,show=int(good))
        elif op in(7,8):
            s=pick(True,alive=not dang)
            if s is None: continue
            o=sl[s]; p=min(o.pref(),o.n-1); off=rng.choice([p,max(0,p-1),max(0,p-1),max(0,p-rng.randint(1,9)),0])
            room=o.n-off-1+(rng.choice([1,2,8]) if isb else 0)
            if room<=0: continue
            if op==7:
                k=rng.choice([room,rng.randint(1,room),min(room,5)])
                if emit(7,xo=off,y=min(k,4095),z=rng.randint(0,60),A=s): e=min(o.n,off+min(k,4095)+1); o.init[off:e]=b'\1'*(e-off)
            else:
                src=rng.choice([12,13,14,15]); k=rng.randint(1,min(20,room)); bl=max(1,room//k); bl=rng.choice([bl,rng.randint(1,bl)])
                if emit(8,x=off,b=src,y=min(bl,4095),z=k,A=s): e=min(o.n,off+min(bl,4095)*k+1); o.init[off:e]=b'\1'*(e-off)
        elif op in(9,10):
            w=8 if op==9 else 4; s=pick(True,alive=not dang)
            if s is None: continue
            o=sl[s]; top=o.n-w
            if top<0 and not isb: continue
            p=o.pref(); off=rng.choice([p,max(0,p-4),max(0,p-1),top,rng.randint(0,max(0,top)),0]);
            off=max(0,min(off,top)) if not isb else top+rng.choice([1,4,8,w])
            if emit(op,xo=max(0,off),y=rng.randint(0,4000),z=rng.randint(0,4000),A=s): e=min(o.n,off+w); o.init[max(0,off):e]=b'\1'*max(0,e-max(0,off))
        elif op in(11,12,13):
            w={11:8,12:4,13:2}[op]; s=pick(alive=not dang)
            if s is None: continue
            o=sl[s]; p=o.pref(); top=p-w
            if top<0 and not isb: continue
            off=rng.choice([top,rng.randint(0,max(0,top)),0]) if not isb else rng.choice([o.n-w+1,o.n,max(0,top+1)])
            off=max(0,off); good=off+w<=o.n and 0 not in o.init[off:off+w]
            emit(op,xo=off,A=s,show=int(good))
        elif op in(14,15,16,17):
            s=pick(op==17,alive=not dang)
            if s is None: continue
            o=sl[s]; st={14:1,15:4,16:24,17:4}[op]; wide={14:4,15:12,16:24,17:8}[op]
            lim=o.n if op==17 else o.pref()
            cnt=(lim-wide)//st+1          # legal start indices 0..cnt-1
            if cnt<=1: continue
            n=rng.choice([min(cnt,4000),min(cnt,rng.randint(1,64)),1]); last=rng.choice([cnt-1,n-1,rng.randint(0,min(cnt-1,4095))])
            if op==14: n=min(n,cnt)
            if isb: last=(o.n-wide)//st+1+rng.choice([0,0,1,2])
            if last>4095: continue
            idx=[(i*17)%n for i in range(n)]; idx[-1]=last
            if op==14 and any(i>=o.n for i in idx): continue
            if emit(op,x=n,y=rng.randint(0,4000),z=last,A=s,show=int(not isb and op!=17)):
                if op==17:
                    for i in idx:
                        e=min(o.n,i*4+8); o.init[i*4:e]=b'\1'*max(0,e-i*4)
        elif op in(18,19):
            s=pick(True,alive=not dang); d=pick(True)
            if s is None or d is None: continue
            o=sl[s]; q=sl[d]; r=rng.randint(0,4); m=min(o.pref() if r else o.n,q.n)//4
            if r==0: pass
            n=min(m,rng.choice([m,rng.randint(0,max(0,m)),0]),4000)
            if n==0 and op==19: continue
            if isb: n=min(4000,min(o.n,q.n)//4+1)
            kill=0
            if op==18 and isb and rng.random()<.6: kill=1+rng.randint(0,max(0,r))
            last=(n-1) if n else 0
            if op==19 and rng.random()<.5 and n: last=rng.randint(0,n-1)
            if op==19 and isb: last=min(o.n,q.n)//4
            good=not isb and (r==0 or 0 not in o.init[:n*4])
            if emit(op,x=n,b=d,y=r,z=kill if op==18 else last,A=s,show=int(good)):
                if r and n and q is not o:
                    if op==18: q.init[:n*4]=b'\1'*len(q.init[:n*4])
                    else:
                        for i in [(i*17)%n for i in range(n)][:-1]+[last]: q.init[i*4:i*4+4]=b'\1'*len(q.init[i*4:i*4+4])
                if kill and kill<=r: (o if (kill-1)%2==0 else q).alive=False
        elif op==20:
            s=pick(alive=not dang); d=pick()
            if s is None or d is None: continue
            o=sl[s]; q=sl[d]; m=min(o.pref(),q.pref())
            if m<2: continue
            rows=rng.randint(1,12); cols=rng.randint(1,min(63,m)); stride=(m-cols)//max(1,rows-1) if rows>1 else 0
            if stride<0 or stride>4095: continue
            if isb: stride=(max(o.n,q.n)-cols)//max(1,rows-1)+1 if rows>1 else 0
            if (rows-1)*stride+cols>m and not isb: continue
            emit(20,x=rows|(cols<<6),b=d,y=min(4095,stride),z=rng.getrandbits(12),A=s,show=int(not isb))
        elif op==34:
            s=pick(True,alive=not dang)
            if s is None: continue
            o=sl[s]; m=o.pref()//16
            if m<1 and not isb: continue
            n=rng.choice([m,rng.randint(1,max(1,m))])
            if isb: n=o.n//16+rng.choice([1,1,2,9])
            n=min(n,4000); at=rng.choice([0,0,rng.randint(0,max(0,min(n,m)-1))])
            emit(34,x=n,y=at,A=s,show=int(not isb))
            if len(out)>4: # vary the keys near the root
                for j in range(rng.randint(0,6)):
                    k=rng.randint(0,max(0,min(m-1,250)))
                    if emit(9,xo=k*16,y=rng.randint(0,4000),z=1,A=s): o.init[k*16:k*16+8]=b'\1'*8
                    if o.pref()>=n*16 or isb: emit(34,x=n,y=0,A=s,show=int(not isb and o.pref()>=n*16))
        elif op in ES:
            esz=ES[op]; wr=op in(35,36,37,41,42,44,45)
            s=pick(wr,alive=not dang)
            if s is None: continue
            o=sl[s]; need={35:16,41:16,42:16,45:16}.get(op,esz)
            def fields(q,i,copy): # is element i of q fine to read: in bounds, some byte written, printed fields written
                b=i*esz; e=q.init[b:b+esz]
                if b+esz>q.n: return 'oob'
                if not any(e): return 'uninit'
                if copy: return 'ok'
                f=(e[0:4]+e[8:16]) if esz==24 else (e[8:16] if op==46 else e[0:8])
                g=q.junk[b:b+esz]; g=(g[0:4]+g[8:16]) if esz==24 else (g[8:16] if op==46 else g[0:8])
                return 'part' if 0 in f else 'junk' if any(g) else 'ok'
            cap=(o.n-need)//esz+1 if o.n>=need else 0
            if op in(35,41,42,45):
                if cap<1 and not isb: continue
                at=rng.choice([0,0,rng.randint(0,max(0,cap-1))]); n=rng.choice([cap-at,rng.randint(0,max(0,cap-at)),1])
                if isb: n=cap-at+rng.choice([1,1,2,5]); at=rng.choice([at,at,cap+rng.choice([0,1,3])])
                n=max(0,min(n,4000))
                if at>4000: continue
                bad=n>0 and at+n>cap
                if emit(op,x=at,y=n,z=rng.randint(0,4000),A=s):
                    if bad and o.kind=='heap' and o.alive: must[len(out)-1]=('verified','strict')
                    for i in range(at,min(at+n,cap)):
                        b=i*esz
                        if op==35: o.init[b:b+4]=b'\1'*4; o.init[b+8:b+16]=b'\1'*8; o.junk[b:b+4]=bytes(4); o.junk[b+8:b+16]=bytes(8)
                        else: o.init[b:b+esz]=b'\1'*esz; o.junk[b:b+esz]=bytes(esz) if op!=45 else b'\1'*8+bytes(8)
                continue
            q=o; d=None; doff=0
            if op==36: # copy q -> d
                d=pick(True)
                if d is None: continue
                q=o; dd=sl[d]; dcap=dd.n//esz
                if dcap<1: continue
                doff=rng.choice([0,0,rng.randint(0,dcap-1)])
            ncap=q.n//esz; ok=[]
            cp=op in(36,37,44)
            i0=rng.choice([0,0,rng.randint(0,max(0,ncap-1))]); lim=i0
            while lim<min(ncap,i0+4000) and fields(q,lim,cp) in('ok','junk'): lim+=1
            run_=lim-i0
            if op==37 and run_<1: continue
            n=rng.choice([run_,rng.randint(0,run_),min(1,run_)])
            one1=op in(40,47)
            if one1 or op==43: n=1 if one1 else max(1,n)
            why='ok'
            if isb or run_<n:
                if not isb: continue
                n=run_+rng.choice([1,1,2]) if not one1 else 1
                if one1: i0=lim
                why=fields(q,i0+(run_ if not one1 else 0),cp) if i0+(run_ if not one1 else 0)<ncap+9 else 'oob'
            if op==36:
                if doff+n>dcap:
                    if not isb: n=dcap-doff
                    elif why=='ok': why='oob'
                    else: why='mixed' # which of the two traps first is not modelled
                if dd is q and doff!=i0 and not(doff<=i0 or doff>=i0+n): continue
            if op==44:
                m=rng.choice([0,min(n,6),1 if n else 0]); show44=1
                if n>6:
                    if not isb: n=rng.randint(0,6)
                    m=min(m,n)
                    if n>6 and why=='ok': why='oob'
                if m and fields(q,i0,False) not in('ok','junk'): m=0
                if m and any(fields(q,i0+j,False) not in('ok','junk') for j in range(min(m,run_))): m=0
            n=min(n,4000)
            if i0>4000 or doff>4000: continue
            show=int(why=='ok' and not wr and all(fields(q,i0+j,False)=='ok' for j in range(n)))
            if op==36: r=emit(36,x=doff,b=s,y=n,z=i0,A=d)
            elif op==44: r=emit(44,x=i0,y=n,z=m,A=s);
            else: r=emit(op,x=i0,y=n,A=s,show=show)
            if r:
                if o.alive and o.kind=='heap' and (op!=36 or (dd.alive and dd.kind=='heap')):
                    if why=='oob' and not (op==43 and (i0+run_)*esz+8<=q.n): must[len(out)-1]=('verified','strict')  # pair_max reads one field first
                    if why=='uninit' and not (op==37 and run_==0) and not(op==43): must[len(out)-1]=('strict',)
                if op==36:
                    for j in range(n):
                        b=(doff+j)*esz
                        if b+esz<=dd.n: c=(i0+j)*esz; dd.junk[b:b+esz]=bytes(int(q.junk[c+t] or not q.init[c+t]) if c+t<q.n else 1 for t in range(esz)); dd.init[b:b+esz]=b'\1'*esz
                if op==37:
                    for j in range(1,n):
                        b=(i0+j-1)*esz
                        if b+esz<=q.n: c=b+esz; q.junk[b:b+esz]=bytes(int(q.junk[c+t] or not q.init[c+t]) if c+t<q.n else 1 for t in range(esz)); q.init[b:b+esz]=b'\1'*esz
                if op==44:
                    for j in range(m):
                        b=(i0+j)*esz
                        if b+esz<=q.n: q.junk[b:b+esz]=bytes(int(q.junk[b+t] or not q.init[b+t]) for t in range(esz)); q.init[b:b+esz]=b'\1'*esz
        elif op==33:
            s=pick(alive=not dang); d=pick()
            if s is None or d is None: continue
            o=sl[s]; q=sl[d]; m=min(o.pref(),q.pref())
            if m<2: continue
            n=rng.choice([min(m,4000),rng.randint(1,min(m,200)),2]); last=rng.choice([n-1,m-1,rng.randint(0,m-1)])
            if isb: last=min(o.n,q.n)+rng.choice([0,0,1,3])
            if last>4095: continue
            emit(33,x=n,b=d,z=last,A=s,show=int(not isb))
        elif op==21:
            s=rng.choice([13,15,15])
            if s==13 and any(q is sl[13] for q in touched): continue
            emit(21,x=rng.randint(0,53),A=s,show=1)
        elif op==22:
            s=rng.randrange(12); d=pick()
            if d is None: continue
            if sl[s] is not sl[d]: drop(s)
            if sl[d].alive and emit(22,b=d,A=s): sl[s]=sl[d]
        elif op in(23,24):
            s=pick(op==23,alive=not dang)
            if s is None: continue
            o=sl[s]; top=(o.pref()-40)//8
            if top<0 and not isb: continue
            off=rng.randint(0,max(0,top))*8
            if o.kind in('stack','lit','glob'): pass
            if isb: off=max(0,o.n-39)
            if off>4095: continue
            emit(op,x=off,y=rng.randint(0,20),A=s,show=int(not isb))
        elif op in(25,26):
            s=pick(True); d=pick()
            if s is None or d is None: continue
            emit(op,x=0,b=d,y=rng.choice([64,60,0,63]),z=0 if op==26 else 5,A=s)
        elif op==27:
            s=pick(True,alive=not dang)
            if s is None or not isb: continue
            if rng.random()<.5: s=rng.choice([12,13,14])
            emit(27,x=rng.randint(0,64),y=rng.choice([1,3000,8191&4095,2047,4095]),z=rng.randint(0,64),A=s)
        elif op==28:
            s=pick(alive=not dang)
            if s is None or not isb: continue
            emit(28,x=2048-rng.choice([1,2,7,8,16,64,2048]),A=s)
        elif isb and rng.random()<.1: pass
        if isb and rng.random()<.03:
            s=rng.randrange(12); drop(s); emit(29,A=s); sl[s]=None; emit(rng.choice([3,6,9,11]),A=s,y=rng.choice([0,1,8]),z=1)
    for s in range(12):
        o=sl[s]
        if o and o.alive and o.kind=='heap': emit(1,A=s); o.alive=False
    return ''.join(out),must
ES={35:24,36:24,37:24,38:24,39:24,40:24,41:16,42:16,43:16,44:24,45:16,46:16,47:16}   # element size of the struct operations

def norm(b: bytes) -> bytes:
    return re.sub(rb"\[line \d{4,}\]", b"[line std]", re.sub(rb"0x[0-9a-fA-F]+", b"0x#", b))

def build_vm(ficshc: str, src: str, work: str, tiers, opts):
    bins = {}
    all_opts = sorted(set(["0"] + list(opts)))
    for t in tiers:
        for o in all_opts:
            outp = os.path.join(work, f"vm.{t}.O{o}")
            c = subprocess.run([ficshc, "-I", ROOT, "--gpu=off", f"-O{o}", f"--memory={t}", "--no-mem-warnings", src, "-o", outp],
                               capture_output=True, text=True, timeout=60)
            if c.returncode != 0:
                raise RuntimeError(f"compile failed ({t} -O{o}): {(c.stderr + c.stdout)[:300]}")
            bins[(t, o)] = outp
    return bins

def run_bin(path: str, args):
    try:
        r = subprocess.run([path, *args], capture_output=True, timeout=20)
    except subprocess.TimeoutExpired:
        return ("TIMEOUT", b"", b"")
    return (r.returncode, norm(r.stdout), norm(r.stderr))

def main() -> int:
    ap = argparse.ArgumentParser(description="Bytecode VM runtime memory-check fuzzer")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--seed-offset", type=int, default=0)
    ap.add_argument("--scripts", type=int, default=200, help="Fault-injected scripts (plus --clean-scripts clean ones)")
    ap.add_argument("--clean-scripts", type=int, default=100, help="Clean (--bad=0) scripts to catch false traps")
    ap.add_argument("--bad", type=float, default=0.02)
    ap.add_argument("--tiers", default="verified,strict")
    ap.add_argument("--opts", default="2,3")
    ap.add_argument("--mt", action="store_true")
    ap.add_argument("--fam", default="")
    ap.add_argument("--jobs", type=int, default=min(4, max(1, os.cpu_count() or 2)))
    ap.add_argument("--keep-dir", default="")
    args = ap.parse_args()

    tiers = [t.strip() for t in args.tiers.split(",") if t.strip()]
    opts = [o.strip() for o in args.opts.split(",") if o.strip()]
    src = os.path.join(HERE, "vm.fsc" if args.mt else "vm_st.fsc")
    work = tempfile.mkdtemp(prefix="ficsh_vmfuzz_")
    t0 = time.monotonic()
    try:
        bins = build_vm(args.ficshc, src, work, tiers, opts)
        stat = collections.Counter()
        bad_list = []

        def run_one(item):
            idx, bad_p = item
            rng = random.Random((1 + args.seed_offset) * 1000003 + idx + (777777 if bad_p == 0.0 else 0))
            s, must = gen(rng, bad_p, rng.choice([10, 30, 80, 150]), bad_p == 0.0, args.fam)
            s_args = [s]
            if args.mt:
                s_args.append(gen(rng, 0.0, 40, True, args.fam)[0])
            res = []
            for t in tiers:
                base = run_bin(bins[(t, "0")], s_args)
                for o in opts:
                    opt_r = run_bin(bins[(t, o)], s_args)
                    res.append((t, o, base, opt_r))
            return idx, bad_p, s_args, res, must

        work_items = [(i, 0.0) for i in range(args.clean_scripts)] + [(i, args.bad) for i in range(args.scripts)]
        with cf.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
            for idx, bad_p, s_args, res, must in ex.map(run_one, work_items):
                for t, o, x, y in res:
                    for side, w in (("O0", x), (f"O{o}", y)):
                        done = w[1].count(b"\n")
                        if bad_p == 0.0 and w[0] != 0:
                            stat[("FALSE_TRAP", side, t)] += 1
                            bad_list.append(("FALSE_TRAP", idx, t, o, side, w[0], w[2][:120], s_args))
                        for k, ts in must.items():
                            if t in ts:
                                if done > k:
                                    opn = ord(s_args[0][k * 10]) - 48
                                    stat[("MISSED_TRAP", side, t, opn)] += 1
                                    bad_list.append(("MISSED_TRAP", idx, t, o, side, opn, k, s_args))
                                break
                    both_trapped_same_op = (x[0] in (134, -6) and y[0] in (134, -6) and x[1] == y[1])
                    if not both_trapped_same_op and (x[0], x[1]) != (y[0], y[1]):
                        stat[("OPT_DIFF", t, f"O{o}")] += 1
                        bad_list.append(("OPT_DIFF", idx, t, o, x[0], y[0], y[2][:120], s_args))

        for b in bad_list[:10]:
            print(f"FAIL [fuzz_vm_checks] {b[0]} idx={b[1]} {b[2]} -O{b[3]} detail={b[4:7]}", file=sys.stderr, flush=True)
        if args.keep_dir and bad_list:
            os.makedirs(args.keep_dir, exist_ok=True)
            with open(os.path.join(args.keep_dir, f"vm_bad_{args.seed_offset}.txt"), "w", encoding="utf-8") as f:
                for b in bad_list[:50]:
                    f.write(repr(b) + "\n")
        dt = time.monotonic() - t0
        print(f"fuzz_vm_checks ({'mt' if args.mt else 'st'}, offset={args.seed_offset}): {args.clean_scripts} clean + {args.scripts} fault scripts, {len(bad_list)} issue(s) {dict(stat)} in {dt:.1f}s")
        return 1 if bad_list else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)

if __name__ == "__main__":
    sys.exit(main())
