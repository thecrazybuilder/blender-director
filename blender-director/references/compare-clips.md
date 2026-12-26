# Compare the motion in two clips

This plays one movement side by side. To compare a whole draft with a clip shot by shot, use [the clip study](study.md#after-each-draft).

Use a reference you have permission to include in a private comparison. Keep the comparison in the local work folder. Use a saved draft at its intended playback speed. Choose one observable event in both clips, such as a foot planting, an animal leaving the ground, a wheel hitting a bump or a wave breaking. Match the viewing angle and scale where possible.

For example, a courier puts down a box at 2.5 seconds in the reference and at 4 seconds in the draft. Compare the approach, contact, transfer of weight and release. Here `D` points to the skill's scripts directory.

```sh
python3 "$D/compare_clips.py" work/box-reference.mp4 work/draft.mp4 \
  --reference-at 2.5 --draft-at 4 --before 1 --after 1.5 \
  --out work/box-pair-01.mp4
```

The new MP4 shows **reference left, draft right**, always muted. Both play at normal speed by default. Each panel keeps its display aspect ratio at a common even height, default 480 pixels. `--height` changes the height. `--fps` accepts a rate such as `24` or `30000/1001`, defaulting to the draft's average rate. Converting rates can skip or repeat samples. Use a rate high enough for the fastest action.

Both anchors are seconds from the beginning of their own files. Lead and tail durations are output seconds, rounded down separately to whole output frames. Leave at least one frame after the anchor. Use `--speed 0.5` only when the intended style calls for a half-speed reference. The draft always stays at real speed. A two-second lead at that setting needs one second of reference footage. The JSON result lists the actual source intervals, playback rates, output frame count and aligned event time.

Use local files and a new output name for each revision. The helper rejects out-of-range windows and incomplete output. If there is too little coverage, shorten the comparison or choose a different source. For longer actions, compare at another event to reveal timing drift.

Have [independent reviewers](review.md) assess the draft at speed with sound muted before showing them the comparison. Check which part initiates the movement, where the weight goes, what responds late and how the action settles. Preserve timing differences that serve the brief. Recheck the revised draft in its own edit with the intended soundtrack. Keep reference footage out of the final film.
