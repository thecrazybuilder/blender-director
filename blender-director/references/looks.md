# Art direction and camera moves

Load `looks.py` from the skill's scripts directory inside Blender. Set the final output aspect ratio before framing. Build the cast, set and materials first. Use a new scene or a working copy with independent objects. Objects shared across scenes carry the same material overrides and light visibility.

```python
import bpy, looks
scene = bpy.context.scene
lights = looks.apply(scene, 'cinematic', target=(0, 0, 1), scale=1)
cam = looks.camera(scene, target=(0, 0, 1), height=2.5)
looks.shot(cam, 1,  target=(0, 0, 1), height=2.5, azimuth=15)
looks.shot(cam, 72, target=(0, 0, 1.35), height=1.55, azimuth=10)
scene.frame_set(1)
```

| Style | Treatment | Direction |
|---|---|---|
| `cinematic` | Original shaders, warm key, cool fill, champagne rim, AgX | Use for materials with subtle texture or metallic detail. |
| `cel` | Blue sky, stepped color bands, dark grazing edges | Favor strong silhouettes and broad light shapes. |
| `clay` | Warm studio, soft dents, thumbprints, fine grain, clear contact shadows | For a handmade feel, hold character poses for two frames at 24 fps while keeping the camera smooth. |
| `ink` | Sepia paper, graded charcoal shadows, dark contours | Separate silhouettes by brightness. Check that eyes and dark clothes remain legible. |
| `neon` | Indigo world, cyan key, rose and blue rims | Use for night scenes. Keep skin readable and use luminous accents sparingly. |
| `realistic` | Natural light, reflections, motion blur, lens flaws, film noise | Build the set from [scanned models, surfaces and skies](#realistic-sets). |

`apply(scene, style, target=(0,0,1), scale=1.0)` sets Eevee, view transform, world and area lights. Aim at the center of the action. One unit of scale suits a 2 m performer. Doubling scale doubles light distances and sizes and quadruples power. Adjust the returned lights in key, fill, rim, optional edge order. It creates no camera, geometry, or floor. Stage contact shadows with a real receiving surface.

Cel, clay and ink use object-level copies of simple, opaque Principled materials. Clay marks are the same size on every object, stay put as it moves or deforms, and grow with `scale`. Set `scale` to match the size of the set. Connected textures, custom graphs, transmissive, emissive and node-animated shaders generally retain their original shading. Cel and ink accents use surface normals, so flat faces may lack a drawn outer line. Set `obj['keep_look'] = True` or `mat['keep_look'] = True` before applying to exempt an object, light or material. Existing editable lights are hidden for rendering unless exempted. Invoke `looks.restore(scene)` to remove the preset or reapply to switch looks. Restore before reordering slots or authoring permanent material edits. Keep a source file.

## Realistic sets

`realistic` uses natural light, reflections, motion blur and the small flaws of a real camera. It looks real only when the objects do, so build the set from scans.

```python
import bpy, looks, polyhaven

def build(scene, shot, film):
    bpy.ops.mesh.primitive_plane_add(size=12)
    polyhaven.cover(bpy.context.object, 'wood_floor_worn')
    chair = polyhaven.model(scene, 'painted_wooden_chair_02', location=(0, 1, 0), turn=-25)
    looks.apply(scene, shot['style'], target=(0, 1, .6), sky=polyhaven.sky('abandoned_workshop'))
    looks.mist(scene, density=.02, target=(0, 0, 1.6), size=(8, 8, 3.2))
    cam = looks.camera(scene, target=(0, 1, .7), lens=35, height=2.2)
    looks.handheld(cam, scene.frame_start, scene.frame_end, offset=shot['offset'])
```

Find and save each asset before building, with `find_assets` and `add_asset` or on the command line. `D` is this skill's scripts folder.

```sh
python3 "$D/polyhaven.py" search "wooden chair"
python3 "$D/polyhaven.py" search "worn wood floor" --kind texture
python3 "$D/polyhaven.py" add work/film painted_wooden_chair_02
```

- `polyhaven.model(scene, id, location, turn, scale, part)` places a scan at real size and returns an empty that moves all of it. Animate or parent the empty. Some assets hold several objects side by side. `part` keeps the ones whose name contains that text.
- `polyhaven.cover(mesh, id, turn, size)` lays a surface over a mesh at real size. Scale and shape the mesh first.
- `polyhaven.sky(id)` lights the set with a photographed place. It also shows behind the set, so use 4k when the camera sees it. `sky_turn` rotates it and `sky_strength` dims it. For a dark room use about .1 and light it with your own lamps, or build walls that block the sky.
- `looks.mist(scene, density, target, size)` fills a box with uneven haze. Start at .02. Beams need a strong spotlight and more haze, and too much haze flattens the picture.
- `looks.lens(scene, distortion, fringe, glow, vignette, noise)` adjusts the camera flaws. Keep them subtle.
- `looks.handheld(camera, first, last, amount, seed, offset)` adds an operator's small movements after all camera keys are set. Leave it out for a tripod or a smooth crane. `hits=[(frame, strength)]` jolts the camera on an impact.

For rock, cliffs, caves, land, trees and distance use [natural places](places.md). Use 1k for most objects and 2k for surfaces close to the camera. Assets are CC0, free for any use. They are saved with their details in the film and packed into `project.zip`. Real-world size makes mistakes obvious, so check each object against a 1.7 m person. For people use [realistic people](people.md) or a detailed character file from the user. The built-in actor is stylized and looks out of place in a realistic set.

## Compose around the action

Keep the camera still when movement within the frame tells the story. For example, allow space in front of a courier moving right. Include the vehicle and a landmark at the destination. Try another angle without changing the active camera.

```python
van = scene.objects['Van']
sign = scene.objects['Stop']
bpy.context.view_layer.update()
features = looks.framing_points(van, sign)
main = looks.compose(scene, features, anchor=(.40,.5), margin=.08,
                     azimuth=25, lens=45, focus=van, fstop=5.6, name='Arrival')
other = looks.compose(scene, features, azimuth=-20, activate=False, name='Across street')
lights = looks.apply(scene, 'clay', target=van.matrix_world.translation,
                     light_stops={'key': .5, 'fill': -1}, light_angle=20)
```

`compose` creates a perspective camera from a list of world points or objects with bounds in the active scene. It places the center of the combined world bounds at `anchor` in normalized image coordinates, measured from the bottom left. `margin` reserves a fraction of each image dimension on both sides. Use at least two distinct points. Supply `focus` as a point or object and set `fstop` to enable depth of field. Focus distance is fixed at setup. Use a tracking setup for a moving focus target.

For a moving subject call `scene.frame_set(f)` at the start, extremes and end. Extend one list with `looks.framing_points(*subjects)` at each sample. Restore the original frame before composing. For a face or fine mechanism, use landmarks on the feature itself. Compare the candidate views using [camera checks](composition.md) and inspect the footage for clutter, occlusion and unintended crops.

`light_angle` rotates the preset lights around the target in degrees about world Z. `light_stops` changes individual powers relative to the preset. A stop of +1 doubles power and −1 halves it. Set key, fill and rim independently, with edge also available for neon. Check whether the dominant light draws attention to the right detail across the entire shot. Adjust the light, background brightness or camera as needed.

## Light the subject

The most common flaw of a dark scene is that the person drowns in it, or that everything is equally bright. Keep the set darker than the subject and draw a bright edge around it:

```python
looks.subject_light(scene, mira, side=-50, key=.5, rim=1)      # For an object, add target=(x, y, z).
```

These lights fall only on the subject and what belongs to it, so the set stays quiet. They stay with the face of a person who walks or runs. Pass a list to light several people. `side` is where the key comes from, negative for the left of the picture. The rim comes from behind on the other side. Outdoors leave out side and colors, and they follow the sun of [`land.air`](places.md#air-and-light). Indoors match both colors to the lights in the story, for example an orange `color` beside a fire. Add shallow focus on the face with `compose(..., focus=, fstop=)` for a close shot.

## Grade

The last step of a professional film is color. Add a `grade` to a shot in film.json, or to the film for all shots. It is applied when the movie is put together, so it costs seconds and no new render.

```json
"grade": {"brightness": 0.05, "contrast": 0.2, "warmth": 0.1, "saturation": 0.9}
```

Zero changes nothing, except for `saturation`, where 1 does. Small values such as .1 are visible. `curves` takes exact points for red, green and blue. [Matching a clip](study.md#after-each-draft) writes them for you. Bring shots of one scene close to each other first, then give the whole film one mood. Check skin last. `trial.py` shows the graded picture.

`"fade": [0.5, 1.2]` in a shot brings it in from black in half a second and lets it go out to black in 1.2 seconds. `"dissolve": 0.8` in a shot lets the shot before it turn into this one within 0.8 seconds, picture and sound. Both shots overlap during that time, so give each enough frames, and the film gets that much shorter. Neither needs a new render.

## Framing

- `camera(scene, target=(0,0,1), scale=1, azimuth=15, elevation=8, lens=50, height=2.5, at=(.5,.5), roll=0, fstop=None)` creates and activates a camera. The target appears at the place `at` in the picture, from (0, 0) at the bottom left to (1, 1) at the top right. `height` is how many meters fit into the picture from bottom to top there. For example, `target=mira.where("eyes", f), at=(.62,.6), height=.38, fstop=2` puts a face right of the middle, 60% as tall as the picture, with a soft background. Never guess camera positions. Azimuth 0° views from −Y. Positive angles orbit toward +X. Elevation is measured above the target. Set `height` to the visible vertical span at the target in scale units. At scale 1, try 2.5 for full body, 1.3 for a medium and 0.8 for a face with shoulders. Keep room for props and near feet. Use 35–50 mm for action or 60–85 mm for faces.
- `shot(camera, frame, ...)` accepts the same framing options. Specify changed defaults on every key. For a dolly, vary height at fixed lens. A lens change at fixed height moves the camera to preserve subject size. Add intermediate keys for arcs. Use separate cameras bound to timeline markers for hard cuts.
- `travel(camera, first, path, target, turn=0)` repeats a measured camera move. Use the `path` that [study.py](study.md) gives for a shot, or rows of `(seconds, right, up, closer)`. The target is what the picture was measured on, usually the subject. The camera slides, or pans and tilts with `turn=1`.
- `picture_point(camera, x, y, distance=5)` or `picture_point(camera, x, y, floor=0)` returns the world point seen at a place in the picture, from (0, 0) at the bottom left to (1, 1) at the top right. Use it to put things exactly where a reference or a sketch shows them.
- `fly(camera, object, path, spin=(0,0,0))` moves an object along places in the picture. Path is rows of `(frame, x, y, meters from the camera)`, for example `looks.fly(cam, rock, [(10,.8,1.3,4), (16,.7,.4,3.6), (22,.5,-.4,3)], spin=(120,40,0))` for a rock that falls past the lens. Animate the camera first.
- `track(camera, subject, first, last, offset=(0,0,0), smooth=4, bone=None, **framing)` bakes a follow move after animation. Give a person as they are to follow the eyes, or name another part with `bone`, as in [`where`](people.md#pose-and-animate). For other things use the object. Add a world-space offset for headroom or lead room. The smoothing radius is in frames. Use zero for exact tracking. For example, `looks.track(cam, mira, 1, 96, smooth=6, lens=70, height=.95)`. Any setting can change on the way when given as rows, such as `height=[(1,2.4),(60,.8)]` or `at=[(1,.3,.5),(60,.6,.55)]`. Check that the camera does not mirror every bob and that the first and last frames have enough lead-in.
