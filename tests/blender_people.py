"""Check realistic people in Blender: size, clothes, gaze, expressions, blinks and speech. No rendering.

The first run downloads about 60 MB of real parts and keeps them in the system's temporary folder.
"""
import json
import struct
import sys
import tempfile
import wave
from collections import Counter
from math import degrees, pi, sin
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector as V
from mathutils.bvhtree import BVHTree

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts")]
import faults  # noqa: E402
import looks  # noqa: E402
import people  # noqa: E402
import touch  # noqa: E402
import walker  # noqa: E402

FILM = Path(tempfile.gettempdir()).resolve()/"blender-director-people"
CAST = {
    "mira": dict(gender="woman", age=24, build=.4, muscle=.6, hair="straight_bangs", wear=["tank_top", "slim_trousers", "leather_boots"]),
    "walter": dict(gender="man", age=74, build=.75, hair="short_back", beard="full_beard", wear=["knit_sweater", "loose_trousers", "fedora", "brown_shoes"]),
    "asha": dict(gender="woman", age=27, looks="african", hair="afro", wear=["summer_dress", "ballet_flats"]),
    "kai": dict(gender="man", age=8, looks="asian", hair="short_messy", wear=["white_tshirt_jeans", "white_sneakers"]),
}


def fresh():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end, sc.render.fps = 1, 24, 24
    return sc


def seen(ob):
    """Points of an object as they are shown, without the extra smoothing."""
    graph = bpy.context.evaluated_depsgraph_get()
    done = ob.evaluated_get(graph)
    mesh = done.to_mesh()
    flat = np.empty(len(mesh.vertices)*3)
    mesh.vertices.foreach_get("co", flat)
    faces = [tuple(p.vertices) for p in mesh.polygons]
    done.to_mesh_clear()
    return flat.reshape(-1, 3), faces


def pokes(who):
    """Skin points that come out through the clothes, away from hems and openings."""
    skin, polys = seen(who.body)
    facing = np.zeros_like(skin)
    for f in polys:
        facing[list(f)] += np.cross(skin[f[2]]-skin[f[0]], skin[f[-1]]-skin[f[1]])
    hands = {g.index for g in who.body.vertex_groups if any(w in g.name for w in ("hand", "thumb", "index", "middle", "ring", "pinky"))}
    free = [i for i, v in enumerate(who.body.data.vertices) if not any(g.group in hands and g.weight > .1 for g in v.groups)]
    out = set()
    for ob in who.wears.values():
        points, faces = seen(ob)
        sides = {}
        for n, f in enumerate(faces):
            for i in range(len(f)):
                sides.setdefault(tuple(sorted((f[i], f[i-1]))), []).append(n)
        rim = {v for pair, found in sides.items() if len(found) == 1 for v in pair}
        edge = {n for n, f in enumerate(faces) if rim & set(f)}
        tree = BVHTree.FromPolygons(points.tolist(), faces)
        for i in free:
            p = skin[i]
            at, way, face, gap = tree.find_nearest(V(p), .02)
            if at is not None and face not in edge and gap > .003 and (V(p)-at).normalized().dot(way) > .8 and V(facing[i]).normalized().dot(way) > .5:
                out.add(i)
    return len(out)/len(skin)


def stands_and_stays_dressed():
    for name, spec in CAST.items():
        who = people.person(fresh(), name, FILM)
        who.pose(1)
        skin, _ = seen(who.body)
        everything = np.vstack([seen(ob)[0] for ob in (who.body, *who.wears.values())])
        head = skin[:, 2].max()-everything[:, 2].min()
        assert abs(head/who.details["height"]-1) < .03, (name, head, who.details["height"])
        assert abs(everything[:, 2].min()) < .012, (name, everything[:, 2].min())
        for pose in ({}, who.walk((0, 0, 0), (0, -3, 0), .3), who.walk((0, 0, 0), (0, -3, 0), .64), who.wave(.5),
                     dict(turn={"spine": (12, 0, 10), "chest": (12, 6, 10)})):
            who.pose(1, **pose)
            share = pokes(who)
            print(name, f"{share:.2%} of the skin comes through")
            assert share < .006, (name, round(share, 4), pose)
        assert set(who.wears) == set(spec["wear"]), who.wears


