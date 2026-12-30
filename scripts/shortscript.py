"""The rules and prompt of a Short, shared by new ideas and moments taken from episodes."""
import json
import random

from packaging import CLICKBAIT, clean_tags, safe_text, score_title
from props_words import prop_for
from series import SERIES
from storyboard_gen import BANNED, CONTENT_RULES, INTRO_WORDS, MENTIONS, similar, wrong_names

VAGUE_QUESTIONS = ("إيه رأيك", "ايه رأيك", "إيه رأيكم", "ايه رأيكم", "عجبك الفيديو")


def check_short(d: dict, history: list, lib: dict, titles: list = ()) -> dict:
    """Raises ValueError so the model is asked again."""
    shots = []
    for s in d["shots"]:
        text = str(s.get("text", "")).strip()
        if not text:
            continue
        bg = s.get("bg") if s.get("bg") in lib["backgrounds"] else random.choice(list(lib["backgrounds"]))
        cast = [[c["name"], c.get("pose", "idle")] for c in s.get("chars") or []
                if c.get("name") in lib["characters"]][:2]
        shots.append({"text": text, "bg": bg, "chars": cast, "prop": prop_for(text, lib["props"])})
    if len(shots) < 5:
        raise ValueError("need at least 5 shots")
    first, last = shots[0]["text"], shots[-1]["text"]
    if len(first.split()) > 7:
        raise ValueError("the opening sentence is too long")
    if any(first.startswith(w) for w in INTRO_WORDS):
        raise ValueError("no introductions, open with the hook")
    if "؟" not in last and "?" not in last:
        raise ValueError("the Short must end with a question")
    if len(last.split()) < 4 or last.strip(" ؟?").endswith(VAGUE_QUESTIONS):
        raise ValueError("the closing question must be specific")
    for s in shots:
        if "الحمام" in s["text"] and "bathroom" in lib["backgrounds"]:
            s["bg"] = "bathroom"
    words = sum(len(s["text"].split()) for s in shots)
    if not 35 <= words <= 75:  # about 20 to 30 seconds
        raise ValueError(f"short script has {words} words")
    everything = json.dumps(d, ensure_ascii=False)
    found = [w for w in (*BANNED, *CLICKBAIT) if w in everything]
    if found:
        raise ValueError(f"sensitive or misleading wording: {found}")
    if wrong_names(everything, list(MENTIONS)):
        raise ValueError("a name that is not allowed")
    if similar(str(d["topic"]), history):
        raise ValueError("this topic was already used")
    cast = list({n for s in shots for n, _ in s["chars"]})
    candidates = [c for c in d.get("titles", []) if isinstance(c, dict)][:3]
    ranked = sorted(candidates, key=lambda c: -score_title(c, cast))
    title = ranked[0]["title"] if ranked and score_title(ranked[0], cast) else d["title"]
    if similar(safe_text(title), list(titles)):
        raise ValueError("this title was already used")
    series = d.get("series") if d.get("series") in SERIES else "life"
    return {"topic": str(d["topic"]), "title": safe_text(title), "hook": str(d["hook"]), "shots": shots,
            "series": series, "tags": clean_tags(d.get("tags", []))}


def short_prompt(kind: str, history: list, lib: dict, source: str = "") -> str:
    chars = {n: sorted(p) for n, p in lib["characters"].items()}
    task = f"""اكتب فيديو يوتيوب شورت كرتون بالعامية المصرية، نوعه "{kind}"، عن المال أو مهارات الحياة اليومية."""
    if source:
        task = f"""ده مشهد من حلقة طويلة على القناة:
{source}
حوّله لشورت مستقل بالعامية المصرية يتفهم لوحده من غير ما حد يشوف الحلقة: عرّف الموقف في جملة، واطلع منه
بفكرة واحدة واضحة. أعد كتابته، ماتقصش جمل من النص زي ما هي. ماتضيفش معلومات مش صحيحة."""
    return f"""{task}
{CONTENT_RULES}
ممنوع تكرار: {history[-40:]}
من 45 لـ 60 كلمة، 6 لقطات قصيرة.
اللقطة 1: خطاف من 3 لـ 6 كلمات بس، يثير الفضول على طول، من غير مقدمة ومن غير مبالغة أو تضليل.
اللقطة 2 أو 3 بالكتير: اكشف الإجابة أو المفاجأة (خلال أول 7 ثواني).
اللقطات 4 و5: معلومة زيادة أو نتيجة غير متوقعة (صحيحة، من غير أرقام مخترعة).
اللقطة 6: سؤال محدد للمشاهد يرد عليه في التعليقات (زي: إنت بتحوش فلوسك فين؟)، مش "إيه رأيك".
الخلفية تبقى مناسبة للكلام (الحنفية في bathroom أو kitchen).
غير تعبير الشخصية (pose) في كل لقطة. جمل عامية سليمة ومفهومة.
ممنوع تذكر معلومة تاريخية أو أصل كلمة إلا لو مشهورة ومؤكدة.
titles: 3 عناوين مختلفة أقل من 55 حرف، مطابقة للمحتوى، وقيّم كل واحد من 0 لـ 10.
series: واحد من {list(SERIES)}. tags: من 3 لـ 6 مرتبطة فعلاً.
backgrounds={list(lib['backgrounds'])}
characters(name: poses)={chars}
ممنوع تماماً اسم سلمى أو مرسي.
كل شخصية ليها اسم ثابت: omar=عمر، gedo=جدو، teta=تيتا، yassin=ياسين، salma=ريم، mona=منى، baba=عم أحمد.
ارجع JSON واحد: {{"topic": str, "title": str, "hook": "من 2 لـ 5 كلمات", "series": str, "tags": [str],
"titles": [{{"title": str, "scores": {{"curiosity": int, "clarity": int, "relevance": int, "accuracy": int,
"search": int, "mobile": int}}}}], "shots":[{{"text": str, "bg": str, "chars": [{{"name": str, "pose": str}}]}}]}}"""
