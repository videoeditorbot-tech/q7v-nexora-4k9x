"""Creates, fills and tidies the channel's playlists. Safe to run again after any interruption.

It always reads what YouTube has before writing, so nothing is created or added twice.
Writes happen only when PLAYLIST_SYNC=true; otherwise it just reports what it would do.
"""
import os

from collect import public
from series import PLAYLISTS, playlist_ids
from yt_api import APIError, DATA

WRITE_LIMIT = 40  # each write costs 50 quota units
MOVES_PER_RUN = 5


def enabled() -> bool:
    return os.environ.get("PLAYLIST_SYNC", "").strip().lower() == "true"


def _name(text: str) -> str:
    return " ".join(text.split()).casefold()


def wanted(db: dict) -> dict:
    """playlist key -> video ids, oldest first. Long videos only, so Shorts don't break the watching flow."""
    long = sorted(((v["published_at"], i, v.get("category", "")) for i, v in public(db).items()
                   if v.get("format") == "long"))
    groups = {key: [i for _, i, series in long if key in (series, "educational")] for key in PLAYLISTS}
    return {key: ids for key, ids in groups.items() if ids}


class Writer:
    def __init__(self, client, apply: bool):
        self.client, self.apply, self.left, self.actions = client, apply, WRITE_LIMIT, []

    def do(self, text: str, method: str, path: str, params: dict, body=None):
        """Record the action; perform it when allowed. None means nothing was written."""
        self.actions.append(text)
        if not self.apply or self.left <= 0:
            return None
        self.left -= 1
        return self.client.request(method, f"{DATA}/{path}", params, body, raw=method == "DELETE")


def sync(client, db: dict, save=lambda db: None, apply: bool | None = None) -> list:
    writer = Writer(client, enabled() if apply is None else apply)
    existing = list(client.pages(f"{DATA}/playlists",
                                 {"part": "snippet,status", "mine": "true", "maxResults": 50}, "items"))
    by_id = {p["id"]: p for p in existing}
    by_name = {}
    for p in existing:
        by_name.setdefault(_name(p["snippet"]["title"]), p["id"])
    store, configured = db.setdefault("playlists", {}), playlist_ids()

    for key, videos in wanted(db).items():
        title, description = PLAYLISTS[key]
        known = store.get(key, {})
        pid = next((i for i in (configured.get(key), known.get("id")) if i in by_id), None) \
            or by_name.get(_name(title))
        if not pid:
            made = writer.do(f"إنشاء قائمة «{title}»", "POST", "playlists", {"part": "snippet,status"},
                             {"snippet": {"title": title, "description": description},
                              "status": {"privacyStatus": "public"}})
            if not made:
                writer.actions.append(f"  وبعدها إضافة {len(videos)} فيديو")
                continue
            pid = made["id"]
            known = {"id": pid, "created": True}
        store[key] = {"id": pid, "created": known.get("id") == pid and known.get("created", False),
                      "title": title}
        save(db)  # remembered at once, so an interrupted run finds it again
        _fill(writer, db, key, pid, videos, store[key]["created"], title)
    save(db)
    return writer.actions


def _fill(writer: Writer, db: dict, key: str, pid: str, videos: list, ours: bool, title: str) -> None:
    items = list(writer.client.pages(f"{DATA}/playlistItems",
                                     {"part": "snippet", "playlistId": pid, "maxResults": 50}, "items"))
    seen = []
    for item in items:
        video = item["snippet"]["resourceId"].get("videoId")
        if video in seen:
            writer.do(f"حذف تكرار من «{title}»", "DELETE", "playlistItems", {"id": item["id"]})
        else:
            seen.append(video)
    try:
        for video in videos:
            if video in seen:
                _mark(db, video, key)
                continue
            done = writer.do(f"إضافة «{db['videos'][video]['title'][:40]}» إلى «{title}»", "POST",
                             "playlistItems", {"part": "snippet"}, {"snippet": {
                                 "playlistId": pid, "resourceId": {"kind": "youtube#video", "videoId": video}}})
            if done:
                _mark(db, video, key)
        if ours and writer.apply:
            _order(writer, db, pid, title)
    except APIError as exc:
        if exc.reason in ("quotaExceeded", "dailyLimitExceeded"):
            raise
        writer.actions.append(f"⚠️ «{title}»: {exc.reason}")


def _mark(db: dict, video: str, key: str) -> None:
    marks = db["videos"][video].setdefault("in_playlists", [])
    if key not in marks:
        marks.append(key)


def _order(writer: Writer, db: dict, pid: str, title: str) -> None:
    """Oldest episode first. Only for playlists this bot created, a few moves per run."""
    for _ in range(MOVES_PER_RUN):
        items = list(writer.client.pages(f"{DATA}/playlistItems",
                                         {"part": "snippet", "playlistId": pid, "maxResults": 50}, "items"))
        known = [i for i in items if i["snippet"]["resourceId"].get("videoId") in db["videos"]]
        if len(known) != len(items):
            return  # you added something by hand: leave your order alone
        right = sorted(items, key=lambda i: db["videos"][i["snippet"]["resourceId"]["videoId"]]
                       .get("published_at", ""))
        wrong = next((n for n, (a, b) in enumerate(zip(items, right)) if a["id"] != b["id"]), None)
        if wrong is None or writer.left <= 0:
            return
        item = right[wrong]
        writer.do(f"ترتيب «{title}»", "PUT", "playlistItems", {"part": "snippet"}, {
            "id": item["id"], "snippet": {"playlistId": pid, "position": wrong,
                                          "resourceId": item["snippet"]["resourceId"]}})
