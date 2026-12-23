import bpy,bmesh,sys,math,numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree
W,q,out,*KS=sys.argv[sys.argv.index('--')+1:]; q=float(q); D=W+'/bike/'; o=bpy.data.objects['piece']; o.hide_render=True; sc=bpy.context.scene
for x in sc.objects: x.hide_render=True
src=bmesh.new(); src.from_mesh(o.data); T=BVHTree.FromBMesh(src)
G=[]
for l in open(D+'ridge_poly.txt'):
    x=list(map(float,l.split())); P_=[Vector(x[i:i+3]) for i in range(0,len(x),3)]; G+=list(zip(P_,P_[1:]))
S=[]  # dense samples on the crest lines
for a,b in G:
    n=max(1,math.ceil((b-a).length/(q*.05)))
    for i in range(n): S.append((a+(b-a)*((i+.5)/n),(b-a).normalized()))
kd=KDTree(len(S)); [kd.insert(s[0],i) for i,s in enumerate(S)]; kd.balance()
def load(k):
    v=[];f=[]
    for l in open(D+k+'.obj'):
        if l[:2]=='v ': v.append(tuple(map(float,l.split()[1:4])))
        elif l[0]=='f': f.append([int(x)-1 for x in l.split()[1:]])
    m=bpy.data.meshes.new(k); m.from_pydata(v,[],f); m.validate(); return m
def proj(p,n):
    best=None
    for c,nn,i,d in T.find_nearest_range(p,q*1.5):
        if n.dot(nn)>.2 and (best is None or d<best[0]): best=(d,c)
    return best[1] if best else p
def fin(m):   # everything except the ridge rows goes back to the original surface
    bm=bmesh.new(); bm.from_mesh(m)
    for it in range(3):
        bm.normal_update(); new={v:proj(v.co,v.normal) for v in bm.verts if not v.is_boundary and kd.find(v.co)[2]>.06*q}
        for v,c in new.items(): v.co=c
    bm.to_mesh(m); return m
M={k:(fin(load(k)) if k[0]=='h' else load(k)) for k in KS}
for k,m in M.items():
    bm=bmesh.new(); bm.from_mesh(m); es=[]
    for e in bm.edges:
        a,b=e.verts[0].co,e.verts[1].co
        for i in range(8): es.append((a+(b-a)*((i+.5)/8),(b-a).normalized()))
    ek=KDTree(len(es)); [ek.insert(p,i) for i,(p,_) in enumerate(es)]; ek.balance(); hit=0
    for p,t in S[::3]:
        hit+=any(abs(es[i][1].dot(t))>.95 for c,i,d in ek.find_range(p,.12*q))
    bt=bm.copy(); bmesh.ops.triangulate(bt,faces=bt.faces[:]); X=BVHTree.FromBMesh(bt); d=[X.find_nearest(v.co)[3]/q for v in src.verts]
    bad=sum(f.normal.dot(T.find_nearest(f.calc_center_median())[1])<0 for f in bm.faces)
    print('SN',k,'faces',len(bm.faces),'edge-on-crest%% %.0f'%(100*hit/len(S[::3])),'dist mean %.3fq p95 %.3fq max %.2fq'%(np.mean(d),np.percentile(d,95),max(d)),'flipped',bad,'open',sum(e.is_boundary for e in bm.edges),'quads%% %.1f'%(100*sum(len(f.verts)==4 for f in bm.faces)/len(bm.faces)))
O={'orig':o}
for k,m in M.items(): x=bpy.data.objects.new(k,m); sc.collection.objects.link(x); O[k]=x; x.hide_render=True
P=np.array([v.co[:] for v in src.verts]); lo,hi=P.min(0),P.max(0); s=float(np.linalg.norm(hi-lo))
cam=bpy.data.cameras.new('c'); cam.type='ORTHO'; cam.clip_start=.01; cam.clip_end=1e4; co=bpy.data.objects.new('c',cam); sc.collection.objects.link(co); sc.camera=co
sc.render.engine='BLENDER_WORKBENCH'; sc.render.resolution_x=760; sc.render.resolution_y=900; sc.view_settings.view_transform='Standard'; sc.display.shading.color_type='OBJECT'
cu=bpy.data.curves.new('g','CURVE'); cu.dimensions='3D'; cu.bevel_depth=s*.0012
for a,b in G: sp=cu.splines.new('POLY'); sp.points.add(1); sp.points[0].co=(*a,1); sp.points[1].co=(*b,1)
cv=bpy.data.curves.new('h','CURVE'); cv.dimensions='3D'; cv.bevel_depth=s*.0012
for l in open(D+'p_cav.txt'):
    x=list(map(float,l.split())); sp=cv.splines.new('POLY'); sp.points.add(1); sp.points[0].co=(*x[:3],1); sp.points[1].co=(*x[3:],1)
ho=bpy.data.objects.new('h',cv); ho.color=(.05,.2,1,1); sc.collection.objects.link(ho)
go=bpy.data.objects.new('g',cu); go.color=(1,.02,.02,1); sc.collection.objects.link(go)
def shot(d,c,z,out):
    d=Vector(d).normalized(); co.location=c+d*100; co.rotation_euler=(-d).to_track_quat('-Z','Y').to_euler(); cam.ortho_scale=z; row=[]
    for k in ['orig']+KS:
        x=O[k]; x.hide_render=False; x.color=(.75,.75,.75,1); go.hide_render=ho.hide_render=k!='orig'
        w=x.copy(); w.data=x.data.copy(); w.color=(.02,.05,.35,1); sc.collection.objects.link(w); md=w.modifiers.new('w','WIREFRAME'); md.thickness=z*.0018; md.use_even_offset=False; w.hide_render=k=='orig'
        sc.render.filepath=D+'t.png'; bpy.ops.render.render(write_still=True); x.hide_render=True; bpy.data.objects.remove(w)
        im=bpy.data.images.load(D+'t.png'); a=np.empty(len(im.pixels),np.float32); im.pixels.foreach_get(a); a=a.reshape(900,760,4); a[...,3]=1; row.append(a); bpy.data.images.remove(im)
    a=np.concatenate(row,1); im=bpy.data.images.new('o',a.shape[1],a.shape[0]); im.pixels.foreach_set(a.ravel()); im.filepath_raw=D+out; im.file_format='PNG'; im.save()
c=Vector((lo+hi)/2); shot((0,1,.3),c,s*.85,out+'_total.png')
shot((-.2,1,.5),Vector((c.x-1,c.y,lo[2]+3)),s*.42,out+'_zoom.png')
