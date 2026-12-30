"""Ranked topic ideas. Gemini proposes and rates; code measures repetition and past results."""
import json
import os

from collect import public
from insights import groups, performance, retention_summary
from series import SERIES
from storyboard_gen import BANNED, CONTENT_RULES

# positive weights; production_cost and repetition_risk count against (10 = most costly / most repeated)
WEIGHTS = {"relevance": 2.0, "originality": 1.5, "story": 2.0, "interest": 1.5, "history": 1.5,
           "retention": 2.0, "production_cost": 0.5, "repetition_risk": 1.5}
RATED = ("relevance", "story", "interest", "retention", "production_cost")
AGAINST = ("production_cost", "repetition_risk")


def weights() -> dict:
    """CONTENT_WEIGHTS (JSON) overrides any weight. Bad input is ignored."""
    chosen = dict(WEIGHTS)
    try:
        for k, v in json.loads(os.environ.get("CONTENT_WEIGHTS", "").strip() or "{}").items():
            if k in chosen and 0 <= float(v) <= 10:
                chosen[k] = float(v)
    except (ValueError, TypeError, AttributeError):
        print("WARNING: CONTENT_WEIGHTS is not valid, using the defaults")
    return chosen


def overlap(a: str, b: str) -> float:
    x, y = set(a.split()), set(b.split())
    return len(x & y) / len(x | y) if x and y else 0.0


def used_topics(db: dict, state: dict, shorts: dict) -> list:
    done = [*state.get("history", []), *shorts.get("topics", []), *shorts.get("extracted_topics", [])]
    done += [v.get("topic") or v.get("title", "") for v in db["videos"].values()]
    return [t for t in dict.fromkeys(done) if t]


def score(idea: dict, history: dict, used: list) -> dict | None:
    """history: category -> average performance 0..100, only where there is enough data."""
    text = str(idea.get("topic", "")).strip()
    if not text or any(word in text for word in BANNED):
        return None
    try:
        parts = {k: min(10.0, max(0.0, float(idea["scores"][k]))) for k in RATED}
    except (KeyError, TypeError, ValueError):
        return None
    repeated = max((overlap(text, t) for t in used), default=0.0)
    if repeated >= 0.6:
        return None
    parts["repetition_risk"] = round(10 * repeated, 1)
    parts["originality"] = round(10 * (1 - repeated), 1)
    parts["history"] = history[idea["series"]] / 10 if idea.get("series") in history else None
    w = weights()
    known = [k for k in parts if parts[k] is not None and w[k]]
    total = sum(w[k] for k in known) or 1
    value = sum(w[k] * (10 - parts[k] if k in AGAINST else parts[k]) for k in known) / total
    return {"topic": text, "series": idea.get("series", ""), "why": str(idea.get("why", "")),
            "format": idea.get("format") if idea.get("format") in ("short", "long") else "long",
            "score": round(value, 1), "parts": parts}


def signals(db: dict) -> str:
    scores = performance(db)
    ranked = sorted(scores, key=lambda i: -scores[i]["score"])

    def row(i):
        v = db["videos"][i]
        m = v.get("metrics", {})
        flag = " (مشاهدات كتير بس احتفاظ ضعيف)" if scores[i]["high_views"] and scores[i]["weak_retention"] else ""
        return (f"- {v.get('topic') or v.get('title')}: {v.get('format')}, views={m.get('views')}, "
                f"viewed%={m.get('averageViewPercentage')}, subs={m.get('subscribersGained')}{flag}")

    ret = retention_summary(db)
    lines = ["أحسن فيديوهات:", *map(row, ranked[:8]), "أضعف فيديوهات:", *map(row, ranked[8:][-5:]),
             f"وسيط اللي فضلوا بعد البداية: {ret['typical'] or 'غير معروف'}",
             f"التصنيفات: {[(g['name'], g['score']) for g in groups(db, 'category') if g['enough']]}",
             f"كلمات بحث حقيقية: {[t for t, _ in db.get('search_terms', [])[:10]]}"]
    return "\n".join(lines) if scores else "مفيش بيانات أداء كفاية لسه، ما تفترضش أي حاجة عن الجمهور."


def make_ideas(db: dict, state: dict, shorts: dict, trends: list, ask_json) -> list:
    used = used_topics(db, state, shorts)
    history = {g["name"]: g["score"] for g in groups(db, "category") if g["enough"]}
    safe = [t for t in trends if not any(word in t for word in BANNED)][:15]

    def check(d):
        found = [s for i in d["ideas"] if isinstance(i, dict) and (s := score(i, history, used))]
        if len(found) < 5:
            raise ValueError("not enough new ideas")
        return sorted(found, key=lambda x: -x["score"])

    ideas = ask_json(f"""إنت مخطط محتوى لقناة يوتيوب كرتون بالعامية المصرية عن المال ومهارات الحياة.
{CONTENT_RULES}
الأرقام اللي تحت إشارات مش ضمان. ما تختارش موضوع لمجرد إنه جاب مشاهدات لو الاحتفاظ كان ضعيف.
{signals(db)}
عناوين رائجة في مصر دلوقتي (استلهم بس لو مناسبة للقناة، ما تنسخش): {safe}
مواضيع اتعملت قبل كده (ممنوع تتكرر): {used[-60:]}
اقترح 12 فكرة جديدة. لكل فكرة قيّم من 0 لـ 10 بصراحة: relevance (ارتباط بالقناة), story (قوة الحكاية),
interest (اهتمام الجمهور), retention (تقدر تشد للآخر), production_cost (10 = صعبة ومحتاجة رسومات كتير).
series واحد من {list(SERIES)}. format: long أو short. why: سبب في سطر من غير وعود بنتايج.
ارجع JSON: {{"ideas": [{{"topic": str, "series": str, "format": str, "why": str, "scores": {{"relevance": int,
"story": int, "interest": int, "retention": int, "production_cost": int}}}}]}}""", check)
    return ideas[:10]
