#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "Pillow>=10", "scipy", "mcp>=2.4,<3"]
# ///
"""sprite-check - measure 2D character animations and say what is wrong with them.

  uv run sprite_check.py  my_sprites              a folder of PNG frames, sheets or GIFs
  uv run sprite_check.py  hero_run.png --grid 6x4 one sheet, 6 columns and 4 rows
  uv run sprite_check.py  --mcp                   run as an MCP server for Claude Code, Codex, Cursor...

It only reads your files. The only things it writes are the overview picture and the JSON report,
and only when you ask for them with --overview and --json.
"""
import argparse, json, math, os, re, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageSequence
from scipy import ndimage as ndi

VERSION = "0.1.0"
LOOP_WORDS = ("idle", "run", "walk", "fly", "float", "hover", "swim", "climb", "crawl", "loop", "stand")
RETURN_WORDS = ("attack", "hit", "hurt", "slash", "punch", "kick", "shoot", "cast")
FALL_WORDS = ("death", "die", "dead", "fall", "jump", "knock", "roll", "dodge", "climb", "fly", "swim")
OTHER_WORDS = ("stun", "skill", "spell", "block", "guard", "win", "victory", "spawn", "taunt", "emote", "reload", "interact", "crouch", "land", "slide")
MAX_FRAMES = 3000        # safety stop, about 100 animations
MAX_SIDE = 512           # bigger frames are measured on a smaller copy
SEAM_OK = 9.0            # a loop seam below this is not visible (0-255 per character pixel)


class Problem(Exception):
    """Something the user has to fix before a check is possible."""


def pmap(fn, items):
    with ThreadPoolExecutor(max(1, min(6, (os.cpu_count() or 2) - 1))) as ex:
        return list(ex.map(fn, items))


# ---------------------------------------------------------------- reading

def natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(s))]


class Source:
    """One animation that has not been decoded yet. side is its longest frame side in pixels."""
    def __init__(self, side, load):
        self.side, self.load = side, load


def shrink(im, k):
    im = im.convert("RGBA")
    if k >= 1:
        return np.asarray(im)
    size = (max(1, round(im.width * k)), max(1, round(im.height * k)))
    return np.asarray(im.convert("RGBa").resize(size, Image.BOX).convert("RGBA"))


def size_of(p):
    with Image.open(p) as im:
        return im.size


def from_files(files):
    def one(p, k):
        with Image.open(p) as im:
            return shrink(im, k)
    return Source(max(max(size_of(p)) for p in files), lambda k: pmap(lambda p: one(p, k), files))


def from_animated(p):
    def load(k):
        with Image.open(p) as im:
            return [shrink(f.copy(), k) for f in ImageSequence.Iterator(im)]
    return Source(max(size_of(p)), load)


def from_sheet(p, grid, rows):
    """{name: Source}. rows: None = the whole sheet is one animation, otherwise one name per row."""
    cols, nrows = grid
    W, H = size_of(p)
    if W % cols or H % nrows:
        raise Problem(f"{p.name} is {W}x{H} px, which does not divide into {cols} columns and {nrows} rows.")
    if rows and rows != ["each"] and len(rows) != nrows:
        raise Problem(f"{len(rows)} row names were given, but the sheet has {nrows} rows.")
    w, h = W // cols, H // nrows
    def load(k, only=None):
        with Image.open(p) as im:
            im = im.convert("RGBA")
            cells = [im.crop((c * w, r * h, (c + 1) * w, (r + 1) * h)) for r in range(nrows) if only in (None, r) for c in range(cols)]
        while len(cells) > 1 and cells[-1].getchannel("A").getextrema()[1] == 0:
            cells.pop()                  # unused cells at the end
        return [shrink(c, k) for c in cells]
    if not rows:
        return {p.stem: Source(max(w, h), load)}
    names = [f"row{r + 1}" for r in range(nrows)] if rows == ["each"] else rows
    return {f"{p.stem}_{n}": Source(max(w, h), lambda k, r=r: load(k, r)) for r, n in enumerate(names)}


