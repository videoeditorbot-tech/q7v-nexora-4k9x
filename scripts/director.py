"""Reads the narration and decides what the viewer should SEE, and on which frame.

No drawing and no clock here: everything is worked out from the text and the frame
number, so the same script always gives the same video. Narration has no word
timestamps, so a phrase is placed by its position inside the sentence.

A shot may also carry the facts directly, which wins over reading the text:
    shot["fx"] = {"countdown": 90, "values": {"mona": 50, "omar": 0}, "unit": "جنيه"}
"""
import re

from props_words import TABLE, normal

# the names the script writer uses (storyboard_gen.NAMES), spelled as normal() leaves them
NAMES = {"baba": ("احمد", "بابا"), "gedo": ("جدو", "جدي"), "mona": ("مني",), "mudir": ("سامي", "المدير"),
         "omar": ("عمر",), "salma": ("ريم",), "teta": ("تيته", "تيتا"), "yassin": ("ياسين",)}
FEMALE = {"mona", "salma", "teta"}
ZERO_HIDDEN = True  # a value of exactly zero shows no label at all

_WORDS = {"صفر": 0, "واحد": 1, "اتنين": 2, "تلاته": 3, "تلت": 3, "اربعه": 4, "اربع": 4, "خمسه": 5, "خمس": 5,
          "سته": 6, "ست": 6, "سبعه": 7, "سبع": 7, "تمانيه": 8, "تمن": 8, "تسعه": 9, "تسع": 9, "عشره": 10,
          "عشر": 10, "حداشر": 11, "اتناشر": 12, "تلتاشر": 13, "اربعتاشر": 14, "خمستاشر": 15, "ستاشر": 16,
          "سبعتاشر": 17, "تمنتاشر": 18, "تسعتاشر": 19, "عشرين": 20, "تلاتين": 30, "اربعين": 40,
          "خمسين": 50, "ستين": 60, "سبعين": 70, "تمانين": 80, "تسعين": 90, "ميه": 100, "ميت": 100,
          "ميتين": 200, "تلتميه": 300, "ربعميه": 400, "خمسميه": 500, "ستميه": 600, "سبعميه": 700,
          "تمنميه": 800, "تسعميه": 900, "الف": 1000, "الفين": 2000}
_ONE = r"(?:\d+|" + "|".join(sorted(_WORDS, key=len, reverse=True)) + r")(?!\w)"
_NUMBER = rf"{_ONE}(?: و ?{_ONE})*"

_TIME = {"ثانيه": 1, "ثواني": 1, "دقيقه": 60, "دقايق": 60, "ساعه": 3600, "ساعات": 3600}
_DUAL = {"ثانيتين": 2, "دقيقتين": 120, "ساعتين": 7200}
_AMOUNT = (rf"(?:(?P<part>نص|ربع) (?P<punit>دقيقه|ساعه)|(?P<dual>{'|'.join(_DUAL)})|"
           rf"(?:(?P<n>{_NUMBER}) )?(?P<unit>{'|'.join(_TIME)})(?P<half> ونص)?)(?!\w)")
_LEFT = r"(?<!\w)(?:و|ف)?(?:فاضل|باقي|متبقي|قدامه|قدامها|قدامهم)(?:لنا|له|لها|لهم)?(?!\w)"
_COUNT = re.compile(rf"{_LEFT}(?: علي [^ ]+)? (?:بس )?{_AMOUNT}")
_COUNT_AFTER = re.compile(rf"{_AMOUNT} (?:بس )?(?:فاضلين|فاضله|فاضل|باقيين|باقي|متبقيه|متبقي)(?!\w)")
_CLOCK = r"(?:العداد|الوقت|التايمر)"
_PAUSE = re.compile(rf"(?:وقف|اتوقف|وقفنا|وقفوا) {_CLOCK}|{_CLOCK} (?:وقف|اتوقف)")
_RESUME = re.compile(rf"(?:رجع|كمل|رجعنا|كملنا) {_CLOCK}|{_CLOCK} (?:رجع|كمل)")
_OVER = re.compile(r"(?:الوقت خلص|خلص الوقت)")

