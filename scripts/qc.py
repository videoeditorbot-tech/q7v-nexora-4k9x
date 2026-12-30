"""Last checks before anything is published. Any failure raises QCError and nothing is uploaded."""
import json
import os
import re
import subprocess

from PIL import Image

from guard import check_video
from storyboard_gen import similar

THUMB_BYTES = 2 * 1024 * 1024  # YouTube's thumbnail limit


class QCError(RuntimeError):
    pass


def probe(path: str) -> dict:
    res = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "format=duration:stream=codec_type,width,height,duration", "-of", "json", path],
                         capture_output=True, text=True)
    if res.returncode:
        raise QCError("video file is corrupted (ffprobe cannot read it)")
    return json.loads(res.stdout)


def verify_video(path: str, min_seconds: float, max_seconds: float, size: tuple) -> float:
    """Integrity, audio, length, shape and black or missing pictures."""
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        raise QCError("video file is missing or empty")
    info = probe(path)
    streams = {s["codec_type"]: s for s in info.get("streams", [])}
    if "video" not in streams or "audio" not in streams:
        raise QCError("video or audio stream is missing")
    if (streams["video"].get("width"), streams["video"].get("height")) != size:
        raise QCError(f"wrong picture size, expected {size[0]}x{size[1]}")
    seconds = float(info["format"]["duration"])
    if seconds > max_seconds:
        raise QCError(f"video is too long ({seconds:.0f}s)")
    picture = float(streams["video"].get("duration") or seconds)
    sound = float(streams["audio"].get("duration") or seconds)
    if abs(picture - sound) > max(3.0, seconds * 0.02):
        raise QCError(f"picture ({picture:.0f}s) and sound ({sound:.0f}s) do not match, a scene may be missing")
    check_video(path, min_seconds)  # the older short / silent check
    res = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-xerror", "-i", path,
                          "-vf", "blackdetect=d=2:pix_th=0.03", "-af", "anull", "-f", "null", "-"],
                         capture_output=True, text=True, errors="replace")
    if res.returncode:
        raise QCError("video does not decode cleanly")
    if "black_start" in res.stderr:
        raise QCError("video has a black section, a scene may be broken")
    return seconds


def verify_scenes(scenes: list, lib: dict) -> None:
    if not scenes:
        raise QCError("there are no scenes")
    for n, scene in enumerate(scenes, 1):
        if not scene.get("shots") or not scene.get("seconds", 0) > 0:
            raise QCError(f"scene {n} is missing its script or voice")
        for shot in scene["shots"]:
            if not shot.get("text", "").strip() or shot.get("bg") not in lib["backgrounds"]:
                raise QCError(f"scene {n} has an empty line or a missing background")
            if any(name not in lib["characters"] for name, _ in shot.get("chars", [])):
                raise QCError(f"scene {n} uses a missing character")


def verify_metadata(title: str, description: str, tags: list, old_titles: list = ()) -> None:
    if not title.strip() or len(title) > 100 or re.search(r"[<>]", title):
        raise QCError("title is empty, too long or has forbidden characters")
    if not description.strip() or len(description.encode("utf-8")) > 5000 or re.search(r"[<>]", description):
        raise QCError("description is empty, too long or has forbidden characters")
    if sum(len(t) + 2 for t in tags) > 500:
        raise QCError("tags are too long")
    if similar(title, list(old_titles)):
        raise QCError("a video with almost the same title was already published")


def verify_thumbnail(path: str) -> None:
    try:
        with Image.open(path) as im:
            im.load()
            shape = im.size
    except Exception as exc:
        raise QCError("thumbnail is missing or broken") from exc
    if shape != (1280, 720) or os.path.getsize(path) > THUMB_BYTES:
        raise QCError("thumbnail has the wrong size")
