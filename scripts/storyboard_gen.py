"""Writes the episode, using only the drawings that exist in assets/."""
import difflib
import glob
import os
import re

from guidance import guidance
from config import ASSETS_DIR, CHANNEL_THEME, EPISODE_TOPIC, MIN_MINUTES
from director import clean_fx
from gemini import QuotaExhausted, ask_json
from guard import good_image
from props_words import prop_for
from series import SERIES, pick_series

MINUTES = int(os.environ.get("EPISODE_MINUTES", "").strip() or 8)
SCENES = max(5, round(MINUTES * 0.85))
RULES = 10  # raise this after changing the rules, so a saved old episode is dropped
MIN_WORDS = round(170 * MIN_MINUTES)  # comfortably more than the minimum length
SCENE_WORDS, LAST_WORDS = round(20 * MIN_MINUTES), 40  # a shorter scene is rejected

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
NAMES = {"omar": "عمر", "baba": "عم أحمد", "mona": "منى", "mudir": "الأستاذ سامي",
         "gedo": "جدو", "teta": "تيتا", "yassin": "ياسين", "salma": "ريم"}
ABOUT = {"omar": "شاب", "baba": "البياع", "mona": "ست", "mudir": "المدير", "gedo": "راجل كبير",
         "teta": "ست كبيرة", "yassin": "ولد 8 سنين", "salma": "بنت 8 سنين"}
# how each name shows up in a sentence ("عمر" also means "age", so it can't be checked)
MENTIONS = {"baba": "أحمد", "mona": "منى", "mudir": "سامي", "gedo": "جدو", "teta": "تيتا",
            "yassin": "ياسين", "salma": "ريم"}
# names the models like to invent; words with a second meaning (حسن، نور، كريم) are left out
STRANGERS = ("سلمى", "مرسي",  # never used in this channel
             "محمد", "محمود", "مصطفى", "خالد", "يوسف", "إبراهيم", "عمرو", "طارق", "هشام", "ياسر", "زياد",
             "مازن", "رامي", "هاني", "سمير", "سارة", "مريم", "فاطمة", "ليلى", "دينا", "رانيا", "حبيبة")


def wrong_names(text: str, cast) -> list:
    """Names in the text that don't belong to anyone in this episode."""
    plain = re.sub(r"[\u064B-\u0652]", "", text)
    banned = [*STRANGERS, *(name for key, name in MENTIONS.items() if key not in cast)]
    return [n for n in banned
            if re.search(rf"(?<![\u0621-\u064A])[وف]?[لب]?{n}(?![\u0621-\u064A])", plain)]


def cast_of(raw, text: str, cast: list, previous: list) -> list:
    """Who is on screen. Never nobody: the model may write Arabic names, or none at all."""
    keys = {**{NAMES.get(k, k): k for k in cast}, **{k: k for k in cast}}
    found = {}
    for item in raw or []:
        if isinstance(item, dict):
            name, pose = item.get("name"), item.get("pose", "idle")
        elif isinstance(item, (list, tuple)):
            name, pose = item[0], item[1]
        else:
            name, pose = item, "idle"
        key = keys.get(str(name).strip()) or keys.get(str(name).strip().lower())
        if key:
            found.setdefault(key, pose)
    if not found:  # whoever the sentence names, in the order they are named
        named = sorted((text.find(NAMES.get(k, k)), k) for k in cast if NAMES.get(k, k) in text)
        found = {k: "idle" for _, k in named}
    return [[k, p] for k, p in found.items()][:2] or list(previous) or [[cast[0], "idle"]]


FUSHA = re.compile(r"(?<!\w)[وف]?(التي|الذي|الذين|عندما|لكنها|لكنه|سوف|لماذا|هكذا|حيث)(?!\w)")


def word_count(shots: list) -> int:
    return sum(len(shot["text"].split()) for shot in shots)


CLARITY = """قواعد الوضوح: قصة واحدة بس، بطلها عايز حاجة محددة، وكل حدث نتيجة اللي قبله. جمل قصيرة وكلام بسيط
يفهمه طفل. كل جملة لازم تضيف حاجة جديدة، وممنوع تعيد فكرة أو موقف اتقال. ممنوع أسماء غير أسماء الشخصيات المكتوبة."""


