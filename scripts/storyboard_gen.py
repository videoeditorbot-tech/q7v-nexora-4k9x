"""Writes the episode, using only the drawings that exist in assets/."""
import difflib
import glob
import os

from config import ASSETS_DIR, CHANNEL_THEME, EPISODE_TOPIC
from gemini import ask_json
from guard import good_image
from props_words import prop_for

MINUTES = int(os.environ.get("EPISODE_MINUTES", "").strip() or 8)
SCENES = max(5, round(MINUTES * 0.85))
RULES = 8  # raise this after changing the rules, so a saved old episode is dropped

FIRST_TOPIC = "ماذا لو اختفى المال وعدنا للمقايضة؟"
# one style per episode, in order, so two episodes in a row never feel the same: (name, how to tell it)
FORMATS = [
    ("ماذا لو", "حدث خيالي غريب، مواقف مضحكة بتكبر، وفي الآخر حل ودرس. مثال: ماذا لو الوقت بقى هو العملة؟"),
    ("حكاية بدرس", "قصة ليها بطل ومشكلة وغلطة ونهاية سعيدة. مثال: عمر وأول مصروف"),
    ("رحلة في التاريخ", "الشخصيات ترجع بالزمن وتشوف البداية. مثال: حكاية أول عملة"),
    ("صاحبين وطريقتين", "شخصيتين بيتصرفوا عكس بعض ونشوف النتيجة. مثال: المدخر والمبذر"),
    ("إزاي بيشتغل", "شرح مبسط لحاجة من الحياة اليومية بأمثلة. مثال: رحلة رغيف العيش من القمح للبيت"),
    ("تحدي", "بطل بيعمل تحدي لمدة أسبوع وكل يوم موقف. مثال: أسبوع من غير ما أشتري حاجة ملهاش لازمة"),
    ("أغلاط مشهورة", "عدد من الأغلاط، كل واحدة بموقف مضحك وحلها. مثال: 7 أغلاط وإنت بتتسوق"),
    ("لغز وتشويق", "حاجة اختفت أو موقف محير، ونكتشف السبب خطوة خطوة. مثال: مصروف البيت راح فين؟"),
]

CONTENT_RULES = """قواعد إجبارية: محتوى خفيف مناسب للعيلة. ممنوع تماماً: السياسة والحكومات وقراراتها،
التضخم والغلا والأزمات الاقتصادية، الدولار وأسعار العملات، الضرايب والديون العامة، الأحكام الدينية والفوايد البنكية،
العملات الرقمية، البورصة ونصايح الاستثمار، المراهنات، الحروب، وأي مقارنة بين دول أو طبقات."""

BANNED = ("تضخم", "دولار", "سعر الصرف", "سياس", "الحكومة", "انتخاب", "فتوى", "بيتكوين",
          "العملات الرقمية", "البورصة", "قمار", "مراهن", "الغلاء", "الأزمة الاقتصادية")


def library() -> dict:
    def files(kind):
        return sorted(p for p in glob.glob(os.path.join(ASSETS_DIR, kind, "*"))
                      if p.lower().endswith((".png", ".jpg", ".jpeg", ".webp")) and good_image(p))

    def stem(p):
        return os.path.splitext(os.path.basename(p))[0].lower()

    chars: dict = {}
    for p in files("characters"):
        name, _, pose = stem(p).partition("_")
        chars.setdefault(name, {})[pose or "idle"] = p
    lib = {"characters": chars,
           "backgrounds": {stem(p): p for p in files("backgrounds")},
           "props": {stem(p): p for p in files("props") + files("animals")}}  # animals stand on the ground
    if not lib["characters"] or not lib["backgrounds"]:
        raise RuntimeError("Add at least 1 character and 1 background to assets/ (see assets/README.md)")
    return lib


# one fixed Arabic name per drawing, so nobody changes name in the middle of a story
NAMES = {"omar": "عمر (شاب)", "baba": "عم أحمد (البياع)", "mona": "منى (ست)", "mudir": "الأستاذ سامي (المدير)",
         "gedo": "جدو", "teta": "تيتا", "yassin": "ياسين (ولد 8 سنين)", "salma": "سلمى (بنت 8 سنين)"}

