"""Playlists, recovery, calendar, quality gate and controls, with fake services only."""
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import pytest

from test_phase1 import fake_uploader, judge, short_model, world  # noqa: F401 (world is a fixture)
from test_phase2 import FakeGoogle, Response, TOKEN

import analytics_store
import channel_links
import collect
import config
import growth
import publish_calendar
import quality
import recovery
import run_pipeline
import sequencing
import short
import yt_api



class FakeChannel:
    """Playlists that remember what was written to them."""

    def __init__(self):
        self.playlists, self.items, self.writes, self.n = [], {}, [], 0
        self.descriptions = {}

    def post(self, *a, **k):
        return Response(data={"access_token": "A"})

    def request(self, method, url, params=None, json=None, **k):
        name = urlparse(url).path.rsplit("/", 1)[1]
        if method != "GET":
            self.writes.append((method, name))
        if name == "playlists":
            if method == "GET":
                return Response(data={"items": self.playlists})
            self.n += 1
            made = {"id": f"PL{self.n:010d}", "snippet": dict(json["snippet"])}
            self.playlists.append(made)
            self.items[made["id"]] = []
            return Response(data=made)
        if name == "playlistItems":
            if method == "GET":
                return Response(data={"items": list(self.items.get(params["playlistId"], []))})
            if method == "POST":
                self.n += 1
                s = json["snippet"]
                self.items[s["playlistId"]].append({"id": f"item{self.n}", "snippet": {"resourceId": s["resourceId"]}})
                return Response(data={"id": "x"})
            for items in self.items.values():
                for item in list(items):
                    if method == "DELETE" and item["id"] == params["id"]:
                        items.remove(item)
                    elif method == "PUT" and item["id"] == json["id"]:
                        items.remove(item)
                        items.insert(json["snippet"]["position"], item)
            return Response(data={})
        if method == "GET":
            return Response(data={"items": [{"snippet": {
                "title": "t", "categoryId": "24", "tags": ["a"],
                "description": self.descriptions.get(params["id"], "وصف")}}]})
        self.descriptions[json["id"]] = json["snippet"]["description"]
        assert json["snippet"]["tags"] == ["a"] and json["snippet"]["categoryId"] == "24"
        return Response(data={})


def database(n=4):
    db = analytics_store.empty()
    for i in range(n):
        db["videos"][f"v{i}"] = {"title": f"حلقة {i}", "status": "public", "format": "long", "category": "money",
                                 "topic": f"توفير الفلوس {i}", "published_at": f"2026-12-0{i + 1}T10:00:00Z"}
    return db


def client(fake):
    return yt_api.Client(TOKEN, session=fake, sleep=lambda s: None)


def ids(fake, index=0):
    return [i["snippet"]["resourceId"]["videoId"] for i in fake.items[fake.playlists[index]["id"]]]


# ---------- playlists ----------
def test_preview_writes_nothing(monkeypatch):
    monkeypatch.delenv("PLAYLIST_SYNC", raising=False)
    fake = FakeChannel()
    assert growth.sync(client(fake), database()) and not fake.writes


def test_created_once_even_after_losing_memory(monkeypatch):
    monkeypatch.setenv("PLAYLIST_SYNC", "true")
    fake = FakeChannel()
    growth.sync(client(fake), database())
    assert len(fake.playlists) == 2 and ids(fake) == ["v0", "v1", "v2", "v3"]
    before = len(fake.writes)
    growth.sync(client(fake), database())  # an interrupted run that saved nothing
    assert len(fake.writes) == before and len(fake.playlists) == 2


def test_existing_playlist_is_reused_duplicates_removed_and_order_left_alone(monkeypatch):
    monkeypatch.setenv("PLAYLIST_SYNC", "true")
    fake = FakeChannel()
    fake.playlists = [{"id": "PLmine000000", "snippet": {"title": "حكايات الفلوس والتوفير"}}]
    item = lambda n, v: {"id": n, "snippet": {"resourceId": {"videoId": v}}}
    fake.items["PLmine000000"] = [item("a", "v2"), item("b", "v0"), item("c", "v0")]
    growth.sync(client(fake), database())
    assert [p["id"] for p in fake.playlists].count("PLmine000000") == 1
    assert ids(fake) == ["v2", "v0", "v1", "v3"]  # your manual order is not rearranged


