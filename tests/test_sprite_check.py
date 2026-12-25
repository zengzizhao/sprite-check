"""Draws a simple figure, breaks it in one way at a time and expects the matching check to notice.
Run:  uv run --with pytest --with numpy --with Pillow --with scipy pytest -q"""
import math, sys
from pathlib import Path
import numpy as np, pytest
from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).parents[1]))
import sprite_check as sc


def figure(t, action, k=1.0, dx=0, dy=0, size=200):
    im = Image.new("RGBA", (size, size)); d = ImageDraw.Draw(im); s = math.sin(2 * math.pi * t)
    X, Y = lambda v: size / 2 + dx + v * k, lambda v: 170 + dy + v * k
    leg, arm = (22 * s, 10 + 20 * s) if action == "run" else (6, 38 if action == "attack" and .3 < t < .6 else 14)
    top = -96 + (3 * s if action == "idle" else 0)
    d.line((X(-4), Y(-45), X(-6 - leg), Y(-5)), fill=(40, 40, 90, 255), width=round(12 * k)); d.line((X(4), Y(-45), X(6 + leg), Y(-5)), fill=(50, 50, 110, 255), width=round(12 * k))
    d.ellipse((X(-14 - leg), Y(-10), X(2 - leg), Y(0)), fill=(90, 50, 20, 255)); d.ellipse((X(-2 + leg), Y(-10), X(14 + leg), Y(0)), fill=(90, 50, 20, 255))
    d.rounded_rectangle((X(-18), Y(top + 28), X(18), Y(-38)), 8, fill=(200, 60, 50, 255)); d.line((X(10), Y(-60), X(10 + arm), Y(-58)), fill=(230, 180, 140, 255), width=round(9 * k))
    d.ellipse((X(-18), Y(top), X(18), Y(top + 36)), fill=(230, 180, 140, 255))
    return im


def make(root, change=None, only=None, **kw):
    for a, n in (("idle", 12), ("run", 12), ("attack", 12)):
        (root / a).mkdir(parents=True)
        for i in range(n):
            im = figure(i / n if a != "attack" else i / (n - 1), a, **(kw if a == only else {}))
            if a == only and change:
                im = change(i, im)
            if im is not None:
                im.save(root / a / f"{a}_{i + 1:03d}.png")
    return root


def kinds(path, **kw):
    return {(i["animation"], i["check"]) for i in sc.check(path, **kw)[0]["issues"]}


def box(i, im):
    if 4 <= i <= 6:
        ImageDraw.Draw(im).rectangle((5, 5, 25, 20), fill=(20, 90, 200, 255))
    return im


def arr(fn):
    def change(i, im):
        a = np.asarray(im).copy(); fn(i, a); return Image.fromarray(a)
    return change


def veil(i, a): a[..., 3] = np.maximum(a[..., 3], 50)
def opaque(i, a): a[..., 3] = 255
def white(i, a):
    if i == 5: a[..., :3] = 255
def redder(i, a): a[..., 0] = np.clip(a[..., 0].astype(int) - 60, 0, 255)
def gone(i, a):
    if i == 3: a[:] = 0


def test_clean_set_has_no_issues(tmp_path):
    assert kinds(make(tmp_path / "s")) == set()


@pytest.mark.parametrize("only,check,kw", [
    ("attack", "scale", dict(k=1.15)), ("attack", "ground", dict(dy=10)), ("run", "ground", dict(dy=-14)), ("attack", "position", dict(dx=20)),
    ("attack", "cut-off", dict(dx=85)), ("attack", "loose-part", dict(change=box)), ("idle", "haze", dict(change=arr(veil))),
    ("idle", "background", dict(change=arr(opaque))), ("attack", "flash", dict(change=arr(white))), ("attack", "colour", dict(change=arr(redder))),
    ("attack", "empty", dict(change=arr(gone))), ("run", "loop-seam", dict(change=lambda i, im: im if i < 4 else None)),
    ("run", "stall", dict(change=lambda i, im: im if i < 9 else figure(.7, "run"))),
    ("attack", "end-pose", dict(change=lambda i, im: im if i < 6 else figure(.25, "run")))])
def test_broken_set_is_noticed(tmp_path, only, check, kw):
    assert (only, check) in kinds(make(tmp_path / "s", only=only, **kw))


def test_sheet_with_rows(tmp_path):
    sheet = Image.new("RGBA", (12 * 200, 400))
    for r, a in enumerate(("idle", "run")):
        for i in range(12):
            sheet.paste(figure(i / 12, a), (i * 200, r * 200))
    sheet.save(tmp_path / "hero.png")
    rep, pic = sc.check(tmp_path / "hero.png", "12x2", rows=["idle", "run"])
    assert [a["name"] for a in rep["animations"]] == ["hero_idle", "hero_run"] and not rep["issues"] and pic.size[1] == 300


def test_big_frames_report_real_pixels(tmp_path):
    (tmp_path / "idle").mkdir()
    for i in range(6):
        figure(i / 6, "idle").resize((1000, 1000)).save(tmp_path / "idle" / f"idle_{i}.png")
    a = sc.check(tmp_path)[0]["animations"][0]
    assert a["frameSize"] == [1000, 1000] and 460 < a["bodyHeight"] < 500


@pytest.mark.parametrize("args,text", [(("nope",), "Not found"), ((".",), "No animations"), (("a.png",), "columns and rows"), (("a.png", "7x3"), "does not divide"), (("a.png", "x"), "not columns")])
def test_clear_messages(tmp_path, args, text):
    Image.new("RGBA", (100, 100)).save(tmp_path / "a.png")
    with pytest.raises(sc.Problem, match=text):
        sc.check(tmp_path / args[0], *args[1:])


def test_strip_of_square_frames_needs_no_grid(tmp_path):
    sheet = Image.new("RGBA", (12 * 200, 200))
    for i in range(12):
        sheet.paste(figure(i / 12, "run"), (i * 200, 0))
    sheet.save(tmp_path / "run.png")
    assert sc.check(tmp_path)[0]["animations"][0]["frames"] == 12


def test_raised_arm_is_not_called_a_scale_error(tmp_path):
    def sword(i, im):
        ImageDraw.Draw(im).line((112, 110, 112, 30), fill=(200, 200, 220, 255), width=4); return im
    rep, _ = sc.check(make(tmp_path / "s", only="attack", change=sword))
    assert [(i["level"], "pose" in i["message"]) for i in rep["issues"] if i["check"] == "scale"] == [("LOOK", True)]
