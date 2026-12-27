"""Faces that act: a gaze, blinks, moods and speech for any character with a head. Runs inside Blender with rigs.py.

    import faces
    cat = faces.Creature("Cat", scene, plan, [body], eyes={"at": (.028, .30), "size": .016, "iris": (.3, .5, .1), "pupil": "slit"},
                         mouth={"at": .26, "wide": .05}, brows={"color": (.02, .02, .02)})
    cat.pose(f, **cat.alive(t, look=(0, -2, .5), face={"happy": .6}))"""
from __future__ import annotations

from math import asin, atan2, cos, degrees, exp, floor, hypot, pi, radians, sin, sqrt
from pathlib import Path
import re
import subprocess

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector as V
from mathutils.bvhtree import BVHTree

import media
import people
import rigs
from rigs import ease

# Expressions as amounts of single face shapes. Names without left or right move both sides.
MOODS = {
    "happy": {"mouth-corner-puller": .8, "mouth-part-later": .25, "eye-slit": .3, "eyebrows-up": .1},
    "sad": {"eyebrows-inner-up": .9, "eyebrows-down": .15, "mouth-depression": .55, "eye-closure": .16, "mouth-elevation": .25},
    "crying": {"eyebrows-inner-up": 1., "eyebrows-down": .45, "eye-closure": .55, "eye-slit": .4, "mouth-depression-retraction": .3,
               "mouth-depression": .4, "mouth-elevation": .4},
    "angry": {"eyebrows-down": 1., "eye-slit": .45, "mouth-compression": .5, "nose-dilatation": .6},
    "afraid": {"eyebrows-up": .5, "eyebrows-inner-up": .7, "eye-opened-up": .9, "mouth-retraction": .5, "mouth-open": .15},
    "surprised": {"eyebrows-up": 1., "eye-opened-up": .8, "mouth-open": .4},
    "pain": {"eyebrows-down": .9, "eyebrows-inner-up": .4, "eye-closure": .6, "eye-slit": .5, "mouth-upward-retraction": .6, "nose-compression": .5,
             "mouth-open": .12},
    "disgusted": {"nose-elevation": .8, "eyebrows-down": .5, "eye-slit": .4, "mouth-depression": .4},
    "laughing": {"mouth-corner-puller": 1., "mouth-open": .45, "eye-slit": .6, "eyebrows-up": .3},
    "sly": {"mouth-corner-puller": .9, "eyebrows-down": .7, "eye-slit": .35, "eye-closure": .12},
    "worried": {"eyebrows-inner-up": .8, "eye-opened-up": .3, "mouth-retraction": .25, "mouth-depression": .2},
    "screaming": {"mouth-open": 1., "mouth-retraction": .4, "eye-opened-up": 1., "eyebrows-up": .8, "eyebrows-inner-up": .5},
    "tired": {"eye-closure": .45, "eyebrows-inner-up": .3, "mouth-depression": .15},
}
# Drawn characters show a fright with the whole face: the jaw drops, the corners of the mouth fall and the pupils shrink.
STRONG = {**MOODS,
    "happy": {**MOODS["happy"], "eye-pupil-wide": .5},
    "afraid": {"eyebrows-up": .3, "eyebrows-inner-up": 1.1, "eye-opened-up": 1.1, "mouth-open": .5, "mouth-depression": .75, "mouth-retraction": .2, "eye-pupil-small": .8},
    "surprised": {"eyebrows-up": 1.2, "eye-opened-up": 1.1, "mouth-open": .62, "mouth-pursing": .75, "eye-pupil-small": .5},
    "worried": {"eyebrows-inner-up": 1., "eye-opened-up": .35, "mouth-depression": .5, "mouth-pursing": .25, "mouth-open": .06, "eye-pupil-small": .3},
    "screaming": {**MOODS["screaming"], "eyebrows-inner-up": .8, "mouth-open": 1.1, "mouth-depression": .5, "eye-pupil-small": 1.}}
# What the whole body does with a feeling: degrees that spine, chest, neck and head bend forwards, how far the shoulders rise and the arms leave the body,
# the tilt of the head, how far it sinks and draws back in leg lengths, and how far the elbows bend.
BODY = {
    "happy": (-2, -5, 0, -4, 4, 5, 4, -.01, 0, 9), "sad": (7, 9, 7, 9, -7, -2, 3, .035, .02, 2), "crying": (8, 12, 6, 13, 9, -3, 0, .05, .02, 14),
    "angry": (6, 5, 2, 6, 6, 9, 0, .045, -.05, 18), "afraid": (-5, 9, 5, -5, 14, -4, 0, .08, .08, 48), "surprised": (-5, -5, -2, -4, 8, 6, 0, -.02, .04, 26),
    "pain": (9, 12, 4, 8, 10, -3, 5, .07, 0, 36), "disgusted": (-5, -2, -2, 4, 5, 0, -8, .01, .06, 16), "laughing": (-5, -6, -2, -9, 7, 6, 3, .01, .02, 20),
    "sly": (3, 5, 1, 6, 5, 2, 7, .02, 0, 24), "worried": (2, 6, 3, 3, 9, -3, 5, .03, .02, 30), "screaming": (-6, -5, -2, -8, 12, 8, 0, .05, .05, 44),
    "tired": (6, 9, 5, 9, -8, -2, 3, .05, 0, 0)}
SAME = {"smile": "happy", "smiling": "happy", "joy": "happy", "laugh": "laughing", "fear": "afraid", "scared": "afraid", "frightened": "afraid", "terrified": "screaming",
        "scream": "screaming", "shocked": "surprised", "surprise": "surprised", "anger": "angry", "furious": "angry", "sadness": "sad", "cry": "crying", "grin": "sly",
        "wicked": "sly", "evil": "sly", "smug": "sly", "disgust": "disgusted", "concerned": "worried", "nervous": "worried", "sleepy": "tired", "hurt": "pain"}
SOUNDS = {
    "say a": {"mouth-open": .5}, "say e": {"mouth-open": .22, "mouth-retraction": .35}, "say i": {"mouth-open": .1, "mouth-retraction": .5},
    "say o": {"mouth-open": .35, "mouth-pursing": .45}, "say u": {"mouth-open": .1, "mouth-protusion": .4, "mouth-pursing": .6},
    "say m": {"mouth-compression": .35}, "say f": {"mouth-open": .06, "mouth-elevation": .35},
}


