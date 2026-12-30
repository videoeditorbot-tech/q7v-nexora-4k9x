"""Finds the most visual moments of a story (used by thumbnails and extracted Shorts)."""
from renderer import feeling

MOODS = {"surprised": 3.0, "confused": 2.0, "happy": 1.0}


def shot_mood(shot: dict) -> str:
    pose = shot["chars"][0][1] if shot.get("chars") else "idle"
    return feeling(shot["text"], pose)


def moment_score(shot: dict) -> float:
    score = MOODS.get(shot_mood(shot), 0.0)
    score += 2.0 if shot.get("prop") else 0.0
    score += 1.0 if len(shot.get("chars", [])) == 2 else 0.0
    return score + (0.5 if "!" in shot["text"] or "؟" in shot["text"] else 0.0)


def best_moments(shots: list, count: int = 3) -> list:
    """Strongest shots first, never from the last fifth so the ending isn't spoiled."""
    early = shots[:max(1, round(len(shots) * 0.8))]
    picked, seen = [], set()
    for shot in sorted(early, key=moment_score, reverse=True):
        look = (shot["bg"], shot.get("prop"), tuple(n for n, _ in shot.get("chars", [])))
        if look not in seen:
            seen.add(look)
            picked.append(shot)
        if len(picked) == count:
            break
    return picked
