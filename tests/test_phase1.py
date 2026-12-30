import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image

from conftest import FakeTelegram, tone

import cards
import extract
import guard
import packaging
import qc
import run_pipeline
import series
import short
import shortscript
import storyboard_gen
import tg_vault
import yt_upload

LIB = storyboard_gen.library()
SCORES = dict.fromkeys(packaging.CRITERIA, 8)
LINES = [
    "المحفظة اختفت من على الترابيزة وعمر محتاج الفلوس حالاً",
    "جدو قال لعمر يهدى ويفتكر آخر مكان كان فيه الصبح",
    "فجأة لقى الكيس فاضي والمفتاح مرمي جنب باب البيت",
    "عمر رجع السوق يسأل البياع عن اللي حصل هناك بالظبط",
    "البياع ضحك وقال إن فيه ولد صغير سأل عليه امبارح",
    "وفي الآخر طلعت المحفظة في الشنطة القديمة تحت السرير",
    "ومن يومها وعمر بيحط كل حاجة في مكانها قبل ما ينام",
]


def outline_reply():
    return {"topic": "المحفظة الضايعة", "title_ar": "المحفظة راحت فين؟", "thumb_ar": "المحفظة اختفت",
            "description_ar": "عمر بيدور على محفظته.", "tags": ["حكايات", "توفير"], "goal": "يلاقي المحفظة",
            "hook": "المحفظة اختفت", "promise": "هنعرف المحفظة فين",
            "chapters": [f"محطة رقم {i}" for i in range(storyboard_gen.SCENES)], "roles": "عمر البطل",
            "cast": ["omar", "gedo"], "scenes": [f"حدث مختلف {i} " * 3 for i in range(storyboard_gen.SCENES)]}


def judge(mark=8):
    return {"scores": dict.fromkeys(["hook", "coherence", "accuracy", "originality", "title", "policy"], mark),
            "problems": []}


def short_model(prompt, check):
    return check(judge() if "مراجع جودة" in prompt else short_reply())


def fake_story_model():
    count = [0]

    def ask(prompt, check=lambda d: d):
        if "مراجع جودة" in prompt:
            return check(judge())
        if "خطة حلقة" in prompt:
            return check(outline_reply())
        if "إنت مونتير" in prompt:
            return check({"delete": [], "fix": {}})
        if "محرر قناة" in prompt:
            return check({"titles": [{"title": "المحفظة اختفت من البيت!", "scores": SCORES},
                                     {"title": "فين محفظة عمر؟", "scores": {**SCORES, "curiosity": 10}},
                                     {"title": "مش هتصدق اللي حصل", "scores": SCORES}],
                          "summary": "عمر بيدور على محفظته الضايعة.", "keywords": ["المحفظة", "الفلوس"],
                          "tags": ["حكايات"], "thumb_texts": ["المحفظة فين؟", "اختفت فجأة", "دور معانا"]})
        n = count[0]
        count[0] += 1
        shots = [{"text": LINES[(n + j) % len(LINES)] + f". رقم{n}{j} " + " ".join(f"ك{n}{j}{x}" for x in range(14)),
                  "bg": ["home", "market", "street"][j], "chars": [{"name": "omar", "pose": "idle"}]}
                 for j in range(3)]
        return check({"shots": shots})
    return ask


def fake_uploader(monkeypatch, fail=None):
    uploads = []

    def upload(path, title, description, tags, hour=18, publish_at=None):
        if fail:
            raise fail
        uploads.append({"path": path, "title": title, "description": description, "tags": tags, "at": publish_at})
        return f"vid{len(uploads)}"

    monkeypatch.setattr(run_pipeline, "upload_scheduled_video", upload)
    monkeypatch.setattr(yt_upload, "upload_scheduled_video", upload)
    monkeypatch.setattr(run_pipeline, "set_thumbnail", lambda *a: uploads.append("thumbnail"))
    return uploads


