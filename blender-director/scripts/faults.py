"""Look for what viewers notice first: a hidden or blurred face, floating feet, a frozen body, burnt-out sky, a tree growing out of a head.

    faults.py FILM                   every shot, on the scenes and the newest rendered pictures
    faults.py FILM --ids s010,s020   some shots

trial.py and job.py run the same checks. They point to places worth a look. They do not replace watching the film.
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from math import degrees, pi
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Points of a face in meters, seen from between the eyes of an adult: left, back, up.
FACE = {"left eye": (.031, -.012, 0), "right eye": (-.031, -.012, 0), "nose": (0, -.032, -.040), "mouth": (0, -.022, -.070),
        "left cheek": (.045, 0, -.045), "right cheek": (-.045, 0, -.045), "chin": (0, -.012, -.108), "forehead": (0, -.012, .045)}
PLANTS = re.compile(r"grass|blade|reed|fern|leaf|leaves|flower|bush|weed|straw|clover", re.I)      # Feet sink into these.
HALF = .115                                      # Half the height of a head.
WHITE = ("cel", "ink", "paper")                  # Looks that may have pure white areas.


class Eye:
    """What the camera sees at one frame."""

    def __init__(self, scene):
        import bpy
        from mathutils import Matrix, Vector
        self.scene, self.cam, self.V = scene, scene.camera, Vector
        self.plants = {ob.name for ob in bpy.data.objects if ob.get("soft") or PLANTS.search(ob.name)}       # Repeated pieces are in no scene.
        self.graph = bpy.context.evaluated_depsgraph_get()
        real = self.cam.evaluated_get(self.graph)
        r = scene.render
        self.place = real.matrix_world.translation.copy()
        self.back = real.matrix_world.to_3x3().normalized()
        window = real.calc_matrix_camera(self.graph, x=r.resolution_x, y=r.resolution_y, scale_x=r.pixel_aspect_x, scale_y=r.pixel_aspect_y)
        flat = Matrix.LocRotScale(self.place, self.back.to_quaternion(), None)
        self.to_picture, self.lens = window @ flat.inverted(), real.data
        self.to_place = self.to_picture.inverted()

    def spot(self, point):
        """Where a point lies in the picture, from 0 at the left and top to 1, and how far in front of the camera."""
        p = self.to_picture @ self.V((*point, 1))
        deep = (self.back.transposed() @ (self.V(point)-self.place)).z*-1
        return (p.x/p.w+1)/2, (1-p.y/p.w)/2, deep

    def ray(self, u, v, skip=(), far=1e5):
        """The first thing seen at a place in the picture: object and distance."""
        p = self.to_place @ self.V((2*u-1, 1-2*v, .5, 1))
        return self.cast(self.place, (p.xyz/p.w-self.place).normalized(), skip, far)

    def cast(self, start, way, skip=(), far=1e5):
        gone = 0.
        for _ in range(40):
            if far-gone <= 0:
                break
            hit, spot, _, _, ob, _ = self.scene.ray_cast(self.graph, start+way*gone, way, distance=far-gone)
            if not hit:
                break
            gone = (spot-start).length
            if ob.name not in skip and not ob.hide_render:
                return ob.original, gone
            gone += max(1e-4, gone*1e-6)
        return None, far


def _people(scene):
    """Rigs with a head, and what belongs to each."""
    out = []
    for rig in scene.objects:
        if rig.type != "ARMATURE" or rig.hide_render or "head" not in rig.pose.bones:
            continue
        own = {ob.name for ob in rig.children_recursive}
        own |= {ob.name for ob in scene.objects if any(m.type == "ARMATURE" and m.object == rig for m in ob.modifiers)}
        if own:
            out.append((rig, own))
    return out


class Someone:
    """The head and feet of one person at one frame."""

    def __init__(self, eye, rig, own):
        from mathutils import Vector
        self.eye, self.rig, self.own, self.name = eye, rig, own, rig.name.split(" •")[0]
        real = rig.evaluated_get(eye.graph)
        self.scale = real.matrix_world.median_scale
        self.moved = lambda bone: real.matrix_world @ real.pose.bones[bone].matrix @ rig.data.bones[bone].matrix_local.inverted()
        bones, head = rig.data.bones, self.moved("head")
        self.size_of_body = self.scale*max(max(b.head_local.z, b.tail_local.z) for b in bones)/1.75        # 1 for an adult.
        eyes = [n for n in bones.keys() if n in ("eye.L", "eye.R")]
        if len(eyes) == 2:
            a, b = (bones[n].head_local for n in eyes)
            between, self.unit = (a+b)/2, (a-b).length/.062
        else:
            low, high = bones["head"].head_local, bones["head"].tail_local
            self.unit = max(.2, (high-low).length/.20)
            between = low.lerp(high, .5)+Vector((0, -.09*self.unit, 0))
        self.at = lambda p: head @ (between+Vector(p)*self.unit)
        self.middle = self.at((0, .08, .01))
        self.ahead = (head.to_3x3() @ Vector((0, -1, 0))).normalized()
        self.looks = [(self.moved(n).to_3x3() @ Vector((0, -1, 0))).normalized() for n in eyes]
        self.size = self.unit*self.scale
        self.round = max(.15*self.size, rig.get("skull", 0)*self.scale)

        def inside(p):
            u, v, deep = eye.spot(p)
            return deep > 0 and -.02 < u < 1.02 and -.02 < v < 1.02
        self.seen = inside(self.at((0, 0, -.03)))
        up = eye.back @ Vector((0, HALF*self.size, 0))   # As tall as a ball, however far the head bows.
        self.top, self.chin = eye.spot(self.middle+up), eye.spot(self.middle-up)
        self.tall = abs(self.top[1]-self.chin[1])
        self.facing = degrees(self.ahead.angle(eye.place-self.middle))

    def bones(self):
        return [tuple(self.moved(b.name) @ b.head_local) for b in self.rig.data.bones if not b.name.startswith("eye")]

    def stands(self):
        """False for someone who sits, lies or hangs, so their feet may be anywhere."""
        hip = next((b for b in self.rig.data.bones if b.name.split()[-1].split(".")[0] == "thigh"), None)
        if not hip:
            return False
        rest, V = hip.head_local.z, self.eye.V
        ob, far = self.eye.cast(self.moved(hip.name) @ hip.head_local, V((0, 0, -1)), self.own, 9*self.scale)
        return bool(ob) and far > .6*rest*self.scale

    def feet(self):
        """How far the lowest part of the shoes is above what lies below, and what that is. None without feet or ground."""
        gaps, V = [], self.eye.V
        for b in self.rig.data.bones:
            if b.name.split()[-1].split(".")[0] not in ("foot", "toes", "toe"):
                continue
            for end in (b.head_local, b.tail_local):
                p = self.moved(b.name) @ V((end.x, end.y, 0))
                up = .35*self.size_of_body
                ob, far = self.eye.cast(p+V((0, 0, up)), V((0, 0, -1)), self.own | self.eye.plants, 3*self.size_of_body)
                if ob:
                    gaps.append((up*-1+far, ob.name))
        return min(gaps, default=None)


def _hair_cover(eye, one, points):
    """How much of each spot of the face lies behind strands of hair, from 0 to 1."""
    import numpy as np
    out = np.zeros(len(points))
    for ob in (eye.scene.objects[n] for n in one.own):
        if ob.type != "CURVES" or ob.hide_render:
            continue
        real = ob.evaluated_get(eye.graph)
        data = real.data
        spots = np.empty(3*len(data.points), np.float32)
        data.position_data.foreach_get("vector", spots)
        steps = len(data.points)//max(1, len(data.curves))
        spots = spots.reshape(-1, steps, 3) @ np.array(real.matrix_world.to_3x3()).T+np.array(real.matrix_world.translation)
        size = np.empty(len(data.points), np.float32)
        if "radius" not in data.attributes:
            continue
        data.attributes["radius"].data.foreach_get("value", size)
        middle, between = (spots[:, 1:]+spots[:, :-1])/2, np.linalg.norm(np.diff(spots, axis=1), axis=2)
        area = (between*2*size.reshape(-1, steps)[:, 1:]).ravel()
        away = middle.reshape(-1, 3)-np.array(eye.place)
        for k, p in enumerate(points):
            way = np.array(p-eye.place)
            far = np.linalg.norm(way)
            way /= far
            along = away @ way
            near = np.linalg.norm(away-along[:, None]*way, axis=1) < .008*one.size
            out[k] += area[near & (along < far+.005) & (along > 0)].sum()/(pi*(.008*one.size)**2)
    return 1-np.exp(-out)


def _face(eye, one):
    """Which parts of a face something covers, and what does."""
    covered, points = {}, {name: one.at(p) for name, p in FACE.items()}
    behind = _hair_cover(eye, one, list(points.values()))
    for (name, p), hair in zip(points.items(), behind):
        way = p-eye.place
        turned = one.facing > 35 and name.split()[0] in ("left", "right") and (p-one.at((0, 0, -.03))).dot(way.normalized()) > .012*one.size
        if turned:                                      # The far side of a face in half profile.
            continue
        start, unit = eye.place, way.normalized()
        ob, far = eye.cast(start, unit, (), way.length-.012*one.size)
        if ob and ob.name in one.own and (start+unit*far-one.middle).length < one.round:
            ob = ob if ob.get("soft") or ob.name in ("Hair", "Beard") or "hair" in ob.name.lower() else None
        covered[name] = ob.name if ob else "hair" if hair > .6 else None
    return covered


def _blur(eye, distance):
    """The size of a point out of focus, as a share of the picture's width."""
    lens = eye.lens
    if lens.type != "PERSP" or not lens.dof.use_dof:
        return 0.
    if lens.dof.focus_object:
        sharp = eye.spot(lens.dof.focus_object.evaluated_get(eye.graph).matrix_world.translation)[2]
    else:
        sharp = lens.dof.focus_distance
    f, scale = lens.lens/1000, max(eye.scene.unit_settings.scale_length, 1e-6)
    distance, sharp = max(distance*scale, .01), max(sharp*scale, f*1.01)
    return abs(distance-sharp)/distance*f*f/(max(lens.dof.aperture_fstop, .01)*(sharp-f))/(lens.sensor_width/1000)


