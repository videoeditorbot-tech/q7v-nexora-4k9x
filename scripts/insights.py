"""Plain, explainable analysis of the database. No predictions, no invented numbers."""
from datetime import datetime, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

from collect import age_days, public, when

CAIRO = ZoneInfo("Africa/Cairo")
MIN_AGE_DAYS, MIN_VIEWS = 3, 30   # below this a video is too new or too small to judge
MIN_GROUP = 3                     # videos needed before a topic or category is compared
MIN_SLOT = 5                      # videos needed before a publishing hour or day is compared
MIN_IMPRESSIONS, EXPERIMENT_AGE = 1000, 14
WEEKDAYS = ["الاتنين", "التلات", "الأربع", "الخميس", "الجمعة", "السبت", "الحد"]


def metric(video: dict, name: str):
    return video.get("metrics", {}).get(name)


def judged(db: dict, now=None) -> dict:
    now = now or datetime.now(timezone.utc)
    return {i: v for i, v in public(db).items()
            if age_days(v, now) >= MIN_AGE_DAYS and (metric(v, "views") or 0) >= MIN_VIEWS}


def _rank(value, values) -> float:
    """Share of the other videos this one beats, 0..1."""
    below = sum(x < value for x in values)
    same = sum(x == value for x in values) - 1
    return (below + same / 2) / (len(values) - 1) if len(values) > 1 else 0.5


def performance(db: dict, now=None) -> dict:
    """0..100 per video, compared only with videos of the same format.

    40% retention, 35% views, 25% net subscribers per 1000 views.
    """
    pool, scores = judged(db, now), {}
    for kind in ("short", "long"):
        group = {i: v for i, v in pool.items()
                 if v.get("format") == kind and metric(v, "averageViewPercentage") is not None}
        if len(group) < 2:
            continue
        views = [metric(v, "views") for v in group.values()]
        keep = [metric(v, "averageViewPercentage") for v in group.values()]
        subs = {i: ((metric(v, "subscribersGained") or 0) - (metric(v, "subscribersLost") or 0))
                / metric(v, "views") * 1000 for i, v in group.items()}
        for i, v in group.items():
            keep_rank = _rank(metric(v, "averageViewPercentage"), keep)
            view_rank = _rank(metric(v, "views"), views)
            scores[i] = {"score": round(100 * (0.4 * keep_rank + 0.35 * view_rank
                                               + 0.25 * _rank(subs[i], list(subs.values())))),
                         "weak_retention": keep_rank < 0.34, "high_views": view_rank > 0.66}
    return scores


def groups(db: dict, key: str, now=None) -> list:
    """Average performance by topic / category / style, only with enough videos."""
    scores, found = performance(db, now), {}
    for i, s in scores.items():
        name = db["videos"][i].get(key)
        if name:
            found.setdefault(name, []).append(s["score"])
    return sorted(({"name": n, "videos": len(v), "score": round(sum(v) / len(v)),
                    "enough": len(v) >= MIN_GROUP} for n, v in found.items()), key=lambda g: -g["score"])


def formats(db: dict) -> dict:
    out = {}
    for kind in ("short", "long"):
        group = [v for v in public(db).values() if v.get("format") == kind and v.get("metrics")]

        def total(name):
            values = [metric(v, name) for v in group if metric(v, name) is not None]
            return sum(values) if values else None

        def middle(name):
            values = [metric(v, name) for v in group if metric(v, name) is not None]
            return round(median(values), 1) if values else None

        out[kind] = {"videos": len(group), "views": total("views"), "minutes": total("estimatedMinutesWatched"),
                     "subscribers": total("subscribersGained"), "seconds": middle("averageViewDuration"),
                     "percent": middle("averageViewPercentage")}
    return out


def change(db: dict, field: str, days: int = 7):
    """(last period, period before) from complete days only, or None."""
    have = sorted(d for d, row in db["daily"].items() if row.get(field) is not None)
    if not have:
        return None
    end = datetime.fromisoformat(have[-1]).date()
    out = []
    for back in (0, days):
        wanted = [(end - timedelta(days=back + n)).isoformat() for n in range(days)]
        if not all(d in have for d in wanted):
            out.append(None)
            continue
        out.append(sum(db["daily"][d][field] for d in wanted))
    return (out[0], out[1], have[-1]) if out[0] is not None else None


