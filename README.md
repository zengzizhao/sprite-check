# sprite-check

Measures 2D character animations and tells you what is wrong with them: loops that stutter, feet that shift between actions, stray objects, left-over green screen.

Use it from the command line, or give it to Claude Code, Codex or another AI assistant as an MCP tool. It is free, runs on your computer and only reads your files.

![Overview of four animations, eight moments each, with a line at foot height](images/overview.png)

I wrote it to check my own sprites. On its first run it found a mistake I had already shipped: in both run cycles the raccoon stopped for a few frames before the loop started again.

```
LOOK back_run: the movement stops in frame 20-24 and then goes on, so the loop will stutter [stall]
LOOK back_run: the loop jumps from the last frame to the first: difference 94, a normal step in this animation is 27 [loop-seam]
LOOK front_run: the movement stops in frame 22-24 and then goes on, so the loop will stutter [stall]
```

## Use it

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). It installs Python and the packages by itself. Download `sprite_check.py`, then:

```
uv run --script sprite_check.py my_character --overview overview.png
```

`my_character` can be:

- a folder with one subfolder of numbered PNG frames per animation (`run/run_001.png`), or all frames in one folder
- a folder of GIFs
- a sprite sheet, or a folder of sheets. One-row strips of square frames work directly. For others add `--grid 6x4` (columns x rows), and `--rows idle,run,attack` if every row is its own animation

Animations with idle, run, walk or similar in the name count as loops. Use `--loops` to list them yourself, and `--json report.json` to save the result. The exit code is 1 if something is marked FIX.

## Give it to your AI assistant

Run the command above once first, so the packages are already downloaded.

**Claude Code**

```
claude mcp add sprite-check -- uv run --script /full/path/to/sprite_check.py --mcp
```

**Codex**

```
codex mcp add sprite-check -- uv run --script /full/path/to/sprite_check.py --mcp
```

Then ask: "Check the sprites in /path/to/my_character and tell me what to fix first." The assistant gets the list and the overview picture, so it can also look for things that cannot be measured.

## What it measures

| Check | What it finds |
|---|---|
| `loop-seam`, `stall` | the loop jumps, or stops for a moment |
| `scale`, `ground`, `position` | the character changes size, height or place between animations |
| `cut-off` | a limb is cut by the edge of the frame |
| `background`, `haze`, `fringe` | the background is still there, as a veil or as a coloured outline |
| `loose-part` | something floats next to the character |
| `flash`, `colour`, `size-jump` | sudden brightness, different colours, sudden size changes |
| `end-pose` | an attack or hit does not return to the pose it began with |
| `foot-jitter`, `frozen`, `empty` | feet that move while standing, no movement, empty frames |

**FIX** is almost certainly wrong. **LOOK** may be intended, so check the picture.

## Limits

- It cannot see an extra arm, a changed weapon or a face that turns the wrong way. That is what the overview picture is for.
- I broke two real characters in 18 ways each. It noticed 35 of the 36. It missed a very fast run that had lost a few frames, because every step in that run is already big.
- Trimmed frames of different sizes can only be checked in part, because their position is stored elsewhere.
- Tested on cartoon characters and a little pixel art, on macOS, with Claude Code and Codex. I have not tested Windows, Linux or other AI clients.

Tests: `uv run --no-project --with pytest --with numpy --with Pillow --with scipy pytest`

## Making the sprites

I use this with [Sprite Kit](https://blademakesgames.itch.io/ai-video-to-game-sprites) ($9, with a free version), which turns AI video clips into sprites and a Godot 4 scene. sprite-check works with sprites from any tool.

MIT license. Written with AI assistance. The raccoon in the picture is not covered by the license.
