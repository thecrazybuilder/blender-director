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

`apply(scene, style, target=(0,0,1), scale=1.0)` sets Eevee, view transform, world and area lights. Aim at the center of the action. One unit of scale suits a 2 m performer. Doubling scale doubles light distances and sizes and quadruples power. Adjust the returned lights in key, fill, rim, optional edge order. It creates no camera, geometry, or floor. Stage contact shadows with a real receiving surface.

Cel, clay and ink use object-level copies of simple, opaque Principled materials. Clay marks are the same size on every object, stay put as it moves or deforms, and grow with `scale`. Set `scale` to match the size of the set. Connected textures, custom graphs, transmissive, emissive and node-animated shaders generally retain their original shading. Cel and ink accents use surface normals, so flat faces may lack a drawn outer line. Set `obj['keep_look'] = True` or `mat['keep_look'] = True` before applying to exempt an object, light or material. Existing editable lights are hidden for rendering unless exempted. Invoke `looks.restore(scene)` to remove the preset or reapply to switch looks. Restore before reordering slots or authoring permanent material edits. Keep a source file.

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

## Framing

- `camera(scene, target=(0,0,1), scale=1, azimuth=15, elevation=8, lens=50, height=2.5)` creates and activates a camera. Azimuth 0° views from −Y. Positive angles orbit toward +X. Elevation is measured above the target. Set `height` to the visible vertical span at the target in scale units. At scale 1, try 2.5 for full body, 1.3 for a medium and 0.8 for a face with shoulders. Keep room for props and near feet. Use 35–50 mm for action or 60–85 mm for faces.
- `shot(camera, frame, ...)` accepts the same framing options. Specify changed defaults on every key. For a dolly, vary height at fixed lens. A lens change at fixed height moves the camera to preserve subject size. Add intermediate keys for arcs. Use separate cameras bound to timeline markers for hard cuts.
- `track(camera, subject, first, last, offset=(0,0,0), smooth=4, bone=None, **framing)` bakes a follow move after animation. Use an object origin or name an armature pose bone. Add a world-space offset for headroom or lead room. The smoothing radius is in frames. Use zero for exact tracking. For example, `looks.track(cam, rig, 1, 96, bone='head', offset=(0,0,.08), smooth=6, lens=70, height=.95)`. Check that the camera does not mirror every bob and that the first and last frames have enough lead-in.