def nothing_shows_at_the_waist():
    """Rays from all around meet clothes, not skin, when a person sits, bends over, stretches or takes the longest steps."""
    path = FILM/"stride.bvh"
    path.write_text(walker.recording(seconds=4, speed=1.6))
    trunk = ("pelvis", "spine", "leg.L thigh", "leg.R thigh")
    for name in ("walter", "mira"):
        who = people.person(fresh(), name, FILM)
        names = [g.name for g in who.body.vertex_groups]
        tall = who.details["height"]
        for pose in (dict(at=(0, 0, -.42*tall), turn={"spine": (15, 0, 0)}), dict(turn={"pelvis": (45, 0, 0), "spine": (20, 0, 0), "chest": (10, 0, 0)}),
                     dict(turn={"spine": (-12, 10, 12), "chest": (-8, 8, 10)}, reach={"arm.L": (.2, -.1, 1.15*tall)}),
                     *(who.act(path, t, force=force) for t, force in ((1, 1), (1, 1.6), (1.2, 1.6), (1.4, 2)))):
            tr = who.pose(1, **pose)
            trees = {}
            for ob in (who.body, *who.wears.values()):
                points, faces = seen(ob)
                trees[ob] = BVHTree.FromPolygons(points.tolist(), faces), faces
            middle, bare, met = V(tr["pelvis"][0]), 0, 0
            for turn in range(0, 360, 6):
                way = V((sin(turn*pi/180), -sin((90-turn)*pi/180), 0))
                for k in range(-12, 13):
                    start = middle+way*1.2+V((0, 0, .008*k*tall))
                    hits = [(hit[3], hit[2], ob) for ob, (tree, _) in trees.items() for hit in [tree.ray_cast(start, -way, 1.2)] if hit[0] is not None]
                    if not hits:
                        continue
                    _, face, first = min(hits, key=lambda h: h[0])
                    met += 1
                    if first is who.body:
                        near = Counter()
                        for v in trees[first][1][face]:
                            near.update({names[g.group]: g.weight for g in first.data.vertices[v].groups})
                        bare += max(near, key=near.get) in trunk
            print(name, f"{bare} of {met} rays meet skin at the waist")
            assert met > 500 and bare <= .002*met, (name, bare, met, pose)


def arms_stay_outside():
    """A hand sent through the belly and the face stops at the surface, moves smoothly, and is exact again once it is free."""
    who = people.person(fresh(), "walter", FILM)
    tall = who.details["height"]
    tips = [n for n in who.joints if n.startswith(("index", "middle", "arm.R hand", "arm.R lower")) and (n.endswith(".R") or n.startswith("arm.R"))]
    for goal, free in ((V((-.02, -.02, .62*tall)), V((-.3, -.45, .62*tall))), (V((-.05, -.07, .87*tall)), V((-.25, -.45, .7*tall)))):
        path = [free.lerp(goal, sin(pi*k/47)**2) for k in range(48)]
        deepest, jolts, ends = {}, {}, {}
        for solid in (False, True):
            who.rig.animation_data_clear()
            for f, point in enumerate(path):
                who.pose(f+1, reach={"arm.R": point}, solid=solid)
            who.finish()
            seen_at, deep = [], 0
            for f in range(48):
                bpy.context.scene.frame_set(f+1)
                at = [who.rig.matrix_world @ who.rig.pose.bones[n].head for n in tips]
                seen_at.append([p[:] for p in at])
                if f % 4 == 0 or 20 < f < 27:
                    bones, still = {}, []
                    points, faces = seen(who.wears["knit_sweater"]) if goal.z < .8*tall else seen(who.body)
                    ob = who.wears["knit_sweater"] if goal.z < .8*tall else who.body
                    names = [g.name for g in ob.vertex_groups]
                    for v in ob.data.vertices:
                        bones[v.index] = not any(names[g.group].startswith(("arm", "thumb", "index", "middle", "ring", "pinky")) and g.weight > .1 for g in v.groups)
                    still = [face for face in faces if all(bones.get(i, False) for i in face)]
                    tree = BVHTree.FromPolygons(points.tolist(), still)
                    for p in at:
                        spot, way, _, gap = tree.find_nearest(p, .12)
                        if spot is not None:
                            deep = max(deep, -(p-spot).dot(way))
            deepest[solid], ends[solid] = deep, seen_at
            jolts[solid] = np.linalg.norm(np.diff(np.array(seen_at), 2, axis=0), axis=2).max()
        print(f"deepest {100*deepest[False]:.1f} -> {100*deepest[True]:.1f} cm, jolt {1000*jolts[False]:.0f} -> {1000*jolts[True]:.0f} mm")
        assert deepest[False] > .02 and deepest[True] < .012, deepest
        assert jolts[True] < 2.5*jolts[False]+.004, jolts
        for f in (0, 47):
            off = np.linalg.norm(np.array(ends[True][f])-np.array(ends[False][f]), axis=1)
            assert max(d for n, d in zip(tips, off) if "lower" not in n) < .006 and off.max() < .015, (f, off)


