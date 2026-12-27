# Production workflow

Use Python 3.11+, Blender 5.2 or newer and FFmpeg. The MCP server brings its own FFmpeg. For the scripts alone, install FFmpeg or run `python3 -m pip install imageio-ffmpeg`. Blender Director checks BLENDER_BIN and PATH, then the standard install location on macOS and Windows. Background Blender may need permission to use the GPU outside a sandbox. It uses --factory-startup and --disable-autoexec. Work with baked motion in saved files. Use Blender's Python to execute your own trusted stage code. Never run unreviewed scene scripts.

## Quick start

Run these from the project directory. Point D at this skill's scripts folder. The path shown is for Codex. Claude Code uses `~/.claude/skills`.

```sh
D="$HOME/.codex/skills/blender-director/scripts"
python3 "$D/director.py" init work/film --title "Title" --seconds 36 --shot 9 --fps 24 --style cel
```

This writes a timing plan. Edit film.json and supply work/film/stage.py. Replace default shot lengths with motivated cuts. Use existing .blend files through the blend field instead when appropriate. For the included five-second walk, turn and wave demonstration, these two commands are complete on their own.

```sh
python3 "$D/director.py" init work/wave --example --style clay
python3 "$D/director.py" run work/wave --width 640 --output work/wave.mp4
```

A stage module defines `build(scene, shot, film)`. The runner provides an empty scene, local frame range starting at 1 by default, resolution, timing and shot marker. Create the cast, props, environment and action in that scene. The following is a minimal executable blocking example. See scripts/example.py for a complete set.

```python
import actors, looks, bpy
def build(scene, shot, film):
    lead=actors.Human('Mae',scene,palette=film['continuity'].get('palette'))
    for f in range(scene.frame_start,scene.frame_end+1):
        t=(shot['offset'] + f - scene.frame_start)/film['fps']
        pose=actors.walk((-1.25,.45,0),(.15,-.1,0),min(1,t/2.6),steps=5,end_yaw=0)
        pose['look']=(.3,-4,1.65)
        lead.pose(f,**pose)
    lead.finish()
    bpy.ops.mesh.primitive_plane_add(size=50)
    looks.camera(scene,azimuth=0,height=2.65)
    looks.apply(scene,shot['style'])
```

The stage gets the film-wide keys except shots. Each shot has an id, frames, style, start, zero-based global frame offset, plus any authored fields. `offset` and the film `title` are supplied only when the code mentions them by name. For a continuous action use the global time shown above. Default styles require an explicit call to looks.apply. With style custom, create lighting, materials and world directly. For sound, `sound.cue(scene, path, frame, channel=1, gain=1, pack=True)` adds audio to the sequencer. `sound.phrase(path, seconds, notes)` synthesizes short stereo cues from tuples of start seconds, MIDI key, decay seconds, strength and pan from −1 to 1. Use separate audio tracks for recurring dialogue, effects and score.

When separate sound tracks are available, [check event levels and sync](balance.md) against the timeline. Keep protected music locked. If the chosen full-length `mix` includes music, omit the separate `score` field to avoid doubling it. Keep both the original stems and the mix plan.

Keep motion studies in the local work area, separate from the delivery. List any derived control data required to rebuild the scene in the appropriate shot's `assets`. Reference paths are relative to the film root. Archive only the approved production inputs. See [directing from motion studies](reference-motion.md) for an example and [reference discovery](finding.md) for source notes.

## Look at a few frames first

```sh
python3 "$D/trial.py" work/film                                          # First, middle and last frame of every shot
python3 "$D/trial.py" work/film --ids s040 --at 12,30,41                 # Chosen frames, in seconds instead of minutes
python3 "$D/trial.py" work/film --ids s040 --final --beside clip.mp4     # Final light, with the same moments of a clip above
```

Look at a trial after every change to stage code, and render a whole shot only when its frames are right. It also measures how long the film will take. When it advises Cycles, which is often faster on a computer without a graphics card, set `"engine": "cycles"` in film.json. Cel and ink need Eevee.