_UNITS = r"(?:جنيهات|جنيه|دولار|ريال|نقطه|نقاط|نقط)"
_HAS = r"(?:معاه|معاها|عنده|عندها|رصيده|رصيدها)"
_FILLER = r"(?: (?:بقي|بقت|دلوقتي|بس|كان|هو|هي))*"
_NOTHING = r"(?:صفر(?: " + _UNITS + r")?|ولا (?:جنيه|مليم|نقطه)|مفيش (?:فلوس|حاجه))"
_COMBINE = re.compile(r"(?<!\w)(?:و|ف|ه)?(?:نخلط|خلط|اخلط|نعجن|عجن|نحطهم|مع بعض|يتحول|تتحول|نطلع|يطلع|تطلع|طلع|يبقي|تبقي)")


_GOAL = re.compile(r"(?<!\w)(?:نعمل|هنعمل|تعمل|نجهز|هنجهز|نخبز|نطبخ) $")


_SPENT = re.compile(r"(?<!\w)(?:و|ف)?(?:صرف|صرفت|دفع|دفعت|خسر|خسرت|ضاع|ضاعت|ادي|ادت|سلف|سلفت|كسب|كسبت)")


_SPEECH = re.compile(r"(?<!\w)(?:و|ف)?(?:قال|قالت|قالوا|سال|سالت|رد|ردت|بيقول|بتقول)(?!\w)")
# words that show the sentence is still about the things already on screen
_STILL = re.compile(r"(?<!\w)(?:و|ف|ه|ب)?(?:نخلط|نقلب|نعجن|نسيب|نحط|ندخل|نصب|نغطي|نستني|يستوي|تستوي"
                    r"|الخليط|العجينه|المكونات|كلهم|دول)(?:ه|ها|هم)?(?!\w)")
# the sentence is about how someone feels, so the faces matter more than the objects
_FEELING = re.compile(r"(?<!\w)(?:و|ف)?(?:زعل|زعلت|زعلان|زعلانه|فرح|فرحت|فرحان|فرحانه|مبسوط|مبسوطه|خايف|خايفه|خاف|خافت"
                      r"|اتفاجئ|اتفاجئت|مكسوف|مكسوفه|عيط|عيطت|ضحك|ضحكت|حضن|حضنت)(?!\w)")
# something happens to the objects themselves, so they are the event
_ACTION = re.compile(r"(?<!\w)(?:و|ف)?(?:وقع|وقعت|وقعوا|اتكسر|اتكسرت|اتدلق|اتدلقت|طار|طارت|اتبعتر|اتبعترت|اتحرق|اتحرقت)(?!\w)")
LAYOUTS = ("people", "presenter", "full")
MOTIONS = ("drop", "slide", "grow", "shake")  # the first three are entrances
UNITS = ("جنيه", "نقطة", "نقطه")


def spoken_numbers(said: str) -> dict:
    """number -> where it is first said."""
    found = {}
    for m in re.finditer(rf"(?<!\w)(?:و|ب|ل)?(?P<n>{_NUMBER})", said):
        found.setdefault(number(m["n"]), m.start("n"))
    return found