def rests_on_things():
    """Hips on a seat of any height, and a whole person flat on the floor."""
    who = people.person(fresh(), "walter", FILM)
    tall = who.details["height"]

    def lows(bones, share=.6):
        """Lowest shown point of what follows some bones."""
        out = []
        for ob in (who.body, *who.wears.values()):
            points, _ = seen(ob)
            names = [g.name for g in ob.vertex_groups]
            own = [i for i, v in enumerate(ob.data.vertices) if sum(g.weight for g in v.groups if names[g.group].startswith(bones)) > share]
            out += [points[own][:, 2].min()] if own else []
        return min(out)

    for height in (.2*tall, .3*tall):
        for lean in (-10, 25):
            pose = dict(at=(0, 0, -.2*tall), turn={"pelvis": (lean, 0, 0)}, reach={"leg.L": (.12, -.24*tall, 0), "leg.R": (-.12, -.24*tall, 0)})
            who.pose(1, **who.sit(height, **pose))
            hips, soles = lows(("pelvis",)), lows(("leg.L foot", "leg.L toes", "leg.R foot", "leg.R toes"))
            print(f"seat at {height:.2f} m: hips at {hips:.3f}, soles at {soles:.3f}")
            assert -.03 < hips-height < .03 and abs(soles) < .02, (height, lean, hips, soles)
    who.pose(1, **who.sit(2, hang=1, at=(0, 0, 2), yaw=90))                     # On a high wall, facing +X.
    low, tr = lows(("pelvis",)), who.pose(None, **who.sit(2, hang=1, at=(0, 0, 2), yaw=90))
    knee, ankle = tr[who.limbs["leg.L"]["bones"][1]][0], tr[who.limbs["leg.L"]["bones"][2]][0]
    assert abs(low-2) < .03 and knee.x > .2*tall and abs(knee.z-2) < .15 and ankle.z < 2-.17*tall and abs(ankle.x-knee.x) < .08*tall, (low, knee, ankle)
    path = Path(bpy.app.tempdir)/"lies.bvh"
    path.write_text(walker.recording(seconds=1, still=1, lies=4))
    parts = {"hips": ("pelvis",), "back": ("chest", "spine"), "head": ("head",), "left hand": ("arm.L hand", "middle1.L", "index1.L"), "right hand": ("arm.R hand", "middle1.R", "index1.R"),
             "feet": ("leg.L foot", "leg.R foot", "leg.L toes", "leg.R toes")}
    for seconds, lies in ((.5, False), (3.4, True), (4.6, True)):
        who.pose(1, **who.lie(0, **who.act(str(path), seconds)))
        low = {part: round(float(lows(bones)), 3) for part, bones in parts.items()}
        print("lies" if lies else "walks", low)
        assert min(low.values()) > -.03, low            # The brim of the hat may dip in.
        if lies:
            assert max(low["hips"], low["back"], low["head"]) < .035 and max(low["left hand"], low["right hand"]) < .06, low


