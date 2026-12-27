# Recorded movement

`moves` gives people real human movement: about 2,400 recordings of walks, runs, fights, sports, dances, falls, gestures and moods. A recorded run has the weight, timing and small irregularities that posed keys lack. Use it for full-body action such as a fall, a throw, a stumble, a run or getting up, on people of every style. Hand-posed falls look weightless. For a cartoon or clay character play it with `force` 1.5 to 1.8 and `speed` 1.15, and add a held pose before and after the fast part. Pose by hand what nobody could record, such as a stretch, a long hang in the air or an animal.

## Find and save a movement

With MCP use `find_moves` and `add_move`. `D` is this skill's scripts folder.

```sh
python3 "$D/moves.py" search "scared look around" --seconds 5
python3 "$D/moves.py" add work/film 79_73 16_35
```

Search with plain verbs and moods, one action at a time. Try a second word when the first finds little: `stumble`, `trip`, `fall`. Results give the length, distance and speed. `more_takes` lists other recordings of the same action, so two people in a shot can move differently.

`add` saves the recording and draws `assets/moves/ID.jpg`, sixteen poses with their times. **Look at the picture** and note at which second the part you need starts. The left side is blue and the right side is orange.

## Play it

It works on every rig with two arms and two legs from [people](people.md), [autorig](rigging.md#bring-in-a-finished-person) or `rigs.person`. The size is adapted, feet that carry weight stay planted, and shoes stay above the ground.

```python
import bpy, looks, people

def build(scene, shot, film):
    bpy.ops.mesh.primitive_plane_add(size=60)
    mira = people.person(scene, 'mira')
    script = [(0, '07_01', {'loop': True}),            # Walk,
              (2, '16_35', {'loop': True, 'force': 1.4}),   # break into a run after two seconds,
              (5, '90_18', {'start': .4})]             # and go down three seconds later.
    for f in range(1, scene.frame_end+1):
        t = (f-1)/scene.render.fps
        pose = mira.perform(t, script, at=(0, 6, 0), yaw=0)
        mira.pose(f, **mira.alive(t, look=(0, -8, 1.4), face={'afraid': .6}, attention=.4, **pose))
    mira.finish()
    looks.camera(scene, target=(0, 1, 1), lens=35)
    looks.apply(scene, shot['style'], target=(0, 1, 1))
```

- `perform(t, script, at, yaw)` plays recordings one after another. Each begins where the last one is at that moment and continues in its direction. `yaw` is the direction of travel, or where the person faces when they stay in place. 0 is toward -Y. A part of the script can change it, with `'yaw': 30` for a turn from the last direction or `'heading': 90` for a new one in the world.
- `act(ID, t, at, yaw, start, speed, loop, mirror)` plays one recording. `start` skips seconds at the beginning, `mirror` swaps left and right, and `loop` repeats the part that repeats best. A recording that does not loop holds its last pose, so begin the next one before it ends.
- `force` plays a recording bigger, the way animators push a pose: a lean that grows with speed, longer steps, higher feet, more twist, arm swing and bounce, while feet stay planted. Recorded people move carefully in a studio and look timid on screen, so use 1.2 to 1.4 for action and 1.5 to 1.8 for a cartoon. Keep 1 for quiet acting.
- `blend(a, b, w)` mixes any two poses, for example a hand-posed `pose()` dictionary with a recording. Move `w` from 0 to 1 over .2 to .5 seconds.
- Everything else adds to the recording. `turn={'head': (0, 0, 20)}` turns a bone further, `reach={'arm.R': (x, y, z)}` puts a hand on a prop, and `face`, `look`, `grip` and `alive` work as usual.
- Keep `speed` between .85 and 1.2. Look for a faster recording rather than speeding up a slow one.

## Sit, lie and lean

A person who hovers over a chair or sinks into the floor breaks the shot at once. Wrap the settings before `pose`:

```python
move = mira.perform(t, script, at=(0, 2, 0))
mira.pose(f, **mira.alive(t, **mira.sit(.45, amount, **move)))      # On a bench 45 cm high.
mira.pose(f, **mira.alive(t, **mira.lie(0, **move)))                # A fall, someone asleep, sitting on the floor.
```

- `sit(height, amount)` puts the underside of the hips at a height and leaves the feet where they are. Move `amount` from 0 to 1 during the last half second of sitting down and back while getting up.
- `sit(height, hang=1, at=(x, y, height))` lets the legs hang over a ledge, a high wall or a branch. The knees come over the edge about 45 cm in front of the hips. Give `swing` a slowly changing number of degrees for idle feet, and pass `ground=height` so that the hands rest beside the hips.
- `seat(**mira.act(ID, t))` returns the point where the seat has to be. Place the chair, rock or ledge there, about level with the recorded height, and the legs keep their natural bend.
- `lie(height)` brings hips, back, head, arms and legs to rest on the ground. Leave it on for a whole fall and for getting up again. It does nothing while the person stands.
- Hands stop at the own body, the clothes and the face by themselves. For another person, pass `against=[ben]` to `pose` and pose Ben first. For hands on a table, pass its height to `pose` as `ground`.

## Make it believable

- Recordings have no faces, eyes or fingers. Always add a gaze and an expression. Hands are relaxed and half close in a run. Set `grip` for a fist or a held prop.
- Recordings know nothing about your set. Move the set or the person until a wall is where the hand goes, or correct the hands with [`hands`](rigging.md#hands-that-act), which works on top of any recording. `act(...)['move']['root']` gives the position of the hips.
- Offset people in a group by a third of a second or more and give each their own take.
- A skirt or an open coat follows the legs but does not fall by itself. Choose trousers for people who fall, lie down, climb or sit on the floor.
- Cut the preparation away with `start`. Many recordings begin and end with someone standing still.
- Watch the draft at normal speed and compare it with a [reference](finding.md) of the same action. Check the hands against the body and props, because proportions differ from person to person.

The movement comes from the CMU Graphics Lab Motion Capture Database (mocap.cs.cmu.edu), converted by Bruce Hahne. It is free in any film, including commercial ones. Do not sell the recordings themselves. A line in the credits is appreciated.
