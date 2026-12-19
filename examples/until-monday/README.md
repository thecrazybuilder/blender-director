# Until Monday

A ten-second conversation after the last train departs. Mira notices Rowan stayed behind. He lets her work out why. The final camera switches to Mira before Rowan finishes his line.

## Rebuild from a clean checkout on macOS

Run at the repository root on a Mac with Blender 5.2, Python 3, FFmpeg, FFprobe and the local Samantha and Daniel voices installed.

```sh
E=examples/until-monday
B=/Applications/Blender.app/Contents/MacOS/Blender
sh "$E/voices.sh"
"$B" -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$E/build.py"
"$B" -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$E/continuity.py"
python3 "$E/timed.py"
python3 blender-director/scripts/review.py "$E/render/movie.mp4" --cuts 1,47,90,156,205 --out "$E/render/review"
```

The audio script creates local scratch performances and synthesizes train noise, wind and distant bird calls using NumPy in Blender's bundled Python. It writes aligned voice stems and a stereo mix at 48 kHz. The build packs the mix into Until Monday.blend. Local speech engine versions can change pronunciation. To use recorded actors supply two full-length, aligned 16-bit PCM mono WAV tracks named mira.wav and rowan.wav and a stereo dialogue.wav. Update cues.json to follow the new delivery.

| Frames | Acting direction |
|---|---|
| 1–46 | Mira turns from the departing train and points out that Rowan missed it. |
| 47–89 | Rowan glances down, looks back up and shrugs on his reply. |
| 90–155 | Mira opens her hand, tries again and stresses Monday. |
| 156–204 | Rowan takes a beat and gives the reason he stayed. |
| 205–240 | Mira listens to the end, drops her eyes and smiles. |

The cut uses five cameras in a single continuous scene. The four lines and two listening performances are animated on one timeline. Timing is measured on the final render including launch, source loading, scene mixdown, rendering, encoding and decode verification. Build time and review time are separate. An interrupted run can resume with timed.py. Measure cold renders in a new folder.

The continuity script evaluates all frames, checks the active camera and sight lines, measures change across cuts, verifies foot placement and silent jaws, and records the ranges of expression and shoulder channels. Check the movie by eye and ear as well. The stylized mouth has broad vowel shapes and the temporary voices use local speech synthesis.