def eyes_and_mouth():
    who = people.person(fresh(), "walter", FILM)
    ball = bpy.data.objects["Eyeballs"]

    def covered():
        """How much of the eyeball the lids hide from the front."""
        eye, skin = BVHTree.FromPolygons(*map(list, seen(ball))), BVHTree.FromPolygons(*map(list, seen(who.body)))
        at = who.pose(None)["eye.L"][0]
        hits = [(skin.ray_cast(at+V((x*.004, -.2, z*.002)), V((0, 1, 0)))[3], eye.ray_cast(at+V((x*.004, -.2, z*.002)), V((0, 1, 0)))[3])
                for x in range(-1, 2) for z in range(-1, 2)]
        return sum(s is not None and (e is None or s < e) for s, e in hits)/len(hits)
    who.pose(1)
    awake = covered()
    for key in who.sliders:
        who.sliders[key].value = 0
    who.pose(1, blink=1)
    bpy.context.view_layer.update()
    keep = {k: s.value for k, s in who.sliders.items()}
    assert keep["eye-left-closure"] == 1
    # pose(None) in covered() resets the face, so read the lids from the sliders again.
    eye, skin = BVHTree.FromPolygons(*map(list, seen(ball))), BVHTree.FromPolygons(*map(list, seen(who.body)))
    at = who.joints["eye.L"][1]
    shut = 0
    for z in range(-3, 4):
        s, e = (t.ray_cast(V((at.x, -.5, at.z+z*.0015)), V((0, 1, 0)))[3] for t in (skin, eye))
        shut += s is not None and (e is None or s < e)
    assert awake < .35 and shut == 7, (awake, shut)     # Even the lids of an old man leave the pupil free.
    # Both eyes point at what the person looks at.
    for point in ((0, -3, 1.6), (.8, -2, 1.5), (-1.5, -2, 1.9), (.3, -1.2, .9)):
        tr = who.pose(1, look=point)
        for bone in ("eye.L", "eye.R"):
            at, turned = tr[bone]
            off = degrees((V(point)-at).angle(turned @ V((0, -1, 0))))
            assert off < 2.5, (point, bone, off)
    # The jaw takes the beard and the lower teeth along.
    beard, teeth = next(ob for ob in bpy.data.objects if ob.name.startswith("Full beard")), bpy.data.objects["Teeth"]
    who.pose(1)
    before = [seen(ob)[0] for ob in (who.body, beard, teeth)]
    who.pose(1, face={"mouth-open": .6})
    for old, ob in zip(before, (who.body, beard, teeth)):
        drop = (old-seen(ob)[0])[:, 2].max()
        assert drop > .006, (ob.name, drop)
    for name in ("happy", "sad", "crying", "angry", "afraid", "surprised", "pain", "disgusted", "say o"):
        who.pose(1, face={name: 1.})
        moved = np.linalg.norm(seen(who.body)[0]-before[0], axis=1)
        assert moved.max() > .003, (name, moved.max())
        assert moved.max() < .04, (name, moved.max())
    for wrong, says in ((dict(face={"cross": 1}), "angry"), (dict(face={"sad": 3}), "0 to 1.5")):
        try:
            who.pose(1, **wrong)
        except ValueError as error:
            assert says in str(error), error
        else:
            raise AssertionError(wrong)
    try:
        people.person(bpy.context.scene, "nobody", FILM)
    except FileNotFoundError as error:
        assert "walter" in str(error)
    else:
        raise AssertionError("A missing person was accepted")


def cartoon():
    """The same person as in an animated film: everything still fits, and a face that starts later leaves the frames before it alone."""
    note = FILM/"assets/people/mira.json"
    drawn = json.loads(note.read_text())
    real = people.person(fresh(), "mira", FILM, cloth=False)
    tall = lambda who: (who.joints["head"][2]-who.joints["head"][1]).length
    wide = lambda who: np.ptp(seen(next(ob for ob in bpy.data.objects if ob.name.startswith("Eyeballs")))[0][:, 2])
    was, eyes = tall(real), wide(real)
    (FILM/"assets/people/mira_drawn.json").write_text(json.dumps({**drawn, "name": "mira_drawn", "cartoon": 1.}))
    who = people.person(fresh(), "mira_drawn", FILM, cloth=False)
    assert tall(who) > 1.25*was and wide(who) > 1.6*eyes, (tall(who)/was, wide(who)/eyes)
    skin, _ = seen(who.body)
    assert abs(skin[:, 2].max()-who.details["height"]) < .06, skin[:, 2].max()        # Skin below clothes is left out.
    teeth = bpy.data.objects["Teeth"]
    for k, mood in enumerate(({}, {}, {"happy": 1.}, {"angry": 1.}), 1):
        who.pose(k, look=(0, -3, 1.5), face=mood)
    who.finish(0)
    for k in (1, 4):                                    # Teeth stay behind closed lips.
        bpy.context.scene.frame_set(k)
        skin, polys = seen(who.body)
        front = BVHTree.FromPolygons(skin.tolist(), polys)
        spots = seen(teeth)[0]
        spots = spots[spots[:, 1] < np.percentile(spots[:, 1], 30)][::9]
        free = sum(front.ray_cast(V(p)+V((0, -.0005, 0)), V((0, -1, 0)))[0] is None for p in spots)
        assert free < .03*len(spots), (k, free, len(spots))
    # Eyes stay behind the lids: what the camera sees of them lies between the lids, not below or above.
    balls = next(ob for ob in bpy.data.objects if ob.name.startswith("Eyeballs"))
    for k in (1, 3):
        bpy.context.scene.frame_set(k)
        skin, polys = seen(who.body)
        front, spots, middle = BVHTree.FromPolygons(skin.tolist(), polys), seen(balls)[0], who.where("eyes", k)[2]
        shown = np.array([p for p in spots[::3] if front.ray_cast(V(p)+V((0, -.0003, 0)), V((0, -1, 0)))[0] is None])
        high = np.ptp(spots[:, 2])
        assert len(shown) > 20 and np.abs(shown[:, 2]-middle).max() < .47*high, (k, len(shown), np.abs(shown[:, 2]-middle).max()/high)
    slider = who.body.data.shape_keys.key_blocks["mouth-corner-puller"]
    smile = []
    for k in (1, 2, 3):
        bpy.context.scene.frame_set(k)
        smile.append(slider.value)
    assert max(smile[:2]) < .01 and smile[2] > .7, smile


