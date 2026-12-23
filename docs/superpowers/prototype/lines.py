import bpy,bmesh,sys,time,numpy as np
from mathutils import Vector
from mathutils.kdtree import KDTree
W=sys.argv[-1]; D=W+'/bike/'; sys.path.insert(0,W+'/cf'); import analysis as A
q=.2727; sc=bpy.context.scene; p=bpy.data.objects['piece']; t0=time.time()
bm=bmesh.new(); bm.from_mesh(p.data)
for _ in range(6):   # even point density: split only long edges
    L=[e for e in bm.edges if e.calc_length()>.16]
    if not L: break
    bmesh.ops.subdivide_edges(bm,edges=L,cuts=1); bmesh.ops.triangulate(bm,faces=bm.faces[:])
bm.normal_update(); bm.verts.index_update(); V=list(bm.verts); print('AO verts',len(V),flush=True)

# evenly spread surface samples so dense bevels don't dominate
rng=np.random.default_rng(0); F=list(bm.faces); ar=np.array([f.calc_area() for f in F]); n=40000; idx=rng.choice(len(F),n,p=ar/ar.sum())
kd=KDTree(n); PN=[]; PX=[]
for k,i in enumerate(idx):
    f=F[i]; r1,r2=np.sqrt(rng.random()),rng.random(); a,b,c=(v.co for v in f.verts); x=a*(1-r1)+b*(r1*(1-r2))+c*(r1*r2); PX.append(x); kd.insert(x,k); PN.append(f.normal.copy())
kd.balance(); PN=np.array([p[:] for p in PN]); PXa=np.array([p[:] for p in PX])
# robust normals: average of nearby surface samples that face the same way as the closest samples
NV=np.zeros((len(V),3))
for i,v in enumerate(V):
    ix=[t[1] for t in kd.find_n(v.co,24)]; N_=PN[ix]; ref=N_[int(np.argmax((N_@N_.T).clip(0).sum(1)))]
    m_=(N_@ref).clip(0)@N_; NV[i]=m_/np.linalg.norm(m_)
from mathutils.bvhtree import BVHTree
T=BVHTree.FromBMesh(bm); dirs=A._hemisphere_dirs(160); ao=np.zeros(len(V))
for i,v in enumerate(V):
    n_=Vector(NV[i]); rt=n_.to_track_quat('Z','Y'); o_=v.co+n_*.03; ao[i]=sum(T.ray_cast(o_,rt@d,1.2)[0] is not None for d in dirs)/160
ao=np.array(A.smooth(bm,list(ao),2)); print('AO rays',round(time.time()-t0),flush=True)
def curv(r,step,nb):
    k2=KDTree(n//step); X=np.empty((n//step,3)); Nn=PN[::step][:n//step]
    for j in range(n//step):
        x=PX[j*step]; k2.insert(x,j); X[j]=x[:]
    k2.balance(); hi=np.zeros(len(V)); lo=np.zeros(len(V))
    for i,v in enumerate(V):
        ix=[t[1] for t in k2.find_range(v.co,r)]
        if len(ix)<nb*2: continue
        nn=NV[i]; d=X[ix]-np.array(v.co); ok=Nn[ix]@nn>.1; d=d[ok]
        h=d@nn; t1=np.array(Vector(nn).orthogonal().normalized()); t2=np.cross(nn,t1); x=d@t1; y=d@t2
        w=((np.arctan2(y,x)%np.pi)/np.pi*nb).astype(int)%nb; A2=np.bincount(w,x*x+y*y,nb); Hh=np.bincount(w,h,nb); k=2*Hh/(A2+.15*A2.mean()+1e-9)
        k=(k+.5*np.roll(k,1)+.5*np.roll(k,-1))/2
        hi[i]=max(0,-k.min())*r; lo[i]=max(0,k.max())*r   # below tangent plane = ridge, above = cavity
    return np.array(A.smooth(bm,list(hi),2)),np.array(A.smooth(bm,list(lo),2))
rs,cs=curv(.45,1,6); print('AO small',round(time.time()-t0),flush=True); rl,cl=curv(.9,3,8)
print('AO pct ridge',np.percentile(rs,[50,75,90,97]).round(2),'cav small',np.percentile(cs,[50,75,90,97]).round(2),'cav large',np.percentile(cl,[50,75,90,97]).round(2),'t',round(time.time()-t0),flush=True)
va=np.array([sum(f.calc_area() for f in v.link_faces) for v in V])
def lev(x,lo,hi):
    o=np.argsort(x); c=np.cumsum(va[o])/va.sum(); a,b=np.interp([lo,hi],c,x[o]); return np.clip((x-a)/(b-a),0,1)
R=lev(rs,.70,.95); C=np.maximum(np.maximum(lev(cs,.86,.975),lev(cl,.72,.95)),lev(ao,.84,.985)*.8); np.savez(D+'maps.npz',R=R,C=C)

from mathutils.bvhtree import BVHTree as BT
q=.2727; S0=BT.FromBMesh(bm); nb=[[e.other_vert(v).index for e in v.link_edges] for v in V]; adj=[set(x) for x in nb]
def skel(M,th,minlen):
    reg=M>th; order=np.argsort(M)
    # drop specks
    for _ in range(40):
        ch=False
        for i in order:
            if not reg[i]: continue
            L=[j for j in nb[i] if reg[j]]
            if len(L)==0: reg[i]=False; continue
            if len(L)<2: continue
            seen={L[0]}; st=[L[0]]
            while st:
                x=st.pop()
                for y in L:
                    if y not in seen and y in adj[x]: seen.add(y); st.append(y)
            if len(seen)==len(L) and len(L)<len(nb[i]): reg[i]=False; ch=True
        if not ch: break
    G={i:[j for j in nb[i] if reg[j]] for i in np.nonzero(reg)[0]}
    P={i:V[i].co.copy() for i in G}
    # prune spurs shorter than minlen, repeatedly
    for _ in range(6):
        cut=False
        for i in [i for i in G if len(G[i])==1]:
            if i not in G or len(G[i])!=1: continue
            path=[i]; ln=0; cur=i; prev=None
            while True:
                nx=[j for j in G[cur] if j!=prev]
                if len(G[cur])>2 or not nx: break
                prev,cur=cur,nx[0]; ln+=(P[cur]-P[prev]).length
                if cur in path: break
                path.append(cur)
                if ln>minlen: break
            if ln<=minlen:
                keep=len(G[cur])>2
                for p in (path[:-1] if keep else path):
                    for j in G.pop(p,[]):
                        if j in G and p in G[j]: G[j].remove(p)
                cut=True
        if not cut: break
    for _ in range(25):
        N={i:(P[i]+sum((P[j] for j in G[i]),Vector())/len(G[i]))/2 if len(G[i])==2 else P[i] for i in G}
        P={i:S0.find_nearest(N[i])[0] for i in G}
    return [(P[i],P[j]) for i in G for j in G[i] if i<j]
Rl=skel(R,.22,2.5*q); Cl=skel(np.where(R>.3,0,C),.25,2.5*q)
for n_,L in (('p_ridge',Rl),('p_cav',Cl)): open(D+n_+'.txt','w').writelines('%g %g %g %g %g %g\n'%(*a,*b) for a,b in L)
open(D+'p_all.txt','w').write(open(D+'p_ridge.txt').read()+open(D+'p_cav.txt').read())
print('AO lines ridge %d len %.1f cav %d len %.1f'%(len(Rl),sum((a-b).length for a,b in Rl),len(Cl),sum((a-b).length for a,b in Cl)),'t',round(time.time()-t0))
