"""Incremental analytics collection. Each stage is saved, so an interrupted run continues.

A missing number stays missing (None / no key). Zero is stored only when YouTube says zero.
"""
import csv
import gzip
import io
import re
from datetime import date, datetime, timedelta, timezone

from yt_api import APIError, AuthError, BudgetExceeded, DATA, REPORTING

START = "2005-02-14"  # YouTube's first day: lifetime numbers
VIDEO_METRICS = ("views,engagedViews,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,"
                 "subscribersGained,subscribersLost,likes,comments,shares")
DAY_METRICS = "views,estimatedMinutesWatched,averageViewDuration,subscribersGained,subscribersLost"
REACH = "channel_reach_basic_a1"
RETENTION_PER_RUN, SINGLE_PER_RUN, WEEK1_PER_RUN = 10, 20, 10
RETENTION_MIN_VIEWS = 50


def iso_seconds(text: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", text or "")
    d, h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 0, 0)
    return d * 86400 + h * 3600 + mi * 60 + s


def when(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def age_days(video: dict, now: datetime) -> float:
    return (now - when(video["published_at"])).total_seconds() / 86400


def public(db: dict) -> dict:
    return {i: v for i, v in db["videos"].items()
            if v.get("published_at") and v.get("status") == "public" and not v.get("deleted")}


# ---------- stages ----------
def videos(client, db, now):
    """The channel's uploads (Data API). Private, scheduled and deleted ones are marked."""
    channel = client.request("GET", f"{DATA}/channels", {"part": "contentDetails,statistics", "mine": "true"})
    if not channel.get("items"):
        raise AuthError("this login has no YouTube channel")
    info = channel["items"][0]
    db["subscriber_count"] = int(info["statistics"].get("subscriberCount", 0))
    uploads = info["contentDetails"]["relatedPlaylists"]["uploads"]
    ids = [x["contentDetails"]["videoId"] for x in client.pages(
        f"{DATA}/playlistItems", {"part": "contentDetails", "playlistId": uploads, "maxResults": 50}, "items")]
    found = set()
    for i in range(0, len(ids), 50):
        page = client.request("GET", f"{DATA}/videos",
                              {"part": "snippet,status,contentDetails", "id": ",".join(ids[i:i + 50])})
        for item in page.get("items", []):
            found.add(item["id"])
            video = db["videos"].setdefault(item["id"], {})
            seconds = iso_seconds(item["contentDetails"].get("duration", ""))
            video.update(title=item["snippet"]["title"], published_at=item["snippet"]["publishedAt"],
                         status=item["status"]["privacyStatus"], seconds=seconds, deleted=False)
            # length only; the Analytics content type replaces this guess when it arrives
            video.setdefault("format", "short" if 0 < seconds <= 180 else "long")
    for key, video in db["videos"].items():
        if key not in found:
            video["deleted"] = True
            for old in ("metrics", "retention", "reach", "snapshots", "week1", "traffic"):  # don't keep removed data
                video.pop(old, None)


def records(db, state: dict, shorts: dict):
    """What the pipelines know and YouTube doesn't: topic, series, style, thumbnail."""
    from series import playlist_ids  # read at run time: it depends on a variable
    playlists = playlist_ids()
    for r in [*state.get("episodes", []), *shorts.get("videos", [])]:
        video = db["videos"].setdefault(r["video_id"], {})
        series = r.get("series", "")
        video.update({k: v for k, v in {
            "topic": r.get("topic"), "category": series, "style": r.get("style") or r.get("kind"),
            "playlist": playlists.get(series), "thumbnail": r.get("thumb"), "source": r.get("source"),
            "scenes": r.get("timeline"), "cast": r.get("cast")}.items() if v})


def totals(client, db, now):
    """Lifetime numbers per video. The top report gives 200 at most; the rest are asked one by one."""
    end = now.date().isoformat()
    rows = client.report(startDate=START, endDate=end, metrics=VIDEO_METRICS, dimensions="video",
                         sort="-views", maxResults=200)
    got = {r.pop("video"): r for r in rows}
    missing = [i for i in public(db) if i not in got]
    missing.sort(key=lambda i: db["videos"][i].get("metrics_at", ""))
    for key in missing[:SINGLE_PER_RUN]:
        single = client.report(startDate=START, endDate=end, metrics=VIDEO_METRICS, filters=f"video=={key}")
        if single:
            got[key] = single[0]
    for key, metrics in got.items():
        video = db["videos"].get(key)
        if video is None:
            continue
        video["metrics"], video["metrics_at"] = metrics, end
        snaps = [s for s in video.get("snapshots", []) if s[0] != end]
        video["snapshots"] = (snaps + [[end, metrics.get("views"), metrics.get("estimatedMinutesWatched")]])[-30:]


def content_types(client, db, now):
    """Shorts or long, as YouTube classifies them."""
    rows = client.report(startDate=START, endDate=now.date().isoformat(), metrics="views",
                         dimensions="video,creatorContentType", sort="-views", maxResults=200)
    names = {"SHORTS": "short", "VIDEO_ON_DEMAND": "long", "shorts": "short", "videoOnDemand": "long"}
    for r in rows:
        kind = names.get(r.get("creatorContentType"))
        if kind and r["video"] in db["videos"]:
            db["videos"][r["video"]]["format"] = kind


def daily(client, db, now):
    end = now.date()
    for row in client.report(startDate=(end - timedelta(days=90)).isoformat(), endDate=end.isoformat(),
                             metrics=DAY_METRICS, dimensions="day", sort="day"):
        db["daily"][row.pop("day")] = row
    db["daily"] = dict(sorted(db["daily"].items())[-400:])


def search_terms(client, db, now):
    """What people typed to find the channel: real interest."""
    end = now.date()
    rows = client.report(startDate=(end - timedelta(days=90)).isoformat(), endDate=end.isoformat(),
                         metrics="views", dimensions="insightTrafficSourceDetail",
                         filters="insightTrafficSourceType==YT_SEARCH", sort="-views", maxResults=25)
    db["search_terms"] = [[r["insightTrafficSourceDetail"], r["views"]] for r in rows]


def week1(client, db, now):
    """The first 7 days of each video, so publishing times can be compared fairly."""
    due = [(i, v) for i, v in public(db).items() if "week1" not in v and age_days(v, now) >= 10]
    due.sort(key=lambda x: x[1]["published_at"], reverse=True)
    for key, video in due[:WEEK1_PER_RUN]:
        start = when(video["published_at"]).date()
        rows = client.report(startDate=start.isoformat(), endDate=(start + timedelta(days=6)).isoformat(),
                             metrics="views,estimatedMinutesWatched,subscribersGained", filters=f"video=={key}")
        if rows:
            video["week1"] = rows[0]


def retention(client, db, now):
    """Audience retention curves, one video per request, refreshed weekly."""
    old = (now - timedelta(days=7)).date().isoformat()
    due = [(i, v) for i, v in public(db).items()
           if age_days(v, now) >= 3 and (v.get("metrics", {}).get("views") or 0) >= RETENTION_MIN_VIEWS
           and v.get("retention", {}).get("at", "") <= old]
    due.sort(key=lambda x: (x[1].get("retention", {}).get("at", ""), -x[1]["metrics"]["views"]))
    for key, video in due[:RETENTION_PER_RUN]:
        rows = client.report(startDate=START, endDate=now.date().isoformat(), filters=f"video=={key}",
                             dimensions="elapsedVideoTimeRatio",
                             metrics="audienceWatchRatio,relativeRetentionPerformance")
        video["retention"] = {"at": now.date().isoformat(), "points": [
            [r["elapsedVideoTimeRatio"], r.get("audienceWatchRatio"), r.get("relativeRetentionPerformance")]
            for r in rows]}


def reach(client, db, now):
    """Thumbnail impressions and CTR come only from the bulk Reporting API."""
    job = db.get("reach_job")
    if not job:
        jobs = client.pages(f"{REPORTING}/jobs", {}, "jobs")
        job_id = next((j["id"] for j in jobs if j.get("reportTypeId") == REACH), None)
        if not job_id:
            job_id = client.request("POST", f"{REPORTING}/jobs",
                                    body={"reportTypeId": REACH, "name": "reach"})["id"]
        job = db["reach_job"] = {"id": job_id, "after": ""}
    params = {"createdAfter": job["after"]} if job["after"] else {}
    reports = sorted(client.pages(f"{REPORTING}/jobs/{job['id']}/reports", params, "reports"),
                     key=lambda r: r["createTime"])
    for item in reports:  # oldest first, so a corrected report replaces the earlier one
        if not item["downloadUrl"].startswith("https://youtubereporting.googleapis.com/"):
            raise APIError(0, "badDownloadUrl")  # never send the token anywhere else
        raw = client.request("GET", item["downloadUrl"], raw=True)
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
            video = db["videos"].get(row["video_id"])
            if video is None or not row.get("video_thumbnail_impressions"):
                continue
            day = row["date"]
            day = f"{day[:4]}-{day[4:6]}-{day[6:]}" if "-" not in day else day
            ctr = row.get("video_thumbnail_impressions_ctr")
            video.setdefault("reach", {})[day] = [int(float(row["video_thumbnail_impressions"])),
                                                  float(ctr) if ctr else None]
        job["after"] = item["createTime"]
    cut = (now.date() - timedelta(days=90)).isoformat()
    for video in db["videos"].values():
        if "reach" in video:
            video["reach"] = {d: v for d, v in video["reach"].items() if d >= cut}


def eligibility(client, db, now):
    """Estimates for the Partner Program: public videos only, long and Shorts kept apart."""
    seen = public(db)
    out = {}
    for days in (365, 90):
        rows = client.report(startDate=(now.date() - timedelta(days=days)).isoformat(),
                             endDate=now.date().isoformat(), metrics="estimatedMinutesWatched,engagedViews",
                             dimensions="video,creatorContentType", sort="-estimatedMinutesWatched",
                             maxResults=200)
        kinds = {}
        for r in rows:
            if r["video"] in seen and r.get("estimatedMinutesWatched") is not None:
                kind = "short" if str(r.get("creatorContentType")).lower() == "shorts" else \
                    "long" if str(r.get("creatorContentType")).lower() in ("video_on_demand", "videoondemand") \
                    else "other"
                total = kinds.setdefault(kind, [0, 0])
                total[0] += r["estimatedMinutesWatched"]
                total[1] += r.get("engagedViews") or 0
        out[days] = kinds if rows else None  # no rows at all is "unavailable", not zero

    def total(days, kind, index, divide=1):
        return None if out[days] is None else round(out[days].get(kind, [0, 0])[index] / divide, 1)

    db["eligibility"] = {"long_hours": total(365, "long", 0, 60), "shorts_hours": total(365, "short", 0, 60),
                         "shorts_views": total(90, "short", 1)}


def funnel(client, db, now):
    """Where viewers of episodes that have Shorts came from (SHORTS_CONTENT_LINKS = the related video link)."""
    sources = {v.get("source") for v in db["videos"].values() if v.get("source")}
    due = sorted((i for i in public(db) if i in sources),
                 key=lambda i: db["videos"][i].get("traffic_at", ""))[:10]
    for key in due:
        rows = client.report(startDate=START, endDate=now.date().isoformat(), filters=f"video=={key}",
                             dimensions="insightTrafficSourceType", metrics="views,estimatedMinutesWatched")
        db["videos"][key]["traffic"] = {r["insightTrafficSourceType"]: [r["views"], r["estimatedMinutesWatched"]]
                                        for r in rows}
        db["videos"][key]["traffic_at"] = now.date().isoformat()


STAGES = (("videos", videos), ("totals", totals), ("content_types", content_types), ("daily", daily),
          ("search_terms", search_terms), ("eligibility", eligibility), ("funnel", funnel), ("reach", reach), ("week1", week1),
          ("retention", retention))


def collect(client, db: dict, save, state: dict, shorts: dict, now: datetime | None = None) -> dict:
    """Run the stages that are not done today. One broken stage doesn't stop the others."""
    now = now or datetime.now(timezone.utc)
    today = date.isoformat(now.date())
    point = db["checkpoint"] if db["checkpoint"].get("date") == today else {"date": today, "done": []}
    db["checkpoint"] = point
    records(db, state, shorts)
    for name, stage in STAGES:
        if name in point["done"]:
            continue
        try:
            stage(client, db, now)
        except AuthError:
            raise
        except BudgetExceeded as exc:
            db["problems"][name] = str(exc)
            break
        except APIError as exc:
            db["problems"][name] = str(exc)[:200]
            if exc.reason in ("quotaExceeded", "dailyLimitExceeded"):
                break
            if name == "videos":
                raise
            continue
        db["problems"].pop(name, None)
        point["done"].append(name)
        if name == "videos":
            records(db, state, shorts)
        db["collected_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        save(db)
    save(db)
    return db
