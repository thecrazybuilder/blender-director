# Retargeting and motion checks

Use [reference motion](reference-motion.md) to adapt timing from YouTube or landmarks from a local study. The `reference` audit rule compares an evaluated take against an observed movement. For a compatible 3D motion clip, use the skeleton workflow below.

## Move a performance onto another FK skeleton

Import a compatible, permitted BVH, FBX or other motion clip through Blender. Set the scene rate correctly and verify scale and orientation. Make a duplicate of the destination character with an unused, unconstrained forward-kinematics armature. On the source, evaluation includes the action and active constraints. Calibrate arm poses (A and T poses differ). A good reference frame shows the source standing in the same pose as the target's rest skeleton. Use that as the optional reference or omit it for matching rest poses.

```python
import motion
print(motion.bones(source), motion.bones(target))
roles=motion.retarget(source, target, 1, 240, reference=0,
                      source_map={'pelvis':'Hips'}, start=1)
print(roles)
misses=motion.plant(target,'L',31,45,blend=3)
print(misses)
```

The mapper proposes common Blender and Mixamo-style names. Verify both maps. Pass overrides as source_map and target_map dictionaries keyed by canonical roles (pelvis, spine, chest, neck, head, upper_arm.L, forearm.L, hand.L, thigh.L, shin.L, foot.L and right-side equivalents). The routine transfers rest-relative world rotations and displacement of the pelvis from the first source frame. It estimates distance scale from leg length or accepts scale and a facing correction yaw in radians. Use root_motion=False for stationary rotation-only transfer. It leaves proportions and starting placement on the destination. Use a conventional FK hierarchy with uniform scale, compatible bone parenting and inherited rotation. Control rigs, twists and nonstandard skeletons can require a dedicated adapter. Check the actual result. It does not transfer face or finger details.

For planted feet, give motion.plant a contiguous planted interval and L or R. It solves hip and knee orientation and preserves the ankle orientation. The first sampled ankle becomes its anchor. An optional anchor is a world point, ground is ankle Z (typically .084 for Mira), blend is in frames and mapping overrides bone names. Solve on an editable baked copy. Inspect returned reach errors and adjust the pelvis when needed. Keep rolling toes and pivots outside the pinned interval.

## Check motion in a saved file

```sh
python3 "$D/audit.py" take.blend --range 1 96 --rules rules.json --out work/check01.json
```

Default analysis samples every frame, maps humanoid roles, reports peak speeds and joint flexion, and flags very fast rotations. Grounded horizontal speed and ankle depth use the built-in rig's Sole height property. Use --step 4 for a rough survey, then sample every frame around action. A new output filename protects previous reports. Check missing, scripts_disabled and warnings. Thresholds are prompts for visual inspection. Explicit rules that fail return exit code 1.

```json
{
  "floor": 0,
  "slide_mps": 0.12,
  "max_dps": 1200,
  "checks": [
    {"type":"plant","a":{"object":"Mira • rig","bone":"foot.L"},"range":[70,90],"limit":0.005},
    {"type":"in_frame","a":{"object":"Mira • rig","bone":"hand.L","tip":true},"range":[70,90],"margin":0.02}
  ]
}
```

Point specifications accept object origins, pose bones, optional tip and local offset arrays, or a constant world position [x,y,z]. Plant measures world displacement from the first sample. Contact takes two point specifications a and b and measures distance. Distances and limits use meters. For contact with a gripped prop, place a marker on the prop at the intended palm center and compare it to a hand-local offset. In_frame tests a projected point against a fractional margin. It cannot detect occlusion. Overlap takes a and b as mesh name strings and counts intersecting face pairs on evaluated surfaces. It can flag intended touching and miss complete containment. Use short ranges and representative mesh pairs. Pair tests with visual review of intervals between sampled frames. For fast collisions, inspect subframes and swept paths separately.

## Direction and travel

Use a `motion` rule to verify that multiple features actually travel as planned. A cargo platform and the object on it should rise together. A spring may compress and recover during the same shot.

```json
{
  "checks": [
    {"type":"motion", "range":[12,28], "direction":[0,0,1], "min_travel":0.1,
     "landmarks":{"platform":{"object":"Lift"}, "load":{"object":"Crate"}}},
    {"type":"motion", "range":[28,40], "direction":[0,0,-1], "min_travel":0.015, "measure":"peak",
     "landmarks":{"spring":{"object":"Suspension", "bone":"Piston", "tip":true}}}
  ]
}
```

Each landmark uses one point specification. No automatic bone mapping is needed. Use the actual names from a custom character, vehicle or creature. Choose a nonzero world direction and a positive `min_travel` in metres. The defaults are downward and 0.01 m. For a person giving way, follow the pelvis, head and both shoulders through the downward portion. Split out limbs meant to move in a different direction. See [whole-body examples](performance.md).

The default `measure` is `end`, comparing the first and last frames. Use `peak` for a temporary movement. Both endpoints are included even with a coarse step. Use step 1 to catch fast peaks. Each rule's `failed` count is the number of failing landmarks. Read `motion.landmarks` for signed travel, peak and direction errors. Also check [framing and apparent contact](composition.md) from the intended camera. Two physically separated objects can appear to touch.