def alive_and_speaking():
    who = people.person(fresh(), "kai", FILM)
    shut = [who.alive(k/24)["blink"] for k in range(24*30)]
    blinks = sum(a < .5 <= b for a, b in zip(shut, shut[1:]))
    assert 5 <= blinks <= 12 and max(shut) > .95, (blinks, max(shut))
    glance = {tuple(round(c, 4) for c in who.alive(k/24, look=(0, -2, 1.2))["look"]) for k in range(240)}
    assert 6 < len(glance) < 16
    voice = Path(bpy.app.tempdir)/"voice.wav"
    with wave.open(str(voice), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"".join(struct.pack("<h", round(12000*sin(2*pi*(300 if k < 16000 else 2500)*k/16000)) if k % 16000 < 8000 else 0) for k in range(32000)))
    talk = who.voice(voice, start=1.)
    low, quiet, high = talk(1.25), talk(1.8), talk(2.25)
    assert low["mouth-open"] > .3 and high["mouth-open"] > .3 and quiet["mouth-open"] < .02, (low, quiet, high)
    assert low["mouth-pursing"] > low["mouth-retraction"] and high["mouth-retraction"] > high["mouth-pursing"], (low, high)
    assert talk(.5) == {} and talk(9) == {}
    for f in range(1, 25):
        who.pose(f, **who.alive(f/24, look=(0, -2, 1), face={"happy": .3, **talk(1+f/24)}))
    who.finish()
    assert who.body.data.shape_keys.animation_data.action
    # Everything still works after saving and opening the file.
    path = Path(bpy.app.tempdir)/"person.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    bpy.ops.wm.open_mainfile(filepath=str(path))
    body = next(ob for ob in bpy.data.objects if ob.name.startswith("Body"))
    values = set()
    for f in (1, 14, 20):
        bpy.context.scene.frame_set(f)
        values.add(round(body.data.shape_keys.key_blocks["mouth-open"].value, 3))
    assert len(values) > 1, values


