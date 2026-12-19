# Direct a standing performance

Use `acting_detail` with the bundled `actors.Human` rig for standing dialogue, a silent reaction, or a first pass before custom choreography. Choose when each actor changes their mind. A listener often reacts partway through a line. Keep the same take across camera cuts.

```python
import actors, lids
from acting_detail import Cue, Take

# In a 120-frame scene at 24 fps, a question gives way to understanding.
actor = actors.Human('June', scene)
take = Take([
    Cue(1, 'neutral', turn=.26),
    Cue(18, 'curious', turn=.82, pitch=.11, gesture='offer'),
    Cue(56, 'skeptical', turn=.46, pitch=-.06, gesture='shrug', strength=.6),
    Cue(88, 'warm', turn=.73, pitch=.04, gesture='nod'),
], fps=scene.render.fps/scene.render.fps_base, seed=27, side='right')
face = take.bake(actor)
# Add dialogue with beats.speak or face.mouth here, if needed.
closed_frames = lids.close(actor.rig, actor.body, scene)
```

- The first cue establishes the starting pose. Later frames mark the onset of a reaction. The eyes move first, then the head, spine and chest. Shoulder motion leads the wrist. A gesture can continue as the next reaction begins.
- Angles are radians relative to the stance. `yaw` on the take turns the whole stance. Positive `turn` aims toward the actor’s left, positive `pitch` looks up. Use turns within ±1.15 and pitches from −.45 to .40. Reposition the feet or choreograph a step for larger turns.
- Moods include `neutral`, `curious`, `skeptical`, `concerned`, `surprised`, `warm` and `angry`. Gestures include `none`, `nod`, `shake`, `shrug` and `offer`. Strength controls gesture size from 0 to 1. The offer extends a free hand. Use explicit hand targets for props.
- Choose a different integer seed per actor to vary breathing and blink timing. To time blinks yourself, pass full-closure frames as `blinks=[34, 80]` or disable them with `blinks=[]`. The expression leaves jaw and vowel keys available for speech.
- Across separate files with local frame 1, keep the same cue list, frame rate, seed and actor placement. Pass the number of preceding frames as `take.bake(actor, offset=240)` for a shot beginning on film frame 241. Keep the default offset of zero when scene frames already use film time.

For individual changes, call `pose, expression = take.sample(f)` inside a frame loop instead of baking. Adjust hand targets, gaze or expression, then call `actor.pose(f, **pose)` and `face.key(f, **expression)`. Finish with `actor.finish()` and the lid pass. Inspect `actor.clamps`, sleeve and hand clearance, eye lines and emotional timing at playback speed. A held prop, a walk or a seated character needs separate contact choreography.
