"""Which episodes belong together, and the links between them."""

NEXT_MARK = "▶ الحكاية اللي بعدها:"


def relatedness(a: dict, b: dict) -> float:
    """Same series, shared characters and shared topic words."""
    series = a.get("series") or a.get("category")
    other = b.get("series") or b.get("category")
    x, y = set(str(a.get("topic", "")).split()), set(str(b.get("topic", "")).split())
    words = len(x & y) / len(x | y) if x and y else 0.0
    cast = len(set(a.get("cast", [])) & set(b.get("cast", [])))
    return (3.0 if series and series == other else 0.0) + 0.5 * min(cast, 2) + 4 * words


def related(target: dict, others: list, count: int = 2) -> list:
    """Closest first; newer wins a tie. Unrelated videos are not suggested."""
    scored = [(relatedness(target, o), n, o) for n, o in enumerate(others) if o is not target]
    return [o for score, _, o in sorted(scored, key=lambda x: (-x[0], -x[1])) if score >= 1.0][:count]


def watch_next(links: list) -> str:
    """Description block for a new episode. links = [(title, video_id)]."""
    rows = [f"{title}\nhttps://youtu.be/{video_id}" for title, video_id in links]
    return "\n".join(["كمّل الحكايات:", *rows]) if rows else ""


def next_for(video_id: str, videos: dict) -> str | None:
    """The closest public long video published after this one."""
    this = videos[video_id]
    later = [dict(v, id=i) for i, v in videos.items()
             if v.get("format") == "long" and v.get("published_at", "") > this.get("published_at", "")]
    later.sort(key=lambda v: v["published_at"], reverse=True)  # the soonest one wins a tie
    found = related(this, later, 1)
    return found[0]["id"] if found else None
