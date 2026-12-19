# Blender Director

For a film prompt, read `blender-director/SKILL.md` and handle the work from the user's description. For program changes or planning, follow the requested scope. Do not start production when the user asks for changes only.

## Local production

Use the scripts in this checkout and the local installation of Blender and FFmpeg. Work in a separate folder for each film, such as `productions/<film>`. Keep the brief, shot plan, original stage code, assets and progress together. Preserve any existing project and score unless the user asks to change them. Keep production files on the user's computer and out of Git.

## Divide the work

For substantial films use available subagents for separate jobs. The lead owns the film timeline, taste decisions and final review.

- **Performance** directs gestures, intent, gaze, speech timing and physical contacts. Use one continuous take for connected shots.
- **Art direction** owns shared sets, materials, lights, scale, camera placement and consistency between shots. Keep the cast and props identifiable across looks.
- **Review** inspects the actual footage, edit, sound and motion. Report the shot ID, frame range, observed defect and smallest useful correction. Do not change another agent's source files.

Give each person or agent exclusive ownership of the files they edit. Agree on frame rate, cut frames, character dimensions, colors and locations before splitting work. If there is no agent facility, perform those passes in sequence. Never make an agent launch a duplicate production job.

## Delivery

For long renders use the [local batch instructions](blender-director/references/production.md#resuming-long-renders). If production stops, report the last saved shot, the checkpoint path and the command to resume. Keep the working project intact and give the user direct links to the finished movie and editable source.
