# Examples

| Example | Shows |
|---|---|
| [Until Monday](until-monday) | Five shots, two actors and four lines of dialogue. Needs macOS voices or your own recordings. |
| [Spinning top](spinning-top) | Two shots with different looks and motion that continues across the cut. |

Build the spinning top from the repository root:

```sh
mkdir -p ~/Films
cp -R examples/spinning-top ~/Films/spinning-top
python3 blender-director/scripts/job.py ~/Films/spinning-top --width 256
```

The movie appears in `~/Films/spinning-top/deliveries`.
