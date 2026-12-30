"""Arabic text of the Telegram reports. "غير متاح" means no data; 0 means YouTube said zero."""
from insights import (MIN_GROUP, change, clock, experiments, formats, groups, metric, performance, publishing,
                      reach, retention_summary, retention_trend)
from collect import public
from series import SERIES

NA = "غير متاح"
KIND = {"short": "شورتس", "long": "فيديوهات طويلة"}


def num(value, unit: str = "") -> str:
    if value is None:
        return NA
    text = f"{value:,.1f}".removesuffix(".0") if isinstance(value, float) else f"{value:,}"
    return text + unit


def header(db: dict, title: str) -> str:
    stamp = db.get("collected_at", "")[:10] or NA
    return f"{title}\nآخر تجميع: {stamp} (أرقام YouTube بتتأخر يومين أو تلاتة)"


def line(db, video_id, extra: str = "") -> str:
    v = db["videos"][video_id]
    return (f"• {v.get('title', video_id)[:60]}\n  مشاهدات {num(metric(v, 'views'))} | متوسط المشاهدة "
            f"{num(metric(v, 'averageViewDuration'), 'ث')} ({num(metric(v, 'averageViewPercentage'), '%')}){extra}")


def delta(db, field: str, label: str, unit: str = "") -> str:
    result = change(db, field)
    if not result:
        return f"{label} (7 أيام): {NA}"
    now, before, end = result
    old = f"، الأسبوع اللي قبله {num(before, unit)}" if before is not None else "، مفيش مقارنة لسه"
    return f"{label} (7 أيام لحد {end}): {num(now, unit)}{old}"


def stats(db) -> str:
    rows = [header(db, "📊 إحصائيات القناة"), f"المشتركين: {num(db.get('subscriber_count'))}",
            delta(db, "views", "المشاهدات"), delta(db, "estimatedMinutesWatched", "دقايق المشاهدة"),
            delta(db, "subscribersGained", "مشتركين جدد")]
    for kind, f in formats(db).items():
        rows.append(f"\n{KIND[kind]} ({f['videos']}): مشاهدات {num(f['views'])}، دقايق {num(f['minutes'])}، "
                    f"مشتركين {num(f['subscribers'])}، وسيط متوسط المشاهدة {num(f['seconds'], 'ث')} "
                    f"({num(f['percent'], '%')})")
    reaches = [r for v in public(db).values() if (r := reach(v))]
    shown = sum(r[0] for r in reaches)
    rows.append(f"\nImpressions (آخر 90 يوم): {num(shown if reaches else None)}")
    rows.append("CTR: " + (num(round(sum(r[0] * r[1] for r in reaches) / shown, 1), "%") if reaches else NA))
    rows.append(f"المشاهدين العائدين: {NA} (مفيش في أي API)")
    if db.get("problems"):
        rows.append("\n⚠️ أجزاء ما اتجمعتش: " + "، ".join(db["problems"]))
    return "\n".join(rows)


