"""Cut-out animation: still drawings become moving shots. One ffmpeg encode."""
import array
import glob
import math
import os
import re
import subprocess
import wave
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, features

import director
import overlays
import sfx
from looks import PLAIN, look

W, H, FPS = 1280, 720, 24  # smooth camera and body movement
PERSON = 550  # height of an adult on screen
LANCZOS = Image.Resampling.LANCZOS
# on-screen height of each animal in pixels (others get 260)
ANIMAL_HEIGHT = {"camel": 430, "horse": 390, "cow": 340, "donkey": 330, "goat": 260,
                 "sheep": 250, "duck": 180, "chicken": 180, "cat": 170, "rabbit": 160}


# on-screen height of large or small objects (others get 230)
PROP_HEIGHT = {"house": 420, "bus": 340, "train": 340, "truck": 330, "plane": 280, "car": 270,
               "boat": 300, "tuktuk": 300, "ladder": 400, "fridge": 380, "bed": 260, "sofa": 260,
               "apple": 130, "banana": 130, "orange": 130, "tomato": 120, "onion": 120, "potato": 120,
               "key": 120, "ring": 100, "coins": 150, "spoon": 120, "pencil": 130, "watch": 130}

# people are drawn relative to an adult, so children look like children
CHARACTER_SCALE = {"yassin": 0.74, "salma": 0.72, "teta": 0.92, "mona": 0.95}


def person_height(name: str, adult: int) -> int:
    return round(adult * CHARACTER_SCALE.get(name, 1))


@lru_cache(maxsize=80)
def cutout(path: str, height: int) -> Image.Image:
    """Load a drawing and remove its green screen (transparent PNGs are kept)."""
    im = Image.open(path).convert("RGBA")
    if im.getchannel("A").getextrema()[0] > 250:
        r, g, b, _ = im.split()
        excess = ImageChops.subtract(g, ImageChops.lighter(r, b))
        alpha = excess.point(lambda v: 0 if v > 45 else 255).filter(ImageFilter.MinFilter(3))
        # hide a generator watermark in the bottom-right corner
        ImageDraw.Draw(alpha).rectangle([im.width * 0.91, im.height * 0.91, im.width, im.height], fill=0)
        im.putalpha(alpha)
    box = im.getchannel("A").getbbox()
    if box is None:
        raise ValueError(f"empty drawing: {path}")
    im = im.crop(box)
    width = max(1, round(im.width * height / im.height))
    return im.resize((width, height), LANCZOS)


@lru_cache(maxsize=30)
def background(path: str) -> Image.Image:
    im = Image.open(path).convert("RGB")
    scale = max(W * 1.12 / im.width, H * 1.12 / im.height)
    return im.resize((math.ceil(im.width * scale), math.ceil(im.height * scale)), LANCZOS)


@lru_cache(maxsize=30)
def graded(path: str, style: str) -> Image.Image:
    """Background with the color mood of the episode style."""
    im, mood = background(path), look(style)
    if mood.get("color"):
        im = ImageEnhance.Color(im).enhance(mood["color"])
    if mood["tint"]:
        dark, light, strength = mood["tint"]
        im = Image.blend(im, ImageOps.colorize(ImageOps.grayscale(im), dark, light), strength)
    if mood["dim"]:  # dark edges, like a spotlight
        edges = Image.radial_gradient("L").resize(im.size).point(lambda v: int(min(255, v * 1.4) * mood["dim"] * 1.6))
        im = Image.composite(Image.new("RGB", im.size, "black"), im, edges)
    return im


@lru_cache(maxsize=30)
def backdrop(path: str, style: str) -> Image.Image:
    """Slightly soft background, so the people in front stand out."""
    return graded(path, style).filter(ImageFilter.GaussianBlur(1.6))


@lru_cache(maxsize=60)
def shadow(width: int) -> Image.Image:
    """Soft shade on the floor, so nothing looks pasted in the air."""
    mask = Image.new("L", (width + 40, 70))
    ImageDraw.Draw(mask).ellipse([20, 20, width + 20, 50], fill=115)
    return mask.filter(ImageFilter.GaussianBlur(9))


