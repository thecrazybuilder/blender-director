# Realistic people

`people` makes believable people with real faces, hair and clothes, and rigs them. Describe who you need, look at the picture it draws, then pose them in the stage. Use it for realistic films, and with `--cartoon 1` for people from an animated film. For an animated film look at the [finished characters by professional artists](studio-cast.md) first. For a clay look the [built-in actor](actors.md) often fits better, and for a character the user already has use [autorig](rigging.md#bring-in-a-finished-person).

## Make a person

Search for hair and clothes, then make the person once per film. The first person downloads about 30 MB, later ones less. With MCP use `find_people_parts` and `make_person`. `D` is this skill's scripts folder.

```sh
python3 "$D/people.py" search "short wavy" --kind hair
python3 "$D/people.py" search --kind shoes
python3 "$D/people.py" make work/film mira --gender woman --age 24 --build .4 --muscle .6 \
  --hair strand_choppy_bob --hair-color 4a2620 --eyes green --wear tank_top=8a8578 slim_trousers=4b3a2c leather_boots
```

It saves `assets/people/mira.jpg` with the whole body, a portrait and the main expressions. **Look at it before you animate.** Change the settings and make the person again until they fit the story.

- `--age` 1 to 90, `--height` in meters, `--build` 0 thin to 1 heavy, `--muscle` 0 to 1. `--looks` takes `european`, `african`, `asian` or a mix such as `asian=.5 european=.5`.
- `--cartoon 1` turns the same person into one from an animated film: a large round head, big eyes with a light in them, a small nose, thin limbs, clear hands and painted skin. Clothes, hair, expressions and movement work the same way, and the body acts a little more. `.5` is halfway. Bold hair colors, one plain color for each piece of clothing and a haircut with a clear outline suit it best. Make everybody in a film with the same value.
- Clothes and hair take a color as `name=rrggbb`. A dyed item keeps its folds. A loud print fades. Everybody wears at least a top and something below, so forgotten clothes are added and reported.
- Choose hair and beards that begin with `strand_`. `none` is a bald head. They are 10,000 to 30,000 real strands that catch light, end unevenly, swing late and settle. The other hair in the catalog is made of flat pieces and only holds up from a distance. Change a cut with `--cut`, for example `--cut length=jaw fringe=eyes fringe_way=side mess=.6`:
  - `length` and `fringe` end at `brow`, `eyes`, `cheek`, `ear`, `jaw`, `chin`, `neck`, `shoulders`, `chest`, `back`, `waist`, or take meters such as `.06`. `fringe_way` is `straight` or `side`.
  - `mess` makes tips uneven and lets single hairs stray. `locks` gathers strands. `volume` lifts, `layers` shortens the top, `curl` goes from waves (.3) to tight curls (1), `sides` shortens the sides of a short cut.
  - `comb` is `part`, `back`, `forward` or `up`. `part` moves the parting out of the middle, `side=-1` puts it on the other side, `tie` makes a `low`, `middle` or `high` tail.
- `--shape nose-hump=.6 chin-width=-.4` changes details from -1 to 1. List the names with `search nose --kind shape`. Three or four small changes make a face look like somebody. Avoid large ones.
- For a person in a picture or a clip, note the age, build, hairstyle, clothes and colors, then pick the closest parts. Do not copy the face of a real person without their permission.

## Pose and animate

For whole-body action such as running, sitting down, fighting or falling, [play a recording of a real person](moves.md) and add the gaze, face and hands described here.

`people.person` returns a rig with every method in [the rigging guide](rigging.md): `pose`, `walk`, `wave`, `alive`, `grip`, and [`hands`](rigging.md#hands-that-act) for everything people touch: their face, a table, a cup or each other. It adds a gaze, a face, blinks and speech. The name must appear in the stage code or the shot. Files are packed by themselves, so `assets` needs no entry.

```python
import bpy, looks, people

def build(scene, shot, film):
    bpy.ops.mesh.primitive_plane_add(size=30)
    mira = people.person(scene, 'mira')
    talk = mira.voice('sound/line.wav', start=1.0)          # Optional. A clean recording moves the lips.
    here, there = (0, 2.4, 0), (0, 0, 0)
    arrive = mira.walk_time(here, there)
    for f in range(1, scene.frame_end+1):
        t = (f-1)/scene.render.fps
        pose = mira.walk(here, there, t/arrive)
        worry = min(1, max(0, t-arrive)/.6)
        face = {'afraid': .7*worry, **talk(t)}
        mira.pose(f, **mira.alive(t, look=(1.5, -4, 1.5), face=face, **pose))
    mira.finish()
    looks.camera(scene, target=mira.where('eyes', scene.frame_end), at=(.45, .58), lens=60, height=.7)
    looks.apply(scene, shot['style'], target=(0, 0, 1.4))
```

- On hills, rocks or stairs put `mira.on(ground, ...)` around the walk. See [the rig's settings](rigging.md#pose).
- `look=(x, y, z)` turns both eyes to a point. The head follows as far as `attention` says, from 0 to 1. Move the point before the body turns, because people look first. Always give a gaze, or the person stares into nothing.
- `face={'sad': .8}` mixes `happy`, `sad`, `crying`, `angry`, `afraid`, `surprised`, `pain`, `disgusted`, the mouth shapes `say a`, `say e`, `say i`, `say o`, `say u`, `say m`, `say f`, and single shapes such as `mouth-open` or `eyebrows-inner-up`. Change over 5 to 10 frames, let the eyes lead the mouth, and stay below .8 except for a scream.
- `feel` replaces `alive` when the face changes during a shot. Give it the turning points and it does what a face does between them:

  ```python
  cues = [(0, {'afraid': .25}, (-1, -4, 1.4)), (1.2, {'afraid': .7}, (2, -3, 2.2)), (2.6, {'sad': .8}, (0, -2, .2))]
  mira.pose(f, **mira.feel(t, cues, **pose))
  ```

  The eyes jump first, then lids, brows and mouth follow, the head turns last, and the breath and parted lips show how strong it is. The body goes along: shoulders, back, arms and knees shrink, sag or open up. `'body': 0` in a cue leaves it still. Two or three cues are enough for one shot. Keep most amounts between .2 and .7, because a strong feeling held back is easier to believe than a grimace.
- `blink` closes the lids. `alive` already blinks, breathes and moves the eyes a little. Call it on every frame.
- `mira.wears['tank_top']`, `mira.hair` and `mira.body` are ordinary Blender objects, for example to add dust to a material.
- `mira.where('eyes', f)` is the point between the eyes on a frame you have posed. Aim cameras, lights and the gaze of others at it. `mira.where('arm.R', f)` is the right hand, `'leg.L'` the left foot, and any bone name its joint. Works on every rig.
- `mira.scale`, `mira.details` and `mira.joints` give sizes and positions for sets and props.

Strands swing by themselves once every frame is posed and `finish` was called. For wind set `mira.wind = lambda t: (3+2*math.sin(2*t), 0, 0)` before `finish`, in meters per second squared. It moves the clothes too. For close-ups, check the hands, the eyes and where clothes meet the skin in a still. Skin looks best with soft light from one side, a weaker fill and a rim light, as in the `realistic` and `cinematic` looks.

## Cloth

Shirts, trousers, skirts and dresses fold, swing and trail behind by themselves. The saved scene shows them plain. Quick tests, drafts and final renders work the cloth out right before they draw, about a third of a second for a frame and person, and the same frames always get the same folds. Judge clothes in those pictures, not in the open scene. Use `people.person(scene, 'mira', cloth=False)` for a crowd or somebody far away.

```python
import fabric

cape = ...                                                                 # A mesh behind the person, who stands straight at the center.
fabric.hang(cape, 'top', on=(mira, 'chest'), kind='wool', wind=lambda t: (0, 3, 0))
fabric.hang(flag, 'left', kind='silk', wind=lambda t: (5+3*math.sin(2*t), 1, 0))
fabric.hang(curtain, 'top', loose=.25)                                     # More cloth than its width, so it falls in folds.
fabric.hang(blanket, None, touches=[bed, pillow])                          # Falls and stays on them.
```

- The mesh needs a point every 2 to 5 cm. `kind` is silk, cotton, wool, canvas or leather. Something thin and light such as a scarf is silk.
- `held` is the edge that does not fall: top, left, right, corners, nothing, a vertex group, or a rule such as `lambda p: p.z > 1.4`. Move or animate the object to move the held edge.
- Hang a cape before the first `pose`. It keeps off the body by itself.
- Cloth needs movement before the shot to settle. It gets 14 frames of it. A person walks on at the speed of the first two frames, so begin a shot in the middle of a movement and not with a jump from another place.

All parts are CC0 from the [MakeHuman community](https://static.makehumancommunity.org), free for any use. The file `NAME.json` keeps the choices, so the person can be made again.
