"""Optional lessons from analytics for the script writers. Off unless USE_ANALYTICS_GUIDANCE=true."""
import os


def guidance(kind: str) -> str:
    """kind: long or short. Any problem returns "" so production never stops."""
    if os.environ.get("USE_ANALYTICS_GUIDANCE", "").strip().lower() != "true":
        return ""
    try:
        import analytics_store
        from insights import retention_summary

        db = analytics_store.load()
        ret = retention_summary(db)
        lines = []
        usual = ret["typical"].get(kind)
        if usual is not None and usual < 0.7:
            lines.append(f"في فيديوهاتنا الأخيرة حوالي {1 - usual:.0%} بيمشوا في البداية: خلي أول جملة أقوى وأسرع.")
        strong = [db["videos"][i].get("topic") for i in ret["strong"] if db["videos"][i].get("format") == kind]
        if any(strong):
            lines.append(f"مواضيع الناس كملتها أكتر من المعتاد: {[t for t in strong if t][:3]}. ما تكررهاش.")
        ideas = [i["topic"] for i in db.get("ideas", []) if i["format"] == kind][:3]
        if ideas:
            lines.append(f"أفكار مقترحة من التحليل (اختار منها لو مناسبة): {ideas}")
        return "\n".join(lines)
    except Exception as exc:
        print(f"Analytics guidance skipped: {type(exc).__name__}")
        return ""