def _behind(eye, one):
    """Something narrow right above a head that looks as if it grew there."""
    u, top = one.top[0], min(one.top[1], one.chin[1])
    shape = eye.scene.render.resolution_y/eye.scene.render.resolution_x
    wide = one.tall*shape*.75                           # Half of what a head measures across, twice for the sides.
    rows = {}
    for k in range(1, 7):
        v = top-one.tall*.11*k
        if v < 0:
            break
        middle = [eye.ray(u+wide*x/20, v, one.own) for x in range(-9, 10, 2)]
        sides = [eye.ray(u+wide*x, v, one.own) for x in (-1.5, -1.15, 1.15, 1.5)]
        others = {ob.name for ob, _ in sides if ob}
        for name in {ob.name for ob, _ in middle if ob and ob.name not in others}:
            far = min(d for ob, d in middle if ob and ob.name == name)
            if rows.get(name, 0) == k-1 and not any(ob and d < far*1.2 for ob, d in sides):
                rows[name] = k
    grown = [name for name, k in rows.items() if k >= 3]
    if grown:
        return grown[0]

    def skyline(x):
        """How many heads above this head something still stands, and what."""
        high, last = 0., None
        for k in range(1, 13):
            ob, _ = eye.ray(u+wide*x, max(0., top-one.tall*.25*k), one.own)
            if not ob or top-one.tall*.25*k < 0:
                break
            high, last = .25*k, ob.name
        return high, last
    middle, sides = max(skyline(x) for x in (-.5, 0, .5)), [max(skyline(x)[0] for x in xs) for xs in ((-2.6, -3.4), (2.6, 3.4))]
    return middle[1] if .5 <= middle[0] < 3 and max(sides) < middle[0]-.5 else None