# openings that waste the first five seconds
INTRO_WORDS = ("أهلا", "أهلاً", "مرحبا", "السلام عليكم", "ازيكم", "إزيكم", "النهارده هنحكي", "النهاردة هنحكي",
               "في الحلقة دي", "في حلقة النهارده", "يا أصدقائي", "تعالوا نحكي", "كان يا ما كان")
HOOK_WORDS = 14  # about five seconds of narration


# what the picture should do for a sentence; every part is optional and checked against the words
FX_RULES = """إخراج الصورة (حقل fx اختياري، اكتبه بس لما الجملة محتاجاه):
layout: "people" لو الجملة حوار أو مشاعر، "presenter" لو شخصية بتشرح حاجات، "full" لو الحاجات نفسها هي الحدث.
show: أسامي الرسومات (من objects) اللي بتتقال في الجملة، بترتيب ذكرها. result: الرسمة اللي بتنتج منهم.
motion: حركة كل رسمة حسب اللي بيحصل لها، مثلاً {"eggs": "drop"}. "drop" لو بتقع أو بتتحط من فوق، "slide" لو حد بيجيبها،
"grow" لو بتظهر أو بتكبر، "shake" لو بتتهز أو بتتخلط أو بتستوي.
keep: true لو نفس الحاجات اللي على الشاشة لسه بنتكلم عنها (حتى لو مش متسمية)، و false بس لما الكلام يسيبها خالص. countdown: الوقت المتبقي بالثواني لو اتقال في الجملة.
values: رصيد كل شخصية لو اتقال في الجملة، مثلاً {"mona": 50}، و unit: "جنيه" أو "نقطة".
ممنوع أي رقم مش مكتوب في الجملة نفسها."""


def weak_opening(text: str) -> bool:
    first = re.split(r"[.!؟?…]", text.strip())[0]
    return any(first.startswith(w) for w in INTRO_WORDS) or len(first.split()) > HOOK_WORDS


def make_outline(history: list, lib: dict, series: str = "", previous: list = ()) -> dict:
    # the first episode is always a "what if"
    style, how = FORMATS[len(history) % len(FORMATS)]
    idea = f"موضوع جديد عن {CHANNEL_THEME} أو مهارات الحياة اليومية، بأسلوب '{style}': {how} (المثال للتوضيح، اختار موضوع مختلف)"
    topic = EPISODE_TOPIC or (idea if history else FIRST_TOPIC)
    people = {n: f"{NAMES.get(n, n)} ({ABOUT.get(n, '')})" for n in lib["characters"]}
    series = series or pick_series(len(history), lib["characters"])
    needs = SERIES[series]["needs"]

    def check(d):
        if len(d["scenes"]) < SCENES or not all((d["title_ar"], d["description_ar"], d["topic"], d["goal"])):
            raise ValueError("outline too short")
        d["scenes"] = [str(x) for x in d["scenes"][:SCENES]]
        d["cast"] = [n for n in d["cast"] if n in lib["characters"]][:3]
        if needs and needs not in d["cast"]:
            d["cast"] = [needs, *d["cast"]][:3]
        if not d["cast"]:
            raise ValueError("no cast")
        # optional fields: a missing one never costs a retry
        d["hook"], d["promise"] = str(d.get("hook", "")), str(d.get("promise", ""))
        labels = d.get("chapters")
        d["chapters"] = [str(x).strip() for x in labels] if isinstance(labels, list) else []
        everything = " ".join([d["topic"], d["title_ar"], d["description_ar"], *d["scenes"]])
        d["roles"] = str(d.get("roles", ""))
        strangers = wrong_names(" ".join([everything, d["goal"], d["roles"]]), d["cast"])
        if strangers:
            raise ValueError(f"names outside the cast: {strangers}")
        found = [word for word in BANNED if word in everything]
        if found:
            raise ValueError(f"sensitive topic: {found}")
        if not EPISODE_TOPIC and (similar(d["topic"], history) or similar(d["title_ar"], history)):
            raise ValueError("this topic was already used")
        d["format"], d["series"] = style, series
        return d

    lessons = guidance("long")  # empty unless switched on
    if previous:
        lessons += (f"\nحلقات سابقة: {list(previous)}. لو ده طبيعي جداً، شخصية تفتكر واحدة منها في جملة، "
                    "من غير ما تخترع تفاصيل. ممنوع نهاية معلقة مصطنعة.")
    return ask_json((f"{lessons}\n\n" if lessons else "") + f"""اعمل خطة حلقة يوتيوب كرتون مدتها {MINUTES} دقايق عن: {topic}.
ممنوع تكرار المواضيع دي: {history[-30:]}
{CONTENT_RULES}
{CLARITY}
أسلوب الحلقة "{style}": {how}
السلسلة "{SERIES[series]['name']}": {SERIES[series]['how']}{f" (لازم {NAMES[needs]} يكون من الشخصيات)" if needs else ""}
بناء الحلقة: أول المشاهد يوضح الصراع، النص أحداث بتكبر وفيها مفاجأتين على الأقل، قبل الآخر كشف السبب، والآخر حل مُرضٍ.
المفاجآت لازم تكون منطقية ومتمهد لها. ممنوع مشاهد حشو لمجرد التطويل.
hook: أول جملة في الحلقة، أقل من {HOOK_WORDS} كلمة، فيها المشكلة نفسها. promise: العنوان بيوعد المشاهد بإيه، والنهاية لازم تحققه.
chapters: عنوان قصير (2 لـ 4 كلمات) لكل مشهد من غير حرق المفاجآت.
اختار شخصيتين أو 3 بالكتير من دول: {people}
المشهد الأول هو الحدث نفسه من غير تمهيد. كل مشهد بعده حدث مختلف تماماً يقرب البطل أو يبعده عن هدفه،
كل ملخص نتيجة مباشرة للي قبله (عشان كده... / لكن...)، ونفس المشكلة والهدف مكملين لحد النهاية.
اكتب أسامي الشخصيات بالحرف زي ما هي في القايمة وممنوع أي اسم تاني.
والمشهد الأخير حل المشكلة ودرس قصير. ممنوع مشهدين بنفس النوع من المواقف.
ارجع JSON: {{"topic": str, "title_ar": str, "thumb_ar": "عنوان قصير جداً ومشوق من 3 لـ 5 كلمات", "description_ar": str,
"tags": [str], "goal": "البطل عايز إيه", "hook": str, "promise": str, "chapters": [str], "roles": "كل شخصية مين وعلاقتها بالبطل، في سطر", "cast": ["اسم إنجليزي من القايمة"],
"scenes": [{SCENES} ملخصات، كل ملخص حدث واحد محدد]}}""", check)


