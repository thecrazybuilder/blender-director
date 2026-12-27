"""Check cloth in Blender: clothes of people, capes, flags and what a render draws. Small workbench pictures only."""
import sys
import tempfile
from math import cos, pi, sin
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector as V
from mathutils.bvhtree import BVHTree

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts")]
import fabric  # noqa: E402
import people  # noqa: E402

FILM = Path(tempfile.gettempdir()).resolve()/"blender-director-people"
CAST = {
    "asha": dict(gender="woman", age=27, looks="african", hair="afro", wear=["summer_dress", "ballet_flats"]),
    "walter": dict(gender="man", age=74, build=.75, hair="short_back", beard="full_beard", wear=["knit_sweater", "loose_trousers", "fedora", "brown_shoes"]),
}


def fresh(frames=40):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end, sc.render.fps = 1, frames, 24
    return sc


def seen(ob):
    """Points as they are shown."""
    real = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = real.to_mesh()
    flat = np.empty(len(mesh.vertices)*3)
    mesh.vertices.foreach_get("co", flat)
    faces = [tuple(p.vertices) for p in mesh.polygons]
    real.to_mesh_clear()
    return flat.reshape(-1, 3), faces


def sheet(name, wide, high, step, at=(0, 0, 2)):
    nx, ny = round(wide/step), round(high/step)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(i*wide/nx-wide/2, .003*((i+j) % 2), -j*high/ny) for j in range(ny+1) for i in range(nx+1)], [],
                     [(j*(nx+1)+i, j*(nx+1)+i+1, (j+1)*(nx+1)+i+1, (j+1)*(nx+1)+i) for j in range(ny) for i in range(nx)])
    ob = bpy.data.objects.new(name, mesh)
    ob.location = at
    bpy.context.scene.collection.objects.link(ob)
    return ob


def sinks(who, ob):
    """How deep the points and the middles of the faces of a cloth go into the body, in meters. The worst one in a thousand is left out."""
    points, faces = seen(ob)
    points = np.vstack([points, [points[list(f)].mean(0) for f in faces]])
    body = BVHTree.FromPolygons(*map(list, seen(who.under)))
    near = [(V(p), *body.find_nearest(V(p), .1)[:2]) for p in points[::2]]
    return -float(np.quantile([(p-q).dot(n) for p, q, n in near if q is not None], .001))


def bare(who, ob):
    """How many places on the legs show through a hole in a skirt: nothing covers them, although the cloth goes on below."""
    skin, polys = seen(who.under)
    points, faces = seen(ob)
    cloth, body, tall = BVHTree.FromPolygons(points.tolist(), faces), BVHTree.FromPolygons(skin.tolist(), polys), who.details["height"]
    low, holes, places = np.quantile(points[:, 2], .02)+.06, 0, 0
    for f in polys[::2]:
        at = V(skin[list(f)].mean(0))
        out = V(np.cross(skin[f[1]]-skin[f[0]], skin[f[-1]]-skin[f[0]]))
        out.z = 0
        if not low < at.z < .5*tall or out.length < 1e-9:
            continue
        out.normalize()
        if body.ray_cast(at+out*.003, out, .4)[0] is None:
            places += 1
            holes += cloth.ray_cast(at, out, .6)[0] is None and any(cloth.ray_cast(at-V((0, 0, d)), out, .12)[0] for d in (.03, .06, .1))
    assert places > 150, places
    return holes


