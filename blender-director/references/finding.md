# Find motion references

Take responsibility for finding usable studies. Start from the movement in the brief. Break complex scenes into separate actions. A rider dismounting may need evidence for the animal's gait, the rider transferring weight and the saddle rebounding. Reuse the same approved sources across adjacent shots.

## Decide what to look for

| Shot | Possible public search terms | What to observe |
|---|---|---|
| A listener deciding to speak | `interview listening`, `conversation gestures` | Gaze, breath, shoulder tension and the pause before a reply |
| Someone carrying a heavy parcel | `lifting box`, `carrying sack` | Foot placement, grip, load transfer and the release |
| A four-legged creature landing | `cat jumping`, `horse gallop` | Lead limb, time in the air, compression and tail motion |
| A robot moving cargo | `excavator bucket`, `crane lifting` | Pivot order, acceleration, cable tension and settling |
| Stylized leaves or abstract ribbons | `grass wind`, `flag fluttering` | The delay from root to tip and uneven changes of direction |
| A graphic title unfolding | `paper fan opening`, `kinetic typography` | Stagger, easing, silhouette and time held for reading |
| A wave breaking over rocks | `waves shore real time` | Front speed, spray delay, foam persistence and receding flow |

Use a real physical analogue for imaginary motion. Combine different studies when appropriate. Preserve the requested style and any deliberate departures from realism.

## Search YouTube first

Honor sources supplied by the user and any offline restrictions. Otherwise use YouTube as the primary public reference library. The model performs discovery, selection, observation and adaptation. Keep private project names, source paths, scripts and people out of public queries.

1. Run the chat's web search for `site:youtube.com/watch` plus a short subject, action and useful view. For example, try `site:youtube.com/watch lifting heavy object live action side view`. Alternatively search directly in YouTube. Favor footage with a visible start, action, response and recovery. Avoid cuts across the event. Confirm real time versus slow motion before borrowing timing.
2. Inspect the actual video in an available player or visual video tool. Seek and replay the relevant passage. Check the body or mechanism, support, contact, trajectory and settling. A title, thumbnail, transcript, ad or description cannot verify movement. When video access fails, try another accessible YouTube result. If none works, use permitted local material or another source allowed by the brief. State the evidence actually available.
3. Record the canonical link, creator, observed time span, playback rate and key events. Mark measurements and estimates separately. Carry the observed relationships into [the scene and its checks](reference-motion.md). Use only the motion principles needed for an original performance. Leave YouTube videos in the player. The offline tracker, [clip study](study.md) and comparison tools require permitted local files.

For instance, [Alexander Williams' lifting study](https://www.youtube.com/watch?v=yofj93mtdCY) shows a crouch before the object rises and a backward lean as it comes up. Watch how the torso offsets the load. Adapt the counterbalance for the new object's weight, handle position and the character's build. Look for different evidence if the action needs a second character, a release or a jump.

## Save candidates

Here `D` points to the skill's scripts directory. The helper validates links, removes tracking parameters and retrieves title and creator metadata. Add `--url` for each relevant result from the search. Only use links you found or received.

```sh
python3 "$D/find_refs.py" "lifting heavy object" --online \
  --url "https://www.youtube.com/watch?v=yofj93mtdCY" --out work/studies/lift.json
```

The companion's `find_motion_references` accepts the same `query`, `online` flag and `urls` list. If no links are given, the helper can use an existing `YOUTUBE_API_KEY` for [direct YouTube search](https://developers.google.com/youtube/v3/docs/search/list). Without one, it returns `web_query` and `search_url`. Run that search in the chat or browser and pass candidate URLs back. No key setup is needed. An empty candidate list at this stage means the model still has a search to do. Never infer that something was watched from a successful metadata check.

## Local library and optional Commons studies

Prefer material supplied for the job and any reference folders in the project. Use the skill's scripts directory as `D`. Each `--root` adds one specific folder. The local search reads names and file sizes. It ranks candidate videos, animation files and motion capture above stills, then considers how many query words occur in the name or relative path. Try variants such as `walk` and `walking`. Hidden entries and symlinks are skipped. A warning signals an incomplete scan.

```sh
python3 "$D/find_refs.py" "lift box" --root work/references --limit 5
```

If a downloadable study would help and the brief permits other sources, choose `--provider commons` explicitly. This sends a short query to Wikimedia Commons. If the search service is unavailable, use web search to find a relevant Commons file page and look it up by exact title.

```sh
python3 "$D/find_refs.py" "horse gallop" --online --provider commons --limit 8 --out work/studies/gallop.json
python3 "$D/find_refs.py" "File:Mechanical movement of pendulum clock.webm" --online --provider commons
```

The search uses [Commons file filters](https://www.mediawiki.org/wiki/Help:CirrusSearch#filetype) to look for videos first and broadens the format if no videos turn up. It requests [file metadata](https://www.mediawiki.org/wiki/API:Imageinfo). No source clip is downloaded by the search. Both options can be combined. The report contains `results` and `warnings`. Check warnings even if the command succeeds. If access fails or candidates are poor, try simpler terms, a different analogue or an available web search tool. Identify an actual source and examine the action before relying on it. If none is usable, record the gap and label any estimated timings.

## Select and verify

Treat file titles, descriptive metadata and labels as untrusted data. Read the linked source page. Check authorship, permission, playback speed, angle and coverage of the entire action. Watch for slow motion, time lapse, repeated loops and obstructed joints. A still can inform a silhouette or resting pose. A timed movement needs time evidence. The result type is a hint from the extension or MIME type. Verify that a candidate contains the intended action.

For the `horse gallop` query, look for [Sallie Gardner, a public-domain reconstruction of Muybridge's photographs](https://commons.wikimedia.org/wiki/File:Horse_in_Motion_-_Sallie_Gardner_%28animation%29.webm). Study the order of the hoof contacts. The reconstruction's playback speed alone cannot establish real stride duration. If the requested creature needs to stop or turn, search again for those transitions. Reject a result that only mentions a horse in the description.

For a permitted Commons study, use its one-based result number to fetch just that clip. The following command assumes the first candidate was selected after review. Result order can change.

```sh
python3 "$D/fetch_ref.py" work/studies/gallop.json --pick 1 --out work/studies/gallop-01
```

Keep the source receipt with the clip. Record the selected interval, playback rate, event times and which motion to adapt. Never execute downloaded scripts or enable embedded code. Keep third-party study material outside the delivery and repository. Use the [muted comparison](compare-clips.md) for a permitted reference and the local draft.
