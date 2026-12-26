# Reviewing a render

## Assign independent reviewers

The lead must use independent agents whenever available. Keep review separate from authorship. If production agents occupy all slots, finish their assignments and free capacity for a fresh reviewer. If a reviewer fails or cannot access the media, fix the handoff or reassign the work. A pending assignment does not count as a completed review.

Give each reviewer the original brief, intended style, exact local cut or preview path, revision, frame rate, shot ranges and any protected assets. Have them form their own judgment before sharing other reviewers' conclusions. Use three parallel reviewers when possible, two with combined roles or one independent agent covering all three passes.

| Pass | What to look for |
|---|---|
| Motion and performance | Check the path, weight, contact, lag and recovery of moving parts. For people check gaze, expression, hips, shoulders, balance and reactions during silence. For creatures, vehicles and props judge movement by anatomy, support, material and intended style. |
| Cinematography and continuity | Identify what draws attention first. Check lighting, camera motion, silhouettes, screen direction, false contacts and consistency of identity, position and action across cuts. Look for distracting background edges at thumbnail size. |
| Editing and sound | Check cut timing, readability, unintended holds or flashes, dialogue sync, effects and music levels around each event. Respect intentional silence and protected tracks. |

First judge the action muted at its intended speed. Ask each reviewer what initiated it, which part carried the load, and whether the reaction and settling make sense. For abstract work, judge the intended rhythm, changes of shape and visual hierarchy. Make sure the picture alone communicates the important events. A sound cue can hide a weak impact or an unclear release.

Next compare the reference passage with the draft. Use [a silent aligned pair](compare-clips.md) for permitted local clips, or revisit the relevant YouTube segment in the player and compare the same events using [the timing guide](reference-motion.md). Respect intentional changes of style, time and scale. Check the complete edit with sound where present. Inspect suspect frames and their neighbors. For each issue, return the shot, frame range or timecode, visible or audible evidence, impact and smallest useful correction. If a pass is clean, state which footage was inspected. Distinguish playback from sampled frames and flag missing media or audio access.

## Resolve findings

- For a new production, review a timed draft before the final render. Check the actual export for changes in motion, appearance, edit and sound before delivery. For preview-only or review-only requests, stay within that scope.
- The lead checks each finding against the brief. Re-render only affected material when corrections are in scope. Send the updated cut to the relevant independent reviewers for verification, including adjacent shots and any downstream timing changes. Reuse prior findings only for unchanged footage and context.
- For long films, review each sequence and the joins. Record the revision, reviewed ranges, reviewer roles, findings, decisions and rechecks in the existing project notes so another session can resume. Report any remaining gaps. If agents are unavailable, do the same passes yourself and disclose that limitation.

## Inspect the footage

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

For films made with `job.py`, `review.json` also lists `faults` found in the scenes: hidden, blurred or dark faces, cropped heads, floating feet, motionless people and burnt-out areas.

Treat these flags as review cues. Intentional fades, fast pans, sparks and held poses can trigger them. Low-contrast cuts and small movements may pass unnoticed. Inspect important contacts, endpoints and transitions separately at normal speed with sound, then at half speed. If something jumps, compare adjacent frames in a fixed wide view before changing the animation.

Use [landmark travel](motion.md#direction-and-travel) and [camera spacing](composition.md) to investigate whether an issue comes from movement or projection. Listen to individual tracks and the full mix when reviewing [sound timing and balance](balance.md). Recheck each correction in the full edit.
