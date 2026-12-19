# Camera and composition checks

Start with the action the viewer should see. Choose a feature to follow, the object it approaches and any planned contact or occlusion. Compare the same frames from two cameras before changing the motion. Review the images at thumbnail size and at playback speed. These checks identify places to look.

## Run on a saved scene

Add camera rules to a [motion audit](motion.md#check-motion-in-a-saved-file). This example follows a robot placing a parcel on a moving belt. The arm should stay clear of the rail except during a planned foreground crossing. Keep the parcel prominent in the close-up and the robot's status light clear of a bright post.

```json
{
  "cuts": [49],
  "checks": [
    {
      "type": "screen_contact", "name": "Arm and rail",
      "a": [{"object":"Shoulder"}, {"object":"Elbow"}, {"object":"Gripper"}],
      "b": {"object":"Rail", "offsets":[[-2,0,0],[2,0,0]]},
      "gap_m": 0.08, "clearance": 0.012, "min_samples": 3,
      "allow": [[20,24]]
    },
    {
      "type": "framing", "name": "Parcel insert", "range": [49,96],
      "a": {"object":"Parcel", "bounds":true},
      "margin": 0.04, "min_height": 0.28
    },
    {
      "type": "tangency", "name": "Indicator against post",
      "a": {"object":"Status LED"},
      "b": {"object":"Post","offsets":[[0,0,0],[0,0,2]]},
      "clearance": 0.04, "min_samples": 2
    }
  ]
}
```

```sh
python3 "$D/audit.py" shot.blend --range 1 96 --rules camera.json --out work/camera-01.json
```

Supply your own object names and shot ranges. A feature can be a single [point](motion.md#check-motion-in-a-saved-file), a list of points forming a connected line, or a series of local `offsets` on one object or pose bone. Sample curved parts along their length. A single world point is an array such as `[0,0,1.5]`. Use scene units for points and offsets. Include endpoints where the object changes direction. Short paths keep pair checks fast.

## Choose the test

- **screen_contact** flags features close in the picture while their minimum 3D distance exceeds `gap_m` (default 0.03 metres). `clearance` is the allowed distance in the picture as a fraction of image height, default 0.01. A value of 0 checks crossings. Account for thickness when placing centerlines and setting both thresholds. Choose separate paths for parts that share a hinge. A shared endpoint makes the minimum world distance zero. To require actual contact or check penetration, add the existing `contact` or `overlap` rule.
- **tangency** flags screen distances at or below `clearance` regardless of depth. Try a feature point on a face, instrument or vehicle against the bright edge of a background object. Compare a small sideways camera shift or a quieter lighting setup. The rule measures geometric spacing. Inspect the actual render for contrast, focus and visual clutter.
- **framing** checks the selected points against the camera depth range, then tests the minimum edge margin in fractions of the corresponding picture dimension. `margin` defaults to 0.03. `min_height` and `min_width` specify the minimum fraction of the picture occupied by the points on each axis, both defaulting to 0. For whole-object framing, use `{"object":"Parcel","bounds":true}` to check the eight evaluated bounding-box corners. Bounds can overestimate a silhouette. For a close-up use landmarks on the feature itself and permit intentional cropping elsewhere.

The audit follows the active evaluated camera or a rule's explicit `camera` name. Duplicate a rule with two different camera names to compare alternate views on the same performance. Perspective and orthographic views support lens shift, non-square pixels and near/far clipping. Use a single uncropped view. Proximity checks clip paths to the frame and count samples with either path completely outside as `offscreen`. Add a framing rule if both features must be visible. Select visible objects deliberately. These projections do not account for hidden geometry, intervening surfaces, transparency or compositing.

## Read the evidence

Use `cuts` for the first frames of new shots, especially for cuts keyed on the same camera. Camera changes and camera markers also split runs. `allow` windows exclude intentional overlaps or occlusions, inclusive at both ends. `min_samples` defaults to 1 and filters brief runs. With `--step 4`, two consecutive samples can be four frames apart. Check critical sections with step 1.

The CLI exits with status 1 on failed explicit checks. Each camera check reports sampled, allowed, offscreen and failed sample counts. Compare `minima` across cameras even if both pass. It gives the smallest projected height, width and margin for framing or the closest screen gap for proximity, with a frame for each measurement.

`runs` includes the first and last affected frames, camera, number of samples, peak frame and evidence. It retains up to 64 strongest runs in frame order. `run_count` includes every qualifying run. `worst` is the peak world gap in metres for screen contact, the shortfall in screen clearance for tangency, or the largest framing shortfall (1 for depth clipping). Review those frames and their neighbors. A clear report with all frames offscreen or excluded provides no evidence of separation.

For an emotional reaction, test whether gaze and the cause of the reaction remain legible. For a handoff, check for visible space before the grasp and a clear release after it. If the framing is ambiguous, try a different camera angle, subject placement or light direction, then inspect the revised edit with the [independent reviewers](review.md).
