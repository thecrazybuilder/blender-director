# Natural places

`land` builds rock, cliffs, caves, ground, mountains, trees and the air between them from a few lines of stage code, and [`plants`](#plants) covers them with grass, flowers and forest. Use it for any outdoor or underground set. For rooms, streets and objects use [scanned models](looks.md#realistic-sets), and combine both freely.

```python
import looks, land, people

def build(scene, shot, film):
    stone = land.stone(scan='rock_face_03')                        # A surface saved with add_asset. Leave scan out for plain colors.
    ledge = land.cliff(scene, [(-14, 2), (-6, .4), (0, 0), (4, .8), (9, 5)], drop=9, depth=10, material=stone)
    land.rocks(scene, 90, (-12, .8, 5, 8), (.05, .4), ledge, avoid=[(0, 0, 1)])
    for k, away in enumerate((160, 300, 480)):
        land.mountains(scene, (0, away, -60), 700, 60+50*k, seed=k+2)
    top = land.height(ledge, 0, .3)
    mira = people.person(scene, 'mira')
    for f in range(scene.frame_start, scene.frame_end+1):
        t = (f-1)/scene.render.fps
        mira.pose(f, **mira.alive(t, **mira.sit(top, hang=1, at=(0, .3, top), look=(1, -4, top-1), face={'sad': .5})))
    mira.finish()
    cam = looks.camera(scene, target=(0, 0, top+.3), azimuth=35, height=3)
    looks.apply(scene, shot['style'], lights=False)
    land.air(scene, 'golden', far=900, sun=150, low=(-60, 60), valley=(-5, -40))
    looks.subject_light(scene, mira, key=.4)
```

## Build

| Call | Makes |
|---|---|
| `rock(scene, at, size, seed, worn)` | One stone standing at a point. `worn` 0 is freshly broken, 1 is a river stone. Use `level=6` for a stone close to the camera. |
| `rocks(scene, count, area, size, ground, avoid)` | Many stones, most of them small. They lie on the ground object you pass and leave the `avoid` circles free. |
| `cliff(scene, edge, drop, depth, overhang, block, layers)` | A rock face below a line, with ground on top. A ledge, a canyon side or a quarry. The face looks toward −Y when the line runs from left to right. |
| `cave(scene, path, radius, floor)` | Walls around a path, seen from inside. Leave a gap in the roof with `start=200, end=160` to let light in. |
| `ground(scene, size, hills, stones, flat, shape)` | Uneven land. `flat` keeps places level where people stand. `shape(x, y)` adds a slope or a river bed. |
| `mountains(scene, center, width, height, depth, sharp)` | A range far away. Put two or three behind each other. |
| `tree(scene, at, height, thick, roots, spread, leaves, ground)` | A trunk with bark, crawling roots and branches. About 4000 `leaves` fill a crown, 0 is a dead tree. |
| `root(scene, points, thick, branches, ground)` | A root, vine or branch through some points. With `ground` it crawls over the surface and sinks in. Without it hangs. |
| `dripstone(scene, at, size, thick, hang, others)` | Stone that grew in a cave, standing or with `hang=True` from the roof, with smaller ones around it. |
| `crystals(scene, at, size, count, color, glow, way)` | A cluster of crystals that can glow and light what is near. |
| `drift(scene, count, low, high, size, speed, glow, shape)` | Dust, snow, ash, embers or leaves in the air of a box. |
| `fall(scene, pieces, first, ground, push)` | Stones drop, tumble, bounce and lie still. Returns the frame on which each one hits. |

- `height(ground, x, y)` gives the height of any surface. Use it for props and trees on uneven land. Characters stand and walk on it with [`rig.on(ground, **pose)`](rigging.md#pose). In a cave pass a height below the roof as the fourth value.
- Nature mixes sizes. Place one or two large things, a few of half their size and many small ones, in uneven groups with free space between them. A row of equal shapes looks made. Hide the lower edge of everything that stands with stones, roots or moss.
- Change `seed` until the shape suits the picture. The rest of the film can rely on it, because a seed always gives the same shape.
- `block` is the usual size of the broken pieces in meters. Compare it with a person. `detail` is the distance between points. Set it to about .02 for what fills the picture and leave it alone elsewhere.
- Keep the set in a helper that every shot imports, so all of them use the same place.

## Plants

```python
import plants

hill = land.ground(scene, (70, 90), (0, 30, 0), hills=1.2, wide=16, material=land.stone('Earth', (.07, .08, .035)))     # Greenish earth hides gaps.
cam = looks.camera(scene, target=(0, 2, 1), lens=35, height=3)                            # Camera before the grass.
plants.grass(scene, hill, flowers=5, avoid=[(-1.4, -6, -.6, 30), (0, 0, .5)])             # A path and a place to stand stay free.
plants.bush(scene, (2.6, 3.5, land.height(hill, 2.6, 3.5)), 1.1)
land.tree(scene, (-3.6, 7, land.height(hill, -3.6, 7)), height=7, leaves=4000, ground=hill)
plants.forest(scene, 70, (-34, 24, 34, 60), hill, kind='mixed')
```

- `grass(scene, ground, area, tall, dense, color, flowers, petals, wind, avoid)` covers a ground. `tall=.05` is a lawn or moss, `.22` a meadow, `.7` high grass that hides things. It is thickest near the camera, so make the camera first or pass `near=(x, y)`. Keep it low or free where feet and small characters must be seen.
- `forest(scene, count, area, ground, height, kind)` stands in the middle and the far distance. `kind` is `round`, `fir` or `mixed`, and `('ring', x, y, 25, 60)` as the area puts it all around. Close to the camera use `land.tree`, which has bark and roots.
- `branch(scene, points, thick, leaf, shape)` is a branch for a close look, with single leaves that hang from twigs. It bends under weight and somebody can [cling to it](rigging.md#hang-cling-and-climb):

  ```python
  bough = plants.branch(scene, [(-1.3, 0, 1.75), (-.4, 0, 1.86), (1.1, 0, 1.66)], .034, leaf=.08, clear=[(1., 1.9)])     # No twigs where Nut hangs.
  weight = .35+.12*math.sin(6*t)                                                         # 0 is free, 1 pulls the tip down by a quarter.
  bough.bend(f, weight)
  nut.pose(f, **nut.feel(t, cues, **nut.cling(bough.bar(weight), 1.45, thick=bough.thick(1.45))))
  ```

- `ferns(scene, spots, size)` stand on a forest floor. `framing(scene, cam, ('bottom left', 'top right'), distance=.9)` lets leaves reach into the picture close to the camera. With a low f-stop they blur, which gives depth to any outdoor shot. Use them on one or two sides and keep faces free.
- `crown(scene, spots, ways)` puts leaves on anything: ivy on a wall, a hedge along a line, a garland.
- `wind=(x, y)` blows through all of them in waves. .3 is a breeze and 1 a storm. Give the plants, the [clothes](people.md#cloth) and the haze the same direction. Use `wind=None` for a still place.
- A meadow with a forest adds about as much render time as the rest of the picture. In a close shot against a blurred background, use fewer trees or none.

## Surface

`land.stone(name, color, top, scan, tint)` makes the material. Cracks stay dark and every block differs a little by itself. `scan` lays a [Poly Haven surface](looks.md#realistic-sets) over it without seams, which looks most real up close. `top=(r, g, b)` puts snow, moss, sand or dust on what faces up.

## Air and light

- `air(scene, time, near, far, sun)` makes the sky, the sun and the haze from one light. Call it last, after all materials exist. The time is `day`, `golden`, `sunset`, `dawn`, `overcast`, `storm`, `dusk` or `night`. Each sets tested colors, clouds and the height of the sun, and anything you pass besides replaces a part. For a place that is not on Earth give your own `horizon` and `zenith` colors.
- `sun` is where it stands in degrees, counted from behind a camera that looks along +Y. 180 is straight in front. 130 to 160 is what films use most: it puts a glowing edge around people and depth into the haze. 0 to 40 lights everything flat.
- Set `far` to about three times the distance of the last thing that should still be clear. In fog begin at `near=2` with `far=50`, so that people at the back fade too.
- `low=(level, height)` lets haze lie low, thick at the level and thin above. Mountains lose their feet and keep their peaks, and a forest gets morning mist. For mountains use a height of about half their size, for mist between trees 2 to 4 meters.
- `valley=(top, bottom)` closes a chasm with mist and hides where the set ends. `clouds` goes from 0 to 1, and `seed` changes them.
- [`looks.subject_light`](looks.md#light-the-subject) without colors follows this sun: the edge light comes from its side in its color and the front takes the color of the sky. Call it after `air`.
- For a dark place, use a nearly black horizon with a hint of blue, `light=.5` and a few lamps where light would come from. Then lift the subject with [`looks.subject_light`](looks.md#light-the-subject).
- `looks.apply(scene, style, lights=False)` keeps the style and leaves out its studio lights. Call it before `air`.

## A hit people can feel

```python
import effects

hits = land.fall(scene, stones, first=20, ground=floor, dust=.8)      # Dust and chips where each stone lands.
effects.hit(scene, (1, 2, 0), 48, strength=1.5, ground=floor)         # The same for anything else that strikes: a fist, a door, a jump.
steps = effects.steps(scene, mira, floor)                             # Dust under the feet, more in a run. Returns (frame, foot, speed).
looks.handheld(cam, scene.frame_start, scene.frame_end, amount=1, hits=[(f, .8) for f in hits if f])
```

- `dust(scene, at, first, size, seconds, color, dense, way)` is a cloud by itself, such as a skid or a wall that comes down. Match `color` to the ground. Call effects before `land.air`, which gives everything the same haze.
- `burst(scene, at, first, count, size, speed, way, material)` throws chips and splinters. Pass the material of the thing that breaks.

Real weight needs all of it on one frame: the stop, the dust, the chips, the shake and the sound. Put a low thud on the same frames with `sound.cue`. Let people see the danger before it lands: eyes first, then head, then arms.
