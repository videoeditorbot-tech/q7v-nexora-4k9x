"""Daily vertical Short: one hook, one idea, one lesson, in under a minute."""
import argparse
import json
import math
import os
import random
import subprocess
import time
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageDraw

import sfx
from cards import pick, title_layer
from config import CAIRO, CHANNEL_NAME, TG_ASSETS_CHAT_ID
from gemini import QuotaExhausted, ask_json, speak
from guard import check_video, notify, preflight
from props_words import prop_for
from renderer import clean, cutout, lip_sync, person_height, volume
from storyboard_gen import BANNED, CONTENT_RULES, MENTIONS, library, similar, wrong_names
from tg_vault import load_pinned, send_document, send_video

W, H, FPS = 720, 1280, 15
ATTEMPTS = 3
OUT, VOICE, MIX = "/tmp/short.mp4", "/tmp/short.wav", "/tmp/short_mix.wav"
PUBLISH_HOUR = int(os.environ.get("SHORT_PUBLISH_HOUR", "").strip() or 18)  # Cairo time
KINDS = ["معلومة غريبة", "ماذا لو", "غلطة وحلها", "لغز بإجابة في الآخر", "نصيحة سريعة", "حكاية في دقيقة"]


def load_history() -> dict:
    """Shorts keep their own memory, pinned in the assets chat, away from the long episode."""
    return load_pinned(TG_ASSETS_CHAT_ID, "shorts.json", {"topics": [], "published_on": ""})


def save_history(memory: dict) -> None:
    send_document(TG_ASSETS_CHAT_ID, "shorts.json", json.dumps(memory, ensure_ascii=False).encode(), pin=True)


def write_script(history: list, lib: dict) -> dict:
    kind = KINDS[len(history) % len(KINDS)]
    chars = {n: sorted(p) for n, p in lib["characters"].items()}

    def check(d):
        shots = []
        for s in d["shots"]:
            text = str(s.get("text", "")).strip()
            if not text:
                continue
            bg = s.get("bg") if s.get("bg") in lib["backgrounds"] else random.choice(list(lib["backgrounds"]))
            cast = [[c["name"], c.get("pose", "idle")] for c in s.get("chars") or [] if c.get("name") in chars][:2]
            prop = prop_for(text, lib["props"])
            shots.append({"text": text, "bg": bg, "chars": cast, "prop": prop})
        if len(shots) < 5:
            raise ValueError("need at least 5 shots")
        if len(shots[0]["text"].split()) > 7:
            raise ValueError("the opening sentence is too long")
        if "؟" not in shots[-1]["text"] and "?" not in shots[-1]["text"]:
            raise ValueError("the Short must end with a question")
        for s in shots:
            if "الحمام" in s["text"] and "bathroom" in lib["backgrounds"]:
                s["bg"] = "bathroom"
        words = sum(len(s["text"].split()) for s in shots)
        if not 35 <= words <= 75:  # about 20 to 30 seconds
            raise ValueError(f"short script has {words} words")
        found = [w for w in BANNED if w in json.dumps(d, ensure_ascii=False)]
        if found:
            raise ValueError(f"sensitive topic: {found}")
        if wrong_names(json.dumps(d, ensure_ascii=False), list(MENTIONS)):
            raise ValueError("a name that is not allowed")
        if similar(str(d["topic"]), history):
            raise ValueError("this topic was already used")
        return {"topic": str(d["topic"]), "title": str(d["title"]), "hook": str(d["hook"]), "shots": shots}

    prompt = f"""اكتب فيديو يوتيوب شورت كرتون بالعامية المصرية، نوعه "{kind}"، عن المال أو مهارات الحياة اليومية.
{CONTENT_RULES}
ممنوع تكرار: {history[-40:]}
من 45 لـ 60 كلمة، 6 لقطات قصيرة.
اللقطة 1: خطاف من 3 لـ 6 كلمات بس، يصدم أو يثير الفضول على طول، من غير مقدمة.
اللقطة 2 أو 3 بالكتير: اكشف الإجابة أو المفاجأة (خلال أول 7 ثواني).
اللقطات 4 و5: معلومة زيادة أو نتيجة غير متوقعة (صحيحة، من غير أرقام مخترعة).
اللقطة 6: سؤال محدد للمشاهد يرد عليه في التعليقات، مش نصيحة عامة.
الخلفية تبقى مناسبة للكلام (الحنفية في bathroom أو kitchen).
غير تعبير الشخصية (pose) في كل لقطة. جمل عامية سليمة ومفهومة.
ممنوع تذكر معلومة تاريخية أو أصل كلمة إلا لو مشهورة ومؤكدة.
backgrounds={list(lib['backgrounds'])}
characters(name: poses)={chars}
ممنوع تماماً اسم سلمى أو مرسي.
كل شخصية ليها اسم ثابت: omar=عمر، gedo=جدو، teta=تيتا، yassin=ياسين، salma=ريم، mona=منى، baba=عم أحمد.
ارجع JSON واحد: {{"topic": str, "title": str, "hook": "من 2 لـ 5 كلمات", "shots":[{{"text": str, "bg": str, "chars": [{{"name": str, "pose": str}}]}}]}}"""
    return ask_json(prompt, check)