def test_own_playlist_is_kept_oldest_first(monkeypatch):
    monkeypatch.setenv("PLAYLIST_SYNC", "true")
    fake, db = FakeChannel(), database()
    growth.sync(client(fake), db)
    fake.items[fake.playlists[0]["id"]].reverse()
    growth.sync(client(fake), db)
    assert ids(fake) == ["v0", "v1", "v2", "v3"]


def test_server_errors_never_repeat_a_write():
    google = FakeGoogle()
    google.fail["/playlists"] = [Response(500), Response(500)]
    with pytest.raises(yt_api.APIError):
        client(google).request("POST", yt_api.DATA + "/playlists", body={})
    assert len(google.calls) == 1


# ---------- sequencing ----------
def test_related_episodes_and_old_description_links():
    a = {"series": "money", "topic": "تحويش العيدية", "cast": ["omar"]}
    b = {"series": "money", "topic": "تحويش المصروف", "cast": ["omar"]}
    c = {"series": "funny", "topic": "الكرة الضايعة", "cast": []}
    assert sequencing.related(a, [c, b]) == [b]
    fake, db = FakeChannel(), database(2)
    growth.link_next(client(fake), db, apply=True)
    assert "youtu.be/v1" in fake.descriptions["v0"] and sequencing.NEXT_MARK in fake.descriptions["v0"]
    writes = len(fake.writes)
    db["videos"]["v0"].pop("next_linked")
    growth.link_next(client(fake), db, apply=True)
    assert len(fake.writes) == writes  # the marker stops a second copy


def test_production_links_only_public_videos(monkeypatch):
    db = database(2)
    db["videos"]["v1"]["status"] = "private"
    db["playlists"] = {"money": {"id": "PL0000000001"}}
    monkeypatch.setattr(channel_links, "_load", lambda: db)
    episodes = [{"video_id": f"v{i}", "title": f"{i}", "series": "money", "topic": "x", "cast": []} for i in range(2)]
    link, related = channel_links.context({"series": "money", "topic": "y"}, episodes)
    assert link.endswith("PL0000000001") and related == [("0", "v0")]


# ---------- dashboard and funnel ----------
def test_dashboard_separates_long_hours_from_shorts():
    db = analytics_store.empty()
    collect.collect(client(FakeGoogle()), db, lambda d: None, {}, {})
    e = db["eligibility"]
    assert e["long_hours"] == round(sum(300 + i for i in range(6)) / 60, 1) and e["shorts_views"] == 6 * 80
    text = growth.dashboard(db, datetime(2026, 12, 30, tzinfo=timezone.utc))
    assert "4,000" in text and "8,000" in text and "ما بتتحسبش" in text
    assert "8,000" in growth.dashboard(db, datetime(2027, 3, 1, tzinfo=timezone.utc))
    assert "غير متاح" in growth.dashboard(analytics_store.empty())
    for command, build in growth.COMMANDS.items():
        if command != "playlists":
            assert build(db) and build(analytics_store.empty())


def test_shorts_link_traffic_is_measured():
    db = analytics_store.empty()
    google = FakeGoogle()
    shorts = {"videos": [{"video_id": "short1", "source": "long2"}]}
    original = google.analytics
    google.analytics = lambda p: (google.table(["insightTrafficSourceType", "views", "estimatedMinutesWatched"],
                                               [["SHORTS_CONTENT_LINKS", 9, 30]])
                                  if p.get("dimensions") == "insightTrafficSourceType" else original(p))
    collect.collect(client(google), db, lambda d: None, {}, shorts)
    assert growth.funnel(db)[0][2] == [9, 30]


# ---------- calendar ----------
def test_calendar(monkeypatch):
    friday = datetime(2027, 1, 1, 12, tzinfo=publish_calendar.CAIRO)
    monkeypatch.delenv("PUBLISH_CALENDAR", raising=False)
    assert publish_calendar.short_slot("new", friday) == ("new", 18)
    monkeypatch.setenv("PUBLISH_CALENDAR", '{"short":{"days":["sat"]},"extracted":{"days":["fri"],"hour":20}}')
    assert publish_calendar.short_slot("new", friday) == ("episode-only", 20)
    assert publish_calendar.short_slot("new", friday + timedelta(days=2)) is None
    monkeypatch.setenv("PUBLISH_CALENDAR", '{"long":{"days":["funday"]}}')
    with pytest.raises(RuntimeError):
        publish_calendar.load()


