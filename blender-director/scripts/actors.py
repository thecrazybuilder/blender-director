"""Procedural, skinned Blender performer. Z up, faces -Y, meters, radians.
Call Human().pose(...) or demo(bpy.context.scene) from a Blender script.
"""
import bpy
import numpy as np
from mathutils import Matrix, Vector
from math import sin, cos, pi, sqrt, exp, atan2
import json
from pathlib import Path
import random
from rigs import Keyed, ease, fused, relax, solve_ik
V = Vector
X,Y,Z = (V(s) for s in ((1,0,0),(0,1,0),(0,0,1)))
I = Matrix.Identity(3)
def rx(x): return Matrix.Rotation(x,3,'X')
def ry(y): return Matrix.Rotation(y,3,'Y')
def rz(z): return Matrix.Rotation(z,3,'Z')
def clamp(u, low=0., high=1.): return min(high,max(low,u))
def lerp(a,b,t): return a + (b-a)*t
def tf(p,r): return Matrix.Translation(p) @ r.to_4x4()
def color(value):
    a=[int(value[i:i+2],16)/255 for i in (0,2,4)]
    return tuple(c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4 for c in a)+(1.,)
def basis(y,x=X):
    y=y.normalized()
    x=x-y*x.dot(y)
    if x.length<.00001:
        seed=Z if abs(y.z)<.9 else Y
        x=seed-y*seed.dot(y)
    x.normalize()
    return Matrix((x,y,x.cross(y))).transposed()

RELAXED=1.80  # Turn of a hanging hand from palm forward to palm inward and slightly back.
PALETTE=dict(
    skin='af6449', lip='894034', blush='bc654b', shadow='733525', liner='321d26',
    hair='2b1924', curl='39202a', lightcurl='472531', iris='66341e',
    eye='fff4df', pupil='1f1420', glint='ffffff', gold='f2ae4c',
    jacket='f6a337', seam='ce602d', rib='923e2e', lining='fcda8c',
    pants='244555', trim='315c68', dark='193241', shirt='fff0cf',
    sole='ca9b6a', leather='9b4835', sock='ecd8b2'
)

