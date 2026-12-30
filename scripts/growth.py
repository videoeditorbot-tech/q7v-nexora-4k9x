"""Growth tools: playlist upkeep, next-episode links, the dashboard and recommendations."""
import os
from datetime import datetime, timedelta, timezone

import publish_calendar
from collect import public
from insights import experiments, metric, publishing
from playlists import enabled, sync
from reports import NA, header, num, publishing_report
from sequencing import NEXT_MARK, next_for
from series import PLAYLISTS
from yt_api import Client, DATA

UPDATES_PER_RUN = 3
DAY_NAMES = {"mon": "الاتنين", "tue": "التلات", "wed": "الأربع", "thu": "الخميس", "fri": "الجمعة",
             "sat": "السبت", "sun": "الحد"}


def manage_client():
    """A separate token that may edit playlists. None when it isn't set up."""
    token = os.environ.get("YT_MANAGE_TOKEN_JSON", "").strip()
    return Client(token) if token else None


def link_next(client, db: dict, apply: bool) -> list:
    """Add "next story" to older descriptions. Changes published text, so it needs UPDATE_OLD_DESCRIPTIONS."""
    videos, done = public(db), []
    for video_id, video in sorted(videos.items(), key=lambda x: x[1]["published_at"], reverse=True):
        if len(done) >= UPDATES_PER_RUN:
            break
        if video.get("format") != "long" or video.get("next_linked"):
            continue
        following = next_for(video_id, videos)
        if not following:
            continue
        done.append(f"رابط الحلقة التالية في «{video['title'][:40]}»")
        if not apply:
            continue
        items = client.request("GET", f"{DATA}/videos", {"part": "snippet", "id": video_id}).get("items")
        if not items:
            continue
        old = items[0]["snippet"]
        if NEXT_MARK not in old.get("description", ""):
            text = (f"{old.get('description', '')}\n\n{NEXT_MARK} {videos[following]['title']}\n"
                    f"https://youtu.be/{following}").strip()
            if len(text.encode()) > 5000:
                continue
            # videos.update replaces the whole snippet, so everything editable is sent back unchanged
            keep = {k: old[k] for k in ("title", "categoryId", "tags", "defaultLanguage",
                                        "defaultAudioLanguage") if k in old}
            client.request("PUT", f"{DATA}/videos", {"part": "snippet"},
                           {"id": video_id, "snippet": {**keep, "description": text}})
        video["next_linked"] = following
    return done


def maintain(db: dict, save, client=None) -> list:
    """Run by the daily job."""
    client = client or manage_client()
    if not client:
        return []
    actions = sync(client, db, save)
    apply = os.environ.get("UPDATE_OLD_DESCRIPTIONS", "").strip().lower() == "true"
    if apply:
        actions += link_next(client, db, True)
        save(db)
    return actions


# ---------- reports ----------
def progress(label: str, value, target: int, unit: str = "") -> str:
    if value is None:
        return f"{label}: {NA} من {target:,}{unit}"
    return f"{label}: {num(value)} من {target:,}{unit} ({min(100, value / target * 100):.1f}%)"


def dashboard(db: dict, now=None) -> str:
    now = now or datetime.now(timezone.utc)
    e, subs = db.get("eligibility", {}), db.get("subscriber_count")
    hours, shorts = e.get("long_hours"), e.get("shorts_views")
    later = now.date().isoformat() >= "2027-02-01"
    watch, views = (8000, 20_000_000) if later else (4000, 10_000_000)
    rows = [header(db, "📈 لوحة الأهلية لبرنامج شركاء YouTube"),
            progress("المشتركين", subs, 1000),
            progress("ساعات مشاهدة عامة للفيديوهات الطويلة (365 يوم، تقدير)", hours, watch),
            "أو " + progress("مشاهدات شورتس (90 يوم، تقدير)", shorts, views)]
    if not later:
        rows.append("⚠️ من 1 فبراير 2027 المتقدمين الجداد محتاجين 8,000 ساعة أو 20 مليون مشاهدة شورتس")
    rows += ["\nالمستوى الأصغر (دعم المعجبين): " + progress("مشتركين", subs, 500),
             progress("رفع عام في آخر 90 يوم", sum(
                 v["published_at"] >= (now - timedelta(days=90)).isoformat() for v in public(db).values()), 3),
             progress("ساعات", hours, 3000) + " أو " + progress("شورتس", shorts, 3_000_000),
             f"\nساعات الشورتس (ما بتتحسبش في الساعات المطلوبة): {num(e.get('shorts_hours'))}",
             "الرقم الرسمي في YouTube Studio ← Earn. الوصول للأرقام مش ضمان للقبول."]
    return "\n".join(rows)