def test_short_publish_day_is_respected(monkeypatch):
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 1, 1, 18, 30, tzinfo=tz)

    monkeypatch.setattr(short, "datetime", FrozenDateTime)

    result = short.publish_time(18, allowed_days=["mon"])

    assert result == "2027-01-04T16:00:00Z"


def test_long_publish_day_is_respected(monkeypatch):
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 1, 1, 12, tzinfo=tz)

    monkeypatch.setattr(config, "datetime", FrozenDateTime)

    result = config.target_publish_iso_cairo(
        12,
        allowed_days=["mon"]
    )

    assert result == "2027-01-04T10:00:00Z"


def test_short_long_episode_is_rejected(world, monkeypatch):
    saved = []
    monkeypatch.setattr(run_pipeline, "save_state", lambda state: saved.append(state))
    monkeypatch.setattr(run_pipeline, "MIN_SEC", 300)  # the tests otherwise run with a tiny minimum

    state = {
        "step": "MAKING",
        "history": ["موضوع قديم"],
        "episodes": [],
        "titles": [],
        "published_on": "",
        "outline": {"topic": "موضوع جديد"},
        "scenes": [{"seconds": 120}],
    }

    assert not run_pipeline.top_up_seconds(state)
    assert saved[-1]["step"] == "NEW"
    assert "موضوع جديد" in saved[-1]["history"]
    assert saved[-1]["rejected"][1] == 1


# ---------- quality gate ----------
def test_quality_gate(monkeypatch):
    assert quality.review("ع", "نص", [], lambda p, c: c(judge(8)))["passed"]
    assert not quality.review("ع", "نص", [], lambda p, c: c(judge(4)))["passed"]
    story = "واحد اتنين تلاتة أربعة خمسة ستة سبعة تمانية"
    assert "تكرار" in quality.review("ع", story, [story], lambda p, c: c(judge(9)))["report"].split("❌")[1]
    monkeypatch.setenv("QUALITY_GATE", "warn")
    assert quality.review("ع", "نص", [], lambda p, c: c(judge(2)))["passed"]


def test_rejected_episode_is_not_voiced_or_uploaded(world, monkeypatch):
    uploads = fake_uploader(monkeypatch)
    original = run_pipeline.ask_json
    monkeypatch.setattr(run_pipeline, "ask_json",
                        lambda p, c: c(judge(2)) if "مراجع جودة" in p else original(p, c))
    voiced = []
    monkeypatch.setattr(run_pipeline, "speak", lambda *a: voiced.append(a))
    run_pipeline.run("full")
    state = json.loads(world.pinned["state.json"])
    assert not uploads and not voiced and state["step"] == "NEW" and state["rejected"][1] == 1
    assert any("ما اتنشرتش" in m for m in world.messages)


# ---------- recovery ----------
class Uploads:
    def __init__(self, title=None):
        self.title = title

    def request(self, method, url, params=None, **k):
        if url.endswith("/channels"):
            return {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "U"}}}]}
        if url.endswith("/playlistItems"):
            return {"items": [{"contentDetails": {"videoId": "abc"}}]}
        return {"items": [{"id": "abc", "status": {"uploadStatus": "uploaded"},
                           "snippet": {"title": self.title or "other", "publishedAt": recovery.now_iso()}}]}


def test_verify_states():
    pending = {"title": "T", "started": recovery.now_iso()}
    assert recovery.verify(pending, Uploads("T")) == ("found", "abc")
    assert recovery.verify(pending, Uploads()) == ("absent", None)
    assert recovery.verify(pending, object()) == ("unknown", None)
    assert recovery.verify({}, Uploads()) == ("unknown", None)


def interrupted(world, monkeypatch):
    """The upload call dies the way a timeout does: nobody knows if YouTube got the video."""
    fake_uploader(monkeypatch, fail=TimeoutError("lost"))
    with pytest.raises(TimeoutError):
        run_pipeline.run("full")
    state = json.loads(world.pinned["state.json"])
    assert state["step"] == "UPLOADING" and {"generated", "rendered", "backed_up", "upload_started"} <= set(
        state["stages"])
    return state