class Faced(rigs.Rig):
    """A rigs.Rig that looks at things and has a face. People and creatures share this."""
    sliders, moods = {}, MOODS                          # Single face shapes this character has, and what its expressions are made of.
    lids = {"left": 0., "right": 0.}                    # How far the upper lids open further at rest.
    droop, acting = .5, .5                              # How far the lids follow eyes that look down, and how much the body shows a feeling.

    def _amounts(self, face):
        """Expression names and single face shapes, mixed into one amount for each slider."""
        out = {}
        for name, amount in face.items():
            if not 0 <= amount <= 1.5:
                raise ValueError(f"Use 0 to 1.5 for {name}")
            for unit, part in {**SOUNDS, **self.moods}.get(SAME.get(name, name), {name: 1.}).items():
                first, _, rest = unit.partition("-")
                sides = unit, f"{first}-left-{rest}", f"{first}-right-{rest}"
                both = [u for u in sides if u in self.sliders]
                if not both and self.sliders and any(u in people.UNITS for u in sides):
                    continue                            # Creatures have fewer shapes than people.
                if not both:
                    raise ValueError(f"No expression called {name}. Use {', '.join((*MOODS, *SOUNDS))}, or a single shape: "
                                     + ", ".join(dict.fromkeys(re.sub("-(left|right)-", "-", u) for u in self.sliders)))
                for u in both:
                    out[u] = out.get(u, 0.)+part*amount
        return out

    def pose(self, frame, look=None, attention=.7, face=None, blink=0., turn=None, aim=None, **rest):
        """rigs.Rig.pose() for a character with a face.

        look        a world point for the eyes. The head follows as far as attention says, from 0 to 1.
        aim         a world point for the head where it differs from the eyes, such as a head that has not caught up yet
        face        {expression: amount}, for example {"sad": .8, "mouth-open": .2}
        blink       0 open to 1 closed"""
        turn, amounts, eyes = dict(turn or {}), self._amounts(face or {}), [n for n in ("eye.L", "eye.R") if n in self.joints]
        if look is None:
            turn.update({eye: angles for eye in eyes if eye not in turn and (angles := self._eye(eye))})
            tr = super().pose(frame, turn=turn, **rest)
        else:
            look, tr = V(look), super().pose(None, turn=turn, **rest)
            self._gaze(tr, turn, look if aim is None else V(aim), attention)
            tr = super().pose(None, turn=turn, **rest)
            turn.update(self._pair({eye: self._toward(tr, "head", look, self.joints[eye][1]) for eye in eyes}))
            tr = super().pose(frame, turn=turn, **rest)
            down = sum(turn[eye][0] for eye in eyes)/max(1, len(eyes))          # The lids travel with the eyes.
            for u, amount in ((("closure", self.droop*down/30) if down > 0 else ("opened-up", .45*-down/24)),):
                for s in self.lids:
                    amounts[f"eye-{s}-{u}"] = amounts.get(f"eye-{s}-{u}", 0)+amount
        for s, lift in self.lids.items():
            amounts[f"eye-{s}-opened-up"] = amounts.get(f"eye-{s}-opened-up", 0)+lift
            key = f"eye-{s}-closure"
            amounts[key] = min(1., max(amounts.get(key, 0), blink, amounts.get(key, 0)*(1-blink)+blink))
            if blink:
                for other in ("opened-up", "slit"):
                    amounts[f"eye-{s}-{other}"] = amounts.get(f"eye-{s}-{other}", 0)*(1-blink)
        self._show(frame, amounts, {eye: turn.get(eye, (0, 0, 0)) for eye in eyes})
        return tr

    def _eye(self, eye):
        """How an eye rests, where that is not straight ahead."""

    def _reach(self, eye):
        """The degrees between which an eye can turn sideways."""
        return -36., 36.

    def _pair(self, ways):
        """Turn the eyes toward a point: {eye: (degrees down, sideways)}. Two eyes that face forwards move as one and only meet each other
        halfway for near things. When one reaches its limit the other stops too. Eyes at the sides of a head go their own way."""
        low, high = (pick(ends) for pick, ends in zip((max, min), zip(*(self._reach(eye) for eye in ways)))) if ways else (0, 0)
        if len(ways) == 2 and high-low > 30:
            nod, middle = (sum(way[i] for way in ways.values())/2 for i in (0, 1))
            near = max(0., min(8., (ways["eye.R"][1]-ways["eye.L"][1])/2))
            middle = max(low, min(high, middle))
            ways = {eye: (nod, middle+(near if eye == "eye.R" else -near)) for eye in ways}
        else:
            ways = {eye: (nod, max(self._reach(eye)[0], min(self._reach(eye)[1], side))) for eye, (nod, side) in ways.items()}
        return {eye: (max(-24., min(30., nod)), 0, side) for eye, (nod, side) in ways.items()}

    def _show(self, frame, amounts, eyes):
        """Set the sliders of the face."""
        fresh = {u for u, v in amounts.items() if v > 1e-4}-self.used
        before = max((f for f in self.posed if f is not None and frame is not None and f < frame), default=None)
        for unit in fresh if before is not None else ():    # A slider that starts later was at rest until now.
            self.sliders[unit].value = 0
            self.sliders[unit].keyframe_insert("value", frame=before)
        self.used |= fresh
        for unit in sorted(self.used):
            self.sliders[unit].value = min(1.5, amounts.get(unit, 0.))
            if frame is not None:
                self.sliders[unit].keyframe_insert("value", frame=frame)

    def _plain(self, pose):
        plain, look = super()._plain(pose), pose.get("look")
        if look is not None:
            look = V(look if pose.get("aim") is None else pose["aim"])
            self._gaze(self.pose_only(plain), turn := dict(plain.get("turn") or {}), look, pose.get("attention", .7))
            plain["turn"] = turn
        return plain

    def _gaze(self, tr, turn, look, attention):
        """Turn the neck and the head toward a point. Eyes alone cover a small glance."""
        eyes = [self.joints[n][1] for n in ("eye.L", "eye.R") if n in self.joints] or self.joints["head"][1:]
        nod, side = self._toward(tr, "head", look, sum(eyes, V())/len(eyes))
        for angle, axis, most in ((nod, 0, 40), (side, 2, 75)):
            share = max(-most, min(most, (1 if angle > 0 else -1)*max(0., abs(angle)-7)*.85*attention))
            for bone, part in (("neck", .4), ("head", .6)) if self.joints["head"][0] == "neck" else (("head", 1.),):
                has = list(turn.get(bone, (0, 0, 0)))
                has[axis] += part*share
                turn[bone] = tuple(has)

    def _toward(self, tr, bone, point, start):
        """Degrees down and sideways from where a bone faces to a point."""
        at, turned = tr[bone]
        way = turned.transposed() @ (point-(at+turned @ (start-self.joints[bone][1])))
        return degrees(-asin(max(-1., min(1., way.normalized().z)))), degrees(atan2(way.x, -way.y))

    def voice(self, path, start=0.):
        """Read the lip movements of a clean voice recording. Returns a function that gives face settings for a moment in seconds.

            talk = who.voice("sound/line.wav", start=1.2)
            who.pose(f, **who.alive(t, face={"happy": .3, **talk(t)}))"""
        file = Path(path).resolve(strict=True)
        raw = subprocess.run([*media.command(), "-i", str(file), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"],
                             stdout=subprocess.PIPE, check=True).stdout
        sound = np.frombuffer(raw, "<i2")/32768
        if len(sound) < 800:
            raise ValueError(f"{file.name} holds no sound")
        parts = np.lib.stride_tricks.sliding_window_view(np.pad(sound, 200), 400)[::160]*np.hanning(400)
        power = np.abs(np.fft.rfft(parts))[:, 3:120]    # 120 to 4800 Hz
        loud = np.sqrt((power**2).mean(1))
        loud = np.clip(loud/max(1e-6, np.percentile(loud, 95))-.06, 0, 1)**.6
        pitch = np.arange(3, 120)*40.
        bright = np.clip(((power*pitch).sum(1)/np.maximum(power.sum(1), 1e-9)-700)/1300, 0, 1)
        soft = np.hanning(9)/np.hanning(9).sum()        # Lips need about a tenth of a second.
        loud, bright = np.convolve(loud, soft, "same"), np.convolve(bright, soft, "same")

        def talk(seconds):
            i = (seconds-start+.03)*100
            if not 0 <= i < len(loud)-1:
                return {}
            a, b = (np.interp(i, (int(i), int(i)+1), row[int(i):int(i)+2]) for row in (loud, bright))
            return {"mouth-open": round(.5*a, 4), "mouth-retraction": round(.4*a*b, 4), "mouth-pursing": round(.5*a*(1-b), 4)}
        return talk

    def _calm(self, face):
        """1 for ordinary eyes, down to 0 for eyes that are wide open and do not blink."""
        amounts = self._amounts(face or {})
        return 1-ease(max((v for k, v in amounts.items() if k.startswith("eye-") and k.endswith("opened-up")), default=0.)/.5-.3)

    def alive(self, seconds, **pose):
        """Breathing, small shifts of weight, blinks and tiny eye movements. Use it on every frame."""
        out = super().alive(seconds, **pose)
        now, every = seconds+20*self._vary("time"), 3.6
        n = floor(now/every)
        since = now-(n+.5+.42*self._vary(f"blink {n}"))*every
        # Never right after a cut, and never in a fright.
        out["blink"] = max(pose.get("blink", 0.), ease(since/.07)*(1-ease((since-.10)/.17))*self._calm(pose.get("face")) if 0 < since < seconds-.5 else 0.)
        if pose.get("look") is not None:
            step = floor(now/.9)
            look = V(pose["look"])
            far = max(.3, (look-V(pose.get("at", (0, 0, 0)))-self.joints["head"][1]).length)
            out["look"] = look+V([self._vary(f"{axis} {step}") for axis in "xyz"])*.010*far
        return out


    def feel(self, seconds, cues, **pose):
        """Settings for pose() with a face and a body that live through several feelings. Use it in place of alive().

        cues    [(second, {expression: amount}, look), ...] in order. Look is a world point and can be left out to keep the last one.
                Each cue starts at its second. The eyes jump first, then lids, brows and mouth follow one after the other, the head turns
                last, and everything settles after going a little too far. Strong feelings show in the breath and the parted lips. The
                body follows: it shrinks in fear, sags when sad and lifts with joy. "body": 0 to 1.5 in a cue changes how much.
        face, look and turn in pose are added, so talking works at the same time."""
        if not cues or any(b[0] < a[0] for a, b in zip(cues, cues[1:])):
            raise ValueError("Give feel() cues in order of time, such as [(0, {'afraid': .3}, (0, -4, 1.5)), (1.5, {'sad': .7})]")
        given, cues = cues, [(cue[0], {k: v for k, v in (cue[1] or {}).items() if k != "body"}, *cue[2:]) for cue in cues]
        whole = [self._amounts(cue[1] or {}) for cue in cues]
        face, stirred, heat = {}, 0., [min(1., sum(v for k, v in (cue[1] or {}).items() if k in MOODS and k != "happy")) for cue in cues]

        def move(since, takes):
            """0 to 1, a little beyond, and back to 1."""
            x = since/takes
            return ease(x)+(.07*sin(pi*(x-1)/1.4) if 1 < x < 2.4 else 0.)
        for unit in sorted({u for some in whole for u in some}):
            part = unit.split("-")[0]
            late, takes = {"eye": (.05, .16), "eyebrows": (.10, .26), "nose": (.16, .32)}.get(part, (.18, .42))
            own = self._vary(unit)
            value = whole[0].get(unit, 0.)
            for (start, *_), some in list(zip(cues, whole))[1:]:
                value += (some.get(unit, 0.)-value)*move(seconds-start-late*(1+.35*own), takes*(1+.2*own))
            if value > 1e-3:                            # No face is the same on both sides, and none holds still.
                face[unit] = max(0., value*(1+.10*own)*(1+.05*sin(2*pi*(seconds/(2.3+.5*own)+own))))
        eyes = head = None
        blink, stance = 0., np.zeros(10)
        for k, cue in enumerate(cues):
            wanted = sum((np.array(BODY[SAME.get(n, n)])*v for n, v in cue[1].items() if SAME.get(n, n) in BODY), np.zeros(10))*(given[k][1] or {}).get("body", 1.)
            stance = stance+(wanted-stance)*(move(seconds-cue[0]-.14, .55) if k else 1.)       # The body answers after the face.
            if k:
                stirred += (heat[k]-stirred)*ease((seconds-cue[0])/.8)
            else:
                stirred = heat[0]
            if len(cue) > 2 and cue[2] is not None:
                point = V(cue[2])
                if eyes is None:
                    eyes = head = point
                    continue
                since, start = seconds-cue[0], self.joints["head"][1]+V(pose.get("at", (0, 0, 0)))
                far = degrees((eyes-start).angle(point-start, 0))
                if far > 18 and since > 0:              # People blink when their eyes travel far.
                    blink = max(blink, ease(since/.06)*(1-ease((since-.08)/.14)))
                eyes = eyes.lerp(point, ease(since/(.05+.0012*far)))
                head = head.lerp(point, move(since-.09, .35+.005*far))
        calm, quick = (sin(2*pi*(seconds/period+self._vary("breath"))) for period in (3.4, 1.8))
        breath = calm+(quick-calm)*stirred
        if stirred > .15:
            face["mouth-open"] = face.get("mouth-open", 0.)+stirred*(.05+.03*breath)
            for side in ("left", "right"):
                face[f"nose-{side}-dilatation"] = face.get(f"nose-{side}-dilatation", 0.)+.35*stirred*max(0., breath)
        for name, amount in self._amounts(pose.pop("face", None) or {}).items():
            face[name] = face.get(name, 0.)+amount
        turn = dict(pose.pop("turn", None) or {})
        joy = 0.
        for k, cue in enumerate(cues):                  # A laugh comes in bursts that shake the chest, with a breath between them.
            wanted = sum(v for n, v in cue[1].items() if SAME.get(n, n) == "laughing")
            joy += (wanted-joy)*(move(seconds-cue[0]-.1, .4) if k else 1.)
        if joy > .02:
            burst = (seconds/(1.55+.2*self._vary("laugh"))+self._vary("laugh too")) % 1
            shake = min(1.2, joy)*ease(burst/.06)*(1-ease((burst-.45)/.27))*(.5-.5*cos(2*pi*4.6*seconds))
            gasp = min(1.2, joy)*sin(pi*(burst-.72)/.28)**2 if burst > .72 else 0.
            stance += np.array([2*shake-1.5*gasp, 4.5*shake-3*gasp, -1.5*shake, -3.5*shake-2*gasp, 5*shake+3*gasp, 0, 2.5*sin(2*pi*seconds/2.9)*joy, .006*shake, 0, 5*shake])
            for unit in face:
                if unit.startswith("mouth"):
                    face[unit] *= 1-.22*shake
        stance *= self.acting*(.6 if "arm" in str(pose.get("turn")) else 1.)
        bend = {"spine": (stance[0], 0), "chest": (stance[1]-1.6*stirred*breath, 0), "neck": (stance[2]+.8*stirred*breath, .4*stance[6]),
                "head": (stance[3]+.5*stirred*breath, .6*stance[6])}
        for limb, spec in self.limbs.items() if not pose.get("move") else ():
            if "palm" in spec and spec["bones"][2] not in turn:         # An arm that waves is posed down to the hand already.
                s, shoulder = 1 if self.joints[spec["bones"][0]][1].x >= 0 else -1, self.joints[spec["bones"][0]][0]
                bend[shoulder] = (0, -s*min(stance[4], 13))
                if limb not in (pose.get("reach") or {}):
                    bend[spec["bones"][0]] = (.12*stance[9], s*(stance[4]-stance[5]))
                    bend[spec["bones"][1]] = (-stance[9], 0)
        for bone, (nod, lean) in bend.items() if not pose.get("move") else [(b, (n[0]-s, 0)) for (b, n), s in zip(list(bend.items())[:4], stance)]:
            if bone in self.joints:
                a, b, c = turn.get(bone, (0, 0, 0))
                turn[bone] = a+nod, b+lean, c
        if eyes is not None:
            pose = {"look": eyes, "aim": head, **pose}
        pose["blink"] = max(blink*self._calm(face), pose.get("blink", 0.))
        out = self.alive(seconds, face={k: min(1.5, v) for k, v in face.items()}, turn=turn, **pose)
        legs = [self.leg_length(n) for n, spec in self.limbs.items() if spec["planted"]]
        if legs and not pose.get("move"):
            out["at"] = V(out["at"])+Matrix.Rotation(radians(out.get("yaw") or 0), 3, "Z") @ V((0, stance[8], -stance[7]))*min(legs)
        return out


def _color(c):
    return *(float(x) for x in c), 1


def _paint(name, color, rough=.5, shine=.5):
    mat = bpy.data.materials.new(name)
    if not mat.node_tree:
        mat.use_nodes = True
    shader = mat.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = _color(color)
    shader.inputs["Roughness"].default_value, shader.inputs["Specular IOR Level"].default_value = rough, shine
    mat.diffuse_color = _color(color)
    return mat


def _eye_paint(iris, white, pupil, wide):
    """An eye that is drawn by its material: white, iris with fibers and a dark edge, and a pupil. Wide is the size of the iris, 1 for the whole eye."""
    mat = _paint("Eye", white, .06, .6)
    tree = mat.node_tree
    new, link = tree.nodes.new, tree.links.new

    def math(kind, *values):
        node = new("ShaderNodeMath")
        node.operation = kind
        for socket, value in zip(node.inputs, values):
            link(value, socket) if hasattr(value, "links") else setattr(socket, "default_value", value)
        return node.outputs[0]

    def step(value, low, high):                         # Below low 0 and above high 1, with a soft edge.
        node = new("ShaderNodeMapRange")
        node.interpolation_type = "SMOOTHSTEP"
        link(value, node.inputs["Value"])
        node.inputs["From Min"].default_value, node.inputs["From Max"].default_value = low, high
        return node.outputs[0]

    def mix(amount, a, b):
        node = new("ShaderNodeMix")
        node.data_type = "RGBA"
        sockets = [i for i in node.inputs if i.type == "RGBA"]
        link(amount, next(i for i in node.inputs if i.enabled and i.type == "VALUE"))
        for socket, value in zip(sockets, (a, b)):
            link(value, socket) if hasattr(value, "links") else setattr(socket, "default_value", value)
        return next(o for o in node.outputs if o.enabled)
    place, parts, noise = new("ShaderNodeTexCoord"), new("ShaderNodeSeparateXYZ"), new("ShaderNodeTexNoise")
    link(place.outputs["Object"], parts.inputs[0])
    x, y, z = parts.outputs
    size = [new("ShaderNodeValue") for _ in range(2)]
    for node, name in zip(size, ("Iris", "Pupil")):     # Sizes against rest, for moods.
        node.name, node.outputs[0].default_value = name, 1.
    whole = math("SQRT", math("ADD", math("MULTIPLY", x, x), math("MULTIPLY", z, z)))
    x, z = (math("DIVIDE", v, size[0].outputs[0]) for v in (x, z))
    far = math("DIVIDE", whole, size[0].outputs[0])
    around = new("ShaderNodeCombineXYZ")                # Fibers run from the pupil outwards.
    link(math("MULTIPLY", math("DIVIDE", x, far), 5.), around.inputs[0])
    link(math("MULTIPLY", math("DIVIDE", z, far), 5.), around.inputs[1])
    link(math("MULTIPLY", far, .8), around.inputs[2])
    link(around.outputs[0], noise.inputs["Vector"])
    noise.inputs["Scale"].default_value = 1.6
    color = np.array([float(c) for c in iris])
    tone = mix(step(noise.outputs[0], .3, .7), _color(color*.55), _color(np.minimum(color*1.5+.01, 1)))
    tone = mix(math("MULTIPLY", step(z, .1*wide, -.9*wide), .55), tone, _color(np.minimum(color*2.6+.03, 1)))   # Light gathers across from the lamp.
    tone = mix(step(far, .74*wide, .97*wide), tone, _color(color*.10))
    a, b = {"round": (.46, .46), "slit": (.15, .80), "wide": (.72, .26)}[pupil]
    hole = math("SQRT", math("ADD", math("POWER", math("ABSOLUTE", math("DIVIDE", x, a*wide)), 2.), math("POWER", math("ABSOLUTE", math("DIVIDE", z, b*wide)), 2.)))
    hole = math("DIVIDE", hole, size[1].outputs[0])
    tone = mix(step(hole, 1.08, .92), tone, (.002, .002, .003, 1))
    rim = mix(step(whole, .72, 1.), _color(white), _color(np.array(white)*(.62, .50, .48)))
    front = math("MULTIPLY", step(far, 1.04*wide, .98*wide), math("LESS_THAN", y, 0.))
    link(mix(front, rim, tone), tree.nodes["Principled BSDF"].inputs["Base Color"])
    return glint(mat)


def glint(mat, size=1.):
    """A small window mirrored at the upper left of every eye, wherever the camera goes. Without that light an eye looks dead."""
    tree = mat.node_tree
    link, shader = tree.links.new, next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    geometry, bounce, view, spot, edge, mix, glow = (tree.nodes.new("ShaderNode"+n) for n in ("NewGeometry", "VectorMath", "VectorTransform", "VectorMath", "MapRange", "Mix", "Math"))
    bounce.operation, spot.operation, glow.operation = "REFLECT", "DOT_PRODUCT", "MULTIPLY"
    link(geometry.outputs["Incoming"], bounce.inputs[0])
    link(geometry.outputs["Normal"], bounce.inputs[1])
    view.vector_type, view.convert_from, view.convert_to = "VECTOR", "WORLD", "CAMERA"
    link(bounce.outputs[0], view.inputs[0])
    link(view.outputs[0], spot.inputs[0])
    spot.inputs[1].default_value = V((.52, -.60, .60)).normalized()     # The mirrored ray points back into the eye, so this is the other way around.
    edge.interpolation_type = "SMOOTHSTEP"
    edge.inputs["From Min"].default_value, edge.inputs["From Max"].default_value = 1-.065*size, 1-.045*size
    link(spot.outputs["Value"], edge.inputs["Value"])
    mix.data_type, color = "RGBA", shader.inputs["Base Color"]
    first, second = [i for i in mix.inputs if i.type == "RGBA"]
    first.default_value, second.default_value = color.default_value, (.95, .96, 1., 1)
    if color.links:
        link(color.links[0].from_socket, first)
    link(edge.outputs[0], next(i for i in mix.inputs if i.enabled and i.type == "VALUE"))
    link(next(o for o in mix.outputs if o.enabled), color)
    if shader.inputs["Alpha"].links:                    # It also shows on a clear cornea.
        both = tree.nodes.new("ShaderNodeMath")
        both.operation = "MAXIMUM"
        link(shader.inputs["Alpha"].links[0].from_socket, both.inputs[0])
        link(edge.outputs[0], both.inputs[1])
        link(both.outputs[0], shader.inputs["Alpha"])
    shader.inputs["Emission Color"].default_value, glow.inputs[1].default_value = (.9, .95, 1., 1), .35
    link(edge.outputs[0], glow.inputs[0])
    link(glow.outputs[0], shader.inputs["Emission Strength"])
    return mat


def _velvet(skin):
    """The skin of the lids, with the fine short down of an animal in place of a smooth shell."""
    mat = skin.copy()
    mat.name = skin.name+" lid"
    tree = mat.node_tree
    shader = next((n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if tree else None
    if not shader:
        return mat
    place, wide, noise, bump = (tree.nodes.new("ShaderNode"+n) for n in ("TexCoord", "Mapping", "TexNoise", "Bump"))
    wide.inputs["Scale"].default_value = 1, 1, .28      # Hairs run up and down.
    noise.inputs["Scale"].default_value, noise.inputs["Detail"].default_value = 17, 3
    bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = .55, .08
    tree.links.new(place.outputs["Object"], wide.inputs[0])
    tree.links.new(wide.outputs[0], noise.inputs["Vector"])
    tree.links.new(noise.outputs[0], bump.inputs["Height"])
    if not shader.inputs["Normal"].links:
        tree.links.new(bump.outputs[0], shader.inputs["Normal"])
    color = shader.inputs["Base Color"]
    if not color.links:
        ramp = tree.nodes.new("ShaderNodeValToRGB")
        for stop, at, much in zip(ramp.color_ramp.elements, (.30, .72), (.62, 1.12)):
            stop.position, stop.color = at, _color(min(1, much*c) for c in color.default_value[:3])
        tree.links.new(noise.outputs[0], ramp.inputs[0])
        tree.links.new(ramp.outputs[0], color)
    shader.inputs["Roughness"].default_value = max(.75, shader.inputs["Roughness"].default_value)
    return mat


def _object(scene, name, points, faces, mats, index=None):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(map(float, p)) for p in points], [], faces)
    for mat in mats:
        mesh.materials.append(mat)
    if index is not None:
        mesh.polygons.foreach_set("material_index", index)
    mesh.polygons.foreach_set("use_smooth", [True]*len(faces))
    ob = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(ob)
    return ob


def _lathe(profile, count=40):
    """Points and faces of a (radius, height) line turned around Z. It may start on the axis."""
    points = [(r*cos(2*pi*k/count), r*sin(2*pi*k/count), z) for r, z in profile for k in range(count)]
    return points, [(i*count+k, (i+1)*count+k, (i+1)*count+(k+1) % count, i*count+(k+1) % count) for i in range(len(profile)-1) for k in range(count)]


def _tube(line, thick, count=8):
    """Points and faces of a rounded strip along a line, with one thickness for each point."""
    points, faces = [], []
    for i, (p, r) in enumerate(zip(line, thick)):
        along = (line[min(i+1, len(line)-1)]-line[max(i-1, 0)]).normalized()
        side = along.cross(V((0, -1, 0))).normalized()
        up = side.cross(along)
        points += [p+(side*cos(2*pi*k/count)+up*sin(2*pi*k/count))*r for k in range(count)]
    for i in range(len(line)-1):
        faces += [(i*count+k, (i+1)*count+k, (i+1)*count+(k+1) % count, i*count+(k+1) % count) for k in range(count)]
    return points, [*faces, tuple(range(count)), tuple(range(len(points)-1, len(points)-count-1, -1))]


class _Slot(dict):
    """The choices for one part of the face. Unknown names are mistakes."""

    def __init__(self, kind, given, **usual):
        if unknown := set(given)-set(usual):
            raise ValueError(f"{kind} does not know {', '.join(sorted(unknown))}. Use {', '.join(usual)}")
        super().__init__({**usual, **given})
        if missing := [k for k, v in self.items() if v is ...]:
            raise ValueError(f"{kind} needs {' and '.join(missing)}")


class Creature(Faced):
    """A rigs.Rig for an animal, a monster, a toy or a cartoon person, with eyes, lids, brows and a mouth made to fit.

    Model the head without them, facing -Y, as one closed skin such as rigs.fuse() returns. Places are world points of the model.

    eyes    {"at": (x, z) of the left eye seen from the front, "size": its radius}. It settles into the skin by itself and is mirrored. An eye at
            x = 0 stays alone. Options: iris, white: colors, pupil: "round", "slit" for a cat or "wide" for a goat, iris_size .3 to .9 of the eye,
            tall: height against width, rim: a color for the edge of the lids, out: how much of the eye stands out, 0 to 1, turn: degrees it faces outwards, open: how far the lids
            are open, 0 to 1, lids: a color or a material in place of the skin, socket: how far the skin swells around it, 0 to 1
    mouth   {"at": its height, "wide": its length along the skin}. Options: curve: how far the corners rise at rest, below 0 they hang,
            inside, tongue, teeth: colors or None, fangs: True for pointed teeth, lips: a color, drop: how far it opens, 0 to 1.
            For a beak or a hinged jaw give {"jaw": object, "hinge": (y, z), "open": degrees} instead, and leave that object out of parts.
    brows   {"color": ...}. Options: thick, long and up: sizes in eye radii, off: meters in front of the skin, for fur"""
    moods = STRONG
    droop, acting, lively = .2, 1.8, 1.8                 # Made-up characters look half asleep with low lids, and act with the whole body.

    def __init__(self, name, scene, plan, parts=(), hard=None, eyes=None, mouth=None, brows=None):
        self.sliders, self.lids, self.eyes, self.brows, self.folds, self.lips, self.jaw = {}, {}, [], [], [], None, None
        super().__init__(name, scene, plan, parts, hard)
        if any((eyes, mouth, brows)):
            self.add_face(eyes, mouth, brows)

    def add_face(self, eyes=None, mouth=None, brows=None):
        """Give the bound model a face. The constructor does this when it gets eyes, mouth or brows."""
        if "head" not in self.joints:
            raise ValueError("A face needs a bone called head")
        if brows and not eyes:
            raise ValueError("Brows sit above eyes. Give eyes too.")
        bpy.context.view_layer.update()
        shown, self.rig.data.pose_position = self.rig.data.pose_position, "REST"
        bpy.context.view_layer.update()
        self.skins = [(ob, *rigs._world_mesh(ob)[:2]) for ob in self.parts if ob.type == "MESH" and len(ob.data.polygons)]
        if not self.skins:
            raise ValueError("Bind the head before adding a face")
        if mouth:
            self._hinged(mouth) if "jaw" in mouth else self._mouth(mouth)
        if eyes:
            self._eyes(eyes)
            self._forehead()
        if brows:
            self._brows(brows)
        self.rig.data.pose_position = shown
        shapes = (["mouth-open"] if self.jaw else list(self.lips["shapes"]) if self.lips else [])
        shapes += [f"eye-{e['side']}-{k}" for e in self.eyes for k in ("closure", "opened-up", "slit", "pupil-small", "pupil-wide")]
        shapes += [f"eyebrows-{b['side']}-{k}" for b in self.brows or self.eyes for k in ("down", "up", "inner-up", "extern-up")]
        self.sliders, self.lids = dict.fromkeys(shapes), {e["side"]: 0. for e in self.eyes}
        return self

    def _front(self, x, z):
        """The skin that a viewer in front of the head sees at this place: object, point, normal."""
        best = None
        for ob, points, polys in self.skins:
            tree = BVHTree.FromPolygons(points.tolist(), polys)
            spot, normal, *_ = tree.ray_cast(V((x, float(points[:, 1].min())-1, z)), V((0, 1, 0)))
            if spot and (best is None or spot.y < best[1].y):
                best = ob, spot, normal if normal.y < 0 else -normal
        if best is None:
            raise ValueError(f"There is no skin at x={x:.3g}, z={z:.3g} seen from the front. The head is at {tuple(round(v, 3) for v in self.plan['head'][1])}")
        return best

    # Eyes and lids

    def _eyes(self, given):
        o = _Slot("eyes", given, at=..., size=..., iris=(.10, .22, .05), white=(.80, .78, .74), pupil="round", iris_size=.56, tall=1., out=.40, turn=None,
                  open=.62, lids=None, rim=None, socket=.5)
        if o["pupil"] not in ("round", "slit", "wide"):
            raise ValueError("pupil is round, slit or wide")
        r, (x, *_, z) = o["size"], o["at"]
        paint = _eye_paint(o["iris"], o["white"], o["pupil"], o["iris_size"])
        ob, spot, normal = self._front(x, z)
        out = degrees(atan2(normal.x, -normal.y)) if abs(x) > .2*r else 0.
        turn = o["turn"] if o["turn"] is not None else max(0., min(70., .55*out if out < 40 else out-18))
        lids = o["lids"]
        if lids is None:
            near = min(ob.data.polygons, key=lambda f: (ob.matrix_world @ f.center-spot).length_squared)
            lids = ob.material_slots[near.material_index].material if ob.material_slots else _paint("Lid", (.5, .4, .35))
        elif not isinstance(lids, bpy.types.Material):
            lids = _paint("Lid", lids, .6, .3)
        base = next((n for n in lids.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if lids.node_tree else None
        tone = o["rim"] or [.12*c for c in (base.inputs["Base Color"].default_value[:3] if base and not base.inputs["Base Color"].links else lids.diffuse_color[:3])]
        rim = _paint("Lid rim", tone, .4, .4)
        lids = _velvet(lids)
        ball, faces = _lathe([(sin(pi*i/40), -cos(pi*i/40)) for i in range(41)], 48)
        ball = [(a, b, c) for a, c, b in ((p[0], p[1], p[2]) for p in ball)]            # The pole faces forward.
        ball = [tuple(v*(1+.035*exp(-((hypot(p[0], p[2])/(.8*o["iris_size"]))**4))) if p[1] < 0 else v for v in p) for p in ball]
        shell, slope = [], [90-90*i/22 for i in range(21)]+[5.5, 2.8, 0]
        for low, high in ((1.045, 1.15), (1.04, 1.13)):
            thick = (high-low)/2                        # A fold above the edge, and an edge that stands out a little, as lashes do.
            shape = lambda a: high*(1-.030*exp(-((a-34)/5.5)**2)-.014*exp(-((a-50)/6)**2)+(.018 if a < 6 else 0))
            shell.append([(shape(a)*cos(radians(a)), shape(a)*sin(radians(a))) for a in slope]
                         + [(low+thick+thick*cos(a), thick*sin(a)) for a in (-pi*i/8 for i in range(1, 8))]
                         + [(low*cos(a), low*sin(a)) for a in (pi/3*i/8 for i in range(9))])
        pair = ((1, ".L", "left"), (-1, ".R", "right"))[:2 if abs(x) > .2*r else 1]
        depth = [self._front(s*abs(x), z)[1].y for s, *_ in pair]
        if np.ptp(depth) < .3*r:                        # The skin is never quite even. The eyes are.
            depth = [sum(depth)/len(depth)]*2
        for (s, end, side), y in zip(pair, depth):
            spot = V((s*abs(x), y, z))
            face = Matrix.Rotation(radians(s*turn), 3, "Z")
            middle = V(o["at"]) if len(o["at"]) == 3 else spot-face @ V((0, -1, 0))*r*(1-2*o["out"])
            middle.x = s*abs(middle.x) if abs(x) > .2*r else 0.
            place = Matrix.LocRotScale(middle, face, V((r, r, r*o["tall"])))
            eye = self.attach(_object(self.scene, f"{self.rig.name.split(' •')[0]} • eye{end}", ball, [f[::-1] for f in faces], [paint]), place=place)
            both = []
            for name, sign, line in (("upper", 1, shell[0]), ("lower", -1, shell[1])):
                points, cover = _lathe([(a, sign*b) for a, b in line])
                lid = self.attach(_object(self.scene, f"{self.rig.name.split(' •')[0]} • {name} lid{end}", points, cover if sign < 0 else [f[::-1] for f in cover], [lids, rim],
                                         [int(len(slope)-3 <= i//40 <= len(slope)+6) for i in range(len(cover))]), place=place)
                both.append(lid)
            self.add("eye"+end, "head", middle, middle+V((0, -1.5*r, 0)))
            for part in (eye, *both):                   # Turns happen inside the stretched space of the eye.
                part.matrix_parent_inverse = part.matrix_parent_inverse @ place
                part.matrix_basis = Matrix.Identity(4)
            self.eyes.append(dict(side=side, bone="eye"+end, sign=s, turn=s*turn, eye=eye, lids=both, middle=middle, size=r, tall=o["tall"], open=o["open"]))
            if o["socket"]:
                self._swell(middle, face, r, o["tall"], o["socket"])

    def _swell(self, middle, face, r, tall, amount):
        """Raise the skin a little around an eye, so the eye lies in the face and not on it."""
        for ob, _, _ in self.skins:
            to, back = ob.matrix_world, ob.matrix_world.inverted()
            at = rigs._mesh_points(ob.data, "co", ob.data.vertices, 3)
            m = np.array(to)
            own = (at @ m[:3, :3].T+m[:3, 3]-np.array(middle)) @ np.array(face)/[r, r, r*tall]
            far = np.hypot(own[:, 0], own[:, 2])
            push = amount*.42*np.exp(-((far-1.12)/.42)**2)*np.exp(-np.maximum(np.abs(own[:, 1])-.9, 0)**2/.3)*(own[:, 1] < 1.2)
            if push.max() < .01:
                continue
            way = back.to_3x3() @ (face @ V((0, -r, 0)))
            moved = push[:, None]*np.array(way)
            for data in ([k.data for k in ob.data.shape_keys.key_blocks] if ob.data.shape_keys else [ob.data.vertices]):
                now = np.empty(len(at)*3)
                data.foreach_get("co", now)
                data.foreach_set("co", now+moved.ravel())
            if ob.data.shape_keys:
                ob.data.vertices.foreach_set("co", (at+moved).ravel())
            ob.data.update()

    def _eye(self, eye):
        turn = next(e["turn"] for e in self.eyes if e["bone"] == eye)
        return 0., 0., .75*turn if abs(turn) > 23 else -1.5*(1 if turn > 0 else -1 if turn < 0 else 0)     # Eyes at the side of a head rest a little forwards.

    def _reach(self, eye):
        turn = next(e["turn"] for e in self.eyes if e["bone"] == eye)
        return turn-38, turn+38

    # Mouth

    def _hinged(self, given):
        o = _Slot("mouth", given, jaw=..., hinge=..., open=28.)
        y, z = o["hinge"][-2:]
        place = Matrix.Translation((0, y, z))
        turned = bpy.data.objects.new(f"{self.rig.name.split(' •')[0]} • jaw", None)
        self.scene.collection.objects.link(turned)
        self.attach(turned, place=place)
        turned.matrix_parent_inverse, turned.matrix_basis = turned.matrix_parent_inverse @ place, Matrix.Identity(4)
        ob = o["jaw"]
        ob.parent, ob.matrix_parent_inverse, ob.matrix_basis = turned, place.inverted(), ob.matrix_world.copy()
        self.jaw = turned, o["open"]

    def _line(self, tree, start, wide, curve, thick):
        """Follow the skin from the middle of the mouth to both sides. Returns half the width that fits, a point inside the head, angles around it,
        places along the mouth from -1 to 1 and beyond, and points."""
        inner = start+V((0, min(.7*wide, .5*thick), 0))
        sides = []
        for sign in (-1, 1):
            rows, last, s, far = [], start, 0., (inner-start).length
            for a in np.arange(1.5, 151, 1.5):
                way = V((sign*sin(radians(a)), -cos(radians(a)), 0))
                reach = 1.4*far+.25*wide
                spot = tree.ray_cast(V((inner.x, inner.y, start.z+curve*wide*min(s, 1.2)**2))+way*reach, -way, reach)[0]
                if spot is None or (spot-last).length > .6*wide:
                    break
                s, last, far = s+(spot-last).length/wide, spot, (spot-inner).xy.length
                rows.append((sign*radians(a), sign*s, spot))
                if s > 1.7:
                    break
            if .6 < s < 1.02:                           # A little too wide: use what the head has.
                return self._line(tree, start, .96*s*wide, curve, thick)
            if s < 1.02:
                raise ValueError(f"The mouth is too wide for this head. Use wide={1.8*s*wide:.3g} or less, or move it to a broader place.")
            sides.append(rows)
        rows = [*sides[0][::-1], (0., 0., start), *sides[1]]
        return wide, inner, np.array([r[0] for r in rows]), np.array([r[1] for r in rows]), np.array([tuple(r[2]) for r in rows])

    def _mouth(self, given):
        """Cut a slit into the skin, put a mouth behind it and make the shapes it can take."""
        o = _Slot("mouth", given, at=..., wide=..., curve=.14, inside=(.28, .045, .05), tongue=(.80, .30, .30), teeth=None, fangs=False, buck=False,
                  lips=None, drop=.6)
        height = o["at"] if isinstance(o["at"], (int, float)) else o["at"][-1]
        h, curve = o["wide"]/2, o["curve"]
        ob, start, _ = self._front(0, height)
        points, polys = next((p, f) for skin, p, f in self.skins if skin is ob)
        tree = BVHTree.FromPolygons(points.tolist(), polys)
        through = tree.ray_cast(start+V((0, .02*h, 0)), V((0, 1, 0)))[0]
        thick = through.y-start.y if through else 2*h
        h, inner, angles, places, line = self._line(tree, start, h, curve, thick)
        u = min(h, 1.15*np.abs(line[np.abs(places) <= 1, 0]).max())             # A long snout is narrow, and lips, teeth and tongue fit its width.
        deep = V((0, start.y+min(1.5*h, .6*thick), start.z))

        def locate(at):
            """Place along the mouth, height above it and whether a point is on the skin near it."""
            d = at-np.array(inner)
            a, far = np.arctan2(d[:, 0], -d[:, 1]), np.hypot(d[:, 0], d[:, 1])
            s = np.interp(a, angles, places)
            own = np.hypot(*(np.interp(a, angles, line[:, i])-inner[i] for i in (0, 1)))
            v = at[:, 2]-start.z-curve*h*np.minimum(np.abs(s), 1.2)**2
            return s, v, (np.abs(far-own) < .3*h+.8*np.abs(v)) & (a > angles[0]) & (a < angles[-1])
        mesh, world = ob.data, ob.matrix_world.copy()
        if mesh.users > 1:
            mesh = ob.data = mesh.copy()
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bm.transform(world)
        mark, deform = bm.verts.layers.int.new("Lip"), bm.verts.layers.deform.verify()       # New layers would forget the points found so far.
        where = lambda verts: np.array([v.co[:] for v in verts]).reshape(-1, 3)

        def near(s_most, v_most):
            bm.normal_update()
            verts = list(bm.verts)
            s, v, own = locate(where(verts))
            facing = np.array([v.normal[:] for v in verts])
            own &= (np.abs(s) < s_most) & (np.abs(v) < v_most*u) & (((where(verts)-np.array(inner))*[1, 1, 0]*facing).sum(1) > 0)
            return {verts[i]: (float(s[i]), float(v[i])) for i in np.flatnonzero(own)}
        for _ in range(4):                              # Lips need finer skin than the rest of the head.
            own = near(1+.4*u/h, .6)
            edges = [e for e in bm.edges if e.verts[0] in own and e.verts[1] in own]
            if edges and np.median([e.calc_length() for e in edges]) < u/14:
                break
            if not edges:
                own = near(1+.8*u/h, 1.5)
                edges = [e for e in bm.edges if e.verts[0] in own or e.verts[1] in own]
            bmesh.ops.subdivide_edges(bm, edges=edges, cuts=1, use_grid_fill=True)
        own = near(1+.15*u/h, .5)
        corner = [V([np.interp(s, places, line[:, i]) for i in range(3)]) for s in (-1, 1)]
        zero, size = {}, u/16
        for v, (s, high) in own.items():
            if abs(high) < .3*size and abs(s) < 1-.6*size/h:
                v.co.z -= high
                zero[v] = s
        for s, spot in zip((-1., 1.), corner):
            tip = min((v for v in own if v not in zero), key=lambda v: (v.co-spot).length_squared)
            tip.co, zero[tip] = spot, s
        for e in [e for e in bm.edges if e.verts[0] in own and e.verts[1] in own]:
            a, b = e.verts
            if a in zero or b in zero or own[a][1]*own[b][1] >= 0:
                continue
            t = own[a][1]/(own[a][1]-own[b][1])
            s = own[a][0]+(own[b][0]-own[a][0])*t
            if abs(s) < 1:
                zero[bmesh.utils.edge_split(e, a, t)[1]] = s
        for f in dict.fromkeys(f for v in zero for f in v.link_faces):
            on = sorted((v for v in f.verts if v in zero), key=zero.get)
            for a, b in zip(on, on[1:]):
                if not any(b in e.verts for e in a.link_edges):
                    face = next((x for x in a.link_faces if x in b.link_faces), None)
                    if face:
                        bmesh.utils.face_split(face, a, b)
        first, last = (next(v for v, s in zero.items() if s == end) for end in (-1., 1.))
        came, todo = {first: None}, [first]
        for v in todo:                                  # The shortest way from corner to corner.
            for e in v.link_edges:
                other = e.other_vert(v)
                if other in zero and other not in came:
                    came[other] = v
                    todo.append(other)
        if last not in came:
            bm.free()
            raise ValueError("The mouth could not be cut there. The head has to be one closed skin, such as rigs.fuse() returns, with no gap at that place.")
        path = [last]
        while came[path[-1]]:
            path.append(came[path[-1]])
        path.reverse()
        for i, v in enumerate(path):
            v[mark] = i+1
        s_at, used = [zero[v] for v in path], set(path)
        for v in [v for v in zero if v not in used]:    # Points beside the cut belong to one lip or the other.
            v.co.z += .3*size if sum(own.get(e.other_vert(v), (0, 0))[1] for e in v.link_edges) > 0 else -.3*size
        bmesh.ops.split_edges(bm, edges=[next(e for e in a.link_edges if b in e.verts) for a, b in zip(path, path[1:])])
        count, rows = len(path), []
        for begin in [e for e in path[0].link_edges if e.is_boundary and e.other_vert(path[0])[mark] == 2]:
            row, high, e = [path[0]], [], begin             # Walk along one lip from corner to corner.
            while e:
                row.append(e.other_vert(row[-1]))
                high += [v.co[:] for v in e.link_faces[0].verts if not v[mark]]
                e = next((e for e in row[-1].link_edges if e.is_boundary and e.other_vert(row[-1])[mark] == len(row)+1), None)
            rows.append((locate(np.array(high))[1].mean() if high else 0., row))
        rows = [row for _, row in sorted(rows, key=lambda r: -r[0])]
        if [len(row) for row in rows] != [count, count]:
            bm.free()
            raise ValueError("The mouth could not be cut there. Smooth the skin or move the mouth a little.")
        # The mouth behind the lips: rings that lead inwards and close at the back.
        head = (ob.vertex_groups.get("head") or ob.vertex_groups.new(name="head")).index
        if not mesh.materials:
            mesh.materials.append(None)
        first_new = len(mesh.materials)

        def slot(mat):
            mesh.materials.append(mat)
            return len(mesh.materials)-1
        flesh = slot(_paint("Mouth", o["inside"], .35, .4))
        lip = slot(_paint("Lips", o["lips"], .4, .4)) if o["lips"] else None
        layers = [layer for kind in ("uv", "color", "float_color") for layer in getattr(bm.loops.layers, kind).values()]
        rings, corners, extra = 7, {}, []                    # extra: (vertex, lip vertex or None, how deep, kind)
        tall = min(.38*u, .55*min(abs(tree.ray_cast(V((0, start.y+.35*(deep.y-start.y), height)), V((0, 0, z)))[0].z-height)
                                  if tree.ray_cast(V((0, start.y+.35*(deep.y-start.y), height)), V((0, 0, z)))[0] else u for z in (1, -1)))
        for row, sign in zip(rows, (1, -1)):
            grid = [list(row)]
            for k in range(1, rings+1):
                t = k/rings
                ring = []
                for i in range(count):
                    if sign < 0 and i in (0, count-1):  # Both halves share their corners.
                        ring.append(corners[k][i > 0])
                        continue
                    p, room = row[i].co, sqrt(max(0., 1-s_at[i]**2))
                    inside = p.lerp(V((deep.x, deep.y, p.z)), .03+.80*t)
                    inside.z = p.z+(start.z-p.z)*t
                    wall = tree.ray_cast(inside, V((0, 0, sign)))[0]        # A narrow jaw leaves less room than the middle of the head.
                    most = min(tall, .5*abs(wall.z-inside.z)) if wall else .2*tall
                    inside.z += sign*most*room*(.06 if k == 1 else sin(pi*(.12+.68*t)))
                    v = bm.verts.new(inside, row[i])
                    v[mark] = 0
                    v[deform].clear()
                    v[deform][head] = 1.
                    extra.append((v, row[i], t, sign))
                    ring.append(v)
                grid.append(ring)
            if sign > 0:
                corners = {k: (ring[0], ring[-1]) for k, ring in enumerate(grid)}
                back = grid[-1]
            loops = {v: next(x for x in v.link_loops) for v in grid[0]}
            edge = next(e for e in grid[0][1].link_edges if grid[0][2] in e.verts)
            forward = edge.link_loops[0].vert is grid[0][1]
            for k in range(rings):
                for i in range(count-1):
                    quad = [grid[k][i+1], grid[k][i], grid[k+1][i], grid[k+1][i+1]]
                    f = bm.faces.new(quad if forward else quad[::-1])
                    f.smooth = True
                    f.material_index = flesh if k or lip is None else lip
                    if not k:
                        for x in f.loops:
                            at = i+1 if x.vert in (grid[k][i+1], grid[k+1][i+1]) else i
                            for layer in layers:
                                x[layer] = loops[grid[0][at]][layer]
        for i in range(count-1):
            quad = list(dict.fromkeys([back[i], back[i+1], grid[-1][i+1], grid[-1][i]]))
            f = bm.faces.new(quad)
            f.smooth, f.material_index = True, flesh
        if lip is not None:
            for v in {*rows[0], *rows[1]}:
                for f in v.link_faces:
                    if f.material_index != flesh:
                        f.material_index = lip

        def solid(points, faces, mat, kind):
            made = [bm.verts.new(p) for p in points]
            for v in made:
                v[deform][head] = 1.
                extra.append((v, None, 0., kind))
            for f in faces:
                f = bm.faces.new([made[i] for i in f])
                f.smooth, f.material_index = True, mat
        room = deep.y-start.y
        if o["tongue"]:
            ball, faces = _lathe([(sin(pi*i/12), -cos(pi*i/12)) for i in range(13)], 20)
            solid([V((.50*u*x, start.y+.62*room+.42*room*y, height-.20*u+.09*u*z+.10*u*max(0, -y)**2-.05*u*(1-abs(x))*(z > 0))) for x, y, z in ball],
                  faces, slot(_paint("Tongue", o["tongue"], .3, .5)), -2)
        if o["teeth"]:
            self._teeth(o, solid, slot(_paint("Teeth", o["teeth"], .25, .5)), h, u, lambda s, t, up: V([np.interp(s, places, line[:, i]) for i in range(3)]).lerp(
                V((deep.x, deep.y, start.z+curve*h*s*s)), t)+V((0, 0, up*u)))
        # A face is stiff around the mouth. The neck does not pull it.
        around = near(1+.6*u/h, 1.)
        for v, (s, high) in around.items():
            full = (1-ease(((abs(s)-1)*h/u-.1)/.5))*(1-ease((abs(high)/u-.4)/.6))
            weights = v[deform]
            has = weights.get(head, 0.)
            for key in weights.keys():
                weights[key] *= (1-full) if key != head else 1.
            weights[head] = has*(1-full)+full
        bm.verts.index_update()
        lips = {v.index for row in rows for v in row}
        upper = {v.index for v in rows[0]}
        extra = [(v.index, source.index if source else -1, t, kind) for v, source, t, kind in extra]
        bm.verts.layers.int.remove(mark)
        at = where(bm.verts)
        bm.transform(world.inverted())
        bm.to_mesh(mesh)
        bm.free()
        self.lips = dict(ob=ob, shapes={}, size=u, rest=line[np.abs(places) <= 1], bare=list(range(first_new, len(mesh.materials))))
        self._shapes(ob, at, locate, extra, lips, upper, tree, h, u, start, inner, deep, corner, (angles, line), o, head)
        self.skins = [(skin, *(rigs._world_mesh(ob)[:2] if skin is ob else (p, f))) for skin, p, f in self.skins]

    @staticmethod
    def _teeth(o, solid, mat, h, u, spot):
        """Rows of teeth behind the lips. Those of the lower jaw move with it."""
        rows = [(np.linspace(-.66, .66, 9), .19, .10, .20, 3), (np.linspace(-.52, .52, 9), .24, -.17, .13, -2)]
        if o["buck"]:
            rows = [(np.array([-.17, .17]), .10, .02, .36, 3)]
        for at, back, middle, long, kind in rows:
            wide = (at[1]-at[0])*h*.46
            for k, s in enumerate(at.tolist()):
                sharp = o["fangs"] and not o["buck"]
                size = long*(1.5 if sharp and k in (1, 7) else 1.12-.03*abs(k-(len(at)-1)/2)**1.5)
                p, q = spot(s, back, middle), spot(s+.02, back, middle)
                right = (q-p).normalized()
                front, sign, points, levels = right.cross(V((0, 0, 1))), 1 if kind > 0 else -1, [], []
                for height, share in ((1.6, .8), (.35, 1.), (-.2, .55), (-.62, .04)) if sharp else ((1.6, .80), (.5, .88), (-.1, 1.), (-.40, .94), (-.5, .66)):
                    levels.append(len(points))
                    points += [p+right*wide*share*np.sign(cos(a))*abs(cos(a))**.6+front*.35*wide*share*np.sign(sin(a))*abs(sin(a))**.6
                               +V((0, 0, sign*height*size*u)) for a in (2*pi*i/12 for i in range(12))]
                faces = [(a+i, a+(i+1) % 12, b+(i+1) % 12, b+i) for a, b in zip(levels, levels[1:]) for i in range(12)]
                faces += [tuple(range(12)), tuple(range(len(points)-1, len(points)-13, -1))]
                solid(points, faces, mat, kind)

    def _shapes(self, ob, at, locate, extra, lips, upper, tree, h, u, start, inner, deep, corner, trace, o, head):
        """What the mouth can do, as sliders of the skin. The names are those of people."""
        s, v, own = locate(at)
        angles, line = trace
        side = np.clip(s/.3, -1, 1)
        kind, depth, source = np.zeros(len(at), int), np.zeros(len(at)), np.full(len(at), -1)
        for i, lip, t, k in extra:
            kind[i], depth[i], source[i] = k, t, lip
        inside = source >= 0
        s[inside], v[inside] = s[source[inside]], 0
        above = v > 0
        above[list(lips)] = [i in upper for i in lips]
        above = np.where(kind, kind > 0, above)
        stiff = np.array([next((g.weight for g in p.groups if g.group == head), 0.) for p in ob.data.vertices])
        skin = own & (kind == 0) & (stiff > .02)
        part = (skin | inside)*np.clip(stiff*1.5, 0, 1)*(1-.5*depth)
        a = np.arctan2(at[:, 0]-inner.x, -(at[:, 1]-inner.y))
        a[inside] = a[source[inside]]
        out = np.column_stack([np.sin(a), -np.cos(a), 0*a])
        way = np.gradient(line, angles, axis=0)
        way /= np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-9)
        along = np.column_stack([np.interp(a, angles, way[:, i]) for i in range(3)])*side[:, None]     # Away from the middle of the mouth.
        up, x, beyond = np.array([0, 0, 1.]), v/u, (np.abs(s)-1)*h/u
        room = np.clip(1-s*s, 0, 1)**.6
        q = np.exp(-(beyond**2+x*x)/(2*.34**2))
        middle = lambda wide, high: np.exp(-(s/wide)**2-(x/high)**2)
        row = lambda high: room*np.exp(-(x/high)**2)
        moves = {
            "mouth-corner-puller": (q*.40, up), "mouth-corner-puller+": (q*.20, along),
            "mouth-corner-puller++": (.07*np.exp(-((beyond-.15)**2+(x-.45)**2)/(2*.25**2)), out),
            "mouth-depression": (.13*middle(.6, .5)-q*.66, up), "mouth-depression+": (q*.05, along),
            "mouth-depression-retraction": (-.45*q, up), "mouth-depression-retraction+": (.20*q, along),
            "mouth-retraction": (.30*q, along), "mouth-retraction+": (-.22*q, up), "mouth-pursing": (-.42*q, along), "mouth-pursing+": (.10*middle(.7, .35), out),
            "mouth-protusion": (.16*middle(.7, .4), out), "mouth-compression": (-.05*row(.2), out), "mouth-compression+": (-.42*q, up),
            "mouth-elevation": (.08*middle(.6, .5), up), "mouth-elevation+": (.05*middle(.6, .35)*~above, out),
            "mouth-upward-retraction": (.24*row(.5)*above+.12*q, up), "mouth-part-later": (row(.4)*np.where(above, .05, -.14), up)}
        shapes = {}
        for name, (amount, direction) in moves.items():
            name = name.rstrip("+")
            shapes[name] = shapes.get(name, 0)+(amount*part*u)[:, None]*direction
        for move in shapes.values():                    # Skin slides over the head and not through it.
            for i in np.flatnonzero((kind == 0) & (np.linalg.norm(move, axis=1) > 1e-3*u)):
                p, goal = V(at[i]), V(at[i]+move[i])
                gap = (goal-tree.find_nearest(goal)[0])-(p-tree.find_nearest(p)[0])
                lift = max(0., move[i] @ out[i])        # Keep what is meant to stand out.
                move[i] = goal-gap+V(out[i])*lift-p
            move[inside] = move[source[inside]]*(1-.5*depth[inside, None])
        # The lower jaw turns around a point near the ears. The corners of the mouth stay.
        low = at[skin & (stiff > .5) & (np.abs(at[:, 0]) < 1.5*u), 2].min(initial=start.z-u)
        under, drop = max(start.z-low, .8*u), max(.05, o["drop"])*1.3*u
        hinge = V((0, max((corner[0].y+corner[1].y)/2, start.y+1.6*u), start.z+.2*u))
        turn = min(radians(30), drop/(hinge.y-start.y))
        d = at-np.array(hinge)
        swing = np.column_stack([0*a, d[:, 1]*(cos(turn)-1)-d[:, 2]*sin(turn), d[:, 1]*sin(turn)+d[:, 2]*(cos(turn)-1)])
        smooth = lambda t: np.clip(t, 0, 1)**2*(3-2*np.clip(t, 0, 1))
        wide = 1-smooth((beyond+.1)/1.1)
        goes = smooth(-x/.7)
        jaw = (room*(1-goes)+wide*goes)*(1-smooth((-v/under-.55)/.5))*np.clip(1.5*stiff, 0, 1)*skin
        jaw[above & (kind == 0)] = 0
        jaw[kind == -2] = 1
        jaw[inside & (kind < 0)] = room[inside & (kind < 0)]
        shapes["mouth-open"] = swing*jaw[:, None]+(.10*u*row(.35)*(above & (kind < 2))*part)[:, None]*up
        shapes["mouth-open"] += (q*part)[:, None]*(-.8*o["curve"]*h*up-.10*u*along)     # An open mouth is round. Only a mood makes it smile.
        # Lips stand out a little, with a fold between them.
        soft = (np.exp(-((np.abs(x)-.13)/.09)**2)*.05-np.exp(-(x/.05)**2)*.03)*np.where(np.abs(s) < 1, room, 0)*u*(skin & (kind == 0))
        rest = at+soft[:, None]*out
        back = np.array(ob.matrix_world.inverted())
        mesh = ob.data
        if not mesh.shape_keys:
            ob.shape_key_add(name="Basis")
            now = np.empty(len(at)*3)
            mesh.vertices.foreach_get("co", now)
        for key in mesh.shape_keys.key_blocks:
            now = np.empty(len(at)*3)
            key.data.foreach_get("co", now)
            key.data.foreach_set("co", now+((rest-at) @ back[:3, :3].T).ravel())
        base = np.empty(len(at)*3)
        mesh.shape_keys.key_blocks[0].data.foreach_get("co", base)
        mesh.vertices.foreach_set("co", base)
        for name, move in shapes.items():
            key = ob.shape_key_add(name=name, from_mix=False)
            key.data.foreach_set("co", base+(move @ back[:3, :3].T).ravel())
            key.slider_max, key.value = 1.5, 0
            self.lips["shapes"][name] = key
        mesh.update()

    # Brows

    def _forehead(self):
        """The skin above each eye moves with a feeling, and takes its fur along. A stiff ridge there looks angry in every mood."""
        for e in self.eyes:
            middle, r, sign = e["middle"], e["size"], e["sign"]
            high = e["tall"]*r
            try:
                ob, *_ = self._front(middle.x, middle.z+1.45*high)
            except ValueError:
                continue
            mesh, m = ob.data, np.array(ob.matrix_world)
            if not mesh.shape_keys:
                ob.shape_key_add(name="Basis")
            base = np.empty(3*len(mesh.vertices), np.float32)
            mesh.shape_keys.key_blocks[0].data.foreach_get("co", base)
            base = base.reshape(-1, 3)
            at, turn = base @ m[:3, :3].T+m[:3, 3], np.linalg.inv(m)[:3, :3].T
            across, above, ahead = sign*(at[:, 0]-middle.x)/r, (at[:, 2]-middle.z)/high, (middle.y-at[:, 1])/r
            fade = lambda x: np.clip(x, 0, 1)**2*(3-2*np.clip(x, 0, 1))
            share = fade((1.75-np.abs(across-.05))/1.1)*fade((above-.45)/.55)*fade((2.9-above)/1.5)*fade((ahead+1.3)/.9)
            near = np.flatnonzero(share > 1e-3)
            if len(near) < 40:                          # A box or a ball has no skin to fold.
                continue
            share, across = share[near], across[near]
            normal = np.zeros((len(mesh.vertices), 3), np.float32)
            mesh.vertices.foreach_get("normal", flat := np.empty(normal.size, np.float32))
            normal = flat.reshape(-1, 3)[near] @ np.linalg.inv(m)[:3, :3]
            normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-9)
            inner, outer, keys = np.clip((1-across)/2, 0, 1)**1.3, np.clip((1+across)/2, 0, 1)**1.3, {}
            for name, (up, thick) in {"up": (.40, 0), "down": (-.14-.34*inner+.10*outer, .10*inner), "inner-up": (.62*inner-.16*outer, .05*inner), "extern-up": (.45*outer, 0)}.items():
                move = np.zeros((len(near), 3))
                move[:, 2] = up*high*share
                move -= .85*normal*(move*normal).sum(1)[:, None]     # Along the skull, not into it.
                move += normal*(np.asarray(thick)*r*share)[:, None]
                goal = at[near]+move
                off = (goal-np.array(middle))/[1, 1, e["tall"]]
                far = np.linalg.norm(off, axis=1)
                push = np.where((far < 1.16*r) & (off[:, 1] < 0), np.minimum(np.linalg.norm((at[near]-np.array(middle))/[1, 1, e["tall"]], axis=1), 1.16*r)/np.maximum(far, 1e-9), 1.)
                goal = np.array(middle)+off*np.maximum(push, 1)[:, None]*[1, 1, e["tall"]]
                new = base.copy()
                new[near] += ((goal-at[near]) @ turn).astype(np.float32)
                key = ob.shape_key_add(name=f"brow {e['side']} {name}", from_mix=False)
                key.data.foreach_set("co", new.ravel())
                key.slider_max = 1.5
                keys[name] = key
            self.folds.append(dict(side=e["side"], keys=keys))

    def _brows(self, given):
        o = _Slot("brows", given, color=..., thick=.20, long=1.15, up=1.55, off=0.)
        mat = o["color"] if isinstance(o["color"], bpy.types.Material) else _paint("Brow", o["color"], .75, .2)
        for e in self.eyes:
            middle, r, sign = e["middle"], e["size"], e["sign"]
            high = e["tall"]*r

            def line(up=0., inner=0., outer=0., pinch=0.):
                """Points along the brow, from the nose outwards, on the skin or in front of the eye."""
                spots = []
                for i in range(15):
                    t = -1+i/7
                    px = middle.x+sign*r*(o["long"]*t+.12-pinch*(1-t)/2)
                    pz = middle.z+high*(o["up"]+.26*(1-t*t)+up)+r*(inner*max(0., (1-t)/2)**1.3+outer*max(0., (1+t)/2)**1.5)
                    try:
                        y = self._front(px, pz)[1].y
                    except ValueError:
                        y = spots[-1].y if spots else middle.y
                    dx, dz = (px-middle.x)/r, (pz-middle.z)/high
                    if dx*dx+dz*dz < 1.3:               # In front of the lid.
                        y = min(y, middle.y-r*sqrt(max(0., 1.35-dx*dx-dz*dz)))
                    spots.append(V((px, y-.35*o["thick"]*r-o["off"], pz)))
                for _ in range(3):
                    spots = [spots[0], *((a+2*b+c)/4 for a, b, c in zip(spots, spots[1:], spots[2:])), spots[-1]]
                return spots
            size = [o["thick"]*r*(.30+.70*sin(pi*(.10+.78*(1-i/14)))**.8) for i in range(15)]
            # A friendly arch at rest. The outer end hangs lower, or it seems to rise when the camera looks down at a round head.
            rest = dict(inner=.08, outer=-.34)
            points, faces = _tube(line(**rest), size)
            ob = _object(self.scene, f"{self.rig.name.split(' •')[0]} • brow{e['bone'][3:]}", points, faces if sign > 0 else [f[::-1] for f in faces], [mat])
            ob.shape_key_add(name="Basis")
            keys = {}
            for name, change in {"up": dict(up=.38), "down": dict(up=-.22, inner=-.70, outer=.44, pinch=.22), "inner-up": dict(inner=.62, outer=-.22, pinch=.10),
                                 "extern-up": dict(outer=.45)}.items():
                key = ob.shape_key_add(name=name, from_mix=False)
                key.data.foreach_set("co", np.array([tuple(p) for p in _tube(line(**{**rest, **{k: rest.get(k, 0)+v for k, v in change.items()}}), size)[0]]).ravel())
                key.slider_max = 1.5
                keys[name] = key
            self.attach(ob, place=Matrix.Identity(4))
            self.brows.append(dict(side=e["side"], keys=keys))

    # Every frame

    def pose(self, frame, face=None, curve=None, **rest):
        """Ears take part in what the face shows. Everything else is as in Faced.pose()."""
        amounts, curve = self._amounts(face or {}), dict(curve or {})
        get = lambda name: sum(amounts.get(f"eyebrows-{s}-{name}", 0.) for s in ("left", "right"))/2
        back, out = 42*get("down")+25*amounts.get("mouth-retraction", 0.), 40*get("inner-up")-12*get("up")
        for ear in [n for n in self.plan.chains if n.startswith("ear")] if abs(back)+abs(out) > .1 else ():
            links = self.plan.chains[ear]
            a, b = self.plan[links[0]][1], self.plan[links[-1]][2]
            up, side = (1. if b.z > a.z else .3), 1 if a.x >= 0 else -1
            curve[ear] = tuple(x+y for x, y in zip(curve.get(ear, (0, 0, 0)), (-back*up, side*out*up, 0)))
        return super().pose(frame, face=face, curve=curve, **rest)

    def alive(self, seconds, **pose):
        """Also flicks an ear now and then and lets a tail sway."""
        out, now = super().alive(seconds, **pose), seconds+20*self._vary("time")
        curve = dict(out.get("curve") or {})
        for k, name in enumerate(n for n in self.plan.chains if n.startswith(("ear", "tail"))):
            add = curve.get(name, (0, 0, 0))
            if name.startswith("ear"):
                every = 5.5+1.5*self._vary(name)
                n = floor(now/every)
                since = now-(n+.5+.4*self._vary(f"{name} {n}"))*every
                flick = ease(since/.06)*(1-ease((since-.07)/.16)) if since > 0 else 0.
                move = (-16*flick, 10*flick*(1 if self.plan[self.plan.chains[name][0]][1].x >= 0 else -1), 0)
            else:
                calm = .3 if name in curve else 1.
                move = (calm*4*sin(2*pi*now/5.3), 0, calm*(11*sin(2*pi*now/3.7+k)+5*sin(2*pi*now/6.1)))
            curve[name] = tuple(x+y for x, y in zip(add, move))
        return {**out, "curve": curve}

    def _show(self, frame, amounts, eyes):
        def key(ob, path):
            if frame is not None:
                ob.keyframe_insert(path, frame=frame)
        for e in self.eyes:
            get = lambda name, first="eye": amounts.get(f"{first}-{e['side']}-{name}", 0.)
            nod, _, side = eyes[e["bone"]]
            e["eye"].rotation_euler = (Matrix.Rotation(radians(-e["turn"]), 3, "Z") @ rigs.rotation((nod, 0, side))).to_euler("XYZ", e["eye"].rotation_euler)
            shut, slit, wide = min(1., get("closure")), min(1., get("slit")), min(1.2, get("opened-up"))
            cheek = min(1., amounts.get("mouth-corner-puller", 0.))
            high, low = -14+92*e["open"]+24*wide-20*slit*(1-cheek), -44-8*wide+16*slit+16*cheek     # Cheeks push up the lower lid of a smile.
            meet = -20+6*cheek
            high, low = max(high+(meet-high)*shut, meet), min(low+(meet-low)*shut, meet)
            lean = e["sign"]*(20*get("inner-up", "eyebrows")-24*get("down", "eyebrows"))*(1-shut)
            for lid, angle, tilt in zip(e["lids"], (high, low), (lean, .25*lean)):
                lid.rotation_euler = radians(-angle), radians(tilt), 0
                key(lid, "rotation_euler")
            for part in (e["eye"], *e["lids"]):         # A closed eye stands out less.
                part.scale = (1-.07*shut,)*3
                key(part, "scale")
            key(e["eye"], "rotation_euler")
            small, large = min(1.2, get("pupil-small")), min(1.2, get("pupil-wide"))
            tree = e["eye"].data.materials[0].node_tree if e["eye"].data.materials else None
            for name, value in (("Iris", 1-.20*small+.05*large), ("Pupil", 1-.38*small+.22*large)):
                if tree and name in tree.nodes:
                    tree.nodes[name].outputs[0].default_value = value
                    if frame is not None:
                        tree.nodes[name].outputs[0].keyframe_insert("default_value", frame=frame)
        for b in self.brows+self.folds:
            for name, slider in b["keys"].items():
                slider.value = min(1.5, amounts.get(f"eyebrows-{b['side']}-{name}", 0.)+(.35*amounts.get("mouth-corner-puller", 0.) if name == "up" else 0.))
                key(slider, "value")
        if self.jaw:
            self.jaw[0].rotation_euler = radians(self.jaw[1]*min(1.2, amounts.get("mouth-open", 0.)*1.6)), 0, 0
            key(self.jaw[0], "rotation_euler")
        for name, slider in self.lips["shapes"].items() if self.lips else ():
            slider.value = min(1.5, amounts.get(name, 0.))
            key(slider, "value")
