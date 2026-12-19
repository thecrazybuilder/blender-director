# Sound balance and timing

Use `scripts/balance.py` before export when you have separate dialogue, music, ambience, creature, machinery or other effects tracks. For a silent film skip this step. With only a finished mix, inspect that mix for overall levels, then listen to the edit. Individual sources cannot be isolated reliably from one mixed track.

## Prepare the plan

Start all tracks at the first frame of the edit. Use an integer frame rate from 1 to 120 fps and full-length stereo WAVs with silence outside each cue. The tool decodes each file's first audio stream locally with FFmpeg at 48 kHz stereo. It expects exactly `round(frames * 48000 / fps)` stereo samples per track, including any reference. Paths are relative to the plan. Each frame range is inclusive, counting from 1 on the film timeline.

For example, a five-second scene contains a spoken instruction, a mechanical click and music that needs to stay unchanged. Save this as `work/film/balance.json`. Choose thresholds by listening to the intended style. These figures are examples.

```json
{
  "fps": 24,
  "frames": 120,
  "stems": {
    "music": {"path": "audio/music.wav"},
    "voice": {"path": "audio/voice.wav", "locked": false},
    "relay": {"path": "audio/relay.wav", "locked": false, "reference": "audio/approved-relay.wav"}
  },
  "windows": [
    {"name": "Instruction", "stem": "voice", "start": 8, "end": 45, "against": "music", "min_db": 3},
    {"name": "Switch closes", "stem": "relay", "start": 58, "end": 64, "expect_peak": 60, "tolerance_ms": 20},
    {"name": "Quiet tail", "stem": "relay", "start": 80, "end": 120, "max_db": -36}
  ]
}
```

```sh
python3 "$D/balance.py" work/film/balance.json --report work/listen-01.json
```

Here `D` is the skill's scripts directory. Without `--report` the tool prints JSON. With no `windows`, it checks the full-length tracks and mix. The equivalent Python call is `balance.analyze(plan, root=film_folder)`.

## Read the measurements

- Each track and window reports stereo RMS and sample peak in dBFS before and after configured gains. A silent reading is `null`. RMS is a comparison aid. It does not measure perceived loudness or true peak.
- `min_db` and `max_db` bound the target's RMS level in dBFS. With `against`, they bound the target minus the other stem in dB over the same window. A silent comparison has no ratio. Check flags and listen before changing the mix.
- Optional `reference` is an approved, aligned version of the same stem, excluded from the mix. `reference_delta_db` compares the adjusted track to that reference. Set `reference_tolerance_db` on the plan to change the default allowed difference of 3 dB.
- `expect_peak` measures the first strongest absolute sample on either channel of the adjusted target against the start of that frame. Positive `peak_offset_ms` means late. `tolerance_ms` defaults to one frame. Use short windows around isolated transients. A sustained vowel or a long swell can peak well after its onset. Use listening and phoneme cues for dialogue sync.

## Adjust selected material

All stems default to locked. Never unlock a protected track. On an adjustable stem set `"locked": false` and supply `gain_db` on that stem, on an individual window or both. For instance, add `"gain_db": 2` to the instruction window to raise only those frames. Track and window gains add in dB. The adjustment affects all sounds in that stem during the window, so isolate overlapping cues first. The default 5 ms gain ramps sit inside the window. Leave room before and after the sound or configure `ramp_ms` on the plan. Measurement windows may overlap. Gain windows on one stem must be disjoint.

```sh
python3 "$D/balance.py" work/film/balance.json --report work/listen-02.json --mix work/film/audio/rebalanced.wav
```

Only `--mix` writes audio. It sums the adjusted and protected tracks at their planned levels into a new 24-bit stereo WAV. Input files stay untouched. The tool refuses existing destinations and rejects a mix over `ceiling_dbfs` (default −1 dBFS) or at full scale. Run with just `--report` to check headroom first. Adjust unlocked tracks if needed. The output has no global normalization or limiter.

Set `film.json`'s `mix` to `audio/rebalanced.wav` and omit `score` if the mix already includes the music. Preserve the original plan and sources. Review the final encoded audio against the intended cues, including quiet moments, joins and the ending.
