"""An alpine station in blue hour. Original geometry, metres, +Z up. Call build(scene)."""
import bpy
from math import cos, sin, pi, exp
from mathutils import Vector
from random import Random


def build(scene, hour=10, minute=10):
    rng = Random(427)
    tau = 2*pi
    collection = bpy.data.collections.new("Station • Alpine line")
    scene.collection.children.link(collection)
    V = Vector
    X,Y,Z = V((1,0,0)), V((0,1,0)), V((0,0,1))

    def color(s):
        return tuple(((int(s[i:i+2],16)/255+.055)/1.055)**2.4 for i in (0,2,4)) + (1.,)
    def material(name, value, glow=0, metal=0, rough=.4, unlit=False):
        m=bpy.data.materials.new("Alpine • "+name)
        m.diffuse_color=color(value)
        if not m.node_tree:
            m.use_nodes=True
        nodes=m.node_tree.nodes
        links=m.node_tree.links
        n=nodes.get("Principled BSDF")
        if unlit:
            nodes.remove(n)
            n=nodes.new('ShaderNodeEmission')
            n.inputs[0].default_value=color(value)
            n.inputs[1].default_value=glow
            links.new(n.outputs[0],nodes.get('Material Output').inputs['Surface'])
        else:
            n.inputs["Base Color"].default_value=color(value)
            n.inputs["Roughness"].default_value=rough
            n.inputs["Metallic"].default_value=metal
            n.inputs["Emission Color"].default_value=color(value)
            n.inputs["Emission Strength"].default_value=glow
        return m
    def flat(name, value, glow=1):
        return material(name,value,glow,unlit=True)
    dark=material('Petrol lacquer','102133',.22,.25)
    green=material('Verdigris','23505a',.22,.26)
    walnut=material('Walnut','603b34',.17,.04)
    cedar=material('Honey edges','bb6740',.17,.06)
    bronze=material('Aged bronze','a66132',.18,.7)
    brass=material('Gilt edges','efb75d',.38,.72,.25)
    veneer=material('Oiled wood','935036',.15,.06)
    ink=flat('Clock markings','2d2023')
    face=flat('Porcelain light','ffcf82',1.75)
    lamp=flat('Glass panels','ffba64',3.4)
    hot=flat('Hot filament','ffe7aa',5.6)
    bright=flat('Lantern rim','ff9e47',1.65)
    town=flat('Valley windows','ffca77',2.35)
    cold=flat('Blue windows','a4d4ed',1.7)
    verts=[]; faces=[]; mats=[]; ids=[]
    def poly(points,mat):
        first=len(verts)
        verts.extend(points)
        faces.append(tuple(range(first,len(verts))))
        if mat not in mats: mats.append(mat)
        ids.append(mats.index(mat))
    def join(name,bevel=0):
        if not verts: return
        mesh=bpy.data.meshes.new(name)
        mesh.from_pydata(verts,[],faces)
        for m in mats: mesh.materials.append(m)
        mesh.polygons.foreach_set('material_index',ids)
        mesh.update()
        obj=bpy.data.objects.new(name,mesh)
        collection.objects.link(obj)
        if bevel:
            mod=obj.modifiers.new("Hand-finished edges","BEVEL")
            mod.width=bevel; mod.segments=2
            mod.limit_method='ANGLE'
            mod.harden_normals=True
        verts.clear(); faces.clear(); ids.clear(); mats.clear()
        return obj

    def box(p,size,mat,a=0):
        x,y,z=size
        p=V(p)
        u=V((cos(a),0,-sin(a)))*(.5*x)
        v=Y*(.5*y)
        w=V((sin(a),0,cos(a)))*(.5*z)
        k=len(verts)
        verts.extend([p+t*w+j*v+i*u for t in (-1,1) for j in (-1,1) for i in (-1,1)])
        if mat not in mats: mats.append(mat)
        for f in [(0,2,3,1),(4,5,7,6),(0,1,5,4),(3,2,6,7),(2,0,4,6),(1,3,7,5)]:
            faces.append(tuple(k+i for i in f)); ids.append(mats.index(mat))
    def roundel(p,radius,depth,mat,n=72):
        x,y,z=p
        profile=[V((x+radius*cos(i*tau/n),y,z+radius*sin(i*tau/n))) for i in range(n)]
        a=[q-.5*depth*Y for q in profile]; b=[q+.5*depth*Y for q in profile]
        poly(a,mat); poly(b[::-1],mat)
        for j in range(n): poly([a[j-1],b[j-1],b[j],a[j]],mat)
    def cone(x,y,z,r,h,mat):
        base=[(x+cos(a*tau/7)*r,y+sin(a*tau/7)*r,z) for a in range(7)]
        for i in range(7):poly([base[i-1],base[i],(x,y,z+h)],mat)

    # A distant luminous sky. Palette driven by elevation, independent of the scene lights.
    sky=flat('Blue hour','354d80')
    nodes=sky.node_tree.nodes; links=sky.node_tree.links
    coords=nodes.new('ShaderNodeTexCoord'); split=nodes.new('ShaderNodeSeparateXYZ')
    ramp=nodes.new('ShaderNodeValToRGB')
    stops=ramp.color_ramp.elements
    stops[0].color=color("d1836f")
    stops[1].color=color("070e28")
    for z,c in [(-1,"bb6775"),(1.5,"a36276"),(3,"685786"),(5.6,"304b82"),(9,"172b54")]:
        stops.new((z+8)/28).color=color(c)
    links.new(coords.outputs['Generated'],split.inputs[0])
    links.new(split.outputs['Z'],ramp.inputs[0])
    links.new(ramp.outputs[0],nodes.get('Emission').inputs[0])
    poly([(-110,36,-8),(110,36,-8),(110,36,20),(-110,36,20)],sky)
    join("Twilight")
    stars=flat('First stars','aec7f7',1.25)
    for _ in range(380):
        x=rng.uniform(-65,65); z=rng.uniform(2.8,11)
        radius=rng.uniform(.008,.022)
        roundel((x,31,z),radius,.005,stars,5)
    join("First stars")

    # Mountain layers, folded ridges and blue snowcaps.
    for index,(dist,base,peak,palette) in enumerate([
        (23,1.22,2.32,("444577","4c4b78","5a537f","9288a9")),
        (16,.6,1.56,("28365e","2a426b","384a71","6075a0")),
        (10,.22,1.02,("18294c","1b3354","213c60","36557b"))]):
        tone=[flat(f"Ridge {index} / {j}",s) for j,s in enumerate(palette)]
        levels=[]
        step=.38*dist/16
        for i in range(-160,161):
            x=i*step
            z=base+peak*(.35+.21*sin(x*.53+index)+.15*sin(x*.96-.7*index)+.12*sin(x*1.57)+.07*sin(x*2.4)+rng.uniform(-.06,.06))
            if index==0:
                z+=1.15*exp(-((x+4)/2.6)**2)+1.42*exp(-((x-5.1)/2.4)**2)
            levels.append((x,dist+rng.uniform(-.14,.14),z))
        for a,b in zip(levels,levels[1:]):
            foot=(a[0]-step*.3,a[1]-.8,-4)
            nextfoot=(b[0]-step*.3,b[1]-.8,-4)
            poly([foot,nextfoot,b,a],tone[1 if a[2]<b[2] else 0])
            if index==0 and max(a[2],b[2])>2.6:
                m=(.7*a[0]+.3*b[0]-.12,min(a[1],b[1])-.18,min(a[2],b[2])-rng.uniform(.05,.38))
                poly([a,b,m],tone[3 if a[2]<b[2] else 2])
        join("Distant ridge "+str(index+1))

    # Small warm pools of light and silhouette pines separate the lake from the tracks.
    lake=flat("Lake","234164")
    box((0,8,-.61),(80,6,.1),lake)
    for j in range(155):
        x=rng.uniform(-20,20)
        z=rng.uniform(-.28,.4)+.12*sin(x*.77)
        tint=rng.choice([town,town,cold,bright])
        for k in range(rng.choice([1,1,2,3])):
            box((x+k*.067,9.1,z),(.033,.045,.047),tint)
    join('Lights across the lake')
    for depth, tone in [(8.1,flat('Pine haze','172e46')),(6.8,flat('Pine shadow','0e2035'))]:
        for j in range(105):
            x=rng.uniform(-21,21)
            if abs(x)<1.8: continue
            h=rng.uniform(.55,2.22)+.55*(sin(x*.82)**2)
            y=depth+rng.uniform(-.32,.25)
            box((x,y,-.48),(.055, .055,h*.39),tone)
            for a in range(4):
                cone(x,y,-.53+a*h*.155,(.172-.025*a)*h,h*(.46+.025*a),tone)
    join("Fir grove")

    # Platform and visible railway, with a deep blue enamel railing.
    planks=[material(f'Deck {j}',c,.22,.02) for j,c in enumerate(['714e41','604139','6b473c','523832'])]
    mortar=material("Stone sill","454254",.22)
    track=material("Steel","8292a4",.26,.74,.25)
    box((0,-.86,-.18),(31,7.4,.26),dark)
    for n in range(43):
        box((0,2.75-n*.17,-.038),(31,.164,.076),rng.choice(planks))
    box((0,2.81,-.112),(31,.22,.22),mortar)
    box((0,2.55,.003),(31,.066,.008),brass)
    box((0,4.7,-.58),(45,3.86,.12),dark)
    for i in range(-26,27): box((i*.57,4.56,-.47),(.19,2.46,.11),walnut)
    for y in (3.83,5.26):
        box((0,y,-.367),(40,.065,.16),track)
        box((0,y,-.301),(40,.104,.045),track)
    join("Platform and rails")
    # Low railing on the far bank with golden handrail reflections.
    for z,mat in [(-.24,dark),(.085,green),(.113,brass)]:box((0,5.98,z),(36,.042,.034),mat)
    for i in range(-25,26):
        box((i*.74,5.98,-.17),(.053,.053,.64),green)
    join("Riverside railing")

    # Art Deco canopy and stepped, fluted timber piers.
    for z,depth,h,mat in [(2.735,.35,.3,walnut),(2.6,.415,.085,veneer),(2.54,.39,.047,dark),(2.511,.42,.015,brass),(2.875,.47,.05,cedar)]:
        box((0,2.08,z),(32,depth,h),mat)
    box((0,2.51,3.04),(30,1.05,.16),walnut)
    for i in range(-16,17):box((i*.85,2.37,2.92),(.084,1.18,.15),veneer)
    posts=[2.14*side+4.28*i*side for side in (-1,1) for i in range(3)]
    for x in posts:
        box((x,2.1,1.31),(.25,.27,2.62),walnut)
        box((x,1.951,1.4),(.19,.033,2.24),veneer)
        for dx in (-.087,0,.087):box((x+dx,1.928,1.4),(.016,.019,2.12),bronze)
        for z,size,h,mat in [(.24,.38,.48,dark),(.515,.343,.07,green),(.56,.32,.014,brass),(2.1,.29,.05,bronze),(2.4,.32,.09,green),(2.475,.4,.045,brass),(2.55,.51,.10,dark)]:
            box((x,2.1,z),(size,size,h),mat)
        for side in (-1,1):
            box((x+side*.378,2.10,2.28),(.122,.16,.91),veneer,side*.889)
            box((x+side*.378,2.007,2.28),(.046,.03,.84),bronze,side*.889)
            box((x+side*.248,2.11,2.34),(.063,.08,.5),bronze,side*.72)
            roundel((x+side*.327,1.975,2.235),.034,.025,brass,12)
    join("Platform canopy",.006).location.y=.24

    for x in posts:
        # Glazed stepped lanterns and chased metal frames.
        box((x,1.878,1.72),(.25,.11,.66),dark)
        box((x,1.814,1.72),(.217,.03,.59),bronze)
        box((x,1.69,1.73),(.168,.21,.36),lamp)
        box((x,1.577,1.73),(.076,.015,.35),hot)
        for side in [-1,1]:
            for u in [.05,.091]:
                box((x+side*u,1.571,1.73),(.009,.018,.364),bronze)
            for j in [0,1]:
                box((x,1.689,1.73+side*(.19+j*.034)),(.24-j*.078,.255-j*.05,.04),[dark,brass][j])
            box((x,1.696,1.73+side*.25),(.10,.129,.043),bronze)
            box((x,1.69,1.73+side*.282),(.047,.047,.035),brass)
        if abs(x)<3:
            data=bpy.data.lights.new("Amber pool","POINT")
            data.energy=17; data.color=(1.,.43,.13); data.shadow_soft_size=.35; data.use_shadow=False
            ob=bpy.data.objects.new("Lantern glow",data)
            collection.objects.link(ob); ob.location=(x,1.79,1.73)
    join("Pier lanterns").location.y=.24

    # Short winged brackets and backlit station dial. Positive angle is clockwise from noon.
    z=2.03
    for sign in (-1,1):
        box((sign*.096,2.07,2.43),(.033,.075,.218),bronze)
        box((sign*.096,2.174,2.535),(.033,.24,.037),bronze)
        for j in range(3):
            box((sign*(.462-j*.036),2.08,z+.053-j*.06),(.32-j*.065,.084,.042),brass)
    for radius,depth,y,mat in [(.385,.21,2.066,dark),(.373,.062,1.948,bronze),(.36,.026,1.905,brass),(.346,.024,1.884,dark),(.328,.014,1.867,brass),(.314,.012,1.853,face)]:
        roundel((0,y,z),radius,depth,mat)
    for i in range(60):
        a=tau*i/60
        big=(i%5==0)
        r=.263 if big else .285
        box((r*sin(a),1.841,z+r*cos(a)),(.018 if big else .006,.006,.06 if big else .019),ink,a)
    for k,(a,length,w) in enumerate([(tau*((hour+minute/60)%12)/12,.175,.032),(tau*minute/60,.244,.018)]):
        r=(length-.036)/2
        box((r*sin(a),1.829-k*.011,z+r*cos(a)),(w,.009,length+.036),ink,a)
    roundel((0,1.802,z),.034,.025,bronze,24)
    roundel((0,1.786,z),.018,.014,brass,24)
    join("The station clock")
    return collection