def clothes_fold():
    """Clothes hang and fold, stay on the body, cover the skin and look the same every time."""
    for name, dressed in (("asha", "summer_dress"), ("walter", "knit_sweater")):
        sc = fresh()
        who = people.person(sc, name, FILM)
        for f in range(1, 41):
            t = (f-1)/24
            if name == "asha":
                who.pose(f, **who.walk((0, 1, 0), (0, -1, 0), (f-1)/39))
            else:
                up = min(1, t/.8)
                who.pose(f, **{**who.alive(t), "reach": {"arm.L": V((.25, -.1, .8)).lerp(V((.3, -.25, 1.02*who.details["height"])), up)}})
        who.finish()
        ob = who.wears[dressed]
        sc.frame_set(30)
        plain = seen(ob)[0]
        steps = fabric.settle(sc, 20, 32)
        assert steps == 13+fabric.LEAD+1, steps
        moved, deep = {}, {}
        for f in (20, 30):
            sc.frame_set(f)
            moved[f] = seen(ob)[0]
            deep[f] = sinks(who, ob)
            assert name != "asha" or bare(who, ob) == 0, f"A leg comes through the skirt at {f}"
        assert max(deep.values()) < .003, f"{name}: the clothes go into the body, {deep}"
        away = np.linalg.norm(moved[30]-plain, axis=1)
        assert .004 < np.percentile(away, 90) < .2 and away.max() < (.7 if name == "asha" else .1), (name, np.percentile(away, [50, 90, 100]))
        ob.color = (1, 0, 0, 1)                                 # A small change to the scene does not lose the cloth.
        for f in (30, 20, 30):
            sc.frame_set(f)
        assert np.allclose(seen(ob)[0], moved[30], atol=1e-5)
        def leave():
            raise SystemExit("Nobody waits")
        try:
            fabric.settle(sc, 20, 32, leave)                    # Work that nobody waits for ends before its first step, and can start again.
        except SystemExit:
            pass
        else:
            raise AssertionError("It went on")
        fabric.settle(sc, 20, 32)
        sc.frame_set(30)
        apart = np.abs(seen(ob)[0]-moved[30]).max()
        assert apart < 1e-4, f"The same frames give the same folds for {name}, but {1000*apart:.2f} mm lie between them"
        fabric.rest(sc)
        sc.frame_set(30)
        assert np.abs(seen(ob)[0]-plain).max() < 1e-4, "Without cloth it is where the skeleton carries it"
        print("FOLDS", name, np.round(np.percentile(away, [50, 90, 100])*100, 1).tolist(), "cm away from the skeleton's place, at most", round(1000*max(deep.values()), 1), "mm into the body", flush=True)
    plain = people.person(fresh(), "asha", FILM, cloth=False)
    assert plain.under is None and not any(ob.get("fabric") for ob in plain.wears.values())


def layers():
    """Trousers stay below a sweater while someone walks."""
    sc = fresh()
    who = people.person(sc, "walter", FILM)
    for f in range(1, 41):
        who.pose(f, **who.alive((f-1)/24, **who.walk((0, .8, 0), (0, -.6, 0), (f-1)/39)))
    who.finish()
    fabric.settle(sc, 1, 40)
    for f in (13, 20, 27, 34):
        sc.frame_set(f)
        (top, faces), (low, polys) = seen(who.wears["knit_sweater"]), seen(who.wears["loose_trousers"])
        shirt, hem, shows, there = BVHTree.FromPolygons(top.tolist(), faces), top[:, 2].min()+.03, 0, 0
        for p in polys:
            at = V(low[list(p)].mean(0))
            out = V(np.cross(low[p[2]]-low[p[0]], low[p[-1]]-low[p[1]]))
            if at.z < hem or out.length < 1e-9:
                continue
            out.normalize()
            there += 1
            inside = shirt.ray_cast(at-out*.0003, -out, .03)
            shows += inside[0] is not None and inside[1].dot(out) > .3 and shirt.ray_cast(at+out*.0003, out, .1)[0] is None
        assert there > 40 and shows < .02*there, f"The trousers come through the sweater at {f}: {shows} of {there} places"


def saved_wind():
    """A gust still changes direction and strength when a render opens the saved scene."""
    fresh(13)
    flag = sheet("Flag", .6, .4, .05)

    def gust(t):
        return (0, 0, 0) if t < .1 else (4, 0, 0) if t < .4 else (0, -2, 0)

    fabric.hang(flag, "left", wind=gust)
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder)/"wind.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=False)
        sc = bpy.context.scene
        field, = sc.objects["Flag"].modifiers["Cloth"].settings.effector_weights.collection.objects
        # An action on the force field itself makes Blender request a missing rigid-body operation.
        assert not field.animation_data or not field.animation_data.action
        assert sc.rigidbody_world is None
        fabric.settle(sc)
        for frame in (1, 7, 13):
            sc.frame_set(frame)
            wind = field.matrix_world.to_3x3().col[2] * (field.field.strength/fabric.WIND)
            expected = V(gust((frame-1)/24))
            # The added flutter is perpendicular to the requested direction.
            if expected.length:
                assert abs(wind.dot(expected.normalized())-expected.length) < 1e-4, (frame, wind)
            else:
                assert wind.length < 1e-6, wind


