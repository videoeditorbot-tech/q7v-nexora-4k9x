import argparse
import os
import time

from cards import best_thumbnail, card
import channel_links
import publish_calendar
import quality
import recovery
from sequencing import watch_next
from config import (CHANNEL_NAME, MIN_MINUTES, TG_ASSETS_CHAT_ID, TG_BACKUP_CHAT_ID, target_publish_iso_cairo,
                    today_cairo_str)
from gemini import QuotaExhausted, ask_json, speak
from guard import notify, preflight
from packaging import build_description, fallback_package, make_package
from qc import verify_metadata, verify_scenes, verify_thumbnail, verify_video
from looks import look
from renderer import Studio, volume
from props_words import prop_for
from storyboard_gen import (MIN_WORDS, RULES, cast_of, edit_episode, lengthen, library, make_outline, similar,
                            word_count, write_scene)
from tg_vault import download_file_by_id, load_state, save_state, send_document, send_video
from yt_upload import NotUploaded, set_thumbnail, upload_scheduled_video

MIN_SEC, MAX_SEC = round(MIN_MINUTES * 60), 15 * 60  # 5 minutes unless MIN_MINUTES is changed
ATTEMPTS = 3
OUT = "/tmp/episode.mp4"
THUMB = "/tmp/thumbnail.jpg"
ARCHIVE, OLD_TITLES = 5, 90  # episodes kept for extracted Shorts, titles kept against duplicates


def extras(state, lib):
    """Ending and thumbnail, using the people and things of this episode."""
    o = state["outline"]
    shots = [s for scene in state["scenes"] for s in scene.get("shots", [])]
    cast = list(dict.fromkeys(name for s in shots for name, _ in s["chars"])) or list(lib["characters"])
    package = state.get("package") or fallback_package(o)
    label = o.get("format", "")
    concepts = best_thumbnail(lib, package["thumb_texts"], label, shots, cast, THUMB)
    state["thumbnail"] = {k: concepts[0][k] for k in ("layout", "text", "score")}
    state["alternatives"] = [c["path"] for c in concepts[1:]]
    print("Thumbnail checklist scores: " + ", ".join(f"{c['layout']}={c['score']}" for c in concepts))
    outro = card(lib, shots[-1]["bg"], "outro", "اشترك في القناة", CHANNEL_NAME or "وفعّل الجرس علشان يوصلك الجديد",
                 cast, 3, [(0.1, "whoosh"), (0.8, "ding")])
    return None, outro  # no title card: the story starts in the first second


def carried(state: dict) -> dict:
    """Memory that survives from one episode to the next."""
    return {"history": state.get("history", []), "episodes": state.get("episodes", []),
            "titles": state.get("titles", []), "published_on": state.get("published_on", ""),
            "pending_thumbnail": state.get("pending_thumbnail"), "rejected": state.get("rejected")}


def package_episode(state: dict) -> dict:
    """Titles, description text and tags, saved so a later run doesn't ask again."""
    if "package" not in state:
        o = state["outline"]
        story = " ".join(s["text"] for scene in state["scenes"] for s in scene["shots"])
        try:
            package = make_package(o, story)
        except RuntimeError as exc:  # includes a used up quota: never block publishing for this
            print(f"Using the outline title, packaging failed: {str(exc)[:150]}")
            package = fallback_package(o)
        fresh = [c["title"] for c in package["candidates"] if not similar(c["title"], state.get("titles", []))]
        package["title"] = fresh[0] if fresh else f"{package['title'][:80]} - {today_cairo_str()}"
        state["package"] = package
        save_state(state)
    return state["package"]


def archive_record(state: dict, video_id: str, publish_at: str) -> dict:
    """The published script, kept small, so Shorts can be made from it later."""
    o = state["outline"]
    return {"video_id": video_id, "title": state["package"]["title"], "topic": o["topic"],
            "series": o.get("series", ""), "cast": o["cast"], "date": today_cairo_str(),
            "publish_at": publish_at, "style": o.get("format", ""), "thumb": state.get("thumbnail"),
            "timeline": [[round(s.get("seconds", 0), 1), s.get("chapter") or " ".join(s["summary"].split()[:5])]
                         for s in state["scenes"]],
            "scenes": [[{k: s.get(k) for k in ("text", "bg", "chars", "prop")} for s in scene["shots"]]
                       for scene in state["scenes"]]}


def send_alternatives(paths: list) -> None:
    """The unused thumbnail concepts, for a manual A/B test in YouTube Studio."""
    for n, path in enumerate(paths, 1):
        try:
            with open(path, "rb") as f:
                send_document(TG_BACKUP_CHAT_ID, f"thumbnail_alt{n}.jpg", f.read(), "صورة بديلة لتجربة A/B")
        except Exception as exc:
            print(f"Could not send a spare thumbnail: {type(exc).__name__}")


