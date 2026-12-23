# segments -> ordered polylines, lightly smoothed; closed rings repeat their first point
import sys,collections,math
src,dst,q=sys.argv[1],sys.argv[2],float(sys.argv[3]); G=collections.defaultdict(list); P={}
for l in open(src):
    x=list(map(float,l.split())); a,b=tuple(x[:3]),tuple(x[3:])
    if a!=b: G[a].append(b); G[b].append(a)
d=lambda a,b: math.dist(a,b); used=set(); out=[]
def cut(a,b): G[a].remove(b); G[b].remove(a)
for a in list(G): G[a]=list(dict.fromkeys(G[a]))
for a in list(G):                      # skeleton triangles -> open their longest side
    for b in list(G[a]):
        for c in list(G[b]):
            if c!=a and b in G[a] and c in G[b] and a in G[c]: cut(*max(((a,b),(b,c),(c,a)),key=lambda e:d(*e)))
for _ in range(5):                     # spurs shorter than one quad
    for a in [a for a in G if len(G[a])==1]:
        p=[a]; L=0
        while len(G[p[-1]])==1 and len(p)==1 or len(G[p[-1]])==2:
            n=[x for x in G[p[-1]] if len(p)<2 or x!=p[-2]]
            if not n or n[0] in p: break
            L+=d(p[-1],n[0]); p.append(n[0])
            if L>q: break
        if L<=q and len(G[p[-1]])>2:
            for x,y in zip(p,p[1:]): cut(x,y)
def nxt(p):                            # straight on through junctions
    a,b=p[max(0,len(p)-5)],p[-1]; u=[b[i]-a[i] for i in range(3)]; best=None
    for x in G[b]:
        if frozenset((b,x)) in used: continue
        w=[x[i]-b[i] for i in range(3)]; c=sum(m*n for m,n in zip(u,w))/(math.hypot(*u)*math.hypot(*w)+1e-12)
        if (len(G[b])==2 or c>.6) and (best is None or c>best[0]): best=(c,x)
    return best and best[1]
def walk(a,b):
    p=[a,b]; used.add(frozenset((a,b)))
    for side in (0,1):
        while p[0]!=p[-1]:
            x=nxt(p)
            if not x: break
            used.add(frozenset((p[-1],x))); p.append(x)
        if p[0]==p[-1]: break
        p.reverse()
    return p
for a in [a for a in G if len(G[a])==1]+[a for a in G if len(G[a])==2]+list(G):
    for b in list(G[a]):
        if frozenset((a,b)) not in used: out.append(walk(a,b))
k=0
with open(dst,'w') as f:
    for p in out:
        L=sum(d(a,b) for a,b in zip(p,p[1:])); cl=p[0]==p[-1]
        if L<1.5*q: continue
        for _ in range(12):
            n=len(p); r=list(p)
            for i in range(n):
                if cl: a,b=p[i-1 if i else n-2],p[i+1 if i<n-1 else 1]
                elif i in(0,n-1): continue
                else: a,b=p[i-1],p[i+1]
                r[i]=tuple(.5*p[i][j]+.25*(a[j]+b[j]) for j in range(3))
            p=r
        f.write(' '.join('%g'%c for v in p for c in v)+'\n'); k+=1
print('POLY',len(out),'kept',k)
