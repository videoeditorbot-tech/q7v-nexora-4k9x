"""Editorial check of a script before any voice or rendering quota is spent.

QUALITY_GATE = block (default) | warn | off.  QUALITY_MIN = lowest accepted average, 0..10.
The model reviews its own writing: a filter for clear faults, not proof of quality or policy safety.
"""
import os
import re

CRITERIA = {"hook": "البداية", "coherence": "ترابط القصة", "accuracy": "صحة المعلومات",
            "originality": "الأصالة", "title": "مطابقة العنوان", "policy": "الأمان والسياسات"}
CRITICAL = {"hook": 4, "accuracy": 5, "policy": 7}
MAX_COPIED = 0.35


class QualityError(RuntimeError):
    def __init__(self, report: str):
        super().__init__("quality check failed")
        self.report = report


def mode() -> str:
    value = os.environ.get("QUALITY_GATE", "").strip().lower() or "block"
    return value if value in ("block", "warn", "off") else "block"


def minimum() -> float:
    try:
        return min(10.0, max(0.0, float(os.environ.get("QUALITY_MIN", "").strip() or 6)))
    except ValueError:
        return 6.0


def copied(text: str, earlier: list) -> float:
    """Highest share of four-word phrases already used in one earlier script."""
    def grams(t):
        words = re.sub(r"[^\w\s]", "", t).split()
        return {tuple(words[i:i + 4]) for i in range(len(words) - 3)}

    new = grams(text)
    return max((len(new & grams(old)) / len(new) for old in earlier), default=0.0) if new else 0.0


def review(title: str, text: str, earlier: list, ask_json) -> dict:
    """{"passed", "report", "average"}. Raises when the reviewer can't be reached: never skipped silently."""
    if mode() == "off":
        return {"passed": True, "report": "فحص الجودة مقفول (QUALITY_GATE=off)", "average": None}

    def check(d):
        marks = {k: min(10.0, max(0.0, float(d["scores"][k]))) for k in CRITERIA}
        return marks, [str(x)[:150] for x in d.get("problems", [])][:4]

    marks, problems = ask_json(f"""إنت مراجع جودة صارم لقناة كرتون بالعامية المصرية. قيّم السيناريو من 0 لـ 10:
hook (أول جملتين يشدوا), coherence (الأحداث منطقية ومترابطة), accuracy (مفيش معلومة غلط أو أرقام مخترعة),
originality (مش قالب مكرر ولا حشو), title (السيناريو بيحقق العنوان),
policy (مناسب للكل: مفيش خطر يتقلد، ولا تضليل، ولا محتوى منسوخ من أغاني أو أفلام).
العنوان: {title}
السيناريو:
{text[:14000]}
ارجع JSON: {{"scores": {{{", ".join(f'"{k}": int' for k in CRITERIA)}}}, "problems": [str]}}""", check)
    average = sum(marks.values()) / len(marks)
    failed = [CRITERIA[k] for k, limit in CRITICAL.items() if marks[k] < limit]
    if average < minimum():
        failed.append(f"المتوسط أقل من {minimum():g}")
    repeat = copied(text, earlier)
    if repeat > MAX_COPIED:
        failed.append("تكرار من حلقة سابقة")
    report = [f"📋 تقرير الجودة: {title}", f"المتوسط {average:.1f} من 10",
              *[f"{CRITERIA[k]}: {v:g}" for k, v in marks.items()], f"تكرار من اللي قبله: {repeat:.0%}"]
    if problems:
        report.append("ملاحظات: " + "؛ ".join(problems))
    if failed:
        report.append("❌ " + "، ".join(failed))
    return {"passed": not failed or mode() == "warn", "report": "\n".join(report), "average": round(average, 1),
            "failed": failed}
