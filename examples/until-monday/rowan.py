"""Rowan, a second performer fitted to the Blender Director character rig."""
from math import sin,cos,pi
import bpy
from mathutils import Vector
import actors,acting

PALETTE={
    'skin':'d99367', 'blush':'c47554','lip':'99503f','liner':'39232b','shadow':'a35c47',
    'hair':'392520','curl':'4e342a','lightcurl':'67402e','iris':'365346',
    'jacket':'166074','rib':'16334b','seam':'0e3e55','lining':'59a6af',
    'pants':'2b3448','dark':'1e2537','trim':'374a64','shirt':'f1dcc0',
    'leather':'5e3831','sole':'ab805e','sock':'ad3438','gold':'eca957'
}
DETAIL={'rust':'ac2932','red':'cd3941','stitch':'df5051','burgundy':'862431',
        'wire':'342b32','brass':'dca15b','wool':'f3d7a9','hair':'392520',
        'curl':'4e342a','glow':'624135','patch':'71352b'}

def _adapt(a):
    body=a.body
    a.face=acting.Face(a)
    # Recreate the source head's known semantic ranges before altering any shape.
    regions=acting._regions(body)
    mats={}
    for face,mat in zip(regions.faces,regions.ids):
        for i in face: mats[i]=mat
    brows={i for side in ('left','right') for ring in regions.lines[side] for i in ring}
    eyeids=set(regions.groups[('eyes',1.0)])
    remove=[i for i,mat in mats.items() if mat in ('hair','curl','gold','lightcurl') and i not in brows]
    hide=body.vertex_groups.new(name='Mira accessories • omit')
    hide.add(remove,1.,'REPLACE')
    mod=body.modifiers.new('Alternate silhouette','MASK')
    mod.vertex_group=hide.name
    mod.invert_vertex_group=True
    body.modifiers.move(len(body.modifiers)-1,0)
    mouth={i for part in ('liner','lip') for ring in regions.lines[part] for i in ring}
    # Widen the lower face and clean up the brow arch. Apply each adjustment
    # consistently across Basis and all nine authored expression channels.
    alters={}
    for i in regions.chin:
        x,y,z=regions.verts[i]
        v=actors.clamp((1.563-z)/.100)
        alters[i]=(x*(.045*v+.117*v*v),-.005*v,max(-.006,-.010*v*v))
    for i in brows:
        x,y,z=regions.verts[i]
        u=(abs(x)-.018)/.068
        alters[i]=(x*.031,-.0007,.008-.004*u-.004*sin(pi*u)+.36*(z-(1.627+.002*u+.011*sin(pi*u))))
    for i in eyeids:
        x,y,z=regions.verts[i]
        alters[i]=(0,0,-.115*(z-1.594))
    for i in mouth:
        x,y,z=regions.verts[i]
        alters[i]=(x*.043,-.0033,-.003-.004*(x/.041)**2)
    keys=body.data.shape_keys.key_blocks
    for key in keys:
        for i,delta in alters.items(): key.data[i].co+=Vector(delta)
    for i in alters: body.data.vertices[i].co=keys[0].data[i].co
    body.data.update()
    a.face.key(None,frown=.1)