def clean_fx(raw, text: str, cast: list, props) -> dict:
    """Keep only the parts of the model's picture notes that the sentence itself supports."""
    if not isinstance(raw, dict):
        return {}
    said, out = " ".join(normal(text).split()), {}
    if raw.get("layout") in LAYOUTS:
        out["layout"] = raw["layout"]
    show = raw.get("show")
    if isinstance(show, list):
        show = list(dict.fromkeys(p for p in show if isinstance(p, str) and p in props))[:5]
        if show:
            out["show"] = show
    if isinstance(raw.get("result"), str) and raw["result"] in props:
        out["result"] = raw["result"]
    motion = raw.get("motion")
    if isinstance(motion, dict):
        motion = {p: m for p, m in motion.items() if p in props and m in MOTIONS}
        if motion:
            out["motion"] = motion
    if isinstance(raw.get("keep"), bool):
        out["keep"] = raw["keep"]
    wait = raw.get("countdown")
    if type(wait) is int and any(_seconds(m) == wait for m in re.finditer(_AMOUNT, said)):
        out["countdown"] = wait
    values = raw.get("values")
    if isinstance(values, dict):
        numbers = spoken_numbers(said)
        nothing = re.search(rf"{_NOTHING}|مبقاش|معهوش|معهاش|معندوش|معندهاش|خلصت", said)
        values = {who: n for who, n in values.items()
                  if who in cast and type(n) is int and (n in numbers if n else bool(nothing or 0 in numbers))}
        if values:
            out["values"] = values
            if raw.get("unit") in UNITS:
                out["unit"] = raw["unit"]
    return out


def number(text: str) -> int:
    total = 0
    for piece in re.split(r" و ?", text):
        total += int(piece) if piece.isdigit() else _WORDS[piece]
    return total


