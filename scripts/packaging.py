"""Titles, description, tags and the thumbnail plan.

The scores are an editorial checklist (model ratings plus fixed rules). They are not
a click-through prediction: only real YouTube data can say which option performs better.
"""
import re

from gemini import ask_json
from series import SERIES, playlist_link
from storyboard_gen import BANNED, wrong_names

CRITERIA = ("curiosity", "clarity", "relevance", "accuracy", "search", "mobile")
WEIGHTS = {"curiosity": 2, "clarity": 2, "relevance": 1.5, "accuracy": 2.5, "search": 1, "mobile": 1}
CLICKBAIT = ("صدمة", "لن تصدق", "مش هتصدق", "100%", "شاهد قبل الحذف", "عاجل", "فضيحة")
TITLE_LIMIT, MOBILE_TITLE, THUMB_WORDS = 100, 55, 5


def safe_text(text: str) -> str:
    """YouTube rejects < and > in titles and descriptions."""
    return re.sub(r"[<>]", "", str(text)).strip()


def _problem(text: str, cast) -> bool:
    return bool(not text or any(w in text for w in (*BANNED, *CLICKBAIT)) or wrong_names(text, cast))


def score_title(candidate: dict, cast) -> float:
    """0 means rejected. Otherwise 0..10."""
    title = safe_text(candidate.get("title", ""))
    if len(title) > TITLE_LIMIT or _problem(title, cast):
        return 0
    try:
        marks = {c: min(10.0, max(0.0, float(candidate["scores"][c]))) for c in CRITERIA}
    except (KeyError, TypeError, ValueError):
        return 0
    if marks["accuracy"] < 7:  # a title must never promise what the story doesn't give
        return 0
    total = sum(marks[c] * WEIGHTS[c] for c in CRITERIA) / sum(WEIGHTS.values())
    total -= max(0, len(title) - MOBILE_TITLE) * 0.05  # long titles are cut on phones
    return round(max(0.1, total), 2)


def fallback_package(outline: dict) -> dict:
    title = safe_text(outline["title_ar"])[:TITLE_LIMIT]
    return {"title": title, "candidates": [{"title": title, "score": None}],
            "summary": safe_text(outline.get("description_ar", "")),
            "keywords": [], "thumb_texts": [safe_text(outline.get("thumb_ar") or title)],
            "tags": clean_tags(outline.get("tags", []))}


def clean_tags(tags) -> list:
    """Few, short, unique and on topic. YouTube limits the total length."""
    out, size = [], 0
    for tag in tags if isinstance(tags, list) else []:
        tag = safe_text(tag).lstrip("#").strip()
        if not tag or len(tag) > 30 or tag in out or any(w in tag for w in (*BANNED, *CLICKBAIT)):
            continue
        if size + len(tag) > 400 or len(out) == 10:
            break
        out.append(tag)
        size += len(tag) + 2
    return out


def make_package(outline: dict, story: str) -> dict:
    """Three titles judged against the finished story, so accuracy can really be checked."""
    cast = outline.get("cast", [])
    fallback = fallback_package(outline)

    def check(d):
        ranked = []
        for c in list(d.get("titles", []))[:3]:
            if isinstance(c, dict) and (score := score_title(c, cast)):
                ranked.append({"title": safe_text(c["title"]), "score": score})
        if not ranked:
            raise ValueError("no usable title")
        ranked.sort(key=lambda c: -c["score"])
        summary = safe_text(d.get("summary", ""))
        if _problem(summary, cast) or len(summary) > 500:
            summary = fallback["summary"]
        keywords = [k for k in clean_tags(d.get("keywords", [])) if not wrong_names(k, cast)][:5]
        thumbs = [safe_text(t) for t in d.get("thumb_texts", [])]
        thumbs = [t for t in thumbs if not _problem(t, cast) and len(t.split()) <= THUMB_WORDS][:3]
        return {"title": ranked[0]["title"], "candidates": ranked, "summary": summary, "keywords": keywords,
                "thumb_texts": thumbs or fallback["thumb_texts"],
                "tags": clean_tags(d.get("tags", [])) or fallback["tags"]}

    return ask_json(f"""إنت محرر قناة يوتيوب كرتون بالعامية المصرية. ده السيناريو النهائي للحلقة:
{story[:12000]}
الوعد اللي الحلقة اتبنت عليه: {outline.get('promise', '')}
اكتب 3 عناوين مختلفة، كل واحد أقل من 55 حرف، وقيّم كل عنوان من 0 لـ 10 بصراحة في:
curiosity (فضول), clarity (وضوح), relevance (ارتباط بالقصة), accuracy (الحلقة بتحقق اللي العنوان بيقوله),
search (كلام ممكن حد يدور عليه), mobile (يتقري بسرعة على الموبايل).
ممنوع عناوين مضللة أو "مش هتصدق" أو أرقام مش موجودة في القصة، وممنوع تحرق النهاية.
summary: ملخص من جملتين أو 3 من غير حرق النهاية، فيه الكلمات المفتاحية بشكل طبيعي.
keywords: من 3 لـ 5 كلمات مرتبطة فعلاً بالقصة. tags: من 5 لـ 10 مرتبطة فعلاً.
thumb_texts: 3 اختيارات لنص الصورة المصغرة، كل واحد من 2 لـ 4 كلمات ومطابق للقصة.
ارجع JSON: {{"titles":[{{"title": str, "scores": {{"curiosity": int, "clarity": int, "relevance": int,
"accuracy": int, "search": int, "mobile": int}}}}], "summary": str, "keywords": [str], "tags": [str],
"thumb_texts": [str]}}""", check)


def timestamps(scenes: list, intro: float = 0.0) -> str:
    """YouTube chapters: start at 0:00, at least 3, each at least 10 seconds."""
    marks, at = [], 0.0
    for i, scene in enumerate(scenes):
        label = safe_text(scene.get("chapter") or "")
        if not label:
            label = " ".join(scene["summary"].split()[:5])
        if not marks or at - marks[-1][0] >= 10:
            marks.append((at, label[:60]))
        at += scene["seconds"] + (intro if i == 0 else 0)
    if len(marks) > 1 and at - marks[-1][0] < 10:
        marks.pop()
    if len(marks) < 3:
        return ""
    return "\n".join(f"{int(t // 60)}:{int(t % 60):02d} {label}" for t, label in marks)


def build_description(package: dict, scenes: list, series_key: str, channel: str = "", playlist: str = "",
                      next_links: str = "") -> str:
    parts = [package["summary"]]
    if package.get("keywords"):
        parts.append("في الحلقة دي: " + "، ".join(package["keywords"]))
    if series_key in SERIES:
        line = f"من سلسلة: {SERIES[series_key]['name']}"
        link = playlist or playlist_link(series_key)
        parts.append(f"{line}\n{link}" if link else line)
    if next_links:
        parts.append(next_links)
    marks = timestamps(scenes)
    if marks:
        parts.append(marks)
    parts.append(f"لو الحكاية عجبتك اشترك في {channel or 'القناة'} علشان تشوف الحكايات الجاية.")
    return safe_text("\n\n".join(p for p in parts if p))[:4900]
