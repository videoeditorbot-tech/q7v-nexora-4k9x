import argparse
import os
import time

from cards import card, thumbnail
from config import CHANNEL_NAME, PUBLISH_HOUR, TG_ASSETS_CHAT_ID, TG_BACKUP_CHAT_ID, today_cairo_str
from gemini import QuotaExhausted, speak
from guard import chapters, check_video, notify, preflight
from looks import look
from renderer import Studio, volume
from props_words import prop_for
from storyboard_gen import (MIN_WORDS, RULES, cast_of, edit_episode, lengthen, library, make_outline, word_count,
                            write_scene)
from tg_vault import download_file_by_id, load_state, save_state, send_document, send_video
from yt_upload import NotUploaded, set_thumbnail, upload_scheduled_video

MIN_SEC, MAX_SEC = 300, 15 * 60  # never under 5 minutes
ATTEMPTS = 3
OUT = "/tmp/episode.mp4"
THUMB = "/tmp/thumbnail.jpg"


def extras(state, lib):
    """Ending and thumbnail, using the people and things of this episode."""
    o = state["outline"]
    shots = [s for scene in state["scenes"] for s in scene.get("shots", [])]
    cast = list(dict.fromkeys(name for s in shots for name, _ in s["chars"])) or list(lib["characters"])
    prop = next((s["prop"] for s in shots if s.get("prop")), None)
    title = o.get("thumb_ar") or o["title_ar"]
    label = o.get("format", "")
    thumbnail(lib, title, label, shots[0]["bg"], cast, prop, THUMB)
    outro = card(lib, shots[-1]["bg"], "outro", "اشترك في القناة", CHANNEL_NAME or "وفعّل الجرس علشان يوصلك الجديد",
                 cast, 3, [(0.1, "whoosh"), (0.8, "ding")])
    return None, outro  # no title card: the story starts in the first second


def write_scripts(state, lib, upto=None):
    """The whole story first (saved scene by scene), then one editing pass, then the voice."""
    scenes = state["scenes"]
    for k, scene in enumerate(scenes[:upto]):
        if "shots" not in scene:
            earlier = [s["text"] for done in scenes[:k] for s in done["shots"]]
            scene["shots"] = write_scene(state["outline"], k, lib, earlier)
            save_state(state)
    if upto is None and not state.get("edited"):
        edit_episode([s for s in scenes if "audio" not in s], lib, state["outline"]["cast"])
        state["scenes"] = [s for s in scenes if s["shots"]]
        top_up_words(state, lib)
        state["edited"] = True
        save_state(state)


def top_up_words(state, lib):
    """Lengthen the shortest scenes before any voice quota is spent on them."""
    scenes = state["scenes"]
    for k in sorted(range(len(scenes) - 1), key=lambda i: word_count(scenes[i]["shots"])):
        if sum(word_count(s["shots"]) for s in scenes) >= MIN_WORDS:
            return
        if "audio" not in scenes[k] and lengthen(state["outline"], scenes, k, lib):
            save_state(state)


def top_up_seconds(state, lib):
    """The real voice is known before rendering: if short, redo only some scenes, keep the rest."""
    scenes = state["scenes"]
    for k in sorted(range(len(scenes) - 1), key=lambda i: scenes[i]["seconds"]):
        if sum(s["seconds"] for s in scenes) >= MIN_SEC + 5:
            return
        if lengthen(state["outline"], scenes, k, lib):
            del scenes[k]["audio"]
            make_voice(state, k, lib)
    total = sum(s["seconds"] for s in scenes)
    if total < MIN_SEC + 5:  # progress is saved; the next attempt continues from here
        raise RuntimeError(f"Story is still {total:.0f}s after lengthening, will try again")


def make_voice(state, i, lib):
    """Voice for one scene, saved at once so a later run can resume."""
    scene = state["scenes"][i]
    path = f"/tmp/scene_{scene['id']}.wav"
    if "audio" not in scene:
        speak(" ".join(s["text"] for s in scene["shots"]), path, look(state["outline"].get("format"))["voice"])
        with open(path, "rb") as f:
            scene["audio"] = send_document(TG_ASSETS_CHAT_ID, os.path.basename(path), f.read())
        scene["seconds"] = volume(path)[1]
        save_state(state)
    else:
        download_file_by_id(scene["audio"], path)
    # a drawing may have been renamed since the script was written
    previous = []
    cast = [c for c in state["outline"]["cast"] if c in lib["characters"]] or list(lib["characters"])
    for shot in scene["shots"]:
        if shot["bg"] not in lib["backgrounds"]:
            shot["bg"] = next(iter(lib["backgrounds"]))
        # also repairs scripts saved by older code: empty casts and wrong objects
        shot["chars"] = previous = cast_of(shot["chars"], shot["text"], cast, previous)
        shot["prop"] = prop_for(shot["text"], lib["props"])
    return path