def strip(p):
    W, H = size_of(p)
    return (W // H, 1) if W % H == 0 and W // H > 1 else None


def pngs(folder):
    return sorted((p for p in folder.iterdir() if p.suffix.lower() == ".png" and not p.name.startswith(".")), key=lambda p: natural(p.name))


def find_animations(path, grid=None, rows=None):
    """{name: Source}. Nothing is decoded here."""
    path = Path(path).expanduser()
    if not path.exists():
        raise Problem(f"Not found: {path}")
    if path.is_file():
        if path.suffix.lower() in (".gif", ".webp", ".apng"):
            return {path.stem: from_animated(path)}
        if path.suffix.lower() != ".png":
            raise Problem(f"{path.name}: use a folder of PNG frames, a PNG sheet with a grid, or a GIF.")
        grid = grid or strip(path)
        if not grid:
            raise Problem(f"{path.name} is one picture. Say how many columns and rows it has, for example 6x4.")
        return from_sheet(path, grid, rows)
    if grid:
        sheets = pngs(path)
        if not sheets:
            raise Problem(f"No PNG sheets in {path}")
        return {n: src for p in sheets for n, src in from_sheet(p, grid, rows).items()}
    if (path / "frames").is_dir():       # the output folder of Sprite Kit and similar tools
        path = path / "frames"
    out = {}
    for d in [path] + sorted((d for d in path.iterdir() if d.is_dir() and not d.name.startswith(".")), key=lambda d: natural(d.name)):
        groups = {}
        for p in pngs(d):
            m = re.match(r"^(.*?)[\s_\-.(]*\d+\)?$", p.stem)
            if m:
                groups.setdefault(m.group(1), []).append(p)
        groups = {g: f for g, f in groups.items() if len(f) > 1}
        for g, files in groups.items():
            name = d.name if g.lower() in ("", "frame", "frames", "img", "image") else g
            if d != path and (len(groups) == 1 or name in out):
                name = d.name if len(groups) == 1 else f"{d.name}/{name}"
            out[name] = from_files(files)
    if not out:
        for p in sorted(path.iterdir(), key=lambda p: natural(p.name)):
            if p.suffix.lower() in (".gif", ".webp", ".apng"):
                out[p.stem] = from_animated(p)
    if not out:
        for p in pngs(path):                 # one-row strips of square frames need no grid
            if strip(p):
                out.update(from_sheet(p, strip(p), None))
    if not out:
        hint = " There are PNG files without frame numbers. If they are sheets with several rows, give the grid, for example 6x4." if pngs(path) else ""
        raise Problem(f"No animations found in {path}. Expected numbered PNG frames (run_001.png, run_002.png) or GIFs.{hint}")
    return out


# ---------------------------------------------------------------- measuring

def bbox(mask):
    ys, xs = np.where(mask)
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1) if len(xs) else None


def split_parts(f):
    """(mask of the biggest shape, area of the biggest shape that is clearly apart from it)"""
    lab, n = ndi.label(f[..., 3] > 100, structure=np.ones((3, 3)))
    if n == 0:
        return None, 0
    sizes = np.bincount(lab.ravel()); sizes[0] = 0
    main = lab == int(sizes.argmax())
    if n == 1:
        return main, 0
    near = ndi.binary_dilation(main, iterations=max(1, round(f.shape[0] * 0.015)))
    touching = set(np.unique(lab[near]))
    return main, max((int(sizes[i]) for i in range(1, n + 1) if i not in touching), default=0)