def feelings():
    """Eyes lead, then brows, then mouth, then the head. Nothing jumps and the end is what the cue asks for."""
    who = people.person(fresh(), "mira", FILM)
    cues = [(0, {"sad": .1}, (-1.5, -4, 1.5)), (1, {"afraid": .8}, (2.5, -3, 1.5)), (3, {})]
    rows = [who.feel(f/24, cues) for f in range(120)]
    first = lambda key: next(f for f in range(24, 120) if abs(rows[f]["face"].get(key, 0)-rows[24]["face"].get(key, 0)) > .3*.8*dict(who._amounts({"afraid": 1})).get(key, 1))
    eye, brow, mouth = first("eye-left-opened-up"), first("eyebrows-left-up"), first("mouth-retraction")
    assert 24 < eye <= brow < mouth < 40, (eye, brow, mouth)
    way = lambda key: [(rows[f][key].x+1.5)/4 for f in range(120)]
    eyes, head = way("look"), way("aim")
    half = [next(f for f in range(120) if some[f] > .5) for some in (eyes, head)]
    assert 24 < half[0] < half[1]-2 and abs(head[70]-1) < .02, (half, head[70])
    for unit in {u for row in rows for u in row["face"]}:
        values = [row["face"].get(unit, 0) for row in rows]
        assert max(abs(b-a) for a, b in zip(values, values[1:])) < .35, unit
    calm = {k: v for k, v in rows[-1]["face"].items() if v > .02}
    assert not calm, calm
    left, right = (rows[60]["face"][f"eyebrows-{s}-up"] for s in ("left", "right"))
    assert .3 < left < .55 and left != right, (left, right)
    assert any(rows[f]["blink"] > .8 for f in range(24, 30)), "A far look comes with a blink"
    for f in (1, 24, 30, 60):
        who.pose(f, **rows[f])
    try:
        who.feel(0, [(2, {}), (1, {})])
    except ValueError:
        pass
    else:
        raise AssertionError("Cues out of order should be refused")


def seen_and_lit():
    """where() names the points a camera needs, a follow shot keeps the eyes in place, and the light comes along."""
    scene = fresh()
    who = people.person(scene, "mira", FILM)
    for f in range(1, 49):
        who.pose(f, **who.walk((0, 3, 0), (0, 0, 0), f/48))
    who.finish()
    for f in (1, 48):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        middle = sum((who.rig.matrix_world @ who.rig.pose.bones[n].matrix.translation for n in ("eye.L", "eye.R")), V())/2
        assert (who.where("eyes", f)-middle).length < 1e-3 and (who.where("arm.R hand", f)-who.where("arm.R", f)).length < 1e-6, f
    for wrong in (("nose", 1), ("eyes", 99)):
        try:
            who.where(*wrong)
        except ValueError:
            continue
        raise AssertionError(f"{wrong} should be refused")
    cam = looks.camera(scene)
    looks.track(cam, who, 1, 48, smooth=0, height=.5, at=(.6, .6))
    key, *_ = looks.subject_light(scene, who, side=-40)
    apart = []
    for f in (1, 48):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        spot = world_to_camera_view(scene, cam, who.where("eyes", f))
        assert abs(spot.x-.6) < 1e-3 and abs(spot.y-.6) < 1e-3, spot
        apart.append((key.matrix_world.translation-who.where("eyes", f)).length)
    assert max(apart)-min(apart) < .25, apart
    bpy.ops.mesh.primitive_plane_add(size=40)
    found = lambda: " ".join(row[1] for row in faults.scan(scene, [1, 48])[0])
    assert "floats" not in found() and "mira" not in found(), found()
    who.rig.location.z = .08
    assert "mira floats" in found() and "above Plane" in found(), found()


