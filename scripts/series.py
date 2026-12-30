"""Recurring content series. Phase 1 only labels videos; playlists are created in a later phase.

PLAYLISTS_JSON (optional repository variable) holds playlists you already made by hand,
for example {"money": "PLxxxx", "grandpa": "PLyyyy"}. Only those are linked in descriptions.
Keys are the identity of a series, so a later phase can never create the same playlist twice.
"""
import json
import os
import re

SERIES = {
    "money": {"name": "حكايات الفلوس والتوفير", "how": "موقف عن الفلوس أو التوفير أو الشرا", "needs": None},
    "life": {"name": "دروس من الحياة اليومية", "how": "موقف من الحياة اليومية فيه درس أو مهارة", "needs": None},
    "funny": {"name": "حكايات مضحكة ومفيدة", "how": "مواقف كوميدية بتعلم حاجة صح", "needs": None},
    "grandpa": {"name": "حكايات جدو", "how": "جدو هو اللي بيحكي أو بيحل الموقف بخبرته", "needs": "gedo"},
}


# playlist key -> (title, description). "educational" holds every long episode.
PLAYLISTS = {
    **{key: (s["name"], f"{s['name']}: {s['how']}.") for key, s in SERIES.items()},
    "educational": ("كرتون تعليمي: كل الحلقات", "كل الحلقات الطويلة: حكايات كرتون عن الفلوس ومهارات الحياة."),
}


def pick_series(number: int, characters) -> str:
    """One series per episode, in turn. The shift stops it locking to the 8 episode styles."""
    keys = [k for k, s in SERIES.items() if not s["needs"] or s["needs"] in characters]
    return keys[(number + number // 8) % len(keys)]  # 8 = number of episode styles


def playlist_ids() -> dict:
    """Configured playlists only, one series per playlist. Bad input never stops a video."""
    raw = os.environ.get("PLAYLISTS_JSON", "").strip()
    if not raw:
        return {}
    try:
        data = dict(json.loads(raw))
    except (ValueError, TypeError):
        print("WARNING: PLAYLISTS_JSON is not valid JSON, playlist links skipped")
        return {}
    found = {}
    for key, value in data.items():
        if key in PLAYLISTS and re.fullmatch(r"[A-Za-z0-9_-]{10,64}", str(value)) and value not in found.values():
            found[key] = value
    return found


def playlist_link(key: str) -> str:
    pid = playlist_ids().get(key)
    return f"https://www.youtube.com/playlist?list={pid}" if pid else ""
