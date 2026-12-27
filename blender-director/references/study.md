# Take a reference clip apart

Use this when the user gives a clip to recreate, to match in style, or to continue. It measures what a viewer feels but cannot name: where the cuts are, how the camera moves, how dark and how warm each shot is, how much moves and where the sound hits. Use only clips the user may use, and keep them out of Git and out of the finished film.

## Before you build

With MCP use `study_clip`. In read-only mode, it returns the shot data and a `plan` object you can use as `film.json`. Both study tools return up to four contact sheets inline. Read-only replies give the total in `sheet_count`. If there are more sheets, study a shorter section with `start` and `seconds`.

With `--produce`, each call saves all the files in a fresh folder beside the clip or draft and returns their paths. Existing studies stay intact. On the command line, choose a fresh `--out` folder yourself. `D` is this skill's scripts folder.

```sh
python3 "$D/study.py" clip reference.mp4 --out work/study --start 12 --seconds 30
```

1. Look at every `shots-N.jpg`. Each row is one shot from its first to its last frame. Quick montages can fool the cut finder. If a row shows two shots or two rows show one, run it again with `--add 121,300` for frames where a shot begins or `--drop 90` for one that is none, and give the same to `compare`. Sheets of dark clips are brightened. Write one line per shot: who does what, the size of the subject in the picture, the camera height, the light direction and what the viewer should feel.
2. Use the returned plan or copy `plan.json` to `film.json`. It holds every shot with the exact number of frames, so the edit matches from the start, with its [fades and dissolves](looks.md#grade). Fill in the style and the actions.
3. Check these fields for each shot in the reply or `study.json`.
   - `begins`: start, cut, dissolve, black or from black, with `fade_in_seconds`, `fade_out_seconds` and `dissolve_seconds`.
   - `camera`: how far the picture travels over the whole shot. `right` and `up` count in picture widths, and `closer` is the change in size, so .2 means 20% larger. The `note` says it in words. `path` holds the same move about every half second. Give it to [`looks.travel`](looks.md#framing) to repeat the move.
   - `brightness`, `shadows` and `highlights` from 0 to 100, `warmth` below 0 for cool and above 0 for warm, `colorfulness`, and the main `colors` with their share of the picture.
   - `motion`: how much the picture changes, and `most_motion_at` for the peak. `loudness_db` for the shot, `sound_hits` for sudden sounds in seconds, and `loudness_each_second` for the rise and fall of the whole track.
4. For a close look at fast action, use [frame sheets](review.md) of that shot.

Build every shot in blocks first: correct length, camera, subject size and main movement. [Look at a few frames](production.md#look-at-a-few-frames-first) beside the clip after each change. Render the whole film small, compare, and only then add models and light.

## After each draft

With MCP use `compare_with_clip`.

```sh
python3 "$D/study.py" compare reference.mp4 out/draft.mp4 --out work/compare-01 --start 12 --seconds 30
```

The sheets show the reference (R) above your draft (D) at the same moments. If the draft ends early, the remaining draft cells are blank. Each shot reports `missing_seconds` and earns points only for the time covered.

The reply or `compare.json` gives a likeness from 0 to 100 for each shot, explains what differs and lists the weakest shots in `fix_first`. Check cut timing first, then camera and subject size, movement, light and color, and detail.

When framing and light are right, give the shots the colors of the clip. With MCP use `grade_like_clip`, then `start_render` again.

```sh
python3 "$D/grade.py" match work/film reference.mp4 --start 12 --width 640
python3 "$D/job.py" work/film --width 640
```

It measures each rendered shot against the same moment and stores a [grade](looks.md#grade) in film.json. Nothing renders again. A grade cannot repair a light from the wrong side or a wrong frame. After changing a shot's light, match it again. Add `--together --ids s010,s020` for shots of one place that should share a single grade, so that nothing jumps at the cut, and `--final` once the final render is done.

The number compares timing, layout, light, color and movement. It does not hear the sound or understand the story, so a high value can still hide a wrong pose or expression. Always look at the sheets, and have [independent reviewers](review.md) watch both clips. To judge one movement at speed, use [a side-by-side clip](compare-clips.md).
