# Blender Director

**Describe a film. Your AI animates it in Blender, on your own computer.**

![The built-in example character waving, rendered in cinematic, clay, cel and neon styles](docs/looks.jpg)

Blender Director connects the AI app you already use to Blender. The AI plans the shots, writes the scene, renders it, checks the frames and fixes mistakes. You get a finished movie and an editable Blender project.

## Setup

**Using Claude Code, Codex, Cursor or Gemini CLI?** Paste this into the chat. The AI installs what is missing and connects itself:

> Set up Blender Director for me: https://github.com/thecrazybuilder/blender-director

**Using Claude Desktop or another app?**

1. Install [Blender](https://www.blender.org/download/) and [uv](https://docs.astral.sh/uv/getting-started/installation/), which downloads the server. Or run one command in a terminal.

   Mac, with [Homebrew](https://brew.sh):

   ```sh
   brew install uv && brew install --cask blender
   ```

   Windows:

   ```sh
   winget install BlenderFoundation.Blender astral-sh.uv
   ```

   [Linux](docs/setup.md#install-the-programs)

2. Add this to the app's MCP settings, then restart the app:

   ```json
   {
     "mcpServers": {
       "blender-director": {
         "command": "uvx",
         "args": ["--from", "git+https://github.com/thecrazybuilder/blender-director", "blender-director", "~/Films", "--produce"]
       }
     }
   }
   ```

`--produce` lets the AI run Python code on your computer to build scenes. Keep your app's approval prompts on, or remove it for read-only access. See [setup help](docs/setup.md) if something does not work.

**AI agents:** follow [these steps](docs/setup.md#steps-for-an-ai-agent).

## Use

Ask for a film in your own words:

> Make a 15-second clay animation. A lighthouse keeper hears a knock, opens the door and finds a soaked seabird carrying a letter. Let the surprise show on the keeper's face.

> Animate a tiny delivery robot rolling across a neon greenhouse. Its wheels catch on a hose, the parcel wobbles, then the suspension settles.

Give feedback in the same chat. Finished shots are saved, so you can stop and continue later.

**You don't need to open Blender.** It runs in the background with no window. Your Mac or Windows computer stays awake by itself while a film renders. Keep a laptop open and plugged in, and leave your AI app running.

Films are stored in `~/Films`. Each shot is a normal `.blend` file in the film's `scenes` folder, so you can open it in Blender afterwards. Edit a copy, because the AI may rebuild the original.

If you also use another Blender connection, mention Blender Director by name.

## Features

- **Characters by professional artists:** nine finished characters from [Blender Studio](https://studio.blender.org/characters/), with their real expressions, hair and clothes. The AI picks one that fits your story, downloads it and animates it. Free to use if you credit the artists, and the credit is saved next to your movie.
- **Realistic people:** describe a person and get one with a real face, hair and clothes, ready to walk, look around, react and talk. Hair and beards grow as thousands of single strands that swing and settle. Built from [MakeHuman](https://static.makehumancommunity.org) parts.
- **Clothes that move:** shirts fold, skirts swing, capes and flags fly in the wind.
- **Real movement:** about 2,400 recordings of people walking, running, fighting, dancing, falling and acting. Any person in your film can perform them. Feet stay planted, hands stop at the body, and people really sit on chairs and lie on the floor. From the [CMU motion capture library](https://mocap.cs.cmu.edu).
- **Clay actor:** a ready-made character with walking, gestures, hand poses, expressions and lip sync.
- **Rigging:** gives any person, animal or creature a skeleton that bends smoothly and walks with planted feet, also over hills and up stairs, then tests every joint.
- **Animals and creatures that act:** a whole cartoon animal or monster from one line, with eyes that look at things, lids that blink, a mouth that opens, smiles and talks, ears that show the mood, natural bodies with real hands and paws, and real fur.
- **Bring your own character:** drop in a 3D model of a person and it finds the joints and fingers by itself, ready to walk and wave.
- **Looks:** cinematic, clay, cel, ink, neon and realistic styles, with lighting and camera tools.
- **Nature:** builds rock, cliffs, caves, mountains and trees with real shapes, grows meadows and forests that move in the wind, adds haze and sunlight, and lets stones fall and bounce.
- **Real objects and places:** free scanned models, surfaces and skies for realistic sets. Powered by [Poly Haven](https://polyhaven.com).
- **Motion checks:** measures foot slip, contact, timing and framing in the saved scene.
- **References:** finds real movement to study on YouTube or in your own clips.
- **Quick looks:** checks a few frames in seconds before it spends time on a render.
- **Match a clip:** give it a video and it finds every cut, camera move, light level and color, scores each draft against it, and can grade your film to the same colors.
- **Sound:** dialogue, effects and music, with level and timing checks.
- **Long films:** renders shot by shot, repairs damaged frames and reuses finished work.

## Documentation

| Guide | Covers |
|---|---|
| [Setup](docs/setup.md) | Apps, options and troubleshooting |
| [Making films through MCP](blender-director/references/mcp.md) | The workflow and a minimal film |
| [Production](blender-director/references/production.md) | Film plans, stage code, rendering and commands |
| [All guides](blender-director/references) | Acting, actors, looks, motion, composition, sound and review |
| [Examples](examples) | A two-character dialogue and a spinning top |
| [Contributing](CONTRIBUTING.md) | Repository layout and tests |

## License

[MIT](LICENSE). Films you make are yours. If a film uses a finished character from Blender Studio, name its artists ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). The text to use is saved next to your movie as `CREDITS.txt`. The built-in character's hands are based on a model by Julien Kaspar of [Blender Studio](https://studio.blender.org), shared under CC0.
