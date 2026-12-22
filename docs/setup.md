# Setup

The [README](../README.md#setup) has the short version. This page has the details.

## Install the programs

You need Blender 5.2 or newer, FFmpeg and uv. uv downloads the server and a suitable Python, so there is nothing else to install.

Mac, with [Homebrew](https://brew.sh):

```sh
brew install ffmpeg uv && brew install --cask blender
```

Windows:

```sh
winget install BlenderFoundation.Blender Gyan.FFmpeg astral-sh.uv
```

Ubuntu and other Linux systems with apt and snap:

```sh
sudo apt install ffmpeg && sudo snap install blender --classic && curl -LsSf https://astral.sh/uv/install.sh | sh
```

You can also download them yourself: [Blender](https://www.blender.org/download/), [FFmpeg](https://ffmpeg.org/download.html) with FFprobe, H.264 and AAC, and [uv](https://docs.astral.sh/uv/getting-started/installation/).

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

- **The app cannot find `uvx`.** Restart the app. If that does not help, replace `uvx` with the full path from `which uvx`, or `where uvx` on Windows.
- **Blender is not found.** Set `BLENDER_BIN`, for example `"env": {"BLENDER_BIN": "/opt/blender/blender"}`.
- **You want the latest version.** Run the `uvx` command once with `--refresh`, then restart the app.

## Steps for an AI agent

1. Check for Blender 5.2 or newer, `ffmpeg`, `ffprobe` and `uvx`. Blender can also be at `/Applications/Blender.app` on macOS or in `C:\Program Files\Blender Foundation` on Windows. For anything missing, show the user the [install command](#install-the-programs) and run it once they agree.
2. Tell the user that `--produce` lets the AI run Python code on their computer, and ask whether they want it. Without it the server is read-only.
3. Add the entry from the README to the MCP settings of the app the user is using. Keep their existing entries.
4. If Blender is anywhere else and not on PATH, set `BLENDER_BIN` to its program in the entry's `env`.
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
