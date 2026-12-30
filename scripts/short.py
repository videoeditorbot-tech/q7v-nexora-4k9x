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
from cards import title_layer
from config import CAIRO, CHANNEL_NAME, TG_ASSETS_CHAT_ID
from gemini import QuotaExhausted, ask_json, speak
import publish_calendar
import quality
import recovery
from extract import next_moment, write_from_episode
from guard import notify, preflight
from guidance import guidance
from packaging import clean_tags, safe_text
from qc import verify_metadata, verify_video
from series import SERIES, playlist_link
from props_words import prop_for
from renderer import clean, cutout, lip_sync, person_height, volume
from shortscript import check_short, short_prompt
from storyboard_gen import library
from tg_vault import load_pinned, load_state, send_document, send_video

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


def write_script(history: list, lib: dict, titles: list = ()) -> dict:
    kind = KINDS[len(history) % len(KINDS)]
    prompt, extra = short_prompt(kind, history, lib), guidance("short")
    script = ask_json(f"{prompt}\n{extra}" if extra else prompt, lambda d: check_short(d, history, lib, titles))
    return {**script, "kind": kind}


def choose_script(memory: dict, lib: dict, source: str) -> dict:
    """source: new, episode, alternate or episode-only. Falls back to a new idea, except for episode-only."""
    made = len(memory["topics"]) + len(memory.get("extracted_topics", []))
    if source in ("episode", "episode-only") or (source == "alternate" and made % 2):
        try:
            moment = next_moment(load_state().get("episodes", []), memory.get("extracted", []))
            if moment:
                return write_from_episode(moment, memory.get("extracted_topics", []), lib, memory.get("titles", []))
            print("No strong published episode moment is ready.")
        except QuotaExhausted:
            raise
        except RuntimeError as exc:
            print(f"Could not use an episode: {str(exc)[:200]}")
    if source == "episode-only":
        return None  # an extracted-only day: better no Short than a filler one
    return write_script(memory["topics"], lib, memory.get("titles", []))


def transition(frame: Image.Image, previous: Image.Image, shot: int, f: int) -> Image.Image:
    """A quarter of a second between shots: slide, punch-in or flash, in turn."""
    length = FPS // 4
    if previous is None or f >= length:
        return frame
    left = 1 - (f + 1) / (length + 1)
    if shot % 3 == 1:  # the new shot slides in over the old one
        out = previous.copy()
        out.paste(frame, (round(W * left * left), 0))
        return out
    if shot % 3 == 2:  # punch in
        zoom = 1 + 0.18 * left
        cw, ch = W / zoom, H / zoom
        return frame.resize((W, H), Image.Resampling.BILINEAR,
                            box=((W - cw) / 2, (H - ch) / 2, (W + cw) / 2, (H + ch) / 2))
    return Image.blend(frame, Image.new("RGB", (W, H), "white"), 0.6 * left)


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
    start, done, previous = 0, 0, None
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
            clean_frame = frame
            frame = transition(frame, previous, n, f)
            if frame is clean_frame:
                frame = frame.copy()
            ImageDraw.Draw(frame).rectangle([0, 0, W * (start + f + 1) / total, 9], fill=(255, 201, 40))
            proc.stdin.write(frame.tobytes())
        previous = clean_frame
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


def publish_time(
    hour: int = PUBLISH_HOUR,
    allowed_days: list[str] | None = None
) -> str:
    now = datetime.now(CAIRO)
    target = now.replace(hour=hour, minute=0, second=0, microsecond=0)

    if target < now + timedelta(minutes=10):
        target = now + timedelta(minutes=15)

    if allowed_days is not None:
        if not allowed_days:
            raise RuntimeError("No allowed Short publishing days configured")

        days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

        for _ in range(7):
            if days[target.weekday()] in allowed_days:
                break

            target = (target + timedelta(days=1)).replace(
                hour=hour, minute=0, second=0, microsecond=0
            )
        else:
            raise RuntimeError("Could not find an allowed Short publishing day")

    return target.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def short_description(script: dict) -> str:
    parts = [script["title"], script["shots"][-1]["text"]]
    if script.get("source"):
        parts.append(f"من حلقة: {script['source']['title']}\nhttps://youtu.be/{script['source']['video_id']}")
    series = script.get("series", "")
    if series in SERIES:
        parts.append(f"{SERIES[series]['name']}\n{playlist_link(series)}".strip())
    parts.append(f"اشترك في {CHANNEL_NAME or 'القناة'} للمزيد")
    return safe_text("\n\n".join(parts + ["#Shorts"]))


