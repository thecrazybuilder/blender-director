# Making films through MCP

This is the starting guide for any AI connected to the Blender Director MCP server. You do not need shell or file access. Other guides mention commands such as `job.py` and `director.py`. Use the matching tool below instead.

If `create_film` is not in your tool list, the server is read-only. Ask the user to add `--produce` to its arguments and restart it. Then continue.

## Workflow

1. Call `check_setup`. If something is missing, tell the user how to fix it.
2. Read the `direction` guide. It sets the creative and review standards. Read `studio-cast` whenever the film has a character, because finished characters by professional artists come first. Read `people`, `moves`, `places`, `actors`, `rigging`, `looks`, `motion` or `acting` when the film needs them. To recreate or match a clip, call `study_clip` and read the `study` guide first. The `example` guide is a complete stage file.
3. Call `create_film` with a folder name, length, frame rate, size and style. To continue earlier work, use `list_films` instead.
4. Rewrite `film.json` with `write_project_file` and `replace=true`. Give every shot a stable id, a length in frames and an action. Match shot lengths to the story.
5. Write `stage.py`. It defines `build(scene, shot, film)` and is called once per shot. Start with plain blocks for the sets and props. Get the camera, timing and movement right first, because those decide whether the film works.
6. Call `try_frames` to see a few frames of a shot in seconds. Fix and repeat until pose, framing and light are right. With `beside` it shows a clip above your film. It says when `"engine": "cycles"` in `film.json` would render faster.
7. Call `start_render` with `max_shots=1`. It returns immediately. Call `render_status` with `wait_seconds=45` until `running` is false. If `phase` is `failed`, read `error`, fix the file and start again.
8. Look at the shot with `review_frames`, using the `movie` path from `render_status`. Check the first, middle and last frames, then every frame of fast action. Use `inspect_animation` on the `scene` path to measure contact, foot slip and framing. For your own characters use `check_rig` on the same path and fix any joint that bends badly before you animate further.
9. Call `start_render` again for the full draft. Unchanged shots are reused. Review it, fix it and repeat. Once the movement works, replace the blocks with finished models, then materials and light. Bring in finished characters with `find_characters` and `add_character`, and look at the picture each one comes with. For a realistic film use `find_assets` and `add_asset` for places and objects, `find_people_parts` and `make_person` for people, and read the `looks` and `people` guides.
10. Call `start_render` with `final=true` once the draft is right. Review the export, then give the user the `movie` and `project` paths.

Contact sheets show poses and framing. They do not show rhythm or sound. Say so when you report, and ask the user to watch the draft with sound before the final render. If your app can run separate agents, have one that did not make the film review it. Otherwise say the review was your own.

## A minimal film

`film.json`, with paths relative to the film folder:

```json
{"title": "Drop", "fps": 24, "width": 1280, "height": 720, "style": "clay", "continuity": {}, "assets": [],
 "shots": [{"id": "s010", "frames": 48, "action": "A ball drops and settles"}]}
```

`stage.py`:

```python
import bpy, looks

def build(scene, shot, film):
    bpy.ops.mesh.primitive_plane_add(size=40)
    bpy.ops.mesh.primitive_uv_sphere_add(radius=.4)
    ball = bpy.context.object
    clay = bpy.data.materials.new("Red clay")
    clay.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (.7, .06, .03, 1)
    ball.data.materials.append(clay)
    for frame, z in ((1, 3), (13, .4), (21, 1.3), (29, .4), (35, .7), (41, .4), (48, .4)):
        ball.location.z = z
        ball.keyframe_insert("location", index=2, frame=frame)
    looks.camera(scene, target=(0, 0, 1.4), height=4)
    looks.apply(scene, shot["style"], target=(0, 0, 1))
```

The scene starts empty at frame 1 with the right length, size and frame rate. The stage must set a camera. `studio_cast`, `actors`, `people`, `moves`, `rigs`, `autorig`, `looks`, `land`, `effects`, `polyhaven`, `acting`, `beats`, `sound`, `motion` and `performance` can be imported directly. Put shared models in a helper such as `cast.py` and list it in `assets`, so changes to it rebuild the shots.

## Limits

- Finished shots are kept when a render stops or the chat closes. Call `start_render` with the same mode to resume. A Mac or Windows computer stays awake by itself during a render, but a closed laptop can still sleep. On Linux, ask the user to turn off automatic sleep.
- Editing one shot's fields or length rebuilds only that shot, unless other shots' code uses `shot["offset"]`. Changing `stage.py` rebuilds every shot that uses it. For long films give shots separate `script` files.
- `write_project_file` handles text files only. `add_asset` downloads models, surfaces and skies from Poly Haven, `add_character` downloads finished characters, `make_person` downloads people and `add_move` downloads recorded movement. Ask the user to copy any other models, pictures, voices and music into the film folder, then list them in `assets`, `audio`, `mix` or `score`.
- Landmark tracking, side-by-side clips and sound balancing are command-line tools. They need an AI with shell access.
