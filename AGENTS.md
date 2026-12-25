# Blender Director

For a film prompt, read `blender-director/SKILL.md` and handle the work from the user's description. For program changes or planning, follow the requested scope. Do not start production when the user asks for changes only.

## Local production

Use the scripts in this checkout and the local installation of Blender and FFmpeg. Work in a separate folder for each film, such as `productions/<film>`. Keep the brief, shot plan, original stage code, assets and progress together. Preserve any existing project and score unless the user asks to change them. Keep production files on the user's computer and out of Git.

## Work

One AI can make the whole film. Do every step yourself unless the user asks for a team.

Resolve the main movement and interactions early. Follow [reference discovery](blender-director/references/finding.md) to find relevant studies without asking the user to research them. Use YouTube as the first public source unless the brief directs otherwise. Keep public queries generic, store observations locally and keep raw studies out of deliverables. Apply the [timing and pose guidance](blender-director/references/reference-motion.md) for the actual subjects and style.

[Rig and test](blender-director/references/rigging.md) every custom character before animating it. Keep one source for shared sets, materials, lights, scale and character dimensions. Keep protected tracks locked and preserve intentional silence.

## Review

Review every animation before delivery, including short clips, previews and revisions. Follow the [review procedure](blender-director/references/review.md). Make three separate passes over the actual footage: motion and performance, cinematography and continuity, then editing and sound. Judge the movement muted at the intended speed first. Fix what you find and look again at the latest cut. Report what you checked and what is unresolved.

A second AI is optional. If one is available for a long or important film, let it review footage it did not make. Never make it launch a duplicate production job.

## Delivery

For long renders use the [local batch instructions](blender-director/references/production.md#resuming-long-renders). If production stops, report the last saved shot, the checkpoint path and the command to resume. Keep the working project intact and give the user direct links to the finished movie and editable source.