def retention_trend(db: dict, days: int = 7):
    """Average view duration weighted by views: (last period, period before), complete days only."""
    have = sorted(d for d, r in db["daily"].items() if r.get("views") and r.get("averageViewDuration") is not None)
    if not have:
        return None
    end = datetime.fromisoformat(have[-1]).date()
    out = []
    for back in (0, days):
        rows = [db["daily"].get((end - timedelta(days=back + n)).isoformat()) for n in range(days)]
        rows = [r for r in rows if r and r.get("views") and r.get("averageViewDuration") is not None]
        out.append(sum(r["views"] * r["averageViewDuration"] for r in rows) / sum(r["views"] for r in rows)
                   if rows else None)
    return out[0], out[1]


def reach(video: dict):
    """(impressions, CTR in percent) for the collected days, or None."""
    rows = [(i, c) for i, c in video.get("reach", {}).values() if c is not None]
    shown = sum(i for i, _ in rows)
    if not shown:
        return None
    ctr = sum(i * c for i, c in rows) / shown
    # Google's page does not say whether this is a fraction or a percentage
    return shown, ctr * 100 if max(c for _, c in rows) <= 1 else ctr


# ---------- retention ----------
def clock(seconds: float) -> str:
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


def scene_at(video: dict, seconds: float) -> str:
    at = 0.0
    for length, label in video.get("scenes") or []:
        at += length
        if seconds < at:
            return label
    return ""


def curve(video: dict):
    """Opening, biggest drops and strong parts of one video, or None."""
    points = [p for p in video.get("retention", {}).get("points", []) if p[1] is not None]
    seconds = video.get("seconds") or 0
    if len(points) < 20 or not seconds:
        return None
    mark = (3 if video.get("format") == "short" else 30) / seconds
    opening = min(points, key=lambda p: abs(p[0] - mark))
    drops = []
    for before, after in zip(points, points[1:]):
        lost = before[1] - after[1]
        if after[0] > opening[0] and lost >= 0.04:
            drops.append({"at": after[0] * seconds, "lost": lost, "scene": scene_at(video, after[0] * seconds)})
    strong = [p[0] * seconds for p, q in zip(points[1:], points) if p[1] - q[1] >= 0.02]
    relative = [p[2] for p in points if p[2] is not None]
    return {"opening": opening[1], "opening_at": opening[0] * seconds,
            "drops": sorted(drops, key=lambda d: -d["lost"])[:3], "rewatched": strong[:3],
            "relative": median(relative) if relative else None}


def retention_summary(db: dict) -> dict:
    curves = {i: c for i, v in public(db).items() if (c := curve(v))}
    result = {"videos": len(curves), "weak_openings": [], "strong": [], "curves": curves, "typical": {}}
    for kind in ("short", "long"):
        values = [c["opening"] for i, c in curves.items() if db["videos"][i].get("format") == kind]
        if len(values) >= MIN_GROUP:
            result["typical"][kind] = median(values)
    for i, c in curves.items():
        usual = result["typical"].get(db["videos"][i].get("format"))
        if usual is not None and c["opening"] < usual - 0.1:
            result["weak_openings"].append(i)
        if c["relative"] is not None and c["relative"] >= 0.6:
            result["strong"].append(i)
    return result


# ---------- publishing and experiments ----------
def publishing(db: dict) -> dict:
    """First-week views by Cairo hour and weekday. Correlation only, and only with enough videos."""
    out = {}
    for kind in ("short", "long"):
        rows = [(when(v["published_at"]).astimezone(CAIRO), v["week1"]["views"]) for v in public(db).values()
                if v.get("format") == kind and v.get("week1", {}).get("views") is not None]
        out[kind] = {}
        for label, key in (("hour", lambda t: f"{t.hour}:00"), ("day", lambda t: WEEKDAYS[t.weekday()])):
            buckets = {}
            for t, views in rows:
                buckets.setdefault(key(t), []).append(views)
            usable = {n: round(median(v)) for n, v in buckets.items() if len(v) >= MIN_SLOT}
            out[kind][label] = sorted(usable.items(), key=lambda x: -x[1]) if len(usable) >= 2 else []
    return out


def experiments(db: dict, now=None) -> list:
    """Long videos worth a manual A/B test in Studio. Each video is suggested once."""
    now = now or datetime.now(timezone.utc)
    measured = {i: r for i, v in public(db).items() if v.get("format") == "long" and (r := reach(v))
                and r[0] >= MIN_IMPRESSIONS}
    if len(measured) < 5:
        return []
    usual = median(r[1] for r in measured.values())
    return [{"id": i, "impressions": r[0], "ctr": r[1], "usual": usual} for i, r in measured.items()
            if r[1] < usual * 0.7 and age_days(db["videos"][i], now) >= EXPERIMENT_AGE
            and i not in db["experiments"]][:2]
