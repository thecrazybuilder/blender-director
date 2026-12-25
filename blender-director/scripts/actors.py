"""Procedural, skinned Blender performer. Z up, faces -Y, meters, radians.
Call Human().pose(...) or demo(bpy.context.scene) from a Blender script.
"""
import bpy
import numpy as np
from mathutils import Matrix, Vector
from math import sin, cos, pi, sqrt, exp, atan2, acos
import random
V = Vector
X,Y,Z = (V(s) for s in ((1,0,0),(0,1,0),(0,0,1)))
I = Matrix.Identity(3)
def rx(x): return Matrix.Rotation(x,3,'X')
def ry(y): return Matrix.Rotation(y,3,'Y')
def rz(z): return Matrix.Rotation(z,3,'Z')
def clamp(u, low=0., high=1.): return min(high,max(low,u))
def ease(t):
    t=clamp(t)
    return t*t*(3.-2.*t)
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

def solve_ik(start,goal,pole,a,b):
    """Two rigid segments. Pole is a bend direction. Returns joint, reachable goal."""
    start=V(start)
    delta=V(goal)-start
    axis=delta.normalized() if delta.length>.000001 else -Z
    d=clamp(delta.length,abs(a-b)+.0001,a+b-.0001)
    h=(d*d+a*a-b*b)/(2*d)
    side=V(pole)-axis*V(pole).dot(axis)
    if side.length<.0001: side=axis.orthogonal()
    joint=start+axis*h+side.normalized()*sqrt(max(a*a-h*h,0.))
    return joint,start+axis*d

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
        """Add a finished mesh with {bone: weight per vertex}."""
        k=len(self.verts)
        self.verts.extend(map(V,points.tolist()))
        self.faces.extend(tuple(k+i for i in f) for f in faces)
        self.ids.extend([mat]*len(faces))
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

def _union(g,size):
    """Fuse overlapping closed shapes into one even skin. Returns points, faces and edges."""
    mesh=bpy.data.meshes.new('Union')
    mesh.from_pydata(g.verts,[],g.faces)
    ob=bpy.data.objects.new('Union',mesh)
    bpy.context.scene.collection.objects.link(ob)
    mod=ob.modifiers.new('Union','REMESH')
    mod.mode,mod.voxel_size='VOXEL',size
    even=ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    made=even.to_mesh()
    points=np.empty(len(made.vertices)*3); made.vertices.foreach_get('co',points)
    edges=np.empty(len(made.edges)*2,int); made.edges.foreach_get('vertices',edges)
    faces=[tuple(f.vertices) for f in made.polygons]
    even.to_mesh_clear()
    bpy.data.objects.remove(ob); bpy.data.meshes.remove(mesh)
    return points.reshape(-1,3),faces,edges.reshape(-1,2)
def _relax(values,edges,rounds,amount=.5):
    """Average each vertex with its neighbors."""
    n=len(values); flat=values.reshape(n,-1).copy(); a,b=edges.T
    count=np.maximum(np.bincount(a,minlength=n)+np.bincount(b,minlength=n),1)
    amount=np.broadcast_to(amount,n)
    for _ in range(rounds):
        for j in range(flat.shape[1]):
            near=np.bincount(a,flat[b,j],n)+np.bincount(b,flat[a,j],n)
            flat[:,j]+=amount*(near/count-flat[:,j])
    return flat.reshape(values.shape)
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
    points,faces,edges=_union(shape,.0095)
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
    points=_relax(points,edges,3,.35)
    points=_relax(points,edges,14,.55*seam)
    base=rest(points); kept=1.
    for s,side,pivot,u,w in held:
        w=np.clip(_relax(w,edges,14),0,1)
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

