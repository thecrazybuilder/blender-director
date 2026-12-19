# Direct motion from a study

Use the lightest method that captures the difficult part. Start with an [observed action](finding.md). Study the entire movement at its recorded speed before checking details. Distinguish a natural-speed source from slow motion or an edited loop. Reuse the same timing across camera cuts.

## Time events from a player

This works for YouTube without a local copy. Identify a shared event, such as a hand closing, the last paw leaving the ground or water hitting a ledge. Note the times of actions leading up to it and their delayed consequences. If the player only reveals rough timing, use those values for blocking and refine by eye.

The following invented example shows a machine catching a package. Replace the times with observations from the selected study. Anchor contact at frame 73 in a 24 fps take. A package settles while the latch is still moving.

```python
from reference_motion import Timing

events = {"approach": 4.0, "contact": 4.5, "compress": 4.625, "settle": 5.0, "latch": 5.25}
timing = Timing(events, fps=24, anchor="contact", frame=73)
for f in range(61, 92):
    down = timing.progress(f, "contact", "compress")
    release = timing.progress(f, "compress", "settle")
    deck.location.z = .74 - .06 * (down - release)
    deck.keyframe_insert("location", index=2, frame=f)
```

`timing.frames` holds fractional frames for every event. Round only when needed. `progress` is linear from 0 to 1 and holds outside its interval. Add easing, overshoot or deliberate holds appropriate to the action. When a clay character moves on twos, consider single frames through a fast catch to keep hands and prop together. For a listening character, time the glance, breath, weight shift and response separately. Use the mapped frames in [acting cues](acting-detail.md). For an effect, time the leading edge, peak spread and dissipation. Use a continuous take clock across shots.

`speed=2` halves the source intervals. Set a different speed only when the source playback rate is known or a change serves the brief. Record it. Compare events read independently from the draft with `timing.compare({"approach":61, "contact":73, "compress":76, "settle":87, "latch":91}, tolerance=1)`. Positive lag means late. Missing events are flagged. Checking the input keyframes against themselves teaches nothing about the result.

## Transfer poses and paths

For a permitted clip use [landmark tracking](tracking.md). For observed poses in a player the model can also write sparse measurements in the same format. Use one fixed view, consistent displayed coordinates and at least two reliable observations. Label approximations. Never invent unseen coordinates. For 3D skeleton data, use [retargeting](motion.md) when appropriate.

This synthetic example uses a known 100 pixels per metre. A character absorbs a small load. Save it as `motion/receive.json` inside the film folder. Declare only this derived control data in the shot's `assets` so editing the movement invalidates that shot. Keep raw references, search reports and private paths outside the delivery.

```json
{
  "space": "image",
  "samples": [
    {"t": 0, "points": {"hips": [60,75], "wrist": [92,60]}},
    {"t": 0.25, "points": {"hips": [57,80], "wrist": [90,68]}},
    {"t": 0.5, "points": {"hips": [59,78], "wrist": [91,64]}}
  ]
}
```

Stage the starting pose on the destination character. In a 13-frame, 24 fps motion test with a fresh [actor](actors.md), use the measured displacements.

```python
from reference_motion import Guide

guide = Guide.load("motion/receive.json", fps=24, start=1, scale=.01)
for f in range(1, 14):
    actor.pose(f, hips=guide.place("hips", f, (0, 0, .91)),
               left_hand=guide.place("wrist", f, (.27, -.31, 1.12)),
               left_foot=(.124, 0, 0), right_foot=(-.124, 0, 0))
actor.finish()
print(actor.clamps)
```

- Each `t` is seconds from the first observation, beginning at 0. Set `scale` to a known destination length divided by the corresponding observed length. Use a different `gain` for a different reach or stylized amplitude. Verify elbow and knee reach, adjust the starting pose, and author the fingers, gaze, torso rotation and recovery.
- `space="image"` uses pixel X right and Y down. The default destination plane is XZ with positive Z up. Choose `axes="YZ"` for a side view or `"XY"` for a top view. `mirror=True` flips the first coordinate. Author depth, support and orientation separately. A single image plane cannot reconstruct hidden 3D joints.
- `space="world"` takes XYZ measurements in a consistent reference unit and defaults to XYZ. Use `scale` to convert that unit to scene metres. Use a calibrated metre-scale scene for these examples.
- `guide.place(name, frame, rest)` adds displacement to the supplied 3D point. `offset` returns the change alone. Set `stabilize="background"` on the guide to subtract a common camera translation, or `relative_to="shoulder"` on a placement to isolate a wrist relative to its support. Avoid zoom and changing perspective. Missing observations stop that path. Reseed in a new interval rather than bridging a loss.
- Apply the same calls to vehicle suspension, a tail control or the tip of a flexible sign. For a hinge, `guide.turn("pivot", "tip", f)` gives signed angle change in radians in the first two axes. Apply the rotation around the correct plane normal, with the original part length. The shortest signed angle wraps at half a revolution. Split long rotations or unwrap them. For a rigid prop and two hands use a single rigid object path and fixed grip offsets while held. Check the hands against the solved pose.

## Check a saved shot

In [audit rules](motion.md#check-motion-in-a-saved-file) supply the track data inline. Copy the same plane, speed, scale, optional `mirror`, optional `stabilize` and any per-point `gains`. The range begins at the guide's start frame and cannot extend past its final observation.

```python
import json
from pathlib import Path
rule = dict(type="reference", range=[1, 13], scale=.01, tolerance=.015,
            track=json.loads(Path("motion/receive.json").read_text()),
            landmarks={"hips":{"object":actor.rig.name, "bone":"pelvis"},
                       "wrist":{"object":actor.rig.name, "bone":"hand.L"}})
with Path("check-receive.json").open("x") as out:
    json.dump({"checks":[rule]}, out)
```

Run the saved scene audit at step 1. It compares displacement from the starting pose in the observed axes. Read `reference.landmarks` for RMS and maximum error in metres, worst frame, expected and actual peak travel and the delay to the first peak in frames. Constant motionless points have no peak delay. Choose a tolerance suited to the subject. Use separate plant, contact, overlap and camera checks for other constraints. Treat a close match as evidence of timing and placement only.

## Decide whether to keep it

Review the timed passage muted in its edit, compare the most important moments with the study, then listen with the sound restored. Use [aligned playback](compare-clips.md) for local clips. Keep changes that serve the story and requested art style. Check adjacent shots and ask [independent reviewers](review.md) to verify the revised action.