def thumb(f):
    a = f.astype(np.float32)
    a[..., :3] *= a[..., 3:4] / 255.0
    k = max(1, round(f.shape[0] / 60))
    h, w = max(1, f.shape[0] // k) * k, max(1, f.shape[1] // k) * k
    return a[:h, :w].reshape(h // k, k, w // k, k, 4).mean((1, 3))


def gap(a, b, area):
    """Difference between two thumbs per character pixel, 0-255."""
    return float(np.abs(a - b).sum() / 4 / area)


def fringe(f, main):
    """Share of the outline that has the colour of a green, magenta or blue screen, minus the same share inside."""
    inner = ndi.binary_erosion(main, iterations=max(1, round(f.shape[0] / 170)))
    edge, x = main & ~inner, f[..., :3].astype(np.int16)
    if edge.sum() < 20 or inner.sum() < 20:
        return 0.0, ""
    r, g, b = x[..., 0], x[..., 1], x[..., 2]
    best = (0.0, "")
    for name, m in (("green", g - np.maximum(r, b)), ("magenta", np.minimum(r, b) - g), ("blue", b - np.maximum(r, g))):
        hot = m > 60
        best = max(best, (float(hot[edge].mean() - 2 * hot[inner].mean()), name))
    return best


def has(name, words):
    return any(w in name.lower() for w in words)


def pad_same(frames):
    """Frames of different sizes are lined up at the bottom centre."""
    W, H = max(f.shape[1] for f in frames), max(f.shape[0] for f in frames)
    out = []
    for f in frames:
        c = np.zeros((H, W, 4), np.uint8)
        x, y = (W - f.shape[1]) // 2, H - f.shape[0]
        c[y:y + f.shape[0], x:x + f.shape[1]] = f
        out.append(c)
    return out


def runs(idx):
    """[3,4,5,9] -> '4-6, 10' (counted from 1)"""
    out, idx = [], sorted(int(i) for i in idx)
    for i in idx:
        if out and out[-1][1] == i - 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    text = [f"{a + 1}-{b + 1}" if a != b else str(a + 1) for a, b in out]
    return ", ".join(text[:6]) + (" ..." if len(text) > 6 else "")


def check_one(name, frames, loop, add):
    """Everything that can be said about one animation on its own. Returns its measurements or None."""
    trimmed = len({f.shape for f in frames}) > 1     # tightly packed frames: their position is stored somewhere else
    if trimmed:
        frames = pad_same(frames)
    n, (H, W) = len(frames), frames[0].shape[:2]
    if n < 2:
        add("LOOK", name, "frames", "only one frame, nothing to compare"); return None
    if min(np.mean(f[..., 3] > 250) for f in frames) > 0.98:
        add("FIX", name, "background", "the frames have no transparency: the background was not removed"); return None
    parts = pmap(split_parts, frames)
    empty = [i for i, p in enumerate(parts) if p[0] is None]
    if empty:
        add("FIX", name, "empty", f"nothing visible in frame {runs(empty)}")
        frames = [f for i, f in enumerate(frames) if i not in empty]
        parts = [p for p in parts if p[0] is not None]
        n = len(frames)
        if n < 2:
            return None
    masks = [p[0] for p in parts]
    boxes = np.array([bbox(m) for m in masks], dtype=float)
    areas = np.array([m.sum() for m in masks], dtype=float)
    height = boxes[:, 3] - boxes[:, 1]
    h0 = float(np.median(height[:3]))
    px = lambda share: max(share * h0, 1.6)      # small pixel art: never complain about a single pixel

    # cut off: a long straight contact with the border of the frame
    for side, line in (("left", lambda m: m[:, 0]), ("right", lambda m: m[:, -1]), ("top", lambda m: m[0]), ("bottom", lambda m: m[-1])):
        touch = np.array([line(m).sum() for m in masks])
        bad = [] if trimmed else np.where(touch > max(3, h0 * (0.35 if side == "bottom" else 0.08)))[0]
        if len(bad) and not (side == "bottom" and len(bad) > 0.8 * n):
            add("FIX", name, "cut-off", f"the character is cut off at the {side} edge in frame {runs(bad)}")

    haze = np.array([np.mean((f[..., 3] > 5) & (f[..., 3] < 128)) for f in frames])
    if haze.max() > 0.05:
        add("FIX", name, "haze", f"a half-transparent veil covers up to {haze.max():.0%} of the frame (worst: frame {haze.argmax() + 1}). The background was not fully removed")
    fr = [fringe(frames[i], masks[i]) for i in sorted({0, n // 4, n // 2, 3 * n // 4, n - 1})]
    share, colour = max(fr)
    if share > 0.12:
        add("LOOK", name, "fringe", f"about {share:.0%} of the outline is {colour}. It looks like left-over background colour")

    loose = np.array([p[1] for p in parts]) / areas
    bad = np.where(loose > 0.006)[0]
    if len(bad):
        always = len(bad) > 0.9 * n
        add("LOOK", name, "loose-part", f"something separate from the character, up to {loose.max():.1%} of its size, in frame {runs(bad)}"
            + (". It is there all the time, so it may belong to the character" if always else ". Look for stray objects, smoke or effects"))

    step_area = np.abs(np.diff(areas)) / areas[:-1]
    if step_area.max() > 0.30:
        i = int(step_area.argmax())
        add("LOOK", name, "size-jump", f"the character changes size by {step_area.max():.0%} between frame {i + 1} and {i + 2}")
    light = np.array([f[..., :3][m].mean() for f, m in zip(frames, masks)])
    off = np.abs(light - np.median(light))
    if off.max() > 28:
        add("LOOK", name, "flash", f"the brightness jumps in frame {runs(np.where(off > 28)[0])}")

    sig = pmap(thumb, frames)
    area = max(float(np.median([(s[..., 3] / 255).sum() for s in sig])), 1.0)
    steps = np.array([gap(sig[i], sig[i + 1], area) for i in range(n - 1)])
    still = steps < 0.15
    if n >= 6 and still.all():
        add("FIX", name, "frozen", "all frames are the same picture")
    elif loop and n >= 6 and still.mean() > 0.4:
        add("LOOK", name, "frozen", f"{int(still.sum())} of {n - 1} steps show no movement")
    if loop and n >= 6 and np.median(steps) > 8:     # a run that stops for a moment; one block only, so animation on twos or threes is fine
        blocks = np.split(np.where(steps < 0.1 * np.median(steps))[0], np.where(np.diff(np.where(steps < 0.1 * np.median(steps))[0]) > 1)[0] + 1)
        if len(blocks) == 1 and len(blocks[0]) >= 2:
            add("LOOK", name, "stall", f"the movement stops in frame {blocks[0][0] + 1}-{blocks[0][-1] + 2} and then goes on, so the loop will stutter")
    seam = gap(sig[-1], sig[0], area)
    if loop:
        normal = float(np.percentile(steps, 90))
        if seam > max(SEAM_OK, 1.35 * normal):
            add("FIX" if seam > max(2 * SEAM_OK, 2.5 * normal) else "LOOK", name, "loop-seam",
                f"the loop jumps from the last frame to the first: difference {seam:.0f}, a normal step in this animation is {float(np.median(steps)):.0f}")
    elif has(name, RETURN_WORDS) and not has(name, FALL_WORDS) and seam > 25:
        add("LOOK", name, "end-pose", f"it does not end in the pose it began with (difference {seam:.0f}), so it may jump when idle starts again. Fine if your game blends or chains it")
    if has(name, ("idle", "stand")) and not trimmed:
        low = boxes[:, 3]
        if low.max() - low.min() > px(0.03):
            add("LOOK", name, "foot-jitter", f"the feet move up and down by {(low.max() - low.min()) / h0:.1%} of the body height while standing. Fine for a floating character")

    solid = [f[..., :3][m].mean(0) for f, m in zip(frames, masks)]
    # A run is in the air part of the time and starts anywhere in its cycle, so use its lowest and tallest moments.
    ground = float(np.percentile(boxes[:, 3], 90)) if loop else float(np.median(boxes[:3, 3]))
    return dict(name=name, frames=frames, n=n, size=(W, H), trimmed=trimmed, loop=loop, height=h0, mass=math.sqrt(float(np.median(areas if loop else areas[:3]))), tall=float(np.percentile(height, 90)) if loop else h0, ground=ground,
                x=float(np.median((boxes[:, 0] + boxes[:, 2]) / 2)) if loop else float((boxes[0][0] + boxes[0][2]) / 2),
                colour=np.mean(solid if loop else solid[:3], axis=0), seam=seam, step=float(np.median(steps)), loose=float(loose.max()))


def split_name(name):
    """'front_run' -> 'front'. Animations are compared inside one direction first."""
    parts = [p for p in re.split(r"[\s_\-./]+", name) if p]
    known = LOOP_WORDS + RETURN_WORDS + FALL_WORDS + OTHER_WORDS
    return "_".join(p.lower() for p in parts if not has(p, known))


def check_set(ms, add):
    """Compare the animations of one character with each other."""
    groups = {}
    for m in ms:
        groups.setdefault(split_name(m["name"]), []).append(m)
    if len(groups) == len(ms):               # names say nothing about directions
        groups = {"": list(ms)}
    refs = []
    for g in groups.values():
        ref = next((m for m in g if has(m["name"], ("idle", "stand"))), g[0])
        refs.append(ref)
        for m in g:
            if m is ref:
                continue
            h = ref["height"]
            d = m["tall"] / h - 1
            if abs(d) > (0.14 if m["loop"] else 0.08) and abs(d) * h > 1.6:
                grew = m["mass"] / ref["mass"] - 1      # a raised sword makes it taller, but not bigger all over
                real = d * grew > 0 and abs(grew) > 0.6 * abs(d)
                add("FIX" if real and abs(d) > 0.2 else "LOOK", m["name"], "scale", f"the character is {abs(d):.0%} {'taller' if d > 0 else 'shorter'} than in {ref['name']}"
                    + ("" if real else ". Its area did not change as much, so it may only be the pose"))
            dc = float(np.abs(m["colour"] - ref["colour"]).max())
            if dc > 16:
                add("LOOK", m["name"], "colour", f"the average colour differs from {ref['name']} by {dc:.0f} of 255")
            if m["trimmed"] or ref["trimmed"]:
                continue                     # reported once by check()
            if m["size"] != ref["size"]:
                add("LOOK", m["name"], "canvas", f"its frames have another size than {ref['name']}, so the foot position was not compared")
                continue
            if not has(m["name"], ("jump", "fly", "climb", "swim")):
                dy = (m["ground"] - ref["ground"]) / h
                if abs(dy) > 0.045 and abs(dy) * h > 1.6:
                    add("FIX" if abs(dy) > 0.1 else "LOOK", m["name"], "ground", f"the feet are {abs(dy):.1%} of the body height {'lower' if dy > 0 else 'higher'} than in {ref['name']}")
            dx = (m["x"] - ref["x"]) / h
            if abs(dx) > (0.2 if m["loop"] else 0.1) and abs(dx) * h > 1.6:
                add("LOOK", m["name"], "position", f"the character stands {abs(dx):.0%} of its height further to the {'right' if dx > 0 else 'left'} than in {ref['name']}")
    for r in refs[1:]:
        if abs(r["height"] / refs[0]["height"] - 1) > 0.12:
            add("LOOK", r["name"], "scale", f"the character is {abs(r['height'] / refs[0]['height'] - 1):.0%} {'taller' if r['height'] > refs[0]['height'] else 'shorter'} than in {refs[0]['name']}, so it changes size when it turns")


# ---------------------------------------------------------------- output

def overview(ms, issues, max_rows=16):
    """One row per animation, 8 moments each, with the ground line of the reference. Frames with problems are what an AI or a person should look at."""
    bad = {i["animation"] for i in issues}
    rows = sorted(ms, key=lambda m: m["name"] not in bad)[:max_rows]
    cell, left = 150, 150
    im = Image.new("RGB", (left + 8 * cell, max(1, len(rows)) * cell), (58, 54, 66))
    dr, font = ImageDraw.Draw(im), ImageFont.load_default(13)
    for r, m in enumerate(rows):
        y0 = r * cell
        if r % 2:
            dr.rectangle((0, y0, im.width, y0 + cell), fill=(50, 46, 57))
        dr.text((8, y0 + cell // 2 - 16), m["name"][:20], fill=(255, 206, 84) if m["name"] in bad else (235, 235, 235), font=font)
        dr.text((8, y0 + cell // 2 + 2), f"{m['n']} frames" + (", loop" if m["loop"] else ""), fill=(170, 165, 180), font=font)
        W, H = m["size"]
        k = (cell - 6) / max(W, H)
        for c in range(8):
            i = round(c * (m["n"] - 1) / 7)
            f = Image.fromarray(m["frames"][i])
            f = f.resize((max(1, round(W * k)), max(1, round(H * k))), Image.NEAREST if k > 1 else Image.LANCZOS)
            x, y = left + c * cell + (cell - f.width) // 2, y0 + (cell - f.height) // 2
            gy = y + m["ground"] * k
            dr.line((left + c * cell + 4, gy, left + (c + 1) * cell - 4, gy), fill=(80, 200, 220))
            im.paste(f, (x, y), f)
            dr.text((left + c * cell + 4, y0 + 2), str(i + 1), fill=(130, 125, 140), font=font)
    return im


def check(path, grid=None, loops=None, rows=None):
    """Run every check. Returns (report as a dict, overview picture)."""
    if isinstance(grid, str) and grid.strip():
        m = re.fullmatch(r"\s*(\d+)\s*[x*,]\s*(\d+)\s*", grid.lower())
        if not m or not int(m.group(1)) or not int(m.group(2)):
            raise Problem(f"Grid '{grid}' is not columns x rows, for example 6x4.")
        grid = (int(m.group(1)), int(m.group(2)))
    grid = grid or None
    if rows and not grid:
        raise Problem("Row names only work together with a grid, for example 8x4.")
    issues, ms, count = [], [], 0
    def add(level, name, kind, text):
        issues.append({"level": level, "animation": name, "check": kind, "message": text})
    found = find_animations(path, grid, rows)
    k = min(1.0, MAX_SIDE / max(src.side for src in found.values()))     # one scale for everything, so sizes stay comparable
    if loops is not None:
        unknown = set(loops) - set(found)
        if unknown:
            raise Problem(f"Unknown animation in loops: {', '.join(sorted(unknown))}. Found: {', '.join(found)}")
    for name, src in found.items():
        try:
            frames = src.load(k)
        except (OSError, ValueError) as e:
            add("FIX", name, "unreadable", f"could not read the pictures: {e}"); continue
        count += len(frames)
        if count > MAX_FRAMES:
            raise Problem(f"More than {MAX_FRAMES} frames. Check one character at a time.")
        m = check_one(name, frames, name in loops if loops is not None else has(name, LOOP_WORDS), add)
        if m:
            ms.append(m)
    if len(ms) > 1:
        check_set(ms, add)
    loose = [m["name"] for m in ms if m["trimmed"]]
    if loose:
        add("LOOK", "all" if len(loose) == len(ms) else ", ".join(loose), "trimmed", "the frames are trimmed to different sizes. Foot position and cut-off edges cannot be checked here: make sure your engine gets the offset of every frame")
    order = {"FIX": 0, "LOOK": 1}
    issues.sort(key=lambda i: (order[i["level"]], natural(i["animation"])))
    report = {"version": VERSION, "path": str(Path(path).expanduser()), "animations": [
        {"name": m["name"], "frames": m["n"], "loop": m["loop"], "frameSize": [round(v / k) for v in m["size"]], "bodyHeight": round(m["height"] / k, 1),
         "groundY": None if m["trimmed"] else round(m["ground"] / k, 1), "loopSeam": round(m["seam"], 1) if m["loop"] else None, "normalStep": round(m["step"], 1)} for m in ms], "issues": issues}
    return report, overview(ms, issues) if ms else None


def as_text(rep):
    fix = sum(i["level"] == "FIX" for i in rep["issues"])
    lines = [f"Checked {len(rep['animations'])} animation(s). {fix} to fix, {len(rep['issues']) - fix} to look at.", ""]
    lines += [f"{i['level']:5s}{i['animation']}: {i['message']} [{i['check']}]" for i in rep["issues"]] or ["No problems measured."]
    loops = [a["name"] for a in rep["animations"] if a["loop"]]
    lines += ["", "Read: " + ", ".join(f"{a['name']} {a['frames']} frames" for a in rep["animations"]), "Treated as loops: " + (", ".join(loops) or "none"),
              "These are measurements. They cannot see a face turning the wrong way, an extra limb or a changed weapon: look at the pictures for that."]
    return "\n".join(lines)


def serve():
    from mcp.server import MCPServer
    from mcp.server.mcpserver import Image as Picture
    from mcp.types import ToolAnnotations
    import io
    server = MCPServer("sprite-check", version=VERSION)

    @server.tool(annotations=ToolAnnotations(title="Check sprites", read_only_hint=True, open_world_hint=False))
    def check_sprites(path: str, grid: str = "", rows: list[str] | None = None, loops: list[str] | None = None) -> list:
        """Measure the 2D sprite animations of one character and list what is wrong: cut-off limbs, left-over background,
        stray objects, loops that jump, size, foot position or colours that change between animations.
        Also returns an overview picture. Always look at it yourself: the numbers cannot see extra limbs or a face that turns the wrong way.
        Read-only.

        path: absolute path of a folder with numbered PNG frames (run_001.png ...) or GIFs, of one PNG sheet, or of a folder of sheets.
        grid: only for sheets, columns x rows, for example "6x4".
        rows: only for sheets with one animation or direction per row: their names from top to bottom, or ["each"] to number them.
        loops: names of the animations that loop. Leave it out to guess from the names (idle, run, walk ...).
        """
        try:
            rep, pic = check(path, grid, loops, rows)
        except Problem as e:
            return [f"Could not check: {e}"]
        out = [as_text(rep)]
        if pic:
            buf = io.BytesIO(); pic.save(buf, "PNG", optimize=True)
            out.append(Picture(data=buf.getvalue(), format="png"))
        return out

    server.run()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", nargs="?")
    ap.add_argument("--grid", default="", help="columns x rows of a sheet, e.g. 6x4")
    ap.add_argument("--rows", help='names of the rows, e.g. idle,run,attack, or "each". Use it when every row is its own animation')
    ap.add_argument("--loops", help="comma-separated names of the animations that loop (default: guessed from the names)")
    ap.add_argument("--overview", metavar="FILE.png", help="save the overview picture")
    ap.add_argument("--json", metavar="FILE.json", help="save the report as JSON")
    ap.add_argument("--mcp", action="store_true", help="run as an MCP server")
    a = ap.parse_args()
    if a.mcp:
        return serve()
    if not a.path:
        ap.error("give a folder or a file")
    words = lambda t: [x.strip() for x in t.split(",") if x.strip()] if t is not None else None
    try:
        rep, pic = check(a.path, a.grid, words(a.loops), words(a.rows))
    except Problem as e:
        sys.exit(str(e))
    print(as_text(rep))
    if a.overview and pic:
        pic.save(a.overview)
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=2), encoding="utf-8")
    sys.exit(1 if any(i["level"] == "FIX" for i in rep["issues"]) else 0)


if __name__ == "__main__":
    main()
