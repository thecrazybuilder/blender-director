"""Procedural, skinned Blender performer. Z up, faces -Y, meters, radians.
Call Human().pose(...) or demo(bpy.context.scene) from a Blender script.
"""
import bpy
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
        self.verts=[]; self.faces=[]; self.ids=[]; self.groups={}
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
    def hose(self,mat,path,r,n=9):
        p=[V(q) for q in path]
        rings=[]; x=None
        for i,c in enumerate(p):
            tangent=(p[min(i+1,len(p)-1)]-p[max(i-1,0)]).normalized()
            x=tangent.orthogonal().normalized() if x is None else (x-tangent*x.dot(tangent)).normalized()
            y=tangent.cross(x)
            rad=r[i] if isinstance(r,(list,tuple)) else r
            rings.append([c+(x*cos(j*2*pi/n)+y*sin(j*2*pi/n))*rad for j in range(n)])
        self.join(rings,mat)
    def line(self,mat,p1,p2,p3,r,n=12):
        p1,p2,p3=V(p1),V(p2),V(p3)
        path=[]; radii=[]
        for i in range(n+1):
            t=i/n
            path.append(p1*(1-t)**2+p2*(2*t*(1-t))+p3*t*t)
            radii.append(r if isinstance(r,(float,int)) else lerp(r[0],r[1],sin(pi*t)**.6))
        self.hose(mat,path,radii)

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
    g.lathe('pants',(0,0,0),[(.842,.076,.055),(.856,.146,.095),(.904,.172,.118),
            (.962,.154,.108),(.997,.140,.100)])
    g.use('spine')
    g.lathe('rib',(0,0,0),[(.953,.153,.110),(.959,.163,.115),(.998,.164,.116),(1.012,.158,.111)])
    g.lathe('lining',(0,0,0),[(.968,.164,.116),(.975,.164,.116)])
    # Raglan shell with blended section at the rib cage.
    torso=[(.986,.151,.110),(.995,.179,.125),(1.028,.189,.136),(1.065,.184,.134),
           (1.135,.171,.13),(1.195,.177,.131,-.002),(1.26,.192,.138,-.008),
           (1.323,.205,.137,-.004),(1.365,.212,.119), (1.393,.207,.107),
           (1.411,.177,.099),(1.430,.109,.089),(1.431,.085,.077)]
    weights=['spine']*4+[{'spine':.8,'chest':.2},{'spine':.35,'chest':.65}]+['chest']*7
    g.lathe('jacket',(0,0,0),torso,36,weights=weights)
    for dx,mat,size in [(0,'rib',.007),(.005,'lining',.0034),(-.005,'seam',.002)]:
        rings=[]
        for row in torso:
            a,b,c,off=(list(row)+[0])[:4]
            rings.append([(dx+size*cos(k*pi/4),off-c-.001+size*sin(k*pi/4),a) for k in range(8)])
        g.join(rings,mat,weights)
    for s in [-1,1]:
        g.line('seam',(s*.067,-.125,1.036),(s*.118,-.113,1.08),(s*.146,-.070,1.131),.0085)
        g.line('lining',(s*.067,-.129,1.039),(s*.118,-.117,1.083),(s*.146,-.074,1.134),.0026)
    g.use('chest')
    g.lathe('skin',(0,0,0),[(1.390,.068,.064),(1.473,.060,.061),(1.52,.066,.066)])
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

