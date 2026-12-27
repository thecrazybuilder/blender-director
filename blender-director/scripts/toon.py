"""Turn a realistic person from people.py into a cartoon one. Runs inside Blender, called by people_rig.py for people made with cartoon=.

The artists' body is bent into the proportions of an animated film before clothes, hair, joints and expressions are put on it, so
all of them fit: a large round head with big eyes and a small nose, a slim neck, narrow shoulders, thin limbs, and clear hands and feet."""
from __future__ import annotations

import numpy as np

import faces


def _ease(x):
    x = np.clip(x, 0, 1)
    return x*x*(3-2*x)


class Shape:
    """How the points of one body move. Everything is in the artists' space: decimeters, Y up, Z to the front."""

    def __init__(self, body, joint, share, amount, eye, inner, balls):
        """joint(name) is the middle of a joint and share(name) how much each point belongs to a bone. eye holds the points of the left eyeball,
        inner the points of the teeth and the tongue, balls those of the eyes."""
        self.much, self.eye = amount, float(np.ptp(eye[:, 1])/2)
        self.ball = np.array([(eye[:, 0].min()+eye[:, 0].max())/2, (eye[:, 1].min()+eye[:, 1].max())/2, eye[:, 2].min()+self.eye])
        off = eye-self.ball                             # How far it reaches in each direction, with the clear bulge in front of the iris. Eyes turn.
        far, turned = np.linalg.norm(off, axis=1)/self.eye, np.degrees(np.arctan2(np.hypot(off[:, 0], off[:, 1]), off[:, 2]))
        self.steps = np.arange(0, 181, 5.)
        self.reach = np.array([far[np.abs(turned-t) < 13].max(initial=1.) for t in self.steps])
        spots = ("neck", "head", "head-2", "l-eye", "r-eye", "mouth", "l-shoulder", "r-shoulder", "l-elbow", "r-elbow", "l-hand", "r-hand", "l-upper-leg", "r-upper-leg",
                 "l-knee", "r-knee", "l-ankle", "r-ankle")
        self.at = {k: np.array(joint(k)) for k in spots}
        self.head = share("head")
        self.neck = share("neck")
        self.sides = {k: dict(arm=share(f"arm{s} upper")+share(f"arm{s} lower")+share(f"arm{s} hand"), upper=share(f"arm{s} upper"), lower=share(f"arm{s} lower"), hand=share(f"arm{s} hand"),
                              thigh=share(f"leg{s} thigh"), shin=share(f"leg{s} shin"), foot=share(f"leg{s} foot")+share(f"leg{s} toes"), shoulder=share("shoulder"+s)) for k, s in (("l", ".L"), ("r", ".R"))}
        face = body[(self.head > .9) & (np.abs(body[:, 0]) < .12)]
        middle = self.at["l-eye"][1]
        nose = face[(face[:, 1] < middle) & (face[:, 1] > middle-.75)]
        self.nose = nose[np.argmax(nose[:, 2])]
        self.mouth = np.array((0, body[list(inner), 1].mean(), self.nose[2]-.12))
        self.inner = np.zeros(len(body))                # Teeth and tongue.
        self.inner[list(inner)] = 1
        self.balls = np.zeros(len(body), bool)
        self.balls[list(balls)] = True
        self.outer = np.zeros(len(body), bool)          # Lids and cheeks, but not the lining behind them that lies inside the eye.
        for s in (1, -1):
            off = body-self.ball*[s, 1, 1]
            deep, turned = np.linalg.norm(off, axis=1), np.degrees(np.arctan2(np.hypot(off[:, 0], off[:, 1]), off[:, 2]))
            self.outer |= (s*body[:, 0] > 0) & (deep > self.eye*np.interp(turned, self.steps, self.reach)) & (deep < 3*self.eye) & (self.head > .5)
        self.outer &= ~self.balls & (self.inner == 0)

    def __call__(self, points):
        """Where these points of the body go. Give all of them, in the usual order."""
        p, a, at = np.array(points, float), self.much, self.at

        def around(p, middle, grow, near, far, share=1.):
            """Scale what lies near a point, less and less up to the distance far."""
            off = p-middle
            w = (1-_ease((np.linalg.norm(off, axis=1)-near)/(far-near)))*share
            return middle+off*(1+(np.asarray(grow)-1)*w[:, None])
        # The face first, in its real size.
        r, gap = self.eye, .5*(at["l-eye"][0]-at["r-eye"][0])
        free = 1-(1-_ease((p[:, 1]-self.mouth[1]-.04)/.42))*(1-_ease((np.abs(p[:, 0])-.26)/.42))     # The lips keep their line.
        for k, s in (("l-eye", 1), ("r-eye", -1)):
            eye, side = self.ball*[s, 1, 1], self.head*_ease(s*p[:, 0]/(.6*gap))
            off = p-eye
            flat, deep = np.hypot(off[:, 0], off[:, 1]), np.linalg.norm(off, axis=1)
            wide = (1-_ease((flat-1.1*r)/(4.6*r)))*side*_ease((p[:, 2]-at["head"][2]+.2)/.4)*free
            near, ball = (1-_ease((deep-1.25*r)/(2.2*r)))*side, self.balls[:, None]
            skin = off[:, :2]*(1+np.array((.42, .56))*a*wide[:, None])
            long = deep*(1+.42*a*near)                      # Lids that open further still lie on the ball.
            z = off[:, 2]+(np.sqrt(np.maximum(long**2-(skin**2).sum(1), (.3*long)**2))-off[:, 2])*near*(off[:, 2] > 0)-.02*a*wide*(1-near)
            p = np.where(ball*(s*p[:, :1] > 0), eye+off*(1+.36*a), np.column_stack([eye[:2]+skin, eye[2]+z]))
            p[:, 0] += s*.15*a*gap*np.where(self.balls & (s*p[:, 0] > 0), 1, wide)
            # No lid cuts into the eye.
            middle = eye+[s*.15*a*gap, 0, 0]
            off = p-middle
            deep, turned = np.maximum(np.linalg.norm(off, axis=1), 1e-9), np.degrees(np.arctan2(np.hypot(off[:, 0], off[:, 1]), off[:, 2]))
            least = r*(1+.42*a)*(np.interp(turned, self.steps, self.reach)+.05)
            inside = self.outer & (side > .5) & (turned < 100) & (deep < least)
            p[inside] = (middle+off*(least/deep)[:, None])[inside]
        p = around(p, self.nose+[0, .12, -.22], 1-np.array((.16, .12, .26))*a, .10, .55, free*self.head)
        p[:, 0] *= 1+.10*a*self.head*(1-_ease((np.hypot(p[:, 1]-self.mouth[1], .8*p[:, 0])-.25)/.45))
        inside = self.inner*a
        p[:, 2] -= .05*inside
        p[:, 1] += ((self.mouth[1]-p[:, 1])*.14-.055)*inside           # A smile shows the upper teeth.
        up, down = _ease((p[:, 1]-at["l-eye"][1]+.1)/.7), _ease((at["l-eye"][1]-.35-p[:, 1])/.65)
        p[:, 0] *= 1+self.head*a*(.10*up-.12*down)
        p[:, 2] = np.where(self.head > 0, p[:, 2]+self.head*a*.10*up*(p[:, 2]-at["head"][2]), p[:, 2])
        # A slim neck and a large head on top of it.
        middle = at["neck"]+(at["head"]-at["neck"])*np.clip((p[:, 1]-at["neck"][1])/(at["head"][1]-at["neck"][1]), 0, 1)[:, None]
        thin = (1-.24*a*self.neck)[:, None]
        p = np.where(self.neck[:, None] > 0, middle+(p-middle)*[1, 0, 1]*thin+(p-middle)*[0, 1, 0], p)
        rise = np.clip(self.head+self.neck*_ease((p[:, 1]-at["neck"][1])/(at["head"][1]-at["neck"][1])), 0, 1)
        base = at["neck"]*.6+at["head"]*.4
        p = base+(p-base)*(1+.52*a*rise)[:, None]
        for k, s in (("l", 1), ("r", -1)):
            w = self.sides[k]
            spots = {n: at[f"{k}-{n}"] for n in ("shoulder", "elbow", "hand", "upper-leg", "knee", "ankle")}
            for part, first, last, grow in (("upper", "shoulder", "elbow", .80), ("lower", "elbow", "hand", .80), ("thigh", "upper-leg", "knee", .90), ("shin", "knee", "ankle", .80)):
                start, line = spots[first], spots[last]-spots[first]
                t = ((p-start) @ line)/(line @ line)
                foot = start+np.clip(t, -.2, 1.2)[:, None]*line
                p += (foot-p)*((1-grow)*a*w[part]*_ease(t/.30+.15))[:, None]
            hand, ankle = spots["hand"], spots["ankle"]
            p = np.where(w["hand"][:, None] > 0, hand+(p-hand)*(1+.16*a*w["hand"])[:, None], p)
            p = np.where(w["foot"][:, None] > 0, ankle+(p-ankle)*(1+.20*a*w["foot"])[:, None], p)
            shift = .17*a*abs(spots["shoulder"][0])
            trunk = _ease((p[:, 1]-at["l-upper-leg"][1]-1.2)/2.6)*np.clip(np.abs(p[:, 0])/abs(spots["shoulder"][0]), 0, 1)*(s*p[:, 0] > 0)
            p[:, 0] -= s*shift*np.maximum(np.clip(w["arm"], 0, 1), np.where(w["arm"] < 1, trunk, 0))*(self.head < .5)
        return p