def things_hang():
    """A flag flies in wind, a curtain falls in folds, a blanket lies on a ball and a cape follows its wearer."""
    sc = fresh(48)
    flag, limp = sheet("Flag", 1.2, .8, .05), sheet("Limp", 1.2, .8, .05, (0, 3, 2))
    fabric.hang(flag, "left", wind=lambda t: (6, 0, 0), kind="silk")
    fabric.hang(limp, "left", kind="silk")
    curtain = sheet("Curtain", 1.2, 1.6, .05, (3, 0, 2))
    fabric.hang(curtain, "top", loose=.25)
    bpy.ops.mesh.primitive_uv_sphere_add(radius=.3, location=(6, 0, .6))
    ball = bpy.context.object
    blanket = sheet("Blanket", 1., 1., .05, (6, .5, 1.))
    blanket.rotation_euler = (-pi/2, 0, 0)
    fabric.hang(blanket, None, touches=[ball])
    fabric.settle(sc)
    sc.frame_set(40)
    tip = {ob.name: seen(ob)[0][:, 0].max() for ob in (flag, limp)}
    assert tip["Flag"] > .35 and tip["Limp"] < tip["Flag"]-.3, tip
    assert seen(curtain)[0][-25:, 1].std() > .015, "The lower edge of a curtain waves"
    lies = np.array([blanket.matrix_world @ V(p) for p in seen(blanket)[0]])-(6, 0, .6)
    far = np.linalg.norm(lies, axis=1)
    assert far.min() > .295 and lies[:, 2].min() < -.05 and lies[:, 2].max() < .33, (far.min(), lies[:, 2].min(), lies[:, 2].max())
    for wrong, args in (("cm apart", dict()), ("No cloth called", dict(kind="jelly")), ("Hold it by", dict(held="nose")), ("No point", dict(held=lambda p: False))):
        try:
            fabric.hang(sheet("Wrong", 1, 1, .5 if wrong == "cm apart" else .05), **args)
        except ValueError as error:
            assert wrong in str(error), error
        else:
            raise AssertionError(wrong)
    sc = fresh(30)
    who = people.person(sc, "walter", FILM)
    neck = who.joints["neck"][1]
    cape = sheet("Cape", 1, 1, .035, (0, 0, 0))
    for v in cape.data.vertices:
        a, d = v.co.x*pi*1.05, -v.co.z
        v.co = V(((.20+.18*d)*sin(a), neck.y+.02+(.16+.16*d)*cos(a), neck.z-.02-1.1*d))
    fabric.hang(cape, "top", on=(who, "chest"), kind="wool")
    for f in range(1, 31):
        who.pose(f, **who.walk((0, 1, 0), (0, -1, 0), (f-1)/29))
    who.finish()
    fabric.settle(sc, 10, 20)
    sc.frame_set(18)
    middle, at, deep = seen(cape)[0], who.posed[18]["chest"][0], sinks(who, cape)
    assert abs(middle[:30, 1].mean()-at.y) < .3 and middle[-30:, 1].mean() > at.y+.1, "The cape trails behind"
    assert deep < 0, f"The cape goes {100*deep:.1f} cm into the body"
    print("HANGS", {k: round(float(x), 2) for k, x in tip.items()}, "cape gap", round(-1000*deep, 1), "mm", flush=True)


def renders_draw_it():
    """Quick tests and renders work the cloth out by themselves, and the checks look at the scene without it."""
    done = fabric.ready
    sc = fresh(60)
    flag = sheet("Flag", .6, .4, .05)
    fabric.hang(flag, "left", kind="silk")
    calls, real = [], fabric.settle
    fabric.settle = lambda scene, first=None, last=None: calls.append((first, last)) or real(scene, first, last)
    try:
        ready = sc.frame_start-1
        for frame in (1, 10, 50):
            ready, _ = done(sc, [1, 10, 50], frame, ready)
            sc.frame_set(frame)
    finally:
        fabric.settle = real
    assert calls == [(1, 10), (50, 50)], calls
    assert flag.modifiers["Cloth"].show_render
    fabric.rest(sc)
    assert not flag.modifiers["Cloth"].show_render


def main():
    for name, person in CAST.items():
        if not (FILM/people.FOLDER/f"{name}.json").is_file():
            people.make(FILM, name, **person)
    for test in (clothes_fold, layers, saved_wind, things_hang, renders_draw_it):
        test()
        print("PASS", test.__name__, flush=True)


if __name__ == "__main__":
    main()