def top_videos(db, count: int = 5) -> str:
    scores = performance(db)
    rows = [header(db, "🏆 أداء الفيديوهات"),
            "الدرجة من 100 = 40% احتفاظ + 35% مشاهدات + 25% مشتركين، مقارنة بنفس النوع"]
    for kind in ("long", "short"):
        ranked = sorted((i for i in scores if db["videos"][i]["format"] == kind), key=lambda i: -scores[i]["score"])
        if not ranked:
            rows.append(f"\n{KIND[kind]}: مفيش بيانات كفاية للمقارنة")
            continue
        half = min(count, len(ranked) // 2) or 1
        rows.append(f"\nأحسن {KIND[kind]}:")
        rows += [line(db, i, f" | درجة {scores[i]['score']}") for i in ranked[:half]]
        rows.append(f"أضعف {KIND[kind]}:")
        rows += [line(db, i, f" | درجة {scores[i]['score']}") for i in ranked[half:][-half:]]
    return "\n".join(rows)


def watchtime(db) -> str:
    rows = [header(db, "⏱ وقت المشاهدة"), delta(db, "estimatedMinutesWatched", "دقايق المشاهدة")]
    month = change(db, "estimatedMinutesWatched", 28)
    rows.append(f"آخر 28 يوم: {num(month[0], ' دقيقة') if month else NA}")
    trend = retention_trend(db)
    if trend:
        before = f"، الأسبوع اللي قبله {num(round(trend[1]), 'ث')}" if trend[1] is not None else ""
        rows.append(f"متوسط مدة المشاهدة (7 أيام): {num(round(trend[0]), 'ث')}{before}")
    else:
        rows.append(f"متوسط مدة المشاهدة (7 أيام): {NA}")
    ret = retention_summary(db)
    rows.append(f"\nتحليل الاحتفاظ ({ret['videos']} فيديو عنده منحنى):")
    if not ret["videos"]:
        rows.append(f"{NA}: YouTube بيديه للفيديوهات اللي ليها مشاهدات كفاية")
    for kind, value in ret["typical"].items():
        rows.append(f"{KIND[kind]}: الوسيط {value:.0%} لسه بيتفرجوا بعد {'3' if kind == 'short' else '30'} ثانية")
    for i in ret["weak_openings"][:3]:
        rows.append(f"بداية ضعيفة: {db['videos'][i]['title'][:50]} ({ret['curves'][i]['opening']:.0%})")
    for i in ret["strong"][:3]:
        rows.append(f"احتفاظ أحسن من المعتاد: {db['videos'][i]['title'][:50]}")
    drops = sorted(((d["lost"], i, d) for i, c in ret["curves"].items() for d in c["drops"]),
                   key=lambda x: -x[0])[:3]
    for lost, i, d in drops:
        scene = f"، وقت مشهد «{d['scene']}»" if d["scene"] else ""
        rows.append(f"نزول {lost:.0%} عند {clock(d['at'])} في {db['videos'][i]['title'][:40]}{scene}")
    if drops:
        rows.append("(ده توقيت النزول بس، مش دليل إن المشهد هو السبب)")
    return "\n".join(r for r in rows if r)


def subscribers(db) -> str:
    rows = [header(db, "👥 المشتركين"), f"العدد الحالي: {num(db.get('subscriber_count'))}",
            delta(db, "subscribersGained", "جدد"), delta(db, "subscribersLost", "اللي لغوا")]
    best = sorted((i for i, v in public(db).items() if metric(v, "subscribersGained")),
                  key=lambda i: -metric(db["videos"][i], "subscribersGained"))[:5]
    rows.append("\nأكتر فيديوهات جابت مشتركين:" if best else f"\nالمشتركين لكل فيديو: {NA} أو صفر")
    rows += [line(db, i, f" | +{metric(db['videos'][i], 'subscribersGained')}") for i in best]
    return "\n".join(rows)


def best_topics(db) -> str:
    rows = [header(db, "🎯 المواضيع والتصنيفات")]
    for key, title in (("category", "السلاسل"), ("style", "الأسلوب")):
        found = [g for g in groups(db, key) if g["enough"]]
        rows.append(f"\n{title}:" if found else f"\n{title}: محتاج {MIN_GROUP} فيديوهات على الأقل لكل واحد")
        rows += [f"• {SERIES.get(g['name'], {}).get('name', g['name'])}: {g['score']} ({g['videos']} فيديو)"
                 for g in found]
    scores = performance(db)
    topics = sorted((i for i in scores if db["videos"][i].get("topic")), key=lambda i: -scores[i]["score"])[:5]
    rows.append("\nأنجح المواضيع:" if topics else "\nأنجح المواضيع: مفيش بيانات كفاية")
    for i in topics:
        rows.append(f"• {db['videos'][i]['topic'][:60]}: {scores[i]['score']}")
    traps = [i for i, s in scores.items() if s["high_views"] and s["weak_retention"]]
    if traps:
        rows.append("\nمشاهدات عالية بس احتفاظ ضعيف (ما تقلدهاش):")
        rows += [f"• {db['videos'][i]['title'][:60]}" for i in traps[:3]]
    if db.get("search_terms"):
        rows.append("\nكلمات بحث وصلت للقناة: " + "، ".join(t for t, _ in db["search_terms"][:8]))
    return "\n".join(rows)


def content_ideas(db) -> str:
    if not db.get("ideas"):
        return "💡 مفيش أفكار محفوظة لسه. شغّل content_ideas بعد أول تجميع."
    rows = [f"💡 أفكار مرتبة ({db.get('ideas_at', '')})", "الدرجة من 10 للمقارنة بين الأفكار، مش احتمال نجاح"]
    for n, idea in enumerate(db["ideas"][:8], 1):
        parts = "، ".join(f"{k} {v:g}" if v is not None else f"{k} {NA}" for k, v in idea["parts"].items())
        rows.append(f"\n{n}) [{idea['score']}] {idea['topic']}\n{KIND.get(idea['format'], '')} | {idea['why'][:150]}"
                    f"\n{parts}")
    return "\n".join(rows)


def publishing_report(db) -> str:
    rows = ["🗓 النشر (وسيط مشاهدات أول 7 أيام)"]
    for kind, table in publishing(db).items():
        for label, name in (("hour", "الساعة"), ("day", "اليوم")):
            values = "، ".join(f"{n}: {v:,}" for n, v in table[label][:4])
            rows.append(f"{KIND[kind]} - {name}: {values or 'بيانات غير كافية'}")
    f = formats(db)
    if all(f[k]["videos"] and f[k]["subscribers"] is not None for k in f):
        each = {k: f[k]["subscribers"] / f[k]["videos"] for k in f}
        rows.append(f"مشتركين لكل فيديو: شورتس {each['short']:.1f}، طويل {each['long']:.1f}")
    rows.append("ده ارتباط مش سببية. لو البوت بينشر في ساعة واحدة مش هيبقى فيه مقارنة. الجدول ما بيتغيرش لوحده.")
    return "\n".join(rows)


def experiments_report(db, found=None) -> str:
    found = experiments(db) if found is None else found
    if not found:
        return "🧪 تجارب: مفيش فيديو محتاج تجربة (أو البيانات لسه قليلة)."
    rows = ["🧪 اقتراح تجربة يدوية من YouTube Studio (A/B test)، للفيديوهات الطويلة العامة:"]
    for e in found:
        rows.append(f"• {db['videos'][e['id']]['title'][:60]}\n  CTR {e['ctr']:.1f}% مقابل وسيط {e['usual']:.1f}% "
                    f"من {e['impressions']:,} ظهور\n  https://studio.youtube.com/video/{e['id']}/edit")
    rows.append("ده سبب للتجربة مش دليل إن الصورة وحشة. سيب نتيجة التجربة لـ YouTube.")
    return "\n".join(rows)


def weekly_report(db) -> str:
    return "\n\n".join([stats(db), top_videos(db, 3), watchtime(db), subscribers(db), best_topics(db),
                        publishing_report(db), experiments_report(db)])


def daily_report(db) -> str:
    return "\n\n".join([stats(db), top_videos(db, 2)])


COMMANDS = {"daily": daily_report, "stats": stats, "top_videos": top_videos, "watchtime": watchtime,
            "subscribers": subscribers, "best_topics": best_topics, "content_ideas": content_ideas,
            "weekly_report": weekly_report}


def split(text: str, limit: int = 3500) -> list:
    """Telegram messages have a length limit; cut between lines."""
    parts, current = [], ""
    for row in text.split("\n"):
        if current and len(current) + len(row) + 1 > limit:
            parts.append(current)
            current = ""
        current = f"{current}\n{row[:limit]}" if current else row[:limit]
    return parts + [current]