class Surface:
    """Accumulate sections into a single mesh with rigid and blended skin weights."""
    def __init__(self):
        self.verts=[]; self.faces=[]; self.ids=[]; self.groups={}; self.skins=[]
    def use(self,joint): self.joint=joint
    def join(self,rings,mat,weights=None):
        starts=[]
        n=len(rings[0])
        for j,ring in enumerate(rings):
            k=len(self.verts)
            self.verts.extend(ring)
            starts.append(k)
            weight=weights[j] if weights else self.joint
            if isinstance(weight,str): weight={weight:1.0}
            for bone,w in weight.items():
                self.groups.setdefault((bone,w),[]).extend(range(k,k+n))
        def face(indices):
            self.faces.append(indices); self.ids.append(mat)
        face(tuple(reversed(range(starts[0],starts[0]+n))))
        for a,b in zip(starts,starts[1:]):
            for i in range(n):
                f=(i+1)%n
                face((a+i,a+f,b+f,b+i))
        face(tuple(range(starts[-1],starts[-1]+n)))
    def lathe(self,mat,center,profile,n=28,rot=I,weights=None):
        rings=[]
        for row in profile:
            h,x,y,cy,cx=(list(row)+[0.,0.])[:5]
            rings.append([V(center)+rot@V((cx+x*cos(2*pi*i/n),cy+y*sin(2*pi*i/n),h)) for i in range(n)])
        self.join(rings,mat,weights)
    def oval(self,mat,p,r,rot=I,n=18):
        if isinstance(r,(int,float)): r=(r,)*3
        m=max(7,n//2)
        self.lathe(mat,p,[(r[2]*sin(t),r[0]*cos(t),r[1]*cos(t)) for t in
                         [pi*(i/m-.5)*.996 for i in range(m+1)]],n,rot)
    def skin(self,mat,points,faces,weights):
        """Add a finished mesh with {bone: weight per vertex}. mat is one name or one per face."""
        k=len(self.verts)
        self.verts.extend(map(V,points.tolist()))
        self.faces.extend(tuple(k+i for i in f) for f in faces)
        self.ids.extend([mat]*len(faces) if isinstance(mat,str) else mat)
        self.skins.append((k,weights))
    def hose(self,mat,path,r,n=9,weights=None):
        p=[V(q) for q in path]
        rings=[]; x=None
        for i,c in enumerate(p):
            tangent=(p[min(i+1,len(p)-1)]-p[max(i-1,0)]).normalized()
            x=tangent.orthogonal().normalized() if x is None else (x-tangent*x.dot(tangent)).normalized()
            y=tangent.cross(x)
            rad=r[i] if isinstance(r,(list,tuple)) else r
            rings.append([c+(x*cos(j*2*pi/n)+y*sin(j*2*pi/n))*rad for j in range(n)])
        self.join(rings,mat,_rows(weights(np.array(p))) if weights else None)
    def line(self,mat,p1,p2,p3,r,n=12,weights=None):
        p1,p2,p3=V(p1),V(p2),V(p3)
        path=[]; radii=[]
        for i in range(n+1):
            t=i/n
            path.append(p1*(1-t)**2+p2*(2*t*(1-t))+p3*t*t)
            radii.append(r if isinstance(r,(float,int)) else lerp(r[0],r[1],sin(pi*t)**.6))
        self.hose(mat,path,radii,weights=weights)

# Weights shared by the clothes and everything sewn onto them. Distances run down the limb from its first joint.
def step(a,b,x):
    t=np.clip((np.asarray(x,float)-a)/(b-a),0,1)
    return t*t*(3-2*t)
def _torso_skin(p):
    c=step(1.07,1.25,p[:,2])
    return {'spine':1-c,'chest':c}
def _sleeve_skin(u,k):
    a,b,c=step(.06,.20,u),step(.238,.358,u),step(.37,.53,u)
    return {'upper_arm_root'+k:1-a,'upper_arm'+k:a*(1-b),'forearm'+k:b*(1-c),'forearm_twist'+k:b*c}
def _leg_skin(u,k):
    a,b=step(.06,.26,u),step(.360,.508,u)
    return {'thigh_root'+k:1-a,'thigh'+k:a*(1-b),'shin'+k:b}
def _mix(*parts):
    """Combine (amount, weights) pairs."""
    out={}
    for amount,weights in parts:
        for name,w in weights.items(): out[name]=out.get(name,0)+amount*w
    return out
def _rows(weights):
    n=len(next(iter(weights.values())))
    return [{name:round(float(w[i]),3) for name,w in weights.items() if w[i]>.003} for i in range(n)]

def _fold(points,pivot,angle):
    """Rotate each point around Y through the pivot by its own angle."""
    x,z=points[:,0]-pivot[0],points[:,2]-pivot[2]
    c,s=np.cos(angle),np.sin(angle)
    return np.stack((pivot[0]+c*x+s*z,points[:,1],pivot[2]-s*x+c*z),1)
def _garment(g,mat,body,limb,joint,spread,cover,near,tuck,rest,pads=()):
    """Model limbs held away from the body, fuse them to it, then fold them down to the rest pose.
    Folding uses the same blend as the skin, so the seam opens again cleanly when a limb is raised."""
    shape=Surface(); shape.use('')
    shape.lathe(mat,(0,0,0),body,36)
    for p,r,turn in pads: shape.oval(mat,p,r,ry(turn),24)
    pivots=[V((s*joint[0],0,joint[1])) for s,_ in SIDES]
    for (s,_),pivot in zip(SIDES,pivots):
        k=len(shape.verts)
        shape.lathe(mat,(pivot.x,0,0),limb,28)
        shape.verts[k:]=[pivot+ry(-s*spread)@(v-pivot) for v in shape.verts[k:]]
    points,faces,edges=fused(shape.verts,shape.faces,.0095)
    held,parts=[],[]
    for (s,side),pivot in zip(SIDES,pivots):
        away=points-np.array(pivot); axis=np.array((s*sin(spread),0,-cos(spread)))
        u=away@axis
        q=np.linalg.norm(away-u[:,None]*axis,axis=1)
        # The top of a joint follows the limb early. The hollow under it stays with the body longer.
        under=np.clip(away@np.array((-s*cos(spread),0,-sin(spread)))/.09,-1,1)
        w=step(*cover,u-tuck*under)*(1-step(*near,q))*step(-.02,.05,s*points[:,0])
        held.append((s,side,pivot,u,w))
    seam=np.clip(sum(4*w*(1-w) for *_,w in held),0,1)
    points=relax(points,edges,3,.35)
    points=relax(points,edges,14,.55*seam)
    base=rest(points); kept=1.
    for s,side,pivot,u,w in held:
        w=np.clip(relax(w,edges,14),0,1)
        w[w<.004]=0; w[w>.996]=1
        # Body, halfway bone, limb. Two small turns instead of one large turn, which could flip overhead.
        name,follow=('upper_arm',_sleeve_skin) if mat=='jacket' else ('thigh',_leg_skin)
        parts+=[(1-abs(2*w-1),{name+'_half'+side:1.}),(np.maximum(2*w-1,0),follow(u,side))]
        points=_fold(points,pivot,s*spread*w)
        kept=kept-np.minimum(2*w,1)
    g.skin(mat,points,faces,_mix((np.clip(kept,0,1),base),*parts))

def _head(g):
    g.use('head')
    g.lathe('skin',(0,0,0),[
        (1.456,.028,.045,-.043),(1.463,.046,.067,-.033),
        (1.480,.073,.084,-.024),(1.501,.094,.096,-.017),
        (1.535,.109,.107,-.011),(1.565,.117,.118,-.006),
        (1.594,.118,.122,-.001),(1.628,.117,.124),
        (1.663,.117,.122,.001),(1.698,.109,.11,.003),
        (1.734,.073,.075,.006),(1.748,.021,.031,.005)],44)
    # Bridge, tip, and lower lip
    g.lathe('skin',(0,-.115,1.552),[
        (-.012,.011,.013,-.001),(-.007,.017,.017,-.005),
        (.002,.019,.019,-.006),(.013,.015,.015,-.004),
        (.032,.010,.010),(.052,.006,.008,.002)],20)
    for s in [-1,1]:
        g.oval('shadow',(s*.010,-.132,1.546),(.0038,.0033,.0019),n=10)
    g.line('lip',(-.039,-.107,1.523),(0,-.130,1.493),(.039,-.107,1.523),(.001,.006))
    g.line('liner',(-.040,-.108,1.524),(0,-.134,1.502),(.040,-.108,1.524),(.001,.0028))
    for s in [-1,1]:
        g.use('head')
        g.oval('skin',(s*.114,-.001,1.556),(.022,.018,.035),ry(s*.2))
        g.oval('blush',(s*.123,-.012,1.556),(.011,.010,.022),ry(s*.22))
        g.oval('gold',(s*.124,-.016,1.535),.007)
        g.hose('gold',[(s*(.124+.012*cos(t)),-.014+.002*sin(t),1.516+.019*sin(t))
                     for t in [2*pi*j/24 for j in range(25)]],.0028)
        g.line('hair',(s*.018,-.126,1.627),(s*.054,-.125,1.651),
               (s*.086,-.087,1.629),(.0011,.0061))
        for i,(x,z) in enumerate(((.050,1.557),(.061,1.549),(.070,1.558),(.075,1.549))):
            y=-.006-.118*sqrt(1-(x/.117)**2)
            g.oval('shadow',(s*x,y+.001,z),.0019 if i%2 else .0024,n=9)
        g.use('eyes')
        rr=rz(s*.36)
        c=V((s*.048,-.112,1.594))
        g.oval('eye',c,(.030,.011,.0225),rr,24)
        eye=c+rr@V((-s*.003,-.008,0.))
        g.oval('iris',eye,(.016,.0053,.018),rr,24)
        g.oval('pupil',eye+rr@V((0,-.003,.0006)),(.0105,.004,.0135),rr)
        g.oval('glint',eye+rr@V((-.004,-.006,.007)),.0041,n=12)
        g.oval('glint',eye+rr@V((.004,-.006,-.006)),.00175,n=10)
        g.line('liner',c+rr@V((-s*.028,-.001,0)),
               c+rr@V((s*.002,-.019,.040)),
               c+rr@V((s*.036,-.002,.003)),(.0011,.0032))
    g.use('head')
    rng=random.Random(728)
    g.oval('hair',(0,.028,1.669),(.142,.141,.123),n=34)
    g.oval('hair',(0,.077,1.606),(.119,.099,.104),n=26)
    for i in range(23):
        a=i*2*pi/23
        x=.116*cos(a); y=.026+.115*sin(a)
        h=1.657-.055*sin(a)+rng.uniform(-.012,.012)
        g.oval(rng.choice(['hair','curl']),(x,y,h),(.036,.038,.053),ry(.4*cos(a)),14)
    # Side swept curls frame the face.
    for s in [-1,1]:
        g.oval('curl',(s*.112,-.040,1.639),(.022,.042,.062),rx(.3))
        path=[]
        for i in range(23):
            t=i/22
            path.append((s*(.108+.010*sin(t*2.2*pi)),-.067-.005*cos(t*2*pi),1.661-.102*t))
        g.hose('hair',path,[.001+.009*(1-i/23)**.7 for i in range(23)])
    for i in range(9):
        t=i/8
        g.oval('curl' if i%2 else 'hair',(-.095+.186*t,-.070-.030*sin(pi*t),1.680+.026*sin(pi*t)),
               (.039,.032,.049),ry(.8),18)
    g.oval('gold',(.017,.053,1.773),(.082,.077,.033),n=24)
    g.oval('hair',(.021,.061,1.842),(.105,.099,.094),n=24)
    for i in range(34):
        a=i*2.4
        u=(i+.5)/34*1.7-.70
        k=sqrt(1-u*u)
        g.oval(rng.choice(['curl','hair','curl','lightcurl']),
               (.021+.084*k*cos(a),.061+.081*k*sin(a),1.844+.077*u),
               rng.uniform(.027,.039),n=14)

def _clothes(g):
    g.use('pelvis')
    _garment(g,'pants',[(.842,.076,.055),(.856,.146,.095),(.904,.172,.118),(.962,.154,.108),(.997,.140,.100)],
        [(.180,.048,.048),(.213,.061,.058),(.223,.072,.064),(.244,.066,.063),(.26,.070,.07),(.325,.072,.075,.008),
         (.402,.073,.079,.004),(.45,.075,.080),(.496,.0745,.079),(.531,.0765,.081),(.607,.078,.084),(.716,.091,.091),
         (.832,.097,.11),(.916,.085,.093),(.958,.064,.065)],
        (.096,.93),.17,(-.03,.13),(.11,.18),0.,lambda p:{'pelvis':np.ones(len(p))})
    g.use('spine')
    g.lathe('rib',(0,0,0),[(.953,.153,.110),(.959,.163,.115),(.998,.164,.116),(1.012,.158,.111)])
    g.lathe('lining',(0,0,0),[(.968,.164,.116),(.975,.164,.116)])
    # Raglan shell with blended section at the rib cage.
    torso=[(.986,.151,.110),(.995,.179,.125),(1.028,.189,.136),(1.065,.184,.134),
           (1.135,.171,.13),(1.195,.177,.131,-.002),(1.26,.192,.138,-.008),
           (1.323,.205,.137,-.004),(1.365,.212,.119), (1.393,.207,.107),
           (1.411,.177,.099),(1.430,.109,.089),(1.431,.085,.077)]
    def chest(p):
        lift=step(.07,.19,abs(p[:,0]))*step(1.20,1.36,p[:,2])
        return _mix((1-lift,_torso_skin(p)),*((lift*(s*p[:,0]>0),{'clavicle'+k:1.}) for s,k in SIDES))
    _garment(g,'jacket',torso,[(.849,.049,.050),(.864,.063,.063),(.89,.069,.069),(.91,.066,.065),(.922,.071,.070),
         (.978,.074,.075),(1.028,.0755,.077),(1.067,.075,.076),(1.12,.0745,.077),(1.165,.080,.083),(1.248,.084,.087),
         (1.320,.090,.093),(1.359,.089,.092),(1.386,.080,.081),(1.407,.060,.064),(1.418,.028,.035)],
        (.208,1.365),1.0,(-.05,.085),(.11,.17),.04,chest,
        [((s*.125,.004,1.374),(.095,.088,.047),s*.13) for s in (1,-1)])
    weights=_rows(_torso_skin(np.array([(0,0,row[0]) for row in torso])))
    for dx,mat,size in [(0,'rib',.007),(.005,'lining',.0034),(-.005,'seam',.002)]:
        rings=[]
        for row in torso:
            a,b,c,off=(list(row)+[0])[:4]
            rings.append([(dx+size*cos(k*pi/4),off-c-.001+size*sin(k*pi/4),a) for k in range(8)])
        g.join(rings,mat,weights)
    for s in [-1,1]:
        g.line('seam',(s*.067,-.125,1.036),(s*.118,-.113,1.08),(s*.146,-.070,1.131),.0085,weights=_torso_skin)
        g.line('lining',(s*.067,-.129,1.039),(s*.118,-.117,1.083),(s*.146,-.074,1.134),.0026,weights=_torso_skin)
    g.use('chest')
    neck=[(1.390,.068,.064),(1.43,.063,.062),(1.45,.061,.061),(1.473,.060,.061),(1.49,.061,.062),(1.505,.063,.064),(1.52,.066,.066)]
    bend=step(1.43,1.52,[row[0] for row in neck])
    g.lathe('skin',(0,0,0),neck,weights=_rows({'chest':1-bend,'head':bend}))
    g.lathe('rib',(0,0,0),[(1.406,.097,.088),(1.43,.111,.095),(1.459,.108,.095),(1.463,.095,.081)])
    g.lathe('lining',(0,0,0),[(1.449,.110,.096),(1.454,.109,.096)])
    g.lathe('shirt',(0,0,0),[(1.44,.089,.09),(1.474,.086,.081),(1.48,.079,.073)])
    g.oval('gold',(0,-.140,1.336),(.010,.007,.022))
    # Embroidered sunrise badge
    c=V((.100,-.124,1.294))
    rr=rz(.38)
    for mat,y,r in [('rib',0,.036),('shirt',-.003,.032),('trim',-.005,.027)]:
        g.oval(mat,c+rr@V((0,y,0)),(r,.006,r),rr,24)
    g.oval('jacket',c+rr@V((0,-.011,.004)),(.014,.003,.014),rr)
    for j in range(2):
        g.hose('shirt',[c+rr@V((x,-.014,-.004-.006*j)) for x in [-.021+.006*j,.021-.006*j]],.0025)

def _refine(points,faces,*values):
    """Split every face into four and round the result, keeping its thickness."""
    n=len(points); size=np.array([len(f) for f in faces])
    corner=np.concatenate([np.array(f) for f in faces]); after=np.concatenate([np.roll(f,-1) for f in faces])
    face=np.repeat(np.arange(len(faces)),size)
    low,high=np.minimum(corner,after),np.maximum(corner,after)
    edges,edge=np.unique(low*n+high,return_inverse=True)
    ends=np.stack((edges//n,edges%n),1); degree=np.bincount(ends.ravel(),minlength=n)
    def add(where,what,count): return np.stack([np.bincount(where,column,count) for column in what.T],1)
    def split(v):
        middle=add(face,v[corner],len(faces))/size[:,None]
        half=(v[ends].sum(1)+add(edge,middle[face],len(edges)))/4
        around=add(corner,middle[face],n)/degree[:,None]
        beside=add(ends.ravel(),np.repeat(v[ends].mean(1),2,0),n)/degree[:,None]
        return (around+2*beside+v*(degree[:,None]-3))/degree[:,None],half,middle
    aim=2*points-split(points)[0]
    before=np.empty(len(corner),int); start=0
    for k in size: before[start:start+k]=edge[np.roll(np.arange(start,start+k),1)]; start+=k
    new=[tuple(f) for f in np.stack((corner,n+edge,n+len(edges)+face,n+before),1).tolist()]
    return np.concatenate(split(aim)),new,*(np.concatenate(split(v)) for v in values)

def _hand(g,s,side):
    """One continuous skin from hand.json. Knuckles bend inside the palm, above the web, as in a real hand."""
    points=np.array(HAND['points'])/10000.; faces=HAND['faces']; names=list(DIGITS)
    points[:,:2]*=1+.17*step(-.050,-.008,points[:,2])[:,None]  # A sturdier wrist fills the cuff.
    owns=np.zeros((len(points),len(names)))
    for f,digit in zip(faces,HAND['digits']):
        if digit>=0: owns[list(f),digit]=1
    along=[]; near=[]
    for joints,_ in DIGITS.values():
        best=np.full(len(points),9.); t=np.zeros(len(points)); far=0.
        for a,b in zip(joints,joints[1:]):
            a,d=np.array(a),np.array(b)-np.array(a); size=np.linalg.norm(d); d=d/size
            u=(points-a)@d
            if far: u=np.maximum(u,0)
            q=np.linalg.norm(points-a-np.clip(u,0 if far else -.02,size+.02)[:,None]*d,axis=1)
            closer=q<best
            best=np.where(closer,q,best); t=np.where(closer,far+u,t); far+=size
        near.append(np.maximum(best,.002)); along.append(t)
    # The thumb carries the soft mound at its root. The palm's edge follows whichever knuckles are nearest.
    thumb=names.index('thumb'); palm=owns.sum(1)==0
    mound=np.where(palm,step(-.004,.030,along[thumb])*(1-step(.012,.030,near[thumb])),owns[:,thumb]*step(-.012,.018,along[thumb]))
    share=np.array(near).T**-3.; share[:,thumb]=0
    share=np.where(palm[:,None],share,owns); share[:,thumb]=0
    share/=np.maximum(share.sum(1),1e-9)[:,None]
    amount=np.stack([share[:,i]*step(-.009,.016,along[i]) for i in range(len(names))],1)*(1-mound)[:,None]
    amount[:,thumb]=mound
    edges=np.array(sorted({tuple(sorted(e)) for f in faces for e in zip(f,f[1:]+f[:1])}))
    amount=np.clip(relax(amount,edges,2),0,1)
    bend=np.stack([step(sum(sizes[:k+1])-.0075,sum(sizes[:k+1])+.0075,along[i]) for i,sizes in
                   enumerate([[(V(b)-V(a)).length for a,b in zip(j,j[1:])] for j,_ in DIGITS.values()]) for k in (0,1)],1)
    points,faces,amount,bend=_refine(points,faces,amount,bend)
    amount=np.clip(amount,0,1); amount/=np.maximum(amount.sum(1),1)[:,None]; bend=np.clip(bend,0,1)
    points=points*(s,1,1)+(.208*s,0,.812)
    if s<0: faces=[f[::-1] for f in faces]
    # The wrist bends as skin does, and its top stays inside the cuff.
    cuff=step(.814,.838,points[:,2])
    parts=[(1-amount.sum(1),{'hand'+side:1-cuff,'forearm_twist'+side:cuff})]
    for i,name in enumerate(names):
        b,c=bend[:,2*i],bend[:,2*i+1]
        parts.append((amount[:,i],{name+side:1-b,name+'b'+side:b*(1-c),name+'c'+side:b*c}))
    g.skin('skin',points,faces,_mix(*parts))
    for name,(joints,_) in DIGITS.items():
        a,b=(V((s*q[0],q[1],q[2])) for q in joints[2:]); wide=.0080 if name=='thumb' else .0050 if name=='digit3' else .0061
        along_bone=(b-a).normalized(); up=V((s*.95,.10,.30)) if name=='thumb' else V((0,1,0))
        up=(up-along_bone*up.dot(along_bone)).normalized(); middle=a.lerp(b,.58)
        local=points-(.208*s,0,.812)-np.array(middle); near=np.linalg.norm(local-np.outer(local@np.array(up),up),axis=1)<.0032
        turn=Matrix((along_bone.cross(up),up,along_bone)).transposed()
        g.use(name+'c'+side)
        g.oval('nail',V((.208*s,0,.812))+middle+up*(float((local@np.array(up))[near].max())-.0010),(wide,.0021,wide*1.28),turn,n=16)

# A foot seen from above, from heel to toe as fractions of its length: inner edge, outer edge.
FOOT=((0,-.004,.004),(.02,-.052,.052),(.07,-.100,.100),(.15,-.126,.126),(.26,-.133,.138),(.40,-.130,.160),(.54,-.146,.186),
      (.68,-.176,.200),(.78,-.182,.191),(.86,-.170,.168),(.92,-.145,.128),(.965,-.107,.071),(.99,-.066,.016),(1,-.036,-.018))
HEEL,LENGTH,BALL=.068,.264,V((0,-.112,.018))
def _outline(n=52,grow=0.):
    """The foot's outline for a left shoe, evenly spaced and smooth, moved outward by grow."""
    ends=[(outer,t) for t,_,outer in FOOT]+[(inner,t) for t,inner,_ in reversed(FOOT)]
    path=np.array([(x*LENGTH,HEEL-LENGTH*t) for x,t in ends]); path=np.concatenate((path,path[:1]))
    far=np.concatenate(([0],np.cumsum(np.linalg.norm(np.diff(path,axis=0),axis=1))))
    fine=np.linspace(0,far[-1],400,endpoint=False); q=np.stack([np.interp(fine,far,path[:,k]) for k in (0,1)],1)
    for _ in range(140): q=q*.5+(np.roll(q,1,0)+np.roll(q,-1,0))*.25
    along=np.roll(q,-1,0)-np.roll(q,1,0); along/=np.linalg.norm(along,axis=1)[:,None]
    q=q+grow*np.stack((-along[:,1],along[:,0]),1)  # Heel to toe down the outside, so this points outward.
    return q[np.linspace(0,400,n,endpoint=False).astype(int)]
def _spring(y): return .011*step(-.120,-.200,y)  # The toe of a shoe curves up from the floor.
def _foot_skin(p,side):
    toe=step(-.094,-.130,p[:,1]); shin=.75*step(.092,.150,p[:,2])
    return {'foot'+side:(1-toe)*(1-shin),'toe'+side:toe,'shin'+side:(1-toe)*shin}

def _shoe(g,s,side):
    """A sneaker on its own last, so left and right differ. The sole flexes at the ball of the foot."""
    stations,inner,outer=np.array(FOOT).T
    line=lambda y:LENGTH*np.interp((HEEL-y)/LENGTH,stations,(inner+outer)/2)
    def add(mat,points,faces):
        points=np.array(points); weights=_foot_skin(points,side)
        if s<0: faces=[tuple(f)[::-1] for f in faces]
        g.skin(mat,points*(s,1,1)+(.096*s,0,0),faces,weights)
    def made(build):
        shape=Surface(); shape.use(''); build(shape)
        return np.array(shape.verts),shape.faces
    def band(mat,rows):
        rings=[]
        for z,grow,width in rows:
            q=_outline(grow=grow); q[:,0]=line(q[:,1])+(q[:,0]-line(q[:,1]))*width
            rings.append([V((x,y,z+_spring(y))) for x,y in q])
        add(mat,*made(lambda shape:shape.join(rings,mat)))
    band('sole',[(0,-.003,.03),(0,-.003,.4),(0,-.003,.8),(0,-.003,1),(.0025,.0005,1),(.0085,.0010,1),(.0095,-.004,1)])
    band('shirt',[(.0080,-.004,1),(.0085,.0002,1),(.0170,.0022,1),(.0255,.0014,1),(.0280,-.0010,1),(.0280,-.006,1)])
    band('seam',[(.0190,-.004,1),(.0190,.0026,1),(.0205,.0029,1),(.0220,.0024,1),(.0220,-.004,1)])
    size=.0036; top=((0,.050),(.10,.072),(.30,.090),(.42,.092),(.52,.0835),(.62,.0745),(.72,.0665),(.82,.0605),(.90,.0565),(.96,.0490),(1,.0390))
    def body(shape):
        rings=[]
        for u in (.012,.04,.08,.14,.22,.31,.40,.49,.58,.67,.75,.82,.88,.93,.965,.988):
            low,high=(LENGTH*np.interp(u,stations,edge) for edge in (inner,outer))
            c,w,h=(low+high)/2,(high-low)/2-.0025,np.interp(u,*zip(*top))-.020
            rings.append([V((c+w*np.sign(cos(q))*abs(cos(q))**.78,HEEL-LENGTH*u,.020+h*max(0.,sin(q))**.86)) for q in np.linspace(0,2*pi,36,endpoint=False)])
        shape.join(rings,'leather')
        shape.lathe('leather',(0,0,0),[(.030,.0350,.080,-.014),(.055,.0365,.077,-.013),(.075,.0370,.070,-.009),(.092,.0370,.0605,-.003),(.108,.0375,.0525,.003),(.124,.0385,.0475,.006),(.140,.0395,.0460,.007)],32)
    points,faces,edges=fused(*made(body),size)
    points=relax(points,edges,11)
    # Move nearby points onto each color's border so the edges are clean.
    across=points[:,0]-line(points[:,1])
    cap=points[:,1]+.146+6*across**2
    points[:,1]-=np.where(abs(cap)<.55*size,cap,0)
    gap=abs(across)-(.0165+.10*np.clip(points[:,1]+.115,0,1)); opening=(points[:,1]<-.012)&(points[:,2]>.05)
    points[:,0]-=np.where(opening&(abs(gap)<.55*size)&(cap>size),np.sign(across)*gap,0)
    middle=np.array([points[list(f)].mean(0) for f in faces]); across=middle[:,0]-line(middle[:,1])
    cap=middle[:,1]+.146+6*across**2; gap=abs(across)-(.0165+.10*np.clip(middle[:,1]+.115,0,1))
    points[:,2]+=_spring(points[:,1])
    add(['shirt' if c<0 else 'rib' if w<0 and -.122<q[1]<-.012 and q[2]>.05 else 'leather' for c,w,q in zip(cap,gap,middle)],points,faces)
    def on_top(x,y):
        near=(np.hypot(points[:,0]-x,points[:,1]-y)<.0065)&(points[:,2]>.045)
        return float(points[near,2].mean())
    # Trim covers the joins between the tongue, the sides and the toe cap.
    def trim(mat,edge,order,r):
        slot=np.digitize(order[edge],np.linspace(order[edge].min(),order[edge].max(),15))
        add(mat,*made(lambda shape:shape.hose(mat,[points[edge][slot==k].mean(0) for k in np.unique(slot)],r,7)))
    across=points[:,0]-line(points[:,1]); low=points[:,2]-_spring(points[:,1])
    gap=abs(across)-(.0165+.10*np.clip(points[:,1]+.115,0,1)); cap=points[:,1]+.146+6*across**2
    for sign in (1,-1): trim('leather',(abs(gap)<.0004)&(sign*across>0)&(points[:,1]>-.124)&(points[:,1]<-.012)&(low>.05)&(low<.134),points[:,1]+points[:,2],.0024)
    trim('shirt',(abs(cap)<.0004)&(low>.026),np.arctan2(across,low-.026),.0021)
    for i in range(5):
        y=-.111+i*.0165; c=line(y); wide=.0205+.10*(y+.115)
        path=[(c+wide*u,y+.004*u*u,on_top(c+wide*u,y+.004*u*u)+.0014) for u in np.linspace(-1,1,11)]
        add('shirt',*made(lambda shape:shape.hose('shirt',path,.0031,8)))
    add('seam',*made(lambda shape:shape.lathe('seam',(0,.007,0),[(.131,.0385,.0450),(.134,.0425,.0490),(.140,.0440,.0505),(.146,.0425,.0490),(.149,.0385,.0450)],32)))

def _limbs(g,s,side):
    x=.096*s
    leg=lambda p:_leg_skin(.93-p[:,2],side)
    g.use('thigh'+side)
    # Tailored outseam and pocket
    g.line('trim',(x+s*.074,0,.505),(x+s*.079,.006,.732),(x+s*.098,0,.869),.004,weights=leg)
    g.oval('trim',(x+s*.075,-.007,.701),(.024,.070,.086))
    g.oval('dark',(x+s*.080,-.007,.748),(.022,.070,.028))
    g.use('shin'+side)
    g.lathe('dark',(x,0,0),[(.17,.057,.057),(.178,.064,.062),(.208,.064,.062),(.215,.058,.055)])
    sock=[(.090,.032,.035),(.110,.032,.036,.002),(.130,.033,.036,.004),(.150,.034,.037,.003),(.170,.036,.038),(.205,.040,.041)]
    height=np.array([row[0] for row in sock]); turn=.75*step(.092,.150,height)+.25*step(.150,.180,height)  # As in _foot_skin.
    g.lathe('sock',(x,0,0),sock,weights=_rows({'foot'+side:1-turn,'shin'+side:turn}))
    _shoe(g,s,side)
    x=.208*s
    g.use('upper_arm'+side)
    for h,r in [(1.185,.083),(1.216,.085)]:
        g.lathe('lining',(x,0,0),[(h,r,r+.003),(h+.015,r+.001,r+.004)],weights=_rows(_sleeve_skin(1.365-np.array((h,h+.015)),side)))
    g.use('forearm_twist'+side)
    g.lathe('rib',(x,0,0),[(.850,.029,.025),(.834,.030,.026),(.828,.033,.029),(.829,.038,.034),(.836,.041,.037),(.854,.043,.040),(.869,.049,.048)])
    g.lathe('lining',(x,0,0),[(.851,.028,.024),(.8505,.039,.035),(.840,.0415,.0378),(.841,.0428,.0393),(.847,.0435,.0400),(.848,.0422,.0388),(.8515,.039,.035),(.852,.028,.024)])
    _hand(g,s,side)

SIDES=((1,'.L'),(-1,'.R'))
HAND=json.loads((Path(__file__).resolve().parent/'hand.json').read_text(encoding='utf-8'))
# Joints from knuckle to fingertip for a left hand, measured from the wrist, with each finger's radius.
DIGITS={'digit0':([(.0271,.0052,-.0827),(.0315,.0008,-.1223),(.0332,-.0035,-.1470),(.0347,-.0070,-.1702)],.0111),
        'digit1':([(.0080,.0059,-.0840),(.0089,.0058,-.1280),(.0095,.0007,-.1558),(.0098,-.0038,-.1797)],.0110),
        'digit2':([(-.0119,.0052,-.0816),(-.0139,.0048,-.1226),(-.0145,.0003,-.1489),(-.0152,-.0031,-.1714)],.0106),
        'digit3':([(-.0295,.0051,-.0774),(-.0344,.0027,-.1089),(-.0355,-.0001,-.1284),(-.0363,-.0019,-.1470)],.0090),
        'thumb':([(.0200,-.0070,-.0240),(.0442,-.0161,-.0456),(.0578,-.0256,-.0738),(.0710,-.0326,-.0962)],.0154)}
# Directions of the thumb's three parts beside a relaxed hand, then across a closed fist.
RESTING,THUMB=((.60,-.27,-.75),(.16,-.20,-.97),(-.02,-.10,-1.)),((.30,-.62,-.72),(-.30,-.72,-.62),(-.95,-.12,-.30))
SPLAY={name:atan2(j[1][0]-j[0][0],j[0][2]-j[1][2]) for name,(j,r) in DIGITS.items()}
def _skeleton():
    bones={}
    def bone(name,parent,src,end):
        bones[name]=(parent,V(src),V(end))
    bone('root',None,(0,0,0),(0,0,.20))
    bone('pelvis','root',(0,0,.93),(0,0,1.023))
    bone('spine','pelvis',(0,0,.93),(0,0,1.175))
    bone('chest','spine',(0,0,1.175),(0,0,1.493))
    bone('head','chest',(0,0,1.493),(0,0,1.728))
    bone('eyes','head',(0,0,1.594),(0,0,1.625))
    for s,k in SIDES:
        x=.096*s
        bone('thigh'+k,'pelvis',(x,0,.93),(x,0,.496))
        bone('shin'+k,'thigh'+k,(x,0,.496),(x,0,.084))
        bone('foot'+k,'shin'+k,(x,0,.084),(x,-.173,.084))
        bone('toe'+k,'foot'+k,(x,BALL.y,BALL.z),(x,-.190,BALL.z))
        x=.208*s
        bone('clavicle'+k,'chest',(s*.035,0,1.375),(x,0,1.365))
        bone('upper_arm'+k,'clavicle'+k,(x,0,1.365),(x,0,1.067))
        bone('forearm'+k,'upper_arm'+k,(x,0,1.067),(x,0,.812))
        bone('hand'+k,'forearm'+k,(x,0,.812),(x,0,.716))
        for name,(joints,_) in DIGITS.items():
            parent='hand'+k
            for part,a,b in zip(('','b','c'),joints,joints[1:]):
                bone(name+part+k,parent,*(V((x+s*q[0],q[1],.812+q[2])) for q in (a,b)))
                parent=name+part+k
        # Helpers spread a limb's roll along its skin. Constraints drive them, so they need no keys.
        bone('upper_arm_half'+k,'clavicle'+k,(x,0,1.365),(x,0,1.265))
        bone('upper_arm_root'+k,'clavicle'+k,(x,0,1.365),(x,0,1.067))
        bone('forearm_twist'+k,'forearm'+k,(x,0,1.067),(x,0,.812))
        x=.096*s
        bone('thigh_half'+k,'pelvis',(x,0,.93),(x,0,.83))
        bone('thigh_root'+k,'pelvis',(x,0,.93),(x,0,.496))
    return bones
ROLLED=('upper_arm','forearm','upper_arm_half','upper_arm_root','forearm_twist')
# The middle of each joint's range. Swings are measured from here, because a shortest turn is undefined
# in the opposite direction and these joints cannot point there.
MIDDLE=dict(upper_arm=(.75,-.45,-.48),thigh=(.15,-.70,-.70))
def _swing(name,s):
    x,y,z=MIDDLE[name]
    return (-Z).rotation_difference(V((s*x,y,z)))

def _helpers(rig):
    """Bones that carry only part of a joint's turn, which keeps shoulders, hips and wrists from wringing."""
    hidden=rig.data.collections.new('Helpers')
    hidden.is_visible=False
    rig.pose.bones['eyes']['bend_axis']=[0,0,0]
    for s,k in SIDES:
        for name,x in (('forearm',-1),('shin',1),('toe',-1),*((d+part,-1) for d in DIGITS if d!='thumb' for part in ('','b','c'))):
            rig.pose.bones[name+k]['bend_axis']=[x,0,0]  # For the pose test.
        for name in MIDDLE:
            for part in ('_half','_root'):
                b=rig.pose.bones[name+part+k]
                rest=b.bone.matrix_local.to_quaternion()
                swing=_swing(name,s)
                if part=='_half': swing=I.to_quaternion().slerp(swing,.5)
                b.rotation_mode='QUATERNION'
                b.rotation_quaternion=rest.inverted()@swing@rest
                follow=b.constraints.new('COPY_LOCATION'); follow.target,follow.subtarget=rig,name+k
                aim=b.constraints.new('DAMPED_TRACK'); aim.target,aim.subtarget,aim.head_tail=rig,name+k,1.
                aim.track_axis,aim.influence='TRACK_Y',.5 if part=='_half' else 1.
                hidden.assign(b.bone)
        b=rig.pose.bones['forearm_twist'+k]
        turn=b.constraints.new('COPY_ROTATION'); turn.target,turn.subtarget=rig,'hand'+k
        turn.target_space,turn.owner_space,turn.influence='LOCAL_OWNER_ORIENT','LOCAL',.5
        aim=b.constraints.new('DAMPED_TRACK'); aim.target,aim.subtarget,aim.track_axis=rig,'hand'+k,'TRACK_Y'
        hidden.assign(b.bone)

class Human(Keyed):
    def __init__(self,name='Mira',scene=None,palette=None):
        scene=scene or bpy.context.scene
        if scene!=bpy.context.scene: raise ValueError('Make the supplied scene active first.')
        self.scene=scene
        collection=bpy.data.collections.new(name+' • performer')
        scene.collection.children.link(collection)
        arm=bpy.data.armatures.new(name+' • skeleton')
        rig=self.rig=bpy.data.objects.new(name+' • rig',arm)
        collection.objects.link(rig)
        if bpy.context.object and bpy.context.object.mode!='OBJECT': bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.select_all(action='DESELECT')
        rig.select_set(True)
        bpy.context.view_layer.objects.active=rig
        bpy.ops.object.mode_set(mode='EDIT')
        self.joints=_skeleton()
        for n,(parent,a,b) in self.joints.items():
            bone=arm.edit_bones.new(n)
            bone.head=a; bone.tail=b
            if parent: bone.parent=arm.edit_bones[parent]
            bone.align_roll((X.cross(b-a) if abs((b-a).normalized().x)<.9 else Z).normalized())
            # A relaxed elbow points back, half a turn from the straight arm the sleeve is modeled on.
            if n[:-2] in ROLLED: bone.roll+=pi
            if parent and (self.joints[parent][2]-a).length<1e-5: bone.use_connect=True
            if n[:-2].endswith('_half'):  # Halfway between the resting limb and the middle of its range.
                half=I.to_quaternion().slerp(_swing(n[:-7],1 if n[-1]=='L' else -1),.5)
                bone.matrix=tf(a,half.to_matrix()@bone.matrix.to_3x3())
        bpy.ops.object.mode_set(mode='OBJECT')
        rig.data.display_type='STICK'
        rig.show_in_front=False
        self._rest(rig,self.joints,('root','pelvis','upper_arm.L','upper_arm.R'))
        for n in self.aim:
            if n[:-2] in ROLLED: self.aim[n]=self.aim[n]@ry(pi)
        g=Surface()
        _head(g); _clothes(g)
        for sign,side in SIDES: _limbs(g,sign,side)
        mesh=bpy.data.meshes.new(name+' • stitched wardrobe')
        mesh.from_pydata(g.verts,[],g.faces); mesh.update()
        obj=self.body=bpy.data.objects.new(name+' • skin and costume',mesh)
        collection.objects.link(obj)
        obj.parent=rig
        mats={}
        colors={**PALETTE,**(palette or {})}
        skin=colors['skin'].lstrip('#')  # Nails are a lighter, pinker version of any skin.
        colors.setdefault('nail',''.join(f'{round(lerp(int(skin[i:i+2],16),c,.38)):02x}' for i,c in ((0,244),(2,200),(4,168))))
        for key,hexcode in colors.items():
            mat=bpy.data.materials.new(name+' | '+key)
            if not mat.node_tree:
                mat.use_nodes=True
            bsdf=mat.node_tree.nodes.get('Principled BSDF')
            mat.diffuse_color=bsdf.inputs['Base Color'].default_value=color(hexcode.lstrip('#'))
            rough=.34 if key in ('gold','pupil','iris','glint') else .55 if key in ('skin','leather') else .72
            mat.roughness=bsdf.inputs['Roughness'].default_value=rough
            if key=='gold': bsdf.inputs['Metallic'].default_value=.66
            if key=='glint':
                bsdf.inputs['Emission Color'].default_value=(1,1,1,1)
                bsdf.inputs['Emission Strength'].default_value=.45
            mats[key]=len(mesh.materials); mesh.materials.append(mat)
        mesh.polygons.foreach_set('material_index',[mats[c] for c in g.ids])
        mesh.polygons.foreach_set('use_smooth',[True]*len(g.ids))
        for (joint,weight),vertices in g.groups.items():
            group=obj.vertex_groups.get(joint) or obj.vertex_groups.new(name=joint)
            group.add(vertices,weight,'REPLACE')
        for start,weights in g.skins:
            for joint,w in weights.items():
                group=obj.vertex_groups.get(joint) or obj.vertex_groups.new(name=joint)
                for i in np.flatnonzero(w>.003).tolist(): group.add((start+i,),float(w[i]),'REPLACE')
        _helpers(rig)
        mod=obj.modifiers.new('Fitted costume','ARMATURE')
        mod.object=rig; mod.use_deform_preserve_volume=True
        self.clamps=[]
        rig['Animation']='Whole-body IK baked to local bone transforms. Frames use meters and radians.'
        rig['Hands']='hand.L and hand.R start at the wrist and end at the knuckles.'
        rig['Feet']='foot.L and foot.R pivot at the ankle, 84 mm above the sole.'
        rig['Sole height']=.084
        self.pose(None)

    def pose(self,frame,hips=(0,0,.91),yaw=0.,left_foot=None,right_foot=None,
             left_hand=None,right_hand=None,look=None,foot_yaws=None,foot_pitch=(0.,0.),foot_roll=(0.,0.),
             hand_rot=(None,None),curl=(.46,.54),blink=0.,lean=.035,tilt=0.,
             twist=0.,hip_roll=0.,elbow_poles=(None,None),head_tilt=0.,head_nod=0.,
             wrist_follow=(0.,0.),shoulders=((0,0,0),(0,0,0)),
             spine_twist=None,spine_lean=None):
        """World-space feet at soles, hands at wrists. Optional pairs are (left, right).
        Rotations in radians. With frame=None apply without recording.
        """
        p=V(hips); ground=p.copy();ground.z=0.
        face=rz(yaw)
        pelvis=face@ry(hip_roll)
        spine=face@rz(.4*twist if spine_twist is None else spine_twist)@rx(.44*lean if spine_lean is None else spine_lean)@ry(.56*tilt+.2*hip_roll)
        chest=face@rz(twist)@rx(lean)@ry(tilt)
        rib=p+spine@(Z*.245)
        skull=rib+chest@(Z*.318)
        if look is None: head=face@rz(.6*twist)@rx(lean*.33)
        else:
            ray=face.transposed()@(V(look)-skull)-Z*.101
            az=clamp(atan2(ray.x,-ray.y)-twist,-1.20,1.20)
            el=clamp(atan2(ray.z,max(.0001,sqrt(ray.x**2+ray.y**2))),-.7,.6)
            head=face@rz(twist+az)@rx(-el)
        head=head@ry(head_tilt)@rx(head_nod)
        tr={'root':(ground,face),'pelvis':(p,pelvis),'spine':(p,spine),'chest':(rib,chest),'head':(skull,head),
            'eyes':(skull+head@(Z*.101),head@Matrix.Diagonal((1.,1.,1-clamp(blink)*.96)))}
        for idx,(s,k) in enumerate(SIDES):
            hip=p+pelvis@(X*(s*.096))
            base=rz(foot_yaws[idx] if foot_yaws is not None else yaw+s*.082)
            flat=base@rx(foot_pitch[idx]); roll=foot_roll[idx]
            rfoot=flat@rx(roll)
            foot=(left_foot,right_foot)[idx]
            if foot is None: foot=ground+face@(s*.124*X)
            # A positive roll lifts the heel over the ball while the toes stay flat. A negative one lifts the toes.
            pivot=(BALL if roll>0 else V((0,HEEL-.010,0)))-Z*.084
            ankle=V(foot)+Z*.084+flat@pivot-rfoot@pivot
            knee,target=solve_ik(hip,ankle,base@V((s*.092,-1,0)),.434,.412)
            if (target-ankle).length>.0001: self.clamps.append((frame,'foot'+k,(target-ankle).length))
            lat=base@X
            for key,a,b in [('thigh',hip,knee),('shin',knee,target)]:
                tr[key+k]=(a,basis(b-a,lat)@basis(-Z).transposed())
            tr['foot'+k]=(target,rfoot)
            tr['toe'+k]=(target+rfoot@(BALL-Z*.084),flat if roll>0 else rfoot)
            socket=V((s*.208,0,.19))+V(shoulders[idx])
            goal=(left_hand,right_hand)[idx]
            if goal is None: goal=rib+chest@socket+face@V((s*.082,-.117,-.507))
            goal=V(goal)
            # The collarbone lifts as the arm rises and slides forward in a long reach.
            away=chest.transposed()@(goal-rib)-socket
            far=away.length/.553; away=away/max(far*.553,.0001)
            lift=ease((away.z+.30)/1.25)
            socket+=V((-s*.040*lift,-.040*ease((far-.80)/.30)*max(0.,-away.y),.088*lift))
            shoulder=rib+chest@socket
            root=V((s*.035,0,.20))
            swing=V((s*.173,0,-.01)).rotation_difference(socket-root)
            tr['clavicle'+k]=(rib+chest@root,chest@swing.to_matrix())
            pole=elbow_poles[idx]
            if pole is None: pole=chest@V((s*.34,.80,-.66))
            elbow,wrist=solve_ik(shoulder,goal,pole,.298,.255)
            if (wrist-goal).length>.0001: self.clamps.append((frame,'hand'+k,(wrist-goal).length))
            # Both bones share the elbow's bend axis, also when the arm is straight.
            axis=V(pole).cross(wrist-shoulder).normalized()
            for key,a,b in [('upper_arm',shoulder,elbow),('forearm',elbow,wrist)]:
                tr[key+k]=(a,basis(b-a,axis)@basis(-Z).transposed())
            hand=hand_rot[idx]
            if hand is None:
                hand=basis(wrist-elbow,face@X)@basis(-Z).transposed()@rz(-s*RELAXED)
            elif wrist_follow[idx]>0:
                # Follow the arm's direction while keeping the requested palm roll.
                aim=hand@(-Z)
                guided=aim.lerp((wrist-elbow).normalized(),clamp(wrist_follow[idx]))
                if guided.length>.001:
                    hand=aim.rotation_difference(guided.normalized()).to_matrix()@hand
            tr['hand'+k]=(wrist,hand)
            grip=clamp(curl[idx])
            grip*=.42+.58*grip  # The first half of the range covers relaxed hands.
            for j,(name,(joints,_)) in enumerate(DIGITS.items()):
                at=[V((s*q[0],q[1],q[2])) for q in joints]
                point,turned=wrist+hand@at[0],hand
                # Spread fingers draw together as they close. The thumb swings across them.
                # A resting hand curls more toward the little finger. A fist closes them all.
                fold=[grip*(1+share*(1-grip)*(-.62,-.12,.24,.42,0)[j]) for share in (.5,1)]
                knuckle=fold[0]*(.62+.84*grip)  # Relaxed fingers bend mostly at their middle joints.
                turns=(rz(s*grip**2*(-.13,0,.10,.24,0)[j])@ry(s*SPLAY[name]*grip)@rx(-knuckle),rx(-fold[1]*1.78),rx(-fold[1]*1.12))
                for i,(part,a,b) in enumerate(zip(('','b','c'),at,at[1:])):
                    if name=='thumb':
                        rest,closed=((b-a).rotation_difference(V((s*q[i][0],*q[i][1:]))) for q in (RESTING,THUMB))
                        at_rest=I.to_quaternion().slerp(rest,clamp(grip/.4))
                        turned=hand@at_rest.slerp(closed,clamp((grip-.4)/.6)).to_matrix()
                    else: turned=turned@turns[i]
                    tr[name+part+k]=(point,turned)
                    point=point+turned@(b-a)
        self._apply(frame,tr)
        return tr

def walk(start,end,u,steps=None,end_yaw=None):
    """Return pose kwargs for an alternating gait. Call per frame, u from 0 to 1."""
    start,end=V(start),V(end)
    delta=end-start
    n=max(2,steps or (round(delta.length/.34)+1))
    if delta.length/(n-1)>.42: raise ValueError('Increase the number of steps to keep the feet within reach.')
    yaw=atan2(delta.x,-delta.y)
    end_yaw=yaw if end_yaw is None else end_yaw
    turn=(end_yaw-yaw+pi)%(2*pi)-pi
    t=clamp(u)*n
    k=min(int(t),n-1); phase=t-k
    weight=sin(pi*phase)
    # Steps shorten into a turn, so the last ones land under the hips.
    power=max(3,n-1); short=clamp(power*(1-delta.length/(n-1)/.42),0.,.55*clamp(abs(turn)/1.1))/power
    def on_path(x):
        v=clamp(x/(n-1))
        return start+delta*((v-short*v**power)/(1-short))
    def placement(i,s):
        angle=yaw+turn*(1. if i>=n-2 else .4 if i==n-3 and i>=0 else 0.)
        return on_path(i+1)+rz(angle)@(X*(s*.112)),angle+s*.087
    soles=[]; toe=[]; angle=[]; roll=[]
    # The heel lands first and the foot leaves the floor from its toes. Short closing steps stay flatter.
    stride=clamp(delta.length/(n-1)/.34)
    push=lambda step: .44*stride if 0<step<n else 0.
    land=lambda step: .25*stride if 0<=step<n-1 else 0.
    for i,(s,side) in enumerate(SIDES):
        j=k if i==k%2 else k-1
        a,az=placement(j-2,s)
        b,bz=placement(j,s)
        moving=i==k%2
        f=ease(phase) if moving else 1.
        # The toes trail just after they leave the floor. The foot rises only enough for them to clear it.
        droop=(.12+.80*push(k))*ease(phase/.30)*(1-ease((phase-.26)/.42)) if moving else 0.
        lift=.196*sin(droop)-.073*(1-cos(droop))+.026*weight**1.3 if moving else 0.
        # A turning step swings around the standing foot, which then turns with the hips.
        around=rz(lerp(az,bz,f))@X*(s*.040*abs(bz-az)*weight) if moving else V((0,0,0))
        soles.append(lerp(a,b,f)+Z*lift+around)
        angle.append(lerp(az,bz,ease((phase-.15)/.85)) if moving else bz)
        toe.append(droop)
        roll.append(push(k)*(1-ease(phase/.30))-land(k)*ease((phase-.5)/.42) if moving else
                    push(k+1)*ease((phase-.56)/.44)-land(k-1)*(1-ease(phase/.20)))
    # Constant speed through the body of the walk. Ease in and settle.
    along=t-.5
    if t<1: along=.5*t*t
    if t>n-1: along=(n-1)-.5*(n-t)**2
    if t>n-2: along+=.25*clamp(abs(turn)/1.1)*sin(pi*(t-n+2)/2)**2  # Weight moves over the turned foot first.
    fade=ease(t)*ease(n-t)
    travel_yaw=yaw+turn*ease((t-(n-2.25))/2.25)
    sway=-.035*sin(pi*t)
    hips=on_path(along)+rz(travel_yaw)@(X*sway)+Z*(.908-.006*fade+.013*weight**2*fade)
    swing=cos(pi*t)*fade
    params=dict(hips=hips,yaw=travel_yaw,left_foot=soles[0],right_foot=soles[1],
                foot_yaws=angle,foot_pitch=toe,foot_roll=roll,lean=.040+.046*fade,
                twist=.105*swing,hip_roll=.045*sin(pi*t),tilt=.036*sin(pi*t))
    # Palm targets follow shoulder counter-rotation and relaxed elbows.
    for i,(s,side) in enumerate(SIDES):
        ahead=s*swing
        params[('left_hand','right_hand')[i]]=hips+rz(travel_yaw)@V((s*.292-sway*.6,-.088-.190*ahead,-.064+.060*max(0.,ahead)**2))
    return params

def reach(pose,side,point,amount,rotation=None,grip=0.):
    """Blend an existing walking or resting wrist target toward a prop."""
    if side not in ('left','right'): raise ValueError('Choose left or right.')
    a=clamp(amount)
    idx=0 if side=='left' else 1
    out=dict(pose)
    s=(1,-1)[idx]; key=side+'_hand'
    start=pose.get(key,V(pose.get('hips',(0,0,.91)))+rz(pose.get('yaw',0.))@V((s*.29,-.127,-.058)))
    out[key]=lerp(V(start),V(point),a)
    curls=list(pose.get('curl',(.56,.56)))
    curls[idx]=lerp(curls[idx],grip,a)
    out['curl']=curls
    if rotation is not None:
        pair=list(pose.get('hand_rot',(None,None)))
        start=pair[idx] or rz(pose.get('yaw',0.)-s*RELAXED)
        pair[idx]=start.to_quaternion().slerp(rotation.to_quaternion(),a).to_matrix()
        out['hand_rot']=pair
    return out

def wave(pose,side,amount,phase,size=1.):
    """Blend a friendly open-palm wave into pose, phase in cycles. Lower size for a smaller swing."""
    s=1 if side=='left' else -1
    val=sin(phase*2*pi)
    p=V(pose.get('hips',(0,0,.91)))
    yaw=pose.get('yaw',0.)
    rot=rz(yaw)
    k=clamp(amount)
    target=p+rot@V((s*(.464+.080*size*val),-.294,.681+.016*size*cos(phase*4*pi)))
    out=reach(pose,side,target,k,grip=.10+.08*size*sin(phase*2*pi-1.9))
    key=side+'_hand'
    out[key]+=rot@V((s*.106,-.186,0))*sin(k*pi)
    angles=list(pose.get('hand_rot',(None,None)))
    i=0 if side=='left' else 1
    # Open outward from the wrist, then let the fingertips trail the forearm.
    angles[i]=rot@ry(-s*k*(pi-.05-.40*size*sin(2*pi*phase-.85)))@rx(-.32*sin(pi*k)-.10*k)@rz(-s*(1-k)*RELAXED)
    out['hand_rot']=angles
    follow=list(pose.get('wrist_follow',(0.,0.)))
    follow[i]=.88-.56*k
    out['wrist_follow']=follow
    poles=list(pose.get('elbow_poles',(None,None)))
    poles[i]=rot@V((s*(.34-.12*k),.80-.62*k,-.66-.34*k))
    out['elbow_poles']=poles
    return out

def demo(scene):
    """Five-second walk, turn and wave. Adds no cameras, lights, or scenery."""
    scene.frame_start=1; scene.frame_end=120
    scene.render.fps=24; scene.render.fps_base=1.
    actor=Human('Mira',scene)
    for frame in range(1,121):
        t=(frame-1)/24
        # The shot opens in the middle of a step.
        u=clamp((t+.33)/2.83)
        p=walk((-1.40,.61,0),(.095,-.17,0),u,steps=6,end_yaw=.04)
        stop=ease((t-2.12)/.64)
        action=ease((t-2.20)/.57)*(1-ease((t-3.92)/.62))
        p['hips']+=V((-.030*stop,.012*stop,.016*stop+.003*sin(4*t)))
        p['twist']-=action*.090
        p['tilt']-=action*.080
        p['right_hand']+=V((-.015*stop,-.020*stop,.008*sin(4*t)*stop))
        p=wave(p,'left',action,(t-2.77)*1.58,size=1-.45*ease((t-3.0)/.9))
        # The arm drops close to the body, swings a little past the hip and settles.
        falling=ease((t-3.9)/.2)
        p['left_hand']+=V((-.05,.11,0))*falling*sin(pi*action)+V((0,.050,.006))*falling*exp(-((t-4.52)/.13)**2)-V((0,.018,0))*exp(-((t-4.80)/.12)**2)
        p['look']=lerp(V((3,-2.,1.52)),V((0,-5,1.65)),ease((t-1.1)/.72))
        p['head_tilt']=-.112*action+.017*sin(5*t)
        p['head_nod']=.126*exp(-((t-2.56)/.125)**2)-.042*action+.033*sin(t*3)
        p['blink']=sum(exp(-((t-b)/.052)**2) for b in (.8,1.73,2.51,4.4))
        actor.pose(frame,**p)
    return actor.finish()
