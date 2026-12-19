# Track motion in a local reference

Use this when part of the action stays visible from one angle. Follow a wrist and a shoulder, the markings on a wing, a parcel and a conveyor, or a splash edge for as long as its shape persists. Watch the action in context first. Choose a short interval with one continuous camera view. If the motion reads clearly from timing alone, annotate the changes directly.

## Seed a short track

The model picks the points and prepares the files. Use a trusted local video. Identify distinct, textured details on the moving subject in the first image of the chosen interval. A seam intersection or the corner of a label usually works better than a blank surface, a long straight edge or a reflection. Include a stationary background feature to reveal camera movement when useful.

For example, a person sets down a parcel. The model saves the following as `work/points.json` after measuring the actual clip. Coordinates are integer pixels in the source image after display rotation, measured right and down from the top left. The first pixel is `[0,0]`. If using a resized view, exclude padding and scale each axis back to the source pixel dimensions.

```json
{
  "cuff": [152, 94],
  "label": [174, 116],
  "table_corner": [242, 158]
}
```

```sh
python3 "$D/track_refs.py" work/transfer.mp4 --seeds work/points.json \
  --start 1.5 --duration 2 --fps 24 --out work/transfer-01.json
```

`D` is the skill's scripts directory. Use Python 3.11 or later and FFmpeg. This reads the input locally and creates only a new JSON file. The equivalent Python call is `track_refs.track(video, seeds, start=1.5, duration=2, fps=24)`.

- Use 1–16 named points and a start time in seconds at a known pose. Pick an interval up to 10 seconds with 2–600 samples. The output rate must be an integer from 1 to 120 fps. Prefer the source rate when possible. A higher rate can repeat source images.
- `--radius 5` uses an 11 by 11 pixel square around each seed. The full patch must fit inside the picture. Choose a radius from 2 to 16. Enlarge it to include distinctive texture or reduce it to exclude the background.
- `--search 12` looks up to 12 pixels in each direction per sample. A match at the limit triggers a loss. Choose 2–48. For fast motion, first try denser sampling within the source rate, then a wider search. Larger areas cost more and can include similar details.

## Interpret and verify

The file records `source`, `source_start`, `width`, `height`, `fps`, `space` set to `image`, `samples` and `lost`. Each sample contains `t` in seconds from the interval start and `points` with the visible pixel coordinates. For example, `t=0.5` corresponds to 2 seconds into the source above. Keep the original reference credit and URL separately.

The tracker follows grayscale patches by local correlation. It checks that the new patch still resembles the seed and tracks back to its previous location. Low texture, similar competing matches, appearance changes and failed return checks can stop a track. The CLI exits with 1 for a partial track and records the first lost time and reason for each affected point in `lost`. That point is absent from that sample onward. Exit code 2 indicates an input or processing error.

Check the tracked positions visually at the start, changes of direction, contacts and end. A mark can follow the background or switch to a similar object even with no reported loss. Shorten the interval or reseed a visible point in a new file after a cut or obstruction. Never extrapolate through a missing contact. Use another reference or describe the missing action explicitly.

In the parcel example, inspect when the label stops moving relative to the table and when the cuff separates. Carry that delay into the performance and verify it against the draft. A moving camera, changing scale or foreshortening can change the paths. Use these 2D measurements for visible paths, relative timing and pose cues. Depth, joint rotations, support and physical contact require separate staging and [motion checks](motion.md).

For a front view with a known scale of 200 pixels per metre, the following maps label travel to the XZ plane over the first half second. Verify both tracks before use. Subtracting the table motion cancels a common image translation. It cannot correct a zoom or perspective shift.

```python
from reference_motion import Guide

guide = Guide.load("work/transfer-01.json", fps=24, start=1, scale=1/200)
target = guide.place("label", guide.frame(.5), rest=(0, 0, 1.2), relative_to="table_corner")
```
