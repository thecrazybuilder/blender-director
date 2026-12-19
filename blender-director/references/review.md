# Reviewing a render

Use the video delivered by the pipeline, including its edit and score. For a whole film, supply each planned shot's first frame so the scan can separate known cuts from unexpected jumps. For a clip, give its original start and just the cut markers in that range.

```sh
python3 scripts/review.py movie.mp4 --out work/check --cuts 1,73,129
python3 scripts/review.py excerpt.mp4 --out work/detail --start 385 --cuts 385,419,480,512
```

Read `review.json`, then open `overview.jpg` and any `events.jpg` listed in this run's output. The overview samples up to 12 evenly spaced frames including the endpoints. Each event row shows the preceding frame, the start of the event and the frame immediately after it ends. The JSON lists the exact row order, time in seconds relative to the movie start, and absolute frame labels. A row at the film boundary repeats that endpoint.

For a closer look, import from the scripts directory and specify exact frames in any order. The first frame of the file is numbered `start`. Use constant-frame-rate renders for accurate seeking.

```python
from pathlib import Path
from review import sheet

jpeg = sheet("excerpt.mp4", [433, 434, 435, 436, 437, 438], start=385, width=384, columns=3)
Path("impact.jpg").write_bytes(jpeg)
```

The scanner streams every image at 40 × 24 luminance samples. It counts near-black frames, including single-frame flashes, and nearly still runs of about 0.75 seconds or longer. It compares each frame with its predecessor and a rolling baseline to find sharp changes. Reports retain up to 120 strongest events per type. Sheets accept 1–60 frames per call and tile widths of 96–1280 pixels within a 28-megapixel total.

Treat these flags as review cues. Intentional fades, fast pans, sparks and held poses can trigger them. Low-contrast cuts and small movements may pass unnoticed. Inspect important contacts, endpoints and transitions separately at normal speed with sound, then at half speed. Check limb trajectories, screen direction, weapon visibility, and whether each cut supports the musical phrase. If something jumps, compare adjacent frames in a fixed wide view before changing the animation. Recheck the corrected scene in the full edit.