def test_episode_upload_recovery(world, monkeypatch):
    state = interrupted(world, monkeypatch)
    backups = len(world.videos)
    uploads = fake_uploader(monkeypatch)
    for answer in (("unknown", None), ("absent", None)):  # without approval nothing is uploaded again
        monkeypatch.setattr(recovery, "verify", lambda p, a=answer: a)
        run_pipeline.run("full")
        assert not uploads
    run_pipeline.run("retry_upload")
    assert len([u for u in uploads if u != "thumbnail"]) == 1
    assert len(world.videos) == backups  # the backup wasn't sent twice
    done = json.loads(world.pinned["state.json"])
    assert done["step"] == "DONE" and "upload_confirmed" in done["stages"] and not done["pending_thumbnail"]
    assert state["upload"]["title"] in done["titles"]


def test_found_upload_is_adopted_not_repeated(world, monkeypatch):
    interrupted(world, monkeypatch)
    uploads = fake_uploader(monkeypatch)
    monkeypatch.setattr(recovery, "verify", lambda p: ("found", "abc"))
    run_pipeline.run("full")
    done = json.loads(world.pinned["state.json"])
    assert uploads == ["thumbnail"] and done["video_id"] == "abc" and done["episodes"][-1]["video_id"] == "abc"


def test_thumbnail_is_retried_later(world, monkeypatch):
    fake_uploader(monkeypatch)
    monkeypatch.setattr(run_pipeline, "set_thumbnail", lambda *a: (_ for _ in ()).throw(RuntimeError("no")))
    run_pipeline.run("full")
    assert json.loads(world.pinned["state.json"])["pending_thumbnail"]["video_id"] == "vid1"
    done = []
    monkeypatch.setattr(run_pipeline, "set_thumbnail", lambda *a: done.append(a))
    run_pipeline.run("full")
    assert done and not json.loads(world.pinned["state.json"])["pending_thumbnail"]


def test_short_upload_recovery(world, monkeypatch):
    fake_uploader(monkeypatch, fail=TimeoutError("lost"))
    monkeypatch.setattr(short, "ask_json", short_model)
    with pytest.raises(TimeoutError):
        short.run("full")
    assert json.loads(world.pinned["shorts.json"])["pending"]["title"]
    uploads = fake_uploader(monkeypatch)
    monkeypatch.setattr(recovery, "verify", lambda p: ("found", "abc"))
    short.run("full")
    memory = json.loads(world.pinned["shorts.json"])
    assert not uploads and memory["videos"][0]["video_id"] == "abc" and "pending" not in memory


def test_retry_with_nothing_pending_publishes_nothing(world, monkeypatch):
    uploads = fake_uploader(monkeypatch)
    short.run("retry_upload")
    run_pipeline.run("retry_upload")
    assert not uploads and len(world.messages) == 2


# ---------- pause and resume ----------
def test_bot_controls_need_confirmation(monkeypatch):
    import importlib
    import os
    import sys
    import types

    for name, value in {"GH_TOKEN": "t", "GH_REPO": "o/r", "ADMIN_ID": "1"}.items():
        monkeypatch.setenv(name, value)
    fake, ext = types.ModuleType("telegram"), types.ModuleType("telegram.ext")
    fake.Update = object
    ext.ApplicationBuilder = ext.CommandHandler = object
    ext.ContextTypes = types.SimpleNamespace(DEFAULT_TYPE=object)
    monkeypatch.setitem(sys.modules, "telegram", fake)
    monkeypatch.setitem(sys.modules, "telegram.ext", ext)
    monkeypatch.syspath_prepend(os.path.join(os.path.dirname(__file__), "..", "bot_server"))
    bot = importlib.import_module("orchestrator_bot")
    calls = []
    monkeypatch.setattr(bot, "github", lambda m, p, **k: calls.append((m, p, k)) or
                        types.SimpleNamespace(status_code=204))
    bot.control("resume_publishing", [])
    bot.control("retry_upload", ["short"])
    assert not calls
    bot.control("pause_publishing", [])
    assert [c[1] for c in calls] == ["daily_episode.yml/disable", "daily_short.yml/disable"]
    bot.control("retry_upload", ["short", "confirm"])
    assert calls[-1][1] == "daily_short.yml/dispatches" and calls[-1][2]["json"]["inputs"] == {"mode": "retry_upload"}
