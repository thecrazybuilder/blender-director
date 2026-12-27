"""Grow, comb and cut hair, strand by strand, on a person's scalp. Runs inside Blender for people_rig.py.

people.CUTS holds the haircuts. Each is a few plain choices such as {"length": "jaw", "fringe": "side", "mess": .6}."""
from __future__ import annotations

from math import atan2, pi, radians

import bpy
import numpy as np
from mathutils import Vector as V
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

# Where hair begins on an ordinary head: degrees up from the ear at each angle around, from the nose (0) to the back (180).
LINE = np.array([(0, 38), (20, 39), (36, 37), (49, 28), (58, 12), (66, -6), (74, -14), (80, 2), (90, 14), (102, 8), (114, -10), (130, -26), (150, -35), (180, -38)], float)
# Where the top of the head begins for a barber who cuts the sides short, in the same degrees.
RIDGE = np.array([(0, 28), (35, 33), (55, 44), (90, 47), (140, 47), (180, 50)], float)


def _unit(v):
    return v/np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def _angles(p, middle):
    """Degrees around the head from the nose, and degrees up from the ears."""
    d = p-middle
    return np.degrees(np.arctan2(np.abs(d[:, 0]), -d[:, 1])), np.degrees(np.arctan2(d[:, 2], np.hypot(d[:, 0], d[:, 1])))


def _one_tree(meshes):
    points, tris, count = [], [], 0
    for p, t in meshes:
        points.append(p)
        tris.append(np.asarray(t)+count)
        count += len(p)
    return BVHTree.FromPolygons(np.vstack(points).tolist(), np.vstack(tris).tolist())


