"""Editable five-second acting test at a mountain overlook."""
from math import sin,cos,pi
import bpy, actors, looks, random, acting, lids

def build(scene, shot, film):
    rng=random.Random(62)
    performer=actors.demo(scene)
    performer.rig['Overreach count']=len(performer.clamps)
    face=acting.Face(performer)
    for frame,eyebrow,gaze,frown in [(1,.08,.0,.47),(31,.08,0,.47),(36,.38,-.54,.26),(45,.61,-.05,.16),(54,.51,0,.07),(62,.84,0,0),(84,.32,0,0),(120,.18,0,.05)]:
        face.key(frame,left=eyebrow,right=eyebrow*.78,gaze_x=gaze,frown=frown)
    lids.close(performer.rig,performer.body,scene)
    # Merge the set to keep the dependency graph small.
    vertices=[]; faces=[]; colors=[]
    def surface(rings,tint):
        n=len(rings[0]); a=len(vertices)
        def add(ids):
            faces.append(tuple(ids));colors.append(tint)
        for j,r in enumerate(rings):
            vertices.extend(r)
            if j:
                x=a+(j-1)*n
                for i in range(n):
                    k=(i+1)%n
                    add((x+i,x+k,x+n+k,x+n+i))
        add(range(a+n-1,a-1,-1))
        add(range(len(vertices)-n,len(vertices)))
    def cylinder(x,y,z,r,h,tint,top=1,n=10):
        surface([[(x+rr*cos(2*pi*i/n),y+rr*sin(2*pi*i/n),zz) for i in range(n)]
                for rr,zz in ((r,z),(max(.00001,r*top),z+h))],tint)
    def box(x,y,z,dx,dy,dz,tint):
        surface([[(x+i*dx*.5,y+j*dy*.5,u) for i,j in ((-1,-1),(1,-1),(1,1),(-1,1))] for u in (z,z+dz)],tint)
    def pine(x,y,z,h,colors):
        cylinder(x,y,z,h*.025,h*.73,'534035',n=6)
        for j in range(3):
            cylinder(x,y,z+h*(.19+j*.16),h*(.193-.032*j),h*(.475-j*.002),colors[j],.01,9)
    # Trail boardwalk and brass fasteners.
    for j in range(24):
        y=j*.155-2
        box(0,y,-.1703,6,.151,.17,rng.choice(('967152','ad8762','b48960','9f7954')))
        for x in (-1.62,1.62):
            cylinder(x,y,.0001,.013,.002,'513e33',n=8)
    box(0,1.67,-.11,6,.12,.19,'785439')
    for side in (-1,1):
        for j in range(22):
            x=side*rng.uniform(1.57,2.85);y=rng.uniform(-1.1,1.54)
            h=rng.uniform(.12,.48)
            for k in range(4):
                theta=rng.uniform(0,2*pi)
                u,v=.14*cos(theta),.14*sin(theta)
                surface([[(x-.04,y,.01),(x,y-.035,.01),(x+.04,y,.01),(x,y+.035,.01)],
                         [(x+u-.02,y+v,h*.65),(x+u,y+v-.02,h*.65),(x+u+.02,y+v,h*.65),(x+u,y+v+.02,h*.65)],
                         [(x+1.32*u+.001*cos(t),y+1.32*v+.001*sin(t),h) for t in range(4)]],
                         rng.choice(('2b5448','82a561','487c57','698753')))
            if j%3==0:
                cylinder(x,y,0,.007,h+.07,'6f8f3e')
                cylinder(x,y,h+.04,.029,.11,rng.choice(('de6341','fca85b','f1cd62')),top=.12)
    # Snow peaks and subalpine forest, with negative space around the actor.
    for i,(x,y,z,r) in enumerate([(-10,14,6.15,5),(-5.4,13,4.25,5),(-2.8,16,3.3,4),(2.5,15,3.6,4.7),(7.3,14,6.2,5.1),(9.5,12,4.25,3.7)]):
        ring=[]; snow=[]; tip=[]
        for j in range(11):
            t=j*2*pi/11+.17
            dx,dy=r*rng.uniform(.8,1.25)*cos(t),r*sin(t)
            u=rng.uniform(.145,.34)
            ring.append((x+dx,y+dy,-3))
            snow.append((x+u*dx,y+u*dy,z-u*(z+3)))
            tip.append((x+.009*dx,y+.009*dy,z))
        surface([ring,snow],('647d96','8199a4','98aab4')[i%3])
        surface([snow,tip],'f5f0d9')
    box(0,8,-2,36,14,1,'427c84')
    for layer,(dist,col) in enumerate(((7,('2d6062','427773','62958b')),(4,('164744','286357','3b7560')))):
        for i in range(43):
            x=rng.uniform(-7,7)
            pine(x,dist+rng.random(),-1.35,rng.uniform(1.3,2.35)+min(abs(x)*.3,1.7),col)
    for x,y,h in [(-2.87,2.15,4.4),(2.76,2.35,4.1),(-2.55,2.75,2.86),(2.12,2.7,2.23)]:
        pine(x,y,-.65,h,('13352c','1d5044','306657'))
    mesh=bpy.data.meshes.new('Pass • landscape')
    mesh.from_pydata(vertices,[],faces);mesh.update()
    obj=bpy.data.objects.new('Lookout',mesh);scene.collection.objects.link(obj)
    palette=list(dict.fromkeys(colors))
    for c in palette:
        m=bpy.data.materials.new('Overlook • '+c)
        if not m.node_tree:
            m.use_nodes=True
        bs=m.node_tree.nodes.get('Principled BSDF')
        m.diffuse_color=bs.inputs['Base Color'].default_value=actors.color(c)
        bs.inputs['Roughness'].default_value=.84
        mesh.materials.append(m)
    mesh.polygons.foreach_set('material_index',[palette.index(c) for c in colors])
    # Slight push in as the character sees us.
    cam=looks.camera(scene)
    looks.shot(cam,1,target=(-.29,0,.94),height=2.42,elevation=4,azimuth=-3,lens=43)
    looks.shot(cam,82,target=(.095,0,.98),height=2.32,elevation=3,azimuth=2,lens=47)
    looks.shot(cam,120,target=(.095,0,.98),height=2.31,elevation=3,azimuth=2,lens=47)
    if shot['style']!='custom':looks.apply(scene,shot['style'],target=(0,-.04,1.1))
    else:raise ValueError('Choose one of the built-in looks for this demonstration')
    scene.timeline_markers.new('Turn',frame=48)
    scene.timeline_markers.new('Greeting',frame=76)
