"""Analytics with a fake Google and a fake Telegram. No network, no real numbers."""
import gzip
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import pytest

from conftest import FakeTelegram

import analytics
import analytics_store
import collect
import guidance
import ideas
import insights
import reports
import tg_vault
import yt_api

NOW = datetime.now(timezone.utc)
TOKEN = json.dumps({"client_id": "cid", "client_secret": "SECRET", "refresh_token": "REFRESH"})


def ago(days):
    return (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Response:
    def __init__(self, status=200, data=None, content=b"", headers=None):
        self.status_code, self.data, self.content, self.headers = status, data, content, headers or {}

    def json(self):
        if self.data is None:
            raise ValueError
        return self.data


class FakeGoogle:
    """Two pages of uploads: 6 long videos and 6 Shorts; one has no analytics, one has real zeros."""

    def __init__(self):
        self.calls, self.fail = [], {}
        self.ids = [f"long{i}" for i in range(6)] + [f"short{i}" for i in range(6)]

    def post(self, url, data=None, timeout=None):
        return self.fail.pop("token", None) or Response(data={"access_token": "ACCESS"})

    def table(self, names, rows):
        return Response(data={"columnHeaders": [{"name": n} for n in names], "rows": rows})

    def request(self, method, url, params=None, json=None, timeout=None, headers=None):
        params, path = params or {}, urlparse(url).path
        self.calls.append((method, path, params))
        for key in list(self.fail):
            if key in path or key == params.get("dimensions"):
                queue = self.fail[key]
                if queue:
                    return queue.pop(0)
        if path.endswith("/channels"):
            return Response(data={"items": [{"statistics": {"subscriberCount": "42"},
                                             "contentDetails": {"relatedPlaylists": {"uploads": "UU"}}}]})
        if path.endswith("/playlistItems"):
            first = not params.get("pageToken")
            page = self.ids[:7] if first else self.ids[7:]
            return Response(data={"items": [{"contentDetails": {"videoId": i}} for i in page],
                                  **({"nextPageToken": "p2"} if first else {})})
        if path.endswith("/videos"):
            if params.get("chart"):
                return Response(data={"items": [{"snippet": {"title": "ترند عن التوفير"}}]})
            return Response(data={"items": [{
                "id": i, "status": {"privacyStatus": "public"},
                "snippet": {"title": f"عنوان {i}", "publishedAt": ago(20 + self.ids.index(i))},
                "contentDetails": {"duration": "PT45S" if i.startswith("short") else "PT8M"}}
                for i in params["id"].split(",")]})
        if path.endswith("/jobs"):
            return Response(data={"id": "job1"} if method == "POST" else {})
        if path.endswith("/reports") and "jobs" in path:
            if params.get("createdAfter"):
                return Response(data={})
            return Response(data={"reports": [{"createTime": "2026-01-02T00:00:00Z",
                                               "downloadUrl": "https://youtubereporting.googleapis.com/v1/media/1"}]})
        if "/media/" in path:
            day = (NOW - timedelta(days=3)).strftime("%Y%m%d")
            rows = ["date,channel_id,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr"]
            rows += [f"{day},c,long{i},{2000},{0.01 if i == 5 else 0.06}" for i in range(6)]
            return Response(content=gzip.compress("\n".join(rows).encode()))
        return self.analytics(params)

    def analytics(self, p):
        dims, names = p.get("dimensions", ""), p["metrics"].split(",")

        def numbers(i):
            n = int(i[-1])
            values = {"views": 100 + n * 50, "engagedViews": 80, "estimatedMinutesWatched": 300 + n,
                      "averageViewDuration": 20 + n * 10, "averageViewPercentage": 30 + n * 8,
                      "subscribersGained": 0 if n == 0 else n, "subscribersLost": 0, "likes": 3,
                      "comments": 0, "shares": 1}
            return [values[m] for m in names]

        if dims == "video":
            return self.table(["video", *names], [[i, *numbers(i)] for i in self.ids if i != "long1"])
        if dims == "video,creatorContentType":
            return self.table(["video", "creatorContentType", *names],
                              [[i, "SHORTS" if i[0] == "s" else "VIDEO_ON_DEMAND", *numbers(i)] for i in self.ids])
        if dims == "day":
            days = [(NOW - timedelta(days=d)).date().isoformat() for d in range(16, 2, -1)]
            return self.table(["day", *names], [[d, 10, 50, 30, 1, 0] for d in days])
        if dims == "insightTrafficSourceDetail":
            return self.table([dims, "views"], [["ازاي احوش", 12]])
        if dims == "elapsedVideoTimeRatio":
            points = [[r / 100, 1 - r / 150 - (0.2 if r >= 50 else 0), 0.7] for r in range(1, 101)]
            return self.table([dims, *names], points)
        video = p["filters"].split("==")[1]
        return self.table(names, [] if video == "long1" else [numbers(video)])


@pytest.fixture
def tg(monkeypatch):
    fake = FakeTelegram()
    monkeypatch.setenv("TG_ANALYTICS_CHAT_ID", "9")
    monkeypatch.setenv("YT_ANALYTICS_TOKEN_JSON", TOKEN)

    def load(chat, name, default):
        return json.loads(fake.pinned[name]) if name in fake.pinned else json.loads(json.dumps(default))

    for module in (analytics_store, analytics, tg_vault):
        monkeypatch.setattr(module, "load_pinned", load)
    monkeypatch.setattr(analytics_store, "send_document", fake.send_document)
    monkeypatch.setattr(analytics, "load_state", lambda: {"history": ["المقايضة"], "episodes": [
        {"video_id": "long0", "topic": "المحفظة الضايعة", "series": "money", "style": "لغز",
         "thumb": {"layout": "duo"}, "timeline": [[240, "البداية"], [240, "الحل"]]}]})
    monkeypatch.setattr(analytics, "notify", fake.messages.append)
    return fake


def client(google, **kwargs):
    return yt_api.Client(TOKEN, session=google, sleep=lambda s: None, **kwargs)


def gathered(google=None):
    db = analytics_store.empty()
    saves = []
    collect.collect(client(google or FakeGoogle()), db, lambda d: saves.append(1), {}, {})
    return db


# ---------- authentication and reliability ----------
def test_login_problems_are_clear_and_leak_nothing():
    with pytest.raises(yt_api.AuthError):
        yt_api.Client("{}")
    google = FakeGoogle()
    google.fail["token"] = Response(400, {"error": "invalid_grant"})
    with pytest.raises(yt_api.AuthError) as error:
        client(google).request("GET", yt_api.DATA + "/channels")
    assert "invalid_grant" in str(error.value) and "SECRET" not in str(error.value)
    assert "REFRESH" not in str(error.value)


def test_backoff_retry_limit_and_budget():
    google = FakeGoogle()
    google.fail["/channels"] = [Response(429, headers={"Retry-After": "7"}), Response(503)]
    waits = []
    c = yt_api.Client(TOKEN, session=google, sleep=waits.append)
    assert c.request("GET", yt_api.DATA + "/channels")["items"] and waits[0] == 7 and len(waits) == 2
    google.fail["/channels"] = [Response(500)] * 9
    with pytest.raises(yt_api.APIError):
        client(google).request("GET", yt_api.DATA + "/channels")
    with pytest.raises(yt_api.BudgetExceeded):
        small = client(FakeGoogle(), budget=1)
        small.request("GET", yt_api.DATA + "/channels")
        small.request("GET", yt_api.DATA + "/channels")


# ---------- collection ----------
def test_collection_pagination_zero_versus_unavailable():
    google = FakeGoogle()
    db = gathered(google)
    assert len(db["videos"]) == 12 and db["subscriber_count"] == 42 and not db["problems"]
    assert db["videos"]["long0"]["metrics"]["subscribersGained"] == 0  # a real zero
    assert "metrics" not in db["videos"]["long1"]  # no data is not zero
    assert db["videos"]["short2"]["format"] == "short" and db["videos"]["long2"]["format"] == "long"
    assert insights.reach(db["videos"]["long0"]) == (2000, pytest.approx(6.0))
    assert len(db["videos"]["long2"]["retention"]["points"]) == 100
    assert any(c[0] == "POST" and c[1].endswith("/jobs") for c in google.calls)
    assert all(c[0] == "GET" for c in google.calls if not c[1].endswith("/jobs"))  # read only


def test_interrupted_run_resumes_without_repeating():
    db, google = analytics_store.empty(), FakeGoogle()
    google.fail["day"] = [Response(400, {"error": {"message": "bad", "errors": [{"reason": "x"}]}})]
    collect.collect(client(google), db, lambda d: None, {}, {})
    assert "daily" in db["problems"] and "retention" in db["checkpoint"]["done"]
    google.calls.clear()
    collect.collect(client(google), db, lambda d: None, {}, {})
    assert not db["problems"] and db["daily"] and len(google.calls) == 1  # only the failed stage


def test_quota_stops_the_run_and_keeps_progress():
    db, google = analytics_store.empty(), FakeGoogle()
    google.fail["day"] = [Response(403, {"error": {"errors": [{"reason": "quotaExceeded"}]}})]
    collect.collect(client(google), db, lambda d: None, {}, {})
    assert db["videos"]["long0"]["metrics"] and "search_terms" not in db["checkpoint"]["done"]


def test_database_survives_runs(tg):
    db = gathered()
    analytics_store.save(db)
    assert analytics_store.load()["videos"]["long0"]["metrics"]["views"] == 100


def test_analytics_chat_cannot_hide_pipeline_memory(tg, monkeypatch):
    monkeypatch.setenv("TG_ANALYTICS_CHAT_ID", "1")
    with pytest.raises(RuntimeError):
        analytics_store.load()


# ---------- analysis and reports ----------
def test_reports_distinguish_unavailable_from_zero():
    empty = analytics_store.empty()
    for command, build in reports.COMMANDS.items():
        assert build(empty)
    assert "CTR: غير متاح" in reports.stats(empty) and "المشتركين: غير متاح" in reports.stats(empty)
    db = gathered()
    text = reports.weekly_report(db)
    for expected in ("CTR: 5.2%", "المشاهدين العائدين: غير متاح", "أحسن شورتس", "نزول",
                     "A/B", "كلمات بحث"):
        assert expected in text, expected
    assert all(len(p) <= 3500 for p in reports.split(text))


def test_high_views_with_poor_retention_is_flagged():
    db = gathered()
    db["videos"]["long2"]["metrics"].update(views=100000, averageViewPercentage=1)
    score = insights.performance(db)["long2"]
    assert score["high_views"] and score["weak_retention"]


def test_small_samples_give_no_advice():
    db = gathered()
    for video in db["videos"].values():
        video.pop("reach", None)
    assert insights.experiments(db) == [] and insights.publishing(analytics_store.empty())["long"]["hour"] == []


def test_topic_scoring_is_explainable_and_blocks_repeats(monkeypatch):
    rated = {"relevance": 8, "story": 8, "interest": 8, "retention": 8, "production_cost": 2}
    assert ideas.score({"topic": "المحفظة الضايعة", "scores": rated}, {}, ["المحفظة الضايعة"]) is None
    plain = ideas.score({"topic": "حصالة جدو", "series": "money", "scores": rated}, {}, [])
    assert plain["parts"]["history"] is None
    assert ideas.score({"topic": "حصالة جدو", "series": "money", "scores": rated}, {"money": 10}, [])["score"] \
        < plain["score"]
    monkeypatch.setenv("CONTENT_WEIGHTS", '{"relevance": 5, "bad": 1}')
    assert ideas.weights()["relevance"] == 5 and "bad" not in ideas.weights()


# ---------- the command runner ----------
def ask(prompt, check):
    rated = {"relevance": 8, "story": 7, "interest": 7, "retention": 7, "production_cost": 3}
    assert "مشاهدات" in prompt or "views=" in prompt
    return check({"ideas": [{"topic": f"فكرة رقم{i} جديدة{i} خالص{i}", "series": "money", "format": "long",
                             "why": "مناسبة", "scores": rated} for i in range(6)]})


def test_commands_end_to_end(tg, monkeypatch):
    import gemini

    monkeypatch.setattr(gemini, "ask_json", ask)
    google = FakeGoogle()
    analytics.run("weekly_report", client(google))
    assert any("أفكار مرتبة" in m for m in tg.messages)
    db = analytics_store.load()
    assert db["videos"]["long0"]["topic"] == "المحفظة الضايعة" and db["experiments"] == {"long5": db["ideas_at"]}
    google.calls.clear()
    analytics.run("stats", client(google))
    assert not google.calls  # fresh data is answered from the database
    for command in reports.COMMANDS:
        analytics.run(command, client(google))


def test_failed_login_notifies_and_fails_the_job(tg, monkeypatch):
    monkeypatch.setenv("YT_ANALYTICS_TOKEN_JSON", "")
    monkeypatch.setattr("sys.argv", ["analytics.py", "--command", "collect"])
    with pytest.raises(SystemExit):
        analytics.main()
    assert "🔑" in tg.messages[0]


def test_guidance_is_off_by_default_and_never_fails(monkeypatch):
    assert guidance.guidance("long") == ""
    monkeypatch.setenv("USE_ANALYTICS_GUIDANCE", "true")
    monkeypatch.delenv("TG_ANALYTICS_CHAT_ID", raising=False)
    assert guidance.guidance("long") == ""


def test_bot_keeps_old_commands_and_adds_reports(monkeypatch):
    import importlib
    import os
    import sys
    import types

    for name, value in {"GH_TOKEN": "t", "GH_REPO": "o/r", "ADMIN_ID": "1"}.items():
        monkeypatch.setenv(name, value)
    added, sent = [], []
    fake = types.ModuleType("telegram")
    fake.Update = object
    ext = types.ModuleType("telegram.ext")
    app = types.SimpleNamespace(add_handler=added.append, run_polling=lambda **k: None)
    builder = types.SimpleNamespace(token=lambda t: types.SimpleNamespace(build=lambda: app))
    ext.ApplicationBuilder, ext.CommandHandler = lambda: builder, lambda name, fn: (name, fn)
    ext.ContextTypes = types.SimpleNamespace(DEFAULT_TYPE=object)
    monkeypatch.setitem(sys.modules, "telegram", fake)
    monkeypatch.setitem(sys.modules, "telegram.ext", ext)
    monkeypatch.syspath_prepend(os.path.join(os.path.dirname(__file__), "..", "bot_server"))
    bot = importlib.import_module("orchestrator_bot")
    bot.main()
    assert [a[0] for a in added] == ["gen", "publish", bot.REPORTS, bot.CONTROLS]
    monkeypatch.setattr(bot.requests, "post", lambda url, **k: sent.append((url, k["json"])) or
                        types.SimpleNamespace(status_code=204, text=""))
    bot.trigger_report("stats")
    assert sent[0][0].endswith("analytics.yml/dispatches") and sent[0][1]["inputs"] == {"command": "stats"}
