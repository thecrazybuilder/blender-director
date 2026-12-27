# Rig any character

Use `rigs` to give your own model a skeleton that bends smoothly: a person, an animal, a creature with a tail, a robot or a walking plant. The [built-in actor](actors.md) already has one. A [cartoon animal or monster](#a-cartoon-animal-or-monster-in-one-line) takes one line. Any creature can get a [face](#give-it-a-face) and [fur](#fur). Balls, vehicles and most props need no skeleton. Animate those directly.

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

## A cartoon animal or monster in one line

`cartoon.character` builds a whole character that can act at once: body, hands, feet, head, ears, tail, eyes, mouth, bones and fur.

```python
import bpy, cartoon, looks, rigs

def build(scene, shot, film):
    bpy.ops.mesh.primitive_plane_add(size=20)
    hare = cartoon.character(scene, "Hare", "rabbit", height=1.2, coat=(.45, .40, .33), build=1.2, features={"ears": "flop", "brow": .7})
    here, there = (0, 1.2, 0), (0, 0, 0)
    arrive = hare.walk_time(here, there)
    for f in range(1, scene.frame_end+1):
        t = (f-1)/scene.render.fps
        mood = {"happy": rigs.ease((t-arrive)/.4)}
        hare.pose(f, **hare.alive(t, look=(.6, -4, 1.1), face=mood, **hare.walk(here, there, min(1, t/arrive))))
    hare.finish()
    looks.camera(scene, target=(0, 0, .65), azimuth=25, elevation=6, height=1.9)
    looks.apply(scene, shot["style"], target=(0, 0, .6))
```

- Kinds: `cat`, `fox`, `dog`, `horse` on four legs, `rabbit`, `squirrel`, `mouse`, `bear`, `monster` on two. `legs=2` or `4` changes that. Two legs come with arms and hands. For people use [`people`](people.md).
- Make it your own design. `build` goes from .7 for thin to 1.5 for stout, `belly` from 0 to 1.5, `head` is the share of the height that the skull takes, and `arms`, `leg`, `foot`, `broad`, `limbs`, `tail=None` and the other values of `cartoon.BODIES` change the proportions. `coat`, `pale`, `inner` and `iris` are colors.
- `brows` is a color for eyebrows, best darker than the coat. Without them the skin above the eyes still rises, sinks and slants with every feeling.
- `features` shapes the head with any value of `anatomy.HEADS`: `muzzle`, `snout`, `root`, `cheeks`, `brow`, `jaw`, `chin`, `wide`, `eyes`, `apart`, `nose` and `ears`. A heavy `brow` and a deep `jaw` look tough, large low `eyes` with a small `muzzle` look young.
- `fur` is `"short"`, `"fluffy"`, a length in meters, or `None` for a soft surface without hairs. Use `None` for small figures in the background, which draw several times faster.
- It stands at the origin facing −Y. Move it with `at` and `yaw`, or with `walk`. Building takes 10 to 30 seconds.
- Add clothes, a hat or glasses with [`attach`](#attach-things). For a creature that fits none of the kinds build it from the same parts below.

## Model, plan, bind, pose

```python
import anatomy, bpy, cartoon, faces, fur, looks, rigs

def make_cat(scene):
    coat, pale, pink = cartoon.coat("Coat", (.16, .13, .12)), cartoon.coat("Pale", (.75, .72, .70)), cartoon.coat("Ear", (.45, .20, .18))
    plan = rigs.animal(length=.45, height=.30, width=.10, tail=.32, head=.12)
    parts = []
    for side in (".L", ".R"):
        for leg in ("front", "hind"):
            parts += anatomy.limb(plan, leg+side, coat)+anatomy.foot(plan, leg+side, pale, toes=4)
    parts += anatomy.trunk(plan, coat, belly=.3)+anatomy.chain(plan, "tail", coat, (.017, .016))
    head = anatomy.head(plan, coat, "cat", pale=pale, inner=pink, size=.13, cheeks=1.)       # With ears and their bones.
    body = rigs.fuse(scene, "Cat", parts+head, detail=.005)                                  # One smooth body. Colors carry over.
    cat = faces.Creature("Cat", scene, plan, [body, *head.hard], hard=dict.fromkeys(head.hard, "head"),
                         eyes={**head.eyes, "iris": (.30, .42, .06), "pupil": "slit", "iris_size": .7}, mouth=head.mouth)
    fur.grow(cat, length=.008, plush=True)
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

## Bodies, heads, hands and feet

Do not stack a character from balls and cones. `anatomy` gives a plan flesh with real proportions, from a slim adult or a lean cat to a round monster:

```python
import anatomy
plan, parts = rigs.person(1.7), []                                     # Or your own plan with these names for pelvis, spine, chest and neck.
for side in (".L", ".R"):
    parts += anatomy.limb(plan, "arm"+side, skin)+anatomy.hand(plan, "arm"+side, skin, fingers=3)
    parts += anatomy.limb(plan, "leg"+side, skin)+anatomy.foot(plan, "leg"+side, skin, toes=3)
parts += anatomy.trunk(plan, skin, belly=0)                            # After the limbs, so the hips fit them. Up to the neck.
head = anatomy.head(plan, skin, "bear", pale=light, muzzle=.3)         # Its shape makes the character.
parts += head
body = rigs.fuse(scene, "Hero", parts, detail=.012)
claws = anatomy.claws(plan, horn)                                      # Optional. Pass it to the rig beside the body.
```

- `limb` takes `radius` at the shoulder or hip in meters for thick or thin limbs, and `taper=0` for noodle arms. Hands and feet fit its end on their own.
- `trunk` takes `wide`, `deep`, `belly` from 0 to 1.5 and the radius of the `neck`. It fits the distance between the shoulders and between the hips, so change those in the plan first. Add more shapes on top for a hump, a chest or a skirt.
- `hand` has a thumb and 2, 3 or 4 `fingers` with bones for `grip`, `wave` and [`hands`](#hands-that-act). Three look right on most cartoon characters. It runs from the wrist to the fingertips of the plan, so make that about as long as the face is high, or longer for a cartoon.
- `foot` has up to 5 `toes`, or 0 for a sock or a shoe. `thick` goes from .8 for slim fingers and toes to 1.4 for a chubby monster, `wide` broadens the palm or the foot.
- `head` shapes the skull, brow, cheeks, jaw, muzzle, chin, nose and ears as one smooth form. Start from the nearest kind in `anatomy.HEADS` and change its values, or pass your own closed shape instead. `head.eyes` and `head.mouth` hold the right places for the face, and `head.hard` the nose, which stays hard. `ears` makes a pair for any other head.
- `paint(parts, mat, lambda p, n: p.z < .1)` colors a region before `fuse`: a pale belly, socks, a mask, the tip of a tail. `p` is a point on the skin and `n` its direction outward.
- `chain` fills a tail, ear or trunk that you added with `plan.chain`. Give it the radii from the root to the tip.
- `fuse` gives hands and toes a finer skin than the rest, so `detail` can stay coarse.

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

- Model the head first, with [`anatomy.head`](#bodies-heads-hands-and-feet) or as your own closed skin from `rigs.fuse` that faces −Y, with a muzzle, cheeks and a nose. Leave the places of the eyes and the mouth smooth. Eyes settle into the skin by themselves and are mirrored. An eye at x = 0 stays alone.
- `eyes` also takes `white`, `pupil` ("round", "slit", "wide"), `iris_size`, `tall` for upright cartoon eyes, `out` for how much of the ball stands out, `turn` for eyes at the side of a head, `open` for sleepy (.4) to wide (.8) lids, `lids` and `rim` for their colors and `socket` for the swelling around them. Large eyes low on the face look young and friendly, small ones high up look old or dangerous.
- `mouth` also takes `curve` for the line at rest, `inside`, `tongue`, `teeth` with `fangs=True` or `buck=True`, `lips` and `drop` for how far it opens. On a snout a mouth that is as long as the snout opens like a jaw. A beak or a metal jaw is an object of its own: `mouth={"jaw": lower_beak, "hinge": (y, z)}`.
- Moods and sounds are those of people: `happy`, `sad`, `crying`, `angry`, `afraid`, `surprised`, `pain`, `disgusted`, `laughing`, `sly`, `worried`, `screaming`, `tired`, `say a` and so on. Everyday words such as `smile`, `scared` or `grin` work too. Chains named `ear` and `tail` join in, and `alive` flicks and sways them.
- `feel` moves the whole body with the face: it shrinks and lifts the hands in fear, sags when sad, opens up with joy. Add `"body": .5` to a cue for less or `1.5` for more. Hold a strong pose for half a second or more before the next one, so that it can be read.
- `add_face(eyes=..., mouth=..., brows=...)` gives a face to a finished model from [`autorig.person`](#bring-in-a-finished-person) that has none, such as a mannequin or a robot.
- Look at the face from the front, from the side and with `blink=1` before animating.

## Fur

`fur.grow(cat, length=.012)` covers a character in fur that takes its colors from the skin, lies in the direction real fur does, stays short on the face, the feet and the ears, and follows every movement. It also works on a plain mesh such as a rug or a hat. `length` is in meters: 1/8 of the head for a cat, 1/5 for a bear, half the head for a yak. `lie` 0 stands up like a chick's down, 1 lies flat like a horse's. `plush=True` gives the short, even, velvety coat of most cartoon animals, for lengths up to about 1/60 of the height, and `plush="long"` a shaggy coat that is just as soft. Without it long fur shines like real hair, which looks wet on a toy or a monster. `crown=1.7` grows a mop on the head. `mess` and `clumps` make it wild or wet, `color` dyes it and `dense` below 1 saves time in a crowd. Give the model its pattern with differently colored parts before `fuse`.

## Attach things

`rig.attach(ob, "head")` fixes any object, light or empty to a bone in the place it has beside the model as you built it: a hat, a lantern, a saddle. For things in a hand use [`hold` or `carry`](#hands-that-act).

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

- `at` is where the character stands. A small z lifts or lowers the body while the feet stay down, for a crouch or a breath. A z beyond half a leg is the height of a rock or a table to stand on. `yaw` is the heading. A positive yaw turns toward +X.
- `turn={"head": (nod, tilt, turn)}` adds degrees to any bone. A positive nod looks down, a positive turn looks to the character's left, and a positive tilt leans to its left.
- `reach={"front.L": point}` puts a limb at a world point. Legs take the ground point under the ankle, and arms take the wrist. Give a leg the same point on every frame to plant it. Feet without a point stand under the body and move with it.
- `foot={"hind.L": 20}` lifts a heel while the toes stay down. Heels also lift by themselves when a leg is too short to reach. On a person, a number below 0 lifts the toes instead. For an arm it turns the hand.
- `grip={"arm.R": 1}` makes a fist, 0 is a relaxed hand and −1 a flat one. It needs fingers.
- `palm={"arm.R": (0, -1, 0)}` turns a person's palm toward a direction in the world. A shorter vector such as `(0, -.5, 0)` turns it part of the way, so ease its length from 0 to 1. `fingers={"arm.R": direction}` bends the wrist until the fingers point that way.
- Arms and hands of a person stop at the body, the clothes and the head, so a hand on the chest, the face or a thigh rests on the surface. Aim `reach` a little inside for firm contact. `ground=0` also stops them at a floor or table of that height. `solid=False` turns all of this off.
- The shoulder of a raised arm comes up beside the neck by itself, on top of what `turn` gives it. `shrug=False` leaves the shoulders to `turn`.
- `curve={"tail": (nod, tilt, turn)}` bends a whole chain by that total. `turn={"tail1": ...}` swings the chain from its root.
- `rig.walk(start, end, u, gait="walk")` returns these settings for a straight walk, with `u` from 0 to 1. Use `gait="trot"` for a faster animal. Change the result before posing, for example to turn the head.
- `rig.on(ground, **pose)` puts any of these settings on hills, rocks or stairs: `rig.pose(f, **rig.on(hill, **rig.alive(t, **rig.walk(here, there, u))))`. Give `walk()` and `act()` flat points at height 0 as if there were no hill. Feet land on the ground and tilt with it, swinging feet clear the stones, knees bend on the way down, a person leans into the climb and the back of an animal lies along the slope. `ground` is an object from `land`, any other mesh, a list of them or a function of x and y. Only `hands()` goes around it. For stairs use a function with `tilt=False`. Walk around slopes steeper than about 25 degrees.
- `rig.walk_time(start, end)` returns the seconds a walk on two legs should take. Steps fit the legs and the feet, and made-up characters bounce and swing their arms more than people. Less looks rushed, so move the start closer or lengthen the shot instead. Pass the same `stride` to both if you set one.
- `rig.wave(u, at, yaw, arm="arm.R")` returns the settings for a person's friendly wave, from hand down to hand down. Give it about 3 s. `big=2` lets the whole body take part, `big=1` stays calm. Made-up characters wave big by themselves.
- `rig.go(t, [(0, a), (1.5, b), (2.2, b), (4.5, c)])` walks past several places, each with its second. The same place twice is a pause. Much time for a short way gives small, careful steps and little time gives long, quick ones. Use it for someone who hesitates, sneaks or hurries, because an even walk tells nothing about how they feel.
- `rig.sit(height, **pose)` rests a person's hips on a seat of that height, and `rig.lie(0, **pose)` lets the weight of someone who falls, lies or sits on the floor settle on it. See [recorded movement](moves.md#sit-lie-and-lean).
- `rig.alive(seconds, **pose)` adds breathing, small shifts of weight and glances to any settings. A character that holds still looks like a statue, so use it on every frame of a person's shot, also while they stand, walk or wave. Each character gets its own rhythm from its name. The feet stay where they are unless you give them a point with `reach`.
- `rig.hands(seconds, moves, **pose)` makes a person's hands do something. See [below](#hands-that-act). Use it instead of `reach` for everything a hand touches.
- `rig.misses` lists limbs that could not reach as (frame, limb, meters).
- `rig.finish()` ends the bake. Pose every frame, in order. It also adds follow-through: tails, ears, free arms, the back and the head lag behind a move, swing a little past its end and come to rest, more in a run than in a stroll. Feet stay planted, hands stay on what they touch and recorded people keep their recording. Do not animate that lag by hand. `finish(follow=.5)` makes it weaker, `follow=0` turns it off for machines and puppets. `finish(hold=2)` keeps every pose for two frames, the crisp look of many cartoon films, and 3 looks like puppets moved by hand. Use the same for all characters of a film. The camera stays smooth.

### Hang, cling and climb

`rig.cling(bar, place)` holds on to a branch, rope, pole, trunk or ledge with hands and feet, for people, upright animals and animals on four legs:

```python
branch = [(-1.2, 0, 2.0), (0, 0, 2.05), (1.2, 0, 2.2)]                   # Points along its middle.
who.pose(f, **who.feel(t, cues, **who.cling(branch, 1.1, thick=.03, swing=8*math.sin(3*t))))              # Hangs below it.
who.pose(f, **who.cling(trunk, .8+.3*t, way=(0, 1, 0), thick=.16))       # Climbs on the far side of a trunk.
who.pose(f, **who.cling(branch, 1.1, way="hang", thick=.03, kick=25*math.sin(6*t)))                       # Dangles by the hands.
who.pose(f, **who.cling([(-2, 0, 3), (2, 0, 3)], 2, way="ledge", yaw=180, thick=0))                       # Clings to the edge of a cliff.
```

- `place` is the distance in meters from the first point to the middle of the body. Change it over time and the hands and feet let go and grab again by turns. Hold it still and everything holds.
- `way` is `"under"`, `"on"`, `"hang"`, `"ledge"`, or the direction from the middle of a pole or trunk to the body. `hug` pulls the body close, `head=-1` turns it around, `swing` lets it swing around the bar.
- `free=("arm.R",)` lets go with one hand, which hangs down or does what `hands()` says: `who.hands(t, {"arm.R": [(1.2, nut)]}, **who.cling(..., free=("arm.R",)))`.
- Bend the branch where the weight hangs, and let it bounce when somebody lands on it or lets go.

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
- `who.hold(stick, "arm.R")` puts any object into a hand for the whole shot and closes each finger around it, thick or thin. Call it before posing. `at` is the point of the object to hold, as it stands now, `along` the direction of its handle, `turn` rolls it around the handle and `flip=True` turns it upside down. Aim it with `palm` and `fingers` in `pose`. With a first and last frame it stays where the hand took and left it.
- To pick up something that lies there, give its middle as the target with `grip` from .3 for a mug to 1 for a stick, and its thickness as `size` in meters. After posing all frames, `who.carry(cup, "arm.R", first, last)` keeps it in the hand between two frames. Aim at the same point again to put it back, and end `carry` on that frame.
- Look at the target about .4 s before the hand lands. People see first and then reach.
- `rig.spot("cheek.L", frame)` returns the point on the skin and the way it faces, for props such as a tear, a bandage or a phone.

Offset the tail, ears and head a few frames behind the body so they follow through.

## Test the joints

Use the `check_rig` tool on a finished shot's scene, or run:

```sh
python3 scripts/rig_check.py scenes/s010.blend --out poses.png
```

It bends every joint to a hard pose and measures the skin. `passed` is false when skin stretches, pinches or follows the wrong bone, when parts come apart or when points follow no bone. Each entry in `problems` says what to change. It also returns pictures of the hardest poses. Always look at them, because a joint can pass and still look wrong for the character. Fix the model or plan, not the animation.
