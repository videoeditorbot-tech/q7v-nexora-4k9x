"""Find out on YouTube whether an interrupted upload really happened, before any retry."""
from datetime import datetime, timedelta, timezone

from yt_api import Client, DATA


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def find_upload(client, title: str, started: str) -> str | None:
    """Video id of an upload with this exact title made since `started`, among the newest 50."""
    channel = client.request("GET", f"{DATA}/channels", {"part": "contentDetails", "mine": "true"})
    uploads = channel["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    page = client.request("GET", f"{DATA}/playlistItems",
                          {"part": "contentDetails", "playlistId": uploads, "maxResults": 50})
    ids = [i["contentDetails"]["videoId"] for i in page.get("items", [])]
    if not ids:
        return None
    videos = client.request("GET", f"{DATA}/videos", {"part": "snippet,status", "id": ",".join(ids)})
    earliest = _time(started) - timedelta(minutes=10)
    for v in videos.get("items", []):
        if (v["snippet"]["title"] == title and _time(v["snippet"]["publishedAt"]) >= earliest
                and v["status"].get("uploadStatus") not in ("failed", "rejected", "deleted")):
            return v["id"]
    return None


def verify(pending: dict, client=None) -> tuple:
    """("found", id), ("absent", None) or ("unknown", None) when YouTube can't be asked."""
    if not pending.get("title") or not pending.get("started"):
        return "unknown", None
    try:
        video_id = find_upload(client or Client(budget=10), pending["title"], pending["started"])
    except Exception as exc:
        print(f"Could not check YouTube: {type(exc).__name__}")
        return "unknown", None
    return ("found", video_id) if video_id else ("absent", None)