The answer also lists `faults` a viewer would notice first: a face that is hidden, blurred or too dark, a cropped head, something that seems to grow out of a head, a head that melts into the background, feet above or below the ground, a person who never moves, burnt-out white areas and flat light. Correct them or decide that they belong to the story, then look at the shot again. `job.py` repeats these checks on the whole film and prints them as `LOOK AT` lines. To run them alone, use `faults.py work/film --ids s040`. They miss a lot, such as a weak pose or a wrong expression, so an empty list does not replace looking.

For more than a few shots, give each its own `script`, such as `"script": "s040.py"`, and keep the shared cast and set in a helper that they import. Then a change to one shot rebuilds only that shot. Do not edit files of a film while it renders.

## Plan and cache

- Use distinct stable shot IDs, for example s010b. Order in the shots array is the edit. For a 60-minute plan use --seconds 3600 --shot 10 --fps 24. This creates 360 editable placeholders covering 86,400 frames in 60 groups. Only production of the planned scenes yields the film. Include a real story breakdown, cast sheets, continuity, blocking, sample shots and sequence reviews. A planning pass does not generate content.
- Assets saved with polyhaven.py do not need to be declared. A shot rebuilds when an asset named in its stage code changes, and all of them are packed into project.zip. See [realistic sets](looks.md#realistic-sets).
- Global fields include title, width, height, integer fps (1–120), style, engine (`eevee` or `cycles`), continuity, assets and shots. Set the dimensions to even numbers. Paths are relative to film.json. Give helpers names that differ from the modules in scripts/. Python helpers that a stage imports are found and packed by themselves. List pictures, linked models and other files in `assets`. When a listed file changes, every shot it belongs to renders again, so list a file that one shot uses in the `assets` of that shot, not of the film. Keep simulation caches baked and include their files as dependencies. Undeclared external changes can leave stale results.
- Each shot can have its own script filename (default stage.py), sequence, action, style, assets, local start, and arbitrary stage-specific data. For pre-authored shots use e.g. `{"id":"s040","blend":"source/take.blend","start":49,"frames":72}`. The saved scene supplies the actual style and fps. This mode does not call stage.py. Match resolution and frame rate across inputs. For stills with deliberate holds maintain exact frame counts.
- Shot audio defaults to the scene mix. Set mute to true or supply audio as a full-scene replacement aligned to that scene's first frame. Global mix replaces all shot audio. Global score plays continuously above the selected audio, starting at time zero. Pre-balance the stems. End padding or trimming matches film duration. Use a full-length WAV or FLAC for continuous dialogue or music. A short score will leave silence after it ends.
- Choose an unchanged resolution and mode when resuming. Keep the same IDs. Unchanged builds and verified movies are reused. Each change uses a new media cache path. Changing a shot's length moves the later ones. Those rebuild only if their stage code, or a helper it could import, uses `offset`. The film `title` works the same way. Keep completed sources under versioned project paths. Back up the plan and generated takes before creative revisions. To preserve a hand-edited generated file, move it to source/ and set that shot's blend path. Avoid concurrent jobs on the same shot.
- For long work, time one representative shot and estimate remaining frames × measured seconds per frame. Recheck free storage between sequences. Use --purge-frames on render to discard only the matching intermediate PNG files once that shot decodes successfully. Keep all movie, mix, .json and project files to permit resume. A one-hour 24 fps project at 1 second per frame needs roughly 24 hours of rendering. Use that calculation with measured times instead of promising a deadline.

## Resuming long renders

Use `job.py` for a local production that may span several sessions. Put all inputs inside the film folder and declare textures, models and linked files in `assets`. The runner requires project-relative paths and rejects symlinks. Start with one new draft shot, review it, then continue the draft. Complete the [required review](review.md) of the timed draft before starting the final render.

```sh
python3 "$D/job.py" work/film --width 640 --max-shots 1
python3 "$D/job.py" work/film --width 640
python3 "$D/job.py" work/film --final
```

`job.py` keeps a Mac or Windows computer awake while it renders. A closed laptop can still sleep, and Linux needs automatic sleep turned off. To stop at once, end `job.py`. Its Blender ends too, after the frame it is working on. Several shots are made at once when the computer has the memory and the processor for it. Change that with `--at-once 1`. Use `--ids s020,s050` to make only these shots without putting the movie together. To stop between shots, use `--max-shots 6` for up to six new shots or `--minutes 45` for a soft time limit. Each run checks free disk space before starting a new shot. Set `--reserve-mib` to change the 512 MiB reserve.

- **Resume** by rerunning the command with the same project, mode and width. Keep the entire folder together, including scenes, assets, cache and hidden frame records. The runner rechecks completed shots and skips those it can reuse. Draft and final caches are separate.
- **Check progress** in `progress/<mode>/status.json` under the project folder. It records the last phase, completed shots, free space and a time estimate based on newly rendered frames. The last recorded phase can remain visible after an interruption.
- **Review the delivery** in `deliveries/<mode>-<revision>/`. The `exported` status records file creation. The lead must assign agents whenever available to inspect `film.mp4` before delivery. Use `overview.jpg` and the automated scan in `review.json` to guide inspection. The default `project.zip` includes editable sources and declared inputs. Keep the working folder for its render caches. Use `--no-archive` to skip the ZIP or `--keep-frames` to retain intermediate images.

## Frame recovery

The preview, shot and batch runners check the full requested PNG sequence before encoding and again before publishing the movie. They check the expected size, PNG header and end marker, and compare the file hash to the frame journal. Missing, truncated, replaced or unverified files get regenerated. Verified frames are reused. A repair pass opens the same scene in background Blender. Each attempt encodes in a fresh temporary directory.

The runner allows two additional passes for frame damage. On success, `preview.json` lists any extra passes in `frame_repairs`, with their phase and frame numbers. For persistent damage check the reported frame numbers and storage, keep the cache and rerun the original command. A changed source, a Blender crash or an unrelated encoder error requires separate attention. No repair guesses missing images by duplicating neighboring frames.

## Commands

```sh
python3 "$D/director.py" build work/film --ids s0001
python3 "$D/audit.py" work/film/scenes/s0001.blend --out work/test-01.json
python3 "$D/director.py" render work/film --ids s0001 --width 640
python3 "$D/director.py" status work/film --width 640
python3 "$D/director.py" run work/film --width 640 --output work/edit01.mp4
python3 "$D/review.py" work/edit01.mp4 --out work/notes01 --cuts 1,217,433,649
python3 "$D/director.py" status work/film --final
python3 "$D/director.py" build work/film --sequence seq001
python3 "$D/director.py" render work/film --sequence seq001 --final --purge-frames
python3 "$D/director.py" run work/film --final --purge-frames --output outputs/Film.mp4
```

Use actual cut frames in the review. Only use --force on build or run when rebuilding all selected generated scenes is intentional. After all shots render, assemble can join them without building or rendering. It rejects missing or altered shots, validates frame counts and dimensions and decodes the entire MP4. Give each export a new filename. For an arbitrary scene excerpt outside a plan use `python3 "$D/preview.py" scene.blend --out work/test --range 15 70 --width 640`. Drafts reduce samples and disable motion blur. --final preserves scene sampling. Both modes use opaque 8-bit PNG intermediates and H.264, with stereo AAC when there is sound. Export EXR, alpha or HDR separately when requested.

## MCP server

`companion.py` offers the same workflow to AI apps without shell access. See [making films through MCP](mcp.md). By default it is read-only: guides, motion reference discovery, timing estimates, scene analysis, plan inspection, render progress, video metadata and frame-numbered sheets. With `--produce` it can also create films, write stage code and start or stop `job.py`. Only files under the configured workspace are eligible. Public reference searches require `online=true`. A render started through MCP is an ordinary local job, so the commands above can resume it. No connection to a foreground Blender window is needed. The original Blender MCP add-on is independent.
