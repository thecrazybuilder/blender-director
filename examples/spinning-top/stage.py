import bpy,looks,math
def material(name,color):
    m=bpy.data.materials.new(name)
    if not m.node_tree:
        m.use_nodes=True
    m.diffuse_color=(*color,1)
    m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value=(*color,1)
    return m

def build(scene,shot,film):
    blue=material('Cobalt',(.015,.07,.68))
    yellow=material('Amber',(.99,.48,.015))
    white=material('Cream',(.95,.86,.7))
    ground=material('Mist',(.65,.71,.82))
    bpy.ops.mesh.primitive_plane_add(size=100)
    bpy.context.object.data.materials.append(ground)
    profile=[(.001,0),(.05,.045),(.08,.15),(.61,.52),(.65,.57),(.65,.61),(.63,.65),(.59,.67),(.36,.74),(.08,.79),(.066,.81),(.066,1.07),(.097,1.08),(.097,1.14),(.001,1.15)]
    n=64
    points=[(r*math.cos(i*math.tau/n),r*math.sin(i*math.tau/n),z) for r,z in profile for i in range(n)]
    faces=[(j*n+i,j*n+(i+1)%n,(j+1)*n+(i+1)%n,(j+1)*n+i) for j in range(len(profile)-1) for i in range(n)]
    me=bpy.data.meshes.new('Top')
    me.from_pydata(points,[],faces)
    for m in [blue,yellow,white]:me.materials.append(m)
    for j,p in enumerate(me.polygons):
        band,i=divmod(j,n)
        p.material_index=1 if band in (0,1,4,11,12,13) else 2 if i<5 or (i>24 and i<28 and band>4) else 0
        p.use_smooth=True
    top=bpy.data.objects.new('Top',me)
    scene.collection.objects.link(top)
    for frame in range(scene.frame_start,scene.frame_end+1):
        t=(shot['offset']+frame-scene.frame_start)/film['fps']
        top.rotation_euler=(.055,.09,math.tau*2*t)
        top.keyframe_insert('rotation_euler',frame=frame)
    looks.camera(scene,target=(0,0,.55),azimuth=0,elevation=shot['elevation'],height=1.7)
    looks.apply(scene,shot['style'],target=(0,0,.55))