class Head:
    """The scalp of one person, and everything that hair lies on."""

    def __init__(self, world, faces, joint, size, wears=(), hats=()):
        self.size, self.faces = size, np.array([(f[0], f[k], f[k+1]) for f in faces for k in range(1, len(f)-1)])
        eye = np.array((joint("l-eye")+joint("r-eye"))/2)
        used = np.unique(self.faces)
        self.top = world[used, 2].max()
        tall = self.top-eye[2]
        skull = world[used][world[used, 2] > eye[2]+.25*tall]
        self.middle = np.array([0, (skull[:, 1].min()+skull[:, 1].max())/2, eye[2]+.06*tall])
        self.eye, self.neck = eye, np.array(joint("neck"))
        self.unit = tall/.115                            # 1 for an ordinary adult head.
        self.nose, self.mouth, self.chin = world[[5072, 493, 5296]]                 # The same points on every body.
        self.world = world
        around, up = _angles(world, self.middle)
        self.above = up-np.interp(around, LINE[:, 0], LINE[:, 1])
        self.above[world[:, 2] < self.neck[2]] = -90
        tri = world[self.faces]
        self.normals = _unit(np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0]))
        self.tree, self.hat = _one_tree([(world, self.faces), *wears]), _one_tree(hats) if hats else None

    def tuck(self, points):
        """Press hair under a hat. Seen from the middle of the head nothing lies outside the hat."""
        if not self.hat:
            return points
        flat = points.reshape(-1, 3)
        away = flat-self.middle
        far = np.linalg.norm(away, axis=1)
        for i in np.flatnonzero(far < .3*self.unit):
            hit = self.hat.ray_cast(V(self.middle), V(away[i]), .3*self.unit)
            if hit[0] and far[i] > hit[3]-.004*self.unit:
                flat[i] = self.middle+away[i]*max(hit[3]-.004*self.unit, .02)/far[i]
        return points

    def level(self, name):
        """Heights that a hairdresser would name."""
        eye = self.eye[2]
        mouth, chin = self.mouth[2], self.chin[2]
        return {"brow": eye+.020*self.unit, "eyes": eye-.004*self.unit, "cheek": eye-.040*self.unit, "ear": eye-.030*self.unit, "jaw": .45*mouth+.55*chin,
                "chin": chin, "neck": chin-.035*self.unit, "shoulders": chin-.085*self.unit, "chest": chin-.20*self.unit, "back": chin-.33*self.unit,
                "waist": chin-.48*self.unit}[name]

    def beard(self, cut):
        """Mark where a beard grows instead of hair, in degrees inside its outline."""
        p, u, mouth, chin = self.world, self.unit, self.mouth, self.chin
        x, z, front = np.abs(p[:, 0]), p[:, 2], (self.middle[1]-p[:, 1])/u
        around, up = _angles(p, self.middle)
        out = np.full(len(p), -90.)
        near = lambda *edges: np.minimum.reduce(edges)/u*1400          # From meters to about the scale of degrees.
        if cut["area"] in ("full", "chin"):
            high = np.interp(around, (0, 12, 24, 45, 66, 74), (mouth[2]-.018*u, mouth[2]-.014*u, mouth[2]-.004*u, mouth[2]+.010*u, mouth[2]+.036*u, self.eye[2]-.012*u))
            low = np.interp(around, (0, 40, 74), (chin[2]-.012*u, chin[2]-.004*u, chin[2]+.040*u))
            side = (78-around)/60*.04*u if cut["area"] == "full" else .030*u-x
            out = np.maximum(out, np.where(front > -.01, near(high-z, z-low, side), -90))
        if cut["area"] in ("full", "chin", "lip"):
            wide = (.034 if cut["area"] != "lip" else .030)*u
            below = mouth[2]+.0085*u-.32*np.clip(x-.010*u, 0, None)
            above = self.nose[2]-.001*u-.45*np.clip(x-.006*u, 0, None)
            lip = near(z-below, above-z+.004*u*(x > .02*u), wide-x)
            corner = near(x-.0265*u, .038*u-x, mouth[2]+.010*u-z, z-mouth[2]+.030*u) if cut["area"] != "lip" else lip
            out = np.maximum(out, np.where(p[:, 1] < mouth[1]+.03*u, np.maximum(lip, corner), -90))
        self.above = out

    def roots(self, count, chance, ragged=1.5):
        """Evenly spread places on the scalp, with their normals."""
        own = np.flatnonzero((self.above[self.faces] > -12).any(1) & (self.above[self.faces] > -60).all(1))
        tri = self.world[self.faces[own]]
        area = np.linalg.norm(np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0]), axis=1)
        pick = chance.choice(len(own), 3*count, p=area/area.sum())
        u, v = np.sort(chance.random((2, 3*count)), axis=0)
        share = np.stack([u, v-u, 1-v], 1)
        at = (tri[pick]*share[:, :, None]).sum(1)
        inside = (self.above[self.faces[own]][pick]*share).sum(1)
        keep = np.flatnonzero(inside > ragged*chance.standard_normal(len(at)))[:count]
        return at[keep], self.normals[own][pick][keep], inside[keep]


def _top(at, head):
    """0 on the sides and the back of the head, 1 on top."""
    around, up = _angles(at, head.middle)
    u = np.clip((up-np.interp(around, RIDGE[:, 0], RIDGE[:, 1])+7)/16, 0, 1)
    return u*u*(3-2*u)


def _comb(at, side, cut, head, fringe):
    """The way hair is combed at places on the head."""
    up, crown = np.array([0., 0, 1]), head.middle+np.array([0, .045, .11])*head.unit
    if cut["comb"] == "beard":                          # Down and a little forward, and aside below the nose.
        lip = np.clip((at[:, 2]-head.mouth[2])/(.006*head.unit), 0, 1)*(np.abs(at[:, 0]) < .036*head.unit)
        return _unit(np.stack([np.sign(at[:, 0])*(.12+.9*lip), -.30+.1*lip, -1+.45*lip], 1))
    way = {"back": np.array([0, 1., .10]), "forward": np.array([0, -1., -.1]), "up": up}.get(cut["comb"])
    if way is not None:
        out = np.repeat(way[None], len(at), 0)
        out[:, 0] += .25*side*(cut["comb"] == "back")
    else:                                               # Away from the parting in front, and from the crown behind it.
        behind = np.clip((at[:, 1]-crown[1])/(.05*head.unit)+.5, 0, 1)[:, None]
        round_ = _unit((at-crown)*[1, 1, .3])
        front = np.stack([side, .42+0*side, -.15+0*side], 1)
        out = _unit(front)*(1-behind)+round_*behind
    if cut["sides"] < .4 and cut["comb"] != "up":       # Short sides are combed down and back.
        top = _top(at, head)[:, None]
        out = _unit(out)*top+_unit(np.array([0, .45, -1.]))*(1-top)
    if fringe.any():
        sweep = {"side": np.array([-1., -.55, -.25]), "straight": np.array([0, -1., -.45])}[cut["fringe_way"]]
        own = np.repeat(sweep[None], fringe.sum(), 0)
        own[:, 0] *= cut["side"]
        out[fringe] = own
    return _unit(out)