def write_scene(outline: dict, k: int, lib: dict, earlier: list, later: list = (), old: list = ()) -> list:
    """Write scene k, or rewrite it longer when old is given. A short scene is retried whole."""
    last = k == len(outline["scenes"]) - 1
    size, enough = ("من 60 لـ 80", LAST_WORDS) if last else ("من 140 لـ 170", SCENE_WORDS)
    if not last and MIN_MINUTES < 5:  # a shorter minimum also means shorter scenes, no padding
        size = f"من {round(28 * MIN_MINUTES)} لـ {round(34 * MIN_MINUTES)}"
    longer = ""
    if old:
        now = word_count(old)
        size, enough = f"من {now + 60} لـ {now + 90}", now + 30
        longer = ("المشهد ده مكتوب بس قصير. أعد كتابته أطول: نفس الأحداث ونفس البداية والنهاية، وزود حوار وتفاصيل "
                  f"جديدة من نفس الموقف.\nالمشهد الحالي: {' '.join(x['text'] for x in old)}\n"
                  f"الكلام اللي جاي بعده ولازم يفضل ماشي معاه: {' '.join(later)[:1500]}")
    cast = {n: sorted(lib["characters"][n]) for n in outline["cast"] if n in lib["characters"]}
    names = {n: NAMES.get(n, n) for n in cast}
    plan = "\n".join(f"{i + 1}. {x}" for i, x in enumerate(outline["scenes"]))
    after = "" if last else f"المشهد اللي بعده: {outline['scenes'][k + 1]}. اختم بجملة تمهد له من غير ما تحكي أحداثه."
    fixed = "، ".join(names.values())
    if k == 0:
        role = ("ابدأ بالحدث من أول جملة من غير تحية ولا تعريف، وخلي المشاهد يعرف البطل عايز إيه في أول 4 جمل. "
                f"أول جملة خطاف قوي أقل من {HOOK_WORDS} كلمة، قريب من: {outline.get('hook', '')}")
    elif last:
        role = (f"ده الختام: الحل اللي يحقق الوعد ده: {outline.get('promise', '')}. ودرس في جملة واحدة، "
                "وآخر جملة دعوة طبيعية لحكاية تانية من غير ما تخترع عنوانها أو تحدد ميعادها. ممنوع تطلب اشتراك.")
    else:
        role = "ابدأ بجملة ربط قصيرة بالمشهد اللي قبله، وبعدين الحدث الجديد."

    rejected = []

    def check(d):
        shots = []
        for item in d["shots"]:
            text = str(item["text"]).strip()
            if not text:
                continue
            bg = item.get("bg") if item.get("bg") in lib["backgrounds"] else next(iter(lib["backgrounds"]))
            if "اشترك" in text:  # the ending card already asks for this
                continue
            chars = cast_of(item.get("chars"), text, list(cast), shots[-1]["chars"] if shots else [])
            strangers = wrong_names(text, cast)
            if strangers:
                raise ValueError(f"names outside the cast: {strangers}")
            shot = {"text": text, "bg": bg, "chars": chars, "prop": prop_for(text, lib["props"])}
            fx = clean_fx(item.get("fx"), text, list(cast), lib["props"])
            if fx:
                shot["fx"] = fx
            shots.append(shot)
        shots = drop_repeats(shots, [*earlier, *later])  # count only what will really be said
        if sum(bool(FUSHA.search(x["text"])) for x in shots) > 3:
            raise ValueError("write in Egyptian colloquial, not formal Arabic")
        if k == 0 and shots and weak_opening(shots[0]["text"]) and len(rejected) < 2:
            rejected.append(1)  # ask twice for a better hook, but never block the episode over it
            raise ValueError("weak opening: start with a short sentence that states the conflict")
        if word_count(shots) < enough:
            raise ValueError("scene too short")
        return {"shots": shots}

    shots = ask_json(f"""حلقة "{outline['title_ar']}" بالعامية المصرية على لسان راوي. هدف البطل: {outline.get('goal', '')}
الشخصيات وأدوارها (ثابتة): {outline.get('roles', '')}
خطة الحلقة كلها (للعلم بس):
{plan}
اكتب المشهد رقم {k + 1} فقط. ممنوع تحكي أحداث أي مشهد تاني.
{role}
{after}
أول جملة في المشهد لازم تكمل آخر جملة اتقالت وتوضح إحنا انتقلنا للحدث ده ليه.
الأسماء ثابتة طول الحلقة: {fixed}. ممنوع تغير اسم أو تختصره أو تبدله أو تضيف اسم جديد.
اللي اتقال لحد دلوقتي: {" ".join(earlier)}
آخر جملة اتقالت: {earlier[-1] if earlier else 'مفيش، دي البداية'}
ممنوع تناقض أي حاجة اتقالت (مكان، فلوس، أشياء، علاقات).
{longer}
{CLARITY}
{CONTENT_RULES}
مهم جداً: الحلقة كلها ممنوع تقل عن {MIN_MINUTES:g} دقايق كلام، فالتزم بعدد كلمات المشهد ومتقصرش عنه.
المطلوب {size} كلمة، كل لقطة جملة من 8 لـ 16 كلمة، من غير إيموجي أو إرشادات إخراج.
عامية مصرية بس. ممنوع الفصحى زي: التي، الذي، عندما، لكنها، سوف. قول: اللي، لما، بس.
chars ممنوع تبقى فاضية، و name لازم يكون الاسم الإنجليزي من القايمة.
الشخصيات وأساميها: {names}
characters(name: poses)={cast}
backgrounds={list(lib['backgrounds'])}
objects={sorted(lib['props'])}
المكان مايتغيرش إلا لو الأحداث راحت مكان تاني.
{FX_RULES}
ارجع JSON: {{"shots":[{{"text": str, "bg": str, "chars": [{{"name": str, "pose": str}}], "fx": {{"layout": str, "show": [str], "result": str, "motion": {{}}, "keep": bool, "countdown": int, "values": {{}}, "unit": str}}}}]}}
حد أقصى شخصيتين في اللقطة، والأولى هي اللي بتتكلم.""", check)["shots"]
    return shots