def _seconds(m: re.Match) -> int:
    if m["part"]:
        return _TIME[m["punit"]] // (2 if m["part"] == "نص" else 4)
    if m["dual"]:
        return _DUAL[m["dual"]]
    unit = _TIME[m["unit"]]
    return (number(m["n"]) if m["n"] else 1) * unit + (unit // 2 if m["half"] else 0)


def values_in(said: str, cast: list) -> list:
    """(position, character, amount, unit). A value is given to nobody unless it is clear whose it is."""
    people = sorted((m.start(), who) for who, names in NAMES.items() for name in names
                    for m in re.finditer(rf"(?<!\w)(?:و|ف)?{name}(?!\w)", said))
    claims = [(m.start("n"), m.start(), m["has"], number(m["n"]), m["u"]) for m in re.finditer(
        rf"(?<!\w)(?:و|ف)?(?P<has>{_HAS}){_FILLER} (?P<n>{_NUMBER}) (?P<u>{_UNITS})(?!\w)", said)]
    claims += [(m.start(), m.start(), m["has"], 0, "") for m in re.finditer(
        rf"(?<!\w)(?:و|ف)?(?:(?P<has>{_HAS}){_FILLER} {_NOTHING}|مبقاش (?:معاه|معاها|عنده|عندها)"
        rf"|معهوش|معهاش|معندوش|معندهاش)(?!\w)", said)]
    found = []
    for at, begin, has, amount, unit in claims:
        words = said[begin:].split()[:2]
        female = any(w.endswith(("ها", "هاش")) for w in words)
        owners = [who for pos, who in people if pos < begin and (who in FEMALE) == female
                  and len(said[pos:begin].split()) <= 8]
        if owners:  # the nearest matching name before the verb
            found.append((at, owners[-1], amount, unit))
        elif not people and len(cast) == 1:  # one person on screen, so "معاه" can only mean them
            found.append((at, cast[0], amount, unit))
    return sorted(found)


def objects_in(said: str, available) -> list:
    """(position, drawing) for every different object named, in the order it is said."""
    best = {}
    for name, size, rx in TABLE:
        m = rx.search(said) if name in available and name not in ("money", "coins") else None
        if m and _GOAL.search(said[:m.start()]):  # "to make a cake": the goal, not an ingredient
            m = None
        if m and (name not in best or m.start() < best[name]):
            best[name] = m.start()
    return sorted((at, name) for name, at in best.items())


def _refers_back(shot: dict, place: str) -> bool:
    """True when this sentence is still about objects that were shown before it."""
    keep = (shot.get("fx") or {}).get("keep")
    said = " ".join(normal(shot["text"]).split())
    return shot["bg"] == place and (keep if keep is not None else bool(_STILL.search(said) or _COMBINE.search(said)))


def plan(shots: list, counts: list, available=()) -> list:
    """One entry per shot: countdown events, value changes and objects on the stage, all in scene frames."""
    out, start, stage, shown = [], 0, [], set()
    # stage: objects still in play, even while a line of dialogue hides them. idle: shots since they were seen
    held, idle, place, framing = 0, 0, None, "presenter"
    for n, (shot, count) in enumerate(zip(shots, counts)):
        said = " ".join(normal(shot["text"]).split())
        cast = [name for name, _ in shot["chars"]]

        def when(at, start=start, count=count, said=said):
            return start + min(count - 1, round(count * at / max(1, len(said))))

        clock = [(when(m.start()), "set", _seconds(m)) for m in _COUNT.finditer(said)]
        taken = {at for at, _, _ in clock}
        clock += [(when(m.start()), "set", _seconds(m)) for m in _COUNT_AFTER.finditer(said)
                  if when(m.start()) not in taken and not _COUNT.search(said)]
        for rx, kind in ((_PAUSE, "pause"), (_RESUME, "resume"), (_OVER, "over")):
            clock += [(when(m.start()), kind, 0) for m in rx.finditer(said)]
        values = [(when(at), who, n, unit) for at, who, n, unit in values_in(said, cast)]
        fx = shot.get("fx") or {}
        if "countdown" in fx and not any(k == "set" and v == fx["countdown"] for _, k, v in clock):
            at = next((m.start() for m in re.finditer(_AMOUNT, said) if _seconds(m) == fx["countdown"]), 0)
            clock = [e for e in clock if e[1] != "set"] + [(when(at), "set", int(fx["countdown"]))]
        if "values" in fx:
            # the model says whose money it is; the words say when to show it
            numbers, merged = spoken_numbers(said), {who: (at, who, n, unit) for at, who, n, unit in values}
            for who, n in fx["values"].items():
                if who not in merged or merged[who][2] != n:
                    merged[who] = (when(numbers.get(n, 0)), who, n, fx.get("unit", "") if n else "")
            values = list(merged.values())

        stated = {who for _, who, _, _ in values}
        spent = _SPENT.search(said)
        if spent:  # an amount changed but was not said: hide it rather than show a wrong number
            values += [(when(spent.start()), who, 0, "") for who in sorted(shown - stated)]
        shown = (shown | stated) - ({who for _, who, _, _ in values} - stated)

        named = [] if values else objects_in(said, available)
        if "show" in fx and not values:  # the model chose the drawings; the words still set the timing
            heard = {name: at for at, name in objects_in(said, fx["show"])}
            named = [(heard.get(name, len(said) * i // len(fx["show"])), name)
                     for i, name in enumerate(fx["show"]) if name in available]
        if shot["bg"] != place:  # a new place starts with an empty stage
            stage, held, idle = [], 0, 0
        joins = _COMBINE.search(said)
        if fx.get("result") in available and not values:
            # what comes out is shown last, after the things it is made of
            at = dict((name, at) for at, name in objects_in(said, [fx["result"]])).get(fx["result"], len(said) - 1)
            named = [(a, n) for a, n in named if n != fx["result"]]
            cut = joins.start() if joins else max([a for a, _ in named], default=0) + 1
            named = [(min(a, cut), n) for a, n in named] + [(max(at, cut + 1), fx["result"])]
            joins = joins or re.compile("").match(said, min(cut, len(said)))
        merge, result, new = None, None, []
        if joins:  # what is named after the verb is what comes out of it
            after = [(at, name) for at, name in named if at > joins.start()]
            before = [(at, name) for at, name in named if at <= joins.start()]
            if after and len(stage) + len(before) >= 2:
                # the outcome stays on screen for at least the last third of the sentence
                new, result = before, (min(when(after[-1][0]), start + count * 2 // 3), after[-1][1])
                merge = min(when(joins.start()), result[0] - 1)
            else:
                new = named
        elif len(named) >= 2 or (named and stage):
            new = named
        # still talking about what is on screen, even though nothing new is named
        quiet = bool(stage) and not new and not values and merge is None
        still = quiet and (fx["keep"] if "keep" in fx else held < 2 and (
            bool(_STILL.search(said))
            # one line in between does not make them blink out when the next one goes back to them
            or (idle == 0 and n + 1 < len(shots) and _refers_back(shots[n + 1], shot["bg"]))))
        if quiet and fx.get("keep") is False:  # the story has moved on
            stage = []
        visible = still or bool(new) or merge is not None
        items = list(stage)
        for at, name in new:
            if name not in [n for _, n in items]:
                items.append((when(at), name))
        talk = bool(_SPEECH.search(said))
        named_people = any(re.search(rf"(?<!\w)(?:و|ف|ل)?{name}(?!\w)", said) for ns in NAMES.values() for name in ns)
        layout = fx.get("layout") or (framing if still else None) or (
            "people" if _FEELING.search(said) and merge is None else
            "presenter" if talk or named_people else
            "full" if merge is not None or (items and _ACTION.search(said)) or len(items) >= 4 else "presenter")
        demo = visible and layout != "people" and (merge is not None or len(items) >= 2 or (still and bool(items)) or
                                                   (bool(items) and ("show" in fx or "motion" in fx)))
        remembered, items = items[-5:], items[-5:] if demo else []
        out.append({"start": start, "clock": sorted(clock), "values": sorted(values), "items": items,
                    "merge": merge, "result": result, "layout": layout, "motion": fx.get("motion", {})})
        held = held + 1 if still else 0
        idle = 0 if demo else idle + 1
        if demo:
            framing = layout  # only a framing that showed the objects is worth going back to
        stage = [(result[0], result[1])] if result else remembered
        if idle > 2:  # out of sight for too long: the subject has changed
            stage = []
        place = shot["bg"]
        start += count
    return out


def countdown_at(events: list, frame: int, fps: int) -> tuple | None:
    """(seconds left, frames since the shown number changed) or None when there is no clock."""
    left, since, running, changed = None, 0, False, 0
    for at, kind, seconds in events:
        if at > frame:
            break
        if running:
            left = max(0, left - (at - since))
        if kind == "set":
            left, running, changed = seconds * fps, True, at
        elif left is None:
            continue
        elif kind == "pause":
            running = False
        elif kind == "resume":
            running = left > 0
        elif kind == "over":
            left, running, changed = 0, False, at
        since = at
    if left is None:
        return None
    ran = frame - since if running else 0
    now = max(0, left - ran)
    if now == 0 and frame - since - left > 2 * fps:  # stays on 00:00 for two seconds, then leaves
        return None
    shown = -(-now // fps)  # 5:00 stays until a whole second has passed
    age = min(frame - changed, (ran % fps) if running else frame - changed)
    return shown, age


def clock_text(seconds: int) -> str:
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def labels_at(changes: list, frame: int, hide_zero: bool = ZERO_HIDDEN) -> dict:
    """character -> (amount, unit, visibility 0..1). Fades in and out over a few frames."""
    history = {}
    for at, who, amount, unit in changes:
        if at <= frame:
            history.setdefault(who, []).append((at, amount, unit))
    out = {}
    for who, steps in history.items():
        at, amount, unit = steps[-1]
        before = steps[-2] if len(steps) > 1 else None
        age = frame - at
        if amount == 0 and hide_zero:
            if before and before[1] and age < 8:  # the old number fades away, zero is never written
                out[who] = (before[1], before[2], 1 - (age + 1) / 8)
        else:
            fresh = before is None or (before[1] == 0 and hide_zero)
            out[who] = (amount, unit, min(1.0, (age + 1) / 8) if fresh else 1.0)
    return out
