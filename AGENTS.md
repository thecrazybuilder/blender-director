# Blender Director

For a film prompt, read `blender-director/SKILL.md` and handle the work from the user's description. For program changes or planning, follow the requested scope. Do not start production when the user asks for changes only.

## Local production

Use the scripts in this checkout and the local installation of Blender and FFmpeg. Work in a separate folder for each film, such as `productions/<film>`. Keep the brief, shot plan, original stage code, assets and progress together. Preserve any existing project and score unless the user asks to change them. Keep production files on the user's computer and out of Git.

## Divide the work

For animation work, resolve the main movement and interactions early. Follow [reference discovery](blender-director/references/finding.md) to find relevant studies without asking the user to research them. Use YouTube as the first public source unless the brief directs otherwise. Keep public queries generic, store observations locally and keep raw studies out of deliverables. Apply the [timing and pose guidance](blender-director/references/reference-motion.md) for the actual subjects and style.

The lead owns the timeline, creative decisions and delivery. For substantial films, divide production work among available agents while reserving capacity for independent review.

- **Motion and performance** directs movement, weight, contact and recovery for people, creatures, machinery, objects and environments. For people, coordinate gaze, expression and speech with full-body motion. Use one continuous take for connected shots.
- **Art direction** owns shared sets, materials, lights, scale, camera placement and consistency between shots. Check silhouettes and apparent contact from the production camera. Keep subjects identifiable across looks.
- **Sound** checks cue timing, levels and transitions against the picture. Keep protected tracks locked and preserve intentional silence.

Give each person or agent exclusive ownership of the files they edit. Agree on frame rate, cut frames, character dimensions, colors and locations before splitting work. Never make an agent launch a duplicate production job.

## Required independent review

For every animation, including short clips, previews, revisions and review-only requests, the lead must use independent reviewers whenever agents are available. Follow the [review procedure](blender-director/references/review.md). Assign agents who did not create the footage to cover motion and performance, cinematography and continuity, and editing and sound. Combine roles if capacity is limited. Reviewers work read-only and report directly to the lead.

Require a muted motion pass at the intended speed, then compare to the reference and review the soundtrack in context. Wait for the draft review before final rendering and the export review before delivery. Have reviewers verify fixes in the latest cut. If agents are unavailable, perform the three passes yourself and disclose the limitation. Report actual coverage and unresolved issues.

## Delivery

For long renders use the [local batch instructions](blender-director/references/production.md#resuming-long-renders). If production stops, report the last saved shot, the checkpoint path and the command to resume. Keep the working project intact and give the user direct links to the finished movie and editable source.