def _grow(head, cut, at, normal, chance, steps):
    """Guide strands: they leave the scalp, follow the comb, lie on the head and on lower hair, and hang."""
    unit, n = head.unit, len(at)
    split = head.middle[0]+cut["part"]*.05*unit*cut["side"]
    side = np.where(at[:, 0] > split, 1., -1.)
    around, up = _angles(at, head.middle)
    beard = cut["comb"] == "beard"
    rank = np.clip((up+30)/105, 0, 1)                   # Hair from higher up lies over the hair from below.
    line = np.interp(around, LINE[:, 0], LINE[:, 1])
    fringe = (around < 44) & (up-line < 26+10*(cut["fringe_way"] == "side")) if cut["fringe"] else np.zeros(n, bool)
    if cut["fringe_way"] == "side" and cut["fringe"]:   # It starts at the parting.
        fringe &= (at[:, 0]-split)*-cut["side"] > -.004*unit
    tie = None
    if cut["tie"]:
        angle = radians({"low": -12, "middle": 18, "high": 52}[cut["tie"]])
        spot = head.middle+np.array([0, np.cos(angle), np.sin(angle)])*.2*unit
        hit = head.tree.ray_cast(V(spot), V(head.middle-spot))
        tie = np.array(hit[0] if hit[0] else spot)+np.array([0, np.cos(angle), np.sin(angle)])*.012*unit
    level = cut["length"]
    if isinstance(level, str):
        stop = head.level(level)+cut["layers"]*rank*.45*(head.top-head.level(level))
        long = np.full(n, 9.)
        whole = head.top-head.level(level)+.09*unit
    else:
        stop = np.full(n, -9.)
        low = np.clip((head.mouth[2]-at[:, 2])/(.05*unit), 0, 1) if beard else _top(at, head)
        if not beard and cut["sides"] < .4 and cut["comb"] != "up":     # The top is cut so that it ends where the short sides begin.
            edge = head.middle[2]+(.050+.008*chance.standard_normal(n))*unit
            stop = np.where(at[:, 2] > edge+.012*unit, edge, stop)
        long = level*unit*(cut["sides"]+(1-cut["sides"])*low**.8)
        whole = level*unit*1.05
    if fringe.any():
        stop[fringe], long[fringe] = (head.level(cut["fringe"]), 9.) if isinstance(cut["fringe"], str) else (-9., cut["fringe"]*unit)
        whole = max(whole, .15*unit)
    h = whole/(steps-1)
    stiff = np.clip(np.interp(whole, (.03, .10, .30), (.97, .90, .72)), 0, 1)**(h/.012/unit)
    fall = np.interp(whole, (.03, .10, .20, .40), (.03, .25, .50, .60))*(h/.012/unit)
    comb = _comb(at, side, cut, head, fringe)
    lift = .25+.9*cut["volume"]+(1.2 if cut["comb"] == "up" else 0)
    way = _unit(comb-(comb*normal).sum(1, keepdims=True)*normal+normal*lift+chance.normal(size=(n, 3))*.35*cut["mess"])
    lines, now, gone = [at.copy()], at.copy(), np.zeros(n)
    alive, tied = np.ones(n, bool), np.zeros(n, bool)
    skin, gap = normal.copy(), np.zeros(n)              # The scalp below each strand, and how far away it is.
    if cut["comb"] == "part":                           # Hair lies flat along the parting.
        rank = rank*np.clip(.25+1.1*cut["curl"]+np.abs(at[:, 0]-split)/(.05*unit)+np.clip((at[:, 1]-head.middle[1]-.03*unit)/(.03*unit), 0, 1), 0, 1)
    cover = np.where(fringe, .5, 1)*(.0035+(.004+.042*cut["volume"])*rank)*unit
    short, full = not beard and cut["sides"] < .4 and not isinstance(level, str), cover
    for i in range(1, steps):
        if short:                                       # It thins out toward the sides instead of ending in a ledge.
            cover = full*(.15+.85*np.clip((now[:, 2]-head.middle[2]-.050*unit)/(.050*unit), 0, 1))
        pull = _comb(now, side, cut, head, fringe)
        if tie is not None:
            left = tie-now
            far = np.linalg.norm(left, axis=1)
            tied |= far < .022*unit
            pull = np.where(tied[:, None], [0, .25, -1], _unit(left))
        if tie is None:                                 # A comb only guides hair along the head. Then it falls.
            pull = _unit(pull-np.maximum((pull*skin).sum(1, keepdims=True), 0)*skin)
        if short:                                       # Combed hair bends around the back of the head and does not stick out.
            pull = _unit(pull-1.5*np.clip((gap-cover)/(.008*unit), 0, 1)[:, None]*skin)
        held = np.clip((now[:, 2]-head.eye[2]+.01*unit)/(.06*unit), 0, 1) if tie is None else np.where(tied, .2, 1.)
        if tie is None:
            held = held*np.clip(1.6-gap/np.maximum(cover, .004*unit), .8*short, 1)
        way = _unit(way*stiff+pull*(.55 if tie is None else .9)*held[:, None]*min(1, h/.012/unit)+np.array([0, 0, -1])*(fall if tie is None else fall*tied[:, None]))
        step = np.minimum(h, np.maximum(long-gone, 0))*alive
        spot = now+way*step[:, None]
        out = (np.maximum(cover*(1-np.exp(-(gone+step)/(.028*unit))), .0024*unit) if tie is None else np.where(tied, .012, .004+.008*rank)*unit)
        for k in np.flatnonzero(alive):
            q, m, _, d = head.tree.find_nearest(V(spot[k]))
            inside = (V(spot[k])-q).dot(m)
            skin[k], gap[k] = m, max(d, 0)
            if inside < out[k] and (d < .06*unit or inside < 0):
                spot[k] = q+m*out[k]
        if tie is None and not beard:                   # Only a fringe falls over the face.
            limit = (.060-.012*cut["face"])*unit
            shy = ~fringe & (spot[:, 1] < head.middle[1]-.035*unit) & (spot[:, 2] < head.level("brow")+.022*unit) & (np.abs(spot[:, 0]) < limit)
            spot[shy, 0] = side[shy]*limit
        spot = head.tuck(spot)
        moved = spot-now
        way = np.where((np.linalg.norm(moved, axis=1) > 1e-6)[:, None], _unit(.4*way+.6*_unit(moved)), way)
        under = spot[:, 2] < stop                       # The scissors.
        share = np.where(under & alive, np.clip((now[:, 2]-stop)/np.maximum(now[:, 2]-spot[:, 2], 1e-9), 0, 1), 1)
        now = now+(spot-now)*share[:, None]
        gone = gone+np.linalg.norm(spot-lines[-1], axis=1)*share
        alive &= ~under & (gone < long-1e-6)
        lines.append(now.copy())
    lines = np.stack(lines, 1)
    return lines, side, fringe, rank