def paint(mat, kind, amount):
    """Painted skin in place of a photograph, with soft tones and no pores, and a light in the eyes."""
    tree = mat.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    picture = next((n for n in tree.nodes if n.type == "TEX_IMAGE"), None)
    if kind == "skin" and picture:
        image = picture.image.copy()                    # A tiny copy is as smooth as paint and keeps lips and cheeks.
        image.name = f"Painted {picture.image.name}"
        image.scale(*(max(64, int(n*(.12-.06*amount))) for n in image.size))
        picture.image, picture.interpolation = image, "Cubic"
        for link in list(shader.inputs["Normal"].links):
            tree.links.remove(link)
        pixels = np.empty(len(image.pixels), np.float32)
        image.pixels.foreach_get(pixels)
        pixels = pixels.reshape(-1, image.channels)     # Less shadow painted around the eyes than on a photograph.
        pixels[:, :3] += (np.median(pixels[:, :3], axis=0)-pixels[:, :3])*.38*amount
        image.pixels.foreach_set(pixels.ravel())
        image.update()
        image.pack()
        warm, first = tree.nodes.new("ShaderNodeHueSaturation"), shader.inputs["Base Color"].links[0].from_socket
        warm.inputs["Saturation"].default_value, warm.inputs["Value"].default_value = 1+.18*amount, 1+.08*amount
        tree.links.new(first, warm.inputs["Color"])
        tree.links.new(warm.outputs[0], shader.inputs["Base Color"])
        shader.inputs["Subsurface Weight"].default_value, shader.inputs["Roughness"].default_value = .15+.12*amount, .46
    if kind == "eyes":
        faces.glint(mat)
    if kind == "teeth" and shader.inputs["Base Color"].links:       # They lie in the shade of the lips, where real ones look gray.
        white, first = tree.nodes.new("ShaderNodeHueSaturation"), shader.inputs["Base Color"].links[0].from_socket
        white.inputs["Saturation"].default_value, white.inputs["Value"].default_value = 1-.35*amount, 1+.9*amount
        tree.links.new(first, white.inputs["Color"])
        tree.links.new(white.outputs[0], shader.inputs["Base Color"])
    return mat
