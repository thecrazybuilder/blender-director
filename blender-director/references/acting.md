# Facial performance for the bundled Human

Import `acting` alongside `actors` in Blender. Use `acting.Face(actor)` on the procedural Human, or pass its body object when reopening the saved file. This checks the head's rest geometry before adding nine editable relative shape keys to the mesh. It reuses complete existing controls. Use an editable, single-user body in Object mode. Keep its original face topology.

```python
import actors, acting
actor = actors.Human('Sam')
face = acting.Face(actor)
face.key(1, left=0, right=0, gaze_x=0, frown=.45)
face.key(7, gaze_x=.65)
face.key(12, left=.85, right=.4, frown=.10)
face.key(30, left=0, right=0, gaze_x=.2, frown=0)
for frame, sound in [(1,'REST'), (10,'M'), (13,'A'), (16,'E'), (20,'O'), (25,'REST')]:
    face.mouth(frame, sound)
```

- `key(frame, **controls)` touches only named channels. Use `None` to pose without recording. Key the starting value explicitly to avoid a later expression holding back to the first frame.
- `left` and `right` are the performer's eyebrow heights. `gaze_x` and `gaze_z` move the pupils along local face axes. All four take −1 to 1. Keep gaze near zero during strong blinks. Animate blinks and head movement through `actor.pose(...)`.
- `furrow`, `frown`, `jaw`, `round`, and `wide` take 0 to 1. The original expression smiles, so use about .45 frown for a quieter resting expression. Avoid combining extreme mouth width and roundness.
- `mouth(frame, sound, intensity=1)` keys jaw, round and wide together. Use `REST` for pauses, `M` for a closed mouth, and `A`, `E`, `O`, `U` for broad vowel shapes. Lead stressed sounds by one or two frames, close before a B or P, and settle back to rest.

## Isolated voice recording

`first, last = face.dialogue('/path/to/voice.wav', start=1, strength=.85)` keys jaw opening from smoothed voice amplitude at the scene frame rate. It returns the inclusive recording span with closed jaw keys one frame outside either end. Use a clean dialogue stem, with no background music. It reads 16-bit PCM WAV directly and uses local FFmpeg for other formats. Add the same audio to the sequencer at `start` or align it in the final mix.

Amplitude gives a rough performance. Use separate `face.key(..., round=..., wide=...)` cues to shape vowels, and override jaw keys for consonants. No phonetic recognition, speech synthesis or audio insertion is performed. Mouth shapes deform the actual lip, liner and chin geometry. The stylized opening has no modeled teeth or mouth cavity. Review close-ups, profile views and strong expressions in motion.

## Play a scene

Use independent timings for the gaze, head, lower spine, chest and arms. Begin a reaction during a partner's line when appropriate. Shift weight toward one foot and let the torso follow. A listener deciding to speak can inhale, catch a gaze and lift a brow before opening the mouth. Let the breath out and relax the shoulders at the end of a sentence. Sharper characters and moments call for different timing. Review the effect at normal speed.

For actors.Human, shoulders contains two chest-local translation vectors in meters, in left and right order. Use about .01 to .03 m of lift with different offsets on each side. Recheck the sleeves and reach at larger values. Set spine_twist and spine_lean in radians to separate the lower spine from the chest. If omitted, both follow a fraction of the torso rotation.

```python
import beats, lids
# Time one considered response. Merge these channels into the larger pose.
for f in range(1, 97):
    lift = beats.pulse(f, 34, 5)
    turn = [(15, 0), (32, .27), (43, .18), (67, .12)]
    actor.pose(f, twist=beats.curve(f, *turn),
               spine_twist=.45*beats.curve(f+2, *turn),
               shoulders=((0, -.01*lift, .023*lift), (0, 0, .012*beats.pulse(f,37,6))),
               blink=beats.blink(f, 19, 76))
actor.finish()
face.key(1, left=0, right=0, frown=.55)
face.key(31, left=.67, right=.26, frown=.46)
face.key(54, left=.08, right=.19, frown=.03)
beats.speak(face, voice_path, [(1,'REST'),(32,'REST'),(35,'A'),(40,'M'),(44,'O'),(49,'REST'),(96,'REST')], 1, 96)
closed_frames = lids.close(actor.rig, actor.body, scene)
```

For a bundled actor with keyed blinks, call `lids.close` once after finalizing poses and before applying a look. Pass the active Blender scene with its final frame range. This bakes curved eyelids on fully closed frames and returns their frame numbers for review. If blink timing changes, regenerate from the unbaked actor. Inspect the transition into and out of each close-up blink.

Supply an isolated voice WAV precisely aligned with the entire frame range, including leading and trailing silence. Use increasing cues, including REST in pauses. The optional third number per cue scales its intensity. The M cue closes the lips. The blink helper uses a short close and longer open timed for 24 fps. A pulse width is in frames. The curve helper interpolates ordered frame and value pairs with smooth stops at reversals. Use separate audio strips or mix speech and ambience continuously across the edits.