def _limbs(g,s,side):
    x=.096*s
    g.use('thigh'+side)
    g.lathe('pants',(x,0,0),[(.46,.065,.074),(.49,.075,.078),(.531,.075,.081),(.552,.082,.085),
               (.607,.078,.084),(.716,.091,.091),(.832,.097,.11),(.916,.085,.093),(.958,.064,.065)])
    g.oval('pants',(x,0,.496),(.073,.077,.077))
    # Tailored outseam and pocket
    g.line('trim',(x+s*.074,0,.505),(x+s*.079,.006,.732),(x+s*.098,0,.869),.004)
    g.oval('trim',(x+s*.075,-.007,.701),(.024,.070,.086))
    g.oval('dark',(x+s*.080,-.007,.748),(.022,.070,.028))
    g.use('shin'+side)
    g.lathe('pants',(x,0,0),[(.180,.048,.048),(.213,.061,.058),(.223,.072,.064),(.244,.065,.062),
            (.26,.070,.07),(.325,.072,.075,.008),(.402,.073,.079),(.45,.078,.082),(.496,.069,.077),(.522,.063,.064)])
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
    g.lathe('jacket',(x,0,0),[(1.046,.058,.059),(1.064,.074,.074),(1.091,.076,.080),
           (1.12,.070,.074),(1.165,.080,.083),(1.248,.084,.087),(1.320,.092,.095),
           (1.359,.090,.093),(1.386,.080,.081),(1.407,.060,.064),(1.418,.028,.035)])
    for h,r in [(1.185,.083),(1.216,.085)]:
        g.lathe('lining',(x,0,0),[(h,r,r+.003),(h+.015,r+.001,r+.004)])
    g.oval('jacket',(x,0,1.067),(.071,.074,.07))
    g.use('forearm'+side)
    g.lathe('jacket',(x,0,0),[(.849,.049,.050),(.864,.063,.063),(.89,.069,.069),(.91,.065,.064),
            (.922,.072,.070),(.978,.074,.075),(1.028,.077,.079),(1.064,.070,.071),(1.083,.063,.063)])
    g.lathe('rib',(x,0,0),[(.812,.039,.039),(.82,.050,.049),(.858,.051,.052),(.869,.049,.049)])
    g.lathe('lining',(x,0,0),[(.832,.051,.051),(.840,.052,.051)])
    g.use('hand'+side)
    g.lathe('skin',(x,0,.812),[(-.106,.032,.017),(-.087,.043,.023),(-.061,.044,.025),
            (-.035,.036,.025),(.002,.032,.028),(.021,.031,.029)])
    g.oval('skin',(x+.031*s,-.007,.751),(.020,.019,.034),ry(-.38*s))
    g.hose('skin',[(x+.033*s,-.009,.753),(x+.056*s,-.017,.725),(x+.064*s,-.024,.707)], [.015,.013,.0115],12)
    g.oval('skin',(x+.064*s,-.024,.707),.0117,n=12)
    for j,(u,length) in enumerate(zip((.030,.010,-.010,-.030),(.068,.074,.068,.055))):
        g.use('digit'+str(j)+side)
        p=V((x+s*u,0,.719))
        end=p+V((s*u*.41,-.010,-length))
        g.hose('skin',[p,p+V((s*u*.25,-.001,-length*.55)),end],[.0104,.0096,.0085],12)
        g.oval('skin',end,.0086,n=12)

SIDES=((1,'.L'),(-1,'.R'))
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
        bone('upper_arm'+k,'chest',(x,0,1.365),(x,0,1.067))
        bone('forearm'+k,'upper_arm'+k,(x,0,1.067),(x,0,.812))
        bone('hand'+k,'forearm'+k,(x,0,.812),(x,0,.716))
        for j,u in enumerate((.030,.010,-.010,-.030)):
            bone('digit'+str(j)+k,'hand'+k,(x+s*u,0,.719),(x+s*u,0,.671))
    return bones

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
            bone.align_roll((X.cross(b-a)).normalized())
            if parent and (self.joints[parent][2]-a).length<1e-5: bone.use_connect=True
        bpy.ops.object.mode_set(mode='OBJECT')
        rig.data.display_type='STICK'
        rig.show_in_front=False
        self.rest={n:b.matrix_local.copy() for n,b in arm.bones.items()}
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
            shoulder=rib+chest@(V((s*.208,0,.19))+V(shoulders[idx]))
            goal=(left_hand,right_hand)[idx]
            if goal is None: goal=shoulder+face@V((s*.082,-.117,-.507))
            goal=V(goal)
            pole=elbow_poles[idx]
            if pole is None: pole=chest@V((s*.54,.74,-.66))
            elbow,wrist=solve_ik(shoulder,goal,pole,.298,.255)
            if (wrist-goal).length>.0001: self.clamps.append((frame,'hand'+k,(wrist-goal).length))
            # Keep the elbow bend axis common to both bones. Round sleeves
            # tolerate twist, but fingers require an intentional orientation.
            axis=(elbow-shoulder).cross(wrist-elbow).normalized()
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
            for j,u in enumerate((.030,.010,-.010,-.030)):
                tr['digit'+str(j)+k]=(wrist+hand@V((s*u,0,-.093)),hand@rx(-clamp(curl[idx])*(1.15+.12*j)))
        self._apply(frame,tr)
        return tr

    def _apply(self,frame,tr):
        world={}
        for key,(point,rotation) in tr.items():
            parent=self.joints[key][0]
            world[key]=tf(point,rotation@self.rest[key].to_3x3())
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
