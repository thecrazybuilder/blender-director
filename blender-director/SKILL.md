---
name: blender-director
description: Use for requests to make, animate, edit, review or render a 3D film or Blender animation locally, even if the user only describes the scene. Find and study motion references on YouTube, adapt timing and poses, and review the result. Covers people, animals, vehicles, machines, objects, environments, abstract motion and mixed scenes in multiple styles. Includes tools for Blender 5.2 or newer and long productions. Respect any different tool the user requests.
---

# Blender Director

Work directly from the user's message. Choose reasonable defaults for omitted details. Begin production without requiring a form, a prompt builder or a specific command. Take responsibility for the creative decisions left open by the brief. The lead model directs the scene and assigns independent reviewers. Resolve script paths relative to this skill folder. The optional Blender Director MCP tools and local scripts can inspect saved scenes and return review frames. Without shell access, follow [the MCP workflow](references/mcp.md).

## Work from the brief

- Build, render and review on the user's computer. Keep source files, footage and audio in the local project. For long productions follow [the batch instructions](references/production.md#resuming-long-renders) to save progress and resume with the same settings. Rendering requires the computer to stay awake.
- Respect the requested stage. For a finished film carry the project through planning, preview, critique, revisions and export without waiting at each milestone. For explicit preview-only or review-only requests stop at that stage.
- Identify the intended emotion, action, runtime, visual language, aspect, sound and assets to preserve. Choose sensible defaults, usually 24 fps at 1920×1080 for new work. For existing films inspect the actual file, references, rate and audio first. Keep the source immutable. Save a new take with its own path.
- For a new film, set the duration and break the story into motivated shots. Use [the production guide](references/production.md) to create a film.json, stage.py and any shared cast or set modules under the current project's work folder. The example is a smoke test only. Author an original scene for the actual request. Match shot length to the story. One take can span several render ranges.
- Put repeatable models, silhouettes, color values, scale, character relationships and shared sets in common modules. Record story state at cuts in the film plan. Preserve the same prop hand, gaze, position, motion phase, weather and time of day across adjoining shots unless the edit calls for change. Use a continuous scene or overlapping animation handles for action spanning a cut. For extended productions use sequence IDs, locked references and a per-sequence progress file so the work can resume in another turn.
- Work from rough to finished. Block the whole film with plain shapes first and get the camera, timing and movement right in a fast draft. Then add finished models, then materials, light and effects. Detail does not rescue a shot that does not work in blocks.
- Choose a visual language early. Test a representative light and material frame. Design silhouettes, textures, motion spacing and camera movement for that look. [Lighting and camera tools](references/looks.md) offer cinematic, cel, clay, ink, neon, realistic and the ability to author custom styles. For realistic sets use [free scanned models, surfaces and skies](references/looks.md#realistic-sets). Style changes should preserve identity. Adapt complex shaders deliberately.

## Find and use motion references

- For new or revised motion, identify the actions that will make or break the shot. Honor supplied material and restrictions. Find missing references yourself. Use [YouTube first for public searches](references/finding.md) with generic subject and action terms. Run the web search and inspect playback directly when available. No user-supplied link or API key is required for the chat workflow. Respect local-only requests and never upload a private brief, asset or draft to find references.
- Study the whole action in context. Check what initiates it, what follows, where support or contact changes and how it settles. A title, still or transcript alone cannot establish motion. Record the source, segment, speed, observations and deliberate stylistic departures in the project notes. If playback is unavailable, try another accessible study or physical analogue. State what was estimated. Reuse verified studies across related shots.
- Apply the [observed timing and pose changes](references/reference-motion.md) to the actual scene. For a permitted local clip, [track visible landmarks](references/tracking.md) when useful. For compatible 3D motion, [retarget onto a duplicate](references/motion.md). Match the new subject's proportions, joints, constraints and intended style. Check the hardest interaction early in a timed draft.

## Motion for any subject

- Match the controls to the subject. Animate objects and environments directly, [rig creatures and custom characters](references/rigging.md) and use human controls for people. Combine them freely. For a mixed scene agree on scale, event frames and who controls each contact. Avoid imposing human posture, facial cues or a skeleton on unrelated subjects.
- Plan the action, response and recovery. Use [performance and impact controls](references/performance.md) for a weight shift, an impact or a sprung part when appropriate. Vary direction, timing and settling with the force, mass and material. Preserve deliberate stillness and stylized timing. Author the actual trajectory, collisions and holds separately.
- Choose visible landmarks for the important action. Run [motion checks](references/motion.md#check-motion-in-a-saved-file) on the saved shot. Confirm which parts move together, which lag and which stay planted. Use the intended direction and travel for this shot. Check the peak for motion that returns to rest.

## Camera and sound

- Decide what the viewer should notice first. Frame the action at its extremes. Keep the key silhouette, expression or moving detail clear of bright edges and background clutter. Compare camera angles and lighting at thumbnail size. Check [apparent contact, tangencies and framing](references/composition.md) through the shot alongside physical contact. Allow intentional crossings and inspect occlusion in the actual footage.
- For sound, mark cue frames, retain separate tracks and follow the [balance guide](references/balance.md) to check event levels and timing when stems are available. Keep protected music locked. Adjust only appropriate tracks on a copy. Listen through the joins and the ending. Respect silent briefs.

## Human performance

Use the [cue-driven acting guide](references/acting-detail.md) for reusable standing reactions. The same cues and seed can carry eye leads, expressions, breathing, gestures and torso follow-through across shots. Give different people different timing. Keep hand and foot constraints specific to the action.

When people appear, spend the first motion test on the most difficult human interaction. Use a matching rig or [make a custom one](references/rigging.md), then run its pose test. The included stylized actor is useful for blocking and compatible briefs. For a different appearance create the appropriate character and preserve its anatomy. See [actor and IK API](references/actors.md), [face and speech controls](references/acting.md) and [motion transfer and physical checks](references/motion.md).

1. Decide what each person wants and what changes their mind. Block the poses in a full-body view. Coordinate gaze and expression with [whole-body reactions](references/performance.md#standing-actors). Check the head, both shoulders and pelvis through the action and recovery. Vary effort, rhythm and timing independently. Plan planted feet, contacts and releases before interpolating. Respect reach and joint limits. Drive props from one controlling transform during each hold.
2. For dialogue, give the listener a visible change of thought. Decide at which word the line lands. Lead a turn with the eyes, transfer weight, offset lower spine and chest timing, and allow independent shoulders and hands to catch up. Animate facial channels throughout, including silences. Rehearse the reaction in close-up. Watch for frozen smiles, synchronized blinks, overdone shrugs and a rigid torso. The beats module can combine a voice stem and timed mouth shapes. Verify the listener's mouth stays quiet.
3. Check limb lengths, stride, center of support, shoulders, elbow poles, wrists, hand shape, foot roll and secondary motion. For carried objects, check grip silhouettes and coordinated load transfer through the whole body. Give interacting characters individual reaction times. Use breathing, asymmetric expressions, listening and eye leads for quieter dialogue. Verify vocabulary-specific mouth shapes by hand for hero dialogue.
4. Evaluate the saved shot with audit.py. Declare contact rules for actual interactions. Fix the source cause, such as a late weight shift or unreachable wrist, before tuning curves. Recheck after saving. Numerical checks cannot judge a performance.

For the bundled actor, bake closed eyelids with `lids.close(actor.rig, actor.body, scene)` once after keying blinks. Inspect a close-up for white slits at full closure.

## Required independent review

Whenever agents are available, the lead must assign independent agents to review every animation, including short clips, previews, revisions and review-only requests. Reserve at least one agent slot for review. Every reviewer must be independent of the work they assess. Reviewers inspect footage and report back without editing, rendering or delegating further. Planning and tool changes alone require no animation review.

1. Follow the [review procedure](references/review.md). Assign separate agents for **motion and performance**, **cinematography and continuity**, and **editing and sound** when capacity allows. With fewer agents, combine roles so all three areas are covered.
2. Give reviewers the brief and actual footage. Require a muted pass at the intended speed to judge movement on its own. Then compare the draft with the observed action, using [aligned playback](references/compare-clips.md) for permitted local clips or matched events in the player for YouTube. Review the intended soundtrack too. Wait for findings before final rendering or delivery. For a finished film, have reviewers check the export as well. Automated scans and the lead's own inspection cannot substitute for independent review.
3. Verify findings against the brief. When edits are in scope, correct confirmed issues and have an independent agent recheck changed passages and adjacent cuts. Wait for that recheck before delivery. Preserve an earlier take if a change makes the result worse. Stop iterating when the brief is met or further edits have no clear benefit.
4. If agents are unavailable, perform the three passes yourself and explain why the review was solo. In the delivery, briefly state who reviewed what, what changed and any gaps or unresolved issues. Never describe incomplete or solo work as independently reviewed.

## Finish

- Preview the hardest passage at native timing with sound. Inspect a neutral fixed camera when the production angle hides movement. Compare key poses, in-betweens and transitions in the actual edit. Use [the video review tools](references/review.md) to see flagged frames and their neighbors. Assess movement at real speed and inspect stills for detail. Review overlapping action at half speed when necessary.
- Render verified shots incrementally. The runner checks the PNG sequence and [repairs missing or damaged frames](references/production.md#frame-recovery) before delivery. Assemble the intended soundtrack once. Check the complete exported file, first and last frames, duration, audio, export rate and shot joins. Confirm that editable scenes reopen with dependencies available. Do not claim that unrendered footage, a generated schedule or a successful decode is a finished film.
- Deliver a clearly named MP4 and editable .blend or organized project archive as appropriate. Keep intermediate variants in work. State relevant assumptions, actual coverage and any limitations. For unfinished long renders record exact progress and restart command in the project. Keep the master, source, cast and score safe.
