# Blender Director

A Codex skill for turning a film brief into an editable Blender production on macOS or a Linux cloud worker. The model writes the scene, directs the performance and reviews the result. Blender builds and renders the 3D shots. FFmpeg assembles and checks the movie.

## Work with the Mac off

Start a **Codex Cloud** task with this private repository or attach the source ZIP to a cloud chat. Ask it to read AGENTS.md and describe the film. The cloud computer needs Blender and FFmpeg, and the [setup guide](blender-director/references/cloud.md) includes the installer. Wait until the remote task is running with all inputs available before turning off the Mac.

The production runner saves completed shots and progress, resumes interrupted batches, and packages an editable project and review sheet with the movie. Long renders can span multiple sessions. Retain the project in persistent storage between sessions. The optional GitHub Actions workflow runs a development check only when manually requested.

## Just describe the film

In a Codex conversation with access to Blender, try this prompt.

> Make a 15-second clay animation in Blender. A lighthouse keeper hears a knock, opens the door and finds a soaked seabird carrying a letter. Let the surprise show on the keeper's face. Add rain and footsteps, review the animation and deliver the film and editable project.

The installed skill allows automatic selection. No form, app window or special prefix is required. If selection is ambiguous, mention `$blender-director`. A cloud chat uses its own copy of the toolkit.

## What it includes

- **Performers.** A skinned, clothed stylized actor, two-bone IK, foot locking, motion transfer for compatible rigs, grasping, hand poses, eye direction and nine facial controls. The dialogue example includes a second character.
- **Acting.** Separate lower-spine, chest and shoulder channels. Time eye movements, reactions and mouth shapes against an isolated voice track. Voice energy drives jaw movement. Consonants and vowels benefit from hand-timed shapes.
- **Art direction.** Cinematic, clay, cel, ink and neon presets, with support for custom sets, characters, shading and camera direction.
- **Long productions.** Shared assets, frame-accurate plans, resumable image sequences, shot caches, an uninterrupted soundtrack and full export checks. Model context and machine time still matter. Long films can require multiple sessions.
- **Review.** Check planted feet, hand contacts, frame visibility and selected mesh intersections. Inspect frame-numbered sheets for cuts, long holds and black frames. Visual judgment remains part of the work.

## Files

| Location | Purpose |
|---|---|
| [SKILL.md](blender-director/SKILL.md) | Instructions Codex follows when selected |
| [Production guide](blender-director/references/production.md) | Planning, staging, rendering and resume commands |
| [Acting](blender-director/references/acting.md) | Facial performance, shoulder motion and speech |
| [Performance cues](blender-director/references/acting-detail.md) | Reactions, gestures and movement across cuts |
| [Cloud workflow](blender-director/references/cloud.md) | Linux setup, checkpoints, review and delivery |
| [Movement](blender-director/references/motion.md) | Motion capture, foot plants and checks |
| [Looks](blender-director/references/looks.md) | Lighting, shading, cameras and tracking |
| [Until Monday](examples/until-monday) | Five shots, two actors, four lines and a reaction |
| [Spinning top](examples/spinning-top) | Two independent shots with different looks |
| [Tests](tests) | Timing and cache regression checks |

## Setup on another Mac

Use Blender 5.2, Python 3.11 or newer, FFmpeg and FFprobe with H.264 and AAC support. Use a fresh folder for the skill. Review existing files before replacing a previous installation. From the repository root, the following installs a new copy if one is absent.

```sh
mkdir -p "$HOME/.codex/skills"
test ! -e "$HOME/.codex/skills/blender-director" && cp -R blender-director "$HOME/.codex/skills/"
```

The optional local MCP companion exposes five read-only tools. These estimate film size, read plans, inspect saved animation, retrieve numbered frames and inspect video metadata. The following registers the companion and limits its file arguments to Documents/Codex. Only inspect trusted files. Change the last path if your Blender projects live elsewhere.

```sh
codex mcp add blender_director -- "$(command -v python3)" -I "$HOME/.codex/skills/blender-director/scripts/companion.py" "$HOME/Documents/Codex"
```

Start a fresh chat after installation. Use `codex mcp remove blender_director` to remove only the companion. The skill works via its scripts on its own. The companion runs over local standard input and output, without a listening network port.

## Scope of the tests

An hour-long export assembled and fully decoded 360 small, pre-encoded 10-second test segments with one continuous stereo track. Video and audio each lasted 3,600 seconds and the film contained 86,400 frames at 24 fps. That test covers assembly and timing. Rendering 86,400 unique 3D frames at delivery resolution takes substantially more compute.

The shot reuse test changed only the second camera angle on a 12-frame film. The first six frames and their source files stayed identical. The motion test transferred a performance between two matching skeletons with different bone names, then corrected 10 mm of foot slide to under 0.001 mm on the test rig. Motion transfer on unrelated proportions and control rigs requires calibration and visual review.

## Working safely

Stage modules are ordinary Python programs with local file access. Run only code you have reviewed. Work on copies of source projects. Keep credentials, private source clips, caches and personal project files outside version control.
