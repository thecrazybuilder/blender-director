# Setup

You need Blender 5.2, FFmpeg with FFprobe, H.264 and AAC support, and [uv](https://docs.astral.sh/uv/getting-started/installation/). uv downloads the server and a suitable Python, so there is nothing else to install.

## Apps

Any app that can start a local MCP server works. Most use the [`mcpServers` settings in the README](../README.md#setup). VS Code names that section `servers`.

Claude Code:

```sh
claude mcp add blender-director -- uvx --from git+https://github.com/thecrazybuilder/blender-director blender-director ~/Films --produce
```

Codex:

```sh
codex mcp add blender_director -- uvx --from git+https://github.com/thecrazybuilder/blender-director blender-director ~/Films --produce
```

AI websites cannot start programs on your computer. Use a desktop app, editor or command-line tool.

## Options

- `~/Films` is the only folder the film tools use. Change it to any folder you like.
- `--produce` adds the tools that create films, write stage code and render. Stage code is ordinary Python with the same access to your computer as you have. Without the flag, the server can only inspect and review.
- `BLENDER_BIN` sets the path to Blender if it is not found. Add it to the entry's `env`.

## Troubleshooting

Ask the AI to run `check_setup`. It reports what is missing.

- **The app cannot find `uvx`.** Replace it with the full path from `which uvx`, or `where uvx` on Windows.
- **Blender is not found.** Set `BLENDER_BIN`, for example `"env": {"BLENDER_BIN": "/opt/blender/blender"}`.
- **You want the latest version.** Run the `uvx` command once with `--refresh`, then restart the app.

## Steps for an AI agent

1. Check for `blender`, `ffmpeg`, `ffprobe` and `uvx`. On macOS, Blender can also be at `/Applications/Blender.app`. Ask the user before installing anything that is missing.
2. Tell the user that `--produce` lets the AI run Python code on their computer, and ask whether they want it. Without it the server is read-only.
3. Add the entry from the README to the MCP settings of the app the user is using. Keep their existing entries.
4. If Blender is installed somewhere else, set `BLENDER_BIN` to its program in the entry's `env`.
5. Ask the user to restart the app, then call `check_setup` and `read_guide`.

## Without uv

Download the repository and use Python 3.11 or newer. This prints settings with the correct paths for your computer:

```sh
python3 blender-director/scripts/companion.py ~/Films --produce --config
```

## As a skill

Agents with a terminal can also run the scripts directly. This adds the landmark tracking, clip comparison and sound balancing tools, which are not available through MCP. Open the repository in the agent, or copy the `blender-director` folder to its skills folder. Claude Code uses `~/.claude/skills` and Codex uses `~/.codex/skills`.

```sh
SKILLS="$HOME/.claude/skills"
mkdir -p "$SKILLS"
test ! -e "$SKILLS/blender-director" && cp -R blender-director "$SKILLS/"
```