def _even(lines):
    """The same strands with points evenly spread over their length."""
    n, steps, _ = lines.shape
    along = np.concatenate([np.zeros((n, 1)), np.cumsum(np.linalg.norm(np.diff(lines, axis=1), axis=2), 1)], 1)
    want = along[:, -1:]*np.linspace(0, 1, steps)
    out = np.empty_like(lines)
    for k in range(n):
        for a in range(3):
            out[k, :, a] = np.interp(want[k], along[k], lines[k, :, a])
    return out, along[:, -1]


def _soften(lines, rounds=3):
    for _ in range(rounds):
        lines[:, 1:-1] = .5*lines[:, 1:-1]+.25*(lines[:, :-2]+lines[:, 2:])
    return lines


def _nearest(points, among, count):
    tree = KDTree(len(among))
    for i, p in enumerate(among):
        tree.insert(p, i)
    tree.balance()
    found = [tree.find_n(p, count) for p in points]
    return np.array([[f[1] for f in row] for row in found]), np.array([[f[2] for f in row] for row in found])


def groom(head, cut, seed=4):
    """Points of every strand (strands, steps, 3), how thick it is there, and its shade."""
    chance = np.random.default_rng(seed)
    turns = 0 if not cut["curl"] else 1/np.interp(cut["curl"], (.1, .5, 1), (.12, .055, .016))         # Waves per meter.
    reach = cut["length"] if not isinstance(cut["length"], str) else head.top-head.level(cut["length"])+.09
    steps = int(min(72, max(12 if reach < .1 else 18, 7*turns*reach)))
    at, normal, _ = head.roots(1500, chance)
    guides, side, fringe, rank = _grow(head, cut, at, normal, chance, 26)
    guides, long = _even(_soften(guides))
    # Every strand follows the three nearest guides that are combed the same way.
    roots, normals, edge = head.roots(int(cut["strands"]), chance)
    split = head.middle[0]+cut["part"]*.05*head.unit*cut["side"]
    apart = 4*head.unit                                 # Far enough that no strand mixes two ways.
    kind = lambda p, s, f: np.column_stack([p, apart*s, apart*f])[:, :3]+np.column_stack([apart*s, apart*f, 0*s])
    sides = np.where(roots[:, 0] > split, 1., -1.)
    if cut["tie"] or cut["comb"] != "part":
        side, sides = side*0, sides*0
    own, _ = _nearest(roots, at, 1)
    fringes = fringe[own[:, 0]]
    index, far = _nearest(kind(roots, sides, fringes.astype(float)), kind(at, side, fringe.astype(float)), 3)
    share = 1/np.maximum(far, 1e-4)**2
    share /= share.sum(1, keepdims=True)
    t = np.linspace(0, 1, steps)
    fine = np.linspace(0, 1, guides.shape[1])
    place = np.clip(np.searchsorted(fine, t, "right")-1, 0, len(fine)-2)
    part = ((t-fine[place])/(fine[1]-fine[0]))[None, :, None]
    guides = guides[:, place]*(1-part)+guides[:, place+1]*part-at[:, None]
    lines = roots[:, None]+(guides[index]*share[:, :, None, None]).sum(1)
    length = (long[index]*share).sum(1)

    # Strands gather in locks. Each lock has its own length and bend, and the strands meet towards the tip.
    unit, mess, w = head.unit, cut["mess"], t[None, :, None]
    for spread, pull in ((.0125, .62*cut["locks"]), (.0045, .5*cut["locks"])):
        area = .06*unit*unit                            # Square meters of scalp.
        count = min(len(lines)//4, max(12, int(area/(spread*unit)**2)))
        heads = chance.choice(len(lines), count, replace=False)
        near, _ = _nearest(kind(roots, sides, fringes.astype(float)), kind(roots, sides, fringes.astype(float))[heads], 1)
        near = near[:, 0]
        if spread > .01:
            lock = near
            trim = 1-np.abs(chance.normal(size=count))*.30*mess
            lines = _shorten(lines, np.clip(trim, .45, 1)[near]*(1-.05*chance.random(len(lines))))
            bend = chance.normal(size=(count, 3))*[1, 1, .3]*.013*mess*unit
            lines += (bend[near][:, None])*w**1.7*np.clip(length/(.12*unit), .15, 1)[:, None, None]
        centers = lines[heads][near]
        lines += (centers-lines)*pull*np.clip(w*1.25, 0, 1)**1.3
    ahead = _unit(np.gradient(lines, axis=1))
    out = _unit(lines-head.middle-(lines-head.middle)*[0, 0, .7])
    x = _unit(np.cross(ahead, out))
    y = np.cross(ahead, x)
    if cut["curl"]:
        run = np.cumsum(np.linalg.norm(np.diff(lines, axis=1, prepend=lines[:, :1]), axis=2), 1)/unit
        phase = (chance.random(lock.max()+1)*2*pi)[lock]+chance.normal(size=len(lines))*(.25+.5*cut["curl"])
        angle = 2*pi*turns*run*(1+.12*chance.normal(size=lock.max()+1))[lock][:, None]+phase[:, None]
        wide = np.interp(cut["curl"], (.1, .5, 1), (.007, .010, .0042))*unit*np.clip(run/.03, 0, 1)
        flat = np.interp(cut["curl"], (.1, .6), (.35, 1))       # Waves lie flatter than curls.
        lines += (np.cos(angle)*wide)[:, :, None]*x+(np.sin(angle)*wide*flat)[:, :, None]*y
    # No hair is perfect. A few stray far.
    stray = (.0006+.0022*mess)*unit*chance.standard_gamma(1.2, len(lines))+(chance.random(len(lines)) < .03)*.010*unit*chance.random(len(lines))
    for _ in range(2):
        beat, shift = chance.uniform(.6, 2.4, len(lines)), chance.random(len(lines))*2*pi
        size = (stray[:, None]*np.sin(2*pi*beat[:, None]*t+shift[:, None])*t**.7)[:, :, None]
        lines += size*(x if _ else y)
    # Nothing sinks into the skin.
    near = np.linalg.norm(lines[:, 1:]-head.middle, axis=2) < .16*unit
    for i, k in zip(*np.nonzero(near[:, ::2])):
        p = V(lines[i, 1+2*k])
        q, m, _, _ = head.tree.find_nearest(p)
        deep = (p-q).dot(m)
        if deep < .0020*unit:                           # The skin is a little rounder in the picture than here.
            push = np.array(m)*(.0020*unit-deep)
            lines[i, 1+2*k] += push
            if 2+2*k < steps:
                lines[i, 2+2*k] += push
    lines = head.tuck(lines)
    thick = cut["thick"]*unit*np.minimum(1, 1.25*(1-t[None]**3)+.12)*chance.uniform(.8, 1.2, len(lines))[:, None]
    shade = chance.normal(size=len(lines))*.34+(chance.normal(size=lock.max()+1)*.16)[lock]
    return dict(lines=lines, thick=thick, shade=shade, edge=edge)


def _shorten(lines, share):
    """Cut every strand to a share of its length, with evenly spread points."""
    steps = lines.shape[1]
    want = np.linspace(0, 1, steps)[None]*share[:, None]*(steps-1)
    low = np.clip(want.astype(int), 0, steps-2)
    part = (want-low)[:, :, None]
    row = np.arange(len(lines))[:, None]
    return lines[row, low]*(1-part)+lines[row, low+1]*part


def _nodes():
    """Bones carry the hair. Whatever hangs free swings and falls to the ground when the head tilts."""
    name = "Hair on a head"
    tree = bpy.data.node_groups.get(name)
    if tree:
        return tree
    tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
    for label, kind, way in (("Hair", "NodeSocketGeometry", "INPUT"), ("Rig", "NodeSocketObject", "INPUT"), ("Swing", "NodeSocketVector", "INPUT"), ("Twist", "NodeSocketFloat", "INPUT"), ("Hair", "NodeSocketGeometry", "OUTPUT")):
        tree.interface.new_socket(label, in_out=way, socket_type=kind)
    new, link = tree.nodes.new, tree.links.new
    start, end, place = new("NodeGroupInput"), new("NodeGroupOutput"), new("GeometryNodeSetPosition")

    def value(label, kind):
        node = new("GeometryNodeInputNamedAttribute")
        node.data_type, node.inputs["Name"].default_value = kind, label
        return next(o for o in node.outputs if o.enabled and o.name == "Attribute")

    def math(op, a, b=None, vector=True):
        node = new("ShaderNodeVectorMath" if vector else "ShaderNodeMath")
        node.operation = op
        for socket, x in zip([i for i in node.inputs if i.enabled], (a, b)):
            if x is not None:
                link(x, socket) if hasattr(x, "links") else setattr(socket, "default_value", x)
        return next(o for o in node.outputs if o.enabled)
    away = value("away", "FLOAT_VECTOR")
    inward = math("MINIMUM", math("DOT_PRODUCT", start.outputs["Swing"], away), 0., vector=False)
    back = new("ShaderNodeVectorMath")
    back.operation = "SCALE"
    link(away, back.inputs[0])
    link(inward, back.inputs["Scale"])
    free = math("SUBTRACT", start.outputs["Swing"], back.outputs[0])        # Hair does not swing into the head.
    swing = new("ShaderNodeVectorMath")
    swing.operation = "SCALE"
    link(free, swing.inputs[0])
    link(value("hang", "FLOAT"), swing.inputs["Scale"])
    twist = new("ShaderNodeVectorMath")
    twist.operation = "SCALE"
    link(value("round", "FLOAT_VECTOR"), twist.inputs[0])
    link(start.outputs["Twist"], twist.inputs["Scale"])
    still = new("GeometryNodeInputPosition").outputs[0]
    moved = math("ADD", math("ADD", still, swing.outputs[0]), twist.outputs[0])
    ends = []
    for bone in ("head", "chest"):
        info, undo, rest, turn = (new(k) for k in ("GeometryNodeBoneInfo", "FunctionNodeInvertMatrix", "FunctionNodeTransformPoint", "FunctionNodeTransformPoint"))
        link(start.outputs["Rig"], info.inputs["Armature"])
        info.inputs["Bone Name"].default_value = bone
        link(info.outputs["Rest Pose"], undo.inputs[0])
        link(moved if bone == "head" else still, rest.inputs[0])
        link(undo.outputs[0], rest.inputs[1])
        link(rest.outputs[0], turn.inputs[0])
        link(info.outputs["Pose"], turn.inputs[1])
        ends.append(turn.outputs[0])
    mix = new("ShaderNodeMix")
    mix.data_type = "VECTOR"
    sockets = [i for i in mix.inputs if i.enabled]
    link(value("low", "FLOAT"), sockets[0])
    link(ends[0], sockets[1])
    link(ends[1], sockets[2])
    link(start.outputs["Hair"], place.inputs["Geometry"])
    link(next(o for o in mix.outputs if o.enabled), place.inputs["Position"])
    link(place.outputs[0], end.inputs[0])
    return tree


def material(color):
    """Light travels through hair and shines twice, once in the color of the lamp and once in the color of the hair."""
    mat = bpy.data.materials.new("Hair")
    if not mat.node_tree:
        mat.use_nodes = True
    nodes, link = mat.node_tree.nodes, mat.node_tree.links.new
    nodes.remove(next(n for n in nodes if n.type == "BSDF_PRINCIPLED"))
    hair, tone = nodes.new("ShaderNodeBsdfHairPrincipled"), nodes.new("ShaderNodeAttribute")
    tone.attribute_name = "Shade"
    link(tone.outputs["Color"], hair.inputs["Color"])
    for key, amount in (("Roughness", .26), ("Radial Roughness", .42), ("Random Roughness", .4), ("Coat", 0), ("Reflection", .6)):
        if key in hair.inputs:
            hair.inputs[key].default_value = amount
    link(hair.outputs[0], next(n for n in nodes if n.type == "OUTPUT_MATERIAL").inputs["Surface"])
    mat.diffuse_color = (*[float(c) for c in color], 1)
    return mat


def build(scene, rig, head, cut, color, seed=4, name="Hair"):
    """The hair as one editable curves object that follows the head and chest bones of rig."""
    if cut["comb"] == "beard":
        head.beard(cut)
    made = groom(head, cut, seed)
    lines, n = made["lines"], len(made["lines"])
    steps = lines.shape[1]
    data = bpy.data.hair_curves.new(name)
    data.add_curves([steps]*n)
    data.set_types(type="CATMULL_ROM")
    flat = lines.reshape(-1, 3)
    data.position_data.foreach_set("vector", flat.astype(np.float32).ravel())

    def save(name, kind, domain, values, key="value"):
        spot = data.attributes.get(name) or data.attributes.new(name, kind, domain)
        spot.data.foreach_set(key, np.asarray(values, np.float32).ravel())
    save("radius", "FLOAT", "POINT", made["thick"])
    run = np.cumsum(np.linalg.norm(np.diff(lines, axis=1, prepend=lines[:, :1]), axis=2), 1)
    loose = lines[:, :, 2] < head.eye[2]+.012*head.unit                 # Above that it lies on the skull.
    axis = lines-np.array([head.neck[0], head.middle[1], 0])
    begin = np.where(loose.any(1), run[np.arange(n), loose.argmax(1)], run[:, -1])
    hang = np.clip(run-begin[:, None], 0, .45*head.unit)
    save("hang", "FLOAT", "POINT", hang)
    save("round", "FLOAT_VECTOR", "POINT", np.stack([-axis[:, :, 1], axis[:, :, 0], 0*hang], 2)*np.clip(hang/(.16*head.unit), 0, 1)[:, :, None], "vector")
    away = _unit((lines-np.array([head.neck[0], head.neck[1], 0]))*[1, 1, 0])
    save("away", "FLOAT_VECTOR", "POINT", away, "vector")
    behind = np.clip((lines[:, :, 1]-head.neck[1])/(.05*head.unit), 0, 1)     # Hair at the back rests on the neck.
    low = np.clip((head.level("neck")+(.085*behind-.02)*head.unit-lines[:, :, 2])/(.14*head.unit), 0, 1)
    save("low", "FLOAT", "POINT", .8*low*low*(3-2*low))
    t = np.linspace(0, 1, steps)[None]
    tone = .5*np.exp(made["shade"][:, None])*(.62+.38*np.clip(t*2.5, 0, 1))      # A mass of hair looks lighter than one strand.
    shade = np.ones((n, steps, 4), np.float32)
    shade[:, :, :3] = np.clip(np.maximum(np.asarray(color), .003)[None, None]*tone[:, :, None], 0, .95)
    save("Shade", "FLOAT_COLOR", "POINT", shade, "color")
    data.materials.append(material(color))
    ob = bpy.data.objects.new(name, data)
    scene.collection.objects.link(ob)
    ob.parent = rig
    ob["soft"] = True
    tree = _nodes()
    follow = ob.modifiers.new("Follow", "NODES")
    follow.node_group = tree
    keys = {i.name: i.identifier for i in tree.interface.items_tree if i.in_out == "INPUT"}
    getattr(follow.properties.inputs, keys["Rig"]).value = rig
    ob["swing_input"], ob["twist_input"] = keys["Swing"], keys["Twist"]
    return ob


def swing(ob, frames, turns, spots, fps, length, wind=None):
    """Key the swing of loose hair from how the head moves: turns are the head's rotations from rest and spots its places in the world.

    Hair hangs towards the ground, stays behind when the head starts and swings on when it stops."""
    if len(frames) < 2:
        return
    inputs = ob.modifiers["Follow"].properties.inputs
    lag, twist = (getattr(inputs, ob[key]) for key in ("swing_input", "twist_input"))
    down, dt = np.array([0, 0, -1.]), 1/fps
    spots = np.array(spots, float)
    before = lambda x: np.vstack([x[:1], x[:-1]])       # Hair only knows what has happened, never what comes next.
    speed = (spots-before(spots))*fps
    speed[0] = speed[1]
    push = (speed-before(speed))*fps
    push = np.clip((push+2*before(push)+before(before(push)))/4, -45, 45)
    beat = 2*pi*float(np.interp(length, (.05, .15, .40), (4.2, 2.6, 1.5)))
    rest = lambda k: np.array(turns[k]).T @ _unit(down*9.81-.55*push[k]+(0 if wind is None else np.asarray(wind((frames[k]-1)/fps), float)))
    now, fast = rest(0), np.zeros(3)
    faces = np.unwrap([atan2(-turn[0][1], turn[1][1]) for turn in turns])       # Where the head points, seen from above.
    hair, spin = faces[0], 0.
    for k, f in enumerate(frames):
        goal = rest(k)
        for _ in range(8):                              # Small steps keep a quick turn stable.
            fast += (beat*beat*(goal-now)-2*.38*beat*fast)*dt/8
            now = now+fast*dt/8
            spin += (beat*beat*(faces[k]-hair)-2*.38*beat*spin)*dt/8
            hair += spin*dt/8
        lean = now-down
        most = 1.1/max(1.1, np.linalg.norm(lean))
        lag.value = [float(x) for x in lean*most*.85]
        twist.value = float(np.clip(hair-faces[k], -.7, .7))
        for key in ("swing_input", "twist_input"):
            ob.keyframe_insert(f'modifiers["Follow"].properties.inputs.{ob[key]}.value', frame=f)