def _frozen(rig, first, last):
    """The longest time in which no joint moves, as its first frame and its number of frames. None without animation."""
    data = rig.animation_data
    if not data or not data.action:
        return None
    bags = [strip.channelbag(data.action_slot) for layer in data.action.layers for strip in layer.strips]
    curves = [c for bag in bags if bag for c in bag.fcurves if c.data_path.startswith("pose.bones") and len(c.keyframe_points) > 1]
    still = [all(abs(c.evaluate(f+1)-c.evaluate(f)) < 2e-5 for c in curves) for f in range(first, last)]
    best = start = 0, first
    for f, same in zip(range(first, last), still):
        start = (start[0]+1, start[1]) if same else (0, f+1)
        best = max(best, start, key=lambda run: run[0])
    return best[1], best[0]


def scan(scene, frames, steps=9):
    """Everything found in the scene. The frames are the ones that were or will be drawn. Movement is judged on more of them."""
    import bpy
    was, found, one_by_one = scene.frame_current, [], {}
    first, last, fps = scene.frame_start, scene.frame_end, scene.render.fps/scene.render.fps_base
    people = _people(scene)
    apart = sorted({round(first+(last-first)*k/(steps-1)) for k in range(steps)})

    def say(frame, what, do):
        found.append((frame, what, do))
    track, sizes = {rig.name: [] for rig, _ in people}, {}
    for frame in sorted({*frames, *apart}):
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        eye = Eye(scene)
        crowd = [Someone(eye, rig, own) for rig, own in people]
        if frame in apart:
            for one in crowd:
                sizes[one.rig.name] = one.size_of_body
                track[one.rig.name].append((one.bones(), one.feet(), one.seen and one.tall > .03,
                                        one.looks and min(degrees(w.angle(eye.place-one.middle)) for w in one.looks), one.tall, one.stands()))
        if frame not in frames:
            continue
        shown = sorted((one for one in crowd if one.seen and one.tall > .035), key=lambda one: -one.tall)
        near = [eye.ray((i+.5)/7, (j+.5)/5) for i in range(7) for j in range(5)]
        close = {}
        for ob, far in near:
            if ob and far < max(.2, 3*eye.lens.clip_start):
                close[ob.name] = close.get(ob.name, 0)+1
        for name, count in close.items():
            if count > 5:
                say(frame, f"{name} is right in front of the lens and covers about {count/35:.0%} of the picture", "Move the camera or that object")
        one_by_one[frame] = [dict(name=one.name, box=[one.top[0], min(one.top[1], one.chin[1]), one.tall], facing=round(one.facing)) for one in shown[:3]]
        blurs = [(_blur(eye, eye.spot(one.middle)[2]), one) for one in shown if one.tall > .10]
        if blurs and min(b for b, _ in blurs) > .0045:
            blur, one = blurs[0]
            say(frame, f"{one.name} is out of focus, by {blur*1920:.0f} pixels in a full HD picture", f"Focus the camera on {one.name}, for example dof.focus_object, or raise the f-stop")
        for one in shown[:3]:
            if one.facing < 75 and one.tall > .07:
                hidden = _face(eye, one)
                eyes = [hidden[n] for n in ("left eye", "right eye") if n in hidden]
                gone = [x for x in hidden.values() if x]
                if len(gone) >= .5*len(hidden) or eyes and all(eyes):
                    what = max(set(gone), key=gone.count)
                    say(frame, f"{what} hides the face of {one.name}", "Move it, turn the head, or choose another camera angle. For hair use a shorter fringe")
            if one.top[1] < -.015 and one.chin[1] > .1 and one.tall < .62:
                say(frame, f"The top edge cuts off the head of {one.name}", "Tilt the camera up, or go much closer")
            if one.tall > .05 and one.top[1] > .02:
                name = _behind(eye, one)
                if name:
                    say(frame, f"{name} stands right behind {one.name} and looks as if it grew out of the head", "Move the camera or the object sideways")
    for rig, own in people:
        rows = track[rig.name]
        seen = [row for row in rows if row[2]]
        if len(seen) < .4*len(rows):
            continue
        scale, name = sizes[rig.name], rig.name.split(" •")[0]      # Two centimeters are nothing for a giant and a lot for a mouse.
        far = max(sum((a-b)**2 for a, b in zip(p, q))**.5 for row in rows for p, q in zip(row[0], rows[0][0]))
        if (last-first)/fps > 1.2 and far < .004*scale:
            say(first, f"{name} does not move at all", "Use alive() on every frame, or a recorded movement. Even someone asleep breathes")
        else:
            held = _frozen(rig, first, last)
            if held and held[1] >= .9*fps:
                say(held[0], f"{name} freezes for {held[1]/fps:.1f} s", "Keep breath, glances and small shifts of weight going, for example with alive() on every frame")
        rows = [row for row in rows if row[5]]
        gaps = [row[1] for row in rows if row[1]]
        air = [g for g, _ in gaps if .02*scale < g < .25*scale]
        if gaps and len(air) > .7*len(rows):
            say(first, f"{name} floats {min(air)*100:.2g} cm above {gaps[0][1]}", "Lower the person to the ground, for example with land.height")
        deep = [g for g, _ in gaps if g < -.035*scale]
        if gaps and len(deep) > .5*len(rows):
            say(first, f"The feet of {name} are {-max(deep)*100:.2g} cm below the surface of {gaps[0][1]}", "Lift the person to the ground, for example with land.height")
        if sum(row[3] != [] and row[3] < 4 and row[4] > .12 for row in track[rig.name]) > .6*len(track[rig.name]):
            say(first, f"{name} stares into the lens", "Give look= a point in the story, beside the camera")
    scene.frame_set(was)
    return found, one_by_one


