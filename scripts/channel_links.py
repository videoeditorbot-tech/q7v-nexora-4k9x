"""What production may borrow from the growth database. Any problem means "nothing", never a stop."""
import os

from series import playlist_ids


def _load() -> dict:
    if not os.environ.get("TG_ANALYTICS_CHAT_ID", "").strip():
        return {}
    try:
        import analytics_store

        return analytics_store.load()
    except Exception as exc:
        print(f"Channel links skipped: {type(exc).__name__}")
        return {}


def context(episode: dict, episodes: list) -> tuple:
    """(playlist link, [(title, id)] of related public episodes) for a new episode."""
    from sequencing import related

    db = _load()
    videos = db.get("videos", {})
    series = episode.get("series", "")
    entry = db.get("playlists", {}).get(series, {})
    pid = playlist_ids().get(series) or entry.get("id", "")
    link = f"https://www.youtube.com/playlist?list={pid}" if pid else ""
    # only videos YouTube confirmed as public
    known = [e for e in episodes
             if videos.get(e["video_id"], {}).get("status") == "public" and not videos[e["video_id"]].get("deleted")]
    return link, [(e["title"], e["video_id"]) for e in related(episode, known)]