def finalize(memory: dict, video_id: str) -> None:
    """The upload is confirmed: move the waiting details into the Short history."""
    pending = memory.pop("pending")
    record = {**pending["record"], "video_id": video_id}
    save_history({**memory, "uploading": "", "published_on": pending["record"]["date"],
                  "videos": (memory.get("videos", []) + [record])[-200:]})
    if record["source"]:
        notify(f"🔗 ضيف Related video للشورت من YouTube Studio:\nالشورت: https://youtube.com/shorts/{video_id}\n"
               f"الحلقة: https://youtu.be/{record['source']}")


def recover(memory: dict, retry: bool) -> None:
    """A Short upload was interrupted. Ask YouTube; never guess."""
    status, video_id = recovery.verify(memory.get("pending", {}))
    if status == "found":
        finalize(memory, video_id)
        notify("✅ الشورت اللي رفعه اتقطع كان وصل YouTube.")
    elif status == "absent" and retry:
        memory.update(memory.pop("pending").get("before", {}))
        save_history({**memory, "uploading": ""})
        notify("🔁 اتأكدت إن الشورت مش على القناة، هعمل شورت من جديد.")
    else:
        notify("⚠️ رفع الشورت ماتأكدش. بص في Studio، ولو مش موجود ابعت /retry_upload short confirm")


def run(mode: str, source: str = "new") -> None:
    lib, memory = library(), load_history()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    retry = mode == "retry_upload"
    if retry and not memory.get("pending"):
        notify("مفيش رفع متعلق للشورت.")
        return
    if mode != "preview" and memory.get("pending"):
        recover(memory, retry)
        memory = load_history()
    if retry:
        if memory.get("pending"):
            return
        mode = "full"
    hour = PUBLISH_HOUR
    allowed_days = None
    if mode == "full":
        slot = publish_calendar.short_slot(source)
        if not slot:
            print("No Short is planned today.")
            return
        source, hour = slot
        plan = publish_calendar.load()
        calendar_kind = "extracted" if source == "episode-only" else "short"
        allowed_days = plan[calendar_kind]["days"]
    if mode == "full" and memory["published_on"] == today:
        print("Today's Short is already uploaded.")
        return
    if mode == "full" and memory.get("uploading") == today:
        notify("⚠️ رفع الشورت ماتأكدش. بص في YouTube Studio. مش هحاول تاني النهارده عشان مايتكررش.")
        return
    script = choose_script(memory, lib, source)
    if script is None:
        return
    story = " ".join(s["text"] for s in script["shots"])
    result = quality.review(script["title"], story, [], ask_json)  # before any voice quota
    if not result["passed"]:
        notify(result["report"])
        raise quality.QualityError(result["report"])
    speak(" ".join(s["text"] for s in script["shots"]), VOICE, "energetic, fast and curious")
    add_effects(script)
    render(script, lib)
    send_video(OUT, f"{'تجربة ' if mode == 'preview' else ''}شورت: {script['title']}")
    title = f"{script['title'][:90]} #Shorts"
    description = short_description(script)
    tags = clean_tags(["Shorts", "كرتون", *script.get("tags", [])])
    verify_video(OUT, 10, 60, (1080, 1920))
    verify_metadata(title, description, tags)
    if mode == "preview":
        return
    from yt_upload import NotUploaded, upload_scheduled_video

    # written down before uploading: if this can't be saved, nothing is uploaded
    updated = {**memory, "uploading": today, "titles": (memory.get("titles", []) + [script["title"]])[-90:]}
    if script.get("source"):  # extracted Shorts keep their own history
        updated["extracted"] = memory.get("extracted", []) + [script["source"]["moment"]]
        updated["extracted_topics"] = memory.get("extracted_topics", []) + [script["topic"]]
    else:
        updated["topics"] = memory["topics"] + [script["topic"]]
    updated["pending"] = {
        "title": title, "started": recovery.now_iso(),
        "record": {"title": title, "topic": script["topic"], "series": script.get("series", ""),
                   "kind": script.get("kind", ""), "source": (script.get("source") or {}).get("video_id", ""),
                   "date": today},
        # restored if YouTube confirms the video never arrived
        "before": {k: memory.get(k, []) for k in ("titles", "topics", "extracted", "extracted_topics")}}
    save_history(updated)
    try:
        video_id = upload_scheduled_video(
            OUT,
            title,
            description,
            tags,
            publish_at=publish_time(hour, allowed_days)
        )
    except NotUploaded:
        save_history({**memory, "uploading": ""})  # nothing reached YouTube: keep the idea
        raise
    print(f"Uploaded: https://youtube.com/shorts/{video_id}")
    finalize(updated, video_id)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["preview", "full", "retry_upload"], default="preview")
    parser.add_argument("--source", choices=["new", "episode", "alternate"],
                        default=os.environ.get("SHORT_SOURCE", "").strip() or "new")
    args = parser.parse_args()
    mode = args.mode
    for attempt in range(1, ATTEMPTS + 1):
        try:
            preflight()
            run(mode, args.source)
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