def lengthen(outline: dict, scenes: list, k: int, lib: dict) -> bool:
    """Replace one scene with a longer version of itself. False when the model couldn't."""
    earlier = [s["text"] for scene in scenes[:k] for s in scene["shots"]]
    later = [s["text"] for scene in scenes[k + 1:] for s in scene["shots"]]
    try:
        scenes[k]["shots"] = write_scene(outline, k, lib, earlier, later, scenes[k]["shots"])
    except QuotaExhausted:
        raise
    except RuntimeError as exc:
        print(f"Could not lengthen scene {k + 1}: {str(exc)[:150]}")
        return False
    return True


def similar(text: str, old_texts: list) -> bool:
    """True when a topic or title is nearly the same as an old one."""
    return any(difflib.SequenceMatcher(None, text.strip(), str(old).strip()).ratio() > 0.85 for old in old_texts)


def drop_repeats(shots: list, earlier: list) -> list:
    """Remove sentences that are nearly the same as one already said."""
    seen, kept = list(earlier), []
    for n, shot in enumerate(shots):
        words = set(shot["text"].split())
        if n and any(difflib.SequenceMatcher(None, shot["text"], old).ratio() > 0.72
               or len(words & set(old.split())) > 0.6 * len(words | set(old.split())) for old in seen):
            continue
        seen.append(shot["text"])
        kept.append(shot)
    return kept


