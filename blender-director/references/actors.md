# Human performance in Blender

Import `actors` from the skill’s scripts directory inside Blender. Use the active scene. `actors.demo(bpy.context.scene)` adds Mira, who walks, turns toward camera and waves, and sets frames 1–120 at 24 fps. Add the ground, set, lights and camera separately. A good first camera looks at (0, 0, 1) from the negative Y side and shows 2.35 m vertically.

`actors.Human(name, scene, palette=None)` creates one original stylized performer with a bun, earrings, embroidered jacket, trousers and sneakers. The armature is `actor.rig`. Its skinned mesh is `actor.body`. The jacket, trousers and hands are continuous skins that bend smoothly at every joint. The arms and legs use two-bone inverse kinematics during authoring. The saved file contains editable bone keys and plays without Python. A few hidden helper bones follow the others through constraints and need no keys. For a different character, model it and [give it its own skeleton](rigging.md).

## Block a new performance

Work in meters, Z up, ground at zero. The character faces −Y with their left on +X. Angles in this module are radians. A positive yaw turns toward +X. Keep the armature object at identity while authoring world-space poses. Specify pairs in left, right order.

```python
import bpy, actors
scene = bpy.context.scene
scene.frame_start, scene.frame_end = 1, 96
scene.render.fps = 24
scene.render.fps_base = 1.0
actor = actors.Human('June', scene, palette={'jacket': '4584ad', 'rib': '203947', 'seam': '305d75'})
for f in range(1, 97):
    t = (f - 1) / 24
    p = actors.walk((-.95, .42, 0), (.10, -.08, 0), t / 2, steps=4, end_yaw=0)
    amount = actors.ease((t - 1.8) / .6) * (1 - actors.ease((t - 3.3) / .6))
    p = actors.wave(p, 'left', amount, phase=(t - 2.4) * 1.55)
    p['look'] = (0, -4, 1.63)
    p['blink'] = max(0., 1 - abs(f - 43) / 2)
    actor.pose(f, **p)
actor.finish()
print(actor.clamps[:5])
```

- `actor.pose(frame, **p)` records a whole pose. Use `None` for the frame to preview without keying. Call in ascending order for quaternion continuity. `finish()` sets linear interpolation on densely sampled keys and returns to the first frame.
- `hips` is the pelvis center. Start near (0, 0, .91). `yaw` turns the body. Use `lean`, `tilt`, `twist`, `hip_roll` to shift weight and lead a movement with the torso.
- `left_foot` and `right_foot` are world points directly under each ankle. Keep them fixed during stance. The ankle is .084 m above this point. `foot_yaws` sets absolute heading. `foot_roll` rolls a planted foot in radians. A positive value lifts the heel while the toes stay down, as in a push-off or a stretch. A negative value lifts the toes, as in a landing. `foot_pitch` tilts the whole foot around the ankle, so lift the sole point to compensate.
- `left_hand` and `right_hand` mark the wrists. `elbow_poles` contains world bend directions. `hand_rot` takes two 3×3 world rotation matrices, or `None` entries to follow the forearms. At identity the palm faces −Y and fingers point down. `curl` sets finger bend from 0 for an open hand through .5 for a relaxed one to 1 for a fist with the thumb across it. A relaxed hand curls more toward the little finger, so avoid flat, evenly bent fingers. Each finger and thumb has three bones.
- The collarbones lift by themselves as a hand rises above the shoulder and slide forward in a long reach. `shoulders` adds an offset in meters for a shrug or slump, as two (x, y, z) values relative to the chest.
- `look` is a world point for the head to face. Add `head_nod`, `head_tilt` and `blink` from 0 open to 1 closed. The eyes blink together. Gaze follows the head.
- `walk(start, end, u, steps=None, end_yaw=None)` returns a pose dictionary for a level straight walk that lands on the heel and pushes off from the toes. Use progress from 0 to 1. Allow about .5 s per step and one extra step to bring the feet together. Steps of .32–.40 m look relaxed. Shorter ones read as marching. To open a shot mid-walk, begin above 0. Stage a larger pivot as a separate movement. `wave(pose, side, amount, phase, size=1)` uses a 0–1 blend and phase in cycles. Lower `size` over time so the last swings are smaller, and let the arm drop past the hip and settle. `demo` shows how.
- `actor.clamps` records unreachable targets as (frame, limb, error in meters). Bring the target closer, shift the hips or change the stance and rebake. Check contacts and silhouettes at full speed and close up. The solver does not detect collisions or simulate cloth.

## Keep a prop on the palm

This three-second example raises a 9 cm ball already resting on the open palm. `reach` blends a wrist target by an amount from 0 to 1. Drive props from the returned solved transforms so even a limited reach carries the prop with the hand.

```python
import bpy, actors
from math import pi
from mathutils import Vector
scene = bpy.context.scene
scene.frame_start, scene.frame_end = 1, 72
scene.render.fps = 24
actor = actors.Human('Ada', scene)
bpy.ops.mesh.primitive_uv_sphere_add(radius=.045)
ball = bpy.context.object
for f in range(1, 73):
    u = actors.ease((f - 12) / 38)
    p = actors.reach({}, 'left', (.30, -.36, 1.04 + .32*u), 1.,
                     rotation=actors.rx(-pi/2), grip=.12)
    solved = actor.pose(f, look=(.30, -.43, 1.11 + .32*u), lean=.08 - .06*u, **p)
    hand, rotation = solved['hand.L']
    ball.location = hand + rotation @ Vector((0, -.063, -.061))
    ball.keyframe_insert('location', frame=f)
actor.finish()
```

For a rigid handle, store the prop’s transform relative to the hand on the pickup frame. Apply that offset to the solved hand until release. For a two-handed object, choreograph the handle first and use its two grip points to derive both wrist targets. Inspect finger clearance during the transfer.