@pytest.fixture
def world(monkeypatch):
    tg = FakeTelegram()
    for module in (tg_vault, run_pipeline, short):
        for name in ("send_document", "download_file_by_id"):
            if hasattr(module, name):
                monkeypatch.setattr(module, name, getattr(tg, name))

    def load(chat, filename, default):
        return json.loads(tg.pinned[filename]) if filename in tg.pinned else default

    monkeypatch.setattr(tg_vault, "load_pinned", load)
    monkeypatch.setattr(short, "load_pinned", load)
    for module in (run_pipeline, short):
        monkeypatch.setattr(module, "send_video", lambda path, caption: tg.videos.append(caption))
        monkeypatch.setattr(module, "notify", tg.messages.append)
        monkeypatch.setattr(module, "speak", lambda text, path, style=None: tone(path, len(text.split()) * 0.3))
    monkeypatch.setattr(storyboard_gen, "ask_json", fake_story_model())
    monkeypatch.setattr(run_pipeline, "ask_json", fake_story_model())
    monkeypatch.setattr(packaging, "ask_json", fake_story_model())
    return tg


# ---------- story ----------
def test_opening_rules():
    assert storyboard_gen.weak_opening("أهلاً بيكم في القناة. المحفظة ضاعت")
    assert storyboard_gen.weak_opening(" ".join(["كلمة"] * 20))
    assert not storyboard_gen.weak_opening("المحفظة اختفت! وعمر محتاجها.")


def test_series_rotate_and_reach_every_style():
    picks = [series.pick_series(n, LIB["characters"]) for n in range(64)]
    assert set(picks) == set(series.SERIES)
    assert len({(n % 8, p) for n, p in enumerate(picks)}) == 32  # every style meets every series
    assert "grandpa" not in {series.pick_series(n, ["omar"]) for n in range(12)}


def test_playlists_are_never_duplicated(monkeypatch):
    monkeypatch.setenv("PLAYLISTS_JSON", '{"money":"PL1234567890","life":"PL1234567890","x":"PLabcdefghij"}')
    assert series.playlist_ids() == {"money": "PL1234567890"}
    monkeypatch.setenv("PLAYLISTS_JSON", "not json")
    assert series.playlist_link("money") == ""


# ---------- titles and description ----------
def test_title_selection_rejects_clickbait_and_inaccuracy():
    assert packaging.score_title({"title": "مش هتصدق", "scores": SCORES}, []) == 0
    assert packaging.score_title({"title": "فين المحفظة", "scores": {**SCORES, "accuracy": 3}}, []) == 0
    assert packaging.score_title({"title": "فين المحفظة", "scores": SCORES}, []) == 8


def test_description_and_chapters(monkeypatch):
    monkeypatch.setenv("PLAYLISTS_JSON", '{"money":"PL1234567890"}')
    scenes = [{"seconds": 40, "summary": "ملخص", "chapter": f"جزء {i}"} for i in range(4)]
    text = packaging.build_description({"summary": "ملخص <قصير>", "keywords": ["توفير"]}, scenes, "money", "القناة")
    assert "0:00 جزء 0" in text and "2:00 جزء 3" in text and "list=PL1234567890" in text
    assert "<" not in text and "اشترك" in text
    assert packaging.timestamps(scenes[:2]) == ""  # YouTube needs at least three


