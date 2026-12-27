# Contributing

## Layout

| Path | Contents |
|---|---|
| `blender-director/SKILL.md` | Direction and review standards for the AI |
| `blender-director/references/` | Guides, also served through MCP |
| `blender-director/scripts/` | MCP server, render runner and Blender modules |
| `examples/` | Complete films to build |
| `tests/` | Unit tests and checks with real Blender |

`companion.py` is the MCP server and `studio.py` holds its production tools. `director.py` plans, builds and assembles films. `job.py` runs long renders. `media.py` finds FFmpeg and reads video details. The server's only dependency is `imageio-ffmpeg`, which supplies FFmpeg. Everything else is Python's standard library.

## Tests

The unit tests need Python 3.11 or newer and either FFmpeg or `imageio-ffmpeg`:

```sh
python3 -m unittest discover -s tests
```

These checks need Blender 5.2 or newer and do not render. `blender_people.py` downloads about 60 MB the first time:

```sh
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/test_performance.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_checks.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_references.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_realistic.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_rigs.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_characters.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_autorig.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_people.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_studio_cast.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_moves.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_fabric.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_plants.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_faces.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_fur.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_anatomy.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_cartoon.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_settle.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_climb.py
python3 tests/blender_batch.py
```

These render small films with Blender:

```sh
python3 tests/integration.py
python3 tests/mcp_integration.py
```

`integration.py` writes to a new `test-results/` folder. Move an existing one aside first.

Assembly has also been tested with an hour-long film of 360 pre-encoded segments and 86,400 frames. Motion transfer has been tested between matching skeletons. Other proportions and control rigs need calibration and visual review.

## Guidelines

- Stage modules are ordinary Python with local file access. Run only code you have reviewed.
- Keep credentials, private clips, renders and personal projects out of Git.
- Changing `stage_runner.py` or a module that stages import makes existing films rebuild once.