def stage(state: dict, name: str) -> None:
    """Where this episode is: generated, rendered, backed_up, upload_started, upload_confirmed, thumbnail."""
    state.setdefault("stages", {})[name] = recovery.now_iso()


def review_script(state: dict) -> bool:
    """Once per script, before voice and rendering quota is spent. False = rejected and discarded."""
    if state.get("review", {}).get("passed"):
        return True
    o = state["outline"]
    story = " ".join(s["text"] for scene in state["scenes"] for s in scene["shots"])
    earlier = [" ".join(s["text"] for scene in e["scenes"] for s in scene) for e in state.get("episodes", [])]
    result = quality.review(o["title_ar"], story, earlier, ask_json)
    state["review"] = result
    notify(result["report"])
    if result["passed"]:
        save_state(state)
        return True
    day, count = state.get("rejected") or ["", 0]
    memory = carried(state)
    memory["history"] = memory["history"] + [o["topic"]]
    memory["rejected"] = [today_cairo_str(), count + 1 if day == today_cairo_str() else 1]
    save_state({"step": "NEW", **memory})
    notify("🚫 الحلقة ما اتنشرتش لأنها ما عدتش فحص الجودة. هتتكتب حلقة تانية.")
    return False


def retry_thumbnail(state: dict) -> None:
    pending = state.get("pending_thumbnail")
    if not pending:
        return
    try:
        download_file_by_id(pending["file"], THUMB)
        set_thumbnail(pending["video_id"], THUMB)
        state["pending_thumbnail"] = None
    except Exception as exc:
        pending["tries"] = pending.get("tries", 0) + 1
        print(f"Thumbnail still not set: {type(exc).__name__}")
        if pending["tries"] >= 3:
            state["pending_thumbnail"] = None
            notify(f"⚠️ الصورة المصغرة ما اترفعتش، ضيفها من Studio: https://studio.youtube.com/video/"
                   f"{pending['video_id']}/edit")
    save_state(state)


def finalize(state: dict, video_id: str) -> None:
    """The upload is confirmed: remember it first, then thumbnail and messages."""
    upload = state["upload"]
    stage(state, "upload_confirmed")
    record = {**upload["record"], "video_id": video_id}
    done = {"step": "DONE", "history": state["history"] + [upload["topic"]],
            "episodes": (state.get("episodes", []) + [record])[-ARCHIVE:],
            "titles": (state.get("titles", []) + [upload["title"]])[-OLD_TITLES:],
            "published_on": upload["record"]["date"], "video_id": video_id, "stages": state["stages"],
            "pending_thumbnail": {"file": upload["thumbnail"], "video_id": video_id}}
    save_state(done)  # saved first, so a thumbnail problem can't cause a second upload
    try:
        set_thumbnail(video_id, THUMB) if os.path.exists(THUMB) else retry_thumbnail(done)
        if done["pending_thumbnail"]:
            done["pending_thumbnail"] = None
            stage(done, "thumbnail")
            save_state(done)
    except Exception as exc:
        print(f"Thumbnail not set (the channel may need phone verification): {exc}")
    send_alternatives(state.get("alternatives", []))
    notify(f"✅ الحلقة اترفعت: https://youtu.be/{video_id}\nالعناوين المقترحة: {upload['options']}")
    print(f"Uploaded: https://youtu.be/{video_id}")


def recover(state: dict, retry: bool) -> None:
    """An upload was interrupted. Ask YouTube before doing anything."""
    status, video_id = recovery.verify(state.get("upload", {}))
    if status == "found":
        notify("✅ الرفع اللي اتقطع كان وصل YouTube. بكمل من غير رفع تاني.")
        finalize(state, video_id)
    elif status == "absent" and retry:
        state["step"] = "MAKING"
        save_state(state)
        notify("🔁 اتأكدت إن الحلقة مش على القناة. هترفع في التشغيلة دي.")
    elif status == "absent":
        notify("⚠️ الرفع اللي فات ما ظهرش على القناة. بص في Studio، ولو مش موجود ابعت /retry_upload confirm")
    else:
        notify("⚠️ الرفع اللي فات ماتأكدش، ومش قادر أسأل YouTube. مش هرفع تاني عشان مايتكررش. "
               "لو الحلقة مش في Studio فك تثبيت رسالة state.")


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


