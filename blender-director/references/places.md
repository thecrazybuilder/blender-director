# Natural places

`land` builds rock, cliffs, caves, ground, mountains, trees and the air between them from a few lines of stage code. Use it for any outdoor or underground set. For rooms, streets and objects use [scanned models](looks.md#realistic-sets), and combine both freely.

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
    land.air(scene, (.85, .62, .42), (.55, .33, .22), near=12, far=1400, sun=(150, 16), sun_color=(1, .7, .45), valley=(-5, -40))
    looks.subject_light(scene, mira.rig, (0, 0, top+.4), key=.4)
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
| `drift(scene, count, low, high, size, speed, glow, shape)` | Dust, snow, ash, embers or leaves in the air of a box. |
| `fall(scene, pieces, first, ground, push)` | Stones drop, tumble, bounce and lie still. Returns the frame on which each one hits. |

- `height(ground, x, y)` gives the height of any surface. Use it for everything that stands on uneven land: feet, props, trees. In a cave pass a height below the roof as the fourth value.
- Change `seed` until the shape suits the picture. The rest of the film can rely on it, because a seed always gives the same shape.
- `block` is the usual size of the broken pieces in meters. Compare it with a person. `detail` is the distance between points. Set it to about .02 for what fills the picture and leave it alone elsewhere.
- Keep the set in a helper listed in `assets`, so every shot uses the same place.

## Surface

`land.stone(name, color, top, scan, tint)` makes the material. Cracks stay dark and every block differs a little by itself. `scan` lays a [Poly Haven surface](looks.md#realistic-sets) over it without seams, which looks most real up close. `top=(r, g, b)` puts snow, moss, sand or dust on what faces up.

## Air and light

- `air(scene, horizon, zenith, near, far, sun, valley)` makes the sky, the sun and the haze. Call it last, after all materials exist. Distance fades into the horizon color, which separates a person from the background and makes a place large. Set `far` to about three times the distance of the last thing that should still be clear.
- `sun=(azimuth, elevation)` counts from behind a camera that looks along +Y. 180 is straight in front, so 130 to 160 gives a glowing edge around people. Keep the elevation below 20 for morning or evening.
- `valley=(top, bottom)` closes a chasm with mist and hides where the set ends.
- For a dark place, use a nearly black horizon with a hint of blue, `light=.5` and a few lamps where light would come from. Then lift the subject with [`looks.subject_light`](looks.md#light-the-subject).
- `looks.apply(scene, style, lights=False)` keeps the style and leaves out its studio lights. Call it before `air`.

## A hit people can feel

```python
hits = land.fall(scene, stones, first=20, ground=floor)
looks.handheld(cam, scene.frame_start, scene.frame_end, amount=1, hits=[(f, .8) for f in hits if f])
```

Put a low thud on the same frames with `sound.cue`. Let people see the danger before it lands: eyes first, then head, then arms.
