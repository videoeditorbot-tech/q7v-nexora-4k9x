"""Optional: turn a strong scene of an already published episode into a standalone Short."""
import difflib
from datetime import datetime, timedelta, timezone

from gemini import ask_json
from moments import moment_score
from shortscript import check_short, short_prompt

MIN_MOMENT = 1.0  # average scene score below this is too weak to stand alone


def _public(episode: dict, now: datetime) -> bool:
    """Scheduled time passed a day ago. (The upload-only login can't ask YouTube.)"""
    try:
        at = datetime.strptime(episode["publish_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (KeyError, ValueError):
        return False
    return now - at >= timedelta(days=1)


def next_moment(episodes: list, used: list, now: datetime | None = None) -> dict | None:
    """The strongest unused scene, newest episode first. The ending is never taken."""
    now = now or datetime.now(timezone.utc)
    for episode in reversed(episodes):
        if not _public(episode, now):
            continue
        scenes = [(i, shots) for i, shots in enumerate(episode["scenes"][:-1])
                  if shots and f"{episode['video_id']}:{i}" not in used]
        taken = sum(m.startswith(episode["video_id"] + ":") for m in used)
        scenes = [s for s in scenes if sum(map(moment_score, s[1])) / len(s[1]) >= MIN_MOMENT]
        if scenes and taken < 3:  # at most three Shorts per episode, and only strong ones
            i, shots = max(scenes, key=lambda s: sum(map(moment_score, s[1])) / len(s[1]))
            return {"moment": f"{episode['video_id']}:{i}", "video_id": episode["video_id"],
                    "title": episode["title"], "text": " ".join(s["text"] for s in shots)}
    return None


def write_from_episode(moment: dict, history: list, lib: dict, titles: list = ()) -> dict:
    def check(d):
        script = check_short(d, history, lib, titles)
        new = " ".join(s["text"] for s in script["shots"])
        same = difflib.SequenceMatcher(None, new, moment["text"]).find_longest_match()
        if same.size > 0.6 * len(new):
            raise ValueError("rewrite the scene, don't just cut it")
        return script

    script = ask_json(short_prompt("لحظة من حلقة", history, lib, moment["text"]), check)
    return {**script, "source": {k: moment[k] for k in ("moment", "video_id", "title")}}