def edit_episode(scenes: list, lib: dict, cast: list) -> None:
    """An editor reads the whole story once: deletes repeats of meaning and fixes broken words."""
    lines = [shot for scene in scenes for shot in scene["shots"]]
    openers, at = set(), 0
    for scene in scenes:
        openers.add(at)
        at += len(scene["shots"])
    script = "\n".join(("--- مشهد جديد ---\n" if i in openers else "") + f"{i}. {shot['text']}"
                       for i, shot in enumerate(lines))
    fixed = "، ".join(NAMES.get(n, n) for n in cast)

    def check(d):
        delete = {int(i) for i in d.get("delete", []) if 0 <= int(i) < len(lines)} - openers
        if len(delete) > len(lines) * 0.45:
            raise ValueError("editor wants to delete too much")
        fix = {int(i): str(t).strip() for i, t in dict(d.get("fix", {})).items()
               if 0 <= int(i) < len(lines) and not wrong_names(str(t), cast)
               # a "fix" that cuts most of the sentence is not a fix
               and len(str(t).split()) >= 0.7 * len(lines[int(i)]["text"].split())}
        return {"delete": delete, "fix": fix}

    try:
        result = ask_json(f"""إنت مونتير ومدقق لغوي. ده سيناريو حلقة سطر سطر:
{script}
1) delete: أرقام كل السطور اللي بتكرر فكرة أو موقف اتقال قبل كده حتى لو بكلام مختلف، أو مالهاش فايدة للقصة، أو بتلخبط المشاهد.
2) fix: السطور اللي فيها كلمة مكسورة أو غلط إملائي أو اسم شخصية اتغير، مع السطر بعد التصليح.
وحول أي سطر فصحى لعامية مصرية. وصلح كمان أي سطر بيناقض اللي قبله (مكان، مبلغ، حاجة، علاقة بين شخصيتين).
3) راجع بداية ونهاية كل مشهد: لو أول جملة مش مربوطة باللي قبلها أو آخر جملة مش ماشية مع اللي بعدها، صلحها في fix.
4) الأسماء الصح هي: {fixed}. أي اسم متغير أو جديد صلحه في fix. ماتمسحش سطر لو مسحه هيقطع تسلسل الأحداث.
5) أول سطر خطاف قصير من غير مقدمة، خليه كده.
مهم: الحلقة ممنوع تقل عن {MIN_MINUTES:g} دقايق، فامسح المكرر بس ومتقصرش السطور وانت بتصلحها.
ارجع JSON: {{"delete": [int], "fix": {{"رقم": "السطر"}}}}""", check)
    except Exception as exc:
        print(f"Editor pass skipped: {str(exc)[:150]}")
        return
    for i, text in result["fix"].items():
        lines[i]["text"], lines[i]["prop"] = text, prop_for(text, lib["props"])
        lines[i].pop("fx", None)  # it was written for the old sentence
    total, doomed = word_count(lines), set()
    for i in sorted(result["delete"]):  # never cut the story below the minimum length
        size = len(lines[i]["text"].split())
        if total - size >= MIN_WORDS:
            total -= size
            doomed.add(id(lines[i]))
    for scene in scenes:
        kept = [shot for shot in scene["shots"] if id(shot) not in doomed]
        scene["shots"] = kept or scene["shots"][:1]
    print(f"Editor: deleted {len(doomed)} lines, fixed {len(result['fix'])}")