def judge(picture, faces, style):
    """What a drawn picture shows. It comes as rows, columns and colors from 0 to 1, top row first."""
    import numpy as np
    found = []
    light = picture @ np.array([.2126, .7152, .0722])
    high, wide = light.shape
    if style not in WHITE:
        burnt = (picture.max(2) > .985) & (picture.min(2) > .88)       # In finished films even the sun's glow stops at about .96.
        if burnt.mean() > .02:
            y, x = (a.mean() for a in np.nonzero(burnt))
            where = ("top" if y < .4*high else "bottom" if y > .6*high else "middle")+(" left" if x < .4*wide else " right" if x > .6*wide else "")
            found.append((f"{burnt.mean():.0%} of the picture is burnt out to white, mostly at the {where}", "Lower that light or the sky, or its color in land.air"))
        low, half_way, top = np.quantile(light, (.04, .5, .995))
        if top-low < .30 and half_way > .12:            # A dark scene may be dark.
            found.append(("The picture is flat, with nearly the same brightness everywhere", "Let one side be brighter, darken the background or add an edge light"))
    for face in faces[:1]:
        u, v, tall = face["box"]
        if tall < .08 or style in WHITE:
            continue
        half = .33*tall*high
        x, y0, y1 = u*wide, v*high, (v+tall)*high
        rows = slice(max(0, int(y0+.35*(y1-y0))), max(1, int(y1)))
        inner = light[rows, max(0, int(x-half*.7)):max(1, int(x+half*.7))]
        if inner.size < 30:
            continue
        if face["facing"] < 75 and np.quantile(inner, .85) < .10:
            found.append((f"The face of {face['name']} is too dark to read", "Raise key or fill in looks.subject_light"))
        rows = slice(max(0, int(y0)), max(1, int(y0+.8*(y1-y0))))
        head = light[rows, max(0, int(x-half)):max(1, int(x+half))]
        sides = np.concatenate([light[rows, max(0, int(x-2.4*half)):max(0, int(x-1.4*half))].ravel(), light[rows, min(wide, int(x+1.4*half)):min(wide, int(x+2.4*half))].ravel()])
        beside = [picture[rows, max(0, int(a)):max(0, int(b))].reshape(-1, 3) for a, b in ((x-2.4*half, x-1.4*half), (x+1.4*half, x+2.4*half))]
        tones = [np.median(c, 0) for c in (picture[rows, max(0, int(x-half)):max(1, int(x+half))].reshape(-1, 3), np.concatenate(beside))] if sides.size > 30 else None
        if tones and np.abs(tones[0]-tones[1]).max() < .035 and head.std() < .055:
            found.append((f"The head of {face['name']} melts into the background", "Add an edge light with looks.subject_light, haze behind, or a brighter or darker background"))
    return found


