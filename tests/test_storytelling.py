"""Countdowns, character-linked numbers and objects that follow the narration."""
import pytest
from PIL import Image

import test_visual as base  # also puts scripts/ on the import path

import director as d  # noqa: E402
import renderer as r  # noqa: E402

FPS = 24
lib = base.lib  # the same tiny drawings as the layout tests


def shot(text, chars=(("mona", "idle"), ("omar", "idle")), fx=None, prop=None):
    return {"text": text, "bg": "room", "chars": list(chars), "prop": prop, "fx": fx}


def cast(lib):
    person = next(iter(lib["characters"].values()))
    return {**lib, "characters": {"mona": person, "omar": person}}


@pytest.mark.parametrize("text,seconds", [
    ("فاضل خمس دقايق بس", 300), ("فاضل دقيقتين", 120), ("فاضل دقيقة ونص", 90), ("باقي ٤٥ ثانية", 45),
    ("فاضل خمسة وعشرين دقيقة", 1500), ("قدامه نص ساعة", 1800), ("عشر ثواني فاضلين", 10)])
def test_countdown_starts_from_the_narrated_value(text, seconds):
    events = d.plan([shot(text)], [96])[0]["clock"]
    assert [(k, v) for _, k, v in events] == [("set", seconds)]


@pytest.mark.parametrize("seconds", [3, 90, 300])
def test_countdown_follows_the_video_timeline(seconds):
    events = [(10, "set", seconds)]
    assert d.countdown_at(events, 9, FPS) is None
    for elapsed in range(min(seconds, 100)):
        for frame in (10 + elapsed * FPS, 10 + elapsed * FPS + FPS - 1):
            assert d.countdown_at(events, frame, FPS)[0] == seconds - elapsed


def test_countdown_pause_resume_reset_and_end():
    events = [(0, "set", 10), (48, "pause", 0), (96, "resume", 0), (144, "set", 60), (168, "over", 0)]
    assert d.countdown_at(events, 95, FPS)[0] == 8
    assert d.countdown_at(events, 120, FPS)[0] == 7
    assert d.countdown_at(events, 150, FPS)[0] == 60
    assert d.countdown_at(events, 170, FPS)[0] == 0
    assert d.countdown_at(events, 168 + 3 * FPS, FPS) is None


def test_no_countdown_without_a_time_phrase():
    for text in ["بعد خمس دقايق رجع", "باقي خمس جنيه", "الساعة بقت خمسة"]:
        assert d.plan([shot(text)], [96])[0]["clock"] == []


def test_each_value_goes_to_the_right_character():
    found = d.plan([shot("منى معاها خمسين جنيه وعمر معاه ٢٠ جنيه")], [96])[0]["values"]
    assert [(who, n) for _, who, n, _ in found] == [("mona", 50), ("omar", 20)]
    assert found[0][0] < found[1][0]  # in the order they are said


def test_unclear_owner_gets_no_number():
    assert d.plan([shot("وكان معاه خمسين جنيه")], [96])[0]["values"] == []


def test_zero_is_never_written():
    changes = [(0, "mona", 0, ""), (24, "mona", 30, "جنيه"), (96, "mona", 0, "")]
    assert d.labels_at(changes, 10) == {}
    assert d.labels_at(changes, 24)["mona"][2] < 1  # fades in
    assert d.labels_at(changes, 60)["mona"] == (30, "جنيه", 1.0)
    assert all(amount != 0 for amount, _, _ in d.labels_at(changes, 99).values())
    assert d.labels_at(changes, 110) == {}
    assert d.labels_at(changes, 10, hide_zero=False)["mona"][0] == 0


def test_objects_arrive_when_they_are_named_and_combine():
    shots = [shot("هنجيب دقيق ولبن وبيض"), shot("ونخلطهم مع بعض ونطلع كيكة")]
    first, second = d.plan(shots, [96, 96], ["flour", "milk", "eggs", "cake"])
    assert [n for _, n in first["items"]] == ["flour", "milk", "eggs"]
    assert [at for at, _ in first["items"]] == sorted(at for at, _ in first["items"])
    assert second["result"][1] == "cake" and second["merge"] < second["result"][0]


def colour_pixels(frame, test):
    return [(x, y) for y in range(0, r.H, 2) for x in range(0, r.W, 2) if test(frame.getpixel((x, y)))]


def render(lib, shots, count):
    cues = d.plan(shots, [count], lib["props"])
    for data in r.draw_shot(shots[0], lib, [1000.0] * count, 0, count, 0, cue=cues[0], cues=cues):
        yield Image.frombytes("RGB", (r.W, r.H), data)


cream = lambda p: p[0] > 245 and p[1] > 240 and 220 < p[2] < 240  # the label's paper


def test_labels_appear_only_for_positive_values(lib):
    for value, expected in ((50, True), (0, False)):
        frame = list(render(cast(lib), [shot("كلام", fx={"values": {"mona": value}, "unit": "جنيه"})], 24))[-1]
        found = colour_pixels(frame, cream)
        assert (len(found) > 200) == expected
        if expected:  # above mona, who stands on the right
            assert abs(sum(x for x, _ in found) / len(found) - r.W * 0.72) < 60


def test_label_follows_a_moving_character(lib):
    lib = cast(lib)
    frames = list(render(lib, [shot("كلام", [("mona", "surprised")], fx={"values": {"mona": 5}})], 24))
    tops = [min(y for _, y in colour_pixels(frames[i], cream)) for i in (7, 15)]  # at the top of the hop, then landed
    assert tops[1] - tops[0] >= 10  # the number comes down with the character


def test_rendered_countdown_changes_once_a_second(lib):
    frames = list(render(cast(lib), [shot("كلام", [], fx={"countdown": 300})], 96))
    crop = [f.crop((30, 30, 260, 100)).tobytes() for f in frames]
    for second in range(4):  # after the little beat the number holds until the next second
        assert len(set(crop[second * FPS + 6:second * FPS + FPS])) == 1
    assert len({crop[s * FPS + 10] for s in range(4)}) == 4


def test_zero_later_in_the_same_sentence_clears_the_right_person():
    found = d.plan([shot("عمر اشترى اللي نفسه فيه وبقى معاه صفر")], [96])[0]["values"]
    assert [(who, n) for _, who, n, _ in found] == [("omar", 0)]


def test_gender_keeps_numbers_with_their_owner():
    found = d.plan([shot("منى قالت لعمر ان معاها عشرين جنيه")], [96])[0]["values"]
    assert [(who, n) for _, who, n, _ in found] == [("mona", 20)]


def test_the_thing_being_made_is_not_shown_as_an_ingredient():
    first = d.plan([shot("عشان نعمل كيكة هنجيب دقيق ولبن وبيض")], [96], ["flour", "milk", "eggs", "cake"])[0]
    assert [n for _, n in first["items"]] == ["flour", "milk", "eggs"]


def test_unstated_change_hides_the_old_number():
    shots = [shot("منى معاها خمسين جنيه"), shot("وبعدين صرفت منهم شوية")]
    changes = [v for c in d.plan(shots, [96, 96]) for v in c["values"]]
    assert "mona" in d.labels_at(changes, 95)
    assert d.labels_at(changes, 191) == {}