def chunks(text: str, size: int = 4) -> list:
    words = text.split()
    return [" ".join(words[i:i + size]) for i in range(0, len(words), size)]


def cover(path: str) -> Image.Image:
    im = Image.open(path).convert("RGB")
    return im.resize((round(im.width * H / im.height), H), Image.Resampling.LANCZOS)


def render(script: dict, lib: dict) -> None:
    levels, seconds = volume(VOICE)
    total = round(seconds * FPS)
    per_frame = [levels[min(len(levels) - 1, int(f / FPS * len(levels) / seconds))] for f in range(total)]
    loud = sorted(per_frame)[total * 3 // 4] * 0.45
    letters = sum(len(s["text"]) for s in script["shots"])
    hook = title_layer(clean(script["hook"]), 84, W - 40)
    proc = subprocess.Popen([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
        "-r", str(FPS), "-i", "-", "-i", MIX, "-vf", "scale=1080:1920", "-c:v", "libx264",
        "-preset", "superfast", "-crf", "23", "-pix_fmt", "yuv420p", "-r", "30",
        "-af", "loudnorm=I=-14:TP=-1.5", "-ar", "48000", "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart", "-shortest", OUT], stdin=subprocess.PIPE)
    start, done = 0, 0
    for n, shot in enumerate(script["shots"]):
        done += len(shot["text"])
        end = round(total * done / letters)
        bg = cover(lib["backgrounds"][shot["bg"]])
        parts = [title_layer(t, 58, W - 60, "#ffffff") for t in chunks(clean(shot["text"]))]
        count = max(1, end - start)
        for f in range(count):
            t, sec = f / count, f / FPS
            zoom = 1 + 0.03 * t  # barely moving camera, centred
            cw, ch = W / zoom, H / zoom
            left, top = (bg.width - cw) / 2, (H - ch) / 2
            frame = bg.resize((W, H), Image.Resampling.BILINEAR, box=(left, top, left + cw, top + ch))
            talking = per_frame[min(start + f, total - 1)] > loud and (f // 3) % 2 == 0
            two = len(shot["chars"]) == 2
            for i, (name, pose) in enumerate(shot["chars"]):
                drawing = lip_sync(lib["characters"][name], pose, i == 0 and talking)
                im = cutout(drawing, person_height(name, 520))
                cx = W * ((0.73, 0.27)[i] if two else 0.5)
                frame.paste(im, (round(cx - im.width / 2), H - im.height - 40), im)
            if shot["prop"]:
                pop = min(1.0, max(0.0, (sec - 0.3) / 0.25))
                if pop:
                    base = cutout(lib["props"][shot["prop"]], 230)
                    fit = min(1.0, 420 / base.width) * (0.7 + 0.3 * pop)
                    im = base.resize((max(1, round(base.width * fit)), max(1, round(base.height * fit))))
                    frame.paste(im, (round(W / 2 - im.width / 2), round(480 - im.height / 2)), im)
            if count >= FPS * 3 and f >= count * 0.55:
                frame = frame.resize((W, H), Image.Resampling.BICUBIC, box=(60, 100, 660, 100 + 600 * H / W))
            words = parts[min(len(parts) - 1, int(t * len(parts)))]
            # three fixed bands, so nothing covers a face: text, then the object, then people
            if n == 0 and sec < 2.0:
                frame.paste(hook, ((W - hook.width) // 2, 90), hook)
            else:
                frame.paste(words, ((W - words.width) // 2, 150), words)
            # a thin bar shows the Short is almost over, so people stay to the end
            ImageDraw.Draw(frame).rectangle([0, 0, W * (start + f + 1) / total, 9], fill=(255, 201, 40))
            proc.stdin.write(frame.tobytes())
        start = end
    proc.stdin.close()
    if proc.wait():
        raise RuntimeError("ffmpeg failed")


def add_effects(script: dict) -> None:
    """Mix the effects before rendering, at the same cut points the picture uses."""
    seconds = volume(VOICE)[1]
    letters = sum(len(s["text"]) for s in script["shots"])
    at, events = 0, []
    for shot in script["shots"]:
        when = seconds * at / letters
        events.append((when, "whoosh"))
        if shot["prop"]:
            events.append((when + 0.3, "pop"))
        at += len(shot["text"])
    sfx.mix(events, MIX, VOICE)


def publish_time() -> str:
    now = datetime.now(CAIRO)
    target = now.replace(hour=PUBLISH_HOUR, minute=0, second=0, microsecond=0)
    if target < now + timedelta(minutes=10):  # the run started late: publish shortly
        target = now + timedelta(minutes=15)
    return target.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(mode: str) -> None:
    lib, memory = library(), load_history()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if mode == "full" and memory["published_on"] == today:
        print("Today's Short is already uploaded.")
        return
    if mode == "full" and memory.get("uploading") == today:
        notify("⚠️ رفع الشورت ماتأكدش. بص في YouTube Studio. مش هحاول تاني النهارده عشان مايتكررش.")
        return
    script = write_script(memory["topics"], lib)
    speak(" ".join(s["text"] for s in script["shots"]), VOICE, "energetic, fast and curious")
    add_effects(script)
    render(script, lib)
    check_video(OUT, 10)
    send_video(OUT, f"{'تجربة ' if mode == 'preview' else ''}شورت: {script['title']}")
    if mode == "preview":
        return
    from yt_upload import NotUploaded, upload_scheduled_video

    description = f"{script['title']}\n{CHANNEL_NAME}\n#Shorts"
    # written down before uploading: if this can't be saved, nothing is uploaded
    memory = {**memory, "topics": memory["topics"] + [script["topic"]], "uploading": today}
    save_history(memory)
    try:
        video_id = upload_scheduled_video(OUT, f"{script['title'][:90]} #Shorts", description,
                                          ["Shorts", "كرتون"], publish_at=publish_time())
    except NotUploaded:
        save_history({**memory, "uploading": ""})
        raise
    print(f"Uploaded: https://youtube.com/shorts/{video_id}")
    save_history({**memory, "uploading": "", "published_on": today})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["preview", "full"], default="preview")
    mode = parser.parse_args().mode
    for attempt in range(1, ATTEMPTS + 1):
        try:
            preflight()
            run(mode)
            return
        except QuotaExhausted as exc:
            notify("⏳ حصة Gemini المجانية خلصت، هنحاول في التشغيلة الجاية.")
            print(f"Free quota used up, no Short this time.\n{exc}")
            raise SystemExit(1)
        except Exception as exc:
            notify(f"❌ الشورت وقف (محاولة {attempt}/{ATTEMPTS}): {type(exc).__name__}: {str(exc)[:600]}")
            if attempt == ATTEMPTS:
                raise
            time.sleep(60 * attempt)


if __name__ == "__main__":
    main()