def label_chapters(state):
    """Attach the outline's short chapter titles, by scene id so dropped scenes don't shift them."""
    labels = state["outline"].get("chapters", [])
    for scene in state["scenes"]:
        if scene["id"] < len(labels):
            scene["chapter"] = labels[scene["id"]]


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
        recover(state, mode == "retry_upload")
        state = load_state()
        if mode != "retry_upload" or state["step"] != "MAKING":
            return
    if mode != "preview":
        retry_thumbnail(state)
    if mode == "retry_upload":
        if state["step"] != "MAKING" or "stages" not in state:
            notify("مفيش رفع متعلق للحلقة الطويلة.")
            return
        mode = "full"
    # checked for every step: a preview after publishing leaves a half made episode behind
    if state.get("published_on") == today_cairo_str() and mode != "preview":
        print("Today's episode is already uploaded.")
        return
    if mode == "full" and state["step"] != "MAKING":
        if publish_calendar.today() not in publish_calendar.load()["long"]["days"]:
            print("No long video is planned today.")
            return
        day, count = state.get("rejected") or ["", 0]
        if day == today_cairo_str() and count >= 2:
            print("Two scripts were rejected today; trying again tomorrow.")
            return
    if state["step"] in ("NEW", "DONE") or state.get("rules") != RULES:
        previous = [e["topic"] for e in state.get("episodes", [])[-3:]]
        outline = make_outline(state["history"], lib, previous=previous)
        state = {"step": "MAKING", "rules": RULES, **carried(state), "outline": outline,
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
    if not review_script(state):
        return
    for i in range(len(state["scenes"])):
        make_voice(state, i, lib)
    top_up_seconds(state, lib)
    stage(state, "generated")
    studio = Studio(lib, state["outline"].get("format", ""), len(state["scenes"]))
    for i in range(len(state["scenes"])):
        studio.add(state["scenes"][i]["shots"], make_voice(state, i, lib))
    while sum(s["seconds"] for s in state["scenes"]) > MAX_SEC:
        studio.drop(-2)  # keep the ending
        del state["scenes"][-2]

    package = package_episode(state)
    seconds = studio.join(OUT, *extras(state, lib))
    print(f"Video length: {seconds / 60:.1f} minutes")
    o = state["outline"]
    stage(state, "rendered")
    if state.get("backed_up") != package["title"]:  # a resumed run doesn't send the same file again
        send_video(OUT, package["title"])  # before YouTube, so you get it even if the upload fails
        state["backed_up"] = package["title"]
        stage(state, "backed_up")
        save_state(state)
    label_chapters(state)
    playlist, links = channel_links.context({**o, "series": o.get("series", "")}, state.get("episodes", []))
    description = build_description(package, state["scenes"], o.get("series", ""), CHANNEL_NAME,
                                    playlist, watch_next(links))
    verify_scenes(state["scenes"], lib)
    verify_video(OUT, MIN_SEC, MAX_SEC + 30, (1280, 720))
    verify_metadata(package["title"], description, package["tags"], state.get("titles", []))
    verify_thumbnail(THUMB)
        plan = publish_calendar.load()["long"]
    publish_at = target_publish_iso_cairo(
        plan["hour"],
        allowed_days=plan["days"]
    )
    with open(THUMB, "rb") as f:
        thumbnail_file = send_document(TG_ASSETS_CHAT_ID, "thumbnail.jpg", f.read())
    stage(state, "upload_started")
    record = archive_record(state, "", publish_at)
    state["upload"] = {"title": package["title"], "started": state["stages"]["upload_started"], "topic": o["topic"],
                       "record": record, "thumbnail": thumbnail_file,
                       "options": " | ".join(c["title"] for c in package["candidates"])}
    state["step"] = "UPLOADING"
    save_state(state)
    try:
        video_id = upload_scheduled_video(OUT, package["title"], description, package["tags"],
                                          publish_at=publish_at)
    except NotUploaded:
        state["step"] = "MAKING"  # nothing reached YouTube: a later run may try again
        save_state(state)
        raise
    finalize(state, video_id)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["preview", "full", "redo", "retry_upload"], default="preview")
    mode = parser.parse_args().mode
    for attempt in range(1, ATTEMPTS + 1):
        try:
            preflight()
            if mode == "redo":  # you deleted the video yourself: forget today, keep the used topics
                memory = carried(load_state())
                del memory["published_on"]
                gone = [e["title"] for e in memory["episodes"] if e["date"] == today_cairo_str()]
                memory["episodes"] = [e for e in memory["episodes"] if e["title"] not in gone]
                memory["titles"] = [t for t in memory["titles"] if t not in gone]
                save_state({"step": "NEW", **memory})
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
