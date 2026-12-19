# Working with the Mac off

Start in a Codex Cloud chat with access to this repository, or give the cloud chat the source ZIP and ask it to extract it into its own workspace and read AGENTS.md. An existing local conversation stays on the Mac. Closing the Mac is safe for a job only after a separate cloud task is running with all inputs available there. This package does not connect an account, purchase compute, or transfer a local chat.

## One-time setup

Use a private cloud environment with the repository checked out. The source bundle works without a GitHub login in the worker. For a reusable installation prepare an Ubuntu 24.04 x86-64 environment with Python 3.11 or later. From the checkout run the following in an authorized setup session.

```sh
bash cloud/setup-linux.sh --system-packages
```

This uses the Ubuntu package repositories and downloads a pinned Blender 5.2.2 build from [Blender](https://download.blender.org/release/Blender5.2/) with a SHA-256 check. Without the flag it expects the system packages to exist. It installs Blender under .runtime inside the workspace. If the environment disallows installation, use a prepared worker with the required packages. Keep the prepared runtime in the saved environment or repeat the setup on a fresh machine. With Blender already installed, set BLENDER_BIN to its absolute path. The default is software rendering through Mesa and a private virtual display, which can be slow. For a properly equipped Linux GPU worker set LIBGL_ALWAYS_SOFTWARE=0 and supply the appropriate driver and display. Give different rendering configurations separate BLENDER_DIRECTOR_RENDER_ID values.

## One prompt in the cloud

The user describes the film. The model creates the plan and trusted stage scripts, uses the toolkit, inspects the renders and handles revisions. No separate prompt builder, API key or local companion is required. Use `blender-director/scripts` as the script directory in the [production guide](production.md). Set shot durations for the available worker. Long projects benefit from independent short shots and consistent global offsets.

If the request starts on the Mac and the user wants cloud execution, the model can use `scripts/submit.py` with the Codex CLI. Only target a confirmed private Blender Director environment. Supply its ID via --env or BLENDER_DIRECTOR_CLOUD_ENV and the user's text brief via standard input. This sends a single prompt and uses the remote main branch. It never copies local files, unsaved changes or attachments. For a brief that depends on local assets, arrange the authorized transfer first. Only report a handoff after checking the returned task. If the CLI cannot see the environment, use a cloud chat with the source ZIP.

Save work to the same persistent folder across attempts. Use project-relative names, pack external files into scenes where practical and declare all linked files and imported helpers in assets. Audio generated on macOS must be packed or included with the project. The macOS speech example requires those stems on Linux. Do not run unreviewed scripts from an uploaded archive.

```sh
# Run from repository root after authoring the film.
bash cloud/start.sh productions/film --width 640 --max-shots 1
bash cloud/start.sh productions/film --width 640
bash cloud/start.sh productions/film --final
```

Review a representative difficult shot before committing to a long render. The default draft and final use independent caches. The same invocation resumes remaining work. Use --minutes 45 for a soft stop between shots or --max-shots 6 to budget new shots per batch. A paused batch needs another invocation. The job checks disk space before each new shot. --reserve-mib sets the reserve. --keep-frames retains intermediate images after encoding. --no-archive saves space on long projects. On macOS the equivalent entry point is `python3 blender-director/scripts/job.py productions/film --final`.

- `progress/<mode>/status.json` records completed shots, last phase, disk space, new frame timings and an estimate. The estimate assumes similar shot complexity. An interruption may leave the last recorded phase visible until the next invocation.
- Keep `film.json`, stage code, assets, `scenes/`, `cache/` and the progress folder together. Include hidden frame journals if moving a project between workers. Use the same renderer and toolkit to maximize reuse. Changed contents can invalidate a shot even if its name is unchanged.
- `deliveries/<mode>-<revision>/` contains film.mp4, review.json, overview.jpg and, by default, project.zip with the editable sources. The source archive omits render caches. To resume on a different worker preserve the full project separately. Back up the workspace before the hosting service expires it.
- The review scan flags potential jumps, freezes and black frames. Inspect those in context and check the acting, contacts and audio before delivery. An exported file still needs creative review.

## Development

The private repository's manual Blender integration workflow is only for testing the application on an isolated Linux runner. It runs unit tests, renders a tiny two-shot fixture, moves the cache, checks motion and audio, and retains the test evidence for three days. It has no automatic push, pull request, or schedule trigger. Use a dedicated workspace for film production.
