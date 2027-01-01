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
