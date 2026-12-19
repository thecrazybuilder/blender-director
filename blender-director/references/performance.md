# Whole-body acting and impacts

Plan what each character or object does before, during and after an event. Label a reaction by intent. A listener can lean in, give way and recover. A spring-mounted lamp can flex under a box and return to rest. Keep the same event frames across camera cuts. Use real timing as a starting point, then adapt the spacing and amplitude to the style.

## Standing actors

Layer `performance.Performance` over an [acting take](acting-detail.md). This example assumes a 120-frame scene at 24 fps. The listener turns toward a speaker, then lets the shoulders drop as the news sinks in.

```python
import actors, lids
from acting_detail import Cue, Take
from performance import Beat, Performance, review_rig

actor = actors.Human("Lee", scene)
body = Performance([
    Beat(8, "listen", side="right", strength=.72),
    Beat(48, "yield", side="right", hold=.95, stretch=1.2),
])
take = Take([Cue(1), Cue(8, "curious", turn=-.32),
             Cue(48, "concerned", turn=-.18, pitch=-.07)],
            fps=24, performance=body)
face = take.bake(actor)
lids.close(actor.rig, actor.body, scene)
print(actor.clamps)
print(review_rig(actor.rig, 48, 74, direction=(0, 0, -1)))
```

`Beat(frame, intent, side="left", strength=1., hold=0., stretch=1.)` uses a whole start frame. Side is anatomical. Strength ranges from 0 to 1. Stretch multiplies the durations of approach and recovery. Hold is a separate plateau in seconds for deliberate actions. Adjacent beats add together, so reduce their strengths when overlapping. This layer leaves eye, expression and speech controls available.

| Intent | Starting direction |
|---|---|
| `listen` | Shift toward one foot and incline toward the other person. |
| `yield` | Lower the head, bend the knees and release tension in the shoulders. Hold through the end of the shot for a sustained change. |
| `lift` | Crouch first, then straighten and bring the arms forward. Author the hand path to the actual load. |
| `brace` | Prepare a wider load transfer before contact or sustain pressure afterward. |
| `catch` | Absorb a heavier incoming load by sinking back, then recover. |
| `deflect` | Turn across the load with a shorter, more lateral reaction. |
| `land` | Compress through the legs before the chest and free arms follow. Supply the preceding flight and foot plants. |

The last three are damped reactions. Start each at the actual contact frame and keep `hold=0`. They add no movement before impact. Animate any anticipation separately. At low frame rates, stretch fast reactions enough to make the peak readable. A beat is a body accent, so supply travel, footwork, prop ownership and contact intervals separately.

For explicit wrist targets use `track.apply` after setting them on a base pose. Keep an [actor's](actors.md) stance facing −Y at yaw zero, with the left side along +X. Use metres, radians and left/right pair order. In the example below the left wrist stays on a rail as the body absorbs a jolt. The other arm follows the shoulder with its swing delayed.

```python
track = Performance([Beat(36, "catch", strength=.65)])
for f in range(scene.frame_start, scene.frame_end+1):
    pose = dict(left_hand=(.27, -.32, 1.17), curl=(.87, .45))
    actor.pose(f, **track.apply(pose, f, 24, pinned=("left",)))
actor.finish()
```

Pass both sides for a two-handed hold, with wrist targets and palm rotations derived from the prop on every frame. Blend into and out of each hold. The layer preserves existing sole targets and materializes default ones before moving the hips. Existing hand rotations stay unchanged. The IK solver still has reach limits. Inspect `actor.clamps`, hand orientation and foot slip, then adjust stance, strength or reach. For a custom character, author the offsets in its own rig controls and check the result with the same landmark review below.

## Spring response for any object

Use `Impact` for secondary motion around an animated rest position. For a cart with a sprung platform, an 8 kg load travelling downward at 1.5 m/s meets a stationary platform with 4 kg effective mass. Local Z is up. The contact normal points into the platform.

```python
from performance import Impact

hit = Impact.from_contact(36, relative_velocity=(0, 0, 1.5),
                          normal=(0, 0, -1), mass=4, other_mass=8,
                          restitution=.1, frequency=2.6, damping=.72)
base = tuple(platform.location)
for f in range(scene.frame_start, scene.frame_end+1):
    dx = hit.sample(f, scene.render.fps / scene.render.fps_base)
    platform.location = tuple(p + d for p, d in zip(base, dx))
    platform.keyframe_insert("location", frame=f)
```

Relative velocity is receiver minus other in m/s. Omit `other_mass` for a fixed surface. The normal impulse ignores tangential and separating motion. Restitution ranges from zero to one. With a known impulse use `Impact(frame, impulse=(1, 0, 0), mass=2)` in N·s and kg. The sample returns metres in the supplied axes. Keep input vectors in the same coordinate system as the base transform. For moving bases, evaluate the unmodified path separately each frame and add the offset once.

Frequency in Hz sets the spring speed. A damping ratio near one settles with little bounce, while smaller positive values oscillate. The response follows a damped oscillator from rest with initial velocity equal to impulse divided by mass, fading the negligible tail to zero. Use deliberate animation or a rigid body simulation for free flight, sustained loading, friction and rotation. Choose a frame rate that resolves the motion.

## Check intent

`review_rig(rig, first, last, landmarks=("pelvis", "head", "upper_arm.L", "upper_arm.R"), **options)` reads evaluated bone heads in world metres over an inclusive interval and restores the scene frame. Use actual bone names from the rig. For nonhuman rigs or objects, pass any measured world-space landmarks to `review_motion`.

```python
from performance import review_motion
samples = [(36, {"deck": (0, 0, .53)}), (39, {"deck": (0, 0, .50)}),
           (58, {"deck": (0, 0, .53)})]
report = review_motion(samples, direction=(0, 0, -1), min_travel=.015, measure="peak")
```

Choose the direction and minimum travel in metres for the specific action and scale. `measure="end"` compares the last frame to the first. `"peak"` checks a reaction that returns to rest. A report lists failed landmarks and their signed net travel, peak travel along the normalized direction and peak frame. A head nod while both shoulders rise deserves a second look when the goal is to yield. Use separate checks for body parts that intentionally move in opposite directions. Review at speed with and without sound. These measurements cannot judge intent by themselves.
