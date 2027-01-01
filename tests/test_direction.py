"""Picture notes from the script writer, framing by meaning, and objects that stay between sentences."""
import test_visual as base  # noqa: F401  (puts scripts/ on the import path)

import director as d  # noqa: E402

PROPS = ["flour", "milk", "eggs", "bread", "stove"]
CAST = ["mona", "omar", "baba"]


def shot(text, fx=None, bg="room"):
    return {"text": text, "bg": bg, "chars": [("mona", "idle"), ("omar", "idle")], "prop": None, "fx": fx}


def run(*shots):
    return d.plan(list(shots), [96] * len(shots), PROPS)


def test_the_script_writers_names_are_understood():
    cues = run(shot("عم أحمد معاه خمسين جنيه"), shot("ريم معاها عشرة جنيه"), shot("الأستاذ سامي معاه ميت جنيه"))
    assert [c["values"][0][1] for c in cues] == ["baba", "salma", "mudir"]


def test_invented_numbers_are_rejected():
    fx = {"values": {"mona": 999}, "countdown": 60}
    assert d.clean_fx(fx, "منى معاها خمسين جنيه", CAST, PROPS) == {}


def test_supported_notes_are_kept():
    fx = {"layout": "full", "show": ["flour", "dragon"], "values": {"mona": 50, "nobody": 50}, "unit": "جنيه"}
    assert d.clean_fx(fx, "منى معاها خمسين جنيه", CAST, PROPS) == {
        "layout": "full", "show": ["flour"], "values": {"mona": 50}, "unit": "جنيه"}
    assert d.clean_fx("text", "كلام", CAST, PROPS) == {}


def test_framing_follows_the_meaning_not_the_count():
    assert run(shot("منى قالت هاتوا دقيق ولبن"))[0]["layout"] == "presenter"
    assert run(shot("الدقيق واللبن والبيض مع بعض يبقى عيش"))[0]["layout"] == "full"
    talking = run(shot("دقيق ولبن", {"layout": "people"}))[0]
    assert talking["items"] == []


def test_objects_stay_while_the_sentence_is_still_about_them():
    cues = run(shot("هنجيب دقيق ولبن وبيض"), shot("وبعدين نقلبهم كويس"), shot("ونسيبهم شوية"))
    assert all([n for _, n in c["items"]] == ["flour", "milk", "eggs"] for c in cues)


def test_objects_leave_when_the_subject_or_place_changes():
    first = shot("هنجيب دقيق ولبن وبيض")
    assert run(first, shot("الدنيا كانت زحمة النهارده"))[1]["items"] == []
    assert run(first, shot("ونقلبهم كويس", bg="street"))[1]["items"] == []


def test_result_from_the_script_writer():
    cue = run(shot("دقيق ولبن وبيض وفي الآخر عيش", {"show": ["flour", "milk", "eggs"], "result": "bread"}))[0]
    assert cue["result"][1] == "bread" and cue["merge"] < cue["result"][0]


INGREDIENTS = "هنجيب دقيق ولبن وبيض"


def names(cue):
    return [n for _, n in cue["items"]]


def test_one_line_in_between_does_not_remove_the_objects():
    cues = run(shot(INGREDIENTS), shot("خدوا بالكم كويس"), shot("ونقلبهم"))
    assert all(names(c) == ["flour", "milk", "eggs"] for c in cues)


def test_objects_come_back_after_a_line_of_dialogue():
    cues = run(shot(INGREDIENTS), shot("منى قالت انا مبسوطة", {"layout": "people"}), shot("ونقلبهم"))
    assert [names(c) for c in cues] == [["flour", "milk", "eggs"], [], ["flour", "milk", "eggs"]]


def test_the_script_writer_can_clear_the_stage_for_good():
    cues = run(shot(INGREDIENTS), shot("وخرجوا من المطبخ", {"keep": False}), shot("ونقلبهم"))
    assert names(cues[2]) == []


def test_objects_are_forgotten_after_a_long_silence():
    other = shot("الدنيا كانت زحمة النهارده")
    cues = run(shot(INGREDIENTS), other, other, other, shot("ونقلبهم"))
    assert names(cues[-1]) == []


def test_a_combining_line_keeps_the_previous_framing():
    cues = run(shot(INGREDIENTS, {"layout": "full"}), shot("ونقلبهم مع بعض"))
    assert cues[1]["layout"] == "full"


def test_feelings_show_the_people_and_accidents_show_the_objects():
    assert run(shot("منى زعلت على الدقيق واللبن"))[0]["layout"] == "people"
    assert run(shot("الدقيق واللبن وقعوا على الأرض"))[0]["layout"] == "full"


def test_movement_notes_reach_the_stage():
    fx = d.clean_fx({"motion": {"eggs": "shake", "milk": "fly", "dragon": "drop"}}, "البيض", CAST, PROPS)
    assert fx == {"motion": {"eggs": "shake"}}
    assert run(shot(INGREDIENTS, fx))[0]["motion"] == {"eggs": "shake"}
