# Blender Director

Turn a film idea into an editable Blender project with the AI you already use. It works with any app that supports MCP and as a skill for coding agents. The model writes the scene, directs the performance and reviews the result. Blender renders the shots on your computer, and FFmpeg assembles and checks the movie.

## Just describe the film

[Connect your AI](#setup), then open a chat. Describe the animation in your own words.

> Make a 15-second clay animation in Blender. A lighthouse keeper hears a knock, opens the door and finds a soaked seabird carrying a letter. Let the surprise show on the keeper's face. Add rain and footsteps, review the animation and deliver the film and editable project.

Entirely nonhuman scenes work the same way.

> Animate a tiny delivery robot rolling across a neon greenhouse. Its wheels catch on a hose, the parcel wobbles, then the suspension settles. Cut to a close-up of the parcel. Keep the music unchanged.

The model can select Blender Director automatically. If it does not, mention it by name in your prompt. You can give feedback in the same chat.

Keep your computer awake while Blender renders. For longer films, the local runner [saves progress between shots](blender-director/references/production.md#resuming-long-renders). You can pick up later in the same project folder and reuse completed shots.

## How the model finds movement

Describe the scene in the chat. For example, “Make a clay robot struggle to catch a heavy parcel, then regain its balance.” The model identifies what to study, searches YouTube for useful movement and checks playback when available. It can use a person's weight shift for the catch, a spring for the robot's suspension and an independent reference for the parcel. You can also supply your own clips or ask for an offline project.

The chat can search the web and verify public YouTube links without an API key. The optional standalone search uses an existing `YOUTUBE_API_KEY` if configured. Without one, it returns a query for the model to run. YouTube studies stay in the player. The model maps observed events to the shot, adjusts poses to the subject and compares the muted draft with the reference. Metadata alone cannot establish movement. If playback is unavailable, the model should report what it could inspect.

For permitted local video, the model can track selected landmarks, transfer their visible movement into Blender and align clips for comparison. It supplies the starting landmarks, depth, grip, orientation and physical constraints. A single view gives only a partial description of a 3D action. Public searches send generic action terms or video identifiers. Tracking, staging and rendering run locally.

## What it includes

- **Performers.** A skinned, clothed stylized actor, two-bone IK, foot locking, motion transfer for compatible rigs, grasping, hand poses, eye direction and nine facial controls. The dialogue example includes a second character.
- **Acting.** Coordinate gaze, expressions and speech with the head, shoulders, spine and hips. Layer seven body reactions into a take. Check that the intended parts move in the intended direction while contact points stay planted.
- **Impacts and recovery.** Use an impulse, mass, frequency and damping to animate a sprung part. Measure movement on any named point, object or bone. Direct creatures and machines with their own controls.
- **Art direction.** Compose around multiple subjects and their motion extremes. Set focus, adjust light direction and balance key, fill and rim lights. Choose cinematic, clay, cel, ink, neon or custom styling.
- **Camera checks.** Compare what appears to touch on screen with measured 3D separation. Check subject size, crops and distracting alignments across cameras and cuts. Inspect actual footage for occlusion and readability.
- **Sound.** Check levels and event timing on aligned audio tracks. Make selective changes to unlocked tracks in a new mix while preserving protected music.
- **Long productions.** Share assets, plan by frame and resume between shots. The runner checks for missing or damaged frames and automatically retries just those frames up to twice. Model context and machine time still matter. Long films can require multiple sessions.

## Independent review

Whenever the chat supports agents, Blender Director requires independent review for every animation, including short previews and revisions. You can describe the film without asking for reviewers separately.

The lead assigns three reviewers when possible. They check motion and performance, cinematography and continuity, and editing and sound. Fewer reviewers can cover the same three areas. Reviewers first judge movement muted, then compare it with the motion study and assess the intended soundtrack. They inspect the draft before final rendering, check the export and verify fixes in context. The lead reports what was reviewed and any remaining issues.

If agents are unavailable, the lead performs the three checks and tells you it reviewed the footage alone. Running the Python scripts directly produces automated checks only. The chat coordinates reviewers.

## Files

| Location | Purpose |
|---|---|
| [SKILL.md](blender-director/SKILL.md) | Instructions Codex follows when selected |
| [Production guide](blender-director/references/production.md) | Planning, staging, rendering and resume commands |
| [Making films through MCP](blender-director/references/mcp.md) | Workflow for AI apps without shell access |
| [Review procedure](blender-director/references/review.md) | Independent reviews, frame-specific findings and verification |
| [Finding references](blender-director/references/finding.md) | YouTube discovery, local libraries and optional Wikimedia Commons studies |
| [Directing from motion studies](blender-director/references/reference-motion.md) | Observed events, pose transfer and timing checks on saved scenes |
| [Tracking](blender-director/references/tracking.md) | Follow visible landmarks in permitted local clips |
| [Playback comparison](blender-director/references/compare-clips.md) | Align a draft and a local study at the same action |
| [Acting](blender-director/references/acting.md) | Facial performance, shoulder motion and speech |
| [Performance cues](blender-director/references/acting-detail.md) | Reactions, gestures and movement across cuts |
| [Whole-body motion and impacts](blender-director/references/performance.md) | Acting beats, pinned hands, recoil and recovery |
| [Movement](blender-director/references/motion.md) | Motion capture, foot plants and checks |
| [Looks](blender-director/references/looks.md) | Lighting, shading, cameras and tracking |
| [Composition](blender-director/references/composition.md) | Camera spacing, apparent contact and subject prominence |
| [Sound balance](blender-director/references/balance.md) | Cue timing, levels, protected tracks and mixing |
| [Until Monday](examples/until-monday) | Five shots, two actors, four lines and a reaction |
| [Spinning top](examples/spinning-top) | Two independent shots with different looks |
| [Tests](tests) | Local timing, performance and cache checks |

## Setup

Install [Blender 5.2](https://www.blender.org/download/), [FFmpeg](https://ffmpeg.org/download.html) with FFprobe, H.264 and AAC support, and [uv](https://docs.astral.sh/uv/getting-started/installation/). uv downloads and runs the server for you, with a suitable Python.

### Ask your AI to do it

An AI that can use a terminal, such as Claude Code, Codex, Cursor or Gemini CLI, can set this up itself. Say:

> Set up the MCP server from https://github.com/thecrazybuilder/blender-director

### Or add it yourself

This works with apps that can start a local MCP server, including Claude Desktop, Claude Code, Cursor, VS Code, Codex, Gemini CLI and LM Studio. Add this to the app's MCP settings and restart it. There is nothing to edit.

```json
{
  "mcpServers": {
    "blender-director": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/thecrazybuilder/blender-director", "blender-director", "~/Films", "--produce"]
    }
  }
}
```

VS Code names the outer section `servers` instead of `mcpServers`. Claude Code and Codex can add it from a terminal:

```sh
claude mcp add blender-director -- uvx --from git+https://github.com/thecrazybuilder/blender-director blender-director ~/Films --produce
```

```sh
codex mcp add blender_director -- uvx --from git+https://github.com/thecrazybuilder/blender-director blender-director ~/Films --produce
```

Films are saved in `~/Films`, which you can change. If a desktop app cannot find `uvx`, replace it with the full path shown by `which uvx`, or `where uvx` on Windows.

### Instructions for an AI setting this up

1. Check for `blender`, `ffmpeg`, `ffprobe` and `uvx`. On macOS, Blender can also be at `/Applications/Blender.app`. Ask the user before installing anything that is missing.
2. Tell the user that `--produce` lets the AI run Python code on their computer, and ask whether they want it. Without it the server is read-only.
3. Add the entry above to the MCP settings of the app the user is using. Keep their existing entries.
4. If Blender is installed somewhere else, set `BLENDER_BIN` to its program in the entry's `env`.
5. Ask the user to restart the app, then call `check_setup` and `read_guide`.

### Without uv

Download this repository and use Python 3.11 or newer. This prints settings with the correct paths for your computer:

```sh
python3 blender-director/scripts/companion.py ~/Films --produce --config
```

### Using it

Ask for a film in your own words. The AI reads its instructions through the server, so it needs no skill, shell or file access. Ask it to run `check_setup` if something seems wrong. If Blender is not found, set `BLENDER_BIN` to the Blender program in the entry's `env`.

`--produce` lets the AI write Python stage code in that folder and run it in Blender. That code has the same access to your computer as you do, so keep your app's approval prompts on and review the code. Leave out `--produce` for a read-only server that can only inspect and review.

AI websites cannot start programs on your computer, so they cannot use this directly. Use a desktop app, editor or command-line tool instead.

### AI agents with a terminal

Agents that can run commands can use the scripts directly, including the tracking, comparison and sound tools that are not available through MCP. Either open this repository in the agent, which reads `AGENTS.md`, or copy the `blender-director` folder to your agent's skills folder. Codex uses `~/.codex/skills` and Claude Code uses `~/.claude/skills`. This installs a new copy if one is absent:

```sh
SKILLS="$HOME/.claude/skills"
mkdir -p "$SKILLS"
test ! -e "$SKILLS/blender-director" && cp -R blender-director "$SKILLS/"
```

## Scope of the tests

Run the local unit checks from the repository root with `python3 -m unittest discover -s tests -v`. The separate, optional `python3 tests/integration.py` check renders a two-shot example with Blender and writes the movie and review files to a new `test-results/` directory. If that directory already exists, move it aside before running the check.

The optional `python3 tests/mcp_integration.py` check plans, fixes, renders and exports a small film with real Blender using only MCP messages.

The optional `python3 tests/blender_batch.py` check builds several shots that share a helper.

These background checks use temporary scenes and skip rendering. The first tests a 140-frame actor performance. The second checks unrigged and mechanical objects, a person, framing and five lighting presets. The third checks an actor receiving a parcel and a retimed control against two motion studies.

```sh
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/test_performance.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_checks.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_references.py
```

An hour-long export assembled and fully decoded 360 small, pre-encoded 10-second test segments with one continuous stereo track. Video and audio each lasted 3,600 seconds and the film contained 86,400 frames at 24 fps. That test covers assembly and timing. Rendering 86,400 unique 3D frames at delivery resolution takes substantially more compute.

The shot reuse test changed only the second camera angle on a 12-frame film. The first six frames and their source files stayed identical. The motion test transferred a performance between two matching skeletons with different bone names, then corrected 10 mm of foot slide to under 0.001 mm on the test rig. Motion transfer on unrelated proportions and control rigs requires calibration and visual review.

## Working safely

Stage modules are ordinary Python programs with local file access. Run only code you have reviewed. Work on copies of source projects. Keep credentials, private source clips, caches and personal project files outside version control.

## License

[MIT](LICENSE). Films you make are yours.