# ---------- quality control ----------
def make_video(path, seconds=12, size="1280x720", color="blue", audio=True):
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color={color}:s={size}:d={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=d={seconds}"]
    subprocess.run(cmd + ["-pix_fmt", "yuv420p", "-shortest", str(path)], check=True)
    return str(path)


def test_video_checks(tmp_path):
    good = make_video(tmp_path / "good.mp4")
    assert qc.verify_video(good, 10, 60, (1280, 720)) > 11
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(open(good, "rb").read()[:3000])
    for path, args in [(broken, {}), (make_video(tmp_path / "mute.mp4", audio=False), {}),
                       (make_video(tmp_path / "black.mp4", color="black"), {}),
                       (make_video(tmp_path / "tall.mp4", size="720x1280"), {}),
                       (good, {"minimum": 100}), (tmp_path / "none.mp4", {})]:
        with pytest.raises((qc.QCError, RuntimeError)):
            qc.verify_video(str(path), args.get("minimum", 10), 60, (1280, 720))


def test_scene_metadata_and_thumbnail_checks(tmp_path):
    with pytest.raises(qc.QCError):
        qc.verify_scenes([{"shots": [], "seconds": 3}], LIB)
    with pytest.raises(qc.QCError):
        qc.verify_metadata("المحفظة راحت فين", "وصف", [], ["المحفظة راحت فين"])
    with pytest.raises(qc.QCError):
        qc.verify_thumbnail(str(tmp_path / "missing.jpg"))


# ---------- thumbnail ----------
def test_thumbnail_concepts(tmp_path):
    shots = [{"text": "فجأة المحفظة ضاعت!", "bg": "home", "chars": [["omar", "idle"]], "prop": "wallet"},
             {"text": "عمر محتار", "bg": "market", "chars": [["omar", "idle"], ["gedo", "idle"]], "prop": None}]
    out = str(tmp_path / "t.jpg")
    results = cards.best_thumbnail(LIB, ["المحفظة فين؟", "اختفت فجأة"], "لغز", shots, ["omar", "gedo"], out)
    assert len(results) == 3 and results[0]["score"] == max(r["score"] for r in results)
    qc.verify_thumbnail(out)
    for r in results:
        shutil.copy(r["path"], f"/tmp/review_{r['layout']}.jpg")


# ---------- Shorts ----------
def short_reply(**changes):
    texts = ["محفظتك بتفضى من غير ما تحس!", "السبب هو المشتريات الصغيرة اللي بتتكرر كل يوم",
             "كوباية قهوة وكيس حلويات يبقوا مبلغ كبير", "اكتب كل حاجة بتشتريها لمدة أسبوع واحد",
             "هتلاقي حاجات كتير كان ممكن تستغنى عنها", "إنت أكتر حاجة صغيرة بتصرف عليها إيه؟"]
    reply = {"topic": "المصاريف الصغيرة", "title": "فلوسك بتروح فين؟", "hook": "فلوسك فين", "series": "money",
             "shots": [{"text": t, "bg": "home", "chars": [{"name": "omar", "pose": "happy"}]} for t in texts],
             "titles": [{"title": "المصاريف الصغيرة بتاكل فلوسك", "scores": SCORES}]}
    return {**reply, **changes}


def test_short_rules():
    assert shortscript.check_short(short_reply(), [], LIB)["title"] == "المصاريف الصغيرة بتاكل فلوسك"
    vague = short_reply()
    vague["shots"][-1]["text"] = "قولنا بقى في التعليقات إيه رأيك؟"
    for bad, history in [(vague, []), (short_reply(), ["المصاريف الصغيرة"])]:
        with pytest.raises(ValueError):
            shortscript.check_short(bad, history, LIB)


def episode(days_old, scenes=3):
    at = (datetime.now(timezone.utc) - timedelta(days=days_old)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"video_id": f"ep{days_old}", "title": "حلقة", "publish_at": at,
            "scenes": [[{"text": f"{LINES[i]}", "bg": "home", "chars": [["omar", "surprised"]], "prop": None}]
                       for i in range(scenes)]}


def test_extraction_only_uses_public_unused_scenes():
    assert extract.next_moment([episode(0)], []) is None  # not public yet
    first = extract.next_moment([episode(3)], [])
    second = extract.next_moment([episode(3)], [first["moment"]])
    assert first["moment"] != second["moment"] and not second["moment"].endswith(":2")  # never the ending
    assert extract.next_moment([episode(3)], ["ep3:0", "ep3:1"]) is None


def test_extracted_short_must_be_rewritten(monkeypatch):
    reply = short_reply()
    copied = {"moment": "v:0", "video_id": "v", "title": "حلقة",
              "text": " ".join(s["text"] for s in reply["shots"])}
    monkeypatch.setattr(extract, "ask_json", lambda prompt, check: check(reply))
    with pytest.raises(ValueError):
        extract.write_from_episode(copied, [], LIB)


@pytest.mark.parametrize("source", ["new", "episode"])
def test_short_end_to_end(world, monkeypatch, source):
    uploads = fake_uploader(monkeypatch)
    world.pinned["state.json"] = json.dumps({"step": "DONE", "history": [], "episodes": [episode(3)]}).encode()
    for module in (short, extract):
        monkeypatch.setattr(module, "ask_json", short_model)
    short.run("preview", source)
    assert not uploads and "shorts.json" not in world.pinned
    short.run("full", source)
    memory = json.loads(world.pinned["shorts.json"])
    key, other = ("topics", "extracted_topics") if source == "new" else ("extracted_topics", "topics")
    assert memory[key] == ["المصاريف الصغيرة"] and not memory.get(other)
    assert memory["videos"][0]["video_id"] == "vid1"
    assert ("youtu.be/ep3" in uploads[0]["description"]) == (source == "episode")
    assert any("Related video" in m for m in world.messages) == (source == "episode")
    short.run("full", source)
    assert len(uploads) == 1  # one a day
    shutil.copy(short.OUT, f"/tmp/review_short_{source}.mp4")


def test_refused_short_keeps_the_idea(world, monkeypatch):
    fake_uploader(monkeypatch, fail=yt_upload.NotUploaded("no"))
    monkeypatch.setattr(short, "ask_json", short_model)
    with pytest.raises(yt_upload.NotUploaded):
        short.run("full")
    memory = json.loads(world.pinned["shorts.json"])
    assert memory.get("topics", []) == [] and memory["uploading"] == ""


# ---------- the whole long episode, with real rendering ----------
def test_episode_end_to_end(world, monkeypatch):
    uploads = fake_uploader(monkeypatch)
    run_pipeline.run("preview")
    assert not uploads
    run_pipeline.run("full")
    state = json.loads(world.pinned["state.json"])
    video = uploads[0]
    assert state["step"] == "DONE" and state["video_id"] == "vid1" and uploads[1] == "thumbnail"
    assert video["title"] == "فين محفظة عمر؟" and "0:00 محطة رقم 0" in video["description"]
    assert state["episodes"][0]["scenes"] and state["titles"] == [video["title"]]
    assert state["episodes"][0]["thumb"]["layout"] and len(state["episodes"][0]["timeline"]) > 3
    run_pipeline.run("full")
    assert len(uploads) == 2  # same day: nothing new
    shutil.copy(run_pipeline.OUT, "/tmp/review_episode.mp4")


def test_preview_after_publishing_cannot_publish_twice(world, monkeypatch):
    uploads = fake_uploader(monkeypatch)
    today = run_pipeline.today_cairo_str()
    world.pinned["state.json"] = json.dumps({"step": "DONE", "history": ["x"], "published_on": today}).encode()
    run_pipeline.run("preview")
    run_pipeline.run("full")
    assert not uploads


def test_failed_quality_check_uploads_nothing(world, monkeypatch):
    uploads = fake_uploader(monkeypatch)

    def refuse(*a, **k):
        raise qc.QCError("bad video")

    monkeypatch.setattr(run_pipeline, "verify_video", refuse)
    with pytest.raises(qc.QCError):
        run_pipeline.run("full")
    assert not uploads and json.loads(world.pinned["state.json"])["step"] == "MAKING"


def test_unconfirmed_upload_is_never_repeated(world, monkeypatch):
    uploads = fake_uploader(monkeypatch)
    world.pinned["state.json"] = b'{"step": "UPLOADING", "history": []}'
    run_pipeline.run("full")
    assert not uploads and world.messages


def test_packaging_failure_falls_back(monkeypatch):
    def quota(*a, **k):
        raise run_pipeline.QuotaExhausted("429")

    monkeypatch.setattr(run_pipeline, "make_package", quota)
    monkeypatch.setattr(run_pipeline, "save_state", lambda s: None)
    state = {"outline": outline_reply(), "scenes": []}
    assert run_pipeline.package_episode(state)["title"] == "المحفظة راحت فين؟"