def calendar_report(db: dict) -> str:
    plan = publish_calendar.load()
    names = {"long": "الفيديو الطويل", "short": "شورت مستقل", "extracted": "شورت من حلقة (أيام خاصة)"}
    rows = ["🗓 تقويم النشر (بتوقيت القاهرة)"]
    for kind, entry in plan.items():
        days = entry["days"]
        when = "كل يوم" if len(days) == 7 else "، ".join(DAY_NAMES[d] for d in days)
        rows.append(f"{names[kind]}: {when or 'مفيش أيام محددة'}" + (f" الساعة {entry['hour']}:00" if days else ""))
    return "\n".join(rows) + "\n\n" + publishing_report(db)


def playlists_report(db: dict, client=None) -> str:
    client = client or manage_client()
    if not client:
        return "📚 إدارة القوائم مش مفعلة: ضيف YT_MANAGE_TOKEN_JSON."
    actions = sync(client, db, apply=False)
    state = "مفعلة، بتتنفذ في التشغيلة اليومية" if enabled() else "معاينة بس. للتنفيذ حط PLAYLIST_SYNC=true"
    rows = [f"📚 القوائم ({state})"]
    for key, entry in db.get("playlists", {}).items():
        count = sum(key in v.get("in_playlists", []) for v in db["videos"].values())
        rows.append(f"• {entry['title']}: {count} فيديو\n  https://www.youtube.com/playlist?list={entry['id']}")
    rows += ["\nالمطلوب:", *actions[:25]] if actions else ["مفيش تعديلات مطلوبة."]
    return "\n".join(rows)


def funnel(db: dict) -> list:
    """(long video id, its Shorts, views and minutes that came from Shorts links)."""
    out = []
    for video_id, video in public(db).items():
        shorts = [v for v in public(db).values() if v.get("source") == video_id]
        if shorts:
            clicks = video.get("traffic", {}).get("SHORTS_CONTENT_LINKS")
            if clicks is None and "traffic" in video:
                clicks = [0, 0]
            out.append((video_id, shorts, clicks))
    return out


def recommendations(db: dict) -> str:
    rows = [header(db, "🧭 توصيات")]
    waiting = sorted((v for v in db["videos"].items() if v[1].get("source") and not v[1].get("deleted")),
                     key=lambda x: x[1].get("published_at", ""), reverse=True)[:5]
    if waiting:
        rows.append("\nاتأكد إن الشورتس دي ليها Related video من Studio:")
        rows += [f"• https://studio.youtube.com/video/{i}/edit ← https://youtu.be/{v['source']}" for i, v in waiting]
    for video_id, shorts, clicks in funnel(db)[:5]:
        views = [metric(s, "views") for s in shorts if metric(s, "views") is not None]
        rows.append(f"\n«{db['videos'][video_id]['title'][:40]}»: {len(shorts)} شورت، مشاهداتهم "
                    f"{num(sum(views) if views else None)}\n  وصلوا للحلقة من رابط الشورت: "
                    + (f"{clicks[0]:,} مشاهدة، {clicks[1]:,} دقيقة" if clicks else NA))
    for e in experiments(db):
        rows.append(f"\nجرّب A/B لصورة «{db['videos'][e['id']]['title'][:40]}»")
    if not any(publishing(db)[k]["hour"] for k in ("long", "short")):
        rows.append("\nمواعيد النشر: لسه مفيش بيانات كفاية لتغييرها.")
    return "\n".join(rows)


def next_episode(db: dict) -> str:
    videos = public(db)
    long = sorted((i for i, v in videos.items() if v.get("format") == "long"),
                  key=lambda i: videos[i]["published_at"], reverse=True)[:5]
    rows = [header(db, "⏭ الحلقة التالية")]
    idea = next((i for i in db.get("ideas", []) if i["format"] == "long"), None)
    rows.append(f"اقتراح الحلقة الجاية: {idea['topic']}" if idea else "مفيش أفكار محفوظة (/content_ideas)")
    rows.append("\nEnd screen (من Studio بس، مالوش API):")
    for i in long:
        following = next_for(i, videos)
        if following:
            rows.append(f"• في «{videos[i]['title'][:35]}» ضيف «{videos[following]['title'][:35]}»\n"
                        f"  https://studio.youtube.com/video/{i}/edit")
    if len(rows) == 3:
        rows.append("لسه مفيش حلقتين مترابطتين منشورتين.")
    return "\n".join(rows)


COMMANDS = {"dashboard": dashboard, "calendar": calendar_report, "playlists": playlists_report,
            "recommendations": recommendations, "next_episode": next_episode}