def _hand(g,s,side):
    """Palm, fingers and thumb as one skin, modeled open and slightly spread."""
    wrist=V((.208*s,0,.812))
    shape=Surface(); shape.use('')
    shape.lathe('skin',wrist,[(-.099,.030,.0125),(-.094,.0385,.0165),(-.080,.0425,.0195,-.001),(-.060,.0415,.0215,-.001),
        (-.038,.0360,.0220),(-.016,.0295,.0225),(.002,.0275,.0230),(.013,.0262,.0222),(.022,.0215,.0185),(.028,.0135,.0120),(.031,.0040,.0035)],28)
    shape.oval('skin',wrist+V((s*.022,-.010,-.046)),(.0165,.0150,.030),ry(-.42*s))
    shape.oval('skin',wrist+V((-s*.024,-.007,-.056)),(.0135,.0135,.030))
    chains=[(name,[wrist+V((s*q[0],q[1],q[2])) for q in joints],r) for name,(joints,r) in DIGITS.items()]
    for name,joints,r in chains:
        path=[]; radii=[]
        start=joints[0]+(joints[0]-joints[1])*(.0 if name=='thumb' else .32)
        spine=[start,*joints]
        lengths=[0.]
        for a,b in zip(spine,spine[1:]): lengths.append(lengths[-1]+(b-a).length)
        for i in range(23):
            d=lengths[-1]*i/22
            k=min(sum(d>=l for l in lengths[1:]),len(spine)-2)
            path.append(lerp(spine[k],spine[k+1],(d-lengths[k])/(lengths[k+1]-lengths[k])))
            # A touch wider at each joint, narrower toward the tip.
            swell=sum(exp(-((d-l)/.0055)**2) for l in lengths[1:-1])
            radii.append(r*(1.01-.18*i/22+.060*swell))
        shape.hose('skin',path,radii,14)
        shape.oval('skin',path[-1],radii[-1]*1.0,n=14)
    points,faces,edges=_union(shape,.0029)
    points=_relax(points,edges,4,.5)
    near=[]; along=[]
    for name,joints,r in chains:
        best=np.full(len(points),9.); t=np.zeros(len(points)); far=0.
        for a,b in zip(joints,joints[1:]):
            a,d=np.array(a),np.array(b-a); size=np.linalg.norm(d); d=d/size
            u=(points-a)@d
            if far: u=np.maximum(u,0)
            q=np.linalg.norm(points-a-np.minimum(u,size+.02)[:,None]*d,axis=1)
            closer=q<best
            best=np.where(closer,q,best); t=np.where(closer,far+u,t); far+=size
        near.append(best/r); along.append(t)
    own=np.argmin(near,0)
    parts=[]; palm=np.ones(len(points))
    for i,(name,joints,r) in enumerate(chains):
        thumb=name=='thumb'
        w=(own==i)*step(*((-.004,.022) if thumb else (-.006,.009)),along[i])*(1-step(1.25,2.1,near[i]))
        w=np.clip(_relax(w,edges,5),0,1); w[w<.01]=0
        one=(joints[1]-joints[0]).length; two=one+(joints[2]-joints[1]).length
        b,c=step(one-.007,one+.007,along[i]),step(two-.006,two+.006,along[i])
        parts.append((w,{name+side:1-b,name+'b'+side:b*(1-c),name+'c'+side:b*c}))
        palm=palm-w
    total=np.maximum(1-palm,1)  # Neighboring fingers can share a little skin at the web.
    g.skin('skin',points,faces,_mix((np.clip(palm,0,1),{'hand'+side:1.}),*((w/total,v) for w,v in parts)))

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
    g.lathe('sock',(x,0,0),[(.065,.052,.052),(.142,.052,.051),(.193,.051,.05)])
    g.lathe('seam',(x,0,0),[(.15,.052,.052),(.161,.052,.052)])
    g.use('foot'+side)
    g.lathe('sole',(x,0,0),[(.000,.059,.119,-.061),(.005,.064,.129,-.063),(.015,.068,.135,-.063),(.026,.068,.136,-.063)])
    g.lathe('shirt',(x,0,0),[(.018,.067,.135,-.063),(.024,.069,.137,-.063),(.041,.068,.135,-.063),(.046,.066,.133,-.063)])
    g.lathe('leather',(x,0,0),[(.04,.064,.130,-.062),(.058,.063,.126,-.061),(.075,.062,.115,-.053),(.092,.062,.091,-.034),(.116,.061,.074,-.016),(.137,.059,.063,-.005),(.141,.053,.059,-.003)])
    g.oval('shirt',(x,-.131,.055),(.055,.064,.031))
    for i in range(4):
        y=-.122+i*.016;z=.085+i*.011
        g.line('shirt',(x-.031,y,z-.006),(x,y-.012,z+.008),(x+.031,y,z-.006),.0036)
    g.oval('jacket',(x+s*.057,-.024,.086),(.007,.023,.023),n=14)
    x=.208*s
    g.use('upper_arm'+side)
    for h,r in [(1.185,.083),(1.216,.085)]:
        g.lathe('lining',(x,0,0),[(h,r,r+.003),(h+.015,r+.001,r+.004)],weights=_rows(_sleeve_skin(1.365-np.array((h,h+.015)),side)))
    g.use('forearm_twist'+side)
    g.lathe('rib',(x,0,0),[(.812,.039,.039),(.82,.050,.049),(.858,.051,.052),(.869,.049,.049)])
    g.lathe('lining',(x,0,0),[(.832,.051,.051),(.840,.052,.051)])
    _hand(g,s,side)