def _detail():
    g=actors.Surface()
    g.use('head')
    # Ear to ear short haircut with tapered locks.
    g.oval('hair',(0,.061,1.607),(.122,.084,.096),n=32)
    g.oval('hair',(0,.017,1.663),(.130,.137,.103),n=32)
    for side in (-1,1):
        g.oval('hair',(.108*side,-.009,1.625),(.021,.053,.064),actors.rx(.16))
        for k in range(4):
            g.oval(('hair','curl','hair','curl')[k],(.110*side,-.04+.018*k,1.617+.004*k),
                   (.017,.020,.041),actors.rx(-.11),14)
    for j in range(9):
        v=j/8
        g.oval('curl' if j%4 else 'hair',(-.096+.192*v,-.065-.035*sin(pi*v),1.671+.008*v-.006*sin(3*pi*v)),
               (.020+.007*sin(pi*v),.027,.032),actors.ry(.76),20)
    # Tapered knitted crown. Alternating radial relief continues over the roll.
    def knit(profile,count,amp,mat):
        rings=[]
        for z,rx,ry,cy in profile:
            ring=[]
            for j in range(count*5):
                t=2*pi*j/(count*5)
                lift=amp*cos(count*t)*min(1,rx/.065)
                ring.append(((rx+lift)*cos(t),cy+(ry+lift)*sin(t),z-.014*sin(t)*min(1,rx/.09)))
            rings.append(ring)
        g.join(rings,mat)
    knit([(1.648,.125,.128,.008),(1.680,.139,.143,.009),(1.702,.145,.145,.012),
          (1.730,.143,.143,.016),(1.757,.133,.136,.023),(1.775,.122,.125,.027),
          (1.793,.102,.105,.035),(1.809,.079,.077,.038),(1.819,.051,.047,.038),
          (1.823,.023,.024,.041),(1.821,.005,.006,.042)],38,.0011,'rust')
    knit([(1.635,.128,.131,.005),(1.637,.140,.146,.006),(1.642,.145,.151,.006),
          (1.650,.147,.152,.006),(1.686,.149,.153,.007),(1.692,.148,.152,.007),
          (1.697,.145,.148,.008),(1.6975,.137,.142,.010)],84,.00155,'red')
    # Contrast chain stitch at the turn-up.
    for z,mat in [(1.646,'rust'),(1.687,'stitch')]:
        g.hose(mat,[(.1476*cos(t),.0064+.1525*sin(t),z-.014*sin(t)) for t in [2*pi*j/122 for j in range(123)]],.0018,7)
    # Woven rectangular mountain badge.
    r=actors.rz(.44)
    origin=Vector((.064,-.133,1.679))
    def at(x,y,z):return origin+r@Vector((x,y,z))
    def patch(w,h,depth,mat):
        g.join([[at(-w,d,-h),at(w,d,-h),at(w,d,h),at(-w,d,h)] for d in (.005,depth)],mat)
    patch(.023,.017,-.003,'patch')
    patch(.0205,.0145,-.004,'wool')
    g.hose('patch',[at(-.015,-.005,-.007),at(-.004,-.005,.006),at(.007,-.005,-.007)],.0022)
    g.hose('patch',[at(.002,-.005,-.002),at(.008,-.005,.004),at(.015,-.005,-.007)],.002)
    g.oval('red',at(.012,-.006,.008),.003,n=10)
    # Softened vintage frames. No lens surface to obstruct eye acting.
    for side in (-1,1):
        def ring(t):
            c=cos(t); ss=sin(t)
            return (side*(.053+.042*c),-.138+.009*c,1.593+.0335*ss+.003*c+.002*ss*ss)
        g.hose('wire',[ring(2*pi*j/64) for j in range(65)],.0032,10)
        g.hose('wire',[ring(.30+2.60*j/35) for j in range(36)],.0041,9)
        g.hose('wire',[(side*.091,-.129,1.605),(side*.105,-.120,1.605),
                       (side*.121,-.076,1.604),(side*.132,-.011,1.593),(side*.132,.019,1.572)],.0035)
        g.oval('brass',(side*.099,-.126,1.605),(.004,.003,.0035),n=12)
    g.line('wire',(-.012,-.146,1.600),(0,-.152,1.609),(.012,-.146,1.600),.0031)
    return g

def _mount(a,g):
    mesh=bpy.data.meshes.new('Rowan • knit and frames')
    mesh.from_pydata(g.verts,[],g.faces)
    mesh.update()
    piece=bpy.data.objects.new('Rowan • cap, hair and glasses',mesh)
    a.body.users_collection[0].objects.link(piece)
    piece.parent=a.rig
    idx={}
    for m,c in DETAIL.items():
        mat=bpy.data.materials.new('Rowan | '+m)
        if not mat.node_tree:
            mat.use_nodes=True
        node=mat.node_tree.nodes.get('Principled BSDF')
        node.inputs['Base Color'].default_value=mat.diffuse_color=actors.color(c)
        node.inputs['Roughness'].default_value=.36 if m in ('wire','brass') else .79
        if m=='brass':node.inputs['Metallic'].default_value=.74
        idx[m]=len(mesh.materials)
        mesh.materials.append(mat)
    mesh.polygons.foreach_set('material_index',[idx[m] for m in g.ids])
    mesh.polygons.foreach_set('use_smooth',[m!='patch' for m in g.ids])
    for (joint,w),verts in g.groups.items():
        piece.vertex_groups.new(name=joint).add(verts,w,'REPLACE')
    piece.modifiers.new('Fitted accessories','ARMATURE').object=a.rig
    a.accessories=piece

def make(scene):
    a=actors.Human('Rowan',scene,palette=PALETTE)
    _adapt(a)
    _mount(a,_detail())
    return a