def strands_of_hair():
    """Real strands end where the cut says, stay outside the head, follow it exactly, fall forward when it bows and swing on after a stop."""
    people.make(FILM, "nora", preview=False, age=22, hair="strand_bob", hair_color="5a2418", wear=["tank_top", "slim_trousers"])
    people.make(FILM, "bert", preview=False, gender="man", hair="strand_crop", beard="strand_short_beard")
    who = people.person(fresh(), "nora", FILM)
    body, _ = seen(who.body)

    def spots(ob):
        data = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        flat = np.empty(3*len(data.points), np.float32)
        data.position_data.foreach_get("vector", flat)
        return flat.reshape(len(data.curves), -1, 3)
    who.pose(1)
    bpy.context.view_layer.update()
    hair, eye = spots(who.hair), who.joints["eye.L"][1]
    assert len(hair) > 20000
    chin = eye.z-.105*who.details["height"]/1.65
    ends = hair[:, -1, 2]
    assert abs(np.quantile(ends, .1)-chin) < .02 and ends.min() > chin-.06, (np.quantile(ends, (.0, .1, .5)), chin)
    faces = [f for f in seen(who.body)[1]]
    tree = BVHTree.FromPolygons(body.tolist(), faces)
    deep = [(V(p)-hit[0]).dot(hit[1]) for p in hair[::40, 1:].reshape(-1, 3) for hit in [tree.find_nearest(V(p))]]
    assert np.mean(np.array(deep) < -.001) < .01, np.mean(np.array(deep) < -.001)
    in_face = (np.abs(hair[:, :, 0]) < .03) & (hair[:, :, 1] < eye.y) & (hair[:, :, 2] < eye.z)
    assert in_face.any(1).mean() < .003, "Hair without a fringe leaves the face free"
    # A turned head takes its hair along. A bowed head lets it fall.
    for f in range(1, 31):
        who.pose(f, turn={"head": (0, 0, 60*min(1, f/6))})
    for f in range(31, 61):
        who.pose(f, turn={"head": (50*min(1, (f-30)/8), 0, 60)})
    who.finish()

    def local(f):
        """Hair seen from the head."""
        bpy.context.scene.frame_set(f)
        bone = who.rig.pose.bones["head"]
        undo = np.array(bone.bone.matrix_local @ bone.matrix.inverted())
        return spots(who.hair) @ undo[:3, :3].T+undo[:3, 3]
    rest, late, calm, still, bowed = (local(f) for f in (1, 3, 27, 30, 60))
    top = rest[:, :, 2] > eye.z+.05
    assert np.abs(rest-still)[top].max() < 1e-3 and np.abs(rest-bowed)[top].max() < 1e-3
    tips = lambda a, b: np.median(np.linalg.norm((a-b)[:, -1], axis=1))
    assert tips(late, still) > .006 and tips(calm, still) < .001, (tips(late, still), tips(calm, still))
    side = np.abs(rest[:, -1, 0]) > np.quantile(np.abs(rest[:, -1, 0]), .8)
    assert (bowed-rest)[side, -1, 1].mean() < -.02, "Hair at the sides falls forward"
    points, faces = seen(who.body)                      # Still at the bowed frame.
    tree = BVHTree.FromPolygons(points.tolist(), faces)
    deep = np.array([(V(p)-hit[0]).dot(hit[1]) for p in spots(who.hair)[::60, 1:].reshape(-1, 3) for hit in [tree.find_nearest(V(p))]])
    print(f"{(deep < -.004).mean():.1%} of the hair sinks into a bowed neck")
    assert (deep < -.004).mean() < .06
    people.make(FILM, "hugo", preview=False, gender="man", wear=["fedora"])
    capped = people.person(fresh(), "hugo", FILM)
    capped.pose(1)
    bpy.context.view_layer.update()
    crown = max(p[2] for p in seen(capped.wears["fedora"])[0])
    assert len(spots(capped.hair)) > 5000 and spots(capped.hair)[:, :, 2].max() < crown, "Hair stays under a hat"
    people.make(FILM, "sam", preview=False, gender="man", wear=["polo"])
    man = people.person(fresh(), "sam", FILM)
    man.pose(1)
    bpy.context.view_layer.update()
    skull = BVHTree.FromPolygons(*[x.tolist() if hasattr(x, "tolist") else [list(f) for f in x] for x in seen(man.body)])
    away = np.array([skull.find_nearest(V(p))[3] for p in spots(man.hair)[::40, -1]])
    assert np.quantile(away, .98) < .035 and spots(man.hair)[:, :, 2].min() > man.where("eyes")[2]-.09, "A short cut stays close to the head"
    man = people.person(fresh(), "bert", FILM)
    beard = spots(bpy.data.objects["Beard"])[:, 0]
    mouth = man.joints["eye.L"][1].z-.068*man.details["height"]/1.7
    assert (beard[:, 2] < mouth+.068*man.details["height"]/1.7).all() and beard[:, 2].min() < mouth-.03
    lips = (np.abs(beard[:, 0]) < .015) & (np.abs(beard[:, 2]-mouth) < .005)
    assert lips.mean() < .01, lips.mean()