def ground(frame: Image.Image, x: float, floor: float, width: int) -> None:
    mask = shadow(max(20, width))
    frame.paste((30, 15, 5), (round(x - mask.width / 2), round(floor - 35)), mask)


def ease(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def font(size: int):
    fonts = glob.glob("/usr/share/fonts/**/Noto*Arabic*Bold*.ttf", recursive=True)
    if not fonts or not features.check("raqm"):
        return None
    return ImageFont.truetype(sorted(fonts)[0], size)


# what to write instead when the Arabic font has no drawing for a character
FALLBACK = str.maketrans("0123456789?,;%", "٠١٢٣٤٥٦٧٨٩؟،؛٪")


@lru_cache(maxsize=2000)
def has_glyph(face, char: str) -> bool:
    """A missing character is drawn as the same box as an impossible one."""
    def shape(c):
        mask = face.getmask(c)
        return mask.size, bytes(mask)
    return char.isspace() or shape(char) != shape("\U0010FFFD")


def printable(face, text: str) -> str:
    """Keep only what the font can really draw, so no empty boxes appear."""
    out = []
    for char in text:
        if not has_glyph(face, char):
            char = char.translate(FALLBACK)
            if not has_glyph(face, char):
                continue
        out.append(char)
    return "".join(out).strip()


def badge(text: str) -> Image.Image | None:
    fonts = glob.glob("/usr/share/fonts/**/Noto*Arabic*Bold*.ttf", recursive=True)
    if not text or not fonts or not features.check("raqm"):
        return None
    font = ImageFont.truetype(sorted(fonts)[0], 34)
    text = printable(font, text)
    width = int(font.getlength(text, direction="rtl")) + 48
    layer = Image.new("RGBA", (width, 66))
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle([0, 0, width - 1, 65], 22, fill=(214, 60, 40, 235), outline="white", width=3)
    draw.text((width / 2, 33), text, font=font, anchor="mm", direction="rtl", fill="white")
    return layer


def clean(text: str) -> str:
    """Emojis have no glyph in the Arabic font and show as empty boxes."""
    return re.sub(r"[\U00002190-\U00002BFF\U0000FE0F\U0001F000-\U0001FAFF]", "", text).strip()


def lip_sync(poses: dict, pose: str, talking: bool) -> str:
    """The talk drawing only matches idle. Swapping it with any other pose makes the body jump."""
    path = poses.get(pose) or poses.get("idle") or poses.get("happy") or next(iter(poses.values()))
    if talking and path == poses.get("idle"):
        return poses.get("talk", path)
    return path


def caption(text: str) -> Image.Image | None:
    fonts = glob.glob("/usr/share/fonts/**/Noto*Arabic*Bold*.ttf", recursive=True)
    if not fonts or not features.check("raqm"):
        print("WARNING: Arabic captions disabled (font or raqm missing)")
        return None
    font = ImageFont.truetype(sorted(fonts)[0], 40)
    text = printable(font, text)
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if font.getlength(trial, direction="rtl") > W - 160 and line:
            lines.append(line)
            line = word
        else:
            line = trial
    lines.append(line)
    layer = Image.new("RGBA", (W, 62 * len(lines) + 30))
    draw = ImageDraw.Draw(layer)
    half = max(font.getlength(ln, direction="rtl") for ln in lines) / 2 + 32
    draw.rounded_rectangle([W / 2 - half, 0, W / 2 + half, 62 * len(lines) + 16], 24, fill=(0, 0, 0, 165))
    for i, ln in enumerate(lines):
        draw.text((W / 2, 8 + 62 * i + 31), ln, font=font, anchor="mm", direction="rtl",
                  fill="#ffd93b", stroke_width=3, stroke_fill="#40200a")
    return layer


def one_line_parts(text: str, size: int = 8) -> list:
    """A long sentence is shown as short captions, one after the other."""
    words = text.split()
    count = max(1, math.ceil(len(words) / size))
    step = max(1, math.ceil(len(words) / count))
    return [" ".join(words[i:i + step]) for i in range(0, len(words), step)] or [""]


def volume(path: str):
    """Loudness per video frame, and the audio length in seconds."""
    with wave.open(path) as w:
        rate, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
        pcm = array.array("h", w.readframes(n))
    step = rate * ch // FPS
    levels = [sum(map(abs, pcm[i:i + step])) / max(1, len(pcm[i:i + step])) for i in range(0, len(pcm), step)]
    return levels, n / rate


def shot_frames(shots: list, levels: list, total: int) -> list:
    """Split the scene by text length, then snap each cut to the nearest pause."""
    chars = sum(len(s["text"]) for s in shots)
    cuts, done = [0], 0
    for s in shots[:-1]:
        done += len(s["text"])
        guess = round(total * done / chars)
        window = range(max(cuts[-1] + 1, guess - FPS), min(total - 1, guess + FPS))
        cuts.append(min(window, key=lambda i: levels[min(i, len(levels) - 1)], default=guess))
    cuts.append(total)
    return [b - a for a, b in zip(cuts, cuts[1:])]


FEELINGS = (("surprised", ("فجأة", "اتفاجئ", "اتفاجأ", "مش مصدق", "يا خبر")),
            ("happy", ("فرح", "ضحك", "مبسوط", "سعيد", "فخور", "نجح", "برافو")),
            ("confused", ("محتار", "استغرب", "مشكلة", "مش فاهم", "زعل", "؟")))


def feeling(text: str, pose: str) -> str:
    """The speaker's face follows the sentence when the script didn't choose one."""
    if pose != "idle":
        return pose
    return next((mood for mood, words in FEELINGS if any(w in text for w in words)), pose)


def focus_point(shot: dict, lib: dict) -> tuple:
    """Where the camera looks: the object if there is one, otherwise the speaker's face."""
    two = len(shot["chars"]) == 2
    if shot.get("prop"):
        animal = "animals" in lib["props"][shot["prop"]].replace("\\", "/").split("/")
        return W * (0.5 if two else 0.24), H - 200, 1.1  # wide enough that adults keep their heads
    name = shot["chars"][0][0]
    return W * (0.72 if two else 0.5), H - 80 - person_height(name, PERSON) * 0.72, 1.3


def closer(frame: Image.Image, x: float, y: float, zoom: float) -> Image.Image:
    cw, ch = W / zoom, H / zoom
    left = min(max(0, x - cw / 2), W - cw)
    top = min(max(0, y - ch / 2), H - ch)
    return frame.resize((W, H), Image.Resampling.BICUBIC, box=(left, top, left + cw, top + ch))


def seat_plan(shots: list) -> list:
    """Where everyone stands in each shot. A person keeps their side for the whole scene."""
    side, plans = {}, []
    for shot in shots:
        names = [name for name, _ in shot["chars"]]
        if len(names) == 2:
            a, b = names
            if a not in side and b not in side:
                side[a], side[b] = 1, -1  # first speaker on the right, as Arabic reads
            elif a not in side:
                side[a] = -side[b]
            elif b not in side or side[a] == side[b]:
                side[b] = -side[a]
            plans.append({name: 0.5 + 0.22 * side[name] for name in names})
        elif names:
            name = names[0]
            plans.append({name: 0.6 if shot.get("prop") else 0.5 + 0.1 * side.get(name, 0)})
        else:
            plans.append({})
    return plans


def shot_kinds(shots: list, counts: list, scene: int = 0) -> list:
    """Choose a camera move for every shot: it follows the story and never repeats twice in a row."""
    kinds, turn = [], ("medium", "pan", "hold", "push")  # hold: a quiet shot to breathe
    for n, (shot, count) in enumerate(zip(shots, counts)):
        chars = shot["chars"]
        mood = feeling(shot["text"], chars[0][1]) if chars else "idle"
        if n == 0:
            kind = "pull"  # open wide to show the place
        elif shot.get("prop") or count < FPS * 2:
            kind = "push"
        elif chars and mood in ("surprised", "confused"):
            kind = "medium"
        else:
            kind = turn[(n + scene) % len(turn)]  # each scene starts elsewhere in the rhythm
        if kinds and kind == kinds[-1]:
            kind = "pan" if kind != "pan" else "push"
        if kind == "medium" and not chars:
            kind = "push"
        kinds.append(kind)
    return kinds


def view(kind: str, t: float, focus: tuple, strength: float, direction: int) -> tuple:
    """Camera centre and zoom at time t (0..1) of the shot."""
    m = 0.5 * t + 0.5 * ease(t)  # gentle start and stop
    x, y = focus
    if kind == "medium":
        return x, y, 1.22 + 0.04 * m * strength
    if kind == "pan":
        return W / 2 + direction * 55 * (m - 0.5), H * 0.52, 1.1
    if kind == "hold":
        return W / 2, H / 2, 1.0 + 0.015 * m
    zoom = 1 + 0.1 * strength * (1 - m if kind == "pull" else m)
    return W / 2 + (x - W / 2) * 0.5 * m, H / 2 + (y - H / 2) * 0.3 * m, zoom


def window(cx: float, cy: float, zoom: float, width: float, height: float) -> tuple:
    """A box of the given zoom around (cx, cy) that never leaves the picture."""
    cw, ch = width / zoom, height / zoom
    left = min(max(0.0, cx - cw / 2), width - cw)
    top = min(max(0.0, cy - ch / 2), height - ch)
    return left, top, left + cw, top + ch


def prop_size(shot: dict, lib: dict) -> tuple:
    """Screen size of the object. Long things shrink so they never hide the people."""
    prop = shot["prop"]
    animal = "animals" in lib["props"][prop].replace("\\", "/").split("/")
    height = ANIMAL_HEIGHT.get(prop, 260) if animal else PROP_HEIGHT.get(prop, 230)
    two = len(shot["chars"]) == 2
    if two:
        height = min(height, 280)
    drawing = cutout(lib["props"][prop], height)
    width, limit = drawing.width, 300 if two else 500
    if width > limit:
        width, height = limit, round(height * limit / width)
    return width, height


def spans(shot: dict, lib: dict, seats: dict) -> list:
    """Left and right edge of everyone and everything in the shot."""
    out = []
    for name, pose in shot["chars"]:
        drawing = lip_sync(lib["characters"][name], pose, False)
        half = cutout(drawing, person_height(name, PERSON)).width / 2
        out.append((W * seats[name] - half, W * seats[name] + half))
    if shot.get("prop"):
        half = prop_size(shot, lib)[0] / 2
        x = W * (0.5 if len(shot["chars"]) == 2 else 0.24)
        out.append((x - half, x + half))
    return out


def fit(cx: float, zoom: float, edges: list, margin: int = 24) -> tuple:
    """Limit the camera so that nobody is cut off at the side."""
    if not edges:
        return cx, zoom
    left = max(0.0, min(a for a, _ in edges) - margin)
    right = min(float(W), max(b for _, b in edges) + margin)
    zoom = max(1.0, min(zoom, W / (right - left)))
    half = W / zoom / 2
    return min(max(cx, right - half), left + half), zoom


def stamp(layer: Image.Image, im: Image.Image, x: float, y: float) -> None:
    """Put a cut-out on the transparent actor layer, even when it sticks out of it."""
    x, y = round(x), round(y)
    if x < layer.width and y < layer.height and x + im.width > 0 and y + im.height > 0:
        layer.alpha_composite(im, (max(0, x), max(0, y)), (max(0, -x), max(0, -y)))


def place(frame: Image.Image, layer: Image.Image, seen: tuple) -> None:
    """Show the part of the actor layer inside `seen`, resizing only where someone is drawn."""
    used = layer.getbbox()
    if not used:
        return
    k = W / (seen[2] - seen[0])  # screen pixels per layer pixel
    x0, y0 = max(0, math.floor((used[0] - seen[0]) * k)), max(0, math.floor((used[1] - seen[1]) * k))
    x1, y1 = min(W, math.ceil((used[2] - seen[0]) * k)), min(H, math.ceil((used[3] - seen[1]) * k))
    if x1 <= x0 or y1 <= y0:
        return
    box = (seen[0] + x0 / k, seen[1] + y0 / k,
           min(layer.width, seen[0] + x1 / k), min(layer.height, seen[1] + y1 / k))
    front = layer.resize((x1 - x0, y1 - y0), Image.Resampling.BICUBIC, box=box)  # keeps line art crisp
    frame.paste(front, (x0, y0), front)


def shade(layer: Image.Image, x: float, floor: float, width: float, k: float) -> None:
    mask = shadow(max(20, round(width)))
    mask = mask.resize((round(mask.width * k), round(mask.height * k)), Image.Resampling.BILINEAR)
    spot = Image.new("RGBA", mask.size, (30, 15, 5, 0))
    spot.putalpha(mask)
    stamp(layer, spot, x * k - mask.width / 2, (floor - 35) * k)


def gesture(pose: str, sec: float) -> tuple:
    """(hop in pixels, tilt in degrees) that matches the face."""
    if pose == "surprised":
        return 16 * math.sin(math.pi * min(1.0, sec / 0.45)), 0.0
    if pose == "happy":
        return 9 * abs(math.sin(2 * math.pi * min(1.0, sec / 1.0))), 0.0
    if pose == "confused":
        return 0.0, 2.0 * ease(sec / 0.8)
    return 0.0, 0.0


@lru_cache(maxsize=24)
def mote(night: bool, step: int) -> Image.Image:
    dot = Image.new("L", (14, 14))
    ImageDraw.Draw(dot).ellipse([4, 4, 10, 10], fill=(150 if night else 80) * step // 10)
    return dot.filter(ImageFilter.GaussianBlur(2))


def motes(frame: Image.Image, sec: float, style: str, bg_name: str) -> None:
    """A few slow specks of light, only after dark. Daytime art is left as it was drawn."""
    if not (style == "لغز وتشويق" or "night" in bg_name):
        return
    color, night = (255, 230, 150), True
    for i in range(14):
        x = (i * 197 + sec * (6 + i % 4 * 3)) % W
        y = (i * 131 - sec * (5 + i % 3 * 4)) % (H * 0.8)
        glow = round(6 + 4 * math.sin(sec * 1.3 + i))
        frame.paste(color, (round(x), round(y)), mote(night, glow))


def stage_layout(cue: dict, frame_no: int, presenter: bool) -> list:
    """Where every object of a demonstration is right now: (drawing, x, y, scale), in screen pixels."""
    right = W * (0.66 if presenter else 0.94)
    left, middle = W * 0.06, H * 0.52
    centre = (left + right) / 2
    items, out = cue["items"], []
    gap = (right - left) / max(1, len(items))
    merge, result = cue["merge"], cue["result"]
    for i, (at, name) in enumerate(items):
        if frame_no < at or (result and frame_no >= result[0]):
            continue
        p = ease((frame_no - at) / (FPS * 0.55))
        x = left + gap * (i + 0.5)
        y = middle + 5 * math.sin((frame_no - at) / FPS * 2 + i * 1.7) * p
        k = 1.0
        motion = cue.get("motion", {}).get(name)
        entrance = motion if motion in ("drop", "slide", "grow") else ("drop", "slide", "grow")[i % 3]
        if entrance == "drop":
            y -= (1 - p) * H * 0.6
        elif entrance == "slide":
            x -= (1 - p) * W * 0.35
        else:
            k = 0.3 + 0.7 * p
        if motion == "shake":  # a short rattle once it is there, fading out
            since = (frame_no - max(at, cue["start"])) / FPS - 0.5
            if 0 < since < 1:
                x += 16 * math.sin(since * 38) * (1 - since)
        if merge is not None and frame_no >= merge:  # everything travels to one place
            q = ease((frame_no - merge) / max(1, result[0] - merge))
            x, y, k = x + (centre - x) * q, y + (middle - y) * q, k * (1 - 0.7 * q)
        out.append((name, x, y, k))
    if result and frame_no >= result[0]:
        p = ease((frame_no - result[0]) / (FPS * 0.5))
        out.append((result[1], centre, middle, 0.4 + 0.75 * p + 0.15 * math.sin(math.pi * p)))
    return out


def draw_shot(shot, lib, levels, start, count, index, style="", label=None, before=(), after=(),
              seats=None, kind="push", total=0, memory=None, held=None,
              cue=None, cues=(), size_k=1.0):
    """before: who was on screen in the shot before. memory: carries the last picture for dissolves."""
    mood = look(style) if style else PLAIN
    bg = backdrop(lib["backgrounds"][shot["bg"]], style or "")
    tag = badge(label)
    texts = [caption(part) for part in one_line_parts(clean(shot["text"]))]
    loud = sorted(levels)[len(levels) * 3 // 4] * 0.45 if levels else 0
    seats = seats if seats is not None else seat_plan([shot])[0]
    # the countdown and the values carry on from earlier shots of the scene
    clock = [e for c in cues for e in c["clock"]]
    values = [v for c in cues for v in c["values"]]
    demo = bool(cue and cue["items"])
    if demo:  # give the explanation the room: one presenter at the side, or none
        keep = shot["chars"][:1] if cue["layout"] == "presenter" else []
        shot = {**shot, "chars": keep, "prop": None}
        seats = {name: 0.84 for name, _ in keep}
        kind = "hold"
    elif values:
        shot = {**shot, "prop": None}
        kind = "hold"  # numbers are easier to read on a steady picture
    memory = memory if memory is not None else {}
    last = memory.get("frame")
    dissolve = last if last is not None and memory.get("bg") != shot["bg"] else None
    pose0 = feeling(shot["text"], shot["chars"][0][1]) if shot["chars"] else "idle"
    if shot["chars"]:
        name = shot["chars"][0][0]
        lean = 0.5 + (seats[name] - 0.5) * (0.5 if len(shot["chars"]) == 2 else 1)  # keep both in view
        focus = W * lean, H - 80 - person_height(name, PERSON) * 0.68
    else:
        focus = W / 2, H / 2
    if shot.get("prop") and kind == "push":
        focus = W * (0.5 if len(shot["chars"]) == 2 else 0.24), H - 200
    strength = 0.7 + mood["zoom"] * 10
    direction = 1 if index % 2 else -1
    big = 1.26 if kind == "medium" else 1.12  # drawn a bit larger, so close shots stay sharp
    edges = spans(shot, lib, seats)
    size = prop_size(shot, lib) if shot.get("prop") else None
    for f in range(count):
        t, sec = f / max(1, count - 1), f / FPS
        cx, cy, zoom = view(kind, t, focus, strength, direction)
        cx, zoom = fit(cx, zoom, edges)
        # the background moves less than the people, which gives depth
        back = 1 + (zoom - 1) * 0.6
        cw, ch = W * 1.12 / 1.06 / back, H * 1.12 / 1.06 / back
        left = bg.width / 2 + (cx - W / 2) * 0.5 + direction * 24 * (t - 0.5) - cw / 2
        top = bg.height / 2 + (cy - H / 2) * 0.5 - ch / 2
        left, top = min(max(0.0, left), bg.width - cw), min(max(0.0, top), bg.height - ch)
        frame = bg.resize((W, H), Image.Resampling.BILINEAR, box=(left, top, left + cw, top + ch))
        if mood["split"] and len(shot["chars"]) == 2:  # two ways, side by side
            ImageDraw.Draw(frame).line([(W / 2, 0), (W / 2, H)], fill=(255, 217, 59), width=10)
        level = levels[min(start + f, len(levels) - 1)]
        talking = level > loud and (f // (FPS // 6)) % 2 == 0
        recent = levels[max(0, min(start + f, len(levels) - 1) - 7):min(start + f, len(levels) - 1) + 1]
        energy = min(1.0, sum(recent) / len(recent) / (loud or 1))
        layer = Image.new("RGBA", (round(W * big), round(H * big)))
        heads, now = {}, start + f
        for i, (name, pose) in enumerate(shot["chars"]):
            poses = lib["characters"][name]
            if i == 0:
                pose = pose0
            height = round(person_height(name, PERSON) * size_k * big)
            im = cutout(lip_sync(poses, pose, i == 0 and talking), height)
            spot = seats[name]
            enter = 0 if name in before else (1 - ease(sec / 0.6)) * 60 * (1 if spot >= 0.5 else -1)
            breath = 1 + 0.007 * math.sin((start + f) / FPS * 2.4 + i * 2)
            im = im.resize((im.width, round(im.height * breath)), Image.Resampling.BILINEAR)
            hop, tilt = gesture(pose, sec)
            nod = 4 * energy * abs(math.sin(sec * 5)) if i == 0 else 0
            if i == 0:
                sway = 1.1 * energy * math.sin((start + f) / FPS * 1.7)
            else:  # the listener turns toward the speaker, then nods once
                sway = 0.9 * ease((sec - 0.4) / 1.0) * (1 if spot > 0.5 else -1)
                dip = math.sin(math.pi * min(1.0, max(0.0, (sec - 1.8) / 0.6)))
                im = im.resize((im.width, round(im.height * (1 - 0.014 * dip))), Image.Resampling.BILINEAR)
            angle = sway + (tilt if spot < 0.5 else -tilt)
            if abs(angle) > 0.1:  # rotating costs time, so only for people who are moving
                pad = round(height * 0.04)
                wide = Image.new("RGBA", (im.width + 2 * pad, im.height + pad))
                wide.paste(im, (pad, pad))
                im_width, im = im.width, wide.rotate(angle, Image.Resampling.BILINEAR,
                                                     center=(wide.width / 2, wide.height))
            else:
                im_width = im.width
            tall = round(height * breath)
            heads[name] = (W * spot + enter - math.sin(math.radians(angle)) * tall / big,
                           H - 80 - nod - hop - math.cos(math.radians(angle)) * tall / big)
            shade(layer, W * spot + enter, H - 80, im_width / big * 0.8, big)
            stamp(layer, im, (W * spot + enter) * big - im.width / 2,
                  (H - 80 - nod - hop) * big - im.height)
        if shot.get("prop"):
            # an object that was already there stays, it does not pop in again
            pop = 1.0 if shot["prop"] == held else min(1.0, max(0.0, (sec - 0.8) / 0.35))
            if pop:
                prop = shot["prop"]
                base = cutout(lib["props"][prop], round(size[1] * big))
                k = 0.7 + 0.3 * pop + 0.12 * math.sin(math.pi * pop)  # little bounce
                im = base.resize((max(1, round(base.width * k)), max(1, round(base.height * k))))
                cx_prop = W * (0.5 if len(shot["chars"]) == 2 else 0.24)
                shade(layer, cx_prop, H - 90, im.width / big * 0.8, big)
                stamp(layer, im, cx_prop * big - im.width / 2, (H - 90) * big - im.height)
        if demo:
            for name, x, y, k in stage_layout(cue, now, bool(shot["chars"])):
                item = cutout(lib["props"][name], round(230 * big))
                room = W * (0.6 if shot["chars"] else 0.88) / max(1, len(cue["items"]))  # no overlapping
                k *= min(1.0, min(250, room * 0.92) * big / item.width)
                item = item.resize((max(1, round(item.width * k)), max(1, round(item.height * k))),
                                   Image.Resampling.BILINEAR)
                stamp(layer, item, x * big - item.width / 2, y * big - item.height / 2)
        view_box = window(cx, cy, zoom, W, H)
        seen = tuple(v * big for v in view_box)
        place(frame, layer, seen)
        motes(frame, (start + f) / FPS, style or "", shot["bg"])
        if dissolve is not None and f < 8:  # a new place melts in
            frame = Image.blend(dissolve, frame, ease((f + 1) / 9))
        if f == count - 1:
            memory["frame"], memory["bg"] = frame.copy(), shot["bg"]
        for name, (amount, unit, shown) in director.labels_at(values, now).items():
            if name in heads:  # only above the character it belongs to, and only while on screen
                head = ((heads[name][0] - view_box[0]) * zoom, (heads[name][1] - view_box[1]) * zoom)
                overlays.label(frame, f"{amount} {unit}".strip(), head, shown)
        timer = director.countdown_at(clock, now, FPS)
        if timer:
            overlays.countdown(frame, director.clock_text(timer[0]), *timer)
        if tag:
            frame.paste(tag, (W - tag.width - 24, 24), tag)
        text = texts[min(len(texts) - 1, f * len(texts) // count)]
        if text:
            frame.paste(text, (0, H - text.height), text)
        fade = 1.0
        if index and start + f < FPS // 3:  # scenes fade in, but the video opens at once
            fade = 0.35 + 0.65 * (start + f) / (FPS // 3)
        if total and total - 1 - (start + f) < FPS // 4:  # and soften out before the next one
            fade = min(fade, 0.45 + 0.55 * (total - 1 - (start + f)) / (FPS // 4))
        if fade < 1:
            frame = ImageEnhance.Brightness(frame).enhance(fade)
        yield frame.tobytes()


def render_scene(shots: list, audio: str, lib: dict, out_path: str, index: int,
                 style: str = "", label: str | None = None) -> float:
    """Render one scene as a silent clip. Runs in its own process."""
    levels, seconds = volume(audio)
    proc = subprocess.Popen([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
        "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "superfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-r", "24", out_path], stdin=subprocess.PIPE)
    start, events = 0, [(0.05, "whoosh")]
    counts = shot_frames(shots, levels, round(seconds * FPS))
    casts = [[name for name, _ in shot["chars"]] for shot in shots]
    seats, kinds, memory = seat_plan(shots), shot_kinds(shots, counts, index // 3), {}
    try:
        cues = director.plan(shots, counts, lib["props"])
    except Exception as exc:  # extra graphics must never stop an episode
        print(f"WARNING: visual cues skipped: {exc}")
        cues = []
    size_k = 0.9 if any(c["values"] for c in cues) else 1.0  # leave room above heads for numbers
    for n, (shot, count) in enumerate(zip(shots, counts)):
        before = casts[n - 1] if n else []
        for frame in draw_shot(shot, lib, levels, start, count, index, style, label, before,
                               seats=seats[n], kind=kinds[n], total=sum(counts), memory=memory,
                               held=shots[n - 1].get("prop") if n else None,
                               cue=cues[n] if cues else None, cues=cues[:n + 1], size_k=size_k):
            proc.stdin.write(frame)
        if n and set(casts[n]) - set(before):
            events.append((start / FPS, "whoosh"))
        cue = cues[n] if cues else None
        if cue and cue["items"]:  # one pop for each thing that arrives
            events += [(at / FPS, "pop") for at, _ in cue["items"] if at >= start]
            if cue["result"]:
                events.append((cue["result"][0] / FPS, "ding"))
        elif shot.get("prop") and not (cue and cue["values"]) and not (n and shots[n - 1].get("prop") == shot["prop"]):
            events.append((start / FPS + 0.8, "pop"))
        start += count
        index += 1
    proc.stdin.close()
    if proc.wait():
        raise RuntimeError("ffmpeg failed")
    sfx.mix(events, out_path + ".wav", audio)
    return seconds


class Studio:
    """Renders scenes in the background while the next voice is being generated."""

    def __init__(self, lib: dict, style: str = "", scenes: int = 10):
        self.style, self.scenes = style, scenes
        self.lib, self.pool, self.jobs = lib, ProcessPoolExecutor(os.cpu_count()), []

    def add(self, shots: list, audio: str) -> None:
        clip = f"/tmp/clip_{len(self.jobs):02d}.mp4"
        index = len(self.jobs) * 3  # varies the camera move between scenes
        n, label = len(self.jobs), look(self.style)["badge"]
        if label and "{n}" in label:  # intro and ending are not counted
            label = label.format(n=n) if 0 < n < self.scenes - 1 else None
        job = self.pool.submit(render_scene, shots, audio, self.lib, clip, index, self.style, label)
        self.jobs.append((job, clip, clip + ".wav"))

    def drop(self, i: int) -> None:
        del self.jobs[i]

    def join(self, out_path: str, intro: tuple | None = None, outro: tuple | None = None) -> float:
        """Stitch the clips without re-encoding the video."""
        seconds = sum(job.result() for job, _, _ in self.jobs)
        parts = [(None, *intro)] if intro else []
        parts += self.jobs
        if outro:
            parts.append((None, *outro))
        seconds += sum(volume(p[1])[1] for p in (intro, outro) if p)
        for name, column in (("/tmp/video.txt", 1), ("/tmp/audio.txt", 2)):
            with open(name, "w") as f:
                f.writelines(f"file '{j[column]}'\n" for j in parts)
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "/tmp/video.txt",
            "-f", "concat", "-safe", "0", "-i", "/tmp/audio.txt", "-c:v", "copy",
            "-af", "loudnorm=I=-16:TP=-1.5", "-ar", "48000", "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", out_path], check=True)
        return seconds
