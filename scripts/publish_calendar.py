"""Which days and hours (Africa/Cairo) each kind of video is published.

PUBLISH_CALENDAR (optional variable), for example:
{"long": {"days": ["sat", "mon", "wed"], "hour": 12},
 "short": {"hour": 18}, "extracted": {"days": ["fri"]}}
Anything left out keeps today's behaviour: every day, at PUBLISH_HOUR / SHORT_PUBLISH_HOUR.
"""
import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo

CAIRO = ZoneInfo("Africa/Cairo")
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
KINDS = ("long", "short", "extracted")


def _hour(name: str, default: int) -> int:
    return int(os.environ.get(name, "").strip() or default)


def load() -> dict:
    """A wrong calendar raises: better no upload than one on the wrong day or hour."""
    short_hour = _hour("SHORT_PUBLISH_HOUR", 18)
    plan = {"long": {"days": DAYS, "hour": _hour("PUBLISH_HOUR", 12)},
            "short": {"days": DAYS, "hour": short_hour}, "extracted": {"days": [], "hour": short_hour}}
    raw = os.environ.get("PUBLISH_CALENDAR", "").strip()
    if not raw:
        return plan
    try:
        for kind, entry in json.loads(raw).items():
            if kind not in KINDS or not set(entry) <= {"days", "hour"}:
                raise ValueError(f"unknown entry {kind}")
            days = entry.get("days", plan[kind]["days"] or DAYS)
            hour = int(entry.get("hour", plan[kind]["hour"]))
            if any(d not in DAYS for d in days) or not 0 <= hour <= 23:
                raise ValueError(f"bad days or hour for {kind}")
            plan[kind] = {"days": list(days), "hour": hour}
    except (ValueError, TypeError, AttributeError) as exc:
        raise RuntimeError(f"PUBLISH_CALENDAR is not valid: {exc}") from exc
    return plan


def today(now: datetime | None = None) -> str:
    return DAYS[(now or datetime.now(CAIRO)).astimezone(CAIRO).weekday()]


def short_slot(source: str, now: datetime | None = None):
    """(source to use, hour), or None when no Short is planned today.

    Extracted Shorts have their own days only if the calendar gives them some.
    """
    plan, day = load(), today(now)
    independent, extracted = day in plan["short"]["days"], day in plan["extracted"]["days"]
    if extracted and not independent:
        return "episode-only", plan["extracted"]["hour"]
    if not independent:
        return None
    if extracted:
        return "episode", plan["short"]["hour"]
    return source, plan["short"]["hour"]
