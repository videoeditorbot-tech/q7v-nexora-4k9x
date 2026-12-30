"""Collect YouTube analytics and send reports to Telegram. Never uploads or changes anything on YouTube.

Prints no numbers or titles: this repository's Actions logs are public.
"""
import argparse
import sys
from datetime import datetime, timedelta, timezone

import analytics_store
import collect
import growth
import insights
import reports
from config import CAIRO, TG_ASSETS_CHAT_ID, today_cairo_str
from guard import notify
from tg_vault import load_pinned, load_state
from yt_api import AuthError, Client, DATA

COMMANDS = ["auto", "collect", *reports.COMMANDS, *growth.COMMANDS]


def send(text: str) -> None:
    for part in reports.split(text):
        notify(part)


def trending(client) -> list:
    """Official "most popular" list for Egypt. Used once, never stored."""
    try:
        data = client.request("GET", f"{DATA}/videos",
                              {"part": "snippet", "chart": "mostPopular", "regionCode": "EG", "maxResults": 25})
        return [i["snippet"]["title"] for i in data.get("items", [])]
    except Exception as exc:
        print(f"Trends unavailable: {type(exc).__name__}")
        return []


def refresh_ideas(db, client, state, shorts) -> None:
    from gemini import ask_json
    from ideas import make_ideas

    try:
        db["ideas"] = make_ideas(db, state, shorts, trending(client), ask_json)
        db["ideas_at"] = today_cairo_str()
        db["problems"].pop("ideas", None)
    except RuntimeError as exc:  # includes a used up free quota
        db["problems"]["ideas"] = str(exc)[:200]
    analytics_store.save(db)


def maintain(db) -> None:
    """Playlists and links. A failure is reported and never blocks the analytics report."""
    try:
        actions = growth.maintain(db, analytics_store.save)
        db["problems"].pop("playlists", None)
        if actions and growth.enabled():
            send("📚 تحديث القوائم:\n" + "\n".join(actions[:30]))
    except Exception as exc:
        db["problems"]["playlists"] = str(exc)[:200]
        notify(f"⚠️ تحديث القوائم وقف: {type(exc).__name__}: {str(exc)[:300]}")


def run(command: str, client=None) -> None:
    db = analytics_store.load()
    weekly = datetime.now(CAIRO).weekday() == 6  # Sunday
    if command == "auto":
        command = "weekly_report" if weekly else "daily"
    fresh = db["collected_at"][:10] >= (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
    # commands answer from the database; only scheduled runs or stale data call YouTube
    needs_data = command in ("collect", "daily", "weekly_report") or not fresh
    state = shorts = None
    if needs_data or command == "content_ideas":
        state = load_state()
        shorts = load_pinned(TG_ASSETS_CHAT_ID, "shorts.json", {})
        client = client or Client()
    if needs_data:
        collect.collect(client, db, analytics_store.save, state, shorts)
    if command in ("daily", "weekly_report", "collect"):
        maintain(db)
    if command == "content_ideas" and db.get("ideas_at") != today_cairo_str():
        refresh_ideas(db, client, state, shorts)
    elif command == "weekly_report":
        refresh_ideas(db, client, state, shorts)
    if command == "collect":
        return
    text = {**reports.COMMANDS, **growth.COMMANDS}[command](db)
    if command == "weekly_report":
        text += "\n\n" + "\n\n".join([reports.content_ideas(db), growth.dashboard(db), growth.next_episode(db)])
    send(text)
    if command == "weekly_report":  # remember what was suggested, so it isn't repeated
        for e in insights.experiments(db):
            db["experiments"][e["id"]] = today_cairo_str()
        analytics_store.save(db)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--command", default="auto", choices=COMMANDS)
    command = parser.parse_args().command
    try:
        run(command)
        print("Analytics run finished.")
    except AuthError as exc:
        notify(f"🔑 تسجيل دخول الإحصائيات محتاج يتعمل من جديد: {exc}")
        sys.exit(str(exc))
    except Exception as exc:
        notify(f"❌ الإحصائيات وقفت: {type(exc).__name__}: {str(exc)[:500]}")
        sys.exit(f"Analytics failed: {type(exc).__name__}")


if __name__ == "__main__":
    main()