def run(mode: str):
    lib = library()
    state = load_state()
    if state["step"] == "UPLOADING" and mode != "preview":
        # the last run stopped during the upload: uploading again could publish it twice
        notify("⚠️ الرفع اللي فات ماتأكدش. افتح YouTube Studio: لو الحلقة موجودة سيبها، "
               "ولو مش موجودة فك تثبيت رسالة state في جروب الحالة.")
        return
    if state["step"] in ("NEW", "DONE") or state.get("rules") != RULES:
        if state.get("published_on") == today_cairo_str() and mode != "preview":
            print("Today's episode is already uploaded.")
            return
        outline = make_outline(state["history"], lib)
        state = {"step": "MAKING", "rules": RULES, "history": state["history"], "outline": outline,
                 "scenes": [{"id": i, "summary": s} for i, s in enumerate(outline["scenes"])]}
        save_state(state)

    if mode == "preview":  # first scene only, sent to the backup chat
        studio = Studio(lib, state["outline"].get("format", ""), len(state["scenes"]))
        write_scripts(state, lib, upto=1)
        audio = make_voice(state, 0, lib)
        studio.add(state["scenes"][0]["shots"], audio)
        studio.join(OUT, *extras(state, lib))
        with open(THUMB, "rb") as f:
            send_document(TG_BACKUP_CHAT_ID, "thumbnail.jpg", f.read(), "الصورة المصغرة")
        send_video(OUT, "تجربة: أول مشهد")
        return

    write_scripts(state, lib)
    for i in range(len(state["scenes"])):
        make_voice(state, i, lib)
    top_up_seconds(state, lib)
    studio = Studio(lib, state["outline"].get("format", ""), len(state["scenes"]))
    for i in range(len(state["scenes"])):
        studio.add(state["scenes"][i]["shots"], make_voice(state, i, lib))
    while sum(s["seconds"] for s in state["scenes"]) > MAX_SEC:
        studio.drop(-2)  # keep the ending
        del state["scenes"][-2]

    seconds = studio.join(OUT, *extras(state, lib))
    print(f"Video length: {seconds / 60:.1f} minutes")
    o = state["outline"]
    check_video(OUT, MIN_SEC)
    send_video(OUT, o["title_ar"])  # before YouTube, so you get it even if the upload fails
    description = f"{o['description_ar']}\n\n{chapters(state['scenes'], 0)}"
    state["step"] = "UPLOADING"
    save_state(state)
    try:
        state["video_id"] = upload_scheduled_video(OUT, o["title_ar"], description,
                                                   o.get("tags", []), PUBLISH_HOUR)
    except NotUploaded:
        state["step"] = "MAKING"  # nothing reached YouTube: a later run may try again
        save_state(state)
        raise
    state = {"step": "DONE", "history": state["history"] + [o["topic"]],
             "published_on": today_cairo_str(), "video_id": state["video_id"]}
    save_state(state)  # saved first, so a thumbnail problem can't cause a second upload
    try:
        set_thumbnail(state["video_id"], THUMB)
    except Exception as exc:
        print(f"Thumbnail not set (the channel may need phone verification): {exc}")
    notify(f"✅ الحلقة اترفعت: https://youtu.be/{state['video_id']}")
    print(f"Uploaded: https://youtu.be/{state['video_id']}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["preview", "full", "redo"], default="preview")
    mode = parser.parse_args().mode
    for attempt in range(1, ATTEMPTS + 1):
        try:
            preflight()
            if mode == "redo":  # you deleted the video yourself: forget today, keep the used topics
                save_state({"step": "NEW", "history": load_state().get("history", [])})
                mode = "full"  # only reset once, retries keep their progress
            run(mode)
            return
        except QuotaExhausted as exc:
            notify("⏳ حصة Gemini المجانية خلصت. الشغل اتحفظ وهيكمل في التشغيلة الجاية.")
            print(f"Free quota used up. Progress is saved; the next run continues.\n{exc}")
            return
        except Exception as exc:
            notify(f"❌ الحلقة الطويلة وقفت (محاولة {attempt}/{ATTEMPTS}): {type(exc).__name__}: {str(exc)[:600]}")
            if attempt == ATTEMPTS:
                raise
            time.sleep(60 * attempt)


if __name__ == "__main__":
    main()
