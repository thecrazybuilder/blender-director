# Rig any character

Use `rigs` to give your own model a skeleton that bends smoothly: a person, an animal, a creature with a tail, a robot or a walking plant. The [built-in actor](actors.md) already has one. Animals and creatures also get a [face](#give-it-a-face) and [fur](#fur). Balls, vehicles and most props need no skeleton. Animate those directly.

Have a finished model of a person already? [Bring it in with one call](#bring-in-a-finished-person). For anything else, [model it around a plan](#model-plan-bind-pose).

Work in meters, Z up, ground at zero. The character faces −Y with its left on +X. Angles in this module are degrees.

## Bring in a finished person

`autorig.person` opens a human-shaped model, finds its joints and fingers from its shape, and returns a rig that can stand, walk, wave and reach. It works for people, avatars, clothed characters, mannequins and human-shaped robots.

```python
import autorig, bpy, looks

def build(scene, shot, film):
    bpy.ops.mesh.primitive_plane_add(size=40)
    hero = autorig.person("Hero", scene, "models/hero.glb", height=1.75)
    here, there = (0, 1.8, 0), (0, 0, 0)
    arrive = hero.walk_time(here, there)                    # Seconds at a relaxed pace.
    for f in range(1, scene.frame_end+1):
        t = (f-1)/scene.render.fps
        pose = hero.walk(here, there, t/arrive)
        if t > arrive+.3:                                   # A short pause, then the wave.
            pose = hero.wave((t-arrive-.3)/3, at=there, yaw=pose["yaw"])
        hero.pose(f, **hero.alive(t, **pose))               # Breathing and small shifts of weight.
    hero.finish()
    looks.camera(scene, target=(0, 0, .95), height=2.4)
    looks.apply(scene, shot["style"], target=(0, 0, 1))
```

- Copy the model into the film folder and list it in `assets`. It opens .glb, .gltf, .vrm, .fbx, .obj, .usd, .ply, .stl and .blend files. Instead of a path you can pass a list of meshes that are already in the scene.
- The model needs a head, two arms and two legs, standing straight with its arms away from its sides. A T-pose or A-pose is best. It may face any way, have any size and carry an old skeleton, which is replaced. The character ends up at the center of the scene, facing −Y.
- An error says what is wrong with an unsuitable model, for example one that is sitting or has its arms against its body. Pick another model or change its pose in Blender. Four-legged animals need a [plan](#model-plan-bind-pose).
- Hands that are modeled with separate fingers get finger bones for `grip`. Other hands stay in one piece.
- Long hair slides over clothes. Loose skirts, capes and very baggy trousers follow the nearest bones, so check them in motion. A separate cape or scarf can be [real cloth](people.md#cloth).
- Use only models you have the right to use, and keep their license with the film.
- Building takes about 5 to 20 seconds for each character. Run the [pose test](#test-the-joints) once and look at its pictures.

## Model, plan, bind, pose

```python
import bpy, faces, fur, looks, paws, rigs
from mathutils import Vector

def material(name, color):
    m = bpy.data.materials.new(name)
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*color, 1)
    return m

def ball(at, size, mat):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=20, location=at)
    ob = bpy.context.object
    ob.scale = size
    ob.data.materials.append(mat)
    return ob

def limb(a, b, r1, r2, mat):
    a, b = Vector(a), Vector(b)
    bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=r1, radius2=r2, depth=(b-a).length, location=(a+b)/2,
                                    rotation=(b-a).to_track_quat("Z", "Y").to_euler())
    ob = bpy.context.object
    ob.data.materials.append(mat)
    return ob

def make_cat(scene):
    coat, pale, pink = material("Coat", (.16, .13, .12)), material("Pale", (.75, .72, .70)), material("Nose", (.45, .16, .16))
    plan = rigs.animal(length=.45, height=.30, width=.10, tail=.32, head=.11)
    at = lambda bone, end=False: plan[bone][2 if end else 1]        # Start or end of a bone.
    head = at("head")
    parts = [ball((0, .08, .25), (.065, .14, .07), coat), ball((0, -.12, .25), (.065, .11, .075), coat),
             limb(at("neck"), head, .05, .045, coat), ball(head+Vector((0, -.03, .01)), (.070, .065, .062), coat),
             ball(head+Vector((0, -.085, -.014)), (.034, .026, .024), pale)]
    for side in (".L", ".R"):
        for leg, r in (("front", .024), ("hind", .032)):
            hip, knee, ankle = (at(f"{leg}{side} {part}") for part in ("thigh", "shin", "foot"))
            parts += [ball(hip, (r*1.2, r*1.6, r*1.7), coat), limb(hip, knee, r*1.2, r*.8, coat), ball(knee, (r*.8,)*3, coat),
                      limb(knee, ankle, r*.8, .014, coat), ball(ankle, (.015,)*3, coat)]
            parts += paws.foot(plan, leg+side, pale, toes=4, ankle=.014)
        x = .035 if side == ".L" else -.035
        base = head+Vector((x, -.02, .05))
        tip = base+Vector((x*.3, 0, .06))
        plan.chain("ear"+side, "head", [base, (base+tip)/2, tip])     # Add your own chains before binding.
        parts.append(limb(base, tip, .026, .003, coat))
    for i in range(1, 5):
        parts += [limb(at(f"tail{i}"), at(f"tail{i}", True), .017, .016, coat), ball(at(f"tail{i}", True), (.0165,)*3, coat)]
    body = rigs.fuse(scene, "Cat", parts, detail=.006)               # One smooth body. Colors carry over.
    nose = ball(head+Vector((0, -.111, -.002)), (.008, .005, .006), pink)
    cat = faces.Creature("Cat", scene, plan, [body, nose], hard={nose: "head"},
                         eyes={"at": (.030, head.z+.026), "size": .0165, "iris": (.30, .42, .06), "pupil": "slit", "iris_size": .7},
                         mouth={"at": head.z-.018, "wide": .05})
    fur.grow(cat, length=.012)
    return cat

def build(scene, shot, film):
    bpy.ops.mesh.primitive_plane_add(size=20)
    cat = make_cat(scene)
    last = scene.frame_end
    for f in range(1, last+1):
        t = (f-1)/scene.render.fps
        pose = cat.walk((0, .45, 0), (0, -.30, 0), (f-1)/(last-1))
        seen = (2, -1.5, .3) if f > last/2 else (0, -3, .2)              # Something to its left catches its eye.
        cat.pose(f, **cat.alive(t, look=seen, face={"surprised": .6*rigs.ease((f-last/2)/5)}, **pose))
    cat.finish()
    looks.camera(scene, target=(0, 0, .2), azimuth=60, elevation=8, height=.9)
    looks.apply(scene, shot["style"], target=(0, 0, .2), scale=.4)
```

1. **Plan the joints.** `rigs.person(height, shoulders, hips)` and `rigs.animal(length, height, width, tail, head)` return a plan that fits those sizes. A plan is a dictionary of `{bone: (parent, start, end)}`, so print it to see every name and position. Build the model around those points, or fit the plan to a finished model with `plan.move(bone, start, end)`.
2. **Model in the plan's pose.** Limbs should run through the middle of their body parts and stand clear of the body.
3. **Fuse the soft body.** `rigs.fuse(scene, name, parts, detail)` merges overlapping closed shapes into one smooth skin with no seams at the joints. `detail` is the size of the smallest feature in meters. Leave out eyes, mouth, teeth, glasses and hard armor.
4. **Bind.** `faces.Creature(name, scene, plan, parts, eyes=..., mouth=...)` attaches every mesh with smooth weights. Overlapping clothes follow the body under them. Small separate pieces stay rigid. For a robot or a hat, name the bone: `hard={helmet: "head"}`. Something without a face, such as a walking table, can use `rigs.Rig(name, scene, plan, parts)`.
5. **Test.** Run the [pose test](#test-the-joints) before animating.

Imported animals and creatures work too. Convert them to meshes, apply their scale, remove any old skeleton, fit a plan to them and pass all their parts to `Creature`.

## Hands and feet

Viewers notice hands and feet first, so do not build them from a few balls. `paws` gives them real proportions and finger bones for `grip`, `wave` and [`hands`](#hands-that-act):

```python
import paws
for side in (".L", ".R"):                                                # After plan.leg() and plan.arm(..., human=True), before rigs.fuse().
    parts += paws.hand(plan, "arm"+side, skin, fingers=3, wrist=.03)     # A thumb and 2, 3 or 4 fingers, as long as the hand in the plan.
    parts += paws.foot(plan, "leg"+side, skin, toes=3, ankle=.04)        # 0 toes for a sock or a shoe, up to 5.
claws = paws.claws(plan, horn)                                           # Optional. Pass it to the rig beside the body.
```

- `wrist` and `ankle` are the radius where the forearm and the shin end. `thick` goes from .8 for slim fingers to 1.4 for a chubby monster, `wide` broadens the palm or the foot. Three fingers look right on most cartoon characters.
- The hand in the plan runs from the wrist to the fingertips. Make it about as long as the face is high, or larger for a cartoon.
- `fuse` gives hands and toes a finer skin than the rest, so `detail` can stay coarse.
- Paws of four-legged animals work the same way with `paws.foot`.

## Give it a face

`faces.Creature` cuts a real mouth into the skin and sets eyes with lids into it, so an animal, a monster or a toy acts with the same words as a [person](people.md#pose-and-animate): `look`, `face`, `blink`, `attention`, `feel` and `voice`. Without eyes that look at something a character seems dead, so give every creature with a head a face and pass `look` on every frame.

```python
beast = faces.Creature("Beast", scene, plan, [body],
    eyes={"at": (.085, .60), "size": .062, "iris": (.35, .16, .03)},     # x and z of the left eye as seen from the front, and its radius.
    mouth={"at": .44, "wide": .20, "teeth": (.85, .82, .74)},            # Its height, and its length along the skin.
    brows={"color": (.05, .07, .10)})
beast.pose(f, **beast.alive(t, look=(0, -3, 1), face={"happy": .7, "mouth-open": .3}))
beast.pose(f, **beast.feel(t, [(0, {"happy": .5}, ball_at), (1.2, {"afraid": .8}, dog_at)]))
```

- Model the head first, as one closed skin from `rigs.fuse` that faces −Y, with a muzzle, cheeks and a nose. Leave the places of the eyes and the mouth smooth. Eyes settle into the skin by themselves and are mirrored. An eye at x = 0 stays alone.
- `eyes` also takes `white`, `pupil` ("round", "slit", "wide"), `iris_size`, `tall` for upright cartoon eyes, `out` for how much of the ball stands out, `turn` for eyes at the side of a head, `open` for sleepy (.4) to wide (.8) lids, `lids` and `rim` for their colors and `socket` for the swelling around them. Large eyes low on the face look young and friendly, small ones high up look old or dangerous.
- `mouth` also takes `curve` for the line at rest, `inside`, `tongue`, `teeth` with `fangs=True` or `buck=True`, `lips` and `drop` for how far it opens. On a snout a mouth that is as long as the snout opens like a jaw. A beak or a metal jaw is an object of its own: `mouth={"jaw": lower_beak, "hinge": (y, z)}`.
- Moods and sounds are those of people: `happy`, `sad`, `crying`, `angry`, `afraid`, `surprised`, `pain`, `disgusted`, `say a` and so on. Chains named `ear` and `tail` join in, and `alive` flicks and sways them.
- `add_face(eyes=..., mouth=..., brows=...)` gives a face to a finished model from [`autorig.person`](#bring-in-a-finished-person) that has none, such as a mannequin or a robot.
- Look at the face from the front, from the side and with `blink=1` before animating.

## Fur

`fur.grow(cat, length=.012)` covers a character in fur that takes its colors from the skin, lies in the direction real fur does, stays short on the face, the feet and the ears, and follows every movement. It also works on a plain mesh such as a rug or a hat. `length` is in meters: 1/8 of the head for a cat, 1/5 for a bear, half the head for a yak. `lie` 0 stands up like a chick's down, 1 lies flat like a horse's. `mess` and `clumps` make it wild or wet, `color` dyes it and `dense` below 1 saves time in a crowd. Give the model its pattern with differently colored parts before `fuse`.

## Attach things

`rig.attach(ob, "head")` fixes any object, light or empty to a bone in the place it has beside the model as you built it: a hat, a lantern, a saddle. For things a hand picks up and puts down use [`carry`](#hands-that-act).

## Plan a custom creature

```python
plan = rigs.Plan()
plan.bone("body", None, (0, .2, .5), (0, -.2, .5))                       # One bone has no parent.
plan.bone("head", "body", (0, -.2, .5), (0, -.45, .6))
plan.leg("leg.L", "body", hip=(.1, 0, .45), knee=(.2, -.03, .3), ankle=(.15, 0, .05), toe=(.15, -.1, 0))
plan.leg("leg.R", "body", hip=(-.1, 0, .45), knee=(-.2, -.03, .3), ankle=(-.15, 0, .05), toe=(-.15, -.1, 0))
plan.arm("claw.L", "body", shoulder=(.1, -.2, .5), elbow=(.25, -.25, .4), wrist=(.2, -.45, .4), fingertips=(.18, -.55, .4))
plan.chain("trunk", "head", [(0, -.45, .6), (0, -.5, .5), (0, -.52, .38), (0, -.52, .25)])
```

Model a person or a creature with human arms (`plan.arm(..., human=True)`) with the arms held 30 to 50 degrees out, so the armpits get clean skin. The arms are lowered beside the body on their own, as far as its shape allows, and all angles count from that standing pose. A long foot of a two-legged character gets its toes and heel on its own, so it rolls as it walks. The knee or elbow must be slightly bent, because that sets which way it folds. Any number of legs works. Use a chain for a tail, ear, trunk, tentacle, wing or long neck. Its links are named `trunk1`, `trunk2` and so on. A name ending in `.L` gives `ear1.L`.

## Pose

`rig.pose(frame, at, yaw, turn, reach, foot, curve, grip, palm, fingers, solid, ground)` keys the whole character. Everything is optional, and `None` as the frame previews without keying.

- `at` is where the character stands. Its z lifts or lowers the body while the feet stay down, for a crouch or a breath. `yaw` is the heading. A positive yaw turns toward +X.
- `turn={"head": (nod, tilt, turn)}` adds degrees to any bone. A positive nod looks down, a positive turn looks to the character's left, and a positive tilt leans to its left.
- `reach={"front.L": point}` puts a limb at a world point. Legs take the ground point under the ankle, and arms take the wrist. Give a leg the same point on every frame to plant it. Feet without a point stand under the body and move with it.
- `foot={"hind.L": 20}` lifts a heel while the toes stay down. Heels also lift by themselves when a leg is too short to reach. On a person, a number below 0 lifts the toes instead. For an arm it turns the hand.
- `grip={"arm.R": 1}` makes a fist, 0 is a relaxed hand and −1 a flat one. It needs fingers.
- `palm={"arm.R": (0, -1, 0)}` turns a person's palm toward a direction in the world. A shorter vector such as `(0, -.5, 0)` turns it part of the way, so ease its length from 0 to 1. `fingers={"arm.R": direction}` bends the wrist until the fingers point that way.
- Arms and hands of a person stop at the body, the clothes and the head, so a hand on the chest, the face or a thigh rests on the surface. Aim `reach` a little inside for firm contact. `ground=0` also stops them at a floor or table of that height. `solid=False` turns all of this off.
- The shoulder of a raised arm comes up beside the neck by itself, on top of what `turn` gives it. `shrug=False` leaves the shoulders to `turn`.
- `curve={"tail": (nod, tilt, turn)}` bends a whole chain by that total.
- `rig.walk(start, end, u, gait="walk")` returns these settings for a straight walk, with `u` from 0 to 1. Use `gait="trot"` for a faster animal. Change the result before posing, for example to turn the head.
- `rig.on(ground, **pose)` puts any of these settings on hills, rocks or stairs: `rig.pose(f, **rig.on(hill, **rig.alive(t, **rig.walk(here, there, u))))`. Give `walk()` and `act()` flat points at height 0 as if there were no hill. Feet land on the ground and tilt with it, swinging feet clear the stones, knees bend on the way down, a person leans into the climb and the back of an animal lies along the slope. `ground` is an object from `land`, any other mesh, a list of them or a function of x and y. Only `hands()` goes around it. For stairs use a function with `tilt=False`. Walk around slopes steeper than about 25 degrees.
- `rig.walk_time(start, end)` returns the seconds a person's walk should take. Less looks rushed, so move the start closer or lengthen the shot instead. Pass the same `stride` to both if you set one.
- `rig.wave(u, at, yaw, arm="arm.R")` returns the settings for a person's friendly wave, from hand down to hand down. Give it about 3 s.
- `rig.sit(height, **pose)` rests a person's hips on a seat of that height, and `rig.lie(0, **pose)` lets the weight of someone who falls, lies or sits on the floor settle on it. See [recorded movement](moves.md#sit-lie-and-lean).
- `rig.alive(seconds, **pose)` adds breathing, small shifts of weight and glances to any settings. A character that holds still looks like a statue, so use it on every frame of a person's shot, also while they stand, walk or wave. Each character gets its own rhythm from its name. The feet stay where they are unless you give them a point with `reach`.
- `rig.hands(seconds, moves, **pose)` makes a person's hands do something. See [below](#hands-that-act). Use it instead of `reach` for everything a hand touches.
- `rig.misses` lists limbs that could not reach as (frame, limb, meters).
- `rig.finish()` ends the bake. Pose every frame, in order.

### Hands that act

Hands tell what a person feels and make them part of the set, so give them something to do in most shots with people. List what each hand touches and when it lands:

```python
moves = {"arm.R": [(1.5, "mouth"), (3.1, "heart"), (5.2, None)],                       # None lets go.
         "arm.L": [(4.2, (ben, "arm")), (7.2, None)]}                                  # Somebody else, posed first on this frame.
who.pose(f, **who.hands(t, moves, **who.alive(t, look=(0, -3, 1.5))))                  # Always around the other settings.
```

- A target is a point in the world, a part of the own body, `(person, part)` or a function that gives a point for a second. Parts are `mouth`, `chin`, `cheek`, `forehead`, `temple`, `ear`, `eyes`, `hair`, `neck`, `nape`, `chest`, `heart`, `belly`, `back`, `hip`, `thigh`, `knee`, `shoulder` and `arm`. Add `.L` or `.R` for one side.
- The way there takes as long as a person needs, .4 to 1 s. The body leans and turns along, the fingers open, lie flat on what they touch or close around it, and the hand settles. Leave .7 s or more between two targets.
- Options follow the target: `(2, (.3, -.5, .92), {"palm": (0, 0, -1)})`. `palm` is the way the palm faces, so down on a table and away from the person on a wall. `fingers` is where they point. `hard=1` slams or slaps with a windup. `tips=True` touches with the fingertips. `takes` sets the seconds on the way.
- To hold something, give its middle as the target with `grip` from .3 for a mug to 1 for a stick, and its thickness as `size` in meters. After posing all frames, `who.carry(cup, "arm.R", first, last)` keeps it in the hand between two frames. Aim at the same point again to put it back, and end `carry` on that frame.
- Look at the target about .4 s before the hand lands. People see first and then reach.
- `rig.spot("cheek.L", frame)` returns the point on the skin and the way it faces, for props such as a tear, a bandage or a phone.

Offset the tail, ears and head a few frames behind the body so they follow through.

## Test the joints

Use the `check_rig` tool on a finished shot's scene, or run:

```sh
python3 scripts/rig_check.py scenes/s010.blend --out poses.png
```

It bends every joint to a hard pose and measures the skin. `passed` is false when skin stretches, pinches or follows the wrong bone, when parts come apart or when points follow no bone. Each entry in `problems` says what to change. It also returns pictures of the hardest poses. Always look at them, because a joint can pass and still look wrong for the character. Fix the model or plan, not the animation.