def gather(shot, found):
    """One line for each fault, with all frames that show it."""
    out = {}
    for frame, what, do in found:
        key = "".join(c for c in what if not c.isdigit())
        out.setdefault(key, dict(shot=shot, frames=[], fault=what, **{"try": do}))["frames"].append(frame)
    return list(out.values())


def _picture(path):
    import bpy
    import numpy as np
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        flat = np.empty(len(image.pixels), np.float32)
        image.pixels.foreach_get(flat)
        return flat.reshape(image.size[1], image.size[0], -1)[::-1, :, :3]
    finally:
        bpy.data.images.remove(image)


def inspect(scene, frames, pictures, style):
    """Runs in Blender. Pictures are files that show the same frames."""
    found, faces = scan(scene, frames)
    for frame, path in zip(frames, pictures):
        if path and Path(path).is_file():
            found += [(frame, *row) for row in judge(_picture(path), faces.get(frame, []), style)]
    return found


def film(root, ids=None, movie=None, each=5):
    """Check built shots. Pictures come from a finished movie of the whole film."""
    import director
    import media
    root = director.project(root)
    f = director.validate(director.load(root/"film.json"))
    shots, out, builder = director.select(f, ids), [], director.blender_digest()
    with tempfile.TemporaryDirectory(dir=root) as temp:
        for s in shots:
            if not director.built(root, f, s, builder):
                director.build(root, f, [s])
            a, n = s["start"], s["frames"]
            frames = sorted({a+round((n-1)*(k+.5)/each) for k in range(each)})
            pictures = []
            for frame in frames if movie else ():
                path = Path(temp)/f"{s['id']}-{frame}.png"
                at = (s["offset"]+frame-a+.5)/f["fps"]
                subprocess.run([*media.command(), "-ss", f"{at-.5/f['fps']:.5f}", "-i", str(movie), "-frames:v", "1", "-vf", "scale=640:-2", str(path)], check=True)
                pictures.append(str(path))
            cfg = Path(temp)/f"{s['id']}.json"
            answer = cfg.with_suffix(".out")
            cfg.write_text(json.dumps(dict(frames=frames, pictures=pictures, style=s["style"], out=str(answer))))
            job = subprocess.run([director.require_blender(), "-b", "--factory-startup", "--disable-autoexec", str(director.source(root, s)),
                                  "--python-exit-code", "1", "-P", __file__, "--", str(cfg)], capture_output=True, text=True)
            if job.returncode or not answer.is_file():
                raise RuntimeError(f"Could not check {s['id']}:\n"+"\n".join((job.stdout+job.stderr).strip().splitlines()[-15:]))
            out += gather(s["id"], [tuple(row) for row in json.loads(answer.read_text())])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("film")
    ap.add_argument("--ids", help="shots, separated by commas")
    ap.add_argument("--movie", help="a finished movie of the whole film, to check its pictures too")
    ap.add_argument("--each", type=int, default=5, help="frames of each shot (default 5)")
    a = ap.parse_args()
    try:
        found = film(a.film, a.ids, a.movie, a.each)
        print(json.dumps(dict(faults=found) if found else dict(faults=[], note="Nothing obvious. Watch the film all the same."), indent=1))
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as e:
        sys.exit(str(e))


if __name__ == "__main__":
    if "bpy" in sys.modules:
        import bpy
        job = json.loads(Path(sys.argv[sys.argv.index("--")+1]).read_text())
        Path(job["out"]).write_text(json.dumps(inspect(bpy.context.scene, job["frames"], job["pictures"], job["style"])))
    else:
        main()