CLARITY = """قواعد الوضوح: قصة واحدة بس، بطلها عايز حاجة محددة، وكل حدث نتيجة اللي قبله. جمل قصيرة وكلام بسيط
يفهمه طفل. كل جملة لازم تضيف حاجة جديدة، وممنوع تعيد فكرة أو موقف اتقال. ممنوع أسماء غير أسماء الشخصيات المكتوبة."""


def make_outline(history: list, lib: dict) -> dict:
    # the first episode is always a "what if"
    style, how = FORMATS[len(history) % len(FORMATS)]
    idea = f"موضوع جديد عن {CHANNEL_THEME} أو مهارات الحياة اليومية، بأسلوب '{style}': {how} (المثال للتوضيح، اختار موضوع مختلف)"
    topic = EPISODE_TOPIC or (idea if history else FIRST_TOPIC)
    people = {n: NAMES.get(n, n) for n in lib["characters"]}

    def check(d):
        if len(d["scenes"]) < SCENES or not all((d["title_ar"], d["description_ar"], d["topic"], d["goal"])):
            raise ValueError("outline too short")
        d["scenes"] = [str(x) for x in d["scenes"][:SCENES]]
        d["cast"] = [n for n in d["cast"] if n in lib["characters"]][:3]
        if not d["cast"]:
            raise ValueError("no cast")
        everything = " ".join([d["topic"], d["title_ar"], d["description_ar"], *d["scenes"]])
        found = [word for word in BANNED if word in everything]
        if found:
            raise ValueError(f"sensitive topic: {found}")
        d["format"] = style
        return d

    return ask_json(f"""اعمل خطة حلقة يوتيوب كرتون مدتها {MINUTES} دقايق عن: {topic}.
ممنوع تكرار المواضيع دي: {history[-30:]}
{CONTENT_RULES}
{CLARITY}
أسلوب الحلقة "{style}": {how}
اختار شخصيتين أو 3 بالكتير من دول: {people}
المشهد الأول هو الحدث نفسه من غير تمهيد. كل مشهد بعده حدث مختلف تماماً يقرب البطل أو يبعده عن هدفه،
والمشهد الأخير حل المشكلة ودرس قصير. ممنوع مشهدين بنفس النوع من المواقف.
ارجع JSON: {{"topic": str, "title_ar": str, "thumb_ar": "عنوان قصير جداً ومشوق من 3 لـ 5 كلمات", "description_ar": str,
"tags": [str], "goal": "البطل عايز إيه", "cast": ["اسم إنجليزي من القايمة"],
"scenes": [{SCENES} ملخصات، كل ملخص حدث واحد محدد]}}""", check)


