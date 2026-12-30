"""The performance database: one JSON file pinned in its own private Telegram chat."""
import json
import os

from tg_vault import load_pinned, send_document

FILE = "analytics.json"
MAX_BYTES = 19 * 1024 * 1024  # bots can't download more than 20 MB


def chat_id() -> int:
    raw = os.environ.get("TG_ANALYTICS_CHAT_ID", "").strip()
    if not raw:
        raise RuntimeError("TG_ANALYTICS_CHAT_ID is not set (a new private chat just for analytics)")
    value = int(raw)
    others = [os.environ.get(n, "").strip() for n in ("TG_STATE_CHAT_ID", "TG_ASSETS_CHAT_ID")]
    if raw in others:  # a second pin would hide the pipeline's memory
        raise RuntimeError("TG_ANALYTICS_CHAT_ID must differ from the state and assets chats")
    return value


def empty() -> dict:
    return {"version": 1, "videos": {}, "daily": {}, "search_terms": [], "ideas": [], "experiments": {},
            "checkpoint": {}, "problems": {}, "collected_at": ""}


def load() -> dict:
    return {**empty(), **load_pinned(chat_id(), FILE, empty())}


def save(db: dict) -> None:
    raw = json.dumps(db, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_BYTES:  # drop the oldest history first, keep the latest numbers
        for video in db["videos"].values():
            video.pop("scenes", None)
            video["snapshots"] = video.get("snapshots", [])[-5:]
        raw = json.dumps(db, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_BYTES:
        raise RuntimeError("analytics database is too big to read back from Telegram")
    send_document(chat_id(), FILE, raw, caption=db.get("collected_at", ""), pin=True)