def hands_that_act():
    """Hands land on faces, bodies, things and other people without a jolt, and carry what they hold."""
    sc = fresh()
    sc.frame_end = 150
    mira, bert = people.person(sc, "mira", FILM), people.person(sc, "bert", FILM)
    cup = bpy.data.objects.new("Cup", None)
    sc.collection.objects.link(cup)
    cup.location = put = V((-.25, -.42, 1.02))
    moves = {"arm.R": [(1, "nape"), (2.1, "heart"), (3.2, put, {"grip": .5, "size": .07}), (4.2, (-.2, -.3, 1.3), {"grip": .5, "size": .07}), (5.4, None)],
             "arm.L": [(1, "mouth"), (2.2, None), (3.4, (bert, "shoulder")), (4.6, (.3, -.4, .95), {"palm": (0, 0, -1), "hard": 1})]}
    for f in range(1, 151):
        t = (f-1)/24
        bert.pose(f, **bert.alive(t, at=(.5, -.35, 0), yaw=-60))
        mira.pose(f, **mira.hands(t, moves, **mira.alive(t, look=(.5, -.4, 1.6))))
    mira.carry(cup, "arm.R", 78, 110)
    mira.finish()
    bert.finish()
    places = {b: [] for b in ("arm.L lower", "arm.L hand", "arm.R lower", "arm.R hand", "chest")}
    turns = {b: [] for b in places}
    for f in range(1, 151):
        sc.frame_set(f)
        for b in places:
            now = mira.rig.matrix_world @ mira.rig.pose.bones[b].matrix
            places[b].append(now.to_translation())
            turns[b].append(now.to_quaternion())
    for b, at in places.items():
        jolt = np.linalg.norm(np.diff(np.array(at), 2, axis=0), axis=1).max()*24**2
        turn = max(min(a, 360-a) for a in (degrees(p.rotation_difference(q).angle) for p, q in zip(turns[b], turns[b][1:])))
        assert jolt < 110 and turn < 60, (b, jolt, turn)
    print("Fastest turn of a hand", round(turn), "degrees a frame")

    def palm(arm, f):
        middle, _, _, thick = touch._hand(mira, arm)
        at, turned = mira.posed[f][arm+" hand"]
        return at+turned @ (middle+mira.limbs[arm]["palm"]*thick)
    for arm, f, part, who in (("arm.R", 27, "nape", mira), ("arm.R", 54, "heart", mira), ("arm.L", 27, "mouth", mira), ("arm.L", 85, "shoulder", bert)):
        best = min((palm(arm, f)-touch.spot(who, part, f, s)[0]).length for s in (1, -1))
        assert best < .11, (part, best)
    sc.frame_set(85)
    names = {g.index: g.name for g in mira.body.vertex_groups}
    links = {n for chain in mira.plan.fingers["arm.L"] for n in mira.plan.chains[chain]}
    part = lambda wanted: [v.index for v in mira.body.data.vertices if any(g.weight > .5 and wanted(names[g.group]) for g in v.groups)]
    trees = [BVHTree.FromPolygons(at.tolist(), polys) for at, polys in map(seen, (bert.body, *bert.wears.values()))]
    skin = seen(mira.body)[0]
    fingers, palms = (min(tree.find_nearest(V(p))[3] for p in skin[part(wanted)] for tree in trees)
                      for wanted in (links.__contains__, lambda name: name.startswith("arm.L hand")))
    print(f"On the other shoulder the fingers are {fingers*1000:.1f} mm and the palm {palms*1000:.1f} mm from the shirt")
    assert min(fingers, palms) < .004 and palms < .02, "The hand floats beside the other shoulder"
    held = []
    for f in (78, 90, 110):
        at, turned = mira.posed[f]["arm.R hand"]
        sc.frame_set(f)
        held.append(turned.transposed() @ (cup.matrix_world.to_translation()-at))
    assert (held[0]-held[1]).length < .002 and (held[0]-held[2]).length < .002
    sc.frame_set(140)
    assert (cup.matrix_world.to_translation()-palm("arm.R", 110)).length < .08, "It stays where it was let go"
    for wrong in ({"arm.R": [(1, "elbowx")]}, {"arm.R": [(2, "chin"), (1, None)]}, {"arm.R": [(1, "chin", {"speed": 1})]}, {"leg.R": [(1, "chin")]}):
        try:
            mira.hands(.9, wrong)
        except ValueError:
            continue
        raise AssertionError(f"{wrong} went through")


for person, wanted in CAST.items():
    people.make(FILM, person, preview=False, **wanted)
only = sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
for check in (stands_and_stays_dressed, nothing_shows_at_the_waist, arms_stay_outside, rests_on_things, eyes_and_mouth, cartoon, alive_and_speaking, feelings, seen_and_lit, strands_of_hair, hands_that_act):
    if not only or check.__name__ in only:
        check()
        print(check.__name__, "ok")
