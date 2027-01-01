"""Thumbnail, intro and ending, drawn from the same library."""
import math
import shutil
import subprocess

from PIL import Image, ImageDraw, ImageStat

import sfx
from moments import best_moments, shot_mood
from renderer import FPS, H, W, badge, cutout, font, graded, person_height, printable

VIVID = "ماذا لو"  # the brightest look


def title_layer(text: str, size: int, width: int, fill: str = "#ffc928") -> Image.Image:
    face = font(size)
    layer = Image.new("RGBA", (width, H))
    if not face:
        return layer.crop((0, 0, width, 1))
    lines, line = [], ""
    for word in printable(face, text).split():
        trial = f"{line} {word}".strip()
        if face.getlength(trial, direction="rtl") > width - 40 and line:
            lines.append(line)
            line = word
        else:
            line = trial
    lines.append(line)
    draw, step = ImageDraw.Draw(layer), int(size * 1.45)
    for i, ln in enumerate(lines[:3]):
        draw.text((width / 2, step * i + step / 2), ln, font=face, anchor="mm", direction="rtl",
                  fill=fill, stroke_width=max(4, size // 11), stroke_fill="#40200a")
    return layer.crop((0, 0, width, step * len(lines[:3])))


def place(frame, image, x, y):
    frame.paste(image, (round(x), round(y)), image)


def pick(lib: dict, name: str, *poses) -> str:
    drawings = lib["characters"][name]
    return next((drawings[p] for p in poses if p in drawings), next(iter(drawings.values())))


# three layouts: (name, x centres of the people, their height, object x and height)
LAYOUTS = (("duo", (0.78, 0.2), 560, 0.5, 270), ("closeup", (0.74,), 1100, 0.27, 330),
           ("object", (0.83,), 540, 0.36, 400))


def thumbnail(lib: dict, title: str, label: str, shot: dict, cast: list, layout: tuple, out_path: str) -> dict:
    """Draw one concept and return what was measured on it."""
    _, spots, tall, prop_x, prop_h = layout
    frame = graded(lib["backgrounds"][shot["bg"]], VIVID).resize((W, H)).convert("RGB")
    # people from the chosen moment first, so the picture matches the video
    names = list(dict.fromkeys([n for n, _ in shot.get("chars", []) if n in lib["characters"]] + list(cast)))
    mood = shot_mood(shot)
    wanted = (mood if mood != "idle" else "surprised", "surprised", "confused", "happy", "idle")
    top = H
    for i, (name, spot) in enumerate(zip(names, spots)):
        im = cutout(pick(lib, name, *(wanted if i == 0 else wanted[1:])), person_height(name, tall))
        # a close-up starts below the words and lets the legs leave the picture
        y = 190 if tall > H else H - im.height + 20
        place(frame, im, W * spot - im.width / 2, y)
        top = min(top, y)
    prop = shot.get("prop")
    if prop in lib["props"]:
        im = cutout(lib["props"][prop], prop_h)
        fit = min(1.0, 460 / im.width)
        im = im.resize((round(im.width * fit), round(im.height * fit)))
        place(frame, im, W * prop_x - im.width / 2, H - im.height - 40)
    text = title_layer(title, 112, W - 80)
    # how calm and dark the area behind the words is (measured before drawing them)
    behind = ImageStat.Stat(frame.crop((40, 20, W - 40, 20 + max(1, text.height))).convert("L"))
    place(frame, text, 40, 20)
    tag = badge(label)
    if tag:
        place(frame, tag, W / 2 - tag.width / 2, text.height + 30)
    ImageDraw.Draw(frame).rectangle([0, 0, W - 1, H - 1], outline="#ffc928", width=12)  # channel frame
    frame.save(out_path, quality=90)
    return {"words": len(title.split()), "mood": mood, "prop": bool(prop), "people": len(names[:len(spots)]),
            "brightness": behind.mean[0], "busy": behind.stddev[0],
            "overlap": max(0, 20 + text.height - top) / H}


def score_thumbnail(m: dict) -> float:
    """A readability checklist, not a prediction of clicks."""
    score = {2: 3.0, 3: 3.0, 4: 2.5, 5: 1.5}.get(m["words"], 0.5)
    score += {"surprised": 2.5, "confused": 2.0, "happy": 1.5}.get(m["mood"], 0.5)
    score += 2.0 * (1 - m["brightness"] / 255) + 1.5 * max(0, 1 - m["busy"] / 90)  # yellow text contrast
    score += 1.0 if m["prop"] else 0.0
    score -= 0.5 if m["people"] + m["prop"] > 2 else 0.0  # clutter
    return round(score - 6 * m["overlap"], 2)  # words must not cover faces


def best_thumbnail(lib: dict, texts: list, label: str, shots: list, cast: list, out_path: str) -> list:
    """Draw up to three concepts, keep the highest checklist score in out_path."""
    moments = best_moments(shots)
    results = []
    for i, layout in enumerate(LAYOUTS):
        path = f"{out_path}.{i}.jpg"
        shot = moments[i % len(moments)]
        if layout[0] == "object" and shot.get("prop") not in lib["props"]:
            shot = next((s for s in moments if s.get("prop") in lib["props"]), shot)
        text = texts[i % len(texts)]
        score = score_thumbnail(thumbnail(lib, text, label, shot, cast, layout, path))
        results.append({"layout": layout[0], "text": text, "score": score, "path": path})
    results.sort(key=lambda r: -r["score"])
    shutil.copyfile(results[0]["path"], out_path)
    return results


def card(lib: dict, bg_name: str, name: str, title: str, subtitle: str, cast: list, seconds: int, sounds: list) -> tuple:
    """A short animated clip with its sound: used for the intro and the ending."""
    clip = f"/tmp/{name}.mp4"
    bg = graded(lib["backgrounds"][bg_name], VIVID)
    big, small = title_layer(title, 88, W - 120), title_layer(subtitle, 48, W - 200, "#ffffff")
    proc = subprocess.Popen([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
        "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "superfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-r", "24", clip], stdin=subprocess.PIPE)
    for f in range(seconds * FPS):
        sec = f / FPS
        zoom = 1 + 0.05 * f / (seconds * FPS)  # the picture never freezes
        bw, bh = bg.width / zoom, bg.height / zoom
        frame = bg.resize((W, H), Image.Resampling.BILINEAR,
                          box=((bg.width - bw) / 2, (bg.height - bh) / 2, (bg.width + bw) / 2, (bg.height + bh) / 2))
        rise = (1 - min(1.0, sec / 0.6)) ** 3
        for i, who in enumerate(cast[:2]):
            im = cutout(pick(lib, who, "happy", "idle"), person_height(who, 440))
            breath = 1 + 0.008 * math.sin(sec * 2.4 + i * 2)
            im = im.resize((im.width, round(im.height * breath)), Image.Resampling.BILINEAR)
            place(frame, im, W * (0.82, 0.18)[i] - im.width / 2,
                  H - im.height + 10 + rise * 400)
        place(frame, big, 60, 40 - rise * 300)
        if sec > 0.8:
            place(frame, small, 100, 60 + big.height)
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    if proc.wait():
        raise RuntimeError("ffmpeg failed")
    sfx.mix(sounds, clip + ".wav", seconds=seconds)
    return clip, clip + ".wav"