SIDES=((1,'.L'),(-1,'.R'))
def _finger(u,base,length,spread):
    side=(spread,-.05); down=sqrt(1-spread**2-.05**2)
    return [(u+side[0]*d,side[1]*d,base-down*d) for d in (0.,.43*length,.72*length,length)]
# Joints from knuckle to fingertip for a left hand, measured from the wrist, with each finger's radius.
DIGITS={'digit0':(_finger(.0308,-.0900,.071,.16),.0095),
        'digit1':(_finger(.0104,-.0935,.079,.05),.0098),
        'digit2':(_finger(-.0102,-.0915,.073,-.06),.0095),
        'digit3':(_finger(-.0296,-.0850,.057,-.17),.0086),
        'thumb':([(.021,-.011,-.030),(.0445,-.019,-.060),(.0585,-.024,-.0855),(.0670,-.0275,-.1055)],.0118)}
# Directions of the thumb's three parts when it lies across a closed fist.
THUMB=((.30,-.62,-.72),(-.30,-.72,-.62),(-.95,-.12,-.30))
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
    for s,k in SIDES:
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

class Human:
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
        self.rest={n:b.matrix_local.copy() for n,b in arm.bones.items()}
        self.aim={n:m.to_3x3()@ry(pi) if n[:-2] in ROLLED else m.to_3x3() for n,m in self.rest.items()}
        self.local_inv={n:m.inverted()@(self.rest[self.joints[n][0]] if self.joints[n][0] else Matrix.Identity(4))
                         for n,m in self.rest.items()}
        g=Surface()
        _head(g); _clothes(g)
        for sign,side in SIDES: _limbs(g,sign,side)
        mesh=bpy.data.meshes.new(name+' • stitched wardrobe')
        mesh.from_pydata(g.verts,[],g.faces); mesh.update()
        obj=self.body=bpy.data.objects.new(name+' • skin and costume',mesh)
        collection.objects.link(obj)
        obj.parent=rig
        mats={}
        for key,hexcode in {**PALETTE,**(palette or {})}.items():
            mat=bpy.data.materials.new(name+' | '+key)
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
        self.previous={}; self.clamps=[]
        rig['Animation']='Whole-body IK baked to local bone transforms. Frames use meters and radians.'
        rig['Hands']='hand.L and hand.R start at the wrist and end at the knuckles.'
        rig['Feet']='foot.L and foot.R pivot at the ankle, 84 mm above the sole.'
        rig['Sole height']=.084
        self.pose(None)

    def pose(self,frame,hips=(0,0,.91),yaw=0.,left_foot=None,right_foot=None,
             left_hand=None,right_hand=None,look=None,foot_yaws=None,foot_pitch=(0.,0.),
             hand_rot=(None,None),curl=(.56,.56),blink=0.,lean=.035,tilt=0.,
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
            rfoot=base@rx(foot_pitch[idx])
            foot=(left_foot,right_foot)[idx]
            if foot is None: foot=ground+face@(s*.124*X)
            ankle=V(foot)+Z*.084
            knee,target=solve_ik(hip,ankle,base@V((s*.092,-1,0)),.434,.412)
            if (target-ankle).length>.0001: self.clamps.append((frame,'foot'+k,(target-ankle).length))
            lat=base@X
            for key,a,b in [('thigh',hip,knee),('shin',knee,target)]:
                tr[key+k]=(a,basis(b-a,lat)@basis(-Z).transposed())
            tr['foot'+k]=(target,rfoot)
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
            if pole is None: pole=chest@V((s*.54,.74,-.66))
            elbow,wrist=solve_ik(shoulder,goal,pole,.298,.255)
            if (wrist-goal).length>.0001: self.clamps.append((frame,'hand'+k,(wrist-goal).length))
            # Both bones share the elbow's bend axis, also when the arm is straight.
            axis=V(pole).cross(wrist-shoulder).normalized()
            for key,a,b in [('upper_arm',shoulder,elbow),('forearm',elbow,wrist)]:
                tr[key+k]=(a,basis(b-a,axis)@basis(-Z).transposed())
            hand=hand_rot[idx]
            if hand is None:
                hand=basis(wrist-elbow,face@X)@basis(-Z).transposed()@rz(-s*1.26)
            elif wrist_follow[idx]>0:
                # Follow the arm's direction while keeping the requested palm roll.
                aim=hand@(-Z)
                guided=aim.lerp((wrist-elbow).normalized(),clamp(wrist_follow[idx]))
                if guided.length>.001:
                    hand=aim.rotation_difference(guided.normalized()).to_matrix()@hand
            tr['hand'+k]=(wrist,hand)
            grip=clamp(curl[idx])
            grip*=.55+.45*grip  # The first half of the range covers relaxed hands.
            for j,(name,(joints,_)) in enumerate(DIGITS.items()):
                at=[V((s*q[0],q[1],q[2])) for q in joints]
                point,turned=wrist+hand@at[0],hand
                # Spread fingers draw together as they close. The thumb swings across them.
                turns=(ry(s*SPLAY[name]*grip)@rx(-grip*(1.18+.05*j)),rx(-grip*(1.42+.03*j)),rx(-grip*.92))
                for i,(part,a,b) in enumerate(zip(('','b','c'),at,at[1:])):
                    if name=='thumb':
                        closed=(b-a).rotation_difference(V((s*THUMB[i][0],*THUMB[i][1:])))
                        turned=hand@I.to_quaternion().slerp(closed,grip).to_matrix()
                    else: turned=turned@turns[i]
                    tr[name+part+k]=(point,turned)
                    point=point+turned@(b-a)
        self._apply(frame,tr)
        return tr

    def _apply(self,frame,tr):
        world={}
        for key,(point,rotation) in tr.items():
            parent=self.joints[key][0]
            world[key]=tf(point,rotation@self.aim[key])
            local=world[parent].inverted()@world[key] if parent else world[key]
            m=self.local_inv[key]@local
            b=self.rig.pose.bones[key]
            q=m.to_quaternion()
            if key in self.previous and q.dot(self.previous[key])<0: q.negate()
            self.previous[key]=q
            b.rotation_mode='QUATERNION'; b.rotation_quaternion=q
            if key in ('root','pelvis','upper_arm.L','upper_arm.R'): b.location=m.to_translation()
            if key=='eyes': b.scale=m.to_scale()
            if frame is not None:
                b.keyframe_insert('rotation_quaternion',frame=frame,group=key)
                if key in ('root','pelvis','upper_arm.L','upper_arm.R'): b.keyframe_insert('location',frame=frame,group=key)
                if key=='eyes': b.keyframe_insert('scale',frame=frame,group=key)

    def finish(self):
        """Use linear interpolation for densely baked motion."""
        ad=self.rig.animation_data
        if ad and ad.action:
            for layer in ad.action.layers:
                for strip in layer.strips:
                    bag=strip.channelbag(ad.action_slot)
                    if bag:
                        for fc in bag.fcurves:
                            for pt in fc.keyframe_points: pt.interpolation='LINEAR'
                            fc.update()
        self.scene.frame_set(self.scene.frame_start)
        return self

def walk(start,end,u,steps=None,end_yaw=None):
    """Return pose kwargs for an alternating gait. Call per frame, u from 0 to 1."""
    start,end=V(start),V(end)
    delta=end-start
    n=max(2,steps or (round(delta.length/.305)+1))
    if delta.length/(n-1)>.38: raise ValueError('Increase the number of steps to keep the feet within reach.')
    yaw=atan2(delta.x,-delta.y)
    end_yaw=yaw if end_yaw is None else end_yaw
    turn=(end_yaw-yaw+pi)%(2*pi)-pi
    t=clamp(u)*n
    k=min(int(t),n-1); phase=t-k
    weight=sin(pi*phase)
    def on_path(x): return start+delta*clamp(x/(n-1))
    def placement(i,s):
        angle=yaw+(turn if i>=n-2 else 0)
        return on_path(i+1)+rz(angle)@(X*(s*.112)),angle+s*.087
    soles=[]; toe=[]; angle=[]
    for i,(s,side) in enumerate(SIDES):
        j=k if i==k%2 else k-1
        a,az=placement(j-2,s)
        b,bz=placement(j,s)
        f=ease(phase) if i==k%2 else 1.
        lift=.077*weight**1.45 if i==k%2 else 0.
        soles.append(lerp(a,b,f)+Z*lift)
        angle.append(lerp(az,bz,f))
        toe.append(.13*sin(2*pi*phase)*weight if i==k%2 else 0.)
    # Constant speed through the body of the walk. Ease in and settle.
    along=t-.5
    if t<1: along=.5*t*t
    if t>n-1: along=(n-1)-.5*(n-t)**2
    fade=ease(t)*ease(n-t)
    travel_yaw=yaw+turn*ease((t-(n-2.25))/2.25)
    sway=-.035*sin(pi*t)
    hips=on_path(along)+rz(travel_yaw)@(X*sway)+Z*(.908-.019*fade+.016*weight**2*fade)
    swing=cos(pi*t)*fade
    params=dict(hips=hips,yaw=travel_yaw,left_foot=soles[0],right_foot=soles[1],
                foot_yaws=angle,foot_pitch=toe,lean=.040+.046*fade,
                twist=.105*swing,hip_roll=.045*sin(pi*t),tilt=.036*sin(pi*t))
    # Palm targets follow shoulder counter-rotation and relaxed elbows.
    for i,(s,side) in enumerate(SIDES):
        reach=s*.178*swing
        params[('left_hand','right_hand')[i]]=hips+rz(travel_yaw)@V((s*.304,-.14-reach,-.053+.049*swing**2+.025*reach))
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
        start=pair[idx] or rz(pose.get('yaw',0.)-s*1.26)
        pair[idx]=start.to_quaternion().slerp(rotation.to_quaternion(),a).to_matrix()
        out['hand_rot']=pair
    return out

def wave(pose,side,amount,phase):
    """Blend a friendly open-palm wave into pose, phase in cycles."""
    s=1 if side=='left' else -1
    val=sin(phase*2*pi)
    p=V(pose.get('hips',(0,0,.91)))
    yaw=pose.get('yaw',0.)
    rot=rz(yaw)
    k=clamp(amount)
    target=p+rot@V((s*(.464+.061*val),-.294,.681+.025*cos(phase*4*pi)))
    out=reach(pose,side,target,k,grip=.02)
    key=side+'_hand'
    out[key]+=rot@V((s*.106,-.186,0))*sin(k*pi)
    angles=list(pose.get('hand_rot',(None,None)))
    i=0 if side=='left' else 1
    # Open outward from the wrist, then let the fingertips trail the forearm.
    angles[i]=rot@ry(-s*k*(pi+.36*sin(2*pi*phase-.57)))@rx(-.32*sin(pi*k)-.10*k)@rz(-s*(1-k)*1.26)
    out['hand_rot']=angles
    follow=list(pose.get('wrist_follow',(0.,0.)))
    follow[i]=.88-.56*k
    out['wrist_follow']=follow
    poles=list(pose.get('elbow_poles',(None,None)))
    poles[i]=rot@V((s*(.54-.32*k),.74-.56*k,-.66-.34*k))
    out['elbow_poles']=poles
    return out

def demo(scene):
    """Five-second walk, turn and wave. Adds no cameras, lights, or scenery."""
    scene.frame_start=1; scene.frame_end=120
    scene.render.fps=24; scene.render.fps_base=1.
    actor=Human('Mira',scene)
    for frame in range(1,121):
        t=(frame-1)/24
        u=clamp(t/2.5)
        p=walk((-.99,.40,0),(.095,-.17,0),u,steps=5,end_yaw=.04)
        stop=ease((t-2.12)/.64)
        action=ease((t-2.20)/.57)*(1-ease((t-4.06)/.65))
        p['hips']+=V((-.046*stop,.012*stop,.006*stop+.006*sin(4*t)))
        p['twist']-=action*.090
        p['tilt']-=action*.080
        p['right_hand']+=V((-.06*stop,-.035*stop,.013*sin(4*t)*stop))
        p=wave(p,'left',action,(t-2.77)*1.58)
        p['look']=lerp(V((3,-2.,1.52)),V((0,-5,1.65)),ease((t-1.1)/.72))
        p['head_tilt']=-.112*action+.017*sin(5*t)
        p['head_nod']=.126*exp(-((t-2.56)/.125)**2)-.042*action+.033*sin(t*3)
        p['blink']=sum(exp(-((t-b)/.052)**2) for b in (.8,1.73,2.51,4.4))
        actor.pose(frame,**p)
    return actor.finish()