def write_scene(outline: dict, k: int, lib: dict, earlier: list) -> list:
    """Write scene k once. A short scene is retried whole, never "continued"."""
    last = k == len(outline["scenes"]) - 1
    size, enough = ("من 60 لـ 80", 40) if last else ("من 140 لـ 170", 80)
    cast = {n: sorted(lib["characters"][n]) for n in outline["cast"] if n in lib["characters"]}
    names = {n: NAMES.get(n, n) for n in cast}
    plan = "\n".join(f"{i + 1}. {x}" for i, x in enumerate(outline["scenes"]))
    if k == 0:
        role = "ابدأ بالحدث من أول جملة من غير تحية ولا تعريف، وخلي المشاهد يعرف البطل عايز إيه في أول 4 جمل."
    elif last:
        role = "ده الختام: الحل، ودرس في جملة واحدة، ودعوة قصيرة للاشتراك."
    else:
        role = "ابدأ بجملة ربط قصيرة بالمشهد اللي قبله، وبعدين الحدث الجديد."

    def check(d):
        shots = []
        for item in d["shots"]:
            text = str(item["text"]).strip()
            if not text:
                continue
            bg = item.get("bg") if item.get("bg") in lib["backgrounds"] else next(iter(lib["backgrounds"]))
            chars = [[c["name"], c.get("pose", "idle")] for c in item.get("chars") or [] if c.get("name") in cast][:2]
            shots.append({"text": text, "bg": bg, "chars": chars, "prop": prop_for(text, lib["props"])})
        if sum(len(x["text"].split()) for x in shots) < enough:
            raise ValueError("scene too short")
        return {"shots": shots}

    shots = ask_json(f"""حلقة "{outline['title_ar']}" بالعامية المصرية على لسان راوي. هدف البطل: {outline.get('goal', '')}
خطة الحلقة كلها (للعلم بس):
{plan}
اكتب المشهد رقم {k + 1} فقط. ممنوع تحكي أحداث أي مشهد تاني.
{role}
اللي اتقال لحد دلوقتي: {" ".join(earlier)}
{CLARITY}
{CONTENT_RULES}
المطلوب {size} كلمة، كل لقطة جملة من 8 لـ 16 كلمة، من غير إيموجي أو إرشادات إخراج.
الشخصيات وأساميها: {names}
characters(name: poses)={cast}
backgrounds={list(lib['backgrounds'])}
المكان مايتغيرش إلا لو الأحداث راحت مكان تاني.
ارجع JSON: {{"shots":[{{"text": str, "bg": str, "chars": [{{"name": str, "pose": str}}]}}]}}
حد أقصى شخصيتين في اللقطة، والأولى هي اللي بتتكلم.""", check)["shots"]
    return drop_repeats(shots, earlier)


def drop_repeats(shots: list, earlier: list) -> list:
    """Remove sentences that are nearly the same as one already said."""
    seen, kept = list(earlier), []
    for shot in shots:
        words = set(shot["text"].split())
        if any(difflib.SequenceMatcher(None, shot["text"], old).ratio() > 0.72
               or len(words & set(old.split())) > 0.6 * len(words | set(old.split())) for old in seen):
            continue
        seen.append(shot["text"])
        kept.append(shot)
    return kept


def edit_episode(scenes: list, lib: dict) -> None:
    """An editor reads the whole story once: deletes repeats of meaning and fixes broken words."""
    lines = [shot for scene in scenes for shot in scene["shots"]]
    script = "\n".join(f"{i}. {shot['text']}" for i, shot in enumerate(lines))

    def check(d):
        delete = {int(i) for i in d.get("delete", []) if 0 <= int(i) < len(lines)}
        if len(delete) > len(lines) * 0.45:
            raise ValueError("editor wants to delete too much")
        fix = {int(i): str(t).strip() for i, t in dict(d.get("fix", {})).items()
               if 0 <= int(i) < len(lines) and str(t).strip()}
        return {"delete": delete, "fix": fix}

    try:
        result = ask_json(f"""إنت مونتير ومدقق لغوي. ده سيناريو حلقة سطر سطر:
{script}
1) delete: أرقام كل السطور اللي بتكرر فكرة أو موقف اتقال قبل كده حتى لو بكلام مختلف، أو مالهاش فايدة للقصة، أو بتلخبط المشاهد.
2) fix: السطور اللي فيها كلمة مكسورة أو غلط إملائي أو اسم شخصية اتغير، مع السطر بعد التصليح.
ارجع JSON: {{"delete": [int], "fix": {{"رقم": "السطر"}}}}""", check)
    except Exception as exc:
        print(f"Editor pass skipped: {str(exc)[:150]}")
        return
    for i, text in result["fix"].items():
        lines[i]["text"], lines[i]["prop"] = text, prop_for(text, lib["props"])
    doomed = {id(lines[i]) for i in result["delete"]}
    for scene in scenes:
        kept = [shot for shot in scene["shots"] if id(shot) not in doomed]
        scene["shots"] = kept or scene["shots"][:1]
    print(f"Editor: deleted {len(result['delete'])} lines, fixed {len(result['fix'])}")
