# Finished characters by professional artists

**Choose the characters of a film here first.** `studio_cast` brings in characters that the artists of Blender Studio made for their films. They look like a studio film from the start, with real expressions, hair and clothes. They move with the same commands as every other character of this skill. They are free for any use when the film names the artists.

| The part | Take |
|---|---|
| One of these characters can play it | `studio_cast`, this guide |
| A believable or a particular person, a crowd, a look the user described | [`people`](people.md), also with `--cartoon 1` |
| An animal, a monster, a robot | [`creatures`](rigging.md#a-cartoon-animal-or-monster-in-one-line) or [your own rig](rigging.md) |
| A model the user has | [`autorig`](rigging.md#bring-in-a-finished-person) |
| A clay film | [the clay actor](actors.md) |

"A girl discovers something in the forest" names no girl, so `ellie` or `rain` can play her. If the user described somebody, follow the description. Never swap a described person for one that does not fit, and do not put characters from here next to realistic people.

## Bring one in

Search outside Blender, then add the character to the film. With MCP use `find_characters` and `add_character`. `D` is this skill's scripts folder.

```sh
python3 "$D/studio_cast.py" search "girl adventure"
python3 "$D/studio_cast.py" add work/film ellie
```

This downloads the character once, checks the file, saves the credit in `assets/cast/ellie.json` and draws `assets/cast/ellie.jpg` with the whole body and every expression. **Look at the picture before you write the scene.** Scripts inside downloads never run.

| Id | Who | Height |
|---|---|---|
| `rain` | Young woman in the style of an animated film, brown ponytail, white tank top with a blue neckerchief, jeans, orange sneakers | 1.68 m |
| `snow` | Young man in the style of an animated film, dark braided hair in a knot, gray T-shirt, blue jeans, sneakers | 1.86 m |
| `ellie` | Teenage girl, cartoon with a big head, black hair and a high ponytail, denim shirt with badges, red scarf, shorts, hiking boots, a scout or explorer | 1.25 m |
| `victoria` | Fashionable young woman, cartoon, huge orange and yellow hair, pink dress, pearls, patterned tights, turquoise boots, a diva, singer or party guest | 1.42 m |
| `phil` | Large, heavy young man, cartoon, curly red hair, T-shirt with a British flag, denim shorts, flip-flops, a friendly giant, cook or tourist | 1.51 m |
| `jay` | Thin teenage boy, cartoon, tall hat over his eyes, red sunglasses, gold chain, white track jacket, red shorts, big sneakers, a DJ, dancer or rapper | 1.26 m |
| `rex` | Tall, broad man, cartoon, enormous chin, blond quiff, white cricket sweater, shorts, white shoes, an athlete, show-off or hero | 1.69 m |
| `sprite` | Tiny green forest creature, cartoon, pink mushroom cap for a hat, large eyes, a gnome, goblin, elf or small child of the woods | 0.21 m |
| `elder-sprite` | Tiny old forest creature, cartoon, mushroom cap, long beard, a wise old gnome or wizard | 0.27 m |

Keep one style in a film. `rain` and `snow` look alike, with natural proportions and soft skin. The others are broad cartoons with big heads and simple shapes. `elder-sprite` has dense fur and takes several times as long to render.

## Pose and animate

`studio_cast.actor` returns a rig with every method in [the rigging guide](rigging.md): `walk`, `wave`, `reach`, `grip`, [`hands`](rigging.md#hands-that-act), `on`, `where`, [recorded movement](moves.md), and the face, gaze and `feel` of [people](people.md#pose-and-animate).

```python
import bpy, looks, studio_cast

def build(scene, shot, film):
    bpy.ops.mesh.primitive_plane_add(size=30)
    ellie = studio_cast.actor(scene, "ellie")
    sprite = studio_cast.actor(scene, "sprite", height=.35)
    here, there, top = (-1.6, 2.4, 0), (-.4, 0, 0), (.5, 0, 0)       # For a rock, z is its height.
    arrive = ellie.walk_time(here, there)
    small = (.5, 0, .25)
    cues = [(0, {"happy": .3}, (-1, -4, 1.3)), (arrive-.5, {"surprised": .9}, small), (arrive+.8, {"laughing": .9}, small)]
    for f in range(1, scene.frame_end+1):
        t = (f-1)/scene.render.fps
        ellie.pose(f, **ellie.feel(t, cues, **ellie.walk(here, there, t/arrive)))
        sprite.pose(f, **sprite.alive(t, at=top, yaw=-50, look=ellie.where("eyes", f), face={"happy": .6}))
    ellie.finish(), sprite.finish()
    looks.camera(scene, target=(0, 0, .72), azimuth=5, elevation=3, lens=45, height=1.9)
    looks.apply(scene, shot["style"], target=(0, 0, .8))
```

- `height` makes a character smaller or larger. Add a second one with a different name: `studio_cast.actor(scene, "sprite", "twin")`.
- `face` takes the feelings from the picture: `happy`, `laughing`, `sad`, `crying`, `angry`, `afraid`, `surprised`, `pain`, `disgusted`, `sly`, `worried`, `screaming`, `tired`, and `say a` to `say f` for speech. These are the artists' own expressions, so amounts up to 1 look right. They act larger than life. `sorted(ellie.sliders)` lists single parts such as `mouth-open`.
- `voice` moves the lips to a recording, as with [people](people.md#pose-and-animate).
- Clothes and hair follow the body. They are not [cloth](people.md#cloth).
- `cinematic` is the natural look. Characters keep their own paint in every look.
- The skeleton of the artists stays in the saved scene and copies ours. Animate with `pose`, not with its controls.

## Name the artists

The license is [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). `add` maintains the project's `CREDITS.txt` until you edit it. Export combines your credits with any missing character credits in `CREDITS.txt` beside the movie. If you edit that copy and remove a required line, exporting the same delivery again saves the character list separately in `CHARACTER_CREDITS.txt`.

Include the artists' credit lines in the end credits or wherever the film is published, and tell the user so when you deliver.
